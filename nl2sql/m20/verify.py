"""M20 Track C: evidence-driven semantic verification (offline building blocks, no model calls, OFF by default).

Arms (building blocks for the evaluation harness; none is wired into the default pipeline):
  C0  security only (``check_sql``: one read-only SELECT over authorized relations).
  C3  static structural verification: sqlglot AST analysis + authorized schema metadata. Reports only findings the SQL and the metadata PROVE
      (tier ``definite``: e.g. ORDER BY an aggregate with LIMIT but no measure column, literal not among the stored values, WHERE contradicting an anti-join).
  C1  universal gate (strawman): flags / rejects on ANY static finding (``definite`` and ``candidate``: patterns that MAY change the result depending on the data).
  C4  evidence-driven selective verification and repair: every static finding is turned into a read-only evidence query on the authorized database
      (injected ``run_readonly(sql) -> (columns, rows)``); a finding becomes ``confirmed`` only when the evidence shows the defect changes the result in
      THIS database (fan-out only if the join really multiplies rows, NULLs really present, boundary rows really exist ...). ``refuted`` / ``inconclusive``
      findings never produce a repair instruction. Shape defects are data-independent and confirmed structurally (``evidence_kind == "structural"``).
  C2  LLM self-verification is a live arm: only ``c2_prompt`` and ``C2_SCHEMA`` are provided here.

Nothing here calls a model. Evidence queries are generated from the checked SQL's own FROM/WHERE, re-checked with ``check_sql`` against the authorized
tables and counted (``Verifier.evidence_queries``). Equal results on one snapshot never establish equivalence: ``refuted`` means "no effect observed in this database".
Feature flag: ``enabled()`` is true only with QA_M20_VERIFY=1 or ``m20v`` in QA_FLAGS (integrators must test it; the library functions work regardless).
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field, replace
from typing import Callable, Optional

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import build_scope

from ..diag.arms import check_sql
from ..diag.d4 import fix_reserved_aliases, schema_map

ARMS = ("C0", "C1", "C3", "C4")
VERSION = "2.0"          # 1.0 = Track C (fan-out, scope, temporal, stored value, shape); 2.0 adds NEW_CODES below
# finding codes added in 2.0 (tier 'probe': evidence-only, never flagged by the static arms C1/C3, which stay identical to 1.0; generic structural detectors confirmed by read-only evidence; ``Verifier(v2=False)`` reproduces 1.0 exactly)
NEW_CODES = frozenset({"topn_tie_cut", "window_tie_cut", "group_key_nonunique", "distinct_nonkey", "left_join_count_star", "left_join_count_nullable_col",
                       "left_join_on_left_filter", "negation_in_subquery", "order_nulls_first"})
_FROM = "from_" if "from_" in exp.Select.arg_types else "from"
_WITH = "with_" if "with_" in exp.Select.arg_types else "with"
RunReadonly = Callable[[str], tuple]


def enabled(environ=None) -> bool:
    """The feature flag (default OFF)."""
    env = os.environ if environ is None else environ
    if str(env.get("QA_M20_VERIFY", "")).lower() in ("1", "true", "on", "yes"):
        return True
    return "m20v" in re.split(r"[,\s]+", str(env.get("QA_FLAGS", "")))


# ------------------------------------------------------------------ result types
@dataclass(frozen=True)
class Finding:
    cls: str                      # fanout | scope | temporal | shape | stored_value
    code: str
    tier: str                     # definite (proved by SQL+metadata) | candidate (pattern; data decides) | probe (evidence-only, never flagged statically)
    msg: str
    key: str                      # stable identity across repairs (code + subject)
    severity: str = "suspected"   # suspected | confirmed | refuted | inconclusive
    evidence_kind: Optional[str] = None   # data | structural
    evidence: Optional[dict] = None
    probe: Optional[Callable] = field(default=None, repr=False, compare=False)
    structural: bool = field(default=False, repr=False, compare=False)

    def public(self) -> dict:
        return {"cls": self.cls, "code": self.code, "tier": self.tier, "severity": self.severity, "key": self.key, "msg": self.msg,
                "evidence_kind": self.evidence_kind, "evidence": self.evidence}


@dataclass
class Verdict:
    arm: str
    sql: str
    security: Optional[str] = None
    findings: list = field(default_factory=list)
    flagged: bool = False
    rejected: bool = False
    unanalysed: Optional[str] = None
    evidence_queries: int = 0
    evidence_ms: float = 0.0
    static_ms: float = 0.0

    @property
    def confirmed(self) -> list:
        return [f for f in self.findings if f.severity == "confirmed"]

    @property
    def repair(self) -> Optional[str]:
        return repair_instruction(self.confirmed, self.sql) if self.arm == "C4" and not self.security else None


@dataclass
class Revalidation:
    accepted: bool
    security: Optional[str]
    verdict: Optional[Verdict]
    resolved: list = field(default_factory=list)      # keys of prior confirmed findings no longer confirmed
    persisting: list = field(default_factory=list)
    introduced: list = field(default_factory=list)    # confirmed keys that were not in the prior verdict


# ------------------------------------------------------------------ schema metadata
_NAMEISH = re.compile(r"(^|_)(name|title|label|email|code)$")


class Meta:
    """Authorized table metadata: types, primary keys, FKs and (optionally, from DDL) NOT NULL."""

    def __init__(self, tables: list, ddl: Optional[str] = None):
        self.tables = {t["table_id"]: t for t in tables}
        self.allowed = set(self.tables)
        self.notnull: dict = {}
        if ddl:
            try:
                for st in sqlglot.parse(ddl, read="postgres"):
                    if isinstance(st, exp.Create) and isinstance(st.this, exp.Schema):
                        tb = st.this.this
                        tid = f"{tb.db}.{tb.name}"
                        for cd in st.this.expressions:
                            if isinstance(cd, exp.ColumnDef) and any(isinstance(c.kind, (exp.NotNullColumnConstraint, exp.PrimaryKeyColumnConstraint)) for c in cd.args.get("constraints") or []):
                                self.notnull.setdefault(tid, set()).add(cd.name)
            except Exception:  # noqa: BLE001
                self.notnull = {}

    def pk(self, tid) -> list:
        return list((self.tables.get(tid) or {}).get("primary_key") or [])

    def col_type(self, tid, col) -> str:
        for c in (self.tables.get(tid) or {}).get("columns", []):
            if c["name"] == col:
                return str(c.get("data_type", "")).lower()
        return ""

    def nullable(self, tid, col) -> bool:
        return col not in self.pk(tid) and col not in self.notnull.get(tid, set())

    def has_col(self, tid, col) -> bool:
        return any(c["name"] == col for c in (self.tables.get(tid) or {}).get("columns", []))


# ------------------------------------------------------------------ AST helpers
def _conj(node) -> list:
    if node is None:
        return []
    if isinstance(node, exp.Paren) and isinstance(node.this, exp.And):
        return _conj(node.this)
    if isinstance(node, exp.And):
        return _conj(node.this) + _conj(node.expression)
    return [node]


def _and(conds: list):
    return exp.and_(*[c.copy() for c in conds]) if conds else None


def _owner(node):
    p = node.parent
    while p is not None and not isinstance(p, exp.Select):
        p = p.parent
    return p


def _cols(node) -> list:
    return list(node.find_all(exp.Column)) if node is not None else []


def _sql(n) -> str:
    return n.sql(dialect="postgres")


def _date_lit(n) -> Optional[str]:
    if isinstance(n, exp.Cast):
        n = n.this
    if isinstance(n, exp.Literal) and n.is_string and re.fullmatch(r"\d{4}-\d{2}-\d{2}", n.this):
        return n.this
    return None


_CMP = (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.In, exp.Like, exp.ILike, exp.Between)


def _null_rejecting(c, alias) -> bool:
    """A conjunct that is false/unknown whenever the optional-side alias is all-NULL: a plain comparison on its columns, not an IS NULL / COALESCE / OR / CASE form."""
    if not any(col.table == alias for col in _cols(c)):
        return False
    if c.find(exp.Is, exp.Coalesce, exp.Case, exp.Or):
        return False
    core = c.this if isinstance(c, exp.Not) else c
    return isinstance(core, _CMP)


def _is_null_on(c, alias) -> Optional[exp.Column]:
    if isinstance(c, exp.Is) and isinstance(c.expression, exp.Null) and isinstance(c.this, exp.Column) and c.this.table == alias:
        return c.this
    return None


class _SelectCtx:
    """Joins, edges and uniqueness facts of one SELECT."""

    def __init__(self, sc, meta: Meta):
        self.sc, self.s, self.meta = sc, sc.expression, meta
        self.alias_tid, self.opaque = {}, set()
        for al, src in sc.sources.items():
            if isinstance(src, exp.Table):
                self.alias_tid[al] = f"{src.db}.{src.name}"
            else:
                self.opaque.add(al)
        self.order = []                       # aliases in FROM/JOIN order
        self.sides = {}                       # alias -> JOIN side (LEFT/RIGHT/FULL/'')
        self.on_conds = {}
        frm = self.s.args.get(_FROM)
        if frm is not None:
            al = frm.this.alias_or_name
            self.order.append(al); self.sides[al] = ""
        self.joins = list(self.s.args.get("joins") or [])
        where = _conj(self.s.args["where"].this) if self.s.args.get("where") else []
        self.where = where
        self.pair_nodes, edges = set(), {}
        for j in self.joins:
            al = j.alias_or_name
            self.order.append(al); self.sides[al] = (j.side or "").upper()
            on = j.args.get("on")
            self.on_conds[al] = _conj(on) if on is not None else []
            src = self.on_conds[al]
            if not src and not j.args.get("using"):                       # comma / cross join: equalities in WHERE play the join role
                src = where
            for c in src:
                self._pair(c, edges)
        self.edges = edges                    # frozenset({a,b}) -> {a: set(cols), b: set(cols)}

    def _pair(self, c, edges):
        if isinstance(c, exp.EQ) and isinstance(c.this, exp.Column) and isinstance(c.expression, exp.Column):
            a, b = c.this, c.expression
            if a.table in self.sc.sources and b.table in self.sc.sources and a.table != b.table:
                e = edges.setdefault(frozenset((a.table, b.table)), {a.table: set(), b.table: set()})
                e[a.table].add(a.name); e[b.table].add(b.name)
                self.pair_nodes.add(id(c))

    def unique(self, alias, cols) -> bool:
        """True when the alias's join columns are unique in it (a PK subset). Unknown / derived relations are treated as unique (conservative: no finding)."""
        tid = self.alias_tid.get(alias)
        if tid is None:
            return True
        pk = self.meta.pk(tid)
        return True if not pk else set(pk) <= set(cols)

    def component(self, start, banned) -> set:
        seen, todo = {start}, [start]
        while todo:
            x = todo.pop()
            for pair in self.edges:
                if pair == banned or x not in pair:
                    continue
                (y,) = pair - {x}
                if y not in seen:
                    seen.add(y); todo.append(y)
        return seen

    def multipliers(self) -> list:
        """[(many_alias, one_side_aliases, many_side_aliases, one_alias)] : joining many_alias duplicates every row of one_side_aliases."""
        out = []
        for pair, cols in self.edges.items():
            a, b = tuple(pair)
            for u, v in ((a, b), (b, a)):
                if not self.unique(v, cols[v]):
                    out.append((v, self.component(u, pair), self.component(v, pair), u))
        return out

    def used_outside_joins(self) -> dict:
        """alias -> number of column references outside the equi-join conditions."""
        n: dict = {}
        for c in self.s.find_all(exp.Column):
            if _owner(c) is not self.s or (isinstance(c.parent, exp.EQ) and id(c.parent) in self.pair_nodes):
                continue
            n[c.table] = n.get(c.table, 0) + 1
        return n


