"""The consultant: ONE model, one typed action per call, deterministic checks around it.

Actions: profile (tool) | recommend | revert | restore | plan | revise | extract | ask | question | reply.
The model chooses; code verifies every identifier, executes every probe, applies revisions as patches (so confirmed requirements are preserved
by construction) and decides what is feasible when the data makes it a matter of fact (no outcome column, no calendar time).
"""
from __future__ import annotations

import copy
import json
import re

from ..qa.sqlguard import check_functions
from ..diag import arms as A
from . import verify as V
from . import wording as P
from . import sqlchecks
from . import views
from . import canonical
from . import context as CX
from . import windows as W

APPROACHES = ["descriptive", "segmentation", "utilization_analysis", "payment_behavior", "factor_analysis", "classification", "regression", "forecasting", "survival", "other"]
NEEDS_CALENDAR = {"forecasting": "forecasting needs a calendar time series", "survival": "survival analysis needs event times"}
FEASIBILITY = ["feasible", "conditional", "unsupported"]

# A row-level quotient of two columns is outside the plan vocabulary (combine: difference, sum, product; divide_by is a constant), so a column whose OWN quoted
# words ask for one is stopped instead of being given another operator (EP1-D02: "divided by" was planned as a product and published after 13 of 13 checks).
_DIVISION_WORDS = re.compile(r"\bdivided\s+by\b|\bdivide\b|\bdivision\b|\bquotient\b|\bratio\b|\s/\s", re.I)
_DIVIDED_BY_CONSTANT = re.compile(r"\bdivided\s+by\s+[-+]?\d", re.I)           # "divided by 12" is the supported constant divisor


def division_request(col: dict, sources: list[str]) -> str:
    """The division word in the column's own quote when the column combines two or more source columns row by row ("" otherwise)."""
    basis = col.get("basis")
    quote = basis.get("quote") if isinstance(basis, dict) else ""
    if not isinstance(quote, str) or len(set(sources)) < 2 or col.get("aggregation") not in (None, "none", "other"):
        return ""
    m = _DIVISION_WORDS.search(_DIVIDED_BY_CONSTANT.sub(" ", quote))
    return m.group(0).strip() if m else ""


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


_S = {"type": "string"}
_LS = {"type": "array", "items": _S, "maxItems": 12}
_NS = {"anyOf": [_S, {"type": "null"}]}
AGGREGATIONS = ["none", "count", "count_distinct", "sum", "mean", "median", "min", "max", "share", "ratio", "other"]
ROUNDING = ["none", *V.ROUNDING]
_COMBINES_ROWS = {"count", "count_distinct", "sum", "mean", "median", "min", "max", "share"}
NO_ROWS = ["zero", "null", "not_applicable"]
_WINDOW = {"anyOf": [_obj({"column": _S, "last": {"type": "integer"}, "include_application": {"type": "boolean"}}), {"type": "null"}]}
_BASIS = _obj({"kind": {"type": "string", "enum": ["requested", "added"]}, "quote": {"type": "string", "maxLength": 160}})      # M26-F: why this column is in the dataset (see intent.py)
_UNMET = {"type": "array", "items": _S, "maxItems": 6}
_EXCLUDED = {"type": "array", "items": _obj({"what": {"type": "string", "enum": ["outcome", "key", "column"]}, "quote": {"type": "string", "maxLength": 160}, "column": {"type": "string", "maxLength": 80}}), "maxItems": 4}   # V1.2: what = column for any other field; column = the catalog column the words name ("" if none)
_COL = {"$ref": "#/$defs/column"}                   # M24 (B2): a catalog column identifier, schema.table.column, from the principal's authorized catalog
_TABLE = {"$ref": "#/$defs/table"}
_TARGET = {"$ref": "#/$defs/target"}


def _filter(col: dict) -> dict:
    return _obj({"column": col, "op": {"type": "string", "enum": list(V.OPS)}, "values": {"type": "array", "items": _S, "maxItems": 12}})


def _column(col: dict, window: bool) -> dict:
    """One plan column. M24 (B2): periods are conditions on the time column in `filters` (exact literals, explicit bounds); the model is no longer offered
    `window`, a second way to say the same thing. Stored plans that carry a window are still read."""
    props = {"name": _S, "definition": _S, "sources": {"type": "array", "items": col, "minItems": 1, "maxItems": 6},
             "aggregation": {"type": "string", "enum": AGGREGATIONS}, "when_no_rows": {"type": "string", "enum": NO_ROWS},
             "combine": {"type": "string", "enum": ["none", *V.COMBINE]}, "divide_by": {"anyOf": [{"type": "number"}, {"type": "null"}]},
             "rounding": {"type": "string", "enum": ROUNDING}, "filters": {"type": "array", "items": _filter(col), "maxItems": 6},
             "basis": _BASIS}
    if window:
        props["window"] = _WINDOW
    return _obj(props)


def _plan(col: dict, table: dict, target: dict, window: bool) -> dict:
    return _obj({"title": _S, "approach_type": {"type": "string", "enum": APPROACHES}, "grain": {"type": "string", "enum": ["applicant", "history_record", "group"]},
                 "unit_table": table, "group_by": _LS, "population": _S, "population_filter": _S, "target": target, "include_unknown_outcomes": {"type": "boolean"},
                 "columns": {"type": "array", "items": _column(col, window), "minItems": 1, "maxItems": 20}, "temporal": _S,
                 "output_scope": {"type": "string", "enum": ["listed", "open"]}, "unmet": _UNMET, "excluded": _EXCLUDED})


def _changes(col: dict, table: dict, target: dict, window: bool) -> dict:
    either = lambda s: {"anyOf": [s, {"type": "null"}]}
    return _obj({"title": _NS, "population": _NS, "population_filter": _NS, "target": either(target), "include_unknown_outcomes": {"anyOf": [{"type": "boolean"}, {"type": "null"}]},
                 "grain": {"anyOf": [{"type": "string", "enum": ["applicant", "history_record", "group"]}, {"type": "null"}]},
                 "unit_table": either(table), "group_by": {"anyOf": [_LS, {"type": "null"}]},
                 "change_columns": {"type": "array", "items": _column(col, window), "maxItems": 20}, "add_columns": {"type": "array", "items": _column(col, window), "maxItems": 20},
                 "remove_columns": {"type": "array", "items": _S, "maxItems": 20}, "temporal": _NS, "approach_type": {"anyOf": [{"type": "string", "enum": APPROACHES}, {"type": "null"}]},
                 "output_scope": {"anyOf": [{"type": "string", "enum": ["listed", "open"]}, {"type": "null"}]}, "unmet": {"anyOf": [_UNMET, {"type": "null"}]},
                 "excluded": {"anyOf": [_EXCLUDED, {"type": "null"}]}})


