"""M23 product completion: definition construction, operator coverage in practice, and consultation workflows.

Development cases come from the Phase E traces (evaluation/experiments/m22_4/e_run/out). A passing replay of those is NOT evidence of generalization; every numeric claim here is
checked against an independent pandas oracle written in this file (no code shared with compile.py or verify.py)."""
import copy
import json
import math

import numpy as np
import pandas as pd
import psycopg
import pytest

from nl2sql.consultant import canonical as N
from nl2sql.consultant import compile as K
from nl2sql.consultant import consultant as C
from nl2sql.consultant import requirements as R
from nl2sql.consultant import routing
from nl2sql.consultant import verify as V
from nl2sql.consultant.data import LendingDB
from nl2sql.qa.session import CLARIFY, REJECTED
from tests.test_m22 import ask, col, make, plan

CASH_KNOWN = "name_contract_type = 'Cash loans' AND target IS NOT NULL"
REPLY = {"action": "reply", "facts": [], "topics": [], "to_test": [], "compare": []}


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("m23"), applicants=300, unlabeled=30) as d:
        yield d


@pytest.fixture(scope="module")
def raw(db):
    with psycopg.connect(db.admin_dsn) as c:
        def df(q):
            cur = c.execute(q)
            out = pd.DataFrame(cur.fetchall(), columns=[x.name for x in cur.description])
            for k in out.columns:
                if out[k].dtype == object and out[k].dropna().map(lambda v: type(v).__name__ == "Decimal").all() and out[k].notna().any():
                    out[k] = out[k].astype(float)
            return out
        return {"app": df("SELECT * FROM hc.application"), "bureau": df("SELECT * FROM hc.bureau")}


def oracle_open_count(raw, lo, hi):
    a = raw["app"]
    pop = a[(a.name_contract_type == "Cash loans") & a.target.notna()]
    b = raw["bureau"]
    b = b[b.sk_id_curr.isin(pop.sk_id_curr) & (b.credit_active != "Closed") & b.days_credit.between(lo, hi)]
    n = b.groupby("sk_id_curr").sk_id_bureau.count()
    return {int(k): int(n.get(k, 0)) for k in pop.sk_id_curr}


def delivered(c):
    ds = c.ws.get("dataset")
    return pd.DataFrame(ds["rows"], columns=ds["columns"])


# Phase E E3-3 / E3-6 / E1-1: the model's own (correct) column, in the shape that missed the operators
PHASE_E_COUNT = {"name": "n_bureau_credits_opened_90d", "definition": "number of bureau credits opened in the 90 days before the application, not closed; 0 if none",
                 "sources": ["hc.bureau.sk_id_curr", "hc.bureau.days_credit", "hc.bureau.credit_active"], "aggregation": "count", "when_no_rows": "zero", "combine": "none",
                 "divide_by": None, "rounding": "none", "window": None,
                 "filters": [{"column": "hc.bureau.days_credit", "op": ">=", "values": ["-90"]}, {"column": "hc.bureau.days_credit", "op": "<", "values": ["0"]},
                             {"column": "hc.bureau.credit_active", "op": "!=", "values": ["Closed"]}]}
E11 = "For every cash-loan applicant whose outcome is known, I need how many of their bureau credits were opened in the 90 days before the application, not counting closed ones. Applicants with no such credit should show 0."


def e11_plan(**over):
    return plan(title="Recent open bureau credits", approach_type="descriptive", target="", population="Cash-loan applicants with a known outcome",
                population_filter=CASH_KNOWN, columns=[copy.deepcopy(PHASE_E_COUNT)], **over)


def item(quote, elements, verdict="implemented", binds=(), kind="column", message=0):
    return {"id": "new", "message": message, "quote": quote, "kind": kind, "mandatory": True, "state": "active", "ended_by": "", "elements": list(elements),
            "plan_does": "as asked", "binds": list(binds), "verdict": verdict}


# ------------------------------------------------------------------ A/B: canonical form
def test_the_phase_e_count_is_written_in_the_operators_shape_without_changing_its_meaning(db):
    c, _ = make(db, db.pgdata.parent / "w-canon")
    notes = []
    checked, problems = C.check_plan(e11_plan(), c.disc, notes=notes)
    assert not problems
    col_ = checked["columns"][0]
    assert col_["sources"] == ["hc.bureau.sk_id_bureau"]
    # M23-R2: days_credit is double precision, so "days_credit < 0" (keeps -0.5) is not the inclusive bound -1 of a window: the period stays as written
    assert col_["window"] is None and col_["filters"] == PHASE_E_COUNT["filters"]
    assert len(notes) == 1 and "a count of its records" in notes[0]
    assert K.unsupported(checked, c.disc) == []                                     # Phase E: "the way its source columns are combined is not declared"


