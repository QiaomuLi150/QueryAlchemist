"""The scripted-model scenarios of the release demonstration, as data.

Used by `demo_offline.py` (an interactive offline demonstration for anyone without a model endpoint) and by `tests/test_release_scenarios.py` (a browser-free replay that pins the
expected results). `journeys.py` (real Chromium) carries the same definitions inline for the browser steps.

EVERYTHING HERE IS SCRIPTED. A scripted model replays fixed replies; it shows what the application does with a model's proposal, not how a real model would propose.
The fixture is the synthetic lending database (3,000 labelled + 300 unlabelled applicants); the oracle is plain SQL over it.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.test_m22 import Script, changes, col, need, plan   # noqa: E402

DAYS = "hc.bureau.days_credit"
BASE = dict(approach_type="descriptive", target="", population="All applicants", population_filter="", grain="applicant", unit_table="hc.application", group_by=[])
CONTRACT = {"output_scope": "listed", "unmet": [], "excluded": []}
_OPT = {"what_you_get": "w", "needs_outcome": False, "limitations": []}


def _n_credits(quote: str, days: int, op: str = "<") -> dict:
    return {**col("n_credits", "number of bureau credits, 0 if none", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero",
                  filters=[{"column": DAYS, "op": op, "values": [str(-days)]}]), "basis": {"kind": "requested", "quote": quote}}


def _income(source: str = "hc.application.amt_income_total") -> dict:
    return {**col("income", "applicant income", source, aggregation="none"), "basis": {"kind": "requested", "quote": "the income"}}


# ---- A: supported calculation ------------------------------------------------------------------------------------------------------------------------------------
QUOTE_365 = "the number of bureau credits opened more than 365 days before the application"
PROMPT_A = f"Which of our customers might struggle to repay? Give me, for each applicant, the income and {QUOTE_365}."
ORACLE_365 = ("SELECT a.sk_id_curr, a.amt_income_total, COALESCE(b.n, 0) FROM hc.application a LEFT JOIN (SELECT sk_id_curr, count(*) n FROM hc.bureau WHERE days_credit < -365 "
              "GROUP BY 1) b ON b.sk_id_curr = a.sk_id_curr ORDER BY a.sk_id_curr")

# ---- B: the M26-F recovery journey (wrong period direction + an unsupported column) --------------------------------------------------------------------------------
QUOTE_914 = "the number of bureau credits opened more than 914 days before the application"
PROMPT_B = f"For each applicant, give me the income and {QUOTE_914}."
ORACLE_914 = ("SELECT a.sk_id_curr, a.amt_income_total, COALESCE(b.n, 0) FROM hc.application a LEFT JOIN (SELECT sk_id_curr, count(*) n FROM hc.bureau WHERE days_credit < -914 "
              "GROUP BY 1) b ON b.sk_id_curr = a.sk_id_curr ORDER BY a.sk_id_curr")

# ---- C: limitations -------------------------------------------------------------------------------------------------------------------------------------------------
PROMPT_C1 = "Forecast next quarter's defaults for me."
PROMPT_C2 = f"Give me, for each applicant, the income and {QUOTE_365}."
REVISION_C2 = "The income column should be the applicant's income, not the credit amount."


def preload(name: str) -> tuple[Script, list[str]]:
    """A Script with the model's replies for scenario `name` queued in the order the application will ask for them, and the user's messages to type."""
    s = Script()
    if name == "A":
        s.actions.append({"action": "recommend", "objective": "see who may struggle to repay, with income and bureau history", "objective_changed": False, "reply": "Two ways to look at it.",
                          "recommended": 0, "question": "", "options": [
                              {**_OPT, "title": "Income and bureau-history dataset", "approach_type": "descriptive", "feasibility": "feasible",
                               "columns": ["hc.application.amt_income_total", "hc.bureau.sk_id_bureau"]},
                              {**_OPT, "title": "Forecast next quarter's defaults", "approach_type": "forecasting", "feasibility": "feasible", "columns": ["hc.application.amt_credit"]}]})
        s.actions.append({"action": "plan", "reply": "Here is the plan.", "plan": {**plan(**BASE, columns=[_income(), _n_credits(QUOTE_365, 365)]), **CONTRACT}})
        s.checks.append([need("the income", ["column:income"]), need(QUOTE_365, ["column:n_credits"])])
        return s, [PROMPT_A, "(click: Choose option 1)", "(click: Confirm plan and write the SQL)", "(click: Approve and run)"]
    if name == "B":
        credit = {**col("credit", "credit amount", "hc.application.amt_credit", aggregation="none"), "basis": {"kind": "requested", "quote": "the credit figure"}}     # words nobody wrote
        s.actions.append({"action": "plan", "plan": {**plan(**BASE, columns=[_income(), _n_credits(QUOTE_914, 914, ">"), credit]), **CONTRACT}})
        s.checks.append([need("the income", ["column:income"]), need(QUOTE_914, ["column:n_credits"])])
        return s, [PROMPT_B,
                   "(output decisions: tick 'leave out' for `credit`, Apply my output decisions)",
                   "(Set a column's period: 'farther back than one distance', 914, leave 'this end counts' UNticked; Apply this period)",
                   "(click: Confirm plan and write the SQL, then Approve and run)"]
    if name == "C":
        s.actions.append({"action": "recommend", "objective": "forecast next quarter's defaults", "objective_changed": False, "reply": "I can offer this.", "recommended": 0, "question": "",
                          "options": [{**_OPT, "title": "Forecast next quarter's defaults", "approach_type": "forecasting", "feasibility": "feasible", "columns": ["hc.application.amt_credit"]}]})
        s.actions.append({"action": "plan", "reply": "Here is the plan.", "plan": {**plan(**BASE, columns=[_income("hc.application.amt_credit"), _n_credits(QUOTE_365, 365)]), **CONTRACT}})
        s.checks.append([need("the income", ["column:income"]), need(QUOTE_365, ["column:n_credits"])])
        s.actions.append({"action": "revise", "reply": "Using the applicant's income.", "changes": changes(change_columns=[_income()])})
        s.checks.append([need("the income", ["column:income"]), need(QUOTE_365, ["column:n_credits"])])
        return s, [PROMPT_C1, "(click: New consultation)", PROMPT_C2, "(click: Confirm plan and write the SQL, then Approve and run)", REVISION_C2,
                   "(click: Confirm plan and write the SQL, then Approve and run)"]
    raise ValueError(f"unknown scenario {name!r}: A, B or C")
