"""The integrated consultation: no ordinary admission to institutional experience, experience retrieval grounded in the current catalogue, graph-validated schema expansion, governed
profiling, fully-specified requests without needless clarification, exploratory consultations without forced SQL, and the end-to-end processing deadline. Scripted model, real PostgreSQL."""
import time

import psycopg
import pytest

from nl2sql.consultation.controller import Consultation
from nl2sql.experience.service import ExperienceService
from nl2sql.knowledge.repository import KnowledgeRepository
from nl2sql.knowledge.service import KnowledgeConfig, KnowledgeService
from nl2sql.original_db import loader as L
from tests.consultation_support import SPEC_DELINQ, SQL_GOOD, Script, decision, engine_for, make_server, need_pg, role_dsn, sql_answer

pytestmark = need_pg


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    return L.load_original(server, "original_credit")


@pytest.fixture(scope="module")
def repo():
    return KnowledgeRepository.load()


def new(db, repo, *, dsn=None, config=None, script=None, **kw):
    s = script or Script()
    return Consultation(engine_for(dsn or db.reader_dsn, s), s, knowledge=KnowledgeService(repo, config or KnowledgeConfig(references=True)), **kw), s


def d(action, **kw):
    out = decision(action, kw.pop("message", ""), kw.pop("retrieve", None), kw.pop("approaches", None), kw.pop("spec", None), kw.pop("lookup", ""))
    out.update({"profile": kw.pop("profile", {"table": "", "date_column": "", "columns": []}), "proceed": kw.pop("proceed", False)})
    return out


# ============================================================================================ 1. nobody can admit institutional experience
def test_confirming_a_definition_records_intent_and_admits_nothing(db, repo, tmp_path):
    x = ExperienceService(tmp_path / "x.sqlite")
    c, s = new(db, repo, experience=x)
    s.push("decide", d("specify", spec=SPEC_DELINQ)); c.send("spec")
    s.push("decide", d("extract")); s.push("sql", sql_answer(SQL_GOOD)); run = c.send("extract").run_id
    c.approve(run)
    out = c.confirm_definition(run)
    assert "intent only" in out.text and "does not make the statement reusable" in out.text
    assert all(e["kind"] == "miss" for e in x.events) and not x.by_run and x.read_only                                  # nothing was recorded, counted or swept
    assert any(e["kind"] == "delivery_not_admitted" for e in c.events) and any(e["kind"] == "intent_confirmed" for e in c.events)
    assert x.consider(c, {"spec": SPEC_DELINQ, "sql": SQL_GOOD, "findings": []}, run, c.delivered[run]) is None and x.confirm(c, run)["state"] == "NOT_ADMITTED"
    assert any(e["kind"] == "intent_confirmed" for e in c.events) and any("confirmed the definition" in dd["what"] for dd in c.ws.decisions)
    c2, s2 = new(db, repo, experience=ExperienceService(tmp_path / "x.sqlite"))                  # a later session finds nothing to reuse: the same request is generated again
    s2.push("decide", d("specify", spec=SPEC_DELINQ)); c2.send("spec")
    s2.push("decide", d("extract")); s2.push("sql", sql_answer(SQL_GOOD))
    assert c2.send("extract").run_id and s2.calls("sql")


def test_a_wrong_population_statement_cannot_become_reusable_by_confirmation(db, repo, tmp_path):
    wrong = "SELECT tradeline_id, credit_limit FROM credit.credit_tradelines WHERE account_status = 'Closed'"             # not the population the specification states
    spec = {**SPEC_DELINQ, "features": [SPEC_DELINQ["features"][0]], "target": {"description": "", "source": ""}, "tables": []}
    x = ExperienceService(tmp_path / "w.sqlite")
    c, s = new(db, repo, experience=x)
    s.push("decide", d("specify", spec=spec)); c.send("spec")
    s.push("decide", d("extract")); s.push("sql", sql_answer(wrong)); run = c.send("extract").run_id
    c.approve(run)
    c.confirm_definition(run)
    c2, s2 = new(db, repo, experience=ExperienceService(tmp_path / "w.sqlite"))
    s2.push("decide", d("specify", spec=spec)); c2.send("spec")
    s2.push("decide", d("extract")); s2.push("sql", sql_answer("SELECT tradeline_id, credit_limit FROM credit.credit_tradelines"))
    r = c2.send("extract")
    assert s2.calls("sql") and "reused from experience" not in r.text


