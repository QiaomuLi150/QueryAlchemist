"""Deterministic recomputation of the supported measures from the CONFIRMED plan, never from the SQL being checked.

A column's definition is its structured fields, which the user sees before approving: `sources`, `aggregation`, `combine` (row-level arithmetic of two sources),
`filters` (conditions a record must meet), `window` (a period before the application, resolved to bounds by the relation's documented anchor; null = all history on file)
and `when_no_rows`. The free-text definition is never parsed into a reference. A column that reads a history relation without `filters` and `window` declared has no
definition that can be checked, and is reported as unverifiable.

MISSING VALUES. A group (applicant) with NO eligible record takes the approved no-history value (0 or empty). One WITH eligible records whose values are all unknown stays
unknown (a count of them is 0): an absent group is never treated like a present group of NULLs.

Every non-key column is either a same-named copy of an application column (the `source_values` check), recomputed here, or reported as unverified.

Supported
  values copied or computed row by row from the dataset's own base relation (application, or the record table): a column, a difference / sum / product of two, optionally
      divided by a constant (`divide_by`, a unit conversion), optionally as a whole number (`rounding`: "down" = floor, "nearest" = halves up)
  one row per applicant, one history relation joined to the applicant directly or through one declared key:
      count, count_distinct, sum, mean, min, max (of one column, or of a difference / sum / product of two), ratio (sum of the first / sum of the second),
      share (mean of a 0/1 column), and a copied value from a relation with one row per applicant
  grouped summaries: the same aggregations over the grouped table, or (grouped applications) over one history relation joined to each application
Everything else is unverifiable and the dataset is not certified."""
from __future__ import annotations

import re

import pandas as pd
from sqlglot import expressions as exp

from . import windows as W

APPLICATION = "hc.application"
AGG = {"count": "count({})", "count_distinct": "count(DISTINCT {})", "sum": "sum({})", "mean": "avg({})", "min": "min({})", "max": "max({})"}
OPS = {"=": "=", "!=": "<>", ">": ">", ">=": ">=", "<": "<", "<=": "<=", "in": "IN", "not_in": "NOT IN", "is_null": "IS NULL", "not_null": "IS NOT NULL"}
COMBINE = {"difference": "-", "sum": "+", "product": "*"}
ROUNDING = ("down", "nearest")          # M23: a row-level value rounded down (floor), or to the nearest whole number (halves up)
_NUMERIC = re.compile(r"int|numeric|double|real|float|decimal", re.I)
_DECIMAL = re.compile(r"^\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\s*$")     # a plain decimal literal (no inf, nan, hex or expression)


def _exact_number(v) -> str:
    """The literal as written (surrounding spaces removed), checked to be a plain decimal number. Only comparison operators precede it."""
    t = str(v).strip()
    if not _DECIMAL.match(t):
        raise ValueError(f"{v!r} is not a plain decimal number")
    return t


def declared(c: dict) -> bool:
    return "window" in c and "filters" in c


def tables(c: dict) -> list[str]:
    return sorted({s.rpartition(".")[0] for s in c["sources"]})


def is_history(c: dict) -> bool:
    return tables(c) != [APPLICATION]


def negated(c: dict) -> bool:
    """The same rule the SQL writer is given (consultant._sign_hint): a past time read as "how long ago" is negated."""
    times = [s for s in c["sources"] if re.match(r"(days|months)_", s.rpartition(".")[2])]
    return len(times) == 1 and bool(re.search(r"(^|_)(age|since|before|ago|tenure)(_|$)", c["name"]) or "positive number" in c.get("definition", "").lower())


def _link(table: str, disc) -> tuple[str, str] | None:
    """(FROM clause with alias x for the relation, the alias that carries sk_id_curr)."""
    if "sk_id_curr" in disc.columns(table):
        return f"{table} AS x", "x"
    for fk in disc.tables.get(table, {}).get("foreign_keys", []):
        parent = fk["references_table"]
        if "sk_id_curr" in disc.columns(parent):
            on = " AND ".join(f"p.{r} = x.{c}" for c, r in zip(fk["columns"], fk["references_columns"]))
            return f"{table} AS x JOIN {parent} AS p ON {on}", "p"
    return None


def _one_per_applicant(table: str, disc) -> bool:
    return list(disc.meta(table).get("key") or []) == ["sk_id_curr"]


