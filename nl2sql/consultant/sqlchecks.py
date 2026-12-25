"""Static checks for SQL mistakes that run without error and return plausible, wrong data. Each follows from the catalog and the semantic layer:

  scope   an unqualified column in a subquery that none of the subquery's own tables has: PostgreSQL silently takes it from the outer query,
          so a filter such as `id IN (SELECT id FROM t)` where t has no `id` keeps every row
  ids     an equality (or IN) between two different identifier columns: they identify different things
  units   rows are counted or grouped by only part of a documented record identifier, which merges distinct records
  repeats an amount stored again on every row of the same unit (the amount due, on each part payment) is summed row by row
  stocks  a balance or level at the end of each month (a card's balance and limit) is summed over months, which adds the same debt up once per month
  kept    the plan keeps every applicant, but a join or a condition on a history table drops those with no record there
  delinq  a column that means "months past due" is computed without any of the relation's delinquency columns, so it counts months on file

`problems` are definite mistakes; `cautions` are readings that may be what the user wants but deserve a second look (a window that reaches past the most recent
period of its relation, a latest month chosen after filtering). Both come from the documented anchors, snapshots and delinquency conditions in semantics.json.
"""
from __future__ import annotations

import re

import sqlglot
from sqlglot import expressions as exp

from . import windows as W


def _columns(tables: list[dict]) -> dict[str, set]:
    return {t["table_id"]: {c["name"] for c in t["columns"]} for t in tables}


def identifier_columns(tables: list[dict], semantics: dict) -> set[str]:
    """Columns that name an entity: single-column keys (declared or documented) and foreign-key columns."""
    out: set[str] = set()
    for t in tables:
        if len(t.get("primary_key") or []) == 1:
            out.add(t["primary_key"][0])
        for fk in t.get("foreign_keys") or []:
            if len(fk["columns"]) == 1:
                out.add(fk["columns"][0])
    for meta in semantics.get("tables", {}).values():
        if len(meta.get("key") or []) == 1:
            out.add(meta["key"][0])
    return out


def _route(column: str, items: list[str], tables: list[dict], cols: dict) -> str:
    """When the missing column lives one declared foreign key away, say how to reach it."""
    for t in tables:
        if t["table_id"] not in items:
            continue
        for fk in t.get("foreign_keys") or []:
            parent = fk["references_table"]
            if column in cols.get(parent, set()):
                on = " AND ".join(f"x.{c} = p.{r}" for c, r in zip(fk["columns"], fk["references_columns"]))
                return f". {column} is in {parent}; select it through the join, e.g. (SELECT p.{column} FROM {parent} p JOIN {t['table_id']} x ON {on})"
    return ""


def _scope(tree, cols: dict, tables: list[dict]) -> list[str]:
    found = []
    for sel in tree.find_all(exp.Select):
        if sel.find_ancestor(exp.Select) is None:
            continue                                            # only subqueries can borrow a column from an outer query
        src = sel.args.get("from_") or sel.args.get("from")
        if src is None:
            continue
        items = [src.this] + [j.this for j in sel.args.get("joins") or []]
        if not all(isinstance(i, exp.Table) and f"{i.db}.{i.name}" in cols for i in items):
            continue                                            # a derived table or CTE: its columns are not in the catalog
        names = set().union(*(cols[f"{i.db}.{i.name}"] for i in items)) | {e.alias for e in sel.expressions if e.alias}
        for c in sel.find_all(exp.Column):
            if c.find_ancestor(exp.Select) is sel and not c.table and c.name not in names:
                tabs = ", ".join(f"{i.db}.{i.name}" for i in items)
                found.append(f"{c.name} is not a column of {tabs}, so PostgreSQL silently takes it from the outer query and the condition does not filter as written"
                             + _route(c.name, [f"{i.db}.{i.name}" for i in items], tables, cols))
    return found


