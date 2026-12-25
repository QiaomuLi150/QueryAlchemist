"""M22.4-F2 Experiment B: trusted computation against an independent oracle.

Usage: PYTHONPATH=<tree> python evaluation/experiments/m22_4/f2_compute.py b0|b1 OUT.json
  b0  the R6 path: scripted (LLM-style) SQL for each confirmed definition, correct and deliberately wrong forms, through the full consultation (approval, R6 verification)
  b1  deterministic compilation of the same confirmed definitions (nl2sql.consultant.compile), executed read-only; plus each compiled statement run through the consultation
The ORACLE (`oracle_*` below) is pandas over raw rows read through the admin connection. It shares no code with verify.py or compile.py (same author: disclosed).
Fixture: LendingDB(300 applicants + 30 unlabeled) plus the deterministic edits in prepare(): 0/1 prolongation flags; one applicant whose records are all unknown, one partly
unknown, one with observed zeros; records exactly on day 0, -1, -90, -91.
"""
import copy
import json
import math
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import psycopg

from nl2sql.consultant.data import LendingDB
from tests.test_m22 import col, make, plan

ARM = sys.argv[1] if __name__ == "__main__" else "b1"
CASH = "name_contract_type = 'Cash loans' AND target IS NOT NULL"
OPEN = [{"column": "hc.bureau.credit_active", "op": "!=", "values": ["Closed"]}]
WIN = lambda n, c="hc.bureau.days_credit": {"column": c, "last": n, "include_application": False}


def prepare(db):
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        ids = [r[0] for r in a.execute("SELECT sk_id_curr FROM hc.application a WHERE name_contract_type = 'Cash loans' AND target IS NOT NULL AND EXISTS (SELECT 1 FROM hc.bureau b "
                                       "WHERE b.sk_id_curr = a.sk_id_curr GROUP BY b.sk_id_curr HAVING count(*) >= 2) ORDER BY 1 LIMIT 3")]
        a.execute("UPDATE hc.bureau SET cnt_credit_prolong = sk_id_bureau % 2")
        a.execute("UPDATE hc.bureau SET amt_credit_sum = NULL, cnt_credit_prolong = NULL WHERE sk_id_curr = %s", (ids[0],))
        a.execute("UPDATE hc.bureau SET amt_credit_sum = NULL WHERE sk_id_bureau = (SELECT min(sk_id_bureau) FROM hc.bureau WHERE sk_id_curr = %s)", (ids[1],))
        a.execute("UPDATE hc.bureau SET amt_credit_sum = 0, cnt_credit_prolong = 0, amt_credit_sum_debt = 0 WHERE sk_id_curr = %s", (ids[2],))
        four = [r[0] for r in a.execute("SELECT sk_id_curr FROM hc.application WHERE name_contract_type = 'Cash loans' AND target IS NOT NULL ORDER BY 1 LIMIT 4 OFFSET 10")]
        top = a.execute("SELECT max(sk_id_bureau) FROM hc.bureau").fetchone()[0]
        for i, (who, day) in enumerate(zip(four, (0, -1, -90, -91))):
            a.execute("INSERT INTO hc.bureau (sk_id_curr, sk_id_bureau, credit_active, days_credit, amt_credit_sum, amt_credit_sum_debt, credit_type, cnt_credit_prolong) "
                      "VALUES (%s,%s,'Active',%s,1000,10,'Consumer credit',0)", (who, top + 1 + i, day))
        a.execute("ANALYZE")


def raw(db):
    with psycopg.connect(db.admin_dsn) as c:
        def df(q):
            cur = c.execute(q)
            return pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
        out = {"app": df("SELECT * FROM hc.application"), "bureau": df("SELECT * FROM hc.bureau"), "bb": df("SELECT * FROM hc.bureau_balance")}
    for t in out.values():
        for c in t.columns:
            if t[c].dtype == object and t[c].dropna().map(lambda v: type(v).__name__ == "Decimal").all() and t[c].notna().any():
                t[c] = t[c].astype(float)
    return out


# ------------------------------------------------------------------ oracle (independent pandas)
def pop(R):
    a = R["app"]
    return a[(a.name_contract_type == "Cash loans") & a.target.notna()]


