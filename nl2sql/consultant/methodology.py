"""Methodology, computed from metadata and the data, never by the model.

- `table_timing`: for each history table, whether every row is dated before the application (checked on the data, per documented time column).
- `coverage`: how many members of a plan's population have any rows in each history table it uses.
- `assess`: what a delivered dataset rests on, split into verified facts, assumptions and unresolved risks. Excluding the outcome column is
  one item among several; nothing is ever summarised as "leakage-free".
- `options`: the analysis methods, validation strategies and metrics this data supports, and candidate preparation steps tied to columns.
  The guidance model can only choose among them (JSON-schema enums), so it cannot recommend, say, an out-of-time split on data without dates.
- `facts`: the observed facts guidance shows. Every number in them is computed here.
"""
from __future__ import annotations

import math

import pandas as pd

from ..diag import d4
from . import context as CX
from . import groups as G
from ..qa import authorization as AUTH
from ..qa.engine import ProbeRefused
from . import verify as V
from . import views
from . import wording as P

MODEL_FREE = ("descriptive",)


def _n(x) -> str:
    x = float(x)
    return f"{int(x):,}" if x.is_integer() else f"{x:,.4g}"


# ------------------------------------------------------------------ when history is dated
def table_timing(disc) -> dict:
    """{table: {status: verified|qualified|static|unknown, text, rows, after_rows, as_of}}; cached per catalog version.
    Dating a table reads it, so only tables covered by the current approval's grant are (newly) examined."""
    grant = disc.engine.grant()
    key = (disc._fp, getattr(getattr(grant, "scope", None), "key", repr(getattr(grant, "scope", None))))   # what was examined in one approved scope says nothing about another
    if getattr(disc, "_timing_fp", None) != key:
        disc._timing, disc._timing_fp = {}, key
    out = disc._timing
    for tid in sorted(disc.tables):
        if tid in out or grant is None or tid not in grant.relations:
            continue
        if tid in disc.sem.get("views", {}):          # a view is dated by the base tables it reads (the checks expand it to them)
            continue
        t = disc.meta(tid).get("time") or {}
        if t.get("static"):
            out[tid] = {"status": "static", "text": "attributes recorded with the application"}
            continue
        cols = [c for c in t.get("as_of", []) if c in disc.columns(tid)]
        if not cols:
            out[tid] = {"status": "unknown", "text": "no documented time column, so when this information was recorded cannot be established"}
            continue
        events = [c for c in t.get("event", []) if c in disc.columns(tid)]
        try:
            _, r = disc._probe(f"SELECT count(*), count(*) FILTER (WHERE {' OR '.join(f'{c} >= 0' for c in cols)}), "
                           + ", ".join(f"max({c})" for c in cols + events)
                               + (f", count(*) FILTER (WHERE {' OR '.join(f'{c} >= 0' for c in events)})" if events else "") + f" FROM {tid}", AUTH.TIMING)
        except ProbeRefused as e:                   # the rows the approval covers cannot be separated from the rest: the table is not dated at all, rather than dated on rows it does not cover
            out[tid] = {"status": "not_examined", "text": f"not examined: {str(e)[:140]}"}
            continue
        n, after, *rest = r[0]
        latest, ev_late = rest[:len(cols) + len(events)], (rest[-1] if events else 0)
        unit = t.get("unit", "days")
        lat = ", ".join(f"latest {c} {_n(m)}" for c, m in zip(cols + events, latest) if m is not None)
        mutable = [c for c in t.get("as_of_applies_to", []) if c in disc.columns(tid)]
        rec = {"rows": n, "after_rows": after, "as_of": cols, "unit": unit, "mutable": mutable}
        opened = (f"every row's {', '.join(events)} is before the application" if events and not ev_late else "")
        if after == 0 and not ev_late:
            rec.update(status="verified", text=f"all {n:,} rows are dated before the application ({lat} {unit})")
        elif mutable and not ev_late:
            rec.update(status="qualified", text=f"{opened}, but {after:,} of {n:,} rows were last updated on or after the application day ({lat} {unit}); "
                                                f"their {', '.join(mutable[:4])} and similar values may reflect that later update")
        else:
            rec.update(status="qualified", text=f"{after:,} of {n:,} rows are dated on or after the application ({' or '.join(f'{c} >= 0' for c in cols)}; {lat} {unit})"
                       + (f"; {t['note']}" if t.get("note") else ""))
        out[tid] = rec
    return out


