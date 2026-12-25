"""Statements that attach a figure to a group are written by code, never by the model.

The model has swapped groups (giving region rating 3 the default rate of rating 1) while quoting numbers that were each correct, which no
check of the numbers alone can see. So:
- a grouped summary table gets its summary and findings entirely from `table_findings`;
- for a row-level dataset, `outcome_findings` gives the outcome rate per category.
Both feed nl2sql.consultant.methodology.facts; the model never writes them.
"""
from __future__ import annotations

import re

import pandas as pd

LIST_ALL = 8                  # with more groups than this, only the highest and lowest are listed
MAX_COLUMNS = 6
_RATE = re.compile(r"(rate|pct|percent|share|proportion|fraction)")
_COUNT = re.compile(r"(^|_)(count|cnt|number|num|n|total|applications|applicants|records|loans|credits)(_|$)")


def _words(name: str) -> str:
    return name.replace("_", " ")


def _label(v) -> str:
    if pd.isna(v):
        return "(missing)"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _formatter(name: str, s: pd.Series):
    s = s.dropna().astype(float)
    if _RATE.search(name) and len(s) and s.min() >= 0:
        if s.max() <= 1:
            return lambda v: f"{100 * v:.2f}%"
        if s.max() <= 100 and re.search(r"pct|percent", name):
            return lambda v: f"{v:.2f}%"
    if len(s) and (s % 1 == 0).all():
        return lambda v: f"{v:,.0f}"
    return lambda v: f"{v:,.2f}" if abs(v) >= 1 else f"{v:.4g}"


def table_findings(df: pd.DataFrame, keys: list[str]) -> list[str]:
    """One sentence per measure of a summary table, each value written next to the group of its own row."""
    keys = [k for k in keys if k in df.columns]
    if not keys or not len(df):
        return []
    names = [", ".join(_label(v) for v in row) for row in df[keys].itertuples(index=False)]
    by = ", ".join(_words(k) for k in keys)
    out = []
    for c in [c for c in df.columns if c not in keys and pd.api.types.is_numeric_dtype(df[c])][:MAX_COLUMNS]:
        fmt = _formatter(c, df[c])
        pairs = sorted(((float(v), n) for v, n in zip(df[c], names) if not pd.isna(v)), key=lambda p: -p[0])
        if not pairs:
            continue
        total = sum(v for v, _ in pairs)
        shares = _COUNT.search(c) and not _RATE.search(c) and total > 0 and all(v >= 0 and v.is_integer() for v, _ in pairs)

        def item(p):
            return f"{p[1]}: {fmt(p[0])}" + (f" ({100 * p[0] / total:.1f}% of the total)" if shares else "")
        if len(pairs) <= LIST_ALL:
            body = "; ".join(map(item, pairs))
        else:
            body = "highest " + "; ".join(map(item, pairs[:3])) + ". Lowest " + "; ".join(map(item, pairs[-3:][::-1]))
        out.append(f"{_words(c).capitalize()} by {by}, highest first - {body}.")
    return out + _part_of_whole(df, keys, names, by)


def _part_of_whole(df: pd.DataFrame, keys: list[str], names: list[str], by: str) -> list[str]:
    """When one count is part of another in every group (refused of all applications), the rate within each group."""
    counts = [c for c in df.columns if c not in keys and _COUNT.search(c) and not _RATE.search(c) and pd.api.types.is_numeric_dtype(df[c])
              and df[c].notna().all() and (df[c] >= 0).all() and (df[c] % 1 == 0).all()]
    out = []
    for part in counts:
        if not re.search(r"(refused|approved|default|late|overdue|difficult|active|closed|cancel)", part):
            continue
        for whole in counts:
            if part != whole and re.search(r"(total|all|applicant|application|record)", whole) and (df[part] <= df[whole]).all() and (df[whole] > 0).all():
                rows = sorted(((p / w, n, p, w) for p, w, n in zip(df[part], df[whole], names)), key=lambda r: -r[0])
                shown = rows if len(rows) <= LIST_ALL else rows[:3] + rows[-3:]
                out.append(f"{_words(part).capitalize()} as a percentage of {_words(whole)} by {by}, highest first - " +
                           "; ".join(f"{n}: {100 * r:.1f}% ({p:,.0f} of {w:,.0f})" for r, n, p, w in shown) + ".")
                break
    return out[:2]


def _categories(profile: dict) -> list[dict]:
    """Categorical columns with an outcome rate per value."""
    return [c for c in profile.get("columns", []) if c.get("kind") == "categorical" and sum(t.get("outcome_rate") is not None for t in c.get("top", [])) > 1]


def outcome_findings(profile: dict, limit: int = 4) -> list[str]:
    out = []
    for c in _categories(profile)[:limit]:
        rows = sorted((t for t in c["top"] if t.get("outcome_rate") is not None), key=lambda t: -t["outcome_rate"])
        out.append(f"Outcome rate by {_words(c['column'])} - " +
                   "; ".join(f"{_label(t['value'])}: {100 * t['outcome_rate']:.1f}% of {t['rows']:,} rows" for t in rows) + ".")
    return out
