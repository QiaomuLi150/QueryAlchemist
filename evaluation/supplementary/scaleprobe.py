"""Mechanism cost of dense search as the catalogue grows: exact matrix product against an approximate graph index. STANDALONE (numpy; faiss when it is installed), so it runs in either interpreter.

    python evaluation/supplementary/scaleprobe.py --dim 2048 --sizes 100,500,1000,5000,20000,50000 --queries 50 --out scale.json

What this is, and is not. Random unit vectors of the embedding model's dimension stand in for table documents. The measurements are *the cost of the search mechanism*: client-side index memory,
build time, per-query latency of an exact in-memory matrix product, and, where faiss is available, an HNSW graph index with its recall against the exact result. They say nothing about retrieval
quality (random vectors have none) and nothing about a production vector database (no network, no persistence, no concurrency, no filtering, no replication). At the 100 tables of the
original database an exact search is a 100 x d product: approximate search has nothing to offer there, and the probe exists to show where that changes.
"""
from __future__ import annotations

import argparse
import json
import resource
import time

import numpy as np


def _pctl(xs, q):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))], 4)


def _vectors(rng, n: int, dim: int, structure: str, n_queries: int):
    """`random`: i.i.d. directions (no neighbourhood structure: the worst case for any approximate index). `clustered`: a mixture of tight clusters, closer to how document embeddings group; queries are
    drawn near cluster centres. Neither is real embedding geometry."""
    if structure == "random":
        docs = rng.standard_normal((n, dim)).astype(np.float32)
        qs = rng.standard_normal((n_queries, dim)).astype(np.float32)
    else:
        k = max(8, n // 40)
        centres = rng.standard_normal((k, dim)).astype(np.float32)
        docs = centres[rng.integers(0, k, n)] + 0.35 * rng.standard_normal((n, dim)).astype(np.float32)
        qs = centres[rng.integers(0, k, n_queries)] + 0.35 * rng.standard_normal((n_queries, dim)).astype(np.float32)
    docs /= np.linalg.norm(docs, axis=1, keepdims=True)
    qs /= np.linalg.norm(qs, axis=1, keepdims=True)
    return docs, qs


def probe(dim: int, sizes, queries: int = 50, k: int = 20, seed: int = 0, hnsw_m: int = 32, ef_search: int = 128, structure: str = "clustered") -> list:
    rng = np.random.default_rng(seed)
    try:
        import faiss
    except Exception:  # noqa: BLE001
        faiss = None
    out = []
    for n in sizes:
        docs, qs = _vectors(rng, n, dim, structure, queries)
        row = {"n_documents": n, "dim": dim, "structure": structure, "index_bytes_exact": int(docs.nbytes), "exact": {}, "hnsw": None}
        ms, top = [], []
        for q in qs:
            t = time.perf_counter()
            s = docs @ q
            idx = np.argpartition(-s, min(k, n - 1))[:k]
            idx = idx[np.argsort(-s[idx])]
            ms.append((time.perf_counter() - t) * 1000)
            top.append(set(idx.tolist()))
        row["exact"] = {"search_ms_p50": _pctl(ms, .5), "search_ms_p95": _pctl(ms, .95)}
        if faiss is not None:
            t = time.perf_counter()
            ix = faiss.IndexHNSWFlat(dim, hnsw_m, faiss.METRIC_INNER_PRODUCT)
            ix.hnsw.efSearch = ef_search
            ix.add(docs)
            build = time.perf_counter() - t
            ams, rec = [], []
            for q, ex in zip(qs, top):
                t = time.perf_counter()
                _, ids = ix.search(q[None, :], k)
                ams.append((time.perf_counter() - t) * 1000)
                rec.append(len(ex & set(ids[0].tolist())) / max(1, len(ex)))
            row["hnsw"] = {"build_s": round(build, 3), "search_ms_p50": _pctl(ams, .5), "search_ms_p95": _pctl(ams, .95), "recall_vs_exact@%d" % k: round(sum(rec) / len(rec), 4), "M": hnsw_m, "efSearch": ef_search,
                           "approx_index_bytes": int(docs.nbytes + n * hnsw_m * 2 * 4)}
        row["maxrss_mib"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
        out.append(row)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dim", type=int, default=2048)
    ap.add_argument("--sizes", default="100,500,1000,5000,20000,50000")
    ap.add_argument("--queries", type=int, default=50)
    ap.add_argument("--structure", choices=["clustered", "random"], default="clustered")
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    res = {"kind": "mechanism cost on random unit vectors; not retrieval quality, not a production vector database", "faiss": _has_faiss(),
           "rows": probe(a.dim, [int(x) for x in a.sizes.split(",")], a.queries, structure=a.structure)}
    text = json.dumps(res, indent=1)
    if a.out:
        open(a.out, "w").write(text)
    print(text)


def _has_faiss() -> bool:
    try:
        import faiss  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


if __name__ == "__main__":
    main()
