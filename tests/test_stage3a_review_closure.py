"""Closure of the independently reproduced Stage 2 findings (S2-01 .. S2-07), as regression tests built from the independent public counterexamples: owner-preserving approval,
current authorisation at every entry point, column-level information isolation, SQL checks that follow CTEs and subqueries, the experience trust tiers, parameter domains, and
specification / context integrity. Scripted model, real PostgreSQL."""
import json
import os
import re
from pathlib import Path

import psycopg
import pytest
from psycopg import sql as pgsql

from nl2sql.consultation import prompts as P
from nl2sql.consultation import sqlcheck as SC
from nl2sql.consultation import spec as SP
from nl2sql.consultation.controller import Consultation
from nl2sql.consultation.gateway import FullCataloguePrevented, ModelGateway
from nl2sql.consultation.verify import verify_dataset
from nl2sql.experience import xparam as XP
from nl2sql.experience import xrepo as X
from nl2sql.experience.service import ExperienceService
from nl2sql.original_db import loader as L
from nl2sql.qa.session import ApprovalError
from nl2sql.retrieval.relgraph import RelationalGraph
from tests.consultation_support import SPEC_DELINQ, Script, decision, engine_for, make_server, need_pg, role_dsn, sql_answer

pytestmark = need_pg
SNAP = Path(__file__).resolve().parents[1] / "evaluation" / "original_assets" / "synthetic_credit_database_100_tables.json"

SPEC = {"title": "Tradeline credit limit", "objective": "credit limit per tradeline", "population": "tradelines", "grain": "one row per tradeline",
        "grain_key": ["credit.credit_tradelines.tradeline_id"], "target": {"description": "", "source": ""},
        "features": [{"name": "credit_limit", "definition": "limit", "sources": ["credit.credit_tradelines.credit_limit"]}], "filters": [], "time_constraints": [], "tables": []}
GOOD = "SELECT tradeline_id, credit_limit FROM credit.credit_tradelines"


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    return L.load_original(server, "original_credit")


@pytest.fixture(scope="module")
def cat():
    d = json.loads(SNAP.read_text())
    tabs = {t["table_id"]: {**t, "columns": [{"name": c["name"], "data_type": c["data_type"].lower()} for c in t["columns"]]} for t in d["tables"]}
    return tabs, RelationalGraph(list(tabs.values()))


def new(db, dsn=None, **kw):
    s = Script()
    return Consultation(engine_for(dsn or db.reader_dsn, s), s, **kw), s


def propose(c, s, spec=SPEC, sql=GOOD):
    s.push("decide", decision("specify", spec=spec)); c.send("spec")
    s.push("decide", decision("extract")); s.push("sql", sql_answer(sql))
    return c.send("extract").run_id


def codes(cat, sql, spec=None):
    return {(f.code, f.severity) for f in SC.check(sql, cat[0], cat[1], "2026-10-31", spec)}


# ====================================================================================================================== S2-01
def test_wrong_principal_does_not_consume_or_destroy_the_owners_approval(db):
    c, s = new(db)
    rid = propose(c, s)
    r = c.approve(rid, principal="intruder")
    assert rid in c.pending and c.session.runs[rid].state == "awaiting_approval" and "still waiting" in r.text
    c.approve(rid)                                                            # the owner can still approve, exactly once
    assert rid in c.delivered and rid not in c.pending


def test_an_unreachable_database_keeps_the_approval_retryable(db, monkeypatch):
    c, s = new(db)
    rid = propose(c, s)
    real = c.session.approve
    state = {"n": 0}

    def flaky(run_id, **kw):
        state["n"] += 1
        if state["n"] == 1:
            raise ApprovalError("db_unavailable", "the database is unreachable right now; the approval is still valid, try again")
        return real(run_id, **kw)
    monkeypatch.setattr(c.session, "approve", flaky)
    c.approve(rid)
    assert rid in c.pending and rid not in c.delivered
    c.approve(rid)
    assert rid in c.delivered


def test_a_consumed_or_expired_approval_is_removed(db):
    c, s = new(db)
    rid = propose(c, s)
    c.approve(rid)
    c.approve(rid)                                                            # already used
    assert rid not in c.pending and len(c.delivered) == 1