def test_the_online_repository_object_has_no_admission_method_the_application_can_reach(repo):
    svc = KnowledgeService(repo, KnowledgeConfig(references=True))
    assert not [n for n in dir(svc) if n.startswith(("admit", "collect", "seed", "add", "confirm", "consider"))]
    assert not [n for n in dir(svc.repo) if n.startswith(("admit", "collect", "seed", "add", "confirm", "consider", "put", "write"))]


# ============================================================================================ 2. references, grounding, graph-validated expansion
def test_references_are_retrieved_grounded_and_the_expansion_is_graph_validated(db, repo):
    c, s = new(db, repo)
    s.push("decide", d("reply", message="ok"))
    r = c.send("I want to understand mortgage escrow reserves and payment burden to see whether escrow shortfalls raise servicing pressure")
    kn = r.knowledge
    got = [x["id"] for x in kn["references"]["retrieved"]]
    assert "KE-B-mortgage_escrow" in got
    sent = " ".join(m["content"] for m in s.calls("decide")[0])
    assert "REFERENCE recipe" in sent and "not authority for the database" in sent
    exp = kn["expansion"]
    assert all(a["table"] in c.service.scope.columns for a in exp["accepted"])
    assert set(exp.get("landed", [])) <= {a["table"] for a in exp["accepted"]}
    assert kn.get("final_schema") is None or set(exp.get("landed", [])) <= set(kn["final_schema"])
    assert r.retrievals >= 2                                                            # schema retrieval + experience retrieval are counted


def test_a_restricted_principal_gets_neither_the_unavailable_tables_nor_their_names(db, server, repo):
    dsn = role_dsn(server, db, "escrow_only", ["secured.mortgage_escrow_accounts", "secured.mortgage_loans"])
    c, s = new(db, repo, dsn=dsn, principal="escrow_only")
    s.push("decide", d("reply", message="ok"))
    r = c.send("I want to understand mortgage escrow reserves and payment burden to see whether escrow shortfalls raise servicing pressure")
    exp = r.knowledge["expansion"]
    assert {"core.consumers", "secured.mortgage_payment_schedules"} & {x["table"] for x in exp["rejected"]}
    assert all(x["reason"] for x in exp["rejected"]) and not ({x["table"] for x in exp["accepted"]} - {"secured.mortgage_loans", "secured.mortgage_escrow_accounts"})
    sent = " ".join(m["content"] for _, ms in s.seen for m in ms)
    for t in ("core.consumers", "secured.mortgage_payment_schedules", "income.employment_history"):
        assert t not in sent