def _option(col: dict) -> dict:
    return _obj({"approach_type": {"type": "string", "enum": APPROACHES}, "feasibility": {"type": "string", "enum": FEASIBILITY},
                 "columns": {"type": "array", "items": col, "maxItems": 12}, "needs_outcome": {"type": "boolean"}})


# Unconstrained forms (identifiers as free strings, `window` offered): the M23-R3 schemas, kept for callers without a catalog.
_FILTER = _filter(_S)
_COLUMN = _column(_S, window=True)
_PLAN = _plan(_S, _S, _S, window=True)
_OPTION = _option(_S)
_CHANGES = _changes(_S, _S, _S, window=True)


GUIDE_TOPICS = ["fan_out", "outcome_maturation", "label_vs_features", "validation", "association_vs_cause"]


def _action(name: str, **props) -> dict:
    return _obj({"action": {"type": "string", "enum": [name]}, **props})


ASK_ABOUT = ["grain", "population", "outcome", "period", "columns", "definition", "other"]

def _actions(col: dict, table: dict, target: dict, window: bool) -> dict:
    return {
        "profile": _action("profile", columns={"type": "array", "items": col, "minItems": 1, "maxItems": 6}),
        "recommend": _action("recommend", objective=_S, objective_changed={"type": "boolean"}, options={"type": "array", "items": _option(col), "minItems": 1, "maxItems": 4},
                             recommended={"type": "integer"}),
        "revert": _action("revert", version={"type": "integer"}),
        "restore": _action("restore", which={"type": "string", "enum": ["id", "first", "previous", "latest", "named"]}, id=_S, words=_S, rebuild={"type": "boolean"}),
        "plan": _action("plan", plan=_plan(col, table, target, window)),
        "revise": _action("revise", changes=_changes(col, table, target, window)),
        "extract": _action("extract"),
        "ask": _action("ask", about={"type": "string", "enum": ASK_ABOUT}, choices={"type": "array", "items": col, "maxItems": 8}),
        "question": _action("question", scope={"type": "string", "enum": ["dataset", "all_data"]}, question=_S),
        "reply": _action("reply", facts={"type": "array", "items": _S, "maxItems": 6}, topics={"type": "array", "items": {"type": "string", "enum": GUIDE_TOPICS}, "maxItems": 5},
                         to_test={"type": "array", "items": _obj({"a": col, "b": col}), "maxItems": 4}, compare={"type": "array", "items": {"type": "string", "enum": APPROACHES}, "maxItems": 4}),
        "guide": _action("guide", topics={"type": "array", "items": {"type": "string", "enum": GUIDE_TOPICS}, "minItems": 1, "maxItems": 5}),
    }


ACTION_SCHEMAS = _actions(_S, _S, _S, window=True)
_BOUND = _actions(_COL, _TABLE, _TARGET, window=False)


def catalog_defs(disc) -> dict:
    """The identifiers the model may write, from the principal's authorized catalog (M24, B2): JSON-schema enums the server's grammar enforces, so a source,
    filter column, table, target, profiled column, option column or hypothesis pair outside the grant cannot be produced at all."""
    cols = sorted(f"{t}.{c}" for t in disc.tables for c in disc.columns(t))
    return {"column": {"type": "string", "enum": cols}, "table": {"type": "string", "enum": sorted(disc.tables)},
            "target": {"type": "string", "enum": ["", *cols]}}


def schema_for(allowed: list[str], versions: list[int] | None = None, has_dataset: bool = False, deliveries: list[str] | None = None,
               catalog: dict | None = None) -> dict:
    """The JSON schema of the next action. With `catalog` (catalog_defs) identifiers are enums of the authorized catalog and periods are filters (M24, B2)."""
    source = _BOUND if catalog else ACTION_SCHEMAS
    out = []
    for a in allowed:
        s = source[a]
        if a == "restore":
            if not deliveries:
                continue
            s = copy.deepcopy(s)
            s["properties"]["id"] = {"type": "string", "enum": [*deliveries, ""]}
        if a == "revert":
            if not versions:
                continue
            s = copy.deepcopy(s)
            s["properties"]["version"] = {"type": "integer", "enum": versions}
        if a == "question" and not has_dataset:                    # there is no extracted data to ask about
            s = copy.deepcopy(s)
            s["properties"]["scope"] = {"type": "string", "enum": ["all_data"]}
        out.append(s)
    return {"anyOf": out, "$defs": catalog} if catalog else {"anyOf": out}


