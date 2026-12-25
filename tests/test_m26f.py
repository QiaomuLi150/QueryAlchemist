"""M26-F: the grounded intent contract and structured resolution. Offline: a scripted model, an embedded synthetic PostgreSQL, no inference.

What is asserted (the controls live in evaluation/experiments/m26f/matrix.py, one implementation, also run against the frozen M25 candidate for the before receipt):
  * typed temporal semantics: the user's own words are read in a closed grammar, compared EXACTLY with the plan's interval (the intersection of all its conjuncts), direction and
    the end that counts per end, the time column part of what was said; words outside the grammar give no opinion;
  * the output contract: a column the user asked for stays whatever else it is used for; the assistant's own additions are left out of a listed request; a claim whose words the
    user did not write waits for a decision; a requested field no column provides, and an exclusion the plan does not honour, block the build like any established gap;
  * structured resolution: one typed decision changes one typed parameter, with no model call, and invalidates every approval made for the old plan;
  * nothing the model writes is displayed as the user's words."""
import copy
import json
from decimal import Decimal

import pytest

from evaluation.experiments.m25 import intervals as IV
from evaluation.experiments.m26f import matrix as MX
from nl2sql.consultant import consultant as C
from nl2sql.consultant import intent as I
from nl2sql.consultant import requirements as R
from nl2sql.consultant import temporal as T
from nl2sql.consultant.data import LendingDB
from tests.test_m22 import col, make, need


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("m26f"), applicants=300, unlabeled=30) as d:
        yield d


# ---------------------------------------------------------------------------------------------------------------- the reader (closed grammar)
D = Decimal


@pytest.mark.parametrize("words,kind,ends,incl", [
    ("Use the interval from 217.125 to 142.75 days before application; both endpoints count.", "between", (D("217.125"), D("142.75")), (True, True)),
    ("From 217.125 days before application inclusive to 142.75 days before it exclusive.", "between", (D("217.125"), D("142.75")), (True, False)),
    ("From 142.75 days before it exclusive to 217.125 days before application inclusive.", "between", (D("217.125"), D("142.75")), (True, False)),
    ("Between 365 and 180 days before the application, both ends excluded.", "between", (D("365"), D("180")), (False, False)),
    ("Between 365 and 180 days before the application.", "between", (D("365"), D("180")), (None, None)),
    ("from 12 to 6 months before the application", "between", (D("12"), D("6")), (None, None)),
    ("Only credits opened more than 142.75 days before the application.", "older", (D("142.75"),), (False,)),
    ("at least 90 days before the application", "older", (D("90"),), (True,)),
    ("90 days or more before the application", "older", (D("90"),), (True,)),
    ("credits within 30 days before the application", "within", (D("30"),), (None,)),
    ("less than 30 days before the application", "within", (D("30"),), (False,)),
])
def test_the_reader_reads_direction_magnitude_and_which_end_counts(words, kind, ends, incl):
    (claim,) = T.read(words)
    assert (claim.kind, claim.ends, claim.incl) == (kind, ends, incl)


@pytest.mark.parametrize("words", ["the last 90 days", "From 365 days before the application.", "To 180 days before it, both ends included.", "more than 5 credits before the application",
                                   "income above 1000", "something about the period before"])
def test_words_outside_the_grammar_give_no_opinion(words):
    assert T.read(words) == []


def test_several_periods_in_one_requirement_give_no_opinion_to_the_reader():
    assert len(T.read("Use 217.125 to 142.75 days before application or 90 to 60 days before it.")) == 2


def test_the_plans_period_is_the_intersection_of_every_conjunct():
    c = IV.column(filters=[IV.flt(IV.DAYS, ">=", "-195"), IV.flt(IV.DAYS, ">=", "-217.125"), IV.flt(IV.DAYS, "<=", "-142.75"), IV.flt(IV.DAYS, "<", "-150")])
    iv = R.interval_of(c)
    assert (iv.low, iv.low_incl, iv.high, iv.high_incl) == (D("-195"), True, D("-150"), False)           # the stronger bound at each side, strict wins a tie in strictness


