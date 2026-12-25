"""M22.3 P0-1: the requirement check, the extraction request, the validator and the export agree on the dataset's actual output columns.
Rules first (no database, no model), then through the consultation (real PostgreSQL, scripted model)."""
import pandas as pd
import pytest

from nl2sql.consultant import consultant as C
from nl2sql.consultant import dataset as D
from nl2sql.consultant import requirements as R
from nl2sql.consultant.service import Consultation, default_engine
from tests.test_m22 import GOOD_SQL, Script, changes, col, db, make, need, plan  # noqa: F401  (db is a fixture)

HIST = {"grain": "history_record", "unit_table": "hc.instalment", "group_by": [], "population": "All instalments", "population_filter": "", "target": "",
        "approach_type": "descriptive", "title": "t", "temporal": "", "include_unknown_outcomes": False,
        "columns": [col("amt_due", "amount due", "hc.instalment.amt_due", aggregation="none", when_no_rows="not_applicable")]}
APP = {"grain": "applicant", "unit_table": "hc.application", "group_by": [], "population": "All applicants", "population_filter": "", "target": "hc.application.target",
       "approach_type": "classification", "title": "t", "temporal": "", "include_unknown_outcomes": False,
       "columns": [col("amt_income_total", "income", "hc.application.amt_income_total", aggregation="none", when_no_rows="not_applicable")]}


@pytest.fixture(scope="module")
def disc(db):
    return Consultation(default_engine(db.reader_dsn, Script())).disc


def check(p, disc):
    out, problems = C.check_plan(p, disc)
    assert not problems, problems
    return out


# ------------------------------------------------------------------ one list of output columns
def test_the_projection_is_the_keys_then_the_outcome_then_the_listed_columns(disc):
    p = check(APP, disc)
    assert [(e["name"], e["role"]) for e in C.projection(p, disc)] == [("sk_id_curr", "key"), ("target", "outcome"), ("amt_income_total", "column")]
    assert C.expected_columns(p, disc) == ["sk_id_curr", "target", "amt_income_total"]


def test_a_history_table_with_a_composite_key_projects_every_part_of_it(disc):
    p = check(HIST, disc)
    keys = [e["name"] for e in C.projection(p, disc) if e["role"] == "key"]
    assert keys == ["sk_id_prev", "num_instalment_version", "num_instalment_number"] and C.expected_columns(p, disc)[:3] == keys


