"""Substep B: flexible governed SQL generation, static schema and relationship checks, approval-bound execution, per-property verification, export, lookups, guidance, and the
authorization and approval invariants, through the whole consultation on the original database. Scripted model, real PostgreSQL."""
import io
import json
import zipfile

import psycopg
import pytest

from nl2sql.consultation import contract as CT
from nl2sql.consultation import sqlcheck as SC
from nl2sql.consultation.controller import Consultation
from nl2sql.original_db import loader as L
from nl2sql.qa.engine import introspect
from nl2sql.retrieval.relgraph import RelationalGraph
from tests.consultation_support import SPEC_DELINQ, SQL_GOOD, SQL_UNDECLARED, Script, decision, engine_for, make_server, need_pg, role_dsn, sql_answer

pytestmark = need_pg

SQL_FANOUT = ("SELECT t.tradeline_id, t.credit_limit, d.days_past_due AS max_days_past_due FROM credit.credit_tradelines t JOIN collections.delinquency_events d ON d.tradeline_id = t.tradeline_id")
SQL_THREE = ("SELECT c.consumer_id, c.customer_tier, MAX(d.days_past_due) AS max_days_past_due FROM core.consumers c JOIN credit.credit_tradelines t ON t.consumer_id = c.consumer_id "
             "JOIN collections.delinquency_events d ON d.tradeline_id = t.tradeline_id GROUP BY c.consumer_id, c.customer_tier")
SPEC_THREE = {**SPEC_DELINQ, "title": "Worst delinquency per consumer", "grain": "one row per consumer", "grain_key": ["core.consumers.consumer_id"],
              "target": {"description": "", "source": ""},
              "features": [{"name": "customer_tier", "definition": "tier", "sources": ["core.consumers.customer_tier"]},
                           {"name": "max_days_past_due", "definition": "worst days past due across the consumer's accounts", "sources": ["collections.delinquency_events.days_past_due"]}]}


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    return L.load_original(server, "original_credit")


def new(db, **kw):
    s = Script()
    return Consultation(engine_for(db.reader_dsn, s), s, **kw), s


def to_pending(c, s, spec=SPEC_DELINQ, sql_text=SQL_GOOD):
    s.push("decide", decision("specify", spec=spec))
    c.send("Build a dataset for my objective.")
    s.push("decide", decision("extract"))
    s.push("sql", sql_answer(sql_text, "limit and worst days past due per account"))
    r = c.send("Yes, extract it.")
    return r


# ---------------------------------------------------------------------------------------------------------------------- end to end
def test_a_consultation_runs_from_objective_to_exported_dataset(db):
    c, s = new(db)
    s.push("decide", decision("recommend", approaches=[{"name": "Delinquency", "rationale": "r", "features": ["limit"], "tables": ["credit.credit_tradelines", "collections.delinquency_events"]}]))
    c.send("Which credit accounts become delinquent and what can I model?")
    r = to_pending(c, s)
    assert r.run_id and r.run_id in c.pending and "has **not** run" in r.text
    sql_ctx = s.calls("sql")[0][1]["content"]
    assert "JOINS" in sql_ctx and "fk_delinquency_events_tradeline_id" in sql_ctx and "collections.delinquency_events(tradeline_id) -> credit.credit_tradelines(tradeline_id)" in sql_ctx
    assert '"as_of_date":"2026-10-31"' in sql_ctx.replace(" ", "") or "2026-10-31" in sql_ctx
    out = c.approve(r.run_id)
    assert "The statement ran: 100 row(s)" in out.text
    d = c.delivered[r.run_id]
    rep = {p["name"]: p["status"] for p in d["report"]["properties"]}
    assert rep["execution"] == "established" and rep["authorization"] == "established" and rep["schema_validity"] == "no_defect" and rep["relationship_validity"] == "no_defect"
    assert rep["grain"] == "no_defect" and rep["features"] == "no_defect" and rep["semantic_fidelity"] == "unestablished"          # never rolled into one "verified"
    assert c.ws.get("dataset")["rows"] == 100 and c.ws.deliveries[0]["id"] == "D1" and c.ws.get("validation")
    z = zipfile.ZipFile(io.BytesIO(c.export(r.run_id)))
    assert sorted(z.namelist()) == ["dataset.csv", "provenance.json", "query.sql", "specification.json", "verification.json"]
    prov = json.loads(z.read("provenance.json"))
    assert prov["origin"] == "model_sql" and prov["specification_digest"] and prov["catalogue_fingerprint"] == c.service.catalog_fp and prov["approval_digest"]
    assert len(z.read("dataset.csv").decode().splitlines()) == 101 and z.read("query.sql").decode().strip().startswith("SELECT t.tradeline_id")