# ---------------------------------------------------------------------------------------------------------------- the gate, independent of the checker's binds
L, H = "217.125", "142.75"
Q = f"Use the interval from {L} to {H} days before application; both endpoints count."
NORMAL = [IV.flt(IV.DAYS, ">=", "-" + L), IV.flt(IV.DAYS, "<=", "-" + H)]
BOTH = [IV.bind("window_days", L), IV.bind("window_days", H)]


def gate(text, filters, binds):
    return IV.status([text], IV.plan_of(IV.column(filters=filters)), IV.item(text, binds))[0]


GATE = {
    "exact_fractional": (Q, NORMAL, BOTH, ["resolved"]),
    "adjacent_decimal": (Q, [NORMAL[0], IV.flt(IV.DAYS, "<=", "-142.750000000000000001")], BOTH, ["unresolved"]),
    "reversed_direction": ("Only credits opened more than 142.75 days before the application.", [IV.flt(IV.DAYS, ">", "-142.75")],
                           [IV.bind("record_condition", "-142.75", condition_column=IV.DAYS, op=">")], ["unresolved"]),
    "reversed_direction_without_any_bind": ("Only credits opened more than 142.75 days before the application.", [IV.flt(IV.DAYS, ">", "-142.75")], [], ["unresolved"]),
    "correct_open_end": ("Only credits opened more than 142.75 days before the application.", [IV.flt(IV.DAYS, "<", "-142.75")],
                         [IV.bind("record_condition", "-142.75", condition_column=IV.DAYS, op="<")], ["resolved"]),
    "inclusive_end_wrongly_strict": ("Only credits opened at least 142.75 days before the application.", [IV.flt(IV.DAYS, "<", "-142.75")], [], ["unresolved"]),
    "mixed_endpoint": (f"From {L} days before application inclusive to {H} days before it exclusive.", NORMAL, BOTH, ["unresolved"]),
    "mixed_endpoint_correct": (f"From {L} days before application inclusive to {H} days before it exclusive.", [NORMAL[0], IV.flt(IV.DAYS, "<", "-" + H)], BOTH, ["resolved"]),
    "wrong_time_field": (Q, [IV.flt(IV.UPDATE, ">=", "-" + L), IV.flt(IV.UPDATE, "<=", "-" + H)],
                         [IV.bind("window_days", x, condition_column=IV.DAYS) for x in (L, H)], ["unresolved"]),
    "hidden_stronger_conjunct": (Q, [IV.flt(IV.DAYS, ">=", "-195"), *NORMAL], BOTH, ["unresolved"]),
    "missing_bind": (Q, NORMAL[:1], [], ["unresolved"]),
    "malformed_bind": (Q, NORMAL[:1], [IV.bind("window_days", f"interval of {L} to {H}")], ["unresolved"]),
    "one_side_only_for_a_two_sided_request": (Q, NORMAL[1:], BOTH, ["unresolved"]),
    "no_words_about_direction_no_opinion": ("Count the credits in the window I gave you earlier.", [IV.flt(IV.DAYS, ">", "-142.75")], [], ["resolved"]),
}


@pytest.mark.parametrize("name", list(GATE))
def test_the_period_gate(name):
    text, filters, binds, expected = GATE[name]
    assert gate(text, filters, binds) == expected


