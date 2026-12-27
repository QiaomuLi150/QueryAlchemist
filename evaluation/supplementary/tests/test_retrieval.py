import json

import numpy as np
import pytest

from evaluation.supplementary import configs as C
from evaluation.supplementary import retrieval as R

from .conftest import need_pg

QUESTIONS = ["I want to model delinquency risk on credit accounts using payment history",
             "Which employers do applicants with verified income work for?",
             "Compare utilisation snapshots with collection cases per account"]


# ------------------------------------------------------------------------------------------------ metrics and mechanics (no database)
def test_ranking_metrics_on_a_known_ranking():
    r = R.ranking_metrics(["a", "x", "b", "y", "c"], frozenset({"a", "b", "c"}), ks=(1, 3, 5))
    assert r["mrr"] == 1.0 and r["recall@1"] == pytest.approx(1 / 3) and r["recall@3"] == pytest.approx(2 / 3) and r["recall@5"] == 1.0
    assert r["complete@3"] == 0.0 and r["complete@5"] == 1.0 and r["complete_at"] == 5
    assert r["ndcg@5"] == pytest.approx((1 + 1 / np.log2(4) + 1 / np.log2(6)) / (1 + 1 / np.log2(3) + 1 / np.log2(4)))


def test_a_required_table_missing_from_the_ranking_counts_as_never_found():
    r = R.ranking_metrics(["a", "b"], frozenset({"a", "z"}), ks=(5,))
    assert r["recall@5"] == 0.5 and r["complete@5"] == 0.0 and r["complete_at"] is None and r["recall@5"] == 0.5


def test_the_synthetic_embedder_is_deterministic_normalised_and_labelled_a_test_double():
    e = R.SyntheticEmbedder(64)
    a, b = e.encode(["credit accounts"]), R.SyntheticEmbedder(64).encode(["credit accounts"])
    assert np.allclose(a, b) and abs(np.linalg.norm(a[0]) - 1) < 1e-5 and e.evidence_grade == "test_double"


def test_the_cache_pays_for_each_text_once_and_persists(tmp_path):
    inner = R.SyntheticEmbedder(32)
    c = R.CachedEmbedder(inner, tmp_path / "c.npz")
    c.encode(["a", "b", "a"], "document"); c.encode(["a"], "document")
    assert c.misses == 2 and c.hits == 2 and inner.texts == 2
    c.flush()
    again = R.CachedEmbedder(R.SyntheticEmbedder(32), tmp_path / "c.npz")
    again.encode(["a", "b"], "document")
    assert again.misses == 0


def test_a_live_embedder_refuses_without_authorisation_and_never_touches_the_network():
    e = R.OpenAIEmbedder(url="http://127.0.0.1:1/v1")
    with pytest.raises(PermissionError, match="authoris"):
        e.encode(["x"])
    assert e.requests == 0


def test_a_live_embedder_enforces_its_request_cap_without_retrying():
    class Resp:
        def __init__(self, n):
            self.data = [type("D", (), {"index": i, "embedding": [1.0, 0.0]})() for i in range(n)]
            self.usage = type("U", (), {"prompt_tokens": n})()

    class Client:
        calls = 0
        class embeddings:                                         # noqa: N801
            @staticmethod
            def create(model, input):
                Client.calls += 1
                return Resp(len(input))
    e = R.OpenAIEmbedder(authorized_by="test", max_requests=2, batch=2)
    e._client = Client
    e.encode(["a", "b", "c", "d"])                                 # two batches: the whole cap
    with pytest.raises(R.BudgetExhausted):
        e.encode(["e"])
    assert Client.calls == 2 and e.prompt_tokens == 4


