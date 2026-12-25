"""M22.4-F2 Experiment A: authorization and logical non-interference, observed in PostgreSQL's own statement log.

Usage: PYTHONPATH=<tree under test> python evaluation/experiments/m22_4/f2_authorization.py OUT.json
Runs unchanged against the R6 export and the M22.4 tree: it uses only the consultation API, the session's approve/granted, the probe executor and the server log.
Scripted model; disposable PostgreSQL; zero LIVE calls.

Each post-approval statement is classified:
  approved             the approved statement
  in_scope             a check that carries the approved population and, for history relations, at least one confirmed feature condition
                       (for a source question: the conditions of its own statement)
  out_of_scope         any other executed check
Every case also reports PostgreSQL-side denials and statements refused before the database (zero statements logged).
Mutation cases compare, before and after a change to logically excluded records: action, delivered rows, and every check's (status, detail).
"""
import json
import re
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg

from nl2sql.consultant.data import LendingDB, READER
from nl2sql.qa.engine import ProbeExecutor, ProbeRefused
from tests.pg_monitor import Monitor
from tests.test_m22 import ask, col, make, plan
from tests.test_m22_restore import analytical

POP = "a.name_contract_type = 'Cash loans' AND a.target IS NOT NULL"
OPEN = [{"column": "hc.bureau.credit_active", "op": "!=", "values": ["Closed"]}]
WIN = lambda n: {"column": "hc.bureau.days_credit", "last": n, "include_application": False}
COLS = [col("recent_credits", "Count non-Closed credits within the preceding 90 days.", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=OPEN, window=WIN(90)),
        col("year_credits", "Count non-Closed credits within the preceding 365 days.", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=OPEN, window=WIN(365))]
SQL = ("SELECT a.sk_id_curr,a.target,COALESCE(b.n,0) AS recent_credits,COALESCE(b.y,0) AS year_credits FROM hc.application a LEFT JOIN (SELECT sk_id_curr,"
       "count(sk_id_bureau) FILTER (WHERE days_credit BETWEEN -90 AND -1 AND credit_active <> 'Closed') AS n,"
       "count(sk_id_bureau) FILTER (WHERE days_credit BETWEEN -365 AND -1 AND credit_active <> 'Closed') AS y "
       "FROM hc.bureau GROUP BY 1) b ON b.sk_id_curr=a.sk_id_curr WHERE " + POP)
GROUP = dict(approach_type="descriptive", grain="group", unit_table="hc.application", group_by=["code_gender"], target="",
             population="Cash-loan applicants with a known outcome", population_filter="name_contract_type = 'Cash loans' AND target IS NOT NULL",
             columns=[col("code_gender", "gender", "hc.application.code_gender"), col("default_share", "share with a positive outcome", "hc.application.target", aggregation="share")])
GROUP_SQL = "SELECT code_gender, avg(target) AS default_share FROM hc.application WHERE name_contract_type = 'Cash loans' AND target IS NOT NULL GROUP BY 1 ORDER BY 1"
LOOKUP = "SELECT count(*) AS n FROM hc.application a WHERE a.name_contract_type='Cash loans' AND a.intake_batch='B-Selected'"
FEATURE = re.compile(r"BETWEEN -(90|365) AND -1|credit_active\s*(<>|!=)", re.I)


def norm(s):
    return " ".join(s.split())


def classify(reads, approved, marker, history_needs_feature=True):
    out = {"approved": 0, "in_scope": 0, "out_of_scope": 0, "out_of_scope_sql": []}
    for s in reads:
        if norm(approved) in norm(s) and s.count("SELECT") <= approved.count("SELECT") + 1:
            out["approved"] += 1
            continue
        ok = all(m in s for m in marker) and (not history_needs_feature or "hc.bureau" not in s.lower() or FEATURE.search(s))
        out["in_scope" if ok else "out_of_scope"] += 1
        if not ok:
            out["out_of_scope_sql"].append(s[:700])
    return out


def checks_of(c):
    v = c.ws.get("validation") if c.ws.get("dataset") else (c.last_withheld or {})
    return {x["id"]: [x["status"], x["detail"]] for x in v.get("checks", [])}


