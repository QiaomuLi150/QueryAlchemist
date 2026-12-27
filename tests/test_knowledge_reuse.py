"""Executable reuse of independently verified templates (L1 exact, L2 parameterised) and the parameter-binding rules (S2-08). Matching is pure; the end-to-end behaviour (fresh approval,
authorisation, near misses, switches) runs on the original database with a scripted model."""
import copy
import json
from decimal import Decimal

import pytest

from nl2sql.consultation.controller import Consultation
from nl2sql.experience import xparam as XP
from nl2sql.knowledge.repository import KnowledgeRepository
from nl2sql.knowledge.reuse import ExecutableReuse
from nl2sql.knowledge.service import KnowledgeConfig, KnowledgeService
from nl2sql.original_db import loader as L
from nl2sql.retrieval.docs import CatalogDocs
from tests.consultation_support import Script, decision, engine_for, make_server, need_pg, role_dsn, sql_answer


# ====================================================================================================================== S2-08: canonical parameter identities
def test_a_repeated_literal_that_is_the_same_parameter_binds_everywhere():
    sql = ("SELECT SUM(CASE WHEN a.score >= 600 THEN 1 ELSE 0 END) AS hi, COUNT(*) AS n FROM risk.credit_score_snapshots a WHERE a.score >= 600")
    req = "How many snapshots have a score of at least 600?"
    tpl = XP.derive(req, sql)
    assert tpl and len(tpl["params"]) == 1 and len(tpl["params"][0]["slots"]) == 2
    vals = XP.match(tpl, "How many snapshots have a score of at least 700?")
    bound = XP.bind(sql, tpl, vals)
    assert bound.count("700") == 2 and "600" not in bound


def test_the_same_value_under_different_columns_or_operators_stays_fixed():
    sql = "SELECT COUNT(*) FROM risk.credit_score_snapshots a WHERE a.score >= 600 AND a.recent_inquiry_count > 600"
    assert XP.derive("How many snapshots have score at least 600 and inquiries above 600?", sql) is None       # unrelated occurrences are never guessed at
    sql2 = "SELECT COUNT(*) FROM risk.credit_score_snapshots a WHERE a.score >= 600 AND a.score < 600"
    assert XP.derive("scores from 600 up to 600", sql2) is None


def test_a_request_that_repeats_the_value_is_ambiguous_and_not_parameterised():
    sql = "SELECT COUNT(*) FROM risk.credit_score_snapshots a WHERE a.score >= 600"
    assert XP.derive("snapshots with score at least 600 compared with 600 last year", sql) is None


def test_out_of_domain_values_are_refused_but_negatives_are_not_prohibited_universally():
    sql = "SELECT COUNT(*) FROM risk.credit_score_snapshots a WHERE a.score >= 600"
    tpl = XP.derive("snapshots with score at least 600", sql)
    assert XP.match(tpl, "snapshots with score at least -5") is None                     # slot verified with a non-negative threshold keeps its sign
    wide = XP.derive("snapshots with score at least 600", sql, allows_negative=lambda col: True)
    assert XP.match(wide, "snapshots with score at least -5") is not None                # a column whose meaning allows negatives declares the wide domain
    assert XP.match(tpl, "snapshots with score at least 10000000000000000") is None


def test_binding_cannot_change_the_statement_outside_its_literals():
    sql = "SELECT COUNT(*) FROM risk.credit_score_snapshots a WHERE a.score >= 600"
    tpl = XP.derive("snapshots with score at least 600", sql)
    vals = XP.match(tpl, "snapshots with score at least 650")
    assert XP.bind(sql, tpl, vals).endswith(">= 650")
    broken = json.loads(json.dumps(tpl))
    broken["params"][0]["slots"] = [9]
    with pytest.raises(ValueError):
        XP.bind(sql, broken, vals)                                                         # a slot that is no longer a literal of the verified statement is never bound
    import sqlglot
    other = XP.bind(sql, tpl, XP.match(tpl, "snapshots with score at least 1"))
    assert sqlglot.parse_one(other.replace(">= 1", ">= 600"), read="postgres").sql() == sqlglot.parse_one(sql, read="postgres").sql()        # only the designated literal differs from the verified statement


