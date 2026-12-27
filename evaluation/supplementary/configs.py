"""Explicit definitions of every comparator configuration (E11 to E15), and their validation against the frozen runtime.

A configuration is data, not code: the harness builds each system from the runtime's own components and the flags below, and a configuration's digest is written into every receipt. The published
system (A4) is *checked against the runtime's own defaults* (`validate_published_defaults`), so the comparison cannot drift from what v2.0.0 actually ships.
"""
from __future__ import annotations

import inspect
from dataclasses import asdict, dataclass, replace

from .identity import canonical_digest


class ConfigError(Exception):
    pass


# ------------------------------------------------------------------------------------------------ E11: incremental architecture
@dataclass(frozen=True)
class SystemConfig:
    name: str
    title: str
    typed: bool                     # the consultation controller: one typed decision per step, versioned workspace and specification, output contract
    static_checks: bool             # deterministic static checks (schema, declared joins, arithmetic, time) and the gateway dry run
    repair: int                     # bounded SQL repairs after a static defect (0 or 1)
    abstain: bool                   # a statement that still has a defect, or a result with a verification defect, is not published
    governed: bool                  # approval bound to the exact statement, and the per-property verification report
    references: bool                # experience references (recipes, playbooks, patterns)
    executable_reuse: bool          # reuse of an independently verified template
    deadline_s: float = 240.0       # processing deadline of one turn
    max_calls: int = 4              # model calls per turn
    max_retrievals: int = 6         # retrieval operations per turn
    clause_decomposition: bool = False
    ranker: str = "bm25"            # schema retrieval ranker, identical in every arm
    context_budget_tokens: int = 4000
    transport_retries: int = 0      # evaluator setting: retries inside the model client (the published client retries transient errors twice; see the design note)

    def as_dict(self) -> dict:
        return asdict(self)

    def digest(self) -> str:
        return canonical_digest(self.as_dict())


A0 = SystemConfig("A0", "Direct SQL", typed=False, static_checks=False, repair=0, abstain=False, governed=False, references=False, executable_reuse=False)
A1 = replace(A0, name="A1", title="Validated SQL", static_checks=True, repair=1)
A2 = replace(A1, name="A2", title="Governed SQL", abstain=True, governed=True)
A3 = replace(A2, name="A3", title="Structured consultation (experience off)", typed=True)
A4 = replace(A3, name="A4", title="Published QueryAlchemist v2.0.0", executable_reuse=True)
SYSTEMS = {c.name: c for c in (A0, A1, A2, A3, A4)}

# what each increment adds (the design note explains which of these can be isolated live, which only by replay, and which not at all)
INCREMENTS = {
    "A0->A1": "deterministic static checks and one bounded repair",
    "A1->A2": "abstention when a defect remains or verification finds one; approval bound to the exact statement; per-property verification report",
    "A2->A3": "typed orchestration (decision step, specification, output contract, versioned workspace, feasibility, governed profiling)",
    "A3->A4": "verified executable reuse (matching on the analyst's own words); everything else identical",
}


# ------------------------------------------------------------------------------------------------ E12: retrieval
@dataclass(frozen=True)
class RetrievalConfig:
    name: str
    title: str
    ranker: str                     # bm25 | bm25f | dense | hybrid
    graph: bool                     # the runtime's graph-assisted steps (bridge, neighbour, expansion) in the pipeline; separately configurable
    pool_lexical: int = 20          # candidates the lexical list contributes to the fusion
    pool_dense: int = 20
    rrf_k: int = 60
    dense_score: str = "z"          # how a dense score becomes the anchor score: cosine | z (standard score within the query) | rank
    anchor_rel: float = 0.30        # an anchor needs this fraction of the best score (the runtime's default; the dense and hybrid values are set on development material)
    anchor_k: int = 5
    embed_columns: bool = False     # also rank columns densely (default: column selection stays the runtime's BM25 in every configuration)
    search: str = "exact"           # exact | ann (ann only where the dense index is large enough for it to mean something)

    def as_dict(self) -> dict:
        return asdict(self)

    def digest(self) -> str:
        return canonical_digest(self.as_dict())


