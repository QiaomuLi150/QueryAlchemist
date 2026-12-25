"""The presentation contract for everything the consultant shows about data or method.

The model's words are never what the user reads about the data, about method, or about why anything is so. A declared label ("method", "proposal", ...) was tried and does not work: the
model controls both the statement and its label. So there is no free text channel to label.

What the user reads, and who wrote it:
  * OBSERVED FINDINGS        computed facts (nl2sql.consultant.facts) or executed query results, rendered by code. The model may only SELECT facts, by immutable id.
  * METHODOLOGICAL ADVICE    the deterministic guide (nl2sql.consultant.methodology), rendered by code. The model may only choose topics.
  * PROPOSED ANALYSES        option cards and plans: structure chosen by the model (approach, columns, grain, definitions the user confirms), prose written by code.
  * USER REQUIREMENTS        the user's own words and the requirement ledger, written by code.
  * UNTESTED HYPOTHESES      a pair of catalog columns the model proposes to test, rendered by a fixed template that asserts nothing about direction or size.
  * UNSUPPORTED CONCLUSIONS  anything else the model tries to say: one fixed limitation statement, with the ways to get a finding computed.
  * CLARIFYING QUESTIONS     a fixed question per topic (grain, population, outcome, period, columns, definition) plus catalog identifiers the model names.

`categories` below is not a gate. It remains only as a measurement for the trajectory scorer, which scans the conversation for statements the data cannot support.
"""
from __future__ import annotations

import re

from . import facts as F

_SENT = re.compile(r"(?<!e\.g\.)(?<!i\.e\.)(?<!vs\.)(?<!etc\.)(?<=[.!?])\s+(?=\S)")
_NEG = re.compile(r"\b(not|no|never|cannot|can't|isn't|aren't|doesn't|don't|rather than|instead of|without|impossible|nor)\b", re.I)
_OUT = r"(?:default\w*|difficult\w*|repay\w*|outcome|target|delinquen\w*|churn\w*)"
_CAUSAL = re.compile(rf"\b(?:caus(?:e|es|ed|ing)|driv(?:e|es|en|ing)|leads? to|results? in)\b[^.;]{{0,40}}?\b{_OUT}|\b{_OUT}\w*\b[^.;]{{0,30}}?\b(?:is |are )?(?:caused|driven) by\b"
                     rf"|\b(?:effect|impact|influence)s? of\b[^.;]{{0,50}}?\bon\b[^.;]{{0,30}}?\b{_OUT}|\bcausal(?:ly)?\b", re.I)
_INQUIRY = re.compile(r"\b(whether|to see if|check if|test if|test whether|investigate|explor\w*|assess if|find out if|identify|understand|determine|confirm|"
                      r"hypothes\w*|insights? into|unclear|not clear|uncertain|may|might|could|likely|possibly|establish\w*|unobserved|confound\w*)\b", re.I)
# a proposal to test something, a hedge or a caution about confounding asserts nothing
_OUTCOME = re.compile(r"\b(default\w*|difficult\w*|repay\w*|outcome|target|delinquen\w*|churn\w*)\b", re.I)
_PREDICTIVE = re.compile(r"\b(strong(?:est|er)?|best|most important|most predictive|key|top|powerful|primary|main|major|biggest)\s+(?:\w+\s+){0,2}?(predictors?|signals?)\b"
                         r"|\b(?:is|are|was|were|appears? to be|seems? to be)\s+(?:a |the )?(?:strong|good|key|important|powerful)?\s*predictors?\b"
                         r"|\bpredictive of\b|\b(?:highly|very|strongly) predictive\b|\b(?:strong|high|good|significant) predictive (?:power|value)\b", re.I)
_TEMPORAL = re.compile(
    r"out[- ]of[- ]time|walk[- ]forward|forward[- ]chaining|back[- ]?test|forecast|time[- ]to[- ]event|survival (?:analysis|model)|seasonal"
    r"|\b(?:temporal|time|time[- ]based|time[- ]series|chronological|date[- ]based)[- ]+(?:split|hold[- ]?out|cross[- ]validation|validation|partition|test set)"
    r"|split\w*[^.;]{0,40}\b(?:by|on|based on|according to)\s+(?:the\s+)?(?:application |calendar )?(?:date|time|month|year|period)s?\b"
    r"|\btrends? over time\b", re.I)