def _ids(tree, ids: set) -> list[str]:
    found = []
    for eq in tree.find_all(exp.EQ):
        a, b = eq.left, eq.right
        if isinstance(a, exp.Column) and isinstance(b, exp.Column) and a.name in ids and b.name in ids and a.name != b.name:
            found.append(f"{a.sql()} is matched with {b.sql()}, but they identify different things")
    for inn in tree.find_all(exp.In):
        q = inn.args.get("query")
        sel = q.this if isinstance(q, exp.Subquery) else q
        if isinstance(inn.this, exp.Column) and isinstance(sel, exp.Select) and len(sel.expressions) == 1:
            inner = sel.expressions[0]
            if isinstance(inner, exp.Column) and inn.this.name in ids and inner.name in ids and inner.name != inn.this.name:
                found.append(f"{inn.this.sql()} is looked up among {inner.sql()} values, but they identify different things")
    return found


def _units(tree, semantics: dict) -> list[str]:
    units = [(t, name, set(key)) for t, m in semantics.get("tables", {}).items() for name, key in (m.get("units") or {}).items() if len(key) > 1]
    if not units:
        return []
    used = {f"{t.db}.{t.name}" for t in tree.find_all(exp.Table) if t.db}
    groups: list[set] = []
    for d in tree.find_all(exp.Distinct):
        items = []
        for e in d.expressions:
            items += list(e.expressions) if isinstance(e, exp.Tuple) else [e]
        groups.append({c.name for c in items if isinstance(c, exp.Column)})
    for sel in tree.find_all(exp.Select):
        if sel.args.get("group"):
            groups.append({c.name for c in sel.args["group"].expressions if isinstance(c, exp.Column)})
        if sel.args.get("distinct"):
            groups.append({c.name for c in sel.expressions if isinstance(c, exp.Column)})
    found = []
    for table, unit, key in units:
        if table not in used:
            continue
        for g in groups:
            have = g & key
            if len(have) >= 2 and have != key:
                found.append(f"a {unit} in {table} is identified by ({', '.join(sorted(key))}), but the SQL counts or groups by ({', '.join(sorted(have))}), which merges different ones")
    return found


def _repeats(tree, semantics: dict) -> list[str]:
    found = []
    for table, meta in semantics.get("tables", {}).items():
        for column, unit in (meta.get("repeated_per_unit") or {}).items():
            key = (meta.get("units") or {}).get(unit) or []
            for total in tree.find_all(exp.Sum):
                # the amount must be part of what is added up; only comparing it ("count rows where paid < due") is fine
                added = [c for c in total.find_all(exp.Column) if c.name == column and not isinstance(c.find_ancestor(exp.Predicate, exp.Sum), exp.Predicate)]
                if isinstance(total.this, exp.Distinct) or not added:
                    continue
                sel = total.find_ancestor(exp.Select)
                if sel is None:
                    continue
                src = sel.args.get("from_") or sel.args.get("from")
                items = ([src.this] if src is not None else []) + [j.this for j in sel.args.get("joins") or []]
                if any(isinstance(i, exp.Table) and f"{i.db}.{i.name}" == table for i in items):      # read straight from the table, not reduced first
                    found.append(f"{column} is repeated on every row of the same {unit} in {table}, so SUM({column}) counts one {unit} several times. First reduce to one row "
                                 f"per {unit} (GROUP BY sk_id_curr, {', '.join(key)}, taking MAX({column}) and summing the other amounts), then sum those rows")
    return found


# ------------------------------------------------------------------ the semantic layer's own rules
def _num(node):
    """The number a literal stands for (-3 is a negated literal), else None."""
    if isinstance(node, exp.Paren):
        return _num(node.this)
    if isinstance(node, exp.Neg):
        v = _num(node.this)
        return None if v is None else -v
    if isinstance(node, exp.Literal) and not node.is_string:
        try:
            return float(node.name)
        except ValueError:
            return None
    return None


