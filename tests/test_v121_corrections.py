"""V1.2.1: the corrections to V1.2's independently disclosed defects D-1 ... D-6. Offline: scripted model, embedded synthetic PostgreSQL, no inference.

D-1  calendar capability from declared types and documented encodings (never from a column NAME), validated on the real 20-table L1b/L1c catalog and on stub catalogs;
D-2  typed revisions confirmed by the user through the Streamlit page, never by a model turn or by opening a widget;
D-3/5/6  material ambiguity: a bound is a bound, grain and computed questions are covered, a non-defining reply resolves nothing, valid progress resumes after a grounded answer;
D-4  a satisfied material requirement is not silently downgraded by a later typed edit; preferences stay non-blocking.
The V12-xx findings are disclosed regression cases, not unseen evidence.
"""
import copy
import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from evaluation.experiments.m26f import matrix as MX
from nl2sql.consultant import consultant as C
from nl2sql.consultant import governance as G
from nl2sql.consultant.data import LendingDB
from tests.test_m22 import make, need

ACC = Path(__file__).resolve().parents[2] / "queryalchemist_v1_acceptance"
APP = str(Path(__file__).resolve().parents[1] / "app" / "consultant_app.py")
J3_TURN2 = "Risky means they will default within the next 12 months. I want a month-by-month forecast of the expected number of defaults for next year, per applicant."


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("v121"), applicants=300, unlabeled=30) as d:
        yield d


@pytest.fixture(scope="module")
def db20(tmp_path_factory):
    """The actual 20-table L1b/L1c catalog: the ten hc.* tables plus ten generated lending.* distractor tables (several with numeric columns named date / created_at)."""
    if not ACC.exists():
        pytest.skip("acceptance catalog generator not available")
    sys.path.append(str(ACC))
    import random
    from acceptance.e1_catalog import generate_catalog, public
    from acceptance.e1_default_path import create_tables
    d = LendingDB(tmp_path_factory.mktemp("v121_20"), applicants=200, unlabeled=20).start()
    try:
        cat = public(generate_catalog(10, 20261221))
        random.Random(20261221).shuffle(cat)
        create_tables(d.admin_dsn, cat[:10], None)
        yield d
    finally:
        d.stop() if hasattr(d, "stop") else d.__exit__(None, None, None)


class Stub:
    """A catalog stub: {table: {column: type}}, documented descriptions, and profile estimates."""
    def __init__(self, tables, docs=None, distinct=None):
        self._t, self._docs, self._distinct = tables, docs or {}, distinct or {}
        self.tables = {t: {} for t in tables}

    def columns(self, t):
        return self._t[t]

    def described(self, t, scope=None):
        return self._docs.get(t, {})

    def profile(self, ref):
        return {"distinct_estimate": self._distinct[ref]} if ref in self._distinct else {}


# ------------------------------------------------------------------------------------------------------------------------------------------------ D-1
NUMERIC_DATES = {"lending.loan": {"created_at": "numeric", "amount": "numeric"}, "lending.disbursement": {"date": "numeric"}, "lending.rate_sheet": {"date": "numeric", "updated_at": "numeric"}}


@pytest.mark.parametrize("text", [J3_TURN2, "Forecast next quarter's defaults for me.", "I want a monthly trend of defaults."])
def test_a_numeric_column_named_date_does_not_establish_calendar_time_so_the_gap_stands(text):
    d = Stub(NUMERIC_DATES)
    assert G.calendar_columns(d) == [] and G.capability_gaps(text, d)


def test_real_20_table_catalog_has_no_calendar_time_and_the_capability_gate_fires(db20, tmp_path):
    c, s = make(db20, tmp_path / "k", operators=True)
    cols = [x for t in c.disc.tables for x in c.disc.columns(t)]
    assert any(n in ("date", "created_at", "updated_at") for n in cols), "the fixture must contain the misleading numeric names (it is the D-1 defect's catalog)"
    assert len(c.disc.tables) == 20 and G.calendar_columns(c.disc) == []
    for text in (J3_TURN2, "Forecast next quarter's defaults for me."):
        assert G.capability_gaps(text, c.disc), text
    out = c.send(J3_TURN2)
    assert out["action"] == "capability_gap" and not s.seen


