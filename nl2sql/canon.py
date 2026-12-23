"""Canonical analytical intent (flag m15canon, OFF): ONE approval-bound representation of what the user asked.

Root cause addressed (see docs/ARCHITECTURE.md): the planner emitted four independent representations (contract,
semantic snapshot, written metrics/filters, typed constraints) that contradicted each other; the typed constraints were
then enforced against SQL, rejecting correct SQL and accepting wrong SQL.

Design
  * REQUIREMENTS (what the user asked) are separated from BINDINGS (which authorized columns/paths realise them) and
    from EXECUTION (compiled SQL, or generated SQL checked against constraints DERIVED from this object).
  * Requirements come from the user's own words (deterministic cues) and the intent contract; each is bound to
    authorized schema evidence or stays UNBOUND / AMBIGUOUS / UNSUPPORTED. A requirement is never deleted because a
    binding failed; it blocks execution (question or reported limitation) instead.
  * The planner's typed constraints, join paths and output spec are used only as BINDING EVIDENCE. Where they contradict
    an explicit user requirement, the user requirement wins and the plan is repaired (recorded as a repair).
  * Typed constraints, written filters and the approval card are DERIVED from the canonical object, so they cannot
    disagree with it. Execution: deterministic compilation when supported; otherwise generation verified by the existing
    constraint check against derived constraints when they represent the object faithfully; otherwise fail closed.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import re
from collections import deque
from typing import Literal

from pydantic import BaseModel

from .m15ir import _lit, _IDENT

VERSION = "canon-52"
Source = Literal["user", "definition", "assumption", "schema"]
Status = Literal["bound", "unbound", "ambiguous", "unsupported"]
CMP = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<=", "eq": "=", "ne": "<>"}


# ------------------------------------------------------------------ model
class Predicate(BaseModel):
    column: str                                    # schema.table.column
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "is_null", "not_null"]
    value: str | int | float | bool | None = None
    req: str | None = None                         # requirement id this predicate realises


class Hop(BaseModel):
    from_table: str
    to_table: str
    pairs: list[tuple[str, str]]                   # (from_column, to_column), declared FK


class Existence(BaseModel):
    polarity: Literal["EXISTS", "NOT_EXISTS"]
    related_table: str
    path: list[Hop]                                # outer entity -> ... -> related table
    predicates: list[Predicate] = []               # scoped INSIDE the subquery, on related_table
    req: str | None = None


class GroupCondition(BaseModel):
    """Group-level constraint. scope=eligibility: output RECORDS are kept when their group satisfies it;
    scope=having: output GROUPS are kept when they satisfy it."""
    scope: Literal["eligibility", "having"]
    group_by: list[str]
    aggregate: Literal["count_rows", "count_distinct"]
    column: str | None = None                      # count_distinct identity column (e.g. FK of the related entity)
    op: Literal["gt", "gte", "lt", "lte", "eq"]
    value: int
    req: str | None = None


class Measure(BaseModel):
    op: Literal["count_rows", "count_distinct", "count", "sum", "avg", "min", "max"]
    column: str | None = None
    name: str | None = None                        # output column name the user asked for
    req: str | None = None
    null_as: int | float | None = None             # user-stated NULL policy: missing values count as this number (COALESCE)
    round_to: int | None = None                    # user-stated rounding (decimal places)
    where: list[Predicate] = []                    # conditional aggregate: only rows meeting these feed THIS measure (FILTER)


class Dedup(BaseModel):
    keys: list[str]
    order: list[str]
    descending: bool
    req: str | None = None


class Requirement(BaseModel):
    id: str
    kind: Literal["output", "measure", "predicate", "existence", "group_condition", "related_entity", "temporal", "category", "dedup"]
    text: str                                      # the user's words (or contract wording)
    source: Source = "user"
    status: Status = "unbound"
    note: str = ""


class Canon(BaseModel):
    version: str = VERSION
    request: str = ""
    output: Literal["records", "scalar", "grouped"] = "scalar"
    entity: str | None = None                      # output/base table
    entity_key: list[str] = []
    projection: list[str] = []
    measures: list[Measure] = []
    predicates: list[Predicate] = []               # outer population
    dimensions: list[str] = []
    dimension_paths: dict[str, list[Hop]] = {}     # a grouping column of a RELATED table: its many-to-one FK path from the entity
    dimension_names: dict[str, str] = {}           # output labels the user asked for, per grouping column
    existence: list[Existence] = []
    group_conditions: list[GroupCondition] = []
    dedup: Dedup | None = None
    requirements: list[Requirement] = []
    repairs: list[str] = []
    assumptions: list[str] = []
    authorization_revision: str = ""

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(self.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()

    def blocking(self) -> list[Requirement]:
        return [r for r in self.requirements if r.status != "bound"]


# ------------------------------------------------------------------ catalogue view (authorized only)
class View:
    """Authorized metadata: {table: {"primary_key": [...], "foreign_keys": [...], "columns": [{"name","data_type"}]}}
    plus optional authorized categorical values {column_id: [values]} (ATG / bounded catalogue reads)."""

    def __init__(self, tables: dict, categories: dict | None = None, aliases: dict | None = None, identity: dict | None = None):
        self.tables, self.categories = tables, categories or {}
        self.aliases = aliases or {}                 # verified business term -> (schema.table.column, stored value)
        self.identity = identity                     # trusted service context: dataset, role, permissions, metadata revision

    def cols(self, t):
        return {c["name"]: c for c in self.tables.get(t, {}).get("columns", [])}

    def pk(self, t):
        return list(self.tables.get(t, {}).get("primary_key") or [])

    def edges(self):
        for t, m in self.tables.items():
            for fk in m.get("foreign_keys") or []:
                r = fk["references_table"]
                if r in self.tables:
                    yield Hop(from_table=t, to_table=r, pairs=list(zip(fk["columns"], fk["references_columns"])))

    def paths(self, src, dst, max_hops=2):
        """All shortest undirected declared-FK paths src -> dst (as oriented Hops along the walk)."""
        adj = {}
        for h in self.edges():
            adj.setdefault(h.from_table, []).append((h.to_table, h))
            adj.setdefault(h.to_table, []).append((h.from_table, Hop(from_table=h.to_table, to_table=h.from_table,
                                                                      pairs=[(b, a) for a, b in h.pairs])))
        best, out, q = None, [], deque([(src, [])])
        while q:
            node, path = q.popleft()
            if best is not None and len(path) > best:
                break
            if node == dst and path:
                best = len(path); out.append(path); continue
            if len(path) >= max_hops:
                continue
            for nxt, hop in adj.get(node, []):
                if nxt not in {src, *(h.to_table for h in path)}:
                    q.append((nxt, path + [hop]))
        return out


# ------------------------------------------------------------------ explicit requirement cues (user's words)
_WORD_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
             "eleven": 11, "twelve": 12, "twenty": 20, "fifty": 50, "hundred": 100}
_THRESH = re.compile(r"\b(at least|more than|fewer than|less than|at most|no more than|no fewer than|exactly)\s+"
                     r"(\d+|" + "|".join(_WORD_NUM) + r")\s+([a-z][a-z ]{0,60}?)(?=[?.,;]|$| (?:in|of|from|with|that|who|and)\b)", re.I)
_THRESH_OP = {"at least": "gte", "no fewer than": "gte", "more than": "gt", "fewer than": "lt", "less than": "lt",
              "at most": "lte", "no more than": "lte", "exactly": "eq"}
_NEG = re.compile(r"\b(lack|lacks|lacking|without|have no|has no|do not have|does not have|never had|not linked to|no related)\b", re.I)
_RECORDS = re.compile(r"^\s*(which|list|show|return|give me|find)\b(?!.*\b(categor(y|ies)|values|groups|types|statuses|levels|bands|segments)\b.*\b(connect|link|have|with|belong)).*?\b(records?|rows?|entries)\b", re.I)
_GROUPS = re.compile(r"^\s*which\b.*\b(categor(?:y|ies)|values|groups|types|statuses|levels|bands|segments)\b"
                     r"|^\s*(?:list|show|return|give me|find)\s+(?:the\s+|all\s+)?(?:[a-z_]+\s+){0,3}(?:categor(?:y|ies)|values|groups|types|statuses|levels|bands|segments)\b"
                     r"(?!.*\b(?:records?|rows?|entries|ids?|identifiers?)\b)", re.I)   # the answer is the groups themselves
_COUNT = re.compile(r"(^\s*(how many|what is the number of|count)\b)|\b(the count of|count of all|number of)\b", re.I)
_AGG_WORDS = [(re.compile(r"\b(median|percentile|quartile|mode)\b", re.I), "unsupported"),
              (re.compile(r"\b(average|mean|avg)\b", re.I), "avg"), (re.compile(r"\b(add(?:s|ed)? up|(?<!in )(?<!in the )(?<!overall )total(?!\s+(?:number|count|counts|amount of (?:records|rows)))|sum)\b(?!\s+of\s+(?:records|rows)\b)", re.I), "sum"),
              (re.compile(r"\b(maximum|highest|largest|max)\b", re.I), "max"), (re.compile(r"\b(minimum|lowest|smallest|min)\b", re.I), "min")]
_DEDUP = re.compile(r"\b(each [a-z ]{1,40} once|once per [a-z ]{1,40}|one row per [a-z ]{1,40} only|deduplicat\w*|latest [a-z ]{1,30} per)\b", re.I)
_EXCLUDE_NONE = re.compile(r"\b(ignoring|excluding|except|leav(?:e|ing) out|omit|omitting|drop|dropping)\b[^.?]{0,40}\b(no|without|missing)\s+([a-z ]{2,40}?)(?=[?.,;]|$| on file\b)", re.I)
_BOOL = re.compile(r"\b(true|false)\b", re.I)
_STOP = {"the", "a", "an", "of", "in", "for", "to", "with", "and", "or", "as", "by", "via", "is", "are", "that", "which",
         "records", "record", "rows", "row", "related", "classified", "who", "have", "has", "at", "least"}


def _singular(w: str) -> str:
    """One consistent plural fold for column names and request words alike (statuses == status, categories == category)."""
    if len(w) <= 3:
        return w
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith(("sses", "uses", "ises", "ches", "shes", "xes", "zes")) and len(w) > 4:
        return w[:-2]
    if w.endswith(("ss", "us", "is")):
        return w
    return w[:-1] if w.endswith("s") else w


def _toks(s):
    return [_singular(w) for w in re.findall(r"[a-z0-9]+", (s or "").lower().replace("_", " "))]


_LEX: contextvars.ContextVar = contextvars.ContextVar("canon_lexicon", default={})


def _verified_lexicon(plan: dict, view: View) -> dict[str, set]:
    """Per request: words the evidence judge VERIFIED for exactly one authorized table (requirement name + the user's quote).
    Used only when a phrase names no table by its own words ("hiring" -> rentals); ids were checked against the inventory."""
    lex = {}
    for r in (plan or {}).get("requirements") or []:
        rc = [x for x in r.get("columns") or [] if isinstance(x, str)]
        tabs = {x.rpartition(".")[0] for x in rc}
        if r.get("evidence") != "VERIFIED_AVAILABLE" or len(tabs) != 1 or not tabs <= set(view.tables):
            continue
        words = set(_toks(r.get("name") or "")) | set(_toks(r.get("quote") or ""))
        lex.setdefault(tabs.pop(), set()).update(_stem(w) for w in words)
    return lex


def _phrase_tables(phrase: str, view: View, exclude=()) -> list[str]:
    """Authorized tables whose full name words occur in the phrase (longest names first; ties -> ambiguous list).
    Fallback: the request's verified lexicon (a phrase whose content words all belong to ONE table's verified binding)."""
    words = set(_toks(phrase))
    hits = [(len(_toks(t.split(".")[1])), t) for t in view.tables if t not in exclude and set(_toks(t.split(".")[1])) <= words]
    if not hits:
        content = {_stem(w) for w in words} - {_stem(g) for g in _toks(" ".join(_GENERIC))}
        lex = [t for t, ws in _LEX.get().items() if t not in exclude and t in view.tables and content and content <= ws]
        return lex if len(lex) == 1 else []
    top = max(n for n, _ in hits)
    return sorted(t for n, t in hits if n == top)


def _many_to_one(view: View, src: str, dst: str) -> list[Hop] | None:
    """The unique declared FK path src -> dst on which every hop goes from a referencing table to the referenced table's
    primary key (each source row joins at most one row: no fan-out). None when absent or not unique."""
    out = []
    for path in view.paths(src, dst, max_hops=3):
        ok = True
        for h in path:
            fks = [fk for fk in view.tables.get(h.from_table, {}).get("foreign_keys") or [] if fk["references_table"] == h.to_table
                   and list(zip(fk["columns"], fk["references_columns"])) == [tuple(x) for x in h.pairs]]
            if not fks or sorted(b for _, b in h.pairs) != sorted(view.pk(h.to_table)):
                ok = False; break
        if ok:
            out.append(path)
    return out[0] if len(out) == 1 else None


def _column_mentions(text: str, view: View, tables) -> list[str]:
    words = _toks(text)
    out = []
    for t in tables:
        for name in view.cols(t):
            nw = _toks(name)
            if len(nw) >= 2 and all(w in words for w in nw):
                out.append(f"{t}.{name}")
    return out


def _traceable(f: dict, req: str, contract: dict) -> bool:
    """A planner predicate is a user requirement only if the user's words carry it (column, value, number or a stated date)."""
    words = set(_toks(req))
    name = f["column"].rpartition(".")[2]
    v = f.get("value")
    if set(_toks(name)) and set(_toks(name)) <= words:
        return True
    if isinstance(v, bool) or v is None:
        return False
    if isinstance(v, (int, float)):
        return str(v).rstrip("0").rstrip(".") in re.findall(r"\d+(?:\.\d+)?", req) or v in _WORD_NUM.values() and any(w in words for w, n in _WORD_NUM.items() if n == v)
    if re.match(r"\d{4}-\d{2}-\d{2}", str(v)):
        return bool(contract.get("temporal_requirements")) or str(v)[:4] in req
    return set(_toks(str(v))) <= words


_CMP_WORDS = {"greater than": "gt", "more than": "gt", "above": "gt", "over": "gt", "exceeding": "gt", "at least": "gte",
              "less than": "lt", "below": "lt", "under": "lt", "at most": "lte", "equal to": "eq", "equals": "eq",
              "exceeds": "gt", "exceed": "gt", "larger than": "gt", "higher than": "gt", "bigger than": "gt",
              "lower than": "lt", "smaller than": "lt", "no more than": "lte", "no less than": "gte", "not more than": "lte",
              "not less than": "gte", "greater than or equal to": "gte", "less than or equal to": "lte"}
_CMP = re.compile(r"\b([a-z_]+(?:\s+[a-z_]+){0,2})\s+(?:is\s+|are\s+|of\s+)?(" + "|".join(sorted(_CMP_WORDS, key=len, reverse=True))
                  + r")\s+(-?\d+(?:\.\d+)?|" + "|".join(_WORD_NUM) + r")\b(?!\s+(?:[a-z]+\s+){0,2}(?:records?|rows?|observations?|members?|entries))", re.I)
_MEASURE_CUE = re.compile(r"\b(?<!as )(?<!column )(count of(?: all)?|number of(?: distinct)?|how many|sum|total|average|mean|maximum|minimum)\b"
                          r"(?:\s+of)?((?:\s+(?!as\b|and\b|from\b|in\b|with\b|that\b|where\b)[a-z_]+){1,4})", re.I)
_AGG_OF = {"sum": "sum", "total": "sum", "average": "avg", "mean": "avg", "maximum": "max", "minimum": "min"}
_NAME_AFTER = re.compile(r"^\s*(?:\([^)]*\)\s*)?as\s+([a-z_][a-z0-9_]{0,40})\b", re.I)
_NAME_GLOBAL = re.compile(r"\b(?:name the (?:output |result )?(?:column|value|field)|with (?:output |result )?column|(?:column|field) (?:named|called|labell?ed)"
                          r"|call it|name it|label it|(?:call|name|label|title) (?:the|this) (?:result|output|value|column|figure|total|sum|count|number)(?: as)?|labell?ed(?: as)?|aliased(?: as)?|under the (?:name|label|alias|heading|header|caption|title)|(?:named|called)"
                          r"|(?:in|into|as) (?:a|an|the) (?:column|field)(?: (?:named|called))?)\s+['\"`]?([a-z_][a-z0-9_]{0,40})\b['\"`]?", re.I)
_NAME_QUOTED = re.compile(r"\b(?:as|named|called|labell?ed(?: as)?|titled|display(?:ed)? as|under the (?:name|label|heading|header|caption|title)"
                          r"|with the (?:name|label|heading|title)|heading)\s+[\u2018\u201c'\"`]([^'\"`\u2019\u201d]{1,60})[\u2019\u201d'\"`]", re.I)   # display label: 'Total Loans'
_LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _\-]{0,59}$")                       # safe to emit as a quoted SQL alias
_NAME_PREFIX = re.compile(r"^\s*(?:please\s+)?(?:return|show|give(?: me)?|report|provide|output|list)\s+([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\s*,", re.I)   # "Return portfolio_fees, the total of ..."
_NAME_IDENT = re.compile(r"\b(?:as|named|called)\s+['\"`]?([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\b", re.I)   # identifier-shaped label: total_fee


_LABEL_ITEM = r"(?:['\"`\u2018\u201c][^'\"`\u2019\u201d]{1,60}['\"`\u2019\u201d]|[a-z_][a-z0-9_]{0,40})"
_LABEL_LIST = re.compile(r"\b(?:(?:label|name|call|title|head)(?:ed|s)?\s+(?:the\s+|your\s+|my\s+)?(?:output\s+|result\s+)?(?:columns|fields|headers|headings)"
                         r"|(?:columns|fields|headers|headings)\s+(?:named|called|labell?ed|titled|headed)|(?:column|field)\s+(?:names|labels|headers|headings))"
                         r"\s+(?:as\s+|to\s+be\s+|of\s+)?(?P<list>" + _LABEL_ITEM + r"(?:\s*,\s*(?:and\s+)?" + _LABEL_ITEM + r")*(?:\s*,?\s+and\s+" + _LABEL_ITEM + r"))", re.I)
_NULL_WORD = re.compile(r"\b(missing|no|null|nulls|blank|blanks|empty|without|unrecorded|absent|unknown|none|not\s+(?:recorded|entered|filled|given|provided|known|set))\b", re.I)
_POLICY_VERB = (r"\b(?:count|counting|counted|treat|treating|treated|consider|considering|considered|use|using|used|assume|assuming|assumed"
                r"|score|scoring|scored|take|taking|taken|put|putting|record|recorded|default|defaulting|defaulted|regard|regarding|regarded)\b")
_FILL_VERB = r"\b(?:fill|filling|filled|replace|replacing|replaced|substitute|substituting|substituted|default|defaulting|defaulted)\b"
_NULL_AS = re.compile(_POLICY_VERB + r"[^.?!;]{0,80}?\b(?:as|to be|=)\s+(?:a\s+)?(?:zero|0)\b"
                      r"|" + _FILL_VERB + r"[^.?!;]{0,80}?\b(?:with|by)\s+(?:a\s+)?(?:zero|0)\b"
                      r"|(?:" + _POLICY_VERB + r"|" + _FILL_VERB + r")[^.?!;]{0,40}?\b(?:zero|0)\s+(?:for|when|where|if|instead)\b", re.I)
_ROUND = re.compile(r"\bround(?:ed|ing)?\b[^.?!;]{0,30}?\b(?:to\s+)?(?:(?P<n>\d+|zero|no|one|two|three|four)\s+(?:decimal(?:\s+places?|\s+points?|s)?|dp|digits?\s+after|places?)"
                    r"|the\s+nearest\s+(?P<unit>cent|penny|whole\s+number|integer|unit|dollar|pound|euro))\b"
                    r"|\b(?:to|with)\s+(?P<n2>\d+|one|two|three|four)\s+decimal\s+places\b", re.I)


_CUES = {"count": re.compile(r"\b(number of|how many|count)\b", re.I), "sum": re.compile(r"\b(total|sum|revenue|money|amount|spend|spent|taken|paid|charged|income|earned)\b", re.I),
         "avg": re.compile(r"\b(average|mean)\b", re.I), "max": re.compile(r"\b(maximum|highest|largest|biggest|latest)\b", re.I),
         "min": re.compile(r"\b(minimum|lowest|smallest|least|earliest)\b", re.I)}
_CUE_OF = {"count_rows": "count", "count": "count", "count_distinct": "count", "sum": "sum", "avg": "avg", "max": "max", "min": "min"}


def _anchor_order(req: str, outs: list, view: View):
    """Output columns in the order the request MENTIONS them (each anchored by a position in the request: a grouping column by its
    own words, a measure by its calculation cue). None unless every output has exactly one distinct anchor."""
    anchors = []
    for kind, o in outs:
        if kind == "dim":
            ws = set(_toks(o.rpartition(".")[2]))
            hits = [m.start() for m in re.finditer(r"[A-Za-z]+", req) if _toks(m[0]) and set(_toks(m[0])) & ws]
            pos = min(hits) if hits else None
        else:
            cue = _CUES.get(_CUE_OF.get(o.op, ""))
            m = cue.search(req) if cue else None
            pos = m.start() if m else None
        if pos is None:
            return None
        anchors.append((pos, kind, o))
    if len({a[0] for a in anchors}) != len(anchors) or len({(a[1], getattr(a[2], "op", a[2])) for a in anchors}) != len(anchors):
        return None
    return [(k, o) for _, k, o in sorted(anchors, key=lambda a: a[0])]


def _label_list(req: str) -> list[str]:
    """'Label the columns kit_type and total_day_rate' -> ['kit_type', 'total_day_rate'] (output order as listed)."""
    m = _LABEL_LIST.search(req)
    if not m:
        return []
    items = re.findall(_LABEL_ITEM, m["list"], re.I)
    return [x.strip("'\"`\u2018\u201c\u2019\u201d").strip() for x in items if x.lower() != "and"]