def base_of(plan: dict) -> str:
    return plan["unit_table"] if plan.get("grain") in ("history_record", "group") else APPLICATION


def copied(plan: dict, c: dict) -> bool:
    """A same-named, unchanged application column of a one-row-per-applicant dataset: the source-values check compares it row by row."""
    return (plan["grain"] == "applicant" and c["sources"] == [f"{APPLICATION}.{c['name']}"] and c.get("combine", "none") == "none"
            and not c.get("divide_by") and not c.get("rounding") and not negated(c))


def row_level(plan: dict, c: dict, disc) -> bool:
    """One value per dataset row, read from the row itself (or from the application of a record), not aggregated."""
    t = tables(c)
    if len(t) != 1 or plan["grain"] == "group":
        return False
    base = base_of(plan)
    one = c.get("aggregation") == "none" and (t[0] == base or (t[0] == APPLICATION and "sk_id_curr" in disc.columns(base)))
    return one or (plan["grain"] == "applicant" and t[0] != APPLICATION and c.get("aggregation") in ("none", "other") and _one_per_applicant(t[0], disc))


def reason(c: dict, disc, plan: dict | None = None) -> str:
    """Why this column cannot be recomputed from its confirmed definition; "" when it can."""
    plan = plan or {"grain": "applicant"}
    agg, t = c.get("aggregation"), tables(c)
    one_row = row_level(plan, c, disc)
    history = plan["grain"] != "history_record" and is_history(c)
    if history and not declared(c):
        return "its filters and window are not part of the confirmed definition"
    if len(t) != 1:
        return "it combines columns of several relations"
    t = t[0]
    two = c.get("combine") in COMBINE
    divide = c.get("divide_by")
    if not one_row:
        if plan["grain"] == "applicant" and t == APPLICATION:
            return f"a value of the application computed as '{agg}' cannot be reproduced; only a column, or a difference, sum or product of two, optionally divided by a constant"
        if plan["grain"] == "history_record":
            return "aggregated values on one-row-per-record datasets are not recomputed"
        if agg not in (*AGG, "ratio", "share"):
            return f"the computation '{agg}' is not one the checks can reproduce"
    if len(c["sources"]) != (2 if two or agg == "ratio" else 1) or (two and agg in ("ratio", "count", "count_distinct", "share")):
        return "the way its source columns are combined is not declared"
    if divide is not None and divide != 0 and agg in ("count", "count_distinct", "share", "ratio"):
        return "a count, share or ratio is not divided by a constant"
    if divide == 0:
        return "it is divided by zero"
    if c.get("rounding") is not None and (c["rounding"] not in ROUNDING or not one_row):
        return ("rounding is applied only to a value computed from one row (not to an aggregated figure)" if c["rounding"] in ROUNDING
                else f"the rounding {c['rounding']!r} is not one the reviewed operators compute")
    if t != APPLICATION and _link(t, disc) is None and not (one_row and t == plan.get("unit_table")):
        return f"{t} has no declared link to the applicant"
    cols = disc.columns(t)
    if one_row and (c.get("filters") or c.get("window")):
        return "a value taken from the row itself takes no filter or window"
    for f in c.get("filters") or []:
        if f.get("column", "").rpartition(".")[2] not in cols or f.get("op") not in OPS:
            return f"the filter on {f.get('column')!r} is not a condition on a column of {t}"
        if f["op"] not in ("is_null", "not_null") and not f.get("values"):
            return f"the filter on {f['column']} has no value"
        if _NUMERIC.search(cols[f["column"].rpartition(".")[2]]) and not all(_DECIMAL.match(str(v)) for v in f.get("values", [])):
            return f"the filter on {f['column']} compares a number with something that is not a plain decimal number"
    w = c.get("window")
    if w:
        try:
            W.resolve(disc.sem, t, w["column"].rpartition(".")[2], int(w["last"]), include_application=bool(w.get("include_application")))
        except (KeyError, ValueError, TypeError) as e:
            return f"the window cannot be resolved: {str(e).strip(chr(39))}"
    return ""


