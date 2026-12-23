"""M21 R5: INTENT-AWARE, evidence-driven semantic verification (offline building block, OFF by default; no model call inside this module).

R5 = M20 Verifier 2.0 findings (fan-out, NULL traps, ties, identity, left-join scope: question-independent) + INTENT findings (question-dependent).
The question is never turned into a full requirement list. For one (question, SQL) pair the pipeline is:

  1. SUSPICION: cheap deterministic comparison of a few question cues with SQL structure and schema grounding (scalar / per-entity grain, threshold numbers, years and
     periods, negation, top-N size and direction, rounding, named output items, entity identifiers, join-key grounding ...). A suspicion names ONE obligation
     ("grain: one row for 'how many'", "predicate: 1472 never appears", "period: 2026 not applied"). A question word that is merely absent from the SQL never creates one.
  2. EVIDENCE: bounded read-only probes through the injected ``run_readonly`` (authorized relations only, M20 ``_Ev`` budget and ``check_sql`` conventions): does the SQL
     really return several rows for a scalar question, do rows exist outside the stated period, does adding the suspected predicate / grouping by the suspected key change the
     result, does COUNT(x) differ from COUNT(DISTINCT x), is there a descriptive column the SQL never reads ...
  3. ASK: only for a suspicion whose evidence SUPPORTS it but is not decisive by itself, ONE short targeted question through the injected ``ask(question, obligation, sql,
     evidence_summary) -> 'violated' | 'satisfied' | 'unsure'`` (the live system wires a model: ``ASK_SYSTEM`` / ``ASK_SCHEMA`` / ``make_ask``).
     confirmed = evidence supports AND (the evidence is decisive on its own OR ask says 'violated'); 'satisfied' drops the finding; 'unsure' / no ask -> UNCERTAIN.
     Uncertain findings are NEVER repaired (they are reported, optionally as a clarification candidate).
  4. REPAIR: instruction text built only from confirmed findings (M20 ones first, then intent ones).
  5. REVALIDATE: repaired SQL = security check_sql + M20 revalidation + the intent pipeline again; every prior intent obligation must stop being supported.

Feature flag: ``enabled()`` true only with QA_M21_INTENT=1 or ``m21i`` in QA_FLAGS (the library functions work regardless).
"""
from __future__ import annotations

import copy
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import build_scope

from ..diag.arms import check_sql
from ..diag.d4 import fix_reserved_aliases, schema_map
from ..m20 import verify as V
from ..m20.verify import EvidenceError, Meta, _Ev, _and, _conj, _sql

VERSION = "1.0"
Ask = Callable[[str, str, str, str], str]
_FROM = V._FROM


def enabled(environ=None) -> bool:
    env = os.environ if environ is None else environ
    if str(env.get("QA_M21_INTENT", "")).lower() in ("1", "true", "on", "yes"):
        return True
    return "m21i" in re.split(r"[,\s]+", str(env.get("QA_FLAGS", "")))


# ====================================================================== live `ask` contract
ASK_MAX_TOKENS = 150
ASK_SCHEMA = {"type": "object", "properties": {"verdict": {"type": "string", "enum": ["violated", "satisfied", "unsure"]}, "reason": {"type": "string", "maxLength": 200}},
              "required": ["verdict", "reason"], "additionalProperties": False}
ASK_SYSTEM = ("You check ONE obligation of a user's question against ONE PostgreSQL SELECT. Judge only that obligation; ignore everything else about the SQL.\n"
              "'violated' = the SQL clearly does not satisfy it and the result would differ from what the question asks (the evidence line is measured on the real data).\n"
              "'satisfied' = it does, possibly through a different but equivalent construction, or the question does not really demand it.\n"
              "'unsure' = the question is ambiguous on this point or you cannot tell. Do not rewrite the SQL. Reply with JSON {\"verdict\": ..., \"reason\": ...}; reason at most 25 words.")


def ask_messages(question: str, obligation: str, sql: str, evidence_summary: str) -> list:
    """The ONE short targeted question of the live ask stage (about 250-450 prompt tokens, completion capped at ASK_MAX_TOKENS)."""
    user = f"QUESTION: {question}\nOBLIGATION TO CHECK: {obligation}\nEVIDENCE (measured): {evidence_summary}\nSQL:\n{sql}\nIs the obligation violated, satisfied or unsure?"
    return [{"role": "system", "content": ASK_SYSTEM}, {"role": "user", "content": user}]


def evidence_summary(evidence: Optional[dict]) -> str:
    """The one-line evidence text shown to the ask stage."""
    return "; ".join(f"{k}={json.dumps(x, default=str)[:60]}" for k, x in (evidence or {}).items() if k not in ("queries", "ms"))[:300]


def parse_ask(text) -> str:
    try:
        d = json.loads(text) if isinstance(text, str) else text
        v = d.get("verdict") if isinstance(d, dict) else None
    except (TypeError, ValueError):
        return "unsure"
    return v if v in ("violated", "satisfied", "unsure") else "unsure"


def make_ask(chat: Callable) -> Ask:
    """Live wiring: ``chat(messages, schema) -> raw JSON text`` (same signature as the arm registry's chat; the caller applies max_tokens=ASK_MAX_TOKENS, temperature 0).
    Any failure or malformed output degrades to 'unsure' (never to 'violated')."""
    def ask(question: str, obligation: str, sql: str, evidence_summary: str) -> str:
        try:
            return parse_ask(chat(ask_messages(question, obligation, sql, evidence_summary), ASK_SCHEMA))
        except Exception:  # noqa: BLE001
            return "unsure"
    return ask


# ====================================================================== result types
@dataclass(frozen=True)
class IntentFinding:
    """Duck-compatible with the M20 ``Finding`` for ``repair_instruction`` (code, msg, evidence, key, severity)."""
    cls: str                       # grain | projection | predicate | temporal | negation | ranking | contract | grounding
    code: str
    msg: str                       # the obligation
    key: str
    severity: str = "suspected"    # suspected | confirmed | uncertain | refuted | inconclusive
    basis: Optional[str] = None    # structural | evidence | ask
    cue: str = ""
    tier: str = "intent"
    evidence_kind: Optional[str] = None
    evidence: Optional[dict] = None
    ask_verdict: Optional[str] = None

    def public(self) -> dict:
        return {"cls": self.cls, "code": self.code, "tier": self.tier, "severity": self.severity, "basis": self.basis, "key": self.key, "msg": self.msg, "cue": self.cue,
                "ask": self.ask_verdict, "evidence_kind": self.evidence_kind, "evidence": self.evidence}


@dataclass
class IntentVerdict:
    question: str
    sql: str
    security: Optional[str] = None
    base: Optional[V.Verdict] = None
    findings: list = field(default_factory=list)          # M20 findings + intent findings (every severity)
    intent: list = field(default_factory=list)            # intent findings only
    unanalysed: Optional[str] = None
    calls_to_ask: int = 0
    evidence_queries: int = 0                             # base + intent
    intent_queries: int = 0
    ms: float = 0.0
    static_ms: float = 0.0
    suspicions: int = 0
    asked: list = field(default_factory=list)

    @property
    def confirmed(self) -> list:
        return [f for f in self.findings if f.severity == "confirmed"]

    @property
    def confirmed_intent(self) -> list:
        return [f for f in self.intent if f.severity == "confirmed"]

    @property
    def confirmed_without_ask(self) -> list:
        return [f for f in self.confirmed if getattr(f, "basis", None) != "ask"]

    @property
    def uncertain(self) -> list:
        return [f for f in self.intent if f.severity == "uncertain"]

    @property
    def flagged(self) -> bool:
        return bool(self.confirmed)

    @property
    def repair(self) -> Optional[str]:
        return None if self.security else repair_instruction(self.question, self.confirmed, self.sql)

    @property
    def clarifications(self) -> list:
        """Candidate clarification questions for uncertain interpretations (never used to rewrite SQL)."""
        return [CLARIFY.get(f.code, "Please clarify: {o}").format(o=f.msg) for f in self.uncertain]


@dataclass
class IntentRevalidation:
    accepted: bool
    security: Optional[str]
    verdict: Optional[IntentVerdict]
    resolved: list = field(default_factory=list)
    persisting: list = field(default_factory=list)
    introduced: list = field(default_factory=list)


@dataclass
class Suspicion:
    code: str
    cls: str
    obligation: str
    cue: str
    key: str
    decisive: bool = False                 # evidence alone confirms (no ask needed)
    structural: bool = False               # SQL + question prove it (no data needed)
    probe: Optional[Callable] = None       # (ev, ctx) -> ("supports" | "refutes" | "inconclusive", evidence dict)


# ====================================================================== question cues
_NUM_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "one": 1}
_NUMW = "|".join(_NUM_WORDS)
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
_SCALAR = re.compile(r"^\W*(?:how many|how much|what is the (?:total|average|combined|overall|sum|number|count|mean|median|maximum|minimum|highest|lowest|largest|smallest|combined)|"
                     r"what was the (?:total|average|combined|number)|what(?:'s| is) (?:the )?(?:average|total)|what percentage|what share|what proportion|count the|"
                     r"give (?:me )?the (?:total|average|number))\b", re.I)