def _null_policy(req: str):
    """A user-stated missing-value policy for a measure: (span, value) or None. Requires a missing-value word in the same clause."""
    for m in _NULL_AS.finditer(req):
        lo = max(req.rfind(x, 0, m.start()) for x in (".", ";", "?", "!")) + 1
        hi = [i for i in (req.find(x, m.end()) for x in (".", ";", "?", "!")) if i >= 0]
        clause = req[lo:min(hi) if hi else len(req)]
        if _NULL_WORD.search(clause):
            return clause.strip(" ,"), 0
    return None


def _rounding(req: str):
    m = _ROUND.search(req)
    if not m:
        return None
    if m["unit"]:
        return m[0], 2 if m["unit"].lower() in ("cent", "penny") else 0
    n = (m["n"] or m["n2"]).lower()
    return m[0], {"zero": 0, "no": 0, "one": 1, "two": 2, "three": 3, "four": 4}.get(n, int(n) if n.isdigit() else 2)


_DEDUP_STATED = re.compile(r"\b(once|only once|unique|uniquely|distinct|deduplicat\w*|one row per|one record per|each [a-z ]{1,40} (?:only )?once|latest|most recent|newest|earliest|oldest|first|last)\b", re.I)
_HEAD_NOUN = re.compile(r"^\s*(?:how many|what (?:is|are) the (?:number|count) of|count(?: of)?(?: the| all)?|give me the (?:number|count) of)\s+(?:of\s+)?(?:the\s+|our\s+|all\s+)?(?:[a-z]+\s+){0,2}?([a-z]+)\s+(?=(?:we|did|do|does|have|has|had|are|were|was|is|that|which|who|with|in|on|from|per|by|registered|recorded)\b)", re.I)
_EXIST_PHRASE = re.compile(r"(?:(?P<neg>\b(?:no|without|lack(?:s|ing)?|zero)\s+)|\b(?:at least one|one or more|any)\s+)(?P<phrase>(?:[a-z_]+\s+){0,2}[a-z_]+)", re.I)
_POSTFIX = re.compile(r"\b(\d+|" + "|".join(_WORD_NUM) + r")\s+or\s+(more|greater|fewer|less)\b", re.I)


def _parse_form(req: str) -> str:
    """Parsing copy of the request: 'two or more X' -> 'at least two X', 'N or fewer X' -> 'at most N X'. Used only to
    recognise thresholds; the stored request and all evidence checks keep the user's exact words."""
    return _POSTFIX.sub(lambda m: ("at least " if m[2].lower() in ("more", "greater") else "at most ") + m[1], req)


def _request_comparisons(req: str, view: View, scopes: list[str]) -> list[tuple[str, Predicate, tuple[int, int]]]:
    """'<column words> greater than 10' -> (table, predicate, span). The column is resolved in the relation named nearest
    before it (e.g. 'breakdown row with amount greater than 10'), else in the first scope that has it."""
    out = []
    low = req.lower()
    table_stems = {_stem(w) for t in view.tables for w in _toks(t.split(".")[-1])}
    aside = _aside_spans(req)
    for m in _CMP.finditer(req):
        if any(a <= m.start(2) < b for a, b in aside) or _pos_state(req, m.start(1)) or _pos_state(req, m.start(2)):
            continue                                   # "regardless of whether the fee is above 2": set aside, not a condition
        nxt = re.match(r"\s+(?:distinct\s+|different\s+|unique\s+|related\s+)?([a-z]+)", req[m.end():], re.I)
        if nxt and _stem(_toks(nxt[1])[0] if _toks(nxt[1]) else "") in table_stems:
            continue                                   # "at least two payments": a group size over a relation, not a column value
        words = set(_toks(m[1]))
        hits = [(t, n) for t in scopes for n in view.cols(t) if set(_toks(n)) and set(_toks(n)) <= words]
        if not hits:
            continue
        if len({t for t, _ in hits}) > 1:
            before = low[:m.start(2)]
            pos = {t: max([before.rfind(" " + " ".join(_toks(t.split(".")[1]))[:-1])] + [before.rfind(t.split(".")[1].rstrip("s"))]) for t, _ in hits}
            t = max(pos, key=pos.get)
            hits = [h for h in hits if h[0] == t]
        t, n = hits[0]
        v = _WORD_NUM[m[3].lower()] if m[3].lower() in _WORD_NUM else float(m[3]) if "." in m[3] else int(m[3])
        out.append((t, Predicate(column=f"{t}.{n}", op=_CMP_WORDS[m[2].lower()], value=v), m.span()))
    return out


def _is_value_word(w: str, view: View) -> bool:
    """'classified as Express': an authorized stored value or column/table word is not an output label."""
    w = w.lower()
    return any(isinstance(v, str) and v.lower() == w for vals in view.categories.values() for v in vals) or any(
        w == n.lower() for t in view.tables for n in view.cols(t)) or any(w == t.split(".")[-1].lower() for t in view.tables)


def _request_measures(req: str, base: str, view: View) -> list[Measure]:
    out = []
    for m in _MEASURE_CUE.finditer(req):
        cue = m[1].lower()
        tail = req[m.end():m.end() + 40]
        name = _NAME_AFTER.match(tail)
        if cue.startswith(("count", "number", "how many")):
            meas = Measure(op="count_rows")
        else:
            words = set(_toks(m[2]))
            numeric = lambda typ: not typ or any(x in typ.lower() for x in ("int", "dec", "num", "float", "double", "real", "money"))
            cols = [n for n, meta in view.cols(base).items()
                    if set(_toks(n)) and set(_toks(n)) <= words and numeric(meta.get("data_type", ""))]
            if len(set(cols)) != 1:
                continue
            meas = Measure(op=_AGG_OF[cue], column=f"{base}.{cols[0]}")
        meas.name = name[1].lower() if name else None
        out.append(meas)
    return out


# ------------------------------------------------------------------ temporal periods (deterministic; both bounds, half-open)
_MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august", "september",
                                       "october", "november", "december"], 1)}
_ORD = {"first": 1, "second": 2, "third": 3, "fourth": 4, "1st": 1, "2nd": 2, "3rd": 3, "4th": 4}


def _ym(y, m):
    return f"{y:04d}-{m:02d}-01" if m <= 12 else f"{y + 1:04d}-01-01"


def periods(text: str) -> list[tuple[str, str, str]]:
    """(start, end_exclusive, evidence) for explicit periods: quarters, halves, months, years, ISO ranges."""
    out, low = [], text.lower()
    for m in re.finditer(r"\b(?:(first|second|third|fourth|1st|2nd|3rd|4th) quarter|q([1-4]))(?: of)?\s*,?\s*(?:fy\s*)?(\d{4})\b", low):
        q = _ORD.get(m[1], 0) if m[1] else int(m[2]); y = int(m[3])
        out.append((_ym(y, 3 * q - 2), _ym(y, 3 * q + 1), m[0]))
    for m in re.finditer(r"\b(first|second|1st|2nd) half(?: of)?\s+(\d{4})\b", low):
        h = _ORD[m[1]]; y = int(m[2]); out.append((_ym(y, 6 * h - 5), _ym(y, 6 * h + 1), m[0]))
    for m in re.finditer(r"\b(" + "|".join(_MONTHS) + r")\s+(\d{4})\b", low):
        y, mo = int(m[2]), _MONTHS[m[1]]
        if not any(a <= m.start() < a + len(e) for _, _, e in out for a in [low.find(e)]):
            out.append((_ym(y, mo), _ym(y, mo + 1), m[0]))
    from datetime import date, timedelta
    for m in re.finditer(r"\bbetween\s+(\d{4}-\d{2}-\d{2})\s+and\s+(\d{4}-\d{2}-\d{2})\b", low):
        out.append((m[1], (date.fromisoformat(m[2]) + timedelta(days=1)).isoformat(), m[0]))
    for m in re.finditer(r"(\d{4}-\d{2}-\d{2})\s+inclusive\s+(?:to|until)\s+(\d{4}-\d{2}-\d{2})\s+(inclusive|exclusive)", low):
        end = m[2] if m[3] == "exclusive" else (date.fromisoformat(m[2]) + timedelta(days=1)).isoformat()
        out.append((m[1], end, m[0]))
    if not out:
        for m in re.finditer(r"\b(?:in|during|for|throughout)\s+(?:the\s+)?(?:calendar\s+|fiscal\s+)?(?:year\s+)?(\d{4})\b", low):
            y = int(m[1]); out.append((f"{y:04d}-01-01", f"{y + 1:04d}-01-01", m[0]))
    return out


# ------------------------------------------------------------------ requirement ledger (structured extraction + deterministic verification)
class LedgerFilter(BaseModel):
    column: str                                   # schema.table.column
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "is_null", "not_null"]
    value: str | int | float | bool | None
    evidence: str                                 # exact words from the request


class LedgerItem(BaseModel):
    kind: Literal["filter", "temporal", "existence", "group_condition", "measure", "dedup", "projection"]
    evidence: str                                 # exact words from the request
    filter: LedgerFilter | None
    temporal_column: str | None                   # for kind=temporal: the date column the period applies to
    polarity: Literal["EXISTS", "NOT_EXISTS"] | None
    related_table: str | None
    inner_filters: list[LedgerFilter]
    group_by: list[str]
    count: Literal["rows", "distinct_related"] | None
    comparison: Literal["gt", "gte", "lt", "lte", "eq"] | None
    threshold: int | None
    measure_op: Literal["count_rows", "count_distinct", "sum", "avg", "min", "max"] | None
    measure_column: str | None
    output_name: str | None
    uncertain: bool


class Ledger(BaseModel):
    output_type: Literal["records", "scalar", "grouped"]
    entity: str                                   # schema.table the result is about
    items: list[LedgerItem]
    uncertainties: list[str]                      # the user's words the extractor could not interpret


LEDGER_SYSTEM = """List every analytical requirement in the user's request as JSON. You never write SQL.
For each requirement give `evidence`: the exact words from the request that state it (copy them verbatim).
Use only tables, columns and stored values listed in CATALOGUE. A word that means a stored value (e.g. a business term for a code) must be mapped to the stored value listed for that column, with the user's words as evidence.
kinds: filter (population or category condition on the result entity), temporal (a stated period: give the date column only; dates are computed from your evidence), existence (has / has no related record; give related_table, polarity and inner_filters that apply INSIDE the related records), group_condition (group size such as "at least three records": group_by, count rows or distinct_related, comparison, threshold), measure, dedup, projection.
output_type: records (rows of the entity), scalar (one overall value), grouped (one row per group).
If you cannot interpret part of the request, copy those words into uncertainties instead of guessing. Set uncertain=true on any requirement you are not sure about."""


def ledger_context(view: View, tables: list[str]) -> str:
    lines = []
    for t in tables:
        if t not in view.tables:
            continue
        cols = []
        for n, meta in view.cols(t).items():
            vals = view.categories.get(f"{t}.{n}")
            cols.append(f"{n} {meta.get('data_type', '')}" + (f" values={list(vals)[:12]}" if vals else ""))
        lines.append(f"{t} (key {', '.join(view.pk(t)) or 'none'}): " + "; ".join(cols))
    return "CATALOGUE\n" + "\n".join(lines)


def extract_ledger(request: str, view: View, tables: list[str]) -> Ledger | None:
    """One compact structured call. Its output is NOT trusted: verify_ledger checks every item deterministically."""
    from . import llm
    try:
        return llm.chat_model([{"role": "system", "content": LEDGER_SYSTEM},
                               {"role": "user", "content": ledger_context(view, tables) + "\n\nREQUEST: " + request}],
                              Ledger, temperature=0.0, max_tokens=900)
    except Exception:
        return None


def _in_request(evidence: str, req: str) -> bool:
    norm = lambda x: " ".join(re.findall(r"[a-z0-9]+", (x or "").lower()))
    return bool(norm(evidence)) and norm(evidence) in norm(req)


SET_ASIDE = "set aside: "


def _scope_ledger(ledger: "Ledger", view: View, base: str, selected: list[str]) -> "Ledger":
    """The extractor may name a column bare ("status") or half-qualified ("loans.status"). Resolve each to the one authorized
    table that has it (the result entity first, then the planner's tables, then any visible table); never guess between two."""
    def table(t: str | None) -> str | None:
        if not t or t in view.tables:
            return t
        hit = [x for x in view.tables if x.endswith("." + t)]
        return hit[0] if len(hit) == 1 else t

    def col(x: str | None, prefer: str | None = None) -> str | None:
        if not x:
            return x
        t, _, n = x.rpartition(".")
        if t:
            t2 = table(t)
            return f"{t2}.{n}" if t2 != t else x
        for pool in ([[prefer]] if prefer else []) + [[base], list(selected), list(view.tables)]:
            hits = [q for q in dict.fromkeys(pool) if q and n in view.cols(q)]
            if len(hits) == 1:
                return f"{hits[0]}.{n}"
            if len(hits) > 1:
                return x                                    # ambiguous between tables: left bare, so it is asked about
        return x

    L = ledger.model_copy(deep=True)
    L.entity = table(L.entity) or L.entity
    for it in L.items:
        rel = table(it.related_table)
        it.related_table = rel
        for f in ([it.filter] if it.filter else []) + list(it.inner_filters):
            f.column = col(f.column, rel if f in it.inner_filters else None) or f.column
        it.temporal_column = col(it.temporal_column)
        it.measure_column = col(it.measure_column)
        it.group_by = [col(g) or g for g in it.group_by]
    return L


def verify_filter(f: LedgerFilter, req: str, view: View) -> str | None:
    """None when the filter is verified; else the reason it is not."""
    t, _, n = f.column.rpartition(".")
    if n not in view.cols(t):
        return f"{f.column} is not authorized evidence"
    if not _in_request(f.evidence, req):
        return f"'{f.evidence}' does not occur in the request"
    keys = _toks(n) + (_toks(f.value) if isinstance(f.value, str) else [])
    drop_null = (f.op in ("is_null", "not_null") and _DROP_CLAUSE.search(f.evidence) and not _KEEP_CLAUSE.search(f.evidence)
                 and not _ASIDE_POST.search(f.evidence) and not _STRONG_ASIDE.search(f.evidence))
    st = None if drop_null else (aside_state(req, keys) or ("aside" if set_aside(f.evidence, _toks(n)) else None))
    if st == "aside":                                   # read on the REQUEST, not only the extractor's chosen quote
        return SET_ASIDE + f"'{f.evidence}' sets {n} aside; it is not a filter"
    if st == "ambiguous":
        return f"it is unclear whether the set-aside wording in the request also covers {n}"
    if f.op in ("is_null", "not_null"):
        if f.value is not None:
            return f"null test on {f.column} carries a value"
        st = null_stated(n, f.evidence)
        if st == "keep":
            return f"'{f.evidence}' keeps records with no {n}; it is not a filter"
        if st != f.op:                                          # the evidence must STATE the condition, not merely not contradict it
            return (f"'{f.evidence}' states {n} {'has no value' if st == 'is_null' else 'has a value'}, the opposite of the extracted condition"
                    if st in ("is_null", "not_null") else f"'{f.evidence}' does not state whether {n} has a value")
        return None
    if isinstance(f.value, bool):
        if "bool" not in str(view.cols(t)[n].get("data_type", "")).lower() or f.op not in ("eq", "ne"):
            return f"{f.column} is not a yes/no field"
        st = bool_stated(n, f.evidence)
        want = f.value if f.op == "eq" else not f.value
        if st == "both":
            return f"'{f.evidence}' states both values of {n}"
        if st in (True, False) and st != want:
            return f"'{f.evidence}' states {n} is {str(st).lower()}, the opposite of the extracted condition"
        if st is None:
            return f"'{f.evidence}' does not state a value of {n}"
        return None
    vals = view.categories.get(f.column)
    if isinstance(f.value, str) and f.op in ("eq", "ne"):
        if vals is not None and f.value not in vals:
            return f"'{f.value}' is not a stored value of {f.column}"
        stated = _in_request(f.value, f.evidence)
        if not stated:
            g = ground_value(f.evidence, view, [t])
            stated = g["status"] in ("EXACT_MATCH", "VERIFIED_ALIAS") and g["resolved"]["column"] == f.column and g["resolved"]["value"] == f.value
        if not stated:
            return f"'{f.evidence}' does not state {f.column} {f.value!r}"
        pol = value_polarity(f.evidence, f.value) if _in_request(f.value, f.evidence) else None
        if pol is not None and pol != f.op:
            return f"'{f.evidence}' states the opposite polarity for {f.value!r}"
        if vals is not None:
            return None
    if vals is not None and f.op in ("eq", "ne") and isinstance(f.value, str) and f.value not in vals:
        return f"'{f.value}' is not a stored value of {f.column}"
    if vals is None and isinstance(f.value, str) and not _in_request(f.value, req) and not set(_toks(f.value)) <= set(_toks(f.evidence)):
        return f"'{f.value}' for {f.column} cannot be verified (no authorized values available)"
    if isinstance(f.value, (int, float)) and not isinstance(f.value, bool):
        if not any(_col_word(w, _toks(n)) for w in f.evidence.split()) and n not in f.evidence.lower():
            return f"'{f.evidence}' does not name {n}"
        nums = re.findall(r"-?\d+(?:\.\d+)?", f.evidence) + [str(v) for w, v in _WORD_NUM.items() if w in f.evidence.lower()]
        if str(f.value).rstrip("0").rstrip(".") not in [x.rstrip("0").rstrip(".") if "." in x else x for x in nums]:
            return f"{f.value} is not stated in '{f.evidence}'"
        ops = _stated_ops(f.evidence)
        if ops != {f.op} and not (f.op == "eq" and not ops):     # the stated comparison must BE the extracted one
            return (f"'{f.evidence}' states {'/'.join(sorted(ops))}, not {f.op}" if ops
                    else f"'{f.evidence}' does not state how {n} compares to {f.value}")
    return None


_CMP_ANY = re.compile(r"\b(" + "|".join(sorted(_CMP_WORDS, key=len, reverse=True)) + r")\b", re.I)


def _stated_ops(evidence: str) -> set:
    """Comparison operators stated in a quote (longest phrase wins; 'N or more' is read as 'at least N')."""
    return {_CMP_WORDS[m[1].lower()] for m in _CMP_ANY.finditer(_parse_form(evidence))}


def _names_related(evidence: str, rel: str, base: str) -> bool:
    """The quote names the related table by the words that distinguish it from the base table ('loan events', not
    the shared 'loan'), and states a relationship ('with', 'has', 'without', 'no', ...)."""
    rel_w = _toks(rel.split(".")[-1]); base_w = set(_toks(base.split(".")[-1]))
    own = [w for w in rel_w if not any(_col_word(b, [w]) for b in base_w)] or rel_w
    words = evidence.split()
    if not all(any(_col_word(x, [w]) for x in words) for w in own):
        return False
    return bool(re.search(r"\b(has|have|having|had|with|without|no|any|lack\w*|never|not|none|at least one|some)\b", evidence, re.I))


# ------------------------------------------------------------------ canonicalisation
class Decision(BaseModel):
    canon: Canon
    questions: list[str] = []          # at most one is shown
    limitations: list[str] = []        # unsupported but preserved requirements (execution blocked, reported)


def canonicalize(plan: dict, view: View, ledger: "Ledger | None" = None) -> Decision:
    """A quoted display label ("as 'Total Loans'") is output naming, not a requirement: its words must not read as calculation or
    filter cues. It is masked to an identifier-shaped placeholder for interpretation and restored on the measure it names."""
    req0 = plan.get("user_request") or (plan.get("deliverable") or {}).get("statement") or plan.get("objective") or ""
    qmap: dict[str, str] = {}

    def mask(m):
        key = f"lbl{len(qmap)}x"
        qmap[key] = m.group(1).strip()
        return m.group(0).replace(m.group(1), key)

    masked = _NAME_QUOTED.sub(mask, req0)
    if not qmap:
        return _canonicalize(plan, view, ledger)
    d = _canonicalize({**plan, "user_request": masked}, view, ledger)
    d.canon.request = req0
    for m in d.canon.measures:
        if m.name in qmap:
            m.name = qmap[m.name]
    d.canon.dimension_names = {k: qmap.get(v, v) for k, v in d.canon.dimension_names.items()}

    def restore(t):
        for k, v in qmap.items():
            t = t.replace(k, v)
        return t
    d.questions = [restore(q) for q in d.questions]
    d.canon.repairs = [restore(x) for x in d.canon.repairs]
    return d


def _merge_chains(c: Canon) -> None:
    """Two relationship conditions of the same polarity whose paths share a prefix (members -> bookings, members -> bookings
    -> classes) describe ONE related row: its conditions must hold on the same row, so they are merged into the longer chain
    (predicates keep their own table's alias). Independent EXISTS clauses would let different rows satisfy each condition."""
    again = True
    while again:
        again = False
        for a in c.existence:
            for b in c.existence:
                if a is b or a.polarity != b.polarity or len(a.path) >= len(b.path):
                    continue
                if all(x.from_table == y.from_table and x.to_table == y.to_table and [tuple(p) for p in x.pairs] == [tuple(p) for p in y.pairs]
                       for x, y in zip(a.path, b.path)):
                    b.predicates = a.predicates + b.predicates
                    c.existence.remove(a)
                    c.repairs.append(f"conditions on {a.related_table.split('.')[1]} and {b.related_table.split('.')[1]} apply to the same related row")
                    again = True
                    break
            if again:
                break


_SPLIT_CUE = re.compile(r"\b(?:total|overall|altogether|in all|across all|all)\b.{0,160}?\band\b(?P<tail>.{0,20}?\b(?:how (?:much|many)|what (?:part|share|portion|amount|number)|which (?:part|share))\b.{0,80}?\b(?:of (?:it|them|that|those|these|this)|among (?:them|those|these)|of which)\b.*)$", re.I | re.S)


