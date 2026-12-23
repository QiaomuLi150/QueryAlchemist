"""Reviewed analytical operators: the extraction statement of a confirmed plan, compiled deterministically from its structured column definitions.

When every column of a plan belongs to a reviewed family, the dataset is computed by these operators instead of model-written SQL. The families are exactly those
`verify.py` can recompute (M22.3-R5/R6), and the statements are assembled from the same builders:
  - one row per applicant: copied application columns; row-level difference / sum / product of two columns, optionally divided by a declared constant; per-applicant
    count, count_distinct, sum, mean, min, max, ratio of totals and share of a 0/1 column over ONE history relation (directly or through one declared key), each with its
    own confirmed filters and window; a value from a relation holding one row per applicant;
  - one row per record: row-level values of the record and of its applicant;
  - grouped summaries over the grouped table, or (grouped applications) over one joined history relation.
Everything else (CASE bands, chained formulas, several relations in one column, undeclared windows) is NOT compiled: `unsupported()` says why, and the plan goes to
the governed model-written SQL path, which is verified against the same definitions.

Composition. The population is one subquery; every aggregated feature is pre-aggregated per applicant (or per group) inside that population and LEFT JOINed on the key,
so one row per member is kept and no join can multiply rows. A member with NO qualifying record takes the plan's no-record value (0 or NULL); a member WITH qualifying
records whose values are all unknown keeps NULL (the `present` marker distinguishes the two; no COALESCE over an aggregate).

What this does not establish. It computes the CONFIRMED definition; it does not establish that the definition is what the user meant. Its correctness is established by
tests against an independently written oracle, not by running it again: a run-time recomputation with the same builders would be the same computation."""
from __future__ import annotations

import re

from . import verify as V
from .consultant import keys_of, projection

APPLICATION = V.APPLICATION
_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


def _ident(name: str) -> str:
    if not _IDENT.match(name or ""):
        raise ValueError(f"{name!r} is not a plain column name")
    return name


def _empty(c: dict) -> str:
    return "0" if c.get("when_no_rows") == "zero" else "NULL"


def unsupported(plan: dict, disc) -> list[str]:
    """Why this plan cannot be computed by the reviewed operators ([] = it can)."""
    out = []
    grain = plan.get("grain")
    for e in projection(plan, disc):
        try:
            _ident(e["name"])
        except ValueError as ex:
            out.append(str(ex))
    if plan.get("target") and grain != "group" and not plan["target"].startswith(APPLICATION + "."):
        out.append(f"the outcome {plan['target']} is not an application column")
    keys = set(plan.get("group_by", [])) if grain == "group" else set()
    for c in plan["columns"]:
        name = c["name"]
        if grain == "group" and name in keys:
            if len(c["sources"]) != 1 or V.tables(c) != [plan["unit_table"]] or c.get("combine", "none") != "none":
                out.append(f"{name}: a group is formed from one column of {plan['unit_table']}")
            continue
        if grain == "history_record" and name in keys_of(plan, disc):
            continue
        if grain == "applicant" and V.copied(plan, c):
            continue
        if grain == "history_record" and c["sources"] == [f"{plan['unit_table']}.sk_id_curr"] and name == "sk_id_curr":
            continue
        why = V.reason(c, disc, plan)
        if not why and grain == "group":
            t = V.tables(c)[0]
            if c.get("aggregation") not in (*V.AGG, "ratio", "share"):
                why = f"the computation '{c.get('aggregation')}' is not a reviewed grouped measure"
            elif t != plan["unit_table"] and not (plan["unit_table"] == APPLICATION and V._link(t, disc)):
                why = f"it is read from {t}, which is not joined to each row of {plan['unit_table']} by the applicant"
        if not why and grain == "history_record" and not V.row_level(plan, c, disc):
            why = "only values of the record itself or of its applicant are compiled for one-row-per-record data"
        if why:
            out.append(f"{name}: {why}")
    return out


_SUGGEST = [
    ("several relations", "deliver each part as its own column (each is computed by the reviewed operators) and compute the combination with a follow-up question on the "
                          "delivered dataset"),
    ("filters and window are not part", "state the period and which records count (for example: opened in the 90 days before the application, not closed)"),
    ("rounding is applied only", "keep the unrounded figure, or round it with a follow-up question on the delivered dataset"),
    ("is not a reviewed grouped measure", "use count, count of different values, sum, mean, minimum, maximum, share or ratio of totals"),
    ("is not one the checks can reproduce", "use count, count of different values, sum, mean, minimum, maximum, share or ratio of totals"),
    ("cannot be reproduced", "use a column, or a difference, sum or product of two columns, optionally divided by a constant"),
    ("not declared", "say which ONE column is measured (for example: the sum of amt_credit_sum), and keep the conditions in filters; a count measures records"),
    ("window cannot be resolved", "give the period relative to the application (days or months before it)"),
]


def suggestion(reason: str) -> str:
    """A concrete revision that would let the reviewed operators compute a column, for an `unsupported()` reason ("" when none is known)."""
    return next((s for key, s in _SUGGEST if key in reason), "")


def _population(plan: dict, base: str, alias: str) -> str:
    flt = (plan.get("population_filter") or "").strip()
    return f"(SELECT * FROM {base}{f' WHERE {flt}' if flt else ''}) AS {alias}"


def _applicants(plan: dict) -> str:
    flt = (plan.get("population_filter") or "").strip() or "TRUE"
    return f"SELECT a.sk_id_curr FROM {APPLICATION} AS a WHERE {flt}"