def _sources(sel) -> dict[str, str]:
    """{alias or name: schema.table} for the tables a select reads directly."""
    src = sel.args.get("from_") or sel.args.get("from")
    items = ([src.this] if src is not None else []) + [j.this for j in sel.args.get("joins") or []]
    out = {}
    for i in items:
        if isinstance(i, exp.Table) and i.db:
            out[i.alias or i.name] = f"{i.db}.{i.name}"
            out.setdefault(i.name, f"{i.db}.{i.name}")
    return out


def _table_of(col: exp.Column, scope: dict[str, str], semantics: dict, key: str) -> str | None:
    """The table a column belongs to: by its qualifier, or the only table in scope that documents a `key` entry for that column name."""
    if col.table:
        return scope.get(col.table)
    hits = {t for t in scope.values() if col.name in (W.meta(semantics, t).get(key) or {}) or (key == "snapshot" and W.meta(semantics, t).get("snapshot"))}
    return hits.pop() if len(hits) == 1 else None


def _bounds(pred) -> tuple[exp.Column, float | None, float | None, list[float]] | None:
    """(column, highest value the predicate allows, lowest, listed values) for a comparison of a column with numbers; None for anything else."""
    if isinstance(pred, exp.Between) and isinstance(pred.this, exp.Column):
        lo, hi = _num(pred.args.get("low")), _num(pred.args.get("high"))
        return (pred.this, hi, lo, []) if hi is not None and lo is not None else None
    if isinstance(pred, exp.In) and isinstance(pred.this, exp.Column) and pred.expressions:
        vals = [_num(v) for v in pred.expressions]
        return (pred.this, max(vals), min(vals), vals) if all(v is not None for v in vals) else None
    if isinstance(pred, (exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ)):
        a, b, flip = pred.left, pred.right, False
        if isinstance(b, exp.Column) and _num(a) is not None:
            a, b, flip = b, a, True
        v = _num(b)
        if not isinstance(a, exp.Column) or v is None:
            return None
        kind = type(pred)
        if flip:
            kind = {exp.GT: exp.LT, exp.GTE: exp.LTE, exp.LT: exp.GT, exp.LTE: exp.GTE, exp.EQ: exp.EQ}[kind]
        if kind is exp.LTE:
            return a, v, None, []
        if kind is exp.LT:
            return a, v - 1, None, []
        if kind is exp.EQ:
            return a, v, v, [v]
        return a, None, v if kind is exp.GTE else v + 1, []
    return None


def _windows(tree, semantics: dict) -> list[str]:
    """A window that reaches past the most recent period its relation has (or into the application's own period) is not the window it looks like."""
    found = []
    for sel in tree.find_all(exp.Select):
        scope = _sources(sel)
        for pred in sel.find_all((exp.Between, exp.In, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ)):
            if pred.find_ancestor(exp.Select) is not sel:
                continue
            b = _bounds(pred)
            if b is None or b[1] is None:
                continue
            col, hi, lo, _ = b
            table = _table_of(col, scope, semantics, "anchors")
            a = (W.anchors_of(semantics, table) if table else {}).get(col.name)
            if not a or hi <= W.allowed_high(a):
                continue
            span = f", so it covers {int(a['latest'] - lo + 1)} {a['unit']}, not {int(hi - lo + 1)}" if lo is not None and not a.get("application_period") and a["latest"] < hi else ""
            if a["unit"] == "months" and not a.get("application_period"):
                found.append(f"{col.name} {int(hi)} is later than the most recent month of {table}, which is {a['latest']} (there is no month {int(hi)}): the window really ends at {a['latest']}{span}. "
                             f"The last N months are {col.name} BETWEEN -N AND {a['latest']}")
            elif a["unit"] == "months":
                found.append(f"the window includes month {int(a['latest'])} of {table}, the application month, which can include days after the application. Strictly before the application is {col.name} <= {W.allowed_high(a)}")
            else:
                found.append(f"the window on {col.name} of {table} reaches day {int(hi)}: day 0 is the application day itself, not before it. Before the application is {col.name} <= {W.allowed_high(a)}")
    return found