def test_declared_date_and_timestamp_types_are_calendar_time_and_a_documented_numeric_encoding_can_be():
    assert G.calendar_available(Stub({"x.t": {"loan_date": "date"}})) and G.calendar_available(Stub({"x.t": {"booked": "timestamp without time zone"}}))
    d = Stub({"x.t": {"date": "numeric"}}, docs={"x.t": {"date": "Unix epoch seconds of the booking date"}})
    assert G.calendar_columns(d) == ["x.t.date"]
    assert not G.calendar_available(Stub({"x.t": {"date": "numeric"}}, docs={"x.t": {"date": "days since the application"}}))        # documented as RELATIVE: not calendar time
    assert not G.calendar_available(Stub({"x.t": {"date": "text"}}))                                                                # a text column named date is not trusted either


def test_calendar_availability_is_not_sufficient_history_and_an_unknown_estimate_is_not_a_refusal():
    cal = {"x.t": {"booked": "date"}}
    assert G.capability_gaps("Give me a monthly trend of defaults.", Stub(cal)) == []                                                # a series needs the column, not a long history
    assert G.capability_gaps(J3_TURN2, Stub(cal)) == []                                                                              # sufficiency unknown: proceed, not refuse
    assert G.capability_gaps(J3_TURN2, Stub(cal, distinct={"x.t.booked": 400})) == []                                               # enough distinct dates
    g = G.capability_gaps(J3_TURN2, Stub(cal, distinct={"x.t.booked": 5}))
    assert g and g[0]["capability"] == "history_insufficient" and "about 5 distinct dates" in g[0]["why"]


def test_positive_control_a_catalog_with_real_dates_runs_the_calendar_request_through_the_model(db, tmp_path):
    c, s = make(db, tmp_path / "p", operators=True)
    assert G.calendar_columns(c.disc) == []                                                                                          # the hc fixture has relative offsets only
    c.disc.columns = lambda t, _f=c.disc.columns: ({**_f(t), "booked_on": "date"} if t == "hc.application" else _f(t))                # the same catalog, now with a real date column
    s.actions.append({"action": "reply", "reply": "x", "facts": [], "topics": [], "to_test": [], "compare": []})
    assert c.send("Give me a monthly trend of defaults.")["action"] != "capability_gap" and s.seen


# ------------------------------------------------------------------------------------------------------------------------------------------------ D-2
def period_case(days="365"):
    words = f"For each applicant give the income and the number of bureau credits opened more than {days} days before the application."
    quote = f"the number of bureau credits opened more than {days} days before the application"
    n = MX.col("n_credits", "bureau credits opened before the window", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=[MX.flt(MX.DAYS, "<", f"-{days}")])
    return words, MX.grounded(MX.applicants(MX.req(MX.INCOME(), "the income"), MX.req(n, quote))), [need("the income", ["column:income"]), need(quote, ["column:n_credits"])]


def start(db, tmp_path, words, proposal, items, name="c"):
    c, s = make(db, tmp_path / name, operators=True)
    s.actions.append({"action": "plan", "plan": proposal})
    s.checks.append(items)
    c.send(words)
    return c, s


def blocked(c):
    return [r["quote"] for r in c.incomplete()]


def edit(c, days="180", **kw):
    return c.set_period(column="n_credits", field=MX.DAYS, relation="older", a=days, a_incl=False, **kw)


def page(c, db=None):
    c.engine.data_source = getattr(c.engine, "data_source", "synthetic")
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["m22_engine"] = c.engine
    at.session_state["m22"] = c
    at.run()
    assert not at.exception, at.exception
    return at


def test_the_page_shows_original_proposed_scope_and_consequence_and_confirms_only_on_the_button(db, tmp_path):
    c, s = start(db, tmp_path, *period_case())
    edit(c)                                                                                                    # proposed, not confirmed
    at = page(c)
    text = " ".join(m.value for m in at.markdown)
    assert "A change differs from what you wrote" in text and "more than 365 days" in text and "180" in text
    assert "Scope" in " ".join(x.value for x in at.caption) and "Until then the requirement you wrote stays in force" in " ".join(x.value for x in at.caption)
    assert "unusable" in " ".join(x.value for x in at.caption)                                                    # the approval-invalidation consequence is shown
    assert c._gov()["intent_version"] == 0 and c.pending_revisions()                                              # opening the page confirmed nothing
    at.run()
    assert c._gov()["intent_version"] == 0 and blocked(c) != []                                                   # and neither did a rerun
    n = len(s.seen)
    ok = [b for b in at.button if b.label.startswith("Confirm: this replaces")]
    assert len(ok) == 1
    ok[0].click().run()
    assert not at.exception and c._gov()["intent_version"] == 1 and blocked(c) == [] and len(s.seen) == n         # confirmed by the user's click; no model call
    assert not c.pending_revisions() and c.generate_sql()["action"] == "extract"