def test_a_three_table_extraction_uses_the_declared_intermediate_relation(db):
    c, s = new(db)
    r = to_pending(c, s, SPEC_THREE, SQL_THREE)
    sources = {x.rpartition(".")[0] for f in SPEC_THREE["features"] for x in f["sources"]}
    assert "credit.credit_tradelines" not in sources and "credit.credit_tradelines" in c.ws.plan["tables"]       # consumers -> tradelines -> delinquency_events: found by the graph, not named by the model
    ctx = s.calls("sql")[0][1]["content"]
    assert "TABLE credit.credit_tradelines" in ctx and "fk_credit_tradelines_consumer_id" in ctx and "fk_delinquency_events_tradeline_id" in ctx
    assert not SC.defects(next(p for p in [c.pending[r.run_id]])["findings"])
    out = c.approve(r.run_id)
    assert c.delivered[r.run_id]["report"]["properties"][0]["status"] == "established" and "row(s)" in out.text
    assert any(p["name"] == "grain" and p["status"] == "no_defect" for p in c.delivered[r.run_id]["report"]["properties"])


def test_flexible_sql_is_not_limited_to_operators_and_its_defects_are_reported(db):
    c, s = new(db)
    r = to_pending(c, s, SPEC_DELINQ, SQL_FANOUT)                      # a legitimate declared join that multiplies rows per account
    assert r.run_id
    c.approve(r.run_id)
    rep = {p["name"]: p for p in c.delivered[r.run_id]["report"]["properties"]}
    assert rep["grain"]["status"] == "defect" and "duplicated key value" in rep["grain"]["detail"]


# ---------------------------------------------------------------------------------------------------------------------- checks and repair
def test_an_undeclared_join_is_repaired_once_and_the_repair_is_what_is_offered(db):
    c, s = new(db)
    s.push("decide", decision("specify", spec=SPEC_DELINQ)); c.send("spec")
    s.push("decide", decision("extract"))
    s.push("sql", sql_answer(SQL_UNDECLARED)); s.push("sql", sql_answer(SQL_GOOD))
    r = c.send("extract")
    assert len(s.calls("sql")) == 2 and "after one repair" in r.text and r.run_id
    repair_prompt = s.calls("sql")[1][1]["content"]
    assert "undeclared_join" in repair_prompt and "delinquency_id = " in repair_prompt
    assert c.pending[r.run_id]["sql"] == CT.in_key_order(SQL_GOOD, SPEC_DELINQ)                                              # the repaired statement, in the order of its agreed key


def test_a_statement_that_still_has_defects_is_not_offered_for_approval(db):
    c, s = new(db)
    s.push("decide", decision("specify", spec=SPEC_DELINQ)); c.send("spec")
    s.push("decide", decision("extract"))
    s.push("sql", sql_answer(SQL_UNDECLARED)); s.push("sql", sql_answer(SQL_UNDECLARED))
    r = c.send("extract")
    assert r.stop_reason == "checks_failed" and not r.run_id and not c.pending and "not offering it for approval" in r.text and "undeclared_join" in r.text