def conditions(c: dict, disc, alias: str = "x") -> list[str]:
    t = tables(c)[0]
    cols, out = disc.columns(t), []
    for f in c.get("filters") or []:
        col, op = f["column"].rpartition(".")[2], f["op"]
        ref = f"{alias}.{col}"
        if op in ("is_null", "not_null"):
            out.append(f"{ref} {OPS[op]}")
            continue
        # M23-R3 (correcting R2-Q1): a numeric literal is written EXACTLY as the definition states it (validated by `_DECIMAL`), never through a binary float:
        # repr(float("-1.00000000000000001")) is "-1.0", which moves an inclusive boundary. PostgreSQL then reads it as an exact numeric constant.
        vals = [_exact_number(v) if _NUMERIC.search(cols[col]) else exp.Literal.string(str(v)).sql(dialect="postgres") for v in f["values"]]
        out.append(f"{ref} {OPS[op]} ({', '.join(vals)})" if op in ("in", "not_in") else f"{ref} {OPS[op]} {vals[0]}")
    if w := c.get("window"):
        r = W.resolve(disc.sem, t, w["column"].rpartition(".")[2], int(w["last"]), include_application=bool(w.get("include_application")))
        out.append(f"{alias}.{r['column']} BETWEEN {int(r['low'])} AND {int(r['high'])}")
    return out


def _operand(c: dict, alias: str = "x") -> str:
    a = [f"{alias}.{s.rpartition('.')[2]}" for s in c["sources"]]
    e = f"({a[0]} {COMBINE[c['combine']]} {a[1]})" if c.get("combine") in COMBINE else a[0]
    e = f"(-{e})" if negated(c) else e
    e = f"(CAST({e} AS DOUBLE PRECISION) / {float(c['divide_by'])!r})" if c.get("divide_by") else e
    if c.get("rounding") == "down":
        return f"FLOOR({e})"
    if c.get("rounding") == "nearest":                            # halves up: floor(x) + 1 exactly when the fraction x - floor(x) >= 0.5. x - floor(x) is exact
        return f"(FLOOR({e}) + CASE WHEN {e} - FLOOR({e}) >= 0.5 THEN 1 ELSE 0 END)"   # in floating point; FLOOR(x + 0.5) is not (it turns 0.49999999999999994 into 1)
    return e


def measure(c: dict, alias: str = "x") -> str:
    agg = c.get("aggregation")
    if agg == "ratio":
        a, b = (f"{alias}.{s.rpartition('.')[2]}" for s in c["sources"])
        return f"CAST(sum({a}) AS DOUBLE PRECISION) / NULLIF(sum({b}), 0)"
    if agg == "share":
        return f"avg({_operand(c, alias)})"
    return AGG[agg].format(_operand(c, alias))


def _odd(c: dict) -> str:
    """Selected beside a share: how many of the values it averages (inside the same population and conditions) are not 0 or 1."""
    return f", count(*) FILTER (WHERE {_operand(c)} NOT IN (0, 1)) AS odd" if c.get("aggregation") == "share" else ""


def _differs(got: pd.Series, want: pd.Series) -> int:
    both = got.isna() & want.isna()
    g, w = pd.to_numeric(got, errors="coerce"), pd.to_numeric(want, errors="coerce")
    if g.notna().sum() == got.notna().sum() and w.notna().sum() == want.notna().sum():
        eq = (g - w).abs() <= 1e-9 + 1e-9 * w.abs()
    else:
        eq = got.astype(str) == want.astype(str)
    return int((~(both | (eq.fillna(False) & got.notna() & want.notna()))).sum())


def _expected(keys: pd.Series, ref: dict, rule: str) -> pd.Series:
    """The value each dataset row must have: the reference's where the group exists (NULL included), the approved no-record value only where it does not."""
    empty = 0 if rule == "zero" else None
    return pd.Series([ref[k] if k in ref else empty for k in keys], dtype=object)


OPERATOR = "computed by a reviewed operator from its confirmed definition"


