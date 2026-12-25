"""V1.2: evidence-bound intent and semantic governance. Pure functions, no model, no I/O.

Three mechanisms share one rule: a statement of intent is accepted only when it is bound to a resolved referent (a catalog column, a capability the catalog can be asked
about, a typed slot) AND to the user's own words; the model proposes, code verifies the binding.

A. Exclusions: "leave out gender" is bound to the catalog column the words name (never to `outcome` or `key` because a schema allowed only those two).
B. Revisions: a deliberate, explicitly confirmed typed edit supersedes the corresponding earlier requirement, with provenance (module revisions below).
C. Capability and clarification: what the data cannot do, and what is materially ambiguous, are structured decisions tied to the user's words and the catalog's facts.
"""
from __future__ import annotations

import re

_STOP = {"the", "a", "an", "of", "any", "all", "their", "his", "her", "its", "my", "our", "applicant", "applicants", "customer", "customers", "client", "clients", "column",
         "columns", "field", "fields", "info", "information", "data", "details", "detail", "value", "values", "s", "also", "please", "just", "only", "and", "or", "from", "it", "them"}
OUTCOME_ANCHOR = re.compile(r"\b(outcome|target|default(?:ed|s)?|repayment|label|result|repay\w*)\b", re.I)
KEY_ANCHOR = re.compile(r"\b(id|ids|key|keys|identifier|identifiers)\b", re.I)
_LEAVE = re.compile(r"\b(?:leave\s+out|leave\s+off|exclude|omit|drop|remove|without|do\s*n[o']t\s+(?:include|want|need|use)|don'?t\s+(?:include|want|need|use)|no)\s+(?:the\s+|any\s+|all\s+)?"
                    r"([a-z][a-z_ ']{1,40}?)(?=\s*(?:[.,;:!?)]|$|\band\b|\bbut\b|\bplease\b|\bfrom\b|\bin\b|\bas\b|\bthough\b))", re.I)


def _norm_tokens(text: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z]+", text.lower().replace("_", " ")):
        w = w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
        if w not in _STOP:
            out.append(w)
    return out


def resolve_columns(phrase: str, disc) -> list[str]:
    """The catalog columns a phrase names, best match first: every content word of the phrase must occur in the column's name (strong) or in its name or documented
    description (weak, used only when no name matches). Several equally good columns are ambiguous; none is unresolved. Never guesses."""
    want = set(_norm_tokens(phrase))
    if not want:
        return []
    strong, weak = [], []
    for tid in sorted(disc.tables):
        described = disc.described(tid)
        for name in disc.columns(tid):
            ntok = set(_norm_tokens(name))
            if want <= ntok:
                strong.append(f"{tid}.{name}")
            elif want <= ntok | set(_norm_tokens(described.get(name, ""))):
                weak.append(f"{tid}.{name}")
    return strong or weak


def parse_exclusions(said: dict[int, str]) -> list[tuple[int, str, str]]:
    """(message, the words, the phrase after the leave-out verb) for every leave-out statement in the user's own messages."""
    found = []
    for i, text in sorted(said.items()):
        for m in _LEAVE.finditer(text):
            phrase = m.group(1).strip()
            if _norm_tokens(phrase):
                found.append((i, m.group(0).strip(), phrase))
    return found


def _in_words(quote: str, said: dict[int, str]) -> bool:
    q = re.sub(r"\W+", " ", quote.lower()).strip()
    return bool(q) and any(q in re.sub(r"\W+", " ", t.lower()) for t in said.values())