def test_unverified_statements_can_be_allowed_but_stay_flagged(db):
    c, s = new(db, allow_unverified=True)
    s.push("sql", sql_answer(SQL_UNDECLARED))                                  # the repair attempt also fails: the statement is offered anyway, flagged
    r = to_pending(c, s, SPEC_DELINQ, SQL_UNDECLARED)
    assert r.run_id
    c.approve(r.run_id)
    rep = {p["name"]: p["status"] for p in c.delivered[r.run_id]["report"]["properties"]}
    assert rep["relationship_validity"] == "defect"


def test_static_checks_cover_identifiers_joins_arithmetic_and_time(db):
    tabs = {t["table_id"]: t for t in introspect(db.reader_dsn)}
    g = RelationalGraph(list(tabs.values()))
    codes = lambda q: {f.code for f in SC.check(q, tabs, g, "2026-10-31")}
    assert codes(SQL_GOOD) == set() and codes(SQL_THREE) == set()                        # CTE/subquery aliases and declared keys are not false positives
    assert "unknown_table" in codes("SELECT 1 FROM core.not_a_table")
    assert "unknown_column" in codes("SELECT c.nope FROM core.consumers c")
    assert "undeclared_join" in codes("SELECT 1 FROM core.consumers c JOIN credit.lenders l ON c.consumer_id = l.lender_id")
    assert "undeclared_join" in codes("SELECT 1 FROM core.consumers c, credit.lenders l WHERE c.consumer_id = l.lender_id")
    assert "cartesian_join" in codes("SELECT 1 FROM core.consumers c CROSS JOIN credit.lenders l")
    assert "integer_division" in codes("SELECT s.credit_score / s.number_of_tradelines FROM risk.credit_score_snapshots s")
    assert "integer_division" not in codes("SELECT s.credit_score::numeric / NULLIF(s.number_of_tradelines, 0) FROM risk.credit_score_snapshots s")
    assert "unguarded_denominator" in codes("SELECT t.current_balance / t.credit_limit FROM credit.credit_tradelines t")
    assert "unguarded_denominator" not in codes("SELECT t.current_balance / NULLIF(t.credit_limit, 0) FROM credit.credit_tradelines t")
    assert "non_reproducible_time" in codes("SELECT CURRENT_DATE - t.opened_date FROM credit.credit_tradelines t")
    assert "fanout_risk" in codes("SELECT SUM(t.credit_limit) FROM credit.credit_tradelines t JOIN collections.delinquency_events d ON d.tradeline_id = t.tradeline_id")
    assert "unparsable" in codes("SELEC FROM")


# ---------------------------------------------------------------------------------------------------------------------- approval and authorization invariants
def test_approval_is_single_use_and_bound_to_the_specification_version(db):
    c, s = new(db)
    r = to_pending(c, s)
    c.approve(r.run_id)
    again = c.approve(r.run_id)
    assert "no longer waiting for approval" in again.text and len(c.delivered) == 1                  # no second execution, no replay of the result
    r2 = to_pending(c, s)                                                                            # a second statement for a revised specification
    s.push("decide", decision("specify", spec={**SPEC_DELINQ, "filters": ["only open accounts"]}))
    c.send("only open accounts")
    stale = c.approve(r2.run_id)
    assert "specification changed" in stale.text and r2.run_id not in c.delivered


def test_a_different_principal_cannot_use_the_approval(db):
    c, s = new(db)
    r = to_pending(c, s)
    out = c.approve(r.run_id, principal="someone_else")
    assert "wrong_principal" in out.text and r.run_id not in c.delivered


def test_a_changed_grant_voids_pending_work_and_narrows_what_can_be_retrieved(server, db):
    dsn = role_dsn(server, db, "qa_shrink", ["credit.credit_tradelines", "collections.delinquency_events", "credit.lenders"])
    s = Script()
    c = Consultation(engine_for(dsn, s), s)
    r = to_pending(c, s)
    assert r.run_id
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute("REVOKE SELECT ON collections.delinquency_events FROM qa_shrink")
    s.push("decide", decision("reply", "ok"))
    out = c.send("hello again")
    assert "access or the database schema changed" in out.text and not c.pending
    assert "collections.delinquency_events" not in c.service.scope.columns
    assert "no longer waiting" in c.approve(r.run_id).text
    ctx = s.calls("decide")[-1][1]["content"]
    assert "TABLE collections.delinquency_events" not in ctx and "[unavailable]" in ctx            # no longer retrieved, and the earlier specification's mention is not shown again


