"""E12: lexical, dense and hybrid schema retrieval as evaluator-only rankers behind the runtime's own context pipeline.

    R0 published BM25 | R1 BM25F | R2 dense | R3 hybrid (reciprocal rank fusion of BM25 and dense) | R4 hybrid with the graph-assisted steps on
Each can also be run with the runtime's graph services on (`with_graph`); the shipped pipeline is R0+G. Graph assistance is a separate switch (E13's `GraphConfig`), never folded into a ranker.

What is held constant, so the ranker is the only variable: the authorised catalogue and its documentation (`CatalogDocs`), the table document's fields (name, schema, introduction, business domain, column
names and descriptions, stored values; the same fields BM25 indexes), the column selection (the runtime's BM25 in every configuration unless `embed_columns`), the final context budget (4,000 tokens),
the anchor limit, the renderer, the authorisation scope. Document granularity is one document per table in every ranker. Two evaluation layers are reported and never mixed:
    L1 ranker only   the ranking of all tables for the question (Recall@K, MRR, nDCG, complete coverage)
    L2 pipeline      the context pack the runtime builds from that ranking (required tables and columns present, tokens, sufficiency flag, latency)
A comparison that changes the document representation is a *whole-pipeline* alternative, not a ranker comparison, and the report must say so.

Embeddings. The only embedding model on this machine is a shared service whose GPU is not ours; a live call is therefore guarded: `OpenAIEmbedder` refuses to send anything unless it was constructed
with `authorized_by=...` (the owner's authorisation for development calls), counts every request against a cap, never retries, and records model identity, dimension, normalisation and latency.
A deterministic `SyntheticEmbedder` exercises the mechanics in tests; its numbers are never evidence about retrieval quality. Dense search here is an exact in-memory matrix product: its latency is not a
measurement of a production vector database.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import resource
import subprocess
import time
import tracemalloc
import zlib
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from nl2sql.consultation.progressive import ProgressiveRetriever, RetrievalBudget
from nl2sql.m20.context import content_terms, toks
from nl2sql.retrieval.context import ContextPolicy, ContextService
from nl2sql.retrieval.index import PlainIndex

from .configs import G0, G2, GraphConfig, RetrievalConfig
from .ledger import BudgetExhausted


# ------------------------------------------------------------------------------------------------ embedders
class Embedder:
    """Base: encode(texts, kind) -> L2-normalised float32 matrix; every call is logged (latency, size)."""
    name, version, tokenizer, hardware = "abstract", "", "", ""
    dim = 0
    normalised = True
    evidence_grade = "none"

    def __init__(self):
        self.log: list = []
        self.requests = 0
        self.texts = 0
        self.prompt_tokens = 0

    def _encode(self, texts: list, kind: str) -> np.ndarray:
        raise NotImplementedError

    def encode(self, texts: list, kind: str = "document") -> np.ndarray:
        t0 = time.perf_counter()
        v = np.asarray(self._encode(list(texts), kind), dtype=np.float32)
        n = np.linalg.norm(v, axis=1, keepdims=True)
        v = v / np.maximum(n, 1e-12)
        self.log.append({"kind": kind, "n": len(texts), "wall_s": round(time.perf_counter() - t0, 5)})
        self.texts += len(texts)
        return v

    def describe(self) -> dict:
        return {"name": self.name, "version": self.version, "dim": self.dim, "normalised": self.normalised, "tokenizer": self.tokenizer, "hardware": self.hardware,
                "evidence_grade": self.evidence_grade, "requests": self.requests, "texts": self.texts, "prompt_tokens": self.prompt_tokens}


class SyntheticEmbedder(Embedder):
    """Deterministic signed feature hashing of stemmed words and character trigrams. A mechanics test double: it carries no semantic knowledge and its results are never retrieval evidence."""
    name, version, tokenizer, hardware, evidence_grade = "synthetic-hash", "1", "nl2sql.m20.context.toks + char trigrams", "cpu", "test_double"

    def __init__(self, dim: int = 256):
        super().__init__()
        self.dim = dim

    def _encode(self, texts, kind):
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, t in enumerate(texts):
            feats = toks(t) + [f"#{w[j:j + 3]}" for w in t.lower().split() for j in range(max(1, len(w) - 2))]
            for f in feats:
                h = zlib.crc32(f.encode())
                out[i, h % self.dim] += 1.0 if (h >> 16) & 1 else -1.0
        self.requests += 1
        return out


class OpenAIEmbedder(Embedder):
    """The shared embedding service through an OpenAI-compatible `/embeddings` endpoint. Guarded: nothing is sent unless `authorized_by` is set; capped; no retries; fully described."""
    evidence_grade = "live"

    def __init__(self, url: str | None = None, model: str | None = None, *, authorized_by: str = "", max_requests: int = 200, batch: int = 16, timeout: float = 60.0,
                 log_path: str | Path | None = None, hardware: str = "shared GPU (not isolated)", dim: int = 0):
        super().__init__()
        self.url = url or os.environ.get("QA_EMBED_URL", "http://localhost:8001/v1")
        self.name = model or os.environ.get("QA_EMBED_MODEL", "Qwen/Qwen3-VL-Embedding-2B")
        self.authorized_by, self.max_requests, self.batch, self.timeout, self.hardware = authorized_by, max_requests, batch, timeout, hardware
        self.dim = dim
        self.log_path = Path(log_path) if log_path else None
        self._client = None

    def _encode(self, texts, kind):
        if not self.authorized_by:
            raise PermissionError("a live embedding call needs the owner's authorisation for development requests: construct the embedder with authorized_by='<who/when>'")
        import openai
        if self._client is None:
            self._client = openai.OpenAI(base_url=self.url, api_key="EMPTY", timeout=self.timeout, max_retries=0)
        out = []
        for i in range(0, len(texts), self.batch):
            if self.requests >= self.max_requests:
                raise BudgetExhausted(f"the embedding request cap ({self.max_requests}) is spent")
            part = texts[i:i + self.batch]
            t0 = time.perf_counter()
            self.requests += 1
            err = ""
            try:
                r = self._client.embeddings.create(model=self.name, input=part)
                vecs = [d.embedding for d in sorted(r.data, key=lambda d: d.index)]
                self.prompt_tokens += getattr(getattr(r, "usage", None), "prompt_tokens", 0) or 0
            except Exception as e:  # noqa: BLE001 - recorded, then re-raised: no hidden retry
                err = f"{type(e).__name__}: {str(e)[:160]}"
                raise
            finally:
                if self.log_path:
                    self.log_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(self.log_path, "a") as f:
                        f.write(json.dumps({"t": round(time.time(), 2), "kind": kind, "n": len(part), "wall_s": round(time.perf_counter() - t0, 4), "error": err}) + "\n")
                        f.flush()
                        os.fsync(f.fileno())
            out += vecs
        self.dim = len(out[0]) if out else self.dim
        return np.asarray(out, dtype=np.float32)

    def describe(self) -> dict:
        return {**super().describe(), "url": self.url, "authorized_by": self.authorized_by, "max_requests": self.max_requests, "batch": self.batch}


def list_models(url: str, timeout: float = 5.0) -> dict:
    """Read-only preflight: the endpoint's model listing (a GET; no embedding or generation is requested)."""
    import urllib.request
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/models", timeout=timeout) as r:
            d = json.loads(r.read())
        return {"ok": True, "models": [{k: m.get(k) for k in ("id", "max_model_len", "root")} for m in d.get("data", [])]}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:120]}"}