# ------------------------------------------------------------------ evidence runner
class EvidenceError(Exception):
    pass


class _Ev:
    def __init__(self, run: RunReadonly, allowed: set, budget: int):
        self.run, self.allowed, self.budget = run, allowed, budget
        self.queries: list = []
        self.ms = 0.0

    def q(self, node) -> list:
        sql = node if isinstance(node, str) else _sql(node)
        if len(self.queries) >= self.budget:
            raise EvidenceError("evidence budget exhausted")
        why = check_sql(sql, self.allowed)
        if why:
            raise EvidenceError(f"evidence query refused: {why}")
        t0 = time.perf_counter()
        try:
            _cols_, rows = self.run(sql)
        except Exception as e:  # noqa: BLE001
            self.queries.append(sql); self.ms += (time.perf_counter() - t0) * 1000
            raise EvidenceError(f"evidence query failed: {str(e)[:100]}") from e
        self.queries.append(sql); self.ms += (time.perf_counter() - t0) * 1000
        return [list(r) for r in rows]


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


# ------------------------------------------------------------------ static detectors
class _Static:
    def __init__(self, tree, root_scope, meta: Meta, samples: dict, expect: Optional[list], tie_policy: str = "arbitrary", v2: bool = True):
        self.tree, self.root, self.meta, self.samples, self.expect = tree, root_scope, meta, samples or {}, expect
        self.tie_policy = tie_policy
        self.v2_shape = v2
        self.out: list = []

    def run(self) -> list:
        scopes = [sc for sc in self.root.traverse() if isinstance(sc.expression, exp.Select)]
        for sc in scopes:
            ctx = _SelectCtx(sc, self.meta)
            self.fanout(ctx)
            self.scope(ctx)
            self.temporal(ctx)
            self.stored(ctx)
            self.not_in(ctx)
            self.topn(ctx)
            self.window_topn(ctx)
            self.identity(ctx)
            self.left_scope2(ctx)
            self.negation_in_subquery(ctx)
        self.shape()
        return self.out

    # -- probe plumbing -------------------------------------------------
    def _base(self, ctx, exprs, where=None, group=None, having=None):
        p = ctx.s.copy()
        for k in ("order", "limit", "offset", "having", "group", "distinct", "qualify", "windows"):
            p.set(k, None)
        p.set("expressions", [exp.maybe_parse(e, dialect="postgres") if isinstance(e, str) else e for e in exprs])
        p.set("where", exp.Where(this=where) if where is not None else None)
        if group:
            p.set("group", exp.Group(expressions=[g.copy() for g in group]))
        if having is not None:
            p.set("having", exp.Having(this=having))
        if p is not self.tree and self.tree.args.get(_WITH) is not None and p.args.get(_WITH) is None:
            p.set(_WITH, self.tree.args[_WITH].copy())
        return p

    def _standalone(self, ctx) -> bool:
        return not ctx.sc.external_columns

    def add(self, **kw):
        self.out.append(Finding(**kw))

    # -- C3: aggregation grain / fan-out ---------------------------------
    def fanout(self, ctx: _SelectCtx):
        mults = ctx.multipliers()
        used = ctx.used_outside_joins()
        seen = set()
        groups = list(ctx.s.args["group"].expressions) if ctx.s.args.get("group") else []
        gal = {c.table for g in groups for c in _cols(g)}          # grouping aliases
        base = ctx.order[0] if ctx.order else None
        for agg in ctx.s.find_all(exp.AggFunc):
            if _owner(agg) is not ctx.s or agg.find_ancestor(exp.Window):
                continue
            arg = agg.this
            distinct = isinstance(arg, exp.Distinct)
            if isinstance(agg, exp.Count) and distinct:
                self.count_distinct_nonkey(ctx, agg, arg, groups)
                continue
            if not isinstance(agg, (exp.Count, exp.Sum, exp.Avg)):
                continue
            star = isinstance(agg, exp.Count) and (arg is None or isinstance(arg, exp.Star) or (isinstance(arg, exp.Literal) and not arg.is_string))
            if isinstance(arg, exp.Distinct):
                continue
            S = {c.table for c in _cols(arg)} & set(ctx.sc.sources)
            if not star and not S:
                continue
            for many, one_side, many_side, u in mults:
                if star:
                    # COUNT(*) counts rows of the FROM relation: a one-to-many join that is only an existence test (its relation is referenced nowhere else)
                    # repeats those rows. A child that is filtered, grouped or selected is part of the counted grain and is not flagged.
                    if base is None or base in gal or base not in one_side or many_side & (gal | {base}) or any(used.get(x, 0) for x in many_side):
                        continue
                    tag, owner_alias, expr = "count_star", base, None
                else:
                    if many in S or S & many_side or not (S & one_side):
                        continue
                    owner_alias = sorted(S & one_side)[0]
                    tag, expr = "measure", arg
                key = f"fanout:{tag}:{agg.sql()}:{many}"
                if key in seen:
                    continue
                seen.add(key)
                tid = ctx.alias_tid.get(many, many)
                what = (f"{_sql(agg)} counts {ctx.alias_tid.get(owner_alias, owner_alias)} rows but the join to {tid}, referenced nowhere else, repeats each of them once per matching row"
                        if star else f"{_sql(agg)} aggregates a column of {ctx.alias_tid.get(owner_alias, owner_alias)} after the one-to-many join to {tid}, so each value is repeated once per matching row")
                self.add(cls="fanout", code="fanout_" + tag, tier="candidate", key=key, msg=what,
                         probe=self._fanout_probe(ctx, owner_alias, expr, groups, tid))

    def _fanout_probe(self, ctx, owner, expr, groups, many_tid):
        def probe(ev: _Ev):
            tid = ctx.alias_tid.get(owner)
            pk = self.meta.pk(tid) if tid else []
            if not pk or not self._standalone(ctx):
                return "inconclusive", {"reason": "no primary key on the aggregated relation" if not pk else "correlated select"}
            pkx = ", ".join(f"{owner}.{c}" for c in pk)
            pkx = f"({pkx})" if len(pk) > 1 else pkx
            if expr is None:
                n, d = "COUNT(*)", f"COUNT(DISTINCT {pkx})"
            else:
                e = _sql(expr)
                n, d = f"COUNT({e})", f"COUNT(DISTINCT CASE WHEN {e} IS NOT NULL THEN {pkx} END)"
            sel = self._base(ctx, ([g for g in groups] if groups else []) + [f"{n} AS n_rows", f"{d} AS n_distinct"],
                             where=_and(ctx.where) if ctx.where else None, group=groups or None,
                             having=exp.maybe_parse(f"{n} > {d}", dialect="postgres"))
            sel.set("limit", exp.Limit(expression=exp.Literal.number(5)))
            rows = ev.q(sel)
            if rows:
                r = rows[0]
                return "confirmed", {"groups_with_duplicates": len(rows), "example_rows": _num(r[-2]), "example_distinct_keys": _num(r[-1]), "relation": many_tid,
                                     "owner": owner, "owner_pk": list(pk), "measure": None if expr is None else _sql(expr)}
            return "refuted", {"groups_with_duplicates": 0}
        return probe

    def count_distinct_nonkey(self, ctx, agg, arg, groups):
        ex = arg.expressions[0] if arg.expressions else None
        if not isinstance(ex, exp.Column):
            return
        tid = ctx.alias_tid.get(ex.table)
        if not tid or not self.meta.pk(tid) or ex.name in self.meta.pk(tid) or not _NAMEISH.search(ex.name):
            return
        key = f"fanout:count_distinct_nonkey:{ex.sql()}"

        def probe(ev: _Ev):
            pk = self.meta.pk(tid)
            pkx = ", ".join(f"{ex.table}.{c}" for c in pk)
            pkx = f"({pkx})" if len(pk) > 1 else pkx
            a, b = f"COUNT(DISTINCT {_sql(ex)})", f"COUNT(DISTINCT CASE WHEN {_sql(ex)} IS NOT NULL THEN {pkx} END)"
            sel = self._base(ctx, groups + [f"{a} AS n_names", f"{b} AS n_entities"], where=_and(ctx.where), group=groups or None, having=exp.maybe_parse(f"{a} < {b}", dialect="postgres"))
            sel.set("limit", exp.Limit(expression=exp.Literal.number(5)))
            rows = ev.q(sel)
            return ("confirmed", {"collisions_groups": len(rows), "example": [_num(rows[0][-2]), _num(rows[0][-1])]}) if rows else ("refuted", {})
        self.add(cls="fanout", code="count_distinct_nonkey", tier="candidate", key=key, probe=probe,
                 msg=f"{_sql(agg)} counts distinct values of {ex.name}, which is not a key of {tid}: different entities with the same value collapse into one")

    # -- C3: relationship / predicate scope --------------------------------
    def scope(self, ctx: _SelectCtx):
        s = ctx.s
        for al in ctx.order:
            if ctx.sides.get(al) != "LEFT":
                continue
            tid = ctx.alias_tid.get(al)
            jcols = set()
            for pair, cols in ctx.edges.items():
                if al in pair:
                    jcols |= cols[al]
            bad = [c for c in ctx.where if _null_rejecting(c, al)]
            isnull = [(c, _is_null_on(c, al)) for c in ctx.where if _is_null_on(c, al) is not None]
            if bad and isnull:
                self.add(cls="scope", code="antijoin_contradiction", tier="definite", structural=True, key=f"scope:contradiction:{al}",
                         msg=f"WHERE requires {al}.<col> IS NULL (anti-join on the LEFT JOIN) and also a non-null comparison on {al}: no row can satisfy both, the result is empty",
                         probe=None)
            elif bad:
                others = [c for c in ctx.where if c not in bad]
                ref = (sorted(jcols) or ctx.meta.pk(tid) if tid else None)
                self.add(cls="scope", code="left_join_where_inner", tier="candidate", key=f"scope:leftwhere:{al}",
                         msg=f"WHERE filters the optional side {al} of a LEFT JOIN ({'; '.join(_sql(c) for c in bad)}): rows without a match are discarded, the LEFT JOIN behaves as an INNER JOIN",
                         probe=self._leftwhere_probe(ctx, al, sorted(jcols), others))
            for c, col in isnull:
                if tid and col.name not in jcols and col.name not in self.meta.pk(tid) and not bad:
                    self.add(cls="scope", code="antijoin_nonkey_null", tier="candidate", key=f"scope:antinull:{al}.{col.name}",
                             msg=f"anti-join test {al}.{col.name} IS NULL is on a nullable non-key column: matched rows whose {col.name} is NULL are treated as 'no match'",
                             probe=self._antinull_probe(ctx, al, sorted(jcols), col, [x for x in ctx.where if x is not c]))
        self.negation_over_many(ctx)

    def _leftwhere_probe(self, ctx, al, jcols, others):
        def probe(ev: _Ev):
            if not jcols or not self._standalone(ctx):
                return "inconclusive", {"reason": "no equi-join column on the optional side"}
            cond = _and(others + [exp.condition(f"{al}.{jcols[0]} IS NULL")])
            sel = self._base(ctx, ["COUNT(*) AS n"], where=cond)
            n = _num(ev.q(sel)[0][0])
            return ("confirmed", {"rows_without_match_discarded": n}) if n > 0 else ("refuted", {"rows_without_match_discarded": 0})
        return probe

    def _antinull_probe(self, ctx, al, jcols, col, others):
        def probe(ev: _Ev):
            if not jcols or not self._standalone(ctx):
                return "inconclusive", {"reason": "no equi-join column"}
            cond = _and(others + [exp.condition(f"{al}.{jcols[0]} IS NOT NULL"), exp.condition(f"{_sql(col)} IS NULL")])
            n = _num(ev.q(self._base(ctx, ["COUNT(*) AS n"], where=cond))[0][0])
            return ("confirmed", {"matched_rows_with_null_value": n}) if n > 0 else ("refuted", {"matched_rows_with_null_value": 0})
        return probe

    def negation_over_many(self, ctx: _SelectCtx):
        used = ctx.used_outside_joins()
        for many, one_side, many_side, u in ctx.multipliers():
            for c in ctx.where:
                core = c.this if isinstance(c, exp.Not) else c
                neg = isinstance(c, exp.Not) or isinstance(core, exp.NEQ)
                cc = _cols(c)
                if not neg or not cc or any(x.table != many for x in cc) or not isinstance(core, (exp.NEQ, exp.In, exp.Like, exp.ILike, exp.EQ)):
                    continue
                if isinstance(c, exp.Not) and isinstance(core, exp.In) and core.args.get("query") is not None:
                    continue
                # the many-side relation must exist only for this filter (otherwise rows of it are the answer grain)
                if sum(v for a, v in used.items() if a in many_side) != len(cc):
                    continue
                self.add(cls="scope", code="negation_over_one_to_many", tier="candidate", key=f"scope:negmany:{many}:{c.sql()}",
                         msg=f"'{_sql(c)}' is applied to rows of {ctx.alias_tid.get(many, many)}, a one-to-many child of {ctx.alias_tid.get(u, u)}: this keeps parents having ANY non-matching child, it does not mean 'has no matching child' (use NOT EXISTS)",
                         probe=self._negmany_probe(ctx, u, c, [x for x in ctx.where if x is not c]))

    def _negmany_probe(self, ctx, u, c, others):
        def probe(ev: _Ev):
            tid = ctx.alias_tid.get(u)
            pk = self.meta.pk(tid) if tid else []
            if not pk or not self._standalone(ctx):
                return "inconclusive", {"reason": "no primary key on the parent"}
            pkx = [exp.column(k, table=u) for k in pk]
            inner = self._base(ctx, pkx, where=_and(others), group=pkx,
                               having=exp.maybe_parse(f"BOOL_OR({_sql(c)}) AND BOOL_OR(NOT ({_sql(c)}))", dialect="postgres"))
            n = _num(ev.q(f"SELECT COUNT(*) FROM ({_sql(inner)}) AS t")[0][0])
            return ("confirmed", {"parents_with_both_matching_and_non_matching_children": n}) if n > 0 else ("refuted", {"parents_with_both": 0})
        return probe

    def not_in(self, ctx: _SelectCtx):
        for n in ctx.s.find_all(exp.Not):
            inn = n.this
            if _owner(n) is not ctx.s or not isinstance(inn, exp.In) or inn.args.get("query") is None:
                continue
            sub = inn.args["query"]
            sub = sub.this if isinstance(sub, exp.Subquery) else sub
            if not isinstance(sub, exp.Select) or len(sub.expressions) != 1:
                continue
            e = sub.expressions[0]
            e = e.this if isinstance(e, exp.Alias) else e
            if not isinstance(e, exp.Column):
                continue
            sc = next((x for x in self.root.traverse() if x.expression is sub), None)
            if sc is None:
                continue
            tid = {al: f"{t.db}.{t.name}" for al, t in sc.sources.items() if isinstance(t, exp.Table)}.get(e.table)
            if not tid or not self.meta.nullable(tid, e.name):
                continue
            key = f"scope:notin:{tid}.{e.name}"

            def probe(ev: _Ev, sub=sub, e=e, tid=tid, sc=sc):
                p = sub.copy()
                for k in ("order", "limit", "offset", "having", "group", "distinct"):
                    p.set(k, None)
                if sc.external_columns:                         # correlated: table-level over-approximation
                    t = e.table
                    q = f"SELECT COUNT(*) FROM {tid} WHERE {e.name} IS NULL"
                else:
                    w = [x for x in _conj(sub.args["where"].this)] if sub.args.get("where") else []
                    p.set("expressions", [exp.maybe_parse("COUNT(*) AS n", dialect="postgres")])
                    p.set("where", exp.Where(this=_and(w + [exp.condition(f"{_sql(e)} IS NULL")])))
                    if self.tree.args.get(_WITH) is not None:
                        p.set(_WITH, self.tree.args[_WITH].copy())
                    q = p
                n = _num(ev.q(q)[0][0])
                return ("confirmed", {"null_values_in_subquery": n, "scope": "table" if sc.external_columns else "subquery"}) if n > 0 else ("refuted", {"null_values_in_subquery": 0})
            self.add(cls="scope", code="not_in_nullable", tier="candidate", key=key, probe=probe,
                     msg=f"NOT IN over {tid}.{e.name}, a nullable column: a single NULL makes the predicate unknown for every row and the result empty (use NOT EXISTS or filter NULLs)")

    # -- C3: temporal boundary shape ---------------------------------------
    def temporal(self, ctx: _SelectCtx):
        for c in ctx.where:
            self._temporal_conj(ctx, c)

    def _tcol(self, ctx, n):
        if isinstance(n, exp.Column) and n.table in ctx.alias_tid:
            tid = ctx.alias_tid[n.table]
            return n, tid, self.meta.col_type(tid, n.name)
        return None

    def _temporal_conj(self, ctx, c):
        others = [x for x in ctx.where if x is not c]
        key0 = c.sql()
        if isinstance(c, exp.Between):
            t = self._tcol(ctx, c.this)
            hi = _date_lit(c.args.get("high"))
            if t and hi and t[2].startswith("timestamp"):
                self.add(cls="temporal", code="timestamp_end_truncated", tier="candidate", key=f"temporal:end:{key0}", probe=self._edge_probe(ctx, t[0], hi, others, "after_midnight"),
                         msg=f"BETWEEN ... AND '{hi}' on the timestamp column {t[0].name} stops at 00:00 of that day: events later on {hi} are excluded")
            return
        if not isinstance(c, (exp.EQ, exp.GT, exp.GTE, exp.LT, exp.LTE)):
            return
        t = self._tcol(ctx, c.this)
        if t is None:
            return
        col, tid, ty = t
        lit = _date_lit(c.expression)
        if lit and ty.startswith("timestamp"):
            if isinstance(c, (exp.LTE, exp.EQ)):
                self.add(cls="temporal", code="timestamp_end_truncated" if isinstance(c, exp.LTE) else "timestamp_equals_date", tier="candidate", key=f"temporal:{type(c).__name__}:{key0}",
                         probe=self._edge_probe(ctx, col, lit, others, "after_midnight"),
                         msg=f"'{_sql(c)}' compares the timestamp column {col.name} with a date: rows later on {lit} do not match")
                return
        if lit and (ty == "date" or ty.startswith("timestamp")):
            # half-open ranges (>= a AND < b) are the recommended form: only an exclusive LOWER bound, or an exclusive upper bound paired with an exclusive lower bound, is suspect
            paired = any(isinstance(x, exp.GT) and isinstance(x.this, exp.Column) and x.this.sql() == col.sql() and _date_lit(x.expression) for x in ctx.where)
            if isinstance(c, exp.GT) or (isinstance(c, exp.LT) and paired):
                side = "lower" if isinstance(c, exp.GT) else "upper"
                self.add(cls="temporal", code="exclusive_boundary", tier="candidate", key=f"temporal:excl:{key0}", probe=self._edge_probe(ctx, col, lit, others, "on_edge"),
                         msg=f"'{_sql(c)}' is an exclusive {side} bound: rows exactly on {lit} are excluded (confirm the question did not say inclusive: from / through / on or after)")
            return
        r = c.expression
        if isinstance(c, (exp.GT, exp.GTE)) and isinstance(r, exp.Sub) and isinstance(r.expression, exp.Interval) and (isinstance(r.this, (exp.CurrentDate, exp.CurrentTimestamp)) or "NOW" in r.this.sql().upper()):
            iv = r.expression
            self.add(cls="temporal", code="rolling_vs_calendar", tier="candidate", key=f"temporal:rolling:{key0}", probe=self._rolling_probe(ctx, col, r, iv, others),
                     msg=f"'{_sql(c)}' is a rolling window anchored at the current instant; a question about 'last N months / this month' usually means whole calendar periods (date_trunc)")

    def _edge_probe(self, ctx, col, lit, others, mode):
        def probe(ev: _Ev):
            if not self._standalone(ctx):
                return "inconclusive", {"reason": "correlated select"}
            d = f"CAST('{lit}' AS TIMESTAMP)"
            if mode == "after_midnight":
                extra = exp.condition(f"{_sql(col)} > {d} AND {_sql(col)} < {d} + INTERVAL '1 day'")
            else:
                extra = exp.condition(f"CAST({_sql(col)} AS DATE) = CAST('{lit}' AS DATE)")
            n = _num(ev.q(self._base(ctx, ["COUNT(*) AS n"], where=_and(others + [extra])))[0][0])
            return ("confirmed", {"edge_rows_affected": n, "edge_date": lit}) if n > 0 else ("refuted", {"edge_rows_affected": 0, "edge_date": lit})
        return probe

    def _rolling_probe(self, ctx, col, r, iv, others):
        def probe(ev: _Ev):
            if not self._standalone(ctx):
                return "inconclusive", {"reason": "correlated select"}
            unit = (iv.args.get("unit").name if iv.args.get("unit") is not None else "").lower().rstrip("s") or "day"
            if unit not in ("day", "week", "month", "quarter", "year"):
                return "inconclusive", {"reason": "unsupported unit"}
            roll = ev.q(self._base(ctx, ["COUNT(*) AS n"], where=_and(others + [exp.condition(f"{_sql(col)} >= {_sql(r)}")])))
            cal = ev.q(self._base(ctx, ["COUNT(*) AS n"], where=_and(others + [exp.condition(f"{_sql(col)} >= DATE_TRUNC('{unit}', {_sql(r.this)}) - {_sql(iv)}")])))
            a, b = _num(roll[0][0]), _num(cal[0][0])
            return ("confirmed", {"rows_rolling": a, "rows_calendar": b}) if a != b else ("refuted", {"rows_rolling": a, "rows_calendar": b})
        return probe

    # -- C3: stored-value semantics -------------------------------------------
    def stored(self, ctx: _SelectCtx):
        for c in ctx.where:
            col, vals = None, []
            if isinstance(c, exp.EQ) and isinstance(c.this, exp.Column) and isinstance(c.expression, exp.Literal) and c.expression.is_string:
                col, vals = c.this, [c.expression.this]
            elif isinstance(c, exp.In) and isinstance(c.this, exp.Column) and c.args.get("expressions") and all(isinstance(x, exp.Literal) and x.is_string for x in c.args["expressions"]):
                col, vals = c.this, [x.this for x in c.args["expressions"]]
            if col is None or col.table not in ctx.alias_tid:
                continue
            tid = ctx.alias_tid[col.table]
            if not self.meta.col_type(tid, col.name).startswith(("text", "char", "varchar")):
                continue
            stored = (self.samples.get(tid) or {}).get(col.name)
            missing = [v for v in vals if stored is not None and v not in stored]
            if stored is not None and not missing:
                continue
            tier = "definite" if missing else "probe"
            check = missing or vals
            self.add(cls="stored_value", code="value_not_stored", tier=tier, key=f"stored:{tid}.{col.name}:{'|'.join(check)}", probe=self._stored_probe(tid, col.name, check),
                     msg=(f"{_sql(c)}: {', '.join(repr(v) for v in missing)} is not among the stored values of {tid}.{col.name} ({', '.join(stored)})" if missing
                          else f"{_sql(c)}: literal not verified against stored values of {tid}.{col.name}"))

    def _stored_probe(self, tid, col, vals):
        def probe(ev: _Ev):
            lits = ", ".join("'" + v.replace("'", "''") + "'" for v in vals)
            absent = []
            near = {}
            for v in vals:
                n = _num(ev.q(f"SELECT COUNT(*) FROM {tid} WHERE {col} = '{v.replace(chr(39), chr(39) * 2)}'")[0][0])
                if n == 0:
                    absent.append(v)
            if not absent:
                return "refuted", {"stored": True}
            for v in absent:
                esc = v.replace("'", "''")
                rows = ev.q(f"SELECT DISTINCT {col} FROM {tid} WHERE LOWER({col}) = LOWER('{esc}') OR {col} ILIKE '%{esc}%' OR '{esc}' ILIKE '%' || {col} || '%' LIMIT 5")
                near[v] = [r[0] for r in rows]
            return "confirmed", {"never_stored": absent, "stored_near_matches": near}
        return probe

    # -- 2.0: top-N with ties, NULL ordering ------------------------------------
    @staticmethod
    def _int(n) -> Optional[int]:
        return int(n.this) if isinstance(n, exp.Literal) and not n.is_string and re.fullmatch(r"\d+", n.this) else None

    def _order_keys(self, s) -> Optional[list]:
        """ORDER BY keys of a select as expressions (select aliases and ordinals resolved); None when a key is not resolvable."""
        al = {(e.alias or ""): e.this for e in s.expressions if isinstance(e, exp.Alias)}
        out = []
        for o in s.args["order"].expressions:
            k = o.this
            if isinstance(k, exp.Column) and not k.table and k.name in al:
                k = al[k.name]
            elif isinstance(k, exp.Literal) and not k.is_string and 1 <= int(k.this) <= len(s.expressions):
                e = s.expressions[int(k.this) - 1]; k = e.this if isinstance(e, exp.Alias) else e
            elif isinstance(k, exp.Column) and not k.table:
                return None
            if k.find(exp.Window):
                return None
            out.append((k.copy(), o))
        return out

    def topn(self, ctx: _SelectCtx):
        s = ctx.s
        lim = s.args.get("limit")
        if lim is None or not s.args.get("order") or s.args.get("distinct") or not self._standalone(ctx):
            return
        n = self._int(lim.expression)
        off = self._int(s["offset"].expression) if s.args.get("offset") is not None else 0
        if not n or off is None:
            return
        keys = self._order_keys(s)
        if not keys:
            return
        k0 = keys[0][0]
        if isinstance(k0, exp.Literal) or not (k0.find(exp.Column) or k0.find(exp.AggFunc)):
            return
        code_key = f"topn:{_sql(s.args['order'])}:{n}"
        probe = self._topn_probe(ctx, keys, n, off)
        self.add(cls="ranking", code="topn_tie_cut", tier="probe", key=code_key, probe=probe,
                 msg=f"LIMIT {n} on ORDER BY {', '.join(_sql(k) for k, _ in keys)}: rows tied with the last returned row can be cut off or kept arbitrarily")
        o0 = keys[0][1]
        k0n = k0
        if o0.args.get("desc") and o0.args.get("nulls_first") and not (isinstance(k0n, exp.Column) and k0n.table in ctx.alias_tid and not self.meta.nullable(ctx.alias_tid[k0n.table], k0n.name)):
            self.add(cls="ranking", code="order_nulls_first", tier="probe", key=f"nullsfirst:{_sql(k0)}",
                     msg=f"ORDER BY {_sql(k0)} DESC puts NULLs first in PostgreSQL: with LIMIT the top rows can be rows without a value",
                     probe=self._nulls_probe(ctx, k0))

    def _lead(self, ctx, keys) -> int:
        """Number of leading ORDER BY keys that are the ranking measure: trailing keys that are a primary key or a text column (alphabetical / id tie-breaks) are not."""
        def tiebreak(k):
            if not isinstance(k, exp.Column) or k.table not in ctx.alias_tid:
                return False
            tid = ctx.alias_tid[k.table]
            return k.name in self.meta.pk(tid) or self.meta.col_type(tid, k.name).startswith(("text", "char", "varchar"))
        n = len(keys)
        while n > 1 and tiebreak(keys[n - 1][0]):
            n -= 1
        return n

    def _topn_probe(self, ctx, keys, n, off):
        lead = self._lead(ctx, keys)
        nested = ctx.s is not self.tree

        def probe(ev: _Ev):
            p = ctx.s.copy()
            outs = [e.this.copy() if isinstance(e, exp.Alias) else e.copy() for e in ctx.s.expressions] if nested else []
            p.set("expressions", [exp.alias_(k.copy(), f"k{i}") for i, (k, _) in enumerate(keys)] + [exp.alias_(o, f"o{i}") for i, o in enumerate(outs)])
            ordered = []
            for k, o in keys:                                   # ORDER BY with select aliases resolved (the select list is replaced above)
                o2 = o.copy(); o2.set("this", k.copy()); ordered.append(o2)
            p.set("order", exp.Order(expressions=ordered))
            p.set("limit", exp.Limit(expression=exp.Literal.number(2)))
            p.set("offset", exp.Offset(expression=exp.Literal.number(off + n - 1)))
            if self.tree.args.get(_WITH) is not None and p.args.get(_WITH) is None:
                p.set(_WITH, self.tree.args[_WITH].copy())
            rows = ev.q(p)
            if len(rows) < 2:
                return "refuted", {"rows_after_cut": 0}
            a, b = rows
            eq = lambda x, y: x is not None and x == y  # noqa: E731
            nk = len(keys)
            prim = all(eq(x, y) for x, y in zip(a[:lead], b[:lead]))
            full = all(x == y for x, y in zip(a[:nk], b[:nk])) and a[0] is not None
            if not prim:
                return "refuted", {"tie_at_boundary": False}
            if nested and a[nk:] == b[nk:]:                      # a scalar / IN subquery whose value does not depend on which tied row is picked
                return "refuted", {"tie_at_boundary": True, "tied_rows_identical_in_output": True}
            ev_ = {"tie_at_boundary": True, "boundary_value": str(a[0])[:40], "order_fully_tied": bool(full), "explicit_tiebreak": not full, "limit": n}
            if full or self.tie_policy == "any":
                return "confirmed", ev_
            return "inconclusive", {**ev_, "reason": "tie resolved by an explicit tie-break (policy 'arbitrary')"}
        return probe

    def _nulls_probe(self, ctx, key):
        def probe(ev: _Ev):
            groups = list(ctx.s.args["group"].expressions) if ctx.s.args.get("group") else []
            inner = self._base(ctx, [exp.alias_(key.copy(), "k0")], where=_and(ctx.where) if ctx.where else None, group=groups or None,
                               having=ctx.s.args["having"].this.copy() if ctx.s.args.get("having") else None)
            n = _num(ev.q(f"SELECT COUNT(*) FROM ({_sql(inner)}) AS t WHERE k0 IS NULL")[0][0])
            return ("confirmed", {"null_sort_rows": n}) if n > 0 else ("refuted", {"null_sort_rows": 0})
        return probe

    def window_topn(self, ctx: _SelectCtx):
        """ROW_NUMBER() ... filtered by <= N in an enclosing select: ties at the cut are kept/dropped arbitrarily."""
        for al, src in ctx.sc.sources.items():
            if isinstance(src, exp.Table) or not hasattr(src, "expression") or not isinstance(src.expression, exp.Select):
                continue
            inner = src.expression
            rn_cols = {e.alias: e.this for e in inner.expressions if isinstance(e, exp.Alias) and isinstance(e.this, exp.Window) and isinstance(e.this.this, exp.RowNumber)}
            for c in ctx.where:
                if not isinstance(c, (exp.LTE, exp.LT)) or not isinstance(c.this, exp.Column) or c.this.table != al or c.this.name not in rn_cols:
                    continue
                n = self._int(c.expression)
                if n is None:
                    continue
                n = n if isinstance(c, exp.LTE) else n - 1
                w = rn_cols[c.this.name]
                if n < 1 or not w.args.get("order") or inner.args.get("limit") is not None:
                    continue
                self.add(cls="ranking", code="window_tie_cut", tier="probe", key=f"windowtop:{al}.{c.this.name}:{n}",
                         msg=f"ROW_NUMBER() filtered with <= {n}: rows tied with row {n} on the ordering are cut off or kept arbitrarily (RANK() keeps ties)",
                         probe=self._window_probe(ctx, inner, _SelectCtx(src, self.meta), c.this.name, w, n))

    def _window_probe(self, ctx, inner, ictx, rn_alias, w, n):
        def probe(ev: _Ev):
            okeys = [(o.this, o) for o in w.args["order"].expressions]
            lead = self._lead(ictx, okeys)
            part = [x.copy() for x in (w.args.get("partition_by") or [])]
            order = w.args["order"]
            keys = order.expressions
            def rank_over(ks):
                spec = exp.Window(this=exp.Rank(), partition_by=[x.copy() for x in part], order=exp.Order(expressions=[k.copy() for k in ks]))
                return spec
            p = inner.copy()
            p.set("expressions", [e.copy() for e in inner.expressions] + [exp.alias_(rank_over(keys[:lead]), "__rk_primary"), exp.alias_(rank_over(keys), "__rk_full")])
            if self.tree.args.get(_WITH) is not None and p.args.get(_WITH) is None:
                p.set(_WITH, self.tree.args[_WITH].copy())
            q = (f"SELECT COUNT(*) FILTER (WHERE {rn_alias} > {n} AND __rk_primary <= {n}) AS prim, COUNT(*) FILTER (WHERE {rn_alias} > {n} AND __rk_full <= {n}) AS full_ FROM ({_sql(p)}) AS t")
            r = ev.q(q)[0]
            prim, full = _num(r[0]), _num(r[1])
            if full > 0 or (self.tie_policy == "any" and prim > 0):
                return "confirmed", {"tied_rows_cut": full or prim, "order_fully_tied": full > 0, "limit": n}
            if prim > 0:
                return "inconclusive", {"reason": "tie resolved by an explicit tie-break (policy 'arbitrary')", "tied_rows_cut": prim}
            return "refuted", {"tied_rows_cut": 0}
        return probe

    # -- 2.0: entity identity ----------------------------------------------------
    IDENTITY_MIN_DISTINCT_RATIO = 0.5
    _DESC = re.compile(r"(^|_)(name|title|label|email)$")

    def _descriptive(self, tid, col) -> bool:
        """A descriptive (non-key) text column of the entity itself: name/title/label/email whose prefix is not the stem of one of the table's own foreign keys (those name another entity)."""
        m = self._DESC.search(col)
        if not m or col in self.meta.pk(tid) or not self.meta.col_type(tid, col).startswith(("text", "char", "varchar")):
            return False
        prefix = col[:m.start(2)].rstrip("_")
        t = self.meta.tables.get(tid) or {}
        for fk in t.get("foreign_keys") or []:
            for c in fk.get("columns", []):
                if prefix and re.sub(r"_(id|key|no|code|fk)$", "", c) == prefix:
                    return False
        return True

    def identity(self, ctx: _SelectCtx):
        s = ctx.s
        if not self._standalone(ctx):
            return
        owned_agg = any(_owner(a) is s and not a.find_ancestor(exp.Window) for a in s.find_all(exp.AggFunc))
        if s.args.get("group") and owned_agg:
            groups = list(s.args["group"].expressions)
            by: dict = {}
            for g in groups:
                if isinstance(g, exp.Column) and g.table in ctx.alias_tid:
                    by.setdefault(g.table, []).append(g)
            for al, gs in by.items():
                tid = ctx.alias_tid[al]; pk = self.meta.pk(tid)
                if not pk or any(g.name in pk for g in gs):
                    continue
                desc = [g for g in gs if self._descriptive(tid, g.name)]
                if not desc:
                    continue
                self.add(cls="identity", code="group_key_nonunique", tier="probe", key=f"identity:group:{al}:{'|'.join(g.name for g in desc)}",
                         msg=f"grouped by {', '.join(_sql(g) for g in desc)}, a descriptive column that is not a key of {tid}: distinct entities that share the value are merged into one group",
                         probe=self._identity_probe(ctx, al, tid, pk, groups))
        elif s.args.get("distinct") and not s.args.get("group") and not owned_agg:
            outs = [e.this if isinstance(e, exp.Alias) else e for e in s.expressions]
            if not outs or not all(isinstance(o, exp.Column) and o.table in ctx.alias_tid for o in outs):
                return
            for al in {o.table for o in outs}:
                tid = ctx.alias_tid[al]; pk = self.meta.pk(tid)
                mine = [o for o in outs if o.table == al]
                if not pk or any(o.name in pk for o in mine) or not any(self._descriptive(tid, o.name) for o in mine):
                    continue
                self.add(cls="identity", code="distinct_nonkey", tier="probe", key=f"identity:distinct:{al}:{'|'.join(o.name for o in mine)}",
                         msg=f"SELECT DISTINCT {', '.join(_sql(o) for o in outs)} without a key of {tid}: distinct entities that share the displayed value collapse into one row",
                         probe=self._identity_probe(ctx, al, tid, pk, outs))

    def _identity_probe(self, ctx, al, tid, pk, groups):
        def probe(ev: _Ev):
            pkx = ", ".join(f"{al}.{c}" for c in pk)
            pkx = f"({pkx})" if len(pk) > 1 else pkx
            cnt = f"COUNT(DISTINCT {pkx})"
            sel = self._base(ctx, [g.copy() for g in groups] + [f"{cnt} AS n_entities"], where=_and(ctx.where) if ctx.where else None, group=groups,
                             having=exp.maybe_parse(f"{cnt} > 1", dialect="postgres"))
            sel.set("limit", exp.Limit(expression=exp.Literal.number(5)))
            rows = ev.q(sel)
            if not rows:
                return "refuted", {"groups_merging_entities": 0}
            # an identity column has mostly distinct values; a column whose values repeat across most entities is a category (grouping by it is the intent)
            dcols = [g for g in groups if isinstance(g, exp.Column) and g.table == al and self._descriptive(tid, g.name)]
            tup = ", ".join(_sql(g) for g in dcols)
            r = ev.q(self._base(ctx, [f"COUNT(DISTINCT ({tup})) AS n_values" if len(dcols) > 1 else f"COUNT(DISTINCT {tup}) AS n_values", f"COUNT(DISTINCT {pkx}) AS n_entities"],
                                where=_and(ctx.where) if ctx.where else None))[0]
            nv, ne = _num(r[0]), _num(r[1])
            ev_ = {"groups_merging_entities": len(rows), "example_entities_in_group": _num(rows[0][-1]), "entity": tid, "distinct_values": nv, "entities": ne}
            if ne and nv / ne >= self.IDENTITY_MIN_DISTINCT_RATIO:
                return "confirmed", ev_
            return "refuted", {**ev_, "reason": "the column behaves as a category (most values repeat across entities)"}
        return probe

    # -- 2.0: outer-join scope (counting NULL-extended rows, filters that cannot filter) ---
    def left_scope2(self, ctx: _SelectCtx):
        s = ctx.s
        if not self._standalone(ctx):
            return
        lefts = [al for al in ctx.order if ctx.sides.get(al) == "LEFT"]
        if not lefts:
            return
        aggs = [a for a in s.find_all(exp.Count) if _owner(a) is s and not a.find_ancestor(exp.Window)]
        for al in lefts:
            tid = ctx.alias_tid.get(al)
            jcols = sorted({c for pair, cols in ctx.edges.items() if al in pair for c in cols[al]})
            ref = (self.meta.pk(tid)[0] if tid and self.meta.pk(tid) else (jcols[0] if jcols else None))
            if ref is None:
                continue
            if any(_is_null_on(c, al) is not None for c in ctx.where):
                aggs_here = []                       # IS NULL on the optional side = anti-join: the NULL-extended rows are the intended population
            else:
                aggs_here = aggs
            for a in aggs_here:
                arg = a.this
                star = arg is None or isinstance(arg, exp.Star) or (isinstance(arg, exp.Literal) and not arg.is_string)
                if star:
                    self.add(cls="scope", code="left_join_count_star", tier="probe", key=f"scope:leftcount:{al}:{_sql(a)}",
                             msg=f"{_sql(a)} over a LEFT JOIN to {tid or al}: rows without a match are NULL-extended and still counted as one",
                             probe=self._leftcount_probe(ctx, al, ref))
                elif isinstance(arg, exp.Column) and arg.table == al and tid and arg.name not in jcols and arg.name not in self.meta.pk(tid) and self.meta.nullable(tid, arg.name):
                    self.add(cls="scope", code="left_join_count_nullable_col", tier="probe", key=f"scope:leftcountcol:{_sql(a)}",
                             msg=f"{_sql(a)} counts a nullable non-key column of the optional side {tid}: matched rows whose {arg.name} is NULL are not counted",
                             probe=self._leftnullcol_probe(ctx, al, ref, arg))
            # a filter on the preserved side written inside ON of the LEFT JOIN filters nothing
            for c in ctx.on_conds.get(al, []):
                if id(c) in ctx.pair_nodes or isinstance(c, exp.Or):
                    continue
                cols = _cols(c)
                if not cols or any(x.table == al or x.table not in ctx.sc.sources for x in cols) or c.find(exp.Subquery, exp.Exists):
                    continue
                self.add(cls="scope", code="left_join_on_left_filter", tier="probe", key=f"scope:onleft:{al}:{_sql(c)}",
                         msg=f"'{_sql(c)}' is in the ON clause of the LEFT JOIN to {al} but only involves the other side: it does not remove those rows, they stay in the result",
                         probe=self._onleft_probe(ctx, c))

    def _leftcount_probe(self, ctx, al, ref):
        def probe(ev: _Ev):
            cond = _and(list(ctx.where) + [exp.condition(f"{al}.{ref} IS NULL")])
            n = _num(ev.q(self._base(ctx, ["COUNT(*) AS n"], where=cond))[0][0])
            return ("confirmed", {"null_extended_rows_counted": n}) if n > 0 else ("refuted", {"null_extended_rows_counted": 0})
        return probe

    def _leftnullcol_probe(self, ctx, al, ref, col):
        def probe(ev: _Ev):
            cond = _and(list(ctx.where) + [exp.condition(f"{al}.{ref} IS NOT NULL"), exp.condition(f"{_sql(col)} IS NULL")])
            n = _num(ev.q(self._base(ctx, ["COUNT(*) AS n"], where=cond))[0][0])
            return ("confirmed", {"matched_rows_with_null_value": n}) if n > 0 else ("refuted", {"matched_rows_with_null_value": 0})
        return probe

    def _onleft_probe(self, ctx, c):
        def probe(ev: _Ev):
            cond = _and(list(ctx.where) + [exp.condition(f"NOT COALESCE({_sql(c)}, FALSE)")])
            n = _num(ev.q(self._base(ctx, ["COUNT(*) AS n"], where=cond))[0][0])
            return ("confirmed", {"rows_violating_the_filter_kept": n}) if n > 0 else ("refuted", {"rows_violating_the_filter_kept": 0})
        return probe

    def negation_in_subquery(self, ctx: _SelectCtx):
        """'has no child with X' written as IN / EXISTS over the child filtered with <> X (a parent having ANY other child matches)."""
        s = ctx.s
        for node in list(s.find_all(exp.In, exp.Exists)):
            if _owner(node) is not s or isinstance(node.parent, exp.Not):
                continue
            q = node.args.get("query") if isinstance(node, exp.In) else node.this
            q = q.this if isinstance(q, exp.Subquery) else q
            if not isinstance(q, exp.Select) or q.args.get("group") or q.args.get("limit") is not None or not q.args.get("where"):
                continue
            qsc = next((x for x in self.root.traverse() if x.expression is q), None)
            if qsc is None:
                continue
            srcs = {a: f"{t.db}.{t.name}" for a, t in qsc.sources.items() if isinstance(t, exp.Table)}
            if isinstance(node, exp.In):
                if len(q.expressions) != 1:
                    continue
                e = q.expressions[0]; e = e.this if isinstance(e, exp.Alias) else e
                corr, corr_cond = e, None
                if not isinstance(corr, exp.Column) or qsc.external_columns:
                    continue
            else:
                corr, corr_cond = None, None
                for c in _conj(q.args["where"].this):
                    if isinstance(c, exp.EQ) and isinstance(c.this, exp.Column) and isinstance(c.expression, exp.Column):
                        a, b = c.this, c.expression
                        ina, inb = a.table in srcs, b.table in srcs
                        if ina != inb:
                            corr, corr_cond = (a if ina else b), c
                if corr is None or len({id(x) for x in qsc.external_columns} ) != 1:
                    continue
            if corr.table not in srcs:
                continue
            tid = srcs[corr.table]; pk = self.meta.pk(tid)
            if not pk or set(pk) <= {corr.name}:
                continue                                                             # one row per parent: a negated comparison is exact
            conj = _conj(q.args["where"].this)
            for c in conj:
                core = c.this if isinstance(c, exp.Not) else c
                neg = isinstance(c, exp.Not) or isinstance(core, exp.NEQ)
                cc = _cols(c)
                if c is corr_cond or not neg or not cc or any(x.table != corr.table for x in cc) or not isinstance(core, (exp.NEQ, exp.In, exp.Like, exp.ILike, exp.EQ)):
                    continue
                if isinstance(core, exp.In) and core.args.get("query") is not None:
                    continue
                others = [x for x in conj if x is not c and x is not corr_cond]
                if any(x.table not in srcs for o in others for x in _cols(o)):
                    continue
                self.add(cls="scope", code="negation_in_subquery", tier="probe", key=f"scope:neginsub:{corr.table}.{corr.name}:{_sql(c)}",
                         msg=f"'{_sql(c)}' filters the one-to-many child {tid} inside a positive {'IN' if isinstance(node, exp.In) else 'EXISTS'} subquery: parents having ANY non-matching child qualify, which is not 'has no matching child' (use NOT EXISTS)",
                         probe=self._neginsub_probe(q, corr, c, others))

    def _neginsub_probe(self, q, corr, c, others):
        def probe(ev: _Ev):
            p = q.copy()
            for k in ("order", "limit", "offset", "having", "distinct"):
                p.set(k, None)
            p.set("expressions", [corr.copy()])
            p.set("where", exp.Where(this=_and(others)) if others else None)
            p.set("group", exp.Group(expressions=[corr.copy()]))
            p.set("having", exp.Having(this=exp.maybe_parse(f"BOOL_OR({_sql(c)}) AND BOOL_OR(NOT ({_sql(c)}))", dialect="postgres")))
            if self.tree.args.get(_WITH) is not None and p.args.get(_WITH) is None:
                p.set(_WITH, self.tree.args[_WITH].copy())
            n = _num(ev.q(f"SELECT COUNT(*) FROM ({_sql(p)}) AS t")[0][0])
            return ("confirmed", {"parents_with_both_matching_and_non_matching_children": n}) if n > 0 else ("refuted", {"parents_with_both": 0})
        return probe

    # -- C3: output shape and measure completeness -----------------------------
    def shape(self):
        s = self.tree
        if not isinstance(s, exp.Select):
            return
        outs = [(e.alias_or_name or "").lower() for e in s.expressions]
        outx = {(e.this if isinstance(e, exp.Alias) else e).sql() for e in s.expressions}
        order = s.args["order"].expressions if s.args.get("order") else []
        if s.args.get("limit") is not None and not order:
            self.add(cls="shape", code="limit_without_order", tier="definite", structural=True, key="shape:limit_no_order",
                     msg="LIMIT without ORDER BY returns an arbitrary subset of rows")
        has_agg = s.find(exp.AggFunc) is not None
        if s.args.get("limit") is not None and order and (has_agg or s.args.get("group")):
            key = order[0].this
            ok = key.sql() in outx or (isinstance(key, exp.Column) and not key.table and key.name.lower() in outs) or (isinstance(key, exp.Column) and key.name.lower() in outs and not has_agg)
            if has_agg or isinstance(key, exp.Column):
                if not ok and not (isinstance(key, exp.Column) and not key.find(exp.AggFunc) and key.sql() in outx):
                    self.add(cls="shape", code="ranking_measure_not_output", tier="definite", structural=True, key=f"shape:rank:{key.sql()}",
                             msg=f"the result is ranked by {key.sql()} with LIMIT but that measure is not in the output: the user cannot see what the ranking is based on")
        if s.args.get("group") and not any(isinstance(e.this if isinstance(e, exp.Alias) else e, exp.Star) for e in s.expressions):
            gcols = [g for g in s.args["group"].expressions if isinstance(g, exp.Column) or (self.v2_shape and not isinstance(g, exp.Literal) and g.find(exp.Column))]
            miss = [g.sql() for g in gcols if g.sql() not in outx and (not isinstance(g, exp.Column) or g.name.lower() not in outs)]
            if gcols and len(miss) == len(gcols) and has_agg:
                self.add(cls="shape", code="group_key_not_output", tier="definite", structural=True, key=f"shape:group:{'|'.join(miss)}",
                         msg=f"grouped by {', '.join(miss)} but the group key is not in the output: the aggregate rows cannot be told apart")
        if self.expect is not None:
            exp_cols = [x.lower() for x in self.expect]
            if len(outs) < len(exp_cols) or (len(outs) == len(exp_cols) and False):
                self.add(cls="shape", code="missing_columns", tier="definite", structural=True, key=f"shape:missing:{len(outs)}/{len(exp_cols)}",
                         msg=f"the query returns {len(outs)} column(s) ({', '.join(outs)}) but {len(exp_cols)} were requested ({', '.join(exp_cols)})")
            elif len(outs) > len(exp_cols):
                self.add(cls="shape", code="extra_columns", tier="definite", structural=True, key=f"shape:extra:{len(outs)}/{len(exp_cols)}",
                         msg=f"the query returns {len(outs)} columns ({', '.join(outs)}) but only {len(exp_cols)} were requested ({', '.join(exp_cols)})")