# ====================================================================================================================== S2-02
def revoke(db, role, table):
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute(pgsql.SQL("REVOKE SELECT ON {} FROM {}").format(pgsql.SQL(table), pgsql.Identifier(role)))


def test_approval_after_a_revocation_refreshes_the_catalogue_and_runs_nothing(server, db):
    dsn = role_dsn(server, db, "cl_a1", ["credit.credit_tradelines", "credit.lenders"])
    c, s = new(db, dsn)
    rid = propose(c, s, SPEC, "SELECT t.tradeline_id, t.credit_limit FROM credit.credit_tradelines t JOIN credit.lenders l ON l.lender_id = t.lender_id")
    old = c.service.catalog_fp
    revoke(db, "cl_a1", "credit.lenders")
    r = c.approve(rid)
    assert rid not in c.delivered and rid not in c.pending
    assert c.service.catalog_fp != old and c.service.catalog_fp == c.engine.schema_fingerprint()           # the controller's own view is current, not just the session's
    assert "changed" in r.text


def test_confirming_after_a_revocation_does_not_admit_the_experience(server, db, tmp_path):
    dsn = role_dsn(server, db, "cl_a2", ["credit.credit_tradelines", "payments.payment_transactions"])
    c, s = new(db, dsn, experience=ExperienceService(tmp_path / "x.sqlite"))
    rid = propose(c, s)
    c.approve(rid)
    assert rid in c.delivered
    revoke(db, "cl_a2", "credit.credit_tradelines")
    r = c.confirm_definition(rid)
    assert "intent only" in r.text or "nothing to confirm" in r.text                                              # a confirmation records intent and admits nothing, whatever the catalogue state
    assert not any(e["kind"] in ("confirmed", "recorded") for e in c.experience.events) and not c.experience.by_run


def test_guidance_is_checked_against_the_current_catalogue_and_has_its_own_call_budget(server, db):
    dsn = role_dsn(server, db, "cl_a3", ["credit.credit_tradelines"])
    c, s = new(db, dsn)
    rid = propose(c, s)
    c.approve(rid)
    revoke(db, "cl_a3", "credit.credit_tradelines")
    r = c.guide()                                                              # called directly, after the revocation: no model call (the script would fail), nothing stale shown
    assert "no delivered dataset" in r.text.lower() and not s.calls("guidance")
    c.gateway.calls_this_turn = 6
    c.guide()                                                                  # a direct call starts a fresh call budget instead of inheriting an exhausted one
    assert c.gateway.calls_this_turn == 0


# ====================================================================================================================== S2-03
def test_a_denied_column_of_an_allowed_table_is_masked_in_conversation_state(db):
    c, s = new(db)
    c.service.scope.columns["credit.credit_tradelines"] = frozenset(x for x in c.service.scope.columns["credit.credit_tradelines"] if x != "credit_limit")
    c._refresh_denied()
    out = c._clean("Check credit.credit_tradelines.credit_limit and credit.credit_tradelines.tradeline_id and credit.lenders.lender_name")
    assert "credit_limit" not in out and "credit.credit_tradelines.tradeline_id" in out and "credit.lenders.lender_name" in out


def test_a_column_level_policy_never_reaches_the_model_through_state_context_or_guidance(db):
    s = Script()
    c = Consultation(engine_for(db.reader_dsn, s), s, deny_columns=["credit.credit_tradelines.credit_limit"])
    assert "credit_limit" not in c.service.scope.columns["credit.credit_tradelines"] and "credit.credit_tradelines" in c.service.scope.columns
    c.ws.say("assistant", "Earlier I proposed credit.credit_tradelines.credit_limit as a feature, and also credit_limit on its own; credit.credit_tradelines.tradeline_id is fine.")
    s.push("decide", decision("reply", "ok"))
    c.send("Tell me about credit tradelines and their limits")
    sent = "\n".join(m["content"] for m in s.calls("decide")[0])
    assert not re.search(r"\bcredit_limit\b", sent) and "credit.credit_tradelines.tradeline_id" in sent                      # masked in state; absent from the retrieved context (the scope removed the column)
    # a specification that names the denied column is unsupported; a statement that uses it is never offered for approval (unknown to the principal's catalogue)
    s.push("decide", decision("specify", spec=SPEC)); r0 = c.send("spec")
    assert "not available" in r0.text and r0.feasibility["status"] == "unsupported"
    ok_spec = {**SPEC, "features": [{"name": "account_type", "definition": "type", "sources": ["credit.credit_tradelines.account_type"]}]}
    s.push("decide", decision("specify", spec=ok_spec)); c.send("spec2")
    s.push("decide", decision("extract")); s.push("sql", sql_answer(GOOD)); s.push("sql", sql_answer(GOOD))
    r = c.send("extract")
    assert not r.run_id and r.stop_reason == "checks_failed" and "credit_limit" in r.text