_GROUP_CUE = re.compile(r"\b(each|per|every|for all|broken down|break down|grouped|group by|one row per|respectively|by (?:the )?(?:month|year|quarter|week|day|region|category|type|status)s?)\b", re.I)
_THRESH = re.compile(rf"\b(more than|greater than|larger than|bigger than|over|above|exceed(?:s|ed|ing)?|at least|no fewer than|not fewer than|fewer than|less than|smaller than|under|below|"
                     rf"at most|no more than|not more than|up to|not exceeding)\s+\$?(\d[\d,]*(?:\.\d+)?|{_NUMW})\b(?!\s*(?:%|percent))", re.I)
_THRESH_OR = re.compile(rf"\b(\d+|{_NUMW})\s+or\s+(more|fewer|less|greater)\b", re.I)
_YEAR = re.compile(r"\b((?:19|20)\d{2})\b")
_FULLDATE = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({'|'.join(_MONTHS)})\s+((?:19|20)\d{{2}})\b|\b({'|'.join(_MONTHS)})\s+(\d{{1,2}}),?\s+((?:19|20)\d{{2}})\b", re.I)
_PERIOD = re.compile(rf"\b(q[1-4]|(?:first|second|third|fourth|last|previous|past|current|this|next)\s+(?:\w+\s+)?(?:quarter|month|week|year)|year to date|last \d+ (?:days|weeks|months|years)|"
                     rf"since\s+\w+|(?:{'|'.join(_MONTHS)}))\b", re.I)
_REL_DATA = re.compile(r"\b(most recent|latest|last)\s+(?:\w+\s+){0,2}?(month|quarter|year|week)\b", re.I)
_REL_DATA2 = re.compile(r"\b(for which we have|that we have|we have any|in the data|of the data|on record|recorded|available|we hold|with any)\b", re.I)
_NEG = re.compile(r"\b(never|haven't|hasn't|have not|has not|had not|did not|didn't|(?:do|does) not have|(?:don't|doesn't) have|not (?:a single|any|yet|once|ever)|without (?:any|a|an|ever)|no longer|none of|nobody|no\s+\w+\s+(?:have|has|had|did|ever|at all|yet))\b", re.I)
_NEG_EXCL = re.compile(r"\b(no (?:more|fewer|less|greater|later|earlier) than|not (?:more|fewer|less|greater|later|earlier) than|not exceeding|at least|if none|none if|zero if|or none|not necessarily|"
                       r"whether or not|not just|no matter)\b", re.I)
_DESC = re.compile(r"\b(most(?! recent)|highest|largest|biggest|longest|greatest|top|best|maximum|most recent|latest|newest)\b", re.I)
_ASC = re.compile(r"\b(least|lowest|smallest|fewest|shortest|minimum|worst|bottom|earliest)\b", re.I)
_TIE = re.compile(r"\b(tie[ds]?|tying|several \w+ (?:are|tie)|equally|joint)\b", re.I)
_ROUND = re.compile(rf"\bround(?:ed|ing)?\s+(?:it\s+)?to\s+(\d+|{_NUMW}|zero|no)\s+(?:decimal|digit|place|dp)", re.I)
_ORDER_CUE = re.compile(r"\b(sorted|sort(?:ed)? by|alphabetical(?:ly)?|in (?:descending|ascending) order|from (?:highest|lowest|largest|smallest|oldest|newest|most|least)|"
                        r"highest first|lowest first|newest first|oldest first|latest first|earliest first|ordered by|in order of)\b", re.I)
_DIFFERENT = re.compile(r"\b(different|distinct|unique)\b", re.I)
_ZERO = re.compile(r"\b(zero (?:if|where|when|for)|(?:shown?|showing|with|as|counts?|give) (?:a )?zero|include [\w ]{0,30}?(?:that|which|who|with)? ?(?:had|have|has|with) none|include [\w ]{0,30}?that had no|"
                   r"even (?:those|if|those with) (?:none|no|zero)|including (?:those )?(?:with )?(?:none|no|zero))\b", re.I)
_LEAVEOUT = re.compile(r"\b(leav(?:e|ing) out|leave off|exclude|excluding|omit(?:ting)?|only list|do not (?:list|show|include)|don't (?:list|show|include)|skip)\b[^.?]*\b(no|none|nobody|never|zero|without|not)\b", re.I)
_MEAS_ITEM = re.compile(r"\b(?:(?:with|and|plus)\s+(?:the\s+|their\s+|its\s+|a\s+)?|(?:show|give|list|display|return)\s+(?:me\s+)?(?:the\s+|their\s+|its\s+|each\s+)?)"
                        r"((?:total|average|mean|combined|overall|number of|count of|sum of|percentage|how many|maximum|minimum)\b[^,.?;]*)", re.I)
_OUT_LIST = re.compile(r"\b(?:show|give|list|display|return|include|provide)(?: me)?\s+(?:the |their |its |each |every )*([^.?;]+)", re.I)
_GENERIC_ITEM = {"the", "their", "its", "each", "every", "a", "an", "of", "one", "row", "rows", "per", "for", "with", "that", "also", "and"}
_MEASURE_ITEM_START = re.compile(r"^(?:total|average|mean|combined|overall|number|count|sum|percentage|how many|maximum|minimum|weight|value of)\b", re.I)
_ID_WORDS = {"id", "ids", "identifier", "key", "code", "number", "no"}


def _stem(w: str) -> str:
    w = w.lower()
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith(("ses", "xes", "ches", "shes")):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def _toks(s: str) -> list:
    return [_stem(t) for t in re.findall(r"[a-z0-9]+", s.lower())]


def _numval(tok: str) -> Optional[float]:
    t = tok.lower().replace(",", "")
    if t in _NUM_WORDS:
        return float(_NUM_WORDS[t])
    try:
        return float(t)
    except ValueError:
        return None


def _sql_numbers(tree) -> list:
    out = []
    for lit in tree.find_all(exp.Literal):
        if not lit.is_string:
            try:
                out.append(float(lit.this))
            except ValueError:
                pass
        else:                                                # '14 days' intervals, '2026-01-01', '5'
            out.extend(float(x) for x in re.findall(r"(?<![\d.])\d+(?:\.\d+)?(?![\d])", lit.this))
    return out


ADVICE = {
    "grain_scalar_grouped": "The question asks for ONE value: remove the GROUP BY (aggregate over the whole filtered set) or wrap the per-group query and aggregate it once more; return a single row.",
    "grain_ungrouped": "The question asks for one row per entity: add the GROUP BY on the entity key and select the entity with the aggregate.",
    "grain_key_mismatch": "Group by the entity named in the question (its primary key, also shown as its name), not by a different entity.",
    "measure_missing": "Return the requested quantity as an aggregate column (COUNT / SUM / AVG as the question says) with an alias.",
    "measure_count_short": "Return every requested quantity as its own aggregate column.",
    "output_item_missing": "Add the column the question asked to see to the SELECT list (and no unrelated columns).",
    "entity_id_dup": "Rows that look identical belong to different entities: also return the entity key (primary key) next to the name.",
    "entity_id_ambiguous": "The name is not unique across the entity: also return the entity key next to the name.",
    "identifier_only": "Return the descriptive name of the entity next to its identifier, as the question asks for the entities themselves.",
    "threshold_dropped": "The numeric condition stated in the question is missing from the SQL: add it (WHERE or HAVING) with the right comparison.",
    "threshold_boundary": "Fix the comparison so that the bound matches the wording (more than N is > N; at least N is >= N; fewer than N is < N; at most N is <= N).",
    "distinct_count": "Count each entity once: COUNT(DISTINCT <entity key>) because the question says 'different / distinct / unique'.",
    "qualifier_unread": "The question qualifies the entities by a stored attribute that the SQL never reads: add that predicate (use the stored value).",
    "zero_rows_dropped": "The question wants entities with none shown as zero: start from the entity table and LEFT JOIN (or use scalar subqueries / COALESCE) so entities without rows stay.",
    "zero_rows_included": "The question leaves out entities with none: filter them out (HAVING count > 0 or INNER JOIN / EXISTS).",
    "join_key_mismatch": "Join along the declared foreign-key path (the compared columns identify different entities); add the missing intermediate table.",
    "period_dropped": "Apply the period stated in the question to the right date column (half-open range).",
    "period_relative_data": "'Most recent / last' refers to the data: anchor on the maximum date in the data (subquery), not CURRENT_DATE / NOW().",
    "negation_missing": "The question excludes / negates something that the SQL never negates: use NOT EXISTS / NOT IN / <> as the wording requires.",
    "negation_child_scope": "'Never / has no' applies to the entity as a whole: use NOT EXISTS over ALL its child rows correlated to the entity (not to one joined child row).",
    "ranking_direction": "The ORDER BY direction contradicts the wording (most / highest / largest -> DESC; least / lowest / smallest -> ASC).",
    "topn_count": "The number of rows requested in the question differs from the LIMIT / rank cut in the SQL: use the number stated in the question.",
    "round_contract": "Round the output as the question states (ROUND(x, n) with n decimal places).",
    "order_missing": "Add the ORDER BY the question asks for.",
}
CLARIFY = {
    "grain_key_mismatch": "Should the result have one row per {o}?", "output_item_missing": "Which columns should be shown? ({o})", "identifier_only": "Should names be shown with the ids? ({o})",
    "qualifier_unread": "Should the result be restricted? ({o})", "negation_missing": "Is a negative condition intended? ({o})", "entity_id_ambiguous": "Should an identifier be shown? ({o})",
}