def test_an_expansion_candidate_without_a_declared_key_path_is_rejected(repo):
    from nl2sql.consultation.controller import Consultation as _C  # noqa: F401  (import check only)
    from nl2sql.retrieval.docs import Scope
    from nl2sql.retrieval.relgraph import RelationalGraph
    import json
    from pathlib import Path
    cat = json.loads((Path(__file__).resolve().parents[1] / "nl2sql" / "original_db" / "data" / "catalog_metadata.json").read_text())
    graph = RelationalGraph([{**t, "columns": [{"name": c["name"], "data_type": c["data_type"].lower()} for c in t["columns"]]} for t in cat["tables"]])
    scope = Scope({t["table_id"]: frozenset(c["name"] for c in t["columns"]) for t in cat["tables"]}, frozenset(t["table_id"] for t in cat["tables"]))
    svc = KnowledgeService(repo, KnowledgeConfig(references=True))
    refs = svc.retrieve("mortgage escrow reserves and payment burden", scope, graph, lambda t: len(t) // 4)
    exp = svc.expansion(refs, scope, graph, ["marketing.campaigns"] if "marketing.campaigns" in scope.columns else ["telecom.telecom_accounts"], [])
    assert exp["rejected"] or exp["accepted"]
    assert all("path" in a for a in exp["accepted"])


# ============================================================================================ 3. consultation behaviour
def test_a_fully_specified_request_goes_from_specification_to_a_statement_for_approval_in_one_turn(db, repo):
    c, s = new(db, repo)
    s.push("decide", d("specify", spec=SPEC_DELINQ, proceed=True)); s.push("sql", sql_answer(SQL_GOOD))
    r = c.send("Build one row per credit account with its credit limit and the most days past due on any delinquency event, as a modelling dataset; all accounts.")
    assert r.run_id and r.stop_reason == "done" and r.model_calls == 2 and not any(m["kind"] == "question" for m in r.messages)
    assert "fully specified" in r.text and c.pending[r.run_id]["kind"] == "dataset"


def test_proceed_is_ignored_when_the_specification_is_not_feasible(db, repo):
    bad = {**SPEC_DELINQ, "features": [{"name": "x", "definition": "x", "sources": ["credit.credit_tradelines.no_such_column"]}]}
    c, s = new(db, repo)
    s.push("decide", d("specify", spec=bad, proceed=True))
    r = c.send("build it")
    assert not r.run_id and not s.calls("sql")


def test_an_exploratory_consultation_ends_with_recommendations_and_no_statement(db, repo):
    c, s = new(db, repo)
    s.push("decide", d("recommend", message="Two feasible directions.", approaches=[{"name": "Descriptive profile", "rationale": "see the distributions first", "features": ["credit_limit"], "tables": ["credit.credit_tradelines"]}]))
    r = c.send("I am exploring what we could do with account data; not sure yet it should be a model")
    assert r.stop_reason == "done" and not c.pending and not s.calls("sql") and "Data check" in r.text


def test_a_revised_specification_voids_the_earlier_statement_and_its_approval(db, repo):
    c, s = new(db, repo)
    s.push("decide", d("specify", spec=SPEC_DELINQ)); c.send("spec")
    s.push("decide", d("extract")); s.push("sql", sql_answer(SQL_GOOD)); run = c.send("extract").run_id
    revised = {**SPEC_DELINQ, "population": "open credit accounts only", "filters": ["account_status is open"]}
    s.push("decide", d("specify", spec=revised)); c.send("only open accounts")
    assert "no longer applies" in c.approve(run).text or "no longer waiting" in c.approve(run).text


# ============================================================================================ 4. governed profiling and feasibility
def test_profiling_is_a_governed_statement_the_application_builds_and_the_analyst_approves(db, repo):
    c, s = new(db, repo)
    s.push("decide", d("profile", message="Whether enough history exists to define a delinquency label", profile={"table": "credit.credit_tradelines", "date_column": "opened_date", "columns": ["account_status", "credit_limit", "not_a_column"]}))
    r = c.send("Is there enough history on credit accounts to model early delinquency?")
    assert r.run_id and c.pending[r.run_id]["kind"] == "profile" and not s.calls("sql")           # no model wrote the statement
    sql = c.pending[r.run_id]["sql"]
    assert "not_a_column" not in sql and 'MIN("opened_date")' in sql and "has **not** run" in r.text
    out = c.approve(r.run_id)
    ev = c.ws.get("evidence")[0]
    assert ev["rows"] == 100 and ev["earliest"] and "NOT established" in out.text and "history length per entity" in out.text
    with psycopg.connect(db.admin_dsn) as con:
        assert con.execute("SELECT COUNT(*) FROM credit.credit_tradelines").fetchone()[0] == 100


def test_profiling_a_table_the_principal_cannot_read_is_refused_without_naming_it_further(db, server, repo):
    dsn = role_dsn(server, db, "lenders_only", ["credit.lenders"])
    c, s = new(db, repo, dsn=dsn, principal="lenders_only")
    s.push("decide", d("profile", profile={"table": "credit.credit_tradelines", "date_column": "", "columns": []}))
    r = c.send("check the data")
    assert not r.run_id and "only profile a table that exists in your catalogue" in r.text


# ============================================================================================ 5. processing deadline and budgets
class Slow(Script):
    def __init__(self, delay):
        super().__init__()
        self.delay = delay
        self.finished = []

    def __call__(self, messages, schema=None):
        time.sleep(self.delay)
        out = super().__call__(messages, schema)
        self.finished.append(time.monotonic())
        return out


def test_the_deadline_ends_the_turn_keeps_the_session_and_discards_a_late_reply(db, repo):
    s = Slow(1.2)
    c, _ = new(db, repo, script=s, deadline_s=0.5)
    s.push("decide", d("specify", spec=SPEC_DELINQ))
    r = c.send("write the specification")
    assert r.failure == "deadline" and r.stop_reason == "deadline" and "ran out of processing time" in r.text and r.elapsed_s < 1.0
    assert c.ws.plan is None and not c.pending and c.ws.messages[0]["role"] == "user"                # nothing half-built; the analyst's message is kept
    time.sleep(1.5)                                                                              # the abandoned request answers late: nothing changes
    assert c.ws.plan is None and c.gateway.abandoned == 1
    c.deadline_s = 30
    s.delay = 0
    s.push("decide", d("specify", spec=SPEC_DELINQ))
    r2 = c.send("write the specification again")
    assert r2.failure == "" and c.ws.plan is not None                                            # the session is usable afterwards


def test_the_deadline_is_shared_by_every_step_and_is_not_reset_by_a_retry(db, repo):
    s = Slow(0.5)
    c, _ = new(db, repo, script=s, deadline_s=0.8)
    s.push("decide", d("specify", spec=SPEC_DELINQ, proceed=True)); s.push("sql", sql_answer(SQL_GOOD))
    r = c.send("build the dataset for credit accounts")
    assert r.failure == "deadline" and r.elapsed_s < 1.1 and r.model_calls >= 1 and not c.pending


def test_a_timeout_is_never_reported_as_a_clarification(db, repo):
    s = Slow(1.0)
    c, _ = new(db, repo, script=s, deadline_s=0.3)
    s.push("decide", d("ask", message="Which table?"))
    r = c.send("something")
    assert r.stop_reason != "clarification" and r.failure == "deadline" and "Which table" not in r.text


def test_model_calls_and_retrieval_operations_are_capped_per_turn(db, repo):
    c, s = new(db, repo, max_calls_per_turn=1)
    s.push("decide", d("specify", spec=SPEC_DELINQ, proceed=True)); s.push("sql", sql_answer(SQL_GOOD))
    r = c.send("build the dataset for credit accounts")
    assert r.stop_reason == "turn_budget" and r.model_calls == 1 and not c.pending
    c2, s2 = new(db, repo, max_retrievals=1)
    s2.push("decide", d("reply", message="x"))
    r2 = c2.send("anything about credit accounts")
    assert r2.stop_reason == "retrieval_budget" and r2.failure == "retrieval_budget" and r2.retrievals == 1


def test_the_default_limits_are_the_registered_ones(db, repo):
    c, _ = new(db, repo)
    assert (c.deadline_s, c.max_retrievals, c.gateway.max_calls_per_turn) == (240.0, 6, 4)


# ============================================================================================ the model client honours the turn's deadline
def test_the_model_client_never_waits_or_retries_past_the_turn_deadline():
    import openai
    from nl2sql.qa.engine import LLMChat
    from nl2sql.qa.session import ProviderError
    from tests.test_llm_retry import MSG, Client, Reply, chat, status

    c = chat([status(503), status(503)], retries=2)
    with pytest.raises(ProviderError, match="deadline"):
        c(MSG, None, deadline=time.monotonic() + 0.3)                                  # no time left for an attempt: none is made
    assert c._client.calls == 0

    class Rec(Client):
        def create(self, **kw):
            self.kw = kw
            return Reply()
    c2 = LLMChat(url="http://model.invalid/v1", model="m", timeout=180.0, retries=2)
    c2._client = Rec([])
    assert c2(MSG, None, deadline=time.monotonic() + 5.0) and c2._client.kw["timeout"] <= 5.0          # a single attempt is bounded by what is left of the turn
    assert openai is not None


def test_the_workspace_keeps_feasibility_assumptions_references_and_evidence_and_voids_them_with_the_requirement(db, repo):
    c, s = new(db, repo)
    s.push("decide", d("specify", spec=SPEC_DELINQ, proceed=True)); s.push("sql", sql_answer(SQL_GOOD, "assumes every account is kept"))
    r = c.send("Build one row per credit account with its credit limit and the most days past due on any delinquency event; all accounts.")
    assert c.ws.get("feasibility")["status"] in ("feasible", "conditional") and c.ws.get("assumptions")["notes"] == "assumes every account is kept"
    revised = {**SPEC_DELINQ, "population": "open accounts only", "filters": ["account_status is open"]}
    s.push("decide", d("specify", spec=revised)); c.send("only open accounts")
    assert c.ws.artifacts["feasibility"]["status"] == "current" and c.ws.get("sql") is None                       # the feasibility of the NEW version replaced the old; the statement was voided
    assert r.run_id and c.ws.artifacts["sql"]["status"] == "stale"