SYSTEM = """You are QueryAlchemist, an AI data consultant for consumer lending data. Users know their business problem but not the data. You help them choose an analysis or modelling approach the data can really support, turn it into a precise dataset plan, and advise on what to do with the extracted data. A separate governed engine writes the SQL; you never write SQL statements.

Return exactly one JSON action:
- profile: look at real statistics of up to 6 columns (schema.table.column) before answering. Use it when a number would change your advice.
- recommend: for an open or incomplete objective, or when the user asks for alternatives or rejects your options. Give 2-4 genuinely different options with honest feasibility ("feasible", "conditional" = possible with a material caveat, "unsupported" = the data cannot do it). If what the user literally asked for is impossible, include it as unsupported and offer alternatives; an option that only stands in for the impossible thing is "conditional", never "feasible". columns = the real schema.table.column names the option would use. The system writes the option text itself from approach_type, columns and feasibility: you choose those, you write no prose. objective_changed = true ONLY if the user now wants to achieve something different; asking for alternatives, explanations or a different method for the same goal is false (the current plan is then kept).
- revert: the user wants to go back to an earlier PLAN (a draft, whether or not it was ever extracted), listed under PLAN VERSIONS. version = that version number. Never use it to bring back a dataset.
- restore: the user wants a dataset they already RECEIVED back ("go back to my first dataset", "the previous one", "the one with the income columns"), listed under DELIVERED DATASETS. which = "id" (and id = its id), "first", "previous" (the one before the current dataset), "latest", or "named" (and words = the words the user used for it). rebuild = true only when the user has agreed to have a dataset that is no longer kept built again (they will approve the query again). Nothing is run to restore a kept dataset.
- plan: the user has chosen an approach (or described exactly what dataset they want). Write the full dataset plan.
- revise: a plan exists and the user changes it. Put ONLY what changes (null = keep). If the user says who should be included (e.g. "for everyone", "only women"), change population and population_filter in the same revision. change_columns = existing columns that must now be computed differently: same name, complete new definition and sources. add_columns = new columns. remove_columns = names to drop. Everything you do not mention is kept, so a change you do not write here does not happen.
- extract: the user asks to build / extract / run the current plan.
- ask: only when you cannot proceed without an answer that materially changes the result. Prefer stating a sensible assumption instead. about = what you need to know (grain, population, outcome, period, columns, definition, other); the system writes the question itself. choices = catalog columns the user may pick from (schema.table.column), if any.
- question: the user asks something answered by a number, a share, a ranking or a short list ("how many", "what is the rate", "which type has most"), and wants the answer rather than a table to keep. scope "dataset" = about the extracted dataset: the user means those rows ("of them", "in the dataset", "back to my table") or the question is plainly about them. scope "all_data" = about the source data as a whole ("overall", "in total", "all applicants", a side question, or anything asked while there is no dataset). A side question never inherits the dataset's population or filters. question = the request restated as one complete sentence, resolving words like "them", adding no condition the user did not mean. Never answer such a question with reply: numbers must come from running a query. If the user describes a table or dataset they want built ("one row per ...", "give me a table with ..."), that is plan, not question; while a plan is being drafted, a request saying what the dataset should contain or whom it should include ("give me the number of ... per applicant", "limit it to ...") is revise. An open question about relationships or what drives something is recommend.
- guide: the user asks how to do the analysis soundly. topics = the ones asked about: fan_out (joining tables with several rows per applicant repeats rows), outcome_maturation (the outcome is unknown for recent or open applications), label_vs_features (what was known when the application was made versus afterwards; leakage), validation (how to test a classifier), association_vs_cause (what a relationship in this data does and does not show; this includes a question whether a pattern the user quotes means that one thing causes, protects against or drives another: "does that mean ..."). The system then writes the answer itself from the data, in three parts: what was observed, what is recommended and what is not established. Do not repeat it.
- reply: for a request that is neither a plan change nor a data question, SELECT; you write no prose, and anything else you could say is not shown. facts = ids of computed facts shown to you (D2.F7) that answer what the user asked about the data. topics = the guide topics that answer a methodological question. to_test = pairs of catalog columns (a, b) the user might want tested for a relationship; the system shows them as untested hypotheses and says how to have them computed. compare = two to four approaches to set side by side, when the user asks which kind of analysis suits them, when one is better than another, or how they differ; the system writes the comparison. An empty reply tells the user what can be computed.

Rules:
1. Use only tables and columns in the CATALOG. Never invent data. If something is not there, say so plainly.
2. A plan column has a precise definition another analyst could implement and lists its source columns as schema.table.column. aggregation = how history rows become one value ("none" for a value copied or computed from one row). combine = how two sources are combined on each record before aggregating (difference = first minus second, sum, product; otherwise none); aggregation ratio = total of the first source over total of the second; share = the fraction (0 to 1) of a 0/1 column. divide_by = a constant the value is divided by for a unit conversion the user asked for (days to years: 365.25), else null; rounding = "down" only when the user asks to round down (floor), "nearest" when the user asks to round to the nearest whole number, else "none" (only for a value computed from one row); if the user asks for whole or completed units (age in whole years) without saying how to round, or asks to truncate toward zero, ask which rounding they mean (truncation is not computed): never choose one; a value computed from the application row has aggregation none. filters = the conditions a record must meet, as (column, op, values) on the source relation, including any period: a period is conditions on the relation's time column with the bounds written out (times are negative before the application; e.g. the three months before it: months_balance >= -3 and months_balance <= -1); [] = every record on file. Every period or condition the user asked for MUST be in filters, because the delivered values are recomputed from these fields and nothing else. sources, filter columns, unit_table and target are chosen from the catalog: write them exactly as schema.table.column. when_no_rows = the value for an applicant with no rows in the source table: "zero" for counts and sums, usually "null" for averages, minimums and maximums, "not_applicable" for application columns. Read each table's notes in the CATALOG (row grain, what NULL means) before defining a column.
3. Choose the grain and the columns with the CATALOG's ANALYSIS LEVELS, PLANNING RULES and CONTRASTING EXAMPLES (the examples show the shape of a plan; take values, periods and names only from the user). grain "applicant" = one row per applicant (unit_table hc.application). "history_record" = one row per record of unit_table. "group" = one summary row per combination of group_by (group_by lists names of plan columns), summarising the rows of unit_table (which may be a history table).
4. population_filter is a SQL boolean expression that selects the rows, "" for everyone. It is over the columns of unit_table (hc.application for grain applicant, e.g. "name_contract_type = 'Cash loans'"). To restrict applicants by their history use a subquery, e.g. "sk_id_curr IN (SELECT sk_id_curr FROM hc.credit_card_balance)". Use exact stored values from VALUES. The population is only who the user wants rows for: a rule about how to compute a column (e.g. "counting only refused applications") belongs in that column's definition, never in the population.
5. target is "hc.application.target" for outcome modelling, another column for regression, else "". approach_type classification or regression requires a target; clustering and segmentation are approach_type segmentation. Do not list the key or the target again in columns. Modelling datasets keep only applicants whose outcome is known; set include_unknown_outcomes true only when the user asks for applicants whether or not the outcome is known.
6. For modelling datasets aggregate history tables to the grain; prefer 5-12 well-defined features over many.
7. When revising, never drop or alter a confirmed requirement the user did not ask to change.
8. You write no prose for the user: you choose actions, facts, topics, columns and plan definitions; the system writes every sentence the user reads.
9. Facts come from the data. Cite only numbers shown to you here. Never say a column is a strong or the best predictor, or that something causes or drives the outcome: without a trained and validated model the data shows associations only. Do not propose out-of-time validation, forecasting, trends or time-to-event analysis: there are no calendar dates.
10. When the user asks how to model, validate or interpret, use guide for the five topics it covers, also when the user quotes a pattern first ("X seems to default less - does that mean X protects against default?" is association_vs_cause). For any other question about what the data shows, select the facts (reply with facts) or ask a dataset question; you write no sentence about the data. Columns listed under UNPLANNED COLUMNS were never defined, approved or checked: you may say they exist, but never recommend them as features or quote numbers for them.
11. Keep the user's own definitions exactly: their units (days stay days), their filters and their aggregation. Never add a condition, exclusion, transformation or unit conversion they did not ask for. If you think a refinement would help, keep their definition in the plan.
12. For each plan column say why it is there: basis.kind "requested" with basis.quote = the user's own words, copied exactly, for anything the user asked for (also when the column is used inside another figure or as a condition); "added" (quote "") for anything you added yourself. output_scope "listed" when the user lists the fields they want, "open" otherwise. unmet = the user's words for a requested field no column provides. excluded = what the user asks to leave out, with their words: what "outcome", "key", or "column" for any other field (column = the catalog column they name, schema.table.column, else ""). Never label a field "outcome" or "key" unless the words name the outcome or the id. Write a period as the user said it: "more than N days before the application" is an UPPER bound -N (times before it are negative)"""