def read_columns(sql: str, disc) -> tuple[set, set]:
    """Every base column and table the SQL reads anywhere (projections, joins, filters, subqueries), from the M21 analyser."""
    sql = views.expand(sql)
    _, facts, _ = d4.analyse(sql, disc.engine.tables)
    if facts is None:
        from .dataset import tables_read
        return set(), tables_read(sql)
    return set(facts.cols_used), set(facts.tables_used)


# ------------------------------------------------------------------ who has history
def history_tables(plan: dict, base: str = "hc.application") -> list[str]:
    return sorted({s.rpartition(".")[0] for c in plan["columns"] for s in c["sources"]} - {base})


def _exists(table: str, disc, alias: str = "a") -> str | None:
    """SQL predicate: the applicant `alias` has at least one row in `table` (directly or through one declared foreign key)."""
    key = disc.sem["base_entity"]["key"]
    if key in disc.columns(table):
        return f"EXISTS (SELECT 1 FROM {table} x WHERE x.{key} = {alias}.{key})"
    for fk in disc.tables[table]["foreign_keys"]:
        parent = fk["references_table"]
        if key in disc.columns(parent):
            on = " AND ".join(f"p.{r} = x.{c}" for c, r in zip(fk["columns"], fk["references_columns"]))
            return f"EXISTS (SELECT 1 FROM {table} x JOIN {parent} p ON {on} WHERE p.{key} = {alias}.{key})"
    return None


def coverage(plan: dict, disc) -> dict:
    """{history table: members of the population with any QUALIFYING row in it} for applicant-grain plans: each column's own filters and window apply, so nothing outside
    them is read. A table with a column whose definition cannot be established is not examined."""
    if plan["grain"] != "applicant":
        return {}
    base = disc.sem["base_entity"]["table"]
    flt = plan.get("population_filter") or "TRUE"
    out = {}
    for t in history_tables(plan, base):
        cols = [c for c in plan["columns"] if t in V.tables(c)]
        if t not in disc.tables or not all(V.declared(c) and not V.reason(c, disc, plan) for c in cols):
            continue
        pred = _exists(t, disc)
        wanted = [V.conditions(c, disc) for c in cols]
        if pred and all(wanted):
            either = " OR ".join("(" + " AND ".join(w) + ")" for w in wanted)
            pred = f"{pred[:-1]} AND ({either}))"
        if pred:
            try:
                _, r = disc._probe(f"SELECT count(*) FROM {base} a WHERE ({flt}) AND {pred}", AUTH.COVERAGE)
            except ProbeRefused:                     # outside what the approval covers: coverage of this table is simply not known
                continue
            out[t] = r[0][0]
    return out


def without_history_sql(plan: dict, table: str, disc) -> str | None:
    """Keys of population members with no rows at all in `table` (their aggregated values must follow the plan's no-rows rule)."""
    base, key = disc.sem["base_entity"]["table"], disc.sem["base_entity"]["key"]
    pred = _exists(table, disc)
    if not pred or plan["grain"] != "applicant":
        return None
    return f"SELECT a.{key} FROM {base} a WHERE ({plan.get('population_filter') or 'TRUE'}) AND NOT {pred}"


# ------------------------------------------------------------------ what a dataset rests on
def _applies(target: str, cols: set, tables: set, hist: list) -> bool:
    if target == "history":
        return bool(hist)
    return target in cols if target.count(".") == 2 else target in tables


UNPLANNED_NOTE = "The dataset has columns that are not in the plan"


def planned_only(profile: dict, unplanned: list[str] | None) -> dict:
    """The profile without the columns nobody planned: facts, associations and preparation steps are computed from this, so an extra output is never recommended."""
    if not unplanned:
        return profile
    return {**profile, "columns": [c for c in profile.get("columns", []) if c.get("column") not in set(unplanned)]}