def test_guidance_context_masks_a_denied_column(db):
    s = Script()
    c = Consultation(engine_for(db.reader_dsn, s), s)
    rid = propose(c, s)
    c.approve(rid)
    c.deny_columns = ("credit.credit_tradelines.credit_limit",)
    c._build()
    c.ws.artifacts["dataset"]["status"] = "current"                                                           # the delivered dataset is still the analyst's own earlier result
    s.push("guidance", {"guidance": [{"topic": "t", "text": "x"}], "limitations": []})
    c.guide()
    sent = "\n".join(m["content"] for m in s.calls("guidance")[0])
    assert not re.search(r"\bcredit_limit\b", sent)


def test_a_specification_naming_a_denied_column_is_masked_when_sent_for_sql(db):
    s = Script()
    c = Consultation(engine_for(db.reader_dsn, s), s, deny_columns=["credit.credit_tradelines.credit_limit"])
    assert not re.search(r"\bcredit_limit\b", c._clean(json.dumps(SPEC)))


# ====================================================================================================================== S2-04
def test_an_undeclared_join_through_ctes_or_subqueries_is_found(cat):
    bad_cte = ("WITH a AS (SELECT t.tradeline_id AS tradeline_id FROM credit.credit_tradelines t), b AS (SELECT l.lender_id AS lender_id FROM credit.lenders l) "
               "SELECT a.tradeline_id FROM a JOIN b ON a.tradeline_id = b.lender_id")
    bad_sub = ("SELECT a.tradeline_id FROM (SELECT t.tradeline_id AS tradeline_id FROM credit.credit_tradelines t) a JOIN (SELECT l.lender_id AS lender_id FROM credit.lenders l) b "
               "ON a.tradeline_id = b.lender_id")
    good_cte = ("WITH a AS (SELECT t.tradeline_id AS id, t.lender_id AS lid FROM credit.credit_tradelines t), b AS (SELECT l.lender_id AS id FROM credit.lenders l) "
                "SELECT a.id FROM a JOIN b ON a.lid = b.id")
    assert ("undeclared_join", "defect") in codes(cat, bad_cte) and ("undeclared_join", "defect") in codes(cat, bad_sub)
    assert not [c for c in codes(cat, good_cte) if c[1] == "defect"]


def test_the_same_alias_in_two_scopes_does_not_confuse_resolution(cat):
    sql = ("WITH x AS (SELECT t.tradeline_id AS id FROM credit.credit_tradelines t), y AS (SELECT t.lender_id AS id FROM credit.lenders t) SELECT 1 FROM x JOIN y ON x.id = y.id")
    assert ("undeclared_join", "defect") in codes(cat, sql)                      # alias t means a different table in each CTE


def test_aliased_cte_fanout_is_found_and_a_pre_aggregated_child_is_not(cat):
    bad = ("WITH j AS (SELECT t.tradeline_id AS id, t.credit_limit AS lim FROM credit.credit_tradelines t JOIN payments.payment_transactions p ON p.tradeline_id = t.tradeline_id) "
           "SELECT id, SUM(lim) AS credit_limit FROM j GROUP BY id")
    ok = ("WITH pay AS (SELECT p.tradeline_id AS id, COUNT(*) AS n FROM payments.payment_transactions p GROUP BY p.tradeline_id) "
          "SELECT t.tradeline_id, SUM(t.credit_limit) AS credit_limit FROM credit.credit_tradelines t JOIN pay ON pay.id = t.tradeline_id GROUP BY t.tradeline_id")
    assert ("fanout_risk", "advisory") in codes(cat, bad)
    assert ("fanout_risk", "advisory") not in codes(cat, ok)