def test_a_clarification_about_one_period_does_not_touch_another():
    """Two columns, two periods. The user clarifies the first; the second requirement keeps deciding the second column."""
    a = IV.column("n_recent", filters=[IV.flt(IV.DAYS, ">=", "-90"), IV.flt(IV.DAYS, "<=", "-1")])
    b = IV.column("n_old", filters=[IV.flt(IV.DAYS, "<=", "-365")])
    p = IV.plan_of(a)
    p["columns"].append(b)
    said = ["Count credits from 90 to 1 days before the application, both ends counted, as n_recent.", "Count credits at least 365 days before the application as n_old.",
            "For n_recent, make the far end 120 days before the application, both ends counted."]
    q1, q2, q3 = (IV.item(said[0], [IV.bind("window_days", "90", col="n_recent"), IV.bind("window_days", "1", col="n_recent")], elements=("column:n_recent",)),
                  IV.item(said[1], [], message=1, elements=("column:n_old",)), IV.item(said[2], [IV.bind("window_days", "120", col="n_recent"), IV.bind("window_days", "1", col="n_recent")],
                                                                                        message=2, elements=("column:n_recent",)))
    before = {r["quote"]: r["status"] for r in R.reconcile([], [q1, q2], dict(enumerate(said[:2])), p)}
    assert set(before.values()) == {"resolved"}
    clarified = copy.deepcopy(p)
    clarified["columns"][0]["filters"] = [IV.flt(IV.DAYS, ">=", "-120"), IV.flt(IV.DAYS, "<=", "-1")]
    after = {r["quote"]: r["status"] for r in R.reconcile([], [q1, q2, q3], dict(enumerate(said)), clarified)}
    assert after[said[1]] == "resolved" and after[said[2]] == "resolved"


def test_unsupported_rounding_is_refused_not_approximated():
    p = IV.plan_of(IV.column("avg_credit", aggregation="mean"))
    r = R.reconcile([], [{**IV.item("The average credit, rounded up.", [], elements=("column:avg_credit",)), "kind": "rule"}], {0: "The average credit, rounded up."}, p)
    assert [x["status"] for x in r if x["kind"] == "rule"] == ["unsupported"]


# ---------------------------------------------------------------------------------------------------------------- the contract (unit)
def _items(*names, kind="column"):
    return [{"id": "r1", "message": 0, "state": "active", "kind": kind, "status": "resolved", "quote": "q", "elements": [f"column:{n}" for n in names]}]


def _plan(*cols):
    return {**MX.applicants(*cols), "title": "t"}


def test_a_requested_column_is_delivered_whatever_else_it_is_used_for():
    pl = _plan(MX.GAP(basis={"kind": "requested", "quote": "the credit-minus-income difference"}), MX.INCOME(basis={"kind": "requested", "quote": "the raw income"}),
               MX.CREDIT(basis={"kind": "added", "quote": ""}))
    said = {0: "Return the credit-minus-income difference and the raw income."}
    out, notes = I.resolve(pl, {"scope": "listed", "unmet": [], "excluded": [], "proposed": {"gap", "income", "credit"}, "removed": set(), "grounded": True}, None, said, [], set())
    assert [c["name"] for c in out["columns"]] == ["gap", "income"] and out["output"]["dropped"] == ["credit"] and out["output"]["mode"] == "exact"
    assert any("my own additions" in n for n in notes)


def test_a_quote_the_user_did_not_write_is_not_evidence():
    pl = _plan(MX.INCOME(basis={"kind": "requested", "quote": "income"}), MX.CREDIT(basis={"kind": "requested", "quote": "the credit figure"}))
    out, _ = I.resolve(pl, {"scope": "listed", "unmet": [], "excluded": [], "proposed": {"income", "credit"}, "removed": set(), "grounded": True}, None, {0: "Return income only."}, [], set())
    by = {c["name"]: c["basis"] for c in [*out["columns"], *out["output"]["left_out"]]}
    assert by["income"]["status"] == "requested" and by["income"]["quote"] == "income"
    assert by["credit"]["status"] == "unverified" and "quote" not in by["credit"] and by["credit"]["claimed"] == "the credit figure"
    assert out["output"]["pending"] == ["credit"] and [c["name"] for c in out["columns"]] == ["income"]


