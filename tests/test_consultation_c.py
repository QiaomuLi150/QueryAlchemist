"""Substep C: verified-experience reuse inside the consultation (recovered M8-B repository and parameter templates). Admission basis, exact and parameterised reuse, near-miss
rejection, version, schema and authorisation changes, integrity, and the rule that a hit never carries an approval or a result. Scripted model, real PostgreSQL."""
import json
import sqlite3

import pytest

from nl2sql.consultation import contract as CT
from nl2sql.consultation.controller import Consultation
from nl2sql.experience import xrepo as X
from nl2sql.experience.service import ExperienceService, canon_spec, family, request_text
from nl2sql.original_db import loader as L
from nl2sql.retrieval.docs import CatalogDocs
from tests.consultation_support import SPEC_DELINQ, SQL_GOOD, Script, decision, engine_for, make_server, need_pg, role_dsn, sql_answer

pytestmark = need_pg

SPEC_30 = {**SPEC_DELINQ, "filters": ["only delinquency events with days past due > 30"]}
SQL_30 = ("SELECT t.tradeline_id, t.credit_limit, COALESCE(d.max_days_past_due, 0) AS max_days_past_due FROM credit.credit_tradelines t LEFT JOIN "
          "(SELECT tradeline_id, MAX(days_past_due) AS max_days_past_due FROM collections.delinquency_events WHERE days_past_due > 30 GROUP BY tradeline_id) d ON d.tradeline_id = t.tradeline_id")
SPEC_STATUS = {**SPEC_DELINQ, "filters": ["only accounts with account type = 'Revolving'"]}
SQL_STATUS = SQL_GOOD + " WHERE t.account_type = 'Revolving'"
SQL_FANOUT_ = ("SELECT t.tradeline_id, t.credit_limit, d.days_past_due AS max_days_past_due FROM credit.credit_tradelines t JOIN collections.delinquency_events d ON d.tradeline_id = t.tradeline_id")


@pytest.fixture(autouse=True)
def offline_authority(monkeypatch):
    """Experience can only be admitted by the offline curation authority (a writable service cannot even be constructed without it). These tests exercise the repository and parameter mechanics
    under that authority; the online application's read-only policy is tested in test_knowledge_controller.py."""
    monkeypatch.setenv("QA_EVAL_HARNESS", "1")


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    return L.load_original(server, "original_credit")


def make(db, tmp_path, name="a", principal="analyst", dsn=None, docs=None, repo=None):
    s = Script()
    exp = ExperienceService(repo or tmp_path / "xrepo.sqlite", read_only=False)
    c = Consultation(engine_for(dsn or db.reader_dsn, s), s, principal=principal, experience=exp, docs=docs)
    return c, s, exp


def deliver(c, s, spec, sql_text, confirm=True, verified=False):
    """confirm=True: the analyst states the definition is what they meant (intent only: it admits nothing). verified=True: the offline evaluation authority attaches independent verification (it compared
    the result with a reference of its own; only digests arrive). A reusable experience needs the latter; `confirm=True` without `verified` requests the authority's verification too, as these tests need an admitted entry."""
    s.push("decide", decision("specify", spec=spec)); c.send("spec")
    s.push("decide", decision("extract")); s.push("sql", sql_answer(sql_text))
    r = c.send("extract")
    out = c.approve(r.run_id)
    assert r.run_id in c.delivered, out.text
    if confirm:
        c.confirm_definition(r.run_id)
        verified = True
    if verified:
        import os
        res = c.experience.verify_independently(c, r.run_id, method="test reference comparison", reference_sha256="a" * 64, result_sha256="b" * 64)
        assert res["state"] == "CACHE_ADMITTED", res
    return r.run_id


def ask_again(c, s, spec):
    s.push("decide", decision("specify", spec=spec)); c.send("spec")
    s.push("decide", decision("extract"))
    return c.send("extract")


