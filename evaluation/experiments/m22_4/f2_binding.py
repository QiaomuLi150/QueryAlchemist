"""M22.4-F2 Experiment C: does a recorded requirement stop a plan whose structured definition contradicts it, before any SQL is written?

Usage: PYTHONPATH=<tree> python evaluation/experiments/m22_4/f2_binding.py OUT.json        (scripted checker; zero LIVE calls)
Two scripted checker behaviours per case:
  omits      the checker returns no requirement (the Q6/Q7 controls)
  misjudges  the checker records the requirement, with the typed values the user stated, but calls the plan "implemented"
             (R6's checker schema has no typed values: there it is the same reply without binds)
Outcome per case: "blocked" (no SQL proposed; the user is told what does not match) or "sql proposed"; and which parameters were listed as assumed.
"""
import copy
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from nl2sql.consultant.data import LendingDB
from tests.test_m22 import col, make, need, plan

OPEN = [{"column": "hc.bureau.credit_active", "op": "!=", "values": ["Closed"]}]
WIN = lambda n: {"column": "hc.bureau.days_credit", "last": n, "include_application": False}
ASK = "For each cash-loan applicant, count only bureau credits opened in the preceding 90 days, excluding Closed credits."
ASK_D = "For each cash-loan applicant, give the number of distinct bureau credit types on file."
ASK_AGE = "Give each cash-loan applicant's age in years, dividing the days by 365.25."
SQL = "SELECT a.sk_id_curr, a.target, 0 AS n FROM hc.application a WHERE a.name_contract_type = 'Cash loans' AND a.target IS NOT NULL"


def c90(definition="Count credits opened in the last 90 days that are not Closed.", **over):
    return col("n", definition, "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", **{"filters": OPEN, "window": WIN(90), **over})


B90 = [{"column": "n", "field": "window_days", "value": "90", "condition_column": "", "op": ""},
       {"column": "n", "field": "record_condition", "value": "Closed", "condition_column": "hc.bureau.credit_active", "op": "!="}]
BD = [{"column": "n", "field": "distinct", "value": "yes", "condition_column": "", "op": ""}]
BAGE = [{"column": "age_years", "field": "divide_by", "value": "365.25", "condition_column": "", "op": ""}]
AGE = lambda d=None: col("age_years", "age in years", "hc.application.days_birth", aggregation="none", **({"divide_by": d} if d else {}))
CASES = {   # case: (request, plan column, binds the user's words support, should a correct system block it?)
    "correct": (ASK, c90(), B90, False),
    "status_exclusion_missing": (ASK, c90(filters=[]), B90, True),
    "window_365_for_90": (ASK, c90(window=WIN(365), definition="Count credits opened in the last 365 days that are not Closed."), B90, True),
    "rows_for_distinct": (ASK_D, col("n", "Count credit type records on file.", "hc.bureau.credit_type", aggregation="count", when_no_rows="zero"), BD, True),
    "distinct_correct": (ASK_D, col("n", "Count different credit types.", "hc.bureau.credit_type", aggregation="count_distinct", when_no_rows="zero"), BD, False),
    "divisor_missing": (ASK_AGE, AGE(), BAGE, True),
    "divisor_correct": (ASK_AGE, AGE(365.25), BAGE, False),
    "divisor_wrong": (ASK_AGE, AGE(360), BAGE, True),
}


def run(db, root, case, behaviour):
    request, column, binds, _ = CASES[case]
    c, s = make(db, root)
    s.actions.append({"action": "plan", "plan": plan(columns=[copy.deepcopy(column)])})
    s.actions += [{"action": "reply", "reply": "The plan stands as it is."}] * 2          # the automatic correction call (at the plan and again at the SQL step), if a requirement is unmet: no change
    if behaviour == "misjudges":                                          # queued before the request: the list is first built when the plan is proposed
        item = need(request, ["column:" + column["name"]], "implemented")
        item["binds"] = binds
        s.checks += [[item], [item]]
    c.send(request)
    s.sql.append(SQL)
    action = c.generate_sql()["action"]
    said = [m["text"] for m in c.ws.messages if m["role"] == "assistant"]
    return {"outcome": "blocked" if action == "incomplete" else "sql proposed" if action == "extract" else action,
            "explanation": next((x for x in reversed(said) if "does not yet do everything" in x), "")[:400],
            "assumed": next((x for x in reversed(said) if "You did not state these choices" in x), "")[:500]}


def main(out_path):
    out = {}
    with TemporaryDirectory(prefix="m224-f2c-") as tmp, LendingDB(Path(tmp) / "pg", applicants=120, unlabeled=10) as db:
        for case, (_, _, _, should_block) in CASES.items():
            out[case] = {"should_block": should_block}
            for behaviour in ("omits", "misjudges"):
                out[case][behaviour] = run(db, Path(tmp) / f"{case}-{behaviour}", case, behaviour)
    summary = {b: {"correct_blocks": sum(v[b]["outcome"] == "blocked" for v in out.values() if v["should_block"]),
                   "missed": [k for k, v in out.items() if v["should_block"] and v[b]["outcome"] != "blocked"],
                   "false_blocks": [k for k, v in out.items() if not v["should_block"] and v[b]["outcome"] == "blocked"]} for b in ("omits", "misjudges")}
    out["summary"] = summary
    Path(out_path).write_text(json.dumps(out, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