def compiled_features(plan: dict, df: pd.DataFrame, engine, disc, read, frame) -> tuple[list, list]:
    """(checks, coverage) of a dataset computed by the reviewed operators (compile.py) for THIS plan: the values are the definition's by construction, so they are
    not recomputed (that would be the same computation). What is checked at run time is the precondition of each share (its column holds only 0 and 1)."""
    keys = list(disc.meta(plan["unit_table"]).get("key", [])) if plan["grain"] == "history_record" else ["sk_id_curr"]
    tname = plan["target"].rpartition(".")[2] if plan.get("target") else ""
    coverage, bad, opened, shares = [], [], [], 0
    for c in plan["columns"]:
        name = c["name"]
        if name in keys or name == tname or (name == "sk_id_curr" and plan["grain"] != "applicant"):
            continue
        if copied(plan, c):
            coverage.append({"column": name, "how": "copied: compared with the source row by row"})
            continue
        if c.get("aggregation") == "share":
            try:
                r = read(engine, _share_sql(plan, c, disc))
                shares += 1
                if r.rows and r.rows[0][0]:
                    bad.append(f"{name}: {r.rows[0][0]:,} of the values it averages are not 0 or 1, so it is not a share")
            except Exception as e:  # noqa: BLE001
                opened.append(f"{name}: its 0/1 precondition could not be read ({str(e).splitlines()[0][:100]})")
                coverage.append({"column": name, "how": f"not verified: its 0/1 precondition could not be read"})
                continue
        coverage.append({"column": name, "how": OPERATOR if not any(x.startswith(name + ":") for x in bad) else "fails its precondition"})
    n = len([x for x in coverage if x["how"] == OPERATOR])
    status = "fail" if bad else "not_verified" if opened else "pass"
    detail = "; ".join(bad + opened) if bad or opened else (f"the approved statement is the reviewed operators' computation of this plan; {n} column(s) computed from their confirmed "
                                                           "definitions (the operators are tested against an independent oracle; values are not recomputed at run time)"
                                                           + (f"; {shares} share(s) read 0/1 values only" if shares else ""))
    return [("reviewed_operator", status, detail)], coverage


def _share_sql(plan: dict, c: dict, disc) -> str:
    flt = plan.get("population_filter") or "TRUE"
    t, unit = tables(c)[0], base_of(plan)
    cond = conditions(c, disc)
    if t == unit:
        return f"SELECT count(*) AS odd FROM {unit} AS x WHERE " + " AND ".join([f"({flt})", *cond, f"{_operand(c)} NOT IN (0, 1)"])
    source, owner = _link(t, disc)
    return (f"SELECT count(*) AS odd FROM {source} WHERE " + " AND ".join([f"{owner}.sk_id_curr IN (SELECT a.sk_id_curr FROM {unit} AS a WHERE {flt})", *cond,
                                                                            f"{_operand(c)} NOT IN (0, 1)"]))