def test_selection_rule_prefers_coverage_within_the_token_limit_then_fewer_tokens():
    res = [{"params": {"anchor_rel": .3}, "summary": {"pipeline_complete": .60, "tokens_mean": 2000}},
           {"params": {"anchor_rel": .5}, "summary": {"pipeline_complete": .70, "tokens_mean": 2500}},      # best coverage but over 1.10 x 2000
           {"params": {"anchor_rel": .7}, "summary": {"pipeline_complete": .65, "tokens_mean": 2100}},
           {"params": {"anchor_rel": .85}, "summary": {"pipeline_complete": .65, "tokens_mean": 2050}}]
    s = R.select_parameters(res, baseline_tokens=2000)
    assert s["chosen"]["anchor_rel"] == .85 and s["within_token_limit"] == 3


def test_frozen_parameters_detect_tampering(tmp_path):
    p = tmp_path / "f.json"
    sel = {"R2": {"chosen": {"anchor_rel": .5, "dense_score": "z", "pool_lexical": 20, "pool_dense": 20}}}
    R.freeze_parameters(p, {"R2": C.R2}, sel, {"name": "x"}, {})
    assert R.load_frozen(p)["R2"].anchor_rel == .5
    d = json.loads(p.read_text())
    d["selection"]["R2"]["chosen"]["anchor_rel"] = .9
    p.write_text(json.dumps(d))
    with pytest.raises(ValueError, match="digest"):
        R.load_frozen(p)


def test_a_dense_ranker_without_an_embedder_is_refused(catalogue):
    pytest.importorskip("psycopg")
    tables, samples, cons = catalogue
    with pytest.raises(ValueError, match="embedder"):
        R.RetrievalService(tables, rcfg=C.R2, samples=samples, constraints=cons)


# ------------------------------------------------------------------------------------------------ against the runtime pipeline (database)
pytestmark_pg = need_pg


@need_pg
@pytest.mark.parametrize("q", QUESTIONS)
def test_r0_with_graph_services_reproduces_the_published_context_exactly(catalogue, q):
    """The evaluator's R0+G is the shipped pipeline: same tables, same roles, same text, same tokens."""
    from nl2sql.retrieval.context import ContextService
    tables, samples, cons = catalogue
    pub = ContextService(tables, samples=samples, constraints=cons).retrieve(q)
    ev = R.RetrievalService(tables, rcfg=C.PUBLISHED_RETRIEVAL, samples=samples, constraints=cons).retrieve(q)
    assert (pub.tables, pub.roles, pub.text, pub.tokens, pub.sufficient) == (ev.tables, ev.roles, ev.text, ev.tokens, ev.sufficient)


@need_pg
def test_r1_is_the_runtimes_bm25f_ranker(catalogue):
    from nl2sql.retrieval.context import ContextPolicy, ContextService
    tables, samples, cons = catalogue
    q = QUESTIONS[0]
    pub = ContextService(tables, samples=samples, constraints=cons, policy=ContextPolicy(ranker="bm25f")).retrieve(q)
    ev = R.RetrievalService(tables, rcfg=C.with_graph(C.R1), samples=samples, constraints=cons).retrieve(q)
    assert pub.tables == ev.tables


@need_pg
def test_hybrid_fusion_is_reciprocal_rank_over_the_stated_pools(catalogue):
    tables, samples, cons = catalogue
    from dataclasses import replace
    rc = replace(C.R3, pool_lexical=2, pool_dense=2)               # pools of two: only the two best of each list are fused
    svc = R.RetrievalService(tables, rcfg=rc, embedder=R.SyntheticEmbedder(64), samples=samples, constraints=cons)
    ix = svc.index
    bm = {t: 0.0 for t in ix.ids}
    bm[ix.ids[3]], bm[ix.ids[5]] = 5.0, 2.0
    cos = np.zeros(len(ix.ids)); cos[5], cos[7] = 0.9, 0.8
    f = ix._fuse(bm, cos)
    k = rc.rrf_k
    assert f[ix.ids[5]] == pytest.approx(1 / (k + 2) + 1 / (k + 1)) and f[ix.ids[3]] == pytest.approx(1 / (k + 1)) and f[ix.ids[7]] == pytest.approx(1 / (k + 2))


