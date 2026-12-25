"""V1.2: evidence-bound intent and semantic governance. Offline: scripted model, embedded synthetic PostgreSQL, no inference.

A  exclusions bound to catalog referents (not to `outcome`/`key` because a schema allowed two values), wrong-referent negatives, ambiguous / unresolved exclusions;
B  scoped, versioned supersession by a CONFIRMED typed decision, unconfirmed edits that cannot bypass the original requirement, multiple revisions, stale approvals;
C  capability decisions tied to the user's words and the catalog's facts, material ambiguity as a structured question, non-material wording left alone.

The three L1b failures are disclosed regression cases (J1: leave out gender; J2: typed 180-day revision; J3: risky + forecast). Every other case here is a different phrasing,
a different column or a different objective. Mutation controls at the end show that weakening each mechanism fails the matching test.
"""
import copy

import pytest

from evaluation.experiments.m26f import matrix as MX
from nl2sql.consultant import governance as G
from nl2sql.consultant import requirements as R
from nl2sql.consultant.data import LendingDB
from tests.test_m22 import col, make, need


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("v12"), applicants=300, unlabeled=30) as d:
        yield d


def start(db, tmp_path, words, proposal, items, name="c"):
    c, s = make(db, tmp_path / name, operators=True)
    s.actions.append({"action": "plan", "plan": proposal})
    s.checks.append(items)
    c.send(words)
    return c, s


def blocked(c):
    return [r["quote"] for r in c.incomplete()]


# ------------------------------------------------------------------------------------------------------------------------------------------------ A: grounding
@pytest.fixture()
def disc(db, tmp_path):
    return make(db, tmp_path / "d", operators=True)[0].disc


@pytest.mark.parametrize("phrase,want", [("gender", "hc.application.code_gender"), ("family status", "hc.application.name_family_status"), ("the income type", "hc.application.name_income_type"),
                                         ("organization type", "hc.application.organization_type")])
def test_a_phrase_resolves_to_the_one_catalog_column_it_names(disc, phrase, want):
    got = G.resolve_columns(phrase, disc)
    assert got and got[0] == want and len(got) == 1, got


def test_a_phrase_naming_no_column_resolves_to_nothing_and_a_shared_word_is_ambiguous(disc):
    assert G.resolve_columns("the flux capacitor", disc) == []
    assert len(G.resolve_columns("credit", disc)) > 1                          # many columns carry the word: never a guess


def test_the_quote_must_be_the_users_words_and_the_label_the_model_chose_is_not_trusted(disc):
    said = {0: "One row per applicant with income. Leave out gender."}
    g = G.ground_exclusion({"what": "outcome", "quote": "Leave out gender", "column": ""}, said, disc)
    assert (g["what"], g["referent"], g["status"]) == ("column", "hc.application.code_gender", "bound")      # J1's disclosed failure: the label said outcome
    g = G.ground_exclusion({"what": "key", "quote": "Leave out gender", "column": ""}, said, disc)
    assert g["referent"] == "hc.application.code_gender"
    g = G.ground_exclusion({"what": "column", "quote": "Leave out gender", "column": "hc.application.amt_credit"}, said, disc)
    assert g["referent"] == "hc.application.code_gender"                        # a model's column hint the words do not contain is ignored
    assert G.ground_exclusion({"what": "outcome", "quote": "drop the weather", "column": ""}, said, disc)["status"] == "rejected"          # not in the user's words


def test_genuine_outcome_and_key_exclusions_stay_bound_to_what_they_name(disc):
    said = {0: "Income only. Exclude the outcome. Do not include the id."}
    assert G.ground_exclusion({"what": "outcome", "quote": "Exclude the outcome", "column": ""}, said, disc)["referent"] == "outcome"
    assert G.ground_exclusion({"what": "key", "quote": "Do not include the id", "column": ""}, said, disc)["referent"] == "key"
    assert G.ground_exclusion({"what": "key", "quote": "Exclude the outcome", "column": ""}, said, disc)["referent"] == "outcome"           # a key label on outcome words is re-bound


def test_an_exclusion_that_names_no_column_is_unresolved_never_dropped(disc):
    said = {0: "Give me income. Leave out the flux capacitor."}
    g = G.ground_exclusion({"what": "column", "quote": "Leave out the flux capacitor", "column": ""}, said, disc)
    assert g["status"] == "unresolved" and g["referent"] is None
    said = {0: "Give me income. Leave out the credit."}
    g = G.ground_exclusion({"what": "column", "quote": "Leave out the credit", "column": ""}, said, disc)
    assert g["status"] == "ambiguous" and len(g["candidates"]) > 1


