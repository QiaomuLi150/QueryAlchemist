"""Rendering of a context pack: table introductions, columns with types, keys and documented meanings, stored-value hints, exact foreign keys and join paths.

The renderer is handed to the recovered adaptive context as its `renderer` hook, so the budget enforcement, column reduction and table dropping of that module act on exactly
this text. A column's documented meaning is shown only where the question matched that column (the retrieval is for the objective, not for the whole catalogue)."""
from __future__ import annotations

import re
from typing import Callable

from ..m20.context import _AGG
from .relgraph import RelationalGraph

_SENT = re.compile(r"(?<=[.!?])\s+")


def intro(text: str, sentences: int) -> str:
    return " ".join(_SENT.split((text or "").strip())[:sentences])


def make_renderer(graph: RelationalGraph, question: str, matched: set, *, intro_sentences: int = 2, desc_chars: int = 110, max_paths: int = 6) -> Callable:
    """`matched`: {(table, column)} the question matched (column documentation is shown for these only)."""
    aggregates = bool(_AGG.search(question))

    def render(tabs: list[dict], samples: dict, sel: list[str], roles: dict) -> str:
        ids = [t["table_id"] for t in tabs]
        shown = set(ids)
        lines = []
        for t in tabs:
            tid = t["table_id"]
            fkmap = {}
            for fk in t.get("foreign_keys") or []:
                for c, rc in zip(fk["columns"], fk["references_columns"]):
                    fkmap.setdefault(c, []).append(f"{fk['references_table']}.{rc}" + ("" if fk["references_table"] in shown else " (not in this context)"))
            cols = []
            for c in t["columns"]:
                n = c["name"]
                bit = f"{n} {c.get('data_type', '')}".strip()
                if n in (t.get("primary_key") or []):
                    bit += " PK"
                if n in fkmap:
                    bit += " FK->" + "|".join(fkmap[n])
                if c.get("nullable") is False and n not in (t.get("primary_key") or []):
                    bit += " NOT NULL"
                if (tid, n) in matched and c.get("description"):
                    bit += f" ({c['description'][:desc_chars]})"
                cols.append(bit)
            head = f"TABLE {tid}" + (f" [{t['business_domain']}]" if t.get("business_domain") else "") + f" PK({','.join(t.get('primary_key') or [])})"
            lines.append(head)
            if t.get("introduction"):
                lines.append("  ABOUT: " + intro(t["introduction"], intro_sentences))
            lines.append("  COLUMNS: " + "; ".join(cols))
            sv = "; ".join(f"{c}: {'/'.join(v)}" for c, v in (samples.get(tid) or {}).items())
            if sv:
                lines.append("  VALUES: " + sv)
        edges = graph.edges_among(ids)
        if edges:
            lines.append("JOINS (declared foreign keys among these tables; child -> parent)")
            for e in edges:
                lines.append(f"  {e.constraint}: {e.child}({','.join(e.child_cols)}) -> {e.parent}({','.join(e.parent_cols)}) {e.cardinality}" + ("; parent optional" if e.optional_parent else ""))
        anchors = [t for t in ids if roles.get(t) in ("anchor", "pinned")]
        conn = graph.connect(anchors, within=ids) if len(anchors) > 1 else {"paths": [], "unconnected": []}
        paths = conn["paths"][:max_paths]
        if paths:
            lines.append("PATHS (walk direction, key and to-one/to-many shown)")
            for p in paths:
                steps = " ".join(f"-[{h.edge.constraint}: {h.edge.join_on}; {'to-many' if h.to_many else 'to-one'}]-> {h.to}" for h in p.hops)
                lines.append(f"  {p.source} {steps}")
        if conn.get("unconnected"):
            lines.append("NOT CONNECTED within this context by declared keys: " + ", ".join(conn["unconnected"]))
        if aggregates:
            for note in graph.fanout_notes(paths):
                lines.append("  " + note)
        return "\n".join(lines)

    return render


def render_full(graph: RelationalGraph, tables: list[dict], samples: dict, *, intro_sentences: int = 1) -> str:
    """The whole authorised catalogue in the same format, without column descriptions (diagnostic reference, explicit baseline, controlled fallback)."""
    r = make_renderer(graph, "", set(), intro_sentences=intro_sentences, max_paths=0)
    return r(tables, samples, [t["table_id"] for t in tables], {})