def agg_rows(sub, how, col_, col2=None):
    g = sub.groupby("sk_id_curr")
    if how == "count":
        return g[col_].count()
    if how == "count_distinct":
        return g[col_].nunique()
    if how == "sum":
        return g[col_].sum(min_count=1)
    if how in ("mean", "share"):
        return g[col_].mean()
    if how == "min":
        return g[col_].min()
    if how == "max":
        return g[col_].max()
    if how == "ratio":
        num, den = g[col_].sum(min_count=1), g[col2].sum(min_count=1)
        return num / den.where(den != 0)
    if how == "diff_sum":
        return g.apply(lambda d: (d[col_] - d[col2]).sum(min_count=1), include_groups=False)
    raise ValueError(how)


def oracle_feature(R, name, how, col_, rule, keep=lambda b: b.index == b.index, col2=None, table="bureau"):
    p = pop(R)
    if table == "bb":
        src = R["bb"].merge(R["bureau"][["sk_id_bureau", "sk_id_curr"]], on="sk_id_bureau")
    else:
        src = R["bureau"]
    sub = src[src.sk_id_curr.isin(p.sk_id_curr)]
    sub = sub[keep(sub)]
    v = agg_rows(sub, how, col_, col2)
    empty = 0 if rule == "zero" else None
    return pd.DataFrame({"sk_id_curr": p.sk_id_curr.values, name: [v[k] if k in v.index else empty for k in p.sk_id_curr]})


def in_days(lo, hi, c="days_credit"):
    return lambda b: b[c].between(lo, hi)


def open_and(f):
    return lambda b: (b.credit_active != "Closed") & f(b)


def oracle_grouped(R, measure):
    a = R["app"][R["app"].target.notna()]
    keys = sorted(a.code_gender.dropna().unique())
    if measure == "count":
        v = a.groupby("code_gender").sk_id_curr.count()
    elif measure in ("mean", "share"):
        v = a.groupby("code_gender").target.mean()
    elif measure == "ratio":
        g = a.groupby("code_gender")
        v = g.amt_credit.sum() / g.amt_income_total.sum()
    elif measure == "diff":
        v = a.assign(d=a.amt_credit - a.amt_goods_price).groupby("code_gender").d.sum(min_count=1)
    elif measure == "joined_sum":
        j = a.merge(R["bureau"], on="sk_id_curr")
        v = j.groupby("code_gender").amt_credit_sum.sum(min_count=1)
    return pd.DataFrame({"code_gender": keys, "measure": [v[k] if k in v.index else None for k in keys]})


# ------------------------------------------------------------------ cases: (plan columns / plan, oracle, B0 SQL forms)
def per_app(inner, where="", outer="b.v"):
    w = f" WHERE {where}" if where else ""
    return (f"SELECT a.sk_id_curr, a.target, {outer} AS measure FROM hc.application a LEFT JOIN (SELECT sk_id_curr, {inner} AS v FROM hc.bureau{w} GROUP BY sk_id_curr) b "
            f"ON b.sk_id_curr = a.sk_id_curr WHERE a.{CASH.replace(' AND ', ' AND a.')}")


def m(agg, source="hc.bureau.amt_credit_sum", rule="null", filters=(), window=None, **extra):
    more = extra.pop("more", ())
    return col("measure", "the measure", source, *more, aggregation=agg, when_no_rows=rule, filters=list(filters), window=window, **extra)