# M24-Q (P0-A): the illustrative examples in SYSTEM that name data identifiers. Each is kept only when the principal's scope permits it, else replaced by
# neutral wording (CX.scoped); with the full grant the prompt is SYSTEM unchanged.
SYSTEM_EXAMPLES = [
    ("e.g. the three months before it: months_balance >= -3 and months_balance <= -1", "e.g. the three months before it: the month column >= -3 and <= -1"),
    ('grain "applicant" = one row per applicant (unit_table hc.application).', 'grain "applicant" = one row per applicant.'),
    ("(hc.application for grain applicant, e.g. \"name_contract_type = 'Cash loans'\")", "(the applicant table for grain applicant)"),
    (', e.g. "sk_id_curr IN (SELECT sk_id_curr FROM hc.credit_card_balance)"', ""),
    ('target is "hc.application.target" for outcome modelling', "target is the outcome column for outcome modelling"),
]


def system_prompt(scope: CX.Scope | None = None) -> str:
    return CX.scoped(SYSTEM, SYSTEM_EXAMPLES, scope)


def parse(raw: str) -> dict:
    d = json.loads(raw)
    if not isinstance(d, dict) or d.get("action") not in ACTION_SCHEMAS:
        raise ValueError("not a known action")
    return d


# ------------------------------------------------------------------ grounding of recommendations
def ground_options(options: list[dict], disc) -> list[dict]:
    """Verify what can be verified about each recommendation and attach observed evidence."""
    facts = disc.facts()
    out = []
    for o in options:
        o = copy.deepcopy(o)
        o["columns"], cited = [], o.get("columns", [])
        unknown = []
        for c in cited:
            (o["columns"] if disc.has(c) else unknown).append(c)
        checks, evidence = [], []
        if unknown:
            checks.append("not in the authorized data: " + ", ".join(unknown))
        if o["approach_type"] in NEEDS_CALENDAR and o["feasibility"] != "unsupported":
            o["feasibility"] = "unsupported"
            checks.append(NEEDS_CALENDAR[o["approach_type"]] + "; this data has only times relative to each application")
        if o.get("needs_outcome") and o["feasibility"] != "unsupported":
            if not disc.has("hc.application.target"):
                o["feasibility"] = "unsupported"
                checks.append("no outcome column is available to you")
            else:
                evidence.append("an outcome column is available")
        if unknown and o["feasibility"] == "feasible":
            o["feasibility"] = "conditional"
        used = sorted({c.rpartition(".")[0] for c in o["columns"]})
        for t in used:
            f = facts["tables"].get(t)
            if f:
                evidence.append(f"{t}: about {f['rows']:,} records")
        if o["feasibility"] != "unsupported" and not o["columns"]:
            o["feasibility"] = "conditional"
            checks.append("no verified columns support this yet")
        o["checks"], o["evidence"] = checks, evidence
        out.append(o)
    return out


# ------------------------------------------------------------------ plans
def snake(name: str) -> str:
    s = re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_")
    return s if s and not s[0].isdigit() else "c_" + s


def _full_ref(ref: str, disc, default_table: str) -> str:
    ref = ref.strip()
    if ref.count(".") == 2:
        return ref
    if ref.count(".") == 1 and "hc." + ref.split(".")[0] in disc.tables:
        return "hc." + ref
    if "." not in ref:
        if ref in disc.columns(default_table):
            return f"{default_table}.{ref}"
        hits = [t for t in disc.tables if ref in disc.columns(t)]
        if len(hits) == 1:
            return f"{hits[0]}.{ref}"
    return ref


def _structured(given: dict, col: dict, disc) -> list[str]:
    """Carry the column's confirmed definition (filters, window, row arithmetic) and check that it names real things and does not contradict its own wording."""
    if "combine" in given:
        col["combine"] = given["combine"]
    if given.get("divide_by") not in (None, 1):
        col["divide_by"] = float(given["divide_by"])
    if given.get("rounding") in V.ROUNDING:
        col["rounding"] = given["rounding"]
    if "filters" not in given:
        return []                                             # no confirmed definition: the card says so and a history feature is not certified
    table = sorted({s.rpartition(".")[0] for s in col["sources"]})[0]
    col["filters"] = [{"column": _full_ref(x["column"], disc, table), "op": x["op"], "values": [str(v) for v in x.get("values", [])]} for x in given["filters"]]
    w = given.get("window")                                   # M24 (B2): the model states periods as filters; a missing window is "no window"
    col["window"] = {"column": _full_ref(w["column"], disc, table), "last": int(w["last"]), "include_application": bool(w.get("include_application"))} if w else None
    out = []
    if (col["filters"] or col["window"]) and (why := V.reason(col, disc)) and ("filter" in why or "window" in why):
        out.append(f"column {col['name']}: {why}")
    stated = P.figures(col["definition"])
    timed = any(f["column"].rpartition(".")[2].startswith(("days_", "months_")) for f in col["filters"])
    if stated and V.is_history(col) and not col["window"] and not timed:          # M24: a non-time condition does not state a period
        out.append(f"column {col['name']} is described with a period ({', '.join(stated)}) but has no condition on its time column: add exactly that period to its filters, "
                   "or remove the period from its description if all history is meant")
    elif col["window"]:
        unit = "month" if col["window"]["column"].rpartition(".")[2].startswith("months") else "day"
        same = [f for f in stated if unit in f]
        if same and not any(str(col["window"]["last"]) in f for f in same):
            out.append(f"column {col['name']} is described with {', '.join(same)} but its window is the last {col['window']['last']} {unit}s: they must say the same period")
    return out