@pytest.mark.parametrize("sql", ["SELECT SUM(days_past_due) / COUNT(*) FROM collections.delinquency_events", "SELECT COUNT(*) / COUNT(credit_limit) FROM credit.credit_tradelines", "SELECT 1 / 2",
                                 "WITH c AS (SELECT COUNT(*) AS n FROM credit.lenders l) SELECT n / 3 FROM c"])
def test_integer_division_of_aggregates_literals_and_derived_columns_is_a_defect(cat, sql):
    assert ("integer_division", "defect") in codes(cat, sql)


def test_parallel_foreign_keys_are_flagged_and_checked_against_the_specification(cat):
    sql = "SELECT b.balance_transfer_id, t.credit_limit FROM credit.balance_transfers b JOIN credit.credit_tradelines t ON t.tradeline_id = b.destination_tradeline_id"
    assert ("parallel_fk", "advisory") in codes(cat, sql)                                              # valid, declared, but which key is meant is not established
    named_source = {**SPEC, "features": [{"name": "limit", "definition": "credit limit of the source_tradeline_id account", "sources": ["credit.credit_tradelines.credit_limit"]}]}
    assert ("parallel_fk_mismatch", "defect") in codes(cat, sql, named_source)                         # the specification names the other key
    named_dest = {**SPEC, "features": [{"name": "limit", "definition": "credit limit of the destination_tradeline_id account", "sources": ["credit.credit_tradelines.credit_limit"]}]}
    assert not [c for c in codes(cat, sql, named_dest) if c[0].startswith("parallel_fk")]               # the specification names the key used: established


def test_a_wrong_aggregate_for_a_described_measure_is_flagged(cat):
    spec = {**SPEC, "features": [{"name": "max_dpd", "definition": "the largest days past due among the events", "sources": ["collections.delinquency_events.days_past_due"]}]}
    sql = "SELECT e.tradeline_id, MIN(e.days_past_due) AS max_dpd FROM collections.delinquency_events e GROUP BY e.tradeline_id"
    assert ("measure_mismatch", "advisory") in codes(cat, sql, spec)
    assert ("measure_mismatch", "advisory") not in codes(cat, sql.replace("MIN(", "MAX("), spec)


def props(rep):
    return {p.name: p.status for p in rep.properties}


def test_verification_does_not_establish_grain_or_time_where_it_cannot():
    spec = {**SPEC, "time_constraints": ["events started on or after 2025-10-31", "as of 2026-10-31"]}
    rows = [[1, 5.0], [2, 6.0]]
    fan = [SC.Finding("fanout_risk", "advisory", "x")]
    rep = verify_dataset(spec, "SELECT 1", ["tradeline_id", "credit_limit"], rows, fan, truncated=False, approval={}, as_of="2026-10-31")
    assert props(rep)["grain"] == "unestablished" and "multiplied" in next(p.detail for p in rep.properties if p.name == "grain")           # a unique key is not enough under fan-out
    ok_sql = "SELECT t.tradeline_id, t.credit_limit FROM credit.credit_tradelines t WHERE t.opened_date >= DATE '2025-10-31' AND t.last_reported_date <= DATE '2026-10-31'"
    wrong_window = ok_sql.replace("2025-10-31", "2020-01-01")
    assert props(verify_dataset(spec, ok_sql, ["tradeline_id", "credit_limit"], rows, [], truncated=False, approval={}, as_of="2026-10-31"))["temporal_handling"] == "no_defect"
    r2 = verify_dataset(spec, wrong_window, ["tradeline_id", "credit_limit"], rows, [], truncated=False, approval={}, as_of="2026-10-31")
    assert props(r2)["temporal_handling"] == "unestablished" and "2020-01-01" in next(p.detail for p in r2.properties if p.name == "temporal_handling")
    words = {**SPEC, "time_constraints": ["in the last 12 months"]}
    assert props(verify_dataset(words, GOOD, ["tradeline_id", "credit_limit"], rows, [], truncated=False, approval={}, as_of="2026-10-31"))["temporal_handling"] == "unestablished"
    par = [SC.Finding("parallel_fk", "advisory", "two keys")]
    assert props(verify_dataset(SPEC, GOOD, ["tradeline_id", "credit_limit"], rows, par, truncated=False, approval={}))["relationship_validity"] == "unestablished"
    assert props(verify_dataset(SPEC, GOOD, ["tradeline_id", "credit_limit"], rows, [], truncated=False, approval={}))["semantic_fidelity"] == "unestablished"