def test_the_canonical_count_equals_the_independent_oracle_end_to_end(db, raw, tmp_path):
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": e11_plan()})
    s.checks.append([item("how many of their bureau credits were opened in the 90 days before the application, not counting closed ones",
                          ["column:n_bureau_credits_opened_90d"], binds=[{"column": "n_bureau_credits_opened_90d", "field": "window_days", "value": "90",
                                                                         "condition_column": "hc.bureau.credit_active", "op": "!="}])])
    c.send(E11)
    assert "Written in the standard form" in c.ws.messages[-1]["text"] and "reviewed operators" in c.ws.messages[-1]["text"]
    assert R.open_mandatory(c.ws.requirements["items"]) == []                       # Phase E: a false "uses all history on file"
    calls = len(s.seen)
    assert c.generate_sql()["action"] == "extract" and len(s.seen) == calls         # no model wrote SQL
    assert c.ws.get("sql")["computation"] == "reviewed_operators"
    assert c.approve(c.run().run_id)["action"] == "published"
    df = delivered(c)
    want = oracle_open_count(raw, -90, -1)
    assert dict(zip(df.sk_id_curr.astype(int), df.n_bureau_credits_opened_90d.astype(int))) == want


@pytest.mark.parametrize("table,column,filters", [
    ("hc.bureau", "days_credit", [(">=", "-365")]),
    ("hc.bureau", "days_credit", [(">", "-91"), ("<=", "-1")]),
    ("hc.bureau", "days_credit", [(">=", "-90"), ("<=", "-1")]),
    ("hc.bureau", "days_credit", [(">=", "-90"), ("<", "-30")]),
    ("hc.bureau_balance", "months_balance", [(">", "-7"), ("<", "0")]),
    ("hc.bureau_balance", "months_balance", [(">=", "-6")]),
])
def test_a_period_written_as_conditions_is_kept_exactly(db, table, column, filters):
    """M23-R3 (was: documented periods became windows): no filter becomes a window; the literals, operators and inclusivity are kept as written."""
    c, _ = make(db, db.pgdata.parent / "w-win")
    flt = [{"column": f"{table}.{column}", "op": op, "values": [v]} for op, v in filters]
    col_ = {"name": "x", "sources": [f"{table}.{column}"], "aggregation": "count", "window": None, "filters": copy.deepcopy(flt)}
    out, notes = N.column(col_, c.disc, "hc.application")
    assert out["window"] is None and out["filters"] == flt and notes == []


def test_a_measure_keeps_its_one_measured_column(db):
    """M23-R1 (was: a filter column was dropped from a sum's sources). A filter column may be the measured operand, so only keys are removed from a sum; a
    count of records drops columns every counted record must have."""
    c, _ = make(db, db.pgdata.parent / "w-src")
    col_ = {"name": "s", "sources": ["hc.bureau.amt_credit_sum", "hc.bureau.credit_active"], "aggregation": "sum", "combine": "none", "window": None,
            "filters": [{"column": "hc.bureau.credit_active", "op": "=", "values": ["Active"]}]}
    assert N.sources_reduced(col_, c.disc, "hc.application") is None                 # two possible operands: kept as written
    keyed = {**col_, "sources": ["hc.bureau.amt_credit_sum", "hc.bureau.sk_id_curr"]}
    assert N.sources_reduced(keyed, c.disc, "hc.application") is None                # M23-R2: a key may be measured too; no operand is chosen
    count = {**col_, "aggregation": "count"}
    assert N.sources_reduced(count, c.disc, "hc.application") is None                # amt_credit_sum is not filtered: it may be what is counted (non-empty values)
    count = {**col_, "aggregation": "count", "sources": ["hc.bureau.sk_id_curr", "hc.bureau.credit_active"]}
    assert N.sources_reduced(count, c.disc, "hc.application")[0]["sources"] == ["hc.bureau.sk_id_bureau"]
    assert N.sources_reduced(count, c.disc, "hc.bureau") is None                     # counted directly over bureau, sk_id_curr may be empty


