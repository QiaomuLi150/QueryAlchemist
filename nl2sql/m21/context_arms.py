"""M21 P1 context arms (evaluation only; selected explicitly with --arms-module nl2sql.m21.context_arms).

B2H   hybrid retrieval: BM25 (nl2sql.m20.context.SchemaIndex) + dense table-document similarity fused by reciprocal rank fusion (RRF),
      flat top-k tables rendered exactly as D0/D1 render them (render_schema + stored VALUES), then the unchanged D0 generation (_gen_sql).
      No graph expansion, no full-schema fallback: the pure hybrid baseline.
B4K1/B4K2/B4K4   the M20 adaptive context (arm B4: no expansion, no value discovery, join evidence on) with a context budget of 1000/2000/4000 tokens.
      B4K4 is, by construction, the stored B4 arm (budget 4000); it is kept so the sweep has a labelled upper point.

Dense scores come from an embedding endpoint (Qwen3-VL-Embedding-2B in the evaluation). Every query/table-document vector is cached on disk, keyed by the
whitespace-normalised text, and `EmbeddingCache` refuses (raises EmbeddingBudgetExceeded BEFORE sending) any request that would push the persisted, cumulative
request/text counters past the configured ceilings. A frozen cache (NL2SQL_M21_EMB_FROZEN=1, used for live runs) never calls the endpoint.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Callable, Sequence

import numpy as np

from ..diag import arms as A
from ..m20 import context as C
from ..m20.registry import ARMS as _M20_ARMS

EMB_URL = os.environ.get("NL2SQL_M21_EMB_URL", "http://localhost:8001/v1/embeddings")
EMB_MODEL = os.environ.get("NL2SQL_M21_EMB_MODEL", "Qwen/Qwen3-VL-Embedding-2B")
_EVAL = Path(__file__).resolve().parents[2] / "eval"
DEFAULT_CACHE = os.environ.get("NL2SQL_M21_EMB_CACHE", str(_EVAL / "out" / "context" / "emb_cache"))
DEFAULT_SEEDS = [s for s in os.environ.get("NL2SQL_M21_EMB_SEEDS", str(_EVAL / "trackB" / "emb_cache")).split(os.pathsep) if s]
MAX_REQUESTS = int(os.environ.get("NL2SQL_M21_EMB_MAX_REQUESTS", "60"))
MAX_TEXTS = int(os.environ.get("NL2SQL_M21_EMB_MAX_TEXTS", "1500"))
BATCH = 64


class EmbeddingBudgetExceeded(RuntimeError):
    pass


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def table_doc(t: dict) -> str:
    """Same document text as the M20 study (so the M20 cache of table documents is reused)."""
    cols = ", ".join(c["name"] for c in t["columns"])
    return f"{t['table_id']}: {t.get('introduction') or ''} Columns: {cols}".strip()


def http_embedder(url: str = EMB_URL, model: str = EMB_MODEL, timeout: float = 300) -> Callable[[list[str]], list[list[float]]]:
    import urllib.request

    def embed(texts: list[str]) -> list[list[float]]:
        req = urllib.request.Request(url, data=json.dumps({"model": model, "input": texts}).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:                       # noqa: S310 (local endpoint)
            d = json.loads(r.read())["data"]
        return [x["embedding"] for x in sorted(d, key=lambda x: x["index"])]
    return embed


class EmbeddingCache:
    """Disk cache of L2-normalised embeddings keyed by normalised text, with hard request/text ceilings on the persisted cumulative usage.

    Files: <prefix>.json {"index": {text: row}, "usage": {...}, "log": [...]} and <prefix>.npy (float32 matrix). `seeds` are read-only caches (their
    entries are served without cost and without counting toward this stage's usage)."""

    def __init__(self, prefix: str | os.PathLike | None, embed_fn: Callable | None = None, max_requests: int = MAX_REQUESTS, max_texts: int = MAX_TEXTS,
                 seeds: Sequence[str | os.PathLike] = (), batch: int = BATCH, frozen: bool = False):
        self.prefix = Path(prefix) if prefix else None
        self.embed_fn, self.max_requests, self.max_texts, self.batch, self.frozen = embed_fn, max_requests, max_texts, batch, frozen
        self.idx: dict[str, int] = {}
        self.mat = np.zeros((0, 0), dtype=np.float32)
        self.usage = {"embedding_requests": 0, "embedding_texts": 0}
        self.log: list[dict] = []
        self.seed_vecs: dict[str, np.ndarray] = {}
        if self.prefix and self.prefix.with_suffix(".json").exists():
            meta = json.loads(self.prefix.with_suffix(".json").read_text())
            self.idx, self.usage, self.log = meta["index"], meta["usage"], meta.get("log", [])
            self.mat = np.load(self.prefix.with_suffix(".npy"))
        for s in seeds:
            sj, sn = Path(str(s) + ".json"), Path(str(s) + ".npy")
            if sj.exists() and sn.exists():
                m = np.load(sn)
                self.seed_vecs.update({t: m[i] for t, i in json.loads(sj.read_text())["index"].items()})
        self.hits = 0

    def _lookup(self, t: str):
        if t in self.idx:
            return self.mat[self.idx[t]]
        return self.seed_vecs.get(t)

    def missing(self, texts: Sequence[str]) -> list[str]:
        return [t for t in dict.fromkeys(norm(x) for x in texts) if self._lookup(t) is None]

    def vectors(self, texts: Sequence[str]) -> dict[str, np.ndarray]:
        keys = [norm(x) for x in texts]
        new = self.missing(keys)
        self.hits += len(set(keys)) - len(new)
        if new:
            self._embed(new)
        return {k: self._lookup(k) for k in keys}

    def _embed(self, new: list[str]) -> None:
        nreq = -(-len(new) // self.batch)
        if self.frozen:
            raise EmbeddingBudgetExceeded(f"frozen cache: {len(new)} texts would need embedding")
        if self.embed_fn is None:
            raise EmbeddingBudgetExceeded("no embedder configured")
        if self.usage["embedding_requests"] + nreq > self.max_requests or self.usage["embedding_texts"] + len(new) > self.max_texts:
            raise EmbeddingBudgetExceeded(f"embedding ceiling: used {self.usage}, need +{nreq} requests/+{len(new)} texts, "
                                          f"ceilings {self.max_requests}/{self.max_texts}")
        rows = []
        for i in range(0, len(new), self.batch):
            chunk = new[i:i + self.batch]
            t0 = time.perf_counter()
            vs = np.asarray(self.embed_fn(chunk), dtype=np.float32)
            self.usage["embedding_requests"] += 1
            self.usage["embedding_texts"] += len(chunk)
            self.log.append({"texts": len(chunk), "seconds": round(time.perf_counter() - t0, 4)})
            rows.append(vs / np.linalg.norm(vs, axis=1, keepdims=True))
        a = np.vstack(rows)
        base = len(self.idx)
        self.mat = a if self.mat.size == 0 else np.vstack([self.mat, a])
        for j, t in enumerate(new):
            self.idx[t] = base + j
        self.save()

    def save(self) -> None:
        if not self.prefix:
            return
        self.prefix.parent.mkdir(parents=True, exist_ok=True)
        np.save(self.prefix.with_suffix(".npy"), self.mat)
        self.prefix.with_suffix(".json").write_text(json.dumps({"index": self.idx, "usage": self.usage, "log": self.log}))


_CACHE: EmbeddingCache | None = None


def default_cache() -> EmbeddingCache:
    global _CACHE
    if _CACHE is None:
        frozen = os.environ.get("NL2SQL_M21_EMB_FROZEN", "0") == "1"
        _CACHE = EmbeddingCache(DEFAULT_CACHE, http_embedder(), MAX_REQUESTS, MAX_TEXTS, DEFAULT_SEEDS, frozen=frozen)
    return _CACHE


# ------------------------------------------------------------------ hybrid retrieval
def rrf_fuse(rankings: Sequence[Sequence[str]], k: int = 60) -> list[tuple[str, float]]:
    """Reciprocal rank fusion: score(d) = sum over rankings of 1/(k + rank(d)), rank starting at 1; ties broken by name."""
    f: dict[str, float] = {}
    for r in rankings:
        for pos, d in enumerate(r):
            f[d] = f.get(d, 0.0) + 1.0 / (k + pos + 1)
    return sorted(f.items(), key=lambda x: (-x[1], x[0]))


def dense_scores(question: str, tables: list[dict], cache: EmbeddingCache) -> dict[str, float]:
    docs = {t["table_id"]: table_doc(t) for t in tables}
    vec = cache.vectors([question, *docs.values()])
    q = vec[norm(question)]
    return {tid: float(q @ vec[norm(d)]) for tid, d in docs.items()}


def hybrid_rank(question: str, tables: list[dict], samples: dict, cache: EmbeddingCache, cfg: C.ContextConfig | None = None,
                index: C.SchemaIndex | None = None) -> list[tuple[str, float]]:
    cfg = cfg or C.ContextConfig()
    ix = index or C.SchemaIndex(tables, samples)
    bm = [t for t, _ in ix.rank(C.content_terms(question), None, cfg)][:cfg.dense_k]
    dn = [t for t, _ in sorted(dense_scores(question, tables, cache).items(), key=lambda x: (-x[1], x[0]))][:cfg.dense_k]
    return rrf_fuse([bm, dn], cfg.rrf_k)


def make_b2h(k: int = 8, cache_fn: Callable[[], EmbeddingCache] = default_cache):
    def arm(question: str, tables: list[dict], samples: dict, chat, run) -> A.Result:
        cache = cache_fn()
        before = dict(cache.usage)
        rk = hybrid_rank(question, tables, samples, cache)[:k]
        by = {t["table_id"]: t for t in tables}
        sel = [t for t, _ in rk]
        text = A.render_schema([by[t] for t in sel], {t: samples[t] for t in sel if t in samples})
        res = A._gen_sql("B2H", question, text, {t["table_id"] for t in tables}, chat, run)
        res.issues.append("retrieved: " + ",".join(sorted(sel)))
        res.interpretation = {"context_tables": sel, "context_tokens": C.approx_tokens(text), "full_schema": False, "k": k,
                              "embedding_requests_new": cache.usage["embedding_requests"] - before["embedding_requests"]}
        return res
    arm.__name__ = "arm_B2H"
    return arm


# ------------------------------------------------------------------ B4 budget sweep
def make_b4k(name: str, budget: int):
    cfg = C.ContextConfig(max_expansions=0, discover_values=False, emit_join_evidence=True)

    def arm(question: str, tables: list[dict], samples: dict, chat, run) -> A.Result:
        ctx = C.adaptive_context(question, tables, samples, run_readonly=None, budget_tokens=budget, config=cfg)
        res = A._gen_sql(name, question, ctx.text, {t["table_id"] for t in tables}, chat, run)
        res.issues.append(f"context: {len(ctx.tables)} tables, ~{ctx.tokens} tokens, full_schema={ctx.full_schema}, sufficient={ctx.sufficient}: " + ",".join(ctx.tables))
        res.interpretation = {"context_tables": ctx.tables, "context_tokens": ctx.tokens, "full_schema": ctx.full_schema, "steps": ctx.steps, "budget": budget}
        return res
    arm.__name__ = f"arm_{name}"
    return arm


ARMS = {**_M20_ARMS, "B2H": make_b2h(), "B4K1": make_b4k("B4K1", 1000), "B4K2": make_b4k("B4K2", 2000), "B4K4": make_b4k("B4K4", 4000)}
Result, score, attribute, samples_from_rows = A.Result, A.score, A.attribute, A.samples_from_rows