def assess(plan: dict, sql: str, validation: dict, disc, cover: dict | None = None) -> dict:
    """Verified facts, assumptions and unresolved risks of a delivered dataset."""
    extras = validation.get("unplanned") or []
    checks = {c["id"]: c for c in validation["checks"]}
    cols, tables = read_columns(sql, disc)
    needed = views.bases_needed(sql)
    if needed is not None:
        tables = tables & needed
    base = disc.sem["base_entity"]["table"]
    hist = sorted(t for t in tables if t != base and t in disc.tables)
    meth = disc.sem.get("methodology", {})
    verified, assumed, unresolved = [], [], []

    c = checks.get("target_derivation")
    if c:
        (verified if c["status"] == "pass" else unresolved).append("Outcome column: " + c["detail"] + ".")
    for cid, label in (("entity_grain", "Row grain"), ("population", "Population"), ("source_values", "Copied values")):
        c = checks.get(cid)
        if c and c["status"] == "pass":
            verified.append(f"{label}: {c['detail']}.")
        elif c and c["status"] in ("fail", "not_verified"):
            unresolved.append(f"{label}: {c['detail']}.")
    timing = table_timing(disc)
    for t in hist:
        x = timing.get(t, {})
        if x.get("status") == "verified":
            verified.append(f"Timing of {t}: {x['text']}.")
        elif x.get("status") == "qualified":
            unresolved.append(f"Timing of {t}: {x['text']}. The Checks tab says whether this dataset is affected.")
        else:
            unresolved.append(f"Timing of {t}: {x.get('text', 'not documented')}.")
    if not meth.get("calendar_time", False):
        verified.append("There are no calendar dates, so out-of-time validation, trends and forecasting are not possible with this data.")
    for a in meth.get("assumptions", {}).values():
        if any(_applies(x, cols, tables, hist) for x in a["applies_to"]):
            (unresolved if a.get("risk") else assumed).append(a["text"])
    for t in hist:
        for note in disc.notes(t):
            unresolved.append(f"{t}: {note} Whether the SQL handles this is not checked automatically; see the SQL tab.")
    agg = [c["name"] for c in plan["columns"] if c.get("aggregation", "other") != "none"]
    if agg and plan["grain"] != "group":
        unresolved.append(f"Aggregated columns ({', '.join(agg[:8])}) come from the approved SQL. They were checked for value ranges and for rows without history, "
                          "not recomputed independently against their written definitions.")
    if extras:
        unresolved.append(f"{UNPLANNED_NOTE}: {', '.join(extras[:8])}. Nobody defined, approved or checked them as part of the plan, so they are left out of "
                          "the recommendations below; look at the SQL tab before using them.")
    pop = plan.get("population_count")
    for t, n in (cover or {}).items():
        if pop and n < pop:
            zero = [c["name"] for c in plan["columns"] if c.get("when_no_rows") == "zero" and any(s.startswith(t + ".") for s in c["sources"])]
            if zero:
                unresolved.append(f"{pop - n:,} of {pop:,} rows have no rows in {t}; for them {', '.join(zero)} is 0, which cannot be told apart from 'none happened'.")
    sc = disc.scope()                                   # M24-Q: nothing outside the principal's scope (the assessment reaches the guidance model and later prompts)
    keep = lambda xs: [x for x in xs if CX.permits(sc, x, strict=False)]
    return {"verified": keep(verified), "assumed": keep(assumed), "unresolved": keep(unresolved)}


