"""Computed facts: every figure the application states about a delivered dataset, with the identity that makes it a finding rather than a number.

A fact is a value that code computed from the delivered rows (the dataset's profile) over the observations that actually contributed to it, together with what it is a value of: which
delivery, which population, which column and group, which metric, in which unit; its numerator, its actual denominator (the observed values, not the rows), the size of the group, how
many observations were missing, and whether the result is complete.

Its id is immutable: `D2.F7` is the 7th fact of delivery D2, always. The same text can never come to mean a fact of another delivery. A fact exists only for a delivery whose checks
passed (the dataset was checked and is eligible) and never for a column that was not in the plan. Authoritative numerical findings are rendered from facts and nowhere else; the model
may select facts by id, and its own sentences are never what carries a finding (see claims.screen)."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from . import wording as P

CATALOG_LIMIT = 80

_LABEL = {"outcome_rate": "outcome rate", "rows": "rows", "mean": "mean", "median": "median", "min": "minimum", "max": "maximum", "p25": "25th percentile", "p75": "75th percentile",
          "missing_pct": "missing", "zero_pct": "share of zeros", "distinct": "distinct values", "corr_with_outcome": "correlation with the outcome",
          "mean_when_outcome_1": "mean when the outcome occurred", "mean_when_outcome_0": "mean when it did not"}


@dataclass(frozen=True)
class Fact:
    id: str                       # "D2.F7": the delivery and the position in that delivery's list of facts; never reused, never reassigned
    delivery: str                 # "D2"
    current: bool                 # the delivery on screen (context, not identity)
    population: str               # who the rows are (the plan's population)
    column: str                   # "" for the dataset as a whole
    group: str                    # "" for the whole column; else the profile's own label ("5", "0 to 1", "zero", "Cash loans")
    metric: str                   # a key of _LABEL
    value: float
    unit: str                     # "fraction", "percent", "count", "value" or "correlation"
    numerator: float | None = None
    denominator: int | None = None    # the observations that contributed (known outcomes, observed values), not the rows
    group_size: int | None = None     # rows in the group (the dataset's rows for a whole-dataset fact)
    missing: int | None = None        # rows of the group without an observation of what the metric measures
    population_size: int | None = None  # rows of the delivery
    complete: bool = True         # False: the delivery is not established to be the whole result, so a figure describes only the rows that were delivered


def _num(x) -> float | None:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) or math.isinf(x) else x


def from_dataset(ds: dict | None, plan: dict | None, delivery: str, current: bool, validation: dict | None, exclude=()) -> list[Fact]:
    """Every figure of a delivered dataset's profile as facts of that delivery. Only a dataset whose checks passed is eligible, and a column that was not in the plan
    (`exclude`) never is: it exists in the rows, but nobody defined, approved or checked it."""
    profile = (ds or {}).get("profile")
    if not ds or not profile or not validation or not validation.get("ok"):
        return []
    skip = set(exclude) | set(validation.get("unplanned") or [])
    population = (P.population(plan) if plan and plan.get("grain") else (plan or {}).get("population") or "all rows").strip()
    complete = bool(ds.get("complete", not ds.get("truncated")))
    n = int(ds.get("n_rows") or profile.get("rows") or 0)
    raw: list[tuple] = []

    def add(column, group, metric, value, unit, numerator=None, denominator=None, group_size=None, missing=None):
        v = _num(value)
        if v is not None:
            raw.append((column, group, metric, v, unit, numerator, denominator, group_size, missing))
    add("", "", "rows", n, "count", None, n, n, 0)
    if profile.get("outcome_rate") is not None:
        known = profile.get("outcome_known", n)
        add("", "", "outcome_rate", profile["outcome_rate"], "fraction", profile.get("outcome_positive"), known, n, profile.get("outcome_unknown", n - known))
    for c in profile.get("columns", []):
        name = c["column"]
        if name in skip:
            continue
        miss = c.get("missing", int(round(n * (c.get("missing_pct") or 0) / 100)))
        observed = c.get("observed", n - miss)
        add(name, "", "missing_pct", c.get("missing_pct"), "percent", miss, n, n, miss)
        add(name, "", "distinct", c.get("distinct"), "count", None, observed, n, miss)
        for m in ("mean", "median", "min", "max", "p25", "p75"):
            add(name, "", m, c.get(m), "value", None, observed, n, miss)
        add(name, "", "zero_pct", c.get("zero_pct"), "percent", None, n, n, 0)
        pairs = c.get("corr_n")
        add(name, "", "corr_with_outcome", c.get("corr_with_outcome"), "correlation", None, pairs, n, None if pairs is None else n - pairs)
        add(name, "", "mean_when_outcome_1", c.get("mean_when_outcome_1"), "value", None, c.get("n_outcome_1"), None, None)
        add(name, "", "mean_when_outcome_0", c.get("mean_when_outcome_0"), "value", None, c.get("n_outcome_0"), None, None)
        if c.get("zero_rows") is not None:
            zr, zk = c["zero_rows"], c.get("zero_known", c["zero_rows"])
            add(name, "zero", "rows", zr, "count", None, n, zr, 0)
            add(name, "zero", "outcome_rate", c.get("outcome_rate_when_zero"), "fraction", c.get("zero_positive"), zk, zr, zr - zk)
            nr, nk = c.get("nonzero_rows"), c.get("nonzero_known")
            add(name, "non-zero", "outcome_rate", c.get("outcome_rate_when_nonzero"), "fraction", c.get("nonzero_positive"), nk, nr, None if nr is None or nk is None else nr - nk)
        for b in c.get("outcome_rate_by_quartile", []):
            rows, known = b.get("rows"), b.get("known", b.get("rows"))
            add(name, str(b["range"]), "rows", rows, "count", None, n, rows, 0)
            add(name, str(b["range"]), "outcome_rate", b.get("rate"), "fraction", b.get("positive"), known, rows, None if rows is None or known is None else rows - known)
        for t in c.get("top", []):
            if t.get("value") is None:
                continue
            label = str(int(t["value"])) if isinstance(t["value"], float) and float(t["value"]).is_integer() else str(t["value"])
            rows, known = t.get("rows"), t.get("known", t.get("rows"))
            add(name, label, "rows", rows, "count", None, n, rows, 0)
            add(name, label, "outcome_rate", t.get("outcome_rate"), "fraction", t.get("positive"), known, rows, None if rows is None or known is None else rows - known)
    return [Fact(f"{delivery}.F{i + 1}", delivery, current, population, col, grp, met, val, unit, num, den, gs, mis, n, complete)
            for i, (col, grp, met, val, unit, num, den, gs, mis) in enumerate(raw)]


def catalog(facts: list[Fact]) -> list[Fact]:
    """The facts of the dataset on screen that the model is offered, with the ids they always have. Group rates and column summaries first; bounded."""
    cur = [f for f in facts if f.current]
    keep = sorted(cur, key=lambda f: (f.column != "", f.metric not in ("rows", "outcome_rate", "corr_with_outcome", "missing_pct"), f.group == ""))[:CATALOG_LIMIT]
    chosen = {f.id for f in keep}
    return [f for f in cur if f.id in chosen]


def value_text(f: Fact) -> str:
    v = f.value
    if f.unit == "fraction":
        return f"{100 * v:.1f}%"
    if f.unit == "percent":
        return f"{v:.1f}%"
    if f.unit == "count":
        return f"{int(round(v)):,}"
    if f.unit == "correlation":
        return f"{v:+.2f}"
    return f"{v:,.2f}" if abs(v) >= 1 or v == 0 else f"{v:.4g}"


def basis(f: Fact) -> str:
    """What the value is computed over: the actual numerator and denominator, and what was missing."""
    n = lambda x: f"{int(round(x)):,}"
    if f.metric == "rows" or f.denominator is None:
        return ""
    if f.metric == "outcome_rate":
        return (f"{n(f.numerator)} of {n(f.denominator)} with a known outcome" if f.numerator is not None else f"over {n(f.denominator)} with a known outcome") + \
               (f"; {n(f.missing)} unknown" if f.missing else "")
    if f.metric == "missing_pct":
        return f"{n(f.numerator)} of {n(f.denominator)} rows" if f.numerator is not None else f"of {n(f.denominator)} rows"
    if f.metric == "corr_with_outcome":
        return f"over {n(f.denominator)} rows where both are known"
    return f"over {n(f.denominator)} observed" + (f"; {n(f.missing)} missing" if f.missing else "")


def text(f: Fact, with_identity: bool = True) -> str:
    """One fact as a sentence fragment: what it is a value of, the value, what it is computed over, and where it comes from."""
    what = _LABEL.get(f.metric, f.metric)
    who = (f"{f.column}" if f.column else "the dataset") + (f", group {f.group}" if f.group else "")
    b = basis(f)
    tail = f" [{f.id}; {f.population}{'' if f.complete else '; INCOMPLETE: not established to be the whole result'}]" if with_identity else ""
    return f"{who}: {what} {value_text(f)}" + (f" ({b})" if b else "") + tail


ID = re.compile(r"\[\[(D\d+\.F\d+)\]\]")


def render(facts: list[Fact], columns: list[str], limit_groups: int = 16) -> str:
    """The computed figures of the dataset on screen for these columns (and the dataset as a whole), written by code, each with what it is computed over."""
    cur = [f for f in facts if f.current]
    if not cur:
        return ""
    head = cur[0]
    lines = []
    whole = [f for f in cur if not f.column and f.metric in ("rows", "outcome_rate")]
    if whole:
        lines.append("; ".join(f"{_LABEL[f.metric]} {value_text(f)}" + (f" ({basis(f)})" if basis(f) else "") for f in whole))
    for col in dict.fromkeys(c for c in columns if c):
        mine = [f for f in cur if f.column == col]
        solo = [f"{_LABEL[f.metric]} {value_text(f)}" + (f" ({basis(f)})" if basis(f) and f.metric in ("mean", "median", "missing_pct", "corr_with_outcome") else "")
                for f in mine if not f.group and f.metric in ("mean", "median", "missing_pct", "corr_with_outcome", "zero_pct")]
        groups: dict[str, list[str]] = {}
        for f in mine:
            if f.group:
                part = f"{value_text(f)} rows" if f.metric == "rows" else f"{_LABEL[f.metric]} {value_text(f)}" + (f" ({basis(f)})" if basis(f) else "")
                groups.setdefault(f.group, []).append(part)
        body = "; ".join(solo + [f"{g}: " + ", ".join(v) for g, v in list(groups.items())[:limit_groups]])
        if body:
            lines.append(f"{col} - {body}")
    if not lines:
        return ""
    where = f"{head.delivery}, {head.population}" + ("" if head.complete else ", INCOMPLETE: not established to be the whole result")
    return f"Computed from the dataset you are looking at ({where}): " + ". ".join(lines) + "."
