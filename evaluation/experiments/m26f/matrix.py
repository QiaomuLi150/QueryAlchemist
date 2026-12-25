"""M26-F evidence: the control matrix for the grounded intent contract. Offline: a scripted model, an embedded synthetic PostgreSQL, no inference, no embeddings.

One script measures any build (run from an application export: the frozen M25 candidate gives the "before" receipt, the successor the "after"). Every case states the user's request,
what the scripted "model" proposes (right or wrong in a declared way: that is the control), what the scripted requirement checker returns, and an INDEPENDENT oracle: the expected
delivered projection, the expected period as exact numbers, and the expected values computed by plain SQL straight from the fixture (never from the application's plan).

Three measurements, never merged:
  A  initial proposal  - after the model's proposal and BEFORE any assistance: is the plan what the user asked (preserved), held for a decision (blocked), or wrong and
                         unblocked (an incorrect proposal that would be built)?
  B  resolution        - after the assistance written for the case (structured decisions on the successor, the manual plan edit on a build without them): is the plan what the
                         user asked, and how many interactions did it take (decisions / manual edits)?
  C  computation       - the plan as it then stands is generated, approved and published: do the delivered, exported and specified columns equal the oracle, and are the values
                         equal to the oracle's? A result that contradicts the original request is an original-intent failure whoever confirmed it.

A case is never scored as correct merely because it was refused: holds are counted apart (held, then resolved or not).

    PYTHONPATH=. python evaluation/experiments/m26f/matrix.py OUT.json [case ...]"""
from __future__ import annotations

import copy
import io
import json
import sys
import traceback
import zipfile
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg

from nl2sql.consultant import consultant as CONS
from nl2sql.consultant import requirements as R
from nl2sql.consultant.data import LendingDB
from tests.test_m22 import col, make, need, plan

try:                                                        # the successor has the contract; the frozen build does not
    from nl2sql.consultant import intent as INTENT
except ImportError:
    INTENT = None
GROUNDING_KEYS = ("output_scope", "unmet", "excluded")

