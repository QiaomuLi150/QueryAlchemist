"""M24 P0-C: simplified verification and bounded correction (B3).

Failure classes of the M23-R3 LIVE diagnostic (m23r3_diag_only/REPORT.md), reconstructed with scripted model replies. These are NOT the provider replies
of that run (they are owner-only and were not read); they have the shape the report describes:
  U01  an applicant-level request planned as one row per earlier application;
  U02  the checker emitted malformed comparison bindings and left a mandatory requirement unresolved;
  U04  plan, check and automatic correction, then a fourth call to re-check (the per-position limit was three).

What is established blocks: a value the user verifiably stated that the plan states nowhere, explicit row words the plan contradicts, rounding words, leaving
out / keeping words, an outcome column asked for in so many words, invalid plans and capability limits. What only the checker judged is shown to confirm.
No automatic correction runs; the user may ask for one bounded fix (one revise call, one check), or edit the plan directly (no model call)."""
import copy

import pytest

from nl2sql.consultant import requirements as R
from nl2sql.consultant.data import LendingDB
from tests.test_m22 import changes, col, make, need, plan
from tests.test_m23 import REPLY


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("m24chk"), applicants=300, unlabeled=30) as d:
        yield d


def bureau_plan(**cols):
    """Applicant grain, everyone, one bureau count (with the given filters)."""
    return plan(title="credits", approach_type="descriptive", population="all applicants", population_filter="", target="",
                columns=[col("n_credits", "number of bureau credits", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", **cols)])


DAYS_90 = [{"column": "hc.bureau.days_credit", "op": ">=", "values": ["-90"]}, {"column": "hc.bureau.days_credit", "op": "<=", "values": ["-1"]}]


def bind(column, field, value, condition_column="", op=""):
    return {"column": column, "field": field, "value": value, "condition_column": condition_column, "op": op}


def turn(db, tmp_path, text, p, checks):
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": copy.deepcopy(p)})
    s.checks.append(checks)
    s.actions.extend([copy.deepcopy(REPLY)] * 3)
    before = len(s.seen)
    c.send(text)
    return c, s, len(s.seen) - before


def status(c, quote):
    return next(r["status"] for r in c.ws.requirements["items"] if quote.lower() in r["quote"].lower())


# ------------------------------------------------------------------ U02 class: binds the user never stated establish nothing
def test_a_bind_whose_value_the_user_never_wrote_does_not_block(db, tmp_path):
    q = "count the credits opened in the last 90 days"
    c, s, calls = turn(db, tmp_path, q, bureau_plan(filters=DAYS_90), [need(q, ["column:n_credits"]) | {"binds": [bind("n_credits", "window_days", "30")]}])
    assert status(c, q) == "resolved", c.ws.requirements["items"]
    assert not c.incomplete() and calls == 2


@pytest.mark.parametrize("b", [bind("n_credits", "record_condition", "target = 1", "hc.bureau.credit_active", "="),          # not a plain value
                               bind("n_credits", "record_condition", "Closed", "", "!="),                                  # no condition column
                               bind("n_credits", "record_condition", "Sold", "hc.bureau.credit_active", "!="),             # a value not in the quote
                               bind("ghost", "window_days", "90")])                                                         # no such plan column
def test_malformed_comparison_bindings_establish_nothing(db, tmp_path, b):
    q = "count the credits that are not closed, opened in the last 90 days"
    p = bureau_plan(filters=DAYS_90 + [{"column": "hc.bureau.credit_active", "op": "!=", "values": ["Closed"]}])
    c, *_ = turn(db, tmp_path, q, p, [need(q, ["column:n_credits"]) | {"binds": [b]}])
    assert status(c, q) == "resolved"


def test_a_value_the_user_stated_that_the_plan_states_nowhere_still_blocks(db, tmp_path):
    q = "count the credits opened in the last 90 days"
    c, *_ = turn(db, tmp_path, q, bureau_plan(), [need(q, ["column:n_credits"]) | {"binds": [bind("n_credits", "window_days", "90")]}])
    r = next(r for r in c.ws.requirements["items"] if r["quote"] == q)
    assert r["status"] == "unresolved" and r["source"] == "code" and "uses all history on file" in r["plan_does"]
    assert c.generate_sql()["action"] == "incomplete"


def test_a_stated_value_tied_to_the_wrong_column_is_shown_to_confirm_not_blocked(db, tmp_path):
    q = "credits in the last 90 days and cards in the last 30 days"
    p = bureau_plan(filters=DAYS_90)
    p["columns"].append(col("n_cards", "cards", "hc.credit_card_balance.sk_id_prev", aggregation="count_distinct", when_no_rows="zero",
                            filters=[{"column": "hc.credit_card_balance.months_balance", "op": ">=", "values": ["-1"]}]))
    c, *_ = turn(db, tmp_path, q, p, [need(q, ["column:n_credits", "column:n_cards"]) | {"binds": [bind("n_cards", "window_days", "90")]}])
    assert status(c, q) == "to_confirm" and not c.incomplete()


# ------------------------------------------------------------------ the checker's own judgement is shown, never blocking
@pytest.mark.parametrize("verdict", ["not_implemented", "conflicting", "unsupported"])
def test_a_judgement_of_the_checker_alone_is_to_confirm(db, tmp_path, verdict):
    q = "count the bureau credits"
    c, _, calls = turn(db, tmp_path, q, bureau_plan(), [need(q, ["column:n_credits"], verdict=verdict)])
    r = next(r for r in c.ws.requirements["items"] if r["quote"] == q)
    assert r["status"] == "to_confirm" and r["source"] == "checker" and r["plan_does"].endswith("please check")
    assert calls == 2                                   # plan + check: no automatic correction (U04 used four)
    assert c.generate_sql()["action"] == "extract"
    assert any("Please confirm before approving" in m["text"] for m in c.ws.messages)


def test_an_element_the_plan_lacks_is_to_confirm_with_what_was_not_found(db, tmp_path):
    q = "and the number of refused applications"
    c, *_ = turn(db, tmp_path, q, bureau_plan(), [need(q, ["column:n_refused"], verdict="not_implemented")])
    r = next(r for r in c.ws.requirements["items"] if r["quote"] == q)
    assert r["status"] == "to_confirm" and "n_refused" in r["plan_does"]


def test_established_word_findings_still_block(db, tmp_path):
    q = "include the default flag"                       # code reads this as asking for the outcome column
    c, *_ = turn(db, tmp_path, q, bureau_plan(), [need(q, ["outcome"], kind="outcome")])
    assert status(c, q) == "unresolved"
    q2 = "show the credits rounded"
    p = bureau_plan()
    p["columns"][0].update(aggregation="none", sources=["hc.application.amt_credit"], when_no_rows="not_applicable", name="credit", definition="credit")
    c2, *_ = turn(db, tmp_path / "2", q2, p, [need(q2, ["column:credit"])])
    assert status(c2, q2) == "unresolved"               # "rounded" without a mode: the user is asked


# ------------------------------------------------------------------ U01 class: explicit row words
def test_one_row_per_applicant_contradicted_by_a_record_grain_plan_is_established(db, tmp_path):
    q = "I need one row per applicant with the number of earlier applications"
    p = plan(title="prev", approach_type="descriptive", grain="history_record", unit_table="hc.previous_application", population="all", population_filter="",
             target="", columns=[col("amt_credit", "amount", "hc.previous_application.amt_credit", aggregation="none", when_no_rows="not_applicable")])
    c, *_ = turn(db, tmp_path, q, p, [need(q, ["rows"])])
    r = next(r for r in c.ws.requirements["items"] if "one row per applicant" in r["quote"].lower())
    assert r["status"] == "unresolved" and r["source"] == "code" and "record of hc.previous_application" in r["plan_does"]


def test_row_words_the_plan_meets_are_resolved_and_added_when_the_checker_omits_them(db, tmp_path):
    q = "one row per applicant: how many bureau credits"
    c, *_ = turn(db, tmp_path, q, bureau_plan(), [])
    r = next(r for r in c.ws.requirements["items"] if r["kind"] == "rows")
    assert r["quote"] == "one row per applicant" and r["status"] == "resolved"


def test_later_row_words_win_and_questions_do_not_count():
    said = {0: "one row per applicant please", 2: "Actually, one row per earlier application instead"}
    assert R.grain_wanted(said)[1:3] == ("one row per earlier application", "history_record")
    assert R.grain_wanted({0: "Should it be one row per applicant?"}) is None
    assert R.grain_wanted({0: "for each applicant, list their earlier applications"}) is None


def test_stated_in_reads_numbers_and_words_exactly():
    assert R.stated_in("90", "the last 90 days") and not R.stated_in("9", "the last 90 days") and not R.stated_in("90", "the last 90.5 days")
    assert R.stated_in("-90", "90 days before") and R.stated_in("Closed", "not closed credits") and not R.stated_in("Close", "closed credits")
    assert R.stated_in("yes", "count different cards", "distinct") and not R.stated_in("yes", "count cards", "distinct")


# ------------------------------------------------------------------ bounded correction and the analyst path
def test_an_invalid_plan_gets_one_repair_then_becomes_an_editable_draft(db, tmp_path):
    c, s = make(db, tmp_path, operators=True)
    bad = bureau_plan()
    bad["columns"][0]["sources"] = ["hc.bureau.no_such_column"]
    s.actions.extend([{"action": "plan", "plan": copy.deepcopy(bad)}, {"action": "plan", "plan": copy.deepcopy(bad)}, {"action": "plan", "plan": bureau_plan()}])
    out = c.send("count the bureau credits per applicant")
    assert out["action"] == "invalid_plan" and out["draft"] and len(s.seen) == 2           # the action and ONE repair; no requirement check of an invalid plan
    assert c.ws.plan is None and c.ws.draft["plan"]["columns"][0]["sources"] == ["hc.bureau.no_such_column"]
    assert any("unknown source" in p for p in c.ws.draft["problems"])
    edited = copy.deepcopy(c.ws.draft["plan"])
    edited["columns"][0]["sources"] = ["hc.bureau.sk_id_bureau"]
    n = len(s.seen)
    assert c.edit_plan(edited)["action"] == "edited" and len(s.seen) == n                  # no model call
    assert c.ws.plan and c.ws.draft is None
    assert c.generate_sql()["action"] == "extract" and len(s.seen) == n                    # the edited plan is not re-checked by the model
    assert c.approve(c.run().run_id)["action"] == "published"


def test_an_invalid_edit_leaves_the_plan_unchanged(db, tmp_path):
    c, s, _ = turn(db, tmp_path, "count the bureau credits", bureau_plan(), [])
    before = copy.deepcopy(c.ws.plan)
    broken = copy.deepcopy(before)
    broken["unit_table"], broken["grain"] = "hc.nowhere", "history_record"
    assert c.edit_plan(broken)["action"] == "invalid_plan"
    assert c.ws.plan == before and c.ws.draft["problems"]


def test_an_edit_rechecks_stated_values_by_code(db, tmp_path):
    q = "count the credits opened in the last 90 days"
    c, s, _ = turn(db, tmp_path, q, bureau_plan(filters=DAYS_90), [need(q, ["column:n_credits"]) | {"binds": [bind("n_credits", "window_days", "90")]}])
    assert status(c, q) == "resolved"
    wrong = copy.deepcopy(c.ws.plan)
    wrong["columns"][0]["filters"] = []
    n = len(s.seen)
    c.edit_plan(wrong)
    assert len(s.seen) == n and status(c, q) == "unresolved"                              # the stated 90 days is nowhere in the edited plan


def test_fix_is_one_revise_and_one_check_and_keeps_a_revision_that_helps(db, tmp_path):
    q = "count the credits opened in the last 90 days"
    c, s, _ = turn(db, tmp_path, q, bureau_plan(), [need(q, ["column:n_credits"]) | {"binds": [bind("n_credits", "window_days", "90")]}])
    assert c.incomplete()
    fixed_col = copy.deepcopy(c.ws.plan["columns"][0]) | {"filters": DAYS_90}
    fixed_col.pop("window", None)
    s.actions[:] = [{"action": "revise", "changes": changes(change_columns=[fixed_col])}]
    s.checks.append([need(q, ["column:n_credits"], id="r1")])
    n = len(s.seen)
    assert c.fix()["action"] == "fixed" and len(s.seen) - n == 2
    assert status(c, q) == "resolved" and not c.incomplete()


def test_fix_never_keeps_a_revision_that_breaks_a_met_request(db, tmp_path):
    q1, q2 = "count the credits opened in the last 90 days", "only cash loan applicants"
    p = bureau_plan(filters=DAYS_90)
    c, s, _ = turn(db, tmp_path, f"{q1}. {q2}", p, [need(q1, ["column:n_credits"]) | {"binds": [bind("n_credits", "window_days", "90")]},
                                                   need(q2, ["who"], kind="who", verdict="not_implemented")])
    assert status(c, q2) == "to_confirm"
    worse = copy.deepcopy(c.ws.plan["columns"][0]) | {"filters": []}
    worse.pop("window", None)
    s.actions[:] = [{"action": "revise", "changes": changes(change_columns=[worse])}]
    s.checks.append([need(q1, ["column:n_credits"], id="r1"), need(q2, ["who"], id="r2", kind="who")])
    before = copy.deepcopy(c.ws.plan)
    assert c.fix()["action"] == "not_fixed" and c.ws.plan == before


def test_a_turn_uses_at_most_three_consultant_calls_and_one_check(db, tmp_path):
    c, s = make(db, tmp_path, operators=True)
    bad = bureau_plan()
    bad["columns"][0]["sources"] = ["hc.bureau.nothing"]
    s.actions.extend([{"action": "profile", "columns": ["hc.bureau.days_credit"]}, {"action": "plan", "plan": bad}, {"action": "plan", "plan": bureau_plan()}])
    s.checks.append([])
    c.send("count the bureau credits")
    purposes = [t["purpose"] for t in c.trace]
    assert purposes == ["consultant", "consultant", "consultant", "requirements"], purposes
    assert c.ws.plan


def test_reviewing_the_items_to_confirm_is_recorded(db, tmp_path):
    q = "count the bureau credits"
    c, *_ = turn(db, tmp_path, q, bureau_plan(), [need(q, ["column:n_credits"], verdict="not_implemented")])
    c.generate_sql(reviewed=True)
    assert any(d["who"] == "user" and d["what"].startswith("reviewed the items to confirm") for d in c.ws.decisions)
