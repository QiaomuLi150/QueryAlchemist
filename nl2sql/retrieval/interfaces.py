"""The contract between retrieval-first context construction (Stage 1) and what consumes it (the consultation controller, the experience cache; Stage 2).

Stage 2 integrates by calling these and nothing else:
  ContextProvider.retrieve(request)   -> ContextPack      the standard path: tables, columns, definitions and join paths for one objective
  ContextProvider.expand(pack, signal)-> ContextPack      progressive retrieval when the pack is insufficient or the conversation needs more ("include:<table>" brings in a table
                                                          already in use, with its connecting tables)
  ContextProvider.reference()         -> ContextPack      the full authorised catalogue as a diagnostic reference or an explicit baseline (never a silent default)
  pack.key_material()                                     what an experience cache must match before it may reuse anything: catalogue, scope, graph and the selected context
A pack records whether a fallback happened and why. Nothing in a pack carries an approval, a result or a credential."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class ContextRequest:
    question: str
    budget_tokens: int | None = None
    mode: str | None = None                  # "retrieval" (standard) | "full" (explicit baseline); None = the service's policy
    must_include: tuple = ()                 # tables the conversation already uses (progressive retrieval across turns)


@dataclass
class ContextPack:
    question: str
    text: str                                # what goes into the model request as the catalogue part
    tables: list                             # selected tables, anchors first
    roles: dict                              # table -> anchor | bridge | neighbour | expanded | full
    columns: dict                            # table -> columns rendered
    join_paths: list                         # exact paths (JoinPath.as_dict) connecting the anchors
    edges: list                              # exact declared foreign keys among the selected tables (Edge.as_dict)
    tokens: int
    budget: int
    sufficient: bool
    insufficiency: list
    mode: str                                # retrieval | full_reference | fallback_full
    fallback: dict                           # {"used": bool, "reason": [...], "full_tokens": int, "fits": bool, "allowed": bool}
    retrieval: dict                          # ranking, anchors, evidence kinds, expansion steps
    catalog_fingerprint: str
    scope_digest: str
    graph_fingerprint: str
    latency_ms: dict = field(default_factory=dict)
    expansions: int = 0
    _state: object = field(default=None, repr=False, compare=False)     # opaque handle used by expand()

    def key_material(self) -> dict:
        """Stable description of what this context was built from; equal material means the same catalogue, authorisation scope, graph and selection."""
        return {"catalog": self.catalog_fingerprint, "scope": self.scope_digest, "graph": self.graph_fingerprint, "tables": sorted(self.tables),
                "columns": {t: sorted(c) for t, c in sorted(self.columns.items())}, "mode": self.mode}

    def fingerprint(self) -> str:
        return hashlib.sha256(json.dumps(self.key_material(), sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]

    def trace(self) -> dict:
        """JSON-serialisable record of the decisions behind this pack (no model-visible text)."""
        return {"mode": self.mode, "tables": self.tables, "roles": self.roles, "tokens": self.tokens, "budget": self.budget, "sufficient": self.sufficient,
                "insufficiency": self.insufficiency, "fallback": self.fallback, "retrieval": self.retrieval, "join_paths": self.join_paths, "latency_ms": self.latency_ms,
                "expansions": self.expansions, "catalog": self.catalog_fingerprint, "scope": self.scope_digest, "graph": self.graph_fingerprint}


class ContextProvider(Protocol):
    def retrieve(self, request: ContextRequest) -> ContextPack: ...
    def expand(self, pack: ContextPack, signal: str = "auto") -> ContextPack: ...
    def reference(self) -> ContextPack: ...
