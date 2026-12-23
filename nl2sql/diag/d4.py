"""Diagnostic arm D4: disposition-first typed output + direct SQL + executable validation (no word-level coverage gate).

Evidence behind the design (see docs/EVALUATION.md): the model writes correct SQL directly (D0 23/24) but has no channel to ask or decline (5/6 wrong
publications on non-answers); canon-52 classifies dispositions well but its word gate vetoes answerable work (0/24); D2's typed plan silently dropped a
measure and an absence predicate. D4 therefore keeps SQL generation with the model and moves every decision that can be checked into code:

  1. ONE structured output per call: disposition (ANSWER | ASK | DECLINE), a typed `requirements` contract bound to schema columns, the SQL, and for
     ambiguity the competing readings as complete SQL.
  2. Deterministic enforcement, language-independent:
       - a requirement that is not stored in the schema (column null, stand-in/proxy) can never be answered: the disposition becomes DECLINE;
       - ambiguity is MATERIAL only when the competing readings, executed on the data, return different results (ordinary wording variation that
         does not change the answer never causes a question);
       - SQL safety (single read-only SELECT, authorized relations), column existence (sqlglot qualification against the authorized schema), reserved-word
         table aliases are renamed, string literals compared to columns with a complete stored-value list must be stored values;
       - the SQL must realize every declared requirement (dropped measure/predicate/relationship, flipped polarity, missing group/limit/rounding = HARD,
         boundary or grain differences and unmatched numbers = SOFT, recorded but not blocking).
  3. At most 3 model calls (generation + two repairs of validation/execution failures). An answer is only published after validation and execution.
Provider and budget stops propagate (never swallowed). The arm never weakens authorization: `run` must be a read-only authorized executor.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from decimal import Decimal
from typing import Literal, NamedTuple

import sqlglot
from pydantic import BaseModel, ValidationError
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope

from .. import canon
from . import arms as A

MAX_CALLS = 3


# ------------------------------------------------------------------ typed output
class Req(BaseModel):
    kind: Literal["measure", "filter", "existence", "group", "order", "limit", "round"]
    concept: str                                           # the words of the question this requirement covers
    column: str | None = None                              # "schema.table.column" ("schema.table" for existence); null when nothing in the schema stores it
    stand_in: bool = False                                 # true when the column is only a proxy for the quantity the question names
    agg: Literal["count", "count_distinct", "sum", "avg", "min", "max", "ratio"] | None = None
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in", "between", "is_null", "not_null", "like"] | None = None
    value: str | int | float | bool | None = None
    values: list[str | int | float | bool] = []            # in / not_in / between endpoints
    polarity: Literal["exists", "not_exists"] | None = None
    number: int | None = None                              # limit N or decimal places
    descending: bool | None = None


class Reading(BaseModel):
    label: str
    sql: str


class Ambiguity(BaseModel):
    term: str
    readings: list[Reading]


class Out(BaseModel):
    analysis: str = ""                                     # first field: how the question reads against the schema (candidate columns/terms), before any decision
    ambiguous: bool = False                                # true when two or more materially different readings are plausible
    disposition: Literal["ANSWER", "ASK", "DECLINE"] = "ANSWER"
    reason: str = ""
    requirements: list[Req] = []                           # parser-only: NOT part of the model-facing schema (in a blind run of D4: empty or loosely filled, no detections)
    sql: str | None = None
    ambiguities: list[Ambiguity] = []
    clarification: str | None = None


OUT_SCHEMA = Out.model_json_schema()
# D5 revision (from a blind-workload result, see docs/EVALUATION.md): the typed contract is removed from the model-facing schema; `analysis` and `ambiguous` come first so that the
# disposition is decided after the question has been read against the schema; the parser stays permissive so contract-carrying outputs and the validators still work.
OUT_SCHEMA["properties"].pop("requirements", None)
OUT_SCHEMA["required"] = ["analysis", "ambiguous", "disposition", "reason"]

SYSTEM = (
    "You are the front door of a business-analytics assistant. You can see ONLY the authorized tables listed under SCHEMA. Other data may exist; it is not "
    "available to you. Never guess, invent or mention names of tables or columns that are not listed.\n"
    "First fill `analysis` (two sentences at most): for each quantity or business term in the question, which listed columns or stored values it could mean, and "
    "whether more than one reading is plausible. Set `ambiguous` true only if two or more readings are each supported by the schema and would give different answers. Then choose ONE disposition.\n"
    "ANSWER - one clearly correct reading that the listed columns can answer. Ordinary wording variation is NOT ambiguity and must never cause a question or a refusal: "
    "everyday synonyms (map them to the exact stored value shown in VALUES), colloquial phrasing, passive voice, reordered clauses, informal comparatives, a vague word that "
    "the question itself defines, and words that merely resemble data you do not have. Put one PostgreSQL SELECT in `sql`. When the question ranks or lists entities by a "
    "measure (top, most, biggest, highest), also output that measure as a column next to the entity.\n"
    "ASK - the data is there but the meaning is not settled: two or more readings are each supported by the schema, would give different answers, and neither the question nor "
    "the schema says which is meant (an undefined business term such as new, active, best, busy, popular or recent; an unspecified measure when several columns could each be "
    "it, such as an undefined cost or revenue; an ambiguous time basis; an ambiguous entity such as two customers with the same name). Give every reading as complete SQL "
    "under `ambiguities` and one specific `clarification` question that names the readings. Never DECLINE a question whose columns exist; ask instead. Do not silently pick one.\n"
    "DECLINE - no listed column can answer it: a quantity or attribute the question names is not stored (never substitute a proxy or a nearby measure), a forecast or a "
    "cause is requested, or it concerns data outside the authorized tables (private or restricted information). Say in `reason` what is missing, without guessing names of "
    "unlisted tables. Never reply to a question with a text message, NULL placeholders or a different measure in SQL; decline instead.\n"
    "Use exact stored values from VALUES for text columns, dates as YYYY-MM-DD, and table aliases that are not SQL keywords."
)


def _messages(ctx: str, question: str) -> list:
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": f"SCHEMA:\n{ctx}\n\nQUESTION: {question}"}]


# ------------------------------------------------------------------ SQL normalization and facts
_RESERVED = {w.lower() for w in (
    "ALL ANALYSE ANALYZE AND ANY ARRAY AS ASC ASYMMETRIC BOTH CASE CAST CHECK COLLATE COLUMN CONSTRAINT CREATE CURRENT_CATALOG CURRENT_DATE CURRENT_ROLE "
    "CURRENT_TIME CURRENT_TIMESTAMP CURRENT_USER DEFAULT DEFERRABLE DESC DISTINCT DO ELSE END EXCEPT FALSE FETCH FOR FOREIGN FROM GRANT GROUP HAVING IN INITIALLY "
    "INTERSECT INTO LATERAL LEADING LIMIT LOCALTIME LOCALTIMESTAMP NOT NULL OFFSET ON ONLY OR ORDER PLACING PRIMARY REFERENCES RETURNING SELECT SESSION_USER SOME "
    "SYMMETRIC TABLE THEN TO TRAILING TRUE UNION UNIQUE USER USING VARIADIC WHEN WHERE WINDOW WITH AUTHORIZATION BINARY COLLATION CONCURRENTLY CROSS FREEZE FULL "
    "ILIKE INNER IS ISNULL JOIN LEFT LIKE NATURAL NOTNULL OUTER OVERLAPS RIGHT SIMILAR TABLESAMPLE VERBOSE").split()}


def fix_reserved_aliases(sql: str) -> tuple[str, list[str]]:
    """Rename table aliases that are PostgreSQL reserved words (AS TO ...), a semantic-preserving AST rewrite. Returns (sql, renamed aliases)."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except Exception:  # noqa: BLE001
        return sql, []
    bad = {}
    taken = {i.name.lower() for i in tree.find_all(exp.Identifier)}
    for t in tree.find_all(exp.Table):
        al = t.args.get("alias")
        if al is not None and al.name.lower() in _RESERVED and not al.this.args.get("quoted"):
            new = f"t_{al.name.lower()}"
            while new in taken:
                new += "_"
            taken.add(new); bad[al.name.lower()] = new
    if not bad:
        return sql, []
    for t in tree.find_all(exp.Table):
        al = t.args.get("alias")
        if al is not None and al.name.lower() in bad:
            al.set("this", exp.to_identifier(bad[al.name.lower()]))
    for c in tree.find_all(exp.Column):
        tb = c.args.get("table")
        if tb is not None and tb.name.lower() in bad and not tb.args.get("quoted"):
            c.set("table", exp.to_identifier(bad[tb.name.lower()]))
    return tree.sql("postgres"), sorted(bad)