def keys_of(plan: dict, disc) -> list[str]:
    if plan["grain"] == "applicant":
        return ["sk_id_curr"]
    if plan["grain"] == "history_record":
        return list(disc.meta(plan["unit_table"]).get("key", []))
    return [snake(g) for g in plan["group_by"]]


def apply_changes(plan: dict, ch: dict) -> dict:
    """Patch semantics: null keeps; columns are added/replaced by name or removed by name."""
    p = copy.deepcopy(plan)
    p.pop("population_count", None)
    p.pop("coverage", None)
    for k in ("title", "population", "population_filter", "target", "include_unknown_outcomes", "grain", "unit_table", "group_by", "temporal", "approach_type"):
        if ch.get(k) is not None:
            p[k] = ch[k]
    gone = {snake(n) for n in ch.get("remove_columns", [])}
    added = {snake(c["name"]): {**c, "name": snake(c["name"])} for c in [*ch.get("change_columns", []), *ch.get("add_columns", [])]}
    p["columns"] = [added.pop(c["name"], c) for c in p["columns"] if c["name"] not in gone] + list(added.values())
    if snake("target") in gone:
        p["target"] = ""
    return p


_DEFINES = ("definition", "sources", "aggregation", "when_no_rows", "combine", "filters", "window", "divide_by", "rounding")


def exact_output(plan: dict) -> bool:
    """M25: the dataset's columns are the ones the user listed (plan["output"], set by service._vet_output or by an analyst's edit)."""
    return (plan.get("output") or {}).get("mode") == "exact"


def introduced(old: dict | None, new: dict) -> set[str]:
    """The columns of `new` that the action which produced it brought in or changed (all of them when there is no earlier plan), plus the applicant column the system
    adds on its own. Columns the plan already had, unchanged, were vetted when they came in (or were chosen by an analyst) and are not vetted again."""
    before = {c["name"]: c for c in (old or {}).get("columns", [])}
    return {c["name"] for c in new["columns"] if c["name"] not in before or [before[c["name"]].get(k) for k in _DEFINES] != [c.get(k) for k in _DEFINES]
            or c.get("definition") == "the applicant the row belongs to"}


def diff_plans(old: dict, new: dict) -> list[str]:
    """What actually changed, computed from the two plans (never taken from the model's description of its change)."""
    out = []
    a, b = {c["name"]: c for c in old["columns"]}, {c["name"]: c for c in new["columns"]}
    for name in b:
        if name not in a:
            out.append(f"added column {name}: {P.definition(b[name])}")
        elif [a[name].get(k) for k in _DEFINES] != [b[name].get(k) for k in _DEFINES]:
            out.append(f"changed column {name} to: {P.definition(b[name])}")
    out += [f"removed column {n}" for n in a if n not in b]
    if old.get("population_filter") != new.get("population_filter"):
        out.append(f"population is now: {P.population(new)}")
    for k, label in (("grain", "row grain"), ("target", "target"), ("group_by", "grouping"), ("include_unknown_outcomes", "including applicants whose outcome is unknown")):
        if old.get(k) != new.get(k):
            out.append(f"{label} is now: {new.get(k) or 'none'}")
    return out