def _snapshot_tables(semantics: dict):
    for group in ("tables", "views"):
        for t, m in semantics.get(group, {}).items():
            if m.get("snapshot"):
                yield t, m["snapshot"]


def _stocks_summed(tree, semantics: dict) -> list[str]:
    found = []
    for table, snap in _snapshot_tables(semantics):
        stocks = set(snap.get("stocks") or [])
        for total in tree.find_all(exp.Sum):
            added = [c for c in total.find_all(exp.Column) if c.name in stocks and not isinstance(c.find_ancestor(exp.Predicate, exp.Sum), exp.Predicate)]
            if isinstance(total.this, exp.Distinct) or not added:
                continue
            sel = total.find_ancestor(exp.Select)
            if sel is None or table not in _sources(sel).values():
                continue                                                  # reduced first (one row per entity) or from somewhere else: fine
            one_month = any(isinstance(p, exp.EQ) and any(isinstance(c, exp.Column) and c.name == snap["period"] for c in (p.left, p.right)) and _bounds(p) is not None
                            for p in (sel.args["where"].find_all(exp.EQ) if sel.args.get("where") else []))
            if one_month:
                continue                                                  # a single month: nothing is added up twice
            ent = ", ".join(snap["entity"])
            found.append(f"{added[0].name} is a balance or level at the end of each month in {table}, so SUM({added[0].name}) over months adds the same amount up once per month. "
                         f"Take the latest month of each ({ent}) (then add the ({ent}) up if you want a total), or use an average or maximum over months")
    return found


def _latest_after_filter(tree, semantics: dict) -> list[str]:
    found = []
    for table, snap in _snapshot_tables(semantics):
        per, keep = snap["period"], set(snap["entity"]) | {snap["period"], "sk_id_curr"}
        state = set(snap.get("stocks") or []) | set(snap.get("flows") or []) | set(snap.get("state") or [])
        for sel in tree.find_all(exp.Select):
            if table not in _sources(sel).values() or not sel.args.get("where"):
                continue
            latest = any(isinstance(m, exp.Max) and m.find_ancestor(exp.Select) is sel and any(c.name == per for c in m.find_all(exp.Column)) for m in sel.find_all(exp.Max)) or any(
                isinstance(w.this, (exp.RowNumber, exp.Rank, exp.DenseRank)) and w.find_ancestor(exp.Select) is sel and w.args.get("order")
                and any(isinstance(o, exp.Ordered) and o.args.get("desc") and any(c.name == per for c in o.find_all(exp.Column)) for o in w.args["order"].expressions)
                for w in sel.find_all(exp.Window))
            tested = sorted({c.name for c in sel.args["where"].find_all(exp.Column) if c.name in state and c.name not in keep and c.find_ancestor(exp.Select) is sel})
            if latest and tested:
                found.append(f"the latest {per} of {table} is chosen after filtering on {', '.join(tested)}: that gives the latest month that satisfies the filter, not the latest month. "
                             f"Choose each ({', '.join(snap['entity'])})'s latest row first, then test it")
    return found