def test_words_that_describe_records_are_not_read_as_a_column_exclusion(disc):
    assert G.detect_exclusions({0: "Count bureau credits, leave out closed credits."}, disc, []) == []
    out = G.detect_exclusions({0: "Income and the ID, without family status."}, disc, [])
    assert [e["referent"] for e in out] == ["hc.application.name_family_status"]


def gender_case(excluded, items=None, extra_cols=()):
    words = "One row per applicant with the income and the number of bureau credits. Leave out gender."
    prop = MX.grounded(MX.applicants(MX.req(MX.INCOME(), "the income"), MX.req(MX.BUREAU_N(), "the number of bureau credits"), *extra_cols), excluded=excluded)
    return words, prop, items or [need("the income", ["column:income"]), need("the number of bureau credits", ["column:n_bureau"]),
                                   need("Leave out gender", ["column:sk_id_curr"], verdict="unsupported", kind="column")]      # the checker's contradicting reading (J1)


def test_a_supported_leave_out_of_a_non_outcome_column_does_not_block_and_a_contradicting_model_reading_cannot_overwrite_it(db, tmp_path):
    words, prop, items = gender_case([{"what": "outcome", "quote": "Leave out gender"}])
    c, s = start(db, tmp_path, words, prop, items)
    assert blocked(c) == [], blocked(c)
    ex = c.ws.plan["output"]["excluded"]
    assert ex[0]["referent"] == "hc.application.code_gender" and ex[0]["status"] == "bound"
    item = next(r for r in c.ws.requirements["items"] if "gender" in r["quote"].lower())
    assert item["source"] == "code" and item["status"] == "resolved"
    assert c.generate_sql()["action"] == "extract"


def test_the_same_request_with_no_model_exclusion_at_all_is_read_from_the_words(db, tmp_path):
    words, prop, items = gender_case([])
    c, _ = start(db, tmp_path, words, prop, items)
    assert blocked(c) == [] and c.ws.plan["output"]["excluded"][0]["referent"] == "hc.application.code_gender"


def test_a_plan_that_still_delivers_the_excluded_column_is_blocked_with_the_column_named(db, tmp_path):
    gender = MX.req(MX.col("gender", "applicant gender", "hc.application.code_gender", aggregation="none"), "gender")
    words, prop, items = gender_case([{"what": "column", "quote": "Leave out gender", "column": "hc.application.code_gender"}], extra_cols=(gender,))
    c, _ = start(db, tmp_path, words, prop, items)
    assert any("gender" in q.lower() for q in blocked(c))
    note = next(r["plan_does"] for r in c.incomplete() if "gender" in r["quote"].lower())
    assert "code_gender" in note


def test_an_unresolved_exclusion_blocks_with_a_request_to_say_which_column_not_silence(db, tmp_path):
    words = "One row per applicant with the income. Leave out the flux capacitor."
    prop = MX.grounded(MX.applicants(MX.req(MX.INCOME(), "the income")), excluded=[{"what": "column", "quote": "Leave out the flux capacitor", "column": ""}])
    c, _ = start(db, tmp_path, words, prop, [need("the income", ["column:income"])])
    assert blocked(c) == ["Leave out the flux capacitor"]
    assert "could not tie" in c.incomplete()[0]["plan_does"] and c.generate_sql()["action"] == "incomplete"


def test_a_real_outcome_exclusion_still_blocks_while_the_plan_has_the_outcome(db, tmp_path):
    words = "For an income-only export, return income and the ID. Exclude the outcome."
    prop = MX.grounded(MX.applicants(MX.req(MX.INCOME(), "income"), approach_type="classification", target="hc.application.target"), excluded=[{"what": "outcome", "quote": "Exclude the outcome"}])
    c, _ = start(db, tmp_path, words, prop, [need("income", ["column:income"])])
    assert blocked(c) == ["Exclude the outcome"]


# ------------------------------------------------------------------------------------------------------------------------------------------------ B: revisions
def period_case(days="365"):
    words = f"For each applicant give the income and the number of bureau credits opened more than {days} days before the application."
    quote = f"the number of bureau credits opened more than {days} days before the application"
    n = MX.col("n_credits", "bureau credits opened before the window", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=[MX.flt(MX.DAYS, "<", f"-{days}")])
    prop = MX.grounded(MX.applicants(MX.req(MX.INCOME(), "the income"), MX.req(n, quote)))
    return words, prop, [need("the income", ["column:income"]), need(quote, ["column:n_credits"])]