def features(plan: dict, df: pd.DataFrame, engine, disc, read, frame) -> tuple[list, list]:
    """(checks, coverage) of a one-row-per-applicant or per-record dataset: every non-key column is copied-and-compared, recomputed, or reported as unverified."""
    keys = list(disc.meta(plan["unit_table"]).get("key", [])) if plan["grain"] == "history_record" else ["sk_id_curr"]
    base, flt = base_of(plan), plan.get("population_filter") or "TRUE"
    tname = plan["target"].rpartition(".")[2] if plan.get("target") else ""
    coverage, ok, wrong, open_, silent_ok, silent_bad = [], [], [], [], [], []
    for c in plan["columns"]:
        name = c["name"]
        if name in keys or name == tname or (name == "sk_id_curr" and plan["grain"] != "applicant"):
            continue
        if copied(plan, c):
            coverage.append({"column": name, "how": "copied: compared with the source row by row"})
            continue
        why = reason(c, disc, plan) or ("" if name in df.columns and all(k in df.columns for k in keys) else "it is not in the result")
        if not why:
            t = tables(c)[0]
            try:
                if row_level(plan, c, disc):
                    if t == base:
                        key_list = ", ".join(f"x.{k}" for k in keys)
                        sql = f"SELECT {key_list}, {_operand(c)} AS v FROM (SELECT * FROM {base} WHERE {flt}) AS x"
                    elif t == APPLICATION:                                      # a record's applicant
                        key_list = ", ".join(f"u.{k}" for k in keys)
                        sql = f"SELECT {key_list}, {_operand(c)} AS v FROM (SELECT * FROM {base} WHERE {flt}) AS u JOIN {APPLICATION} AS x ON x.sk_id_curr = u.sk_id_curr"
                    else:                                                       # a relation holding one row per applicant
                        source, owner = _link(t, disc)
                        sql = f"SELECT {owner}.sk_id_curr, {_operand(c)} AS v FROM {source} WHERE {owner}.sk_id_curr IN (SELECT a.sk_id_curr FROM {APPLICATION} AS a WHERE {flt})"
                else:
                    source, owner = _link(t, disc)
                    where = [f"{owner}.sk_id_curr IN (SELECT a.sk_id_curr FROM {APPLICATION} AS a WHERE {flt})", *conditions(c, disc)]
                    sql = f"SELECT {owner}.sk_id_curr, {measure(c)} AS v{_odd(c)} FROM {source} WHERE {' AND '.join(where)} GROUP BY {owner}.sk_id_curr"
                r = read(engine, sql)
                if r.truncated:
                    why = "the reference is larger than a check may read"
                else:
                    ref = frame(r.columns, r.rows)
                    if ref[keys].duplicated().any():
                        why = "the source holds several rows for one dataset row"
                    elif "odd" in ref.columns and ref["odd"].fillna(0).sum():
                        why = "a share needs a column holding only 0 and 1"
                    else:
                        known = dict(zip(map(tuple, ref[keys].itertuples(index=False)), ref["v"]))
                        mine = list(map(tuple, df[keys].itertuples(index=False)))
                        got = df[name].reset_index(drop=True)
                        want = _expected(mine, known, c.get("when_no_rows", "not_applicable"))
                        n = _differs(got, want)
                        (wrong if n else ok).append(f"{name}: {n:,} of {len(df):,} rows differ from its confirmed definition" if n else name)
                        coverage.append({"column": name, "how": "differs from its definition" if n else "recomputed from its confirmed definition"})
                        if is_history(c) and c.get("when_no_rows") in ("zero", "null") and plan["grain"] == "applicant":
                            absent = pd.Series([k not in known for k in mine])
                            bad = int((~(got[absent].isna() if c["when_no_rows"] == "null" else got[absent].eq(0))).sum())
                            (silent_bad if bad else silent_ok).append(
                                f"{bad:,} of {int(absent.sum()):,} rows without a qualifying record have {name} not {'empty' if c['when_no_rows'] == 'null' else '0'}" if bad
                                else f"{int(absent.sum()):,} rows without a qualifying record have {name} {'empty' if c['when_no_rows'] == 'null' else '0'} as approved")
                        continue
            except Exception as e:  # noqa: BLE001  - a reference that cannot be computed (or kept in scope) establishes nothing
                why = f"the reference could not be computed ({str(e).splitlines()[0][:120]})"
        open_.append(f"{name}: {why}")
        coverage.append({"column": name, "how": f"not verified: {why}"})
    checks = []
    if wrong or open_ or ok:
        checks.append(("feature_values", "fail" if wrong else "not_verified" if open_ else "pass",
                       "; ".join(wrong + open_) if wrong or open_ else f"recomputed from the confirmed definition and equal on every row: {', '.join(ok)}"))
    if silent_bad or silent_ok:
        checks.append(("no_history_values", "fail" if silent_bad else "not_verified" if open_ else "pass", "; ".join(silent_bad or silent_ok)))
    return checks, coverage