def _applicants_kept(tree, plan: dict | None, semantics: dict) -> list[str]:
    """A plan that keeps every applicant: no inner join to a history table and no condition on one outside its join."""
    if not plan or plan.get("grain") != "applicant":
        return []
    from .requirements import population_restrictions
    if population_restrictions(plan):
        return []                                                        # the plan itself restricts the population to those with records
    found = []
    for sel in tree.find_all(exp.Select):
        src = sel.args.get("from_") or sel.args.get("from")
        if src is None or not isinstance(src.this, exp.Table) or f"{src.this.db}.{src.this.name}" != "hc.application":
            continue
        for j in sel.args.get("joins") or []:
            t = j.this
            if isinstance(t, exp.Subquery):                                # a history table reduced first: still a join to that history
                inner = [f"{x.db}.{x.name}" for x in t.find_all(exp.Table) if x.db]
                table, names = (inner[0] if inner else ""), {t.alias}
            elif isinstance(t, exp.Table) and t.db:
                table, names = f"{t.db}.{t.name}", {t.alias or t.name}
            else:
                continue
            if not table or table == "hc.application" or (isinstance(t, exp.Table) and W.meta(semantics, table).get("key") == ["sk_id_curr"]):
                continue                                                  # one row per applicant: nobody is lost
            side = (j.args.get("side") or "").upper()
            if side not in ("LEFT", "FULL"):
                found.append(f"the join to {table} is an inner join, so applicants with no record there disappear, but the plan keeps every applicant. Use LEFT JOIN")
                continue
            where = sel.args.get("where")
            for conj in (list(where.this.flatten()) if where is not None and isinstance(where.this, exp.And) else [where.this] if where is not None else []):
                cols = [c for c in conj.find_all(exp.Column) if c.table in names and c.find_ancestor(exp.Select) is sel]
                keeps_nulls = any(isinstance(x, exp.Is) and isinstance(x.expression, exp.Null) and not x.args.get("negate") for x in conj.find_all(exp.Is)) or (
                    bool(cols) and all(c.find_ancestor(exp.Coalesce) is not None for c in cols))
                if cols and not keeps_nulls:
                    found.append(f"a condition on {table} in the WHERE clause removes the applicants with no record there, but the plan keeps every applicant. Put the condition in the join (ON ...)")
                    break
    return found


_DELINQUENT_WORDS = re.compile(r"past[ -]?due|overdue|delinquen\w*|\bdpd\b|arrears|\blate\b|days late", re.I)


def _delinquent_measure(tree, plan: dict | None, semantics: dict) -> list[str]:
    """A column whose name or definition says "past due / late" must be computed from the relation's delinquency columns, not from the rows on file."""
    if not plan:
        return []
    mentioned = {c.name for c in tree.find_all(exp.Column)}
    found = []
    for c in plan["columns"]:
        if c.get("aggregation") not in ("count", "count_distinct", "sum", "share", "ratio", "mean") or not _DELINQUENT_WORDS.search(f"{c['name']} {c['definition']}"):
            continue
        for table in {s.rpartition(".")[0] for s in c["sources"]}:
            d = W.meta(semantics, table).get("delinquent")
            if d and not mentioned & set(d["columns"]):
                found.append(f"{c['name']} is meant to count what is past due or late, but the SQL never uses {' or '.join(d['columns'])} of {table}: it counts what is on file. "
                             f"A delinquent record is one where {d['when']}")
    return found


def readable(sql: str) -> bool:
    """Whether the checks below can read this SQL at all (when they cannot, finding nothing establishes nothing)."""
    try:
        return sqlglot.parse_one(sql, read="postgres") is not None
    except Exception:  # noqa: BLE001
        return False


def problems(sql: str, tables: list[dict], semantics: dict, plan: dict | None = None) -> list[str]:
    """Every definite mistake found, [] when none (or when the SQL cannot be parsed). `plan` lets it check what the plan promised (every applicant kept, a delinquent measure)."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except Exception:  # noqa: BLE001
        return []
    out = (_scope(tree, _columns(tables), tables) + _ids(tree, identifier_columns(tables, semantics)) + _units(tree, semantics) + _repeats(tree, semantics)
           + _stocks_summed(tree, semantics) + _applicants_kept(tree, plan, semantics) + _delinquent_measure(tree, plan, semantics))
    return list(dict.fromkeys(out))


def cautions(sql: str, tables: list[dict], semantics: dict, plan: dict | None = None) -> list[str]:
    """Readings that may be what the user wants but deserve a second look: windows that reach past the relation's most recent period, a latest month chosen after filtering."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except Exception:  # noqa: BLE001
        return []
    return list(dict.fromkeys(_windows(tree, semantics) + _latest_after_filter(tree, semantics)))