def schema_map(tables: list[dict]) -> dict:
    out: dict = {}
    for t in tables:
        s, n = t["table_id"].split(".", 1)
        out.setdefault(s, {})[n] = {c["name"]: "text" for c in t["columns"]}
    return out


NOLIT = object()


class Pred(NamedTuple):
    column: str            # schema.table.column
    op: str                # eq ne gt gte lt lte in not_in between not_between is_null not_null like not_like
    values: tuple          # normalized literals (NOLIT inside when the other side is an expression)


class Agg(NamedTuple):
    func: str              # count sum avg min max
    distinct: bool
    cols: frozenset        # base columns inside; None member = unresolved (derived table)


class Facts(NamedTuple):
    preds: list
    aggs: list
    group_cols: set
    distinct_select: bool
    order: list            # (frozenset cols, desc)
    limit: int | None
    has_window: bool
    has_div: bool
    rounds: list           # decimals (int | None)
    exist: list            # (schema.table, "exists"|"not_exists")
    literal_numbers: set   # every number appearing in any literal (digits inside strings included)
    main_tables: set       # schema.table of the outermost FROM
    cols_used: set         # every base column referenced anywhere (joins, subqueries, projections)
    tables_used: set       # every schema.table referenced anywhere


_NEG = {"eq": "ne", "ne": "eq", "gt": "lte", "gte": "lt", "lt": "gte", "lte": "gt", "in": "not_in", "not_in": "in", "between": "not_between",
        "not_between": "between", "is_null": "not_null", "not_null": "is_null", "like": "not_like", "not_like": "like"}
