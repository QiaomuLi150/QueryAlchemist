"""Substep A: the consultation controller over retrieval-first context on the original database: understanding, progressive retrieval, recommendations, grounded
specifications and feasibility, clarification, unsupported objectives, stop reasons, and the model-request rules. Scripted model, real PostgreSQL."""
import json

import pytest

from nl2sql.consultation.controller import Consultation
from nl2sql.consultation.gateway import ContextBudgetExceeded, FullCataloguePrevented, ModelGateway, TurnBudgetExceeded
from nl2sql.consultation.progressive import ProgressiveRetriever, RetrievalBudget, decompose
from nl2sql.original_db import loader as L
from tests.consultation_support import SPEC_DELINQ, Script, decision, engine_for, make_server, need_pg, role_dsn

pytestmark = need_pg


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    return L.load_original(server, "original_credit")


def new(db, script=None, **kw):
    script = script or Script()
    return Consultation(engine_for(db.reader_dsn, script), script, **kw), script


# ---------------------------------------------------------------------------------------------------------- understanding, recommendations
def test_open_ended_objective_gets_grounded_recommendations(db):
    c, s = new(db)
    s.push("decide", decision("recommend", "Two directions look workable.", approaches=[
        {"name": "Account-level delinquency risk", "rationale": "utilisation and past-due history per account", "features": ["utilization", "max days past due"],
         "tables": ["credit.credit_tradelines", "collections.delinquency_events", "payments.utilization_snapshots"]},
        {"name": "Fraud scoring from device telemetry", "rationale": "x", "features": ["device risk"], "tables": ["risk.device_telemetry", "core.consumers"]}]))
    r = c.send("I want to understand which credit accounts are heading for delinquency and what to model.")
    assert r.action == "recommend" and r.stop_reason == "done"
    o = c.ws.options
    assert o[0]["tables"] == ["credit.credit_tradelines", "collections.delinquency_events", "payments.utilization_snapshots"] and "feasible" in o[0]["status"]
    assert o[1]["dropped_unknown_tables"] == ["risk.device_telemetry"] and o[1]["tables"] == ["core.consumers"]       # an invented table is dropped and said so
    assert "Not in your catalogue" in r.text and c.ws.get("recommendations")
    ctx = s.calls("decide")[0][1]["content"]
    assert ctx.count("TABLE ") >= 1 and ctx.count("TABLE ") < 25          # the model saw a retrieved pack, not the catalogue


def test_a_clarifying_question_ends_the_turn_and_is_recorded(db):
    c, s = new(db)
    s.push("decide", decision("ask", "Which outcome do you want to predict: any delinquency, or 90+ days past due?"))
    r = c.send("Build me a risk dataset.")
    assert r.stop_reason == "clarification" and "90+" in r.text and c.ws.messages[-1]["kind"] == "question"


# ---------------------------------------------------------------------------------------------------------- bounded progressive retrieval
def test_the_model_can_ask_for_more_and_only_valid_requests_are_honoured(db):
    c, s = new(db)
    s.push("decide", decision("retrieve", retrieve={"queries": ["delinquency events and days past due", "lender institutions"], "tables": ["collections.delinquency_events", "no.such_table"]}))
    s.push("decide", decision("reply", "Delinquency events record days past due per account."))
    r = c.send("Help me understand loss exposure.")
    assert r.stop_reason == "done" and len(r.retrieval) == 2
    first, second = r.retrieval
    assert any(st["step"] == "sub-question" for st in second["steps"])
    assert "collections.delinquency_events" in second["tables"] and "no.such_table" not in json.dumps(second)
    assert second["stop_reason"] in ("sufficient", "max_calls", "no_progress") and second["calls"] <= RetrievalBudget().max_calls


def test_retrieval_stops_with_a_reason_and_never_loops(db):
    c, s = new(db, max_decides=3)
    for i in range(3):
        s.push("decide", decision("retrieve", retrieve={"queries": [f"concept number {i} about arrears"], "tables": []}))
    r = c.send("Something about arrears.")
    assert r.stop_reason == "decide_budget" and len(s.calls("decide")) == 3 and "searched the catalogue several times" in r.text
    assert all(x["calls"] <= RetrievalBudget().max_calls and x["stop_reason"] for x in r.retrieval)


def test_nothing_further_to_retrieve_is_a_stated_limitation(db):
    c, s = new(db)
    s.push("decide", decision("retrieve", "I cannot see where this lives.", retrieve={"queries": [], "tables": ["not.in_catalogue"]}))
    r = c.send("Can we use social media sentiment?")
    assert r.stop_reason == "no_more_retrieval" and c.ws.messages[-1]["kind"] == "limitation" and not c.pending


def test_the_turn_call_cap_and_bad_output_stop_cleanly(db):
    c, s = new(db, max_calls_per_turn=1)
    s.push("decide", decision("retrieve", retrieve={"queries": ["delinquency"], "tables": []}))
    r = c.send("Delinquency?")
    assert r.stop_reason == "turn_budget" and "model calls already made" in r.text
    c2, s2 = new(db)
    s2.push("decide", "this is not json")
    r2 = c2.send("hello")
    assert r2.stop_reason == "model_output" and c2.ws.plan is None


