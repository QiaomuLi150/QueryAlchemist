"""Validation and profiling of an extracted dataset against the confirmed plan.

Every check is computed from the returned rows, the approved SQL or a read-only reference query. Each check is pass / warn / fail with the observed
numbers. Things that cannot be verified are reported as "not_verified" with the reason, never as a pass.
"""
from __future__ import annotations

import math
import time
import re

import pandas as pd
import sqlglot
from sqlglot import expressions as exp

from . import methodology as M
from . import sqlchecks
from ..qa import authorization as AUTH
from . import verify
from . import views
from . import compile as K
from .consultant import exact_output, expected_columns, keys_of, population_table

MODELLING = ("classification", "regression", "factor_analysis", "segmentation")


def read(engine, sql: str, family: str = AUTH.REFERENCE):
    """A verification read over the source: admitted by the execution gateway only as a VERIFICATION operation of `family` (REFERENCE: a required certification
    check, unless the caller names a diagnostic family) under the approval's grant, which rewrites it into the approved analytical scope or refuses it (the check
    is then not established). As many rows as a complete export may hold; a result cut at that bound says so (`truncated`), and every check that compares against
    it reports "not verified" instead of treating it as the whole."""
    bound = getattr(engine, "export_row_limit", None)
    return (engine.execute(sql, limit=bound, operation=AUTH.VERIFICATION, family=family) if bound else
            engine.execute(sql, operation=AUTH.VERIFICATION, family=family))


def frame(columns: list, rows: list) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=[str(c).lower() for c in columns])
    for c in df.columns:
        if df[c].dtype == object:
            vals = df[c].dropna()
            if len(vals) and all(type(v).__name__ in ("Decimal", "int", "float") for v in vals.head(200)):
                df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


# ------------------------------------------------------------------ lineage
def lineage(sql: str, tables: list[dict]) -> dict[str, list[str]]:
    """{output column: [source table.column, ...]} from the SQL itself, through any verified view to the base tables.
    Columns whose lineage cannot be resolved are absent."""
    from sqlglot.lineage import lineage as walk
    sql = views.expand(sql)
    schema: dict = {}
    for t in tables:
        s, n = t["table_id"].split(".")
        schema.setdefault(s, {})[n] = {c["name"]: c["data_type"] for c in t["columns"]}
    out: dict[str, list[str]] = {}
    try:
        names = sqlglot.parse_one(sql, read="postgres").named_selects
    except Exception:  # noqa: BLE001
        return out
    for name in names:
        try:
            node = walk(name, sql, schema=schema, dialect="postgres")
        except Exception:  # noqa: BLE001
            continue
        srcs = set()
        for n in node.walk():
            if not n.downstream and isinstance(n.expression, exp.Table):
                t = n.expression
                srcs.add(f"{t.db}.{t.name}.{n.name.rpartition('.')[2].strip(chr(34))}")
        if not srcs:                                    # COUNT(*) reads no column: attribute it to the tables of the select that computes it
            for n in node.walk():
                sel = n.source if isinstance(n.source, exp.Select) else None
                if sel is not None and sel.find(exp.Count):
                    frm = sel.args.get("from_") or sel.args.get("from")
                    if frm is not None and isinstance(frm.this, exp.Table) and frm.this.db:
                        srcs.add(f"{frm.this.db}.{frm.this.name}.*")
        if srcs:
            out[name.lower()] = sorted(srcs)
    return out


def tables_read(sql: str) -> set[str]:
    try:
        return {f"{t.db}.{t.name}" for t in sqlglot.parse_one(sql, read="postgres").find_all(exp.Table) if t.db}
    except Exception:  # noqa: BLE001
        return set()


# ------------------------------------------------------------------ checks
def _check(checks: list, cid: str, status: str, detail: str):
    checks.append({"id": cid, "status": status, "detail": detail})


def _same(a: pd.Series, b: pd.Series) -> float:
    """Share of aligned values that are equal (NULL == NULL; numbers with a small relative tolerance)."""
    if not len(a):
        return 1.0
    both_null = a.isna() & b.isna()
    if pd.api.types.is_numeric_dtype(a) and pd.api.types.is_numeric_dtype(b):
        eq = (a.astype(float) - b.astype(float)).abs() <= 1e-6 * b.astype(float).abs().clip(lower=1.0)
    else:
        eq = a.astype(str) == b.astype(str)
    return float((eq.fillna(False) | both_null).mean())