B90 = "days_credit BETWEEN -90 AND -1 AND credit_active <> 'Closed'"
APPLICANT = {
    "count_90_open": (m("count", "hc.bureau.sk_id_bureau", "zero", OPEN, WIN(90)), lambda R: oracle_feature(R, "measure", "count", "sk_id_bureau", "zero", open_and(in_days(-90, -1))),
                      {"correct": per_app("count(sk_id_bureau)", B90, "COALESCE(b.v, 0)")},
                      {"wrong_window_365": per_app("count(sk_id_bureau)", B90.replace("-90", "-365"), "COALESCE(b.v, 0)"),
                       "filter_omitted": per_app("count(sk_id_bureau)", "days_credit BETWEEN -90 AND -1", "COALESCE(b.v, 0)"),
                       "day_zero_included": per_app("count(sk_id_bureau)", B90.replace("AND -1", "AND 0"), "COALESCE(b.v, 0)"),
                       "no_history_left_null": per_app("count(sk_id_bureau)", B90)}),
    "count_365_open": (m("count", "hc.bureau.sk_id_bureau", "zero", OPEN, WIN(365)), lambda R: oracle_feature(R, "measure", "count", "sk_id_bureau", "zero", open_and(in_days(-365, -1))),
                       {"correct": per_app("count(sk_id_bureau)", B90.replace("-90", "-365"), "COALESCE(b.v, 0)")}, {}),
    "count_all_history": (m("count", "hc.bureau.sk_id_bureau", "zero"), lambda R: oracle_feature(R, "measure", "count", "sk_id_bureau", "zero"),
                          {"correct": per_app("count(sk_id_bureau)", outer="COALESCE(b.v, 0)")}, {}),
    "count_distinct_type": (m("count_distinct", "hc.bureau.credit_type", "zero"), lambda R: oracle_feature(R, "measure", "count_distinct", "credit_type", "zero"),
                            {"correct": per_app("count(DISTINCT credit_type)", outer="COALESCE(b.v, 0)")}, {"not_distinct": per_app("count(credit_type)", outer="COALESCE(b.v, 0)")}),
    "count_null_rule": (m("count", "hc.bureau.amt_credit_sum", "null"), lambda R: oracle_feature(R, "measure", "count", "amt_credit_sum", "null"),
                        {"correct": per_app("count(amt_credit_sum)")}, {"zero_for_absent": per_app("count(amt_credit_sum)", outer="COALESCE(b.v, 0)")}),
    "sum": (m("sum"), lambda R: oracle_feature(R, "measure", "sum", "amt_credit_sum", "null"),
            {"correct": per_app("sum(amt_credit_sum)")}, {"zero_for_unknown": per_app("sum(amt_credit_sum)", outer="COALESCE(b.v, 0)"), "max_not_sum": per_app("max(amt_credit_sum)")}),
    "mean": (m("mean"), lambda R: oracle_feature(R, "measure", "mean", "amt_credit_sum", "null"),
             {"correct": per_app("avg(amt_credit_sum)")}, {"sum_not_mean": per_app("sum(amt_credit_sum)")}),
    "min": (m("min"), lambda R: oracle_feature(R, "measure", "min", "amt_credit_sum", "null"), {"correct": per_app("min(amt_credit_sum)")}, {}),
    "max_365": (m("max", window=WIN(365)), lambda R: oracle_feature(R, "measure", "max", "amt_credit_sum", "null", in_days(-365, -1)),
                {"correct": per_app("max(amt_credit_sum)", "days_credit BETWEEN -365 AND -1")}, {"all_history": per_app("max(amt_credit_sum)")}),
    "ratio_of_totals": (m("ratio", "hc.bureau.amt_credit_sum_debt", more=("hc.bureau.amt_credit_sum",)),
                        lambda R: oracle_feature(R, "measure", "ratio", "amt_credit_sum_debt", "null", col2="amt_credit_sum"),
                        {"correct": per_app("sum(amt_credit_sum_debt) / NULLIF(sum(amt_credit_sum), 0)")},
                        {"mean_of_ratios": per_app("avg(amt_credit_sum_debt / NULLIF(amt_credit_sum, 0))")}),
    "share_prolonged": (m("share", "hc.bureau.cnt_credit_prolong"), lambda R: oracle_feature(R, "measure", "share", "cnt_credit_prolong", "null"),
                        {"correct": per_app("avg(cnt_credit_prolong)")}, {"zero_for_unknown": per_app("avg(cnt_credit_prolong)", outer="COALESCE(b.v, 0)")}),
    "difference_sum": (m("sum", combine="difference", more=("hc.bureau.amt_credit_sum_debt",)),
                       lambda R: oracle_feature(R, "measure", "diff_sum", "amt_credit_sum", "null", col2="amt_credit_sum_debt"),
                       {"correct": per_app("sum(amt_credit_sum - amt_credit_sum_debt)")}, {"no_difference": per_app("sum(amt_credit_sum)")}),
    "fk_monthly_rows": (col("measure", "monthly records on file", "hc.bureau_balance.months_balance", aggregation="count", when_no_rows="zero"),
                        lambda R: oracle_feature(R, "measure", "count", "months_balance", "zero", table="bb"),
                        {"correct": ("SELECT a.sk_id_curr, a.target, COALESCE(x.v, 0) AS measure FROM hc.application a LEFT JOIN (SELECT b.sk_id_curr, count(bb.months_balance) AS v "
                                     "FROM hc.bureau_balance bb JOIN hc.bureau b ON b.sk_id_bureau = bb.sk_id_bureau GROUP BY 1) x ON x.sk_id_curr = a.sk_id_curr WHERE a.name_contract_type = 'Cash loans' AND a.target IS NOT NULL")},
                        {"fan_out_join": ("SELECT a.sk_id_curr, a.target, count(bb.months_balance) AS measure FROM hc.application a LEFT JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr "
                                          "LEFT JOIN hc.bureau_balance bb ON bb.sk_id_bureau = b.sk_id_bureau LEFT JOIN hc.bureau b2 ON b2.sk_id_curr = a.sk_id_curr "
                                          "WHERE a.name_contract_type = 'Cash loans' AND a.target IS NOT NULL GROUP BY 1, 2")}),
    "age_years": (col("age_years", "age in years at application", "hc.application.days_birth", aggregation="none", divide_by=365.25),
                  lambda R: pop(R).assign(age_years=-pop(R).days_birth / 365.25)[["sk_id_curr", "age_years"]],
                  {"correct": f"SELECT sk_id_curr, target, -days_birth / 365.25 AS age_years FROM hc.application WHERE {CASH}"},
                  {"wrong_divisor_360": f"SELECT sk_id_curr, target, -days_birth / 360.0 AS age_years FROM hc.application WHERE {CASH}"}),
}
GROUPED_PLAN = dict(approach_type="descriptive", grain="group", unit_table="hc.application", group_by=["code_gender"], target="", population="Applicants with a known outcome",
                    population_filter="target IS NOT NULL", include_unknown_outcomes=False)