def ground_exclusion(e: dict, said: dict[int, str], disc) -> dict:
    """One exclusion the model proposed, bound to a referent by code. The quote must be in the user's words AND contain a lexical anchor for the referent: an `outcome`
    claim needs outcome words in the quote, a `key` claim needs id words, a column claim needs the column named (or its words) in the quote. A claim that fails its anchor is
    re-bound from the words themselves; if that fails too it is `unresolved` (never dropped, never silently accepted)."""
    quote = str(e.get("quote") or "").strip()
    what, col = e.get("what"), str(e.get("column") or "").strip()
    base = {"quote": quote, "what": what, "referent": None, "status": "unresolved", "candidates": [], "source": "model"}
    if not _in_words(quote, said):
        return {**base, "status": "rejected", "why": "the words are not in the user's messages"}
    if what == "outcome" and OUTCOME_ANCHOR.search(quote):
        return {**base, "referent": "outcome", "status": "bound"}
    if what == "key" and KEY_ANCHOR.search(quote):
        return {**base, "referent": "key", "status": "bound"}
    if OUTCOME_ANCHOR.search(quote) and not KEY_ANCHOR.search(quote) and what != "column":
        return {**base, "referent": "outcome", "status": "bound", "what": "outcome"}          # outcome words under a wrong label are re-bound to the outcome
    # a column claim, or a claim whose anchor failed: bind from the catalog and the words, not from the label the model gave
    phrases = [m.group(1) for m in _LEAVE.finditer(quote)] or [quote]
    cands: list[str] = []
    if col and disc.has(col) and set(_norm_tokens(col.rpartition(".")[2])) & set(_norm_tokens(quote)):
        cands = [col]                                              # the model's column, accepted only because the words contain its name
    if not cands:
        for p in phrases:
            cands = resolve_columns(p, disc)
            if cands:
                break
    if OUTCOME_ANCHOR.search(quote) and not cands:
        return {**base, "referent": "outcome", "status": "bound", "what": "outcome"}
    if len(cands) == 1:
        return {**base, "what": "column", "referent": cands[0], "status": "bound"}
    return {**base, "what": what if what in ("outcome", "key") else "column", "status": "ambiguous" if cands else "unresolved", "candidates": cands[:6]}


def detect_exclusions(said: dict[int, str], disc, have: list[dict]) -> list[dict]:
    """Leave-out statements the words make about a catalog column, found without the model (so a contradicting model reading cannot overwrite them). Only phrases that
    resolve to exactly one column count; a phrase that names no column (a record condition, a wish) is not an exclusion of anything."""
    out = []
    known = {re.sub(r"\W+", " ", e["quote"].lower()) for e in have}
    for _, words, phrase in parse_exclusions(said):
        if re.sub(r"\W+", " ", words.lower()) in known:
            continue
        if OUTCOME_ANCHOR.search(phrase) or KEY_ANCHOR.search(phrase):
            continue
        cands = resolve_columns(phrase, disc)
        if len(cands) == 1:
            out.append({"quote": words, "what": "column", "referent": cands[0], "status": "bound", "candidates": [], "source": "words"})
    return out


def delivered(plan: dict, referent: str) -> bool:
    """Does the plan deliver the referent: an outcome column / a key / a plan column built from the catalog column? A column used only to filter is not delivered."""
    if referent == "outcome":
        return bool(plan.get("target")) and plan.get("grain") != "group"
    if referent == "key":
        return True
    return any(referent in (c.get("sources") or []) for c in plan.get("columns", [])) or plan.get("target") == referent


def exclusion_state(e: dict, plan: dict) -> str:
    """satisfied | violated | unresolved | ambiguous | rejected, from the stored binding and the CURRENT plan (recomputed whenever the plan changes)."""
    if e.get("status") != "bound":
        return e.get("status", "unresolved")
    return "violated" if delivered(plan, e["referent"]) else "satisfied"


# ---------------------------------------------------------------------------------------------------------------- capability (C)
_UNIT = r"(?:month|week|quarter|year|day)s?"
_SERIES = [re.compile(rf"\b{_UNIT[:-2]}[- ]by[- ]{_UNIT[:-2]}\b", re.I), re.compile(r"\b(?:monthly|weekly|quarterly|yearly|annually|daily)\b[^.?!]{0,40}\b(?:forecast|trend|series|projection)s?\b|\bover\s+time\b", re.I),
           re.compile(rf"\b(?:per|each|every|by)\s+(?:calendar\s+)?{_UNIT[:-2]}\b[^.?!]{{0,40}}\b(?:forecast|projected|expected|trend)\b", re.I)]