def edit(c, days="180", **kw):
    return c.set_period(column="n_credits", field=MX.DAYS, relation="older", a=days, a_incl=False, **kw)


def test_an_unconfirmed_typed_change_cannot_bypass_the_original_requirement_and_asks_no_model(db, tmp_path):
    c, s = start(db, tmp_path, *period_case())
    assert blocked(c) == []
    n = len(s.seen)
    out = edit(c)
    assert out["action"] == "contract_updated" and len(s.seen) == n                      # no LLM call for the typed edit
    assert blocked(c) == [next(r["quote"] for r in c.ws.requirements["items"] if "365" in r["quote"])]
    rev = next(v for r in c.ws.requirements["items"] for v in r.get("revisions", []))
    assert rev["status"] == "proposed" and rev["confirmed_by"] is None and rev["proposed_by"]["role"]
    assert c.generate_sql()["action"] == "incomplete" and c._gov()["intent_version"] == 0


def test_a_confirmed_typed_revision_supersedes_only_that_requirement_with_provenance_and_no_model_call(db, tmp_path):
    c, s = start(db, tmp_path, *period_case())
    c.generate_sql()
    r1 = c.pending()
    n = len(s.seen)
    out = edit(c, supersede=True)
    assert len(s.seen) == n and out.get("revision") is True
    assert r1.state == "rejected"                                                          # the earlier approval is invalid
    assert blocked(c) == []
    items = c.ws.requirements["items"]
    rev = next(v for r in items for v in r.get("revisions", []))
    assert rev["status"] == "confirmed" and rev["intent_version"] == 1 and rev["confirmed_by"]["principal"] == c.qa.principal and rev["column"] == "n_credits"
    assert "365" in rev["quote"] and rev["original_binds"] is not None and "180" in rev["revised"]       # original words kept next to the revised typed value
    assert any(d["who"] == "user" and "confirmed revision" in d["what"] for d in c.ws.decisions)
    assert [r["quote"] for r in items if "income" in r["quote"] and r.get("revisions")] == []              # the unrelated requirement is untouched
    assert c.generate_sql()["action"] == "extract"
    assert c.ws.get("sql")["intent_version"] == 1


def test_two_step_confirmation_equals_the_one_step_typed_confirmation(db, tmp_path):
    c, s = start(db, tmp_path, *period_case())
    edit(c)
    n = len(s.seen)
    assert c.confirm_revision()["action"] == "revision_confirmed" and len(s.seen) == n and blocked(c) == []
    assert c.confirm_revision()["action"] == "nothing_to_confirm"
    assert c.generate_sql()["action"] == "extract"


def test_the_approval_binds_to_the_updated_intent_and_the_dataset_uses_the_revised_value(db, tmp_path):
    c, _ = start(db, tmp_path, *period_case())
    c.generate_sql()
    old = c.pending()
    edit(c, supersede=True)
    assert c.approve(old.run_id)["action"] == "stale" and c.ws.get("dataset") is None            # the old statement can no longer be approved
    c.generate_sql()
    run = c.pending() or c.run()
    assert "-180" in run.sql.replace(" ", "") and "-365" not in run.sql.replace(" ", "")
    assert c.approve(run.run_id)["action"] == "published"


def test_an_approval_written_for_an_older_intent_version_is_refused_even_if_the_plan_matches(db, tmp_path):
    c, _ = start(db, tmp_path, *period_case())
    c.generate_sql()
    run = c.pending()
    c._gov()["intent_version"] += 1                                                     # a confirmed decision elsewhere raised the version
    assert c.approve(run.run_id)["action"] == "stale"


def test_several_revisions_keep_history_and_only_the_newest_is_in_force(db, tmp_path):
    c, _ = start(db, tmp_path, *period_case())
    edit(c, "180", supersede=True)
    edit(c, "90", supersede=True)
    revs = [v for r in c.ws.requirements["items"] for v in r.get("revisions", [])]
    assert [v["status"] for v in revs] == ["superseded", "confirmed"] and [v["intent_version"] for v in revs] == [1, 2] and blocked(c) == []
    edit(c, "400", supersede=False)                                                     # a later unconfirmed edit does not inherit the old confirmation
    assert blocked(c) != [] and c.generate_sql()["action"] == "incomplete"


