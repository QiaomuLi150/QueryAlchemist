"""The analytical scope an approved plan covers, applied by the execution gateway (qa.engine.Engine._authorized) to every VERIFICATION statement. The approved
statement itself is never rewritten.

Each relation a verification statement names is replaced by its rows that lie inside the confirmed definition:
  - the plan's base relation (applications, or the record / grouped table): the rows of the approved population;
  - a history relation that the plan's columns read: the rows of approved population members (directly, or through one declared key) that satisfy at least one of
    those columns' confirmed conditions (window and filters). A column without conditions makes every population row of that relation in scope;
  - a parent relation read only to link a history relation to applicants (a declared key): only its rows that link at least one row inside that history
    relation's scope (being a link does not authorize standalone analysis of the parent's other records);
  - a relation whose scope cannot be stated (a column of it with no confirmed window/filters, or conditions that cannot be resolved, or a view-derived column with
    conditions over it, or no link to the population): refused.
A relation the plan does not read is refused, and so is a statement that cannot be parsed. A refusal sends nothing to the database; the check it served is then not
established. The scope comes from the confirmed plan the approval is bound to, never from the rows of the result being checked.

The consequence the tests pin down (logical non-interference): for a fixed approved plan, changing a record outside this scope cannot change any verification
statement's result, so it cannot change a check, a diagnostic or a validation decision. It says nothing about timing or other side channels.

Scope is derived ONLY from a confirmed plan (consultant datasets, reviewed operators). It is never derived from a direct source question's SQL (M22.4-R2): a
direct source-query approval is always authorization.EXACT - the approved statement runs alone, nothing else is read, and its answer is not verified after it runs.
Statement-derived scope was withdrawn after it failed on joins, relationship membership and PostgreSQL relation modifiers (ONLY, TABLESAMPLE); see
docs/m22_4r2/DECISION.md."""
from __future__ import annotations

import sqlglot
from sqlglot import expressions as exp

from ..qa.authorization import OutOfScope
from . import verify as V
from . import views

APPLICATION = "hc.application"
KEY = "sk_id_curr"

__all__ = ["OutOfScope", "of_plan"]


def _feature_conditions(plan: dict, disc, base: str) -> dict[str, object]:
    """{relation: [condition SQL on alias x, ...] (OR-ed) | None (every population row) | str (why it cannot be scoped)} for the relations the columns read."""
    out: dict[str, object] = {}
    plan_ = plan if plan.get("grain") else {**plan, "grain": "applicant"}
    for c in plan.get("columns", []):
        rels = V.tables(c)
        for r in rels:
            if r == base:
                continue
            if r == APPLICATION:                                          # applicant attributes: one row per applicant, read whole within the population
                out.setdefault(r, None)
                continue
            if r in disc.sem.get("views", {}):                         # conditions on a view's columns cannot be carried to the tables beneath it
                for b in views.BASES.get(r, []):
                    if (c.get("filters") or c.get("window")) and b != base:
                        out[b] = f"{b} is read through {r} under conditions that cannot be stated on {b}"
            if isinstance(out.get(r), str):
                continue
            if len(rels) != 1 or not V.declared(c):
                out[r] = f"{c['name']} reads {r} without a confirmed window and filters"
                continue
            try:
                cond = V.conditions(c, disc)
            except Exception as e:  # noqa: BLE001
                out[r] = f"the conditions of {c['name']} cannot be resolved ({str(e)[:80]})"
                continue
            if not cond or out.get(r, []) is None:
                out[r] = None                                           # all of the population's rows of r
            else:
                out.setdefault(r, []).append("(" + " AND ".join(cond) + ")")
    return out