_FORWARD = [re.compile(rf"\b(?:forecast|predict|project)\w*\b[^.?!]{{0,60}}\b(?:next|coming|following|upcoming)\s+(?:\d+\s+)?{_UNIT}\b", re.I),
            re.compile(rf"\b(?:next|coming|following|upcoming)\s+(?:\d+\s+)?{_UNIT}\b[^.?!]{{0,40}}\b(?:forecast|projection)\b", re.I),
            re.compile(r"\bforecast\w*\b[^.?!]{0,40}\b(?:for|of)\s+(?:next\s+)?(?:year|quarter|month)\b", re.I)]
_DATE_NAME = re.compile(r"(^|_)(date|datetime|timestamp|dt|created_at|updated_at)($|_)", re.I)
_TEMPORAL_TYPE = re.compile(r"^\s*(?:date|datetime|timestamp\w*)\b", re.I)
_ENCODING_DOC = re.compile(r"\b(unix|epoch|yyyymmdd|julian|ordinal date|calendar date|date of|date on which|timestamp)\b", re.I)
MIN_PERIODS = 24                      # distinct calendar values a series column should offer before a forecast over calendar periods is considered supported


def calendar_columns(disc) -> list[str]:
    """Authorized columns that really hold calendar time: a declared date/timestamp type, or (for a numeric/text column) a name that says so AND a documented description that
    states an absolute-date encoding. A numeric column that is merely NAMED date or created_at is not calendar time (it may hold relative day offsets), so it never counts."""
    out = []
    for tid in sorted(disc.tables):
        try:
            described = disc.described(tid)
        except Exception:                                    # a catalog stub without documentation: types only
            described = {}
        for name, typ in disc.columns(tid).items():
            if _TEMPORAL_TYPE.search(str(typ)) or (_DATE_NAME.search(name) and _ENCODING_DOC.search(described.get(name, ""))):
                out.append(f"{tid}.{name}")
    return out


def calendar_available(disc) -> bool:
    return bool(calendar_columns(disc))


def history_periods(disc) -> int | None:
    """The best database-statistics estimate of distinct values in a calendar column, or None when it cannot be known without a query (then sufficiency is unverified)."""
    best = None
    for ref in calendar_columns(disc):
        try:
            est = disc.profile(ref).get("distinct_estimate")
        except Exception:
            est = None
        if est is not None:
            best = max(best or 0, int(est))
    return best


def capability_gaps(text: str, disc) -> list[dict]:
    """Typed capability gaps in the user's request, from facts about the catalog: (1) no calendar column at all, so a series by calendar period or a forecast over future periods
    cannot be built; (2) a calendar column exists but its estimated number of distinct dates is below what a forecast needs (calendar AVAILABILITY and SUFFICIENT history are
    different facts; an unknown estimate is not a refusal). The decision quotes the user's sentence; it does not depend on how a model labelled the analysis."""
    cal = calendar_available(disc)
    gaps = []
    for kind, rxs in (("calendar_series", _SERIES), ("calendar_forecast", _FORWARD)):
        for rx in rxs:
            m = rx.search(text)
            if not m:
                continue
            if cal and kind == "calendar_series":
                break
            if cal:
                n = history_periods(disc)
                if n is None or n >= MIN_PERIODS:
                    break
                why, cap = f"the calendar column has only about {n} distinct dates, too few to forecast over calendar periods (about {MIN_PERIODS} are needed)", "history_insufficient"
            else:
                why = ("this data has no calendar dates or timestamps, only days relative to each application, so a series by calendar month, week or year cannot be built" if kind == "calendar_series"
                       else "this data has no calendar dates or timestamps, so a forecast over future calendar periods cannot be produced")
                cap = kind
            a = max([text.rfind(c, 0, m.start()) for c in ".?!"] + [-1]) + 1                          # the user's whole sentence, so the decision quotes the request, not a fragment
            b = min([i for i in (text.find(c, m.end()) for c in ".?!") if i >= 0] + [len(text)])
            quote = text[a:b + 1].strip()[:200]
            if gaps and gaps[0]["quote"] == quote:
                gaps[0]["capability"] += "+" + cap
            else:
                gaps.append({"capability": cap, "quote": quote, "why": why})
            break
    return gaps[:2]