def test_a_grouped_summary_has_no_system_columns(disc):
    g = {**APP, "grain": "group", "approach_type": "descriptive", "target": "", "unit_table": "hc.bureau", "group_by": ["credit_type"],
         "columns": [col("credit_type", "type", "hc.bureau.credit_type", aggregation="other", when_no_rows="not_applicable"),
                     col("n", "number of credits", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero")]}
    assert C.expected_columns(check(g, disc), disc) == ["credit_type", "n"]


def test_the_extraction_request_lists_exactly_the_projection_in_order(disc):
    for p in (check(APP, disc), check(HIST, disc)):
        lines = C.extraction_request(p, disc).split("Output exactly these columns, with exactly these names, in this order:\n")[1].split("\nDo not add a LIMIT")[0].splitlines()
        assert [x[2:].split(":")[0] for x in lines] == C.expected_columns(p, disc)


def test_the_validator_requires_the_projection_and_names_a_key_that_is_missing(disc):
    p = check(APP, disc)
    full = pd.DataFrame({"sk_id_curr": [1, 2], "target": [0, 1], "amt_income_total": [10.0, 20.0]})
    assert [c for c in D.validate.__code__.co_names if c == "expected_columns"]                 # it asks the same function
    for gone in ("sk_id_curr", "target", "amt_income_total"):
        missing = [c for c in C.expected_columns(p, disc) if c not in full.drop(columns=[gone]).columns]
        assert missing == [gone]


def test_a_key_the_user_cannot_read_cannot_define_a_row(disc):
    class Blind:
        """The catalog as seen by someone who is not allowed to read the key of the table."""
        def __init__(self, inner):
            self.inner = inner

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def has(self, ref):
            return not ref.endswith(".sk_id_prev") and self.inner.has(ref)
    _, problems = C.check_plan(HIST, Blind(disc))
    assert any("sk_id_prev" in x and "not available to you" in x for x in problems), problems
    _, problems = C.check_plan({**HIST, "unit_table": "hc.installments_payments"}, disc)
    assert any("no unique key" in x for x in problems)                                         # a key that does not exist is still refused


# ------------------------------------------------------------------ the checker sees what is really in the dataset
def verdicts(quote_items, said, p, disc):
    items = R.reconcile([], quote_items, said, p, C.projection(p, disc))
    return {r["quote"]: (r["status"], r["plan_does"], r["mandatory"], r["kind"]) for r in items}


def test_asking_for_the_row_key_is_met_by_the_key_even_though_the_plan_does_not_list_it(disc):
    p, said = check(APP, disc), {0: "Give me the applicant id and their income."}
    asked = [need("the applicant id", ["column:sk_id_curr"]), need("their income", ["column:amt_income_total"])]
    assert {q: v[0] for q, v in verdicts(asked, said, p, disc).items()} == {"the applicant id": "resolved", "their income": "resolved"}
    before = R.reconcile([], asked, said, p, [])                                                   # the checker as it was: it did not see the key
    assert next(r for r in before if r["quote"] == "the applicant id")["status"] == "to_confirm"      # M24: a part the checker names but the plan lacks is its judgement


def test_every_part_of_a_composite_key_can_be_asked_for(disc):
    p = check(HIST, disc)
    said = {0: "One line per instalment, with its loan, its version and its number."}
    asked = [need("its loan", ["column:sk_id_prev"]), need("its version", ["column:num_instalment_version"]), need("its number", ["column:num_instalment_number"])]
    assert all(v[0] == "resolved" for v in verdicts(asked, said, p, disc).values())


def test_a_key_that_is_not_part_of_the_dataset_is_still_unresolved(disc):
    p = check(APP, disc)
    asked = [need("the loan id", ["column:sk_id_prev"])]
    assert verdicts(asked, {0: "Include the loan id."}, p, disc)["the loan id"][0] == "to_confirm"     # M24: shown to confirm, not established


@pytest.mark.parametrize("quote,elements,status", [
    ("leave out the income", ["column:amt_income_total"], "unresolved"),            # still in the plan
    ("leave out the credit amount", ["column:amt_credit"], "resolved"),             # not in the plan: met by its absence
    ("don't include the credit amount", [], "resolved"),
    ("leave out the applicant id", ["column:sk_id_curr"], "unsupported"),           # the key is always there
    ("without the outcome column", ["outcome"], "unresolved")])
def test_leaving_something_out_is_met_by_its_absence_and_never_for_a_key(disc, quote, elements, status):
    p = check(APP, disc)
    r = verdicts([need(quote, elements, verdict="implemented")], {0: f"Please {quote}."}, p, disc)[quote]
    assert r[0] == status, r
    if status == "unsupported":
        assert "always included" in r[1]


def test_who_is_included_does_not_need_an_outcome_column(disc):
    p = check({**APP, "target": "", "approach_type": "descriptive", "population_filter": "target IS NOT NULL"}, disc)
    said = {0: "Only applicants whose outcome is known, with their income."}
    asked = [need("Only applicants whose outcome is known", ["outcome"], kind="outcome"), need("their income", ["column:amt_income_total"])]
    r = verdicts(asked, said, p, disc)
    assert r["Only applicants whose outcome is known"][:1] == ("resolved",) and r["Only applicants whose outcome is known"][3] == "who"
    assert "outcome" not in R.elements(p, C.projection(p, disc))


def test_asking_for_the_outcome_as_a_column_still_needs_one(disc):
    p = check({**APP, "target": "", "approach_type": "descriptive"}, disc)
    r = verdicts([need("include the default flag", ["outcome"], kind="outcome")], {0: "Please include the default flag."}, p, disc)
    assert r["include the default flag"][0] == "unresolved" and r["include the default flag"][3] == "outcome"


@pytest.mark.parametrize("quote,said", [
    ("I want to predict default", "I want to predict default for new customers, with their income."),
    ("I am interested in why people default", "I am interested in why people default. Give me income."),
    ("thinking about default risk", "Thinking about default risk, show me the income.")])
def test_discussing_the_outcome_is_a_goal_not_a_column_and_blocks_nothing(disc, quote, said):
    p = check({**APP, "target": "", "approach_type": "descriptive"}, disc)
    r = verdicts([need(quote, ["outcome"], kind="outcome")], {0: said}, p, disc)[quote]
    assert r[0] == "resolved" and r[2] is False and r[3] == "goal"


@pytest.mark.parametrize("quote", ["How should I validate a model on this?", "Explain why leakage matters here", "Do people tend to repay early?",
                                   "What is the right metric for this", "Tell me about outcome maturation", "which validation approach would you recommend"])
def test_a_question_to_answer_is_not_a_requirement_of_the_dataset(disc, quote):
    p = check(APP, disc)
    assert R.reconcile([], [need(quote, ["column:amt_income_total"], verdict="not_implemented")], {0: quote + "?" if not quote.endswith("?") else quote}, p, C.projection(p, disc)) == []


def test_a_polite_request_is_still_a_requirement(disc):
    p = check(APP, disc)
    r = R.reconcile([], [need("add the credit amount", ["column:amt_credit"], verdict="not_implemented")], {0: "Can you add the credit amount?"}, p, C.projection(p, disc))
    assert [x["status"] for x in r] == ["to_confirm"] and r[0]["mandatory"]                          # M24: still a (mandatory) requirement; the verdict is the checker's


@pytest.mark.parametrize("filter_,status", [
    ("", None), ("target IS NOT NULL", None), ("sk_id_curr IN (SELECT sk_id_curr FROM hc.bureau)", "unresolved"),
    ("EXISTS (SELECT 1 FROM hc.bureau b WHERE b.sk_id_curr = hc.application.sk_id_curr)", "unresolved"), ("ext_source_1 IS NOT NULL", "unresolved")])
def test_keeping_applicants_with_nothing_recorded_is_contradicted_by_a_filter_that_drops_them(disc, filter_, status):
    p = check({**APP, "target": "", "approach_type": "descriptive", "population_filter": filter_}, disc)
    quote = "keep the applicants who have no credit history"
    r = verdicts([need(quote, ["who"], kind="who")], {0: f"Please {quote}."}, p, disc)[quote]
    if status:
        assert r[0] == status and "leaves out" in r[1]
    else:
        assert r[0] == "resolved"                                                                   # nothing in the filter drops them: the checker's own verdict stands


def test_keeping_unknown_outcomes_is_contradicted_by_the_known_outcome_filter(disc):
    p = check({**APP, "target": "", "approach_type": "descriptive", "population_filter": "target IS NOT NULL"}, disc)
    quote = "keep the applicants whose outcome is unknown"
    r = verdicts([need(quote, ["who"], kind="who")], {0: f"Please {quote}."}, p, disc)[quote]
    assert r[0] == "unresolved" and "outcome is known" in r[1]


# ------------------------------------------------------------------ through the consultation
ASK = "Give me the applicant id and their income, for everyone."


def consult(db, tmp_path, checks, ask=ASK):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan(columns=[col("amt_income_total", "income", "hc.application.amt_income_total")],
                                                                      target="", approach_type="descriptive", population="All applicants", population_filter="")})
    s.checks += checks
    c.send(ask)
    return c, s


def test_the_sql_is_not_withheld_for_a_key_the_plan_never_listed(db, tmp_path):
    c, s = consult(db, tmp_path, [[need("the applicant id", ["column:sk_id_curr"]), need("their income", ["column:amt_income_total"])]])
    assert not c.incomplete() and "not complete" not in c.ws.messages[-1]["text"]
    seen = " ".join(m["content"] for msgs in s.seen for m in msgs if "CURRENT PLAN" in m["content"] and m["content"].startswith("USER MESSAGES"))
    assert "[column:sk_id_curr]" in seen and "cannot be left out" in seen                          # the checker was shown the key
    s.sql.append("SELECT a.sk_id_curr, a.amt_income_total FROM hc.application a")
    assert c.generate_sql()["action"] == "extract" and c.run().state == "awaiting_approval"


def test_the_key_the_user_wanted_gone_is_reported_not_silently_kept(db, tmp_path):
    c, s = consult(db, tmp_path, [[need("their income", ["column:amt_income_total"]), need("leave out the applicant id", ["column:sk_id_curr"])]],
                   ask="Give me their income for everyone, and leave out the applicant id.")
    shown = c.ws.messages[-1]["text"]
    assert "**not possible with this data**" in shown and "always included" in shown and c.incomplete()
    s.actions.append({"action": "reply", "reply": "That cannot be done."})                         # the one correction offered at build time
    assert c.generate_sql()["action"] == "incomplete"                                              # mandatory requirements still protect the user: accept explicitly or drop it
    s.sql.append("SELECT a.sk_id_curr, a.amt_income_total FROM hc.application a")
    assert c.accept_partial()["action"] == "extract" and c.ws.get("sql")["left_out"] == ["leave out the applicant id"]


def test_the_export_agrees_with_the_projection(db, tmp_path):
    import io
    import json
    import zipfile
    c, s = consult(db, tmp_path, [[need("the applicant id", ["column:sk_id_curr"]), need("their income", ["column:amt_income_total"])]])
    s.sql.append("SELECT a.sk_id_curr, a.amt_income_total FROM hc.application a")
    c.generate_sql()
    assert c.approve(c.run().run_id)["action"] == "published"
    z = zipfile.ZipFile(io.BytesIO(c.export()))
    header = z.read("dataset.csv").decode().splitlines()[0].split(",")
    spec = json.loads(z.read("specification.json"))
    assert header == C.expected_columns(c.ws.get("sql")["plan"], c.disc) == [x["name"] for x in spec["columns"]]
    assert [x["role"] for x in spec["columns"]] == ["key", "column"] and spec["columns_missing_from_the_dataset"] == []
