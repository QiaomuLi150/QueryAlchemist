"""One canonical, typed Analytical IR (flag m15ir).

The IR is *derived* from the existing approval-bound plan fields (analytical_constraints, selected_tables,
join_paths, authorized_columns, schema_sha, unverified_essential). It is not a competing source of truth:
the plan stays authoritative; the analyst card, the compiler and the clarification question are all rendered
from the same IR object, and the IR digest changes whenever any bound plan field changes, so an approval
bound to an older plan_id cannot execute a revised IR.

Compiler scope (conservative; everything else returns (None, reason) and the generative path is used):
  listing/projection with a mandatory LIMIT, eq/ne/range/null filters, count(*)/count/count_distinct/sum/avg/
  min/max, grouping, ORDER BY + LIMIT, ISO date/timestamp boundaries, ONE declared-key many-to-one hop whose
  target side is the declared primary key (no fan-out), and entity-level deduplication via DISTINCT ON.
Not compiled: ratios/denominators, compositional metrics, IN-lists, OR, multi-hop joins, window functions.

Literals: the executor has no bind-parameter channel (the approved SQL text is the executed artifact), so
literals are rendered by one typed function: numbers/bools by type, dates by strict ISO pattern with an explicit
cast, strings only if they match a conservative character class (else not compiled). Identifiers must match the
authorized catalogue and a lower-snake pattern; they are never taken from free text.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

VERSION = "m15-ir-1"
_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TS = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}$")
_SAFE_STR = re.compile(r"^[A-Za-z0-9 _.\-/:&]{0,80}$")
_OPS = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
_AGG = {"sum": "SUM({})", "avg": "AVG({})", "min": "MIN({})", "max": "MAX({})", "count": "COUNT({})",
        "count_distinct": "COUNT(DISTINCT {})"}
MAX_LIST_ROWS = 1000

Source = Literal["user", "schema", "semantic", "assumption"]


class Filter(BaseModel):
    column: str
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "is_null", "not_null"]
    value: str | int | float | bool | None = None
    source: Source = "user"


class Measure(BaseModel):
    op: Literal["count_rows", "count", "count_distinct", "sum", "avg", "min", "max"]
    column: str | None = None
    source: Source = "user"


class Relationship(BaseModel):
    from_table: str
    to_table: str
    key_pairs: list[tuple[str, str]]           # (from_column, to_column)
    to_primary_key: list[str]                  # declared PK of to_table, from catalogue evidence


class Dedup(BaseModel):
    keys: list[str]
    order: list[str]
    descending: bool


class Order(BaseModel):
    key: str                                   # a column id or a measure alias
    descending: bool = False


class AnalyticalIR(BaseModel):
    version: str = VERSION
    objective: str = ""
    entity: str | None = None
    entity_key: list[str] = []
    base_table: str | None = None
    measures: list[Measure] = []
    filters: list[Filter] = []
    dimensions: list[str] = []
    projection: list[str] = []
    relationships: list[Relationship] = []
    deduplicate: Dedup | None = None
    order: list[Order] = []
    limit: int | None = None
    unresolved: list[str] = []
    assumptions: list[str] = []
    unsupported: list[str] = []
    provenance: dict[str, str] = {}            # column id -> evidence ("authorized:<table>")
    authorization_revision: str = ""

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(self.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()

    def temporal(self) -> list[Filter]:
        return [f for f in self.filters if isinstance(f.value, str) and (_DATE.match(f.value) or _TS.match(f.value))]


def _cols(ir: AnalyticalIR) -> set[str]:
    ids = {f.column for f in ir.filters} | {m.column for m in ir.measures if m.column} | set(ir.dimensions) | set(ir.projection)
    if ir.deduplicate:
        ids |= set(ir.deduplicate.keys) | set(ir.deduplicate.order)
    ids |= {o.key for o in ir.order if "." in o.key}
    return ids


# ------------------------------------------------------------------ derivation from the approval-bound plan
def from_plan(plan: dict, catalogue: dict | None = None) -> AnalyticalIR:
    """Derive the IR from existing plan fields. `catalogue` (table_id -> {primary_key, foreign_keys}) supplies
    declared keys; without it no relationship is considered safe and joins are left to the generative path."""
    c = plan.get("analytical_constraints") or {}
    catalogue = catalogue or {}
    tables = list(plan.get("selected_tables") or [])
    contract = plan.get("contract") or {}
    ir = AnalyticalIR(objective=plan.get("objective", ""), entity=contract.get("counted_entity") or None,
                      authorization_revision=str(plan.get("schema_sha", "")),
                      unresolved=list(plan.get("unverified_essential") or []) + list(plan.get("open_questions") or []))
    ext = plan.get("m15_ir_extensions") or {}                # projection/order/limit supplied by the planner (P3)
    ir.projection = list(ext.get("projection") or [])
    ir.order = [Order(**o) for o in ext.get("order") or []]
    ir.limit = ext.get("limit")
    if not c and not ir.projection:
        ir.unsupported.append("no typed analytical constraints")
        return ir
    pk_of = lambda t: list((catalogue.get(t) or {}).get("primary_key") or [])
    for p in c.get("filters", []):
        ir.filters.append(Filter(column=p["column"], op=p["operation"], value=p.get("value"),
                                 source=p.get("source", "user")))
    measure_tables = {m["column"].rpartition(".")[0] for m in c.get("measures", [])}
    for m in c.get("measures", []):
        op, col = m["operation"], m["column"]
        table, _, name = col.rpartition(".")
        if op == "count" and name in pk_of(table) and len(measure_tables) == 1:
            ir.measures.append(Measure(op="count_rows"))     # PK is NOT NULL: count(pk) == count(*)
        else:
            ir.measures.append(Measure(op=op, column=col))
            if op == "count":
                ir.assumptions.append(f"counts rows where {col} is not null")
            if op in ("sum", "avg", "min", "max"):
                ir.assumptions.append(f"{op} ignores null {col}")
    ir.dimensions = list(c.get("group_by", []))
    if c.get("deduplicate"):
        d = c["deduplicate"]
        ir.deduplicate = Dedup(keys=d["keys"], order=d["order"], descending=d["descending"])
    used = sorted({i.rpartition(".")[0] for i in _cols(ir)})
    ir.base_table = (sorted(measure_tables)[0] if len(measure_tables) == 1 else
                     (used[0] if len(used) == 1 else (tables[0] if tables else None)))
    if len(measure_tables) > 1:
        ir.unsupported.append("measures span several tables")
    if ir.base_table:
        ir.entity_key = pk_of(ir.base_table)               # declared primary key of the base table
    for jp in plan.get("join_paths") or []:
        for r in jp.get("relationships", []):
            frm, to = r["from_table"], r["to_table"]
            pairs = [(x["from_column"], x["to_column"]) if isinstance(x, dict) else tuple(x)
                     for x in r.get("key_pairs") or []] or [(r["from_key"], r["to_key"])]
            ir.relationships.append(Relationship(from_table=frm, to_table=to, key_pairs=pairs, to_primary_key=pk_of(to)))
    # The approved meaning also lives in the contract / semantic snapshot / output spec. Anything there that the
    # typed fields do not carry must block deterministic compilation (generation keeps it), never be dropped.
    from .m15qualify import assess
    q = assess(plan)
    ir.unsupported += q["withdraw"]
    ir.unresolved += q["ask"]
    ir.unresolved += [f"contract: {u}" for u in contract.get("unresolved") or []]
    for r in contract.get("relationship_conditions") or []:
        ir.unsupported.append(f"{r.get('kind')} {r.get('related_entity')} has no typed representation")
    if contract.get("temporal_requirements") and not ir.temporal():
        ir.unsupported.append("temporal requirement without a typed date filter: " + "; ".join(contract["temporal_requirements"]))
    grain = contract.get("output_grain")
    if (grain == "single_row" and ir.dimensions) or (grain == "one_row_per_group" and ir.measures and not ir.dimensions):
        ir.unresolved.append(f"contract grain {grain} disagrees with the typed calculation")
    if contract.get("task_type") == "list_entities" and ir.measures:
        ir.unresolved.append("a listing was requested but the typed calculation aggregates")
    if contract.get("task_type") == "rank_top" and not (ir.order and ir.limit):
        ir.unsupported.append("ranking without typed order and limit")
    for f in ir.filters:
        if f.op in ("is_null", "not_null") and f.value is not None:
            ir.unsupported.append(f"null predicate on {f.column} carries an operand")
    auth = plan.get("authorized_columns") or {}
    for i in sorted(_cols(ir)):
        t, _, n = i.rpartition(".")
        if n in set(auth.get(t, [])):
            ir.provenance[i] = f"authorized:{t}"
    return ir


# ------------------------------------------------------------------ validation (required behaviour)
def problems(ir: AnalyticalIR, authorized: dict[str, list[str]] | None = None) -> list[str]:
    out = []
    for i in sorted(_cols(ir)):
        t, _, n = i.rpartition(".")
        if not t or (authorized is not None and n not in set(authorized.get(t, []))) or (authorized is None and i not in ir.provenance):
            out.append(f"unauthorized_or_unevidenced:{i}")
    eqs: dict[str, set] = {}
    for f in ir.filters:
        if f.op == "eq":
            eqs.setdefault(f.column, set()).add(json.dumps(f.value))
    out += [f"conflicting_definition:{c}" for c, v in sorted(eqs.items()) if len(v) > 1]
    lo = {f.column: f.value for f in ir.filters if f.op in ("gt", "gte") and f.value is not None}
    hi = {f.column: f.value for f in ir.filters if f.op in ("lt", "lte") and f.value is not None}
    for col in set(lo) & set(hi):
        try:
            if lo[col] > hi[col]:
                out.append(f"empty_range:{col}")
        except TypeError:
            out.append(f"mixed_range_types:{col}")
    out += [f"unresolved:{u}" for u in ir.unresolved]
    out += [f"unsupported:{u}" for u in ir.unsupported]
    return out


def clarification(ir: AnalyticalIR, authorized: dict | None = None) -> str | None:
    """Exactly one focused question derived from the first blocking typed problem (no model call)."""
    for p in problems(ir, authorized):
        kind, _, detail = p.partition(":")
        if kind == "conflicting_definition":
            return f"{detail} is filtered to more than one value. Which single value should define the population?"
        if kind == "empty_range":
            return f"The range on {detail} is empty (lower bound above upper bound). What range did you intend?"
        if kind == "unresolved":
            return f"Before computing this I need one definition: {detail}. How should it be defined?"
        if kind == "unauthorized_or_unevidenced":
            return f"{detail} is not available to you in the authorized data. Which available field should be used instead?"
    return None


# ------------------------------------------------------------------ analyst card rendered from the same IR
def card(ir: AnalyticalIR, sql: str | None) -> str:
    L = [f"**Plan** (IR {ir.digest()[:12]}, data revision {ir.authorization_revision[:12] or 'unknown'})"]
    if ir.measures:
        L.append("Compute: " + ", ".join("count(*)" if m.op == "count_rows" else f"{m.op}({m.column})" for m in ir.measures))
    if ir.projection:
        L.append("List: " + ", ".join(ir.projection) + f" (at most {ir.limit} rows)")
    if ir.filters:
        L.append("Where: " + " AND ".join(f"{f.column} {f.op}" + (f" {f.value!r}" if f.value is not None else "")
                                           + ("" if f.source == "user" else f" [{f.source}]") for f in ir.filters))
    if ir.dimensions:
        L.append("By: " + ", ".join(ir.dimensions))
    if ir.deduplicate:
        L.append("One row per " + ", ".join(ir.deduplicate.keys) + " (latest by " + ", ".join(ir.deduplicate.order) + ")"
                 if ir.deduplicate.descending else "One row per " + ", ".join(ir.deduplicate.keys))
    if ir.relationships:
        L.append("Via: " + "; ".join(f"{r.from_table} -> {r.to_table}" for r in ir.relationships))
    if ir.order:
        L.append("Order: " + ", ".join(o.key + (" desc" if o.descending else "") for o in ir.order) + (f", top {ir.limit}" if ir.limit else ""))
    for a in ir.assumptions:
        L.append(f"Assumption: {a}")
    blockers = problems(ir)
    if blockers:
        L.append("Not executable yet: " + "; ".join(blockers[:3]))
    L.append("Execution: " + ("deterministic SQL from this plan" if sql else "model-generated SQL, validated against this plan"))
    L.append("Approve executes exactly this plan; any revision requires a new approval.")
    return "\n".join(L)


# ------------------------------------------------------------------ conservative compiler
def _lit(v) -> str:
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            raise ValueError("non-finite")
        return repr(v)
    if isinstance(v, str):
        if _DATE.match(v):
            date.fromisoformat(v)                                  # raises ValueError on impossible dates
            return f"DATE '{v}'"
        if _TS.match(v):
            datetime.fromisoformat(v)
            return f"TIMESTAMP '{v.replace('T', ' ')}'"
        if _SAFE_STR.match(v):
            return "'" + v + "'"
    raise ValueError("literal")


def _ok_ident(i: str) -> bool:
    parts = i.split(".")
    return len(parts) == 3 and all(_IDENT.match(p) for p in parts)


def compile_ir(ir: AnalyticalIR, authorized: dict[str, list[str]] | None = None) -> tuple[str | None, str]:
    blockers = problems(ir, authorized)
    if blockers:
        return None, blockers[0].split(":")[0]
    if not ir.base_table or not ir.measures and not ir.projection:
        return None, "no_operation"
    if ir.measures and ir.projection:
        return None, "mixed_listing_and_aggregate"
    ids = _cols(ir)
    if not all(_ok_ident(i) for i in ids) or not all(_IDENT.match(x) for x in ir.base_table.split(".")):
        return None, "identifier_shape"
    tables = {i.rpartition(".")[0] for i in ids}
    alias = {ir.base_table: "t"}
    join = ""
    if tables - {ir.base_table}:
        others = tables - {ir.base_table}
        if len(others) != 1 or len(ir.relationships) != 1:
            return None, "join_shape"
        r, other = ir.relationships[0], next(iter(others))
        if {r.from_table, r.to_table} != {ir.base_table, other}:
            return None, "join_not_declared"
        if r.from_table != ir.base_table:
            return None, "join_fans_out"                      # base must be the many side
        if not r.to_primary_key or sorted(t for _, t in r.key_pairs) != sorted(r.to_primary_key):
            return None, "join_target_not_primary_key"
        if any(m.column and m.column.rpartition(".")[0] == other for m in ir.measures):
            return None, "measure_on_one_side"
        if not all(_IDENT.match(a) and _IDENT.match(b) for a, b in r.key_pairs):
            return None, "identifier_shape"
        alias[other] = "j"
        on = " AND ".join(f"t.{a} = j.{b}" for a, b in r.key_pairs)
        join = f" JOIN {other} AS j ON {on}"
    elif ir.relationships:
        return None, "unused_relationship"
    col = lambda i: alias[i.rpartition(".")[0]] + "." + i.rpartition(".")[2]
    where = []
    try:
        for f in ir.filters:
            if f.op in ("is_null", "not_null") and f.value is not None:
                return None, "filter_operand"
            if f.op == "is_null":
                where.append(f"{col(f.column)} IS NULL")
            elif f.op == "not_null":
                where.append(f"{col(f.column)} IS NOT NULL")
            elif f.value is None:
                return None, "filter_without_value"
            else:
                where.append(f"{col(f.column)} {_OPS[f.op]} {_lit(f.value)}")
    except ValueError:
        return None, "literal_type"
    source = f"{ir.base_table} AS t{join}"
    if ir.deduplicate:
        if join:
            return None, "dedup_with_join"
        d = ir.deduplicate
        nonnull = {f.column for f in ir.filters if f.op == "not_null"}
        if not set(d.keys) <= nonnull:
            return None, "dedup_key_unproven"                 # NULL keys would silently merge distinct entities
        if not ir.entity_key or not all(_IDENT.match(k) for k in ir.entity_key):
            return None, "dedup_order_not_total"              # no declared key to break ties deterministically
        keys = ", ".join(col(k) for k in d.keys)
        order = ", ".join([col(o) + (" DESC" if d.descending else " ASC") for o in d.order]
                          + [f"t.{k} ASC" for k in ir.entity_key])
        inner = f"SELECT DISTINCT ON ({keys}) t.* FROM {source}" + (" WHERE " + " AND ".join(where) if where else "") \
                + f" ORDER BY {keys}, {order}"
        source, where = f"({inner}) AS t", []
    aliases = {}
    if ir.measures:
        sel = [col(g) for g in ir.dimensions]
        for m in ir.measures:
            if m.op == "count_rows":
                expr, name = "COUNT(*)", "count_rows"
            else:
                expr, name = _AGG[m.op].format(col(m.column)), f"{m.op}_{m.column.rpartition('.')[2]}"
            name = name[:63]
            if name in aliases.values():
                return None, "duplicate_measure"
            aliases[m.op if m.op == "count_rows" else m.column + ":" + m.op] = name
            sel.append(f"{expr} AS {name}")
    else:
        if ir.dimensions:
            return None, "grouped_listing"
        if not ir.limit or not 0 < ir.limit <= MAX_LIST_ROWS:
            return None, "listing_needs_limit"
        sel = [col(p) for p in ir.projection]
    sql = "SELECT " + ", ".join(sel) + f" FROM {source}"
    if where:
        sql += " WHERE " + " AND ".join(where)
    if ir.measures and ir.dimensions:
        sql += " GROUP BY " + ", ".join(col(g) for g in ir.dimensions)
    if ir.order:
        keys = []
        valid = set(aliases.values()) | ({col(d) for d in ir.dimensions} if ir.measures else {col(p) for p in ir.projection})
        for o in ir.order:
            k = col(o.key) if "." in o.key else o.key
            if k not in valid:
                return None, "order_key_not_in_output"
            keys.append(k + (" DESC" if o.descending else " ASC") + " NULLS LAST")
        tiebreak = [col(d) + " ASC" for d in (ir.dimensions if ir.measures else ir.projection) if col(d) + " ASC NULLS LAST" not in keys]
        sql += " ORDER BY " + ", ".join(keys + tiebreak)
    if ir.limit is not None:
        if not isinstance(ir.limit, int) or not 0 < ir.limit <= MAX_LIST_ROWS:
            return None, "limit_range"
        if not ir.order and ir.measures:
            return None, "limit_without_order"
        sql += f" LIMIT {ir.limit}"
    return sql, "compiled"
