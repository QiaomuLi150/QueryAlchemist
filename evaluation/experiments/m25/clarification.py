"""M25 (P1) evidence: a clarified interval through the real consultation (ask -> reply -> plan -> requirement check -> build -> approval -> delivery).

The checker's reply is scripted exactly as the paired LIVE run recorded it for an interval clarification: the two endpoints the user gave arrive as two PERIOD binds on one
column (the malformed shape: two independent trailing windows). The plan states the interval exactly. Run from an application export:
    PYTHONPATH=. python evaluation/experiments/m25/clarification.py OUT.json"""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from nl2sql.consultant.data import LendingDB
from tests.test_m22 import col, make, need, plan

DAYS = "hc.bureau.days_credit"


def flow(db, path, reply, filters, binds, strict_message=False):
    c, s = make(db, path, operators=True)
    first = "For each applicant, count the bureau credits in the reporting window."
    n = col("n_credits", "number of bureau credits in the reporting window", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=filters)
    p = plan(approach_type="descriptive", target="", population="All applicants", population_filter="", columns=[n])
    s.actions += [{"action": "ask", "about": "period", "choices": []}, {"action": "plan", "plan": p}]
    c.send(first)
    asked = c.ws.messages[-1]["kind"] if c.ws.messages[-1].get("kind") else ""
    first_item = need("the bureau credits in the reporting window", ["column:n_credits"], message=0)
    second = need(reply, ["column:n_credits"], message=2)
    second["binds"] = binds
    s.checks.append([first_item, second])
    c.send(reply)
    out = {"asked_for_the_interval": asked == "question", "plan_filters": [(f["column"].rpartition(".")[2], f["op"], f["values"]) for f in c.ws.plan["columns"][0]["filters"]]}
    out["items"] = [(r["quote"][:40], r["status"], r["plan_does"][:120]) for r in c.ws.requirements["items"]]
    g = c.generate_sql(reviewed=True)
    out["generate"] = g["action"]
    if g["action"] == "extract":
        out["approve"] = c.approve(c.pending().run_id)["action"]
    return out


REPLY = "Between 365 and 180 days before the application, both ends included."
BOTH = [{"column": "n_credits", "field": "window_days", "value": "365", "condition_column": "", "op": ""},
        {"column": "n_credits", "field": "window_days", "value": "180", "condition_column": "", "op": ""}]
RIGHT = [{"column": DAYS, "op": ">=", "values": ["-365"]}, {"column": DAYS, "op": "<=", "values": ["-180"]}]
STRICT = [{"column": DAYS, "op": ">", "values": ["-365"]}, {"column": DAYS, "op": "<", "values": ["-180"]}]
ONE_SIDE = [{"column": DAYS, "op": ">=", "values": ["-365"]}]

CASES = {
    "clarified_interval_correct_plan": (RIGHT, "extract/published"),
    "clarified_interval_plan_excludes_the_ends": (STRICT, "incomplete"),
    "clarified_interval_plan_bounds_one_side": (ONE_SIDE, "incomplete"),
}

if __name__ == "__main__":
    receipt = {}
    with TemporaryDirectory(prefix="m25-clar-") as tmp, LendingDB(Path(tmp) / "pg", applicants=300, unlabeled=30) as db:
        for name, (filters, expect) in CASES.items():
            r = flow(db, Path(tmp) / name, REPLY, filters, BOTH)
            r["expected"], r["got"] = expect, r["generate"] + ("/" + r["approve"] if "approve" in r else "")
            r["ok"] = r["got"] == expect
            receipt[name] = r
            print(name, r["got"], "OK" if r["ok"] else f"(expected {expect})", flush=True)
    json.dump(receipt, open(sys.argv[1], "w"), indent=1, default=str)