def render_gap(gaps: list[dict]) -> str:
    return ("**Not supported by this data:** " + "; ".join(f"“{g['quote']}” (the requested analysis)" for g in gaps) + ".\n\n" + " ".join(dict.fromkeys(g["why"].capitalize() + "." for g in gaps))
            + "\n\nWhat I can do instead: a dataset with one row per applicant and values measured relative to the application date (for example how many days before the application, or within a number of days before it), "
              "or a classification dataset on a known outcome. Tell me which you want, or restate the request without the calendar-dated part.")


# ---------------------------------------------------------------------------------------------------------------- material ambiguity (C)
# A term is materially ambiguous when it decides who is in the dataset, what is measured, the period or the unit of a row and the message does not define it. Slots are typed (outcome,
# period, measure, grain, objective); each has a resolver. A clarification answer resolves a slot only if it defines the term or picks one of the offered interpretations.
_NUM = r"[\d$£€][\d,.]*"
_DEFINED = re.compile(r"\b(?:means?|meaning|defined\s+as|defines?|i\.e\.|namely|those\s+(?:who|with|that)\s+\w+|who\s+(?:have|had|has|did|will|do|does)\s+\w+|"
                      rf"default(?:ed|s)?|late|overdue|delinquen\w+|arrears|past\s+due|(?:more|less|greater|fewer)\s+than\s+{_NUM}|at\s+(?:least|most)\s+{_NUM}|(?:above|below|over|under)\s+{_NUM}|"
                      r"(?:higher|lower|bigger|smaller)\s+than\s+" + _NUM + r")\b|[=<>]", re.I)
_NUMBER_PERIOD = re.compile(r"\b\d+(?:\.\d+)?\s*(?:day|week|month|year)s?\b|\b(?:last|past|previous|prior)\s+(?:\d+\s+)?(?:day|week|month|quarter|year)s?\b|"
                            r"\b(?:the|a)\s+(?:\w+\s+)?(?:day|week|month|quarter|year)s?\s+(?:before|after|prior\s+to)\b|\bwithin\s+(?:the\s+)?(?:last|past)\b|\bsince\s+\w+|\bbetween\s+\w+\s+and\s+\w+", re.I)
_REQUEST = re.compile(r"\b(?:give\s+me|get\s+me|build|create|make|extract|produce|generate|prepare|show\s+me|list|find|identify|select|segment|score|rank|flag|dataset|table|analy[sz]\w*|report|"
                      r"summari[sz]e|compare|break\s*down|count|i\s+(?:need|want|would\s+like|'d\s+like)|we\s+(?:need|want))\b", re.I)