class CachedEmbedder(Embedder):
    """Wraps an embedder with a persistent cache keyed by (model, kind, text), so each text is paid for once. Hit and miss counts are part of the cost record."""

    def __init__(self, inner: Embedder, path: str | Path | None = None):
        super().__init__()
        self.inner, self.path = inner, Path(path) if path else None
        self.store: dict = {}
        self.hits = self.misses = 0
        if self.path and self.path.exists():
            z = np.load(self.path, allow_pickle=False)
            self.store = dict(zip(z["keys"].tolist(), z["vecs"]))

    @property
    def name(self):
        return self.inner.name

    @property
    def dim(self):
        return self.inner.dim

    @property
    def evidence_grade(self):
        return self.inner.evidence_grade

    def _key(self, text, kind):
        return hashlib.sha256(f"{self.inner.name}|{self.inner.version}|{kind}|{text}".encode()).hexdigest()

    def _encode(self, texts, kind):
        keys = [self._key(t, kind) for t in texts]
        seen: set = set()
        miss = []
        for i, k in enumerate(keys):                          # one embedding per distinct uncached text, even if it repeats inside the batch
            if k not in self.store and k not in seen:
                seen.add(k)
                miss.append(i)
        self.hits += len(texts) - len(miss)
        self.misses += len(miss)
        if miss:
            v = self.inner.encode([texts[i] for i in miss], kind)
            for i, row in zip(miss, v):
                self.store[keys[i]] = row
        return np.stack([self.store[k] for k in keys]) if keys else np.zeros((0, self.inner.dim), dtype=np.float32)

    def flush(self) -> None:
        if self.path and self.store:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            np.savez(self.path, keys=np.array(list(self.store.keys())), vecs=np.stack(list(self.store.values())))

    def describe(self) -> dict:
        return {**self.inner.describe(), "cache_hits": self.hits, "cache_misses": self.misses}