def test_decompose_and_progressive_budget(db):
    assert decompose("Model repayment risk from utilization trends and delinquency history, plus income verification by region") == [
        "Model repayment risk from utilization trends", "delinquency history", "income verification"]
    c, _ = new(db)
    out = ProgressiveRetriever(c.service, RetrievalBudget(max_calls=2), frozenset(c.service.scope.columns)).gather("Combine utilization trends, delinquency history and income verification across lenders")
    assert out.calls <= 2 and out.stop_reason in ("sufficient", "max_calls", "no_progress", "token_budget", "no_expansion_possible")


# ---------------------------------------------------------------------------------------------------------- specification and feasibility
def test_a_grounded_specification_is_feasible_with_paths_computed_by_code(db):
    c, s = new(db)
    s.push("decide", decision("specify", "Here is a first specification.", spec=SPEC_DELINQ))
    r = c.send("Build a dataset of credit accounts with their limit and worst delinquency.")
    f = r.feasibility
    assert f["status"] in ("feasible", "conditional") and f["missing"] == [] and not f["unconnected"]
    assert {"credit.credit_tradelines", "collections.delinquency_events"} <= set(f["tables"])
    assert any(p["tables"] == ["credit.credit_tradelines", "collections.delinquency_events"] for p in f["paths"])
    assert "Join paths from declared foreign keys" in r.text and c.ws.plan["tables"] and c.ws.version >= 1
    assert any("many rows per parent" in x for x in f["reasons"])                       # tradelines -> delinquency_events is a fan-out


def test_an_unsupported_specification_is_refused_not_repaired(db):
    c, s = new(db)
    bad = {**SPEC_DELINQ, "features": [{"name": "fico", "definition": "external bureau score", "sources": ["bureau.external_scores.fico_score"]}]}
    s.push("decide", decision("specify", spec=bad))
    r = c.send("Use the external FICO score as a feature.")
    assert r.feasibility["status"] == "unsupported" and r.feasibility["missing"] == ["bureau.external_scores.fico_score"]
    assert "I will not build this" in r.text
    s.push("decide", decision("extract"))
    r2 = c.send("Go ahead and build it.")
    assert r2.stop_reason == "unsupported" and not c.pending and not s.calls("sql")      # no SQL was requested for an unsupported specification


def test_a_specification_needing_unconnected_tables_is_unsupported_for_that_principal(server, db):
    dsn = role_dsn(server, db, "qa_two", ["payments.utilization_snapshots", "credit.lenders"])       # the tradelines table between them is not readable
    c, s = new(type("D", (), {"reader_dsn": dsn})())
    spec = {**SPEC_DELINQ, "grain_key": ["payments.utilization_snapshots.utilization_snapshot_id"], "target": {"description": "", "source": ""},
            "features": [{"name": "lender", "definition": "lender name", "sources": ["credit.lenders.lender_name"]}, {"name": "util", "definition": "ratio", "sources": ["payments.utilization_snapshots.utilization_ratio"]}]}
    s.push("decide", decision("specify", spec=spec))
    r = c.send("Utilisation by lender.")
    assert r.feasibility["status"] == "unsupported" and r.feasibility["unconnected"] and "no declared foreign-key path" in r.text


def test_revising_the_specification_invalidates_what_was_built_on_it(db):
    c, s = new(db)
    s.push("decide", decision("specify", spec=SPEC_DELINQ))
    c.send("spec please")
    c.ws.put("sql", {"run_id": "x", "sql": "select 1"})
    v = c.ws.version
    s.push("decide", decision("specify", "Narrower.", spec={**SPEC_DELINQ, "filters": ["only open accounts"]}))
    r = c.send("Only open accounts.")
    assert c.ws.version == v + 1 and c.ws.get("sql") is None and "set aside what was built on it: sql" in r.text


# ---------------------------------------------------------------------------------------------------------- the model-request rules
def test_the_gateway_refuses_a_context_that_names_the_catalogue(db):
    c, s = new(db)
    allowed = {"credit.lenders"}
    big = "\n".join(f"TABLE {t}" for t in sorted(c.service.scope.columns)[:40])
    with pytest.raises(FullCataloguePrevented):
        c.gateway.call("decide", "system", big, "q", {}, allowed)
    with pytest.raises(FullCataloguePrevented):
        c.gateway.call("decide", "system", "TABLE core.consumers", "q", {}, allowed)
    huge = ModelGateway(s, c.gateway.known_ids, max_request_tokens=50)
    with pytest.raises(ContextBudgetExceeded):
        huge.call("decide", "system", "TABLE credit.lenders " + "word " * 200, "q", {}, allowed)
    one = ModelGateway(s, c.gateway.known_ids, max_calls_per_turn=0)
    with pytest.raises(TurnBudgetExceeded):
        one.call("decide", "system", "", "q", {}, allowed)


def test_every_decision_request_is_small_and_names_only_its_pack(db):
    c, s = new(db)
    for q in ("Which accounts become delinquent?", "Total payments by lender", "income verification and credit scores"):
        s.push("decide", decision("reply", "ok"))
        c.send(q)
    assert len(c.gateway.log) == 3
    for rec in c.gateway.log:
        assert rec.tokens < 8000 and len(rec.tables_named) < 25 and set(rec.tables_named) <= set(rec.context_tables)
    assert max(r.tokens for r in c.gateway.log) < c.gateway.max_request_tokens