def _split_restricted_total(c: Canon, req: str) -> None:
    """Total-and-restricted pattern ("the total X, and how much of it ... in 2026"): the request asks for TWO values, the
    second restricted by the words after "of it/them". The planner folds the restriction into one global WHERE and returns one
    column. When every predicate's wording lies only in that tail, the unrestricted measure stays as the first column and a copy
    with the predicates as FILTER becomes the second; otherwise unchanged."""
    m = _SPLIT_CUE.search(req)
    if not m or len(c.measures) != 1 or c.output == "records" or c.dimensions or c.existence or c.group_conditions or c.dedup or not c.predicates:
        return
    head, tail = req[:m.start("tail")].lower(), m.group("tail").lower()
    toks = lambda x: set(_toks(x)) | {_stem(t) for t in _toks(x)}
    groups = {}                                            # a date range's bounds are ONE restriction: judged together
    for p in c.predicates:
        if p.op in ("gte", "lt", "lte", "gt") and isinstance(p.value, str):
            groups.setdefault(("date", p.column), set()).update(re.findall(r"\d{4}", p.value))
            groups[("date", p.column)] |= set(_period_words(Canon(request="", entity="x", predicates=[q for q in c.predicates if q.column == p.column])))
        else:
            words = toks(str(p.value)) if p.value is not None and not isinstance(p.value, bool) else toks(p.column.rpartition(".")[2])
            groups.setdefault(("eq", p.column, str(p.value)), set()).update(words)
    for words in groups.values():
        if not words or not (words & toks(tail)) or (words & toks(head) and not words <= toks(tail) | toks(head) - toks(head)):
            if not (words & toks(tail)) or all(w in toks(head) for w in words & toks(tail)):
                return
    base = c.measures[0]
    if base.op != "count_rows" and not base.column:
        return
    stem = (base.column.rpartition(".")[2] if base.column else "rows")
    first = Measure(op=base.op, column=base.column, name=base.name or f"total_{stem}")
    second = Measure(op=base.op, column=base.column, name=f"restricted_{stem}", where=list(c.predicates))
    c.measures = [first, second]
    c.predicates = []
    c.repairs.append("two values asked: the total over all rows and the part that " + ", ".join(f"{p.column.rpartition('.')[2]} {CMP[p.op]} {p.value!r}" for p in second.where))


def _measure_scoped(plan: dict, r: dict) -> bool:
    """A verified condition belongs to ONE aggregate (not the whole population) when the understanding stage typed its
    requirement as a measure and the request has at least two measure requirements."""
    reqs = (plan or {}).get("requirements") or []
    return r.get("role") == "measure" and sum(1 for x in reqs if x.get("role") == "measure") >= 2


def _measure_conditions(c: Canon, plan: dict, view: View, req: str, base: str, need, Q) -> None:
    """Typed aggregate-condition extraction (canon-51). A verified, typed condition of a measure requirement is attached to
    the ONE measure it describes as a FILTER on that aggregate; a global WHERE would change the other aggregates. The
    attribution is by code: the requirement's cited column is the measure's column, or the measure's output name shares words
    with the requirement. When no single measure matches, or the condition is not on the counted entity, the user is asked;
    a condition is never applied globally and never dropped."""
    if c.output == "records" or not c.measures:
        return
    low = re.sub(r"\s+", " ", req.lower())
    for r in (plan or {}).get("requirements") or []:
        conds, q = r.get("conditions"), r.get("quote")
        if not _measure_scoped(plan, r) or r.get("evidence") != "VERIFIED_AVAILABLE" or not conds \
                or not isinstance(q, str) or re.sub(r"\s+", " ", q.strip().lower()) not in low:
            continue
        words = set(_toks(f"{r.get('name') or ''} {q}")) | {_stem(t) for t in _toks(f"{r.get('name') or ''} {q}")}
        cited = {x for x in r.get("columns") or [] if isinstance(x, str)}
        score = []
        for m in c.measures:
            nm = set(_toks(m.name or "")) | {_stem(t) for t in _toks(m.name or "")}
            score.append((2 if m.column and m.column in cited else 0) + len(nm & words))
        best = max(score)
        if best == 0 or score.count(best) != 1:
            rq = need("measure", q); rq.status = "ambiguous"
            Q.append(f"'{q}' puts a condition on one of the results. Which result does it apply to?")
            continue
        m = c.measures[score.index(best)]
        negated = any(_NEGATOR.match(w) or w.lower().endswith("n't") for w in re.findall(r"[A-Za-z][A-Za-z']*", q))
        for cond in conds[:4]:
            if not (isinstance(cond, (list, tuple)) and len(cond) == 3 and isinstance(cond[0], str) and cond[1] in ("eq", "ne")):
                continue
            col, op, val = cond
            t, _, n = col.rpartition(".")
            if t != base or n not in view.cols(t):
                rq = need("measure", q); rq.status = "ambiguous"
                Q.append(f"'{q}' depends on {n.replace('_', ' ')}, which is not recorded on the counted rows. How should it apply?")
                continue
            if negated:
                said = bool_stated(n, q) if isinstance(val, bool) and op == "eq" else None
                if said not in (True, False):
                    rq = need("measure", q); rq.status = "ambiguous"
                    Q.append(f"'{q}' states a condition on {n.replace('_', ' ')} together with a negation. Should it keep rows where it is {val}, or the opposite?")
                    continue
                val = said
            if any(p.column == col for p in m.where):
                continue
            rq = need("measure", q)
            m.where.append(Predicate(column=col, op=op, value=val, req=rq.id)); rq.status = "bound"
            c.repairs.append(f"'{q}': {m.name or m.op} counts only rows with {col} {CMP[op]} {val!r} (schema evidence)")


def _apply_conditions(c: Canon, plan: dict, view: View, req: str, base: str, need, Q) -> None:
    """Column obligation: a row-level condition the evidence judge bound to a real column (verified in code: column on a cited
    table, boolean typed or a shown sample value) is APPLIED where the request's own wording puts it; it is never dropped.
    Placement: the entity itself, an existing relationship condition on that table, or a unique many-to-one chain.
    A negation inside the requirement's quote applied to an entity-level condition is ambiguous -> asked."""
    low = re.sub(r"\s+", " ", req.lower())
    for r in (plan or {}).get("requirements") or []:
        conds, q = r.get("conditions"), r.get("quote")
        if r.get("evidence") != "VERIFIED_AVAILABLE" or not conds or not isinstance(q, str) or re.sub(r"\s+", " ", q.strip().lower()) not in low:
            continue
        if _measure_scoped(plan, r):
            continue                                              # a condition of one aggregate among several: _measure_conditions
        negated = any(_NEGATOR.match(w) or w.lower().endswith("n't") for w in re.findall(r"[A-Za-z][A-Za-z']*", q))
        for cond in conds[:4]:
            if not (isinstance(cond, (list, tuple)) and len(cond) == 3 and isinstance(cond[0], str) and cond[1] in ("eq", "ne")):
                continue
            col, op, val = cond
            t, _, n = col.rpartition(".")
            if t not in view.tables or n not in view.cols(t):
                continue
            ex = next((e for e in c.existence if e.related_table == t), None) \
                or next((e for e in c.existence if t in [h.to_table for h in e.path]), None)      # a table on the way: same related row
            if t == base:
                preds = c.predicates
            elif ex is not None:
                preds = ex.predicates
            else:
                path = _many_to_one(view, base, t)
                if not path or c.dedup:
                    continue
                ex = Existence(polarity="EXISTS", related_table=t, path=path)
                preds = ex.predicates
            if any(p.column == col for p in preds):
                continue                                          # the user's own wording already decided this column
            if negated and (ex is None or ex.polarity == "EXISTS"):
                said = bool_stated(n, q) if isinstance(val, bool) and op == "eq" else None
                if said in (True, False):                          # the user's own words state the value ("not cancelled" -> false)
                    val = said
                    c.repairs.append(f"'{q}': {n} = {str(val).lower()} read from your wording")
                else:
                    rq = need("predicate", q); rq.status = "ambiguous"
                    Q.append(f"'{q}' states a condition on {n.replace('_', ' ')} together with a negation. Should the result keep rows where it is {val}, or the opposite?")
                    continue
            rq = need("predicate", q)
            preds.append(Predicate(column=col, op=op, value=val, req=rq.id)); rq.status = "bound"
            if ex is not None and ex not in c.existence:
                ex.req = rq.id; c.existence.append(ex)
            c.repairs.append(f"'{q}' bound to {col} {CMP[op]} {val!r} (schema evidence)")


def _reconcile_literal(c: Canon, col: str, v: str, req: str, view: View, scope) -> str | None:
    """A planner literal on a categorical column that is not a stored value: the stored value it verifiably names
    (exact / verified alias of the SAME column), or None when a verified mapping of the user's own words binds that column
    (the alias binder adds the predicate). Otherwise unchanged (the consistency check asks)."""
    vals = view.categories.get(col)
    if not vals or v in vals:
        return v
    g = ground_value(v, view, scope)
    if g["status"] in ("EXACT_MATCH", "VERIFIED_ALIAS") and g["resolved"]["column"] == col:
        c.repairs.append(f"{col} value {v!r} -> stored value {g['resolved']['value']!r} ({g['status'].lower()})")
        return g["resolved"]["value"]
    if any(a[0] == col and re.search(rf"(?<![A-Za-z0-9_]){re.escape(t)}(?![A-Za-z0-9_])", req, re.I) for t, a in (view.aliases or {}).items()):
        c.repairs.append(f"planner value {v!r} for {col} replaced by the verified mapping of your wording")
        return None
    return v


def _ground_aliases(c: Canon, req: str, view: View, base: str, plan: dict, need, Q) -> None:
    """Verified business aliases ("credit cards" -> credit_products.product_type = 'Credit Card'), bound only against the
    authorized catalogue, the trusted service identity and the revision the plan was approved against (ATG 0945b69)."""
    if not view.aliases or not view.identity:
        return
    from .canonical_grounding import resolve_categorical_value
    ident = view.identity
    who = f"{ident.get('dataset')}/{ident.get('role')}/{ident.get('permissions')}"
    auth = {t: {"columns": m.get("columns") or []} for t, m in view.tables.items()}
    taken = []
    for term in sorted(view.aliases, key=len, reverse=True):
        m = re.search(rf"(?<![A-Za-z0-9_]){re.escape(term)}(?![A-Za-z0-9_])", req, re.I)
        if not m or any(a <= m.start() < b for a, b in taken):
            continue
        taken.append((m.start(), m.end()))
        r = need("predicate", term)
        res = resolve_categorical_value(term, auth, view.categories, aliases=view.aliases, tenant_id=who, expected_tenant=who,
                                        metadata_revision=ident.get("metadata"), expected_revision=plan.get("schema_sha") or ident.get("metadata"))
        if res["status"] in ("STALE_METADATA", "UNAUTHORIZED_TENANT"):
            r.status = "unbound"; Q.append("The authorized data changed since this request was planned. Please start the request again."); continue
        hit = res.get("resolved")
        if not hit:
            r.status = "ambiguous"; Q.append(f"Which stored value does '{term}' mean?"); continue
        rel, col, val = hit["relation"], hit["column"], hit["value"]
        from .canonical_grounding import VERIFIED_CREDIT_ALIASES
        op = "eq" if term in VERIFIED_CREDIT_ALIASES else value_polarity(req, term)
        if op is None or (op == "ne" and rel != base):
            r.status = "ambiguous"; Q.append(f"Should the result include only {col} = {val!r} ('{term}'), or exclude it?"); continue
        if op == "ne":
            if not any(p.column == col and p.op == "ne" and p.value == val for p in c.predicates):
                c.predicates.append(Predicate(column=col, op="ne", value=val, req=r.id))
            r.status = "bound"; c.repairs.append(f"'{term}' excluded: {col} <> {val!r} (verified mapping); rows with no value are also excluded"); continue
        if rel == base:
            if not any(p.column == col and p.op == "eq" and p.value == val for p in c.predicates):
                c.predicates.append(Predicate(column=col, op="eq", value=val, req=r.id))
        else:
            if any(e.related_table == rel and any(p.column == col and p.value == val for p in e.predicates) for e in c.existence):
                r.status = "bound"; continue
            paths = _pick_path(view.paths(base, rel), plan, view)
            if len(paths) != 1:
                r.status = "ambiguous" if paths else "unbound"
                Q.append(f"How is {rel} related to {base} for '{term}'?"); continue
            c.existence.append(Existence(polarity="EXISTS", related_table=rel, path=paths[0], req=r.id,
                                         predicates=[Predicate(column=col, op="eq", value=val)]))
        r.status = "bound"; c.repairs.append(f"'{term}' bound to {col} = {val!r} (verified alias)")

_SHOW_CLAUSE_END = re.compile(r"\s(?:of|for|from|where|that|who|whose|in|at|with|registered|having)\s+(?:the|all|those|each|every|our|my|these)\b|\s(?:where|whose|who|that)\b", re.I)
_SHOW_OPENER = re.compile(r"^\s*(?:please\s+)?(?:give me|show me|show|list|return|provide|display|tell me)\b", re.I)
_ID_WORDS = re.compile(r"\b(ids?|identifiers?|keys?|numbers?)\b", re.I)


def _requested_columns(req: str, base: str, view: View, used: set[str]) -> list[str]:
    """A record list that names the columns it wants ("the names and species of ...") shows exactly those columns, not the key:
    the words before the first scoping phrase are matched to columns of the entity that are not already filters."""
    if not _SHOW_OPENER.match(req):
        return []
    end = _SHOW_CLAUSE_END.search(req)
    clause = req[:end.start()] if end else ""
    if not clause or _ID_WORDS.search(clause):
        return []
    words = re.findall(r"[A-Za-z][A-Za-z-]*", clause)
    out = []
    for n in view.cols(base):
        keys = _toks(n)
        if keys and f"{base}.{n}" not in used and any(_col_word(w, keys) is True for w in words):
            out.append(f"{base}.{n}")
    return out


def _canonicalize(plan: dict, view: View, ledger: "Ledger | None" = None) -> Decision:
    token = _LEX.set(_verified_lexicon(plan, view))
    try:
        return _canonicalize_inner(plan, view, ledger)
    finally:
        _LEX.reset(token)


