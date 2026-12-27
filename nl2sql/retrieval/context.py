"""Retrieval-first context construction: one entry point that turns an objective into a budgeted, authorised, observable context pack.

Standard path (every request): BM25F over table introductions and column names (recovered, with consumer-credit aliases) selects anchor tables; the declared foreign-key
graph adds the tables that connect them; unresolved question terms pull in a named neighbour; columns are chosen by BM25 over names and documented meanings; insufficiency
(terms nothing matched, anchors with no declared path, over-budget) triggers bounded expansion. The recovered adaptive context (`nl2sql.m20.context`) does the selection and
budget enforcement; this module supplies the index, the renderer, the authorisation scope, the exact graph and the policy.

What this module does NOT do: it never silently substitutes the full catalogue. The full catalogue is available as (1) an explicit baseline (`mode="full"`), (2) a diagnostic
reference (`reference()`), and (3) a controlled fallback that is taken only when retrieval sufficiency could not be established AND the whole catalogue fits the budget AND the
policy allows it; every use is recorded in the pack, the trace and the process counters.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Callable, Mapping

from ..m20 import context as C
from ..qa.engine import fingerprint as catalog_fingerprint
from . import trace as T
from .docs import CatalogDocs, Scope, read_constraints
from .index import Bm25fIndex, PlainIndex
from .interfaces import ContextPack, ContextRequest
from .relgraph import RelationalGraph
from .render import make_renderer, render_full


def default_counter(text: str) -> int:
    """Token estimate used for the budget: the V1.1 estimator (characters by class, calibrated not to undercount the served model's tokenizer)."""
    from ..consultant import budget as BG
    return math.ceil(BG.weighted(text))


@dataclass(frozen=True)
class ContextPolicy:
    budget_tokens: int = 4000                # the catalogue part of one model request
    mode: str = "retrieval"                  # "retrieval" is the standard path; "full" is an explicit baseline
    allow_full_fallback: bool = True         # controlled fallback (recorded); only when insufficient AND the whole catalogue fits `fallback_budget`
    fallback_budget: int | None = None       # None = budget_tokens
    fallback_max_tables: int = 30            # a catalogue with more tables than this is never rendered whole, not even to measure it (it cannot fit a request)
    max_expansions: int = 2
    anchor_k: int = 5
    intro_sentences: int = 2
    discover_values: bool = False            # read-only DISTINCT probes need a gateway-approved callable; off unless one is supplied
    ranker: str = "bm25"                     # "bm25" (the adaptive context's own table BM25: the provisional default) | "bm25f" (recovered field-aware ranking, selectable)


class ContextService:
    def __init__(self, tables: list[dict], *, docs: CatalogDocs | None = None, scope: Scope | None = None, samples: Mapping | None = None,
                 constraints: Mapping | None = None, policy: ContextPolicy = ContextPolicy(), counter: Callable[[str], int] | None = None,
                 run_readonly: Callable | None = None, deny_columns=()):
        self.docs = docs or CatalogDocs.from_metadata()
        live = list(tables)
        self.catalog_fp = catalog_fingerprint(live)
        self.scope = scope or self.docs.scope_for(live, deny_columns)
        self.tables = self.docs.attach(live, self.scope, constraints)                 # authorised, documented, restricted to the scope
        keep = {(t, c) for t, cs in self.scope.columns.items() for c in cs}
        self.samples = {t: {c: v for c, v in cols.items() if (t, c) in keep} for t, cols in (samples or {}).items() if t in self.scope.columns}
        self.graph = RelationalGraph(self.tables)
        if policy.ranker not in ('bm25f', 'bm25'):
            raise ValueError(f"unknown ranker {policy.ranker!r}")
        self.index = (Bm25fIndex if policy.ranker == 'bm25f' else PlainIndex)(self.tables, self.samples)
        self.policy, self.counter, self.run = policy, counter or default_counter, run_readonly

    @classmethod
    def from_engine(cls, engine, *, docs: CatalogDocs | None = None, policy: ContextPolicy = ContextPolicy(), deny_columns=(), read_live_constraints: bool = True, **kw) -> "ContextService":
        constraints = read_constraints(engine.dsn, engine.tables) if read_live_constraints else None
        return cls(engine.tables, docs=docs, samples=engine.samples, constraints=constraints, policy=policy, deny_columns=deny_columns, **kw)

    # ------------------------------------------------------------------ requests
    def _config(self, matched: set, question: str, budget: int) -> C.ContextConfig:
        p = self.policy
        return C.ContextConfig(full_schema_cap_tokens=0, emit_join_evidence=False, discover_values=bool(p.discover_values and self.run), max_expansions=p.max_expansions,
                               anchor_k=p.anchor_k, token_counter=self.counter,
                               renderer=make_renderer(self.graph, question, matched, intro_sentences=p.intro_sentences))

    def _matched(self, ix: Bm25fIndex, question: str) -> set:
        """Columns whose name or documented meaning the question matches (their documentation is shown)."""
        return {tc for tc, s in ix.col_scores(C.content_terms(question)).items() if s > 0}

    def _pack(self, question: str, ctx: C.ContextResult, mode: str, fallback: dict, budget: int, ix, t0: float, lat: dict) -> ContextPack:
        anchors = [t for t in ctx.tables if ctx.roles.get(t) in ("anchor", "pinned")]
        conn = self.graph.connect(anchors, within=ctx.tables) if len(anchors) > 1 else {"paths": [], "unconnected": []}
        st = ctx._st or {}
        rank = [(t, round(s, 4)) for t, s in (st.get("rank") or [])[:10]]
        lat = {**lat, "total": round((time.perf_counter() - t0) * 1000, 2)}
        retrieval = {"ranking": rank, "anchors": anchors, "unmatched_terms": st.get("unmatched", []), "out_of_schema_terms": st.get("out_of_schema", []),
                     "evidence": [e.kind for e in ctx.evidence], "steps": ctx.steps, "unconnected": conn["unconnected"]}
        return ContextPack(question=question, text=ctx.text, tables=list(ctx.tables), roles=dict(ctx.roles), columns={t: list(c) for t, c in ctx.columns.items()},
                           join_paths=[p.as_dict() for p in conn["paths"]], edges=[e.as_dict() for e in self.graph.edges_among(ctx.tables)], tokens=ctx.tokens, budget=budget,
                           sufficient=ctx.sufficient, insufficiency=list(ctx.insufficiency), mode=mode, fallback=fallback, retrieval=retrieval,
                           catalog_fingerprint=self.catalog_fp, scope_digest=self.scope.digest(), graph_fingerprint=self.graph.fingerprint(), latency_ms=lat,
                           expansions=ctx.expansions, _state=(ctx, ix))

    def reference(self) -> ContextPack:
        """The full authorised catalogue (diagnostic reference or explicit baseline). Never produced unless asked for."""
        t0 = time.perf_counter()
        text = render_full(self.graph, self.tables, self.samples)
        n = self.counter(text)
        ids = [t["table_id"] for t in self.tables]
        ctx = C.ContextResult("", ids, text, [C.Evidence("full_schema", f"{len(ids)} tables, {n} tokens", tuple(ids))], n, ["full catalogue (reference)"], True, [],
                              {t["table_id"]: [c["name"] for c in t["columns"]] for t in self.tables}, {t: "full" for t in ids}, True)
        p = self._pack("", ctx, "full_reference", {"used": False, "reason": ["diagnostic reference"], "full_tokens": n, "fits": n <= self.policy.budget_tokens, "allowed": False},
                       self.policy.budget_tokens, None, t0, {})
        T.bump(references=1)
        return p

    def retrieve(self, request: ContextRequest | str) -> ContextPack:
        req = ContextRequest(request) if isinstance(request, str) else request
        q, budget, mode = req.question, req.budget_tokens or self.policy.budget_tokens, req.mode or self.policy.mode
        t0 = time.perf_counter()
        if mode == "full":                                                   # explicit baseline: recorded as such, and refused as insufficient when it does not fit
            ref = self.reference()
            ref.question, ref.mode, ref.budget = q, "full_baseline", budget
            ref.fallback = {"used": False, "reason": ["explicit full-catalogue baseline"], "full_tokens": ref.tokens, "fits": ref.tokens <= budget, "allowed": False}
            if ref.tokens > budget:
                ref.sufficient, ref.insufficiency = False, ["budget_exceeded: the full catalogue does not fit the budget"]
            T.bump(full_baseline=1)
            return ref
        ix = self.index.bound(q)
        lat = {}
        t1 = time.perf_counter()
        matched = self._matched(ix, q)
        cfg = self._config(matched, q, budget)
        ctx = C.adaptive_context(q, self.tables, self.samples, self.run, budget_tokens=budget, config=cfg, index=ix)
        need = [t for t in dict.fromkeys(req.must_include) if t in self.scope.columns]              # tables the conversation already uses
        for t in need:                                                       # first pin the ones already in the pack, so that including the others cannot displace them
            if t in ctx.tables and ctx.roles.get(t) != "pinned":
                ctx = C.expand_context(ctx, C.Signal("include", t), self.tables, self.run, budget, cfg)
        for t in need:
            if t not in ctx.tables:
                ctx = C.expand_context(ctx, C.Signal("include", t), self.tables, self.run, budget, cfg)
        lat["retrieval"] = round((time.perf_counter() - t1) * 1000, 2)
        fallback = {"used": False, "reason": [], "full_tokens": None, "fits": None, "allowed": self.policy.allow_full_fallback}
        mode_out = "retrieval"
        if not ctx.sufficient:
            fb_budget = self.policy.fallback_budget or budget
            if len(self.tables) > self.policy.fallback_max_tables:
                text, n = "", None
                fallback.update(reason=list(ctx.insufficiency), full_tokens=None, fits=False, note=f"{len(self.tables)} tables: too many to fit a request, not rendered")
            else:
                text = render_full(self.graph, self.tables, self.samples)
                n = self.counter(text)
                fallback.update(reason=list(ctx.insufficiency), full_tokens=n, fits=n <= fb_budget)
            if self.policy.allow_full_fallback and n is not None and n <= fb_budget:
                ids = [t["table_id"] for t in self.tables]
                ctx = C.ContextResult(q, ids, text, [C.Evidence("full_schema", "controlled fallback", tuple(ids))], n, ctx.steps + ["fallback: full catalogue (insufficient retrieval, fits budget)"],
                                      True, [], {t["table_id"]: [c["name"] for c in t["columns"]] for t in self.tables}, {t: "full" for t in ids}, True, ctx.expansions, 0, ctx._st)
                fallback["used"], mode_out = True, "fallback_full"
        pack = self._pack(q, ctx, mode_out, fallback, budget, ix, t0, lat)
        T.bump(retrievals=1, insufficient=int(not pack.sufficient), fallbacks=int(fallback["used"]), expansions=pack.expansions,
               budget_exceeded=int(any(i.startswith("budget_exceeded") for i in pack.insufficiency)))
        return pack

    def expand(self, pack: ContextPack, signal: str = "auto") -> ContextPack:
        """Progressive retrieval: one more evidence-driven step (see nl2sql.m20.context.expand_context for the signals; "include:<table>" adds a table in use)."""
        if pack._state is None or pack.mode != "retrieval":
            return pack
        ctx, ix = pack._state
        t0 = time.perf_counter()
        cfg = self._config(self._matched(ix, pack.question), pack.question, pack.budget)
        nxt = C.expand_context(ctx, signal, self.tables, self.run, pack.budget, cfg)
        T.bump(expansions=1)
        return self._pack(pack.question, nxt, "retrieval", pack.fallback, pack.budget, ix, t0, {})


def leaks(text: str, scope: Scope, tables_meta_ids: frozenset | None = None, denied_columns: tuple = ()) -> list[str]:
    """Names in `text` that the scope does not permit: any known table id outside the scope, and any denied "schema.table.column". Used by the adversarial tests and available
    to a caller that wants to assert the property on a pack."""
    ids = tables_meta_ids if tables_meta_ids is not None else scope.known_ids
    bad = [t for t in sorted(ids) if t not in scope.columns and t in text]
    bad += [d for d in denied_columns if d in text]
    return bad