def test_the_checkers_mapping_is_a_second_witness_never_the_only_one_against_the_model():
    pl = _plan(MX.INCOME(basis={"kind": "added", "quote": ""}))
    out, _ = I.resolve(pl, {"scope": "listed", "unmet": [], "excluded": [], "proposed": {"income"}, "removed": set(), "grounded": True}, None, {0: "Give me the income."}, _items("income"), set())
    assert out["columns"][0]["basis"] == {"kind": "added", "status": "requested", "evidence": "checker"}


def test_an_open_request_delivers_the_proposal_and_the_users_words_beat_the_models_scope():
    pl = _plan(MX.INCOME(basis={"kind": "requested", "quote": "income"}), MX.CREDIT(basis={"kind": "added", "quote": ""}))
    said = {0: "Give me income and any other useful columns."}
    out, notes = I.resolve(pl, {"scope": "listed", "unmet": [], "excluded": [], "proposed": {"income", "credit"}, "removed": set(), "grounded": True}, None, said, [], set())
    assert out["output"]["mode"] == "open" and out["output"]["by"] == "user_words" and [c["name"] for c in out["columns"]] == ["income", "credit"]


def test_an_unmet_quote_the_user_never_wrote_is_dropped_and_a_delivered_one_clears():
    pl = _plan(MX.INCOME(basis={"kind": "requested", "quote": "income"}))
    out, _ = I.resolve(pl, {"scope": "listed", "unmet": ["annuity", "a thing nobody said"], "excluded": [{"what": "outcome", "quote": "no such words"}], "proposed": {"income"}, "removed": set(),
                            "grounded": True}, None, {0: "Return income and annuity."}, [], set())
    assert out["output"]["unmet"] == ["annuity"] and out["output"]["excluded"] == []


def test_decide_is_typed_and_final_until_the_model_proposes_the_column_again():
    pl = _plan(MX.INCOME(basis={"kind": "requested", "quote": "income"}), MX.CREDIT(basis={"kind": "requested", "quote": "the credit figure"}))
    out, _ = I.resolve(pl, {"scope": "listed", "unmet": [], "excluded": [], "proposed": {"income", "credit"}, "removed": set(), "grounded": True}, None, {0: "Return income only."}, [], set())
    done, unknown = I.decide(out, {"credit": True, "nonesuch": True})
    assert unknown == ["nonesuch"] and [c["name"] for c in done["columns"]] == ["income", "credit"] and done["output"]["by"] == "analyst" and done["output"]["pending"] == []
    gone, _ = I.decide(done, {"credit": False})
    assert [c["name"] for c in gone["columns"]] == ["income"] and gone["output"]["dropped"] == ["credit"]
    back, _ = I.resolve(gone, {"scope": None, "unmet": None, "excluded": None, "proposed": set(), "removed": set(), "grounded": True}, gone, {0: "Return income only."}, [], set())
    assert [c["name"] for c in back["columns"]] == ["income"]                     # a decision stands when the model says nothing about the column


def test_the_systems_own_applicant_column_is_an_addition_never_a_claim():
    owner = {"name": "sk_id_curr", "definition": "the applicant the row belongs to", "sources": ["hc.previous_application.sk_id_curr"], "aggregation": "none", "when_no_rows": "not_applicable"}
    pl = {**MX.history(MX.col("credit_amount", "credit", "hc.previous_application.amt_credit", aggregation="none", basis={"kind": "requested", "quote": "credit amount"}), owner), "title": "t"}
    said = {0: "For each earlier application give me the credit amount."}
    prop = {"scope": "open", "unmet": [], "excluded": [], "proposed": {"credit_amount", "sk_id_curr"}, "removed": set(), "grounded": True}
    out, _ = I.resolve(pl, prop, None, said, [], {"credit_amount", "sk_id_curr"})
    assert [c["name"] for c in out["columns"]] == ["credit_amount", "sk_id_curr"] and out["output"]["pending"] == []        # open: delivered, nothing to decide
    listed, _ = I.decide(out, None, "listed")
    assert [c["name"] for c in listed["columns"]] == ["credit_amount"] and listed["output"]["dropped"] == ["sk_id_curr"] and listed["output"]["pending"] == []


