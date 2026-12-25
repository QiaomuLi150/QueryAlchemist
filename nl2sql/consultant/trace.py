"""Component trace: which parts of the QueryAlchemist architecture actually run during a consultation.

`install()` wraps the entry point of every component (old and new) with a counter. Wrapping goes through module or class attributes, so it
sees every caller that looks the function up at call time, which is how all of them are called. Nothing is wrapped that would change behaviour.
`snapshot()` returns the counts of the calling thread; `delta(before)` the counts since an earlier snapshot. A consultation runs in one
thread (also in Streamlit and in the parallel evaluation runner), so per-thread counts attribute work to the right consultation.
`process_totals()` sums all threads.
"""
from __future__ import annotations

import functools
import importlib
import threading
from collections import Counter

# component -> entry points (module, attribute path). Grouped as in the M22.1 inventory.
COMPONENTS: dict[str, list[tuple[str, str]]] = {
    "schema_rag.sparse.bm25 (M19 table ranking)": [("nl2sql.diag.arms", "bm25_rank")],
    "schema_rag.sparse.bm25 (original Qdrant-era index)": [("nl2sql.retrieval", "sparse_search")],
    "schema_rag.dense (original Qdrant + embedding server)": [("nl2sql.retrieval", "dense_search")],
    "schema_rag.hybrid (original RRF fusion / rerank)": [("nl2sql.retrieval", "rrf_fuse"), ("nl2sql.retrieval", "rerank"), ("nl2sql.retrieval", "retrieve")],
    "schema_rag.dense/hybrid (M21 context arms)": [("nl2sql.m21.context_arms", "dense_scores"), ("nl2sql.m21.context_arms", "hybrid_rank"),
                                                   ("nl2sql.m21.context_arms", "EmbeddingCache.vectors")],
    "graphrag.join_paths (original KG traversal)": [("nl2sql.retrieval", "find_join_paths"), ("nl2sql.graph", "find_join_path"), ("nl2sql.kg", "neighborhood"), ("nl2sql.kg", "subgraph_edges")],
    "graph.declared_relationships (M22 FK list)": [("nl2sql.consultant.discovery", "Discovery.relationships")],
    "semantic_layer.catalog (M22 semantics.json in consultant prompt)": [("nl2sql.consultant.discovery", "Discovery.catalog_text")],
    "semantic_layer.definitions (M22 semantics.json to the SQL engine)": [("nl2sql.consultant.discovery", "Discovery.definitions")],
    "semantic_layer.sml (original 100-table SML)": [("nl2sql.sml", "generate"), ("nl2sql.sml", "make_context")],
    "probes.consultant (feasibility, profile, population)": [("nl2sql.consultant.discovery", "Discovery._probe")],
    "probes.read_only_executor (all M21 probes)": [("nl2sql.qa.engine", "ProbeExecutor.__call__")],
    "sql.generator (D5 governed, A9C5X)": [("nl2sql.diag.d4", "d4")],
    "sql.evidence_verifier (M20/M21 verifier 2.0)": [("nl2sql.m20.verify", "Verifier.verify")],
    "sql.evidence_repair_revalidation": [("nl2sql.m20.verify", "Verifier.revalidate")],
    "storycase/sqlcore (original case memory)": [("nl2sql.rag", "retrieve_story_cases"), ("nl2sql.rag", "retrieve_sql_cores"), ("nl2sql.rag", "search_story_cases")],
    "experience_repo (M8-B reuse)": [("nl2sql.xrepo", "lookup_exact"), ("nl2sql.xrepo", "retrieve")],
    "schema_rag.table_index (original hybrid table search)": [("nl2sql.table_index", "search_tables")],
}

COUNTS: Counter = Counter()
_LOCK = threading.Lock()
_TL = threading.local()
_INSTALLED = False


def _mine() -> Counter:
    c = getattr(_TL, "counts", None)
    if c is None:
        c = _TL.counts = Counter()
    return c


def _wrap(component: str, fn):
    @functools.wraps(fn)
    def counted(*a, **kw):
        with _LOCK:
            COUNTS[component] += 1
        _mine()[component] += 1
        return fn(*a, **kw)
    counted.__m22_trace__ = True
    return counted


def install() -> dict[str, str]:
    """Wrap every entry point that exists. Returns {component: 'wrapped' | reason it could not be}."""
    global _INSTALLED
    status = {}
    for comp, points in COMPONENTS.items():
        notes = []
        for mod_name, attr in points:
            try:
                mod = importlib.import_module(mod_name)
            except Exception as e:  # noqa: BLE001  - an unimportable historical module is itself a finding
                notes.append(f"{mod_name} not importable ({type(e).__name__})")
                continue
            owner, name = mod, attr
            if "." in attr:
                cls, name = attr.split(".", 1)
                owner = getattr(mod, cls, None)
            fn = getattr(owner, name, None) if owner is not None else None
            if fn is None:
                notes.append(f"{mod_name}.{attr} absent")
                continue
            if not getattr(fn, "__m22_trace__", False):
                setattr(owner, name, _wrap(comp, fn))
            notes.append("wrapped")
        status[comp] = "; ".join(sorted(set(notes)))
    _INSTALLED = True
    return status


def snapshot() -> dict:
    return dict(_mine())


def process_totals() -> dict:
    with _LOCK:
        return dict(COUNTS)


def delta(before: dict) -> dict:
    now = snapshot()
    return {k: now[k] - before.get(k, 0) for k in now if now[k] - before.get(k, 0)}
