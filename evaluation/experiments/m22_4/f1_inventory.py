"""M22.4-F1 Study A: every statement PostgreSQL receives during representative consultant flows, read from the server's own statement log.

Usage: python evaluation/experiments/m22_4/f1_inventory.py OUT.json   (run from the tree under test; scripted model, disposable PostgreSQL, zero LIVE calls)

Each logged statement is classified by its shape:
  catalog     reads pg_catalog / statistics only (no hc relation)
  discovery   bounded stored-value list (SELECT DISTINCT ... LIMIT)
  plan        EXPLAIN (planned, not executed)
  approved    the exact statement the user approved (streamed through the export cursor)
  verification any other read of hc relations after approval (reference queries, probes, review, timing, coverage)
For every verification statement the harness records whether it carries the plan's population condition and, when it reads hc.bureau, whether it carries
at least one confirmed feature condition (window or status filter). A statement failing either is listed under `outside_feature_scope`.
"""
import json
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg

from nl2sql.consultant.data import LendingDB
from tests.pg_monitor import Monitor
from tests.test_m22 import ask, col, make, plan

POP = "a.name_contract_type = 'Cash loans' AND a.target IS NOT NULL"
OPEN = [{"column": "hc.bureau.credit_active", "op": "!=", "values": ["Closed"]}]
WIN = lambda n: {"column": "hc.bureau.days_credit", "last": n, "include_application": False}
COLS = [col("recent_credits", "Count non-Closed credits within the preceding 90 days.", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=OPEN, window=WIN(90)),
        col("year_credits", "Count non-Closed credits within the preceding 365 days.", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=OPEN, window=WIN(365))]
SQL = ("SELECT a.sk_id_curr,a.target,COALESCE(b.n,0) AS recent_credits,COALESCE(b.y,0) AS year_credits FROM hc.application a LEFT JOIN (SELECT sk_id_curr,"
       "count(sk_id_bureau) FILTER (WHERE days_credit BETWEEN -90 AND -1 AND credit_active <> 'Closed') AS n,"
       "count(sk_id_bureau) FILTER (WHERE days_credit BETWEEN -365 AND -1 AND credit_active <> 'Closed') AS y "
       "FROM hc.bureau GROUP BY 1) b ON b.sk_id_curr=a.sk_id_curr WHERE " + POP)
GROUP_PLAN = dict(approach_type="descriptive", grain="group", unit_table="hc.application", group_by=["name_contract_type"], target="", population="Applicants with a known outcome",
                  population_filter="target IS NOT NULL", include_unknown_outcomes=False,
                  columns=[col("name_contract_type", "contract type", "hc.application.name_contract_type"),
                           col("default_share", "share with a positive outcome", "hc.application.target", aggregation="share")])
GROUP_SQL = "SELECT a.name_contract_type, avg(a.target) AS default_share FROM hc.application a WHERE a.target IS NOT NULL GROUP BY 1 ORDER BY 1"
LOOKUP = "SELECT count(*) AS n FROM hc.application a WHERE a.name_contract_type='Cash loans' AND a.intake_batch='B-Selected'"
_HC = re.compile(r"\bhc\s*\.", re.I)
FEATURE = re.compile(r"BETWEEN -(90|365) AND -1|credit_active\s*(<>|!=|NOT IN)", re.I)


def classify(s: str, approved: str | None) -> str:
    u = s.lstrip().upper()
    if not _HC.search(s):
        return "catalog"
    if u.startswith("EXPLAIN"):
        return "plan"
    if "SELECT DISTINCT" in u and "LIMIT" in u and "FROM (SELECT DISTINCT" in u.replace("  ", " ") or re.match(r"SELECT V FROM \(SELECT DISTINCT", u):
        return "discovery"
    if approved and " ".join(approved.split()) in " ".join(s.split()) and (u.startswith("DECLARE") or s.count("SELECT") <= approved.count("SELECT") + 1):
        return "approved"
    return "verification"