def check_plan(plan: dict, disc, notes: list | None = None) -> tuple[dict, list[str]]:
    """Normalize and verify a plan against the live catalog. Returns (plan, problems); an empty problem list means it can be extracted.
    `notes` (optional) receives what the canonical form (canonical.py) changed in a column's definition, in words."""
    p = copy.deepcopy(plan)
    problems: list[str] = []
    p.pop("unit_grain", None)
    if p["grain"] == "applicant":
        p["unit_table"] = "hc.application"
    if p["unit_table"] not in disc.tables:
        if "hc." + p["unit_table"] in disc.tables:
            p["unit_table"] = "hc." + p["unit_table"]
        else:
            problems.append(f"unit_table {p['unit_table']!r} is not an available table")
            return p, problems
    p["unit_grain"] = disc.meta(p["unit_table"]).get("grain", "")          # what one record of that table is, in words
    if p["target"]:
        p["target"] = _full_ref(p["target"], disc, "hc.application")
        if not disc.has(p["target"]):
            problems.append(f"target {p['target']} does not exist; this data has no such outcome")
    if p["approach_type"] in NEEDS_CALENDAR:
        problems.append(NEEDS_CALENDAR[p["approach_type"]] + "; this data has none")
    if p["grain"] == "group" and p["approach_type"] in ("classification", "regression"):
        p["approach_type"] = "descriptive"                  # a table of group summaries has no row-level outcome to model
    if p["approach_type"] in ("classification", "regression") and not p["target"]:
        problems.append(f"{p['approach_type']} needs a target column; if no outcome is to be predicted, set approach_type to segmentation or descriptive")
    keys = set(keys_of(p, disc)) if p["grain"] != "group" else set()
    tname = p["target"].rpartition(".")[2] if p["target"] else ""
    cols, seen = [], set()
    for c in p["columns"]:
        name = snake(c["name"])
        sources = [_full_ref(s, disc, p["unit_table"]) for s in c["sources"]]
        if name in keys or (tname and name == tname and sources == [p["target"]]):
            continue                                        # key and target are added automatically
        bad = [s for s in sources if not disc.has(s)]
        if bad:
            problems.append(f"column {name}: unknown source(s) {', '.join(bad)}")
        if name in seen:
            problems.append(f"column {name} is defined twice")
        said = division_request(c, sources)
        if said:
            problems.append(f"column {name}: your words ask to divide one column by another ({said!r} in {c['basis']['quote']!r}), which this version cannot compute: its operators are "
                            "difference, sum and product, plus a constant divisor. Do not substitute one of them, because that would deliver a different number; tell the user this is "
                            "unsupported (action ask) and offer each part as its own column, or a difference, sum or product")
        if p["target"] and p["target"] in sources and p["grain"] != "group":
            problems.append(f"column {name} is derived from the target: that leaks the outcome into the features")
        seen.add(name)
        agg = c.get("aggregation") if c.get("aggregation") in AGGREGATIONS else "other"
        rule = c.get("when_no_rows") if c.get("when_no_rows") in NO_ROWS else "not_applicable"
        if all(s.rpartition(".")[0] == "hc.application" for s in sources):
            rule = "not_applicable"
        unknown = {f"{t}.{x}" for t, m in disc.sem.get("views", {}).items() for x in m.get("unknown_when_empty", [])}
        if rule == "zero" and set(sources) <= unknown and agg in ("none", "other", "count") and not re.search(r"\b(0|zero)\b", c["definition"], re.I):
            rule = "null"                                   # in these view columns empty means "no history"; 0 only if the definition says so
        cols.append({"name": name, "definition": c["definition"], "sources": sources, "aggregation": agg, "when_no_rows": rule})
        problems += _structured(c, cols[-1], disc)
        cols[-1], changed = canonical.column(cols[-1], disc, p.get("unit_table"))
        if isinstance(c.get("basis"), dict):                 # M26-F: the column's grounding is carried, never rewritten here (intent.resolve decides what it establishes)
            cols[-1]["basis"] = {k: str(v) for k, v in c["basis"].items() if k in ("kind", "quote", "claimed", "status", "evidence") and isinstance(v, (str, int, float))}
        if notes is not None:
            notes += changed
    p["columns"] = cols
    for c in p["columns"]:
        said = W.calendar_words(f"{c['definition']} {p.get('temporal', '')}")
        if said:
            problems.append(f"column {c['name']} is defined by a calendar date or period ({said!r}), but this data has no calendar dates: every time is relative to the application it belongs to. "
                            "Ask the user which period BEFORE THE APPLICATION they mean (action ask); do not guess one")
        problems += label_problems(c)
    if p["grain"] == "group":
        p["group_by"] = [snake(g.rpartition(".")[2]) for g in p["group_by"]]
        missing = [g for g in p["group_by"] if g not in seen]
        for g in missing:
            ref = _full_ref(g, disc, p["unit_table"])        # the summarised table first (several tables share column names)
            if disc.has(ref):
                p["columns"].insert(0, {"name": g, "definition": f"the value of {ref}", "sources": [ref], "aggregation": "other", "when_no_rows": "not_applicable"})   # as a second check would make it
            else:
                problems.append(f"group_by {g} is not a plan column")
        if not p["group_by"]:
            problems.append("a grouped plan needs group_by")
    if p["grain"] == "history_record" and not keys_of(p, disc):
        problems.append(f"{p['unit_table']} has no unique key, so it cannot define the row grain; aggregate it instead")
    if p["grain"] != "group":
        gone = [k for k in keys_of(p, disc) if not disc.has(f"{population_table(p)}.{k}")]
        if gone:
            problems.append(f"the key column(s) {', '.join(gone)} of {population_table(p)} are not available to you, so a row of this dataset cannot be identified")
    if p["grain"] == "history_record":
        combined = [c["name"] for c in p["columns"] if c.get("aggregation") in _COMBINES_ROWS and all(s.rpartition(".")[0] == p["unit_table"] for s in c["sources"])]
        if combined:
            problems.append(f"one row per {p['unit_table']} record cannot also hold {', '.join(combined)}, which combine several of those records. For one row per loan "
                            "(or per other id) use grain group with group_by that id column; for one row per record set their aggregation to none")
    owner = None if exact_output(p) else _owner_column(p, disc)           # M25: the applicant a record belongs to is a convenience for open requests; a listed projection does not carry it
    if owner:
        p["columns"].append(owner)
    flt = p.get("population_filter", "").strip()
    base = population_table(p)
    flt = re.sub(r"(?i)^where\s+", "", flt).replace(base + ".", "")
    if flt.lower() in ("true", "1=1", "none", "all"):
        flt = ""
    if not flt and states_restriction(p["population"]):
        problems.append(f"the population is described as {p['population']!r} but population_filter is empty. Write the filter that selects exactly those rows "
                        "(a subquery is allowed), or, if every row is wanted, set population to 'All applicants' or 'All records'")
    p["include_unknown_outcomes"] = bool(p.get("include_unknown_outcomes"))
    if p["grain"] == "applicant" and p["target"] == "hc.application.target" and p["include_unknown_outcomes"]:
        # the user's explicit choice beats the modelling default; unknown outcomes stay empty, never 0
        if p["approach_type"] in ("classification", "regression"):
            p["approach_type"] = "descriptive"               # rows without an outcome were asked for, so this is not a training set as it stands
        flt = re.sub(r"(?i)\s+AND\s+target\s+IS\s+NOT\s+NULL\b|\btarget\s+IS\s+NOT\s+NULL\s+AND\s+", "", flt)
        flt = "" if flt.strip().lower() == "target is not null" else flt
        p["population"] = p["population"].replace(" (restricted to applicants with a known outcome)", "")
    if p["grain"] == "applicant" and p["approach_type"] in ("classification", "regression") and p["target"] == "hc.application.target" and "target is not null" not in flt.lower():
        flt = f"({flt}) AND target IS NOT NULL" if flt else "target IS NOT NULL"
        if "known outcome" not in p["population"].lower():
            p["population"] += " (restricted to applicants with a known outcome)"
    p["population_filter"] = flt
    if flt:
        sql = f"SELECT count(*) FROM {base} WHERE {flt}"
        bad = A.check_sql(sql, set(disc.tables)) or check_functions(sql)
        if bad or ";" in flt:
            problems.append(f"population_filter rejected: {bad or 'multiple statements'}")
        else:
            problems += [f"population_filter: {x}" for x in sqlchecks.problems(sql, disc.engine.tables, disc.sem)]
    p.pop("population_count", None)                 # exact counts and coverage are computed after approval (service.approve)
    p.pop("coverage", None)
    if not problems:
        why = disc.check_filter(p["population_filter"], base)        # planned by the database, not executed
        if why:
            hint = ""
            m = re.search(r'column "(\w+)" does not exist', why)
            if m:
                owners = [t for t in disc.tables if m.group(1) in disc.columns(t)]
                if owners:
                    hint = f" (that column is in {', '.join(owners)}: set unit_table to it for grain group or history_record, or use a subquery for grain applicant)"
            problems.append(f"population_filter is not valid over {base}: {why.splitlines()[0][:160]}{hint}")
    return p, problems


