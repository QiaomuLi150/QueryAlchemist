"""M22.4 Phase E independent references (written before any LIVE run; PREREGISTRATION.md fixes the readings).

Pandas over raw rows read through the admin connection. Shares no code with nl2sql/consultant/verify.py or compile.py (same author: disclosed).
Each reference is a DataFrame keyed by sk_id_curr (or code_gender for the grouped case) with one or more measure columns.

  python evaluation/experiments/m22_4/e_run/references.py PGDATA OUT.json     run after all LIVE work"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg


def raw(dsn: str) -> dict:
    with psycopg.connect(dsn) as c:
        def df(q):
            cur = c.execute(q)
            return pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
        R = {"app": df("SELECT sk_id_curr, name_contract_type, target, code_gender, days_birth, amt_credit FROM hc.application"),
             "bureau": df("SELECT sk_id_curr, sk_id_bureau, credit_active, credit_type, days_credit, amt_credit_sum FROM hc.bureau")}
    for t in R.values():
        for col in t.columns:
            if t[col].dtype == object and t[col].dropna().map(lambda v: type(v).__name__ == "Decimal").all() and t[col].notna().any():
                t[col] = t[col].astype(float)
    return R


def _per_applicant(pop: pd.DataFrame, values: pd.Series, name: str, empty):
    return pd.DataFrame({"sk_id_curr": pop.sk_id_curr.values, name: [values[k] if k in values.index else empty for k in pop.sk_id_curr]})


def cash_known(R):
    a = R["app"]
    return a[(a.name_contract_type == "Cash loans") & a.target.notna()]


def known(R):
    a = R["app"]
    return a[a.target.notna()]


def cash(R):
    a = R["app"]
    return a[a.name_contract_type == "Cash loans"]


def open_count(R, pop, lo, hi, name):
    b = R["bureau"]
    b = b[b.sk_id_curr.isin(pop.sk_id_curr) & (b.credit_active != "Closed") & b.days_credit.between(lo, hi)]
    return _per_applicant(pop, b.groupby("sk_id_curr").sk_id_bureau.count(), name, 0)


def e1_1(R):
    """Cash loans, known outcome; open bureau credits opened in days -90..-1; none -> 0."""
    return open_count(R, cash_known(R), -90, -1, "recent_open_credits")


def e1_2(R):
    """Known outcome; distinct bureau credit types, all history; none -> 0."""
    p = known(R)
    b = R["bureau"][R["bureau"].sk_id_curr.isin(p.sk_id_curr)]
    return _per_applicant(p, b.groupby("sk_id_curr").credit_type.nunique(), "credit_types", 0)


def e1_3(R):
    """Per gender, among known outcomes: defaults / applicants with a known outcome."""
    a = known(R)
    g = a.groupby("code_gender").target.agg(["sum", "count"])
    return pd.DataFrame({"code_gender": g.index.values, "default_share": (g["sum"] / g["count"]).values, "applicants": g["count"].values})


def e1_4(R):
    """Cash loans (no outcome restriction); age = -days_birth/365.25 (and its truncation); sum of amt_credit_sum over days -365..-1, NULL if none."""
    p = cash(R)
    b = R["bureau"]
    b = b[b.sk_id_curr.isin(p.sk_id_curr) & b.days_credit.between(-365, -1)]
    s = b.groupby("sk_id_curr").amt_credit_sum.sum(min_count=1)
    out = _per_applicant(p, s, "bureau_credit_last_year", None)
    out["age_years"] = (-p.days_birth / 365.25).values
    out["age_whole_years"] = np.floor(-p.days_birth / 365.25).values
    return out


def e3_5(R):
    """Known outcome; total amt_credit_sum over all bureau credits minus amt_credit. Two accepted policies for applicants without bureau credit."""
    p = known(R)
    b = R["bureau"][R["bureau"].sk_id_curr.isin(p.sk_id_curr)]
    tot = b.groupby("sk_id_curr").amt_credit_sum.sum(min_count=1)
    t = np.array([tot[k] if k in tot.index else np.nan for k in p.sk_id_curr], dtype=float)
    credit = p.amt_credit.astype(float).values
    return pd.DataFrame({"sk_id_curr": p.sk_id_curr.values, "difference_null_policy": t - credit,
                         "difference_zero_policy": np.where(np.isnan(t) & ~np.array([k in tot.index for k in p.sk_id_curr]), 0.0 - credit, t - credit),
                         "bureau_total": t, "amt_credit": credit})


def e3_6(R):
    p = cash_known(R)
    a = open_count(R, p, -90, -1, "count_90")
    b = open_count(R, p, -365, -1, "count_365")
    df = a.merge(b, on="sk_id_curr")
    return df, {"followup_primary": int(((df.count_90 > 0) & (df.count_365 == df.count_90)).sum()),
                "followup_alternative": int(((df.count_90 > 0) & (df.count_365 == 0)).sum())}


# ------------------------------------------------------------------ comparison helpers (used by score.py)
def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def same_values(got: pd.Series, ref: pd.Series, rel: float = 1e-6) -> pd.Series:
    g, r = _num(got).astype(float), _num(ref).astype(float)
    both_nan = g.isna() & r.isna()
    close = (g - r).abs() <= rel * np.maximum(1.0, r.abs())
    return both_nan | close.fillna(False)


def compare(delivered: pd.DataFrame, ref: pd.DataFrame, key: str, measures: list[str]) -> dict:
    """Key-set identity, duplicate keys, and for each reference measure the delivered column that matches it best (fraction of reference keys)."""
    out = {"delivered_rows": len(delivered), "reference_rows": len(ref)}
    if key not in delivered.columns:
        return {**out, "key_present": False}
    d = delivered.copy()
    d[key] = d[key].astype(str)
    r = ref.copy()
    r[key] = r[key].astype(str)
    dk, rk = set(d[key]), set(r[key])
    out.update(key_present=True, duplicate_keys=int(d[key].duplicated().sum()), missing_keys=len(rk - dk), extra_keys=len(dk - rk), same_population=dk == rk)
    j = r.merge(d.drop_duplicates(key), on=key, how="left", suffixes=("", "__got"))
    for mname in measures:
        best = (None, -1.0)
        for c in d.columns:
            if c == key:
                continue
            cc = c + "__got" if c in r.columns else c
            if cc not in j.columns:
                continue
            frac = float(same_values(j[cc], j[mname]).mean()) if len(j) else 0.0
            if frac > best[1]:
                best = (c, frac)
        out[f"measure:{mname}"] = {"column": best[0], "match_fraction": round(best[1], 6)}
    return out


def main(pgdata: str, dest: str):
    from nl2sql.consultant.data import LendingDB
    db = LendingDB(pgdata).start()
    try:
        R = raw(db.admin_dsn)
    finally:
        db.close()
    refs = {"e1_1": e1_1(R), "e1_2": e1_2(R), "e1_3": e1_3(R), "e1_4": e1_4(R), "e3_5": e3_5(R)}
    e36, fu = e3_6(R)
    refs["e3_6"] = e36
    summary = {k: {"rows": len(v), "columns": list(v.columns)} for k, v in refs.items()}
    summary["e3_6_followup"] = fu
    outdir = Path(dest).parent / "references"
    outdir.mkdir(parents=True, exist_ok=True)
    for k, v in refs.items():
        v.to_csv(outdir / f"{k}.csv.gz", index=False)
    Path(dest).write_text(json.dumps(summary, indent=1, default=str))
    print(json.dumps(summary, indent=1, default=str))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
