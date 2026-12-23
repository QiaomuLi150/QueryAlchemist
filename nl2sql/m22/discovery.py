"""Data discovery for the consultant: authorized catalog + semantic metadata, schema retrieval (BM25), relationship graph (declared FKs)
and database statistics.

Nothing here reads source data on behalf of a request before it is approved: table sizes and column statistics come from PostgreSQL's
catalog (estimates), and a population filter is checked by planning it. The stored-value lists are read when the consultant starts and
again if access changes, independently of any request. Exact counts are computed after approval, through the M21 ProbeExecutor, under the
approval's grant. Probe results are facts written by code; the model can cite them but never creates them."""
from __future__ import annotations

import re

import psycopg

from ..diag import arms as A
from ..qa import authorization as AUTH
from ..qa.config import reader_kwargs
from ..qa.engine import ProbeExecutor, sample_values
from . import context as CX
from .data import semantics

NUMERIC = ("integer", "bigint", "smallint", "double precision", "numeric", "real")


class Discovery:
    def __init__(self, engine):
        self.engine = engine
        self.sem = semantics()
        self.evidence: list[dict] = []
        self._profiles: dict[str, dict] = {}
        self._facts: dict | None = None
        self._fp = None
        self._values: dict = {}                       # exact stored values of low-cardinality columns (catalog discovery); empty until a sync has fully succeeded
        self.seen: set[str] = set()                   # M24-Q: every relation and column any catalog of this consultation has held (CX.permits `known`)
        self._synced_once = False
        self._tables_cache = None                     # V1.1 / C1: (engine.tables list, its length, {table_id: table}); see `tables`
        self.sync()

    # ------------------------------------------------------------------ catalog
    def sync(self) -> bool:
        """Re-read the authorized catalog; on any change (DDL or privileges) drop every cached fact. Returns True when it changed.

        M25 (P2): all or nothing. The new fingerprint becomes current only after the catalog, its samples and the value dictionary have ALL been read. When any
        read fails (a timeout after the catalog was read), every cache that was built under the earlier catalog is dropped and no fingerprint is current: the next
        call reads everything again instead of finding an "unchanged" fingerprint over a dictionary of the previous catalog. Nothing is served meanwhile (the
        consultation refuses every step while the context cannot be read)."""
        try:
            fp = self.engine.schema_fingerprint()
        except BaseException:                      # V1.1: the access context cannot be read (a lock, a failing policy): nothing read before may be served meanwhile, so it is forgotten, not kept stale
            self._fp, self._facts, self._profiles, self._values = None, None, {}, {}
            self._tables_cache = None
            self.engine.clear_catalog()
            raise
        if fp == self._fp and self.engine._fp == fp:
            return False
        changed = self._synced_once
        try:
            self.engine.refresh()
            values = sample_values(self.engine.dsn, self.engine.tables, max_distinct=60)       # the value dictionary is catalog discovery: built now, never in response to a question
        except BaseException:
            self._fp, self._facts, self._profiles, self._values = None, None, {}, {}
            raise
        self._fp, self._facts, self._profiles, self._values = self.engine._fp, None, {}, values     # the catalog actually loaded (the engine's), committed with its dictionary
        self._synced_once = True
        self.seen |= {t["table_id"] for t in self.engine.tables} | {f"{t['table_id']}.{c['name']}" for t in self.engine.tables for c in t["columns"]}
        return changed

    @property
    def fingerprint(self) -> str:
        """The authorized catalog as read by the last sync() (M24-Q-R1: part of the consultation's authorization context)."""
        return self._fp

    @property
    def tables(self) -> dict[str, dict]:
        """{table_id: table} of the authorized catalog as the engine holds it now (V1.1 / C1). The dict is built once per `engine.tables` list object: the
        engine replaces that list on every refresh (never edits it in place), so a refresh, a revocation or a failed refresh is reflected on the next read.
        The key is the list itself (kept referenced, so its identity cannot be reused) and its length. Callers read the mapping; none writes to it."""
        t = self.engine.tables
        c = self._tables_cache
        if c is None or c[0] is not t or c[1] != len(t):
            c = self._tables_cache = (t, len(t), {x["table_id"]: x for x in t})
        return c[2]

    def columns(self, table: str) -> dict[str, str]:
        t = self.tables.get(table)
        return {c["name"]: c["data_type"] for c in t["columns"]} if t else {}

    def has(self, ref: str) -> bool:
        """`schema.table.column` exists in the authorized catalog."""
        table, _, col = ref.rpartition(".")
        return col in self.columns(table)

    def meta(self, table: str) -> dict:
        return self.sem["tables"].get(table) or self.sem.get("views", {}).get(table, {})

    # ------------------------------------------------------------------ metadata the principal may see (M24-Q, P0-A)
    def scope(self) -> CX.Scope:
        """What this principal may read, from the authorized catalog as it is now. Every piece of documented metadata that reaches a model request passes
        CX.permits against it; nothing here is cached, so a revocation or another principal's engine is reflected on the next request."""
        return CX.Scope({t: set(self.columns(t)) for t in self.tables})

    def documented(self, table: str, field: str, default: str = "", scope: CX.Scope | None = None) -> str:
        """A table's documented title or grain, or `default` when it names anything outside the principal's scope."""
        text = self.meta(table).get(field, default)
        return text if CX.permits(scope or self.scope(), text, table) else default

    def described(self, table: str, scope: CX.Scope | None = None) -> dict[str, str]:
        """{column: documented description} of the table's authorized columns, without descriptions that name anything outside the scope."""
        sc = scope or self.scope()
        desc = self.meta(table).get("columns", {})
        return {c: desc[c] for c in self.columns(table) if c in desc and CX.permits(sc, desc[c], table)}

    def notes(self, table: str, scope: CX.Scope | None = None) -> list[str]:
        """The table's documented notes the principal's scope permits."""
        sc = scope or self.scope()
        return [n for n in self.meta(table).get("notes", []) if CX.permits(sc, n, table)]

    def global_notes(self, scope: CX.Scope | None = None) -> list[str]:
        sc = scope or self.scope()
        return [n for n in self.sem["global_notes"] if CX.permits(sc, n)]

    def search(self, text: str) -> list[str]:
        """Schema retrieval: tables ranked by BM25 over names, columns and semantic descriptions."""
        docs, sc = [], self.scope()
        for tid, t in self.tables.items():
            extra = " ".join([self.documented(tid, "title", scope=sc), self.documented(tid, "grain", scope=sc), *self.described(tid, sc).values()])
            docs.append({"table_id": tid, "columns": t["columns"] + [{"name": extra, "data_type": "text"}], "foreign_keys": t["foreign_keys"], "primary_key": t["primary_key"]})
        return [tid for tid, _ in A.bm25_rank(text, docs, {})]

    def relationships(self, scope: CX.Scope | None = None) -> list[str]:
        """The relationship graph: declared foreign keys between authorized tables (all child -> parent, many-to-one), and the documented joins of
        authorized views that the principal's scope permits (a join to a relation the principal cannot read is left out)."""
        out, sc = [], scope or self.scope()
        for tid, t in sorted(self.tables.items()):
            for fk in t["foreign_keys"]:
                out.append(f"{tid}.{','.join(fk['columns'])} -> {fk['references_table']}.{','.join(fk['references_columns'])} (many-to-one)")
        for tid, m in sorted(self.sem.get("views", {}).items()):          # views have no declared keys; these joins are documented
            if tid in self.tables:
                out += [f"{tid}.{j}" for j in m.get("joins", []) if CX.permits(sc, j, tid)]
        return out

    def _catalog(self, sql: str, params=()):
        with psycopg.connect(self.engine.dsn, **reader_kwargs(5000)) as c:
            return c.execute(sql, params).fetchall()

    def facts(self) -> dict:
        """Approximate table sizes from the database's own statistics (pg_class); no table is read."""
        if self._facts is not None:
            return self._facts
        sizes = {f"{n}.{r}": int(t) for n, r, t in self._catalog(
            "SELECT n.nspname, c.relname, c.reltuples FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind = 'r'")
            if f"{n}.{r}" in self.tables and t >= 0}
        base = self.sem["base_entity"]["table"]
        out: dict = {"tables": {t: {"rows": n} for t, n in sizes.items() if t != base}}
        if base in sizes:
            out["applicants"] = sizes[base]
        self._facts = out
        return out

    def profile(self, ref: str) -> dict:
        """What the database's statistics say about one authorized column (estimates). Exact figures need an approved query."""
        if ref in self._profiles:
            return self._profiles[ref]
        if not self.has(ref):
            return {"column": ref, "error": "no such column in the authorized data"}
        table, _, col = ref.rpartition(".")
        schema, _, name = table.partition(".")
        stats = self._catalog("SELECT null_frac, n_distinct FROM pg_stats WHERE schemaname = %s AND tablename = %s AND attname = %s", (schema, name, col))
        p: dict = {"column": ref, "note": "estimates from database statistics; exact figures need an approved query"}
        if stats:
            null_frac, distinct = stats[0]
            p["non_null_pct_estimate"] = round(100 * (1 - null_frac), 1)
            if distinct > 0:
                p["distinct_estimate"] = int(distinct)
        values = self._values.get(table, {}).get(col)
        if values:
            p["stored_values"] = values[:20]
        self._profiles[ref] = p
        return p

    def check_filter(self, predicate: str, table: str = "hc.application") -> str | None:
        """None when the database can plan this filter over the table (nothing is executed), else why not."""
        where = f" WHERE {predicate}" if predicate.strip() else ""
        return self.engine.validate_sql(f"SELECT 1 FROM {table}{where}")

    # ------------------------------------------------------------------ exact figures: only under an approval's grant
    def _probe(self, sql: str, family: str):
        """One verification read of the named family (authorization.FAMILIES), admitted by the gateway only if the current grant permits that family."""
        rec: dict = {}
        px = ProbeExecutor(self.engine, rec.update, budget=1, timeout_ms=30000, family=family)
        cols, rows = px(sql)
        self.evidence.append({"id": f"E{len(self.evidence) + 1}", "sql": sql, "ms": rec.get("ms", 0)})
        return cols, rows

    def count_population(self, predicate: str, table: str = "hc.application") -> int:
        """Rows of `table` satisfying a predicate. Reads data: refused without a grant."""
        where = f" WHERE {predicate}" if predicate.strip() else ""
        _, r = self._probe(f"SELECT count(*) FROM {table}{where}", AUTH.COVERAGE)
        return r[0][0]

    # ------------------------------------------------------------------ prompt text
    def catalog_text(self, objective: str, compact: bool = False) -> str:
        """The catalog for the consultant. `compact` (a prompt near the model's window): full notes only for the two most relevant tables, no example plans."""
        ranked = self.search(objective) if objective else sorted(self.tables)
        facts = self.facts()
        sc = self.scope()
        lines = [f"DATASET: {self.sem['dataset']}"]
        lines += [f"- {n}" for n in self.global_notes(sc)]
        if "applicants" in facts:
            lines.append(f"SIZE (database statistics, approximate): about {facts['applicants']} applicants")
        lines.append("TABLES (most relevant to the objective first):")
        for rank, tid in enumerate(ranked):
            m = self.meta(tid)
            f = facts["tables"].get(tid)
            cov = ""
            if f:
                cov = f" | about {f['rows']} rows"
            lines.append(f"## {tid}: {self.documented(tid, 'title', scope=sc)} | grain: {self.documented(tid, 'grain', 'undocumented', sc)}{cov}")
            desc = self.described(tid, sc)
            lines.append("  " + "; ".join(f"{c} ({desc.get(c, 'undocumented')})" for c in self.columns(tid)))
            notes = CX.table_notes(m, sc, tid, full=rank < (2 if compact else 5))                      # M24: key, notes, snapshot stocks/flows, past-due rule, time anchors
            if notes:
                lines.append("  NOTES: " + " | ".join(notes))
        lines.append("RELATIONSHIPS (declared foreign keys):")
        lines += [f"- {r}" for r in self.relationships(sc)]
        lines.append(CX.render(sc, examples=not compact))
        return "\n".join(lines)

    def definitions(self, question: str, k: int = 3) -> str:
        """Business meaning of the columns of the tables most relevant to a question, for the SQL engine (which otherwise sees only names and types)."""
        top = ["hc.application"] if "hc.application" in self.tables else []
        top += [t for t in self.search(question) if t not in top][: k - 1]
        sc = self.scope()
        lines = self.global_notes(sc)
        for t in top:
            desc = self.described(t, sc)
            lines += [f"{t}.{c}: {d}" for c, d in self.meta(t).get("columns", {}).items() if c in desc]
        return "\n".join(lines)

    def value_matches(self, text: str, limit: int = 8) -> list[str]:
        """Stored values that appear in the user's words ("drivers" -> occupation_type = 'Drivers'), so a long value list cannot be misread."""
        self.values_text()
        low, out = text.lower(), []
        for t, cols in self._values.items():
            for c, values in cols.items():
                for v in values:
                    stem = v.lower().rstrip("s")
                    if len(stem) >= 4 and re.search(rf"(?<![a-z]){re.escape(stem)}s?(?![a-z])", low):
                        out.append(f"{t}.{c} = '{v}'")
        return out[:limit]

    def values_text(self) -> str:
        """Exact stored values of low-cardinality text columns (so filters use real literals). Longer lists than the SQL engine samples,
        because the consultant has to map words like "drivers" to a stored value when it writes a population filter."""
        return "\n".join(f"{t}.{c}: {v}" for t, cols in self._values.items() for c, v in cols.items())


def _num(x):
    if x is None:
        return None
    x = float(x)
    return int(x) if x.is_integer() else round(x, 4)