# ------------------------------------------------------------------ A: established contradictions versus uncertain checker objections
def test_a_period_written_as_conditions_is_not_a_contradiction_but_a_different_period_is():
    p = e11_plan()
    bind = {"column": "n_bureau_credits_opened_90d", "field": "window_days", "value": "90", "condition_column": "", "op": ""}
    assert R.contradictions([bind], p) == []
    assert R.contradictions([{**bind, "value": "365"}], p) == ["you asked for the last 365 days; n_bureau_credits_opened_90d uses records from -90 to -1"]


def test_a_malformed_record_condition_or_one_met_by_the_population_establishes_nothing():
    share = plan(grain="group", group_by=["code_gender"], unit_table="hc.application", target="", population_filter="target IS NOT NULL",
                 columns=[col("code_gender", "gender", "hc.application.code_gender"), col("default_share", "share defaulted", "hc.application.target", aggregation="share")])
    phase_e = {"column": "default_share", "field": "record_condition", "value": "target = 1", "condition_column": "target", "op": "in"}       # recorded in E3-4
    assert R.contradictions([phase_e], share) == []
    assert R.contradictions([{**phase_e, "value": "1", "op": "="}], share) == []                                   # the share's own definition
    assert R.contradictions([{**phase_e, "condition_column": "hc.application.target", "op": "not_null", "value": ""}], share) == []
    pop = {"column": "default_share", "field": "record_condition", "value": "Cash loans", "condition_column": "name_contract_type", "op": "="}
    assert R.contradictions([pop], {**share, "population_filter": "target IS NOT NULL AND name_contract_type = 'Cash loans'"}) == []
    assert R.contradictions([pop], share)                                                                          # really missing: still established


def test_a_checker_doubt_about_parts_the_plan_has_is_shown_but_does_not_block(db, tmp_path):
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": e11_plan()})
    s.checks.append([item("not counting closed ones", ["column:n_bureau_credits_opened_90d"], verdict="not_implemented")])
    c.send(E11)
    items = c.ws.requirements["items"]
    assert [r["status"] for r in items] == ["to_confirm"] and R.open_mandatory(items) == []
    assert "please confirm" in c.ws.messages[-1]["text"]
    assert c.generate_sql()["action"] == "extract"
    assert any("Please confirm before approving" in m["text"] for m in c.ws.messages[-4:])


def test_a_missing_part_still_blocks(db, tmp_path):
    """M24 (B3): a part that only the checker names (it is not in the plan) is the checker's reading of the user's words: shown to confirm, not blocking.
    A part that implemented a request and was then REMOVED stays established (tests/test_m22_requirements.py)."""
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": e11_plan()})
    s.checks.append([item("Also add their annuity", ["column:annuity"], verdict="implemented")])
    c.send(E11 + " Also add their annuity.")
    assert [r["status"] for r in c.ws.requirements["items"]] == ["to_confirm"]
    assert "annuity" in c.ws.requirements["items"][0]["plan_does"]
    assert c.generate_sql()["action"] == "extract"
    assert any("Please confirm before approving" in m["text"] for m in c.ws.messages[-4:])


# ------------------------------------------------------------------ A/B: rounding (small operator extension) and its detection
E14 = ("Give me each cash-loan applicant's age in whole years at application — convert the stored days using 365.25 days per year — and their total bureau "
       "credit amount in the last year; leave the amount empty if they have no bureau credit in that year.")


def age_plan(rounding):
    return plan(title="Age", approach_type="descriptive", target="", population="Cash-loan applicants", population_filter="name_contract_type = 'Cash loans'",
                include_unknown_outcomes=True, columns=[col("age_years", "age in whole years", "hc.application.days_birth", aggregation="none", divide_by=365.25,
                                                            rounding=rounding)])


def test_whole_years_without_rounding_is_an_established_gap_before_any_build(db, tmp_path):
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": age_plan("none")})
    s.checks.append([item("age in whole years at application", ["column:age_years"])])                           # Phase E: the checker said implemented
    s.actions += [REPLY, REPLY]
    c.send(E14)
    r = c.ws.requirements["items"][0]
    assert r["status"] == "unresolved" and "without saying how to round" in r["plan_does"]       # M23-R3: "whole years" does not say floor or nearest
    assert c.generate_sql()["action"] == "incomplete"


