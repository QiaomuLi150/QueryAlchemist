"""M21 context arms: RRF fusion, embedding budget refusal, cache hits, no network. A fake embedder replaces the endpoint everywhere."""
import json
import socket

import numpy as np
import pytest

from nl2sql.diag import arms as A
from nl2sql.m20 import context as C
from nl2sql.m21 import context_arms as M
from tests.test_m20_context import TABLES


class Fake:
    """Deterministic bag-of-words embedder over a small vocabulary; counts calls."""
    def __init__(self):
        self.calls, self.texts = 0, 0
        self.vocab = {}

    def __call__(self, texts):
        self.calls += 1
        self.texts += len(texts)
        out = []
        for t in texts:
            v = np.zeros(64)
            for w in M.norm(t).lower().replace(":", " ").replace(",", " ").replace("_", " ").split():
                v[hash(w) % 64] += 1.0
            out.append(v.tolist())
        return out


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)


def cache(tmp_path, **kw):
    fe = Fake()
    return M.EmbeddingCache(tmp_path / "c", fe, **kw), fe


def test_rrf_fusion_formula_and_ties():
    r = M.rrf_fuse([["a", "b", "c"], ["c", "b", "d"]], k=60)
    d = dict(r)
    assert d["b"] == pytest.approx(1 / 62 + 1 / 62)
    assert d["a"] == pytest.approx(1 / 61) and d["d"] == pytest.approx(1 / 63)
    assert [x for x, _ in r] == ["c", "b", "a", "d"]                         # c: ranks 3 and 1 beats b: ranks 2 and 2 (convexity)
    assert d["c"] == pytest.approx(1 / 63 + 1 / 61)
    assert [x for x, _ in M.rrf_fuse([["x"], ["y"]])] == ["x", "y"]          # equal scores: name order


def test_hybrid_rank_matches_schema_index_rank(tmp_path):
    c, _ = cache(tmp_path)
    q = "total order value per customer region"
    cfg = C.ContextConfig()
    ix = C.SchemaIndex(TABLES, {})
    dense = M.dense_scores(q, TABLES, c)
    assert [t for t, _ in M.hybrid_rank(q, TABLES, {}, c, cfg, ix)] == [t for t, _ in ix.rank(C.content_terms(q), dense, cfg)]


def test_cache_hit_costs_nothing_and_persists(tmp_path):
    c, fe = cache(tmp_path)
    c.vectors(["hello  world", "second text"])
    assert (c.usage["embedding_requests"], c.usage["embedding_texts"], fe.calls) == (1, 2, 1)
    c.vectors(["hello world"])                                              # whitespace-normalised key: hit
    assert (c.usage["embedding_requests"], fe.calls) == (1, 1)
    c2 = M.EmbeddingCache(tmp_path / "c", Fake())                           # reload from disk: usage and vectors persist
    assert c2.usage == c.usage and c2.missing(["hello world", "second text"]) == []
    v = c2.vectors(["hello world"])["hello world"]
    assert float(v @ v) == pytest.approx(1.0)


def test_seed_cache_is_free(tmp_path):
    seed, _ = cache(tmp_path / "s")
    seed.vectors(["seeded text"])
    c = M.EmbeddingCache(tmp_path / "main", Fake(), seeds=[tmp_path / "s" / "c"])
    c.vectors(["seeded text"])
    assert c.usage["embedding_requests"] == 0


def test_budget_refusal_before_sending(tmp_path):
    c, fe = cache(tmp_path, max_requests=1, max_texts=100, batch=2)
    c.vectors(["a", "b"])
    with pytest.raises(M.EmbeddingBudgetExceeded):
        c.vectors(["c"])                                                    # would be request 2
    assert fe.calls == 1
    c2, fe2 = cache(tmp_path / "t", max_requests=10, max_texts=3, batch=2)
    with pytest.raises(M.EmbeddingBudgetExceeded):
        c2.vectors(["a", "b", "c", "d"])                                    # 4 texts > 3
    assert fe2.calls == 0 and c2.usage["embedding_texts"] == 0


def test_cumulative_budget_survives_restart(tmp_path):
    c, _ = cache(tmp_path, max_requests=1, max_texts=10)
    c.vectors(["a"])
    c2 = M.EmbeddingCache(tmp_path / "c", Fake(), max_requests=1, max_texts=10)
    with pytest.raises(M.EmbeddingBudgetExceeded):
        c2.vectors(["zzz"])


def test_frozen_cache_never_embeds(tmp_path):
    c, fe = cache(tmp_path)
    c.vectors(["known"])
    f = M.EmbeddingCache(tmp_path / "c", fe, frozen=True)
    f.vectors(["known"])
    with pytest.raises(M.EmbeddingBudgetExceeded):
        f.vectors(["unknown"])
    assert fe.calls == 1


def test_b2h_arm_flat_topk_no_network(tmp_path):
    c, fe = cache(tmp_path)
    arm = M.make_b2h(k=3, cache_fn=lambda: c)
    seen = {}

    def chat(msgs, schema=None):
        seen["prompt"] = msgs[-1]["content"]
        return json.dumps({"sql": "SELECT 1 FROM shop.customers"})

    def run(sql):
        return ["x"], [[1]]
    res = arm("how many orders per customer region", TABLES, {}, chat, run)
    assert res.arm == "B2H" and res.status == "answer"
    sel = res.interpretation["context_tables"]
    assert len(sel) == 3 and all(f"TABLE {t} " in seen["prompt"] for t in sel)
    assert any(i.startswith("retrieved: ") for i in res.issues)
    n = c.usage["embedding_requests"]
    arm("how many orders per customer region", TABLES, {}, chat, run)         # second call: everything cached
    assert c.usage["embedding_requests"] == n and res.interpretation["embedding_requests_new"] >= 1


def test_registry_has_new_arms_and_keeps_old():
    assert {"B2H", "B4K1", "B4K2", "B4K4", "B4", "D0", "D1", "M20"} <= set(M.ARMS)
    assert M.Result is A.Result


def test_b4k_budget_changes_context_and_k4_equals_b4():
    big = [dict(t, columns=t["columns"] + [{"name": f"extra_{i}", "data_type": "text"} for i in range(30)]) for t in TABLES * 1]
    q = "orders with customers and their shipments"
    outs = {}
    for name, b in (("B4K1", 1000), ("B4K2", 2000), ("B4K4", 4000)):
        ctx = {}

        def chat(msgs, schema=None, _c=ctx):
            _c["text"] = msgs[-1]["content"]
            return json.dumps({"sql": "SELECT 1 FROM shop.orders"})
        r = M.ARMS[name](q, big, {}, chat, lambda s: (["x"], [[1]]))
        outs[name] = (ctx["text"], r.interpretation["budget"], r.interpretation["context_tokens"])
    ref = C.adaptive_context(q, big, {}, None, 4000, C.ContextConfig(max_expansions=0, discover_values=False))
    assert outs["B4K4"][2] == ref.tokens and ref.text in outs["B4K4"][0]
    assert outs["B4K1"][1] == 1000 and outs["B4K1"][2] <= outs["B4K4"][2]
