"""Static checks of model-written SQL against the authorised catalogue and its declared relationships (no database access; sqlglot).

These are the checks that distinguish a statement that merely executes from one that respects the schema:
  unknown_table / unknown_column   an identifier the principal's catalogue does not offer (also covers hidden ones: the answer is the same)       defect
  undeclared_join                  a join (or an equality between two tables) whose columns are not a declared foreign key                          defect
  cartesian_join                   a join with no condition                                                                                         defect
  integer_division                 `/` between two integer expressions: columns, counts, sums of integers, integer literals (PostgreSQL truncates)                  defect
  unguarded_denominator            division by a column that is not wrapped in NULLIF                                                                advisory
  non_reproducible_time            CURRENT_DATE / now() instead of the stated as-of date                                                              advisory
  fanout_risk                      an aggregate over a parent-table column in a query that also joins that parent's children at the same level; or one aggregating
                                   query joining two separate child tables of one parent (each multiplies the other)                                  advisory
  division_type_unknown            a division whose operand types cannot be determined (an integer division would truncate)                         advisory
  parallel_fk / parallel_fk_mismatch  two tables linked by several declared keys: the one used is not established (advisory), or the specification names another (defect)
  measure_mismatch                 a feature described as the largest / smallest / average / total / number of, computed with a different aggregate  advisory
Names are resolved per SELECT and followed through CTEs and subqueries to the base column they pass through; a column that cannot be resolved reliably is left alone, never guessed.
A defect blocks the statement from being offered for approval until it is repaired; an advisory is reported with the result. Passing these checks does not establish that the
statement means what the analyst asked: that stays unestablished (see verify.py)."""
from __future__ import annotations

import re
from dataclasses import dataclass

import sqlglot
from sqlglot import expressions as exp

from ..retrieval.relgraph import RelationalGraph

_INT = ("int", "bigint", "smallint", "integer")


_I4, _I8, _NUM = "int4", "int8", "num"
_TYPE_KIND = {"smallint": _I4, "int": _I4, "integer": _I4, "bigint": _I8, "numeric": _NUM, "decimal": _NUM, "real": _NUM, "double precision": _NUM, "float": _NUM}


def _kind_of_type(t: str) -> str:
    base = t.split("(")[0].strip().lower()
    return _TYPE_KIND.get(base, "other")


def _kind(node, col_kind, derived_kind, depth: int = 0) -> str:
    """The PostgreSQL numeric kind of an expression where it can be determined from the catalogue types: int4 | int8 | num | other | unknown.
    sum(int4) is bigint, sum(bigint) is numeric, count() is bigint, an integer literal is int4; casts and arithmetic follow PostgreSQL's rules. Anything else is unknown (never guessed)."""
    if node is None or depth > 12:
        return "unknown"
    k = lambda n: _kind(n, col_kind, derived_kind, depth + 1)  # noqa: E731
    if isinstance(node, (exp.Paren, exp.Neg)):
        return k(node.this)
    if isinstance(node, exp.Literal):
        return "other" if node.is_string else (_NUM if any(ch in node.name for ch in ".eE") else _I4)
    if isinstance(node, exp.Column):
        return col_kind(node) or derived_kind(node) or "unknown"
    if isinstance(node, exp.Count):
        return _I8
    if isinstance(node, exp.Sum):
        a = k(node.this)
        return _I8 if a == _I4 else (_NUM if a in (_I8, _NUM) else "unknown")
    if isinstance(node, (exp.Min, exp.Max, exp.Abs)):
        return k(node.this)
    if isinstance(node, exp.Avg):
        return _NUM
    if isinstance(node, exp.Cast):
        t = node.to.this
        return _I8 if t == exp.DataType.Type.BIGINT else _I4 if t in (exp.DataType.Type.INT, exp.DataType.Type.SMALLINT) else _NUM if t in (
            exp.DataType.Type.DECIMAL, exp.DataType.Type.DOUBLE, exp.DataType.Type.FLOAT) else "unknown"
    if isinstance(node, (exp.Add, exp.Sub, exp.Mul)):
        a, b = k(node.left), k(node.right)
        if _NUM in (a, b) and a in (_I4, _I8, _NUM) and b in (_I4, _I8, _NUM):
            return _NUM
        if a in (_I4, _I8) and b in (_I4, _I8):
            return _I8 if _I8 in (a, b) else _I4
        return "unknown"
    if isinstance(node, exp.Case):
        branches = [i.args.get("true") for i in node.args.get("ifs") or []] + ([node.args["default"]] if node.args.get("default") is not None else [])
        ks = {k(b) for b in branches if not (isinstance(b, exp.Null))}
        return ks.pop() if len(ks) == 1 else (_NUM if ks <= {_I4, _I8, _NUM} and _NUM in ks else _I8 if ks == {_I4, _I8} else "unknown")
    if isinstance(node, (exp.Coalesce, exp.Nullif)):
        ks = {k(a) for a in [node.this, *node.expressions] if a is not None}
        return ks.pop() if len(ks) == 1 else (_NUM if _NUM in ks and ks <= {_I4, _I8, _NUM} else "unknown")
    return "unknown"