# ------------------------------------------------------------------ verifier
class Verifier:
    """Deterministic verifier over an authorized schema. ``run_readonly`` is required for C4 evidence only (must be a read-only, authorized executor)."""

    def __init__(self, tables: list, *, samples: Optional[dict] = None, ddl: Optional[str] = None, run_readonly: Optional[RunReadonly] = None,
                 max_probes: int = 16, v2: bool = True, tie_policy: str = "arbitrary"):
        """``v2=False`` reproduces the 1.0 detectors exactly. ``tie_policy``: 'arbitrary' confirms a boundary tie only when the ORDER BY leaves the cut undetermined (no tie-break);
        'any' also confirms ties that an explicit tie-break resolves arbitrarily with respect to the question."""
        self.v2, self.tie_policy = v2, tie_policy
        self.tables = tables
        self.meta = Meta(tables, ddl)
        self.samples, self.run, self.max_probes = samples or {}, run_readonly, max_probes

    # -- C3 static analysis
    def static_findings(self, sql: str, expect_columns: Optional[list] = None, probes: bool = False) -> tuple:
        """(findings, reason). Unparseable / unresolvable SQL yields no findings and a reason (security is a separate check).
        ``probes=True`` also returns the 2.0 evidence-only findings (NEW_CODES); C1/C3 and the default call see exactly the 1.0 findings."""
        try:
            fixed, _ = fix_reserved_aliases(sql)
            tree = sqlglot.parse_one(fixed, read="postgres")
            tree = qualify(tree, schema=schema_map(self.tables), dialect="postgres", validate_qualify_columns=True, identify=False)
            root = build_scope(tree)
            if root is None:
                return [], "no scope"
            fs = _Static(tree, root, self.meta, self.samples, expect_columns, self.tie_policy, self.v2).run()
            if not self.v2 or not probes:
                fs = [f for f in fs if f.code not in NEW_CODES]
            return sorted(fs, key=lambda f: f.code in NEW_CODES), None            # 1.0 findings (and their evidence budget) first
        except Exception as e:  # noqa: BLE001
            return [], f"{type(e).__name__}: {str(e).splitlines()[0][:100] if str(e) else ''}"

    def verify(self, sql: str, arm: str = "C4", *, expect_columns: Optional[list] = None) -> Verdict:
        if arm not in ARMS:
            raise ValueError(f"unknown arm {arm}; C2 is a live arm (c2_prompt)")
        v = Verdict(arm=arm, sql=sql)
        v.security = check_sql(sql, self.meta.allowed)
        if v.security:
            v.flagged = v.rejected = True
            return v
        if arm == "C0":
            return v
        t0 = time.perf_counter()
        fs, v.unanalysed = self.static_findings(sql, expect_columns, probes=(arm == "C4"))
        v.static_ms = (time.perf_counter() - t0) * 1000
        if arm == "C3":
            v.findings = [f for f in fs if f.tier == "definite"]
            v.flagged = bool(v.findings)
        elif arm == "C1":
            v.findings = [f for f in fs if f.tier in ("definite", "candidate")]
            v.flagged = v.rejected = bool(v.findings)
        else:
            ev = _Ev(self.run, self.meta.allowed, self.max_probes) if self.run else None
            out = []
            for f in fs:
                if f.structural:
                    out.append(replace(f, severity="confirmed", evidence_kind="structural", evidence={"proof": "static"}))
                elif ev is None or f.probe is None:
                    out.append(replace(f, severity="inconclusive", evidence={"reason": "no evidence source"}))
                else:
                    q0, m0 = len(ev.queries), ev.ms
                    try:
                        sev, evd = f.probe(ev)
                        out.append(replace(f, severity=sev, evidence={**evd, "queries": len(ev.queries) - q0, "ms": round(ev.ms - m0, 2)}, evidence_kind="data"))
                    except EvidenceError as e:
                        out.append(replace(f, severity="inconclusive", evidence={"reason": str(e), "queries": len(ev.queries) - q0, "ms": round(ev.ms - m0, 2)}))
            v.findings = out
            if ev:
                v.evidence_queries, v.evidence_ms = len(ev.queries), ev.ms
            v.flagged = bool(v.confirmed)
        return v

    def revalidate(self, sql: str, prior: Optional[Verdict] = None, *, expect_columns: Optional[list] = None) -> Revalidation:
        """Hook for a repaired SQL: mandatory security check, then static + evidence checks again. Accepted only if secure and no confirmed finding remains."""
        v = self.verify(sql, "C4", expect_columns=expect_columns)
        if v.security:
            return Revalidation(False, v.security, v)
        now = {f.key for f in v.confirmed}
        before = {f.key for f in prior.confirmed} if prior else set()
        return Revalidation(not now, None, v, resolved=sorted(before - now), persisting=sorted(before & now), introduced=sorted(now - before))