def compile_plan(plan: dict, disc) -> str:
    """The extraction statement of the confirmed plan. Raises ValueError when `unsupported()` is not empty."""
    why = unsupported(plan, disc)
    if why:
        raise ValueError("; ".join(why))
    grain = plan["grain"]
    if grain == "applicant":
        return _applicant(plan, disc)
    if grain == "history_record":
        return _records(plan, disc)
    return _grouped(plan, disc)


def _applicant(plan: dict, disc) -> str:
    select, joins = ["a.sk_id_curr"], []
    if plan.get("target"):
        select.append(f"a.{_ident(plan['target'].rpartition('.')[2])}")
    names = {e["name"] for e in projection(plan, disc) if e["role"] != "column"}
    i = 0
    for c in plan["columns"]:
        name = _ident(c["name"])
        if name in names:
            continue
        if V.copied(plan, c):
            select.append(f"a.{_ident(c['sources'][0].rpartition('.')[2])} AS {name}")
            continue
        t = V.tables(c)[0]
        if V.row_level(plan, c, disc) and t == APPLICATION:
            select.append(f"{V._operand(c, 'a')} AS {name}")
            continue
        i += 1
        f = f"f{i}"
        source, owner = V._link(t, disc)
        where = [f"{owner}.sk_id_curr IN ({_applicants(plan)})"]
        if V.row_level(plan, c, disc):                               # a relation holding one row per applicant
            joins.append(f"LEFT JOIN (SELECT {owner}.sk_id_curr AS k, {V._operand(c)} AS v FROM {source} WHERE {where[0]}) AS {f} ON {f}.k = a.sk_id_curr")
            select.append(f"{f}.v AS {name}")
            continue
        where += V.conditions(c, disc)
        joins.append(f"LEFT JOIN (SELECT {owner}.sk_id_curr AS k, 1 AS present, {V.measure(c)} AS v FROM {source} WHERE {' AND '.join(where)} "
                     f"GROUP BY {owner}.sk_id_curr) AS {f} ON {f}.k = a.sk_id_curr")
        select.append(f"CASE WHEN {f}.present IS NULL THEN {_empty(c)} ELSE {f}.v END AS {name}")
    return f"SELECT {', '.join(select)} FROM {_population(plan, APPLICATION, 'a')} {' '.join(joins)}".strip()


def _records(plan: dict, disc) -> str:
    unit = plan["unit_table"]
    select = [f"x.{_ident(k)}" for k in keys_of(plan, disc)]
    join = ""
    needs_applicant = bool(plan.get("target")) or any(V.tables(c) == [APPLICATION] for c in plan["columns"])
    if needs_applicant:
        join = f" LEFT JOIN {APPLICATION} AS ap ON ap.sk_id_curr = x.sk_id_curr"
    if plan.get("target"):
        select.append(f"ap.{_ident(plan['target'].rpartition('.')[2])}")
    done = set(keys_of(plan, disc)) | ({plan["target"].rpartition(".")[2]} if plan.get("target") else set())
    for c in plan["columns"]:
        name = _ident(c["name"])
        if name in done:
            continue
        alias = "ap" if V.tables(c) == [APPLICATION] and unit != APPLICATION else "x"
        select.append(f"{V._operand(c, alias)} AS {name}")
    return f"SELECT {', '.join(select)} FROM {_population(plan, unit, 'x')}{join}"


def _grouped(plan: dict, disc) -> str:
    unit = plan["unit_table"]
    keys = [c for c in plan["columns"] if c["name"] in plan["group_by"]]
    measures = [c for c in plan["columns"] if c["name"] not in plan["group_by"]]
    key_src = [(_ident(k["name"]), _ident(k["sources"][0].rpartition(".")[2])) for k in keys]
    groups = (f"SELECT {', '.join(f'a.{s} AS {n}' for n, s in key_src)} FROM {_population(plan, unit, 'a')} "
              f"GROUP BY {', '.join(f'a.{s}' for _, s in key_src)}")
    select, joins = [f"g.{n}" for n, _ in key_src], []
    for i, c in enumerate(measures, 1):
        name, t, f = _ident(c["name"]), V.tables(c)[0], f"m{i}"
        cond = V.conditions(c, disc)
        where = f" WHERE {' AND '.join(cond)}" if cond else ""
        if t == unit:
            inner = (f"SELECT {', '.join(f'x.{s} AS {n}' for n, s in key_src)}, 1 AS present, {V.measure(c)} AS v FROM {_population(plan, unit, 'x')}{where} "
                     f"GROUP BY {', '.join(f'x.{s}' for _, s in key_src)}")
        else:
            source, owner = V._link(t, disc)
            inner = (f"SELECT {', '.join(f'a.{s} AS {n}' for n, s in key_src)}, 1 AS present, {V.measure(c)} AS v FROM {_population(plan, unit, 'a')} "
                     f"JOIN {source} ON {owner}.sk_id_curr = a.sk_id_curr{where} GROUP BY {', '.join(f'a.{s}' for _, s in key_src)}")
        on = " AND ".join(f"{f}.{n} IS NOT DISTINCT FROM g.{n}" for n, _ in key_src)
        joins.append(f"LEFT JOIN ({inner}) AS {f} ON {on}")
        select.append(f"CASE WHEN {f}.present IS NULL THEN {_empty(c)} ELSE {f}.v END AS {name}")
    order = ", ".join(f"g.{n}" for n, _ in key_src)
    return f"SELECT {', '.join(select)} FROM ({groups}) AS g {' '.join(joins)} ORDER BY {order}"