def _exact(x, rounding):
    from decimal import ROUND_FLOOR, Decimal
    d = Decimal.from_float(float(x)) + (Decimal("0.5") if rounding == "nearest" else 0)
    return float(d.to_integral_value(rounding=ROUND_FLOOR))


@pytest.mark.parametrize("rounding,said", [("down", "age in years at application, rounded down (floor)"), ("nearest", "age rounded to the nearest whole year")])
def test_rounded_age_equals_the_independent_oracle(db, raw, tmp_path, rounding, said):
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": age_plan(rounding)})
    s.checks.append([item(said, ["column:age_years"])])
    c.send(E14.replace("age in whole years at application", said))
    assert R.open_mandatory(c.ws.requirements["items"]) == []
    assert c.generate_sql()["action"] == "extract" and c.ws.get("sql")["computation"] == "reviewed_operators"
    assert c.approve(c.run().run_id)["action"] == "published"
    df = delivered(c)
    a = raw["app"][raw["app"].name_contract_type == "Cash loans"]
    want = {int(k): _exact(-float(v) / 365.25, rounding) for k, v in zip(a.sk_id_curr, a.days_birth)}      # exact decimal reference of the double value
    got = dict(zip(df.sk_id_curr.astype(int), df.age_years.astype(float)))
    assert got.keys() == want.keys() and all(math.isclose(got[k], want[k]) for k in want)


def test_rounding_an_aggregated_figure_is_an_honest_limitation(db):
    c, _ = make(db, db.pgdata.parent / "w-round")
    p = plan(columns=[col("avg_amt", "average bureau amount", "hc.bureau.amt_credit_sum", aggregation="mean", when_no_rows="null", rounding="nearest")])
    checked, problems = C.check_plan(p, c.disc)
    assert not problems and any("rounding is applied only" in w for w in K.unsupported(checked, c.disc))
    assert "follow-up question" in K.suggestion(K.unsupported(checked, c.disc)[0])


def test_unrounded_model_sql_for_a_rounded_definition_is_withheld(db, tmp_path):
    c, s = make(db, tmp_path)                                                       # governed model-SQL mode: verification against the definition
    s.actions.append({"action": "plan", "plan": age_plan("down")})
    said = "age in years at application, rounded down (floor)"                     # M23-R3: floor is named; "whole years" alone now asks
    s.checks.append([item(said, ["column:age_years"])])
    c.send(E14.replace("age in whole years at application", said))
    s.sql.append("SELECT sk_id_curr, -days_birth / 365.25 AS age_years FROM hc.application WHERE name_contract_type = 'Cash loans'")
    assert c.generate_sql()["action"] == "extract"
    assert c.approve(c.run().run_id)["action"] in ("unverified", "withheld", "failed")


# ------------------------------------------------------------------ B: unsupported definitions stop before costly execution
def test_a_two_relation_formula_stops_with_a_supported_alternative(db, tmp_path):
    p = plan(population_filter="target IS NOT NULL", columns=[
        col("bureau_total", "total bureau credit", "hc.bureau.amt_credit_sum", aggregation="sum", when_no_rows="zero"),
        col("credit_difference", "bureau total minus current loan", "hc.bureau.amt_credit_sum", "hc.application.amt_credit", aggregation="sum", combine="difference",
            when_no_rows="zero")])
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": p})
    c.send("compare the total credit they hold at the bureau with their current loan amount")
    assert "deliver each part as its own column" in c.ws.messages[-1]["text"]
    calls = len(s.seen)
    assert c.generate_sql()["action"] == "unsupported_definition" and len(s.seen) == calls and c.run() is None