def _canonicalize_inner(plan: dict, view: View, ledger: "Ledger | None" = None) -> Decision:
    req = plan.get("user_request") or (plan.get("deliverable") or {}).get("statement") or plan.get("objective") or ""
    contract = plan.get("contract") or {}
    typed = plan.get("analytical_constraints") or {}
    selected = list(plan.get("selected_tables") or [])
    c = Canon(request=req, authorization_revision=str(plan.get("schema_sha", "")))
    rid = iter(f"R{i}" for i in range(1, 100))
    Q, LIM = [], []

    def need(kind, text, source="user"):
        r = Requirement(id=next(rid), kind=kind, text=text, source=source); c.requirements.append(r); return r

    # -- output entity: the table the request is about (planner evidence for the base, else request words)
    measure_tables = {m["column"].rpartition(".")[0] for m in typed.get("measures") or []}
    group_tables = {g.rpartition(".")[0] for g in typed.get("group_by") or []}
    candidates = sorted(measure_tables | group_tables) or selected[:1]
    words = set(_toks(req))
    related_words = set(_toks(" ".join(r.get("related_entity", "") for r in contract.get("relationship_conditions") or [])))
    stated = [t for t in candidates if t in view.tables and set(_toks(t.split(".")[1])) <= words]
    named = [t for t in _phrase_tables(req, view) if not set(_toks(t.split(".")[1])) <= related_words]
    fact = sorted(measure_tables)[0] if len(measure_tables) == 1 else None
    if fact in view.tables and group_tables - {fact} and all(_many_to_one(view, fact, g) for g in group_tables - {fact}):
        stated = [fact]                   # "add up the day rates for each kind of kit": rows are the measured table's, grouped through FKs
    if candidates and not any(t in view.tables for t in candidates):
        base = None                       # the planner's entity is not authorized evidence: never re-guess another table by name
    else:
        base = (stated or [t for t in candidates if t in view.tables] or named or [None])[0]
    if base not in view.tables:
        r = need("output", "the entity the request is about")
        r.status, r.note = "unbound", "no authorized table matches the requested entity"
        Q.append("Which data should this be answered from? I could not match the requested entity to authorized data.")
        return Decision(canon=c, questions=Q)
    c.entity, c.entity_key = base, view.pk(base)

    # -- requested output type (user's wording first; the contract is a paraphrase)
    ro = need("output", req[:80])
    bare = _THRESH.sub(" ", req)
    record_cue = re.search(r"\b(records?|rows?|identifiers?|ids?|entries|list)\b", re.sub(r"\b(one|a single|exactly one) (summary )?row\b", " ", bare, flags=re.I), re.I)
    if re.search(r"\b(one|a single|exactly one) (summary )?row\b", req, re.I):
        c.output = "grouped" if typed.get("group_by") and contract.get("output_grain") == "one_row_per_group" else "scalar"
    elif _GROUPS.search(req) or (typed.get("group_by") and not record_cue and re.match(r"\s*(which|what)\b", req, re.I)):
        c.output = "grouped"
    elif _COUNT.search(req) and not typed.get("group_by"):
        c.output = "scalar"
    elif record_cue or contract.get("task_type") == "list_entities":
        c.output = "records"
    elif _COUNT.search(req) or contract.get("output_grain") == "single_row":
        c.output = "scalar" if not (contract.get("output_grain") == "one_row_per_group" and typed.get("group_by")) else "grouped"
    else:
        c.output = "grouped" if typed.get("group_by") else "scalar"
    ro.status = "bound"
    planner_kind = ("grouped" if typed.get("group_by") and typed.get("measures") else "scalar" if typed.get("measures") else "records")
    if typed and planner_kind != c.output:
        c.repairs.append(f"output type restored to {c.output} (the planner's calculation produced {planner_kind})")

    # -- dimensions (grouped output / eligibility grouping) from planner evidence on the base entity
    dims = []
    for g in typed.get("group_by") or []:
        if g.rpartition(".")[0] == base:
            dims.append(g)
        elif c.output == "grouped" and g.rpartition(".")[0] in view.tables and g.rpartition(".")[2] in view.cols(g.rpartition(".")[0]):
            path = _many_to_one(view, base, g.rpartition(".")[0])
            if path:                      # each row of the entity has at most one value: grouping by it cannot duplicate rows
                dims.append(g); c.dimension_paths[g] = path
                c.assumptions.append(f"grouped by {g.rpartition('.')[0].split('.')[1]}.{g.rpartition('.')[2]} through "
                                     + " -> ".join([base] + [h.to_table for h in path]) + "; rows without one are not shown")
    if c.output == "grouped":
        if not dims:
            r = need("output", "the grouping of the result"); r.status = "ambiguous"
            Q.append("Which field should the result be grouped by?")
        c.dimensions = dims

    # -- outer predicates: planner evidence on the base table, normalized; user literals override
    for f in typed.get("filters") or []:
        t = f["column"].rpartition(".")[0]
        if t != base:
            continue                      # predicates on other tables are scoped by existence below, never applied outside
        op, v = f["operation"], f.get("value")
        if op in ("is_null", "not_null") and v is not None:
            c.repairs.append(f"dropped malformed null test on {f['column']} (not stated by the user)")
            continue
        if op in ("is_null", "not_null") and not _traceable(f, req, contract):
            c.repairs.append(f"dropped unrequested null test {f['column']} {op}")
            continue
        if op in ("eq", "ne") and isinstance(v, str):
            v = _reconcile_literal(c, f["column"], v, req, view, [base])
            if v is None:
                continue
        if op == "eq" and isinstance(v, bool):
            ckeys = [x for x in _toks(f["column"].rpartition(".")[2]) if x not in _BOOL_NOISE]
            if ckeys and aside_state(req, ckeys) == "aside":
                # "including cancelled ones" / "regardless of whether it was cancelled": the condition is set aside, not a filter
                c.repairs.append(f"not applied: {f['column'].rpartition('.')[2]} condition set aside by your wording")
                continue
        user = _literal_for(f["column"], req, view) if op == "eq" and isinstance(v, bool) else None
        if user is not None and user.value != v:
            c.repairs.append(f"{f['column']} = {str(user.value).lower()} from your wording (plan had {str(v).lower()})"); v = user.value
        elif not _traceable(f, req, contract):
            c.assumptions.append(f"condition proposed by the planner, not stated in your words: {f['column']} {op}" + (f" {v!r}" if v is not None else ""))
        c.predicates.append(Predicate(column=f["column"], op=op, value=v))

    # -- existence / non-existence (contract polarity, corrected by the user's own negation wording)
    rel_conds = [r for r in contract.get("relationship_conditions") or []]
    have = {tuple(_phrase_tables(r.get("related_entity", ""), view, exclude=(base,))) for r in rel_conds}
    for m in _EXIST_PHRASE.finditer(req):                    # an existence the request STATES but the draft did not carry
        words = m["phrase"].strip()
        found = _phrase_tables(words, view, exclude=(base,))
        if len(found) == 1 and (found[0],) not in have and not aside_state(req, _toks(found[0].split('.')[1])):   # "including those without X" sets X aside
            kind = "NOT_EXISTS" if m["neg"] else "EXISTS"
            rel_conds.append({"kind": kind, "related_entity": words}); have.add((found[0],))
            c.repairs.append(f"relationship '{kind} {found[0].split('.')[1]}' read from your wording")
    for rc in rel_conds:
        if set(_toks(base.split(".")[1])) <= set(_toks(rc.get("related_entity", ""))) and not _phrase_tables(rc.get("related_entity", ""), view, exclude=(base,)):
            c.repairs.append(f"dropped self-referential condition '{rc.get('kind')} {rc.get('related_entity')}'")
            continue
        rel = _phrase_tables(rc.get("related_entity", ""), view, exclude=(base,))
        colhit = [n for n in view.cols(base) if set(_toks(n)) and set(_toks(n)) <= set(_toks(rc.get("related_entity", "")))]
        if not rel and len(colhit) == 1:
            r = need("predicate", f"{rc.get('kind')} {rc.get('related_entity')}")
            op = "not_null" if _EXCLUDE_NONE.search(req) or rc.get("kind") == "EXISTS" else "is_null"
            c.predicates.append(Predicate(column=f"{base}.{colhit[0]}", op=op, req=r.id)); r.status = "bound"
            c.repairs.append(f"'{rc.get('related_entity')}' is the {colhit[0]} column, not a related entity: {op}")
            continue
        if not rel:
            r = need("existence", f"{rc.get('kind')} {rc.get('related_entity')}", "user")
            r.status = "unbound"; Q.append(f"Which data represents '{rc.get('related_entity')}'?"); continue
        r = need("existence", f"{rc.get('kind')} {rc.get('related_entity')}")
        if len(rel) > 1:
            r.status = "ambiguous"; Q.append(f"Which of {', '.join(rel)} is meant by '{rc.get('related_entity')}'?"); continue
        polarity = "NOT_EXISTS" if _NEG.search(req) else rc.get("kind", "EXISTS")
        if polarity != rc.get("kind"):
            c.repairs.append(f"existence polarity set to {polarity} from your wording")
        paths = _plan_paths(plan, base, rel[0]) or _pick_path(view.paths(base, rel[0]), plan, view)
        if len(paths) != 1:
            r.status = "ambiguous" if paths else "unbound"
            Q.append(f"How is {rel[0]} related to {base}? " + ("Several declared paths exist." if paths else "No declared relationship is authorized."))
            continue
        e = Existence(polarity=polarity, related_table=rel[0], path=paths[0], req=r.id)
        # inner predicates: planner filters on the related table + user literals about related columns
        for f in typed.get("filters") or []:
            if f["column"].rpartition(".")[0] == rel[0]:
                user = _user_predicate(f, req, view)
                malformed = f["operation"] in ("is_null", "not_null") and f.get("value") is not None
                if user:
                    e.predicates.append(user)
                elif _traceable(f, req, contract) or f["operation"] not in ("is_null", "not_null"):
                    # the user named this column, or a well-formed planner condition: kept (malformed ones are asked about below)
                    val = f.get("value")
                    if f["operation"] in ("eq", "ne") and isinstance(val, str):
                        val = _reconcile_literal(c, f["column"], val, req, view, [rel[0]])
                        if val is None:
                            continue
                    if not _traceable(f, req, contract):
                        c.assumptions.append(f"condition on related {rel[0]} proposed by the planner: {f['column']} {f['operation']} {val!r}")
                    e.predicates.append(Predicate(column=f["column"], op=f["operation"], value=val))
                else:
                    c.repairs.append(f"dropped unrequested null test on related {rel[0]}: {f['column']} {f['operation']}")
        for col in _column_mentions(req, view, [rel[0]]):
            if not any(p.column == col for p in e.predicates):
                p = _literal_for(col, req, view)
                if p:
                    e.predicates.append(p)
        bad = [p for p in e.predicates if p.op in ("is_null", "not_null") and p.value is not None]
        if bad:
            r.status = "ambiguous"; Q.append(f"What condition on {bad[0].column.rpartition('.')[2].replace('_', ' ')} should the related {rel[0].split('.')[1].replace('_', ' ')} meet?")
            continue
        c.existence.append(e); r.status = "bound"

    _apply_conditions(c, plan, view, req, base, need, Q)
    _merge_chains(c)

    # -- numeric comparisons stated by the user, scoped to the relation they name
    consumed = []
    preq = _parse_form(req)
    for t, p, span in _request_comparisons(preq, view, [base] + [e.related_table for e in c.existence]):
        consumed.append(span)
        target = c.predicates if t == base else next(e.predicates for e in c.existence if e.related_table == t)
        same = [q for q in target if q.column == p.column and q.op == p.op]
        if same and same[0].value != p.value:
            c.repairs.append(f"{p.column} {p.op} set to {p.value} from your wording (plan had {same[0].value})"); same[0].value = p.value
        elif not same:
            target.append(p)
            if t != base or typed:
                c.repairs.append(f"restored your condition {p.column} {CMP[p.op]} {p.value}")
        r = need("predicate", preq[span[0]:span[1]]); r.status = "bound"

    # -- group-level thresholds stated by the user ("at least five observations", "at least two records in households")
    for m in _THRESH.finditer(preq):
        if any(a <= m.start() < b for a, b in consumed):
            continue                                   # a column comparison, not a group size
        n = int(_WORD_NUM.get(m[2].lower(), m[2]) if not m[2].isdigit() else m[2])
        if n == 1 and m[1].lower() in ("at least", "no fewer than"):
            continue                                   # "at least one X" is an existence condition (contract), not a group size
        noun = m[3]
        after = preq[m.end():m.end() + 60]
        r = need("group_condition", m[0].strip())
        rel = _phrase_tables(noun + " " + after.split("?")[0], view, exclude=(base,))
        if c.output == "records" and not dims:
            r.status = "ambiguous"; Q.append(f"Which grouping does '{m[0].strip()}' apply to?"); continue
        if rel:
            if len(rel) > 1:
                r.status = "ambiguous"; Q.append(f"Which of {', '.join(rel)} should be counted?"); continue
            fk = [h for h in view.edges() if h.from_table == base and h.to_table == rel[0] and [b for _, b in h.pairs] == view.pk(rel[0])]
            if len(fk) != 1:
                r.status = "unsupported"; LIM.append(f"counting distinct {rel[0]} needs one declared key from {base}; not available")
                continue
            agg, col = "count_distinct", f"{base}.{fk[0].pairs[0][0]}"
            c.repairs.append(f"count distinct {rel[0].split('.')[1]} (by {fk[0].pairs[0][0]}), not {base.split('.')[1]} rows")
        else:
            agg, col = "count_rows", None
        scope = "eligibility" if c.output == "records" else "having"
        if scope == "having" and not c.dimensions:
            r.status = "unsupported"; LIM.append(f"'{m[0].strip()}' on a single overall result is not supported"); continue
        c.group_conditions.append(GroupCondition(scope=scope, group_by=dims if scope == "eligibility" else c.dimensions, aggregate=agg,
                                                 column=col, op=_THRESH_OP[m[1].lower()], value=n, req=r.id))
        r.status = "bound"
        if scope == "eligibility" and typed.get("measures"):
            c.repairs.append("group sizes used to select records, not reported as grouped counts")

    # -- measures (scalar / grouped); a planner count of the base PK is a row count
    if c.output != "records":
        for mm in typed.get("measures") or []:
            t, _, name = mm["column"].rpartition(".")
            if t != base:
                r = need("measure", f"{mm['operation']}({mm['column']})", "assumption"); r.status = "unsupported"
                LIM.append(f"measure on {t} is not on the requested entity {base}"); continue
            if mm["operation"] == "count" and name in c.entity_key:
                c.measures.append(Measure(op="count_rows"))
            elif mm["operation"] == "count" and (null_stated(name, req) in ("keep", "is_null") or not (set(_toks(name)) & {_stem(w) for w in _toks(req)} | set(_toks(name)) & set(_toks(req)))):
                # "Count payments": the user counts the entity; a planner COUNT(<other column>) would count its non-null
                # values instead. The entity count is kept (the identity guard then requires a visible key).
                c.measures.append(Measure(op="count_rows"))
                c.repairs.append(f"counting {base.split('.')[1]} (entities), not non-null values of {name}")
            else:
                c.measures.append(Measure(op=mm["operation"], column=mm["column"]))
        asked = _request_measures(req, base, view)
        if not c.measures and asked:
            c.measures = [Measure(op=m.op, column=m.column) for m in asked]
        if c.output == "scalar" and not c.measures and (_COUNT.search(req) or contract.get("aggregation") in ("count", "count_distinct")):
            c.measures.append(Measure(op="count_rows"))
        for m in c.measures:                                         # names the user gave, matched by operation and column
            hit = next((a for a in asked if a.name and a.op == m.op and (a.column == m.column or a.column is None)), None)
            if hit:
                m.name = hit.name
        labels = list(dict.fromkeys([x[1].lower() for rx in (_NAME_GLOBAL, _NAME_IDENT, _NAME_PREFIX) for x in rx.finditer(req)
                                     if not _is_value_word(x[1], view)]
                                    + [x[1].strip() for x in _NAME_QUOTED.finditer(req) if not _is_value_word(x[1].strip(), view)]))
        labels = [x for i, x in enumerate(labels) if not any(x != y and x.lower() == y.lower() and y != y.lower() for y in labels)]  # keep the cased form
        listed = _label_list(req)
        outs = [("dim", d) for d in c.dimensions] + [("measure", m) for m in c.measures]
        if listed and len(listed) in (len(outs), len(c.measures)) and all(_IDENT.match(x) or _LABEL.match(x) for x in listed):
            targets = outs if len(listed) == len(outs) else [("measure", m) for m in c.measures]
            for (kind, o), lab in zip(targets, listed):
                if kind == "dim":
                    if lab != o.rpartition(".")[2]:
                        c.dimension_names[o] = lab
                else:
                    o.name = lab
            r = need("output", "column labels " + " ".join(listed)); r.status = "bound"
            c.repairs.append("columns labelled as you listed them: " + ", ".join(listed))
            labels = []
        elif not listed and len(labels) >= 2 and len(labels) == len(outs) and (anchored := _anchor_order(req, outs, view)) is not None:
            for (kind, o), lab in zip(anchored, labels):
                if kind == "dim":
                    c.dimension_names[o] = lab
                else:
                    o.name = lab
            by_pos = [o for kind, o in anchored if kind == "measure"]
            if len(by_pos) == len(c.measures):
                c.measures = by_pos                          # the result lists measures in the order the request describes them
            r = need("output", "column labels " + " ".join(labels)); r.status = "bound"
            c.repairs.append("columns labelled in the order you described them: " + ", ".join(labels))
            labels = []
        elif listed:
            r = need("output", "column labels " + " ".join(listed)); r.status = "ambiguous"
            Q.append(f"Which result columns should be labelled {', '.join(repr(x) for x in listed)}?")
            labels = []
        if len(c.measures) == 1 and not c.measures[0].name and len(labels) == 1:
            c.measures[0].name = labels[0]
            c.repairs.append(f"output named '{labels[0]}' as you asked")
        elif labels and len(c.measures) > 1 and not all(m.name for m in c.measures):
            r = need("output", ", ".join(labels)); r.status = "ambiguous"
            Q.append(f"Which result should be named {', '.join(repr(x) for x in labels)}?")
        spec = [x.get("name") for x in (plan.get("output_spec") or {}).get("columns") or [] if isinstance(x, dict)]
        spec = [x for x in spec if x and _IDENT.match(x) and f"{base}.{x}" not in {f"{base}.{d.rpartition('.')[2]}" for d in c.dimensions}
                and x not in {d.rpartition('.')[2] for d in c.dimensions}]
        if len(spec) == len(c.measures) and not any(m.name for m in c.measures):   # naming only (presentation), from the plan's output spec
            for m, n in zip(c.measures, spec):
                m.name = n
        pol = _null_policy(req)
        if pol:
            tgt = [m for m in c.measures if m.op in ("avg", "sum") and m.column]
            if len(tgt) == 1:
                r = need("measure", pol[0]); r.status = "bound"
                tgt[0].null_as = pol[1]
                c.repairs.append(f"missing {tgt[0].column.rpartition('.')[2]} values count as {pol[1]} (your wording)")
        rd = _rounding(req)
        if rd:
            r = need("measure", rd[0]); r.status = "bound"
            for m in c.measures:
                if m.op in ("avg", "sum", "min", "max") and m.column:
                    m.round_to = rd[1]
        if c.output == "grouped" and c.group_conditions and re.match(r"\s*(which|what)\b", req, re.I) and not \
                any(rx.search(req) for rx, _ in _AGG_WORDS) and not re.search(r"\b(how many|count|number)\b", _THRESH.sub(" ", req), re.I):
            c.measures = []                         # "which groups ... at least N": the answer is the qualifying groups
            c.repairs.append("result lists the qualifying groups only")
        for rx, op in _AGG_WORDS:
            if rx.search(req):
                r = need("measure", rx.search(req)[0])
                if op == "unsupported":
                    r.status = "unsupported"; LIM.append(f"'{rx.search(req)[0]}' cannot be computed reliably by this system yet")
                elif any(m.op == op for m in c.measures):
                    r.status = "bound"
                elif len(c.measures) == 1 and c.measures[0].column and c.measures[0].op not in ("count_distinct",):
                    c.repairs.append(f"measure {c.measures[0].op} -> {op} on {c.measures[0].column} (your wording)")
                    c.measures[0].op = op; r.status = "bound"
                else:
                    r.status = "ambiguous"; Q.append(f"Which value should the {rx.search(req)[0]} be computed over?")
                break
        else:
            unstated = [m for m in c.measures if m.op in ("sum", "avg", "max", "min")]
            if unstated:                                # the user stated no calculation; the planner chose one -> ask, never assume
                m = unstated[0]
                r = need("measure", f"calculation over {m.column.rpartition('.')[2]}"); r.status = "ambiguous"
                Q.append(f"Which calculation should be applied to {m.column.rpartition('.')[2]}: total, average, highest or lowest?")
        if not c.measures and not (c.output == "grouped" and c.group_conditions):
            r = need("measure", "what to compute"); r.status = "ambiguous"; Q.append("What should be computed for the result?")
    else:
        c.projection = [f"{base}.{k}" for k in c.entity_key] + [d for d in dims if f"{base}.{d.rpartition('.')[2]}" not in
                                                                 {f"{base}.{k}" for k in c.entity_key}]
        asked_cols = _requested_columns(req, base, view, {p.column for p in c.predicates} | set(c.dimensions))
        if asked_cols:
            c.projection = asked_cols
            c.repairs.append("columns shown as you listed them: " + ", ".join(x.rpartition(".")[2] for x in asked_cols))
        if not c.entity_key:
            r = need("output", "record identity"); r.status = "unsupported"
            LIM.append(f"{base} has no declared key to identify records")

    # -- one-row-per-entity rules: carried, never dropped
    d = typed.get("deduplicate")
    if d and not _DEDUP_STATED.search(req):                     # a planner-proposed rule the request never states
        c.repairs.append("dropped an unrequested one-row-per-entity rule proposed by the planner")
        d = None
    if d or _DEDUP.search(req):
        r = need("dedup", (_DEDUP.search(req)[0] if _DEDUP.search(req) else "deduplication"), "user" if _DEDUP.search(req) else "assumption")
        if d and all(k.rpartition(".")[0] == base for k in d["keys"] + d["order"]):
            c.dedup = Dedup(keys=d["keys"], order=d["order"], descending=d["descending"], req=r.id); r.status = "bound"
        else:
            r.status = "ambiguous"; Q.append("Which field identifies each entity to be counted once, and which row should be kept?")

    # -- explicit categorical values of in-scope columns (authorized values only; never invented)
    lowered = f" {req.lower()} "
    for col, values in (view.categories.items() if ledger is None else ()):   # with a verified ledger, values come from its evidence-bound items
        t = col.rpartition(".")[0]
        for v in values:
            if isinstance(v, str) and len(v) > 2 and f" {v.lower()} " in lowered:
                g = ground_value(v, view, [base] + [e.related_table for e in c.existence])   # ATG: authorized, visible, unambiguous
                if g["status"] == "AMBIGUOUS_MATCH":
                    r = need("category", v); r.status = "ambiguous"
                    Q.append(f"'{v}' matches several stored values: " + ", ".join(f"{x['column']} = {x['value']!r}" for x in g["candidates"][:4]) + ". Which one?")
                    continue
                if g["status"] not in ("EXACT_MATCH", "VERIFIED_ALIAS") or g["resolved"]["column"] != col:
                    continue
                r = need("category", v)
                scope_preds = c.predicates if t == base else next((e.predicates for e in c.existence if e.related_table == t), None)
                if scope_preds is None:
                    r.status = "unbound"; Q.append(f"'{v}' is a value of {col}, which this plan does not use. Should it filter the result?")
                    continue
                op = value_polarity(req, v)
                if op != "eq":
                    if op is None or any(p.column == col for p in scope_preds):
                        r.status = "ambiguous"; Q.append(f"Should the result include only {col} = {v!r}, or exclude it?"); continue
                    scope_preds.append(Predicate(column=col, op="ne", value=v, req=r.id))
                    c.repairs.append(f"restored the requested exclusion {col} <> {v!r}; rows with no value are also excluded"); r.status = "bound"
                    continue
                if any(p.column == col and p.op == "eq" and str(p.value).lower() == v.lower() for p in scope_preds):
                    r.status = "bound"; continue
                other = [p for p in scope_preds if p.column == col and p.op == "eq"]
                if other and all(str(p.value).lower() in lowered.lower() for p in other):
                    r.status = "ambiguous"; Q.append(f"Should {col.rpartition('.')[2].replace('_', ' ')} be '{v}'? Your request also names another value.")
                    continue
                for p in other:                       # an unstated planner value never overrides the value the user named
                    scope_preds.remove(p); c.repairs.append(f"{col} = {p.value!r} (planner) replaced by your value '{v}'")
                scope_preds.append(Predicate(column=col, op="eq", value=v, req=r.id))
                c.repairs.append(f"restored the requested value '{v}' on {col}"); r.status = "bound"

    # -- stated periods: BOTH bounds are enforced on the bound date column (deterministic, from the user's words)
    stated = periods(req)
    for start, end, ev in stated:
        r = need("temporal", ev)
        scopes = [(base, c.predicates)] + [(e.related_table, e.predicates) for e in c.existence]
        dcols = []
        for t, preds in scopes:
            dcols += [(t, preds, p.column) for p in preds if isinstance(p.value, str) and re.match(r"\d{4}-\d{2}-\d{2}", p.value)
                      and (t, preds, p.column) not in dcols]
        if ledger:
            for it in ledger.items:
                if it.kind == "temporal" and it.temporal_column and _in_request(it.evidence, req) and \
                        set(_toks(ev)) & set(_toks(it.evidence)) and _names_column(it.evidence, it.temporal_column):
                    t = it.temporal_column.rpartition(".")[0]
                    preds = next((pp for tt, pp in scopes if tt == t), None)
                    if preds is not None and it.temporal_column.rpartition(".")[2] in view.cols(t) and \
                            not any(x[2] == it.temporal_column for x in dcols):
                        dcols.append((t, preds, it.temporal_column))
        if not dcols:
            dates = [n for n, m in view.cols(base).items() if any(x in m.get("data_type", "").lower() for x in ("date", "timestamp"))]
            if len(dates) == 1:
                dcols = [(base, c.predicates, f"{base}.{dates[0]}")]
                c.repairs.append(f"'{ev}' applied to {base}.{dates[0]}, the only date of {base}")
        if len({x[2] for x in dcols}) != 1:
            r.status = "ambiguous"
            Q.append(f"Which date should '{ev}' apply to?" if dcols or True else "")
            continue
        t, preds, col = dcols[0]
        on = [p for p in preds if p.column == col]
        lo = [p for p in on if p.op in ("gt", "gte", "eq")]
        hi = [p for p in on if p.op in ("lt", "lte", "eq")]
        inside = lambda p: start <= str(p.value)[:10] < end or (p.op == "lt" and str(p.value)[:10] == end)
        if on and all(inside(p) for p in on) and lo and hi:
            r.status = "bound"; continue                  # the plan refines the period (e.g. a month-end date): kept
        for p in on:
            preds.remove(p)
        preds += [Predicate(column=col, op="gte", value=start, req=r.id), Predicate(column=col, op="lt", value=end, req=r.id)]
        c.repairs.append(f"'{ev}' enforced on {col} as [{start}, {end})" + (" (the plan had " + ", ".join(f"{p.op} {p.value}" for p in on) + ")" if on else ""))
        r.status = "bound"
    for t in contract.get("temporal_requirements") or []:
        if stated or periods(t):
            continue
        r = need("temporal", t)
        dated = [p for p in c.predicates + [q for e in c.existence for q in e.predicates]
                 if isinstance(p.value, str) and re.match(r"\d{4}-\d{2}-\d{2}", p.value)]
        if dated:
            r.status = "bound"; r.source = "assumption"
            c.assumptions.append(f"'{t}' interpreted by the planner as " + ", ".join(f"{p.column.rpartition('.')[2]} {p.op} {p.value}" for p in dated))
        else:
            r.status = "ambiguous"; Q.append(f"Which exact dates does '{t}' mean?")

    _ground_aliases(c, req, view, base, plan, need, Q)
    if ledger is not None:
        ledger = _scope_ledger(ledger, view, base, selected)
        _merge_ledger(c, ledger, req, view, base, plan, need, Q, LIM)
        if c.output == "records":
            # a record list shows the key; a grouping column appended from the draft is shown only when the request lists it
            key_cols = {f"{base}.{k}" for k in c.entity_key}
            extras = [x for x in c.projection if x not in key_cols]
            listed = lambda x: bool(re.search(rf"(\band\b|,|\bwith\b|\bplus\b|\balong with\b)\s+(the\s+)?{re.escape(x.rpartition('.')[2].split('_')[0])}", req, re.I))
            unlisted = [x for x in extras if not listed(x) or _QUALIFIER.search(req)]        # a column the request lists stays, whatever "only" qualifies
            if unlisted and re.search(r"\bonly\b", req, re.I):
                c.projection = [x for x in c.projection if x in key_cols or x not in unlisted]
                c.repairs.append("only the listed columns shown (your wording)")
            else:
                for x in unlisted:
                    r = need("output", "columns shown"); r.status = "ambiguous"
                    Q.append(f"Should {x.rpartition('.')[2].replace('_', ' ')} be shown next to the record identifiers?")
            if any(g.scope == "eligibility" for g in c.group_conditions) and (c.existence or c.predicates):
                r = need("group_condition", "group size population"); r.status = "ambiguous"
                Q.append("Should the group-size condition count all records in each group, or only those that meet your other conditions?")
    if ledger is not None and _QUALIFIER.search(req) and (c.existence or c.group_conditions or (c.output == "records" and len(c.projection) > len(c.entity_key))):
        # an exclusion or role qualifier ("except", "excluding", "omit", "used to group") may govern any clause nearby; the
        # approved plan cannot show which one, so a ledger-derived plan with an existence, group-size or extra-column item asks
        r = need("output", _QUALIFIER.search(req)[0]); r.status = "ambiguous"
        Q.append(f"Your request says '{_QUALIFIER.search(req)[0]}'. Which part of the request does it apply to?")
    if ledger is not None:
        for why in _plan_contract(c, req):
            r = need("output", why[:60]); r.status = "ambiguous"; Q.append(why)
    _measure_conditions(c, plan, view, req, base, need, Q)
    _coverage(c, req, view, ledger, need, Q, plan)
    _split_restricted_total(c, req)

    # -- every bound column must be visible to this reader; otherwise the requirement cannot be met (never silently dropped)
    refs = [p.column for p in c.predicates] + [q.column for e in c.existence for q in e.predicates] + c.dimensions + c.projection \
        + [m.column for m in c.measures if m.column] + [g.column for g in c.group_conditions if g.column] \
        + [x for g in c.group_conditions for x in g.group_by]
    for col in dict.fromkeys(refs):
        t, _, n = col.rpartition(".")
        if t in view.tables and n not in view.cols(t):
            r = need("predicate", col, "schema"); r.status = "unsupported"
            LIM.append(f"{n.replace('_', ' ')} on {t} is not available to you")

    if c.output == "records" and c.group_conditions and any(p for p in c.predicates):
        c.assumptions.append("group sizes are counted within the same population as the record filters")
    if any(g.scope == "eligibility" for g in c.group_conditions):
        c.assumptions.append("records with a missing grouping value belong to no group")
    return Decision(canon=c, questions=list(dict.fromkeys(Q))[:1], limitations=list(dict.fromkeys(LIM)))


