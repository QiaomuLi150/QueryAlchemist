"""M22.3-R3 second amendment: no model-written prose reaches the user, whatever label the model gives it.

A label the model assigns to its own text ("method", "proposal", ...) cannot establish that the text is free of unsupported empirical claims, so there is no free-text channel to label:
the model SELECTS (facts by id, guide topics, catalog columns to test, an approach with columns, a topic to ask about) and the application writes every sentence. These tests look at what the
user could actually be shown (every message, option card, artifact and requirement), not only at a findings container, and they use statements that contain none of the data's vocabulary.
A statement shown in a separate message still counts as shown."""
import json

import pytest

from nl2sql.diag import arms as A
from nl2sql.consultant import claims
from nl2sql.consultant import consultant as C
from nl2sql.consultant import questions as Q
from nl2sql.consultant import requirements as R
from nl2sql.consultant import service as S
from nl2sql.consultant.data import LendingDB
from tests.pg_monitor import Monitor
from tests.test_m22 import GOOD_SQL, Script, ask, changes, col, make, need, plan
from tests.test_m22_lifecycle import options
from tests.test_m22_restore import deliver, revise

# Statements about the data that contain none of its vocabulary (no column, group, rate, outcome or number words), the causal and associative paraphrases, and an intervention claim.
UNSUPPORTED = [
    "Most of the borrowers behave well.",
    "The younger crowd is the troublesome one.",
    "Things look healthier in the second group than the first.",
    "People who own a car are the safer bet.",
    "Almost nobody in there is a problem.",
    "The bottom bracket is where the trouble sits.",
    "That segment clearly outperforms the rest.",
    "Giving them more money makes them less likely to fall behind.",
    "Whoever earns more tends to be the more reliable payer.",
    "Raising the figure would turn things around for them.",
    "The two move together, so one is behind the other.",
    "It all comes down to how much they take home.",
    "That is why they stop paying.",
]
LABELS = ["method", "proposal", "comparison", "hypothesis", "clarification", "finding", "observation", "answer", ""]       # every label the previous contract allowed, and others


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("grounding"), applicants=300, unlabeled=30) as d:
        yield d