_COMPUTE = re.compile(r"^\s*(?:how\s+(?:many|much)|what\s+(?:share|percent\w*|fraction|proportion|number|total|average|rate)|which\s+(?:applicants?|customers?|clients?|borrowers?|loans?|credits?))\b", re.I)
_QUESTION = re.compile(r"^\s*(?:does|do|is|are|was|were|why|how\s+(?:should|could|do|does|can)|could|can|would|should|what\s+(?:does|is|if)|which\s+of)\b", re.I)
_DROP = re.compile(r"\b(?:never\s*mind|forget\s+(?:it|that|this)|drop\s+(?:it|that|this)|cancel\s+(?:it|that|this)|skip\s+(?:it|that|this)|ignore\s+(?:it|that|this))\b", re.I)
_GRAIN_TRIGGER = re.compile(r"\b(?:summari[sz]e|summary|overview|aggregate|statistics|stats|breakdown|distribution)\b", re.I)
_GOAL = re.compile(r"^\s*i\s+(?:want|would\s+like|need)\s+to\s+(?:understand|explore|learn|know|see|find\s+out)\b", re.I)         # a goal in general terms, not something to build (requirements.py: kind goal)
_GRAIN_MARK = re.compile(r"\b(?:per|by|for\s+(?:each|every)|each|every|grouped|group(?:ed)?\s+by|one\s+row|overall|in\s+total|across\s+all|applicant[- ]level|record[- ]level|one\s+value|a\s+single)\b", re.I)
_GENERIC = re.compile(r"^\s*(?:please\s+)?(?:can\s+you\s+)?(?:analy[sz]e|explore|review|look\s+at|check|investigate)\s+(?:my|our|the|this)?\s*(?:data|portfolio|customers?|applicants?|loans?)\s*[.?!]?\s*$", re.I)
_PICK = re.compile(r"\b(?:option|choice|number)?\s*(?:1|2|3|first|second|third|former|latter)\b|\b(?:the\s+)?(?:first|second|third)\s+one\b", re.I)
_HISTORY_STOP = {"balance", "history", "record", "payment", "credit", "hc", "s"}
_SLOTS = [
    ("outcome", "outcome", re.compile(r"\b(?:risky|riskier|riskiest|high[- ]risk|low[- ]risk|risk(?:y)?\s+(?:level|class|group)|problem(?:atic)?|troubled|bad|good|worst|best)\s+"
                                      r"(?:applicants?|customers?|clients?|borrowers?|payers?|loans?|credits?|accounts?)\b|"
                                      r"\b(?:applicants?|customers?|clients?|borrowers?|payers?)\s+(?:are|is|that\s+are|who\s+are)\s+(?:the\s+)?(?:risky|riskier|riskiest|high[- ]risk|low[- ]risk|bad|good|worst|best)\b", re.I)),
    ("period", "period", re.compile(r"\b(?:recent(?:ly)?|lately|long[- ]term|short[- ]term|a\s+while\s+ago)\b", re.I)),
    ("measure", "definition", re.compile(r"\b(?:high[- ]value|valuable|loyal|engaged|profitable|healthy|strong|weak)\s+(?:applicants?|customers?|clients?|borrowers?|accounts?)\b|"
                                         r"\b(?:applicants?|customers?|clients?|borrowers?|accounts?)\s+(?:are|is|that\s+are|who\s+are)\s+(?:the\s+)?(?:high[- ]value|valuable|loyal|engaged|profitable|healthy)\b", re.I)),
]


def _outcome_choices(disc) -> list[str]:
    """Interpretations of an evaluative term the catalog can actually ground: a recorded outcome column, and payment-lateness or overdue columns."""
    refs = []
    for tid in sorted(disc.tables):
        for name in disc.columns(tid):
            if name == "target" or re.search(r"(default|overdue|delinq)", name, re.I) or (name in ("days_entry_payment", "days_instalment") and tid.endswith(("installments_payments", "instalment"))):
                refs.append(f"{tid}.{name}")
    return refs[:6]


def _levels() -> list[dict]:
    import json
    from pathlib import Path
    try:
        return json.loads((Path(__file__).with_name("concepts.json")).read_text()).get("levels", [])
    except (OSError, ValueError):
        return []


def history_tables(text: str, disc) -> list[str]:
    """Authorized history tables the user's words name (every distinguishing word of the table name occurs in the text)."""
    words = set(_norm_tokens(text))
    hit = []
    for tid in sorted(disc.tables):
        if tid.endswith(".application"):
            continue
        toks = {t for t in _norm_tokens(tid.rpartition(".")[2]) if t not in _HISTORY_STOP}
        if toks and toks <= words:
            hit.append(tid)
    return hit


def grain_choices(tables: list[str], disc) -> list[str]:
    levels = {x["table"]: x for x in _levels()}
    out = ["one row per applicant (hc.application)"] if "hc.application" in disc.tables else []
    out += [f"{levels[t]['one_row']} ({t})" for t in tables if t in levels]
    return out + ["one overall summary row"]