def grouped(plan: dict, df: pd.DataFrame, engine, disc, read, frame, compiled: bool = False) -> tuple[str, str]:
    """(status, detail): the groups are the population's groups and every measure equals its recomputation over that population. For a summary computed by the
    reviewed operators (`compiled`), the measures are not recomputed (the same computation): the groups are compared and each share's 0/1 precondition is read."""
    unit = plan["unit_table"]
    flt = plan.get("population_filter") or "TRUE"
    keys = [c for c in plan["columns"] if c["name"] in plan["group_by"] and len(c["sources"]) == 1 and tables(c) == [unit]]
    measures = [c for c in plan["columns"] if c["name"] not in plan["group_by"] and c["name"] != "sk_id_curr"]
    open_ = []
    if len(keys) != len(plan["group_by"]) or not measures or any(c["name"] not in df.columns for c in [*keys, *measures]):
        return "not_verified", "grouped summary: its groups and measures cannot be recomputed from the plan, so it is not established that it summarises the stated population"
    names = [k["name"] for k in keys]
    key_select = ", ".join(f"a.{k['sources'][0].rpartition('.')[2]} AS {k['name']}" for k in keys)
    group_by = ", ".join(f"a.{k['sources'][0].rpartition('.')[2]}" for k in keys)
    base = f"(SELECT * FROM {unit} WHERE {flt}) AS a"

    def fetch(sql):
        r = read(engine, sql)
        if r.truncated:
            raise ValueError("more groups than a check may read")
        return frame(r.columns, r.rows)

    def key(d):
        return d[names].astype(object).where(d[names].notna(), None).apply(tuple, axis=1)
    try:
        groups = key(fetch(f"SELECT {key_select} FROM {base} GROUP BY {group_by}"))
    except Exception as e:  # noqa: BLE001
        return "not_verified", f"grouped summary: the groups could not be read ({str(e).splitlines()[0][:100]})"
    got = key(df)
    if sorted(map(repr, got)) != sorted(map(repr, groups)):
        return "fail", f"the result has {len(got):,} groups; the stated population has {len(groups):,}, or different ones"
    if compiled:
        odd = []
        for c in measures:
            if c.get("aggregation") == "share":
                try:
                    r = read(engine, _share_sql(plan, c, disc))
                except Exception as e:  # noqa: BLE001
                    return "not_verified", f"{c['name']}: its 0/1 precondition could not be read ({str(e).splitlines()[0][:100]})"
                if r.rows and r.rows[0][0]:
                    odd.append(f"{c['name']}: {r.rows[0][0]:,} of the values it averages are not 0 or 1, so it is not a share")
        if odd:
            return "fail", "; ".join(odd)
        return "pass", f"{len(groups):,} groups, exactly the stated population's; every figure computed by a reviewed operator from its confirmed definition (not recomputed at run time)"
    wrong = []
    for c in measures:
        name, t = c["name"], tables(c)
        why = reason(c, disc, plan) or ("" if c.get("aggregation") in (*AGG, "ratio", "share") else f"the computation '{c.get('aggregation')}' is not supported")
        if not why and t[0] != unit and not (unit == APPLICATION and _link(t[0], disc)):
            why = f"it is read from {t[0]}, which is not joined to each row of {unit} by the applicant"
        if why:
            open_.append(f"{name}: {why}")
            continue
        try:
            cond = conditions(c, disc)
            if t[0] == unit:
                where = f" WHERE {' AND '.join(cond)}" if cond else ""
                sql = f"SELECT {key_select.replace('a.', 'x.')}, {measure(c)} AS v{_odd(c)} FROM (SELECT * FROM {unit} WHERE {flt}) AS x{where} GROUP BY {group_by.replace('a.', 'x.')}"
            else:
                source, owner = _link(t[0], disc)
                where = f" WHERE {' AND '.join(cond)}" if cond else ""
                sql = f"SELECT {key_select}, {measure(c)} AS v{_odd(c)} FROM {base} JOIN {source} ON {owner}.sk_id_curr = a.sk_id_curr{where} GROUP BY {group_by}"
            ref = fetch(sql)
            if "odd" in ref.columns and ref["odd"].fillna(0).sum():
                open_.append(f"{name}: a share needs a column holding only 0 and 1")
                continue
            want = _expected(list(got), dict(zip(key(ref), ref["v"])) if len(ref) else {}, c.get("when_no_rows", "not_applicable"))
            n = _differs(df[name].reset_index(drop=True), want)
        except Exception as e:  # noqa: BLE001
            open_.append(f"{name}: the reference could not be computed ({str(e).splitlines()[0][:100]})")
            continue
        if n:
            wrong.append(f"{name}: {n:,} of {len(df):,} groups differ from the same figure computed from its confirmed definition")
    if wrong:
        return "fail", "; ".join(wrong + open_)
    if open_:
        return "not_verified", "grouped summary: " + "; ".join(open_)
    return "pass", f"{len(groups):,} groups; every figure equals the same figure computed over the stated population from the confirmed definitions"


def unverifiable(plan: dict, disc) -> list[str]:
    """For the plan card: the columns a delivery could not be certified for, and why."""
    keys = set(plan.get("group_by", [])) if plan["grain"] == "group" else set()
    out = []
    for c in plan["columns"]:
        if c["name"] in keys or c["name"] == "sk_id_curr" or (plan["grain"] != "group" and (copied(plan, c) or c["sources"] == [plan.get("target")])):
            continue
        if why := reason(c, disc, plan):
            out.append(f"{c['name']}: {why}")
    return out