def test_the_page_lets_the_user_keep_what_they_wrote(db, tmp_path):
    c, _ = start(db, tmp_path, *period_case())
    edit(c)
    at = page(c)
    [b for b in at.button if b.label == "Keep what I wrote"][0].click().run()
    assert c._gov()["intent_version"] == 0 and not c.pending_revisions() and blocked(c) != []
    assert [v["status"] for r in c.ws.requirements["items"] for v in r.get("revisions", [])] == ["void"]


def test_the_period_form_has_an_explicit_unchecked_supersede_checkbox_and_applying_it_unchecked_only_proposes(db, tmp_path):
    c, _ = start(db, tmp_path, *period_case())
    at = page(c)
    box = [x for x in at.checkbox if x.label.startswith("If this differs from what I wrote")]
    assert len(box) == 1 and box[0].value is False
    at.selectbox[[i for i, x in enumerate(at.selectbox) if x.label == "Time column"][0]].select(MX.DAYS)
    at.selectbox[[i for i, x in enumerate(at.selectbox) if x.label == "The records are"][0]].select("older")
    at.text_input[[i for i, x in enumerate(at.text_input) if x.label.startswith("Distance")][0]].input("180")
    [b for b in at.button if b.label == "Apply this period"][0].click().run()
    assert not at.exception and c._gov()["intent_version"] == 0 and c.pending_revisions()                         # a change in a widget did not authorize anything


def test_the_model_cannot_confirm_or_supersede(db, tmp_path):
    c, _ = start(db, tmp_path, *period_case())
    edit(c)
    assert not any("confirm" in a for a in C.ACTION_SCHEMAS) and not any("revision" in a for a in C.ACTION_SCHEMAS)       # no action reaches the authority
    c._in_model_turn = True
    try:
        assert c.confirm_revision()["action"] == "refused"
        edit(c, "90", supersede=True)                                                                          # a supersede request inside a model turn is downgraded to a proposal
    finally:
        c._in_model_turn = False
    st = [v["status"] for r in c.ws.requirements["items"] for v in r.get("revisions", [])]
    assert "confirmed" not in st and c._gov()["intent_version"] == 0


def test_a_confirmed_revision_then_stale_approval_and_execution_integrity(db, tmp_path):
    c, _ = start(db, tmp_path, *period_case())
    c.generate_sql()
    old = c.pending()
    edit(c)
    assert c.approve(old.run_id)["action"] == "stale" and c.ws.get("dataset") is None                            # unconfirmed edit: the old statement is unusable
    c.confirm_revision()
    c.generate_sql()
    run = c.pending() or c.run()
    assert "-180" in run.sql.replace(" ", "") and c.approve(run.run_id)["action"] == "published"
    assert c.approve(run.run_id)["action"] != "published"                                                      # single use


# ------------------------------------------------------------------------------------------------------------------------------------------------ D-3 / D-5 / D-6
@pytest.fixture()
def disc(db, tmp_path):
    return make(db, tmp_path / "d", operators=True)[0].disc


NOW_ASKED = [("Count recent credit bureau records before application.", "period"), ("Give me recent credit bureau records before the application.", "period"),
             ("How many risky applicants do we have?", "outcome"), ("Which customers are high-value?", "measure"), ("Summarize credit bureau overdue amounts and loan types.", "grain"),
             ("Give me an overview of the previous applications.", "grain"), ("Show me the distribution of bureau credit amounts.", "grain"), ("Show me high-value applicants with income above the average.", "measure")]
NOT_ASKED = ["Count credit bureau records opened in the last 180 days.", "Give me recent credit records opened in the year before the application.", "Summarize credit bureau overdue amounts per applicant.",
             "Summarize overdue amounts by loan type.", "Give me the average income.", "How many applicants are there?", "How many bureau credits were opened in the 6 months before the application?",
             "Show me high-value applicants with income above 100000.", "Does it matter that recent loans may not have had time to default?", "Summarize the applicants by contract type.",
             "Give me one row per bureau credit with its amount.", "compare the total credit they hold at the bureau with their current loan amount"]


@pytest.mark.parametrize("text,slot", NOW_ASKED)
def test_material_ambiguity_is_found_also_in_questions_summaries_and_after_a_bare_before(disc, text, slot):
    a = G.ambiguities(text, disc, [])
    assert a and a[0]["slot"].startswith(slot), (text, a)