# ------------------------------------------------------------------------------------------------ documents and indexes
def table_document(t: dict, samples: dict | None = None) -> str:
    """One document per table with the fields BM25 indexes: name, schema, introduction, business domain, column names with descriptions, stored values."""
    tid = t["table_id"]
    schema, _, name = tid.partition(".")
    cols = "; ".join(f"{c['name'].replace('_', ' ')}" + (f" ({c['description']})" if c.get("description") else "") for c in t["columns"])
    vals = "; ".join(f"{c.replace('_', ' ')}: {', '.join(map(str, v))}" for c, v in (samples or {}).get(tid, {}).items())
    return (f"Table {name.replace('_', ' ')} (schema {schema}). {t.get('introduction') or ''} "
            + (f"Business domain: {t['business_domain']}. " if t.get("business_domain") else "") + f"Columns: {cols}." + (f" Stored values: {vals}." if vals else "")).strip()


def _rank_of(scores: np.ndarray, ids: list) -> list:
    order = sorted(range(len(ids)), key=lambda i: (-float(scores[i]), ids[i]))
    return [ids[i] for i in order]


class RankedIndex(PlainIndex):
    """The runtime's plain index with its table scoring replaced by a dense or hybrid ranker. Column selection, mentioned-table detection, vocabulary and adjacency are inherited unchanged."""

    def __init__(self, tables, samples, *, rcfg: RetrievalConfig, embedder: Embedder, doc_vecs: np.ndarray | None = None):
        super().__init__(tables, samples)
        self.rcfg, self.embedder = rcfg, embedder
        self.ids = [t["table_id"] for t in tables]
        self.docs = [table_document(t, samples) for t in tables]
        self.build = {"documents": len(self.docs), "embed_s": 0.0}
        if doc_vecs is None:
            t0 = time.perf_counter()
            doc_vecs = embedder.encode(self.docs, "document")
            self.build["embed_s"] = round(time.perf_counter() - t0, 4)
        self.vecs = doc_vecs
        self.build.update(dim=int(doc_vecs.shape[1]), storage_bytes=int(doc_vecs.nbytes), doc_chars=sum(len(d) for d in self.docs))
        self._q: str | None = None
        self._q_terms: list = []
        self._qvecs: dict = {}
        self.search_ms: list = []
        self.encode_ms: list = []

    def bound(self, question: str):
        import copy
        c = copy.copy(self)
        c._q, c._q_terms = question, content_terms(question)
        return c

    def _qvec(self, text: str) -> np.ndarray:
        if text not in self._qvecs:
            t0 = time.perf_counter()
            self._qvecs[text] = self.embedder.encode([text], "query")[0]
            self.encode_ms.append((time.perf_counter() - t0) * 1000)
        return self._qvecs[text]

    def dense_scores(self, query: str) -> np.ndarray:
        q = self._qvec(query)
        t0 = time.perf_counter()
        s = self.vecs @ q
        self.search_ms.append((time.perf_counter() - t0) * 1000)
        return s

    def _anchor_dense(self, cos: np.ndarray) -> np.ndarray:
        mode = self.rcfg.dense_score
        if mode == "cosine":
            return np.maximum(cos, 0.0)
        if mode == "rank":
            order = np.argsort(-cos)
            r = np.empty(len(cos)); r[order] = 1.0 / (1 + np.arange(len(cos)))
            return r
        sd = float(cos.std()) or 1.0
        return np.maximum((cos - float(cos.mean())) / sd, 0.0)

    def full_ranking(self, terms: list, query: str) -> list:
        """All tables, best first (the L1 ranking): fused list first, then the rest by dense score."""
        cos = self.dense_scores(query)
        if self.rcfg.ranker == "dense":
            return _rank_of(cos, self.ids)
        bm = self.tbm25.score(terms)
        fused = self._fuse(bm, cos)
        head = sorted(((t, s) for t, s in fused.items() if s > 0), key=lambda x: (-x[1], x[0]))
        seen = {t for t, _ in head}
        return [t for t, _ in head] + [t for t in _rank_of(cos, self.ids) if t not in seen]

    def _fuse(self, bm: dict, cos: np.ndarray) -> dict:
        k = self.rcfg.rrf_k
        bl = sorted(((t, s) for t, s in bm.items() if s > 0), key=lambda x: (-x[1], x[0]))[:self.rcfg.pool_lexical]
        dl = _rank_of(cos, self.ids)[:self.rcfg.pool_dense]
        f: dict = {}
        for r, (t, _) in enumerate(bl):
            f[t] = f.get(t, 0.0) + 1.0 / (k + r + 1)
        for r, t in enumerate(dl):
            f[t] = f.get(t, 0.0) + 1.0 / (k + r + 1)
        return f

    def table_scores(self, terms: list) -> dict:
        query = self._q if (self._q is not None and list(terms) == self._q_terms) else " ".join(terms)
        cos = self.dense_scores(query)
        if self.rcfg.ranker == "dense":
            a = self._anchor_dense(cos)
            return {t: float(a[i]) for i, t in enumerate(self.ids)}
        fused = self._fuse(self.tbm25.score(terms), cos)
        return {t: fused.get(t, 0.0) for t in self.ids}