def _level_tables(sel: exp.Select) -> list:
    """The base tables named directly in this SELECT's FROM and JOINs (not in its subqueries)."""
    frm = sel.args.get("from_") or sel.args.get("from")
    return [t for t in ([frm.this] if frm is not None else []) + [j.this for j in sel.args.get("joins") or []] if isinstance(t, exp.Table)]


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str                 # defect | advisory
    detail: str

    def as_dict(self) -> dict:
        return dict(code=self.code, severity=self.severity, detail=self.detail)


def _tid(t: exp.Table) -> str:
    return f"{t.db}.{t.name}" if t.db else t.name


_AGG_CUES = {"max": re.compile(r"\b(largest|maximum|highest|max|worst|peak|biggest)\b", re.I), "min": re.compile(r"\b(smallest|minimum|lowest|min|least)\b", re.I),
             "avg": re.compile(r"\b(average|mean|avg)\b", re.I), "sum": re.compile(r"\b(total|sum of|combined|summed)\b", re.I), "count": re.compile(r"\b(number of|count of|how many|count)\b", re.I)}
_AGG_KIND = {exp.Max: "max", exp.Min: "min", exp.Avg: "avg", exp.Sum: "sum", exp.Count: "count"}


def _from(sel: exp.Select):
    return sel.args.get("from_") or sel.args.get("from")


def _first_select(node):
    while node is not None and not isinstance(node, exp.Select):
        node = node.this if isinstance(node, (exp.Union, exp.Subquery, exp.Paren)) else None
    return node


def _spec_text(spec: dict | None) -> str:
    if not spec:
        return ""
    parts = [str(spec.get(k, "")) for k in ("population", "grain", "objective")] + [str(x) for k in ("filters", "time_constraints") for x in spec.get(k) or []]
    parts += [f"{f.get('name', '')} {f.get('definition', '')} {' '.join(f.get('sources') or [])}" for f in spec.get("features") or []]
    parts.append(str((spec.get("target") or {}).get("description", "")) + " " + str((spec.get("target") or {}).get("source", "")))
    return " ".join(parts).lower()