def computed_by_operators(plan: dict, sql: str, disc) -> bool:
    """Is the statement character for character the reviewed operators' computation of this plan? NECESSARY, never sufficient, for reviewed-operator
    certification: the approval must also record that the reviewed operators produced it (Approval.origin). A model that returns the same text keeps every
    model-path obligation and its review."""
    try:
        return not K.unsupported(plan, disc) and AUTH.statement_id(K.compile_plan(plan, disc)) == AUTH.statement_id(sql)
    except Exception:  # noqa: BLE001
        return False


def validate(plan: dict, sql: str, df: pd.DataFrame, truncated: bool, engine, disc) -> dict:
    """Reviewed-operator obligations apply only when the approval this runs under records that the reviewed operators produced the statement (the grant's
    origin, bound into the approval digest) AND the statement is the compiler's output; otherwise - including model SQL with the same text, or no grant - the
    model path's obligations (the stronger checks)."""
    grant = engine.grant() if hasattr(engine, "grant") else None
    compiled = getattr(grant, "origin", AUTH.MODEL_SQL) == AUTH.REVIEWED_OPERATORS and computed_by_operators(plan, sql, disc)
    checks: list[dict] = []
    timings: dict[str, float] = {}
    clock = [time.perf_counter()]

    def lap(name: str):
        now = time.perf_counter()
        timings[name], clock[0] = round(now - clock[0], 2), now
    keys = keys_of(plan, disc)
    want = expected_columns(plan, disc)
    n = len(df)
    modelling = plan["approach_type"] in MODELLING and plan["grain"] != "group"

    _check(checks, "complete_result", "fail" if truncated else "pass", f"{n:,} rows, the whole result" if not truncated else
           f"{n:,} rows - INCOMPLETE: the result was cut at the export limit, so this is only the first {n:,} rows and an export of it is not the dataset")
    missing = [c for c in want if c not in df.columns]
    extra = [c for c in df.columns if c not in want]
    _check(checks, "required_columns", "fail" if missing else "pass",
           f"missing: {', '.join(missing)}" if missing else f"all {len(want)} planned columns present" + (f" (plus {', '.join(extra)})" if extra else ""))
    if extra:
        _check(checks, "unplanned_columns", "warn", f"{', '.join(extra)} {'is' if len(extra) == 1 else 'are'} in the result but not in the plan. Nobody defined or approved "
               f"{'it' if len(extra) == 1 else 'them'} and no check covers {'it' if len(extra) == 1 else 'them'}, so the guidance does not use {'it' if len(extra) == 1 else 'them'}; "
               "read the SQL before relying on any of them")

    if exact_output(plan):                                  # M25 (P0): the user listed the fields; the result must be those fields, in the plan's order, and nothing else
        wrong = [c for c in df.columns if c not in want]
        if wrong or (not missing and list(df.columns) != want):
            _check(checks, "projection_exact", "fail", (f"not requested, but in the result: {', '.join(wrong)}" if wrong else f"the columns are in another order than the plan's ({', '.join(want)})")
                   + ". The user listed the fields they want; this dataset does not match that list")
        else:
            _check(checks, "projection_exact", "pass", f"exactly the {len(want)} columns of the plan, in its order: the fields the user listed" + (" (analyst-edited plan)" if plan["output"].get("by") == "analyst" else ""))

    # grain
    have_keys = [k for k in keys if k in df.columns]
    if keys and len(have_keys) == len(keys) and n:
        dup = int(df.duplicated(keys).sum())
        nulls = int(df[keys].isna().any(axis=1).sum()) if plan["grain"] != "group" else 0
        _check(checks, "entity_grain", "fail" if dup or nulls else "pass",
               f"{dup:,} duplicate rows and {nulls:,} empty keys on ({', '.join(keys)})" if dup or nulls else f"one row per ({', '.join(keys)}): no duplicates")
    else:
        _check(checks, "entity_grain", "fail", f"key column(s) {', '.join(keys) or '(none)'} not in the result; grain cannot be established" if n else "no rows")

    # population
    flt = plan.get("population_filter", "")
    where = f" WHERE {flt}" if flt else ""
    reference = None
    try:
        if plan["grain"] == "applicant":
            have = disc.columns("hc.application")
            copied = [c["sources"][0].rpartition(".")[2] for c in plan["columns"] if len(c["sources"]) == 1 and c["sources"][0].startswith("hc.application.")]
            if plan.get("target", "").startswith("hc.application."):
                copied.append(plan["target"].rpartition(".")[2])
            wanted = ["sk_id_curr"] + sorted({c for c in copied if c in have and c != "sk_id_curr"})
            r = read(engine, f"SELECT {', '.join(wanted)} FROM hc.application{where}")
            if r.truncated:
                _check(checks, "population", "not_verified", f"the population is larger than the {r.limit:,} rows a check may read, so it was not compared")
            else:
                reference = frame(r.columns, r.rows).set_index("sk_id_curr")
                got = set(df["sk_id_curr"].dropna()) if "sk_id_curr" in df else set()
                outside, absent = len(got - set(reference.index)), len(set(reference.index) - got)
                _check(checks, "population", "fail" if outside or absent else "pass",
                       f"{absent:,} applicants of the population are missing and {outside:,} rows are outside it" if outside or absent
                       else f"exactly the {len(reference):,} applicants of the stated population")
        elif plan["grain"] == "history_record":
            t = population_table(plan)
            expected = read(engine, f"SELECT count(*) FROM {t}{where}").rows[0][0]
            ids = [k for k in keys if k in df.columns]
            if truncated and n < expected:         # the shortfall IS the truncation, already reported by complete_result: it cannot also be a population defect
                _check(checks, "population", "not_verified", f"{n:,} rows of the {expected:,} records of {t} in the stated population: the result was cut, so the population was not compared")
            elif expected != n or not ids or len(ids) != len(keys):
                _check(checks, "population", "pass" if expected == n and ids else "fail", f"{n:,} rows; {expected:,} records of {t} are in the stated population")
            else:                                      # the same number of rows is not the same rows: the keys are compared
                r = read(engine, f"SELECT {', '.join(ids)} FROM {t}{where}")
                if r.truncated:
                    _check(checks, "population", "not_verified", f"the population is larger than the {r.limit:,} rows a check may read, so it was not compared")
                else:
                    same = set(map(tuple, frame(r.columns, r.rows)[ids].itertuples(index=False))) == set(map(tuple, df[ids].itertuples(index=False)))
                    _check(checks, "population", "pass" if same else "fail",
                           f"{n:,} rows; {expected:,} records of {t} are in the stated population" + ("" if same else ", and they are not the same records"))
        else:
            _check(checks, "population", *verify.grouped(plan, df, engine, disc, read, frame, compiled))
    except Exception as e:  # noqa: BLE001
        _check(checks, "population", "not_verified", f"reference query failed: {str(e).splitlines()[0][:140]}")

    lap("population_reference")
    nobody = [t for t, n in (plan.get("coverage") or {}).items() if n == 0 and plan.get("population_count")]
    if nobody:
        _check(checks, "coverage", "fail", f"none of the {plan['population_count']:,} rows of the population has any record in {', '.join(nobody)}: "
                                           "the population and the columns taken from there contradict each other")
    # sample size and missingness
    if plan["grain"] != "group":
        _check(checks, "sample_size", "fail" if n == 0 or (modelling and n < 50) else "warn" if modelling and n < 1000 else "pass", f"{n:,} rows")
    else:
        _check(checks, "sample_size", "fail" if n == 0 else "pass", f"{n:,} groups")
    empty = [c for c in df.columns if n and df[c].isna().all()]
    heavy = {c: float(df[c].isna().mean()) for c in df.columns if n and c not in empty and df[c].isna().mean() > 0.4}
    _check(checks, "missing_values", "fail" if empty else "warn" if heavy else "pass",
           (f"entirely empty: {', '.join(empty)}. " if empty else "") + ("mostly missing: " + ", ".join(f"{c} {100 * v:.0f}%" for c, v in heavy.items()) if heavy else "" if empty else "no column is more than 40% missing"))
    negative = [c["name"] for c in plan["columns"] if c["name"] in df.columns and re.search(r"(^|_)(age|since|before|count|cnt|number|tenure|duration)(_|$)", c["name"])
                and pd.api.types.is_numeric_dtype(df[c["name"]]) and df[c["name"]].notna().any() and (df[c["name"]].dropna() <= 0).all() and (df[c["name"]] < 0).any()]
    if negative:
        _check(checks, "value_sign", "fail", f"every value is zero or negative in {', '.join(negative)}, which should be a positive quantity: the sign is probably reversed")
    constant = [c for c in df.columns if n > 1 and df[c].nunique(dropna=False) == 1]
    if constant:
        _check(checks, "constant_columns", "warn", f"same value in every row: {', '.join(constant)}")

    # target
    tname = plan["target"].rpartition(".")[2] if plan.get("target") and plan["grain"] != "group" else ""
    if tname:
        if tname not in df.columns:
            _check(checks, "target", "fail", f"target column {tname} is missing")
        else:
            y = df[tname]
            if plan["target"] == "hc.application.target" and plan["approach_type"] in ("classification", "factor_analysis"):
                values = set(y.dropna().unique())
                pos = int((y == 1).sum())
                bad = not values <= {0, 1} or y.isna().any() or len(values) < 2
                _check(checks, "target", "fail" if bad else "warn" if pos < 100 else "pass",
                       f"{pos:,} positive of {n:,} rows ({100 * pos / max(n, 1):.1f}%)" + (f"; {int(y.isna().sum()):,} unknown outcomes" if y.isna().any() else "") + ("" if len(values) > 1 else "; only one class present"))
            else:
                _check(checks, "target", "fail" if y.isna().all() else "pass", f"{int(y.notna().sum()):,} of {n:,} rows have a value")
    elif plan["approach_type"] in ("classification", "regression") and plan["grain"] != "group":
        _check(checks, "target", "fail", "the plan has no target")

    # values copied from the application table must equal the source
    if reference is not None and "sk_id_curr" in df.columns and not df["sk_id_curr"].duplicated().any():
        direct = [(c["name"], c["sources"][0].rpartition(".")[2]) for c in plan["columns"]
                  if len(c["sources"]) == 1 and c["sources"][0].startswith("hc.application.") and c["name"] == c["sources"][0].rpartition(".")[2]]
        if tname and plan["target"].startswith("hc.application."):
            direct.append((tname, plan["target"].rpartition(".")[2]))
        wrong, checked = [], 0
        d = df.set_index("sk_id_curr")
        d = d.loc[d.index.intersection(reference.index)]
        for col, src in direct:
            if col in d.columns and src in reference.columns:
                checked += 1
                share = _same(d[col], reference.loc[d.index, src])
                if share < 0.999:
                    wrong.append(f"{col} differs from {src} in {100 * (1 - share):.1f}% of rows")
        if checked:
            _check(checks, "source_values", "fail" if wrong else "pass", "; ".join(wrong) if wrong else f"{checked} column(s) copied from hc.application match the source row by row")

    lap("value_checks")
    # leakage: lineage and near-perfect agreement with the target
    lin = lineage(sql, engine.tables)
    lap("lineage")
    if tname and plan["target"]:
        leaks = [c for c, s in lin.items() if c != tname and plan["target"] in s]
        if tname in df.columns and pd.api.types.is_numeric_dtype(df[tname]):
            for c in df.columns:
                if c not in (tname, *keys) and pd.api.types.is_numeric_dtype(df[c]) and df[c].nunique() > 1:
                    r = df[c].astype(float).corr(df[tname].astype(float))
                    if r is not None and not math.isnan(r) and abs(r) > 0.95:
                        leaks.append(c)
        untraced = [c for c in df.columns if c not in (tname, *keys) and c not in lin]
        _check(checks, "target_derivation", "fail" if leaks else "not_verified" if untraced else "pass",
               f"derived from or nearly identical to the outcome: {', '.join(sorted(set(leaks)))}" if leaks
               else f"the SQL could not be traced for {', '.join(untraced)}, so it is not established that no column is computed from the outcome" if untraced
               else "no column is computed from the outcome column (traced through the SQL) and none is nearly identical to it (|r| <= 0.95)")

    # timing: every history table read, against its documented time columns; a counterfactual re-run for tables holding later rows
    _timing_check(checks, plan, sql, df, keys, engine, disc)
    lap("timing_counterfactual")

    # lineage coverage: does each planned column read the sources the plan named?
    rows, off = [], []
    for c in plan["columns"]:
        got = lin.get(c["name"])
        rows.append({"column": c["name"], "planned": c["sources"], "sql_reads": got})
        planned = {base for s in c["sources"] for base in views.BASES.get(s.rpartition(".")[0], [s.rpartition(".")[0]])}
        if got and not planned & {s.rpartition(".")[0] for s in got}:
            off.append(f"{c['name']} reads {', '.join(got)}")
    unresolved = [r["column"] for r in rows if not r["sql_reads"]]
    _check(checks, "feature_lineage", "warn" if off else "not_verified" if unresolved and len(unresolved) == len(rows) else "pass",
           "; ".join(off) if off else f"{len(rows) - len(unresolved)} of {len(rows)} columns traced to the planned tables" + (f"; not traceable: {', '.join(unresolved)}" if unresolved else ""))

    _semantic_checks(checks, plan, df, keys, engine, disc)
    lap("semantic_checks")
    covered: list = []
    if plan["grain"] != "group":
        results, covered = (verify.compiled_features if compiled else verify.features)(plan, df, engine, disc, read, frame)
        for cid, status, detail in results:
            _check(checks, cid, status, detail)
    lap("feature_references")
    if plan["grain"] == "group":                             # groups and measures are established together, by the population check
        how = next((c["status"] for c in checks if c["id"] == "population"), "not_verified")
        covered = [{"column": c["name"], "how": (verify.OPERATOR if compiled else "recomputed from its confirmed definition") if how == "pass" else "not verified"}
                   for c in plan["columns"] if c["name"] not in plan.get("group_by", [])]
    found = sqlchecks.problems(sql, engine.tables, disc.sem, plan)
    readable = sqlchecks.readable(sql)
    _check(checks, "sql_logic", "fail" if found else "pass" if readable else "not_verified",
           "; ".join(found) if found else "the SQL could not be read by the checks" if not readable else "no column borrowed from an outer query, no match between different identifiers, no partial record identifier, no balance summed over months, "
                                          "no applicant dropped that the plan keeps, no delinquent measure computed without its condition")
    look = sqlchecks.cautions(sql, engine.tables, disc.sem, plan)
    if look:
        _check(checks, "window_scope", "warn", "; ".join(look))
    lap("sql_checks")
    return {"checks": checks, "lineage": rows, "coverage": covered, **certify(plan, df, checks, compiled), "warnings": [c["id"] for c in checks if c["status"] == "warn"],
            "unplanned": extra, "timings": timings, "computation": "reviewed_operators" if compiled else "model_sql"}


