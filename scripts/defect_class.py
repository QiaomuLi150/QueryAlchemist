"""Defect class of a semantically wrong SQL by diffing it against the oracle SQL (evaluator-only) and the case tags. Deterministic; no model.

Primary class = the first rule that fires, in this priority order (a wrong SQL usually differs in several features; `features` lists all of them):
  output_shape     the projection differs (number of output columns, or the expected columns are missing)
  negation_absence an anti-join / NOT EXISTS / NOT IN / "none/never" construct differs between the two queries
  fanout_grain     join multiplication: an aggregate over a join where the oracle de-duplicates / pre-aggregates, or the wrong query joins extra tables that multiply rows
  temporal         a date/time literal, interval, date_trunc/extract or a comparison on a date column differs
  topn_ties        LIMIT / FETCH / ORDER BY / RANK / ROW_NUMBER / NULL ordering differs
  null_handling    the NULL filtering (IS NOT NULL) differs (NULLs ranked first / counted as values)
  join_scope       the join kinds (INNER/LEFT) or the set of joined tables differs without multiplying aggregates
  filter_value     the literals or the WHERE/HAVING predicates differ (a different condition, value or comparison)
  group_identity   the GROUP BY keys differ (grouping by a descriptive column instead of the entity key, or the reverse)
  measure_aggregate the aggregate functions / arguments / grouping differ (wrong measure, COUNT vs COUNT DISTINCT, AVG vs SUM, group key)
  rounding_format  ROUND / CAST / numeric formatting differs
  other_semantic   none of the above fires
`question_dependent` classes (the defect is a misreading of the question rather than a mechanical SQL construct): filter_value, measure_aggregate, output_shape, join_scope, null_handling, other_semantic.
"""
from __future__ import annotations

import re

import sqlglot
from sqlglot import exp

QUESTION_DEPENDENT = {"filter_value", "measure_aggregate", "output_shape", "join_scope", "other_semantic", "null_handling"}


def _tree(sql):
    try:
        return sqlglot.parse_one(sql, read="postgres")
    except Exception:  # noqa: BLE001
        return None


def _f(t):
    if t is None:
        return {}
    joins = [(j.side or "").upper() + "|" + (j.kind or "").upper() for j in t.find_all(exp.Join)]
    tables = sorted({tb.name.lower() for tb in t.find_all(exp.Table)})
    aggs = sorted(type(a).__name__ for a in t.find_all(exp.AggFunc))
    distinct_aggs = sum(1 for a in t.find_all(exp.AggFunc) if a.find(exp.Distinct))
    lits = sorted({str(l.this).lower() for l in t.find_all(exp.Literal)})
    cmp_ops = sorted(type(c).__name__ for c in t.find_all(exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Between, exp.In, exp.Like, exp.ILike))
    sql = t.sql(dialect="postgres").lower()
    return {
        "ncols": len(t.expressions) if hasattr(t, "expressions") else 0,
        "joins": sorted(joins), "tables": tables, "aggs": aggs, "distinct_aggs": distinct_aggs, "lits": lits, "cmp": cmp_ops,
        "neg": len(list(t.find_all(exp.Not))) + sql.count("is null") + sql.count("not exists") + sql.count(" not in "),
        "notexists": ("not exists" in sql) or (" not in (" in sql) or ("left join" in sql and "is null" in sql),
        "temporal": sorted(set(re.findall(r"date_trunc|extract|interval|current_date|now\(\)|::date|cast\([^)]*as date|\d{4}-\d{2}-\d{2}", sql))),
        "limit": bool(t.find(exp.Limit, exp.Fetch)), "order": len(list(t.find_all(exp.Order))), "window": sorted(type(w.this).__name__ for w in t.find_all(exp.Window)),
        "rank": bool(re.search(r"rank\(|row_number\(|dense_rank\(|nulls (first|last)", sql)),
        "round": ("round(" in sql) or bool(t.find(exp.Cast)),
        "subq": len(list(t.find_all(exp.Subquery))), "cte": len(list(t.find_all(exp.CTE))), "group": len(list(t.find_all(exp.Group))), "having": bool(t.find(exp.Having)),
        "nj": len(joins),
        "notnull": sql.count("is not null"),
        "gkeys": sorted((g.sql(dialect="postgres").lower() for grp in t.find_all(exp.Group) for g in grp.expressions)),
    }


def classify(wrong_sql: str, oracle_sql: str, tags=(), n_expected_cols: int | None = None, actual_cols: int | None = None) -> tuple[str, list]:
    w, o = _f(_tree(wrong_sql)), _f(_tree(oracle_sql))
    feats = []
    if n_expected_cols is not None and actual_cols is not None and n_expected_cols != actual_cols:
        feats.append("output_shape")
    if not w or not o:
        return (feats[0] if feats else "other_semantic"), feats or ["unparsed"]
    if w["ncols"] != o["ncols"] and "output_shape" not in feats:
        feats.append("output_shape")
    if w["notexists"] != o["notexists"] or ("negation" in tags and (w["neg"] != o["neg"])):
        feats.append("negation_absence")
    if (w["aggs"] and (w["distinct_aggs"] < o["distinct_aggs"] or (w["nj"] > o["nj"] and o["cte"] + o["subq"] > w["cte"] + w["subq"]) or w["tables"] != o["tables"] and len(w["tables"]) > len(o["tables"]))) or (
            w["aggs"] and set(w["tables"]) > set(o["tables"])):
        feats.append("fanout_grain")
    if w["temporal"] != o["temporal"]:
        feats.append("temporal")
    if w["limit"] != o["limit"] or w["rank"] != o["rank"] or w["window"] != o["window"] or (w["order"] != o["order"] and (w["limit"] or o["limit"])):
        feats.append("topn_ties")
    if w["notnull"] != o["notnull"]:
        feats.append("null_handling")
    if w["joins"] != o["joins"] or w["tables"] != o["tables"]:
        feats.append("join_scope")
    if w["lits"] != o["lits"] or w["cmp"] != o["cmp"] or w["having"] != o["having"]:
        feats.append("filter_value")
    if w["gkeys"] != o["gkeys"] and w["gkeys"] and o["gkeys"]:
        feats.append("group_identity")
    if w["aggs"] != o["aggs"] or w["group"] != o["group"] or w["distinct_aggs"] != o["distinct_aggs"]:
        feats.append("measure_aggregate")
    if w["round"] != o["round"]:
        feats.append("rounding_format")
    order = ["output_shape", "negation_absence", "fanout_grain", "temporal", "topn_ties", "null_handling", "join_scope", "filter_value", "group_identity", "measure_aggregate", "rounding_format"]
    primary = next((c for c in order if c in feats), "other_semantic")
    return primary, feats or ["none"]