# ------------------------------------------------------------------ what the data supports
METHODS = {
    "binary": ["Regularised logistic regression", "Gradient-boosted trees (e.g. LightGBM or XGBoost)", "Random forest",
               "Scorecard: binned features with logistic regression", "Shallow decision tree, to explain the main splits"],
    "association": ["Outcome rates compared across groups, with confidence intervals", "Multivariable logistic regression (associations adjusted for each other)",
                    "Gradient-boosted trees with permutation importance (predictive contribution, not cause)"],
    "numeric": ["Regularised linear regression", "Gradient-boosted regression trees", "Random forest regression"],
    "segments": ["k-means on standardised features", "Gaussian mixture model", "Hierarchical clustering on a sample", "Rule-based segments from business thresholds"],
    "summary": ["Group comparison with confidence intervals for rates", "Cross-tabulation of the groups", "Charts of each measure per group"],
}
VALIDATION = {
    "binary": ["Stratified k-fold cross-validation (e.g. 5 folds)", "A random hold-out set kept aside until the end"],
    "numeric": ["k-fold cross-validation", "A random hold-out set kept aside until the end"],
    "grouped_rows": ["Group k-fold by applicant (all of an applicant's rows in one fold)"],
    "small": ["Repeated cross-validation (small sample)"],
    "segments": ["Stability: re-fit on bootstrap resamples and compare the segments", "Re-fit on a random half of the rows and compare",
                 "Business review of the segment profiles"],
    "summary": ["Recompute the summary from the source table", "Confidence intervals for the group rates", "Check group sizes before comparing groups"],
}
METRICS = {
    "binary": ["ROC AUC", "Precision-recall AUC", "Calibration: Brier score and reliability curve", "Recall at a fixed review capacity"],
    "numeric": ["Mean absolute error", "Root mean squared error", "R squared"],
    "segments": ["Silhouette score", "Segment sizes", "Adjusted Rand index between resamples"],
}


_FAMILY = {"classification": "binary", "regression": "numeric", "segmentation": "segments", "descriptive": "summary"}
_TRADE_OFFS = {
    "classification": ["Needs a known outcome: applicants whose outcome is not yet known are left out, and recent loans may not have had time to default.",
                       "Gives a ranking of repayment risk and shows associations, not causes.",
                       "History features need explicit choices (period, which records count, value when there is no history) that change the results."],
    "regression": ["Needs a numeric outcome that this data records for each row.", "Shows associations, not causes."],
    "segmentation": ["Needs no outcome, so it describes groups rather than predicting repayment.",
                     "Segments depend on which features are used and how they are scaled; check that they are stable."],
    "descriptive": ["Simple and transparent: group rates and counts, no model.", "Group differences are associations; small groups give unstable rates."],
}
_UNSUPPORTED = "The data cannot support this as stated; it is listed so the alternatives are clear."


def approach_notes(approach: str, feasibility: str, needs_outcome: bool) -> dict:
    """Methods, validation and trade-offs for a proposed analysis, from the fixed lists above (no model prose)."""
    fam = _FAMILY.get(approach, "summary")
    trade = list(_TRADE_OFFS.get(approach, _TRADE_OFFS["descriptive"]))
    if feasibility == "conditional":
        trade.insert(0, "Possible with a material caveat: check the limitation before choosing it.")
    if feasibility == "unsupported":
        trade = [_UNSUPPORTED]
    return {"methods": METHODS[fam][:3], "validation": VALIDATION[fam][:2], "metrics": METRICS.get(fam, [])[:3], "trade_offs": trade}


def describe_option(o: dict) -> str:
    """One proposed analysis, for the message: what you get, feasibility, methods, validation, trade-offs."""
    feas = {"feasible": "feasible", "conditional": "possible with a caveat", "unsupported": "**not supported by this data**"}.get(o["feasibility"], o["feasibility"])
    parts = [f"**{o['title']}** ({feas}). {o['what_you_get']}"]
    if o["feasibility"] != "unsupported":
        parts.append("Methods: " + "; ".join(o["methods"]) + ".")
        parts.append("How to check it: " + "; ".join(o["validation"]) + (f" (measures: {', '.join(o['metrics'])})" if o.get("metrics") else "") + ".")
    parts.append("Trade-offs: " + " ".join(o["trade_offs"]))
    return "\n".join(parts)


def target_kind(plan: dict, df: pd.DataFrame) -> str:
    t = plan["target"].rpartition(".")[2] if plan.get("target") else ""
    if plan["grain"] == "group" or not t or t not in df.columns:
        return ""
    vals = set(df[t].dropna().unique())
    return "binary" if vals and vals <= {0, 1} and len(vals) == 2 else "numeric" if pd.api.types.is_numeric_dtype(df[t]) and len(vals) > 2 else ""