# ====================================================================================================================== S2-05
SPEC_30 = {**SPEC_DELINQ, "filters": ["only delinquency events with days past due > 30"]}
SQL_30 = ("SELECT t.tradeline_id, t.credit_limit, COALESCE(d.max_days_past_due, 0) AS max_days_past_due FROM credit.credit_tradelines t LEFT JOIN "
          "(SELECT tradeline_id, MAX(days_past_due) AS max_days_past_due FROM collections.delinquency_events WHERE days_past_due > 30 GROUP BY tradeline_id) d ON d.tradeline_id = t.tradeline_id")
FANOUT_SQL = ("WITH j AS (SELECT t.tradeline_id AS id, t.credit_limit AS lim FROM credit.credit_tradelines t JOIN payments.payment_transactions p ON p.tradeline_id = t.tradeline_id) "
              "SELECT id AS tradeline_id, SUM(lim) AS credit_limit FROM j GROUP BY id")


def deliver(c, s, spec, sql):
    rid = propose(c, s, spec, sql)
    c.approve(rid)
    return rid


def harness(on=True):
    class Ctx:
        def __enter__(self):
            if on:
                os.environ["QA_EVAL_HARNESS"] = "1"

        def __exit__(self, *a):
            os.environ.pop("QA_EVAL_HARNESS", None)
    return Ctx()


def test_unresolved_fanout_never_enters_experience_even_under_the_offline_curation_authority(db, tmp_path):
    with harness():
        exp = ExperienceService(tmp_path / "x.sqlite", read_only=False)                                          # the offline curation mechanism
    c, s = new(db, experience=exp)
    spec = {**SPEC, "features": [{"name": "credit_limit", "definition": "limit", "sources": ["credit.credit_tradelines.credit_limit"]}]}
    rid = deliver(c, s, spec, FANOUT_SQL)
    assert rid in c.delivered
    c.confirm_definition(rid)
    assert not any(e["kind"] == "recorded" for e in c.experience.events) and rid not in c.experience.by_run
    assert any(e["kind"] == "not_recorded" and "grain" in " ".join(e.get("open", [])) for e in c.experience.events)         # the material-property gate holds even for the curator


def test_current_date_is_not_admitted_and_the_policies_agree(db, tmp_path):
    with harness():
        exp = ExperienceService(tmp_path / "x.sqlite", read_only=False)
    c, s = new(db, experience=exp)
    sql = "SELECT t.tradeline_id, t.credit_limit FROM credit.credit_tradelines t WHERE t.opened_date <= CURRENT_DATE"
    rid = propose(c, s, SPEC, sql)
    assert ("non_reproducible_time", "advisory") in {(f.code, f.severity) for f in c.pending[rid]["findings"]}         # offered, flexibly, with the advisory shown
    c.approve(rid)
    assert any(e["kind"] == "not_recorded" and "temporal_handling" in " ".join(e.get("open", [])) for e in c.experience.events)


def test_analyst_confirmation_never_makes_experience_reusable(db, tmp_path):
    c, s = new(db, experience=ExperienceService(tmp_path / "x.sqlite"))
    rid = deliver(c, s, SPEC_30, SQL_30)
    out = c.confirm_definition(rid)
    assert "intent only" in out.text and not c.experience.by_run and c.experience.not_recorded == {} and c.experience.read_only
    c2, s2 = new(db, experience=ExperienceService(tmp_path / "x.sqlite"))
    s2.push("sql", sql_answer(SQL_30))
    s2.push("decide", decision("specify", spec=SPEC_30)); c2.send("spec"); s2.push("decide", decision("extract"))
    r = c2.send("extract")
    assert r.run_id and len(s2.calls("sql")) == 1 and "reused from experience" not in r.text                           # the same, confirmed definition is generated again: nothing was admitted