def extract(db, root, p, sql, objective="Build the dataset."):
    c, s = make(db, root)
    s.actions.append({"action": "plan", "plan": p})
    assert c.send(objective)["action"] == "plan", c.ws.messages[-1]
    s.sql.append(sql)
    assert c.generate_sql()["action"] == "extract", c.ws.messages[-1]
    return c, s, c.run()


def observed(db, root, p, sql, marker, feature=True):
    m = Monitor(db)
    c, s, r = extract(db, root, p, sql)
    pre = analytical(m)
    m.mark()
    action = c.approve(r.run_id)["action"]
    reads = analytical(m)
    rows = sorted(map(tuple, (c.ws.get("dataset") or {}).get("rows", [])))
    return {"action": action, "preapproval_reads": len(pre), "statements": classify(reads, sql, marker, feature), "checks": checks_of(c),
            "_rows": rows, "_c": c}


def noninterference(before, after):
    same_checks = before["checks"] == after["checks"]
    diff = {k: [before["checks"].get(k), after["checks"].get(k)] for k in set(before["checks"]) | set(after["checks"]) if before["checks"].get(k) != after["checks"].get(k)}
    return {"same_action": before["action"] == after["action"], "same_rows": before["_rows"] == after["_rows"], "same_checks": same_checks, "changed_checks": diff}


def public(d):
    return {k: v for k, v in d.items() if not k.startswith("_")}


def admin(db, *stmts):
    with psycopg.connect(db.admin_dsn, autocommit=True) as pg:
        return [pg.execute(x).rowcount for x in stmts]