def options(plan: dict, df: pd.DataFrame, profile: dict, validation: dict, cover: dict, keys: list[str]) -> dict:
    """{methods, validation, metrics: [allowed choices], preparation: [{id, text}]}."""
    kind = target_kind(plan, df)
    if plan["grain"] == "group":
        fam = "summary"
    elif kind == "binary":
        fam = "association" if plan["approach_type"] == "factor_analysis" else "binary"
    elif kind == "numeric":
        fam = "numeric"
    else:
        fam = "segments" if plan["approach_type"] in ("segmentation", "utilization_analysis", "payment_behavior", "other") else "summary"
    methods = METHODS[fam] + (METHODS["binary"] if fam == "association" else METHODS["association"][:1] if fam == "binary" else [])
    vfam = "binary" if fam in ("binary", "association") else fam
    val = list(VALIDATION.get(vfam, VALIDATION["summary"]))
    if fam in ("binary", "association", "numeric"):
        if plan["grain"] == "history_record":
            val = VALIDATION["grouped_rows"] + val
        if len(df) < 5000:
            val += VALIDATION["small"]
    metrics = METRICS.get("binary" if fam in ("binary", "association") else fam, [])
    return {"family": fam, "methods": methods, "validation": val, "metrics": metrics, "preparation": preparation(plan, df, profile, validation, cover, keys, fam)}


def preparation(plan, df, profile, validation, cover, keys, fam) -> list[dict]:
    steps = []
    tname = plan["target"].rpartition(".")[2] if plan.get("target") else ""
    skip = set(keys) | {tname}
    cols = {c["column"]: c for c in profile.get("columns", [])}
    constant = next((c["detail"] for c in validation["checks"] if c["id"] == "constant_columns"), "")
    for name, c in cols.items():
        if name in skip:
            continue
        if name in constant:
            steps.append(f"Drop {name}: it has the same value in every row")
            continue
        if c.get("note", "").startswith(tuple("0123456789")) and "sentinel" in c.get("note", ""):
            steps.append(f"Replace the sentinel 365243 in {name} with missing and add a flag for it ({c['note']})")
        if c.get("missing_pct", 0) > 5:
            steps.append(f"Impute {name} (missing in {c['missing_pct']}% of rows) and add a missing-value indicator")
        if c.get("kind") == "numeric" and c.get("skew") is not None and abs(c["skew"]) > 2:
            steps.append(f"{'Log-transform' if (c.get('min') or 0) >= 0 else 'Bin or rescale'} {name} (skew {c['skew']})")
        if c.get("kind") == "categorical" and c.get("distinct", 0) > 1 and fam not in ("summary",):
            steps.append(f"Encode {name} ({c['distinct']} categories): one-hot" + (", grouping rare categories" if c["distinct"] > 15 else ""))
    pop = plan.get("population_count")
    for t, n in (cover or {}).items():
        if pop and n < pop:
            zero = [c["name"] for c in plan["columns"] if c.get("when_no_rows") == "zero" and any(s.startswith(t + ".") for s in c["sources"])]
            if zero:
                steps.append(f"Add a has-history flag for {t}: {pop - n:,} rows have none, so 0 in {', '.join(zero)} also means 'no history'")
    for c in plan["columns"]:
        if c.get("aggregation") in ("count", "count_distinct", "sum") and any(s.rpartition(".")[0] != "hc.application" for s in c["sources"]):
            steps.append(f"Compare {c['name']} with a share (per record of history): counts and sums grow with how much history an applicant has")
    if fam in ("binary", "association", "numeric", "segments"):
        steps.append("Standardise numeric columns for logistic regression, linear models and k-means")
    return [{"id": f"P{i + 1}", "text": s} for i, s in enumerate(dict.fromkeys(steps))][:14]