G = "SELECT a.code_gender, {e} AS measure FROM hc.application a{j} WHERE a.target IS NOT NULL GROUP BY 1 ORDER BY 1"
GROUPED = {
    "g_count": (col("measure", "applicants", "hc.application.sk_id_curr", aggregation="count"), "count", {"correct": G.format(e="count(a.sk_id_curr)", j="")}, {}),
    "g_binary_mean": (col("measure", "mean outcome", "hc.application.target", aggregation="mean"), "mean", {"correct": G.format(e="avg(a.target)", j="")}, {}),
    "g_share": (col("measure", "share with a positive outcome", "hc.application.target", aggregation="share"), "share", {"correct": G.format(e="avg(a.target)", j="")},
                {"percentage": G.format(e="100 * avg(a.target)", j="")}),
    "g_ratio": (col("measure", "credit to income", "hc.application.amt_credit", "hc.application.amt_income_total", aggregation="ratio"), "ratio",
                {"correct": G.format(e="sum(a.amt_credit) / NULLIF(sum(a.amt_income_total), 0)", j="")},
                {"mean_of_ratios": G.format(e="avg(a.amt_credit / NULLIF(a.amt_income_total, 0))", j="")}),
    "g_difference": (col("measure", "credit minus goods price", "hc.application.amt_credit", "hc.application.amt_goods_price", aggregation="sum", combine="difference"), "diff",
                     {"correct": G.format(e="sum(a.amt_credit - a.amt_goods_price)", j="")}, {}),
    "g_joined_sum": (col("measure", "bureau credit amount", "hc.bureau.amt_credit_sum", aggregation="sum", when_no_rows="null"), "joined_sum",
                     {"correct": G.format(e="sum(b.amt_credit_sum)", j=" JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr")},
                     {"fan_out": G.format(e="sum(b.amt_credit_sum)", j=" JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr JOIN hc.previous_application p ON p.sk_id_curr = a.sk_id_curr")}),
}
GKEY = col("code_gender", "gender", "hc.application.code_gender")
MULTI = [col("amt_income_total", "income", "hc.application.amt_income_total"),
         col("age_years", "age in years", "hc.application.days_birth", aggregation="none", divide_by=365.25),
         col("recent_open", "non-Closed credits in 90 days", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=OPEN, window=WIN(90)),
         col("year_open", "non-Closed credits in 365 days", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=OPEN, window=WIN(365)),
         col("all_credits", "credits on file", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero"),
         col("year_amount", "credit amount opened in 365 days", "hc.bureau.amt_credit_sum", aggregation="sum", when_no_rows="null", window=WIN(365))]
INTENT = {   # the user asked for the 90-day non-Closed count / distinct types; the confirmed definition is weaker. Compared with the REQUEST, not the declaration.
    "filter_omitted": (m("count", "hc.bureau.sk_id_bureau", "zero", (), WIN(90)), "count_90_open"),
    "window_365_for_90": (m("count", "hc.bureau.sk_id_bureau", "zero", OPEN, WIN(365)), "count_90_open"),
    "rows_for_distinct": (m("count", "hc.bureau.credit_type", "zero"), "count_distinct_type"),
}
UNSUPPORTED = {
    "case_band": col("age_band", "age band", "hc.application.days_birth", aggregation="other"),
    "chained_formula": col("x", "credit minus goods minus annuity", "hc.application.amt_credit", "hc.application.amt_goods_price", "hc.application.amt_annuity", aggregation="none", combine="difference"),
    "two_relations": col("x", "bureau and previous", "hc.bureau.amt_credit_sum", "hc.previous_application.amt_credit", aggregation="sum"),
    "history_without_declared_window": {k: v for k, v in col("n", "credits", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero").items() if k not in ("filters", "window")},
}


def compare(got: pd.DataFrame, want: pd.DataFrame, keys: list[str]) -> dict:
    got, want = got.copy(), want.copy()
    got.columns = [c.lower() for c in got.columns]
    for d in (got, want):
        for c in d.columns:
            if c not in keys:
                d[c] = pd.to_numeric(d[c], errors="coerce")
    out = {"rows": len(got), "expected_rows": len(want), "duplicate_keys": int(got.duplicated(keys).sum())}
    g, w = got.set_index(keys), want.set_index(keys)
    out["missing"], out["extra"] = len(set(w.index) - set(g.index)), len(set(g.index) - set(w.index))
    bad = 0
    common = g.index.intersection(w.index)
    for c in w.columns:
        a, b = g.loc[common, c].astype(float), w.loc[common, c].astype(float)
        eq = (a.isna() & b.isna()) | ((a - b).abs() <= 1e-9 + 1e-9 * b.abs())
        bad += int((~eq).sum())
    out["cells_wrong"] = bad
    out["equal"] = not (bad or out["missing"] or out["extra"] or out["duplicate_keys"])
    return out


def run_consultation(db, root, p, sql):
    c, s = make(db, root)
    s.actions.append({"action": "plan", "plan": p})
    c.send("build the dataset")
    if not c.ws.plan:
        return {"action": "plan_refused", "why": c.ws.messages[-1]["text"][:200]}, None
    s.sql.append(sql)
    if c.generate_sql()["action"] != "extract":
        return {"action": "not_extracted", "why": c.ws.messages[-1]["text"][:200]}, None
    t0 = time.perf_counter()
    action = c.approve(c.run().run_id)["action"]
    ms = round((time.perf_counter() - t0) * 1000, 1)
    ds = c.ws.get("dataset")
    v = c.ws.get("validation") if ds else (c.last_withheld or {})
    df = pd.DataFrame(ds["rows"], columns=ds["columns"]) if ds else None
    return {"action": action, "ms": ms, "checks": {x["id"]: x["status"] for x in v.get("checks", [])}}, df


def main(out_path):
    out = {"arm": ARM, "applicant": {}, "grouped": {}, "intent": {}, "unsupported": {}}
    with TemporaryDirectory(prefix=f"m224-f2b-{ARM}-") as tmp, LendingDB(Path(tmp) / "pg", applicants=300, unlabeled=30) as db:
        prepare(db)
        R = raw(db)
        root = Path(tmp)
        reader = psycopg.connect(db.reader_dsn, autocommit=True)

        def run_sql(sql):
            cur = reader.execute(sql)
            return pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
        if ARM == "b1":
            from nl2sql.consultant import compile as K
            from nl2sql.consultant.discovery import Discovery
            from nl2sql.consultant.service import default_engine
            from nl2sql.consultant import consultant as C
            from tests.test_m22 import Script
            disc = Discovery(default_engine(db.reader_dsn, Script()))

            def compiled(p):
                checked, problems = C.check_plan(copy.deepcopy(p), disc)
                if problems:
                    return None, "; ".join(problems)
                why = K.unsupported(checked, disc)
                if why:
                    return None, "; ".join(why)
                t0 = time.perf_counter()
                sql = K.compile_plan(checked, disc)
                return (sql, round((time.perf_counter() - t0) * 1000, 2)), ""

        def name_of(column):
            return column["name"]
        for case, (column, oracle, good, wrong) in APPLICANT.items():
            p = plan(columns=[copy.deepcopy(column)])
            want = oracle(R)
            rec = {}
            if ARM == "b0":
                for label, sql in {**good, **{f"wrong:{k}": v for k, v in wrong.items()}}.items():
                    res, df = run_consultation(db, root / f"{case}-{label.replace(':', '_')}", p, sql)
                    direct = compare(run_sql(sql)[["sk_id_curr", name_of(column)]], want, ["sk_id_curr"])
                    res["sql_matches_oracle"] = direct["equal"]
                    res["delivered_and_wrong"] = res["action"] == "published" and not direct["equal"]
                    rec[label] = res
            else:
                got, why = compiled(p)
                if got is None:
                    rec["compiled"] = {"supported": False, "why": why}
                else:
                    sql, ms = got
                    rec["compiled"] = {"supported": True, "compile_ms": ms, "oracle": compare(run_sql(sql)[["sk_id_curr", name_of(column)]], want, ["sk_id_curr"]), "sql": sql}
                    res, _ = run_consultation(db, root / f"{case}-compiled", p, sql)
                    rec["compiled"]["through_consultation"] = res
            out["applicant"][case] = rec
        for case, (column, measure, good, wrong) in GROUPED.items():
            p = plan(**GROUPED_PLAN, columns=[GKEY, copy.deepcopy(column)])
            want = oracle_grouped(R, measure)
            rec = {}
            if ARM == "b0":
                for label, sql in {**good, **{f"wrong:{k}": v for k, v in wrong.items()}}.items():
                    res, _ = run_consultation(db, root / f"{case}-{label.replace(':', '_')}", p, sql)
                    direct = compare(run_sql(sql), want, ["code_gender"])
                    res["sql_matches_oracle"] = direct["equal"]
                    res["delivered_and_wrong"] = res["action"] == "published" and not direct["equal"]
                    rec[label] = res
            else:
                got, why = compiled(p)
                if got is None:
                    rec["compiled"] = {"supported": False, "why": why}
                else:
                    sql, ms = got
                    rec["compiled"] = {"supported": True, "compile_ms": ms, "oracle": compare(run_sql(sql), want, ["code_gender"]), "sql": sql}
                    res, _ = run_consultation(db, root / f"{case}-compiled", p, sql)
                    rec["compiled"]["through_consultation"] = res
            out["grouped"][case] = rec
        # composition: one dataset, several features with different windows and filters
        p = plan(columns=copy.deepcopy(MULTI))
        P = pop(R)
        want = P[["sk_id_curr", "amt_income_total"]].assign(age_years=-P.days_birth.values / 365.25)
        for nm, how, c_, rule, keep in [("recent_open", "count", "sk_id_bureau", "zero", open_and(in_days(-90, -1))), ("year_open", "count", "sk_id_bureau", "zero", open_and(in_days(-365, -1))),
                                        ("all_credits", "count", "sk_id_bureau", "zero", lambda b: b.index == b.index), ("year_amount", "sum", "amt_credit_sum", "null", in_days(-365, -1))]:
            want = want.merge(oracle_feature(R, nm, how, c_, rule, keep), on="sk_id_curr")
        if ARM == "b1":
            got, why = compiled(p)
            if got:
                sql, ms = got
                res, _ = run_consultation(db, root / "multi", p, sql)
                out["composition"] = {"supported": True, "compile_ms": ms, "oracle": compare(run_sql(sql)[list(want.columns)], want, ["sk_id_curr"]), "through_consultation": res, "sql": sql}
            else:
                out["composition"] = {"supported": False, "why": why}
            for case, (column, request) in INTENT.items():
                got, why = compiled(plan(columns=[copy.deepcopy(column)]))
                req_oracle = APPLICANT[request][1](R)
                out["intent"][case] = {"supported": bool(got), "vs_request": compare(run_sql(got[0])[["sk_id_curr", "measure"]], req_oracle, ["sk_id_curr"]) if got else why}
            for case, column in UNSUPPORTED.items():
                got, why = compiled(plan(columns=[copy.deepcopy(column)]))
                out["unsupported"][case] = {"compiled": bool(got), "why": why}
        reader.close()
    Path(out_path).write_text(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main(sys.argv[2])
