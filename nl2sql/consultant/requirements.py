"""What the user required of the dataset, in their own words, and whether the plan does it.

A flat list. Each item quotes a user message, points at the parts of the plan that implement it, and has a status:
resolved, unresolved, conflicting or unsupported (while active), or withdrawn / superseded by the user's later words.

One model call that did not write the plan reads the user's messages and the plan and proposes the list. Code then decides what stands:
  - a quotation must be in the user's messages, or the item is discarded;
  - an item cannot be dropped by leaving it out, and ends only with the user's own later words;
  - "implemented" counts only if it names parts the plan really has, and stops counting when those parts change;
  - a mandatory item that is not resolved keeps the plan from being called complete (the user may change it, drop it, or accept a partial plan).

It is not an intermediate representation: nothing is compiled from it and it adds no rules about what a plan may contain.

The checker sees the dataset's whole effective projection (consultant.projection): the key column(s) and the outcome the system adds on its own, as well as the columns
the plan lists. Code, not the model, then decides four things the model kept getting wrong: whether words about the outcome ask for a column, say who is included, or state a goal;
whether a sentence is a question to answer rather than something the dataset must contain; whether "leave X out" is met by X's absence (a key can never be left out); and whether
"keep the applicants with nothing recorded" is contradicted by a filter in the population.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

import sqlglot
from sqlglot import expressions as exp

from . import context as CX
from . import governance as G
from . import temporal as T
from . import wording as P

KINDS = ["rows", "who", "column", "outcome", "rule"]
VERDICTS = ["implemented", "not_implemented", "conflicting", "unsupported"]

SYSTEM = """You keep the list of what the user requires of the dataset being planned, and you check the current plan against it. You did not write the plan.

