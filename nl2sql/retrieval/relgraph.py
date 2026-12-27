"""The relationship graph: declared PK/FK constraints as exact edges, with join paths, bridge tables, cardinality and fan-out risk.

Recovered role and shape from the original knowledge graph (`kg.py`, `FastGraphIndex` of M9-P3-PREP: schema-qualified nodes, one edge per foreign key carrying the referencing
and referenced columns, `join_paths` / `bridge_ids` / `unconnected` results). Adapted: the historical code depended on `networkx` and on the old private `nl2sql.retrieval`
configuration; this version has no third-party dependency and works on the catalog dictionaries the engine already produces.

What it guarantees
  * An edge exists only for a declared foreign key. Similar column names never create one.
  * An edge keeps its constraint name, so parallel foreign keys between the same two tables stay distinct, and so do the paths that use them.
  * Every hop says which way it was walked. Child to parent is to-one (at most one parent row); parent to child is to-many unless the child's key columns are the foreign key.
  * Cardinality comes from constraints only: a foreign key whose columns are the child's primary key (or contain a declared unique key) is one-to-one; otherwise many-to-one.
    Whether a parent row has children at all is not a constraint and is never claimed.
  * A path that walks parent to child carries a fan-out risk: aggregating a parent-side measure after that join counts it once per child row.
"""
from __future__ import annotations

import hashlib
import json
from collections import deque
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class Edge:
    constraint: str
    child: str
    child_cols: tuple
    parent: str
    parent_cols: tuple
    cardinality: str                    # "many_to_one" | "one_to_one"
    optional_parent: bool               # every child key column is nullable: a child row may have no parent

    @property
    def join_on(self) -> str:
        return " AND ".join(f"{self.child}.{c} = {self.parent}.{p}" for c, p in zip(self.child_cols, self.parent_cols))

    def as_dict(self) -> dict:
        return {"constraint": self.constraint, "child": self.child, "child_columns": list(self.child_cols), "parent": self.parent, "parent_columns": list(self.parent_cols),
                "direction": "child -> parent", "cardinality": self.cardinality, "optional_parent": self.optional_parent, "join_on": self.join_on}


@dataclass(frozen=True)
class Hop:
    edge: Edge
    frm: str
    to: str

    @property
    def direction(self) -> str:
        return "to_parent" if self.frm == self.edge.child else "to_child"

    @property
    def to_many(self) -> bool:
        """Walking parent -> child can reach several rows per starting row (unless the relationship is one-to-one)."""
        return self.direction == "to_child" and self.edge.cardinality != "one_to_one"

    def as_dict(self) -> dict:
        return {"from": self.frm, "to": self.to, "constraint": self.edge.constraint, "direction": self.direction, "to_many": self.to_many, "join_on": self.edge.join_on}


@dataclass(frozen=True)
class JoinPath:
    source: str
    target: str
    hops: tuple

    @property
    def tables(self) -> list[str]:
        return [self.source] + [h.to for h in self.hops]

    @property
    def n_hops(self) -> int:
        return len(self.hops)

    @property
    def bridge_tables(self) -> list[str]:
        return self.tables[1:-1]

    @property
    def fanout_hops(self) -> list[Hop]:
        return [h for h in self.hops if h.to_many]

    @property
    def fanout_risk(self) -> bool:
        return bool(self.fanout_hops)

    def as_dict(self) -> dict:
        return {"source": self.source, "target": self.target, "tables": self.tables, "n_hops": self.n_hops, "bridge_tables": self.bridge_tables, "fanout_risk": self.fanout_risk,
                "hops": [h.as_dict() for h in self.hops]}