# ====================================================================================================================== matching
@pytest.fixture(scope="module")
def repo():
    return KnowledgeRepository.load()


def _numeric(repo):
    return next(e for e in repo.templates() if e["executable"]["template"] and e["family"] == "numeric_threshold")


def _exact_only(repo):
    return next(e for e in repo.templates() if not e["executable"]["template"] and e["family"] == "record_count")


class _Scope:
    def __init__(self, cols):
        self.columns = cols


def _ctx(repo, e, *, drop_table=None, drop_column=None):
    ex = e["executable"]
    cols = {t: frozenset(c) for t, c in ex["columns"].items()}
    if drop_table:
        cols.pop(drop_table)
    if drop_column:
        t, c = drop_column
        cols[t] = cols[t] - {c}
    return _Scope(cols)


def test_with_no_matching_template_the_decision_is_a_recorded_miss(repo):
    e = _numeric(repo)
    miss = ExecutableReuse(repo).match("a question nobody verified", scope=_ctx(repo, e), meta={}, docs=CatalogDocs.from_metadata())
    assert miss.level == "" and "no verified template matches" in miss.reasons[0]


# ====================================================================================================================== end to end (original database, scripted model)
@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    return L.load_original(server, "original_credit")


def new(db, *, dsn=None, config=None, repo=None, **kw):
    s = Script()
    k = KnowledgeService(repo or KnowledgeRepository.load(), config or KnowledgeConfig())
    return Consultation(engine_for(dsn or db.reader_dsn, s), s, knowledge=k, **kw), s


def ask(c, s, question):
    s.push("decide", decision("lookup", lookup=question))
    return c.send(question)


@need_pg
def test_l1_exact_reuse_needs_no_sql_call_a_new_approval_and_returns_the_same_rows(db, repo):
    e = _exact_only(repo)
    q = e["executable"]["orig_request"]
    c, s = new(db)
    r1 = ask(c, s, q)
    assert r1.knowledge["reuse"]["level"] == "L1" and r1.run_id and not s.calls("sql")
    assert "independently verified" in r1.text
    c.approve(r1.run_id)
    first = c.delivered[r1.run_id]
    assert "no longer waiting" in c.approve(r1.run_id).text                                # an approval is spent once
    r2 = ask(c, s, q)                                                                    # the same question again
    assert r2.run_id != r1.run_id and r2.run_id in c.pending                              # nothing from the first run is reused: not its approval, not its rows
    assert r2.run_id not in c.delivered
    c.approve(r2.run_id)
    second = c.delivered[r2.run_id]
    assert first["rows"] == second["rows"] and second["provenance"]["run_id"] != first["provenance"]["run_id"] if "run_id" in second["provenance"] else first["rows"] == second["rows"]
    assert [x for x in c.events if x["kind"] == "reuse_hit"]


@need_pg
def test_l2_parameterised_reuse_binds_only_the_typed_value(db, repo):
    e = _numeric(repo)
    ex, tpl = e["executable"], e["executable"]["template"]
    p = tpl["params"][0]
    new_value = "1" if p["kind"] == "int" else "1.5"
    q = tpl["orig_request"].replace(p["orig_token"], new_value)
    c, s = new(db)
    r = ask(c, s, q)
    assert r.knowledge["reuse"]["level"] == "L2" and not s.calls("sql") and r.run_id
    assert new_value in c.pending[r.run_id]["sql"] and p["orig_token"] not in c.pending[r.run_id]["sql"].replace(new_value, "")


@need_pg
def test_a_near_miss_is_not_reused_and_the_model_writes_the_sql(db, repo):
    e = _exact_only(repo)
    q = e["executable"]["orig_request"].replace("available for portfolio analysis", "stored")
    c, s = new(db)
    s.push("sql", sql_answer("SELECT COUNT(*) AS n FROM core.consumers"))
    r = ask(c, s, q)
    assert r.knowledge["reuse"]["level"] == "" and s.calls("sql") and "no verified template matches" in " ".join(r.knowledge["reuse"]["reasons"])