class RetrievalService(ContextService):
    """The runtime's ContextService with the ranker of `rcfg` and the graph services of `gcfg`. Everything else (renderer, budget, scope, sufficiency evaluation, fallback rules) is the runtime's."""

    def __init__(self, tables, *, rcfg: RetrievalConfig, gcfg: GraphConfig | None = None, embedder: Embedder | None = None, doc_vecs=None, policy: ContextPolicy | None = None, **kw):
        gcfg = gcfg or (G2 if rcfg.graph else G0)
        pol = policy or ContextPolicy()
        pol = replace(pol, ranker="bm25f" if rcfg.ranker == "bm25f" else "bm25", max_expansions=pol.max_expansions if gcfg.expansion else 0, anchor_k=rcfg.anchor_k)
        super().__init__(tables, policy=pol, **kw)
        self.rcfg, self.gcfg = rcfg, gcfg
        self.index_build = {"ranker": rcfg.ranker}
        if rcfg.ranker in ("dense", "hybrid"):
            if embedder is None:
                raise ValueError(f"{rcfg.name}: a dense or hybrid ranker needs an embedder")
            t0 = time.perf_counter()
            self.index = RankedIndex(self.tables, self.samples, rcfg=rcfg, embedder=embedder, doc_vecs=doc_vecs)
            self.index_build.update(self.index.build, wall_s=round(time.perf_counter() - t0, 4))

    def _config(self, matched, question, budget):
        cfg = super()._config(matched, question, budget)
        g = self.gcfg
        return replace(cfg, anchor_rel=self.rcfg.anchor_rel, max_hops=cfg.max_hops if g.bridges else 0, max_bridge_tables=cfg.max_bridge_tables if g.bridges else 0,
                       max_neighbours=cfg.max_neighbours if g.neighbours else 0, max_expansions=cfg.max_expansions if g.expansion else 0)

    def retrieval_budget(self) -> RetrievalBudget:
        return RetrievalBudget(max_expansions=RetrievalBudget().max_expansions if self.gcfg.expansion else 0)