_LATEST = re.compile(r"\b(latest|most recent|newest|last|largest|highest|biggest)\b", re.I)
_EARLIEST = re.compile(r"\b(earliest|first|oldest|smallest|lowest)\b", re.I)


def _plan_contract(c: Canon, req: str) -> list[str]:
    """Checks of the FINAL plan against the request's own wording (ledger path). Each returns a question when the plan
    carries a structure the request does not establish, instead of guessing."""
    out = []
    # 1. Boolean structure: the plan's predicates are a conjunction; "X below 3 or above 8" is not one
    for a, b in zip(re.split(r"\bor\b", req, flags=re.I)[:-1], re.split(r"\bor\b", req, flags=re.I)[1:]):
        if _CMP_ANY.search(a) and _CMP_ANY.search(b) and len(c.predicates) + sum(len(e.predicates) for e in c.existence) >= 2:
            out.append("Your request joins conditions with 'or', which I cannot apply together with the others. Which condition should I use?")
            break
    # 2. output names belong to their own calculation: a name belongs to the nearest calculation cue before it
    cues = sorted((mm.start(), o) for o, rx in _OP_CUES.items() for mm in rx.finditer(req))
    for m in c.measures:
        if not m.name:
            continue
        op = "count_rows" if m.op in ("count", "count_rows") else m.op
        for nm in re.finditer(rf"(?<![A-Za-z0-9_]){re.escape(m.name)}(?![A-Za-z0-9_])", req, re.I):
            before = [o for pos, o in cues if pos < nm.start()]
            if before and before[-1] != op and any(o == op for _, o in cues):
                out.append(f"Which calculation should be named '{m.name}'?")
                break
    # 3. dedup direction: latest-first versus earliest-first must be the one the request states
    if c.dedup:
        wording = re.sub(r"\b(first|last)\s+(half|quarter|\d+|week|month|year|day)s?\b", " ", req, flags=re.I)   # a period, not an order
        late, early = bool(_LATEST.search(wording)), bool(_EARLIEST.search(wording))
        if late != early and c.dedup.descending != late:
            out.append("Should I keep the latest or the earliest record for each one?")
    return out


_QUALIFIER = re.compile(r"\b(except|excepting|excluding|exclude|excludes|excluded|omit|omitting|omitted|leave out|leaving out|other than|apart from|but not|not including|used to|used for|to group|for grouping)\b", re.I)

_OP_CUES = {"sum": re.compile(r"\b(sum|sums|summed|total|totals|totalled|add(?:s|ed)? up|combined|altogether|aggregate)\b", re.I),
            "avg": re.compile(r"\b(average|mean|avg|typical)\b", re.I),
            "max": re.compile(r"\b(max|maximum|highest|largest|biggest|greatest|top)\b", re.I),
            "min": re.compile(r"\b(min|minimum|lowest|smallest|least)\b", re.I),
            "count_rows": re.compile(r"\b(count|counts|counted|number|how many|tally)\b", re.I),
            "count_distinct": re.compile(r"\b(distinct|unique|different)\b", re.I)}


_UNCHECKED = object()


def verify_measure(op: str, name: str | None, evidence: str, req: str, column=_UNCHECKED, key=()) -> str | None:
    """None when the extracted calculation, its operand column and its output name are stated in the request; else why not.
    `key` is the entity's key columns: counting them names the entity ("number of loans"), not the column."""
    if not _OP_CUES[op].search(evidence):
        return f"'{evidence}' does not state a {op.replace('_', ' ')} calculation"
    # the cue and the operand must sit in the SAME clause: "Sum fees, average principal" does not state avg(fee)
    segs = [x for x in re.split(r"[,;]|\band\b|\bthen\b|\bplus\b|\bwith\b", evidence, flags=re.I) if _OP_CUES[op].search(x)]
    evidence = " ".join(segs)
    if column is not _UNCHECKED and op in ("sum", "avg", "max", "min", "count_distinct"):
        t, _, n = (column or "").rpartition(".")
        if not n:
            if op != "count_distinct":
                return f"'{evidence}' does not say which column to {op}"
        elif not (op == "count_distinct" and n in key):
            table = _toks(t.rpartition(".")[2])
            # words that name the COLUMN: not generic, and not merely the table's own name ("loan" in loans.loan_id)
            words = [w for w in _toks(n) if w not in _GENERIC and not any(_root(w, x) for x in table)]
            if not words or not any(_col_word(w, words) is True for w in re.findall(r"[A-Za-z][A-Za-z-]*", evidence)):
                return f"'{evidence}' does not name {n}, the column the extraction would {op.replace('_', ' ')}"
    if name and not re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", req, re.I):
        return f"the output name '{name}' is not in the request"
    return None


def _names_column(evidence: str, column: str) -> bool:
    """The quote contains a word naming the column itself: not generic, and not merely the table's own name."""
    t, _, n = column.rpartition(".")
    table = _toks(t.rpartition(".")[2])
    words = [w for w in _toks(n) if w not in _GENERIC and not any(_root(w, x) for x in table)]
    return bool(words) and any(_col_word(w, words) is True for w in re.findall(r"[A-Za-z][A-Za-z-]*", evidence))


_SHAPE = {"scalar": re.compile(r"\b(how many|number of|count|counts|total|sum|average|mean|maximum|minimum|highest|lowest|largest|smallest)\b", re.I),
          "grouped": re.compile(r"\b(per|by|for each|each|grouped|breakdown|broken down)\b", re.I),
          "records": re.compile(r"\b(list|show|which|return|give|find|display|who|what are|name)\b", re.I)}


def _shape_stated(shape: str, req: str) -> bool:
    """The request's wording supports the answer shape (an extractor may not re-shape the answer on its own authority)."""
    if shape == "records":
        return bool(_SHAPE["records"].search(req)) and not _SHAPE["scalar"].search(req)
    return bool(_SHAPE[shape].search(req))


def _merge_ledger(c: Canon, ledger: Ledger, req: str, view: View, base: str, plan: dict, need, Q, LIM):
    """Verified ledger items are the primary requirement source; unverifiable items stay as blocking requirements."""
    for u in ledger.uncertainties:
        if _in_request(u, req):
            r = need("output", u); r.status = "ambiguous"; Q.append(f"How should '{u}' be applied?")
    typed_ = (plan.get("analytical_constraints") or {}).get("group_by") or []
    dims_ = [g for g in typed_ if g.rpartition(".")[0] == base]
    if dims_ and _SHAPE["grouped"].search(req) and ledger.output_type == "scalar" and ledger.entity == base:
        r = need("output", req[:80]); r.status = "ambiguous"
        Q.append("Should the answer be one row per group or a single value?")
    elif ledger.output_type == "grouped" and ledger.entity == base and not dims_:
        r = need("output", req[:80]); r.status = "ambiguous"
        Q.append("Which field should the result be grouped by?")
    elif ledger.output_type != c.output and ledger.entity == base and not _shape_stated(ledger.output_type, req):
        r = need("output", req[:80]); r.status = "ambiguous"
        Q.append(f"Should the answer be {'a single value' if ledger.output_type == 'scalar' else 'one row per group' if ledger.output_type == 'grouped' else 'a list of records'}?")
    elif ledger.output_type != c.output and ledger.entity == base:
        c.repairs.append(f"output type {c.output} -> {ledger.output_type} (requirement extraction: '{ledger.output_type}')")
        c.output = ledger.output_type
        if c.output == "grouped":
            c.dimensions = dims_
        bad_scope = [g for g in c.group_conditions if (g.scope == "eligibility") == (c.output == "grouped")]
        if bad_scope:   # the threshold was planned for another output shape: its population is no longer known
            r = need("group_condition", req[:80]); r.status = "ambiguous"
            Q.append("Should the group-size condition count all records in each group, or only those that meet your other conditions?")
    if c.output == "grouped" and c.dimensions:
        unnamed = [d for d in c.dimensions if not _names_column(req, d)]
        if unnamed:   # the grouping must be the one the request names, whoever proposed it
            r = need("output", "the grouping of the result"); r.status = "ambiguous"
            Q.append("Which field should the result be grouped by? I could not match " + ", ".join(d.rpartition('.')[2] for d in unnamed) + " to your request.")
    ledger_measures = []
    for it in ledger.items:
        if it.uncertain:
            r = need("output", it.evidence); r.status = "ambiguous"; Q.append(f"Please confirm how '{it.evidence}' should be applied."); continue
        if not _in_request(it.evidence, req):
            r = need("output", it.evidence, "assumption"); r.status = "unbound"; r.note = "evidence not in request"
            Q.append(f"The plan relies on '{it.evidence}', which is not in your request. What did you mean?"); continue
        if it.kind == "filter" and it.filter:
            why = verify_filter(it.filter, req, view)
            r = need("predicate", it.evidence)
            if why and why.startswith(SET_ASIDE):     # the user said NOT to apply it: record, apply nothing, do not halt
                r.status = "bound"; r.note = why[len(SET_ASIDE):]; c.repairs.append(f"not applied: {r.note}"); continue
            if why:
                r.status = "unbound"; r.note = why; Q.append(f"How should '{it.evidence}' be applied? ({why})"); continue
            t = it.filter.column.rpartition(".")[0]
            scope = c.predicates if t == base else next((e.predicates for e in c.existence if e.related_table == t), None)
            if scope is None:
                r.status = "unbound"; Q.append(f"'{it.evidence}' refers to {t}, which is not linked to this result. How is it related?"); continue
            p = Predicate(column=it.filter.column, op=it.filter.op, value=it.filter.value, req=r.id)
            clash = [q for q in scope if q.column == p.column and q.op == p.op and q.value != p.value and p.op == "eq"]
            for q in clash:
                scope.remove(q); c.repairs.append(f"{q.column} = {q.value!r} replaced by {p.value!r} ('{it.evidence}')")
            if not any(q.column == p.column and q.op == p.op and q.value == p.value for q in scope):
                scope.append(p)
                if not clash:
                    c.repairs.append(f"added '{it.evidence}': {p.column} {p.op} {p.value!r}")
            r.status = "bound"
        elif it.kind == "existence" and it.related_table and it.polarity:
            r = need("existence", it.evidence)
            rel = it.related_table
            if rel not in view.tables:
                r.status = "unbound"; Q.append(f"'{it.evidence}': {rel} is not available to you."); continue
            own = [w for w in _toks(rel.split(".")[-1]) if not any(_col_word(b, [w]) for b in _toks(base.split(".")[-1]))] or _toks(rel.split(".")[-1])
            ast = aside_state(req, own) or ("aside" if set_aside(it.evidence, own) else None)
            if ast == "ambiguous":
                r.status = "ambiguous"; Q.append(f"Should {rel.split('.')[1].replace('_', ' ')} limit the results? The request may set it aside."); continue
            if ast == "aside":
                r.status = "bound"; r.note = f"'{it.evidence}' sets {rel.split('.')[1].replace('_', ' ')} aside"
                c.repairs.append(f"not applied: {r.note}"); continue
            if not _names_related(it.evidence, rel, base):
                r.status = "unbound"; Q.append(f"'{it.evidence}' does not mention {rel.split('.')[1].replace('_', ' ')}. How is it related?"); continue
            neg = bool(_NEG.search(it.evidence)) or bool(re.search(r"\b(no|not|never|without)\b", it.evidence, re.I))
            if (it.polarity == "NOT_EXISTS") != neg:
                r.status = "ambiguous"; Q.append(f"Should results have or lack the related {rel.split('.')[1].replace('_', ' ')} ('{it.evidence}')?"); continue
            paths = _plan_paths(plan, base, rel) or view.paths(base, rel)
            if len(paths) != 1:
                r.status = "ambiguous" if paths else "unbound"; Q.append(f"How is {rel} related to {base}?"); continue
            inner, bad = [], None
            for f in it.inner_filters:
                if f.column.rpartition(".")[0] != rel:
                    bad = f"{f.column} is not a column of {rel}"; break
                bad = verify_filter(f, req, view)
                if bad and bad.startswith(SET_ASIDE):      # set aside inside the relationship: recorded, not applied
                    c.repairs.append(f"not applied: {bad[len(SET_ASIDE):]}"); bad = None; continue
                if bad:
                    break
                inner.append(Predicate(column=f.column, op=f.op, value=f.value))
            if bad:
                r.status = "unbound"; Q.append(f"How should '{it.evidence}' be applied? ({bad})"); continue
            old = next((e for e in c.existence if e.related_table == rel), None)
            if old:
                c.existence.remove(old)
                if old.polarity != it.polarity or {(p.column, p.op, str(p.value)) for p in old.predicates} != {(p.column, p.op, str(p.value)) for p in inner}:
                    c.repairs.append(f"existence on {rel} set from '{it.evidence}'")
            else:
                c.repairs.append(f"added '{it.evidence}' as {it.polarity} {rel}")
            c.existence.append(Existence(polarity=it.polarity, related_table=rel, path=paths[0], predicates=inner, req=r.id))
            r.status = "bound"
        elif it.kind == "measure" and it.measure_op:
            r = need("measure", it.evidence)
            col = it.measure_column
            if col and col.rpartition(".")[2] not in view.cols(col.rpartition(".")[0]):
                r.status = "unbound"; Q.append(f"'{it.evidence}': {col} is not available."); continue
            if col and col.rpartition(".")[0] != base:
                r.status = "unsupported"; LIM.append(f"measure '{it.evidence}' is not on {base}"); continue
            nm = it.output_name if it.output_name and _IDENT.match(it.output_name) else None
            why = verify_measure(it.measure_op, nm, it.evidence, req, col, view.pk(base))
            if why:
                r.status = "ambiguous"; Q.append(f"Which calculation does '{it.evidence}' mean? ({why})"); continue
            m = Measure(op=it.measure_op, column=col, name=nm, req=r.id)
            same = next((x for x in c.measures if x.op == m.op and x.column == m.column), None)
            if same:
                m.name = m.name or same.name
            ledger_measures.append(m)
            r.status = "bound"
        elif it.kind == "group_condition" and it.comparison and it.threshold is not None:
            r = need("group_condition", it.evidence)
            nums = re.findall(r"\d+", it.evidence) + [str(v) for w, v in _WORD_NUM.items() if re.search(rf"\b{w}\b", it.evidence, re.I)]
            if str(it.threshold) not in nums:
                r.status = "unbound"; Q.append(f"'{it.evidence}' does not state {it.threshold}."); continue
            want = {"rows": "count_rows", "distinct_related": "count_distinct"}.get(it.count)
            if not any(g.op == it.comparison and g.value == it.threshold and (want is None or g.aggregate == want)
                       and (not it.measure_column or g.aggregate != "count_distinct" or g.column == it.measure_column)
                       for g in c.group_conditions):
                r.status = "ambiguous"; Q.append(f"How should '{it.evidence}' group the data?")
                continue
            r.status = "bound"
        elif it.kind == "temporal":
            r = need("temporal", it.evidence)
            realised = any(isinstance(p.value, str) and re.match(r"\d{4}-\d{2}-\d{2}", p.value) and (
                not it.temporal_column or p.column == it.temporal_column)
                for preds in [c.predicates] + [e.predicates for e in c.existence] for p in preds)
            if realised:
                r.status = "bound"
            else:
                r.status = "ambiguous"; Q.append(f"Which date does '{it.evidence}' apply to?")
        elif it.kind == "dedup":
            r = need("dedup", it.evidence)
            qual = lambda k: k if "." in k else f"{base}.{k}"
            if c.dedup and _DEDUP.search(it.evidence) and all(_names_column(it.evidence, qual(k)) for k in c.dedup.keys):
                r.status = "bound"
            else:
                r.status = "ambiguous"; Q.append(f"How should '{it.evidence}' deduplicate the records?")
        elif it.kind == "projection":
            need("output", it.evidence).status = "bound"
    if ledger_measures and c.output != "records":
        # Evidence-bound ledger measures are added to the plan's, never allowed to silently remove one: a plan measure the
        # REQUEST itself states (calculation cue and operand named) is kept; only plan measures the request does not state
        # are replaced by the ledger's.
        key = view.pk(base)
        lm = {(m.op, m.column): m for m in ledger_measures}
        merged, dropped = [], []
        cands = list(c.measures)                          # built by the deterministic layer when the answer is not records
        typed_m = (plan.get("analytical_constraints") or {}).get("measures") or []
        for mm in typed_m:                                 # the planner's own measures (the output flip may precede their build)
            t, _, name = mm["column"].rpartition(".")
            if t == base:
                counts_entity = mm["operation"] == "count" and (name in c.entity_key or null_stated(name, req) in ("keep", "is_null")
                                or not (set(_toks(name)) & {_stem(w) for w in _toks(req)} | set(_toks(name)) & set(_toks(req))))
                cands.append(Measure(op="count_rows") if counts_entity else Measure(op=mm["operation"], column=mm["column"]))
        cands += _request_measures(req, base, view)       # calculations the request's own cues state
        seen, uniq = set(), []
        for m in cands:
            if (m.op, m.column) not in seen:
                seen.add((m.op, m.column)); uniq.append(m)
        for m in uniq:
            if (m.op, m.column) in lm:
                merged.append(lm.pop((m.op, m.column)))
                merged[-1].name = merged[-1].name or m.name
            elif verify_measure("count_rows" if m.op == "count" else m.op, None, req, req, m.column, key) is None:
                merged.append(m)
            else:
                dropped.append(m)
        merged += list(lm.values())
        before = {(m.op, m.column) for m in c.measures}
        if before != {(m.op, m.column) for m in merged}:
            c.repairs.append("measures set from your wording: " + ", ".join(f"{m.op}({m.column or '*'})" for m in merged)
                             + (" (the plan had " + ", ".join(f"{a}({b or '*'})" for a, b in sorted(before, key=str)) + ")" if before else ""))
        c.measures = merged


_GENERIC = set("""a an the of in on at to for from by with without within into per each every all any some its their his her
our your this that these those which what who whose whom where when whenever among only yet figure title according including how many much number count counts counted total totals sum average mean
list show return give find get tell me us please is are was were be been being has have had having do does did that there
and or not no nor but than more less fewer least most at over under above below between during before after since until
one row rows record records entries entry identifier identifiers id ids value values result results overall distinct unique
recorded stored listed registered classified marked as called named name column columns output data table tables
label labelled labeled alias aliased call field fields file heading headings header caption
accompanied accompanies accompany logged logs left code codes reads read shows displays displayed looking look looks we us ours
include including includes exclude excluding except only also just still even both either neither same other another
related linked associated matching match qualify qualifies qualifying does doesn't don't lack lacks lacking never
first second third fourth quarter half year month day week date dates period q1 q2 q3 q4 inclusive exclusive
using joined join count once can could would should will may might each restricted limited restrict limit only
belong belongs belonging connect connects connected connecting via through across cohort cohorts group groups grouped grouping
category categories type types kind kinds level levels segment segments bucket buckets class classes set sets containing contain contains
there here then them they it compared observation observations instance instances case cases item items element elements
appear appears present exist exists existing qualifies people person persons individual individuals different various several multiple separate individual""".split())


_VAL_EXCL = re.compile(r"\b(excluding|exclude|excludes|except|except for|other than|apart from|aside from|but not|not|no|without|minus|leaving out|omitting|besides|ignoring|non)\W*$", re.I)
_VAL_NEG_ANY = re.compile(r"\b(exclud\w*|except|other than|apart from|aside from|not|no|non|without|minus|leaving out|omitting|besides|ignor\w*|remov\w*|drop\w*|filter(?:ed|ing)? out)\b", re.I)