def of_plan(plan: dict, disc):
    """The rewriter for verification statements of this approved plan. Always a scope (an empty population filter still confines history relations to the
    confirmed feature conditions); `rewrite.key` identifies it (for caches)."""
    flt = (plan.get("population_filter") or "").strip()
    base = plan["unit_table"] if plan.get("grain") in ("history_record", "group") else APPLICATION
    predicate = ""
    if flt:
        try:
            predicate = sqlglot.parse_one(f"SELECT 1 WHERE {flt}", read="postgres").find(exp.Where).this.sql(dialect="postgres")
        except Exception as e:  # noqa: BLE001
            cause = e                          # M24-Q (M24-EXEC-01): `e` is unbound when this block ends (PEP 3110); the deferred refusal keeps its own reference

            def refuse(sql):
                raise OutOfScope("the approved population cannot be read from the plan") from cause
            refuse.key = f"unreadable|{flt}"
            from ..qa.authorization import PLAN_FAMILIES
            refuse.families = PLAN_FAMILIES
            return refuse
    where = f" WHERE {flt}" if flt else ""
    applicants = f"SELECT {KEY} FROM {base}{where}" if KEY in disc.columns(base) else ""
    features = _feature_conditions(plan, disc, base)
    reads = {s.rpartition(".")[0] for c in plan.get("columns", []) for s in c["sources"]} | {base, APPLICATION}
    for t in list(reads):
        reads |= set(views.BASES.get(t, []))
    links: dict[str, list] = {}                                       # parent -> [(child, fk)]: a relation linked to applicants through one declared key brings its parent
    for t in list(reads):
        if t in disc.tables and KEY not in disc.columns(t):
            for fk in disc.tables[t].get("foreign_keys", []):
                if KEY in disc.columns(fk["references_table"]):
                    links.setdefault(fk["references_table"], []).append((t, fk))
    reads |= set(links)
    in_filter = set()
    if flt:
        try:
            in_filter = {f"{t.db}.{t.name}" for t in sqlglot.parse_one(f"SELECT 1 WHERE {flt}", read="postgres").find_all(exp.Table) if t.db}
        except Exception:  # noqa: BLE001
            in_filter = set()

    def linked(parent: str) -> list[str]:
        """Conditions on parent alias x: it links at least one child row inside that child's confirmed scope. Being a link does not authorize standalone analysis
        of the parent's other records, so they are outside the scope; a child whose scope cannot be stated makes the parent unreadable too."""
        out = []
        for child, fk in links[parent]:
            crule = features.get(child)
            if isinstance(crule, str):
                raise OutOfScope(f"{parent} is read only to link {child}, whose scope cannot be stated: {crule}")
            on = " AND ".join(f"c.{c} = x.{r}" for c, r in zip(fk["columns"], fk["references_columns"]))
            inner = f"SELECT x.* FROM {child} AS x" + (f" WHERE {' OR '.join(crule)}" if crule else "")
            out.append(f"EXISTS (SELECT 1 FROM ({inner}) AS c WHERE {on})")
        return out

    def rows_of(table: str) -> str:
        if table == base:
            return f"SELECT * FROM {table}{where}"
        if table not in reads and table not in in_filter:
            raise OutOfScope(f"{table} is not part of the approved plan")
        rule = features.get(table)
        if isinstance(rule, str):
            raise OutOfScope(rule)
        if table == APPLICATION and not features.get(table):
            rule = None
        if table in links and (table not in features or rule):
            rule = list(rule or []) + linked(table)                   # a linking parent: only the rows that link an eligible child (or meet its own features)
        extra = f" AND ({' OR '.join(rule)})" if rule else ""
        if not applicants:
            raise OutOfScope(f"{table} cannot be related to the approved population")
        if KEY in disc.columns(table):
            return f"SELECT x.* FROM {table} AS x WHERE x.{KEY} IN ({applicants}){extra}"
        for fk in disc.tables.get(table, {}).get("foreign_keys", []):
            parent = fk["references_table"]
            if KEY in disc.columns(parent):
                on = " AND ".join(f"p.{r} = x.{c}" for c, r in zip(fk["columns"], fk["references_columns"]))
                return f"SELECT x.* FROM {table} AS x WHERE EXISTS (SELECT 1 FROM {parent} AS p WHERE {on} AND p.{KEY} IN ({applicants})){extra}"
        raise OutOfScope(f"{table} cannot be related to the approved population")

    def rewrite(sql: str) -> str:
        try:
            tree = sqlglot.parse_one(sql, read="postgres")
        except Exception as e:  # noqa: BLE001
            raise OutOfScope("the query cannot be read, so its scope cannot be established") from e
        if tree is None or not isinstance(tree, (exp.Select, exp.Union, exp.Subquery)) and not tree.find(exp.Select):
            raise OutOfScope("only a query can be a verification statement")

        def part_of_the_definition(node) -> bool:                     # a table inside the population condition itself defines the scope and is not narrowed by it
            if not predicate:
                return False
            while node.parent is not None:
                node = node.parent
                if isinstance(node, exp.Expression) and not isinstance(node, (exp.Select, exp.Where)) and node.sql(dialect="postgres") == predicate:
                    return True
            return False
        found = [t for t in tree.find_all(exp.Table) if not part_of_the_definition(t)]
        for t in found:
            if not t.db:
                if t.name and not any(t.name == (cte.alias_or_name) for cte in tree.find_all(exp.CTE)):
                    raise OutOfScope(f"{t.name} is not a schema-qualified relation of the approved plan")
                continue
            table, alias = f"{t.db}.{t.name}", t.alias or t.name
            for c in tree.find_all(exp.Column):                                   # schema-qualified references follow the new alias
                if c.args.get("db") is not None and c.db == t.db and c.table == t.name:
                    c.set("db", None)
            sub = sqlglot.parse_one(f"SELECT * FROM ({rows_of(table)}) AS {alias}", read="postgres")
            t.replace((sub.args.get("from_") or sub.args.get("from")).this)
        return tree.sql(dialect="postgres")
    rewrite.key = (f"{base}|{predicate}|" + "|".join(f"{r}:{v}" for r, v in sorted(features.items(), key=lambda kv: kv[0]))
                   + "|links:" + ",".join(f"{p}<{c}" for p, cs in sorted(links.items()) for c, _ in cs))
    from ..qa.authorization import PLAN_FAMILIES
    rewrite.families = PLAN_FAMILIES
    return rewrite