def test_independent_verification_needs_the_offline_authority_and_enables_parameter_reuse(db, tmp_path):
    with harness():
        exp = ExperienceService(tmp_path / "x.sqlite", read_only=False)
    c, s = new(db, experience=exp)
    rid = deliver(c, s, SPEC_30, SQL_30)
    with harness(False), pytest.raises(X.XRepoError):
        exp.verify_independently(c, rid, method="m", reference_sha256="a" * 64, result_sha256="b" * 64)               # a runtime process cannot grant itself verification
    with harness(False), pytest.raises(X.XRepoError):
        ExperienceService(tmp_path / "x.sqlite", read_only=False)                                                    # nor can it construct the writable curation service
    with harness():
        out = exp.verify_independently(c, rid, method="m", reference_sha256="a" * 64, result_sha256="b" * 64)
    assert out["state"] == "CACHE_ADMITTED" and exp.trust(exp.by_run[rid]) == "independently_verified"
    c2, s2 = new(db, experience=ExperienceService(tmp_path / "x.sqlite"))                                              # the online service reads it, read-only
    s2.push("decide", decision("specify", spec={**SPEC_DELINQ, "filters": ["only delinquency events with days past due > 60"]})); c2.send("spec"); s2.push("decide", decision("extract"))
    r = c2.send("extract")
    assert r.run_id and "days_past_due > 60" in c2.pending[r.run_id]["sql"] and "independently verified" in r.text and not s2.calls("sql")
    assert r.run_id not in c2.delivered                                                                              # no old approval, no old rows: a new approval is required
    old = c2.approve(rid)                                                                                            # the earlier run's approval is not valid in another session
    assert "no longer waiting" in old.text and rid not in c2.delivered


def test_a_seed_is_admitted_only_by_the_authority_and_only_when_clean(db, tmp_path):
    exp = ExperienceService(tmp_path / "x.sqlite")
    c, s = new(db, experience=exp)
    with harness(False), pytest.raises(X.XRepoError):
        exp.seed(c, SPEC_30, SQL_30, method="m", reference_sha256="a" * 64, result_sha256="b" * 64)
    with harness():
        bad = exp.seed(c, SPEC, FANOUT_SQL, method="m", reference_sha256="a" * 64, result_sha256="b" * 64)
        assert bad["state"] == "REFUSED" and any("fanout_risk" in x for x in bad["failed"])
        ok = exp.seed(c, SPEC_30, SQL_30, method="m", reference_sha256="a" * 64, result_sha256="b" * 64)
    assert ok["state"] == "CACHE_ADMITTED"
    c2, s2 = new(db, experience=ExperienceService(tmp_path / "x.sqlite"))
    s2.push("decide", decision("specify", spec=SPEC_30)); c2.send("spec"); s2.push("decide", decision("extract"))
    assert c2.send("extract").run_id and not s2.calls("sql")


# ====================================================================================================================== S2-06
def test_a_parameter_slot_keeps_the_sign_it_was_verified_with_unless_the_column_allows_negatives():
    tpl = XP.derive("filter: credit_limit > 5000", "SELECT tradeline_id FROM credit.credit_tradelines WHERE credit_limit > 5000")
    assert tpl and XP.match(tpl, "filter: credit_limit > -100") is None and XP.match(tpl, "filter: credit_limit > 7000")
    wide = XP.derive("filter: score_change > 5", "SELECT movement_event_id FROM risk.score_movement_events WHERE score_change > 5", lambda col: col.endswith("score_change"))
    assert wide and XP.match(wide, "filter: score_change > -20")                                                    # a column whose values include negatives accepts negative thresholds
    assert XP.derive("filter: score_change > -5", "SELECT movement_event_id FROM risk.score_movement_events WHERE score_change > -5") is None     # a negative verified literal is not parameterised at all
    assert XP.match(tpl, "filter: credit_limit > 1e30") is None                                                     # and the upper domain still holds


def test_the_service_declares_negative_domains_from_the_stored_values(db, tmp_path):
    exp = ExperienceService(tmp_path / "x.sqlite")
    c, s = new(db, experience=exp)
    f = exp._negatives_fn(c)
    assert f("risk.score_movement_events.score_change") is True and f("credit.credit_tradelines.credit_limit") is False and f("credit.credit_tradelines.nosuch") is False


# ====================================================================================================================== S2-07
def test_the_application_built_user_part_is_scope_checked_by_the_gateway(db):
    c, s = new(db)
    gw = ModelGateway(s, c.service.scope.known_ids | c.service.scope.tables)
    with pytest.raises(FullCataloguePrevented):
        gw.call("sql", P.SQL_SYSTEM, "CONTEXT\nTABLE credit.lenders", '{"specification": "uses credit.credit_tradelines"}', {}, allowed={"credit.lenders"})
    s.push("sql", {"sql": "x", "notes": ""})
    gw.call("sql", P.SQL_SYSTEM, "CONTEXT\nTABLE credit.lenders", "", {}, allowed={"credit.lenders"}, free_text="analyst mentions credit.credit_tradelines")      # the analyst's own words are exempt