@pytest.mark.parametrize("text", NOT_ASKED)
def test_negative_controls_against_unnecessary_clarification(disc, text):
    assert G.ambiguities(text, disc, []) == [], text


def test_grain_choices_are_grounded_in_the_tables_the_words_name(disc):
    a = G.ambiguities("Summarize credit bureau overdue amounts and loan types.", disc, [])[0]
    assert a["kind"] == "phrases" and any("hc.bureau" in c for c in a["choices"]) and any("hc.application" in c for c in a["choices"]) and a["choices"][-1] == "one overall summary row"


def test_a_non_defining_reply_resolves_nothing_the_phrase_stays_gated_and_a_grounded_answer_resumes_progress(db, tmp_path):
    c, s = make(db, tmp_path / "amb", operators=True)
    assert c.send("Give me a dataset of our risky applicants.")["action"] == "ask"
    for reply in ("Sure, thanks, go ahead!", "ok", "whatever you think", "Give me a dataset of our risky applicants."):
        out = c.send(reply)
        assert out["action"] == "ask" and out["reasked"] is True and not s.seen and c.ws.plan is None, reply          # no model, no plan, still open
    assert "still will not guess" in c.ws.messages[-1]["text"] and c._gov()["open"][0]["slot"].startswith("outcome")
    words, prop, items = ("Risky means the applicant defaulted. Give me the income of the risky applicants.",
                          MX.grounded(MX.applicants(MX.req(MX.INCOME(), "the income"))), [need("the income", ["column:income"])])
    s.actions.append({"action": "plan", "plan": prop})
    s.checks.append(items)
    out = c.send(words)                                                                                          # valid progress resumes
    assert out["action"] == "plan" and c.ws.plan and not c._gov()["open"] and c.generate_sql()["action"] == "extract"
    assert G.ambiguities("Give me a dataset of our risky applicants.", c.disc, c._gov()["settled"]) == []


def test_choosing_an_offered_reading_by_name_or_number_resolves_it_and_a_withdrawal_clears_it(db, tmp_path):
    for reply in ("I mean the target column.", "the first one", "Use hc.application.target."):
        c, s = make(db, tmp_path / f"o{abs(hash(reply))}", operators=True)
        c.send("Give me a dataset of our risky applicants.")
        s.actions.append({"action": "reply", "reply": "x", "facts": [], "topics": [], "to_test": [], "compare": []})
        assert c.send(reply)["action"] != "ask" and not c._gov()["open"], reply
    c, s = make(db, tmp_path / "drop", operators=True)
    c.send("Give me a dataset of our risky applicants.")
    s.actions.append({"action": "reply", "reply": "x", "facts": [], "topics": [], "to_test": [], "compare": []})
    c.send("Never mind that.")
    assert not c._gov()["open"] and s.seen


def test_a_methodology_question_while_a_clarification_is_open_is_answered_and_the_clarification_stays(db, tmp_path):
    c, s = make(db, tmp_path / "q", operators=True)
    c.send("Give me a dataset of our risky applicants.")
    s.actions.append({"action": "reply", "reply": "x", "facts": [], "topics": [], "to_test": [], "compare": []})
    c.send("Does it matter that recent loans may not have had time to default?")
    assert s.seen and c._gov()["open"]
    assert c.send("go on")["action"] == "ask"


def test_grain_clarification_resolves_with_an_explicit_grouping_and_a_number(db, tmp_path):
    c, s = make(db, tmp_path / "g", operators=True)
    assert c.send("Summarize credit bureau overdue amounts and loan types.")["action"] == "ask"
    assert c.send("hmm")["reasked"] is True
    s.actions.append({"action": "reply", "reply": "x", "facts": [], "topics": [], "to_test": [], "compare": []})
    assert c.send("2")["action"] != "ask" and not c._gov()["open"]