@need_pg
def test_the_full_ranking_lists_every_table_once_best_first(catalogue):
    tables, samples, cons = catalogue
    for rc in (C.R2, C.R3):
        svc = R.RetrievalService(tables, rcfg=rc, embedder=R.SyntheticEmbedder(64), samples=samples, constraints=cons)
        ix = svc.index.bound(QUESTIONS[0])
        from nl2sql.m20.context import content_terms
        ranking = ix.full_ranking(content_terms(QUESTIONS[0]), QUESTIONS[0])
        assert sorted(ranking) == sorted(svc.index.ids) and len(set(ranking)) == len(ranking)


@need_pg
def test_graph_assistance_is_a_separate_switch_from_the_ranker(catalogue):
    tables, samples, cons = catalogue
    off = R.RetrievalService(tables, rcfg=C.R0, samples=samples, constraints=cons).retrieve(QUESTIONS[0])
    on = R.RetrievalService(tables, rcfg=C.PUBLISHED_RETRIEVAL, samples=samples, constraints=cons).retrieve(QUESTIONS[0])
    assert {r for r in off.roles.values()} <= {"anchor", "pinned"} and set(off.tables) <= set(on.tables)
    from evaluation.supplementary.retrieval import RankedIndex  # noqa: F401


@need_pg
def test_the_dense_document_uses_the_fields_bm25_indexes(catalogue):
    tables, samples, cons = catalogue
    svc = R.RetrievalService(tables, rcfg=C.R2, embedder=R.SyntheticEmbedder(64), samples=samples, constraints=cons)
    t = svc.tables[0]
    doc = R.table_document(t, svc.samples)
    assert t["table_id"].split(".")[1].replace("_", " ") in doc and (t.get("introduction") or "") in doc and t["columns"][0]["name"].replace("_", " ") in doc


@need_pg
def test_evaluate_reports_both_layers_and_the_explicit_implicit_split(catalogue):
    tables, samples, cons = catalogue
    svc = R.RetrievalService(tables, rcfg=C.PUBLISHED_RETRIEVAL, samples=samples, constraints=cons)
    cases = [R.RetrievalCase.of("a", "credit tradelines with delinquency events", {"credit.credit_tradelines", "collections.delinquency_events"}),
             R.RetrievalCase.of("b", "money owed that is overdue by customers", {"collections.delinquency_events"})]
    res = R.evaluate(svc, cases)
    o = res["summary"]["overall"]
    assert o["n"] == 2 and {"mrr", "recall@5", "pipeline_complete", "tokens_mean", "insufficiency_precision"} <= set(o) and res["summary"]["explicit"]["n"] + res["summary"]["implicit"]["n"] == 2


def test_resource_meter_records_time_and_memory():
    with R.ResourceMeter() as m:
        _ = [0] * 100000
    assert m.result["wall_s"] >= 0 and m.result["peak_python_alloc_mib"] >= 0 and isinstance(m.result["gpu_before"], list)


def test_the_retrieval_dev_command_persists_the_embedding_cache_even_when_the_cap_stops_it(db, tmp_path, monkeypatch):
    """Found live: paid-for embeddings were lost because the command never flushed the cache."""
    from evaluation.supplementary import __main__ as M
    cache = tmp_path / "c.npz"

    class Stop(R.SyntheticEmbedder):
        def _encode(self, texts, kind):
            if self.requests > 0:
                raise R.BudgetExhausted("cap")
            return super()._encode(texts, kind)
    monkeypatch.setattr(M, "_embedder", lambda a: R.CachedEmbedder(Stop(32), cache))
    with pytest.raises(R.BudgetExhausted):
        M.main(["retrieval-dev", "--embedder", "synthetic", "--n-a", "5", "--out", str(tmp_path / "o.json")])
    assert cache.exists() and len(R.CachedEmbedder(R.SyntheticEmbedder(32), cache).store) > 0
