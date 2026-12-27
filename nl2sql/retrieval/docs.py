"""Catalog documents: the live authorised catalog joined with the documented metadata of the original database, under an explicit authorisation scope.

Three rules decide everything here.
  1. The LIVE catalog is the authority for what exists (tables, columns, types, keys, nullability), exactly as the read-only role sees it. The documented metadata only adds
     words (introductions, business domains, column descriptions) and only for what the live catalog already shows.
  2. Nothing outside the scope appears anywhere: not a table, not a column, not a key, and not a sentence that names a table the principal cannot read (the documented
     description of a foreign-key column names its parent table; when that parent is out of scope the sentence is replaced, not trimmed).
  3. No relationship is inferred. Keys come from declared constraints only; a similar column name never creates one.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Iterable, Mapping

from ..original_db import metadata as META

_TABLE_REF = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)\b")
OUT_OF_SCOPE_NOTE = "Identifier column; the table it refers to is not available to this principal."


@dataclass(frozen=True)
class Scope:
    """What one principal may see. `columns[table]` is the set of column names that may be shown; a table absent from the mapping is not visible at all."""
    columns: Mapping[str, frozenset]
    known_ids: frozenset = frozenset()             # every table id the documentation knows, visible or not (used only to recognise sentences that must be redacted)

    @classmethod
    def from_catalog(cls, tables: Iterable[dict], deny_columns: Iterable[str] = (), known_ids: Iterable[str] = ()) -> "Scope":
        """`tables`: the authorised catalog (engine.tables). `deny_columns`: "schema.table.column" strings hidden even though the table is readable."""
        deny = set(deny_columns)
        cols = {t["table_id"]: frozenset(c["name"] for c in t["columns"] if f"{t['table_id']}.{c['name']}" not in deny) for t in tables}
        return cls(cols, frozenset(known_ids) | frozenset(cols))

    @property
    def tables(self) -> frozenset:
        return frozenset(self.columns)

    def permits(self, table: str, column: str | None = None) -> bool:
        return table in self.columns and (column is None or column in self.columns[table])

    def digest(self) -> str:
        return hashlib.sha256(json.dumps({t: sorted(c) for t, c in sorted(self.columns.items())}, separators=(",", ":")).encode()).hexdigest()[:16]

    def redact(self, text: str, home: str = "") -> str:
        """`text` unchanged when it names no table outside the scope; otherwise a neutral sentence. `home` (the table the text belongs to) is always allowed."""
        for m in _TABLE_REF.finditer(text or ""):
            tid = f"{m.group(1)}.{m.group(2)}"
            if tid in self.known_ids and tid not in self.columns and tid != home:
                return OUT_OF_SCOPE_NOTE
        return text

    def apply(self, tables: Iterable[dict]) -> list[dict]:
        """Copies of the tables restricted to the scope: denied columns removed, and every key or constraint that touches a removed column or table removed with it."""
        out = []
        for t in tables:
            tid = t["table_id"]
            if tid not in self.columns:
                continue
            ok = self.columns[tid]
            tt = copy.deepcopy(t)
            tt["columns"] = [c for c in tt["columns"] if c["name"] in ok]
            tt["primary_key"] = [c for c in tt.get("primary_key") or [] if c in ok]
            tt["foreign_keys"] = [fk for fk in tt.get("foreign_keys") or []
                                  if all(c in ok for c in fk["columns"]) and fk["references_table"] in self.columns
                                  and all(c in self.columns[fk["references_table"]] for c in fk["references_columns"])]
            tt["unique"] = [u for u in tt.get("unique") or [] if all(c in ok for c in u)]
            out.append(tt)
        return out


def read_constraints(dsn: str, tables: Iterable[dict]) -> dict:
    """{table_id: {"not_null": [columns], "unique": [[columns], ...]}} for the given tables, read through the role in `dsn` from the system catalog (no table data)."""
    import psycopg
    from ..qa.config import preflight_timeout_ms, reader_kwargs
    ids = [t["table_id"] for t in tables]
    out = {t: {"not_null": [], "unique": []} for t in ids}
    if not ids:
        return out
    with psycopg.connect(dsn, **reader_kwargs(preflight_timeout_ms())) as con:
        for ns, rel, col in con.execute(
                "SELECT n.nspname, c.relname, a.attname FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE a.attnum>0 AND NOT a.attisdropped AND a.attnotnull AND c.relkind IN ('r','p') AND n.nspname || '.' || c.relname = ANY(%s) ORDER BY 1,2,a.attnum", (ids,)).fetchall():
            out[f"{ns}.{rel}"]["not_null"].append(col)
        for ns, rel, cols in con.execute(
                "SELECT n.nspname, c.relname, array(SELECT a.attname FROM unnest(k.conkey) WITH ORDINALITY u(attnum, ord) JOIN pg_attribute a ON a.attrelid=k.conrelid AND a.attnum=u.attnum ORDER BY u.ord) "
                "FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE k.contype IN ('p','u') AND n.nspname || '.' || c.relname = ANY(%s) ORDER BY 1,2,k.conname", (ids,)).fetchall():
            out[f"{ns}.{rel}"]["unique"].append(list(cols))
    return out


@dataclass
class CatalogDocs:
    """The documented metadata of the original database, to be attached to a live catalog."""
    tables: dict = field(default_factory=dict)         # table_id -> {introduction, business_domain, columns: {name: {description, nullable}}}

    @classmethod
    def from_metadata(cls, meta: dict | None = None) -> "CatalogDocs":
        meta = meta or META.load()
        return cls({t["table_id"]: {"introduction": t.get("introduction", ""), "business_domain": t.get("business_domain", ""),
                                    "columns": {c["name"]: {"description": c.get("description", ""), "nullable": bool(c.get("nullable", True))} for c in t["columns"]}}
                    for t in meta["tables"]})

    @property
    def known_ids(self) -> frozenset:
        return frozenset(self.tables)

    def scope_for(self, live_tables: Iterable[dict], deny_columns: Iterable[str] = ()) -> Scope:
        return Scope.from_catalog(live_tables, deny_columns, self.known_ids)

    def attach(self, live_tables: Iterable[dict], scope: Scope | None = None, constraints: Mapping | None = None) -> list[dict]:
        """The live tables inside `scope`, each with its documented introduction, business domain, column descriptions (redacted where they name an out-of-scope table)
        and, when `constraints` is given, live nullability and unique keys. Tables the documentation does not know get no text; they are never dropped for that."""
        live = list(live_tables)
        scope = scope or self.scope_for(live)
        out = []
        for t in scope.apply(live):
            tid = t["table_id"]
            d = self.tables.get(tid) or {}
            cons = (constraints or {}).get(tid)
            t["introduction"] = scope.redact(d.get("introduction", ""), tid)
            t["business_domain"] = d.get("business_domain", "")
            nn = set(cons["not_null"]) if cons else None
            for c in t["columns"]:
                doc = (d.get("columns") or {}).get(c["name"]) or {}
                c["description"] = scope.redact(doc.get("description", ""), tid)
                if nn is not None:                                  # live nullability when the caller could read it; otherwise the documented flag
                    c["nullable"] = c["name"] not in nn
                elif "nullable" in doc:
                    c["nullable"] = doc["nullable"]
            if cons:
                t["unique"] = [u for u in cons["unique"] if all(x in scope.columns[tid] for x in u)]
            out.append(t)
        return out