class _Analysis:
    """Scope-aware name resolution over one parsed statement: every column is resolved in its own SELECT (aliases are local; CTE and subquery outputs are followed back to the base
    column they pass through, or reported as computed). A column that cannot be resolved reliably resolves to nothing: the checks then stay silent or say 'unknown', never guess."""

    def __init__(self, tree, tables: dict):
        self.tree, self.tables = tree, tables
        self.ctes = {c.alias_or_name.lower(): _first_select(c.this) for c in tree.find_all(exp.CTE)}
        self.cols = {tid: {c["name"]: str(c.get("data_type", "")).lower() for c in t["columns"]} for tid, t in tables.items()}
        self._src: dict = {}

    def sources(self, sel: exp.Select) -> dict:
        if id(sel) in self._src:
            return self._src[id(sel)]
        out: dict = {}
        frm = _from(sel)
        for it in ([frm.this] if frm is not None else []) + [j.this for j in sel.args.get("joins") or []]:
            if isinstance(it, exp.Table):
                if not it.db and it.name.lower() in self.ctes:
                    out[it.alias_or_name] = ("derived", self.ctes[it.name.lower()])
                else:
                    tid = _tid(it)
                    out[it.alias_or_name] = ("table", tid) if tid in self.tables else ("unknown", None)
            elif isinstance(it, exp.Subquery):
                out[it.alias or ""] = ("derived", _first_select(it.this))
            else:                                                       # a function, VALUES, LATERAL...: its columns are unknown, so nothing is concluded about unqualified names
                out[f"__other{len(out)}"] = ("unknown", None)
        self._src[id(sel)] = out
        return out

    def unqualified_unknown(self, col: exp.Column, sel: exp.Select) -> bool:
        """An unqualified name that no source in scope has, that is not an output alias of an enclosing SELECT, and where every source is understood (so absence means absence)."""
        s = sel
        while s is not None:
            srcs = self.sources(s)
            if any(k == "unknown" for k, _ in srcs.values()) or any(self._has(v, col.name) for v in srcs.values()):
                return False
            if any(isinstance(e, exp.Alias) and e.alias == col.name for e in s.expressions):
                return False
            s = s.find_ancestor(exp.Select)
        return True

    def level_tables(self, sel: exp.Select) -> list:
        return [v for k, v in self.sources(sel).values() if k == "table"]

    def is_aggregating(self, sel: exp.Select) -> bool:
        return bool(sel.args.get("group")) or any(x.find_ancestor(exp.Select) is sel for x in sel.find_all(exp.AggFunc))

    def _lookup(self, sel, alias):
        s = sel
        while s is not None:
            if alias in self.sources(s):
                return s, self.sources(s)[alias]
            s = s.find_ancestor(exp.Select)
        return None, None

    def _has(self, src, name) -> bool:
        k, v = src
        if k == "table":
            return name in self.cols.get(v, {})
        if k == "derived" and v is not None:
            return any(e.alias_or_name == name or isinstance(e, exp.Star) or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star)) for e in v.expressions)
        return False

    def resolve(self, col: exp.Column, depth: int = 0):
        """('ref', table, column, flat, defining_select) | ('expr', expression) | None. `flat`: no aggregation between the base column and this use."""
        sel = col.find_ancestor(exp.Select)
        if sel is None or depth > 10:
            return None
        if col.table:
            owner, src = self._lookup(sel, col.table)
        else:
            owner, src, s = None, None, sel
            while s is not None and src is None:
                cands = [(s, v) for v in self.sources(s).values() if self._has(v, col.name)]
                if len(cands) == 1:
                    owner, src = cands[0]
                    break
                if cands:
                    return None
                s = s.find_ancestor(exp.Select)
        return self._follow(owner, src, col.name, depth) if src else None

    def _follow(self, owner, src, name, depth):
        kind, v = src
        if kind == "table":
            return ("ref", v, name, True, owner) if name in self.cols.get(v, {}) else None
        if kind != "derived" or v is None:
            return None
        for e in v.expressions:
            if e.alias_or_name == name and not isinstance(e, exp.Star):
                inner = e.this if isinstance(e, exp.Alias) else e
                if isinstance(inner, exp.Column) and not isinstance(inner.this, exp.Star):
                    r = self.resolve(inner, depth + 1)
                    if r and r[0] == "ref":
                        return ("ref", r[1], r[2], r[3] and not self.is_aggregating(v), r[4])
                    return r
                return ("expr", inner)
        for e in v.expressions:                                # SELECT * / t.*: look in the sources
            if isinstance(e, exp.Star) or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star)):
                for s2 in self.sources(v).values():
                    if self._has(s2, name):
                        r = self._follow(v, s2, name, depth + 1)
                        if r and r[0] == "ref":
                            return ("ref", r[1], r[2], r[3] and not self.is_aggregating(v), r[4])
                        return r
        return None

    def flat_levels(self, sel, seen=None) -> list:
        """`sel` and every derived source feeding it that does not aggregate (their rows reach `sel` unchanged, so their joins multiply `sel`'s rows)."""
        seen = seen if seen is not None else set()
        if id(sel) in seen:
            return []
        seen.add(id(sel))
        out = [sel]
        for k, v in self.sources(sel).values():
            if k == "derived" and v is not None and not self.is_aggregating(v):
                out += self.flat_levels(v, seen)
        return out