def repair_instruction(question: str, confirmed: list, sql: str = "", max_findings: int = 3) -> Optional[str]:
    """Compact, generic instruction built ONLY from confirmed findings (M20 findings first, then intent findings). None when nothing is confirmed."""
    if not confirmed:
        return None
    lines = []
    for i, f in enumerate(confirmed[:max_findings], 1):
        ev = "; ".join(f"{k}={json.dumps(v, default=str)[:80]}" for k, v in (f.evidence or {}).items() if k not in ("proof", "queries", "ms"))
        advice = ADVICE.get(f.code) or V._ADVICE.get(f.code, "fix this defect.")
        lines.append(f"{i}. [{f.code}] {f.msg}" + (f" Evidence: {ev}." if ev else "") + f" Fix: {advice}")
    return ("The SQL below was checked against the question and the database and has confirmed defect(s). Change ONLY what is needed to fix them; keep the projection, "
            "filters and joins otherwise unchanged and read-only. Return JSON {\"sql\": ...}.\n" + (f"QUESTION: {question}\n" if question else "") + "\n".join(lines) + (f"\nSQL: {sql}" if sql else ""))


# ====================================================================== per-(question, SQL) context
@dataclass
class _Out:
    name: str
    tokens: set
    kind: str                      # col | agg | expr | star
    tid: Optional[str] = None
    col: Optional[str] = None
    is_key: bool = False


class _Ctx:
    def __init__(self, iv: "IntentVerifier", question: str, sql: str):
        self.iv, self.meta = iv, iv.base.meta
        self.q, self.ql = question.strip(), question.strip().lower()
        self.sql = sql.strip().rstrip(";")
        fixed, _ = fix_reserved_aliases(self.sql)
        tree = sqlglot.parse_one(fixed, read="postgres")
        self.tree = qualify(tree, schema=schema_map(iv.base.tables), dialect="postgres", validate_qualify_columns=True, identify=False)
        self.root = build_scope(self.tree)
        self.top = self.tree if isinstance(self.tree, exp.Select) else None
        self.sql_l = self.sql.lower()
        self.scopes = [sc for sc in self.root.traverse() if isinstance(sc.expression, exp.Select)] if self.root else []
        self.alias_tid: dict = {}
        if self.top is not None and self.root is not None:
            for al, src in self.root.sources.items():
                if isinstance(src, exp.Table):
                    self.alias_tid[al] = f"{src.db}.{src.name}"
        self.all_tids = sorted({f"{t.db}.{t.name}" for t in self.tree.find_all(exp.Table) if f"{t.db}.{t.name}" in self.meta.allowed})
        self.colnames = {c.name.lower() for c in self.tree.find_all(exp.Column)}
        self.outs = self._outs()
        self._exec = None

    def tid_of(self, col: exp.Column, scope=None) -> Optional[str]:
        sources = (scope or self.root).sources if (scope or self.root) is not None else {}
        src = sources.get(col.table)
        return f"{src.db}.{src.name}" if isinstance(src, exp.Table) else None

    def _outs(self) -> list:
        outs = []
        if self.top is None:
            return outs
        for e in self.top.expressions:
            inner = e.this if isinstance(e, exp.Alias) else e
            name = e.alias_or_name
            if isinstance(inner, exp.Star) or (isinstance(inner, exp.Column) and isinstance(inner.this, exp.Star)):
                outs.append(_Out("*", set(), "star")); continue
            if isinstance(inner, exp.Column):
                tid = self.tid_of(inner)
                toks = set(_toks(name)) | set(_toks(inner.name))
                key = bool(tid and (inner.name in self.meta.pk(tid) or any(inner.name in (fk.get("columns") or []) for fk in (self.meta.tables[tid].get("foreign_keys") or []))))
                outs.append(_Out(name, toks, "col", tid, inner.name, key))
            else:
                agg = bool(inner.find(exp.AggFunc, exp.Window, exp.Subquery))
                outs.append(_Out(name, set(_toks(name)), "agg" if agg else "expr"))
        return outs

    def execute(self, ev: _Ev) -> list:
        """Rows of the SQL itself (bounded), a read-only evidence query."""
        if self._exec is None:
            self._exec = ev.q(f"SELECT * FROM ({self.sql}) AS _r LIMIT 2001")
        return self._exec

    def base_select(self, scope_sel, exprs, where=None, group=None, having=None):
        p = scope_sel.copy()
        for k in ("order", "limit", "offset", "having", "group", "distinct", "qualify", "windows"):
            p.set(k, None)
        p.set("expressions", [exp.maybe_parse(e, dialect="postgres") if isinstance(e, str) else e for e in exprs])
        p.set("where", exp.Where(this=where) if where is not None else None)
        if group:
            p.set("group", exp.Group(expressions=[g.copy() for g in group]))
        if having is not None:
            p.set("having", exp.Having(this=having))
        if p is not self.tree and self.tree.args.get(V._WITH) is not None and p.args.get(V._WITH) is None:
            p.set(V._WITH, self.tree.args[V._WITH].copy())
        return p