def flow(monitor, name, approved=None, population_marker=None, feature_scoped=False):
    rows = []
    for s in monitor.statements():
        if s.upper().startswith(("BEGIN", "COMMIT", "ROLLBACK", "SET ", "SHOW ", "CLOSE", "FETCH", "SELECT PG_", "SELECT 1", "DEALLOCATE")):
            continue
        k = classify(s, approved)
        rec = {"class": k, "sql": s[:900]}
        if k == "verification":
            rec["population_condition"] = bool(population_marker and population_marker in s)
            if "hc.bureau" in s.lower() or "hc.bureau " in s:
                rec["feature_condition"] = bool(FEATURE.search(s))
        rows.append(rec)
    counts = {}
    for r in rows:
        counts[r["class"]] = counts.get(r["class"], 0) + 1
    outside = [r["sql"] for r in rows if r["class"] == "verification" and (r.get("population_condition") is False or (feature_scoped and r.get("feature_condition") is False))]
    return {"flow": name, "counts": counts, "outside_feature_scope": outside, "statements": rows}


def main(out_path):
    out = {"tree": str(Path.cwd()), "flows": []}
    with TemporaryDirectory(prefix="m224-f1-") as tmp, LendingDB(Path(tmp) / "pg", applicants=300, unlabeled=30) as db:
        root = Path(tmp)
        m = Monitor(db)
        c, s = make(db, root / "app")                                   # engine start: catalog and stored-value discovery
        out["flows"].append(flow(m, "startup"))
        m.mark()
        s.actions.append({"action": "plan", "plan": plan(columns=COLS)})
        c.send("One row per cash-loan applicant with known outcomes; count non-Closed bureau credits in the last 90 and, separately, 365 days.")
        s.sql.append(SQL)
        assert c.generate_sql()["action"] == "extract", c.ws.messages[-1]
        out["flows"].append(flow(m, "applicant_plan_before_approval"))
        m.mark()
        action = c.approve(c.run().run_id)["action"]
        f = flow(m, "applicant_two_windows_after_approval", SQL, "Cash loans", feature_scoped=True)
        f["action"] = action
        f["audit_events"] = sorted({e["event"] for e in c.qa.audit})
        out["flows"].append(f)
        m.mark()
        s.dataset_sql.append("SELECT count(*) AS n FROM dataset WHERE recent_credits > 0")
        s.actions.append(ask("How many rows have a recent credit?", "dataset"))
        c.send("How many rows have a recent credit?")
        c.export()
        out["flows"].append(flow(m, "dataset_followup_and_export"))

        g, gs = make(db, root / "group")
        m.mark()
        gs.actions.append({"action": "plan", "plan": plan(**GROUP_PLAN)})
        g.send("Default share by contract type for applicants with a known outcome.")
        gs.sql.append(GROUP_SQL)
        assert g.generate_sql()["action"] == "extract", g.ws.messages[-1]
        m.mark()
        action = g.approve(g.run().run_id)["action"]
        out["flows"].append({**flow(m, "grouped_share_after_approval", GROUP_SQL, "target IS NOT NULL"), "action": action})

        with psycopg.connect(db.admin_dsn, autocommit=True) as pg:            # the Q7 direct-source control
            pg.execute("ALTER TABLE hc.application ADD COLUMN intake_batch text")
            pg.execute("UPDATE hc.application SET intake_batch = 'B-' || sk_id_curr::text")
            pg.execute("UPDATE hc.application SET intake_batch = 'B-Selected' WHERE sk_id_curr IN (SELECT min(sk_id_curr) FROM hc.application GROUP BY name_contract_type)")
            pg.execute("ANALYZE hc.application")
        d, ds = make(db, root / "lookup")
        text = "How many cash-loan applicants are in intake batch B-Selected?"
        ds.actions.append(ask(text, "all_data"))
        ds.sql.append(LOOKUP)
        d.send(text)
        m.mark()
        action = d.approve(d.lookup_run().run_id)["action"]
        out["flows"].append({**flow(m, "direct_source_question_after_approval", LOOKUP, "Cash loans"), "action": action})
    out["summary"] = {f["flow"]: {"counts": f["counts"], "outside_feature_scope": len(f["outside_feature_scope"])} for f in out["flows"]}
    Path(out_path).write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(out["summary"], indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