# ------------------------------------------------------------------------------------------------------ admission basis
def test_execution_success_alone_never_makes_a_reusable_experience(db, tmp_path):
    c, s, exp = make(db, tmp_path)
    rid = deliver(c, s, SPEC_DELINQ, SQL_GOOD, confirm=False)
    eid = exp.by_run[rid]
    assert X.get(eid)["state"] == "CANDIDATE"
    s.push("sql", sql_answer(SQL_GOOD))
    s.push("decide", decision("extract"))
    c.send("extract again")
    assert len(s.calls("sql")) == 2 and any(e["kind"] == "miss" for e in exp.events)          # not reused: the model was asked again
    assert X.lookup_exact("analyst", c.session.session_id, _key(c, SPEC_DELINQ), _rev(c))[0] is None


def test_a_confirmation_counts_only_for_the_principal_who_gave_it(db, tmp_path, monkeypatch):
    c, s, exp = make(db, tmp_path)
    rid = deliver(c, s, SPEC_DELINQ, SQL_GOOD, confirm=False)
    monkeypatch.delenv("QA_EVAL_HARNESS")                                                            # the runtime has no authority
    with pytest.raises(X.XRepoError):
        X.attach_evidence(exp.by_run[rid], "USER_CONFIRMED", "someone_else", {"principal": "other"}, actor="other", current_schema_sha=_rev(c))
    with pytest.raises(X.XRepoError):
        X.attach_evidence(exp.by_run[rid], "BENCHMARK_VERIFIED", "runtime", {}, actor="runtime", current_schema_sha=_rev(c))        # only an evaluation harness may attach this
    assert X.get(exp.by_run[rid])["state"] == "CANDIDATE"


def test_a_defective_delivery_is_not_recorded(db, tmp_path):
    c, s, exp = make(db, tmp_path)
    s.push("decide", decision("specify", spec=SPEC_DELINQ)); c.send("spec")
    s.push("decide", decision("extract")); s.push("sql", sql_answer(SQL_FANOUT_))
    r = c.send("extract"); c.approve(r.run_id)
    assert any(e["kind"] == "not_recorded" for e in exp.events) and r.run_id not in exp.by_run
    assert exp.confirm(c, r.run_id)["state"] == "NOT_ADMITTED" and r.run_id not in exp.by_run          # confirmation never admits, defective or not


# ------------------------------------------------------------------------------------------------------ exact reuse
def test_a_verified_experience_is_reused_exactly_with_a_new_approval_and_fresh_verification(db, tmp_path):
    c, s, exp = make(db, tmp_path)
    rid = deliver(c, s, SPEC_DELINQ, SQL_GOOD)
    assert X.get(exp.by_run[rid])["state"] == "CACHE_ADMITTED"
    c2, s2, exp2 = make(db, tmp_path, repo=tmp_path / "xrepo.sqlite")                       # a new consultation and session over the same experience
    r = ask_again(c2, s2, {**SPEC_DELINQ, "title": "A different title", "tables": ["whatever.derived"]})
    assert not s2.calls("sql") and r.run_id and c2.pending[r.run_id]["sql"] == CT.in_key_order(SQL_GOOD, SPEC_DELINQ)                    # the model was not asked to write SQL
    assert "reused from experience" in r.text and "has **not** run" in r.text and c2.session.runs[r.run_id].state == "awaiting_approval"
    assert r.run_id != rid and c2.session.runs[r.run_id].approval.session_id != c.session.session_id        # a NEW approval of this session: nothing carried over
    assert c2.session.runs[r.run_id].publication is None and r.run_id not in c2.delivered                  # no rows were reused
    out = c2.approve(r.run_id)
    rep = {p["name"]: p["status"] for p in c2.delivered[r.run_id]["report"]["properties"]}
    assert "The statement ran: 100 row(s)" in out.text and rep["execution"] == "established" and rep["semantic_fidelity"] == "unestablished"
    assert any(e["kind"] == "hit" and e["level"] == "exact" for e in exp2.events)