# ====================================================================== the verifier
class IntentVerifier:
    """R5 verifier. ``base`` is the M20 Verifier 2.0 (built from ``tables``/``samples``/``run_readonly`` when not given)."""

    def __init__(self, tables: list, samples: Optional[dict] = None, run_readonly: Optional[Callable] = None, ask: Optional[Ask] = None, base: Optional[V.Verifier] = None, *,
                 ddl: Optional[str] = None, max_probes: int = 12, max_asks: int = 2, max_suspicions: int = 6, tie_aware: bool = True, contract_asks: bool = False,
                 entity_asks: bool = False):
        """``contract_asks``: also raise the ask-class output-contract suspicions (entity listed without its identifier / identifier without its name); they cost one ask for
        every name-only or id-only listing, so they are OFF by default. ``entity_asks``: also raise 'entity noun grounded to a table the SQL never reads' (ask-class)."""
        self.base = base or V.Verifier(tables, samples=samples, ddl=ddl, run_readonly=run_readonly, max_probes=24)
        self.tables, self.samples = tables, samples or {}
        self.run = run_readonly if run_readonly is not None else self.base.run
        self.ask, self.max_probes, self.max_asks, self.max_suspicions, self.tie_aware = ask, max_probes, max_asks, max_suspicions, tie_aware
        self.contract_asks, self.entity_asks = contract_asks, entity_asks
        self._base_any = None

    # -- base selection: a question that says "if several tie, include all" makes any boundary tie a defect (M20 policy 'any')
    def _base_for(self, question: str) -> V.Verifier:
        if self.tie_aware and _TIE.search(question) and self.base.tie_policy != "any":
            if self._base_any is None:
                self._base_any = copy.copy(self.base)
                self._base_any.tie_policy = "any"
            return self._base_any
        return self.base

    # ------------------------------------------------------------------ public API
    def verify(self, question: str, sql: str, *, expect_columns: Optional[list] = None) -> IntentVerdict:
        t0 = time.perf_counter()
        v = IntentVerdict(question=question, sql=sql)
        base = self._base_for(question).verify(sql, "C4", expect_columns=expect_columns)
        v.base, v.security = base, base.security
        v.findings = list(base.findings)
        v.evidence_queries = base.evidence_queries
        if base.security:
            v.ms = (time.perf_counter() - t0) * 1000
            return v
        ts = time.perf_counter()
        try:
            ctx = _Ctx(self, question, sql)
        except Exception as e:  # noqa: BLE001
            v.unanalysed = f"{type(e).__name__}: {str(e).splitlines()[0][:100] if str(e) else ''}"
            v.ms = (time.perf_counter() - t0) * 1000
            return v
        susp = self._suspicions(ctx)
        v.static_ms = (time.perf_counter() - ts) * 1000
        v.suspicions = len(susp)
        ev = _Ev(self.run, self.base.meta.allowed, self.max_probes) if self.run else None
        for s in susp[: self.max_suspicions]:
            v.intent.append(self._decide(s, ctx, ev, v))
        if ev:
            v.intent_queries = len(ev.queries)
            v.evidence_queries += len(ev.queries)
        v.findings = list(base.findings) + v.intent
        v.ms = (time.perf_counter() - t0) * 1000
        return v

    def revalidate(self, question: str, new_sql: str, prior: Optional[IntentVerdict] = None) -> IntentRevalidation:
        """Repaired SQL: security check, M20 revalidation semantics (no confirmed finding may remain / be introduced) and the intent pipeline again.
        An obligation confirmed before must no longer be supported by evidence; if it still is, it counts as persisting (the ask stage, when wired, is consulted again and
        may clear it with 'satisfied')."""
        v = self.verify(question, new_sql)
        if v.security:
            return IntentRevalidation(False, v.security, v)
        now = {f.key for f in v.confirmed}
        before = {f.key for f in prior.confirmed} if prior else set()
        still_supported = {f.key for f in v.intent if f.severity in ("uncertain",)}      # supported by evidence but not decisive and not violated
        persisting = sorted((before & now) | ((before & still_supported) if self.ask is None else set()))
        introduced = sorted(now - before)
        resolved = sorted(before - set(persisting))
        return IntentRevalidation(not now and not persisting, None, v, resolved=resolved, persisting=persisting, introduced=introduced)

    # ------------------------------------------------------------------ decision
    def _decide(self, s: Suspicion, ctx: _Ctx, ev: Optional[_Ev], v: IntentVerdict) -> IntentFinding:
        mk = lambda sev, basis=None, evd=None, askv=None: IntentFinding(cls=s.cls, code=s.code, msg=s.obligation, key=s.key, severity=sev, basis=basis, cue=s.cue,  # noqa: E731
                                                                         evidence_kind="structural" if s.structural else "data", evidence=evd, ask_verdict=askv)
        if s.structural:
            return mk("confirmed", "structural", {"proof": "static"})
        if s.probe is None or ev is None:
            return mk("inconclusive", None, {"reason": "no evidence source"})
        q0 = len(ev.queries)
        try:
            st, evd = s.probe(ev, ctx)
        except EvidenceError as e:
            return mk("inconclusive", None, {"reason": str(e)})
        evd = {**evd, "queries": len(ev.queries) - q0}
        if st == "refutes":
            return mk("refuted", None, evd)
        if st != "supports":
            return mk("inconclusive", None, evd)
        if s.decisive:
            return mk("confirmed", "evidence", evd)
        if self.ask is None or v.calls_to_ask >= self.max_asks:
            return mk("uncertain", None, evd)
        v.calls_to_ask += 1
        summary = evidence_summary(evd)
        try:
            ans = self.ask(v.question, s.obligation, v.sql, summary)
        except Exception:  # noqa: BLE001
            ans = "unsure"
        v.asked.append({"code": s.code, "key": s.key, "answer": ans})
        if ans == "violated":
            return mk("confirmed", "ask", evd, ans)
        if ans == "satisfied":
            return mk("refuted", None, evd, ans)
        return mk("uncertain", None, evd, ans)

    # ------------------------------------------------------------------ suspicion generation
    DETECTORS = ("d_grain", "d_key_grounding", "d_measures", "d_output_items", "d_identity", "d_thresholds", "d_distinct", "d_qualifiers", "d_zero_rows", "d_join_keys",
                 "d_period", "d_relative_data", "d_negation", "d_ranking", "d_round_order", "d_contract", "d_entity_unread")

    def _suspicions(self, ctx: _Ctx) -> list:
        out, seen = [], set()
        for name in self.DETECTORS:
            try:
                for s in getattr(self, name)(ctx) or []:
                    if s.key not in seen:
                        seen.add(s.key); out.append(s)
            except Exception:  # noqa: BLE001  (a detector bug must never break verification)
                continue
        out.sort(key=lambda s: (not (s.structural or s.decisive), s.cls))
        return out

    # -- grain ---------------------------------------------------------------------------
    def d_grain(self, ctx: _Ctx):
        top, out = ctx.top, []
        if top is None:
            return out
        grouped = bool(top.args.get("group") and top.args["group"].expressions)
        scalar = _SCALAR.search(ctx.ql) and not _GROUP_CUE.search(ctx.ql)
        if scalar and grouped:
            def probe(ev, c):
                n = len(c.execute(ev))
                return ("supports", {"rows_returned": n}) if n > 1 else ("refutes", {"rows_returned": n})
            m = _SCALAR.search(ctx.ql)
            out.append(Suspicion("grain_scalar_grouped", "grain", f"grain: a single value is asked ('{m.group(0).strip()}...') but the SQL groups and may return several rows", m.group(0).strip(),
                                 "grain:scalar", decisive=True, probe=probe))
        agg_out = any(e.find(exp.AggFunc) is not None and not e.find(exp.Subquery) for e in top.expressions) and not top.find(exp.Window)
        if _GROUP_CUE.search(ctx.ql) and agg_out and not grouped and not top.args.get("distinct"):
            cue = _GROUP_CUE.search(ctx.ql).group(0)
            def probe2(ev, c):
                n = len(c.execute(ev))
                return ("supports", {"rows_returned": n}) if n <= 1 else ("refutes", {"rows_returned": n})
            if re.search(r"\b(each|per|every)\b", cue, re.I) and not re.search(r"\b(each|every)\s+(?:of\s+)?(?:them|these|those)\b", ctx.ql):
                out.append(Suspicion("grain_ungrouped", "grain", f"grain: one row per entity is asked ('{cue}') but the SQL aggregates without GROUP BY", cue, "grain:ungrouped", decisive=True, probe=probe2))
        return out

    _NOUN = re.compile(r"\b(?:for each|for every|per|each|by each|for all)\s+(?:individual\s+)?(?:(?:the|its|their)\s+)?([a-z][a-z' ]{1,30}?)(?=\s*(?:[,?.]|\band\b|\bin\b|\bwith\b|\bthat\b|\bwho\b|\bwhich\b|\bof\b|\bon\b|\bat\b|\bdid\b|\bhas\b|\bhave\b|\bwas\b|\bwere\b|\bhow\b|\bwhat\b|$))", re.I)

    def _ground_table(self, noun: str) -> Optional[str]:
        words = noun.strip().split()
        tid = self._table_named(words[-1])
        if tid or len(words) < 2:
            return tid
        tid = self._table_named(words[0])                       # "each person place?" -> persons; but "each style family" asks for the attribute, not the table
        if tid and any(_stem(words[1]) in _toks(c["name"].replace("_", " ")) for c in self.base.meta.tables[tid]["columns"]):
            return None
        return tid

    def _table_named(self, word: str) -> Optional[str]:
        head = _stem(word)
        cands = []
        for tid in self.base.meta.tables:
            t = tid.split(".")[-1]
            ts = [_stem(x) for x in t.split("_")]
            if _stem(t) == head or ts == [head] or (ts and ts[-1] == head and len(ts) == 1):
                cands.append(tid)
        return cands[0] if len(cands) == 1 else None

    def d_key_grounding(self, ctx: _Ctx):
        top = ctx.top
        if top is None or not (top.args.get("group") and top.args["group"].expressions):
            return []
        m = self._NOUN.search(ctx.q)
        if not m:
            return []
        tid = self._ground_table(m.group(1))
        if not tid:
            return []
        gcols = [g for g in top.args["group"].expressions if isinstance(g, exp.Column)]
        if len(gcols) != len(top.args["group"].expressions):
            return []
        fks = {tuple(fk.get("columns") or []): fk.get("references_table") for t in self.base.meta.tables.values() for fk in (t.get("foreign_keys") or [])}
        ok = False
        for g in gcols:
            gt = ctx.tid_of(g)
            identifies = gt == tid and (g.name in self.base.meta.pk(tid) or re.search(r"(^|_)(name|title|label|code)$", g.name))
            if identifies or (gt and any(fk.get("references_table") == tid and g.name in (fk.get("columns") or []) for fk in (self.base.meta.tables[gt].get("foreign_keys") or []))):
                ok = True
        if ok:
            return []
        pk = self.base.meta.pk(tid)
        al = next((a for a, t in ctx.alias_tid.items() if t == tid), None)

        def probe(ev, c):
            if al and pk:
                where = _and(_conj(c.top.args["where"].this)) if c.top.args.get("where") else None
                sel = c.base_select(c.top, [f"COUNT(DISTINCT {al}.{pk[0]}) AS n_entities"], where=where)
                ent = _num(ev.q(sel)[0][0])
                grp = len(c.execute(ev))
                return ("supports", {"groups": grp, "entities": ent}) if grp != ent else ("refutes", {"groups": grp, "entities": ent})
            # the entity table is not read: count the entities through a foreign key that references it
            for a, t in c.alias_tid.items():
                for fk in self.base.meta.tables[t].get("foreign_keys") or []:
                    if fk.get("references_table") == tid and len(fk.get("columns") or []) == 1:
                        where = _and(_conj(c.top.args["where"].this)) if c.top.args.get("where") else None
                        ent = _num(ev.q(c.base_select(c.top, [f"COUNT(DISTINCT {a}.{fk['columns'][0]}) AS n_entities"], where=where))[0][0])
                        grp = len(c.execute(ev))
                        return ("supports", {"groups": grp, "entities": ent, "via": f"{t}.{fk['columns'][0]}"}) if grp != ent else ("refutes", {"groups": grp, "entities": ent})
            return "inconclusive", {"reason": "no declared path to the named entity"}
        return [Suspicion("grain_key_mismatch", "grain", f"grain: 'for each {m.group(1).strip()}' means one row per {tid}, but the SQL groups by {', '.join(_sql(g) for g in gcols)}",
                          m.group(0), f"grain:key:{tid}", decisive=False, probe=probe)]

    # -- projection ----------------------------------------------------------------------
    def d_measures(self, ctx: _Ctx):
        top = ctx.top
        if top is None:
            return []
        items = [m.group(1).strip() for m in _MEAS_ITEM.finditer(ctx.q)]
        if _SCALAR.search(ctx.ql) and not items:
            items = [ctx.q.split("?")[0][:40]]
        if not items:
            return []
        has_agg = ctx.tree.find(exp.AggFunc, exp.Window) is not None or ctx.top.find(exp.Subquery) is not None
        out = []
        if not has_agg:
            out.append(Suspicion("measure_missing", "projection", f"measure: the question asks for a computed quantity ('{items[0][:50]}') but the SQL has no aggregate", items[0][:50], "projection:measure",
                                 structural=True))
        elif ctx.tree.find(exp.Subquery) is None and ctx.tree.find(exp.CTE) is None and len(ctx.root.sources) and all(isinstance(s, exp.Table) for s in ctx.root.sources.values()):
            n_have = sum(1 for o in ctx.outs if o.kind in ("agg", "expr"))
            n_need = len(items)
            if not _SCALAR.search(ctx.ql) and 0 < n_have < n_need:
                out.append(Suspicion("measure_count_short", "projection", f"measure: {n_need} computed quantities are asked ({'; '.join(i[:30] for i in items)}) but the SELECT has {n_have}",
                                     items[0][:50], "projection:measure_count", decisive=False, probe=lambda ev, c: ("supports", {"asked": n_need, "returned": n_have})))
        return out

    def d_output_items(self, ctx: _Ctx):
        top = ctx.top
        if top is None or any(o.kind == "star" for o in ctx.outs):
            return []
        m = _OUT_LIST.search(ctx.q)
        if not m:
            return []
        raw = re.split(r",\s*|\s+and\s+|\s*;\s*", m.group(1))
        out = []
        out_tokens = [o.tokens for o in ctx.outs]
        all_tok = set().union(*out_tokens) if out_tokens else set()
        for it in raw:
            words = [w for w in re.findall(r"[A-Za-z0-9']+", it) if w.lower() not in _GENERIC_ITEM]
            if not words or len(words) > 4 or _MEASURE_ITEM_START.match(" ".join(words)):
                continue
            if re.search(r"\b(if|where|when|that|who|which|than|zero|none|per|every|not|never|in|at|on|from|during|across)\b", it, re.I):
                continue
            itoks = [t for t in _toks(" ".join(words)) if t not in ("name", "id", "identifier")]
            kinds = {t for t in _toks(" ".join(words)) if t in ("name", "id", "identifier")}
            ok = False
            for ot in out_tokens:
                if set(itoks) <= ot and (not kinds or (("name" in kinds and ({"name", "title", "label"} & ot or itoks and not (kinds - {"name"}))) or ("id" in kinds or "identifier" in kinds) and ({"id", "key", "code"} & ot))):
                    ok = True; break
            if not ok and itoks and set(itoks) <= all_tok and not kinds:
                ok = True
            if ok:
                continue
            # derivable from a column of a table the SQL reads but never outputs
            cand = []
            for tid in ctx.all_tids:
                for c in self.base.meta.tables[tid]["columns"]:
                    ct = set(_toks(c["name"]))
                    if (itoks and set(itoks) <= ct) or (not itoks and kinds and ct & kinds):
                        cand.append(f"{tid}.{c['name']}")
            if not cand:
                continue
            label = " ".join(words)
            out.append(Suspicion("output_item_missing", "projection", f"projection: the question asks to show '{label}' but no output column carries it (derivable from {cand[0]})", label,
                                 f"projection:item:{label.lower()}", decisive=False, probe=(lambda ev, c, cand=cand, label=label: ("supports", {"missing": label, "derivable_from": cand[:3]}))))
        return out

    def d_identity(self, ctx: _Ctx):
        top = ctx.top
        if top is None or not ctx.outs or _SCALAR.search(ctx.ql) or any(o.kind in ("agg", "star") for o in ctx.outs):
            return []
        if top.args.get("group") or top.args.get("distinct") or not re.match(r"^\W*(which|who|whose|list|show|give|name|what (?:are|were))\b", ctx.ql):
            return []
        if re.search(r"\b(id|ids|identifier|code|number)\b", ctx.ql) or re.search(r"\b(show|give|list|display|return)\b[^.?]*\b(names?|titles?|labels?)\b", ctx.ql):
            return []                                            # the user asked for names (or ids) explicitly: the contract is stated
        cols = [o for o in ctx.outs if o.kind == "col" and o.tid]
        if len(cols) != len([o for o in ctx.outs]):
            return []
        out = []
        for tid in sorted({o.tid for o in cols}):
            mine = [o for o in cols if o.tid == tid]
            pk = self.base.meta.pk(tid)
            if not pk or any(o.col in pk for o in mine):
                continue
            desc = [o for o in mine if re.search(r"(^|_)(name|title|label)$", o.col or "")]
            if not desc:
                continue
            if any(o.is_key for o in mine):
                continue
            def probe(ev, c, tid=tid, mine=mine, pk=pk):
                rows = c.execute(ev)
                dup = len(rows) - len({tuple(map(str, r)) for r in rows})
                if dup > 0:
                    return "supports", {"duplicate_rows": dup, "rows": len(rows), "entity": tid, "decisive": True}
                return "refutes", {"duplicate_rows": 0}
            out.append(Suspicion("entity_id_dup", "projection", f"identity: entities of {tid} are listed by {', '.join(o.col for o in mine)} without their key", ", ".join(o.col for o in mine),
                                 f"projection:id:{tid}", decisive=False, probe=probe))
        return out

    # -- predicates ----------------------------------------------------------------------
    def d_thresholds(self, ctx: _Ctx):
        out, nums = [], _sql_numbers(ctx.tree)
        reqs = []
        for m in _THRESH.finditer(ctx.q):
            val = _numval(m.group(2))
            if val is None:
                continue
            cue = m.group(1).lower()
            if cue == "at least" and val == 1:
                continue
            reqs.append((cue, val, m.group(0)))
        for m in _THRESH_OR.finditer(ctx.q):
            val = _numval(m.group(1))
            if val is None or val == 1:
                continue
            reqs.append(({"more": "at least", "greater": "at least"}.get(m.group(2).lower(), "at most"), val, m.group(0)))
        for cue, val, text in reqs:
            near = [n for n in nums if abs(n - val) <= (1 if float(val).is_integer() and val <= 1000 else 0)]
            if not near:
                if val == 1:
                    continue
                out.append(Suspicion("threshold_dropped", "predicate", f"predicate: the question states '{text}' but the number {val:g} appears nowhere in the SQL", text, f"predicate:thr:{val:g}", structural=True))
                continue
            if val in nums and not ctx.tree.find(exp.Window):
                bad = self._boundary_bad(ctx, cue, val)
                if bad:
                    out.append(Suspicion("threshold_boundary", "predicate", f"predicate: '{text}' needs {bad[0]} but the SQL has '{bad[1]}'", text, f"predicate:bound:{val:g}", structural=True))
        return out

    @staticmethod
    def _boundary_bad(ctx, cue: str, val: float):
        want = {"more than": (">", val), "greater than": (">", val), "larger than": (">", val), "bigger than": (">", val), "over": (">", val), "above": (">", val), "exceed": (">", val),
                "exceeds": (">", val), "exceeded": (">", val), "exceeding": (">", val), "at least": (">=", val), "no fewer than": (">=", val), "not fewer than": (">=", val),
                "fewer than": ("<", val), "less than": ("<", val), "smaller than": ("<", val), "under": ("<", val), "below": ("<", val),
                "at most": ("<=", val), "no more than": ("<=", val), "not more than": ("<=", val), "up to": ("<=", val), "not exceeding": ("<=", val)}.get(cue)
        if not want or not float(val).is_integer():
            return None
        fam, v = want
        lo = fam in (">", ">=")
        need = v + 1 if fam == ">" else v - 1 if fam == "<" else v                      # inclusive integer bound
        cands = []
        for n in ctx.tree.find_all(exp.GT, exp.GTE, exp.LT, exp.LTE):
            a, b = n.this, n.expression
            if isinstance(b, exp.Literal) and not b.is_string and not isinstance(a, exp.Literal):
                op = {exp.GT: ">", exp.GTE: ">=", exp.LT: "<", exp.LTE: "<="}[type(n)]; lit = float(b.this)
            elif isinstance(a, exp.Literal) and not a.is_string and not isinstance(b, exp.Literal):
                op = {exp.GT: "<", exp.GTE: "<=", exp.LT: ">", exp.LTE: ">="}[type(n)]; lit = float(a.this)
            else:
                continue
            if abs(lit - v) > 1 or not lit.is_integer():
                continue
            if lo != (op in (">", ">=")):
                continue
            bound = lit + 1 if op == ">" else lit - 1 if op == "<" else lit
            cands.append((bound, f"{_sql(n)}"))
        if not cands or any(b == need for b, _ in cands):
            return None
        return (f"{'>=' if lo else '<='} {need:g} (inclusive bound {need:g})", cands[0][1])

    def d_distinct(self, ctx: _Ctx):
        top = ctx.top
        if top is None or not _DIFFERENT.search(ctx.ql) or not (_SCALAR.search(ctx.ql) or re.search(r"\b(number of|how many|count)\b", ctx.ql)):
            return []
        cnt = [c for c in top.find_all(exp.Count) if not c.args.get("distinct") and not isinstance(c.this, exp.Distinct) and not isinstance(c.this, exp.Star)
               and not c.find_ancestor(exp.Window) and c.find_ancestor(exp.Select) is top]
        if not cnt or top.args.get("distinct") or ctx.tree.find(exp.Subquery) is not None and any(isinstance(c, exp.Distinct) for c in ctx.tree.find_all(exp.Distinct)):
            return []
        c0 = cnt[0]
        arg = _sql(c0.this)

        def probe(ev, c):
            sel = c.base_select(c.top, [f"COUNT({arg}) AS n_all", f"COUNT(DISTINCT {arg}) AS n_distinct"], where=_and(_conj(c.top.args["where"].this)) if c.top.args.get("where") else None)
            r = ev.q(sel)[0]
            return ("supports", {"count": _num(r[0]), "count_distinct": _num(r[1])}) if _num(r[0]) != _num(r[1]) else ("refutes", {"count": _num(r[0]), "count_distinct": _num(r[1])})
        m = _DIFFERENT.search(ctx.q)
        return [Suspicion("distinct_count", "predicate", f"predicate: '{m.group(0)}' asks to count each entity once but the SQL has {_sql(c0)} without DISTINCT", m.group(0), "predicate:distinct", decisive=True, probe=probe)]

    def d_qualifiers(self, ctx: _Ctx):
        if ctx.top is None:
            return []
        qt = set(_toks(ctx.q))
        out = []
        vocab = {x for t in self.base.meta.tables for x in _toks(t.split(".")[-1].replace("_", " "))}      # a word that names a table is an entity noun, not a qualifier
        noun_toks = set(vocab)
        for m in self._NOUN.finditer(ctx.q):
            noun_toks |= set(_toks(m.group(1)))
        for tid in ctx.all_tids:
            t = self.base.meta.tables[tid]
            tname_toks = set(_toks(tid.split(".")[-1].replace("_", " ")))
            for c in t["columns"]:
                cn = c["name"]
                if cn.lower() in ctx.colnames:
                    continue
                dt = str(c.get("data_type", "")).lower()
                cand = None
                if dt.startswith("bool"):
                    ct = [x for x in _toks(cn.replace("_", " ")) if x not in ("is", "has", "flag", "ind")]
                    hit = [x for x in ct if x in qt and len(x) >= 5]
                    if hit and not (set(hit) & (tname_toks | noun_toks)):
                        cand = (f"{cn} = true", hit[0], f"{cn} IS TRUE")
                for val in (self.samples.get(tid) or {}).get(cn, []):
                    vt = _toks(str(val))
                    if len(str(val)) >= 5 and len(vt) == 1 and all(x in qt for x in vt) and not (set(vt) & (tname_toks | noun_toks)) and str(val).lower() not in ("none", "other", "yes", "no", "true", "false"):
                        cand = (f"{cn} = '{val}'", str(val), f"{cn} = '{str(val).replace(chr(39), chr(39) * 2)}'")
                        break
                if not cand:
                    continue
                al = next((a for a, tt in ctx.alias_tid.items() if tt == tid), None)
                if not al:
                    continue
                label, word, cond = cand

                def probe(ev, c, al=al, cond=cond, label=label):
                    where = _and(_conj(c.top.args["where"].this)) if c.top.args.get("where") else None
                    base = c.base_select(c.top, ["COUNT(*) AS n_all", f"COUNT(*) FILTER (WHERE {al}.{cond}) AS n_pred"], where=where)
                    r = ev.q(base)[0]
                    na, npd = _num(r[0]), _num(r[1])
                    return ("supports", {"rows_now": na, "rows_with_predicate": npd}) if 0 < npd < na else ("refutes", {"rows_now": na, "rows_with_predicate": npd})
                out.append(Suspicion("qualifier_unread", "predicate", f"predicate: the question mentions '{word}', which matches stored {tid}.{label}, but the SQL never reads {cn}", word,
                                     f"predicate:qual:{tid}.{cn}", decisive=False, probe=probe))
        return out

    def d_zero_rows(self, ctx: _Ctx):
        top = ctx.top
        if top is None or not (top.args.get("group") and top.args["group"].expressions):
            return []
        outer = any((j.side or "").upper() in ("LEFT", "RIGHT", "FULL") for j in ctx.tree.find_all(exp.Join))
        out = []
        gcols = [g for g in top.args["group"].expressions if isinstance(g, exp.Column)]
        if not gcols:
            return []
        m = _ZERO.search(ctx.ql)
        if m and not outer and not ctx.tree.find(exp.Subquery, exp.Union, exp.Exists):
            g0 = gcols[0]; tid = ctx.tid_of(g0)
            if tid:
                def probe(ev, c, tid=tid, al=g0.table):
                    conds = [x for x in (_conj(c.top.args["where"].this) if c.top.args.get("where") else []) if all(col.table == al for col in x.find_all(exp.Column))]
                    w = _and([x for x in conds])
                    sel = f"SELECT COUNT(*) FROM {tid} AS {al}" + (f" WHERE {_sql(w)}" if w is not None else "")
                    n_ent = _num(ev.q(sel)[0][0]); n_rows = len(c.execute(ev))
                    return ("supports", {"entities": n_ent, "rows_returned": n_rows}) if n_ent > n_rows else ("refutes", {"entities": n_ent, "rows_returned": n_rows})
                out.append(Suspicion("zero_rows_dropped", "predicate", f"predicate: the question wants entities with none shown as zero ('{m.group(0)}') but the SQL has no outer join, so {tid} rows without matches vanish",
                                     m.group(0), "predicate:zero_dropped", decisive=True, probe=probe))
        m2 = _LEAVEOUT.search(ctx.ql)
        if m2 and outer and not top.args.get("having"):
            def probe2(ev, c):
                rows = c.execute(ev)
                zeros = sum(1 for r in rows if any(isinstance(x, (int, float)) and not isinstance(x, bool) and x == 0 for x in r[1:]))
                return ("supports", {"rows_with_zero_measure": zeros, "rows": len(rows)}) if zeros else ("refutes", {"rows_with_zero_measure": 0, "rows": len(rows)})
            out.append(Suspicion("zero_rows_included", "predicate", f"predicate: the question leaves out entities with none ('{m2.group(0)[:40]}') but the SQL keeps outer-joined rows without a HAVING", m2.group(0)[:40],
                                 "predicate:zero_included", decisive=True, probe=probe2))
        return out

    # -- join-key grounding (question independent, structural) ----------------------------
    def _referent(self, tid: str, col: str) -> Optional[str]:
        t = self.base.meta.tables.get(tid) or {}
        for fk in t.get("foreign_keys") or []:
            if list(fk.get("columns") or []) == [col]:
                return fk.get("references_table")
        pk = self.base.meta.pk(tid)
        return tid if pk == [col] else None

    def d_join_keys(self, ctx: _Ctx):
        out = []
        for sc in ctx.scopes:
            pairs = []
            for n in sc.expression.find_all(exp.EQ):
                if isinstance(n.this, exp.Column) and isinstance(n.expression, exp.Column) and V._owner(n) is sc.expression:
                    pairs.append((n.this, n.expression, n))
            for n in sc.expression.find_all(exp.In):
                q = n.args.get("query")
                if isinstance(n.this, exp.Column) and q is not None and V._owner(n) is sc.expression:
                    inner = q.this if isinstance(q, exp.Subquery) else q
                    if isinstance(inner, exp.Select) and len(inner.expressions) == 1 and isinstance(inner.expressions[0], exp.Column):
                        pairs.append((n.this, inner.expressions[0], n, inner))
            for p in pairs:
                a, b = p[0], p[1]
                inner_sel = p[3] if len(p) > 3 else None
                sa = sc.sources.get(a.table)
                if inner_sel is not None:
                    isc = next((s for s in ctx.scopes if s.expression is inner_sel), None)
                    sb = isc.sources.get(b.table) if isc else None
                else:
                    sb = sc.sources.get(b.table)
                if not isinstance(sa, exp.Table) or not isinstance(sb, exp.Table):
                    continue
                ta, tb = f"{sa.db}.{sa.name}", f"{sb.db}.{sb.name}"
                if ta == tb or ta not in self.base.meta.tables or tb not in self.base.meta.tables:
                    continue
                ra, rb = self._referent(ta, a.name), self._referent(tb, b.name)
                if ra and rb and ra != rb:
                    out.append(Suspicion("join_key_mismatch", "grounding", f"join: {_sql(a)} (an identifier of {ra}) is compared with {_sql(b)} (an identifier of {rb}); no foreign key relates them",
                                         f"{_sql(a)}={_sql(b)}", f"grounding:join:{_sql(a)}={_sql(b)}", structural=True))
        return out

    # -- temporal -------------------------------------------------------------------------
    def _has_temporal(self, ctx: _Ctx) -> bool:
        if re.search(r"\b(date_trunc|extract|interval|current_date|now\(\)|current_timestamp|between)\b|'\d{4}-\d{2}(-\d{2})?", ctx.sql_l):
            return True
        for n in ctx.tree.find_all(exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ):
            for c in (n.this, n.expression):
                if isinstance(c, exp.Column):
                    tid = ctx.tid_of(c)
                    if tid and self.base.meta.col_type(tid, c.name).startswith(("date", "timestamp")):
                        return True
        return False

    def _date_cols(self, ctx: _Ctx) -> list:
        out = []
        for tid in ctx.all_tids:
            for c in self.base.meta.tables[tid]["columns"]:
                if str(c.get("data_type", "")).lower().startswith(("date", "timestamp")):
                    out.append((tid, c["name"]))
        pri = lambda x: (0 if re.search(r"(date|_on|_at|time|ts)$", x[1]) else 1)  # noqa: E731
        return sorted(out, key=pri)

    def d_period(self, ctx: _Ctx):
        out = []
        q = ctx.q
        dcols = self._date_cols(ctx)
        for m in _FULLDATE.finditer(q):
            day, mon, yr = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(5), m.group(4), m.group(6))
            iso = f"{yr}-{_MONTHS.index(mon.lower()) + 1:02d}-{int(day):02d}"
            if iso not in ctx.sql:
                out.append(Suspicion("period_dropped", "temporal", f"period: the question names the date {m.group(0)} but '{iso}' does not appear in the SQL", m.group(0), f"temporal:date:{iso}", structural=True))
        years = [y for y in _YEAR.findall(q) if y not in ctx.sql and not any(y in m.group(0) for m in _FULLDATE.finditer(q))]
        for y in dict.fromkeys(years):
            if not dcols:
                continue

            def probe(ev, c, y=y):
                best = None
                for tid, col in dcols[:3]:
                    r = ev.q(f"SELECT COUNT(*), COUNT(*) FILTER (WHERE EXTRACT(YEAR FROM {col}) = {y}) FROM {tid}")[0]
                    tot, inp = _num(r[0]), _num(r[1])
                    if tot > inp:
                        return "supports", {"year": y, "date_column": f"{tid}.{col}", "rows_total": tot, "rows_in_year": inp}
                    best = {"year": y, "date_column": f"{tid}.{col}", "rows_total": tot, "rows_in_year": inp}
                return "refutes", best or {}
            out.append(Suspicion("period_dropped", "temporal", f"period: the question says {y} but the SQL never applies that year", y, f"temporal:year:{y}", decisive=True, probe=probe))
        pm = _PERIOD.search(q)
        if pm and not _YEAR.search(q) and not self._has_temporal(ctx) and dcols and not re.search(r"\b(march|may)\b(?!\s+(?:of|\d))", pm.group(0), re.I):
            cue = pm.group(0)

            def probe2(ev, c):
                for tid, col in dcols[:3]:
                    r = ev.q(f"SELECT COUNT(DISTINCT DATE_TRUNC('month', {col})), COUNT(*) FROM {tid}")[0]
                    if _num(r[0]) > 1:
                        return "supports", {"date_column": f"{tid}.{col}", "distinct_months": _num(r[0]), "rows": _num(r[1])}
                return "refutes", {}
            out.append(Suspicion("period_dropped", "temporal", f"period: the question restricts to '{cue}' but the SQL has no date condition", cue, f"temporal:period:{cue.lower()}", decisive=False, probe=probe2))
        return out

    def d_relative_data(self, ctx: _Ctx):
        m = _REL_DATA.search(ctx.q)
        if not m or not _REL_DATA2.search(ctx.q) or not re.search(r"\b(current_date|now\(\)|current_timestamp)\b", ctx.sql_l) or re.search(r"\bmax\(", ctx.sql_l):
            return []
        dcols = self._date_cols(ctx)
        if not dcols:
            return []

        def probe(ev, c):
            for tid, col in dcols[:3]:
                r = ev.q(f"SELECT MAX({col}), CURRENT_DATE FROM {tid}")[0]
                if r[0] is not None:
                    try:
                        days = (r[1] - (r[0].date() if hasattr(r[0], "date") else r[0])).days
                    except Exception:  # noqa: BLE001
                        continue
                    return ("supports", {"latest_in_data": str(r[0])[:10], "today": str(r[1]), "days_apart": days}) if days > 31 else ("refutes", {"latest_in_data": str(r[0])[:10], "days_apart": days})
            return "inconclusive", {}
        return [Suspicion("period_relative_data", "temporal", f"period: '{m.group(0)}' is relative to the data ('{_REL_DATA2.search(ctx.q).group(0)}') but the SQL anchors on the current date", m.group(0),
                          "temporal:rel_data", decisive=True, probe=probe)]

    # -- negation -------------------------------------------------------------------------
    def d_negation(self, ctx: _Ctx):
        top = ctx.top
        out = []
        ql = _NEG_EXCL.sub(" ", ctx.ql)
        nm = _NEG.search(ql)
        has_neg = ctx.tree.find(exp.Not, exp.NEQ, exp.Except) is not None or any(isinstance(n, exp.Is) for n in ctx.tree.find_all(exp.Is)) \
            or re.search(r"=\s*(false|0)\b|\bnot\b|\bexcept\b|<>|!=", ctx.sql_l) is not None
        if nm and top is not None and not has_neg and not _SCALAR.search(ctx.ql):
            tid = next((o.tid for o in ctx.outs if o.tid), None) or (ctx.all_tids[0] if ctx.all_tids else None)
            if tid:
                def probe(ev, c, tid=tid):
                    n_all = _num(ev.q(f"SELECT COUNT(*) FROM {tid}")[0][0]); n_res = len({tuple(map(str, r)) for r in c.execute(ev)})      # joined duplicates counted once
                    return ("supports", {"entity": tid, "entity_rows": n_all, "rows_returned": n_res}) if n_all > n_res else ("refutes", {"entity_rows": n_all, "rows_returned": n_res})
                out.append(Suspicion("negation_missing", "negation", f"negation: the question says '{nm.group(0)}' but the SQL has no negation (NOT / <> / IS NULL / NOT EXISTS) at all", nm.group(0),
                                     "negation:missing", decisive=False, probe=probe))
        out.extend(self._neg_child_scope(ctx))
        return out

    def _neg_child_scope(self, ctx: _Ctx):
        top = ctx.top
        if top is None or not top.args.get("where") or not re.search(r"\b(never|no|not|without|haven't|hasn't)\b", ctx.ql):
            return []
        sc = next((s for s in ctx.scopes if s.expression is top), None)
        if sc is None:
            return []
        joins = list(top.args.get("joins") or [])
        if not joins or any((j.side or "") for j in joins):
            return []
        conj = _conj(top.args["where"].this)
        out = []
        for c in conj:
            ne = c.this if isinstance(c, exp.Not) else None
            if not isinstance(ne, exp.Exists):
                continue
            inner = ne.this.this if isinstance(ne.this, exp.Subquery) else ne.this
            corr = {col.table for col in inner.find_all(exp.Column) if col.table in sc.sources and col.table not in {s for s in (build_scope(inner).sources if build_scope(inner) else {})}}
            if len(corr) != 1:
                continue
            ca = next(iter(corr))
            ctid = ctx.alias_tid.get(ca)
            if not ctid or any(o.tid == ctid for o in ctx.outs):
                continue                                    # the listed entity IS the correlated table: the negation is per entity, as it should be
            # entity = the output table that is the parent of the correlated child alias via a declared foreign key
            for o in ctx.outs:
                if o.kind != "col" or not o.tid or o.tid == ctid:
                    continue
                fk = next((fk for fk in (self.base.meta.tables[ctid].get("foreign_keys") or []) if fk.get("references_table") == o.tid), None)
                pk = self.base.meta.pk(o.tid)
                ea = next((a for a, t in ctx.alias_tid.items() if t == o.tid), None)
                if not fk or not pk or not ea:
                    continue

                def probe(ev, c, ea=ea, pk=pk, ne=ne, c_=c, ctid=ctid):
                    others = [x for x in conj if x is not c_]
                    pos = exp.Exists(this=ne.this.copy())
                    h = f"SUM(CASE WHEN {_sql(pos)} THEN 1 ELSE 0 END) > 0 AND SUM(CASE WHEN NOT {_sql(pos)} THEN 1 ELSE 0 END) > 0"
                    sel = c.base_select(c.top, [f"{ea}.{pk[0]} AS k"], where=_and(others) if others else None, group=[exp.maybe_parse(f"{ea}.{pk[0]}", dialect="postgres")],
                                        having=exp.maybe_parse(h, dialect="postgres"))
                    sel.set("limit", exp.Limit(expression=exp.Literal.number(5)))
                    rows = ev.q(sel)
                    return ("supports", {"entities_with_both_kinds_of_child": len(rows), "child": ctid}) if rows else ("refutes", {"entities_with_both_kinds_of_child": 0})
                out.append(Suspicion("negation_child_scope", "negation", f"negation: 'never / no' is evaluated per {ctid} row (NOT EXISTS correlated to {ca}) while the entity listed is {o.tid}: an entity with some matching child is still returned",
                                     "never/no", f"negation:child:{ca}", decisive=True, probe=probe))
                break
        return out

    # -- ranking / output contract ---------------------------------------------------------
    def d_ranking(self, ctx: _Ctx):
        top, out = ctx.top, []
        if top is None:
            return out
        d, a = _DESC.search(ctx.ql.replace("at most", "").replace("at least", "")), _ASC.search(ctx.ql.replace("at least", ""))
        lim = top.args.get("limit")
        limn = None
        if lim is not None and isinstance(lim.expression, exp.Literal) and not lim.expression.is_string:
            limn = float(lim.expression.this)
        order = top.args.get("order")
        if lim is not None and order is not None and bool(d) != bool(a):
            o = order.expressions[0]
            k = o.this
            textual = isinstance(k, exp.Column) and self.base.meta.col_type(ctx.tid_of(k) or "", k.name) in ("text", "character varying", "varchar", "char")
            is_desc = bool(o.args.get("desc"))
            if not textual and not (len(order.expressions) > 1 and not isinstance(k, (exp.Count, exp.Sum, exp.Avg, exp.Max, exp.Min, exp.Column, exp.Alias))):
                if (d and not is_desc) or (a and is_desc):
                    cue = (d or a).group(0)
                    out.append(Suspicion("ranking_direction", "ranking", f"ranking: '{cue}' needs {'DESC' if d else 'ASC'} but the SQL orders {'DESC' if is_desc else 'ASC'}", cue, "ranking:direction", structural=True))
        if d or a:
            qn = re.search(rf"\b(?:top|which|what|the|gimme the|name the|list the|show the|give me the|first)\s+(\d+|two|three|four|five|six|seven|eight|nine|ten)\b(?!\s*(?:percent|%|decimal|digit|years?|months?|days?|hours?|kg|times|different|or more))", ctx.ql)
            if qn and not _SCALAR.search(ctx.ql):
                n = _numval(qn.group(1))
                if n and n >= 2 and not any(abs(x - n) < 1e-9 for x in _sql_numbers(ctx.tree)):
                    if limn is not None:
                        out.append(Suspicion("topn_count", "ranking", f"ranking: {qn.group(0)} rows are asked but the SQL cuts at LIMIT {limn:g}", qn.group(0), "ranking:n", structural=True))
                    else:
                        if not _TIE.search(ctx.ql):
                            out.append(Suspicion("topn_count", "ranking", f"ranking: {qn.group(0)} rows are asked but the SQL has no LIMIT / rank cut", qn.group(0), "ranking:n_nolimit", decisive=ctx.tree.find(exp.Subquery) is None,
                                             probe=lambda ev, c, n=n: (lambda r: ("supports", {"rows_returned": r, "asked": n}) if r > n else ("refutes", {"rows_returned": r, "asked": n}))(len(c.execute(ev)))))
        return out

    def d_round_order(self, ctx: _Ctx):
        top, out = ctx.top, []
        m = _ROUND.search(ctx.q)
        if m and top is not None:
            n = {"zero": 0, "no": 0}.get(m.group(1).lower(), _numval(m.group(1)))
            digs = []
            for r in ctx.tree.find_all(exp.Round):
                dd = r.args.get("decimals")
                digs.append(float(dd.this) if isinstance(dd, exp.Literal) and not dd.is_string else 0.0)
            casts = re.findall(r"numeric\s*\(\s*\d+\s*,\s*(\d+)\s*\)", ctx.sql_l)
            if n is not None and not any(abs(x - n) < 1e-9 for x in digs) and not any(int(c) == int(n) for c in casts) and "trunc(" not in ctx.sql_l:
                out.append(Suspicion("round_contract", "contract", f"contract: the question says '{m.group(0)}' but the SQL {'rounds to ' + ', '.join(f'{x:g}' for x in digs) if digs else 'does not round'}", m.group(0), "contract:round", structural=True))
        om = _ORDER_CUE.search(ctx.ql)
        if om and top is not None and top.args.get("order") is None and not ctx.tree.find(exp.Window) and not top.args.get("limit") and not ctx.tree.find(exp.Order):
            out.append(Suspicion("order_missing", "contract", f"contract: the question asks for an ordering ('{om.group(0)}') but the SQL has no ORDER BY", om.group(0), "contract:order", structural=True))
        return out



    # -- optional ask-class detectors ------------------------------------------------------
    def d_contract(self, ctx: _Ctx):
        """Output-contract suspicions that only the question's author can settle (every correct name-only / id-only listing would reach the ask stage): OFF unless contract_asks."""
        top = ctx.top
        if not self.contract_asks or top is None or not ctx.outs or _SCALAR.search(ctx.ql) or any(o.kind in ("agg", "star") for o in ctx.outs):
            return []
        if re.search(r"\b(id|ids|identifier|code|number)\b", ctx.ql) or re.search(r"\b(show|give|list|display|return)\b[^.?]*\b(names?|titles?|labels?)\b", ctx.ql):
            return []
        cols = [o for o in ctx.outs if o.kind == "col" and o.tid]
        if len(cols) != len(ctx.outs):
            return []
        out = []
        for tid in sorted({o.tid for o in cols}):
            mine = [o for o in cols if o.tid == tid]
            pk = self.base.meta.pk(tid)
            if not pk:
                continue
            has_key = any(o.col in pk for o in mine)
            named = [c["name"] for c in self.base.meta.tables[tid]["columns"] if re.search(r"(^|_)(name|title|label)$", c["name"])]
            if not has_key and any(o.col in named for o in mine) and not top.args.get("group"):
                out.append(Suspicion("entity_id_ambiguous", "projection", f"contract: {tid} entities are listed by name only (key {','.join(pk)} not shown)", ",".join(o.col for o in mine), f"projection:idmissing:{tid}",
                                     decisive=False, probe=lambda ev, c, tid=tid: ("supports", {"entity": tid, "key_not_shown": True})))
            elif has_key and not any(o.col in named for o in mine) and named and len(mine) == len([o for o in cols]):
                out.append(Suspicion("identifier_only", "projection", f"contract: only the identifier of {tid} is shown while it has {named[0]}", ",".join(o.col for o in mine), f"projection:idonly:{tid}",
                                     decisive=False, probe=lambda ev, c, tid=tid, named=named: ("supports", {"entity": tid, "unread_name_column": named[0]})))
        return out

    def d_entity_unread(self, ctx: _Ctx):
        """An entity noun of the question equals a table the SQL never reads AND joining that table through a declared FK changes the row count (counterfactual)."""
        top = ctx.top
        if not self.entity_asks or top is None or not ctx.all_tids:
            return []
        qt = set(_toks(ctx.q))
        out = []
        for tid in self.base.meta.tables:
            last = tid.split(".")[-1]
            if tid in ctx.all_tids or _stem(last) not in qt:
                continue
            edge = None
            for x in ctx.all_tids:
                for a, b in ((x, tid), (tid, x)):
                    for fk in self.base.meta.tables[a].get("foreign_keys") or []:
                        if fk.get("references_table") == b and len(fk.get("columns") or []) == 1:
                            edge = (a, b, fk["columns"][0], fk["references_columns"][0], x)
            if not edge:
                continue
            a, b, c1, c2, x = edge
            xal = next((al for al, t in ctx.alias_tid.items() if t == x), None)
            if not xal:
                continue

            def probe(ev, c, a=a, b=b, c1=c1, c2=c2, x=x, xal=xal, tid=tid):
                where = _and(_conj(c.top.args["where"].this)) if c.top.args.get("where") else None
                n0 = _num(ev.q(c.base_select(c.top, ["COUNT(*) AS n"], where=where))[0][0])
                p = c.base_select(c.top, ["COUNT(*) AS n"], where=where)
                other = "_u"
                cond = f"{other}.{c2 if tid == b else c1} = {xal}.{c1 if x == a else c2}" if tid == b else f"{other}.{c1} = {xal}.{c2}"
                p = p.join(f"{tid} AS {other}", on=cond, join_type="inner")
                n1 = _num(ev.q(p)[0][0])
                return ("supports", {"rows_now": n0, "rows_with_table": n1}) if n1 != n0 else ("refutes", {"rows_now": n0, "rows_with_table": n1})
            out.append(Suspicion("entity_table_unread", "grounding", f"grounding: the question mentions '{last}' (table {tid}) but the SQL never reads it", last, f"grounding:table:{tid}", decisive=False, probe=probe))
        return out


def _num(v) -> float:
    return V._num(v)
