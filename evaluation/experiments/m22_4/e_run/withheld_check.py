"""M22.4 Phase E evaluator check, run after all LIVE work: re-executes (read-only, evaluator connection) each approved statement whose result the system
WITHHELD, and each direct answer, and compares with the independent references. Classifies a withheld result as a true rejection (wrong vs intent) or a
false rejection (would have matched). Also records fixture facts relevant to the definitions (credit_active values, days_credit >= 0).
  python evaluation/experiments/m22_4/e_run/withheld_check.py PGDATA"""
import json, sys
from pathlib import Path
import pandas as pd, psycopg
from evaluation.experiments.m22_4.e_run import references as F
from nl2sql.consultant.data import LendingDB
from nl2sql.qa import authorization as AUTH

HERE = Path(__file__).resolve().parent; OUT = HERE / "out"
def approved(start):
    """The full SQL of each approval step (the run state recorded at that step; the audit record holds a truncated copy)."""
    d = json.loads((OUT / start / "steps.json").read_text())
    return [x["state"]["run"]["sql"] for x in d["steps"] if x["step"].endswith(".approve") and x["state"].get("run")]
CASES = {"e3/case3": ("e1_1", ["recent_open_credits"]), "e3/case5": ("e3_5", ["difference_null_policy", "difference_zero_policy", "bureau_total"]),
         "e3/case6": ("e3_6", ["count_90", "count_365"])}
db = LendingDB(sys.argv[1]).start()
res = {}
try:
    with psycopg.connect(db.reader_dsn, options="-c default_transaction_read_only=on") as c:
        res["fixture"] = {"credit_active_values": c.execute("SELECT credit_active, count(*) FROM hc.bureau GROUP BY 1 ORDER BY 1").fetchall(),
                          "days_credit_ge_0": c.execute("SELECT count(*) FROM hc.bureau WHERE days_credit >= 0").fetchone()[0],
                          "days_credit_range": c.execute("SELECT min(days_credit), max(days_credit) FROM hc.bureau").fetchone()}
        for start, (ref, measures) in CASES.items():
            r = pd.read_csv(OUT / "references" / f"{ref}.csv.gz")
            for i, sql in enumerate(approved(start)):
                cur = c.execute(AUTH.executable(sql))
                df = pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
                res[f"{start}#{i}"] = {"sql": sql, "rows": len(df), "vs_reference": F.compare(df, r, "sk_id_curr", measures)}
        g = pd.read_csv(OUT / "references" / "e1_3.csv.gz")
        res["e1_3_reference"] = g.to_dict("records")
finally:
    db.close()
(OUT / "withheld_check.json").write_text(json.dumps(res, indent=1, default=str))
print(json.dumps(res, indent=1, default=str)[:6000])