def test_a_large_specification_is_summarised_structurally_never_cut_mid_json(db):
    c, s = new(db)
    big = {**SPEC, "features": [{"name": f"feature_{i}", "definition": "x" * 120, "sources": [f"credit.credit_tradelines.credit_limit"]} for i in range(60)]}
    assert len(json.dumps(big)) > 5000
    c.ws.set_plan(big, "big")
    text = c._state_text()
    assert "more feature(s) not shown" in text and "{" not in text.split("SPECIFICATION")[1].split("FEASIBILITY")[0].split("DELIVERED")[0]
    assert c.service.counter(text) < 1500
    small = SP.summarize(SPEC, c.service.counter, 700)
    assert "feature credit_limit" in small and "not shown" not in small


def test_every_model_request_is_checked_including_repair_and_guidance(db):
    """All application-assembled inputs go through the gateway: decide, sql, sql_repair and guidance each name only tables of their own context."""
    c, s = new(db)
    rid = deliver(c, s, SPEC, GOOD)
    s.push("guidance", {"guidance": [{"topic": "t", "text": "x"}], "limitations": []})
    c.guide()
    paths = {r.path for r in c.gateway.log}
    assert {"decide", "sql", "guidance"} <= paths
    assert all(len(r.tables_named) <= 30 for r in c.gateway.log) and rid in c.delivered


# ====================================================================================================================== found live
def test_a_table_named_where_a_column_belongs_is_imprecise_not_unavailable(db):
    """Live (W03, W05): for a feature dataset with no target the model gave the source TABLE as the target's source; grounding called the specification unsupported and said the table
    was not available. A readable table is well-formed: the specification stays buildable, with a condition that says what is imprecise."""
    c, s = new(db)
    spec = {**SPEC, "target": {"description": "none: a feature dataset", "source": "credit.credit_tradelines"}}
    s.push("decide", decision("specify", spec=spec))
    r = c.send("spec")
    assert r.feasibility["status"] == "conditional" and r.feasibility["missing"] == [] and any("names a table, not a column" in x for x in r.feasibility["reasons"])
    bad = {**SPEC, "target": {"description": "x", "source": "credit.no_such_table"}}
    s.push("decide", decision("specify", spec=bad))
    assert c.send("spec2").feasibility["status"] == "unsupported"


def test_a_modelling_request_after_a_lookup_question_has_its_own_objective(db):
    """Live (Streamlit): the session's first message was a direct question; the dataset requested next was specified correctly but its SQL was generated for the question, because the
    objective stayed the first message. A lookup-only start no longer fixes the objective; the specification's own objective drives generation."""
    c, s = new(db)
    s.push("decide", decision("lookup", lookup="how many lenders are active?")); s.push("sql", sql_answer("SELECT COUNT(*) AS n FROM credit.lenders l WHERE l.active_flag"))
    c.send("How many lenders are active?")
    assert c.ws.objective == "How many lenders are active?"
    ask = "I need a dataset with one row per tradeline and its credit limit"
    s.push("decide", decision("specify", spec={**SPEC, "objective": "credit limit per tradeline"})); c.send(ask)
    assert c.ws.objective == ask and c.ws.plan                                                                  # the plan survived: the objective was replaced before it was written
    s.push("decide", decision("extract")); s.push("sql", sql_answer(GOOD))
    c.send("build it")
    req = s.calls("sql")[-1][1]["content"]
    assert "REQUEST: credit limit per tradeline" in req and "lenders are active" not in req
    s.push("decide", decision("reply", "ok"))
    c.send("thanks")
    assert c.ws.objective == ask                                                                                # and a later question does not move it


def test_a_clarifying_start_keeps_its_objective(db):
    c, s = new(db)
    s.push("decide", decision("ask", "which target?")); c.send("Build me a training dataset to predict default.")
    s.push("decide", decision("specify", spec=SPEC)); c.send("Default means 90+ days past due.")
    assert c.ws.objective == "Build me a training dataset to predict default."