ADVISORY = ("unplanned_columns", "constant_columns", "feature_lineage", "timing", "window_scope")          # reported with a delivery; never decide it


def obligations(plan: dict, df: pd.DataFrame, compiled: bool = False) -> list[str]:
    """The material checks that APPLY to this plan and result. Decided from the plan and the returned columns only, never from whether a check managed to run: a check that
    applies and was not established is inconclusive, not inapplicable.
      always                complete_result, required_columns, entity_grain, population, sample_size, missing_values, sql_logic
      target                the plan has a target (one row per applicant or record), or is a classification or regression
      target_derivation     the plan has a target (one row per applicant or record)
      source_values         one row per applicant with a column copied under its own name from hc.application (the target included)
      value_ranges          a planned count, distinct count or share is in the result, numeric and not empty
      feature_values        a non-key column that is not a same-named copy of an application column (history figures, and values computed from the row)
      no_history_values     one row per applicant with a zero / empty no-history rule over one history table
    A dataset computed by the reviewed operators (`compiled`) owes `reviewed_operator` (statement identity, share preconditions) INSTEAD of feature_values and
    no_history_values: recomputing its values with the same builders would be the same computation, not a check."""
    out = ["complete_result", "required_columns", "entity_grain", "population", "sample_size", "missing_values", "sql_logic"]
    if exact_output(plan):
        out.append("projection_exact")
    grouped = plan["grain"] == "group"
    target = plan.get("target") if not grouped else ""
    if target or (not grouped and plan["approach_type"] in ("classification", "regression")):
        out.append("target")
    if target:
        out.append("target_derivation")
    cols = [c for c in plan["columns"] if c["name"] in df.columns]
    if plan["grain"] == "applicant":
        if (target or "").startswith("hc.application.") or any(len(c["sources"]) == 1 and c["sources"][0] == f"hc.application.{c['name']}" for c in cols):
            out.append("source_values")
        if any(c.get("when_no_rows") in ("zero", "null") and len({s.rpartition(".")[0] for s in c["sources"]} - {"hc.application"}) == 1 for c in cols):
            out.append("no_history_values")
    if not grouped:
        keys = {"sk_id_curr"} | ({plan["target"].rpartition(".")[2]} if plan.get("target") else set())
        if any(c["name"] not in keys and not verify.copied(plan, c) for c in plan["columns"]):
            out.append("feature_values")
    if any(c.get("aggregation") in ("count", "count_distinct", "share") and df[c["name"]].notna().any() for c in cols):
        out.append("value_ranges")
    if compiled:
        out = [x for x in out if x not in ("feature_values", "no_history_values")] + (["reviewed_operator"] if not grouped else [])
    return out