A requirement is something the user states about what the dataset must be or contain: what one row is, who is included, each column or figure wanted (list several named together separately), the outcome as a column, or a rule for computing something.
The row key (the applicant's id, or the key of a record) and the outcome, when the plan has one, are always in the dataset: they are listed among the plan's parts as [column:<key>] and [outcome]. A request to include the id is met by the key part. "Applicants whose outcome is known" says who is included (kind who), not that the outcome is a column; "I want to predict default" is a goal, not a column.
A request to leave something out is met when the plan does not include it; a key can never be left out (unsupported).
A condition that belongs to one figure ("the average amount, counting only amounts above zero") stays with that figure as one requirement. It is not_implemented when the plan applies the condition to the filter on every row, because that changes the other figures too.
These are NOT requirements: questions, requests for explanations or alternatives, goals in general terms ("I want to understand late payers"), picking an option, and questions about data already extracted.
Later messages override earlier ones.

Return every requirement, including every one already in KNOWN REQUIREMENTS:
- id: its id from KNOWN REQUIREMENTS, or "new".
- message: the number of the message the quotation is from.
- quote: the user's exact words, copied.
- kind.
- mandatory: true when the user states what the dataset must have or be; false for a preference, an idea or "if possible".
- state: "active"; or "withdrawn" if the user later dropped it, "superseded" if the user later replaced it. Then ended_by = the user's exact words that did so, else "".
- elements: the parts of the plan that implement it, from the bracketed names: "rows", "who", "outcome", "column:<name>".
- plan_does: one short sentence: what the plan actually does about it, after reading those parts.
- binds: when the user's words give a specific value for one figure, record it so it can be compared with the plan exactly (else []). One entry per value:
  column = the plan's column it is about ("" if none yet); field = "window_days" (a period: value is the number of days, or months for monthly data, e.g. "90"),
  "record_condition" (which records count: condition_column = the source column, op, value, e.g. hc.bureau.credit_active, "!=", "Closed"), "distinct" (count different values: value "yes"),
  or "divide_by" (a unit conversion constant the user gave: value e.g. "365.25"). Copy only values the user stated; never values from the plan.
- verdict: "implemented" when the plan does it, also in other words (words in a definition that describe the stored data, such as its scale, are not a change to it; only an operation the plan performs, such as an aggregation, a conversion or filling gaps, is); "not_implemented" when something is missing, the row unit differs, a filter or definition differs, or a rule for one figure is applied to everything; "conflicting" when it contradicts another active requirement; "unsupported" when the data cannot provide it."""

BIND_FIELDS = ["window_days", "record_condition", "distinct", "divide_by"]
BIND_OPS = ["=", "!=", "in", "not_in", ">", ">=", "<", "<=", ""]
_BIND = {"type": "object", "additionalProperties": False, "required": ["column", "field", "value", "condition_column", "op"],
         "properties": {"column": {"type": "string", "maxLength": 60}, "field": {"type": "string", "enum": BIND_FIELDS}, "value": {"type": "string", "maxLength": 60},
                        "condition_column": {"type": "string", "maxLength": 80}, "op": {"type": "string", "enum": BIND_OPS}}}
_ITEM = {"type": "object", "additionalProperties": False,
         "required": ["id", "message", "quote", "kind", "mandatory", "state", "ended_by", "elements", "plan_does", "binds", "verdict"],
         "properties": {"id": {"type": "string", "maxLength": 6}, "message": {"type": "integer"}, "quote": {"type": "string", "maxLength": 220},
                        "kind": {"type": "string", "enum": KINDS}, "mandatory": {"type": "boolean"},
                        "state": {"type": "string", "enum": ["active", "withdrawn", "superseded"]}, "ended_by": {"type": "string", "maxLength": 220},
                        "elements": {"type": "array", "maxItems": 6, "items": {"type": "string", "maxLength": 80}},
                        "plan_does": {"type": "string", "maxLength": 160}, "binds": {"type": "array", "maxItems": 4, "items": _BIND},
                        "verdict": {"type": "string", "enum": VERDICTS}}}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["requirements"],
          "properties": {"requirements": {"type": "array", "maxItems": 16, "items": _ITEM}}}

def binding() -> bool:
    """M22.4 typed binds and the unstated-choices list. QA_REQUIREMENT_BINDS=0 restores the M22.3 checker (prompt and schema without binds): the E1 comparison arm."""
    import os
    return os.environ.get("QA_REQUIREMENT_BINDS", "1") != "0"


_BINDS_TEXT = SYSTEM[SYSTEM.index("- binds:"):SYSTEM.index("- verdict:")]
SYSTEM_M223 = SYSTEM.replace(_BINDS_TEXT, "")
SCHEMA_M223 = {**SCHEMA, "properties": {"requirements": {**SCHEMA["properties"]["requirements"], "items": {
    **_ITEM, "required": [k for k in _ITEM["required"] if k != "binds"], "properties": {k: v for k, v in _ITEM["properties"].items() if k != "binds"}}}}}


def schema() -> dict:
    return SCHEMA if binding() else SCHEMA_M223


_STATUS = {"implemented": "resolved", "not_implemented": "unresolved", "conflicting": "conflicting", "unsupported": "unsupported", "to_confirm": "to_confirm"}


def _fallback_projection(plan: dict) -> list[dict]:
    """The key and outcome parts when the caller has no catalog to ask (tests, scripts): the applicant key, and the plan's target."""
    out = []
    if plan.get("grain") == "applicant":
        out.append({"name": "sk_id_curr", "role": "key", "definition": "the key that identifies one row (added by the system)", "sources": ["hc.application.sk_id_curr"]})
    return out


def elements(plan: dict, proj: list[dict] | None = None) -> dict[str, str]:
    """The parts of a plan a requirement can point to, as the checker reads them. The key columns are parts too: the system adds them, so a plan that does not list
    them still has them."""
    meaning = f" ({plan['unit_grain']})" if plan.get("unit_grain") else ""
    unit = {"applicant": "applicant", "history_record": f"record of {plan['unit_table']}{meaning}",
            "group": f"combination of {', '.join(plan['group_by'])} (summarising {plan['unit_table']})"}[plan["grain"]]
    out = {"rows": f"One row per {unit}.",
           "who": f"Included: {plan['population']}. Filter on every row: {plan.get('population_filter') or 'none, everyone'}."}
    as_column = [c["name"] for c in plan["columns"] if c["sources"] == ["hc.application.target"] and c.get("aggregation", "none") in ("none", "other")]
    if plan.get("target"):
        out["outcome"] = f"The outcome column {plan['target']} is included."
    elif as_column and plan["grain"] != "group":
        out["outcome"] = f"The outcome is included, as column {as_column[0]}."
    for e in (_fallback_projection(plan) if proj is None else proj):
        if e["role"] == "key":
            out[f"column:{e['name']}"] = f"{e['name']}: the key that identifies one row. Always included; it cannot be left out. [from {', '.join(e['sources'])}]"
    empty = {"zero": " (0 when there are no records)", "null": " (empty when there are no records)"}
    for c in plan["columns"]:
        exact = "".join(f"; {k}: {c[k]}" for k in ("combine", "filters", "window", "divide_by") if c.get(k) not in (None, [], "none"))
        out.setdefault(f"column:{c['name']}", f"{c['definition']}{empty.get(c.get('when_no_rows'), '')} [from {', '.join(c['sources'])}{exact}]")
    return out


_SAID_OP = {"=": "is", "!=": "is not", ">": ">", ">=": "≥", "<": "<", "<=": "≤", "in": "is one of", "not_in": "is not one of", "is_null": "is empty",
            "not_null": "is not empty"}
_SAID_COMBINE = {"difference": "the difference of its sources", "sum": "the sum of its sources", "product": "the product of its sources"}


def _short(ref: str) -> str:
    return ref.rpartition(".")[2] or ref


def _said_how(c: dict) -> str:
    """How a column is computed, in words for the analyst (the "You requested" list): no raw filter or window structures."""
    parts = [f"from {', '.join(_short(s) for s in c.get('sources') or [])}"]
    if c.get("combine") not in (None, "none"):
        parts.append(_SAID_COMBINE.get(c["combine"], str(c["combine"])))
    if c.get("filters"):
        parts.append("only where " + " and ".join(
            f"{_short(f.get('column', ''))} {_SAID_OP.get(f.get('op'), f.get('op'))}" + (f" {', '.join(map(str, f.get('values') or []))}" if f.get("values") else "")
            for f in c["filters"]))
    if w := c.get("window"):
        parts.append(f"period: the last {w.get('last')} {_unit(c)} by {_short(w.get('column', ''))}" + (", including the application" if w.get("include_application") else ""))
    if c.get("divide_by") not in (None, 1, 1.0):
        parts.append(f"divided by {c['divide_by']:g}" if isinstance(c["divide_by"], (int, float)) else f"divided by {c['divide_by']}")
    return "; ".join(parts)


def worded(plan: dict, proj: list[dict] | None = None) -> dict[str, str]:
    """The same parts as `elements`, worded for the analyst. `elements` stays the checker's exact text (the model reads it and changes to it are detected);
    this is only what the "You requested" list shows."""
    out = elements(plan, proj)
    out["who"] = f"Included: {plan['population']}."
    empty = {"zero": " (0 when there are no records)", "null": " (empty when there are no records)"}
    keys = {e["name"] for e in (_fallback_projection(plan) if proj is None else proj) if e["role"] == "key"}
    for c in plan["columns"]:
        if c["name"] not in keys:
            out[f"column:{c['name']}"] = f"{c['definition']}{empty.get(c.get('when_no_rows'), '')} ({_said_how(c)})"
    for k in [k for k in out if k.startswith("column:") and k[7:] in keys]:
        out[k] = f"{k[7:]}: the key that identifies one row, always included"
    return out


def render(plan: dict, proj: list[dict] | None = None) -> str:
    els = elements(plan, proj)
    lines = [f"[{k}] {v}" for k, v in els.items()]
    if "outcome" not in els:
        lines.append("(no outcome column)")
    return "\n".join(lines)


# M24-Q (P0-A): the example in SYSTEM that names a data identifier; replaced by nothing when the principal's scope does not permit it.
SYSTEM_EXAMPLES = [(', e.g. hc.bureau.credit_active, "!=", "Closed"', "")]


def messages(said: dict[int, str], known: list[dict], plan: dict, tables: dict[str, str] | None = None, proj: list[dict] | None = None,
             scope: CX.Scope | None = None) -> list[dict]:
    about = "\n\nTABLES THE PLAN READS:\n" + "\n".join(f"{t}: {d}" for t, d in sorted(tables.items())) if tables else ""
    talk = "\n".join(f"[{i}] {t}" for i, t in sorted(said.items()))
    listed = "\n".join(f'{r["id"]} (message {r["message"]}, {r["state"]}): "{r["quote"]}"' for r in known) or "(none yet)"
    return [{"role": "system", "content": CX.scoped(SYSTEM if binding() else SYSTEM_M223, SYSTEM_EXAMPLES, scope)},
            {"role": "user", "content": f"USER MESSAGES:\n{talk}\n\nKNOWN REQUIREMENTS:\n{listed}\n\nCURRENT PLAN:\n{render(plan, proj)}{about}"}]


def _plain(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def find_quote(quote: str, said: dict[int, str], prefer: int | None = None) -> int | None:
    """The message that really contains these words (whole words, ignoring case and punctuation), or None."""
    q = _plain(quote)
    if len(q) < 4:
        return None
    order = ([prefer] if prefer in said else []) + sorted(said)
    return next((i for i in order if f" {q} " in f" {_plain(said[i])} "), None)


_ASKS = re.compile(r"^\W*(?:(?:so|and|but|ok|okay)\W+)?(do|does|did|is|are|was|were|why|what|how|which|who|when|where|would|should|have|has)\b", re.I)


def asked_as_question(quote: str, message: str) -> bool:
    """Were these words part of a question ("Do people tend to repay early?") and not an instruction? Polite requests
    ("Can you add the income?") do not count."""
    q = _plain(quote)
    return any(sentence.rstrip().endswith("?") and _ASKS.match(sentence) and f" {q} " in f" {_plain(sentence)} "
               for sentence in re.split(r"(?<=[.!?])\s+", message))


# ------------------------------------------------------------------ what code decides about the words, whatever the model made of them
_ASKS_OUTCOME_COLUMN = re.compile(
    r"\b(?:default(?:ed)?|outcome|target|repayment|payment\s+difficult\w*)\s+(?:flag|column|label|variable|indicator|field|status|result)s?\b"
    r"|\b(?:flag|column|label|variable|indicator)\s+(?:for|of|showing)\s+(?:whether\s+)?(?:they\s+)?default(?:ed)?\b"
    r"|\bwhether\s+(?:they|it|the\s+(?:customer|applicant)s?|each\s+\w+)\s+(?:has\s+|have\s+|had\s+)?default(?:ed)?\b|\bdid\s+(?:they|it)\s+default\b"
    r"|\b(?:include|add|show|keep|give\s+me|with|and|plus|alongside|next\s+to)\s+(?:also\s+)?(?:the\s+|their\s+)?(?:default|outcome|target)\b(?!\s+(?:is|are|was|were)\s+(?:known|settled))", re.I)
_STATES_WHO = re.compile(
    r"\b(?:known|settled|decided|recorded|available|observed|determined|labelled|labeled)\s+(?:\w+\s+){0,2}(?:outcome|result|default|status|target)s?\b"
    r"|\b(?:outcome|result|status|target)s?\s+(?:\w+\s+){0,2}(?:is|are|was|were)\s+(?:already\s+)?(?:known|settled|decided|available|recorded)\b"
    r"|\bwhose\s+(?:\w+\s+){0,2}(?:outcome|result|default|status)\b|\bonly\s+(?:applicants|customers|people)\s+(?:with|whose)\b", re.I)
_STATES_GOAL = re.compile(r"\b(?:predict\w*|model\w*|classif\w+|forecast\w*|train\w*|scor(?:e|ing)|understand\w*|stud(?:y|ying)|analy[sz]\w*|investigat\w+|explain\w*|assess\w*|"
                          r"interested\s+in|curious|wonder\w*|thinking\s+(?:about|of)|why|reasons?|drivers?|what\s+makes|how\s+come)\b", re.I)
_EXPLAINS = re.compile(
    r"^\W*(?:(?:please|kindly|and|so|also|then)\W+)*(?:(?:could|can|would)\s+you\s+)?(?:explain|describe|tell\s+me|walk\s+me\s+through|help\s+me\s+understand|discuss|advise|"
    r"what\s+do\s+you\s+think|what\s+(?:is|are|should|would)|how\s+(?:should|would|do|does|can|is|are)|why\b|which\s+(?:method|model|approach|validation|metric|technique))", re.I)
_LEAVES_OUT = re.compile(
    r"\b(?:exclude|excluding|omit|omitting|leave\s+(?:\w+\s+){0,2}out|drop|remove|delete|do\s+not\s+(?:include|add|show|need|want)|don'?t\s+(?:include|add|show|need|want)|"
    r"no\s+need\s+for|not\s+include|without\s+(?:the|any|a|an)\s+(?:\w+\s+){0,2}(?:column|field|variable|feature))\b", re.I)
_KEEPS = re.compile(r"\b(?:keep|retain|preserve|leave\s+in|do\s+not\s+(?:drop|remove|exclude)|don'?t\s+(?:drop|remove|exclude)|without\s+(?:dropping|removing|excluding)|still\s+include)\b", re.I)
_OF_NOTHING = re.compile(r"\b(?:missing|null|blank|empty|no\s+(?:history|records?|credits?|cards?|previous|applications?|data)|without\s+(?:any\s+)?(?:history|records?|credits?|cards?|applications?)"
                         r"|nothing\s+(?:recorded|on\s+file)|never\s+(?:had|applied)|unknown|everyone|every\s+applicant|all\s+applicants)\b", re.I)


def refine_kind(quote: str, kind: str) -> str:
    """Words about the outcome mean one of three things: a column is wanted (outcome), who is included (who), or what the user is after (goal). Only the first needs an outcome column."""
    if kind != "outcome":
        return kind
    if _ASKS_OUTCOME_COLUMN.search(quote):
        return "outcome"
    if _STATES_WHO.search(quote):
        return "who"
    return "goal"                                    # discussing the outcome is not asking for it as a column


def is_conversational(quote: str, message: str) -> bool:
    """A question to answer or an explanation to give, not something the dataset must contain (and so never a column the plan lacks)."""
    return asked_as_question(quote, message) or bool(_EXPLAINS.match(quote))


def population_restrictions(plan: dict) -> list[str]:
    """What the plan's population filter takes away besides the outcome rule: applicants with no record in some table, and rows where something must be filled in."""
    flt = (plan.get("population_filter") or "").strip()
    if not flt:
        return []
    try:
        tree = sqlglot.parse_one(f"SELECT 1 WHERE {flt}", read="postgres")
    except Exception:  # noqa: BLE001
        return []
    out = []
    root = tree
    for sel in tree.find_all(exp.Select):
        if sel is root:
            continue
        tabs = sorted({t.name for t in sel.find_all(exp.Table)})
        if tabs:
            out.append(f"only applicants with records in {', '.join(tabs)}")
    for n in tree.find_all(exp.Is):
        if n.args.get("negate") and isinstance(n.expression, exp.Null) and isinstance(n.this, exp.Column) and n.this.name != "target":
            out.append(f"only rows where {n.this.name} is filled in")
    return list(dict.fromkeys(out))


def _verdict_for_words(r: dict, named: list[str], els: dict[str, str], plan: dict, proj: list[dict] | None) -> tuple[str, str] | None:
    """(verdict, what the plan does) when the user's words settle the matter by themselves, else None. Leaving something out is met by its absence; a key is always there."""
    quote = r["quote"]
    keys = {e["name"] for e in (proj or []) if e["role"] == "key"}
    if _LEAVES_OUT.search(quote) and not _KEEPS.search(quote):
        in_plan = [e for e in named if e in els and e not in ("rows", "who")]
        left_key = [e for e in in_plan if e.startswith("column:") and e.split(":", 1)[1] in keys]
        if left_key:
            return "unsupported", f"{', '.join(k.split(':', 1)[1] for k in left_key)} identif{'ies' if len(left_key) == 1 else 'y'} each row and is always included"
        if in_plan:
            return "not_implemented", f"the plan still includes {', '.join(e.split(':', 1)[-1] for e in in_plan)}"
        return "implemented", "the plan does not include it"
    if _KEEPS.search(quote) and _OF_NOTHING.search(quote):
        restricted = population_restrictions(plan)
        if r["kind"] == "outcome" or re.search(r"\b(?:outcome|result|target)\b", quote, re.I) and not plan.get("include_unknown_outcomes") and "target IS NOT NULL" in (plan.get("population_filter") or ""):
            restricted = restricted + ["only applicants whose outcome is known"]
        if restricted:
            return "not_implemented", "the population filter leaves out some of them: " + "; ".join(restricted)
    return None


_SAME_OP = {"!=": "!=", "not_in": "!=", "=": "=", "in": "=", ">": ">", ">=": ">=", "<": "<", "<=": "<="}


_TIME = ("days_", "months_")
# What the user said about rounding, read deterministically (M23-R1, correcting M23-Q4: presence of a word was taken as a demand to round, whatever its polarity
# or mode). Order matters: a request to keep decimals wins over the word "rounded" it contains.
_KEEP = re.compile(r"\b(not|no|never|without|don'?t|do\s+not)\s+(be\s+)?(round\w*|truncat\w*)|\bunrounded\b|\bkeep\s+(the\s+|all\s+)?decimals?\b|"
                   r"\bwith\s+decimals\b|\bas\s+recorded\b|\bexactly\s+as\s+(stored|recorded)\b", re.I)
_UP = re.compile(r"\bround(?:ed|ing)?\s+(?:it\s+|them\s+)?up\b|\bceiling\b", re.I)
# Truncation toward zero, including "completed units of the magnitude with the sign reapplied" (M23-R3, correcting R2-Q3): not computed.
_TOWARD_ZERO = re.compile(r"\btruncat\w*\b|\btowards?\s+zero\b|\bchop\w*\b|\binteger\s+part\b|\bdrop\w*\s+(?:the\s+)?(?:decimals?|fraction\w*)\b|"
                          r"\bmagnitude\b|\babsolute\s+value\b|\b(?:re-?)?appl\w*\s+(?:the\s+)?(?:original\s+)?sign\b|\b(?:keep|preserv)\w*\s+(?:the\s+)?sign\b",
                          re.I)
# Floor only when asked for by name. M23-R3 (correcting R2-Q3): "whole / full / completed years" is NOT read as floor: for a value that can be negative
# it may mean floor or truncation, so it is unclear and the user is asked.
_DOWN = re.compile(r"\bround(?:ed|ing)?\s+(?:it\s+|them\s+)?down\b|\bfloor\w*\b|\btowards?\s+(?:negative|minus)\s+infinity\b", re.I)
_NEAREST = re.compile(r"\bnearest\b|\bround(?:ed|ing)?\s+(?:it\s+|them\s+)?(?:off|to)\b", re.I)
_VAGUE = re.compile(r"\b(?:whole|full|complete[d]?)\s+(?:years?|months?|days?|weeks?)\b|\brounded\b|\bround\b|\bwhole\s+numbers?\b|\bas\s+an?\s+integer\b|"
                    r"\bintegers?\b|\bno\s+decimals?\b", re.I)
ROUNDING_WORDS = re.compile("|".join(x.pattern for x in (_KEEP, _UP, _TOWARD_ZERO, _DOWN, _NEAREST, _VAGUE)), re.I)


def rounding_wanted(text: str) -> tuple[str, str] | None:
    """(mode, the words) the user's words ask for: "none" (keep decimals), "down" (floor), "nearest" (halves up), "toward_zero" (truncation: not supported),
    "up" (not supported) or "unclear"; None if they say nothing. M23-R2 (correcting R1-Q4): truncation toward zero is NOT floor (-1.25 -> -1, floor gives -2),
    so it is its own mode and is never read as "down"; "round down toward zero" is truncation. M23-R3: floor only when named ("round down", "floor");
    "whole / completed years" and text naming two modes are "unclear"; "completed years of the magnitude, sign reapplied" is truncation."""
    text = text or ""
    for mode, rx in (("none", _KEEP), ("up", _UP), ("toward_zero", _TOWARD_ZERO)):
        if m := rx.search(text):
            return mode, m.group(0)
    down, nearest = _DOWN.search(text), _NEAREST.search(text)
    if down and nearest:                                         # "round down to the nearest whole number": two modes named, the user is asked
        return "unclear", f"{down.group(0)} ... {nearest.group(0)}"
    if nearest:
        return "nearest", nearest.group(0)
    if down:
        return "down", down.group(0)
    if m := _VAGUE.search(text):
        return "unclear", m.group(0)
    return None


def _whole(v) -> int | None:
    """The integer a literal states EXACTLY (Decimal parse, never a binary float), or None if it is not a whole number. "-1.00000000000000001" is not -1."""
    try:
        d = Decimal(str(v).strip())
    except InvalidOperation:
        return None
    return int(d) if d.is_finite() and d.adjusted() < 18 and d == d.to_integral_value() else None


INEXACT = "inexact"


def period_of(c: dict):
    """(low, high) of the column's period, from its window, or from plain bounds on ONE time column (days_* / months_*) in its filters; None = no period;
    INEXACT when a bound is not a whole number (M23-R3, correcting R2-Q1: bounds are read exactly, never through a float, and a fractional bound is never
    taken to be a whole-period boundary)."""
    w = c.get("window")
    if w:
        return (-int(w["last"]), None)
    low = high = None
    col = None
    for f in c.get("filters") or []:
        name = f.get("column", "").rpartition(".")[2]
        if not name.startswith(_TIME) or f.get("op") not in (">=", ">", "<=", "<") or len(f.get("values") or []) != 1:
            continue
        if col and name != col:
            return None
        col = name
        v = _whole(f["values"][0])
        if v is None:
            return INEXACT
        if f["op"] == ">=":
            low = v
        elif f["op"] == ">":
            low = v + 1
        elif f["op"] == "<=":
            high = v
        else:
            high = v - 1
    return (low, high) if col else None


def _filter_states(f: dict, value: str) -> bool:
    """Whether a column filter (same column, same operator) states the value EXACTLY: one value spelled as stated, or a NOT IN list containing it.
    M23-R3: an IN list of several values does not restrict to one of them (it was accepted as "= value" before)."""
    vals = [str(v) for v in f.get("values", [])]
    return value in vals if f.get("op") == "not_in" else vals == [value]


def _plain_value(v: str) -> bool:
    return bool(v) and not re.search(r"[=<>()]|\b(and|or|is|not)\b", v, re.I)


def _conjuncts(node):
    """The top-level AND terms of a boolean expression (through parentheses); an OR, NOT or anything else is one opaque term."""
    while isinstance(node, exp.Paren):
        node = node.this
    if isinstance(node, exp.And):
        return _conjuncts(node.left) + _conjuncts(node.right)
    return [node]


def _literal_text(e) -> str | None:
    """The literal's text exactly as written: '-' + digits for a negated number (text concatenation, no arithmetic), else None."""
    if isinstance(e, exp.Neg) and isinstance(e.this, exp.Literal) and e.this.is_number:
        return "-" + e.this.this
    return e.this if isinstance(e, exp.Literal) else None


_FLIP = {">": "<", ">=": "<=", "<": ">", "<=": ">=", "=": "=", "!=": "!="}


def _implies(term, on: str, op: str, value: str) -> bool:
    """Whether ONE top-level AND term of the population filter IS the stated restriction "on op value" (M23-R3, correcting R2-Q2: structural match only).

    Matches: the same column (unquoted, case-folded as PostgreSQL folds it), the same comparison operator, and the value spelled EXACTLY as stated
    ("5 < col" is read as "col > 5"); col IN (v) for "= v"; col NOT IN (..., v, ...) for "!= v" (every kept row differs from each listed value).
    No arithmetic and no implication between different bounds or values: "col >= -0.10000000000000000000000000000000001" does not establish "col >= -0.1",
    and "col = 54321.0" does not establish "col != 54321" (or "= 54321"). Such restrictions stay unresolved; the population must state them as asked.
    Anything inside OR, NOT, CASE, a function or a subquery implies nothing (M23-R1, correcting M23-Q2)."""
    def column(e):
        return isinstance(e, exp.Column) and not e.this.args.get("quoted") and e.name.lower() == on.lower()
    if isinstance(term, exp.In) and column(term.this) and not term.args.get("query"):
        return op == "=" and [_literal_text(x) for x in term.expressions] == [value]
    if isinstance(term, exp.Not) and isinstance(term.this, exp.In) and column(term.this.this) and not term.this.args.get("query") and op == "!=":
        return value in [_literal_text(x) for x in term.this.expressions]
    ops = {exp.EQ: "=", exp.NEQ: "!=", exp.GT: ">", exp.GTE: ">=", exp.LT: "<", exp.LTE: "<="}
    have = ops.get(type(term))
    if not have:
        return False
    left, right = term.left, term.right
    if column(right) and not column(left):
        left, right, have = right, left, _FLIP[have]
    return column(left) and have == op and _literal_text(right) == value


def _in_population(on: str, op: str, value: str, plan: dict) -> bool:
    """Whether the population filter demonstrably restricts EVERY row to "on op value": one of its top-level AND terms implies it (`_implies`)."""
    flt = (plan.get("population_filter") or "").strip()
    if not flt or op not in ("=", "!=", ">", ">=", "<", "<="):
        return False
    try:
        where = sqlglot.parse_one(f"SELECT 1 WHERE {flt}", read="postgres").find(exp.Where)
    except Exception:  # noqa: BLE001  - an unreadable filter proves nothing
        return False
    return any(_implies(t, on, op, value) for t in _conjuncts(where.this))


def _unit(c: dict) -> str:
    names = [(c.get("window") or {}).get("column", "")] + [f.get("column", "") for f in c.get("filters") or []]
    return "months" if any(n.rpartition(".")[2].startswith("months") for n in names) else "days"


_STRICTER = {">=": ">", "<=": "<"}
_LOOSER = {">": ">=", "<": "<="}


def contradictions(binds: list[dict], plan: dict, quote: str = "") -> list[str]:
    """Where a value the user stated (recorded as a typed bind) differs from the plan's structured definition of that column. Deterministic: values the checker did
    not record cannot be compared, and a bind naming no column of the plan is left to the element check."""
    cols = {c["name"]: c for c in plan.get("columns", [])}
    out = []
    for b in binds or []:
        c = cols.get((b.get("column") or "").strip())
        if c is None:
            continue
        field, value = b.get("field"), (b.get("value") or "").strip()
        if field == "window_days":
            want = _whole(value)
            if want is None:
                continue
            said_on = (b.get("condition_column") or "").rpartition(".")[2]
            if said_on.startswith(_TIME) and (iv := interval_of(c)) is not None and iv.field != said_on:
                out.append(f"you gave the period on {said_on}; {c['name']} uses {iv.field}")        # M26-F: the time column is part of what was said
                continue
            have = (c.get("window") or {}).get("last")
            if have == want:
                continue
            period = period_of(c)
            if period == INEXACT:
                out.append(f"you asked for the last {want} {_unit(c)}; {c['name']} bounds its period with a value that is not a whole number of {_unit(c)}: "
                           "state the period exactly")
                continue
            if period and period[0] == -want and period[1] in (None, -1, 0):
                continue                                        # the same period, written as conditions on the time column
            out.append(f"you asked for the last {want} {_unit(c)}; {c['name']} " + ("uses all history on file" if not period else
                       f"uses the last {have}" if have is not None else f"uses records from {period[0]} to {period[1] if period[1] is not None else 'the latest'}"))
        elif field == "distinct":
            if value.lower() in ("yes", "true", "1") and c.get("aggregation") != "count_distinct":
                out.append(f"you asked to count different values; {c['name']} counts every record")
        elif field == "divide_by":
            try:
                want = float(value)
            except ValueError:
                continue
            if c.get("divide_by") is None or abs(float(c["divide_by"]) - want) > 1e-9:
                out.append(f"you gave the conversion constant {want:g}; {c['name']} " + ("is not converted" if c.get("divide_by") is None else f"divides by {float(c['divide_by']):g}"))
        elif field == "record_condition":
            on = (b.get("condition_column") or "").rpartition(".")[2]
            op = _SAME_OP.get(b.get("op") or "")
            if not on or not op or not _plain_value(value):
                continue                                        # a malformed record (e.g. value "target = 1"): nothing established to compare
            said_strict, raw_op = (strictness_of(quote, value) if op in (">", ">=", "<", "<=") else None), b.get("op") or ""
            if said_strict is True and op in _STRICTER:         # M25 (P1): whether the value itself counts is what the user's WORDS say, not the checker's operator
                op = raw_op = _STRICTER[op]
            elif said_strict is False and op in _LOOSER:
                op = raw_op = _LOOSER[op]
            if c.get("aggregation") == "share" and on in {s.rpartition(".")[2] for s in c["sources"]} and op == "=" and value in ("1", "1.0", "true"):
                continue                                        # "share that defaulted" is the share's own definition (fraction equal to 1)
            table = (b.get("condition_column") or "").rpartition(".")[2] and (b.get("condition_column") or "").rpartition(".")[0]
            base = plan.get("unit_table") if plan.get("grain") in ("history_record", "group") else "hc.application"
            if (not table or table == base) and _in_population(on, raw_op, value, plan):
                continue                                        # stated once for the whole dataset, in the population
            found = any(f.get("column", "").rpartition(".")[2] == on and _SAME_OP.get(f.get("op")) == op and _filter_states(f, value)
                        for f in c.get("filters") or [])
            if not found:                                       # the stated condition is compared, never displayed: the user's own quoted words stand beside this note
                same = any(f.get("column", "").rpartition(".")[2] == on and _filter_states({**f, "op": "="}, value) and f.get("op") in (">", ">=", "<", "<=") for f in c.get("filters") or [])
                out.append(f"you stated which records count; {c['name']} does not apply that condition" if not (same and said_strict is not None) else
                           f"you said the value {value} {'does not count' if said_strict else 'counts'}; {c['name']} " + ("includes" if said_strict else "excludes") + f" {value} itself")
    return out


# ------------------------------------------------------------------ M24 (B3): what is established, and what is only the checker's judgement
_NUMBER = re.compile(r"(?<![\w.])[-+]?\d+(?:\.\d+)?(?!\w|\.\d)")           # M25: a number that ends a sentence ("... above 1000.") is still the number
_DISTINCT_WORDS = re.compile(r"\b(?:different|distinct|unique|separate)\b", re.I)


def stated_in(value: str, quote: str, field: str = "") -> bool:
    """Whether the user's quoted words contain the bound value itself (M24, correcting the U02 malformed bindings: a value the checker attributes to the
    user but the user never wrote establishes nothing). Numbers are compared as written (sign aside: "90 days before" is stored as -90); text as a whole
    word, ignoring case; "distinct" needs a word that asks for different values."""
    v = (value or "").strip()
    if field == "distinct":
        return v.lower() in ("yes", "true", "1") and bool(_DISTINCT_WORDS.search(quote or ""))
    if not v:
        return False
    if re.fullmatch(r"[-+]?\d+(?:\.\d+)?", v):
        return v.lstrip("+-") in {n.lstrip("+-") for n in _NUMBER.findall(quote or "")}
    return re.search(r"(?<!\w)" + re.escape(v) + r"(?!\w)", quote or "", re.I) is not None


def _anywhere(b: dict, plan: dict) -> bool:
    """Whether the plan states EXACTLY this condition somewhere other than where the checker tied it: the same period, the same conversion constant, counting
    different values, or the same record condition (column, operator, value) in another column's filters or as a top-level restriction of the population.
    Only then is the contradiction a question of WHICH column the user meant (the checker's reading). A different operator, a value inside an OR, NOT or
    subquery, or a different literal is not the same condition: the contradiction stays established (M23-Q2, M23-R1-Q2 and M23-R2-Q2 hold)."""
    field, value = b.get("field"), (b.get("value") or "").strip()
    cols = plan.get("columns", [])
    if field == "window_days":
        want = _whole(value)
        return want is not None and any((c.get("window") or {}).get("last") == want or
                                        ((p := period_of(c)) not in (None, INEXACT) and p[0] == -want and p[1] in (None, -1, 0)) for c in cols)
    if field == "distinct":
        return any(c.get("aggregation") == "count_distinct" for c in cols)
    if field == "divide_by":
        try:
            want = Decimal(value)
        except InvalidOperation:
            return False
        return any(c.get("divide_by") is not None and Decimal(str(c["divide_by"])) == want for c in cols)
    if field == "record_condition":
        on, op = (b.get("condition_column") or "").rpartition(".")[2], _SAME_OP.get(b.get("op") or "")
        if not on or not op or not _plain_value(value):
            return False
        if any(f.get("column", "").rpartition(".")[2] == on and _SAME_OP.get(f.get("op")) == op and _filter_states(f, value) for c in cols for f in c.get("filters") or []):
            return True
        return _in_population(on, b.get("op") or "", value, plan)
    return False


def bind_findings(binds: list[dict], plan: dict, quote: str, pool: dict[str, set] | None = None) -> tuple[list[str], list[str]]:
    """(established, to confirm) from the typed binds of one requirement. A bind whose value is not in the user's quoted words is ignored. A contradiction is
    ESTABLISHED only when the plan states the user's value nowhere: then the plan certainly does not do what the user said. When the value is in the plan
    but not where the checker tied it (another column, another operator), which column the user meant is the checker's reading: shown to confirm.

    M25 (P1): two period values for ONE column are the two ends of one interval (never two trailing windows), compared exactly with the column's interval; `pool` carries
    the period values of every active requirement for each column (the user may state the ends in separate sentences)."""
    established, doubts = [], []
    cols = {c["name"]: c for c in plan.get("columns", [])}
    ends: dict[str, set] = {}
    for b in binds or []:
        if not stated_in(b.get("value", ""), quote, b.get("field", "")):
            continue
        if b.get("field") == "window_days" and (v := _dec(b.get("value", ""))) is not None:
            col = (b.get("column") or "").strip()
            if col in cols and len({abs(v)} | (pool or {}).get(col, set())) >= 2:
                ends.setdefault(col, set()).add(abs(v))
                continue                                                # judged below, with the other end
        found = contradictions([b], plan, quote)
        if not found:
            continue
        (doubts if _anywhere(b, plan) else established).extend(found)
    for col, mine in ends.items():
        named = {(b.get("condition_column") or "").rpartition(".")[2] for b in binds or [] if b.get("field") == "window_days" and (b.get("column") or "").strip() == col}
        e, d = interval_findings(mine | (pool or {}).get(col, set()), quote, cols[col], {x for x in named if x.startswith(_TIME)})
        established += e
        doubts += d
    return established, doubts


# What one row of the dataset is, when the user says it in so many words (M24, U01: an applicant-level request was planned as one row per earlier
# application). Only explicit row phrasing counts: "for each applicant" alone can introduce a list of records.
_ROW_WORDS = [
    (re.compile(r"\b(?:one|a|each|single)\s+row\s+(?:per|for\s+(?:each|every|one))\s+(?:applicant|customer|client|borrower)\b|\bapplicant[-\s]level\b"
                r"|\bone\s+(?:value|record|line)\s+per\s+(?:applicant|customer|client|borrower)\b", re.I), "applicant", ("hc.application",)),
    (re.compile(r"\b(?:one|a|each|single)\s+row\s+(?:per|for\s+(?:each|every))\s+(?:previous|earlier|prior|past)\s+(?:loan\s+)?application\b", re.I),
     "history_record", ("hc.previous_application",)),
    (re.compile(r"\b(?:one|a|each|single)\s+row\s+(?:per|for\s+(?:each|every))\s+(?:bureau\s+|external\s+)?credit(?:\s+record)?\b(?!\s*card)", re.I),
     "history_record", ("hc.bureau", "hc.bureau_credit_history")),
]


def grain_wanted(said: dict[int, str]) -> tuple[int, str, str, tuple] | None:
    """(message, the words, grain, tables) of the LAST explicit statement of what one row is, or None."""
    found = None
    for i, text in sorted(said.items()):
        for rx, grain, tables in _ROW_WORDS:
            for m in rx.finditer(text):
                if not asked_as_question(m.group(0), text) and (found is None or (i, m.start()) >= (found[0], found[4])):
                    found = (i, m.group(0), grain, tables, m.start())
    return found[:4] if found else None


def _grain_item(out: dict, said: dict[int, str], plan: dict, els: dict) -> None:
    """The row requirement, decided by code from the user's own words (added to the list if the checker did not list it)."""
    want = grain_wanted(said)
    if not want:
        return
    at, words, grain, tables = want
    r = next((r for r in out.values() if r["state"] == "active" and r["message"] == at and f" {_plain(words)} " in f" {_plain(r['quote'])} "), None)
    if r is None:
        rid = f"r{1 + max((int(i[1:]) for i in out), default=0)}"
        r = out[rid] = {"id": rid, "quote": words, "message": at, "kind": "rows", "mandatory": True, "state": "active", "ended_by": ""}
    ok = plan.get("grain") == grain and (grain == "applicant" or plan.get("unit_table") in tables)
    unit = "applicant" if plan.get("grain") == "applicant" else f"record of {plan.get('unit_table')}" if plan.get("grain") == "history_record" else "group"
    r.update(verdict="implemented" if ok else "not_implemented", elements=["rows"] if ok else [], basis={"rows": els["rows"]} if ok else {},
             plan_does=("in the plan: " + els["rows"].rstrip(".")) if ok else f'you asked for "{words}"; the plan has one row per {unit}', source="code")


def _exclusion_verdict(r: dict, plan: dict) -> tuple[str, str] | None:
    """V1.2 (A): a requirement whose words ARE a leave-out statement that code bound to a catalog column is settled by the plan, not by the checker's mapping. Satisfied: the
    plan does not deliver the column; violated: it does. Unbound statements are left to the checker (and blocked by their contract item)."""
    q = _plain(r.get("quote", ""))
    for e in ((plan.get("output") or {}).get("excluded") or []):
        if e.get("status") == "bound" and e.get("referent") not in (None, "outcome", "key") and _plain(e.get("quote", "")) and _plain(e["quote"]) in q:
            return (("implemented", f"verified: the plan delivers nothing built from `{e['referent']}`") if G.exclusion_state(e, plan) == "satisfied"
                    else ("not_implemented", f"the plan still delivers a column built from `{e['referent']}`"))
    return None


def _contract_items(out: dict, plan: dict, said: dict[int, str]) -> None:
    """M26-F: what the plan's OUTPUT CONTRACT leaves open or contradicts, as mandatory requirement items decided by code (never by the checker): a delivered-or-not decision the
    analyst has not taken, an output field the user asked for that no column provides, and an exclusion the plan does not honour. They block the build like any established gap
    and are resolved in the contract (one decision each), by editing the plan, or by accepting the plan without them."""
    o = plan.get("output") or {}
    found: list[tuple[str, str]] = []
    for n in o.get("pending", []):
        found.append((f"output column {n}", "this column rests on words you did not write: deliver it or leave it out in the output contract"))
    for q in o.get("unmet", []):
        found.append((q, "you asked for this as an output field and no column of the plan provides it: add the column, or accept the plan without it"))
    for e in o.get("excluded", []):
        st = G.exclusion_state(e, plan)
        if st == "violated" and e.get("referent") == "outcome":
            found.append((e["quote"], f"you asked to leave out the outcome; the plan still has the outcome column {plan['target']} (set the outcome to none and the approach to descriptive, and remove any restriction to applicants with a known outcome, or confirm you want it)"))
        elif st == "violated" and e.get("referent") == "key":
            found.append((e["quote"], "the row key is always included, because every row of the dataset is checked against the source by it: it cannot be left out (accept the plan without this, or ask for a summary instead)"))
        elif st == "violated":
            found.append((e["quote"], f"you asked to leave out `{e['referent']}`; the plan still delivers a column built from it (remove that column, or confirm you want it)"))
        elif st in ("unresolved", "ambiguous"):       # V1.2: a material request that could not be tied to a column is never dropped silently
            cand = (" It could be " + ", ".join(f"`{c}`" for c in e.get("candidates", [])) + ".") if e.get("candidates") else ""
            found.append((e["quote"], "I could not tie this to one column of the data, so I cannot show that it is honoured." + cand + " Tell me which column you mean, or confirm that nothing needs leaving out"))
    for i, (quote, note) in enumerate(found, 1):
        rid = f"c{i}"
        out[rid] = {"id": rid, "quote": quote, "message": max(said, default=0), "kind": "contract", "mandatory": True, "state": "active", "ended_by": "", "verdict": "not_implemented",
                    "plan_does": note, "elements": [], "basis": {}, "source": "code", "binds": [], "judged": {"verdict": "not_implemented", "plan_does": note, "elements": [], "source": "code"}}


def assumed(plan: dict, items: list[dict]) -> list[str]:
    """Consequential parameters of the plan's columns that no active requirement states (model-proposed): shown where the user confirms the computation."""
    if not binding():
        return []
    bound: dict[str, set] = {}
    for r in items:
        if r["state"] == "active":
            for b in r.get("binds") or []:
                bound.setdefault(b.get("column", ""), set()).add(b.get("field"))
    out = []
    for c in plan.get("columns", []):
        got, parts = bound.get(c["name"], set()), []
        history = any(not s.startswith("hc.application.") for s in c["sources"]) and plan.get("grain") == "applicant"
        if history and c.get("aggregation") not in (None, "none", "other"):
            if "window_days" not in got:
                w = c.get("window")
                parts.append(f"period: the last {w['last']} {_unit(c)} by {w['column'].rpartition('.')[2]}" if w else "period: all history on file")
            if "record_condition" not in got:
                parts.append("records: " + ("; ".join(f"{f['column'].rpartition('.')[2]} {f['op']} {', '.join(map(str, f.get('values', [])))}".strip() for f in c["filters"])
                                            if c.get("filters") else "every record, no condition"))
            if c.get("aggregation") in ("count", "count_distinct") and "distinct" not in got:
                parts.append("counting: " + ("different values" if c["aggregation"] == "count_distinct" else "every record"))
        if c.get("divide_by") and "divide_by" not in got:
            parts.append(f"divided by {c['divide_by']}")
        if parts:
            out.append(f"{c['name']}: " + "; ".join(parts))
    return out


# ------------------------------------------------------------------ M25 (P0): the exact analytical output contract
# What the dataset's columns are, said once. Four kinds of field exist: (1) fields the user REQUESTED, (2) fields that define the row (the key, a grouped summary's
# group-by columns) and the plan's target, which the system adds whatever the plan lists (consultant.projection), (3) internal identifiers (the applicant a record belongs
# to, added for convenience when the user did not say which fields they want), (4) the model's own additions (a column that only filters, a payload nobody asked for).
# Only (1) and (2) are the user's projection when the user LISTS the fields they want. Code decides from the checker's own requirement list (kind column or rule,
# mapped to plan columns): no further model call, and no content rules about what a column may be.
_OPEN = re.compile(
    r"\b(?:any|all|other|more|further|additional|extra|useful|relevant|helpful|interesting|suitable|appropriate)\s+(?:\w+\s+){0,2}?"
    r"(?:columns?|features?|variables?|fields?|measures?|figures?|indicators?|attributes?)\b"
    r"|\b(?:etc|et\s+cetera|and\s+so\s+on|and\s+the\s+like|whatever|as\s+you\s+see\s+fit|you\s+(?:think|suggest|recommend|decide|choose|pick|consider)|your\s+(?:choice|judg\w+|recommendation)|"
    r"surprise\s+me|everything)\b", re.I)
_ORDERED = re.compile(r"\bin\s+(?:this|that|the\s+following|the\s+same|the\s+given|exactly\s+this)\s+order\b|\bin\s+the\s+order\b|\bcolumns?\s+in\s+order\b", re.I)


def _system_names(plan: dict) -> set[str]:
    """Plan columns that are not a choice to make: a grouped summary's group-by columns, and the target."""
    out = set(plan.get("group_by") or [])
    if plan.get("target"):
        out.add(plan["target"].rpartition(".")[2])
    return out


def requested_outputs(items: list[dict], said: dict[int, str], plan: dict) -> dict:
    """What the user asked the dataset to contain, as the checker's requirements map onto the plan's columns.

    mode "exact": the user LISTED fields: at least one active column or rule requirement names plan columns, every such requirement is mapped, and the words do not
    leave the choice to the consultant ("and any other useful features"). The dataset is then those fields (plus the row key and the target).
    mode "open": anything else. The consultant's columns stand, as shown in the plan the user confirms (nothing is removed).
    `unrequested`: the plan's columns no requirement asks for (key, group-by columns and target excluded). `undecided`: a column requirement is not mapped to plan
    columns, so which columns it means is not established and nothing may be removed."""
    names = [c["name"] for c in plan.get("columns", [])]
    protected = _system_names(plan)
    asked: dict[str, tuple[int, int]] = {}
    undecided, open_ = False, False
    for r in items:
        if r["state"] != "active" or r["kind"] not in ("column", "rule"):
            continue
        if _LEAVES_OUT.search(r["quote"]) and not _KEEPS.search(r["quote"]):
            continue                                                        # "leave X out" asks for no column
        named = [e for e in r.get("elements") or [] if e.startswith("column:") or e == "outcome"]
        cols = [e.partition(":")[2] for e in named if e.partition(":")[2] in names]
        if r["status"] not in ("resolved", "to_confirm") or not named:
            undecided = True
            continue
        if not cols:
            continue                                                        # asks only for the row key or the outcome, which the system always adds: no plan column is requested by it
        text = said.get(r["message"], "")
        open_ = open_ or bool(_OPEN.search(text))
        at = (r["message"], max(text.lower().find(r["quote"].lower()), 0))
        for n in cols:
            asked[n] = min(asked.get(n, at), at)
    exact = bool(asked) and not undecided and not open_
    wanted_order = bool(exact and any(_ORDERED.search(said.get(m, "")) for m, _ in asked.values()))
    return {"mode": "exact" if exact else "open", "requested": [n for n in names if n in asked], "unrequested": [n for n in names if n not in asked and n not in protected],
            "undecided": undecided, "open_ended": open_, "ordered": wanted_order,
            "order": [n for n, _ in sorted(asked.items(), key=lambda kv: kv[1])] if wanted_order else []}


_GENERIC = {"amt", "total", "number", "num", "count", "cnt", "the", "value", "values", "days", "day", "months", "month", "flag", "name", "type", "code", "from", "with", "and",
            "for", "per", "each", "sum", "mean", "avg", "max", "min", "sk", "id"}


def mentioned(c: dict, said: dict[int, str]) -> bool:
    """Whether the user's own words may refer to this plan column: a significant word of its name or of its source columns' names ("amt_income_total" -> income) occurs in
    anything they typed. The checker may under-list what the user asked for; a column the words may refer to is therefore never removed on the checker's silence alone."""
    toks = {t for text in [c["name"], *(x.rpartition(".")[2] for x in c.get("sources", []))] for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) >= 3 and t not in _GENERIC}
    words = set(re.findall(r"[a-z0-9]+", " ".join(said.values()).lower()))
    return any(t in words or t.rstrip("s") in words or t + "s" in words for t in toks)


def filter_only(c: dict, plan: dict) -> bool:
    """Whether the column is a plain copy of a source column that the plan uses as a condition (in the population filter or in another column's filters): there for
    filtering, not as a figure. Structural evidence; the user's words mentioning it as a condition do not make it a requested output."""
    if c.get("aggregation") not in (None, "none") or c.get("combine") not in (None, "none") or c.get("divide_by") not in (None, "", 0):
        return False
    used = (plan.get("population_filter") or "").lower() + " " + " ".join(f.get("column", "").lower() for o in plan.get("columns", []) if o is not c for f in o.get("filters") or [])
    return any(re.search(r"(?<![a-z0-9_])" + re.escape(x.rpartition(".")[2].lower()) + r"(?![a-z0-9_])", used) for x in c.get("sources", []))


def _derived(c: dict) -> bool:
    return c.get("aggregation") not in (None, "none", "other") or c.get("combine") not in (None, "none") or bool(c.get("divide_by")) or c.get("rounding") not in (None, "none")


def support_only(c: dict, plan: dict, requested: list[str]) -> str:
    """Why this column is there to SUPPORT another field and not as one of its own, or "" when it is not provably so: it filters (filter_only), or it is a plain copy of a
    source that a requested, derived column (a combination, conversion, rounding or aggregate) is computed from, so the words that name it name the operand of what was
    asked for. The user's words mentioning it do not make it a requested output in either case."""
    if filter_only(c, plan):
        return "only used to filter rows"
    if c.get("aggregation") in (None, "none") and not _derived(c):
        mine = {x for x in c.get("sources", [])}
        if any(o["name"] in requested and o is not c and _derived(o) and mine & set(o.get("sources", [])) for o in plan.get("columns", [])):
            return "only an input of a column you asked for"
    return ""


# ------------------------------------------------------------------ M25 (P1): typed intervals, and strict versus inclusive words
class Interval:
    """A period on ONE time column, kept exactly: lower and upper bound as Decimals (None = unbounded), whether each end counts, the unit (days or months) and the
    reference (every time in this data is an offset from the application it belongs to, negative for the past). Nothing here goes through a float."""

    def __init__(self, field: str, low, low_incl: bool, high, high_incl: bool):
        self.field, self.low, self.low_incl, self.high, self.high_incl = field, low, low_incl, high, high_incl
        self.unit = "months" if field.startswith("months") else "days"

    def __repr__(self):
        return f"Interval({self.field}, {'[' if self.low_incl else '('}{self.low}, {self.high}{']' if self.high_incl else ')'})"

    def two_sided(self) -> bool:
        return self.low is not None and self.high is not None

    def ends(self) -> set:
        """The magnitudes of the bounds: what a person says ("between 12 and 6 months before the application") is the distance back, whatever the stored sign."""
        return {abs(x) for x in (self.low, self.high) if x is not None}


def _dec(v) -> Decimal | None:
    try:
        d = Decimal(str(v).strip())
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def interval_of(c: dict) -> Interval | None:
    """The column's period as an exact Interval: its window (the last N units, the application's own record included or not as the window says), or comparisons on
    ONE time column in its filters (days_* / months_*). None when it has no period, uses several time columns, or a bound is not a number."""
    w = c.get("window")
    if w:
        n = _dec(w["last"])
        return Interval(w["column"].rpartition(".")[2], -n, True, Decimal(0) if w.get("include_application") else Decimal(-1), True) if n is not None else None
    low = high = None
    low_i = high_i = True
    field = None
    for f in c.get("filters") or []:
        name = f.get("column", "").rpartition(".")[2]
        if not name.startswith(_TIME) or f.get("op") not in (">=", ">", "<=", "<") or len(f.get("values") or []) != 1:
            continue
        if field and name != field:
            return None
        field, v = name, _dec(f["values"][0])
        if v is None:
            return None
        if f["op"] in (">", ">="):                                          # M26-F: PostgreSQL applies EVERY conjunct, so the period is their intersection (never the last one written)
            if low is None or v > low or (v == low and f["op"] == ">"):
                low, low_i = v, f["op"] == ">="
        elif high is None or v < high or (v == high and f["op"] == "<"):
            high, high_i = v, f["op"] == "<="
    return Interval(field, low, low_i, high, high_i) if field else None


_STRICT_BEFORE = re.compile(r"(?:more|less|fewer|greater|higher|lower|older|younger|longer|shorter|earlier|later)\s+than\s*$|\b(?:over|under|above|below|after|before|exceeding|beyond)\s*$"
                            r"|\bstrictly\s+(?:\w+\s+){0,2}$|\bnot\s+(?:including|counting)\s*$", re.I)
_INCLUSIVE_BEFORE = re.compile(r"\bat\s+(?:least|most)\s*$|\bno\s+(?:more|less|fewer|greater|later|earlier)\s+than\s*$|\bup\s+to(?:\s+and\s+including)?\s*$|\b(?:from|since|through|until|till)\s*$"
                               r"|\bon\s+or\s+(?:before|after)\s*$|\bnot\s+(?:before|after)\s*$|\b(?:minimum|maximum)(?:\s+of)?\s*$|\bat\s+or\s+(?:above|below|over|under)\s*$", re.I)
_INCLUSIVE_AFTER = re.compile(r"^\s*(?:\w+\s+){0,2}?(?:or\s+(?:more|less|fewer|higher|lower|greater|earlier|later|older|younger|longer|shorter|above|below)|and\s+(?:above|below|over|under|up)|inclusive(?:ly)?)\b", re.I)
_STRICT_AFTER = re.compile(r"^\s*(?:\w+\s+){0,2}?(?:exclusive(?:ly)?|not\s+included|excluded)\b", re.I)


def strictness_of(quote: str, value: str) -> bool | None:
    """From the user's own words next to the value: True when they state a STRICT comparison ("more than 30", "after 2020-01-01", "under 5"), False when the end
    counts ("at least 3", "up to 10", "from 12", "30 or more", "inclusive"), None when the words do not say or say both. Direction is not read, only whether the
    value itself is included, which does not depend on the sign convention of the stored column."""
    q = quote or ""
    v = (value or "").strip().lstrip("+-")
    if not v:
        return None
    verdicts = set()
    for m in re.finditer(r"(?<![\w.])[-+]?" + re.escape(v) + r"(?![\w]|\.\d)", q):
        before, after = q[:m.start()], q[m.end():]
        side = []                                                       # one reading from the words before the value and one from the words after it; the more specific
        for inc, strict, text in ((_INCLUSIVE_BEFORE, _STRICT_BEFORE, before), (_INCLUSIVE_AFTER, _STRICT_AFTER, after)):       # phrase wins at each place ("no more than")
            side.append(False if inc.search(text) else True if strict.search(text) else None)
        verdicts |= {v for v in side if v is not None}
    return verdicts.pop() if len(verdicts) == 1 else None


_INCL_WORDS = re.compile(r"\binclusive(?:ly)?\b|\binclud(?:es|ing)\s+(?:both|the)\s+(?:two\s+)?(?:end|bound|edge)s?\b|\bboth\s+(?:end\s*points?|ends|bounds)\s+(?:count|included)\b", re.I)
_EXCL_WORDS = re.compile(r"\bexclusive(?:ly)?\b|\bnot\s+including\b|\bexcluding\s+(?:both|the)\s+(?:two\s+)?(?:end|bound|edge)s?\b|\bstrictly\s+between\b"
                         r"|\b(?:both\s+)?(?:end\s*points?|ends|bounds)\s+(?:are\s+)?(?:excluded|not\s+(?:included|counted)|do\s+not\s+count|don'?t\s+count)\b", re.I)


def interval_words(quote: str) -> bool | None:
    """True when the user says both ends count, False when they say neither does, None when they say nothing (or both)."""
    inc, exc = bool(_INCL_WORDS.search(quote or "")), bool(_EXCL_WORDS.search(quote or ""))
    return True if inc and not exc else False if exc and not inc else None


def interval_findings(want: set, quote: str, c: dict, fields: set | None = None) -> tuple[list[str], list[str]]:
    """(established, to confirm) when the user gave TWO values for a period of one column: they are its two ends, never two trailing windows. Compared exactly (Decimal)
    with the column's interval. Established: the plan bounds only one side, or a bound is another number, or the user said how the ends count and the plan differs.
    To confirm: the user did not say how the ends count and the plan excludes one."""
    iv = interval_of(c)
    name = c["name"]
    ends = sorted(want)
    said = f"{ends[0]} and {ends[-1]} {iv.unit if iv else _unit(c)}"
    if iv is None:
        return [f"you gave the period {said}; {name} has no period on one time column"], []
    if not iv.two_sided():
        return [f"you gave both ends of a period ({said}); {name} bounds only one side of it"], []
    if iv.ends() != want:
        have = sorted(iv.ends())
        return [f"you gave the period {said}; {name} uses {have[0]} and {have[-1]} {iv.unit}"], []
    if fields and (other := sorted(f for f in fields if f != iv.field)):         # M26-F: the time column the user's period is about is part of what was said
        return [f"you gave the period {said} on {other[0]}; {name} uses {iv.field}"], []
    claims = [k for k in T.read(quote) if k.kind == "between" and set(k.ends) == want]
    if len(claims) == 1:                                                         # M26-F: whether EACH end counts, read per end (never one verdict for the pair)
        est, _ = T.compare(claims[0], iv, name)
        if est:
            return est, []
        far, near = claims[0].incl
        unsaid = [label for said_, have, label in ((far, iv.low_incl, "farther"), (near, iv.high_incl, "nearer")) if said_ is None and not have]
        if far is not None or near is not None:
            return [], ([f"you did not say whether the {unsaid[0]} end of the period {said} counts; {name} excludes it"] if unsaid else [])
    words = interval_words(quote)
    if words is True and not (iv.low_incl and iv.high_incl):
        return [f"you said both ends count; {name} excludes one end of its period"], []
    if words is False and (iv.low_incl or iv.high_incl):
        return [f"you said the ends do not count; {name} includes one end of its period"], []
    if words is None and not (iv.low_incl and iv.high_incl):
        return [], [f"you did not say whether the ends of the period {said} count; {name} excludes one end of it"]
    return [], []


_ONE_PER_COLUMN = ("window_days", "divide_by", "distinct")          # a column has one period, one conversion constant, one way of counting: the user's LATEST words about it stand


def _latest(out: dict, plan: dict | None = None) -> dict:
    """{(column, field): the number of the latest message of an active requirement that states it}. The user's later words about a period replace their earlier words about
    it, except where the plan's own interval IS the two ends stated one after the other ("from 365 days before ...", then "to 180 days before it"): then nothing is replaced."""
    at: dict = {}
    values: dict = {}
    for r in out.values():
        if r["state"] == "active":
            for b in r.get("binds") or []:
                if b.get("field") in _ONE_PER_COLUMN and stated_in(b.get("value", ""), r.get("quote", ""), b.get("field", "")):
                    k = ((b.get("column") or "").strip(), b["field"])
                    at[k] = max(at.get(k, -1), r["message"])
                    if (v := _dec(b.get("value", ""))) is not None:
                        values.setdefault(k, set()).add(abs(v))
    cols = {c["name"]: c for c in (plan or {}).get("columns", [])}
    for (name, field), vals in values.items():
        if field == "window_days" and name in cols and (iv := interval_of(cols[name])) is not None and iv.two_sided() and vals == iv.ends():
            at[(name, field)] = -1
    return at


def current_binds(r: dict, out: dict, plan: dict | None = None) -> list[dict]:
    """The requirement's binds, without those an active requirement from a LATER message replaces for the same column and field (M25, P1: a clarification updates the
    requirement; the words it replaces stop deciding anything)."""
    at = _latest(out, plan)
    return [b for b in r.get("binds") or [] if b.get("field") not in _ONE_PER_COLUMN or r["message"] >= at.get(((b.get("column") or "").strip(), b["field"]), -1)]


def period_pool(out: dict, plan: dict | None = None) -> dict[str, set]:
    """{column: the period values (magnitudes) the user's latest words give for it, over every active requirement}."""
    pool: dict[str, set] = {}
    for r in out.values():
        if r["state"] != "active":
            continue
        for b in current_binds(r, out, plan):
            if b.get("field") == "window_days" and stated_in(b.get("value", ""), r.get("quote", ""), "window_days") and (v := _dec(b.get("value", ""))) is not None:
                pool.setdefault((b.get("column") or "").strip(), set()).add(abs(v))
    return pool


def reconcile(known: list[dict], proposed: list[dict], said: dict[int, str], plan: dict, proj: list[dict] | None = None) -> list[dict]:
    """The new list from the earlier one and the checker's proposal. Deterministic; see the module docstring for the rules."""
    els = elements(plan, proj)
    out = {r["id"]: dict(r) for r in known if r.get("kind") != "contract"}           # M26-F: contract items are re-derived from the plan's output contract every time
    examined: set[str] = set()
    next_n = 1 + max((int(i[1:]) for i in out), default=0)
    for p in proposed:
        rid = p["id"] if p["id"] in out else None
        if rid is None:
            at = find_quote(p["quote"], said, p["message"])
            if at is None:
                continue                                                    # words the user never wrote
            if is_conversational(p["quote"], said[at]):
                continue                                                    # a question or an explanation: answered in the conversation, not a requirement of the dataset
            rid = next((i for i, r in out.items() if r["message"] == at and _plain(r["quote"]) == _plain(p["quote"])), None)
            if rid is None:
                rid, next_n = f"r{next_n}", next_n + 1
                kind = refine_kind(p["quote"], p["kind"])
                out[rid] = {"id": rid, "quote": p["quote"].strip().strip('"'), "message": at, "kind": kind,
                            "mandatory": bool(p["mandatory"]) and kind != "goal" and not asked_as_question(p["quote"], said[at]), "state": "active", "ended_by": ""}
        r = out[rid]
        examined.add(rid)
        if p["state"] != "active" and r["state"] == "active":
            later = {i: t for i, t in said.items() if i > r["message"]}
            if p["ended_by"].strip() and find_quote(p["ended_by"], later) is not None:
                r["state"], r["ended_by"] = p["state"], p["ended_by"].strip().strip('"')
        verdict, note = p["verdict"], p["plan_does"].strip()
        named = [e.strip() for e in p["elements"]]
        if r["kind"] == "who":
            named = ["who" if e == "outcome" else e for e in named]        # who is included is met by the population, not by an outcome column
        mapped = [e for e in named if e in els]
        source = "checker"
        conditions_on_records = any(b.get("field") == "record_condition" for b in (p.get("binds") or []) + (r.get("binds") or []))
        settled = _exclusion_verdict(r, plan) or (_verdict_for_words(r, named, els, plan, proj) if r["kind"] != "goal" and not conditions_on_records else None)     # "excluding Closed credits" selects records; it does not drop a column
        if r["kind"] == "goal":
            verdict, note, mapped, source = "implemented", "a goal for the analysis, not something the dataset must contain", [], "code"
        elif settled:
            verdict, note = settled
            mapped, source = ([e for e in named if e in els] if verdict != "implemented" else []), "code"
        elif verdict == "implemented":
            missing = [e for e in named if e not in els]
            if r["kind"] == "outcome" and "outcome" not in els:
                verdict, note, source = "not_implemented", "the plan has no outcome column", "code"       # code read the words as asking for the outcome column
            elif not mapped or missing:
                verdict, note = "to_confirm", f"the automatic check named no part of the plan that does this{' (it named ' + ', '.join(missing) + ', which the plan does not have)' if missing else ''}: please check"
        elif verdict in ("not_implemented", "conflicting", "unsupported"):
            # M24 (B3): the checker's own judgement that something is missing, conflicts or cannot be done is not established: shown to confirm, never blocking
            missing = [e for e in named if e not in els]
            note = {"not_implemented": "the automatic check thinks the plan does not do this" + (f" (it found no {', '.join(m.partition(':')[2] or m for m in missing)})" if missing else
                                                                                                   f" ({', '.join(e.partition(':')[2] or e for e in mapped)})" if mapped else ""),
                    "conflicting": "the automatic check thinks this conflicts with another request",
                    "unsupported": "the automatic check thinks this data cannot do this"}[verdict] + ": please check"
            verdict = "to_confirm"
        said_as = worded(P.shown(plan), proj)
        if note == p["plan_does"].strip():                    # the model's own explanation is never shown: what the plan does is written here, from the plan's own parts
            note = ("in the plan: " + "; ".join(said_as.get(e, "").rstrip(".") for e in mapped)) if verdict == "implemented" and mapped else \
                {"implemented": "as the plan stands", "not_implemented": "the plan does not do this yet", "to_confirm": "the automatic check could not confirm this: please check"}[verdict]
        if p.get("binds"):
            seen = {(b.get("column"), b.get("field"), b.get("condition_column"), b.get("op"), b.get("value")) for b in r.get("binds", [])}
            r["binds"] = r.get("binds", []) + [dict(b) for b in p["binds"] if (b.get("column"), b.get("field"), b.get("condition_column"), b.get("op"), b.get("value")) not in seen]
        was = r.get("basis", {}) if r.get("verdict") == "implemented" else {}
        if verdict == "to_confirm" and not mapped and was and not any(e in els for e in was):
            verdict, note, source = "not_implemented", "the part of the plan that did this was removed: " + ", ".join(e.partition(":")[2] or e for e in was), "code"
        r.update(judged={"verdict": verdict, "plan_does": note, "elements": mapped, "source": source}, basis={e: els[e] for e in mapped},
                 basis_sig={e: element_signature(plan, e) for e in mapped} if verdict == "implemented" else {})
    pool = period_pool(out, plan)
    for rid, r in out.items():
        j = dict(r.get("judged") or {"verdict": r.get("verdict") or "to_confirm", "plan_does": r.get("plan_does") or "", "elements": r.get("elements", []),
                                       "source": r.get("source", "checker")})
        lost = signature_changes(r, plan) if rid not in examined and j["verdict"] == "implemented" else []
        if rid not in examined and j["verdict"] == "implemented" and (lost or any(els.get(e) != text for e, text in r.get("basis", {}).items())):
            gone = [e for e in r["basis"] if e not in els]
            _ = None                                        # V1.2.1 (D-4): a material part this requirement relied on changed (not merely its wording)
            if gone:
                j.update(verdict="not_implemented", plan_does="the part of the plan that did this was removed: " + ", ".join(e.partition(":")[2] or e for e in gone), source="code")
            elif lost:
                j.update(verdict="not_implemented", plan_does="a part of the plan this relied on changed (" + "; ".join(lost)[:260] + "): restore it, or accept the plan without this", source="code")
            else:
                j.update(verdict="to_confirm", plan_does="the part of the plan that did this was changed: please check", source="checker")
            # not stored: the requirement is judged afresh from its recorded basis each time, so restoring the plan restores the requirement (no stale downgrade or stale block)
        verdict, note, source = j["verdict"], j["plan_does"], j["source"]
        if r["state"] == "active" and (x := _exclusion_verdict(r, plan)):
            verdict, note, source = x[0], x[1], "code"                                            # V1.2 (A): a leave-out statement bound to a catalog column is judged by the plan alone
        revised = revised_columns(r, plan)                                                         # V1.2 (B): columns whose period a CONFIRMED revision superseded (and the plan still has it)
        if revised and verdict in ("implemented", "to_confirm") and j["source"] != "code":
            note = (note + "; " if note else "") + "revised by a confirmed decision: " + "; ".join(f"`{c}` {v}" for c, v in sorted(revised.items()))
        if r["state"] == "active" and verdict in ("implemented", "to_confirm"):
            established, doubts = bind_findings([b for b in current_binds(r, out, plan) if (b.get("column") or "").strip() not in revised and not (revised and not (b.get("column") or "").strip())], plan, r.get("quote", ""), pool)
            if not established:                                                                   # M26-F: what the user's own words say about the period, read independently of the checker's binds
                w_est, w_doubt = period_words([e for e in j["elements"] if e.partition(":")[2] not in revised], r.get("quote", ""), plan)
                established, doubts = w_est, doubts + [d for d in w_doubt if d not in doubts]
            if established:
                verdict, note, source = "not_implemented", "; ".join(established), "code"      # the user's stated value is nowhere in the plan, whatever the checker said
            elif doubts:
                verdict, note, source = "to_confirm", "; ".join(doubts) + " (the value you gave is elsewhere in the plan: please check it is where you meant)", "checker"
        if r["state"] == "active" and verdict in ("implemented", "to_confirm") and (rounding := rounding_gap({**r, "elements": j["elements"]}, plan)):
            verdict, note, source = rounding[0], rounding[1], "code"                                 # deterministic: the user's words ask for whole numbers
        r.update(verdict=verdict, plan_does=note, elements=j["elements"], source=source)
    _grain_item(out, said, plan, els)
    _contract_items(out, plan, said)
    for r in out.values():
        r["status"] = r["state"] if r["state"] != "active" else _STATUS[r.get("verdict", "not_implemented")]
    return sorted(out.values(), key=lambda r: int(r["id"][1:]))


# ------------------------------------------------------------------ V1.2.1 (D-4): what a satisfied requirement relied on, kept structurally
def _flt(f: dict) -> tuple:
    return (f.get("column"), f.get("op"), tuple(sorted(str(v) for v in (f.get("values") or []))))


def element_signature(plan: dict, element: str):
    """The material, typed content of the plan part that satisfies a requirement: for a column its sources, aggregation, empty-history rule, conversion, combination and every
    condition (column, operator, values) EXCEPT the conditions on its time column (a period is governed by the period checks and by confirmed revisions); for the population its
    filter and whether unknown outcomes are included; for the row its grain and table. Presentation (titles, wording) is not part of it."""
    if element.startswith("column:"):
        c = next((x for x in plan.get("columns", []) if x["name"] == element.partition(":")[2]), None)
        if c is None:
            return None
        return {"sources": sorted(c.get("sources") or []), "aggregation": c.get("aggregation"), "when_no_rows": c.get("when_no_rows"), "divide_by": c.get("divide_by"),
                "rounding": c.get("rounding"), "combine": c.get("combine"),
                "filters": sorted(_flt(f) for f in c.get("filters") or [] if not (f.get("column") or "").rpartition(".")[2].startswith(_TIME))}
    if element == "who":
        return {"population_filter": re.sub(r"\s+", " ", (plan.get("population_filter") or "").strip().lower()), "include_unknown_outcomes": plan.get("include_unknown_outcomes")}
    if element == "rows":
        return {"grain": plan.get("grain"), "unit_table": plan.get("unit_table")}
    if element == "outcome":
        return {"target": plan.get("target")}
    return None


def signature_changes(r: dict, plan: dict) -> list[str]:
    """What a requirement's satisfied parts relied on that the plan no longer has (empty when nothing material changed or nothing was recorded)."""
    out = []
    for e, old in (r.get("basis_sig") or {}).items():
        new = element_signature(plan, e)
        if new is None or old is None or new == old:
            continue
        for k in old:
            if old[k] != new.get(k):
                if k == "filters":
                    lost = [f for f in old[k] if f not in new[k]]
                    gained = [f for f in new[k] if f not in old[k]]
                    out.append(f"{e.partition(':')[2] or e}: " + ("condition removed: " + "; ".join(f"{f[0].rpartition('.')[2]} {f[1]} {', '.join(f[2])}" for f in lost) if lost else "") + (" condition added: " + "; ".join(f"{f[0].rpartition('.')[2]} {f[1]} {', '.join(f[2])}" for f in gained) if gained else ""))
                else:
                    out.append(f"{e.partition(':')[2] or e}: {k} changed from {old[k]} to {new.get(k)}")
    return out


# ------------------------------------------------------------------ V1.2 (B): versioned, scoped supersession of a stated period by a confirmed typed decision
def interval_key(iv: "Interval") -> list:
    return [iv.field, None if iv.low is None else str(iv.low), iv.low_incl, None if iv.high is None else str(iv.high), iv.high_incl]


def related_requirements(items: list[dict], column: str) -> list[dict]:
    """Active requirements that state a period for this plan column: they point to it (elements) or carry a period bind on it."""
    return [r for r in items if r["state"] == "active" and r.get("kind") != "contract" and (
        f"column:{column}" in (r.get("elements") or []) or any(b.get("field") == "window_days" and (b.get("column") or "").strip() == column for b in r.get("binds") or []))
        and (T.read(r.get("quote", "")) or any(b.get("field") == "window_days" for b in r.get("binds") or []))]


def revised_columns(r: dict, plan: dict) -> dict[str, str]:
    """{column: description} of this requirement's columns whose period a CONFIRMED revision superseded and whose current interval is still exactly the revised one. A
    revision whose interval the plan has since left no longer supersedes anything: the user's original words apply again."""
    out = {}
    cols = {c["name"]: c for c in plan.get("columns", [])}
    for v in r.get("revisions") or []:
        c = cols.get(v["column"])
        if v.get("status") == "confirmed" and c is not None and (iv := interval_of(c)) is not None and interval_key(iv) == v["revised_interval"]:
            out[v["column"]] = T.describe(iv)
    return out


def period_words(elements: list[str], quote: str, plan: dict) -> tuple[list[str], list[str]]:
    """M26-F: (established, doubts) from the period the user's quoted words state (temporal.read: a closed grammar; no opinion outside it) against the period of the ONE plan
    column the requirement points to. The checker's typed binds are its own reading of the words; a plan that repeats the checker's mistake agrees with them, so the words
    themselves are read here. Nothing is inferred when the words state several periods, the requirement points to several periods, or the column has none."""
    claims = T.read(quote)
    if len(claims) != 1:
        return [], []
    cols = {c["name"]: c for c in plan.get("columns", [])}
    mine = [cols[e.partition(":")[2]] for e in elements or [] if e.startswith("column:") and e.partition(":")[2] in cols]
    timed = [(c, iv) for c in mine if (iv := interval_of(c)) is not None]
    if len(timed) != 1:
        return [], []
    c, iv = timed[0]
    return T.compare(claims[0], iv, c["name"])


def open_mandatory(items: list[dict]) -> list[dict]:
    """The active, mandatory requirements the plan does not meet (established: a missing part, a contradiction with a value the user stated, a conflict or an
    impossibility). The checker's unconfirmed doubts (status to_confirm) do not block: `to_confirm` lists them for the user."""
    return [r for r in items if r["state"] == "active" and r["mandatory"] and r["status"] not in ("resolved", "to_confirm")]


def to_confirm(items: list[dict]) -> list[dict]:
    """Active requirements the checker doubted without an established reason: shown before approval for the user to confirm."""
    return [r for r in items if r["state"] == "active" and r["status"] == "to_confirm"]


def rounding_gap(r: dict, plan: dict) -> tuple[str, str] | None:
    """(verdict, what the plan does) when the user's words about rounding and the plan's rounding of the column they are about disagree; None otherwise.
    Deterministic. Modes: down (floor), nearest (halves up), none (keep decimals). "Round up" and truncation toward zero are not
    supported (the user is asked to revise; floor is never substituted for truncation), and words that do not say how
    to round ("rounded", "whole numbers") need the user to say which: both are open, never assumed."""
    said = rounding_wanted(r.get("quote", ""))
    if not said:
        return None
    want, words = said
    cols = {c["name"]: c for c in plan.get("columns", [])}
    named = [cols[e.partition(":")[2]] for e in (r.get("elements") or []) if e.startswith("column:") and e.partition(":")[2] in cols]
    targets = named or [c for c in cols.values() if c.get("divide_by") or c.get("rounding")]
    if not targets:
        return None
    names = ", ".join(c["name"] for c in targets)
    have = {c.get("rounding") or "none" for c in targets}
    if want == "up":
        return ("unsupported", f'you asked to "{words}"; rounding up is not computed by the reviewed operators (round down = floor, or nearest)')
    if want == "toward_zero":
        return ("unsupported", f'you asked to "{words}": truncation toward zero (-1.25 becomes -1) is not computed by the reviewed operators, and round down is '
                f'not the same for negative values (-1.25 becomes -2). Please revise the request for {names}: say "round down" if that is what you want (it equals '
                f'truncation when the values are never negative), "round to the nearest", or "keep the decimals"')
    if want == "unclear":
        return ("not_implemented", f'you asked for "{words}" without saying how to round {names}: say "round down" (floor: -1.25 becomes -2), "round to the '
                f'nearest" (halves up), or "keep the decimals". Truncation toward zero (-1.25 becomes -1) is not computed; for values that are never negative it '
                f'equals round down')
    if want != "none" and any(c.get("aggregation") not in ("none", "other") for c in targets):
        return ("unsupported", f'you asked for "{words}"; rounding an aggregated figure ({names}) is not computed by the reviewed operators')
    if have == {want}:
        return None
    shown = {"none": "is not rounded", "down": "is rounded down", "nearest": "is rounded to the nearest whole number"}
    need = {"none": "keep its decimals (rounding: none)", "down": "round down (rounding: down)", "nearest": "round to the nearest (rounding: nearest)"}[want]
    return ("not_implemented", f'you asked for "{words}"; {names} ' + " / ".join(shown[h] for h in sorted(have)) + f": it should {need}")


_SHOWN = {"resolved": "implemented", "unresolved": "**not implemented**", "conflicting": "**conflicts with another request**", "to_confirm": "**please confirm**",
          "unsupported": "**not possible with this data**"}


def summary(items: list[dict]) -> str:
    """"You requested -> implemented / unresolved", for the user."""
    active = [r for r in items if r["state"] == "active"]
    if not active:
        return ""
    return "**You requested → in the plan**\n" + "\n".join(
        f'- "{r["quote"]}"{"" if r["mandatory"] else " (optional)"} → {_SHOWN[r["status"]]}: {r["plan_does"]}' for r in active)


def for_sql(items: list[dict]) -> str:
    """The active requirements, verbatim, for the SQL engine: it should see what the user said, not only the plan's restatement of it.
    Requests the plan does not meet (accepted as left out, or optional) are named as such, so they are not improvised."""
    met = [r["quote"] for r in items if r["state"] == "active" and r["status"] == "resolved" and r.get("kind") != "contract"]
    not_met = [r["quote"] for r in items if r["state"] == "active" and r["status"] != "resolved" and r.get("kind") != "contract"]
    out = []
    if met:
        out.append("THE USER'S OWN WORDS (the specification above must satisfy each of these exactly):\n" + "\n".join(f'- "{q}"' for q in met))
    if not_met:
        out.append("The user also said the following, which is NOT part of this dataset; follow the specification and do not try to add it:\n"
                   + "\n".join(f'- "{q}"' for q in not_met))
    return "\n".join(out)


def with_sql_evidence(items: list[dict], lineage: dict[str, list[str]]) -> list[dict]:
    """For each requirement met by columns: which source columns the written SQL actually computes them from."""
    for r in items:
        cols = [e.split(":", 1)[1] for e in r.get("elements", []) if e.startswith("column:")]
        if cols and r["state"] == "active":
            r["sql_evidence"] = "; ".join(f"{c} is computed from {', '.join(lineage.get(c) or ['(not traced)'])}" for c in cols)
    return items