@need_pg
def test_an_out_of_domain_value_is_a_miss(db, repo):
    e = _numeric(repo)
    tpl = e["executable"]["template"]
    p = tpl["params"][0]
    if p["domain"].get("min") != 0:
        pytest.skip("this slot allows negatives")
    q = tpl["orig_request"].replace(p["orig_token"], "-7")
    c, s = new(db)
    s.push("sql", sql_answer("SELECT COUNT(*) AS n FROM core.consumers"))
    r = ask(c, s, q)
    assert r.knowledge["reuse"]["level"] == "" and s.calls("sql")


@need_pg
def test_the_two_switches_are_independent(db, repo):
    e = _exact_only(repo)
    q = e["executable"]["orig_request"]
    c, s = new(db, config=KnowledgeConfig(references=True, executable=False))
    s.push("sql", sql_answer("SELECT COUNT(*) AS n FROM core.consumers"))
    r = ask(c, s, q)
    assert r.knowledge["reuse"] == {"enabled": False} and s.calls("sql")                  # references on, reuse off: the model writes the statement
    c2, s2 = new(db, config=KnowledgeConfig(references=False, executable=True))
    r2 = ask(c2, s2, q)
    assert r2.knowledge["reuse"]["level"] == "L1" and not s2.calls("sql") and "references" in r2.knowledge and r2.knowledge["references"]["enabled"] is False
    assert not any("REFERENCE recipe" in x["content"] or "REFERENCE playbook" in x["content"] or "REFERENCE computation" in x["content"] for _, ms in s2.seen for x in ms)


@need_pg
def test_a_principal_without_the_table_never_gets_the_template(db, server, repo):
    e = _exact_only(repo)
    q = e["executable"]["orig_request"]
    dsn = role_dsn(server, db, "no_core", [f"{t}" for t in ("credit.lenders",)])
    c, s = new(db, dsn=dsn, principal="no_core")
    s.push("sql", sql_answer("SELECT COUNT(*) AS n FROM credit.lenders"))
    r = ask(c, s, q)
    assert r.knowledge["reuse"]["level"] == ""
    assert any("not available to you" in x or "no verified template" in x for x in r.knowledge["reuse"]["reasons"])


@need_pg
def test_a_changed_schema_or_documentation_version_blocks_reuse(db, repo):
    e = _exact_only(repo)
    q = e["executable"]["orig_request"]
    for key in ("schema_digests", "docs_digests"):
        bad = copy.deepcopy(repo.templates())
        for t in bad:
            if t["id"] == e["id"]:
                t["executable"][key] = {k: "0" * 20 for k in t["executable"][key]}
        svc = KnowledgeService(repo)
        svc.reuse.templates = bad
        c, s = new(db)
        c.knowledge = svc
        s.push("sql", sql_answer("SELECT COUNT(*) AS n FROM core.consumers"))
        r = ask(c, s, q)
        assert r.knowledge["reuse"]["level"] == "" and any("changed since the template was verified" in x for x in r.knowledge["reuse"]["reasons"])


@need_pg
def test_reuse_is_matched_on_the_analysts_own_words_not_on_the_models_rewording(db, repo):
    e = _exact_only(repo)
    q = e["executable"]["orig_request"]
    c, s = new(db)
    s.push("decide", decision("lookup", lookup="Count the rows of the consumers table"))                   # the model rewords the analyst's question
    r = c.send(q)
    assert r.knowledge["reuse"]["level"] == "L1" and not s.calls("sql")                                   # the analyst's wording is the verified wording
    c2, s2 = new(db)
    s2.push("decide", decision("lookup", lookup=q))                                                        # the model rewords a paraphrase INTO the verified wording
    s2.push("sql", sql_answer("SELECT COUNT(*) AS n FROM core.consumers"))
    r2 = c2.send("how big is the consumers table?")
    assert r2.knowledge["reuse"]["level"] == "" and s2.calls("sql")                                       # a restatement is the model's interpretation: no reuse