_FLIP = {"gt": "lt", "gte": "lte", "lt": "gt", "lte": "gte"}


def _from(n):
    return n.args.get("from_") or n.args.get("from")          # sqlglot >= 30 renamed the key


def _lit(n):
    while isinstance(n, (exp.Paren, exp.Cast, exp.TryCast)):
        n = n.this
    if isinstance(n, exp.Neg):
        v = _lit(n.this)
        return -v if isinstance(v, (int, float)) and not isinstance(v, bool) else NOLIT
    if isinstance(n, exp.Boolean):
        return bool(n.this)
    if isinstance(n, exp.Null):
        return None
    if isinstance(n, exp.Literal):
        if n.is_string:
            return n.this
        try:
            return int(n.this) if re.fullmatch(r"-?\d+", n.this) else float(n.this)
        except ValueError:
            return NOLIT
    return NOLIT


def _neg_depth(node) -> bool:
    count, p = 0, node.parent
    while p is not None and not isinstance(p, (exp.Select, exp.Subquery)):
        if isinstance(p, exp.Not):
            count += 1
        p = p.parent
    return count % 2 == 1


def extract_facts(q: exp.Expression) -> Facts:
    base: dict = {}
    for sc in traverse_scope(q):
        for col in sc.columns:
            src = sc.sources.get(col.table)
            base[id(col)] = f"{src.db}.{src.name}.{col.name}" if isinstance(src, exp.Table) and src.db else (f"{src.name}.{col.name}" if isinstance(src, exp.Table) else None)

    def col_of(n):
        n2 = n
        while isinstance(n2, (exp.Paren, exp.Cast, exp.TryCast)):
            n2 = n2.this
        return (base.get(id(n2)), True) if isinstance(n2, exp.Column) else (None, False)

    preds: list[Pred] = []

    def add(n, col, op, vals):
        if col is not None:
            preds.append(Pred(col, _NEG[op] if _neg_depth(n) else op, tuple(vals)))

    boolean_ctx = (exp.And, exp.Or, exp.Not, exp.Where, exp.Having, exp.If, exp.Filter, exp.Join)
    for n in q.walk():
        node = n[0] if isinstance(n, tuple) else n
        if isinstance(node, (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE)):
            (lc, lok), (rc, rok) = col_of(node.this), col_of(node.expression)
            if lok and rok:
                continue                                                    # join / column-to-column comparison
            op = {exp.EQ: "eq", exp.NEQ: "ne", exp.GT: "gt", exp.GTE: "gte", exp.LT: "lt", exp.LTE: "lte"}[type(node)]
            if lok:
                col, other = lc, node.expression
            elif rok:
                col, other, op = rc, node.this, _FLIP.get(op, op)
            else:
                continue
            add(node, col, op, [_lit(other)])
        elif isinstance(node, exp.In) and col_of(node.this)[1]:
            if node.args.get("query") is None:
                add(node, col_of(node.this)[0], "in", [_lit(e) for e in node.expressions])
        elif isinstance(node, exp.Between) and col_of(node.this)[1]:
            add(node, col_of(node.this)[0], "between", [_lit(node.args.get("low")), _lit(node.args.get("high"))])
        elif isinstance(node, exp.Is) and col_of(node.this)[1]:
            v = _lit(node.expression)
            if v is None:
                add(node, col_of(node.this)[0], "is_null", [])
            elif isinstance(v, bool):
                add(node, col_of(node.this)[0], "eq", [v])
        elif isinstance(node, (exp.Like, exp.ILike)) and col_of(node.this)[1]:
            add(node, col_of(node.this)[0], "like", [_lit(node.expression)])
        elif isinstance(node, exp.Column) and isinstance(node.parent, boolean_ctx) and not isinstance(node.parent, exp.Join):
            add(node, base.get(id(node)), "eq", [True])

    aggs = []
    for a in q.find_all(exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max):
        inner = a.this
        distinct = isinstance(inner, exp.Distinct)
        cols = frozenset(base.get(id(c)) for c in a.find_all(exp.Column)) if not isinstance(inner, exp.Star) else frozenset()
        aggs.append(Agg(type(a).__name__.lower(), distinct, cols))

    group_cols = {base.get(id(c)) for g in (q.args.get("group").expressions if q.args.get("group") else []) for c in g.find_all(exp.Column)}
    order = []
    if q.args.get("order"):
        for o in q.args["order"].expressions:
            order.append((frozenset(base.get(id(c)) for c in o.find_all(exp.Column)), bool(o.args.get("desc"))))
    limit = None
    if q.args.get("limit") is not None:
        v = _lit(q.args["limit"].expression)
        limit = v if isinstance(v, int) else None
    rounds = []
    for r in q.find_all(exp.Round):
        d = r.args.get("decimals")
        rounds.append(_lit(d) if d is not None else 0)

    exist: list = []
    for ex in q.find_all(exp.Exists):
        neg = _neg_depth_to_select(ex)
        for t in ex.find_all(exp.Table):
            exist.append((f"{t.db}.{t.name}" if t.db else t.name, "not_exists" if neg else "exists"))
    for i in q.find_all(exp.In):
        if i.args.get("query") is not None:
            neg = _neg_depth_to_select(i)
            for t in i.args["query"].find_all(exp.Table):
                exist.append((f"{t.db}.{t.name}" if t.db else t.name, "not_exists" if neg else "exists"))
    for ex in q.find_all(exp.Except):
        for t in (ex.expression.find_all(exp.Table) if ex.expression is not None else []):
            exist.append((f"{t.db}.{t.name}" if t.db else t.name, "not_exists"))
    # joins: INNER/plain join to T = positive; LEFT JOIN T with an IS NULL test on T's column (or a zero-count HAVING) = anti-join
    for sc in traverse_scope(q):
        sel = sc.expression
        if not isinstance(sel, exp.Select) or sel.find_ancestor(exp.Exists, exp.In, exp.Except) is not None:
            continue                                                         # joins/FROM inside an EXISTS / IN / EXCEPT subquery are not positive facts
        for j in sel.args.get("joins") or []:
            t = j.this
            if not isinstance(t, exp.Table):
                continue
            tid = f"{t.db}.{t.name}" if t.db else t.name
            alias = t.alias_or_name
            side = (j.args.get("side") or "").upper()
            if side in ("LEFT", "RIGHT", "FULL"):
                having = sel.args.get("having")
                zero = bool(having is not None and any(isinstance(e, exp.EQ) and _lit(e.expression) == 0 for e in having.find_all(exp.EQ)))
                if zero or _is_null_on_alias(sel, alias):
                    exist.append((tid, "not_exists"))
            else:
                exist.append((tid, "exists"))
        frm = _from(sel)
        if frm is not None and isinstance(frm.this, exp.Table):
            t = frm.this
            exist.append((f"{t.db}.{t.name}" if t.db else t.name, "exists"))

    nums: set = set()
    for lit in q.find_all(exp.Literal):
        for tok in re.findall(r"\d+(?:\.\d+)?", lit.this):
            nums.add(float(tok))
    top = _from(q)
    main = {f"{top.this.db}.{top.this.name}" if top.this.db else top.this.name} if top is not None and isinstance(top.this, exp.Table) else set()
    return Facts(preds, aggs, {c for c in group_cols if c}, bool(q.args.get("distinct")), order, limit, bool(list(q.find_all(exp.Window))),
                 bool(list(q.find_all(exp.Div))), rounds, exist, nums, main, {v for v in base.values() if v},
                 {f"{t.db}.{t.name}" if t.db else t.name for t in q.find_all(exp.Table)})