def test_compile_period_writes_signs_and_operators_from_typed_values_and_keeps_other_conditions():
    c = IV.column(filters=[IV.flt(IV.DAYS, ">=", "-1"), IV.flt(IV.DAYS, "<=", "-0.5"), {"column": "hc.bureau.credit_active", "op": "!=", "values": ["Closed"]}])
    new = I.compile_period(c, IV.DAYS, "between", "217.125", "142.75", True, False)
    assert [(f["column"].rpartition(".")[2], f["op"], f["values"]) for f in new["filters"]] == [("credit_active", "!=", ["Closed"]), ("days_credit", ">=", ["-217.125"]), ("days_credit", "<", ["-142.75"])]
    assert I.compile_period(c, IV.DAYS, "none", "0")["filters"] == [{"column": "hc.bureau.credit_active", "op": "!=", "values": ["Closed"]}]
    assert I.compile_period(c, IV.DAYS, "older", "914", "", False)["filters"][-1] == {"column": IV.DAYS, "op": "<", "values": ["-914"]}
    with pytest.raises(ValueError):
        I.compile_period(c, IV.DAYS, "between", "5", "5")


# ---------------------------------------------------------------------------------------------------------------- the matrix, end to end
EXPECTED = {            # case: (A initial proposal, C confirmed-definition computation)
    "single_requested_output": ("preserved", "correct"),
    "multiple_requested_outputs": ("preserved", "correct"),
    "output_also_a_filter": ("preserved", "correct"),
    "output_also_a_calculation_input": ("preserved", "correct"),
    "internal_only_operand": ("preserved", "correct"),
    "internal_only_relationship_key": ("preserved", "correct"),
    "explicitly_requested_identity_key": ("preserved", "correct"),
    "identifier_only": ("preserved", "correct"),
    "overlapping_names": ("preserved", "correct"),
    "explicit_parent_key_on_history": ("preserved", "correct"),
    "grouped_result": ("preserved", "correct"),
    "count_distinct_preserved": ("preserved", "correct"),
    "count_where_distinct_was_said": ("held", "withheld (nothing published)"),
    "requested_field_missing": ("held", "correct"),
    "outcome_excluded": ("held", "correct"),
    "claim_without_words": ("held", "correct"),
    "wrong_column_real_words": ("WRONG, not held (would be built)", "correct"),          # the documented residual: only the analyst's decision (1 step) removes it
    "model_understates_checker_witnesses": ("preserved", "correct"),
    "model_understates_checker_silent": ("WRONG, not held (would be built)", "correct"),      # the documented trade-off against M25's lexical hold: one decision restores the column
    "paraphrased_quote_checker_witnesses": ("preserved", "correct"),
    "paraphrased_quote_checker_silent": ("held", "correct"),                                  # a false hold: the proposal was right, one decision releases it
    "period_outside_grammar_correct_plan": ("preserved", "correct"),                          # no opinion outside the grammar: no false block
    "period_outside_grammar_wrong_plan": ("WRONG, not held (would be built)", "correct"),      # the documented limit: no opinion, so not held; one typed decision fixes it
    "open_request_keeps_proposal": ("preserved", "correct"),
    "words_leave_the_choice_open": ("preserved", "correct"),
    "period_strict_older": ("preserved", "correct"),
    "period_inclusive_at_least": ("preserved", "correct"),
    "period_reversed_direction": ("held", "correct"),
    "period_between_fractional": ("preserved", "correct"),
    "period_wrong_time_field": ("held", "correct"),
    "period_mixed_endpoints": ("held", "correct"),
}


@pytest.mark.parametrize("name", list(EXPECTED))
def test_the_matrix(db, tmp_path, name):
    r = MX.run_case(db, tmp_path / name, name, MX.CASES[name])
    a, c = EXPECTED[name]
    assert (r["A"], r["C"]) == (a, c), r
    if a == "held" and MX.CASES[name].get("expect"):
        assert r["B"] == "resolved" and r["assist_steps"] <= 2, r
    assert r["model_calls_proposal"] == 2 and r["model_calls_total"] == 2 + (1 if r.get("published") else 0), r      # the proposal and the requirement check, plus the guidance of a published dataset; nothing for any decision