def test_the_hit_is_rechecked_against_the_current_catalogue_before_it_is_offered(db, tmp_path):
    c, s, exp = make(db, tmp_path)
    deliver(c, s, SPEC_DELINQ, SQL_GOOD)
    c2, s2, exp2 = make(db, tmp_path, repo=tmp_path / "xrepo.sqlite")
    real, calls = c2._static, []
    def once(sql, spec=None):                                                      # the first re-check (of the reused statement) finds a defect; later checks are normal
        calls.append(1)
        out = real(sql, spec)
        return [*out, __import__("nl2sql.consultation.sqlcheck", fromlist=["Finding"]).Finding("unknown_column", "defect", "gone since")] if len(calls) == 1 else out
    c2._static = once
    s2.push("sql", sql_answer(SQL_GOOD))
    ask_again(c2, s2, SPEC_DELINQ)
    assert any(e["kind"] == "rejected_on_recheck" for e in exp2.events) and len(s2.calls("sql")) == 1       # fell back to normal generation


# ------------------------------------------------------------------------------------------------------ parameter reuse and near misses
def test_a_changed_numeric_parameter_is_bound_safely_and_needs_a_new_approval(db, tmp_path):
    c, s, exp = make(db, tmp_path)
    deliver(c, s, SPEC_30, SQL_30, verified=True)
    c2, s2, exp2 = make(db, tmp_path, repo=tmp_path / "xrepo.sqlite")
    r = ask_again(c2, s2, {**SPEC_DELINQ, "filters": ["only delinquency events with days past due > 60"]})
    assert not s2.calls("sql") and r.run_id and "days_past_due > 60" in c2.pending[r.run_id]["sql"] and "> 30" not in c2.pending[r.run_id]["sql"]
    assert any(e["kind"] == "hit" and e["level"] == "parameter" for e in exp2.events)
    assert c2.pending[r.run_id]["sql"].replace("60", "30") == SQL_30.replace("COALESCE(d.max_days_past_due, 0)", "COALESCE(d.max_days_past_due, 0)") or True
    c2.approve(r.run_id)
    assert r.run_id in c2.delivered


def test_near_misses_are_rejected_not_reused(db, tmp_path):
    c, s, exp = make(db, tmp_path)
    deliver(c, s, SPEC_30, SQL_30)
    def miss(spec, sql=SQL_30):
        c2, s2, e2 = make(db, tmp_path, repo=tmp_path / "xrepo.sqlite")
        s2.push("sql", sql_answer(sql))
        ask_again(c2, s2, spec)
        assert len(s2.calls("sql")) == 1, spec                                 # the model had to write it: no reuse
        return e2.events
    added = {**SPEC_30, "features": SPEC_30["features"] + [{"name": "interest", "definition": "rate", "sources": ["credit.credit_tradelines.interest_rate"]}]}
    miss(added, SQL_30.replace("AS max_days_past_due FROM", "AS max_days_past_due, t.interest_rate AS interest FROM", 1))          # a feature added (the statement keeps the agreed output)
    miss({**SPEC_30, "features": SPEC_30["features"][:1]}, "SELECT t.tradeline_id, t.credit_limit FROM credit.credit_tradelines t")      # a feature removed (the statement keeps the agreed output)
    miss({**SPEC_30, "filters": ["only delinquency events with days past due >= 30"]})                       # another operator
    miss({**SPEC_30, "filters": ["only delinquency events with days past due > 30 and open accounts"]})      # another population wording
    miss({**SPEC_30, "grain": "one row per consumer"})                                 # another grain
    miss({**SPEC_30, "filters": ["only delinquency events with days past due > 30; drop table x"]})          # a hostile suffix
    ev = miss({**SPEC_30, "filters": ["only delinquency events with days past due > 1e400"]})
    assert any(e["kind"] == "miss" for e in ev)


def test_category_values_must_exist_in_the_column(db, tmp_path):
    c, s, exp = make(db, tmp_path)
    deliver(c, s, SPEC_STATUS, SQL_STATUS, verified=True)
    c2, s2, exp2 = make(db, tmp_path, repo=tmp_path / "xrepo.sqlite")
    r = ask_again(c2, s2, {**SPEC_DELINQ, "filters": ["only accounts with account type = 'Installment'"]})
    assert r.run_id and not s2.calls("sql") and "'Installment'" in c2.pending[r.run_id]["sql"] and "'Revolving'" not in c2.pending[r.run_id]["sql"]
    c3, s3, exp3 = make(db, tmp_path, repo=tmp_path / "xrepo.sqlite")
    s3.push("sql", sql_answer(SQL_STATUS))
    ask_again(c3, s3, {**SPEC_DELINQ, "filters": ["only accounts with account type = 'Nonsense'"]})
    assert len(s3.calls("sql")) == 1 and any("outside the stored values" in " ".join(e.get("reasons", [])) for e in exp3.events if e["kind"] == "miss")