def certify(plan: dict, df: pd.DataFrame, checks: list, compiled: bool = False) -> dict:
    """The ONE decision every consumer reads: `ok` only when every applicable material check was positively established (passed, possibly with an advisory warning) and none failed."""
    status: dict[str, str] = {}
    for c in checks:
        status[c["id"]] = c["status"]
    needed = obligations(plan, df, compiled)
    for cid in needed:
        if cid not in status:
            _check(checks, cid, "not_verified", "this check applies to the dataset but could not be carried out")
            status[cid] = "not_verified"
    failed = [c["id"] for c in checks if c["status"] == "fail"]
    open_ = [cid for cid in needed if status[cid] == "not_verified" and cid not in ADVISORY]
    return {"ok": not failed and not open_, "failed": failed, "unestablished": open_}


def _without_late_rows(sql: str, table: str, as_of: list[str], mutable: list[str] | None = None, columns: list[str] | None = None) -> str | None:
    """The same SQL with `table` replaced by what was known before the application: rows dated on/after it removed (NULL times kept) or,
    when only some values change after a row is created (`mutable`), those values blanked for rows updated on/after it."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except Exception:  # noqa: BLE001
        return None
    schema, name = table.split(".")
    late = " OR ".join(f"COALESCE({c}, -1) >= 0" for c in as_of)
    if mutable and columns:
        sel = ", ".join(f"CASE WHEN {late} THEN NULL ELSE {c} END AS {c}" if c in mutable else c for c in columns)
        sub = f"(SELECT {sel} FROM {table}) AS {{alias}}"
    else:
        sub = f"(SELECT * FROM {table} WHERE NOT ({late})) AS {{alias}}"
    hit = False
    for t in list(tree.find_all(exp.Table)):
        if t.db == schema and t.name == name:
            t.replace(sqlglot.parse_one(sub.format(alias=t.alias or name), read="postgres"))
            hit = True
    return tree.sql(dialect="postgres") if hit else None


def _aligned(a: pd.DataFrame, b: pd.DataFrame, keys: list[str]) -> tuple[list[str], int]:
    """(columns whose values differ, number of rows affected) between two results of the same query, aligned on the keys; ([], 0) when identical."""
    if list(a.columns) != list(b.columns):
        return ["(different columns)"], len(a)
    if keys and all(k in a.columns for k in keys) and not a.duplicated(keys).any() and not b.duplicated(keys).any():
        a, b = a.set_index(keys), b.set_index(keys)
        if set(a.index) != set(b.index):
            return ["which rows are included"], len(set(a.index) ^ set(b.index))
        b = b.loc[a.index]
    else:
        if len(a) != len(b):
            return ["which rows are included"], abs(len(a) - len(b))
        a, b = a.sort_values(list(a.columns)).reset_index(drop=True), b.sort_values(list(b.columns)).reset_index(drop=True)
    cols, rows = [], pd.Series(False, index=a.index)
    for c in a.columns:
        both = a[c].isna() & b[c].isna()
        if pd.api.types.is_numeric_dtype(a[c]) and pd.api.types.is_numeric_dtype(b[c]):
            eq = (a[c].astype(float) - b[c].astype(float)).abs() <= 1e-6 * b[c].astype(float).abs().clip(lower=1.0)
        else:
            eq = a[c].astype(str) == b[c].astype(str)
        diff = ~(eq.fillna(False) | both)
        if diff.any():
            cols.append(c)
            rows |= diff
    return cols, int(rows.sum())


def _timing_check(checks, plan, sql, df, keys, engine, disc):
    needed = views.bases_needed(sql)
    sql = views.expand(sql)                       # what was known before the application is decided on the base tables
    timing = M.table_timing(disc)
    cols_read, tabs = M.read_columns(sql, disc)
    used = sorted(t for t in (tabs or tables_read(sql))
                  if timing.get(t, {}).get("status") in ("verified", "qualified", "unknown", "not_examined") and (needed is None or t in needed))
    if not used:
        return
    ok, warn = [], []
    for t in used:
        x = timing[t]
        mutable = x.get("mutable") or []
        if x["status"] == "verified":
            ok.append(f"{t} ({x['text']})")
        elif x["status"] in ("unknown", "not_examined"):
            warn.append(f"{t}: {x['text']}")
        elif mutable and cols_read and not {f"{t}.{c}" for c in mutable} & cols_read:
            ok.append(f"{t} (only values fixed when each row was created are read; {x['after_rows']:,} rows updated later do not matter)")
        else:
            alt = _without_late_rows(sql, t, x["as_of"], mutable, list(disc.columns(t)))
            try:
                r = read(engine, alt, AUTH.TIMING) if alt else None
            except Exception as e:  # noqa: BLE001
                r, alt = None, None
                warn.append(f"{t}: {x['text']}; re-running without them failed ({str(e).splitlines()[0][:100]})")
                continue
            if r is None:
                warn.append(f"{t}: {x['text']}; it could not be checked whether they affect this dataset")
                continue
            diff, n_rows = _aligned(df, frame(r.columns, r.rows), keys)
            if diff:
                warn.append(f"{t}: {x['text']}. Re-running the SQL with only what was known before the application changes {', '.join(diff[:5])} for "
                            f"{n_rows:,} of {len(df):,} rows, so those rows include information from on or after the application")
            else:
                ok.append(f"{t} ({x['after_rows']:,} rows dated or updated on or after the application exist, but re-running the SQL with only what was known before gives an identical dataset)")
    _check(checks, "timing", "warn" if warn else "pass", "; ".join(warn) if warn else "history used is dated before the application: " + "; ".join(ok))


def _semantic_checks(checks, plan, df, keys, engine, disc):
    """Checks that follow from each column's declared aggregation and no-rows rule (both part of the confirmed plan)."""
    n = len(df)
    if not n:
        return
    bad, warn, checked = [], [], 0
    for c in plan["columns"]:
        name, agg = c["name"], c.get("aggregation", "other")
        if name not in df.columns:
            continue
        if not pd.api.types.is_numeric_dtype(df[name]):
            if agg in ("count", "count_distinct", "share") and df[name].notna().any():          # a count that is not a number is not a count
                checked += 1
                bad.append(f"{name} is a {'share' if agg == 'share' else 'count'} but its values are not numbers")
            continue
        s = df[name].dropna().astype(float)
        if not len(s):
            continue
        if agg in ("count", "count_distinct"):
            checked += 1
            if (s < 0).any() or (s % 1 != 0).any():
                bad.append(f"{name} is a count but has negative or fractional values")
        elif agg == "share":
            checked += 1
            if s.min() < 0 or s.max() > 100:
                bad.append(f"{name} is a share but ranges from {s.min():g} to {s.max():g}")
        elif agg in ("min", "max", "mean", "median", "sum"):
            src = [x for x in c["sources"] if not x.rpartition(".")[2].startswith("sk_id")]
            if len(src) != 1:
                continue
            p = disc.profile(src[0])
            lo, hi = p.get("min"), p.get("max")
            if lo is None or hi is None:
                continue
            checked += 1
            tol = 1e-6 * max(abs(lo), abs(hi), 1)
            if agg == "sum":
                if lo >= 0 and s.min() < -tol:
                    warn.append(f"{name} sums {src[0]}, which is never negative, but has negative values")
            elif not ((s.min() >= lo - tol and s.max() <= hi + tol) or (s.min() >= -hi - tol and s.max() <= -lo + tol)):
                warn.append(f"{name} ({agg} of {src[0]}) ranges from {s.min():g} to {s.max():g}, outside the source range {lo:g} to {hi:g}")
    if checked:
        _check(checks, "value_ranges", "fail" if bad else "warn" if warn else "pass",
               "; ".join(bad + warn) if bad or warn else f"{checked} aggregated column(s) lie within the possible range of their source")