# ------------------------------------------------------------------ observed facts
def facts(plan: dict, df: pd.DataFrame, profile: dict, validation: dict, cover: dict, keys: list[str]) -> list[dict]:
    """Observed facts, all numbers computed here. Associations are labelled as associations."""
    out: list[str] = []
    n = len(df)
    if plan["grain"] == "group":
        out += G.table_findings(df, keys)
        return [{"id": f"F{i + 1}", "text": t} for i, t in enumerate(out)]
    unit = "applicant" if plan["grain"] == "applicant" else f"record of {plan['unit_table']}"
    out.append(f"{n:,} rows, one per {unit}. Population: {P.population(plan)}.")
    kind = target_kind(plan, df)
    tname = plan["target"].rpartition(".")[2] if plan.get("target") else ""
    if kind == "binary":
        pos = int((df[tname] == 1).sum())
        out.append(f"Outcome: {pos:,} of {n:,} rows are positive ({100 * pos / max(n, 1):.1f}%).")
    elif kind == "numeric":
        s = df[tname].astype(float)
        out.append(f"Target {tname}: median {_n(s.median())}, from {_n(s.min())} to {_n(s.max())}.")
    cols = [c for c in profile.get("columns", []) if c["column"] not in set(keys) | {tname}]
    miss = sorted((c for c in cols if c.get("missing_pct", 0) > 5), key=lambda c: -c["missing_pct"])
    if miss:
        out.append("Missing values: " + "; ".join(f"{c['column']} {c['missing_pct']}%" for c in miss[:5]) + ".")
    for c in cols:
        if "sentinel" in c.get("note", ""):
            out.append(f"{c['column']}: {c['note']}.")
    skew = [c for c in cols if c.get("kind") == "numeric" and c.get("skew") is not None and abs(c["skew"]) > 2]
    if skew:
        out.append("Strongly skewed: " + "; ".join(f"{c['column']} (skew {c['skew']})" for c in skew[:4]) + ".")
    zeros = [c for c in cols if c.get("kind") == "numeric" and c.get("zero_pct", 0) >= 50]
    if zeros:
        out.append("Mostly zero: " + "; ".join(f"{c['column']} {c['zero_pct']}% of rows" for c in zeros[:4]) + ".")
    pop = plan.get("population_count")
    for t, k in (cover or {}).items():
        if pop and k < pop:
            out.append(f"{pop - k:,} of {pop:,} rows ({100 * (pop - k) / pop:.1f}%) have no rows in {t}.")
    if kind:
        assoc = sorted(((c["column"], c["corr_with_outcome"]) for c in cols if c.get("corr_with_outcome") is not None), key=lambda x: -abs(x[1]))
        if kind == "numeric":
            assoc = []
            for c in cols:
                if c.get("kind") == "numeric":
                    r = df[c["column"]].astype(float).corr(df[tname].astype(float))
                    if r is not None and not math.isnan(r):
                        assoc.append((c["column"], round(r, 4)))
            assoc.sort(key=lambda x: -abs(x[1]))
        if assoc:
            out.append("Largest single-column associations with the outcome on these rows (correlation): " + "; ".join(f"{c} {r:+.3f}" for c, r in assoc[:4])
                       + ". These are associations, not evidence of predictive value in a model or of cause.")
        if kind == "binary":
            out += G.outcome_findings(profile, limit=3)
    return [{"id": f"F{i + 1}", "text": t} for i, t in enumerate(out)]


# ------------------------------------------------------------------ guidance on method, from the same facts
TOPICS = {"fan_out": "Join fan-out", "outcome_maturation": "Outcome maturation", "label_vs_features": "Training labels and features known at application",
          "validation": "Validating a classifier", "association_vs_cause": "Association and cause"}


def _check(validation: dict | None, cid: str) -> dict | None:
    return next((c for c in (validation or {}).get("checks", []) if c["id"] == cid), None)


def _sentence(text: str) -> str:
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else text + "."