# ------------------------------------------------------------------ C: consultation workflows
def test_a_validation_question_is_answered_as_guidance_even_when_the_model_routes_it_to_the_engine(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append(ask("How should I validate a model trained on this?", "all_data"))                         # Phase E E3-6: sent to the query engine
    out = c.send("How should I validate a model trained on this?")
    assert out["action"] == "question" and c.lookup_run() is None and not s.sql
    assert any("guidance" in d["what"] for d in c.ws.decisions)


def test_a_restore_request_with_nothing_delivered_says_so_and_why(db, tmp_path):
    c, s = make(db, tmp_path, operators=True)
    c.last_withheld = {"failed": [], "unestablished": ["feature_values"], "checks": []}
    s.actions.append(ask("Bring back my first dataset.", "all_data"))                                            # Phase E: became a source query
    c.send("Bring back my first dataset.")
    text = c.ws.messages[-1]["text"]
    assert "not received a dataset" in text and "withheld" in text and c.lookup_run() is None


def test_a_new_request_releases_a_pending_clarification(db, tmp_path):
    c, s = make(db, tmp_path)
    s.sql.append("SELECT count(*) FROM hc.application")
    run = c.qa.ask("How many applicants have a recent credit but none in the year before?")
    run.state = CLARIFY                                                             # the engine is waiting for a clarification of this lookup
    c.ws.put("lookup", {"run_id": run.run_id, "sql": "", "question": "q", "result": None, "doubt": ""})
    assert c.pending() is run
    s.actions.append({"action": "guide", "topics": ["validation"]})
    c.send("How should I validate a model trained on this?")                                                      # Phase E: taken as the clarification's answer
    assert run.state == REJECTED and c.pending() is None
    assert any("set aside" in d["what"] for d in c.ws.decisions)


def test_a_restore_request_misrouted_as_a_question_brings_the_delivery_back(db, tmp_path):
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": e11_plan()})
    c.send(E11)
    c.generate_sql()
    assert c.approve(c.run().run_id)["action"] == "published"
    first = c.ws.deliveries[0]["id"]
    s.actions.append({"action": "revise", "changes": {**{k: None for k in ("title", "population", "population_filter", "target", "grain", "unit_table", "group_by",
                                                                           "temporal", "approach_type", "include_unknown_outcomes")},
                                                      "change_columns": [], "add_columns": [col("n_all", "all bureau credits", "hc.bureau.sk_id_bureau", aggregation="count",
                                                                                               when_no_rows="zero")], "remove_columns": []}})
    c.send("Also add the count of all bureau credits.")
    c.generate_sql()
    assert c.approve(c.run().run_id)["action"] == "published" and len(c.ws.deliveries) == 2
    s.actions.append(ask("Bring back my first dataset.", "all_data"))
    c.send("Bring back my first dataset.")
    assert c._current_delivery()["id"] == first and c.lookup_run() is None


def test_discovery_options_carry_methods_validation_and_trade_offs(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "recommend", "objective": "understand repayment", "objective_changed": False, "recommended": 0, "options": [
        {"approach_type": "classification", "feasibility": "feasible", "columns": ["hc.application.amt_income_total"], "needs_outcome": True},
        {"approach_type": "segmentation", "feasibility": "feasible", "columns": ["hc.application.amt_credit"], "needs_outcome": False},
        {"approach_type": "regression", "feasibility": "unsupported", "columns": [], "needs_outcome": True}]})
    c.send("We keep losing money on cash loans. What could we look at, and how would we approach it?")
    text = c.ws.messages[-1]["text"]
    assert text.count("Methods:") == 2 and text.count("How to check it:") == 2 and text.count("Trade-offs:") == 3
    assert "Needs a known outcome" in text and "not supported by this data" in text


def test_a_withheld_result_says_what_to_do(db, tmp_path):
    band = col("age_band", "age band", "hc.application.days_birth", aggregation="other")
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": plan(columns=[band])})
    c.send("build")
    s.sql.append("SELECT sk_id_curr, target, CASE WHEN days_birth > -12000 THEN 'young' ELSE 'older' END AS age_band FROM hc.application a "
                 "WHERE a.name_contract_type = 'Cash loans' AND a.target IS NOT NULL")
    c.use_model_sql()
    assert c.approve(c.run().run_id)["action"] == "unverified"
    text = c.ws.messages[-1]["text"]
    assert "What you can do" in text and "plan is unchanged" in text


def test_routing_patterns_do_not_capture_data_questions():
    for q in ("How many applicants have a recent credit but none in the year before?", "What share defaulted?", "Which credit type has the most defaults?",
              "Go back to plan version 2.", "How many rows have a recent credit?"):
        assert routing.advice_topics(q) == [] and routing.restore_which(q) is None, q
    assert routing.advice_topics("Applicants with more bureau credits seem to default less. Does that mean bureau credit protects against default?") == ["association_vs_cause"]
    assert routing.restore_which("Go back to my first dataset.")["which"] == "first"