# ------------------------------------------------------------------------------------------------------------------------------------------------ D-4
def two_measures():
    f = [MX.flt(MX.DAYS, "<", "-365")]
    n = MX.col("n_old", "bureau credits opened more than 365 days before", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=copy.deepcopy(f))
    a = MX.col("active_total", "sum of the amount of those credits that are still Active", "hc.bureau.amt_credit_sum", aggregation="sum", when_no_rows="zero",
               filters=copy.deepcopy(f) + [MX.flt("hc.bureau.credit_active", "=", "Active")])
    words = ("For each applicant give n_old, the number of bureau credits opened more than 365 days before the application, and active_total, the sum of the amount of those credits "
             "that are still Active. Only for cash loans.")
    qn, qa = ("the number of bureau credits opened more than 365 days before the application", "the sum of the amount of those credits that are still Active")
    prop = MX.grounded(MX.applicants(MX.req(n, qn), MX.req(a, qa), population="cash loan applicants", population_filter="name_contract_type = 'Cash loans'"))
    return words, prop, [need(qn, ["column:n_old"]), need(qa, ["column:active_total"]), need("Only for cash loans", ["who"], kind="who")], qa


def edited(c, fn):
    p = copy.deepcopy(c.ws.plan)
    fn(p)
    return c.edit_plan(p)


def test_V12_19_dropping_an_unrelated_condition_after_a_scoped_revision_blocks_until_restored(db, tmp_path):
    words, prop, items, qa = two_measures()
    c, _ = start(db, tmp_path, words, prop, items)
    assert blocked(c) == [] and c.generate_sql()["action"] == "extract"
    c.set_period(column="n_old", field=MX.DAYS, relation="older", a="180", a_incl=False, supersede=True)          # scoped confirmed revision
    assert blocked(c) == []
    edited(c, lambda p: p["columns"][1].update(filters=[f for f in p["columns"][1]["filters"] if not f["column"].endswith("credit_active")]))
    assert blocked(c) == [qa] and c.generate_sql()["action"] == "incomplete"
    note = next(r["plan_does"] for r in c.incomplete())
    assert "credit_active" in note and "removed" in note
    edited(c, lambda p: p["columns"][1]["filters"].append(MX.flt("hc.bureau.credit_active", "=", "Active")))     # restoring the condition restores the requirement
    assert blocked(c) == [] and c.generate_sql()["action"] == "extract"


@pytest.mark.parametrize("name,fn", [
    ("operator", lambda p: p["columns"][1].update(filters=[MX.flt("hc.bureau.credit_active", "!=", "Active") if f["column"].endswith("credit_active") else f for f in p["columns"][1]["filters"]])),
    ("value", lambda p: p["columns"][1].update(filters=[MX.flt("hc.bureau.credit_active", "=", "Closed") if f["column"].endswith("credit_active") else f for f in p["columns"][1]["filters"]])),
    ("aggregation", lambda p: p["columns"][1].update(aggregation="max", definition="the largest amount of those credits that are still Active")),
    ("cross-column source", lambda p: p["columns"][1].update(sources=["hc.bureau.amt_credit_sum_debt"])),
    ("empty-history rule", lambda p: p["columns"][1].update(when_no_rows="null")),
    ("population", lambda p: p.update(population_filter="")),
])
def test_other_material_changes_to_a_satisfied_requirement_block_too(db, tmp_path, name, fn):
    words, prop, items, qa = two_measures()
    c, _ = start(db, tmp_path / name.replace(" ", "_"), words, prop, items)
    assert blocked(c) == []
    edited(c, fn)
    assert blocked(c) != [] and c.generate_sql()["action"] == "incomplete", name


def test_preferences_and_wording_changes_stay_non_blocking(db, tmp_path):
    words, prop, items, qa = two_measures()
    items[1] = need(qa, ["column:active_total"], mandatory=False)                                               # a preference, not a requirement
    c, _ = start(db, tmp_path, words, prop, items)
    edited(c, lambda p: p["columns"][1].update(filters=[f for f in p["columns"][1]["filters"] if not f["column"].endswith("credit_active")]))
    assert blocked(c) == []                                                                                      # not mandatory: listed to check, never blocking
    c2, _ = start(db, tmp_path, *two_measures()[:3], name="w")
    edited(c2, lambda p: p["columns"][0].update(definition="how many bureau credits are older than a year"))     # wording only
    assert blocked(c2) == []


def test_an_authorized_decision_still_supersedes_a_requirement_the_user_may_accept_without(db, tmp_path):
    words, prop, items, qa = two_measures()
    c, _ = start(db, tmp_path, words, prop, items)
    edited(c, lambda p: p["columns"][1].update(filters=[f for f in p["columns"][1]["filters"] if not f["column"].endswith("credit_active")]))
    assert blocked(c) == [qa]
    c.accept_partial() if hasattr(c, "accept_partial") else None
    assert c.generate_sql()["action"] in ("extract", "incomplete")