# ------------------------------------------------------------------ profile
def profile(plan: dict, df: pd.DataFrame, disc) -> dict:
    """Column statistics and, when a binary outcome is present, how each column relates to it (association only)."""
    keys = set(keys_of(plan, disc)) if plan["grain"] != "group" else set()
    tname = plan["target"].rpartition(".")[2] if plan.get("target") else ""
    y = df[tname] if tname in df.columns and plan["grain"] != "group" else None
    binary = y is not None and set(y.dropna().unique()) <= {0, 1} and y.nunique() == 2
    cols = []
    for c in df.columns:
        if c in keys:
            continue
        s = df[c]
        d: dict = {"column": c, "missing_pct": round(100 * float(s.isna().mean()), 1) if len(s) else 0.0, "distinct": int(s.nunique()), "observed": int(s.notna().sum()), "missing": int(s.isna().sum())}
        if pd.api.types.is_numeric_dtype(s) and s.nunique() > 10:
            q = s.astype(float).quantile([0, .25, .5, .75, 1.0])
            d.update(kind="numeric", mean=_r(s.mean()), min=_r(q[0.0]), p25=_r(q[0.25]), median=_r(q[0.5]), p75=_r(q[0.75]), max=_r(q[1.0]),
                     skew=_r(s.astype(float).skew()), zero_pct=round(100 * float((s == 0).mean()), 1))
            if (s == 365243).any():
                d["note"] = f"{int((s == 365243).sum())} rows hold the sentinel 365243 (not employed)"
            if binary and c != tname:
                d.update(corr_with_outcome=_r(s.astype(float).corr(y.astype(float))), corr_n=int((s.notna() & y.notna()).sum()),
                         mean_when_outcome_1=_r(s[y == 1].mean()), mean_when_outcome_0=_r(s[y == 0].mean()), n_outcome_1=int(((y == 1) & s.notna()).sum()), n_outcome_0=int(((y == 0) & s.notna()).sum()))
                zero = s == 0
                if 30 <= int(zero.sum()) < int(s.notna().sum()):                  # a count that is often 0: "none" against "some" is the comparison people ask for, so it is computed, not approximated from a bin
                    nonzero = s.notna() & ~zero
                    d.update(zero_rows=int(zero.sum()), zero_known=int(y[zero].notna().sum()), zero_positive=int(y[zero].sum()), outcome_rate_when_zero=_r(y[zero].mean()),
                             nonzero_rows=int(nonzero.sum()), nonzero_known=int(y[nonzero].notna().sum()), nonzero_positive=int(y[nonzero].sum()), outcome_rate_when_nonzero=_r(y[nonzero].mean()))
                try:
                    q4, whole = pd.qcut(s, 4, duplicates="drop"), _whole_numbers(s)
                    grouped = y.groupby(q4, observed=True)
                    sizes = grouped.size()
                    known, positive = grouped.count(), grouped.sum()
                    d["outcome_rate_by_quartile"] = [{"range": _range_label(k, whole), "rows": int(sizes[k]), "known": int(known[k]), "positive": int(positive[k]), "rate": _r(v)} for k, v in grouped.mean().items()]
                except ValueError:
                    pass
        else:
            vc = s.value_counts(dropna=False).head(8)
            def of(k):
                return y[s.isna() if pd.isna(k) else s == k]
            d.update(kind="categorical", top=[{"value": None if pd.isna(k) else (k.item() if hasattr(k, "item") else k), "rows": int(v),
                                              **({"outcome_rate": _r(of(k).mean()), "known": int(of(k).notna().sum()), "positive": int(of(k).sum())} if binary and c != tname else {})}
                                             for k, v in vc.items()])
        cols.append(d)
    out = {"rows": len(df), "columns": cols}
    if binary:                                                                     # the rate is positives over the observed outcomes, never over all rows
        out.update(outcome_rate=_r(y.mean()), outcome_known=int(y.notna().sum()), outcome_positive=int(y.sum()), outcome_unknown=int(y.isna().sum()))
    return out