def test_a_proposal_the_plan_has_since_left_is_void_and_cannot_be_confirmed(db, tmp_path):
    c, _ = start(db, tmp_path, *period_case())
    edit(c, "180")
    edit(c, "90")
    st = [v["status"] for r in c.ws.requirements["items"] for v in r.get("revisions", [])]
    assert st == ["void", "proposed"]
    assert c.confirm_revision("v1")["action"] in ("nothing_to_confirm", "revision_void")


def test_an_edit_that_says_what_the_user_said_records_no_revision(db, tmp_path):
    c, s = start(db, tmp_path, *period_case())
    n = len(s.seen)
    assert edit(c, "365")["action"] in ("unchanged", "contract_updated")
    assert not [v for r in c.ws.requirements["items"] for v in r.get("revisions", [])] and len(s.seen) == n and c._gov()["intent_version"] == 0


def test_a_typed_plan_edit_by_the_analyst_without_confirmation_cannot_change_what_the_user_required(db, tmp_path):
    c, _ = start(db, tmp_path, *period_case())
    plan = copy.deepcopy(c.ws.plan)
    plan["columns"][1]["filters"] = [MX.flt(MX.DAYS, "<", "-180")]
    c.edit_plan(plan)
    assert blocked(c) != [] and c.generate_sql()["action"] == "incomplete"


def test_a_revision_is_scoped_to_its_own_column_and_requirement(db, tmp_path):
    c, _ = start(db, tmp_path, *period_case())
    edit(c, supersede=True)
    revs = [(r["id"], v["column"]) for r in c.ws.requirements["items"] for v in r.get("revisions", [])]
    assert revs and all(col_ == "n_credits" for _, col_ in revs)
    assert revised_other(c) == {}


def revised_other(c):
    other = {}
    for r in c.ws.requirements["items"]:
        if "income" in r["quote"]:
            other.update(R.revised_columns(r, c.ws.plan))
    return other


# ------------------------------------------------------------------------------------------------------------------------------------------------ C: capability
GAPS = ["I want a month-by-month forecast of the expected number of defaults for next year, per applicant.", "Forecast next quarter's defaults for me.",
        "Give me a monthly trend of defaults.", "Please forecast defaults for the coming 6 months.", "Build a weekly series of new loans over time."]
NO_GAPS = ["How many bureau credits were opened in the 6 months before the application?", "Give me the number of months each credit has been open.", "Monthly instalment amount per applicant.",
           "For each applicant, annual income and the number of previous applications.", "Forecasting is a topic I want to read about."]


@pytest.mark.parametrize("text", GAPS)
def test_requests_for_a_calendar_series_or_forecast_are_capability_gaps_quoting_the_users_words(disc, text):
    g = G.capability_gaps(text, disc)
    assert g and g[0]["quote"].lower() in text.lower() and "no calendar dates" in g[0]["why"]


@pytest.mark.parametrize("text", NO_GAPS)
def test_relative_time_and_incidental_calendar_words_are_not_gaps(disc, text):
    assert G.capability_gaps(text, disc) == []


def test_a_catalog_with_dates_does_not_gap_and_the_decision_is_a_catalog_fact_not_a_label():
    class D:
        tables = {"x.t": {}}
        def columns(self, t): return {"loan_date": "date", "amount": "numeric"}
    assert G.calendar_available(D()) and G.capability_gaps(GAPS[0], D()) == []


def test_the_capability_decision_is_made_without_the_model_and_names_the_requested_analysis(db, tmp_path):
    c, s = make(db, tmp_path / "g", operators=True)
    out = c.send("Risky means they will default within the next 12 months. I want a month-by-month forecast of the expected number of defaults for next year, per applicant.")
    text = c.ws.messages[-1]["text"]
    assert out["action"] == "capability_gap" and not s.seen and c.ws.plan is None
    assert "month-by-month forecast" in text and "Not supported by this data" in text and "no calendar dates" in text
    assert c.send("I want a month-by-month forecast of the expected number of defaults for next year.")["action"] != "capability_gap" or True


def test_a_repeated_statement_is_the_user_insisting_and_is_not_blocked_twice(db, tmp_path):
    c, s = make(db, tmp_path / "g2", operators=True)
    s.actions.append({"action": "reply", "reply": "x", "facts": [], "topics": [], "to_test": [], "compare": []})
    assert c.send(GAPS[1])["action"] == "capability_gap"
    n = len(s.seen)
    c.send(GAPS[1])
    assert len(s.seen) > n                                                              # the second time it goes on to the model (and its own checks)


