"""M25 (P1) evidence: typed interval and strictness semantics in the requirement gate. Deterministic: the checker's reply is scripted as the typed binds it would return, the
plan's column is written with exact filters, and the real `requirements.reconcile` decides. No model, no database.

A period is an interval on ONE time column with exact bounds (Decimal), explicit inclusivity, a unit and the application as reference. What the user said is compared with
what the plan states; when equivalence cannot be established the result is refusal, never a guess. Each case records the requirement's final status:
  resolved: the plan states what the user said;   to_confirm: the user did not say something the plan fixes (shown, not blocking);
  unresolved: the plan states something other than what the user said (established, blocks).

Run from an application export, so the same script measures any build:
    PYTHONPATH=. python evaluation/experiments/m25/intervals.py OUT.json"""
from __future__ import annotations

import json
import sys

from nl2sql.consultant import requirements as R

DAYS = "hc.bureau.days_credit"
UPDATE = "hc.bureau.days_credit_update"
AMOUNT = "hc.bureau.amt_credit_sum"


def flt(column, op, value):
    return {"column": column, "op": op, "values": [value]}


def column(name="n_credits", filters=(), window=None, aggregation="count"):
    return {"name": name, "definition": "number of bureau credits", "sources": ["hc.bureau.sk_id_bureau"], "aggregation": aggregation, "when_no_rows": "zero",
            "combine": "none", "filters": list(filters), "window": window, "divide_by": None, "rounding": "none"}


def plan_of(c, flt_text=""):
    return {"title": "t", "grain": "applicant", "unit_table": "hc.application", "population": "All applicants", "population_filter": flt_text, "group_by": [], "target": "",
            "approach_type": "descriptive", "columns": [c]}


def bind(field, value, col="n_credits", condition_column="", op=""):
    return {"column": col, "field": field, "value": value, "condition_column": condition_column, "op": op}


def item(quote, binds, message=0, elements=("column:n_credits",), verdict="implemented"):
    return {"id": "new", "message": message, "quote": quote, "kind": "column", "mandatory": True, "state": "active", "ended_by": "", "elements": list(elements),
            "plan_does": "as asked", "binds": binds, "verdict": verdict}


def status(said, plan, *items):
    out = R.reconcile([], list(items), dict(enumerate(said)), plan)
    return [r["status"] for r in out if r["kind"] == "column"], [r["plan_does"] for r in out if r["kind"] == "column" and r["status"] != "resolved"]


def both(a, b, quote_a="", quote_b=""):
    return [bind("window_days", a), bind("window_days", b)]


INCLUSIVE = [flt(DAYS, ">=", "-365"), flt(DAYS, "<=", "-180")]
Q_BOTH = "Between 365 and 180 days before the application, both ends included."