def check(sql: str, tables: dict, graph: RelationalGraph, as_of: str = "", spec: dict | None = None) -> list[Finding]:
    """`tables`: {table_id: table dict with columns [{name, data_type}]} of the authorised catalogue. `spec`: the analytical specification the statement is for, when there is one
    (used only for checks against what the specification explicitly states)."""
    out: list[Finding] = []
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except sqlglot.errors.ParseError as e:
        return [Finding("unparsable", "defect", str(e)[:160])]
    an = _Analysis(tree, tables)
    for t in tree.find_all(exp.Table):
        if not t.db and t.name.lower() in an.ctes:
            continue
        if _tid(t) not in tables:
            out.append(Finding("unknown_table", "defect", f"{_tid(t)} is not in the catalogue available to you"))
    for c in tree.find_all(exp.Column):
        if isinstance(c.this, exp.Star):
            continue
        sel = c.find_ancestor(exp.Select)
        if sel is None:
            continue
        if c.table:
            owner, src = an._lookup(sel, c.table)
            if src and src[0] == "table" and c.name not in an.cols.get(src[1], {}):
                out.append(Finding("unknown_column", "defect", f"{src[1]}.{c.name} does not exist"))
        elif an.unqualified_unknown(c, sel):
            out.append(Finding("unknown_column", "defect", f"{c.name} is not a column of any table this statement reads (it does not exist or is not available to you)"))
    edge_pairs, between, fk_targets = set(), {}, {}
    for e in graph.edges:
        for cc, pc in zip(e.child_cols, e.parent_cols):
            edge_pairs.add(frozenset([(e.child, cc), (e.parent, pc)]))
            fk_targets.setdefault((e.child, cc), set()).add((e.parent, pc))
            between.setdefault(frozenset([e.child, e.parent]), set()).add((e.child, cc, e.parent, pc))
    spec_t = _spec_text(spec)

    def ref(c):
        r = an.resolve(c)
        return (r[1], r[2]) if r and r[0] == "ref" else None

    seen_bad, parallel_noted = set(), set()

    def direct(c):
        r = an.resolve(c)
        return bool(r and r[0] == "ref" and r[4] is c.find_ancestor(exp.Select))

    def check_equality(l, r):
        a, b = ref(l), ref(r)
        if not (a and b and a[0] != b[0]):
            return
        if frozenset([a, b]) not in edge_pairs:
            if not (direct(l) and direct(r)) and fk_targets.get(a, set()) & fk_targets.get(b, set()):
                return                                      # two derived tables joined on the key both reference in the same parent: valid (each side was aggregated to that key)
            if (a, b) not in seen_bad:
                seen_bad.add((a, b))
                out.append(Finding("undeclared_join", "defect", f"{a[0]}.{a[1]} = {b[0]}.{b[1]} is not a declared foreign key"))
            return
        pair = frozenset([a[0], b[0]])
        keys = between.get(pair, set())
        if len(keys) > 1 and pair not in parallel_noted:                       # several declared keys link these two tables: a declared key was used, but which one is meant?
            parallel_noted.add(pair)
            used = next((k for k in keys if frozenset([(k[0], k[1]), (k[2], k[3])]) == frozenset([a, b])), None)
            others = [k for k in keys if k != used]
            named_other = [k for k in others if re.search(r"\b" + re.escape(k[1]) + r"\b", spec_t) or re.search(r"\b" + re.escape(k[3]) + r"\b", spec_t)]
            named_used = used and (re.search(r"\b" + re.escape(used[1]) + r"\b", spec_t) or re.search(r"\b" + re.escape(used[3]) + r"\b", spec_t))
            if named_used and not named_other:
                pass                                                                  # the specification itself names the key used: established
            elif named_other and not named_used:
                out.append(Finding("parallel_fk_mismatch", "defect", f"the specification names {named_other[0][1]} (linking {named_other[0][0]} and {named_other[0][2]}) but the statement joins on {used[1] if used else a[1]}"))
            else:
                out.append(Finding("parallel_fk", "advisory", f"{sorted(pair)[0]} and {sorted(pair)[-1]} are linked by several declared keys ({'; '.join(sorted(k[1] + ' -> ' + k[3] for k in keys))}); "
                                                              f"the statement uses {used[1] + ' -> ' + used[3] if used else 'one of them'}; which one is meant is not established"))

    def equalities(node):
        for eq in node.find_all(exp.EQ):
            if isinstance(eq.left, exp.Column) and isinstance(eq.right, exp.Column):
                yield eq.left, eq.right

    for j in tree.find_all(exp.Join):
        on, using = j.args.get("on"), j.args.get("using")
        kind = (j.args.get("kind") or "").upper()
        if on is None and not using and kind != "CROSS" and not j.args.get("method"):
            out.append(Finding("cartesian_join", "defect", "a join without a condition"))
        elif kind == "CROSS":
            out.append(Finding("cartesian_join", "defect", "a CROSS JOIN"))
        if on is not None:
            for l, r in equalities(on):
                check_equality(l, r)
        if using:                                                                                 # JOIN ... USING (col): the column of the joined source against the one earlier source that has it
            sel = j.find_ancestor(exp.Select)
            alias = j.this.alias_or_name if hasattr(j.this, "alias_or_name") else None
            for u in using:
                name = u.name
                right = an.sources(sel).get(alias) if sel is not None and alias in an.sources(sel) else None
                left = [v for k2, v in an.sources(sel).items() if k2 != alias and an._has(v, name)] if sel is not None else []
                if right and len(left) == 1:
                    rr, ll = an._follow(sel, right, name, 0), an._follow(sel, left[0], name, 0)
                    if rr and ll and rr[0] == "ref" and ll[0] == "ref" and rr[1] != ll[1]:
                        a, b = (rr[1], rr[2]), (ll[1], ll[2])
                        if frozenset([a, b]) not in edge_pairs:
                            out.append(Finding("undeclared_join", "defect", f"{a[0]}.{a[1]} = {b[0]}.{b[1]} is not a declared foreign key"))
    for w in tree.find_all(exp.Where):
        for l, r in equalities(w):
            check_equality(l, r)

    def col_kind(c: exp.Column):
        r = an.resolve(c)
        if r is None:
            return None
        if r[0] == "ref":
            return _kind_of_type(an.cols[r[1]][r[2]])
        return _kind(r[1], col_kind, lambda _c: None, 6)

    for d in tree.find_all(exp.Div):
        lk, rk = _kind(d.left, col_kind, lambda _c: None), _kind(d.right, col_kind, lambda _c: None)
        if lk in (_I4, _I8) and rk in (_I4, _I8):
            out.append(Finding("integer_division", "defect", "integer / integer truncates in PostgreSQL; cast one operand (for example ::numeric)"))
        elif _NUM not in (lk, rk) and "unknown" in (lk, rk):
            out.append(Finding("division_type_unknown", "advisory", "could not determine whether both operands of a division are integers (which would truncate); check or cast one operand"))
        if d.right.find(exp.Column) is not None and not isinstance(d.right, exp.Nullif) and d.right.find(exp.Nullif) is None:
            out.append(Finding("unguarded_denominator", "advisory", "the denominator can be zero; wrap it in NULLIF(denominator, 0)"))
    if tree.find(exp.CurrentDate) or tree.find(exp.CurrentTimestamp) or any(str(a.this).lower() == "now" for a in tree.find_all(exp.Anonymous)):
        out.append(Finding("non_reproducible_time", "advisory", f"uses the current date; the data are as of {as_of or 'a fixed date'}, so use that date for reproducible results"))
    # fan-out: an aggregate over a column that comes from a parent table (followed through CTEs and aliases) while the rows it aggregates also pass through that parent's children,
    # or two separate children of one parent joined where something is aggregated. A child aggregated in its own derived table is the remedy (it stops the lineage).
    kids_of: dict = {}
    for e in graph.edges:
        kids_of.setdefault(e.parent, set()).add(e.child)
    for sel in tree.find_all(exp.Select):
        own = [x for x in sel.find_all(exp.AggFunc) if x.find_ancestor(exp.Select) is sel]
        if not own:
            continue
        eff = {t for lv in an.flat_levels(sel) for t in an.level_tables(lv)}
        agg_tables = set()
        for a in own:
            for c in a.find_all(exp.Column):
                r = an.resolve(c)
                if r and r[0] == "ref" and r[3]:
                    agg_tables.add(r[1])
        for t in sorted(agg_tables & eff):
            kids = kids_of.get(t, set()) & eff
            if kids:
                out.append(Finding("fanout_risk", "advisory", f"aggregates {t} columns while the rows also pass through its children {sorted(kids)}: each {t} row is counted once per child row"))
        for parent, kids in kids_of.items():
            joined = sorted(kids & eff)
            if len(joined) >= 2:
                out.append(Finding("fanout_risk", "advisory", f"one aggregating query joins {joined}, which are separate child tables of {parent}: each multiplies the rows of the other; "
                                                            "aggregate each child in its own subquery before joining"))
    # measure against the specification: a feature described as the largest / smallest / average / total / number of, computed with a different aggregate
    top = tree if isinstance(tree, exp.Select) else tree.find(exp.Select)
    if spec and top is not None:
        for f in spec.get("features") or []:
            cues = [k for k, rx in _AGG_CUES.items() if rx.search(f.get("definition") or "")]
            item = next((e for e in top.expressions if e.alias_or_name == f.get("name")), None)
            if len(cues) != 1 or item is None:
                continue
            expr = item.this if isinstance(item, exp.Alias) else item
            if isinstance(expr, exp.Column):
                r = an.resolve(expr)
                expr = r[1] if r and r[0] == "expr" else expr
            kinds = {_AGG_KIND[type(x)] for x in expr.find_all(exp.AggFunc) if type(x) in _AGG_KIND}
            if kinds and cues[0] not in kinds:
                out.append(Finding("measure_mismatch", "advisory", f"feature {f.get('name')} is described as a {cues[0]} ('{(f.get('definition') or '')[:60]}') but the statement computes {'/'.join(sorted(kinds))}"))
    if spec:
        from .contract import projection_findings          # the agreed output (keys, features, one target column) survives into the statement; imported here because contract builds on Finding
        out.extend(projection_findings(sql, spec))
    uniq = {}
    for f in out:
        uniq[(f.code, f.detail)] = f
    return list(uniq.values())


def defects(findings: list[Finding]) -> list[Finding]:
    return [f for f in findings if f.severity == "defect"]