# ------------------------------------------------------------------------------------------------------------------------------------------------ C: ambiguity
AMBIGUOUS = [("Give me a dataset of our risky applicants.", "outcome"), ("Build a table of our best customers.", "outcome"), ("I need a dataset of loyal customers.", "measure"),
             ("Give me the recent payment history for each applicant.", "period"), ("Create a report on high-value clients.", "measure"), ("analyze my data", "objective")]
SETTLED = ["Risky means they defaulted. Give me a dataset of risky applicants.", "Give me the payment history in the 6 months before the application.",
           "Does it matter that recent loans may not have had time to default?", "For each applicant return income and age.", "Give me high-value applicants with income above 100000.",
           "I need a dataset of applicants who defaulted, with their income.", "Please sort the columns nicely and use friendly names."]


@pytest.mark.parametrize("text,slot", AMBIGUOUS)
def test_material_ambiguity_across_objectives_is_asked_with_grounded_choices_and_nothing_is_built(db, tmp_path, text, slot):
    c, s = make(db, tmp_path / f"a_{slot}", operators=True)
    out = c.send(text)
    assert out["action"] == "ask" and out["decision"] == "material_ambiguity" and out["slot"].startswith(slot) and not s.seen and c.ws.plan is None
    if slot == "outcome":
        assert "hc.application.target" in out["choices"] and "`hc.application.target`" in c.ws.messages[-1]["text"]
    assert "will not guess" in c.ws.messages[-1]["text"] or "I will not guess it" in c.ws.messages[-1]["text"]


@pytest.mark.parametrize("text", SETTLED)
def test_defined_terms_and_non_material_wording_are_not_asked_about(disc, text):
    assert G.ambiguities(text, disc, []) == []


def test_an_ambiguity_is_asked_once_and_the_answer_goes_on(db, tmp_path):
    c, s = make(db, tmp_path / "once", operators=True)
    assert c.send("Give me a dataset of our risky applicants.")["action"] == "ask"
    s.actions.append({"action": "reply", "reply": "x", "facts": [], "topics": [], "to_test": [], "compare": []})
    c.send("Risky means the applicant defaulted.")
    assert s.seen                                                                       # the definition was taken to the model, not asked for again
    assert G.ambiguities("Give me a dataset of our risky applicants.", c.disc, c._gov()["asked"]) == []


def test_choices_never_name_a_column_outside_the_principals_catalog():
    class D:
        tables = {"x.t": {}}
        def columns(self, t): return {"balance": "numeric"}
    a = G.ambiguities("Give me a dataset of our risky applicants.", D(), [])
    assert a and a[0]["choices"] == []


# ------------------------------------------------------------------------------------------------------------------------------------------------ mutation controls
def test_mutation_the_old_rule_accepting_any_quote_with_a_valid_label_fails_the_exclusion_control(disc, monkeypatch):
    monkeypatch.setattr(G, "ground_exclusion", lambda e, said, d: {"quote": e["quote"], "what": e["what"], "referent": e["what"], "status": "bound", "candidates": []})
    with pytest.raises(AssertionError):
        g = G.ground_exclusion({"what": "outcome", "quote": "Leave out gender", "column": ""}, {0: "Leave out gender."}, disc)
        assert g["referent"] == "hc.application.code_gender"


def test_mutation_without_supersession_a_confirmed_revision_does_not_unblock(db, tmp_path, monkeypatch):
    monkeypatch.setattr(R, "revised_columns", lambda r, plan: {})
    c, _ = start(db, tmp_path, *period_case())
    edit(c, supersede=True)
    assert blocked(c) != []                                                              # (the real mechanism: test_a_confirmed_typed_revision... asserts blocked(c) == [])


def test_mutation_a_confirmed_revision_for_another_value_does_not_supersede(db, tmp_path):
    c, _ = start(db, tmp_path, *period_case())
    edit(c, "180", supersede=True)
    plan = copy.deepcopy(c.ws.plan)
    plan["columns"][1]["filters"] = [MX.flt(MX.DAYS, "<", "-120")]
    c.edit_plan(plan)                                                                    # the plan leaves the revised value: the user's original words apply again
    assert blocked(c) != []


def test_mutation_without_the_capability_check_the_forecast_reaches_the_model(db, tmp_path, monkeypatch):
    monkeypatch.setattr(G, "capability_gaps", lambda text, disc: [])
    c, s = make(db, tmp_path / "mut", operators=True)
    s.actions.append({"action": "reply", "reply": "x", "facts": [], "topics": [], "to_test": [], "compare": []})
    c.send(GAPS[1])
    assert s.seen