R0 = RetrievalConfig("R0", "Published BM25", "bm25", graph=False)
R1 = RetrievalConfig("R1", "BM25F (field-aware)", "bm25f", graph=False)
R2 = RetrievalConfig("R2", "Dense embedding", "dense", graph=False)
R3 = RetrievalConfig("R3", "Hybrid (BM25 + dense, reciprocal rank fusion)", "hybrid", graph=False)
R4 = RetrievalConfig("R4", "Hybrid with graph-assisted expansion", "hybrid", graph=True)
RETRIEVAL = {c.name: c for c in (R0, R1, R2, R3, R4)}
# the published pipeline is R0 with the graph services on; every ranker can be run with them on for a whole-pipeline comparison
PUBLISHED_RETRIEVAL = replace(R0, name="R0+G", title="Published BM25 with graph services (the shipped pipeline)", graph=True)


def with_graph(cfg: RetrievalConfig) -> RetrievalConfig:
    return replace(cfg, name=cfg.name + "+G", title=cfg.title + " + graph services", graph=True)


# ------------------------------------------------------------------------------------------------ E13: graph services
@dataclass(frozen=True)
class GraphConfig:
    name: str
    title: str
    neighbours: bool                # adjacency discovery: a table named by unresolved terms, adjacent to the selected set
    bridges: bool                   # relationship paths and bridge tables between anchors, also inside expansions
    expansion: bool                 # insufficiency-driven expansion steps
    unconditional: bool = False     # historical reference: every table on shortest paths between every anchor pair, whether or not the question needs it

    def as_dict(self) -> dict:
        return asdict(self)

    def digest(self) -> str:
        return canonical_digest(self.as_dict())


G0 = GraphConfig("G0", "Schema retrieval without graph-assisted expansion", neighbours=False, bridges=False, expansion=False)
G1 = GraphConfig("G1", "Graph-assisted missing-table discovery", neighbours=True, bridges=False, expansion=False)
G2 = GraphConfig("G2", "G1 plus relationship paths and bridge tables (the published retrieval)", neighbours=True, bridges=True, expansion=True)
G3 = GraphConfig("G3", "Reference: unconditional expansion between every anchor pair (not requested; kept because the runtime carries it)", neighbours=True, bridges=True, expansion=True, unconditional=True)
GRAPH = {c.name: c for c in (G0, G1, G2, G3)}

# the finding codes of the static checks, by family: a validation variant is a filter on the findings of the runtime's own checker (the runtime is never weakened)
FAMILIES = {
    "schema": ("unparsable", "unknown_table", "unknown_column", "gateway"),
    "relationship": ("undeclared_join", "cartesian_join", "parallel_fk", "parallel_fk_mismatch", "fanout_risk"),
    "arithmetic": ("integer_division", "division_type_unknown", "unguarded_denominator"),
    "time": ("non_reproducible_time",),
    "specification": ("measure_mismatch", "projection_missing", "projection_extra", "projection_order"),
}
VALIDATION = {
    "V0": (),                                                        # no static checks
    "V1": ("schema",),                                               # identifiers exist
    "V2": ("schema", "arithmetic", "time", "specification"),         # everything except relationship validation: the "without" arm of the relationship comparison
    "V3": ("schema", "relationship"),                                # schema and relationship only
    "V4": ("schema", "relationship", "arithmetic", "time", "specification"),   # the published checks
}


# ------------------------------------------------------------------------------------------------ E15: consultation and state
@dataclass(frozen=True)
class ConsultConfig:
    name: str
    title: str
    kind: str                       # conversational | orchestrated
    tools: bool                     # database tools and governed profiling
    state: str                      # transcript | history | versioned
    system: str = ""                # the E11 system this equals, where it is the same code path (C3 = A3, C4 = A4)

    def as_dict(self) -> dict:
        return asdict(self)

    def digest(self) -> str:
        return canonical_digest(self.as_dict())


