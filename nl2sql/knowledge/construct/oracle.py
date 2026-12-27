"""An independent reference for a subset of analytical families: the question's wording is parsed into a semantic descriptor, and the descriptor is evaluated with pandas directly on the
database rows (the JSON snapshot or a perturbed copy of it). Neither the SQL text nor PostgreSQL is involved, so agreement between this reference and a PostgreSQL run of the reference SQL
is evidence from a second implementation of the same intent, not a restatement of the SQL.

What it is NOT: a proof of correctness for every possible data state, or a statement about families it does not parse (those stay reference-only). A question is parsed only when its wording
matches a known generator form exactly and every name in it resolves to ONE table or column; anything else returns None."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import pandas as pd


@dataclass
class Data:
    frames: dict                                   # table_id -> DataFrame
    meta: dict                                     # table_id -> table metadata (columns, keys)
    fks: list = field(default_factory=list)        # (child, child_col, parent, parent_col)

    @classmethod
    def from_snapshot(cls, doc: dict) -> "Data":
        fr, meta, fks = {}, {}, []
        for t in doc["tables"]:
            tid = t.get("table_id") or f"{t['schema_name']}.{t['table_name']}"
            names = [c["name"] for c in t["columns"]]
            types = {c["name"]: c["data_type"] for c in t["columns"]}
            fr[tid] = pd.DataFrame([{n: _stored(r.get(n), types[n]) for n in names} for r in t["rows"]], columns=names)
            meta[tid] = {"columns": {c["name"]: c["data_type"] for c in t["columns"]}, "pk": t["primary_key"], "table_name": t["table_name"]}
            for fk in t["foreign_keys"]:
                fks.append((tid, fk["columns"][0], fk["references_table"], fk["references_columns"][0]))
        return cls(fr, meta, fks)

    def table_by_phrase(self, phrase: str, among: list | None = None) -> str | None:
        want = phrase.strip().lower()
        hits = [t for t, m in self.meta.items() if m["table_name"].replace("_", " ").lower() == want and (among is None or t in among)]
        return hits[0] if len(hits) == 1 else None

    def column_by_phrase(self, table: str, phrase: str) -> str | None:
        want = phrase.strip().lower().replace(" ", "_")
        cols = [c for c in self.meta[table]["columns"] if c.lower() == want]
        return cols[0] if len(cols) == 1 else None

    def link(self, a: str, b: str):
        """(child, child_col, parent, parent_col) of the ONE declared foreign key between two tables, else None."""
        hits = [f for f in self.fks if {f[0], f[2]} == {a, b}]
        return hits[0] if len(hits) == 1 else None


_SCALE = re.compile(r"^(?:DECIMAL|NUMERIC)\(\d+,\s*(\d+)\)$", re.I)


def _stored(v, data_type: str):
    """The value as PostgreSQL stores it: a NUMERIC(p,s) is rounded half away from zero to its declared scale on load."""
    m = _SCALE.match(data_type.strip())
    if v is None or not m or isinstance(v, bool):
        return v
    from decimal import ROUND_HALF_UP, Decimal
    return float(Decimal(repr(v)).quantize(Decimal(1).scaleb(-int(m.group(1))), rounding=ROUND_HALF_UP))


def resolve_value(series: pd.Series, v: str):
    """The stored value a question's wording means: an exact match, else the ONE stored value that equals it after case and underscore/space normalisation (the question text humanises
    stored values), else None. Booleans are written true/false."""
    vals = series.dropna().unique()
    if series.dtype == bool or (len(vals) and all(isinstance(x, (bool,)) for x in vals)):
        return {"true": True, "false": False}.get(v.strip().lower())
    if any(x == v for x in vals):
        return v
    norm = lambda x: re.sub(r"[\s_]+", " ", str(x)).strip().lower()  # noqa: E731
    hits = [x for x in vals if norm(x) == norm(v)]
    return hits[0] if len(hits) == 1 else None


def _num(s: str):
    try:
        return float(s)
    except ValueError:
        return None


def _iso(x):
    return x.isoformat() if hasattr(x, "isoformat") else x


def _to_dates(s: pd.Series) -> pd.Series:
    """Dates and timestamps as naive UTC instants (the database session is UTC; a date literal means midnight of that day)."""
    return pd.to_datetime(s, errors="coerce", utc=True).dt.tz_convert(None)


# --------------------------------------------------------------------------------------- descriptors: question -> semantics
# each parser returns {"op": ..., ...} or None; `T`/`C` placeholders are resolved against the data
_PARSERS: list = []


def parser(intent: str, pattern: str):
    rx = re.compile("^" + pattern + "$")

    def wrap(fn):
        _PARSERS.append((intent, rx, fn))
        return fn
    return wrap


@parser("record_count", r"How many records in (?P<t>.+?) are available for portfolio analysis")
def _p_count(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    return {"op": "count", "t": t} if t else None


@parser("numeric_threshold", r"How many records in (?P<t>.+?) have (?P<c>.+?) greater than (?P<n>-?[\d.]+)")
def _p_gt(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    return {"op": "count_where", "t": t, "c": c, "cmp": ">", "v": _num(m["n"])} if c and _num(m["n"]) is not None else None


@parser("categorical_screen", r"How many records in (?P<t>.+?) have (?P<c>.+?) equal to (?P<v>.+)")
def _p_eq(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    v = c and resolve_value(d.frames[t][c], m["v"])
    return {"op": "count_where", "t": t, "c": c, "cmp": "=", "v": v} if c and v is not None else None


@parser("recency_screen", r"How many records in (?P<t>.+?) have (?P<c>.+?) on or after (?P<d>\d{4}-\d{2}-\d{2})")
def _p_after(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    return {"op": "count_where", "t": t, "c": c, "cmp": ">=d", "v": m["d"]} if c else None


@parser("historical_screen", r"How many records in (?P<t>.+?) precede (?P<d>\d{4}-\d{2}-\d{2}) by (?P<c>.+)")
def _p_before(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    return {"op": "count_where", "t": t, "c": c, "cmp": "<d", "v": m["d"]} if c else None


@parser("entity_coverage", r"How many unique (?P<c>.+?) values appear in the (?P<t>.+?) table")
def _p_uniq(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    return {"op": "count_distinct", "t": t, "c": c} if c else None


@parser("category_coverage", r"How many distinct (?P<c>.+?) categories are represented among (?P<t>.+)")
def _p_cat(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    return {"op": "count_distinct", "t": t, "c": c} if c else None


@parser("central_tendency", r"What is the average (?P<c>.+?) across (?P<t>.+)")
def _p_avg(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    return {"op": "stat", "t": t, "c": c, "stats": ["avg"]} if c else None


@parser("aggregate_exposure", r"What is the total (?P<c>.+?) recorded for (?P<t>.+)")
def _p_sum(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and (d.column_by_phrase(t, m["c"] + " amount") or d.column_by_phrase(t, m["c"]))      # the wording drops a trailing "amount" in one form; both resolve to ONE column or none
    return {"op": "stat", "t": t, "c": c, "stats": ["sum"]} if c else None


@parser("value_range", r"What are the minimum and maximum (?P<c>.+?) observed for (?P<t>.+)")
def _p_range(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    return {"op": "stat", "t": t, "c": c, "stats": ["min", "max"]} if c else None


@parser("summary_statistics", r"What are the average, minimum, and maximum (?P<c>.+?) values for (?P<t>.+)")
def _p_summary(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    return {"op": "stat", "t": t, "c": c, "stats": ["avg", "min", "max"]} if c else None


@parser("observation_window", r"What is the earliest and latest (?P<c>.+?) captured for (?P<t>.+)")
def _p_window(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    return {"op": "stat", "t": t, "c": c, "stats": ["min", "max"], "date": True} if c else None


@parser("category_prevalence", r"What proportion of records in (?P<t>.+?) is classified as (?P<v>.+?) for (?P<c>.+)")
def _p_prev(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    v = c and resolve_value(d.frames[t][c], m["v"])
    return {"op": "share_where", "t": t, "c": c, "cmp": "=", "v": v} if c and v is not None else None


@parser("risk_feature_prevalence", r"What percentage of (?P<t>.+?) observations has (?P<c>.+?) at least (?P<n>-?[\d.]+)")
def _p_pct(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    return {"op": "share_where", "t": t, "c": c, "cmp": ">=", "v": _num(m["n"])} if c and _num(m["n"]) is not None else None


@parser("categorical_distribution", r"How is the (?P<t>.+?) record population distributed by (?P<c>.+)")
def _p_dist(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    return {"op": "group_count", "t": t, "c": c} if c else None


@parser("top_segment", r"What are the five most frequent (?P<c>.+?) values for (?P<t>.+)")
def _p_top(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    return {"op": "group_count", "t": t, "c": c, "top": 5} if c else None


@parser("cohort_size_filter", r"Which (?P<c>.+?) categories have at least two records in (?P<t>.+)")
def _p_cohort(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    return {"op": "group_count", "t": t, "c": c, "min": 2} if c else None


@parser("segment_metric", r"What is the mean (?P<c>.+?) for each (?P<g>.+?) category within (?P<t>.+)")
def _p_segavg(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    g = t and d.column_by_phrase(t, m["g"])
    return {"op": "group_stat", "t": t, "c": c, "g": g, "stat": "avg"} if c and g else None


@parser("monthly_volume", r"How many (?P<t>.+?) observations occur in each calendar month of (?P<c>.+)")
def _p_monthly(d, m, tabs):
    t = d.table_by_phrase(m["t"], tabs)
    c = t and d.column_by_phrase(t, m["c"])
    return {"op": "monthly_count", "t": t, "c": c} if c else None


@parser("related_entity_filter", r"How many records in (?P<t>.+?) link to (?P<u>.+?) with (?P<c>.+?) equal to (?P<v>.+)")
def _p_rel(d, m, tabs):
    t, u = d.table_by_phrase(m["t"], tabs), d.table_by_phrase(m["u"], tabs)
    c = u and d.column_by_phrase(u, m["c"])
    v = c and resolve_value(d.frames[u][c], m["v"])
    return {"op": "exists_count", "t": t, "u": u, "c": c, "cmp": "=", "v": v} if t and u and c and v is not None and d.link(t, u) else None


@parser("missing_relationship_coverage", r"How many records in (?P<t>.+?) have no corresponding (?P<u>.+?) record along this relationship")
def _p_norel(d, m, tabs):
    t, u = d.table_by_phrase(m["t"], tabs), d.table_by_phrase(m["u"], tabs)
    return {"op": "exists_count", "t": t, "u": u, "c": None, "negate": True} if t and u and d.link(t, u) else None


@parser("join_coverage", r"How many distinct records in (?P<t>.+?) connect to (?P<u>.+?) through the declared foreign-key relationship")
def _p_cover(d, m, tabs):
    t, u = d.table_by_phrase(m["t"], tabs), d.table_by_phrase(m["u"], tabs)
    return {"op": "exists_count", "t": t, "u": u, "c": None} if t and u and d.link(t, u) else None


def describe(intent: str, question: str, data: Data, tables: list):
    """The semantic descriptor of the question, or None when no parser claims it."""
    for name, rx, fn in _PARSERS:
        if name != intent:
            continue
        m = rx.match(question.strip().rstrip("?").strip())
        if m:
            return fn(data, m.groupdict(), tables)
    return None


def supported_intents() -> list:
    return sorted({n for n, _, _ in _PARSERS})


# --------------------------------------------------------------------------------------- evaluation
def _col(df: pd.DataFrame, c: str, kind: str | None = None) -> pd.Series:
    s = df[c]
    return s


def _cmp(s: pd.Series, op: str, v):
    if op == ">":
        return pd.to_numeric(s, errors="coerce") > v
    if op == ">=":
        return pd.to_numeric(s, errors="coerce") >= v
    if op == "=":
        return s.astype(object).where(s.notna(), None) == v if v is not None else pd.Series(False, index=s.index)
    if op == ">=d":
        return _to_dates(s) >= pd.Timestamp(v)
    if op == "<d":
        return _to_dates(s) < pd.Timestamp(v)
    raise ValueError(op)


def evaluate(desc: dict, data: Data):
    """Rows (list of tuples) the descriptor means on `data`."""
    op, t = desc["op"], desc.get("t")
    df = data.frames[t] if t else None
    if op == "count":
        return [(len(df),)]
    if op == "count_where":
        return [(int(_cmp(df[desc["c"]], desc["cmp"], desc["v"]).fillna(False).sum()),)]
    if op == "count_distinct":
        return [(int(df[desc["c"]].nunique(dropna=True)),)]
    if op == "stat":
        s = pd.to_datetime(df[desc["c"]], errors="coerce") if desc.get("date") else pd.to_numeric(df[desc["c"]], errors="coerce")
        out = []
        for st in desc["stats"]:
            v = {"avg": s.mean, "sum": s.sum, "min": s.min, "max": s.max}[st]()
            out.append(None if v is None or (isinstance(v, float) and math.isnan(v)) or v is pd.NaT else (_iso(v.date()) if desc.get("date") else (round(float(v), 2) if st in ("avg",) else _py(v))))
        return [tuple(out)]
    if op == "share_where":
        n = len(df)
        k = int(_cmp(df[desc["c"]], desc["cmp"], desc["v"]).fillna(False).sum())
        return [(None if n == 0 else round(100.0 * k / n, 2),)]
    if op == "group_count":
        g = df.groupby(df[desc["c"]], dropna=False).size().reset_index(name="n")
        g = g[g[desc["c"]].notna()] if False else g
        if "min" in desc:
            g = g[g["n"] >= desc["min"]]
        rows = [(None if pd.isna(a) else a, int(b)) for a, b in zip(g[desc["c"]], g["n"])]
        if "top" in desc:
            return sorted(rows, key=lambda r: (-r[1], str(r[0])))[:desc["top"]]
        return rows
    if op == "group_stat":
        s = pd.to_numeric(df[desc["c"]], errors="coerce")
        g = pd.DataFrame({"g": df[desc["g"]], "v": s}).groupby("g", dropna=False)
        out = g["v"].mean().round(2), g["v"].size()
        return [(None if pd.isna(k) else k, None if pd.isna(a) else float(a), int(b)) for (k, a), b in zip(out[0].items(), out[1].values)]
    if op == "monthly_count":
        m = _to_dates(df[desc["c"]]).dt.to_period("M")
        vc = m.value_counts(dropna=False)
        return [(None if pd.isna(k) else str(k), int(v)) for k, v in vc.items()]
    if op == "exists_count":
        child, ccol, parent, pcol = data.link(t, desc["u"])
        u = data.frames[desc["u"]]
        if desc.get("c"):
            u = u[_cmp(u[desc["c"]], desc["cmp"], desc["v"]).fillna(False)]
        if desc["u"] == child:                                  # t is the parent: it qualifies when some child row matches
            keys, tcol = set(u[ccol].dropna()), pcol
        else:                                                    # t is the child: it qualifies when its parent row matches
            keys, tcol = set(u[pcol].dropna()), ccol
        hit = df[tcol].isin(keys)
        return [(int((~hit).sum() if desc.get("negate") else hit.sum()),)]
    raise ValueError(op)


def _py(v):
    try:
        v = v.item()
    except AttributeError:
        pass
    return v


# --------------------------------------------------------------------------------------- comparison
def _norm_cell(x):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    if hasattr(x, "isoformat"):
        return x.isoformat()
    if hasattr(x, "as_tuple"):                                   # Decimal
        return round(float(x), 2)
    if isinstance(x, (int, float)):
        return round(float(x), 2)
    return str(x)


def same(oracle_rows: list, sql_rows: list, *, month_normal: bool = False, ordered: bool = False, values_only: int | None = None, tol: float = 0.011) -> tuple[bool, str]:
    """Strict, cell-wise comparison of the oracle result with a PostgreSQL result: same row count, same cells (numbers within `tol`), as sets unless `ordered`. `values_only` compares only the
    named column (used where ties make the other columns arbitrary)."""
    def prep(rows):
        out = []
        for r in rows:
            r = tuple(r)
            if values_only is not None:
                r = (r[values_only],)
            out.append(tuple(_norm_cell(c) for c in r))
        return out
    a, b = prep(oracle_rows), prep(sql_rows)
    if month_normal:
        a = [tuple((c[:7] if isinstance(c, str) and re.match(r"^\d{4}-\d{2}", c) else c) for c in r) for r in a]
        b = [tuple((c[:7] if isinstance(c, str) and re.match(r"^\d{4}-\d{2}", c) else c) for c in r) for r in b]
    if len(a) != len(b):
        return False, f"row count {len(a)} (reference) vs {len(b)}"
    if not ordered:
        a, b = sorted(a, key=repr), sorted(b, key=repr)
    for i, (x, y) in enumerate(zip(a, b)):
        if len(x) != len(y):
            return False, f"row {i}: {len(x)} vs {len(y)} columns"
        for p, q in zip(x, y):
            if p == q:
                continue
            if isinstance(p, float) and isinstance(q, float) and abs(p - q) <= tol:
                continue
            return False, f"row {i}: {p!r} vs {q!r}"
    return True, ""