def test_the_unassisted_proposal_the_contract_exists_to_catch_would_have_been_wrong(db, tmp_path):
    """The residual case published wrong data when nobody assisted: the contract shows the two columns with the SAME quote, and one decision removes the extra."""
    r = MX.run_case(db, tmp_path / "w", "wrong_column_real_words", MX.CASES["wrong_column_real_words"])
    assert r["unassisted"] == "INCORRECT PUBLICATION" and r["assist_steps"] == 1


# ---------------------------------------------------------------------------------------------------------------- flows
def _held(db, tmp_path, name="held"):
    c, s = MX._initial(db, tmp_path, name, MX.CASES["claim_without_words"])
    return c, s


def test_nothing_is_built_while_a_decision_is_pending(db, tmp_path):
    c, s = _held(db, tmp_path)
    assert [r["quote"] for r in c.incomplete()] == ["output column credit"]
    g = c.generate_sql(reviewed=True)
    assert g["action"] == "incomplete" and not c.ws.get("sql")


def test_a_structured_decision_updates_the_typed_plan_without_a_model_call_and_unblocks_it(db, tmp_path):
    c, s = _held(db, tmp_path)
    calls = c.total_calls()
    out = c.resolve_output(deliver={"credit": False})
    assert out["action"] == "contract_updated" and c.total_calls() == calls and not c.incomplete()
    assert [x["name"] for x in c.ws.plan["columns"]] == ["income"] and c.ws.plan["output"]["by"] == "analyst"
    assert "You decided this directly: no model was asked" in c.ws.messages[-1]["text"]


def test_a_material_edit_invalidates_a_pending_approval_and_the_statement_cannot_run(db, tmp_path):
    c, s = MX._initial(db, tmp_path, "inv", MX.CASES["single_requested_output"])
    assert c.generate_sql(reviewed=True)["action"] == "extract"
    run = c.pending() or c.run()
    sql_before = run.sql
    assert "credit" not in sql_before.lower().replace("income", "")
    c.resolve_output(deliver={"credit": True})                                    # the analyst decides to deliver a column the assistant had added
    assert c.approve(run.run_id)["action"] == "stale"                             # the approval belonged to the old definition: nothing runs
    assert c.ws.get("dataset") is None
    assert c.generate_sql(reviewed=True)["action"] == "extract"
    assert (c.pending() or c.run()).sql != sql_before and "amt_credit" in (c.pending() or c.run()).sql      # the new statement is written for the new definition, never reused


def test_a_period_edit_that_contradicts_the_users_words_invalidates_the_approval_and_blocks_the_build(db, tmp_path):
    c, s = MX._initial(db, tmp_path, "inv2", MX.CASES["period_between_fractional"])
    assert c.generate_sql(reviewed=True)["action"] == "extract"
    run = c.pending() or c.run()
    c.set_period(column="n_credits", field=MX.DAYS, relation="between", a="217.125", b="142.75", a_incl=True, b_incl=False)      # the words say both ends count
    assert c.approve(run.run_id)["action"] == "stale" and c.ws.get("dataset") is None
    assert c.generate_sql(reviewed=True)["action"] == "incomplete"                # the analyst's own edit is held to the user's words as any plan is


def test_set_period_and_resolve_output_leave_the_requirement_check_alone(db, tmp_path):
    c, s = MX._initial(db, tmp_path, "nocheck", MX.CASES["period_reversed_direction"])
    assert c.incomplete()
    calls = c.total_calls()
    c.set_period(column="n_credits", field=MX.DAYS, relation="older", a="914", a_incl=False)
    assert c.total_calls() == calls and not c.incomplete()
    iv = R.interval_of(c.ws.plan["columns"][0])
    assert (iv.low, iv.high, iv.high_incl) == (None, D("-914"), False)