def test_objectives_the_principal_cannot_support_are_declined_before_any_sql(server, db):
    dsn = role_dsn(server, db, "qa_small", ["credit.lenders"])
    s = Script()
    c = Consultation(engine_for(dsn, s), s)
    s.push("decide", decision("specify", spec=SPEC_DELINQ))
    c.send("delinquency dataset")
    s.push("decide", decision("extract"))
    r = c.send("extract")
    assert r.stop_reason == "unsupported" and not s.calls("sql") and not c.pending


# ---------------------------------------------------------------------------------------------------------------------- lookups and guidance
def test_a_side_question_is_answered_by_its_own_governed_query_without_touching_the_dataset(db):
    c, s = new(db)
    r = to_pending(c, s)
    c.approve(r.run_id)
    ds = c.ws.get("dataset")
    s.push("decide", decision("lookup", lookup="How many lenders are there?"))
    s.push("sql", sql_answer("SELECT COUNT(*) AS lenders FROM credit.lenders"))
    r2 = c.send("How many lenders are there?")
    assert r2.run_id and c.pending[r2.run_id]["kind"] == "lookup"
    out = c.approve(r2.run_id)
    assert "1 row(s)" in out.text and c.ws.get("dataset") == ds and c.ws.get("lookup")["question"] == "How many lenders are there?"


def test_guidance_is_labelled_and_built_from_a_profile_not_from_rows_or_the_catalogue(db):
    c, s = new(db)
    r = to_pending(c, s)
    c.approve(r.run_id)
    s.push("decide", decision("guide"))
    s.push("guidance", {"guidance": [{"topic": "Target", "text": "Define the target on a window that ends before the observation date."}], "limitations": ["no outcome window is in the dataset"]})
    out = c.send("What should I watch out for when modelling this?")
    assert "not verified" in out.text and "Target" in out.text and c.ws.get("guidance")
    gctx = s.calls("guidance")[0][1]["content"]
    assert "DATASET PROFILE" in gctx and "TABLE " not in gctx and "semantic_fidelity" in gctx and len(gctx) < 7000


# ---------------------------------------------------------------------------------------------------------------------- bounded context on every path
def test_every_model_request_in_a_full_consultation_is_bounded(db):
    c, s = new(db)
    s.push("decide", decision("recommend", approaches=[{"name": "A", "rationale": "r", "features": [], "tables": ["credit.credit_tradelines"]}]))
    c.send("What can I model about credit accounts?")
    s.push("decide", decision("retrieve", retrieve={"queries": ["delinquency"], "tables": []})); s.push("decide", decision("specify", spec=SPEC_DELINQ))
    c.send("Add delinquency history.")
    s.push("decide", decision("extract"))
    s.push("sql", sql_answer(SQL_UNDECLARED)); s.push("sql", sql_answer(SQL_GOOD))
    r = c.send("Build it.")
    c.approve(r.run_id)
    s.push("decide", decision("lookup", lookup="How many lenders?")); s.push("sql", sql_answer("SELECT COUNT(*) FROM credit.lenders"))
    c.send("How many lenders?")
    s.push("decide", decision("guide")); s.push("guidance", {"guidance": [], "limitations": []})
    c.send("Guidance please.")
    summ = c.gateway.summary()
    assert {"decide", "sql", "sql_repair", "guidance"} <= set(summ)
    for rec in c.gateway.log:
        assert rec.tokens <= c.gateway.max_request_tokens and len(rec.tables_named) <= 30 and set(rec.tables_named) <= set(rec.context_tables)
    assert max(v["max_tokens"] for v in summ.values()) < 9000 and max(v["max_tables"] for v in summ.values()) < 30
    assert c.service.reference().tokens > 20000                                                 # for scale: the whole catalogue would not have fitted any of them