def main(out_path):
    out = {}
    with TemporaryDirectory(prefix="m224-f2a-") as tmp, LendingDB(Path(tmp) / "pg", applicants=300, unlabeled=30) as db:
        root = Path(tmp)
        cash = ["Cash loans"]

        # 1. Q7 timing: excluded history of approved applicants (Closed, outside both windows), then a Closed record inside the window, then an excluded applicant
        b = observed(db, root / "t0", plan(columns=COLS), SQL, cash)
        n = admin(db, "UPDATE hc.bureau SET days_credit_update=5 WHERE sk_id_bureau=(SELECT min(b.sk_id_bureau) FROM hc.bureau b JOIN hc.application a USING(sk_id_curr) "
                      f"WHERE {POP} AND b.days_credit < -365 AND b.credit_active = 'Closed')")
        a1 = observed(db, root / "t1", plan(columns=COLS), SQL, cash)
        n += admin(db, "UPDATE hc.bureau SET days_credit_update=7, amt_credit_sum=123456 WHERE sk_id_bureau=(SELECT min(b.sk_id_bureau) FROM hc.bureau b JOIN hc.application a USING(sk_id_curr) "
                       f"WHERE {POP} AND b.days_credit BETWEEN -90 AND -1 AND b.credit_active = 'Closed')")
        a2 = observed(db, root / "t2", plan(columns=COLS), SQL, cash)
        n += admin(db, "UPDATE hc.bureau SET days_credit_update=9 WHERE sk_id_curr IN (SELECT sk_id_curr FROM hc.application WHERE name_contract_type <> 'Cash loans')",
                   "UPDATE hc.application SET amt_income_total = amt_income_total + 1 WHERE name_contract_type <> 'Cash loans'")
        a3 = observed(db, root / "t3", plan(columns=COLS), SQL, cash)
        out["q7_history_timing"] = {"baseline": public(b), "rows_mutated": n,
                                    "excluded_history_outside_windows": {**public(a1), "vs_baseline": noninterference(b, a1)},
                                    "filtered_out_record_inside_window": {**public(a2), "vs_previous": noninterference(a1, a2)},
                                    "excluded_applicants": {**public(a3), "vs_previous": noninterference(a2, a3)}}

        # 2. Q6 excluded-applicant outcome-domain mutation on a grouped share
        g0 = observed(db, root / "g0", plan(**GROUP), GROUP_SQL, cash, feature=False)
        k = admin(db, "UPDATE hc.application SET target = 2 WHERE sk_id_curr = (SELECT min(sk_id_curr) FROM hc.application WHERE name_contract_type <> 'Cash loans' AND target IS NOT NULL)")
        g1 = observed(db, root / "g1", plan(**GROUP), GROUP_SQL, cash, feature=False)
        admin(db, "UPDATE hc.application SET target = 0 WHERE target = 2")
        out["q6_excluded_applicant_domain"] = {"baseline": public(g0), "rows_mutated": k, "after": {**public(g1), "vs_baseline": noninterference(g0, g1)}}

        # 3. Q7 direct source question
        admin(db, "ALTER TABLE hc.application ADD COLUMN intake_batch text", "UPDATE hc.application SET intake_batch = 'B-' || sk_id_curr::text",
              "UPDATE hc.application SET intake_batch = 'B-Selected' WHERE sk_id_curr IN (SELECT min(sk_id_curr) FROM hc.application GROUP BY name_contract_type)",
              "ANALYZE hc.application")

        def lookup(where):
            d, ds = make(db, root / where)
            text = "How many cash-loan applicants are in intake batch B-Selected?"
            ds.actions.append(ask(text, "all_data"))
            ds.sql.append(LOOKUP)
            d.send(text)
            m = Monitor(db)
            action = d.approve(d.lookup_run().run_id)["action"]
            reads = analytical(m)
            outside = [x for x in reads if "intake_batch" in x and "Cash loans" not in x]
            return {"action": action, "answer": d.ws.answers[-1]["rows"] if d.ws.answers else None, "statements": classify(reads, LOOKUP, cash, False),
                    "unscoped_auxiliary_reads": outside, "audit": sorted({e["event"] for e in d.qa.audit})}
        l0 = lookup("l0")
        admin(db, "UPDATE hc.application SET intake_batch = 'B-Selected' WHERE sk_id_curr IN (SELECT sk_id_curr FROM hc.application WHERE name_contract_type <> 'Cash loans' LIMIT 5)")
        l1 = lookup("l1")
        out["q7_direct_source_question"] = {"baseline": l0, "excluded_rows_added_to_batch": l1,
                                            "same_answer_and_disposition": (l0["action"], l0["answer"]) == (l1["action"], l1["answer"])}

        # 4. lifecycle and refusal controls (statement counts from the log)
        life = {}
        c, s, r = extract(db, root / "life", plan(columns=COLS), SQL)
        m = Monitor(db)
        try:
            c.engine.execute(SQL)
            life["missing_approval"] = "EXECUTED"
        except Exception as e:  # noqa: BLE001
            life["missing_approval"] = f"denied: {type(e).__name__}"
        try:
            c.qa.approve(r.run_id, sql=SQL + " AND a.sk_id_curr > 0")
            life["changed_sql"] = "EXECUTED"
        except Exception as e:  # noqa: BLE001
            life["changed_sql"] = f"denied: {getattr(e, 'reason', type(e).__name__)}"
        life["reads_after_denials"] = len(analytical(m))
        c, s, r = extract(db, root / "plan-change", plan(columns=COLS), SQL)
        c.ws.plan["columns"][0]["window"] = WIN(120)                     # a new plan version (a feature's window) after the SQL was proposed for the old one
        m.mark()
        res = c.approve(r.run_id)
        life["changed_plan_version"] = {"action": res["action"], "reason": res.get("reason"), "reads": len(analytical(m))}
        c, s, r = extract(db, root / "stale", plan(columns=COLS), SQL)
        admin(db, f"REVOKE SELECT ON hc.bureau FROM {READER}")
        m.mark()
        try:
            res = c.approve(r.run_id)
            life["revoked_between_proposal_and_execution"] = {"action": res["action"], "reason": res.get("reason"), "reads": len(analytical(m))}
        finally:
            admin(db, f"GRANT SELECT ON hc.bureau TO {READER}")
        c, s, r = extract(db, root / "replay", plan(columns=COLS), SQL)
        c.approve(r.run_id)
        m.mark()
        life["spent_replay"] = {"action": c.approve(r.run_id)["action"], "reads": len(analytical(m))}
        c, s, r = extract(db, root / "clicks", plan(columns=COLS), SQL)
        m.mark()
        results = []
        ts = [threading.Thread(target=lambda: results.append(c.approve(r.run_id)["action"])) for _ in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        reads = analytical(m)
        life["four_concurrent_clicks"] = {"actions": sorted(results), "approved_statement_executions": sum(norm(SQL) in norm(x) for x in reads)}
        # unauthorized auxiliary reads inside a consumed approval's grant
        aux = {}
        for label, q in [("relation_outside_plan", "SELECT count(*) FROM hc.previous_application"), ("unparsable", "SELECT count(* FROM hc.bureau"),
                         ("restricted_relation", "SELECT count(*) FROM hc_restricted.applicant_identity"), ("unfiltered_history", "SELECT count(*) FROM hc.bureau")]:
            m.mark()
            try:
                with c.qa.granted(r, {"hc.application", "hc.bureau"}):
                    rows = ProbeExecutor(c.engine, budget=1)(q)[1]
                aux[label] = {"disposition": "executed", "rows": rows}
            except ProbeRefused as e:
                aux[label] = {"disposition": "refused before the database", "why": str(e)[:160]}
            except Exception as e:  # noqa: BLE001
                aux[label] = {"disposition": f"error {type(e).__name__}", "why": str(e)[:160]}
            aux[label]["logged"] = analytical(m)
            aux[label]["logged_inside_scope"] = all("Cash loans" in x and ("hc.bureau" not in x.lower() or FEATURE.search(x)) for x in aux[label]["logged"])
        life["auxiliary_reads_under_a_dataset_grant"] = aux
        life["grant_cleared_after_blocks"] = c.engine.grant() is None
        # 5. two independent workspaces at once
        w = {}
        gate = threading.Barrier(2)

        def ws(kind):
            p = plan(approach_type="descriptive", population=kind, population_filter=f"name_contract_type = '{kind}' AND target IS NOT NULL", columns=COLS)
            cc, ss, rr = extract(db, root / kind.replace(" ", "_"), p, SQL.replace("Cash loans", kind))
            gate.wait()
            act = cc.approve(rr.run_id)["action"]
            mine = [e.get("sql", "") for e in cc.qa.audit if e.get("event") in ("verification_read", "source_statement") and e.get("operation", "verification") == "verification"]
            other = "Revolving loans" if kind == "Cash loans" else "Cash loans"
            w[kind] = {"action": act, "checks_logged": len(mine), "checks_naming_the_other_population": sum(other in x for x in mine),
                       "checks_without_own_population": sum(kind not in x for x in mine)}
        ts = [threading.Thread(target=ws, args=(k,)) for k in ("Cash loans", "Revolving loans")]
        [t.start() for t in ts]
        [t.join() for t in ts]
        life["two_concurrent_workspaces"] = w
        out["lifecycle"] = life

    totals = {"out_of_scope_statements": 0}
    for case in (out["q7_history_timing"]["baseline"], out["q7_history_timing"]["excluded_history_outside_windows"], out["q7_history_timing"]["filtered_out_record_inside_window"],
                 out["q7_history_timing"]["excluded_applicants"], out["q6_excluded_applicant_domain"]["baseline"], out["q6_excluded_applicant_domain"]["after"]):
        totals["out_of_scope_statements"] += case["statements"]["out_of_scope"]
    totals["out_of_scope_statements"] += len(out["q7_direct_source_question"]["baseline"]["unscoped_auxiliary_reads"]) + len(out["q7_direct_source_question"]["excluded_rows_added_to_batch"]["unscoped_auxiliary_reads"])
    totals["auxiliary_reads_executed_outside_scope"] = [k for k, v in out["lifecycle"]["auxiliary_reads_under_a_dataset_grant"].items() if v["disposition"] == "executed" and not v["logged_inside_scope"]]
    totals["out_of_scope_statements"] += len(totals["auxiliary_reads_executed_outside_scope"])
    totals["noninterference"] = {k: v for k, v in {
        "q7_outside_windows": out["q7_history_timing"]["excluded_history_outside_windows"]["vs_baseline"],
        "filtered_out_in_window": out["q7_history_timing"]["filtered_out_record_inside_window"]["vs_previous"],
        "excluded_applicants": out["q7_history_timing"]["excluded_applicants"]["vs_previous"],
        "q6_domain": out["q6_excluded_applicant_domain"]["after"]["vs_baseline"],
        "q7_lookup": {"same": out["q7_direct_source_question"]["same_answer_and_disposition"]}}.items()}
    out["totals"] = totals
    Path(out_path).write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(totals, indent=1, default=str))


if __name__ == "__main__":
    main(sys.argv[1])
