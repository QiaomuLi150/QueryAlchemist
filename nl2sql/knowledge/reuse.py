"""Executable reuse of an independently verified template (L1 exact, L2 parameterised).

A template is offered only when ALL of these hold; each failure is recorded as a reason (a near miss is a MISS, never a guess):
  1. wording     the analyst's question matches the template's wording as a whole (exact: every value as verified; parameterised: only the typed slots differ)
  2. parameters  every captured value parses to its slot's type, lies in the slot's verified domain (a numeric slot keeps its verified sign unless its column holds negative values;
                 a category value must exist in the column's stored values), and the bound statement differs from the verified one only in the slots' literal nodes (AST check);
                 repeated occurrences are bound only when they are the same established parameter (same column, operator and value)
  3. authority   every table is readable and every column permitted for THIS principal now
  4. versions    the schema digest (named columns, types, keys, declared foreign keys) and the documentation digest of every table the template relies on equal the verified ones
Passing these makes the statement a CANDIDATE. The controller then re-runs its static checks and the gateway dry run, asks for a NEW approval, executes under the current grant and verifies
the result again: no approval and no row from an earlier run is ever reused."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..experience import xparam as XP
from .repository import KnowledgeRepository, docs_digest, table_digest


def norm(q: str) -> str:
    return re.sub(r"\s+", " ", q.strip())


@dataclass
class ReuseDecision:
    level: str = ""                         # "L1" | "L2" | "" (miss)
    entry_id: str = ""
    sql: str = ""
    values: dict = field(default_factory=dict)
    reasons: list = field(default_factory=list)
    candidates: int = 0

    @property
    def hit(self) -> bool:
        return bool(self.level)

    def as_dict(self) -> dict:
        return {"level": self.level, "entry": self.entry_id, "values": {k: str(v[1]) for k, v in self.values.items()}, "reasons": self.reasons[:6], "candidates": self.candidates}


class ExecutableReuse:
    def __init__(self, repo: KnowledgeRepository):
        self.templates = repo.templates()

    def match(self, question: str, *, scope, meta: dict, docs, samples: dict | None = None) -> ReuseDecision:
        q = norm(question)
        out = ReuseDecision()
        found = []
        for e in self.templates:
            ex = e["executable"]
            tpl = ex.get("template")
            if norm(ex["orig_request"]) == q:
                found.append((e, "L1", {}))
                continue
            if tpl:
                vals = XP.match(tpl, q)
                if vals is not None:
                    found.append((e, "L1" if XP.unchanged(tpl, vals) else "L2", vals))
        out.candidates = len(found)
        if not found:
            out.reasons.append("no verified template matches this wording as a whole")
            return out
        good = []
        for e, level, vals in found:
            why = self._admissible(e, level, vals, scope, meta, docs, samples or {})
            if why:
                out.reasons.append(f"{e['id']}: {why}")
                continue
            try:
                sql = e["executable"]["sql"] if level == "L1" else XP.bind(e["executable"]["sql"], e["executable"]["template"], vals)
            except ValueError as ex_:
                out.reasons.append(f"{e['id']}: binding refused ({ex_})")
                continue
            good.append((e, level, vals, sql))
        if not good:
            return out
        if len({g[3] for g in good}) > 1:
            out.reasons.append("ambiguous: several verified templates match this wording and bind to different statements")
            return out
        e, level, vals, sql = good[0]
        out.level, out.entry_id, out.sql, out.values = level, e["id"], sql, vals
        return out

    @staticmethod
    def _admissible(e: dict, level: str, vals: dict, scope, meta: dict, docs, samples: dict) -> str:
        ex = e["executable"]
        for t in ex["tables"]:
            if t not in scope.columns:
                return f"table {t} is not available to you"
            gone = [c for c in ex["columns"].get(t, []) if c not in scope.columns[t]]
            if gone:
                return f"column(s) {', '.join(t + '.' + c for c in gone)} are not available to you"
        for t in ex["tables"]:
            keyed = ex["key_columns"][t]
            if any(c not in scope.columns[t] for c in keyed):
                return f"the key columns of {t} are not available to you"
            m = meta.get(t)
            if m is None or table_digest(m, keyed) != ex["schema_digests"].get(t):
                return f"the schema of {t} changed since the template was verified"
            d = (docs.tables.get(t) if hasattr(docs, "tables") else None) or {}
            if docs_digest(d, keyed) != ex["docs_digests"].get(t):
                return f"the documented meaning of {t} changed since the template was verified"
        tpl = ex.get("template")
        if level == "L2":
            for p in tpl["params"]:
                if p.get("kind") == "string":
                    t, _, col = (p.get("column") or "").rpartition(".")
                    if str(vals[p["name"]][0]) not in set((samples.get(t) or {}).get(col, [])):
                        return f"the value {vals[p['name']][1]!r} is not one of the stored values of {p.get('column')}"
        return ""