def value_polarity(req: str, term: str):
    """Operator the user's words give a stated value: 'eq', 'ne', or None when the wording does not establish it
    (caller must ask). Looks only at the clause that contains the value; never defaults a negated mention to 'eq'."""
    low = req.lower()
    m = re.search(r"(?<![\w])" + re.escape(term.lower()) + r"(?![\w])", low)
    if not m:
        return None
    start = max(low.rfind(x, 0, m.start()) for x in (",", ";", ".", "?", " and ", " but ", " while ")) + 1
    ends = [i for i in (low.find(x, m.end()) for x in (",", ";", ".", "?", " and ", " but ", " while ")) if i >= 0]
    before, after = low[start:m.start()], low[m.end():min(ends) if ends else len(low)]
    if _VAL_EXCL.search(before.rstrip(" '\"-")) or re.search(r"\b(exclud\w*|except|other than|apart from|aside from|not|no|non|without|minus|leaving out|omitting|besides|ignoring)\b(\s+\w+){0,2}\s*$", before.strip(" '\"-")):
        return "ne" if not _VAL_NEG_ANY.search(after) else None
    if _VAL_NEG_ANY.search(before) or _VAL_NEG_ANY.search(after):
        return None
    return "eq"


def ground_value(term: str, view: View, scope_tables) -> dict:
    """ATG resolver over authorized, visible stored values (+ ATG's verified aliases). Never invents a mapping."""
    from .canonical_grounding import VERIFIED_CREDIT_ALIASES, resolve_categorical_value
    tabs = {t: view.tables[t] for t in scope_tables if t in view.tables}
    cats = {k: v for k, v in view.categories.items() if k.rpartition(".")[0] in tabs}
    # resolve_categorical_value re-checks every alias target against the authorized, visible values in scope
    return resolve_categorical_value(term, tabs, cats, aliases={**VERIFIED_CREDIT_ALIASES, **(view.aliases or {})})


def _ground_uncovered(c: Canon, phrases: list[str], view: View, need, Q) -> list[str]:
    """Bind uncovered phrases that ATG resolves to exactly one authorized stored value in scope; return the rest."""
    scope = [c.entity] + [e.related_table for e in c.existence]
    # tables reachable from the entity through ONE many-to-one FK chain (each entity row has at most one row there): a stored
    # value stated in the request may filter through them without changing the counted rows' grain
    m2o = {t: p for t in view.tables if t not in scope for p in [_many_to_one(view, c.entity, t)] if p}
    left = []
    for ph in phrases:
        words = ph.split()
        hit = None
        for n in range(len(words), 0, -1):                      # longest sub-phrase first
            for i in range(len(words) - n + 1):
                g = ground_value(" ".join(words[i:i + n]), view, scope + list(m2o))
                if g["status"] in ("EXACT_MATCH", "VERIFIED_ALIAS"):
                    hit = (" ".join(words[i:i + n]), g); break
                if g["status"] == "AMBIGUOUS_MATCH":
                    hit = (" ".join(words[i:i + n]), g); break
            if hit:
                break
        if not hit:
            left.append(ph); continue
        term, g = hit
        r = need("category", term)
        if g["status"] == "AMBIGUOUS_MATCH":
            r.status = "ambiguous"
            Q.append(f"'{term}' matches several stored values: " + ", ".join(f"{x['column']} = {x['value']!r}" for x in g["candidates"][:4]) + ". Which one?")
            continue
        col, val = g["resolved"]["column"], g["resolved"]["value"]
        t = col.rpartition(".")[0]
        preds = c.predicates if t == c.entity else next((e.predicates for e in c.existence if e.related_table == t), None)
        if preds is None and t in m2o and not c.dedup and c.output in ("scalar", "grouped", "records"):
            ex = Existence(polarity="EXISTS", related_table=t, path=m2o[t], req=r.id)       # many-to-one: EXISTS == the joined filter
            c.existence.append(ex); preds = ex.predicates
            c.repairs.append(f"'{term}' filters through {' -> '.join([c.entity] + [h.to_table for h in m2o[t]])} (one {t.split('.')[1]} per row)")
        if preds is None:
            r.status = "unbound"; Q.append(f"'{term}' is {col} = {val!r}, which is not linked to this result. How should it apply?"); continue
        op = value_polarity(c.request, term)
        if op is None:
            r.status = "ambiguous"; Q.append(f"Should the result include only {col} = {val!r} ('{term}'), or exclude it?"); continue
        if not any(p.column == col and p.op == op and p.value == val for p in preds):
            if any(p.column == col and p.op in ("eq", "ne") for p in preds):
                r.status = "ambiguous"; Q.append(f"'{term}' means {col} {CMP[op]} {val!r}, but the plan filters {col} differently. Which is intended?"); continue
            preds.append(Predicate(column=col, op=op, value=val, req=r.id))
            c.repairs.append(f"'{term}' bound to {col} {CMP[op]} {val!r} ({g['status'].lower()})"
                             + ("; rows with no value are also excluded" if op == "ne" else ""))
        r.status = "bound"
        named = set(_toks(t.split(".")[1])) if t in m2o else set()          # the filtered table's own name words ("north BRANCH")
        rest = " ".join(w for w in words if w.lower() not in term.lower().split() and not (_toks(w) and set(_toks(w)) <= named))
        if rest.strip():
            left.append(rest)
    return left


_LINK_VERBS = set("""assign assigned assignment use used uses link links linked linking connect connects connected relate relates
attach attached attaches tie tied ties map mapped serve served serves handle handled involve involved involving""".split())
_NULL_WORDS = set("""non null nulls missing blank empty known present populated filled recorded
entered provided specified supplied captured""".split())


def _stem(w: str) -> str:
    """Light inflection fold for coverage only (shipping/shipment/shipped -> ship); never used for binding."""
    for suf in ("ments", "ment", "ings", "ing", "ed", "es", "s"):
        if suf == "s" and w.endswith(("ss", "us", "is")):
            continue                                       # status, bonus, analysis: the s belongs to the word
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[:-len(suf)]; break
    return w[:-1] if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "aeiouls" else w


_EVALUATIVE = set("""early earlier late later recent recently old older new newer high higher low lower big bigger small smaller large larger
long longer short shorter active inactive overdue premium top bottom best worst good bad poor frequent frequently rare rarely regular
regularly loyal major minor key important significant heavy light quick slow fast typical unusual normal abnormal""".split())
_NEGATOR = re.compile(r"^(not|never|no|none|without|nor|n't|cannot|can't|isn't|wasn't|aren't|weren't|hasn't|haven't|hadn't|doesn't|don't|didn't|won't)$", re.I)


def _identity_col(view: View, cid: str) -> bool:
    t, _, n = cid.rpartition(".")
    fks = {x for fk in view.tables.get(t, {}).get("foreign_keys") or [] for x in fk["columns"]}
    return n in view.pk(t) or n in fks or bool(set(_toks(n)) & {"name", "title", "label"})


def _phrasing_words(words: list[str], req: str, shadow: set) -> set:
    """Words the understanding call labelled as pure phrasing. Code keeps only single request words that cannot carry a
    condition: never numbers, months, comparison/dedup words, evaluative words, words in a negation's scope, capitalised names
    or words naming an unused column; each must occur in the request as a whole word."""
    out, low = set(), req.lower()
    toks = re.findall(r"[A-Za-z][A-Za-z0-9_']*|\d+", req)
    for w in words:
        w = w.strip().lower()
        if not re.fullmatch(r"[a-z]{2,20}", w) or w not in [t.lower() for t in toks]:
            continue
        tk = _toks(w)
        i = next(i for i, t in enumerate(toks) if t.lower() == w)
        if not tk or w in _WORD_NUM or w in _MONTHS or w in _EVALUATIVE or w in {x for k in _CMP_WORDS for x in k.split()} or _NEGATOR.match(w) \
                or w in {"few", "many", "much", "some", "any", "zero", "none", "since", "until", "before", "after", "between", "from", "to", "than"} \
                or w in {"first", "last", "latest", "earliest", "oldest", "newest", "once", "each", "every", "only", "never", "all"} \
                or any(_stem(t) in shadow for t in tk) or (i > 0 and toks[i][0].isupper()) \
                or any(_NEGATOR.match(t) or t.lower().endswith("n't") for t in toks[max(0, i - 3):i]):
            continue
        out |= set(tk) | {_stem(t) for t in tk}
    return out


_RESTRICT_ROLES = ("filter", "time", "grouping")


def _period_words(c: Canon) -> set:
    """Month names and years that a stated date RANGE predicate (gte start .. lt/lte end on one column) really covers."""
    import datetime as _dt
    out = set()
    allp = c.predicates + [q for e in c.existence for q in e.predicates]
    for lo in [p for p in allp if p.op == "gte" and isinstance(p.value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.value)]:
        for hi in [p for p in allp if p.column == lo.column and p.op in ("lt", "lte") and isinstance(p.value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.value)]:
            try:
                a, b = _dt.date.fromisoformat(lo.value), _dt.date.fromisoformat(hi.value)
            except ValueError:
                continue
            if hi.op == "lt":
                b -= _dt.timedelta(days=1)
            d = a.replace(day=1)
            while d <= b and len(out) < 60:
                out.add(d.strftime("%B").lower()); out.add(d.strftime("%b").lower()); out.add(str(d.year))
                d = (d.replace(day=28) + _dt.timedelta(days=4)).replace(day=1)
    return out


def _role_realized(c: Canon, role: str, tabs_of_req: set, tabs: list, core: list | None = None, strict: bool = False) -> bool:
    """Is the typed role the understanding step gave a requirement carried by the canonical object?
    A restricting role is carried only when canon USES one of the requirement's verified condition columns (core = its
    non-identity columns); when the binding cites no condition column, any restriction of that kind counts. A cited
    condition column the result never uses (e.g. an attended flag) means the restriction was dropped."""
    allp = c.predicates + [q for e in c.existence for q in e.predicates]
    usedc = {p.column for p in allp} | set(c.dimensions) | {m.column for m in c.measures if m.column} \
        | {g.column for g in c.group_conditions if g.column} | {x for g in c.group_conditions for x in g.group_by}
    if role == "filter":                                    # a relationship (has / has no related record) carries its own wording:
        for e in c.existence:                               # the requirement's tables are on the existence path and it cites only join keys
            jk = {f"{h.from_table}.{a}" for h in e.path for a, _ in h.pairs} | {f"{h.to_table}.{b}" for h in e.path for _, b in h.pairs}
            if (e.related_table in tabs_of_req or any(h.to_table in tabs_of_req for h in e.path)) and set(core or []) <= jk and not e.predicates:
                return True
    if role in ("filter", "time", "grouping", "measure") and core and not (set(core) & usedc):
        return False
    if strict and role in _RESTRICT_ROLES and not core:
        return False            # words of a restriction are explained only through a USED condition column (never by a bare role)
    if role == "entity":
        return bool(tabs_of_req & {t for t in tabs if t}) or not tabs_of_req
    if role == "filter":
        return bool(allp or c.existence or c.group_conditions or c.dedup)
    if role == "time":
        return any(p.op in ("gt", "gte", "lt", "lte") for p in allp)
    if role == "measure":
        return bool(c.measures)
    if role == "grouping":
        return bool(c.dimensions)
    if role == "output":
        return bool(c.projection or c.measures)
    return False


def _quote_words(quoted, req: str, shadow: set, explained: set, values: frozenset = frozenset()) -> set:
    """Clause-level coverage: the understanding stage names, for each requirement, the user's own words for it (a verbatim
    quote). When that requirement is VERIFIED by schema evidence and the canonical object USES its columns, the quote's
    phrasing is explained as a whole ("security deposit taken per hire" -> deposit_amount) instead of word by word.
    Words that can carry a condition are never explained this way: numbers and months, words in a negation's scope,
    capitalised or quoted names, words that name an unused column, a modifier placed before the bound concept, and vague
    evaluative words. Those still need their own binding (or a question)."""
    out = set()
    norm = lambda x: re.sub(r"\s+", " ", x.strip().lower())
    low = norm(req)
    for q, head in quoted:
        if len(q) > 120 or norm(q) not in low:
            continue                                                   # not verbatim: ignored
        raw = re.findall(r"[A-Za-z][A-Za-z0-9_]*(?:'(?:t|s|re|ve|ll|d)\b)?|\d+|'[^']*'|\"[^\"]*\"", q)
        neg = -1
        for i, w in enumerate(raw):
            if _NEGATOR.match(w) or w.lower().endswith("n't"):
                neg = i; continue
            tk = _toks(w)
            if not tk:
                continue
            nxt = next((_toks(x) for x in raw[i + 1:] if _toks(x)), [])
            if (0 <= neg and i - neg <= 3) or w[0] in "'\"" or w.isdigit() or w.lower() in _WORD_NUM or w.lower() in _MONTHS \
                    or any(t in values or _stem(t) in values for t in tk) \
                    or (i > 0 and w[0].isupper()) or any(_stem(t) in shadow for t in tk) or w.lower() in _EVALUATIVE \
                    or (nxt and any(t in head or _stem(t) in {_stem(h) for h in head} for t in nxt) and not any(t in head for t in tk)
                        and not any(t in explained for t in tk)):
                continue
            out |= set(tk) | {_stem(t) for t in tk}
    return out


_CONSTRAINT_LEX = set("""active inactive current former past present future recent recently latest earliest oldest newest top bottom best worst
highest lowest largest smallest biggest greatest least most fewest only just also still already yet ever never always often rarely
overdue late early open closed pending cancelled canceled completed finished failed successful unsuccessful paid unpaid free
premium standard basic gold silver bronze first last next previous prior following preceding total entire whole half double triple
single multiple repeat repeated duplicate duplicated missing empty blank null""".split())
_ADJ_SUFFIX = ("al", "ous", "ive", "ful", "less", "able", "ible", "ic", "ent", "ant", "ly", "est", "ish", "ary", "ory")


def _schema_vocab(view: View, shadow: set) -> set:
    """Stems of every word the authorized schema can say something with: table, column and alias words and stored values."""
    out = set(shadow)
    for t, m in view.tables.items():
        out |= {_stem(x) for x in _toks(t.replace(".", " "))}
        for cc in m.get("columns", []):
            out |= {_stem(x) for x in _toks(cc["name"])}
    for col, vs in view.categories.items():
        out |= {_stem(x) for v in vs if isinstance(v, str) for x in _toks(v)}
    out |= {_stem(x) for a in view.aliases for x in _toks(str(a))}
    return out


_ORDINARY_VERBS = set("""come came coming comes go went gone going goes receive received receives receiving get got gets getting obtain obtained
take took taken takes make made makes give gave given gives buy bought buys purchase purchased sell sold sells send sent sends ship shipped
bring brought brings use used uses using hold held holds own owned owns need needed needs want wanted wants place placed places
visit visited visits arrive arrived arrives leave left leaves reach reached reaches join joined joins begin began begun start started starts
see saw seen seeing show showed shown look looked find found meet met do did done does make say said tell told ask asked
work worked works provide provided provides contribute contributed contributes donate donated donates request requested requests
submit submitted submits file filed files handle handled handles serve served serves attend attended attends""".split())


def _near_vocab(t: str, vocab: set) -> bool:
    """A word shares a stem with schema vocabulary, also through a negating/derivational prefix (unreturned ~ returned) or a
    long common root (financially ~ financial)."""
    st = _stem(t)
    cands = {t, st} | {x[len(p):] for x in (t, st) for p in ("un", "non", "in", "dis", "de", "re", "mis", "over", "under", "sub", "pre", "post")
                       if x.startswith(p) and len(x) > len(p) + 3}
    cands |= {_stem(x) for x in cands}
    return any(x in vocab for x in cands) or any(_root(x, v) for x in cands for v in vocab if len(v) >= 5)


def _free_wording(run: list, req: str, view: View, shadow: set) -> list:
    """Word-level coverage redesign (canon-50). An unexplained word blocks only when it CAN carry a constraint. An ordinary
    verb or noun that is not a number, month, negation, comparison, quantifier, superlative or evaluative word, not
    capitalised or quoted, not an adjective/adverb form, and that names nothing in the authorized schema (no table, column,
    alias or stored value shares its stem) is pure wording: the schema has nothing to bind it to. Everything else fails closed."""
    toks = re.findall(r"[A-Za-z][A-Za-z0-9_']*|\d+", req)
    vocab = _schema_vocab(view, shadow)
    cmp_w = {x for k in _CMP_WORDS for x in k.split()}
    keep = []
    for w in run:
        i = next((j for j, t in enumerate(toks) if t == w), None)
        tk = _toks(w)
        lw = w.lower()
        free = (i is not None and tk and all(t in _ORDINARY_VERBS or _stem(t) in {_stem(v) for v in _ORDINARY_VERBS} for t in tk) and re.fullmatch(r"[a-z]{3,20}", w) and lw not in _WORD_NUM and lw not in _MONTHS
                and lw not in _EVALUATIVE and lw not in cmp_w and lw not in _CONSTRAINT_LEX and not _NEGATOR.match(lw)
                and not lw.endswith(_ADJ_SUFFIX) and not any(_near_vocab(t, vocab) for t in tk)
                and not any(_NEGATOR.match(t) or t.lower().endswith("n't") for t in toks[max(0, i - 3):i]))
        if not free:
            keep.append(w)
    return keep