_LABELS = [(re.compile(r"^(?:n|num|number|count|cnt)_"), {"count", "count_distinct", "sum"}, "a count"),
           (re.compile(r"^(?:avg|mean|average)_"), {"mean", "median"}, "an average"),
           (re.compile(r"^(?:max|maximum|highest|peak|largest|worst)_"), {"max"}, "a maximum"),
           (re.compile(r"^(?:min|minimum|lowest|smallest)_"), {"min"}, "a minimum"),
           (re.compile(r"^(?:total|sum)_"), {"sum"}, "a total"),
           (re.compile(r"^(?:share|pct|percent|percentage|ratio|rate|fraction|prop)_"), {"share", "ratio", "mean"}, "a share or ratio")]
_SAYS = [(re.compile(r"^\W*(?:the\s+)?(?:average|mean)\b", re.I), {"mean", "median", "share", "ratio"}, "an average"),
         (re.compile(r"^\W*(?:the\s+)?(?:maximum|highest|largest|biggest|peak)\b", re.I), {"max"}, "a maximum"),
         (re.compile(r"^\W*(?:the\s+)?(?:minimum|lowest|smallest)\b", re.I), {"min"}, "a minimum"),
         (re.compile(r"^\W*(?:the\s+)?(?:number|count)\s+of\b", re.I), {"count", "count_distinct", "sum"}, "a count"),
         (re.compile(r"^\W*(?:the\s+)?(?:total|sum)\b", re.I), {"sum"}, "a total")]


def label_problems(c: dict) -> list[str]:
    """A column's name and the first words of its definition must say what its aggregation computes. A measure that was revised (a count that became an average) keeps its
    old name and wording unless this is checked, and the dataset then carries a label that is no longer true."""
    agg = c.get("aggregation")
    if agg not in ("count", "count_distinct", "sum", "mean", "median", "min", "max", "share", "ratio"):
        return []
    out = []
    for rx, allowed, what in _LABELS:
        if rx.match(c["name"]) and agg not in allowed:
            out.append(f"column {c['name']} is named like {what} but its aggregation is {agg}: rename it so the label says what it now holds")
    for rx, allowed, what in _SAYS:
        if rx.match(c["definition"]) and agg not in allowed:
            out.append(f"column {c['name']} is defined as {what} but its aggregation is {agg}: change the definition or the aggregation so they say the same thing")
    return out[:2]


def _owner_column(p: dict, disc) -> dict | None:
    """The applicant each row belongs to, for one-row-per-record data: without it "how many different applicants?" cannot be answered."""
    if p["grain"] == "history_record":
        ids, how = [], "none"
    elif p["grain"] == "group":
        ids, how = [g for g in p["group_by"] if g in ("sk_id_prev", "sk_id_bureau")], "max"
        if not ids:
            return None
    else:
        return None
    if "sk_id_curr" in keys_of(p, disc) or any(c["name"] == "sk_id_curr" or any(s.endswith(".sk_id_curr") for s in c["sources"]) for c in p["columns"]):
        return None
    tables = [p["unit_table"]] + (["hc.bureau"] if "sk_id_bureau" in ids else ["hc.previous_application"] if "sk_id_prev" in ids else [])
    source = next((f"{t}.sk_id_curr" for t in tables if disc.has(f"{t}.sk_id_curr")), None)
    if not source:
        return None
    return {"name": "sk_id_curr", "definition": "the applicant the row belongs to", "sources": [source], "aggregation": how, "when_no_rows": "not_applicable"}


def states_restriction(population: str) -> bool:
    """Does the wording of a population limit who is included? Notes in brackets and "known outcome" (added by code) do not count."""
    text = re.sub(r"\([^)]*\)", " ", population.lower())
    text = re.sub(r"\b(with|having) (a )?known (outcome|target)\b", " ", text)
    if re.search(r"\b(including|regardless|with or without|whether or not|known or not)\b", text):          # words that widen, not restrict
        return False
    return bool(re.search(r"\b(who|whose|where|with|having|only|at least|excluding|except)\b", text))


def _sign_hint(c: dict) -> str:
    """Past times are stored as negative offsets. A column that reads one of them as "how long ago" must be negated."""
    times = [s for s in c["sources"] if re.match(r"(days|months)_", s.rpartition(".")[2])]
    if len(times) == 1 and (re.search(r"(^|_)(age|since|before|ago|tenure)(_|$)", c["name"]) or "positive number" in c["definition"].lower()):
        return f" IMPORTANT: {times[0]} is stored as a negative number; multiply it by -1 so this column is positive."
    return ""


def relations_of_plan(p: dict, disc) -> set:
    """The relations an approved plan covers: what its columns and filter name, the applicant table, and what any view among them reads."""
    named = {s.rpartition(".")[0] for c in p["columns"] for s in c["sources"]} | {population_table(p), "hc.application"}
    named |= set(re.findall(r"\bhc\.[a-z_]+", p.get("population_filter") or ""))
    for t in list(named):
        named |= set(views.BASES.get(t, []))
    return named & set(disc.tables)


def population_table(p: dict) -> str:
    """The table whose rows the population filter selects."""
    return p["unit_table"] if p["grain"] in ("history_record", "group") else "hc.application"