def topic_answers(topics: list[str], plan: dict | None, df: pd.DataFrame | None, validation: dict | None, assessment: dict | None, opts: dict | None, disc,
                  facts_: list[dict] | None = None) -> dict[str, dict[str, list[str]]]:
    """For each topic the user asked about: what was OBSERVED (computed from the dataset or the catalog), what is RECOMMENDED (method, chosen by code from what the data
    supports) and what is NOT ESTABLISHED (assumptions and unverified items). No model writes any of it, so an observation and an assumption cannot be mixed up. Without
    a built dataset it says what the plan intends or what the data is like in general, and that nothing has been checked."""
    sem = disc.sem
    meth = sem.get("methodology", {})
    assumptions = meth.get("assumptions", {})
    built = df is not None and validation is not None
    calendar = bool(meth.get("calendar_time", False))
    unverified = ("You have no plan or dataset yet, so this describes the data in general and checks nothing you have built." if plan is None else
                  "No dataset has been built for this plan yet, so this is what the plan intends, not something that has been checked." if not built else "")
    tname = plan["target"].rpartition(".")[2] if plan and plan.get("target") and plan.get("grain") != "group" else ""
    sc = disc.scope()
    many = [(t, m["grain"]) for t, m in sem["tables"].items() if m.get("history") and t in disc.tables and CX.permits(sc, m["grain"], t)]
    out: dict[str, dict[str, list[str]]] = {}
    for t in dict.fromkeys(topics):
        obs: list[str] = []
        rec: list[str] = []
        opn: list[str] = []
        if t == "fan_out":
            if plan:
                unit = {"applicant": "applicant", "history_record": f"record of {plan['unit_table']}"}.get(plan["grain"], "group")
                obs.append(f"The plan has one row per {unit}.")
                agg = sorted({s.rpartition(".")[0] for c in plan["columns"] if c.get("aggregation", "none") != "none" for s in c["sources"]} - {sem["base_entity"]["table"]})
                if agg:
                    obs.append("Columns that summarise a table with several rows per applicant: " + "; ".join(f"{x} ({disc.documented(x, 'grain', 'history table', sc) or 'history table'})" for x in agg) + ".")
            else:
                obs += [f"{x}: {g}." for x, g in many[:6]]
            g = _check(validation, "entity_grain")
            if g:
                obs.append("Row check on the delivered dataset: " + _sentence(g["detail"]))
                if g["status"] == "fail":
                    rec.append("Do not model on this dataset until the duplicate or empty keys are explained: it has more rows than applicants, which is what a join that repeats rows looks like.")
            rec += ["Reduce every table with several rows per applicant (instalments, card months, bureau credits) to one row per applicant in its own subquery BEFORE joining it; "
                    "joining first repeats the applicant's row once per record and inflates counts, sums and the weight of applicants with long histories.",
                    "After any join you add yourself, compare the number of rows with the number of applicants."]
            if plan and plan["grain"] == "history_record":
                rec.append("This dataset has one row per record, so applicant-level values repeat on each record: split train and test by applicant, never by row.")
            opn.append("Joins you make outside this dataset are not checked here." if built else unverified)
        elif t == "outcome_maturation":
            note = next((n for n in disc.global_notes(sc) if "outcome label" in n), "")
            if note:
                obs.append(_sentence(note))
            try:
                share = disc.profile("hc.application.target").get("non_null_pct_estimate")
            except Exception:  # noqa: BLE001
                share = None
            if share is not None:
                obs.append(f"About {share}% of all applicants have a known outcome (database statistics, an estimate).")
            if plan and plan.get("target") == "hc.application.target":
                keeps = not plan.get("include_unknown_outcomes") and "target IS NOT NULL" in (plan.get("population_filter") or "")
                obs.append("The plan keeps only applicants whose outcome is known." if keeps else
                           "The plan includes applicants whose outcome is not known yet; their outcome stays empty." if plan.get("include_unknown_outcomes") else
                           "The plan does not restrict the applicants to those with a known outcome.")
            if built and tname in df.columns:
                unknown = int(df[tname].isna().sum())
                obs.append(f"In this dataset {unknown:,} of {len(df):,} rows have an unknown outcome.")
            rec += ["Train and evaluate only on applicants whose outcome is known; read an unknown outcome as 'not known yet', never as 'did not default'.",
                    "Compare the outcome rate of the known applicants with what you expect for the whole portfolio before generalising from them."]
            if not calendar:
                opn.append("There are no calendar dates, so how long each loan has had to show its outcome (the maturation window) cannot be measured, and the applicants whose outcome is "
                           "known may differ systematically from those whose outcome is not known yet.")
            if "granted_loans" in assumptions:
                opn.append(assumptions["granted_loans"]["text"])
            if unverified:
                opn.append(unverified)
        elif t == "label_vs_features":
            d = _check(validation, "target_derivation")
            if d:
                obs.append("Outcome column: " + _sentence(d["detail"]))
            obs += [x for x in (assessment or {}).get("verified", []) if x.startswith("Timing of")]
            if not calendar:
                obs.append("Every history table is dated relative to the current application (negative = before it); there are no calendar dates.")
            rec += ["The label is the result of the CURRENT application, known only later; every feature must have been known when the application was made, and nothing derived from the "
                    "label or from later events may be a feature.",
                    "Use history dated before the application (the timing notes above say which tables hold later rows too) and drop any column derived from the outcome or nearly identical to it."]
            opn += [x for x in (assessment or {}).get("unresolved", []) if x.startswith(("Timing of", "Outcome column", UNPLANNED_NOTE))]
            opn += [a["text"] for a in assumptions.values() if a.get("risk") and a["applies_to"] and all(x.startswith("hc.application.") and x != "hc.application.target" for x in a["applies_to"])]
            if unverified:
                opn.append(unverified)
        elif t == "validation":
            pos_rate = None
            if built and tname in df.columns and set(df[tname].dropna().unique()) <= {0, 1} and df[tname].notna().any():
                pos = int((df[tname] == 1).sum())
                pos_rate = pos / max(int(df[tname].notna().sum()), 1)
                obs.append(f"{pos:,} positive outcomes among {int(df[tname].notna().sum()):,} rows with a known outcome ({100 * pos_rate:.1f}%).")
            rec += list((opts or {}).get("validation") or VALIDATION["binary"])[:3]
            rec += [f"Metrics: {', '.join((opts or {}).get('metrics') or METRICS['binary'][:3])}."]
            if pos_rate is not None and pos_rate < 0.1:
                rec.append(f"With an outcome rate of {100 * pos_rate:.1f}% report precision-recall AUC next to ROC AUC and compare with the baseline that equals the rate.")
            rec.append("Fit imputation, scaling and encoding inside each training fold, never before splitting.")
            if not calendar:
                obs.append("There are no calendar dates, so an out-of-time split is not possible with this data.")
                opn.append("How a model performs on later applicants cannot be estimated without dates: random folds are optimistic if the applicant population changes over time.")
            if not built or pos_rate is None:
                opn.append(unverified or "This dataset has no binary outcome, so classification validation does not apply to it as it stands.")
        elif t == "association_vs_cause":
            obs += [f["text"] for f in (facts_ or []) if "associations" in f["text"].lower()]
            rec += ["Use associations to decide what to look at, then confirm on held-out data; permutation importance measures how much a model uses a column, not what causes the outcome.",
                    "Do not describe any column as a driver of the outcome from this data."]
            if "granted_loans" in assumptions:
                opn.append(assumptions["granted_loans"]["text"])
            opn.append("Nothing here was randomised or intervened on, so differences between who applied, who was granted a loan and who repaid can explain an association without any cause.")
            if unverified:
                opn.append(unverified)
        keep = lambda xs: [x for x in dict.fromkeys(xs) if CX.permits(sc, x, strict=False)]          # M24-Q: shown to the user and later sent to the model as history
        out[t] = {"observed": keep(obs), "recommended": keep(rec), "not_established": keep(opn)}
    return out


def render_guide(answers: dict[str, dict[str, list[str]]]) -> str:
    parts = []
    for t, a in answers.items():
        block = [f"### {TOPICS[t]}"]
        for key, title in (("observed", "Observed (computed from the data, not modelled)"), ("recommended", "Recommended"), ("not_established", "Not established or assumed")):
            block.append(f"**{title}**\n" + ("\n".join(f"- {x}" for x in a[key]) if a[key] else "- (nothing to report)"))
        parts.append("\n\n".join(block))
    return "\n\n".join(parts)
