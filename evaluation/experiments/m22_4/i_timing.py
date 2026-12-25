"""M22.4-I paired timing and statement counts (the F2 protocol's timing, run on the integrated candidate).

Usage: PYTHONPATH=<tree> python evaluation/experiments/m22_4/i_timing.py <arm> <run index> OUT.jsonl
  arm r6        R6 export, scripted correct model SQL
  arm model     M22.4, operators off, the same scripted SQL (gateway + snapshot overhead only)
  arm operators M22.4, reviewed operators (no SQL asked of the model)
One fixture per process (LendingDB 3000 + 300, deterministic; its fingerprint is recorded); one warm-up approval, then the measured workloads. Wall times of
generate_sql and approve (post-approval processing: execution, review, checks, profile, publication, guidance with a scripted model), PostgreSQL statements logged
during approve, and SQL-writer calls. Scripted model: model time is ~0 and is NOT what a live model costs.
"""
import json
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg

from nl2sql.consultant.data import LendingDB
from tests.pg_monitor import Monitor
from tests.test_m22 import Script, col, plan

ARM, RUN, OUT = sys.argv[1], int(sys.argv[2]), sys.argv[3]
OPEN = [{"column": "hc.bureau.credit_active", "op": "!=", "values": ["Closed"]}]
WIN = lambda n: {"column": "hc.bureau.days_credit", "last": n, "include_application": False}
POP = "a.name_contract_type = 'Cash loans' AND a.target IS NOT NULL"
MULTI = [col("amt_income_total", "income", "hc.application.amt_income_total"),
         col("recent_open", "x", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=OPEN, window=WIN(90)),
         col("year_open", "x", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=OPEN, window=WIN(365)),
         col("year_amount", "x", "hc.bureau.amt_credit_sum", aggregation="sum", when_no_rows="null", window=WIN(365))]
MULTI_SQL = ("SELECT a.sk_id_curr, a.target, a.amt_income_total, CASE WHEN b.k IS NULL THEN 0 ELSE b.r END AS recent_open, CASE WHEN b.k IS NULL THEN 0 ELSE b.y END AS year_open, "
             "b.s AS year_amount FROM hc.application a LEFT JOIN (SELECT sk_id_curr AS k, count(sk_id_bureau) FILTER (WHERE days_credit BETWEEN -90 AND -1 AND credit_active <> 'Closed') AS r, "
             "count(sk_id_bureau) FILTER (WHERE days_credit BETWEEN -365 AND -1 AND credit_active <> 'Closed') AS y, sum(amt_credit_sum) FILTER (WHERE days_credit BETWEEN -365 AND -1) AS s "
             "FROM hc.bureau GROUP BY sk_id_curr) b ON b.k = a.sk_id_curr WHERE " + POP)
ONE = [col("recent_open", "x", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=OPEN, window=WIN(90))]
ONE_SQL = ("SELECT a.sk_id_curr, a.target, COALESCE(b.n, 0) AS recent_open FROM hc.application a LEFT JOIN (SELECT sk_id_curr, count(sk_id_bureau) AS n FROM hc.bureau "
           "WHERE days_credit BETWEEN -90 AND -1 AND credit_active <> 'Closed' GROUP BY 1) b ON b.sk_id_curr = a.sk_id_curr WHERE " + POP)
GROUP = dict(approach_type="descriptive", grain="group", unit_table="hc.application", group_by=["code_gender"], target="", population="known outcome",
             population_filter="target IS NOT NULL", include_unknown_outcomes=False,
             columns=[col("code_gender", "g", "hc.application.code_gender"), col("measure", "bureau credit amount", "hc.bureau.amt_credit_sum", aggregation="sum", when_no_rows="null")])
GROUP_SQL = "SELECT a.code_gender, sum(b.amt_credit_sum) AS measure FROM hc.application a JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr WHERE a.target IS NOT NULL GROUP BY 1 ORDER BY 1"
WORK = {"applicant_one_feature": (dict(columns=ONE), ONE_SQL), "applicant_four_columns": (dict(columns=MULTI), MULTI_SQL), "grouped_joined_sum": (GROUP, GROUP_SQL)}


def consultation(db, root):
    from nl2sql.consultant.service import Consultation, default_engine
    s = Script()
    kw = {} if ARM == "r6" else {"operators": ARM == "operators"}
    return Consultation(default_engine(db.reader_dsn, s), state_dir=root, **kw), s


def once(db, root, name, over, sql, monitor):
    c, s = consultation(db, root)
    s.actions.append({"action": "plan", "plan": plan(**over)})
    c.send("build the dataset")
    s.sql.append(sql)
    seen = len(s.seen)
    t0 = time.perf_counter()
    c.generate_sql()
    gen_ms = (time.perf_counter() - t0) * 1000
    writer_calls = len(s.sql) == 0                               # the scripted SQL was consumed: the SQL writer was asked
    run = c.run()
    monitor.mark()
    t0 = time.perf_counter()
    action = c.approve(run.run_id)["action"]
    approve_ms = (time.perf_counter() - t0) * 1000
    reads = [x for x in monitor.reads() if "SELECT DISTINCT" not in x.upper()]
    return {"arm": ARM, "run": RUN, "workload": name, "action": action, "generate_ms": round(gen_ms, 1), "approve_ms": round(approve_ms, 1),
            "sql_writer_asked": writer_calls, "model_requests_during_generate": len(s.seen) - seen, "approve_source_statements": len(reads),
            "computation": (c.ws.get("validation") or {}).get("computation", "model_sql" if ARM == "r6" else None), "timings": c.timings[-1] if c.timings else {}}


with TemporaryDirectory(prefix=f"m224-time-{ARM}-") as tmp, LendingDB(Path(tmp) / "pg", applicants=3000, unlabeled=300) as db:
    with psycopg.connect(db.admin_dsn) as a:
        fp = a.execute("SELECT md5(string_agg(sk_id_bureau::text || coalesce(days_credit::text,'') || coalesce(amt_credit_sum::text,''), ',' ORDER BY sk_id_bureau)) FROM hc.bureau").fetchone()[0]
    m = Monitor(db)
    once(db, Path(tmp) / "warm", "warmup", *WORK["applicant_one_feature"], m)
    out = []
    for name, (over, sql) in WORK.items():
        rec = once(db, Path(tmp) / name, name, over, sql, m)
        rec["fixture_fingerprint"] = fp
        out.append(rec)
    with open(OUT, "a") as f:
        for r in out:
            f.write(json.dumps(r, default=str) + "\n")
    print(json.dumps([{k: r[k] for k in ("workload", "action", "approve_ms", "approve_source_statements", "sql_writer_asked")} for r in out]))