_IMPOSSIBLE = re.compile(
    r"\bimpossible\b|\bnot\b|n't\b|\bno\b|\bnone\b|\bcannot\b|\bunable\b|\bwithout\b|\blimit(?:s|ing|ed|ation)?\b|\bprevent\w*|\black\w*|\babsen\w*"
    r"|\b(?:no|lack of|lacks|lacking|absence of|without)(?: any)?(?: calendar| temporal| real| application| time)? ?(?:dates?|timestamps?|time ?stamps?|dimension|information|data)\b"
    r"|\bno\b[^.;]{0,30}\b(?:split|splitting|validation|hold[- ]?out|forecast\w*)s? (?:is|are) possible\b", re.I)
_TRY_ANYWAY = re.compile(r"\bif (?:at all )?(?:possible|feasible)\b|\bwhere possible\b|\bif\b[^.;]{0,30}\b(?:dates?|timestamps?)\b[^.;]{0,20}\b(?:available|exist)|\bsimulat|\bproxy\b", re.I)


_CERTIFY = re.compile(r"\b(?:free (?:of|from)|without any|no risk of)\s+(?:\w+\s+){0,2}?leak\w*|\bleak(?:age)?[- ]free\b|\bno (?:\w+ ){0,2}?leakage\b"
                      r"|\bguarantee[sd]? (?:that )?(?:there is )?no\b|\bfully (?:safe|clean|valid)\b", re.I)
_DOUBT = re.compile(r"\b(?:not|cannot|can't|isn't|aren't|unless|only if|assum\w*|establish\w*|verif\w*|whether)\b", re.I)
def categories(sentence: str, *, columns: set[str], calendar_time: bool = False, unplanned: set[str] | None = None) -> list[str]:
    """The narrower categories of advice the data cannot support (not figures, not relations: those are screen's default-deny)."""
    out = []
    low = sentence.lower()
    names = [c for c in columns if len(c) > 3 and re.search(rf"(?<![\w]){re.escape(c.lower())}(?![\w])", low)]
    asserts = not _NEG.search(sentence) and not _INQUIRY.search(sentence)
    if _CAUSAL.search(sentence) and asserts:
        out.append("causal")
    if _PREDICTIVE.search(sentence) and names and asserts:
        out.append("predictive")
    if not calendar_time and _TEMPORAL.search(sentence) and (_TRY_ANYWAY.search(sentence) or not _IMPOSSIBLE.search(sentence)):
        out.append("unsupported_method")
    if _CERTIFY.search(sentence) and not _DOUBT.search(sentence):
        out.append("certification")
    if unplanned and any(re.search(rf"(?<![\w]){re.escape(c.lower())}(?![\w])", low) for c in unplanned):
        out.append("unplanned_column")
    return out


LIMITATION = ("I cannot state that from computed results, so I have not written it. To see what your data shows, ask for a specific comparison and it will be computed, or look at the "
              "Profile and Guidance tabs. For what a pattern means or what changing a column would do, these data can show associations, not causes; I can explain confounding, outcome "
              "maturation, feature availability and how to validate. I can also propose an analysis that would test it.")

ASK = {"grain": "What should one row of the dataset be: one applicant, one record of a history table, or a grouped summary?",
       "population": "Which applicants (or records) should the dataset include?",
       "outcome": "Which outcome should the dataset be built around, or should it have none?",
       "period": "Which period of history, relative to the application, should be used?",
       "columns": "Which columns or measures should the dataset contain?",
       "definition": "How exactly should this be defined?",
       "other": "I need one more detail before I can continue. Could you describe what you want in a little more detail?"}
ASK_TOPICS = list(ASK)


def citations(text: str) -> tuple[list[str], str]:
    """The fact ids written in a text ([[D2.F7]]) and the text without them."""
    return F.ID.findall(text), F.ID.sub("", text)


def hypotheses(pairs: list[tuple[str, str]]) -> str:
    """Untested hypotheses from pairs of catalog columns, by a fixed template that asserts nothing about direction, size or cause."""
    return ("**Untested hypotheses (not findings, not tested on your data):**\n" +
            "\n".join(f"- Whether `{a}` is related to `{b}`. To test it, ask for a comparison of `{b}` across groups of `{a}`; it will be computed." for a, b in pairs))