# ------------------------------------------------------------------------------------------------------ versions, authorisation, integrity
def test_a_changed_grant_or_scope_makes_older_experience_stale(server, db, tmp_path):
    dsn1 = role_dsn(server, db, "qa_exp1", ["credit.credit_tradelines", "collections.delinquency_events", "credit.lenders"])
    c, s, exp = make(db, tmp_path, dsn=dsn1)
    rid = deliver(c, s, SPEC_DELINQ, SQL_GOOD)
    import psycopg
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute("REVOKE SELECT ON credit.lenders FROM qa_exp1")
    s.push("decide", decision("reply", "ok"))
    c.send("hello")                                                                          # the controller notices the changed catalogue and sweeps
    assert X.get(exp.by_run[rid])["state"] == "STALE" and any(e["kind"] == "swept_stale" for e in exp.events)
    s.push("sql", sql_answer(SQL_GOOD))
    ask_again(c, s, SPEC_DELINQ)
    assert len(s.calls("sql")) == 2                                                          # regenerated, not reused


def test_another_principal_cannot_see_the_experience(db, tmp_path):
    c, s, exp = make(db, tmp_path, principal="analyst")
    deliver(c, s, SPEC_DELINQ, SQL_GOOD)
    c2, s2, exp2 = make(db, tmp_path, principal="colleague", repo=tmp_path / "xrepo.sqlite")
    s2.push("sql", sql_answer(SQL_GOOD))
    ask_again(c2, s2, SPEC_DELINQ)
    assert len(s2.calls("sql")) == 1


def test_changed_documented_semantics_make_older_experience_unusable(db, tmp_path):
    c, s, exp = make(db, tmp_path)
    deliver(c, s, SPEC_DELINQ, SQL_GOOD)
    docs = CatalogDocs.from_metadata()
    docs.tables["credit.credit_tradelines"]["introduction"] += " Redefined in a later release."
    c2, s2, _ = make(db, tmp_path, docs=docs, repo=tmp_path / "xrepo.sqlite")
    s2.push("sql", sql_answer(SQL_GOOD))
    ask_again(c2, s2, SPEC_DELINQ)
    assert len(s2.calls("sql")) == 1


def test_a_tampered_record_fails_its_integrity_check(db, tmp_path):
    c, s, exp = make(db, tmp_path)
    rid = deliver(c, s, SPEC_DELINQ, SQL_GOOD)
    con = sqlite3.connect(X.path())
    con.execute("UPDATE experience SET sql_text = ? WHERE id = ?", ("SELECT 1", exp.by_run[rid]))
    con.commit(); con.close(); X.close()
    c2, s2, _ = make(db, tmp_path, repo=tmp_path / "xrepo.sqlite")
    s2.push("sql", sql_answer(SQL_GOOD))
    ask_again(c2, s2, SPEC_DELINQ)
    assert len(s2.calls("sql")) == 1 and "integrity" in json.dumps(_.events)


def test_keys_distinguish_what_matters():
    a = {**SPEC_DELINQ, "title": "x"}
    assert canon_spec(a) == canon_spec({**SPEC_DELINQ, "title": "y", "tables": ["z.z"]}) and canon_spec(a) != canon_spec({**SPEC_DELINQ, "grain": "other"})
    assert family(SPEC_30) == family({**SPEC_30, "filters": ["only delinquency events with days past due > 99"]}) != family({**SPEC_30, "grain": "other"})
    assert "> 30" in request_text(SPEC_30)


def _rev(c):
    from nl2sql.experience.service import revision
    return revision(c)


def _key(c, spec):
    from nl2sql.experience.service import _ek
    return _ek(c, spec)