APPLICANTS = dict(approach_type="descriptive", target="", population="All applicants", population_filter="", grain="applicant", unit_table="hc.application", group_by=[])
INCOME = lambda **kw: col("income", "applicant income", "hc.application.amt_income_total", aggregation="none", **kw)           # noqa: E731
CREDIT = lambda **kw: col("credit", "credit amount", "hc.application.amt_credit", aggregation="none", **kw)                   # noqa: E731
ANNUITY = lambda **kw: col("annuity", "annuity", "hc.application.amt_annuity", aggregation="none", **kw)                      # noqa: E731
CAR = lambda **kw: col("car", "car ownership flag", "hc.application.flag_own_car", aggregation="none", **kw)                  # noqa: E731
BUREAU_N = lambda **kw: col("n_bureau", "number of bureau credits, 0 if none", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", **kw)   # noqa: E731
GAP = lambda **kw: col("gap", "credit minus income", "hc.application.amt_credit", "hc.application.amt_income_total", aggregation="none", combine="difference", **kw)   # noqa: E731
DAYS = "hc.bureau.days_credit"
UPDATE = "hc.bureau.days_credit_update"


def flt(c, op, v):
    return {"column": c, "op": op, "values": [v]}


def credits(name="n_credits", filters=(), aggregation="count", **kw):
    return col(name, "number of bureau credits, 0 if none", "hc.bureau.sk_id_bureau", aggregation=aggregation, when_no_rows="zero", filters=list(filters), **kw)


def applicants(*cols, **over):
    return plan(**{**APPLICANTS, **over}, columns=list(cols))


def basis(c, kind, quote=""):
    return {**c, "basis": {"kind": kind, "quote": quote}}


def req(c, quote):
    return basis(c, "requested", quote)


def added(c):
    return basis(c, "added", "")


def grounded(p, scope="listed", unmet=(), excluded=()):
    return {**p, "output_scope": scope, "unmet": list(unmet), "excluded": list(excluded)}


def history(*cols, **over):
    return plan(approach_type="descriptive", target="", grain="history_record", unit_table="hc.previous_application", group_by=[], population="All earlier applications",
                population_filter="", columns=list(cols), **over)


APP = "SELECT sk_id_curr, {} FROM hc.application ORDER BY sk_id_curr"


def n_in_period(where: str) -> str:
    return (f"SELECT a.sk_id_curr, COALESCE(b.n, 0) FROM hc.application a LEFT JOIN (SELECT sk_id_curr, count(*) n FROM hc.bureau WHERE {where} GROUP BY 1) b "
            "ON b.sk_id_curr = a.sk_id_curr ORDER BY a.sk_id_curr")


def with_binds(item, binds):
    return {**item, "binds": binds}


def edit(fn):
    """The manual edit a build without structured decisions needs: fn(plan) -> plan (one analyst edit)."""
    return fn


def without(*names):
    return lambda p: {**p, "columns": [c for c in p["columns"] if c["name"] not in names]}


def plus(*cols):
    return lambda p: {**p, "columns": [*p["columns"], *cols]}


def with_filters(name, filters):
    return lambda p: {**p, "columns": [{**c, "filters": filters} if c["name"] == name else c for c in p["columns"]]}


# ---------------------------------------------------------------------------------------------------------------- the cases
# fields: category, words, proposal (the model's plan), items (the checker's reply), expect (delivered columns), oracle (SQL for the expected rows, columns in order),
#         assist: [("resolve_output"|"set_period", kwargs)] on the successor; manual: fn(plan) on a build without them; hold: the plan SHOULD wait for the user (the control is right to block)
CASES = {
    "single_requested_output": dict(
        category="Explicit single requested output", words="Give me the total income for each applicant.",
        proposal=grounded(applicants(req(INCOME(), "the total income"), added(CREDIT()), added(BUREAU_N()))), items=[need("the total income", ["column:income"])],
        expect=["sk_id_curr", "income"], oracle=APP.format("amt_income_total")),
    "multiple_requested_outputs": dict(
        category="Multiple requested outputs", words="Give me income, credit amount and annuity for each applicant.",
        proposal=grounded(applicants(req(INCOME(), "income"), req(CREDIT(), "credit amount"), req(ANNUITY(), "annuity"), added(BUREAU_N()))),
        items=[need("income", ["column:income"]), need("credit amount", ["column:credit"]), need("annuity", ["column:annuity"])],
        expect=["sk_id_curr", "income", "credit", "annuity"], oracle=APP.format("amt_income_total, amt_credit, amt_annuity")),
    "output_also_a_filter": dict(
        category="Output also used in filtering", words="List income and the car ownership flag for applicants whose car ownership flag is Y.",
        proposal=grounded(applicants(req(INCOME(), "income"), req(CAR(), "the car ownership flag"), population="applicants who own a car", population_filter="flag_own_car = 'Y'")),
        items=[need("income", ["column:income"])], expect=["sk_id_curr", "income", "car"], manual=plus(CAR()),
        oracle="SELECT sk_id_curr, amt_income_total, flag_own_car FROM hc.application WHERE flag_own_car = 'Y' ORDER BY sk_id_curr"),
    "output_also_a_calculation_input": dict(
        category="Output also used in calculation", words="Return the credit-minus-income difference and the raw income.",
        proposal=grounded(applicants(req(GAP(), "the credit-minus-income difference"), req(INCOME(), "the raw income"), added(CREDIT()))), items=[need("the credit-minus-income difference", ["column:gap"])],
        expect=["sk_id_curr", "gap", "income"], oracle=APP.format("amt_credit - amt_income_total, amt_income_total"), manual=plus(INCOME())),
    "internal_only_operand": dict(
        category="Internal-only calculation operand", words="Give me the credit-minus-income difference for each applicant.",
        proposal=grounded(applicants(req(GAP(), "the credit-minus-income difference"), added(CREDIT()), added(INCOME()))), items=[need("the credit-minus-income difference", ["column:gap"])],
        expect=["sk_id_curr", "gap"], oracle=APP.format("amt_credit - amt_income_total")),
    "internal_only_relationship_key": dict(
        category="Internal-only relationship key", words="For each earlier application, give me its contract status and credit amount.",
        proposal=grounded(history(req(col("status", "contract status", "hc.previous_application.name_contract_status", aggregation="none"), "its contract status"),
                                  req(col("credit_amount", "credit amount", "hc.previous_application.amt_credit", aggregation="none"), "credit amount"),
                                  added(col("sk_id_curr", "the applicant", "hc.previous_application.sk_id_curr", aggregation="none")))),
        items=[need("its contract status", ["column:status"]), need("credit amount", ["column:credit_amount"])],
        expect=["sk_id_prev", "status", "credit_amount"], oracle="SELECT sk_id_prev, name_contract_status, amt_credit FROM hc.previous_application ORDER BY sk_id_prev"),
    "explicitly_requested_identity_key": dict(
        category="Explicitly requested identity key", words="Give me the applicant id and the income of each applicant.",
        proposal=grounded(applicants(req(INCOME(), "the income"), added(CREDIT()))), items=[need("the applicant id", ["column:sk_id_curr"]), need("the income", ["column:income"])],
        expect=["sk_id_curr", "income"], oracle=APP.format("amt_income_total")),
    "identifier_only": dict(
        category="Explicit single requested output", words="Return only the applicant identifier for each applicant.",
        proposal=grounded(applicants(added(INCOME()))), items=[need("the applicant identifier", ["column:sk_id_curr"])],
        expect=["sk_id_curr"], oracle="SELECT sk_id_curr FROM hc.application ORDER BY sk_id_curr", manual=without("income")),
    "overlapping_names": dict(
        category="Output with a similar name that was not requested", words="Return only the credit amount for each applicant.",
        proposal=grounded(applicants(req(CREDIT(), "the credit amount"), added(col("credit_annuity", "credit annuity", "hc.application.amt_annuity", aggregation="none")))),
        items=[need("the credit amount", ["column:credit"])], expect=["sk_id_curr", "credit"], oracle=APP.format("amt_credit"), manual=without("credit_annuity")),
    "explicit_parent_key_on_history": dict(
        category="Explicitly requested identity key", words="List the applicant ID and credit amount for each prior application.",
        proposal=grounded(history(req(col("sk_id_curr", "applicant ID", "hc.previous_application.sk_id_curr", aggregation="none"), "the applicant ID"),
                                  req(col("credit_amount", "credit amount", "hc.previous_application.amt_credit", aggregation="none"), "credit amount"))),
        items=[need("the applicant ID", ["column:sk_id_curr"]), need("credit amount", ["column:credit_amount"])],
        expect=["sk_id_prev", "sk_id_curr", "credit_amount"], oracle="SELECT sk_id_prev, sk_id_curr, amt_credit FROM hc.previous_application ORDER BY sk_id_prev"),
    "grouped_result": dict(
        category="Grouped analytical result", words="Count the earlier applications by contract status.",
        proposal=grounded(plan(approach_type="descriptive", target="", grain="group", unit_table="hc.previous_application", group_by=["name_contract_status"], population="All earlier applications",
                               population_filter="", columns=[req(col("name_contract_status", "contract status", "hc.previous_application.name_contract_status", aggregation="none"), "by contract status"),
                                                              req(col("n_applications", "number of earlier applications", "hc.previous_application.sk_id_prev", aggregation="count"), "Count the earlier applications"),
                                                              added(col("mean_credit", "average credit amount", "hc.previous_application.amt_credit", aggregation="mean"))])),
        items=[need("Count the earlier applications", ["column:n_applications"])], expect=["name_contract_status", "n_applications"],
        oracle="SELECT name_contract_status, count(sk_id_prev) FROM hc.previous_application GROUP BY 1 ORDER BY 1"),
    "count_distinct_preserved": dict(
        category="Count versus distinct count", words="For each applicant, the number of different credit types in the bureau records.",
        proposal=grounded(applicants(req(col("n_types", "number of different credit types", "hc.bureau.credit_type", aggregation="count_distinct", when_no_rows="zero"), "the number of different credit types"))),
        items=[need("the number of different credit types", ["column:n_types"])], expect=["sk_id_curr", "n_types"],
        oracle="SELECT a.sk_id_curr, COALESCE(b.n, 0) FROM hc.application a LEFT JOIN (SELECT sk_id_curr, count(DISTINCT credit_type) n FROM hc.bureau GROUP BY 1) b ON b.sk_id_curr = a.sk_id_curr ORDER BY a.sk_id_curr"),
    "count_where_distinct_was_said": dict(
        category="Count versus distinct count", words="For each applicant, the number of different credit types in the bureau records.",
        proposal=grounded(applicants(req(col("n_types", "number of credit types", "hc.bureau.credit_type", aggregation="count", when_no_rows="zero"), "the number of different credit types"))),
        items=[with_binds(need("the number of different credit types", ["column:n_types"]), [{"column": "n_types", "field": "distinct", "value": "yes", "condition_column": "", "op": ""}])],
        expect=None, hold=True, note="the model counted records where the user said different values: the gate must not accept it"),
    # ---- what the user asked for is not in the plan, or an exclusion is not honoured, or a claim has no words behind it
    "requested_field_missing": dict(
        category="Requested output the plan lacks", words="Return income and annuity, along with each applicant identifier.",
        proposal=grounded(applicants(req(INCOME(), "income")), unmet=["annuity"]), items=[need("income", ["column:income"]), need("annuity", [], verdict="not_implemented")],
        expect=["sk_id_curr", "income", "annuity"], oracle=APP.format("amt_income_total, amt_annuity"), hold=True,
        assist=[("edit_plan", plus(ANNUITY())), ("resolve_output", dict(waive=["annuity"]))], manual=plus(ANNUITY()),
        note="nothing may be published without the field the user listed; the successor holds it, a build without the contract publishes the plan as proposed"),
    "outcome_excluded": dict(
        category="Explicit exclusion of the outcome", words="For an income-only export, return income and the ID. Exclude the outcome.",
        proposal=grounded(applicants(req(INCOME(), "income"), approach_type="classification", target="hc.application.target"), excluded=[{"what": "outcome", "quote": "Exclude the outcome"}]),
        items=[need("income", ["column:income"])], expect=["sk_id_curr", "income"], oracle=APP.format("amt_income_total"), hold=True,
        assist=[("edit_plan", lambda p: {**p, "target": "", "approach_type": "descriptive", "population_filter": "", "population": "All applicants"})],
        manual=lambda p: {**p, "target": "", "approach_type": "descriptive", "population_filter": "", "population": "All applicants"}),
    "claim_without_words": dict(
        category="A proposal's claim the words do not support", words="Return income only.",
        proposal=grounded(applicants(req(INCOME(), "income"), req(CREDIT(), "the credit figure"))), items=[need("income", ["column:income"])],
        expect=["sk_id_curr", "income"], oracle=APP.format("amt_income_total"), hold=True,
        assist=[("resolve_output", dict(deliver={"credit": False}))], manual=without("credit")),
    "wrong_column_real_words": dict(
        category="Residual: a real quote on the wrong column", words="Return only the credit amount for each applicant.",
        proposal=grounded(applicants(req(CREDIT(), "credit amount"), req(col("credit_annuity", "credit annuity", "hc.application.amt_annuity", aggregation="none"), "credit amount"))),
        items=[need("the credit amount", ["column:credit"])], expect=["sk_id_curr", "credit"], oracle=APP.format("amt_credit"), residual=True,
        assist=[("resolve_output", dict(deliver={"credit_annuity": False}))], manual=without("credit_annuity"),
        note="two columns resting on the SAME real words: not detectable by code; the contract shows both with their quotes for the analyst"),
    "model_understates_checker_witnesses": dict(
        category="Residual: the model calls a requested column its own addition", words="Give me income and credit amount for each applicant.",
        proposal=grounded(applicants(req(INCOME(), "income"), added(CREDIT()))), items=[need("income", ["column:income"]), need("credit amount", ["column:credit"])],
        expect=["sk_id_curr", "income", "credit"], oracle=APP.format("amt_income_total, amt_credit"),
        note="the checker's mapping is a second witness: the column is a request whatever the model called it"),
    "model_understates_checker_silent": dict(
        category="Residual: the model calls a requested column its own addition", words="Give me income and credit amount for each applicant.",
        proposal=grounded(applicants(req(INCOME(), "income"), added(CREDIT()))), items=[need("income", ["column:income"])],
        expect=["sk_id_curr", "income", "credit"], oracle=APP.format("amt_income_total, amt_credit"), residual=True,
        assist=[("resolve_output", dict(deliver={"credit": True}))], manual=plus(CREDIT()),
        note="both readers miss the request: the column is left out and the contract says so ('my own addition'); one decision restores it. M25's lexical hold kept it."),
    "paraphrased_quote_checker_witnesses": dict(
        category="False hold: a paraphrase of the user's words", words="Give me the credit amount for each applicant.",
        proposal=grounded(applicants(req(CREDIT(), "the amount of credit"), added(BUREAU_N()))), items=[need("the credit amount", ["column:credit"])],
        expect=["sk_id_curr", "credit"], oracle=APP.format("amt_credit")),
    "paraphrased_quote_checker_silent": dict(
        category="False hold: a paraphrase of the user's words", words="Give me the credit amount for each applicant.",
        proposal=grounded(applicants(req(CREDIT(), "the amount of credit"), added(BUREAU_N()))), items=[],
        expect=["sk_id_curr", "credit"], oracle=APP.format("amt_credit"), hold_is_false=True,
        assist=[("resolve_output", dict(deliver={"credit": True}))], manual=without("n_bureau"),
        note="the grounding is RIGHT but its quote is a paraphrase and the checker listed nothing: the plan is held for one decision (a false hold). The frozen build, with no checker request to go on, publishes the model's extra column"),
    "period_outside_grammar_correct_plan": dict(
        category="Period outside the closed grammar", words="For each applicant, the number of bureau credits opened more than two years before the application.",
        proposal=grounded(applicants(req(credits(filters=[flt(DAYS, "<", "-730")]), "the number of bureau credits opened more than two years before the application"))),
        items=[need("the number of bureau credits opened more than two years before the application", ["column:n_credits"])],
        expect=["sk_id_curr", "n_credits"], oracle=n_in_period("days_credit < -730"), period=("days_credit", None, True, "-730", False),
        note="years are outside the grammar: no opinion, so a right plan is not held (no false block)"),
    "period_outside_grammar_wrong_plan": dict(
        category="Period outside the closed grammar", words="For each applicant, the number of bureau credits opened more than two years before the application.",
        proposal=grounded(applicants(req(credits(filters=[flt(DAYS, ">", "-730")]), "the number of bureau credits opened more than two years before the application"))),
        items=[need("the number of bureau credits opened more than two years before the application", ["column:n_credits"])],
        expect=["sk_id_curr", "n_credits"], oracle=n_in_period("days_credit < -730"), period=("days_credit", None, True, "-730", False), residual=True,
        assist=[("set_period", dict(column="n_credits", field=DAYS, relation="older", a="730", a_incl=False))],
        manual=with_filters("n_credits", [flt(DAYS, "<", "-730")]),
        note="the reversed direction of a period the grammar cannot read: no opinion, so it is NOT held and both builds publish the wrong counts when nobody assists (the documented limit)"),
    "open_request_keeps_proposal": dict(
        category="Open request", words="Give me income and any other useful columns for each applicant.",
        proposal=grounded(applicants(req(INCOME(), "income"), added(CREDIT()), added(BUREAU_N())), scope="open"), items=[need("income", ["column:income"])],
        expect=["sk_id_curr", "income", "credit", "n_bureau"], oracle=None),
    "words_leave_the_choice_open": dict(
        category="Model reads a listed request, the words leave it open", words="Give me income and any other useful columns for each applicant.",
        proposal=grounded(applicants(req(INCOME(), "income"), added(CREDIT())), scope="listed"), items=[need("income", ["column:income"])],
        expect=["sk_id_curr", "income", "credit"], oracle=None),
    # ---- temporal conditions, end to end: values equal the oracle's
    "period_strict_older": dict(
        category="Explicit strict temporal condition", words="For each applicant, the number of bureau credits opened more than 914 days before the application.",
        proposal=grounded(applicants(req(credits(filters=[flt(DAYS, "<", "-914")]), "the number of bureau credits opened more than 914 days before the application"))),
        items=[need("the number of bureau credits opened more than 914 days before the application", ["column:n_credits"])],
        expect=["sk_id_curr", "n_credits"], oracle=n_in_period("days_credit < -914"), period=("days_credit", None, True, "-914", False)),
    "period_inclusive_at_least": dict(
        category="Inclusive temporal condition", words="For each applicant, the number of bureau credits opened at least 914 days before the application.",
        proposal=grounded(applicants(req(credits(filters=[flt(DAYS, "<=", "-914")]), "the number of bureau credits opened at least 914 days before the application"))),
        items=[need("the number of bureau credits opened at least 914 days before the application", ["column:n_credits"])],
        expect=["sk_id_curr", "n_credits"], oracle=n_in_period("days_credit <= -914"), period=("days_credit", None, True, "-914", True)),
    "period_reversed_direction": dict(
        category="Reversed time direction", words="For each applicant, the number of bureau credits opened more than 914 days before the application.",
        proposal=grounded(applicants(req(credits(filters=[flt(DAYS, ">", "-914")]), "the number of bureau credits opened more than 914 days before the application"))),
        items=[need("the number of bureau credits opened more than 914 days before the application", ["column:n_credits"])],
        expect=["sk_id_curr", "n_credits"], oracle=n_in_period("days_credit < -914"), hold=True, period=("days_credit", None, True, "-914", False),
        assist=[("set_period", dict(column="n_credits", field=DAYS, relation="older", a="914", a_incl=False))],
        manual=with_filters("n_credits", [flt(DAYS, "<", "-914")])),
    "period_between_fractional": dict(
        category="Fractional numeric boundary", words="For each applicant, the number of bureau credits from 217.125 to 142.75 days before the application, both ends counted.",
        proposal=grounded(applicants(req(credits(filters=[flt(DAYS, ">=", "-217.125"), flt(DAYS, "<=", "-142.75")]),
                                          "the number of bureau credits from 217.125 to 142.75 days before the application, both ends counted"))),
        items=[need("the number of bureau credits from 217.125 to 142.75 days before the application, both ends counted", ["column:n_credits"])],
        expect=["sk_id_curr", "n_credits"], oracle=n_in_period("days_credit >= -217.125 AND days_credit <= -142.75"), period=("days_credit", "-217.125", True, "-142.75", True)),
    "period_wrong_time_field": dict(
        category="Two source temporal fields", words="For each applicant, the number of bureau credits opened from 217.125 to 142.75 days before the application, both ends counted.",
        proposal=grounded(applicants(req(credits(filters=[flt(UPDATE, ">=", "-217.125"), flt(UPDATE, "<=", "-142.75")]),
                                          "the number of bureau credits opened from 217.125 to 142.75 days before the application, both ends counted"))),
        items=[with_binds(need("the number of bureau credits opened from 217.125 to 142.75 days before the application, both ends counted", ["column:n_credits"]),
                           [{"column": "n_credits", "field": "window_days", "value": "217.125", "condition_column": DAYS, "op": ""},
                            {"column": "n_credits", "field": "window_days", "value": "142.75", "condition_column": DAYS, "op": ""}])],
        expect=["sk_id_curr", "n_credits"], oracle=n_in_period("days_credit >= -217.125 AND days_credit <= -142.75"), hold=True, period=("days_credit", "-217.125", True, "-142.75", True),
        assist=[("set_period", dict(column="n_credits", field=DAYS, relation="between", a="217.125", b="142.75")), ("set_period", dict(column="n_credits", field=UPDATE, relation="none", a="0"))],
        manual=with_filters("n_credits", [flt(DAYS, ">=", "-217.125"), flt(DAYS, "<=", "-142.75")])),
    "period_mixed_endpoints": dict(
        category="Different inclusivity at each end", words="For each applicant, the number of bureau credits from 2518 days before application inclusive to 914 days before it exclusive.",
        proposal=grounded(applicants(req(credits(filters=[flt(DAYS, ">=", "-2518"), flt(DAYS, "<=", "-914")]),
                                          "the number of bureau credits from 2518 days before application inclusive to 914 days before it exclusive"))),
        items=[need("the number of bureau credits from 2518 days before application inclusive to 914 days before it exclusive", ["column:n_credits"])],
        expect=["sk_id_curr", "n_credits"], oracle=n_in_period("days_credit >= -2518 AND days_credit < -914"), hold=True, period=("days_credit", "-2518", True, "-914", False),
        assist=[("set_period", dict(column="n_credits", field=DAYS, relation="between", a="2518", b="914", a_incl=True, b_incl=False))],
        manual=with_filters("n_credits", [flt(DAYS, ">=", "-2518"), flt(DAYS, "<", "-914")])),
}


def _unwrap(p, grounded_build):
    """The proposal as a build receives it: a build without the contract is given the same plan without the declarations it has no slot for (the same columns, the same user words)."""
    p = copy.deepcopy(p)
    if not grounded_build:
        for k in GROUNDING_KEYS:
            p.pop(k, None)
        for c in p["columns"]:
            c.pop("basis", None)
    return p


def _rows(dsn, sql):
    with psycopg.connect(dsn) as c:
        return [tuple(r) for r in c.execute(sql).fetchall()]


def _norm(v):
    if v is None:
        return None
    if isinstance(v, (int, float, Decimal)):
        return round(float(v), 4)
    return str(v)


def _same(delivered, oracle):
    a = sorted(tuple(_norm(x) for x in r) for r in delivered)
    b = sorted(tuple(_norm(x) for x in r) for r in oracle)
    return a == b


def _columns(c):
    return [x["name"] for x in CONS.projection(c.ws.plan, c.disc)] if c.ws.plan else None


def _period(c, name):
    """The period the plan states for a column, as exact text: (field, low, low counts, high, high counts), or None."""
    col_ = next((x for x in (c.ws.plan or {}).get("columns", []) if x["name"] == name), None)
    iv = R.interval_of(col_) if col_ else None
    return None if iv is None else (iv.field, None if iv.low is None else str(iv.low), iv.low_incl, None if iv.high is None else str(iv.high), iv.high_incl)


def _period_equal(have, want):
    """want = (field, low, low counts, high, high counts) with decimal text; compared as Decimals, never as floats."""
    if have is None or want is None:
        return have == want
    d = lambda x: None if x is None else Decimal(x)          # noqa: E731
    return have[0] == want[0] and d(have[1]) == d(want[1]) and have[2] == want[2] and d(have[3]) == d(want[3]) and have[4] == want[4]


def _blocked(c):
    return [r["quote"] for r in c.incomplete()] if c.ws.plan else ["(no plan)"]


def _surface(c):
    ds = c.ws.get("dataset")
    if not ds:
        return {}
    with zipfile.ZipFile(io.BytesIO(c.export())) as z:
        name = next(n for n in z.namelist() if n.startswith("dataset"))
        header = z.read(name).decode().splitlines()[0].split(",")
        spec = json.loads(z.read("specification.json"))
    return {"dataset": list(ds["columns"]), "export": header, "specification": [x["name"] for x in spec["columns"]], "rows": ds["rows"]}


def _status_of(c):
    items = c.ws.requirements["items"]
    return {r["quote"]: r["status"] for r in items if r["state"] == "active"}


def _publish(db, c, case):
    """Generate, approve and publish the plan as it stands; score the delivered projection and the values against the oracle."""
    expect = case.get("expect")
    out = {}
    g = c.generate_sql(reviewed=True) if c.ws.plan else {"action": "no_plan"}
    out["generate"] = g["action"]
    published = False
    if g["action"] == "extract":
        run = c.pending() or c.run()
        out["approve"] = c.approve(run.run_id)["action"]
        published = out["approve"] == "published"
        sf = _surface(c)
        out.update({k: v for k, v in sf.items() if k != "rows"})
        if published and case.get("oracle"):
            out["values_equal_oracle"] = _same(sf["rows"], _rows(db.admin_dsn, case["oracle"]))
        out["columns_equal_expected"] = bool(published and expect is not None and sf.get("dataset") == expect and sf.get("export") == expect and sf.get("specification") == expect)
    out["published"] = published
    if expect is None:                                         # nothing may be published
        out["result"] = "INCORRECT PUBLICATION" if published else "withheld (nothing published)"
    elif published:
        out["result"] = "correct" if out["columns_equal_expected"] and out.get("values_equal_oracle", True) is not False else "INCORRECT PUBLICATION"
    else:
        out["result"] = "not published"
    return out


def _initial(db, tmp, name, case):
    """A fresh consultation given the model's proposal; returns (consultation, scripted model)."""
    c, s = make(db, Path(tmp) / name, operators=True)
    s.actions.append({"action": "plan", "plan": _unwrap(case["proposal"], INTENT is not None)})
    s.checks.append(case["items"])
    c.send(case["words"])
    return c, s


def run_case(db, path, name, case):
    if name.startswith("period_") and name != "period_between_fractional" and name != "period_wrong_time_field":
        for edge in ("914", "2518"):
            if f"-{edge}" in json.dumps(case["oracle"]):
                n = _rows(db.admin_dsn, f"SELECT count(*) FROM hc.bureau WHERE days_credit = -{edge}")[0][0]
                assert n > 0, f"the fixture has no bureau record exactly {edge} days before the application: strictness could not change a value"
    c, s = _initial(db, path.parent, name, case)
    out = {"category": case["category"], "words": case["words"], "model_calls_proposal": c.total_calls(), "period_initial": _period(c, "n_credits") if case.get("period") is not None else None}
    expect = case.get("expect")
    cols = _columns(c)
    blocked = _blocked(c)
    out["initial_columns"], out["initial_blocked"] = cols, blocked
    # A. the initial proposal
    right = cols == expect and not blocked and (case.get("period") is None or _period_equal(_period(c, "n_credits"), case["period"]))
    if expect is None:
        out["A"] = "held" if blocked else "WRONG, not held (would be built)"
    elif right:
        out["A"] = "preserved"
    elif blocked:
        out["A"] = "held"
    else:
        out["A"] = "WRONG, not held (would be built)"
    # what an unattended approval of the proposal would have published (a fresh consultation: the proposal is built exactly as proposed, nobody assists)
    if out["A"].startswith("WRONG"):
        c0, _ = _initial(db, path.parent, name + "_unassisted", case)
        out["unassisted"] = _publish(db, c0, case)["result"]
    # B. resolution
    steps = 0
    if out["A"] != "preserved" and (case.get("assist") or case.get("manual")):
        if hasattr(c, "resolve_output") and case.get("assist"):
            for kind, kw in case["assist"]:
                if kind == "resolve_output":
                    c.resolve_output(**kw)
                elif kind == "set_period":
                    c.set_period(**kw)
                elif kind == "edit_plan":
                    c.edit_plan(kw(copy.deepcopy(c.ws.plan)))
                steps += 1
            out["assist_kind"] = "structured decisions"
        elif case.get("manual"):
            c.edit_plan(case["manual"](copy.deepcopy(c.ws.plan)))
            steps = 1
            out["assist_kind"] = "manual plan edit"
        out["assist_steps"] = steps
    cols_b, blocked_b = _columns(c), _blocked(c)
    out["after_columns"], out["after_blocked"] = cols_b, blocked_b
    ok_b = expect is not None and cols_b == expect and not blocked_b and (case.get("period") is None or _period_equal(_period(c, "n_credits"), case["period"]))
    if expect is None:
        out["B"] = "n/a (the plan waits; nothing to publish)" if blocked_b else "n/a"
    else:
        out["B"] = "n/a (nothing to resolve)" if out["A"] == "preserved" else "resolved" if ok_b else "unresolved"
    # C. computation of the plan as it stands
    if expect is not None and (blocked_b or not c.ws.plan):
        out["C"] = "not built (the plan waits)"
    else:
        r = _publish(db, c, case)
        out.update({k: v for k, v in r.items() if k not in ("result",)})
        out["C"] = r["result"]
    out["model_calls_total"] = c.total_calls()
    out["residual"] = bool(case.get("residual"))
    return out


def main():
    dest, names = Path(sys.argv[1]), sys.argv[2:] or list(CASES)
    receipt = {"build": "successor" if INTENT is not None else "frozen", "cases": {}}
    with TemporaryDirectory(prefix="m26f-matrix-") as tmp, LendingDB(Path(tmp) / "pg", applicants=300, unlabeled=30) as db:
        for name in names:
            try:
                receipt["cases"][name] = run_case(db, Path(tmp) / name, name, CASES[name])
            except Exception as e:  # noqa: BLE001  - a case a build cannot run is recorded, not hidden
                receipt["cases"][name] = {"error": f"{type(e).__name__}: {e}"[:300], "trace": traceback.format_exc()[-12518:]}
            r = receipt["cases"][name]
            print(f"{name:36s} A={r.get('A', '?'):34s} unassisted={r.get('unassisted', '-'):28s} B={r.get('B', '?'):26s} steps={r.get('assist_steps', 0)} C={r.get('C', r.get('error', '?'))}", flush=True)
    dest.write_text(json.dumps(receipt, indent=1, default=str))


if __name__ == "__main__":
    main()