def service_factory(rcfg: RetrievalConfig, gcfg: GraphConfig | None = None, embedder: Embedder | None = None):
    """A `service_factory` for `systems.EvalConsultation`: run any E11 arm end to end with another ranker or graph configuration (a whole-pipeline alternative)."""
    def make(engine, docs, policy, deny_columns):
        from nl2sql.retrieval.docs import read_constraints
        return RetrievalService(engine.tables, rcfg=rcfg, gcfg=gcfg, embedder=embedder, docs=docs, samples=engine.samples, constraints=read_constraints(engine.dsn, engine.tables),
                                policy=policy, deny_columns=deny_columns)
    return make


# ------------------------------------------------------------------------------------------------ metrics
@dataclass
class RetrievalCase:
    case_id: str
    question: str
    gold_tables: frozenset
    gold_columns: frozenset = frozenset()          # (table, column) pairs; empty when the source records only tables
    stratum: str = ""
    gold_joins: tuple = ()                         # ((table, column), (table, column)) equalities of the reference statement, or (from_table, from_cols, to_table, to_cols) relationships

    @classmethod
    def of(cls, case_id, question, tables, columns=(), stratum="", joins=()):
        return cls(case_id, question, frozenset(tables), frozenset(columns), stratum, tuple(joins))


def ranking_metrics(ranked: list, gold: frozenset, ks=(1, 3, 5, 10, 20)) -> dict:
    """Recall@K, MRR (first required table), nDCG@K with binary relevance, and the smallest K at which every required table is present."""
    pos = {t: i for i, t in enumerate(ranked)}
    ranks = sorted(pos[t] + 1 if t in pos else math.inf for t in gold)               # a required table that is not in the ranking is never found, whatever K
    out = {"mrr": (1.0 / ranks[0]) if ranks and ranks[0] != math.inf else 0.0, "complete_at": (ranks[-1] if ranks[-1] != math.inf else None) if ranks else 0}
    for k in ks:
        got = sum(1 for r in ranks if r <= k)
        out[f"recall@{k}"] = got / len(gold) if gold else 1.0
        out[f"complete@{k}"] = float(got == len(gold))
        dcg = sum(1.0 / math.log2(r + 1) for r in ranks if r <= k)
        idcg = sum(1.0 / math.log2(i + 2) for i in range(min(len(gold), k)))
        out[f"ndcg@{k}"] = dcg / idcg if idcg else 1.0
    return out


def explicit_wording(index, question: str, gold: frozenset) -> bool:
    """A case is *explicit* when the question names a required table by its table name (the runtime's own mention detector), otherwise *implicit*."""
    return bool(set(index.mentioned(question)) & set(gold))


def pipeline_metrics(svc: ContextService, case: RetrievalCase, progressive: bool = False) -> dict:
    t0 = time.perf_counter()
    if progressive:
        pack = ProgressiveRetriever(svc, svc.retrieval_budget() if hasattr(svc, "retrieval_budget") else RetrievalBudget(), frozenset(svc.scope.columns)).gather(case.question).pack
    else:
        pack = svc.retrieve(case.question)
    wall = (time.perf_counter() - t0) * 1000
    sel = set(pack.tables)
    cols = {(t, c) for t, cs in pack.columns.items() for c in cs}
    missing = sorted(case.gold_tables - sel)
    return {"complete": not missing, "table_fraction": len(case.gold_tables & sel) / max(1, len(case.gold_tables)), "missing": missing, "tokens": pack.tokens, "n_tables": len(sel),
            "column_coverage": (len(case.gold_columns & cols) / len(case.gold_columns)) if case.gold_columns else None, "flagged_insufficient": not pack.sufficient,
            "truly_insufficient": bool(missing), "fallback": pack.fallback["used"], "ms": round(wall, 3),
            "added_by_graph": [t for t in pack.tables if pack.roles.get(t) in ("bridge", "neighbour", "expanded")], "roles": dict(pack.roles)}