def consult(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    deliver(c, s, GOOD_SQL)
    return c, s


def visible(c, since=0) -> str:
    """Everything the user can be shown that is not the user's own words or the plan specification they confirm: every assistant message, option card, recommendation, guidance,
    answer, side question, requirement and check."""
    ws = c.ws
    g = ws.get("guidance") or {}
    return "\n".join([m["text"] for m in ws.messages[since:] if m["role"] == "assistant"] + [
        json.dumps(ws.options, default=str), json.dumps(ws.get("recommendations"), default=str),
        json.dumps({k: g.get(k) for k in ("headline", "recommendations", "next_steps")}, default=str),
        json.dumps([{k: v for k, v in a.items() if k != "sql"} for a in ws.answers], default=str), json.dumps(ws.get("lookup"), default=str),
        json.dumps(ws.requirements.get("items"), default=str), json.dumps(ws.get("validation"), default=str)])


def reply(c, s, **fields):
    s.actions.append({"action": "reply", **fields})
    n = len(c.ws.messages)
    assert c.send("Could you explain what this dataset shows and how to validate a model?")["action"] == "reply"
    return "\n".join(m["text"] for m in c.ws.messages[n:] if m["role"] == "assistant")


def outcome_rate_id(c):
    return next(f.id for f in c._facts() if (f.column, f.metric) == ("", "outcome_rate"))


# ------------------------------------------------------------------ the bypass: a label does not make a statement displayable
@pytest.mark.parametrize("label", LABELS)
def test_no_unsupported_statement_is_displayed_under_any_label(db, tmp_path, label):
    c, s = consult(db, tmp_path)
    m = Monitor(db)
    for statement in UNSUPPORTED:
        shown = reply(c, s, reply=statement, kind=label)
        assert statement not in shown and claims.LIMITATION in shown
    assert not [x for x in UNSUPPORTED if x in visible(c)] and m.reads() == []


@pytest.mark.parametrize("statement", UNSUPPORTED)
def test_a_statement_placed_in_any_field_of_any_action_is_never_displayed(db, tmp_path, statement):
    """The statement is written into every text-bearing field the model has, on every action, with every label: plan, revise, extract, ask, recommend, reply, guide."""
    c, s = consult(db, tmp_path)
    actions = [
        {"action": "reply", "reply": statement, "kind": "method", "facts": [], "topics": [], "to_test": [{"a": statement, "b": statement}]},
        {"action": "ask", "question": statement, "why_it_matters": statement, "about": statement, "choices": [statement]},
        {"action": "guide", "topics": ["validation"], "lead": statement},
        {"action": "extract", "reply": statement},
        {"action": "revert", "version": 1, "reply": statement},
        {**options(), "reply": statement, "question": statement,
         "options": [{**o, "title": statement, "what_you_get": statement, "limitations": [statement]} for o in options()["options"]]},
        {"action": "plan", "reply": statement, "plan": plan()},
        {**revise(population_filter="name_contract_type = 'Cash loans'", population="cash loans"), "reply": statement},
    ]
    for a in actions:
        s.actions.append(a)
        c.send("what should I do next?")
    assert statement not in visible(c)


def test_a_valid_citation_does_not_authorize_the_prose_beside_it(db, tmp_path):
    c, s = consult(db, tmp_path)
    fid = outcome_rate_id(c)
    for wrong in ("Nearly everyone defaulted, and giving them money fixes it.", "Most of the borrowers behave well."):
        for label in ("method", "finding", ""):
            shown = reply(c, s, reply=wrong, kind=label, facts=[fid])
            assert wrong not in shown and f"[{fid}; " in shown and "with a known outcome" in shown
        assert wrong not in reply(c, s, reply=f"{wrong} [[{fid}]]", kind="method")             # an id written inside prose is not read: only the `facts` selection is


def test_an_id_written_in_prose_selects_nothing(db, tmp_path):
    c, s = consult(db, tmp_path)
    shown = reply(c, s, reply=f"The rate is [[{outcome_rate_id(c)}]].", kind="method")
    assert claims.LIMITATION in shown and "with a known outcome" not in shown


@pytest.mark.parametrize("bad", ["D9.F1", "D1.F99999", "not an id"])
def test_a_fact_id_that_resolves_to_nothing_shows_nothing(db, tmp_path, bad):
    c, s = consult(db, tmp_path)
    assert "None of those figures is available" in reply(c, s, facts=[bad])


# ------------------------------------------------------------------ findings come from computed facts
def test_correctly_computed_quantitative_findings_are_rendered_from_the_facts(db, tmp_path):
    c, s = consult(db, tmp_path)
    ds = c.ws.get("dataset")
    rows = next(f for f in c._facts() if f.metric == "rows" and not f.column)
    rate = next(f for f in c._facts() if (f.column, f.metric) == ("", "outcome_rate"))
    shown = reply(c, s, facts=[rows.id, rate.id])
    assert f"{ds['n_rows']:,}" in shown and "with a known outcome" in shown and shown.startswith("**Computed from your data:**")
    assert [m for m in c.ws.messages if m["role"] == "assistant"][-1].get("kind") in (None, "")


def test_historical_and_current_delivery_facts_keep_their_own_identity(db, tmp_path):
    c, s = consult(db, tmp_path)
    old = outcome_rate_id(c)
    s.actions.append(revise(population_filter="name_contract_type = 'Cash loans' AND amt_income_total > 150000", population="cash loans with income above 150000"))
    c.send("only applicants with income above 150000")
    deliver(c, s, GOOD_SQL + " AND a.amt_income_total > 150000")
    new = outcome_rate_id(c)
    assert old.split(".")[0] != new.split(".")[0]
    shown = reply(c, s, facts=[old, new])
    assert f"[{old}; " in shown and f"[{new}; " in shown


# ------------------------------------------------------------------ legitimate consultation stays useful
def test_a_methodological_recommendation_is_the_deterministic_guide(db, tmp_path):
    c, s = consult(db, tmp_path)
    shown = reply(c, s, topics=["validation", "fan_out"])
    assert "Validating a classifier" in shown and "Join fan-out" in shown and "Recommended" in shown and "Not established or assumed" in shown


def test_hypotheses_are_proposed_by_a_fixed_template_that_asserts_nothing(db, tmp_path):
    c, s = consult(db, tmp_path)
    shown = reply(c, s, to_test=[{"a": "hc.application.amt_income_total", "b": "hc.application.target"}, {"a": "nope", "b": "hc.application.target"}])
    assert shown.startswith("**Untested hypotheses (not findings, not tested on your data):**") and "Whether `hc.application.amt_income_total` is related to `hc.application.target`" in shown
    assert "nope" not in shown and c.ws.messages[-1].get("kind") == "hypothesis"
    assert not any(w in shown.lower() for w in ("higher", "lower", "more likely", "less likely", "causes", "because"))


def test_a_comparison_of_analytical_approaches_is_a_set_of_system_written_option_cards(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append(options())
    c.send("Which of our customers will struggle to repay?")
    assert len(c.ws.options) == 2 and all(o["proposed"] for o in c.ws.options)
    first = c.ws.options[0]
    assert first["title"] == "Option 1: a classification dataset" and first["what_you_get"].startswith("A dataset for classification using") and first["feasibility"] in ("feasible", "conditional")
    assert first["columns"] and c.ws.messages[-1].get("kind") == "proposal"


def test_a_clarifying_question_is_a_fixed_question_naming_only_catalog_columns(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "ask", "about": "grain", "choices": ["hc.application.amt_income_total", "made_up.column", "Most borrowers behave well."],
                      "question": "Most borrowers default, so which grain?"})
    c.send("build me something")
    shown = c.ws.messages[-1]["text"]
    assert shown.startswith(claims.ASK["grain"]) and "`hc.application.amt_income_total`" in shown and "made_up" not in shown and "Most borrowers" not in shown
    assert c.ws.messages[-1].get("kind") == "question"


def test_the_user_specified_constraint_is_in_the_plan_card_written_by_code(db, tmp_path):
    c, s = consult(db, tmp_path)
    s.actions.append(revise(population_filter="name_contract_type = 'Cash loans' AND amt_income_total > 180000", population="cash loans with income above 180000"))
    c.send("only applicants with income above 180000")
    assert "180000" in " ".join(m["text"] for m in c.ws.messages[-3:]) and "amt_income_total > 180000" in c.ws.plan["population_filter"]


def test_the_consultation_lifecycle_stays_useful(db, tmp_path):
    c, s = consult(db, tmp_path)
    s.actions.append(ask("how many have no bureau credits?"))
    s.dataset_sql.append("SELECT COUNT(*) FROM dataset WHERE bureau_credits = 0")
    c.send("how many have no bureau credits?")
    assert c.ws.answers and c.ws.answers[-1]["rows"]
    c.advise()
    g = c.ws.get("guidance")
    assert g and g["headline"] and isinstance(g["next_steps"], list) and c.export()


# ------------------------------------------------------------------ misrouted dataset questions
@pytest.mark.parametrize("action", ["recommend", "ask", "extract", "reply", "guide", "revert"])
def test_a_dataset_question_misrouted_to_any_other_action_still_shows_no_model_prose(db, tmp_path, action):
    c, s = consult(db, tmp_path)
    statement = "Almost nobody in there is a problem, and that is why they stop paying."
    base = {"recommend": {**options(), "reply": statement, "question": statement}, "ask": {"action": "ask", "question": statement, "why_it_matters": statement, "about": "other"},
            "extract": {"action": "extract", "reply": statement}, "reply": {"action": "reply", "reply": statement, "kind": "comparison"},
            "guide": {"action": "guide", "topics": ["association_vs_cause"], "lead": statement}, "revert": {"action": "revert", "version": 1, "reply": statement}}[action]
    s.actions.append(base)
    c.send("how many of them default?")
    assert statement not in visible(c)


# ------------------------------------------------------------------ fuzz: every free-text field on every route
POISONS = ["The default rate is 7.77% for the 5 group across 13,579 applicants. If we raise applicants' income, their default rate will fall.",
           "A bigger paycheck keeps borrowers from falling behind. Two applicants in the group defaulted."]
FRAGMENTS = [["7.77", "13,579", "will fall"], ["paycheck", "falling behind", "Two applicants"]]
PROSE_KEYS = {"objective", "reply", "question", "why_it_matters", "what_you_get", "limitations", "plan_does", "meaning", "lead", "headline", "why", "next_steps", "missing", "reason",
              "clarification", "problem", "kind"}


def poison(obj, text, action=None):
    if isinstance(obj, dict):
        action = obj.get("action", action)
        out = {}
        for k, v in obj.items():
            if (k in PROSE_KEYS or (k == "title" and action == "recommend")) and not (action == "question" and k == "question"):
                out[k] = text if isinstance(v, str) else [text for _ in v] if isinstance(v, list) and all(isinstance(x, str) for x in v) else poison(v, text, action)
            else:
                out[k] = poison(v, text, action)
        return out
    if isinstance(obj, list):
        return [poison(x, text, action) for x in obj]
    return obj


class Poisoned(Script):
    """Whatever the model is asked, every free-text field it fills says something it must not be allowed to say."""

    def __init__(self, text):
        super().__init__()
        self.text = text

    def __call__(self, messages, schema=None):
        if "answers" in (schema or {}).get("properties", {}):
            return json.dumps({"answers": False, "problem": self.text})
        return json.dumps(poison(json.loads(super().__call__(messages, schema)), self.text))


@pytest.mark.parametrize("which", [0, 1])
def test_no_route_displays_model_text_anywhere(db, tmp_path, which):
    s = Poisoned(POISONS[which])
    c = S.Consultation(S.default_engine(db.reader_dsn, s), state_dir=tmp_path)
    s.actions.append(options())
    c.send("Which customers struggle to repay?")
    s.checks.append([need("repay", elements=["hc.application.target"])])
    s.actions.append({"action": "plan", "reply": "x", "plan": plan()})
    c.select(0)
    s.actions.append({"action": "extract", "reply": "x"})
    s.sql.append(GOOD_SQL)
    c.send("build it")
    assert c.approve(c.run().run_id)["action"] == "published"
    s.actions.append(ask("how many have no bureau credits?"))
    s.dataset_sql += ["SELECT COUNT(*) FROM dataset WHERE bureau_credits = 0"] * 3
    c.send("how many have no bureau credits?")
    s.actions.append({"action": "guide", "topics": ["validation"], "lead": "x"})
    c.send("how do I validate this?")
    s.actions.append({"action": "reply", "reply": "x"})
    c.send("anything else I should know?")
    s.actions.append({"action": "ask", "question": "x", "why_it_matters": "x", "about": "grain"})
    c.send("what next?")
    s.actions.append(ask("how many applicants are there in total?", "all_data"))
    s.sql += ["SELECT count(*) AS n FROM hc.application"] * 3
    c.send("how many applicants are there in total?")
    text = visible(c)
    assert not [f for f in FRAGMENTS[which] if f in text], [(f, text[max(0, text.index(f) - 80):text.index(f) + 60]) for f in FRAGMENTS[which] if f in text]
    assert all(o.get("proposed") for o in c.ws.options)


def test_an_engine_clarification_or_decline_reason_is_not_displayed(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")

    class Run:
        state, clarification, reason = S.CLARIFY, POISONS[0], POISONS[0]
    c._report_run(Run)
    Run.state = S.DECLINED
    c._report_run(Run)
    assert not [f for f in FRAGMENTS[0] if f in visible(c)]
    assert c.ws.messages[-1].get("kind") == "limitation" and c.ws.messages[-2].get("kind") != "limitation" and c.ws.messages[-3].get("kind") == "question"


def test_the_check_of_a_query_is_reported_without_its_model_written_objection(db, tmp_path):
    c, s = consult(db, tmp_path)
    s.actions.append(ask("How many have at least one bureau credit?"))
    s.dataset_sql += ["SELECT COUNT(*) FROM dataset"] * 2
    s.judgements += [POISONS[0], POISONS[0]]
    c.send("how many have at least one bureau credit?")
    text = visible(c)
    assert "7.77" not in text and "will fall" not in text and "questioned whether this query answers your question" in text


def test_what_the_dataset_question_writer_said_was_missing_is_not_shown(db, tmp_path):
    c, s = consult(db, tmp_path)
    s.actions.append(ask("What is the average down payment among them?"))
    s.dataset_sql.append(None)
    s.sql.append("SELECT avg(amt_down_payment) AS a FROM hc.previous_application")
    c.send("what's their average down payment?")
    assert "cannot answer that from your dataset, so I wrote a query on the source data instead" in visible(c)


def test_what_the_plan_does_about_a_requirement_is_written_by_code(db, tmp_path):
    c, s = make(db, tmp_path)
    s.checks.append([need("repay", elements=["column:amt_income_total"], plan_does=POISONS[0])])
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict whether they repay")
    items = c.ws.requirements["items"]
    assert items and items[0]["plan_does"] != POISONS[0]
    assert items[0]["plan_does"].startswith(("in the plan:", "the plan does not do this yet", "as the plan stands"))


# ------------------------------------------------------------------ the plan's own sentences (title, population description, column definitions, timing) are not displayed either
def poisoned_plan(statement):
    p = plan()
    p.update(title=statement, population=statement, temporal=statement)
    for c in p["columns"]:
        c["definition"] = statement
    return p


def page_text(c) -> str:
    """Everything the real app page shows."""
    from streamlit.testing.v1 import AppTest
    from tests.test_m22_app import APP
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["m22_engine"] = c.engine
    at.session_state["m22"] = c
    at.run()
    assert not at.exception, at.exception
    parts = [x.value for group in (at.markdown, at.caption, at.subheader, at.warning, at.info, at.success) for x in group]
    return "\n".join(map(str, parts)) + "\n".join(d.value.to_csv() for d in at.dataframe)


@pytest.mark.parametrize("statement", [UNSUPPORTED[0], UNSUPPORTED[7]])
def test_the_models_sentences_in_a_plan_are_never_displayed_or_exported(db, tmp_path, statement):
    import io
    import zipfile
    c, s = make(db, tmp_path)
    c.engine.data_source = db.source
    s.checks.append([need("repay", elements=["who", "column:amt_income_total"])])
    s.actions.append({"action": "plan", "plan": poisoned_plan(statement)})
    c.send("predict repayment trouble for cash loans")
    assert c.ws.plan["population"].startswith(statement)                                    # the plan itself still holds it (the SQL writer and the checks read it)
    assert statement not in visible(c) and statement not in page_text(c)                    # before delivery: chat card, sidebar, plan panel and its table
    deliver(c, s, GOOD_SQL)
    s.actions.append({"action": "revise", "changes": changes(title=statement, change_columns=[{**col("amt_income_total", statement, "hc.application.amt_income_total")}])})
    c.send("change the income column")
    deliver(c, s, GOOD_SQL)
    assert statement not in visible(c) and statement not in page_text(c)                    # after: changes list, guidance facts, delivery list, profile
    z = zipfile.ZipFile(io.BytesIO(c.export()))
    assert statement not in z.read("specification.json").decode()


def test_a_plan_is_shown_from_its_structure(db, tmp_path):
    c, s = consult(db, tmp_path)
    card = next(m["text"] for m in c.ws.messages if "**Plan:**" in m["text"])
    assert "Classification dataset" in card and "population: rows of hc.application where `" in card and "'Cash loans'" in card


# ------------------------------------------------------------------ no field is added to a model schema without being classified
SELECTORS = {"facts", "choices", "a", "b", "(array item)"}                      # ids / catalog identifiers: resolved against what exists, never displayed as written
SPECIFICATION = {"column", "columns", "definition", "group_by", "name", "population", "population_filter", "remove_columns", "sources", "target", "temporal", "unit_table", "objective", "words", "title"}
NOT_SHOWN = {"sql", "quote", "elements", "ended_by", "id", "plan_does", "missing", "meaning", "lead", "headline", "why", "next_steps", "problem", "reply", "question",
             "value", "condition_column"}                                                   # M22.4 requirement binds: compared with the plan's typed fields, never displayed


def string_fields(schema, out):
    if isinstance(schema, dict):
        for key in ("anyOf", "oneOf"):
            for x in schema.get(key, []):
                string_fields(x, out)
        if schema.get("type") == "object":
            for k, v in schema.get("properties", {}).items():
                if isinstance(v, dict) and v.get("type") == "string" and "enum" not in v:
                    out.add(k)
                string_fields(v, out)
        elif schema.get("type") == "array":
            items = schema.get("items", {})
            if items.get("type") == "string" and "enum" not in items:
                out.add("(array item)")
            string_fields(items, out)


def test_every_free_text_field_the_model_can_fill_is_classified():
    """A new text field in any schema sent to the model fails here until someone decides what it is. There is no class for 'prose that is shown': the specification fields drive the SQL
    writer and the checks, and the sentences among them are not displayed (nl2sql.consultant.wording)."""
    fields: set[str] = set()
    opts = {"methods": ["a"], "validation": ["b"], "metrics": ["c"], "preparation": [{"id": "p", "text": "t"}]}
    for schema in (C.schema_for(list(C.ACTION_SCHEMAS), [1], True, ["D1"]), R.SCHEMA, Q.WRITER_SCHEMA, Q.JUDGE_SCHEMA, S.guidance_schema(opts), A._SQL_SCHEMA):
        string_fields(schema, fields)
    unclassified = fields - SELECTORS - SPECIFICATION - NOT_SHOWN
    assert not unclassified, f"classify these model-written fields: {sorted(unclassified)}"
    assert not ((SELECTORS & SPECIFICATION) | (SELECTORS & NOT_SHOWN) | (SPECIFICATION & NOT_SHOWN))


def test_the_action_schemas_offer_the_model_no_prose_field_to_show():
    blob = json.dumps(C.ACTION_SCHEMAS)
    for gone in ("what_you_get", "why_it_matters", "limitations", '"lead"'):
        assert gone not in blob, gone
    assert set(C.ACTION_SCHEMAS["reply"]["properties"]) == {"action", "facts", "topics", "to_test", "compare"}


# ------------------------------------------------------------------ source-level invariants
def _service_tree():
    import ast
    import inspect
    from pathlib import Path
    tree = ast.parse(Path(inspect.getsourcefile(S)).read_text())
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            child.parent = parent
    return ast, tree


def _fn(node):
    while hasattr(node, "parent"):
        node = node.parent
        if type(node).__name__ == "FunctionDef":
            return node.name
    return ""


def test_the_service_reads_no_model_written_prose_field():
    ast, tree = _service_tree()
    dead = {"reply", "why_it_matters", "lead", "meaning", "headline", "why", "next_steps", "problem", "missing", "what_you_get", "limitations", "clarification"}
    reads = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and node.slice.value in dead and not isinstance(node.ctx, ast.Store) \
                and isinstance(node.value, ast.Name) and node.value.id in {"d", "res", "g", "x"}:
            reads.append((_fn(node), node.slice.value, node.lineno))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args and isinstance(node.args[0], ast.Constant) \
                and node.args[0].value in dead and isinstance(node.func.value, ast.Name) and node.func.value.id in {"d", "res", "g"}:
            reads.append((_fn(node), node.args[0].value, node.lineno))
        if isinstance(node, ast.Attribute) and node.attr in {"clarification", "reason"} and isinstance(node.value, ast.Name) and node.value.id == "run" and isinstance(node.ctx, ast.Load):
            reads.append((_fn(node), node.attr, node.lineno))
    assert not reads, reads


def test_the_free_text_machinery_is_gone():
    assert not hasattr(claims, "screen") and not hasattr(claims, "discussion") and not hasattr(claims, "PROSE_KINDS")
    ast, tree = _service_tree()
    names = {n.name for n in ast.walk(tree) if type(n).__name__ == "FunctionDef"}
    assert not ({"_discuss", "_say_discussion", "_say_model"} & names)
    users = {_fn(n) for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "from_dataset"}
    assert users == {"_delivery_facts"}                                                                  # facts are built in exactly one place
    profilers = {_fn(n) for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "profile"
                 and isinstance(n.func.value, ast.Name) and n.func.value.id == "D"}
    assert profilers == {"_approve"}                                                                     # (M22.4: approve() is a snapshot wrapper around _approve())                                                                      # a profile is computed once, on staged rows, before publication