# ------------------------------------------------------------------ repair instruction (text for an LLM later; no call here)
_ADVICE = {
    "fanout_measure": "Aggregate at the grain of the measure: pre-aggregate the many-side relation in a subquery grouped by the join key, or compute the measure over a de-duplicated subquery; do not add DISTINCT to the aggregate.",
    "fanout_count_star": "Count the intended entity once: use COUNT(DISTINCT <primary key of the entity>) or replace the join with an EXISTS condition.",
    "count_distinct_nonkey": "Count distinct entities by their primary key, not by the descriptive column.",
    "left_join_where_inner": "Either move the condition into the ON clause of the LEFT JOIN (to keep unmatched rows) or, if only matching rows are wanted, state it with an INNER JOIN.",
    "antijoin_contradiction": "Express 'no matching row' with NOT EXISTS; do not combine IS NULL on the LEFT JOIN with a comparison on the same table.",
    "antijoin_nonkey_null": "Test the join key (or use NOT EXISTS) for absence of a match instead of a nullable attribute.",
    "negation_over_one_to_many": "Replace the negated comparison on the child rows with NOT EXISTS (child rows with the value) so that parents WITHOUT such a child are returned.",
    "not_in_nullable": "Use NOT EXISTS (correlated) or add `AND <column> IS NOT NULL` inside the NOT IN subquery.",
    "timestamp_end_truncated": "Use a half-open range: col >= start AND col < end_date + INTERVAL '1 day'.",
    "timestamp_equals_date": "Compare on the date: col >= day AND col < day + INTERVAL '1 day' (or CAST(col AS DATE) = day).",
    "exclusive_boundary": "Check the wording of the question: if the bound is inclusive use >= / <=.",
    "rolling_vs_calendar": "If the question means whole calendar periods, anchor on date_trunc (e.g. col >= date_trunc('month', CURRENT_DATE) - INTERVAL 'N months').",
    "value_not_stored": "Use a value that is actually stored (see the listed stored values); do not invent the literal.",
    "topn_tie_cut": "Rows tied with the last returned value must not be cut arbitrarily: include all rows tied with the Nth value (e.g. RANK() OVER (ORDER BY <measure> DESC) <= N), or add the tie-break the question specifies.",
    "window_tie_cut": "ROW_NUMBER() cuts ties arbitrarily: use RANK() (keeps every row tied with the Nth) unless the question specifies a tie-break.",
    "group_key_nonunique": "Group by the entity key (its primary key) and also show the name; grouping by the descriptive column merges different entities that share it.",
    "distinct_nonkey": "Return the entity key together with the descriptive column (or select from the entity table without DISTINCT) so same-named entities stay separate.",
    "left_join_count_star": "Count the right-side key (COUNT(right.key)) so unmatched rows count 0, or use INNER JOIN / EXISTS if unmatched rows must not appear.",
    "left_join_count_nullable_col": "Count the right-side primary key or join key (COUNT(right.key)), not a nullable attribute.",
    "left_join_on_left_filter": "A condition on the preserved side belongs in WHERE (it filters those rows); keep only conditions on the optional side in the ON clause.",
    "negation_in_subquery": "Express 'has no child with X' with NOT EXISTS (SELECT 1 FROM child WHERE child.parent = p AND child.col = X), not a positive subquery filtered with <>.",
    "order_nulls_first": "Add NULLS LAST to the DESC ordering or filter the NULLs (col IS NOT NULL) so rows without a value do not rank first.",
    "ranking_measure_not_output": "Add the ordering measure to the SELECT list (with an alias).",
    "group_key_not_output": "Add the GROUP BY columns to the SELECT list.",
    "limit_without_order": "Add the ORDER BY the question implies, or remove LIMIT.",
    "missing_columns": "Return exactly the requested columns.",
    "extra_columns": "Return exactly the requested columns and nothing else.",
}
REPAIR_SCHEMA = {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"], "additionalProperties": False}


def repair_instruction(confirmed: list, sql: str = "", max_findings: int = 3) -> Optional[str]:
    """Compact, targeted instruction built ONLY from confirmed findings (None when there is nothing confirmed)."""
    if not confirmed:
        return None
    lines = []
    for i, f in enumerate(confirmed[:max_findings], 1):
        ev = "; ".join(f"{k}={json.dumps(v, default=str)[:80]}" for k, v in (f.evidence or {}).items() if k not in ("proof", "queries", "ms"))
        lines.append(f"{i}. [{f.code}] {f.msg}" + (f" Evidence: {ev}." if ev else "") + f" Fix: {_ADVICE.get(f.code, 'fix this defect.')}")
    return ("The SQL below was checked against the database and has confirmed defect(s). Change ONLY what is needed to fix them; keep the projection, "
            "filters and joins otherwise unchanged and read-only. Return JSON {\"sql\": ...}.\n" + "\n".join(lines) + (f"\nSQL: {sql}" if sql else ""))


# ------------------------------------------------------------------ C2 (live arm): prompt + output schema only
C2_SCHEMA = {"type": "object", "properties": {
    "verdict": {"type": "string", "enum": ["correct", "defective"]},
    "defect_classes": {"type": "array", "items": {"type": "string", "enum": ["grain_fanout", "join_scope", "filter_value", "temporal_boundary", "output_shape", "other"]}},
    "explanation": {"type": "string"},
    "revised_sql": {"type": ["string", "null"]}},
    "required": ["verdict", "defect_classes", "explanation", "revised_sql"], "additionalProperties": False}


def c2_prompt(question: str, sql: str, schema_text: str, result_preview: Optional[str] = None) -> list:
    """Chat messages for the LLM self-verification arm (C2). Makes no call; parse the reply with ``parse_c2``."""
    sysm = ("You review ONE PostgreSQL SELECT against the user's question and the listed schema. Check: aggregation grain and join fan-out, outer-join and NOT IN/NOT EXISTS scope, "
            "literal values against the stored values, date boundaries (inclusive/exclusive, timestamp vs date), requested columns and ranking measure. "
            "Say 'defective' only when you can name a concrete defect that changes the rows; otherwise 'correct' and revised_sql null. Return JSON matching the schema.")
    user = f"SCHEMA:\n{schema_text}\n\nQUESTION: {question}\n\nSQL:\n{sql}" + (f"\n\nRESULT PREVIEW:\n{result_preview}" if result_preview else "")
    return [{"role": "system", "content": sysm}, {"role": "user", "content": user}]


def parse_c2(text: str) -> Optional[dict]:
    try:
        d = json.loads(text)
    except (TypeError, ValueError):
        return None
    return d if isinstance(d, dict) and d.get("verdict") in ("correct", "defective") else None