def evaluate(svc: ContextService, cases: list, progressive: bool = False) -> dict:
    """L1 and L2 metrics for one configuration over `cases`, with explicit and implicit wording reported separately and the insufficiency flag scored against the truth."""
    rows = []
    for c in cases:
        ix = svc.index.bound(c.question)
        terms = content_terms(c.question)
        if isinstance(ix, RankedIndex):
            ranked = ix.full_ranking(terms, c.question)
        else:
            sc = ix.table_scores(terms)
            ranked = [t for t, _ in sorted(sc.items(), key=lambda x: (-x[1], x[0]))]
        r1 = ranking_metrics(ranked, c.gold_tables)
        r2 = pipeline_metrics(svc, c, progressive)
        rows.append({"case_id": c.case_id, "stratum": c.stratum, "explicit": explicit_wording(ix, c.question, c.gold_tables), "l1": r1, "l2": r2, "n_gold": len(c.gold_tables)})
    return {"n": len(rows), "rows": rows, "summary": summarize(rows)}


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 4) if xs else None


def _pctl(xs, q):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))], 3) if xs else None


def summarize(rows: list) -> dict:
    def block(rs):
        if not rs:
            return {"n": 0}
        flag = [r["l2"]["flagged_insufficient"] for r in rs]
        truth = [r["l2"]["truly_insufficient"] for r in rs]
        tp = sum(1 for f, t in zip(flag, truth) if f and t)
        return {"n": len(rs), **{k: _mean([r["l1"][k] for r in rs]) for k in ("mrr", "recall@1", "recall@3", "recall@5", "recall@10", "complete@5", "complete@10", "ndcg@5", "ndcg@10")},
                "pipeline_complete": _mean([float(r["l2"]["complete"]) for r in rs]), "pipeline_table_fraction": _mean([r["l2"]["table_fraction"] for r in rs]),
                "column_coverage": _mean([r["l2"]["column_coverage"] for r in rs]), "tokens_mean": _mean([r["l2"]["tokens"] for r in rs]), "tokens_p95": _pctl([r["l2"]["tokens"] for r in rs], .95),
                "tables_in_pack_mean": _mean([r["l2"]["n_tables"] for r in rs]), "irrelevant_tables_mean": _mean([r["l2"]["n_tables"] - (r["n_gold"] - len(r["l2"]["missing"])) for r in rs]),
                "insufficiency_precision": round(tp / sum(flag), 4) if any(flag) else None, "insufficiency_recall": round(tp / sum(truth), 4) if any(truth) else None,
                "fallback_rate": _mean([float(r["l2"]["fallback"]) for r in rs]), "pipeline_ms_p50": _pctl([r["l2"]["ms"] for r in rs], .5), "pipeline_ms_p95": _pctl([r["l2"]["ms"] for r in rs], .95)}
    return {"overall": block(rows), "explicit": block([r for r in rows if r["explicit"]]), "implicit": block([r for r in rows if not r["explicit"]]),
            "by_gold_table_count": {str(n): block([r for r in rows if r["n_gold"] == n]) for n in sorted({r["n_gold"] for r in rows})}}


# ------------------------------------------------------------------------------------------------ resources
def gpu_snapshot() -> list:
    """A read-only nvidia-smi sample (per-GPU memory in MiB and utilisation). On shared GPUs it cannot attribute memory to the embedding service; it records the conditions of the run."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=index,memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10).stdout
        return [dict(zip(("gpu", "mem_used_mib", "mem_total_mib", "util_pct"), (int(x) for x in line.split(",")))) for line in out.strip().splitlines()]
    except Exception:  # noqa: BLE001
        return []


class ResourceMeter:
    """Wall time, client-side peak memory (resident set and Python allocations) and a GPU snapshot around a block of work."""

    def __enter__(self):
        tracemalloc.start()
        self.t0, self.rss0, self.gpu0 = time.perf_counter(), resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, gpu_snapshot()
        return self

    def __exit__(self, *a):
        cur, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        self.result = {"wall_s": round(time.perf_counter() - self.t0, 4), "peak_python_alloc_mib": round(peak / 2**20, 2), "maxrss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
                       "maxrss_delta_mib": round((resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - self.rss0) / 1024, 1), "gpu_before": self.gpu0, "gpu_after": gpu_snapshot()}


def embedding_budget(embedder: Embedder) -> dict:
    """What a run asked of the embedder, split into batched document and question requests and the single-text requests that retrieval makes for expansion steps (cached afterwards).
    For a CachedEmbedder it reads the inner embedder's log: those are the requests that actually reached it."""
    inner = getattr(embedder, "inner", embedder)
    log = inner.log
    docs = [x for x in log if x["kind"] == "document"]
    qs = [x for x in log if x["kind"] == "query"]
    single = [x for x in qs if x["n"] == 1]
    return {"document_texts": sum(x["n"] for x in docs), "question_texts": sum(x["n"] for x in qs), "calls_to_embedder": len(log), "single_text_query_calls": len(single),
            "cache_hits": getattr(embedder, "hits", None), "cache_misses": getattr(embedder, "misses", None)}