C0 = ConsultConfig("C0", "Ordinary conversational RAG", "conversational", tools=False, state="transcript")
C1 = ConsultConfig("C1", "Conversational RAG with comparable database tools and profiling", "conversational", tools=True, state="transcript")
C2 = ConsultConfig("C2", "Typed orchestration with history-based state", "orchestrated", tools=True, state="history")
C3 = ConsultConfig("C3", "Typed orchestration with versioned state", "orchestrated", tools=True, state="versioned", system="A3")
C4 = ConsultConfig("C4", "Structured consultation as published (verified reuse where applicable)", "orchestrated", tools=True, state="versioned", system="A4")
CONSULT = {c.name: c for c in (C0, C1, C2, C3, C4)}


# ------------------------------------------------------------------------------------------------ validation
def published_runtime_defaults() -> dict:
    """The defaults the frozen runtime actually ships, read from the runtime itself."""
    from nl2sql.consultation.controller import Consultation
    from nl2sql.consultation.progressive import RetrievalBudget
    from nl2sql.knowledge.service import KnowledgeConfig
    from nl2sql.retrieval.context import ContextPolicy
    sig = inspect.signature(Consultation.__init__).parameters
    kc, rb, cp = KnowledgeConfig(), RetrievalBudget(), ContextPolicy()
    return {"deadline_s": sig["deadline_s"].default, "max_calls": sig["max_calls_per_turn"].default, "max_retrievals": sig["max_retrievals"].default,
            "references": kc.references, "executable_reuse": kc.executable, "clause_decomposition": rb.clause_decomposition, "ranker": cp.ranker,
            "context_budget_tokens": cp.budget_tokens, "reference_policy": kc.policy.name, "max_decides": sig["max_decides"].default}


def validate_published_defaults(cfg: SystemConfig = A4) -> dict:
    """A4 must equal the runtime's defaults field by field; raises ConfigError naming every difference."""
    d = published_runtime_defaults()
    bad = [f"{k}: configuration {getattr(cfg, k)!r}, runtime {d[k]!r}" for k in ("deadline_s", "max_calls", "max_retrievals", "references", "executable_reuse",
                                                                                   "clause_decomposition", "ranker", "context_budget_tokens") if getattr(cfg, k) != d[k]]
    if d["reference_policy"] != "release_correction_v1":
        bad.append(f"reference policy {d['reference_policy']!r} is not release_correction_v1")
    if bad:
        raise ConfigError("the configuration is not the published runtime: " + "; ".join(bad))
    return d


def validate_comparability(configs: dict | None = None) -> list[str]:
    """Fields that must be equal in every E11 arm (model limits, retrieval, deadline); the differences must be exactly the declared increments."""
    configs = configs or SYSTEMS
    fixed = ("deadline_s", "max_calls", "max_retrievals", "clause_decomposition", "ranker", "context_budget_tokens", "transport_retries")
    ref = configs["A0"]
    problems = [f"{c.name}.{f} = {getattr(c, f)!r} differs from A0 ({getattr(ref, f)!r})" for c in configs.values() for f in fixed if getattr(c, f) != getattr(ref, f)]
    order = ["A0", "A1", "A2", "A3", "A4"]
    for a, b in zip(order, order[1:]):
        if a in configs and b in configs:
            diff = {k for k, v in configs[b].as_dict().items() if v != configs[a].as_dict()[k]} - {"name", "title"}
            allowed = {"A0->A1": {"static_checks", "repair"}, "A1->A2": {"abstain", "governed"}, "A2->A3": {"typed"}, "A3->A4": {"executable_reuse"}}[f"{a}->{b}"]
            if diff != allowed:
                problems.append(f"{a}->{b} changes {sorted(diff)}; the declared increment changes {sorted(allowed)}")
    return problems


def validate_all() -> dict:
    d = validate_published_defaults()
    problems = validate_comparability()
    if problems:
        raise ConfigError("; ".join(problems))
    return {"published_runtime_defaults": d, "systems": {k: v.digest() for k, v in SYSTEMS.items()}, "retrieval": {k: v.digest() for k, v in RETRIEVAL.items()},
            "graph": {k: v.digest() for k, v in GRAPH.items()}, "consult": {k: v.digest() for k, v in CONSULT.items()}}