def extraction_request(p: dict, disc, user_words: str = "") -> str:
    """Deterministic rendering of the confirmed plan, with the user's own requirements, as the request given to the governed SQL engine."""
    keys = keys_of(p, disc)
    lines = ["Build an analysis dataset. Implement this specification exactly."]
    if p["grain"] == "applicant":
        lines.append("Row grain: exactly one row per applicant; include the key column sk_id_curr from hc.application. Keep every applicant of the population, also those with no history rows (LEFT JOIN). "
                     "Aggregate each one-to-many table to one row per applicant in its own subquery or CTE BEFORE joining, so rows are never multiplied.")
    elif p["grain"] == "history_record":
        lines.append(f"Row grain: exactly one row per record of {p['unit_table']}; include its key column(s) {', '.join(keys)}.")
    else:
        lines.append(f"Row grain: exactly one row per combination of: {', '.join(keys)} (a grouped summary).")
    lines.append(f"Population: {p['population']}.")
    if p["population_filter"]:
        lines.append(f"Restrict to rows of {population_table(p)} satisfying this condition: {p['population_filter']}")
    lines.append("Output exactly these columns, with exactly these names, in this order:")
    by_name = {c["name"]: c for c in p["columns"]}
    for e in projection(p, disc):
        c = by_name.get(e["name"])
        if e["role"] == "key":
            lines.append(f"- {e['name']}: key")
        elif e["role"] == "outcome":
            lines.append(f"- {e['name']}: {p['target']}, unchanged (the outcome)")
        else:
            lines.append(f"- {c['name']}: {c['definition']} [from {', '.join(c['sources'])}]{_rule(c)}{_sign_hint(c)}{_exact(c, p, disc)}")
    lines.append("Do not add a LIMIT and do not drop rows with missing values.")
    notes = _data_notes(p, disc)
    if notes:
        lines.append("DATA NOTES (facts about the tables used; follow them):")
        lines += [f"- {n}" for n in notes]
    if user_words:
        lines.append(user_words)
    return "\n".join(lines)


def _exact(c: dict, p: dict, disc) -> str:
    """The confirmed definition in SQL terms: what the result will be recomputed from."""
    if p["grain"] != "group" and V.row_level(p, c, disc) and not V.reason(c, disc, p):
        e = V._operand(c, alias=V.tables(c)[0])
        return f" Compute exactly {e}." if e != f"{V.tables(c)[0]}.{c['sources'][0].rpartition('.')[2]}" else ""
    if not V.declared(c) or V.reason(c, disc, p) or not (V.is_history(c) or p["grain"] == "group"):
        return ""
    cond = V.conditions(c, disc, alias=V.tables(c)[0])
    how = "" if c.get("aggregation") in ("none", "other") else f" Compute exactly {V.measure(c, alias=V.tables(c)[0])}."
    only = f" Use only records where {' AND '.join(cond)}." if cond else " Use every record on file (no period or other condition)."
    empty = "0" if c.get("when_no_rows") == "zero" else "NULL"
    return (how + only + f" An applicant or group with NO such record gets {empty}. One that HAS such records but whose values are all NULL stays NULL (a count of them is 0): "
            "do not turn that NULL into 0 (no COALESCE over the aggregate itself; decide by whether the applicant has a matching record).")


def _rule(c: dict) -> str:
    tabs = sorted({s.rpartition(".")[0] for s in c["sources"]} - {"hc.application"})
    rule = c.get("when_no_rows", "not_applicable")
    if rule == "not_applicable" or not tabs:
        return ""
    return f" (when the applicant has no matching record in {' / '.join(tabs)}: {'0' if rule == 'zero' else 'NULL'}; records whose values are all NULL are not 'no record')"


def _data_notes(p: dict, disc) -> list[str]:
    """The semantic layer's notes for every table the plan reads: grain, counting units, what NULL means, timing caveats. M24-Q: each note only if the
    principal's scope permits it (a note naming a relation or column the principal cannot read is left out whole)."""
    tabs = sorted({s.rpartition(".")[0] for c in p["columns"] for s in c["sources"]} | {population_table(p)})
    sc = disc.scope()
    out = []
    for t in tabs:
        m = disc.meta(t)
        mine = []
        if t != "hc.application":
            mine.append(f"{t}: {m.get('grain', '')}.")
        mine += [f"{t}: {n}" for n in m.get("notes", [])]
        if (m.get("time") or {}).get("note"):
            mine.append(f"{t}: {m['time']['note']}.")
        out += [n for n in mine if CX.permits(sc, n, t)]
    if any(s.rpartition(".")[2].startswith(("days_", "months_")) for c in p["columns"] for s in c["sources"]):
        out.append("Time columns are relative to the current application and negative for the past; 365243 in a days column is a sentinel, not a date.")
    out += [n for t in tabs for n in W.notes(disc.sem, [t]) if CX.permits(sc, n, t)]
    return out


def projection(p: dict, disc) -> list[dict]:
    """The columns the dataset has, in order, and why each is there: ONE list for the requirement check, the extraction request, the validator and the export.
    role "key": the column(s) that identify one row, added by the system whatever the plan lists; "outcome": the plan's target, also added by the system;
    "column": a column the plan lists. A grouped summary has no system columns: its group-by columns are plan columns."""
    out: list[dict] = []
    if p["grain"] != "group":
        unit = population_table(p)
        for k in keys_of(p, disc):
            out.append({"name": k, "role": "key", "definition": "the key that identifies one row (added by the system)", "sources": [f"{unit}.{k}"]})
        if p.get("target"):
            out.append({"name": p["target"].rpartition(".")[2], "role": "outcome", "definition": f"the outcome, unchanged (added by the system when the plan has a target)",
                        "sources": [p["target"]]})
    seen = {e["name"] for e in out}
    for c in p["columns"]:
        if c["name"] not in seen:
            seen.add(c["name"])
            out.append({"name": c["name"], "role": "column", "definition": P.definition(c), "sources": list(c["sources"])})
    return out


def expected_columns(p: dict, disc) -> list[str]:
    return [e["name"] for e in projection(p, disc)]


def describe_plan(p: dict, disc) -> str:
    keys = ", ".join(keys_of(p, disc))
    return (f"{P.title(p)} - one row per {'applicant' if p['grain'] == 'applicant' else p['unit_table'] + ' record' if p['grain'] == 'history_record' else 'group of ' + keys}; "
            f"population: {P.population(p)}; {len(p['columns'])} columns" + (f"; target {p['target']}" if p["target"] else ""))