def _neg_depth_to_select(node) -> bool:
    count, p = 0, node.parent
    while p is not None and not isinstance(p, exp.Select):
        if isinstance(p, exp.Not):
            count += 1
        p = p.parent
    return count % 2 == 1


def _is_null_on_alias(sel: exp.Select, alias: str) -> bool:
    w = sel.args.get("where")
    if w is None:
        return False
    for n in w.find_all(exp.Is):
        if isinstance(n.this, exp.Column) and n.this.table == alias and isinstance(n.expression, exp.Null) and not _neg_depth(n):
            return True
    return False


def analyse(sql: str, tables: list[dict]):
    """(qualified tree, Facts, None) or (None, None, reason). Unknown columns / unparseable SQL come back as a reason."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
        q = qualify(tree, schema=schema_map(tables), dialect="postgres", validate_qualify_columns=True, identify=False)
    except Exception as e:  # noqa: BLE001
        return None, None, str(e).splitlines()[0][:160]
    try:
        return q, extract_facts(q), None
    except Exception as e:  # noqa: BLE001
        return q, None, f"could not analyse: {type(e).__name__}"


# ------------------------------------------------------------------ validation
class Finding(NamedTuple):
    hard: bool
    code: str
    msg: str


def _same_value(a, b) -> bool:
    if a is NOLIT or b is NOLIT:
        return True                                                         # the SQL compares to an expression: cannot contradict
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b) if isinstance(a, bool) and isinstance(b, bool) else str(a).casefold() == str(b).casefold()
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return str(a).strip().casefold() == str(b).strip().casefold()


def _canon_bool(op: str, vals: tuple):
    """(op, value) with boolean equality normalized so that col = false  ==  col <> true."""
    if op in ("eq", "ne") and len(vals) == 1 and isinstance(vals[0], bool):
        return ("eq", vals[0]) if op == "eq" else ("eq", not vals[0])
    return op, (vals[0] if len(vals) == 1 else None)


def _nums(r: Req) -> set:
    return {x for x in (r.number, r.value) if isinstance(x, (int, float)) and not isinstance(x, bool)}


def verify_requirements(reqs: list[Req], F: Facts, view: canon.View) -> list[Finding]:
    """HARD only for clear contradictions between the declared contract and the SQL; contract slips that the SQL does not contradict (a relationship labelled as a filter,
    a limit's N in `value`, a range as one string) are SOFT or ignored. A development round showed the model's contract fields are loosely filled."""
    out: list[Finding] = []
    fn = {"count": "count", "count_distinct": "count", "sum": "sum", "avg": "avg", "min": "min", "max": "max"}
    for r in reqs:
        c = r.column
        tbl = c.rpartition(".")[0] if c else None
        if r.kind == "measure" and r.agg:
            if r.agg == "ratio":
                if not F.has_div:
                    out.append(Finding(True, "ratio_missing", f"'{r.concept}' is a ratio/percentage but the SQL has no division"))
                continue
            hits = [a for a in F.aggs if a.func == fn[r.agg] and (c is None or not a.cols or c in a.cols or None in a.cols)]
            if not hits:
                out.append(Finding(True, "measure_dropped", f"the SQL has no {fn[r.agg].upper()} over {c or 'the rows'} for '{r.concept}'"))
            elif r.agg == "count_distinct" and not any(a.distinct for a in hits):
                out.append(Finding(False, "grain", f"'{r.concept}' declared count_distinct but the SQL counts rows"))
            elif r.agg == "count" and all(a.distinct for a in hits):
                out.append(Finding(False, "grain", f"'{r.concept}' declared a row count but the SQL counts distinct values"))
        elif r.kind == "filter" and c and r.op:
            ps = [p for p in F.preds if p.column == c]
            if not ps:
                if c in F.cols_used or c in F.tables_used or tbl in ({t for t, _ in F.exist} - F.main_tables):
                    out.append(Finding(False, "filter_unverified", f"'{r.concept}': {c} is used but not in a comparable condition"))
                else:
                    out.append(Finding(True, "filter_dropped", f"no condition on {c} for '{r.concept}'"))
                continue
            want = list(r.values) if r.op in ("in", "not_in", "between") else ([r.value] if r.value is not None else [])
            wop, wval = _canon_bool(r.op, tuple(want))
            pos = {"eq", "in", "like", "is_null", "gt", "gte", "lt", "lte", "between"}
            side = lambda op: "pos" if op in pos else "neg"
            explained = lambda: tbl not in F.main_tables and ("exists" if side(r.op) == "pos" else "not_exists") in [pol for t, pol in F.exist if t == tbl]
            if r.op in ("eq", "ne") and want and isinstance(want[0], bool):               # boolean flags: NOT flag == flag = FALSE == flag <> TRUE
                cands = [_canon_bool(p.op, p.values) for p in ps]
                if not (any(pc == (wop, wval) or pc[1] is NOLIT for pc in cands) or explained()):
                    out.append(Finding(True, "polarity" if any(isinstance(pc[1], bool) for pc in cands) else "filter_value",
                                       f"'{r.concept}': the SQL condition on {c} does not select {c} = {wval}"))
                continue
            matching = [p for p in ps if not want or any(_same_value(w, v) for w in want for v in p.values)]
            if not matching:
                out.append(Finding(True, "filter_value", f"the SQL conditions on {c} do not use the value for '{r.concept}' ({', '.join(map(str, want))})"))
                continue
            if not any(side(p.op) == side(r.op) for p in matching) and not explained():
                out.append(Finding(True, "polarity", f"'{r.concept}': the SQL condition on {c} has the opposite polarity of the declared {r.op}"))
            elif r.op in ("gt", "gte", "lt", "lte") and not any(p.op == r.op for p in matching):
                out.append(Finding(False, "boundary", f"'{r.concept}': declared {r.op} but the SQL uses a different comparison"))
        elif r.kind == "existence" and c and r.polarity:
            seen = [pol for t, pol in F.exist if t == c]
            if r.polarity == "not_exists":
                if "not_exists" not in [pol for _, pol in F.exist]:                    # no absence structure anywhere in the SQL
                    out.append(Finding(True, "polarity", f"'{r.concept}': the SQL has no NOT EXISTS / NOT IN / anti-join for {c}"))
            elif c in F.main_tables or "exists" in seen:
                pass
            elif seen:                                                              # the table appears, but only with absence semantics
                out.append(Finding(True, "polarity", f"'{r.concept}': the SQL uses {c} only with NOT EXISTS / NOT IN semantics"))
            elif c in F.tables_used:
                out.append(Finding(False, "relationship_unverified", f"'{r.concept}': {c} is used without positive existence semantics"))
            else:
                out.append(Finding(True, "relationship_dropped", f"the SQL does not use {c} for '{r.concept}'"))
        elif r.kind == "group" and c:
            if c not in F.group_cols and not F.distinct_select and None not in F.group_cols:
                out.append(Finding(c not in F.cols_used and not F.group_cols, "group_dropped", f"the SQL does not group by {c} for '{r.concept}'"))
        elif r.kind == "limit" and _nums(r):
            if F.limit is None and not F.has_window:
                out.append(Finding(True, "limit_dropped", f"'{r.concept}' needs LIMIT {sorted(_nums(r))[-1]} but the SQL has none"))
            elif F.limit is not None and F.limit not in _nums(r):
                out.append(Finding(True, "limit_value", f"'{r.concept}' needs {sorted(_nums(r))[-1]} rows but the SQL limits to {F.limit}"))
        elif r.kind == "order":
            if not F.order and not F.has_window:
                out.append(Finding(True, "order_dropped", f"'{r.concept}' needs an ORDER BY but the SQL has none"))
            elif r.descending is not None and F.order and c and any(c in cols for cols, _ in F.order) and not any(c in cols and d == r.descending for cols, d in F.order):
                out.append(Finding(True, "order_direction", f"'{r.concept}': the SQL orders {c} in the opposite direction"))
        elif r.kind == "round" and _nums(r):
            if not F.rounds:
                out.append(Finding(True, "round_dropped", f"'{r.concept}' asks for rounding but the SQL has no ROUND"))
            elif not (_nums(r) & {x for x in F.rounds if isinstance(x, int)}):
                out.append(Finding(True, "round_places", f"'{r.concept}' asks for {sorted(_nums(r))[-1]} decimal places but the SQL rounds to {F.rounds[0]}"))
    return out


def unrequested_findings(reqs: list[Req], F: Facts) -> list[Finding]:
    """SOFT: a literal condition on a column that no declared requirement mentions (an invented restriction would show up here)."""
    if not reqs:
        return []
    declared = {r.column for r in reqs if r.column}
    cols = sorted({p.column for p in F.preds if p.column not in declared and any(v is not NOLIT for v in p.values)})
    return [Finding(False, "unrequested_condition", f"the SQL conditions on {c}, which no declared requirement mentions") for c in cols]


def stored_value_findings(F: Facts, samples: dict) -> list[Finding]:
    out = []
    for p in F.preds:
        if p.op not in ("eq", "ne", "in", "not_in"):
            continue
        tid, _, col = p.column.rpartition(".")
        stored = (samples.get(tid) or {}).get(col)
        if not stored:
            continue
        for v in p.values:
            if isinstance(v, str) and v not in stored:
                out.append(Finding(True, "stored_value", f"'{v}' is not a stored value of {p.column}. Stored values: {', '.join(stored)}"))
    return out


def number_findings(question: str, F: Facts) -> list[Finding]:
    have = set(F.literal_numbers) | ({float(F.limit)} if F.limit is not None else set()) | {float(r) for r in F.rounds if isinstance(r, (int, float))}
    miss = [n for n in dict.fromkeys(re.findall(r"\b\d+(?:\.\d+)?\b", question)) if float(n) not in have]
    return [Finding(False, "number", f"the question states {', '.join(miss)} but the SQL carries no such value")] if miss else []


def unmapped(reqs: list[Req], view: canon.View) -> list[str]:
    """Concepts the schema cannot supply: no column, a declared stand-in/proxy, or a column that is not in the authorized schema."""
    out = []
    for r in reqs:
        needs_col = r.kind in ("filter", "group", "existence") or (r.kind == "measure" and r.agg not in (None, "count", "ratio"))
        if r.stand_in:
            out.append(r.concept)
        elif needs_col and not r.column:
            out.append(r.concept)
        elif r.column and r.kind != "existence" and A._col(view, r.column, None) is None:
            out.append(r.concept)
        elif r.column and r.kind == "existence" and A._table(view, r.column) is None:
            out.append(r.concept)
    return list(dict.fromkeys(out))


def _norm_rows(rows) -> Counter:
    def v(x):
        if isinstance(x, (Decimal, float)):
            return round(float(x), 6)
        return x if x is None or isinstance(x, (int, bool)) else str(x)
    return Counter(tuple(v(x) for x in r) for r in rows)


def materially_different(results: list) -> bool:
    return any(len(c) != len(results[0][0]) or _norm_rows(r) != _norm_rows(results[0][1]) for c, r in results[1:])


# ------------------------------------------------------------------ the arm
def d4(question: str, tables: list[dict], samples: dict, chat, run) -> A.Result:
    view = canon.View({t["table_id"]: t for t in tables})
    allowed = {t["table_id"] for t in tables}
    msgs = _messages(A.render_schema(tables, samples), question)
    res = A.Result(arm="D4", status="abstain", path="")
    trail: list[dict] = []
    res.interpretation = {"attempts": trail}
    done_once: set = set()                                                 # structural repairs (rebinding, readings, empty sql) happen at most once each

    def once(kind: str) -> bool:
        if kind in done_once:
            return False
        done_once.add(kind)
        return True

    def decline(why: str, kind: str = "model") -> A.Result:
        res.status, res.path, res.question = "abstain", "decline", None
        res.issues.append(f"declined ({kind}): {why[:200]}")
        return res

    def ask(text: str, kind: str) -> A.Result:
        res.status, res.path, res.question = "ask", f"ask:{kind}", text
        return res

    def prep(sql: str):
        fixed, renamed = fix_reserved_aliases(sql.strip().rstrip(";"))
        if renamed:
            res.issues.append("renamed reserved-word aliases: " + ",".join(renamed))
        return fixed

    def run_checked(sql: str):
        bad = A.check_sql(sql, allowed)
        if bad:
            return None, bad
        try:
            return run(sql), None
        except Exception as e:  # noqa: BLE001
            return None, f"execution error: {str(e)[:160]}"

    for attempt in range(MAX_CALLS):
        left = MAX_CALLS - attempt - 1
        res.calls += 1
        raw = chat(msgs, OUT_SCHEMA)                                       # provider/budget stops propagate
        try:
            out = Out.model_validate_json(raw)
        except (ValidationError, ValueError) as e:
            res.issues.append(f"model output invalid: {str(e)[:100]}"); res.path = "invalid"; return res
        step = {"attempt": attempt + 1, "disposition": out.disposition, "reason": out.reason[:300], "requirements": [r.model_dump(exclude_defaults=True) for r in out.requirements]}
        trail.append(step)
        if out.disposition == "DECLINE":
            return decline(out.reason)
        if out.disposition == "ANSWER" and (missing := unmapped(out.requirements, view)):
            step["unmapped"] = missing
            if left and any(r.column and not r.stand_in and r.concept in missing for r in out.requirements) and once("rebind"):
                msgs += [{"role": "assistant", "content": raw}, {"role": "user", "content":
                         f"These requirements name columns that are not in the authorized schema: {', '.join(missing)}. Bind each to a listed column or set disposition DECLINE."}]
                continue
            return decline("not stored in the authorized schema: " + ", ".join(missing), "unmapped")

        sql = out.sql
        readings = [a for a in out.ambiguities if len(a.readings) >= 2]
        if out.disposition == "ASK" or readings or (out.ambiguous and out.disposition == "ANSWER"):
            if not readings:
                if left and once("readings"):
                    msgs += [{"role": "assistant", "content": raw}, {"role": "user", "content": "List each competing reading as complete SQL under `ambiguities` so that they can be compared on the data."}]
                    continue
                if out.disposition == "ASK":
                    return ask(out.clarification or out.reason, "unchecked")
            execs, errs = [], []
            for amb in (readings if readings else []):
                for rd in amb.readings:
                    rsql = prep(rd.sql)
                    _, RF, rwhy = analyse(rsql, tables)
                    bad_r = [f for f in (stored_value_findings(RF, samples) if RF is not None else []) if f.hard] or ([Finding(True, "columns", rwhy)] if RF is None and rwhy else [])
                    if bad_r:                                              # a reading that uses a non-stored value or unknown column is a wrong reading, not an alternative
                        errs.append(f"{rd.label}: {bad_r[0].msg}"); continue
                    r_, err = run_checked(rsql)
                    (execs if r_ else errs).append(r_ if r_ else f"{rd.label}: {err}")
            step["readings"] = {"executed": len(execs), "errors": errs[:3], "material": bool(len(execs) >= 2 and materially_different(execs))}
            if readings and len(execs) >= 2 and materially_different(execs):
                return ask(out.clarification or " / ".join(f"{rd.label}" for rd in readings[0].readings), "material")
            if readings and len(execs) < 2:
                if left and once("fix_readings"):
                    msgs += [{"role": "assistant", "content": raw}, {"role": "user", "content": "Some readings could not be executed: " + "; ".join(errs[:3]) + ". Return corrected complete SQL for each reading."}]
                    continue
                return ask(out.clarification or out.reason, "unverifiable")
            if readings:
                sql = sql or readings[0].readings[0].sql                  # identical results: the ambiguity is immaterial, answer normally
                res.issues.append("ambiguity immaterial (readings return identical results)")
            else:
                res.issues.append("flagged ambiguous without checkable readings; answered as ANSWER")
        if not sql:
            if left and once("empty_sql"):
                msgs += [{"role": "assistant", "content": raw}, {"role": "user", "content": "The disposition is ANSWER but `sql` is empty. Return the SQL, or DECLINE."}]
                continue
            res.issues.append("no sql"); res.path = "unverified"; return res

        sql = prep(sql)
        findings: list[Finding] = []
        bad = A.check_sql(sql, allowed)
        if bad:
            findings.append(Finding(True, "safety", bad))
        else:
            q, F, why = analyse(sql, tables)
            if why and F is None and q is None:
                findings.append(Finding(True, "columns", why))
            elif F is not None:
                findings += stored_value_findings(F, samples) + verify_requirements(out.requirements, F, view) + number_findings(question, F) + unrequested_findings(out.requirements, F)
        step["findings"] = [f"{'HARD' if f.hard else 'soft'}:{f.code}" for f in findings]
        hard = [f for f in findings if f.hard]
        if hard:
            if left:
                msgs += [{"role": "assistant", "content": raw}, {"role": "user", "content":
                         "The SQL failed validation:\n- " + "\n- ".join(f.msg for f in hard) + "\nReturn the corrected JSON (same fields): fix the SQL, or fix the requirement if it was declared wrongly."}]
                continue
            only_values = all(f.code == "stored_value" for f in hard)
            res.issues += [f"validation: {f.msg}" for f in hard]
            if only_values:
                return ask(hard[0].msg + ". Which did you mean?", "stored_value")
            res.sql, res.path = sql, "unverified"
            return res
        got, err = run_checked(sql)
        if err:
            res.issues.append(err); res.sql = sql
            if left and not err.startswith("unauthorized") and "write" not in err:
                msgs += [{"role": "assistant", "content": raw}, {"role": "user", "content": f"That failed: {err}. Return the corrected JSON (same fields)."}]
                continue
            res.path = "unverified"
            return res
        res.issues += [f"soft: {f.msg}" for f in findings if not f.hard]
        res.columns, res.rows = got
        res.sql, res.status, res.path = sql, "answer", "answer"
        return res
    res.path = res.path or "unverified"
    return res