def index_cost(svc: RetrievalService, embedder: Embedder | None) -> dict:
    """Construction cost and storage of one configuration's index (zero for lexical rankers, whose index is the runtime's own)."""
    ib = dict(svc.index_build)
    ix = svc.index
    ib["query_encode_ms_p50"] = _pctl(getattr(ix, "encode_ms", []), .5)
    ib["search_ms_p50"] = _pctl(getattr(ix, "search_ms", []), .5)
    ib["search_ms_p95"] = _pctl(getattr(ix, "search_ms", []), .95)
    ib["embedder"] = embedder.describe() if embedder else None
    ib["search"] = "exact in-memory matrix product (not a production vector database)"
    return ib


# ------------------------------------------------------------------------------------------------ development parameters
GRID = {"anchor_rel": (0.3, 0.5, 0.7, 0.85), "dense_score": ("z", "cosine"), "pools": ((10, 10), (20, 20), (50, 50))}
SELECTION_RULE = ("Pre-registered, on exposed development material only: among grid points, keep those whose mean pipeline tokens are at most 1.10 times the published pipeline's (R0 with graph services); "
                  "choose the one with the highest complete required-table coverage of the final pack; break ties by fewer tokens, then by the smaller anchor_rel. The chosen values are written to a frozen "
                  "parameter file before the independent workload is run and are not changed afterwards.")


def select_parameters(results: list, baseline_tokens: float) -> dict:
    """`results`: [{"params": {...}, "summary": summarize(...)["overall"]}]. Applies SELECTION_RULE."""
    ok = [r for r in results if (r["summary"]["tokens_mean"] or 0) <= 1.10 * baseline_tokens] or results
    best = sorted(ok, key=lambda r: (-(r["summary"]["pipeline_complete"] or 0), r["summary"]["tokens_mean"] or 0, r["params"]["anchor_rel"]))[0]
    return {"chosen": best["params"], "summary": best["summary"], "candidates": len(results), "within_token_limit": len(ok), "rule": SELECTION_RULE}


def freeze_parameters(path: str | Path, rcfgs: dict, selection: dict, embedder_desc: dict, dev_workloads: dict) -> dict:
    """Write the frozen retrieval settings. The file's digest is recorded in every later retrieval receipt."""
    body = {"frozen_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "configs": {k: v.as_dict() for k, v in rcfgs.items()}, "selection": selection, "embedder": embedder_desc,
            "development_workloads": dev_workloads}
    body["digest"] = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:16]
    Path(path).write_text(json.dumps(body, indent=1, default=str))
    return body


def load_frozen(path: str | Path) -> dict:
    """Rebuild the frozen configurations (R2, R3, R4 with their selected parameters) from the parameter file, checking its digest."""
    from .configs import RETRIEVAL
    d = json.loads(Path(path).read_text())
    want = d.pop("digest")
    if hashlib.sha256(json.dumps(d, sort_keys=True, default=str).encode()).hexdigest()[:16] != want:
        raise ValueError("the frozen parameter file does not match its digest: it was edited after it was frozen")
    return {name: replace(RETRIEVAL[name], graph=RETRIEVAL[name].graph or name == "R4", **sel["chosen"]) for name, sel in d["selection"].items()}