def _coverage(c: Canon, req: str, view: View, ledger, need, Q, plan: dict | None = None):
    """Fail closed: every content word of the request must be explained by the canonical object (or a verified ledger
    item's evidence). An unexplained word may be an essential requirement the plan lost."""
    gen = set(_toks(" ".join(_GENERIC))); gen |= {_stem(t) for t in gen}
    explained = set(_toks(" ".join(_GENERIC))) | set(_WORD_NUM)
    tabs = [c.entity] + [h.to_table for e in c.existence for h in e.path] + [h.to_table for p in c.dimension_paths.values() for h in p]
    for t in tabs:
        if t:
            explained |= set(_toks(t.replace(".", " ")))
    for n in c.dimension_names.values():
        explained |= set(_toks(n))
    explained |= _period_words(c)
    cols = [p.column for p in c.predicates] + c.dimensions + c.projection + [m.column for m in c.measures if m.column] + [p.column for m in c.measures for p in m.where] \
        + [q.column for e in c.existence for q in e.predicates] + [g.column for g in c.group_conditions if g.column] \
        + [x for g in c.group_conditions for x in g.group_by] + ([k for k in c.dedup.keys + c.dedup.order] if c.dedup else [])
    for col in cols:
        explained |= set(_toks(col.rpartition(".")[2]))
    for p in c.predicates + [q for e in c.existence for q in e.predicates] + [q for m in c.measures for q in m.where]:
        if p.value is not None and not isinstance(p.value, bool):
            explained |= set(_toks(str(p.value)))
        elif isinstance(p.value, bool):
            explained |= {"true", "false", "yes"}
    explained |= {m.name for m in c.measures if m.name} | {x for m in c.measures if m.name for x in _toks(m.name)}
    if c.existence or c.group_conditions:                         # linking verbs are carried by the bound relationship structure
        explained |= _LINK_VERBS
    if any(p.op in ("not_null", "is_null") for p in c.predicates + [q for e in c.existence for q in e.predicates]) or any(
            m.op == "count" and m.column and m.column.rpartition(".")[2] not in c.entity_key for m in c.measures):
        explained |= _NULL_WORDS                                  # an explicit null test, or COUNT(column) which counts non-null values
    # A requirement the evidence judge bound to authorized columns that this canonical object actually uses: the words of that
    # requirement are explained by a verified binding (ids were checked against the inventory in code), e.g. "charge" -> fee.
    used = set(cols)
    if c.output == "records" or any(m.op == "count_rows" for m in c.measures):      # counting or listing the entities uses their key
        used |= {f"{c.entity}.{k}" for k in view.pk(c.entity)}
    quoted, bound_words, roles_asked = [], set(), []                                   # clause-level: (quote span, requirement words) of verified, used bindings
    # tables whose ENTITIES the result is about: the counted/listed entity, related entities and grouping tables
    entity_tables = ({c.entity} if c.output == "records" or any(m.op in ("count_rows", "count_distinct") for m in c.measures) else set()) \
        | {h.to_table for e in c.existence for h in e.path} | {h.to_table for p in c.dimension_paths.values() for h in p}
    for r in (plan or {}).get("requirements") or []:
        rc = [x for x in r.get("columns") or [] if isinstance(x, str)]
        core = [x for x in rc if not _identity_col(view, x)]     # keys and display names identify an entity; they carry no condition
        if r.get("evidence") == "VERIFIED_AVAILABLE" and rc and set(core) <= used \
                and (core or {x.rpartition(".")[0] for x in rc} & entity_tables) and isinstance(r.get("name"), str):
            explained |= set(_toks(r["name"]))
            bound_words |= set(_toks(r["name"]))
            c.assumptions.append(f"'{r['name']}' read as {', '.join(x.rpartition('.')[2] for x in rc)} (schema evidence)")
            q = r.get("quote")
            if isinstance(q, str) and q.strip():
                bound_words |= set(_toks(q))
                quoted.append((q, set(_toks(r["name"])) | {t for x in rc for t in _toks(x.rpartition(".")[2])}))
    head = _HEAD_NOUN.match(req)
    ent = {_stem(t) for t in _toks(c.entity.replace(".", " "))}
    if head and ({_stem(t) for t in _toks(head[1])} & (ent | {_stem(w) for w in bound_words})):
        # "How many <animals> we ...": the counted noun is explained only when it names the entity table or a VERIFIED, used
        # requirement ('animals' bound to patients). Any other noun may be a value ("goldies" = tier gold) and must be grounded.
        explained |= {head[1].lower(), _stem(head[1].lower())} | set(_toks(head[1]))
    explained |= {_stem(t) for t in explained}
    for r in c.requirements:
        if r.status in ("bound", "unsupported") and r.kind in ("temporal", "group_condition", "predicate", "existence", "measure", "category", "output", "dedup"):
            if r.kind != "output" or r.text != req[:80]:
                explained |= set(_toks(r.text))
    if any(r.startswith("not applied: ") for r in c.repairs):   # a verified set-aside item: its wording is accounted for
        for a, b in _aside_spans(req):
            explained |= set(_toks(req[a:b]))
    if ledger is not None:
        for it in ledger.items:
            if not it.uncertain and _in_request(it.evidence, req) and any(r.text == it.evidence and r.status == "bound" for r in c.requirements):
                explained |= set(_toks(it.evidence))
    words = re.findall(r"[A-Za-z][A-Za-z0-9_]*(?:'(?:t|s|re|ve|ll|d)\b)?|\d+", req)
    glued = set()
    for i in range(len(words) - 1):                       # "follow-up" / "follow up" for a column followup_needed
        t = _toks(words[i] + words[i + 1])
        if t and t[0] in explained and len(words[i]) >= 2 and len(words[i + 1]) >= 2 and len(t[0]) >= 6 and t[0] not in gen:
            glued |= {i, i + 1}
    words = [w for i, w in enumerate(words) if i not in glued]
    # A generic request word ("returned", "recorded", "marked") that also names an UNUSED column of a scope table may be a
    # condition (returned_flag), not phrasing: it is not explained by the generic list. The leading imperative is exempt.
    used = {c_ for c_ in cols}
    table_toks = {x for t in tabs if t for x in _toks(t.replace(".", " "))}
    shadow = {_stem(x) for t in tabs if t for n in view.cols(t) if f"{t}.{n}" not in used and n not in view.pk(t)
              for x in _toks(n) if len(x) >= 4 and x not in table_toks}
    # typed roles from the understanding step: a requirement whose role the canonical object really carries explains the
    # phrasing of its quote (guards: stored-value words, numbers, negation scope, unused-column words, evaluative words);
    # a RESTRICTING role (filter / time / grouping) the canonical object does not carry at all is a typed omission
    values = frozenset({t for vs in view.categories.values() for v in vs if isinstance(v, str) for t in _toks(v)}
                       | {_stem(t) for vs in view.categories.values() for v in vs if isinstance(v, str) for t in _toks(v)})
    for r in (plan or {}).get("requirements") or []:
        q, role = r.get("quote"), r.get("role")
        if not isinstance(q, str) or not q.strip() or role in (None, "other") or re.sub(r"\s+", " ", q.strip().lower()) not in re.sub(r"\s+", " ", req.lower()):
            continue
        if r.get("evidence") not in ("VERIFIED_AVAILABLE", "COMPUTABLE", "PARTIALLY_VERIFIED"):
            continue
        rtabs = {x.rpartition(".")[0] for x in r.get("columns") or [] if isinstance(x, str)} | {t for t in r.get("tables") or [] if isinstance(t, str)}
        core_cols = [x for x in (r.get("columns") or []) + [k[0] for k in r.get("conditions") or [] if isinstance(k, (list, tuple)) and k]
                     if isinstance(x, str) and not _identity_col(view, x)]
        if _role_realized(c, role, rtabs, tabs, core_cols, strict=True):
            quoted.append((q, set(_toks(r.get("name") or "")) | {t for x in r.get("columns") or [] if isinstance(x, str) for t in _toks(x.rpartition(".")[2])}))
        elif role in _RESTRICT_ROLES and not _role_realized(c, role, rtabs, tabs, core_cols):
            roles_asked.append(q.strip())
    if roles_asked:
        Q.append(f"'{roles_asked[0]}' is not applied to the result yet. Should it restrict the data, and how?")
        need("output", roles_asked[0]).status = "unbound"
    explained |= _quote_words(quoted, req, shadow, explained, values)
    explained |= _phrasing_words([w for r in (plan or {}).get("requirements") or [] if isinstance(r.get("phrasing"), list) for w in r["phrasing"]
                                  if isinstance(w, str)], req, shadow)
    missing, run = [], []
    for i, w in enumerate(words):
        tk = _toks(w)
        if i > 0 and tk and any(_stem(t) in shadow for t in tk) and not any(t in explained - gen or _stem(t) in explained - gen for t in tk):
            run.append(w); continue
        if not tk or all(t in explained or _stem(t) in explained or t.isdigit() and any(str(x) == t for x in _nums(c)) for t in tk):
            if run:
                missing.append(" ".join(run)); run = []
        else:
            run.append(w)
    if run:
        missing.append(" ".join(run))
    missing = [m for m in missing if not all(_toks(x)[0] in explained for x in m.split() if _toks(x))]
    missing = [" ".join(k) for k in (_free_wording(m.split(), req, view, shadow) for m in missing) if k]
    if missing:
        missing = _ground_booleans(c, missing, req, view, need, Q)
    if missing and view.categories:
        missing = _ground_uncovered(c, missing, view, need, Q)
        missing = [m for m in missing if not all(_toks(x)[0] in explained | {v for p in c.predicates + [q for e in c.existence for q in e.predicates]
                                                                              for v in _toks(str(p.value)) + _toks(p.column.rpartition(".")[2])} for x in m.split() if _toks(x))]
    for m in missing:
        r = need("output", m); r.status = "unbound"; r.note = "not represented in the plan"
    if missing:
        code = next((w for m in missing for w in m.split() if re.fullmatch(r"['\"`]?[A-Z0-9][A-Z0-9_-]{0,15}['\"`]?", w) and not w.isdigit()), None)
        if code:                                                  # a code-like token no authorized stored value matches
            Q.append(f"'{code.strip(chr(39) + chr(34) + '`')}' does not match any stored value you can access. Which column and value does it mean?")
        else:
            # ask about the most informative gap: a word naming an unknown value of a categorical column ('priority tier')
            # before a bare linking verb ('assigned')
            scope = [c.entity] + [e.related_table for e in c.existence]
            cat = [(col.rpartition(".")[2], col) for col in view.categories if col.rpartition(".")[0] in scope]
            low = req.lower()
            for m in missing:
                for w in m.split():
                    hit = next((n for n, col in cat if re.search(rf"\b{re.escape(w.lower())}\s+{re.escape(n.replace('_', ' '))}", low)), None)
                    if hit and not _is_value_word(w, view):
                        Q.append(f"'{w}' does not match any stored {hit.replace('_', ' ')} value you can access. Which {hit.replace('_', ' ')} did you mean?")
                        break
                else:
                    continue
                break
            else:
                first = next((m for m in missing if not all(_stem(x.lower()) in {_stem(v) for v in _LINK_VERBS} for x in m.split())), missing[0])
                Q.append(f"How should '{first}' be applied? It is not represented in the plan yet.")


def _nums(c: Canon):
    out = [g.value for g in c.group_conditions]
    for p in c.predicates + [q for e in c.existence for q in e.predicates]:
        if isinstance(p.value, (int, float)) and not isinstance(p.value, bool):
            out.append(p.value)
        elif isinstance(p.value, str):
            out += [int(x) for x in re.findall(r"\d+", p.value)]
    return out


def _pick_path(paths: list, plan: dict, view: View) -> list:
    """Several shortest declared paths: keep the one whose tables are ALL tables the plan already uses or a verified
    requirement bound (the plan's own evidence); otherwise unchanged (the caller asks)."""
    if len(paths) < 2:
        return paths
    used = set(plan.get("selected_tables") or []) | {x.rpartition(".")[0] for r in plan.get("requirements") or []
                                                    if r.get("evidence") == "VERIFIED_AVAILABLE" for x in r.get("columns") or [] if isinstance(x, str)}
    fit = [p for p in paths if {h.to_table for h in p} <= used]
    return [fit[0]] if len(fit) == 1 else paths


def _plan_paths(plan, base, rel):
    for jp in plan.get("join_paths") or []:
        tabs = jp.get("tables") or sorted({x for r in jp.get("relationships", []) for x in (r["from_table"], r["to_table"])})
        if base in tabs and rel in tabs:
            hops, cur = [], base
            edges = [(r["from_table"], r["to_table"], [(k["from_column"], k["to_column"]) for k in r.get("key_pairs") or []]
                      or [(r["from_key"], r["to_key"])]) for r in jp.get("relationships", [])]
            while cur != rel:
                nxt = [(a, b, p) for a, b, p in edges if cur in (a, b) and not any(h.from_table in (a, b) and h.to_table in (a, b) for h in hops)]
                if len(nxt) != 1:
                    return []
                a, b, p = nxt[0]
                hops.append(Hop(from_table=a, to_table=b, pairs=p) if a == cur else Hop(from_table=b, to_table=a, pairs=[(y, x) for x, y in p]))
                cur = b if a == cur else a
            return [hops]
    return []


_BOOL_NOISE = {"flag", "flg", "ind", "indicator", "is", "has", "yn", "bool", "boolean"}
_NEG_BEFORE = re.compile(r"\b(not|never|no|non|without|isn't|wasn't|aren't|weren't|haven't|hasn't)\b(?:\s+[a-z-]+){0,3}\s*$", re.I)
_CLAUSE = re.compile(r".*(?:[,;.?]|\b(?:and|or|but|with|where|whose|that|which)\b)", re.I | re.S)


_NEG_PREFIX = ("non-", "non", "un", "in", "dis")
_VALUE_WORD = re.compile(r"\b(yes|true|no|false)\b")


def _root(a: str, b: str) -> bool:
    """Same word root, for matching request words to column-name words only (financially/financial, dependent/dependency)."""
    a, b = _stem(a), _stem(b)
    if a == b:
        return True
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n >= 6 and n >= min(len(a), len(b)) - 3


def _col_word(w: str, keys) -> bool | None:
    """True when request word w names a column key word, False when it is its negated form (unreturned), else None."""
    t = _toks(w)
    if t and any(_root(t[0], k) for k in keys):
        return True
    for p in _NEG_PREFIX:
        rest = w[len(p):].lstrip("-")
        if w.startswith(p) and len(rest) >= 4 and _toks(rest) and any(_root(_toks(rest)[0], k) for k in keys):
            return False
    return None


def _clause_after(low: str, i: int) -> str:
    m = re.search(r"[,;.?]|\b(?:and|or|but|whose|that|which|where)\b", low[i:])
    return low[i:i + m.start()] if m else low[i:]


def bool_stated(name: str, req: str):
    """True/False when the request states a value for boolean column `name` ('returned loans', 'unreturned', 'the returned
    flag is no', 'flag marked no', 'not flagged'), None when it states none, 'both' when contradictory.
    An explicit yes/no/true/false later in the same clause always decides; the bare word is a positive only without one."""
    keys = [t for t in _toks(name) if t not in _BOOL_NOISE]
    if not keys:
        return None
    vals = set()
    low = req.lower()
    ws = list(re.finditer(r"[a-z][a-z-]*", low))
    for i, m in enumerate(ws):
        pos = _col_word(m[0], keys)
        if pos is None:
            continue
        if i + 1 < len(ws) and _col_word(ws[i + 1][0], keys) is not None and ws[i + 1].start() - m.end() <= 1:
            continue                                                # 'financially (in)dependent': the last word of the run decides
        before = low[:m.start()]
        before = before[_CLAUSE.match(before).end():] if _CLAUSE.match(before) else before   # negation within this clause only
        neg = (not pos) != bool(_NEG_BEFORE.search(before))
        explicit = _VALUE_WORD.findall(_clause_after(low, m.end()))
        if explicit:
            v = {x in ("yes", "true") for x in explicit}
            vals.add((v.pop() != neg) if len(v) == 1 and not _NEG_BEFORE.search(before) else None)
            continue
        if re.match(r"\s*(?:flag|indicator)\b", low[m.end():]):
            continue                                                # 'a returned flag' names the column; no value is stated
        vals.add(not neg)
    if None in vals:
        return "both"
    return None if not vals else vals.pop() if len(vals) == 1 else "both"


_NOTNULL_AFTER = re.compile(r"^\s*(?:field|column|value|amount)?\s*(?:(?:is|was|are|were|been|being|left|kept|remains?|stays?|remained)\s*){0,2}(filled|populated|present|entered|provided|recorded|known|set|specified|supplied|captured|non-null|not null|not empty|not blank|not missing)\b")
_NULL_AFTER = re.compile(r"^\s*(?:field|column|value|amount)?\s*(?:(?:is|was|are|were|been|being|left|kept|remains?|stays?|remained)\s*){0,2}(empty|blank|missing|null|absent|unset|not set|not filled|not provided|not entered|not recorded)\b")
_NULL_BEFORE = re.compile(r"(?<!non-)(?<!non )(?<!not )(?<!not-)\b(without|no|missing|lacking|lacks|blank|empty|null)\s+(?:a\s+|an\s+|any\s+)?$")
_NOTNULL_BEFORE = re.compile(r"\b(?:non-?null|not-?null|nonempty|non-empty|non-blank|recorded|known|populated|filled[- ]in)\s+(?:a\s+|an\s+)?$"
                             r"|(?<!\bno )(?<!\bnot )\b(?:have|has|having|with|carry|carries|carrying|contain|contains|containing|bear|bears|hold|holds)\s+(?:a|an|any)\s+$")
_KEEP_CLAUSE = re.compile(r"\b(including|include|includes|even|regardless|as well as|also|plus)\b")
# Wording that tells the system to set a condition aside (or keep both sides) rather than apply it. An extracted
# item quoting it is not a filter: it is asked about, never bound.
_DISREGARD = re.compile(r"\b(ignor(?:e|ed|es|ing)|disregard(?:ed|ing|s)?|regardless|irrespective|whether or not|no matter|either way"
                        r"|not (?:considered|considering|taken into account)|set aside|aside from whether|including|include[sd]?|even)\b", re.I)
# Set-aside wording governs a span: a PREFIX phrase governs the text after it up to the next , ; . ("whether or not the
# fee is missing", "regardless of fee"); a POSTFIX phrase governs the text before it back to the previous , ; . ("fee ignored").
_ASIDE_PRE = re.compile(r"\b(regardless(?: of)?|irrespective(?: of)?|whether or not|no matter|including(?! only)|include[sd]?(?! only)|even(?! only)|ignoring"
                        r"|disregarding|not considering|setting aside|set aside|without regard to|independent(?:ly)? of)\b", re.I)
_ASIDE_POST = re.compile(r"\b(ignored|disregarded|aside|either way|not considered|not taken into account|notwithstanding"
                         r"|does not matter|doesn't matter|is irrelevant|are irrelevant)\b", re.I)


def _aside_spans(text: str) -> list[tuple[int, int]]:
    spans = []
    for m in _ASIDE_PRE.finditer(text):
        e = _ASIDE_END.search(text, m.end()); spans.append((m.start(), e.start() if e else len(text)))
    for m in _ASIDE_POST.finditer(text):
        b = [x.end() for x in _ASIDE_END.finditer(text, 0, m.start())]; spans.append((b[-1] if b else 0, m.end()))
    return spans


# A span ends at punctuation or at a conjunction that starts another condition ("regardless of fee AND with a status of
# open"). The 'or' in 'whether or not' is not a boundary.
_ASIDE_END = re.compile(r"[,;.]|\b(?:and|but|while|though|although|yet|plus|as well as)\b", re.I)


_STRONG_ASIDE = re.compile(r"whether or not|regardless|irrespective|no matter", re.I)


def _pos_state(text: str, pos: int):
    """'aside' when position `pos` is inside set-aside wording under every reading; 'ambiguous' when it shares a clause
    with set-aside wording whose reach is unclear (a conjunction between them: "regardless of fee and whether the status is
    open", "missing fees and an open status both ignored"); None when its clause has no set-aside wording."""
    cb = max(text.rfind(x, 0, pos) for x in ",;.") + 1
    ce = min([i for i in (text.find(x, pos) for x in ",;.") if i >= 0] or [len(text)])
    state = None
    for m in _ASIDE_PRE.finditer(text, cb, ce):
        e = _ASIDE_END.search(text, m.end(), ce); e = e.start() if e else ce
        if m.start() <= pos < e:
            return "aside"
        if e <= pos < ce:
            state = "ambiguous"                        # after the conjunction: the phrase may or may not reach it
    for m in _ASIDE_POST.finditer(text, cb, ce):
        b = [x.end() for x in _ASIDE_END.finditer(text, cb, m.start())]; b = b[-1] if b else cb
        if b <= pos < m.end():
            return "aside"
        if cb <= pos < b:
            state = "ambiguous"                        # before the conjunction: "missing fees and an open status both ignored"
    return state


def aside_state(text: str, keys):
    """Combined state of every word naming `keys`: 'aside' only when all are set aside, 'ambiguous' when any is unclear or
    some are set aside and others not, else None."""
    st = {_pos_state(text, m.start()) for m in re.finditer(r"[A-Za-z][A-Za-z-]*", text) if _col_word(m[0], keys) is not None}
    if not st or st == {None}:
        return None
    return "aside" if st == {"aside"} else "ambiguous"


def set_aside(text: str, keys) -> bool:
    """True when a word naming `keys` (column / table words) lies inside set-aside wording in `text`."""
    spans = _aside_spans(text)
    return bool(spans) and any(_col_word(m[0], keys) is not None and any(a <= m.start() < b for a, b in spans)
                               for m in re.finditer(r"[A-Za-z][A-Za-z-]*", text))


_DROP_CLAUSE = re.compile(r"\b(excluding|exclude|excludes|except|other than|leav(?:e|ing) out|omit|omitting|ignoring|not counting|without counting|minus|apart from)\b")


def null_stated(name: str, req: str):
    """'not_null' / 'is_null' when the request states the column has / lacks a value; 'keep' when the absent-value rows are
    explicitly KEPT in the population ('including ones without a fee'); None otherwise."""
    keys = _toks(name)
    low = req.lower()
    st0 = aside_state(low, keys)
    if st0 and not (_DROP_CLAUSE.search(low) and not _STRONG_ASIDE.search(low) and not _ASIDE_POST.search(low)
                    and not _KEEP_CLAUSE.search(low)):
        return "keep" if st0 == "aside" else None
    out = set()
    for m in re.finditer(r"[a-z][a-z-]*", low):
        if _col_word(m[0], keys) is not True:
            continue
        start = max(low.rfind(x, 0, m.start()) for x in (",", ";", "."))
        clause = low[start + 1:m.start()]
        if _KEEP_CLAUSE.search(clause) and _DROP_CLAUSE.search(clause):
            out.add("conflict"); continue
        if _KEEP_CLAUSE.search(clause) or (set_aside(low[start + 1:], keys) and any(
                a <= m.start() - start - 1 < b for a, b in _aside_spans(low[start + 1:])) and not (
                _DROP_CLAUSE.search(clause) and not re.search(r"whether or not|regardless|irrespective|no matter", clause))):
            out.add("keep"); continue
        drop = bool(_DROP_CLAUSE.search(clause))                # 'excluding records with no fee' -> keep only those WITH a fee
        flip = {"is_null": "not_null", "not_null": "is_null"}
        st = ("is_null" if _NULL_AFTER.match(low[m.end():]) else "not_null" if _NOTNULL_BEFORE.search(clause)
              else "is_null" if _NULL_BEFORE.search(clause)
              else "not_null" if _NOTNULL_AFTER.match(low[m.end():]) else None)
        if st:
            out.add(flip[st] if drop else st)
    if "conflict" in out:
        return None
    if "keep" in out:
        return "keep"
    return out.pop() if len(out) == 1 else None


def _ground_booleans(c: Canon, phrases: list[str], req: str, view: View, need, Q) -> list[str]:
    """Bind uncovered wording that states a value of exactly one UNUSED boolean column of the requested entity, or that
    states a column of the entity has / lacks a value."""
    used = {p.column for p in c.predicates} | set(c.dimensions) | set(c.projection)
    text = " ".join(phrases)
    hits, nulls = [], []
    for n, meta in view.cols(c.entity).items():
        col = f"{c.entity}.{n}"
        keys = [t for t in _toks(n) if t not in _BOOL_NOISE]
        named = keys and any(_col_word(w, keys) is not None for w in text.split())
        if not named or col in used:
            continue
        if "bool" in str(meta.get("data_type", "")).lower():
            hits.append((col, bool_stated(n, req)))
        elif null_stated(n, req) in ("is_null", "not_null") and n not in c.entity_key:
            nulls.append((col, null_stated(n, req)))
        elif null_stated(n, req) == "keep":
            r = need("predicate", f"records without {n} included"); r.status = "bound"
            c.repairs.append(f"records with no {n} are included, as you asked")
            phrases = [" ".join(w for w in ph.split() if _col_word(w, keys) is None and w.lower() not in _NULL_WORDS | {"empty", "blank"})
                       for ph in phrases]
            phrases = [x for x in phrases if x.strip()]
    if not hits and not nulls:
        return phrases
    text = " ".join(phrases)
    if len(hits) + len(nulls) > 1 or (hits and hits[0][1] not in (True, False)):
        r = need("predicate", text); r.status = "ambiguous"
        Q.append("Which field and value does '" + text + "' mean: " + ", ".join(h[0].rpartition(".")[2] for h in hits + nulls) + "?")
        return []
    col, val = (hits or nulls)[0]
    r = need("predicate", text); r.status = "bound"
    if hits:
        c.predicates.append(Predicate(column=col, op="eq", value=val, req=r.id))
        c.repairs.append(f"'{text}' bound to {col.rpartition('.')[2]} = {str(val).lower()}")
    else:
        c.predicates.append(Predicate(column=col, op=val, value=None, req=r.id))
        c.repairs.append(f"'{text}' bound to {col.rpartition('.')[2]} {'has no value' if val == 'is_null' else 'has a value'}")
        for m in c.measures:                                    # COUNT(col) under 'col is null' would be 0: count the records
            if m.op == "count" and m.column == col and val == "is_null":
                m.op, m.column = "count_rows", None
    keys = [t for t in _toks(col.rpartition(".")[2]) if t not in _BOOL_NOISE]
    drop = {"flag", "indicator", "yes", "no", "true", "false", "set", "mark", "is", "not", "non", "never", "un"} | _NULL_WORDS | {"empty", "blank", "field"}
    left = [" ".join(w for w in ph.split() if _col_word(w, keys) is None and _stem(w.lower()) not in drop and w.lower() not in drop) for ph in phrases]
    return [x for x in left if x.strip()]