CASES = {
    # ---- two values are the two ends of ONE interval (the A10 mechanism)
    "two_ends_stated_inclusive_plan_inclusive": (lambda: status([Q_BOTH], plan_of(column(filters=INCLUSIVE)), item(Q_BOTH, both("365", "180"))), "resolved"),
    "two_ends_no_words_plan_inclusive": (lambda: status(["Between 365 and 180 days before the application."], plan_of(column(filters=INCLUSIVE)),
                                                         item("Between 365 and 180 days before the application.", both("365", "180"))), "resolved"),
    "two_ends_stated_in_separate_sentences": (lambda: status(["From 365 days before the application.", "To 180 days before it, both ends included."], plan_of(column(filters=INCLUSIVE)),
                                                              item("From 365 days before the application.", [bind("window_days", "365")]),
                                                              item("To 180 days before it, both ends included.", [bind("window_days", "180")], message=1)), "resolved"),
    "same_interval_as_window_and_filters": (lambda: status(["Between 365 and 1 days before the application."], plan_of(column(window={"column": DAYS, "last": 365, "include_application": False})),
                                                           item("Between 365 and 1 days before the application.", both("365", "1"))), "resolved"),
    # ---- strict versus inclusive endpoints
    "user_says_inclusive_plan_strict": (lambda: status([Q_BOTH], plan_of(column(filters=[flt(DAYS, ">", "-365"), flt(DAYS, "<", "-180")])), item(Q_BOTH, both("365", "180"))), "unresolved"),
    "user_says_exclusive_plan_inclusive": (lambda: status(["Between 365 and 180 days before the application, both ends excluded."], plan_of(column(filters=INCLUSIVE)),
                                                           item("Between 365 and 180 days before the application, both ends excluded.", both("365", "180"))), "unresolved"),
    "user_silent_plan_strict_end": (lambda: status(["Between 365 and 180 days before the application."], plan_of(column(filters=[flt(DAYS, ">=", "-365"), flt(DAYS, "<", "-180")])),
                                                    item("Between 365 and 180 days before the application.", both("365", "180"))), "to_confirm"),
    # ---- fractional boundaries are exact numbers
    "fractional_end_equal": (lambda: status(["Between 365 and 180.5 days before the application, both ends included."], plan_of(column(filters=[flt(DAYS, ">=", "-365"), flt(DAYS, "<=", "-180.5")])),
                                            item("Between 365 and 180.5 days before the application, both ends included.", both("365", "180.5"))), "resolved"),
    "fractional_end_differs_in_the_last_digit": (lambda: status(["Between 365 and 180.5 days before the application, both ends included."],
                                                                plan_of(column(filters=[flt(DAYS, ">=", "-365"), flt(DAYS, "<=", "-180.50000000000000001")])),
                                                                item("Between 365 and 180.5 days before the application, both ends included.", both("365", "180.5"))), "unresolved"),
    # ---- a bound is missing
    "upper_bound_missing": (lambda: status([Q_BOTH], plan_of(column(filters=[flt(DAYS, ">=", "-365")])), item(Q_BOTH, both("365", "180"))), "unresolved"),
    "lower_bound_missing": (lambda: status([Q_BOTH], plan_of(column(filters=[flt(DAYS, "<=", "-180")])), item(Q_BOTH, both("365", "180"))), "unresolved"),
    # ---- distinct temporal fields: one period is on one time column
    "two_time_columns_cannot_be_one_interval": (lambda: status([Q_BOTH], plan_of(column(filters=[flt(DAYS, ">=", "-365"), flt(UPDATE, "<=", "-180")])), item(Q_BOTH, both("365", "180"))), "unresolved"),
    # ---- contradictions are refused
    "three_period_values_for_one_column": (lambda: status(["Between 365 and 180 days before the application, and the last 90 days."], plan_of(column(filters=INCLUSIVE)),
                                                           item("Between 365 and 180 days before the application, and the last 90 days.", [bind("window_days", "365"), bind("window_days", "180"), bind("window_days", "90")])), "unresolved"),
    "wrong_end": (lambda: status(["Between 365 and 90 days before the application, both ends included."], plan_of(column(filters=INCLUSIVE)),
                                 item("Between 365 and 90 days before the application, both ends included.", both("365", "90"))), "unresolved"),
    # ---- a clear clarification updates the requirement: the words it replaces stop deciding
    "clarification_replaces_the_earlier_period": (lambda: status(["Count the bureau credits in the last 90 days.", "Actually, between 365 and 180 days before the application, both ends included."],
                                                                 plan_of(column(filters=INCLUSIVE)),
                                                                 item("Count the bureau credits in the last 90 days.", [bind("window_days", "90")]),
                                                                 item("Actually, between 365 and 180 days before the application, both ends included.", both("365", "180"), message=1)), "resolved"),
    "earlier_period_still_decides_without_a_clarification": (lambda: status(["Count the bureau credits in the last 90 days."], plan_of(column(filters=INCLUSIVE)),
                                                                            item("Count the bureau credits in the last 90 days.", [bind("window_days", "90")])), "unresolved"),
    # ---- the single trailing window keeps working
    "single_window_correct": (lambda: status(["Count the credits in the last 90 days."], plan_of(column(window={"column": DAYS, "last": 90, "include_application": False})),
                                              item("Count the credits in the last 90 days.", [bind("window_days", "90")])), "resolved"),
    "single_window_wrong": (lambda: status(["Count the credits in the last 90 days."], plan_of(column(window={"column": DAYS, "last": 365, "include_application": False})),
                                            item("Count the credits in the last 90 days.", [bind("window_days", "90")])), "unresolved"),
    # ---- strict versus inclusive comparison values, from the user's own words (the checker's operator does not decide)
    "above_1000_plan_strict": (lambda: status(["Only credits above 1000."], plan_of(column(filters=[flt(AMOUNT, ">", "1000")])),
                                              item("Only credits above 1000.", [bind("record_condition", "1000", condition_column=AMOUNT, op=">")])), "resolved"),
    "above_1000_plan_inclusive": (lambda: status(["Only credits above 1000."], plan_of(column(filters=[flt(AMOUNT, ">=", "1000")])),
                                                 item("Only credits above 1000.", [bind("record_condition", "1000", condition_column=AMOUNT, op=">")])), "unresolved"),
    "above_1000_checker_wrote_inclusive_plan_strict": (lambda: status(["Only credits above 1000."], plan_of(column(filters=[flt(AMOUNT, ">", "1000")])),
                                                                      item("Only credits above 1000.", [bind("record_condition", "1000", condition_column=AMOUNT, op=">=")])), "resolved"),
    "at_least_1000_plan_strict": (lambda: status(["Only credits of at least 1000."], plan_of(column(filters=[flt(AMOUNT, ">", "1000")])),
                                                 item("Only credits of at least 1000.", [bind("record_condition", "1000", condition_column=AMOUNT, op=">=")])), "unresolved"),
    "at_least_1000_plan_inclusive": (lambda: status(["Only credits of at least 1000."], plan_of(column(filters=[flt(AMOUNT, ">=", "1000")])),
                                                    item("Only credits of at least 1000.", [bind("record_condition", "1000", condition_column=AMOUNT, op=">=")])), "resolved"),
    "1000_or_more_plan_inclusive": (lambda: status(["Only credits of 1000 or more."], plan_of(column(filters=[flt(AMOUNT, ">=", "1000")])),
                                                   item("Only credits of 1000 or more.", [bind("record_condition", "1000", condition_column=AMOUNT, op=">=")])), "resolved"),
    "strictness_not_stated_plan_either": (lambda: status(["Only credits of 1000."], plan_of(column(filters=[flt(AMOUNT, ">=", "1000")])),
                                                         item("Only credits of 1000.", [bind("record_condition", "1000", condition_column=AMOUNT, op=">=")])), "resolved"),
}


def run():
    out = {}
    for name, (fn, expect) in CASES.items():
        try:
            got, why = fn()
            out[name] = {"status": (got[0] if len(set(got)) == 1 else got) if got else None, "expected": expect, "ok": bool(got) and all(g == expect for g in got), "why": why[:1]}
        except Exception as e:  # noqa: BLE001
            out[name] = {"error": f"{type(e).__name__}: {e}"[:200], "expected": expect, "ok": False}
    return out


if __name__ == "__main__":
    receipt = run()
    json.dump(receipt, open(sys.argv[1], "w"), indent=1)
    bad = [k for k, v in receipt.items() if not v["ok"]]
    print(f"{len(receipt) - len(bad)}/{len(receipt)} as expected" + (f"; different: {', '.join(bad)}" if bad else ""))