def test_set_period_refuses_what_it_cannot_read_and_changes_nothing(db, tmp_path):
    c, s = MX._initial(db, tmp_path, "bad", MX.CASES["period_between_fractional"])
    before = json.dumps(c.ws.plan, sort_keys=True)
    assert c.set_period(column="n_credits", field=MX.DAYS, relation="between", a="5", b="5")["action"] == "invalid_period"
    assert c.set_period(column="n_credits", field="hc.bureau.amt_credit_sum", relation="older", a="5")["action"] == "invalid_period"
    assert c.set_period(column="nonesuch", field=MX.DAYS, relation="older", a="5")["action"] == "unknown_column"
    assert json.dumps(c.ws.plan, sort_keys=True) == before


def test_an_analyst_edit_keeps_the_grounding_of_what_was_already_a_request(db, tmp_path):
    c, s = MX._initial(db, tmp_path, "edit", MX.CASES["multiple_requested_outputs"])
    p = copy.deepcopy(c.ws.plan)
    p["columns"][0]["definition"] = "the applicant's declared income"
    c.edit_plan(p)
    by = {x["name"]: x["basis"] for x in c.ws.plan["columns"]}
    assert by["income"]["status"] == "requested" and by["income"]["quote"] == "income" and c.ws.plan["output"]["by"] == "analyst"


def test_an_ungrounded_plan_keeps_the_m25_vetting(db, tmp_path):
    case = MX.CASES["single_requested_output"]
    c, s = make(db, tmp_path / "legacy", operators=True)
    s.actions.append({"action": "plan", "plan": MX._unwrap(case["proposal"], False)})
    s.checks.append(case["items"])
    c.send(case["words"])
    assert c.ws.plan["output"]["mode"] == "exact" and "pending" not in c.ws.plan["output"] and [x["name"] for x in c.ws.plan["columns"]] == ["income"]


def test_the_export_records_what_each_delivered_column_rests_on(db, tmp_path):
    r = MX.run_case(db, tmp_path / "x", "output_also_a_calculation_input", MX.CASES["output_also_a_calculation_input"])
    assert r["C"] == "correct"
    c, _ = MX._initial(db, tmp_path, "x2", MX.CASES["output_also_a_calculation_input"])
    c.generate_sql(reviewed=True)
    run = c.pending() or c.run()
    c.approve(run.run_id)
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(c.export())) as z:
        oc = json.loads(z.read("specification.json"))["output_contract"]
    assert oc["mode"] == "exact" and oc["grounding"]["income"] == {"kind": "requested", "quote": "the raw income", "status": "requested", "evidence": "words"}
    assert oc["grounding"]["credit"]["status"] == "added" and "credit" in oc["left_out"]


def test_what_the_model_claimed_is_never_shown_or_exported_as_the_users_words(db, tmp_path):
    c, s = _held(db, tmp_path, "claimed")
    from nl2sql.consultant import wording as P
    shown = P.shown(c.ws.plan)
    assert "claimed" not in json.dumps(shown["output"]["left_out"]) and "the credit figure" not in I.render(c.ws.plan, c.disc)
    assert "the credit figure" not in json.dumps([m["text"] for m in c.ws.messages if m["role"] == "assistant"])


def test_the_planning_schemas_carry_the_grounding_and_still_compile():
    for action in ("plan", "revise"):
        sc = C.ACTION_SCHEMAS[action]
        body = sc["properties"]["plan" if action == "plan" else "changes"]
        assert {"output_scope", "unmet", "excluded"} <= set(body["properties"]) and set(body["properties"]) == set(body["required"])
        col_ = body["properties"]["columns" if action == "plan" else "change_columns"]["items"]
        assert col_["properties"]["basis"]["required"] == ["kind", "quote"]
    json.dumps(C.ACTION_SCHEMAS)