def completeness(truncated: bool, validation: dict, reason: str = "") -> tuple[bool, str]:
    """Whether the delivered rows are established to be the whole result. The fetch flag alone is not enough: a result that was not cut at the limit but fails the
    completeness or population check (a query that narrowed the request, say) is not the dataset that was asked for."""
    failed = set(validation.get("failed", [])) | set(validation.get("unestablished", []))
    if truncated:
        return False, reason or "row limit"
    if failed & {"complete_result", "population"}:
        return False, "the checks show it is not the whole population that was asked for (" + ", ".join(sorted(failed & {"complete_result", "population"})) + ")"
    return True, ""


def _whole_numbers(s: pd.Series) -> bool:
    v = s.dropna()
    return len(v) > 0 and bool((v == v.round()).all())


def _range_label(interval, whole: bool) -> str:
    """A bin of a column of whole numbers is named by the whole numbers it holds ("0 to 1", "2 to 4"), never by pandas' "(1.0, 4.0]": read as words, that interval lost its
    lower end ("1 to 4") and its first bin lost its zeros ("zero"), which is how a rate for 0 to 1 was once quoted as the rate for zero."""
    if not whole:
        return str(interval)
    lo, hi = math.floor(interval.left) + 1, math.floor(interval.right)
    return f"{lo} to {hi}" if lo < hi else str(hi)


def _r(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(x) or math.isinf(x):
        return None
    return round(x, 4) if abs(x) < 1000 else round(x, 1)
