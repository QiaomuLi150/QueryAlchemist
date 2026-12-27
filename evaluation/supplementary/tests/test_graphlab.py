import pytest

from evaluation.supplementary import configs as C
from evaluation.supplementary import graphlab as G
from evaluation.supplementary import retrieval as R
from evaluation.supplementary.doubles import SQL_GOOD, SQL_UNDECLARED, Script
from evaluation.supplementary.replay import Replayer

from .conftest import need_pg

pytestmark = need_pg
Q = "I want to model delinquency risk on credit accounts using payment history and collection cases"


@pytest.fixture
def rp(db):
    from nl2sql.qa.engine import Engine
    return Replayer(Engine(db.reader_dsn, Script(), "R1", registry={"R1": lambda *a, **k: None}))


def _svc(catalogue, g):
    tables, samples, cons = catalogue
    return R.RetrievalService(tables, rcfg=C.R0, gcfg=C.GRAPH[g], samples=samples, constraints=cons)


def test_g0_adds_nothing_through_the_graph(catalogue):
    pack = _svc(catalogue, "G0").retrieve(Q)
    assert set(pack.roles.values()) <= {"anchor", "pinned"}


def test_g2_is_the_published_retrieval_and_g1_lies_between(catalogue):
    from nl2sql.retrieval.context import ContextService
    tables, samples, cons = catalogue
    pub = ContextService(tables, samples=samples, constraints=cons).retrieve(Q)
    g2 = _svc(catalogue, "G2").retrieve(Q)
    assert (g2.tables, g2.roles, g2.tokens) == (pub.tables, pub.roles, pub.tokens)
    g0, g1 = _svc(catalogue, "G0").retrieve(Q), _svc(catalogue, "G1").retrieve(Q)
    assert set(g0.tables) <= set(g1.tables) <= set(g2.tables)
    assert not any(r == "bridge" for r in g1.roles.values())


def test_g0_g1_g2_never_widen_expansion_budgets_beyond_the_declared_switch(catalogue):
    from nl2sql.consultation.progressive import RetrievalBudget
    assert _svc(catalogue, "G0").retrieval_budget().max_expansions == 0 and _svc(catalogue, "G1").retrieval_budget().max_expansions == 0
    assert _svc(catalogue, "G2").retrieval_budget().max_expansions == RetrievalBudget().max_expansions


def test_discovery_pairs_every_case_against_g0(catalogue):
    tables, samples, cons = catalogue
    cases = [R.RetrievalCase.of("a", Q, {"credit.credit_tradelines", "collections.delinquency_events", "payments.payment_transactions"},
                                joins=[("collections.delinquency_events", ("tradeline_id",), "credit.credit_tradelines", ("tradeline_id",))])]
    out = G.discovery(tables, samples, cons, cases, configs=("G0", "G2"))
    assert set(out["summary"]) == {"G0", "G2"} and out["paired"]["G2"]["n"] == 1 and out["paired"]["G2"]["required_tables_lost"] >= 0
    assert out["rows"]["G2"][0]["relationships"] == 1


def test_a_hidden_table_never_appears_in_a_pack_or_its_paths(catalogue):
    tables, samples, cons = catalogue
    hide = {"credit.credit_tradelines"}
    cases = [R.RetrievalCase.of("a", Q, {"credit.credit_tradelines", "collections.delinquency_events"})]
    out = G.scope_probe(tables, samples, cons, cases, hide)
    assert out["cases"] == 1 and out["leaks"] == 0


def test_relationship_validation_is_a_filter_on_findings_and_detects_what_schema_checks_cannot(rp):
    ctr = G.structural_controls(rp.graph, rp.meta, 8) + [G.Control("u", SQL_UNDECLARED, "undeclared_join", "defect"), G.Control("ok", SQL_GOOD, "legit", "none")]
    m = G.validation_matrix(rp, ctr)["by_kind"]
    assert m["undeclared_join"]["V1"]["flagged_defect"] == 0 and m["undeclared_join"]["V4"]["flagged_defect"] == 1       # schema-only does not see an undeclared join
    assert m["fanout"]["V4"]["flagged_advisory"] == m["fanout"]["n"] and m["fanout"]["V1"]["flagged_advisory"] == 0       # nor a fully declared fan-out
    assert m["legit"]["V4"]["flagged_defect"] == 0                                                                           # and the legitimate statement is not refused


def test_mutations_produce_the_defect_they_name(rp):
    from nl2sql.consultation import sqlcheck as SC
    sql = "SELECT t.tradeline_id, d.days_past_due FROM credit.credit_tradelines t JOIN collections.delinquency_events d ON d.tradeline_id = t.tradeline_id"
    assert SC.defects(SC.check(sql, rp.meta, rp.graph, rp.as_of, None)) == []
    u = G.mutate_undeclared(sql, rp.graph, rp.meta)
    c = G.mutate_cartesian(sql)
    assert u and "undeclared_join" in [f.code for f in SC.check(u, rp.meta, rp.graph, rp.as_of, None)]
    assert c and "cartesian_join" in [f.code for f in SC.check(c, rp.meta, rp.graph, rp.as_of, None)]


def test_parallel_foreign_keys_are_flagged_and_a_mismatching_specification_is_a_defect(rp):
    ctr = [c for c in G.structural_controls(rp.graph, rp.meta, 40) if c.kind.startswith("parallel")]
    assert ctr, "the original database has table pairs linked by several declared keys"
    m = G.validation_matrix(rp, ctr)["by_kind"]
    assert m["parallel_fk"]["V4"]["flagged_advisory"] == m["parallel_fk"]["n"] and m["parallel_fk_mismatch"]["V4"]["flagged_defect"] == m["parallel_fk_mismatch"]["n"]


def test_graph_scale_replicates_structure_without_connecting_copies(catalogue):
    tables = catalogue[0]
    rows = G.graph_scale(tables, copies=(1, 3), queries=5)
    assert rows[1]["tables"] == 3 * rows[0]["tables"] and rows[1]["edges"] == 3 * rows[0]["edges"]
    from nl2sql.retrieval.relgraph import RelationalGraph
    g = RelationalGraph(G.scaled_catalogue(tables, 2))
    assert len(g.components()) >= 2 * len(RelationalGraph(tables).components())