def _literal_for(col, req, view) -> Predicate | None:
    """A literal the user states next to a column ('classified as true for verification requested flag')."""
    t, _, name = col.rpartition(".")
    typ = view.cols(t).get(name, {}).get("data_type", "").lower()
    words = " ".join(_toks(name))
    norm = " ".join(_toks(req))
    i = norm.find(words)
    window = norm[max(0, i - 50): i + len(words) + 30]
    if "bool" in typ:
        b = _BOOL.findall(window)
        if len(set(x.lower() for x in b)) == 1:
            return Predicate(column=col, op="eq", value=b[0].lower() == "true")
        v = bool_stated(name, req)
        if v in (True, False):
            return Predicate(column=col, op="eq", value=v)
    return None


def _user_predicate(f, req, view) -> Predicate | None:
    return _literal_for(f["column"], req, view)


# ------------------------------------------------------------------ derived views (single source)
def to_constraints(c: Canon) -> dict | None:
    """The legacy typed constraints, DERIVED. None when the canonical object has requirements they cannot carry."""
    if c.blocking() or c.existence or c.group_conditions or c.output == "records" or c.dimension_paths or c.dimension_names \
            or any(m.null_as is not None or m.round_to is not None for m in c.measures):
        return None
    meas = []
    for m in c.measures:
        if m.op == "count_rows":
            if not c.entity_key:
                return None
            meas.append({"operation": "count", "column": f"{c.entity}.{c.entity_key[0]}"})
        else:
            meas.append({"operation": m.op, "column": m.column})
    return {"filters": [{"column": p.column, "operation": p.op, "value": p.value} for p in c.predicates],
            "measures": meas, "group_by": list(c.dimensions),
            "deduplicate": c.dedup.model_dump(exclude={"req"}) if c.dedup else None}


def describe(c: Canon) -> list[str]:
    L = []
    if c.output == "records":
        L.append(f"Return {c.entity} records: " + ", ".join(x.rpartition(".")[2] for x in c.projection))
    elif c.output == "grouped":
        L.append("One row per " + ", ".join(d.rpartition(".")[2] + (f" (from {d.rpartition('.')[0]})" if d in c.dimension_paths else "")
                                            + (f" as {c.dimension_names[d]}" if d in c.dimension_names else "") for d in c.dimensions))
    for m in c.measures:
        L.append("Compute " + ("count of rows" if m.op == "count_rows" else f"{m.op}({m.column})")
                 + (f", missing values counted as {m.null_as}" if m.null_as is not None else "")
                 + (f", rounded to {m.round_to} decimal places" if m.round_to is not None else ""))
    for p in c.predicates:
        L.append(f"Filter {p.column} {p.op}" + (f" {p.value!r}" if p.value is not None else ""))
    for e in c.existence:
        via = " -> ".join([e.path[0].from_table] + [h.to_table for h in e.path])
        inner = " AND ".join(f"{p.column.rpartition('.')[2]} {p.op} {p.value!r}" for p in e.predicates) or "any"
        L.append(f"{'Has' if e.polarity == 'EXISTS' else 'Has no'} related {e.related_table} ({inner}) via {via}")
    for g in c.group_conditions:
        what = "rows" if g.aggregate == "count_rows" else f"distinct {g.column.rpartition('.')[2]}"
        L.append(("Keep records whose " if g.scope == "eligibility" else "Keep groups whose ")
                 + ", ".join(x.rpartition(".")[2] for x in g.group_by) + f" group has {CMP[g.op]} {g.value} {what}")
    if c.dedup:
        L.append("Count each " + ", ".join(k.rpartition(".")[2] for k in c.dedup.keys) + " once (keep " + ("latest" if c.dedup.descending else "first")
                 + " by " + ", ".join(k.rpartition(".")[2] for k in c.dedup.order) + ")")
    L += [f"Repaired: {r}" for r in c.repairs]
    L += [f"Assumption: {a}" for a in c.assumptions]
    L += [f"Unresolved: {r.text} ({r.status})" for r in c.blocking()]
    return L


# ------------------------------------------------------------------ compiler (supported families only)
def _ok(i: str) -> bool:
    p = i.split(".")
    return len(p) == 3 and all(_IDENT.match(x) for x in p)


def compile_canon(c: Canon, authorized: dict[str, list[str]]) -> tuple[str | None, str]:
    if c.blocking():
        return None, "unresolved_requirement"
    if c.dedup:
        return None, "dedup_by_verified_generation"
    ids = ([p.column for p in c.predicates] + c.dimensions + c.projection + [m.column for m in c.measures if m.column]
           + [g for gc in c.group_conditions for g in gc.group_by] + [gc.column for gc in c.group_conditions if gc.column]
           + [p.column for e in c.existence for p in e.predicates] + [p.column for m in c.measures for p in m.where])
    for i in ids:
        t, _, n = i.rpartition(".")
        if not _ok(i) or n not in set(authorized.get(t, [])):
            return None, "unauthorized_or_identifier"
    for path in [e.path for e in c.existence] + list(c.dimension_paths.values()):
        for h in path:
            for t in (h.from_table, h.to_table):
                if t not in authorized or not all(_IDENT.match(x) for x in t.split(".")):
                    return None, "unauthorized_relationship"
            for a, b in h.pairs:
                if a not in authorized.get(h.from_table, []) or b not in authorized.get(h.to_table, []) or not _IDENT.match(a) or not _IDENT.match(b):
                    return None, "unauthorized_relationship"
    if any(d not in c.dimensions or not p or p[0].from_table != c.entity or p[-1].to_table != d.rpartition(".")[0]
           or any(p[j].to_table != p[j + 1].from_table for j in range(len(p) - 1)) for d, p in c.dimension_paths.items()):
        return None, "dimension_path"
    if any(i.rpartition(".")[0] != c.entity for i in [p.column for p in c.predicates] + [d for d in c.dimensions if d not in c.dimension_paths]
           + c.projection + [m.column for m in c.measures if m.column] + [p.column for m in c.measures for p in m.where]):
        return None, "outer_reference_outside_entity"
    if c.dimension_paths and (c.output != "grouped" or any(g.scope == "eligibility" for g in c.group_conditions)):
        return None, "dimension_path"
    if any(not (_IDENT.match(n) or _LABEL.match(n)) for n in c.dimension_names.values()):
        return None, "unsafe_output_name"
    col = lambda i, a="t": f"{a}.{i.rpartition('.')[2]}"
    joins, dim_alias, seen = [], {}, {}
    for d in c.dimensions:                             # many-to-one joins for grouping columns of related tables (shared prefixes)
        prev, key = "t", ()
        for h in c.dimension_paths.get(d, []):
            key = key + ((h.from_table, h.to_table, tuple(tuple(x) for x in h.pairs)),)
            if key not in seen:
                seen[key] = f"j{len(seen)}"
                joins.append(f" JOIN {h.to_table} AS {seen[key]} ON " + " AND ".join(f"{seen[key]}.{y} = {prev}.{x}" for x, y in h.pairs))
            prev = seen[key]
        dim_alias[d] = prev
    dcol = lambda d: col(d, dim_alias.get(d, "t"))

    def pred(p, a="t"):
        if p.op == "is_null":
            return f"{col(p.column, a)} IS NULL"
        if p.op == "not_null":
            return f"{col(p.column, a)} IS NOT NULL"
        return f"{col(p.column, a)} {CMP[p.op]} {_lit(p.value)}"

    try:
        where = [pred(p) for p in c.predicates]
        def exists_sql(k, e, outer, prefix="e"):
            alias = [f"{prefix}{k}_{j}" for j in range(len(e.path))]
            frm = f"{e.path[0].to_table} AS {alias[0]}"
            for j in range(1, len(e.path)):
                h = e.path[j]
                frm += f" JOIN {h.to_table} AS {alias[j]} ON " + " AND ".join(f"{alias[j]}.{y} = {alias[j-1]}.{x}" for x, y in h.pairs)
            at = lambda q: alias[next((j for j, h in enumerate(e.path) if h.to_table == q.column.rpartition(".")[0]), len(alias) - 1)]
            cond = [f"{alias[0]}.{y} = {outer}.{x}" for x, y in e.path[0].pairs] + [pred(q, at(q)) for q in e.predicates]
            return ("NOT " if e.polarity == "NOT_EXISTS" else "") + f"EXISTS (SELECT 1 FROM {frm} WHERE {' AND '.join(cond)})"

        for k, e in enumerate(c.existence):
            where.append(exists_sql(k, e, "t"))
        for g in [g for g in c.group_conditions if g.scope == "eligibility"]:
            keys = ", ".join(col(x, "g") for x in g.group_by)
            agg = "COUNT(*)" if g.aggregate == "count_rows" else f"COUNT(DISTINCT {col(g.column, 'g')})"
            # the group size is counted over the SAME population the result keeps: record predicates AND relationship conditions
            inner_where = [pred(p, "g") for p in c.predicates] + [exists_sql(k, e, "g", "x") for k, e in enumerate(c.existence)]
            sub = f"SELECT {keys} FROM {c.entity} AS g" + (" WHERE " + " AND ".join(inner_where) if inner_where else "") \
                  + f" GROUP BY {keys} HAVING {agg} {CMP[g.op]} {int(g.value)}"
            lhs = col(g.group_by[0]) if len(g.group_by) == 1 else "(" + ", ".join(col(x) for x in g.group_by) + ")"
            where.append(f"{lhs} IN ({sub})")
    except ValueError:
        return None, "literal_type"
    w = (" WHERE " + " AND ".join(where)) if where else ""
    src = f" FROM {c.entity} AS t" + "".join(joins)
    if c.output == "records":
        if not c.projection:
            return None, "no_projection"
        return "SELECT " + ", ".join(col(x) for x in c.projection) + src + w + " ORDER BY " + \
               ", ".join(col(x) + " ASC" for x in c.projection), "compiled"
    sel, names = [], []
    for d in c.dimensions:
        lab = c.dimension_names.get(d)
        sel.append(dcol(d) + ((f" AS {lab}" if _IDENT.match(lab) else f' AS "{lab}"') if lab else ""))
        names.append(lab or d.rpartition(".")[2])
    for m in c.measures:
        if m.op == "count_rows":                       # entity identity: count the declared key (non-null)
            e, n = (f"COUNT(t.{c.entity_key[0]})" if c.entity_key and _IDENT.match(c.entity_key[0]) else "COUNT(*)"), "count_rows"
        else:
            arg = col(m.column) if m.null_as is None else f"COALESCE({col(m.column)}, {_lit(m.null_as)})"
            e = {"count_distinct": "COUNT(DISTINCT {})", "count": "COUNT({})", "sum": "SUM({})", "avg": "AVG({})",
                 "min": "MIN({})", "max": "MAX({})"}[m.op].format(arg); n = f"{m.op}_{m.column.rpartition('.')[2]}"
        if m.where:
            e += " FILTER (WHERE " + " AND ".join(pred(p) for p in m.where) + ")"
        if m.op != "count_rows" and m.round_to is not None:
            e = f"ROUND(({e})::numeric, {int(m.round_to)})"
        if m.name:
            if _IDENT.match(m.name):
                n = m.name
            elif _LABEL.match(m.name):
                n = f'"{m.name}"'                      # a display label the user asked for: emitted as a quoted alias, never dropped
            else:
                return None, "unsafe_output_name"
        if n in names:
            return None, "duplicate_measure"
        names.append(n); sel.append(f"{e} AS {n}")
    if not sel:
        return None, "no_operation"
    sql = "SELECT " + ", ".join(sel) + src + w
    if c.dimensions:
        sql += " GROUP BY " + ", ".join(dcol(d) for d in c.dimensions)
        hv = [("COUNT(*)" if g.aggregate == "count_rows" else f"COUNT(DISTINCT {col(g.column)})") + f" {CMP[g.op]} {int(g.value)}"
              for g in c.group_conditions if g.scope == "having"]
        if hv:
            sql += " HAVING " + " AND ".join(hv)
        sql += " ORDER BY " + ", ".join(dcol(d) + " ASC NULLS LAST" for d in c.dimensions)
    elif any(g.scope == "having" for g in c.group_conditions):
        return None, "having_without_groups"
    return sql, "compiled"


# ------------------------------------------------------------------ lifecycle integration (flag m15canon)
def _fk_name(view: View, h: Hop) -> str:
    for t, other in ((h.from_table, h.to_table), (h.to_table, h.from_table)):
        for fk in view.tables.get(t, {}).get("foreign_keys") or []:
            if fk["references_table"] == other:
                return fk.get("constraint_name", "")
    return ""


_COUNTS_ROWS = re.compile(r"\b(?:count|number|how many)\s+(?:of\s+)?(?:all\s+|the\s+)*(?:[a-z_]+\s+)?rows\b", re.I)


def output_columns(c: Canon) -> list[str]:
    """The result column names compile_canon will produce (same naming rules)."""
    if c.output == "records":
        return [x.rpartition(".")[2] for x in c.projection]
    out = [c.dimension_names.get(d) or d.rpartition(".")[2] for d in c.dimensions]
    for m in c.measures:
        if m.name and (_IDENT.match(m.name) or _LABEL.match(m.name)):
            out.append(m.name)
        elif m.op == "count_rows":
            out.append("count_rows")
        elif m.column:
            out.append(f"{m.op}_{m.column.rpartition('.')[2]}")
    return out


def apply_to_plan(plan: dict, view: View) -> list[str]:
    """Pre-approval: canonicalize, then DERIVE every other plan representation from the canonical object.
    Returns at most one question. Unsupported requirements are kept and block execution as reported limitations.
    Idempotent: a draft that already carries the canonical object for the same request is left unchanged (its other
    representations were derived from it), so re-checking a persisted draft never rewrites what the user approves."""
    req = plan.get("user_request") or (plan.get("deliverable") or {}).get("statement") or plan.get("objective") or ""
    if plan.get("canon") and plan["canon"].get("request") == req and plan["canon"].get("version") == VERSION:
        return []
    ledger = Ledger(**plan["canon_ledger"]) if plan.get("canon_ledger") else None
    if ledger is None:
        from . import flags
        if flags.on("m15ledger"):
            scope = list(dict.fromkeys(list(plan.get("selected_tables") or []) +
                                       [h.to_table for t in list(plan.get("selected_tables") or []) for h in view.edges() if h.from_table == t] +
                                       [h.from_table for t in list(plan.get("selected_tables") or []) for h in view.edges() if h.to_table == t]))
            ledger = extract_ledger(req, view, scope)
            if ledger is not None:
                plan["canon_ledger"] = ledger.model_dump(mode="json")
    d = canonicalize(plan, view, ledger)
    import os as _os
    if _os.environ.get("QA_CANON_DEBUG"):
        with open(_os.environ["QA_CANON_DEBUG"], "a") as _f:
            _f.write(json.dumps({"request": req[:120], "tables": list(view.tables)[:6], "plan_typed": plan.get("analytical_constraints"),
                                 "q": d.questions, "lim": d.limitations, "canon": d.canon.model_dump(mode="json")}, default=str) + "\n")
    if d.questions:
        return d.questions[:1]
    c = d.canon
    plan["canon"] = c.model_dump(mode="json")
    plan["analytical_constraints"] = to_constraints(c)
    plan["metrics_and_filters"] = describe(c)
    tables = list(dict.fromkeys(list(plan.get("selected_tables") or []) + ([c.entity] if c.entity else [])
                                + [h.to_table for e in c.existence for h in e.path] + [h.to_table for p in c.dimension_paths.values() for h in p]))
    plan["selected_tables"] = tables
    jps = [j for j in plan.get("join_paths") or [] if not str(j.get("id", "")).startswith("CANON")]
    for k, path in enumerate([e.path for e in c.existence] + list(c.dimension_paths.values())):
        rels = [{"constraint": _fk_name(view, h), "from_table": h.from_table, "to_table": h.to_table,
                 "from_key": h.pairs[0][0], "to_key": h.pairs[0][1],
                 "key_pairs": [{"from_column": a, "to_column": b} for a, b in h.pairs],
                 "join_on": " AND ".join(f"{h.from_table}.{a} = {h.to_table}.{b}" for a, b in h.pairs),
                 "relationship": f"{h.from_table}({', '.join(a for a, _ in h.pairs)}) -> {h.to_table}({', '.join(b for _, b in h.pairs)})"}
                for h in path]
        jps.append({"id": f"CANON{k + 1}", "tables": [path[0].from_table] + [h.to_table for h in path], "relationships": rels})
    plan["join_paths"] = jps
    ctr = dict(plan.get("contract") or {})
    if ctr:
        ctr["output_grain"] = {"records": "one_row_per_entity", "scalar": "single_row", "grouped": "one_row_per_group"}[c.output]
        if c.output == "records":
            ctr["task_type"], ctr["aggregation"] = "list_entities", "none"
        elif len(c.measures) == 1:                     # the contract states what is actually computed (identity guard reads it)
            m = c.measures[0]
            if m.op == "count_rows":
                ctr["task_type"], ctr["aggregation"] = "count_entities", "count"
                if _COUNTS_ROWS.search(req):            # the counted noun is rows ("count payment rows"), not entities: no key needed
                    ctr["counted_entity"] = "rows"
            elif m.op in ("count", "count_distinct") and m.column and m.column.rpartition(".")[2] not in c.entity_key:
                ctr["task_type"], ctr["aggregation"] = "aggregate_metric", m.op   # non-null / distinct VALUES of a column
        ctr["relationship_conditions"] = [{"kind": e.polarity, "related_entity": e.related_table.split(".")[1].replace("_", " ")} for e in c.existence]
        plan["contract"] = ctr
    cols = output_columns(c) if compile_canon(c, {t: list(view.cols(t)) for t in view.tables})[0] else []
    if cols:      # deterministic compilation: the approved result columns are the canonical object's, not the planner's own naming
        plan["output_spec"] = {**(plan.get("output_spec") or {}), "columns": [{"name": n} for n in cols]}
    auth = dict(plan.get("authorized_columns") or {})
    for t in tables:
        auth[t] = sorted(set(auth.get(t, [])) | set(view.cols(t)))
    plan["authorized_columns"] = auth
    # The canonical object is the authority for the requirement set: markers the planner-side binder raised about the MODEL'S
    # typed inputs are superseded (canon revalidated every identifier, path and rule itself and reports what it cannot run).
    superseded = ("a proposed analytical input lacks authorized column evidence",
                  "a required analytical input lacks an unambiguous verified relationship",
                  "the population and one-row-per-entity rule need an explicit binding")
    if plan.get("unverified_essential"):
        plan["unverified_essential"] = [x for x in plan["unverified_essential"] if x not in superseded]
    blocked = [f"cannot run reliably: {x}" for x in d.limitations] + \
              [f"unresolved requirement: {r.text}" for r in c.blocking() if r.status != "unsupported"]
    if blocked:
        plan["unverified_essential"] = list(dict.fromkeys(list(plan.get("unverified_essential") or []) + blocked))
    return []


def view_from_catalogue(catalogue, plan: dict | None = None) -> View:
    keys = getattr(catalogue, "reader_keys", {}) or {}
    tables = {t: {"primary_key": m.get("primary_key") or list(keys.get(t, ())), "foreign_keys": m.get("foreign_keys") or [],
                  "columns": m.get("columns") or []} for t, m in catalogue.corpus.items()}
    cats = {}
    from .canonical_grounding import VERIFIED_CREDIT_ALIASES
    found = dict(VERIFIED_CREDIT_ALIASES)
    # m15canon: value mappings the evidence judge made for a VERIFIED requirement (the value was one of the authorized sample values
    # it was shown). They are re-checked below against a fresh authorized read: a value that is not visible now is dropped.
    for r in (plan or {}).get("requirements") or []:
        if r.get("evidence") != "VERIFIED_AVAILABLE":
            continue
        for a in r.get("value_aliases") or []:
            if isinstance(a, (list, tuple)) and len(a) == 3 and all(isinstance(x, str) for x in a) and a[0].strip():
                for term in {a[0].strip().lower(), " ".join(_singular(w) for w in a[0].strip().lower().split())}:
                    found.setdefault(term, (a[1], a[2]))
    aliases = {k: v for k, v in found.items() if v[0].rpartition(".")[0] in tables
               and v[0].rpartition(".")[2] in {c_["name"] for c_ in tables[v[0].rpartition(".")[0]]["columns"]}}
    try:
        from .sqlgen.context import categorical, planning_categories
        scope = list((plan or {}).get("selected_tables") or [])
        extra = sorted({v[0].rpartition(".")[0] for v in aliases.values()} - set(scope))     # alias targets are read only if authorized
        # tables one many-to-one chain away from a planned table: their stored values may be named in the request ("Bristol
        # gym"); bounded (<= _MAX_CATEGORY_COLUMNS columns overall) and read through the same authorized, fixed-query path
        probe = View(tables, {}, {}, None)
        near = sorted({h.to_table for t0 in scope if t0 in tables for t1 in tables if t1 != t0 and t1 not in scope
                       for p0 in [_many_to_one(probe, t0, t1)] if p0 and len(p0) <= 2 for h in p0[-1:]} - set(scope) - set(extra))
        extra = extra + near[:3]
        nearset = set(near[:3])
        targets = {v[0] for v in aliases.values()}
        ids = {f"{t}.{col['name']}" for t in scope + extra if t in tables
               for col in tables[t]["columns"] if categorical(col) or (f"{t}.{col['name']}" in targets or t in nearset) and categorical(col, True)}
        if ids:
            cats = {k: list(v) for k, v in planning_categories({**(plan or {}), "selected_tables": scope + extra}, ids, broad=True).items()
                    if categorical(next(c_ for c_ in tables[k.rpartition(".")[0]]["columns"] if c_["name"] == k.rpartition(".")[2])) or k in targets
                    or k.rpartition(".")[0] in nearset}
    except Exception:
        cats = {}
    aliases = {k: v for k, v in aliases.items() if v[1] in cats.get(v[0], ())}            # the mapped value must be visible now
    deps = getattr(catalogue, "dependencies", None)
    identity = {"dataset": deps.dataset, "role": deps.role, "permissions": deps.permissions, "metadata": deps.metadata} if deps else None
    return View(tables, cats, aliases if cats else {}, identity)
