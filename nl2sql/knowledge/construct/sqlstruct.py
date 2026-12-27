"""Deterministic structural analysis of reference SQL: AST normalisation, structural signatures and analytical features.

Three signatures are derived from the same parse tree, from coarse to fine:
  abstract    tables, columns, aliases and literals replaced by role tokens: the SHAPE of the computation (what a recipe can be written about)
  concrete    real tables and columns kept, literals masked, aliases canonicalised: a parameter-only variant has the same concrete signature
  exact       literals kept too: an exact duplicate (after formatting and alias normalisation)
Two statements with the same signature are structurally alike; that is NOT evidence that they mean the same thing, and nothing here claims it.

Features follow the owner's list: objective shape, tables and columns, join topology and direction against the declared foreign keys, entity grain, population semantics, measures,
aggregation operators, filter structure, temporal semantics, output structure, candidate parameter slots, null/denominator handling and fan-out handling."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import expressions as exp

_AGG = (exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max, exp.Stddev, exp.Variance)
_CMP = {exp.EQ: "=", exp.NEQ: "<>", exp.GT: ">", exp.GTE: ">=", exp.LT: "<", exp.LTE: "<="}
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass
class Features:
    ok: bool = True
    error: str = ""
    tables: list = field(default_factory=list)
    columns: dict = field(default_factory=dict)            # table -> sorted PHYSICAL columns used (never an output alias, never a derived-source column)
    output_aliases: list = field(default_factory=list)     # SELECT output aliases of the statement (not physical columns)
    unresolved: list = field(default_factory=list)         # column references that could not be resolved to a physical column, an alias or a derived column: {"name","reason"}
    joins: list = field(default_factory=list)              # {"left","right","declared","direction"}
    undeclared_joins: int = 0
    aggregates: list = field(default_factory=list)
    windows: list = field(default_factory=list)
    group_by: list = field(default_factory=list)
    filters: list = field(default_factory=list)            # {"column","op","kind"}
    literals: list = field(default_factory=list)           # candidate parameter slots: {"column","op","kind","value"}
    temporal: list = field(default_factory=list)
    shape: dict = field(default_factory=dict)              # population/grain/output/null handling markers
    abstract_sig: str = ""
    concrete_sig: str = ""
    exact_sig: str = ""


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()[:16]


def parse(sql: str):
    return sqlglot.parse_one(sql, read="postgres")


class FkIndex:
    """Declared foreign keys of the original database: (child_table, child_col) -> (parent_table, parent_col)."""

    def __init__(self, meta: dict):
        self.edges: dict = {}
        self.columns: dict = {}
        for t in meta["tables"]:
            self.columns[t["table_id"]] = {c["name"] for c in t["columns"]}
            for fk in t["foreign_keys"]:
                for c, pc in zip(fk["columns"], fk["references_columns"]):
                    self.edges[(t["table_id"], c)] = (fk["references_table"], pc)
        self.rev = {v: k for k, v in self.edges.items()}


def _select_aliases(sel: exp.Select) -> set:
    return {e.alias.lower() for e in sel.expressions if isinstance(e, exp.Alias) and e.alias}


def _clause(col: exp.Column, sel: exp.Expression) -> str:
    """Where in its SELECT a column reference sits: 'order_bare' (ORDER BY <name> standing alone), 'order' (inside an ORDER BY expression), 'group', or 'other'."""
    node = col
    while node is not None and node is not sel:
        p = node.parent
        if isinstance(p, exp.Order) and p.parent is sel:                  # this SELECT's own ORDER BY (a window's ORDER BY reads input columns)
            return "order_bare" if isinstance(node, exp.Ordered) and node.this is col else "order"
        if isinstance(p, exp.Group) and p.parent is sel:
            return "group"
        node = p
    return "other"


def resolve_columns(tree: exp.Expression, fk: FkIndex, cte_names: set) -> tuple[dict, list, list]:
    """Resolve every column reference to what it really is, scope by scope (PostgreSQL name resolution):
      physical      a column of a real table that is a source of the reference's own SELECT (or, for a correlated reference, of an enclosing SELECT)
      alias         a SELECT output alias used in GROUP BY or ORDER BY (an input column of the same name wins in GROUP BY and inside ORDER BY expressions; a bare ORDER BY name is the alias)
      derived       a column of a CTE or a subquery in FROM: its physical lineage is resolved inside that CTE or subquery, where the real table is a source
      unresolved    anything else (unknown name, a name found in several sources, a star): returned, never silently dropped, so the caller can refuse the statement
    Returns (physical columns {table: set}, output aliases [str], unresolved [{"name","reason"}])."""
    from sqlglot.optimizer.scope import traverse_scope
    phys: dict = {}
    aliases: set = set()
    unresolved: list = []
    try:
        scopes = traverse_scope(tree)
    except Exception as e:  # noqa: BLE001
        return phys, [], [{"name": "*", "reason": f"scope analysis failed: {str(e)[:80]}"}]
    by_node = {id(sc.expression): sc for sc in scopes if isinstance(sc.expression, exp.Select)}

    def real_name(t: exp.Table) -> str:
        return f"{t.db}.{t.name}" if t.db else t.name

    def sources_of(sc) -> dict:
        """alias_or_name (lower) -> ("table", table_id) | ("derived", output column names lower)"""
        out = {}
        for key, (_, src) in sc.selected_sources.items():
            if isinstance(src, exp.Table):
                tid = real_name(src)
                out[key.lower()] = ("table", tid) if tid in fk.columns else ("unknown", tid)
            else:
                names = {n.lower() for n in src.expression.named_selects} if src.expression is not None else set()
                out[key.lower()] = ("derived", names)
        return out

    chain_cache: dict = {}

    def chain(sc) -> list:
        """the SELECT scopes from this one outwards (correlated references resolve outwards)"""
        if id(sc) in chain_cache:
            return chain_cache[id(sc)]
        out, cur = [], sc
        while cur is not None:
            if isinstance(cur.expression, exp.Select):
                out.append(cur)
            cur = cur.parent
        chain_cache[id(sc)] = out
        return out

    for col in tree.find_all(exp.Column):
        sel = col.find_ancestor(exp.Select)
        if isinstance(col.this, exp.Star):
            unresolved.append({"name": (col.table + ".*") if col.table else "*", "reason": "star projection: the columns it reads are not enumerated"})
            continue
        name = col.name
        low = name.lower()
        if sel is None or id(sel) not in by_node:
            # a column outside any SELECT scope (the ORDER BY of a UNION): it names an output column of the set operation
            continue
        sc = by_node[id(sel)]
        clause = _clause(col, sel)
        own_aliases = _select_aliases(sel)
        aliases |= own_aliases
        if col.table:
            q = col.table.lower()
            hit = None
            for level in chain(sc):
                src = sources_of(level).get(q)
                if src:
                    hit = src
                    break
            if hit is None:
                unresolved.append({"name": f"{col.table}.{name}", "reason": "qualifier is not a source of this statement"})
            elif hit[0] == "table":
                if low in {c.lower() for c in fk.columns[hit[1]]}:
                    phys.setdefault(hit[1], set()).add(next(c for c in fk.columns[hit[1]] if c.lower() == low))
                else:
                    unresolved.append({"name": f"{col.table}.{name}", "reason": f"{hit[1]} has no such column"})
            elif hit[0] == "unknown":
                unresolved.append({"name": f"{col.table}.{name}", "reason": f"{hit[1]} is not in the catalogue"})
            # derived: resolved where the derived source is defined
            continue
        # unqualified: own sources first, then (for a correlated reference) the enclosing SELECTs
        resolved = False
        for depth, level in enumerate(chain(sc)):
            srcs = sources_of(level)
            tabs = [v[1] for v in srcs.values() if v[0] == "table" and low in {c.lower() for c in fk.columns[v[1]]}]
            derived = [k for k, v in srcs.items() if v[0] == "derived" and low in v[1]]
            if depth == 0 and clause == "order_bare" and low in own_aliases:
                resolved = True                                                   # ORDER BY <output alias>: the output name wins over an input column of the same name
                break
            if len(set(tabs)) + len(derived) > 1:
                unresolved.append({"name": name, "reason": f"ambiguous: found in {len(set(tabs)) + len(derived)} sources"})
                resolved = True
                break
            if len(set(tabs)) == 1 and not derived:
                tid = tabs[0]
                phys.setdefault(tid, set()).add(next(c for c in fk.columns[tid] if c.lower() == low))
                resolved = True
                break
            if derived:
                resolved = True                                                   # a column of a CTE / subquery: its lineage is resolved inside it
                break
            if depth == 0 and low in own_aliases and clause in ("group", "order_bare", "order"):
                resolved = True                                                   # an output alias referenced in GROUP BY / ORDER BY
                break
        if not resolved:
            unresolved.append({"name": name, "reason": "not a column of any source of this statement and not an output alias"})
    return phys, sorted(aliases), unresolved


def _literal_kind(lit: exp.Expression) -> tuple[str, object]:
    if isinstance(lit, exp.Boolean):
        return "bool", bool(lit.this)
    if isinstance(lit, exp.Literal):
        if lit.is_string:
            v = lit.this
            return ("date" if _DATE_RE.match(v) else "string"), v
        try:
            return ("int" if re.fullmatch(r"-?\d+", lit.this) else "number"), float(lit.this) if "." in lit.this else int(lit.this)
        except ValueError:
            return "number", lit.this
    return "other", None


def analyse(sql: str, fk: FkIndex) -> Features:
    f = Features()
    try:
        tree = parse(sql)
    except Exception as e:  # noqa: BLE001
        f.ok, f.error = False, f"parse: {str(e)[:120]}"
        return f
    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    # alias maps are per scope; a flat map is enough here because generated aliases are unique per statement, and the check below drops ambiguous cases
    alias: dict = {}
    amb: set = set()
    for t in tree.find_all(exp.Table):
        name = f"{t.db}.{t.name}" if t.db else t.name
        if not t.db and name.lower() in cte_names:
            continue
        key = (t.alias or t.name).lower()
        if key in alias and alias[key] != name:
            amb.add(key)
        alias[key] = name
    f.tables = sorted({v for v in alias.values()})
    cols, f.output_aliases, f.unresolved = resolve_columns(tree, fk, cte_names)
    f.columns = {t: sorted(v) for t, v in sorted(cols.items())}

    def ref(c: exp.Column):
        t = alias.get((c.table or "").lower()) if c.table and c.table.lower() not in amb else None
        return (t, c.name) if t else None

    # join topology: equality between two real-table columns, in ON clauses and in WHERE/correlation
    seen = set()
    for eq in tree.find_all(exp.EQ):
        l, r = eq.left, eq.right
        if isinstance(l, exp.Column) and isinstance(r, exp.Column):
            a, b = ref(l), ref(r)
            if a and b and a[0] != b[0] and (a, b) not in seen and (b, a) not in seen:
                seen.add((a, b))
                if fk.edges.get(a) == b:
                    f.joins.append({"left": f"{a[0]}.{a[1]}", "right": f"{b[0]}.{b[1]}", "declared": True, "direction": "child_to_parent"})
                elif fk.edges.get(b) == a:
                    f.joins.append({"left": f"{a[0]}.{a[1]}", "right": f"{b[0]}.{b[1]}", "declared": True, "direction": "parent_to_child"})
                else:
                    f.joins.append({"left": f"{a[0]}.{a[1]}", "right": f"{b[0]}.{b[1]}", "declared": False, "direction": "undeclared"})
                    f.undeclared_joins += 1
    f.aggregates = sorted({type(a).__name__.lower() + ("_distinct" if isinstance(a, exp.Count) and isinstance(a.this, exp.Distinct) else "") for a in tree.find_all(*_AGG)})
    f.windows = sorted({(w.this.key if w.this is not None else "") for w in tree.find_all(exp.Window)})
    for g in tree.find_all(exp.Group):
        f.group_by = [x.name or x.sql() for x in g.expressions][:6]
    for node in tree.find_all(*_CMP):
        l, r = node.left, node.right
        if isinstance(r, exp.Column) and not isinstance(l, exp.Column):
            l, r = r, l
        if isinstance(l, (exp.Column,)) and isinstance(r, (exp.Literal, exp.Boolean)):
            kind, val = _literal_kind(r)
            col = ref(l)
            name = f"{col[0]}.{col[1]}" if col else l.name
            f.filters.append({"column": name, "op": _CMP[type(node)], "kind": kind})
            f.literals.append({"column": name, "op": _CMP[type(node)], "kind": kind, "value": val})
    for lim in tree.find_all(exp.Limit):
        if isinstance(lim.expression, exp.Literal):
            f.literals.append({"column": "", "op": "limit", "kind": "int", "value": int(lim.expression.this)})
    for n in tree.find_all(exp.Interval):
        f.temporal.append("interval")
    for n in tree.find_all(exp.DateTrunc, exp.TimestampTrunc):
        f.temporal.append("date_trunc")
    for n in tree.find_all(exp.Extract):
        f.temporal.append("extract")
    f.temporal += ["date_literal" for lt in f.literals if lt["kind"] == "date"]
    if any(w in sql.upper() for w in ("CURRENT_DATE", "NOW()")):
        f.temporal.append("volatile_clock")
    f.temporal = sorted(set(f.temporal))
    sel = tree.find(exp.Select)
    top = tree if isinstance(tree, exp.Select) else tree.find(exp.Select)
    exists = list(tree.find_all(exp.Exists))
    f.shape = {
        "ctes": len(cte_names), "exists": sum(1 for e in exists if not isinstance(e.parent, exp.Not)), "not_exists": sum(1 for e in exists if isinstance(e.parent, exp.Not)),
        "joins_count": len(list(tree.find_all(exp.Join))), "left_join": any((j.side or "").upper() == "LEFT" for j in tree.find_all(exp.Join)),
        "nullif": bool(list(tree.find_all(exp.Nullif))), "coalesce": bool(list(tree.find_all(exp.Coalesce))), "case": bool(list(tree.find_all(exp.Case))),
        "distinct_count": "count_distinct" in f.aggregates, "having": bool(list(tree.find_all(exp.Having))), "order_by": bool(list(tree.find_all(exp.Order))),
        "limit": bool(list(tree.find_all(exp.Limit))), "subqueries": len(list(tree.find_all(exp.Subquery))), "outputs": len(top.expressions) if top is not None else 0,
        "ratio": bool(list(tree.find_all(exp.Div))), "cast": bool(list(tree.find_all(exp.Cast))),
        "anchor_table": (f.tables[0] if f.tables else ""),
    }
    f.exact_sig, f.concrete_sig, f.abstract_sig = _signatures(tree, cte_names)
    del sel
    return f


def canonical(tree: exp.Expression, cte_names: set, mask_literals: bool, abstract: bool, keep_aliases: bool = False) -> str:
    """The normalised text of a statement: aliases of tables dropped (columns qualified by their table), optionally tables and columns replaced by role tokens (T0.., C0..) and literals by
    typed placeholders. Used for the signatures and for the abstract skeleton shown in reference entries."""
    t = tree.copy()
    tmap: dict = {}
    cmap: dict = {}
    amap: dict = {}
    for tb in t.find_all(exp.Table):
        nm = f"{tb.db}.{tb.name}" if tb.db else tb.name
        if not tb.db and nm.lower() in cte_names:
            continue
        tok = tmap.setdefault(nm, f"T{len(tmap)}") if abstract else nm
        amap[(tb.alias or tb.name).lower()] = tok
    amapo: dict = {}
    for al in t.find_all(exp.Alias):
        amapo.setdefault(al.alias.lower(), f"o{len(amapo)}")
    for c in t.find_all(exp.Column):
        if not c.table and c.name.lower() in amapo:                  # a reference to an output alias, not to a table column
            if not keep_aliases:
                c.set("this", exp.to_identifier(amapo[c.name.lower()]))
            continue
        tbl = amap.get((c.table or "").lower(), (c.table or "").lower())
        key = (tbl, c.name.lower())
        cname = cmap.setdefault(key, f"C{len(cmap)}") if abstract else c.name.lower()
        c.set("this", exp.to_identifier(cname))
        if c.table:
            c.set("table", exp.to_identifier(tbl))
    for tb in t.find_all(exp.Table):
        nm = f"{tb.db}.{tb.name}" if tb.db else tb.name
        if not tb.db and nm.lower() in cte_names:
            tb.set("alias", None)
            continue
        if abstract:
            tb.set("this", exp.to_identifier(tmap.get(nm, nm)))
            tb.set("db", None)
        tb.set("alias", None)
    if mask_literals:
        for lit in list(t.find_all(exp.Literal)):
            if isinstance(lit.parent, exp.Limit):
                lit.replace(exp.Literal.string("?lim") if not keep_aliases else exp.Var(this="?n"))
                continue
            kind, _ = _literal_kind(lit)
            lit.replace(exp.Var(this=f"?{kind}"))
        for b in list(t.find_all(exp.Boolean)):
            b.replace(exp.Var(this="?bool"))
    if not keep_aliases:
        for al in list(t.find_all(exp.Alias)):
            al.set("alias", exp.to_identifier(amapo[al.alias.lower()]))
    return t.sql(dialect="postgres", normalize=True)


def _signatures(tree: exp.Expression, cte_names: set) -> tuple[str, str, str]:
    """(exact, concrete, abstract) hashes of the normalised statement."""
    return (_h(canonical(tree, cte_names, False, False)), _h(canonical(tree, cte_names, True, False)), _h(canonical(tree, cte_names, True, True)))


def skeleton(sql: str) -> str:
    """The abstract shape of a statement as readable text (tables T0.., columns C0.., literals ?kind)."""
    tree = parse(sql)
    return canonical(tree, {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}, True, True, keep_aliases=True)