class RelationalGraph:
    def __init__(self, tables: Iterable[dict]):
        self.tables = {t["table_id"]: t for t in tables}
        self.edges: list[Edge] = []
        self.adj: dict[str, list[Hop]] = {t: [] for t in self.tables}
        for tid in sorted(self.tables):
            t = self.tables[tid]
            pk = tuple(t.get("primary_key") or ())
            uniques = [tuple(u) for u in (t.get("unique") or [])] + ([pk] if pk else [])
            nullable = {c["name"]: c.get("nullable") is True for c in t["columns"]}
            for fk in sorted(t.get("foreign_keys") or [], key=lambda f: f.get("constraint_name", "")):
                parent = fk["references_table"]
                if parent not in self.tables:
                    continue                                          # a key into a table outside the scope does not exist for this principal
                cols = tuple(fk["columns"])
                one_one = any(u and set(u) <= set(cols) for u in uniques)
                e = Edge(fk.get("constraint_name") or f"fk_{tid}_{'_'.join(cols)}", tid, cols, parent, tuple(fk["references_columns"]),
                         "one_to_one" if one_one else "many_to_one", bool(cols) and all(nullable.get(c, False) for c in cols))
                self.edges.append(e)
                self.adj[tid].append(Hop(e, tid, parent))
                if parent != tid:
                    self.adj[parent].append(Hop(e, parent, tid))
        for t in self.adj:
            self.adj[t].sort(key=lambda h: (h.to, h.edge.constraint, h.frm != h.edge.child))

    # ------------------------------------------------------------------ structure
    def fingerprint(self) -> str:
        """Identifies the exact set of edges (for caches and traces)."""
        return hashlib.sha256(json.dumps(sorted((e.constraint, e.child, e.child_cols, e.parent, e.parent_cols) for e in self.edges), separators=(",", ":")).encode()).hexdigest()[:16]

    def components(self) -> list[set]:
        seen, out = set(), []
        for t in sorted(self.tables):
            if t in seen:
                continue
            comp, q = {t}, deque([t])
            while q:
                u = q.popleft()
                for h in self.adj[u]:
                    if h.to not in comp:
                        comp.add(h.to); q.append(h.to)
            seen |= comp
            out.append(comp)
        return out

    def edges_among(self, tables: Iterable[str]) -> list[Edge]:
        s = set(tables)
        return [e for e in self.edges if e.child in s and e.parent in s]

    # ------------------------------------------------------------------ paths
    def paths(self, source: str, target: str, max_hops: int = 5, limit: int = 4, within: Iterable[str] | None = None) -> list[JoinPath]:
        """Simple join paths from `source` to `target`, shortest first, at most `limit`. Paths over different parallel foreign keys are different paths. With `within`, only those
        tables may be used (so a path never needs a table the caller did not select). Ties: fewer to-many hops, then constraint names."""
        if source not in self.tables or target not in self.tables:
            return []
        if source == target:
            return [JoinPath(source, target, ())]
        allowed = set(within) | {source, target} if within is not None else None
        found: list[tuple] = []
        q = deque([(source, (), frozenset([source]))])
        best = None
        while q:
            u, hops, seen = q.popleft()
            if best is not None and len(hops) >= best + 1 and len(found) >= limit:
                break
            if len(hops) >= max_hops:
                continue
            for h in self.adj[u]:
                v = h.to
                if v in seen or (allowed is not None and v not in allowed):
                    continue
                nh = hops + (h,)
                if v == target:
                    found.append(nh)
                    best = len(nh) if best is None else min(best, len(nh))
                    continue
                q.append((v, nh, seen | {v}))
        ranked = sorted(found, key=lambda hs: (len(hs), sum(h.to_many for h in hs), [h.edge.constraint for h in hs]))
        return [JoinPath(source, target, hs) for hs in ranked[:limit]]

    def connect(self, anchors: list[str], max_hops: int = 5, within: Iterable[str] | None = None) -> dict:
        """Join the anchors into one connected set with as few extra tables as possible (nearest unconnected anchor first, shortest path from the connected set).
        Returns {"paths": [JoinPath], "bridge_tables": [...], "unconnected": [...]} (the shape the historical join-path index returned)."""
        anchors = [a for a in dict.fromkeys(anchors) if a in self.tables]
        if not anchors:
            return {"paths": [], "bridge_tables": [], "unconnected": []}
        connected, order = {anchors[0]}, [anchors[0]]
        paths: list[JoinPath] = []
        todo = anchors[1:]
        unconnected: list[str] = []
        while todo:
            best = None
            for a in todo:
                for c in sorted(connected):
                    for p in self.paths(c, a, max_hops, 1, within):
                        if best is None or (p.n_hops, p.target) < (best.n_hops, best.target):
                            best = p
            if best is None:
                unconnected, todo = todo, []
                break
            paths.append(best)
            connected |= set(best.tables)
            order += [t for t in best.tables if t not in order]
            todo = [a for a in todo if a not in connected]
        bridges = [t for t in order if t not in anchors]
        return {"paths": paths, "bridge_tables": bridges, "unconnected": unconnected}

    def fanout_notes(self, paths: Iterable[JoinPath]) -> list[str]:
        out = []
        for p in paths:
            for h in p.fanout_hops:
                out.append(f"FAN-OUT {h.frm} 1:N {h.to} (via {h.edge.constraint}): aggregating {h.frm} columns after this join counts each {h.frm} row once per {h.to} row; "
                           f"use COUNT(DISTINCT key) or aggregate {h.to} first")
        return list(dict.fromkeys(out))

    def as_dict(self) -> dict:
        return {"tables": len(self.tables), "edges": len(self.edges), "components": len(self.components()), "fingerprint": self.fingerprint()}