def is_request(text: str) -> bool:
    """Something to build or compute (not a methodology or yes/no question)."""
    if _GOAL.match(text):
        return False
    return bool(_COMPUTE.match(text) or (_REQUEST.search(text) and not _QUESTION.match(text)))


def ambiguities(text: str, disc, settled: list[str]) -> list[dict]:
    """Material ambiguities in this message that are not already settled: terms that decide the outcome, the period, a measure or the unit of a row but are not defined in
    the message (a definition, a numeric bound, a comparison, an explicit grouping) . Each carries grounded interpretation choices from the catalog."""
    found = []
    if _GENERIC.match(text):
        return [] if "objective" in settled else [{"slot": "objective", "about": "other", "quote": text.strip(), "choices": [], "kind": "none"}]
    if not is_request(text):
        return found
    for slot, about, rx in _SLOTS:
        for m in rx.finditer(text):
            key = f"{slot}:{re.sub(r'[^a-z]+', ' ', m.group(0).lower()).strip()}"
            if key in settled:
                continue
            if slot == "period" and _NUMBER_PERIOD.search(text):
                continue
            if slot != "period" and _DEFINED.search(text[max(0, m.start() - 80): m.end() + 120]):
                continue
            found.append({"slot": key, "about": about, "quote": m.group(0).strip(), "choices": _outcome_choices(disc) if slot == "outcome" else [], "kind": "columns" if slot == "outcome" else "none"})
            break
    m = _GRAIN_TRIGGER.search(text)
    if m and not _GRAIN_MARK.search(text) and (tables := history_tables(text, disc)) and "grain:summary" not in settled:
        found.append({"slot": "grain:summary", "about": "grain", "quote": m.group(0).strip(), "choices": grain_choices(tables, disc), "kind": "phrases"})
    return found


def resolves(o: dict, text: str, disc) -> bool:
    """Does the user's reply settle this open ambiguity? Only a grounded answer does: a definition, a numeric bound, an explicit grouping, or the choice of an offered
    interpretation (named, or by number). A thank-you, a go-ahead or an unrelated sentence does not."""
    slot = o["slot"].partition(":")[0]
    if _QUESTION.match(text) and not _COMPUTE.match(text) and not _PICK.search(text):
        return False                                           # a question about the topic is not a definition of it
    if slot == "objective":
        return len(text.split()) >= 5 and bool(_REQUEST.search(text) or history_tables(text, disc) or re.search(r"\bapplicants?\b|\bdefault", text, re.I))
    if slot == "period":
        return bool(_NUMBER_PERIOD.search(text))
    if slot == "grain":
        return bool(_GRAIN_MARK.search(text) or (o.get("choices") and _PICK.search(text)))
    named = any(t in set(_norm_tokens(text)) for c in o.get("choices", []) for t in _norm_tokens(c.rpartition(".")[2]) if len(t) >= 4 and t not in ("days",))
    return bool(_DEFINED.search(text) or named or (o.get("choices") and _PICK.search(text)))


def render_ambiguity(a: dict, ask_text: str, again: bool = False) -> str:
    what = "who is in the dataset and what is measured" if a["slot"].startswith(("outcome", "measure")) else ("the period it covers" if a["slot"].startswith("period") else "what one row is and how figures are combined" if a["slot"].startswith("grain") else "what the result is")
    lead = (f"That does not yet define “{a['quote']}”, and it decides {what}, so I still will not guess it." if again
            else f"I need to settle what “{a['quote']}” means before I build anything, because it decides {what}. I will not guess it.")
    if a.get("kind") == "columns" and a["choices"]:
        ch = "\n\nThis data can ground these readings: " + ", ".join(f"`{c}`" for c in a["choices"]) + ". Say which one you mean, or give your own definition."
    elif a.get("kind") == "phrases" and a["choices"]:
        ch = "\n\nReadings this data supports:\n" + "\n".join(f"{i}. {c}" for i, c in enumerate(a["choices"], 1)) + "\nSay which one you mean (a number is enough), or say how you want it grouped."
    else:
        ch = ""
    return f"{lead}\n\n{ask_text}{ch}"
