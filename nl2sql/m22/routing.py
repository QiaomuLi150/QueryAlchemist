"""Deterministic recognition of two kinds of message the consultant model misrouted in Phase E (M23). Code, not a model; narrow patterns, tested both ways.

  advice_topics  a question about HOW to model, validate or interpret ("How should I validate a model trained on this?") -> the guide topics it is about.
                 Phase E: it was sent to the query engine as a data question and declined.
  restore_which  a request to bring back a dataset already received ("Bring back my first dataset") -> the restore target (first / previous / latest / an id).
                 Phase E: with nothing delivered, the restore action was not offered and the request became a source-data question.

Both are used only to correct a model action or to release a pending clarification; neither answers anything by itself."""
from __future__ import annotations

import re

_HOW = re.compile(r"^\s*(how\s+(should|do|can|would|could)\s+i|what('s| is)\s+the\s+(right|best|proper)\s+way\s+to|should\s+i|is\s+it\s+(ok|okay|safe|valid)\s+to|"
                  r"what\s+should\s+i\s+(watch|look)\s+out\s+for|does\s+that\s+mean)\b", re.I)
_TOPICS = [
    ("validation", re.compile(r"\b(validat\w*|evaluat\w*|test(ing)?\s+(it|the|a|my)?\s*(model|classifier)|cross[- ]?validat\w*|hold[- ]?out|metric|auc|overfit\w*|"
                              r"(really|actually)\s+works?|works?\s+well)\b", re.I)),
    ("label_vs_features", re.compile(r"\b(leak\w*|known\s+(at|when)|available\s+at|after\s+the\s+outcome|label\s+vs|features?\s+.*\s+outcome)\b", re.I)),
    ("fan_out", re.compile(r"\b(join\w*|duplicat\w*|multipl\w*\s+(my\s+)?rows|fan[- ]?out)\b", re.I)),
    ("outcome_maturation", re.compile(r"\b(recent\s+loans?|not\s+had\s+time|matur\w*|too\s+recent|time\s+to\s+default)\b", re.I)),
    ("association_vs_cause", re.compile(r"\b(caus\w*|protect\w*|because\s+of|drives?|does\s+that\s+mean)\b", re.I)),
]
_TRAIN = re.compile(r"\b(model|classifier|train\w*|predict\w*|analys\w*|interpret\w*|result)\b", re.I)


def advice_topics(text: str) -> list[str]:
    """The guide topics of a how-to question about modelling, validation or interpretation; [] for anything else (data questions, requests, plans).
    Judged sentence by sentence: one sentence must be a how-to question about a model or result (or "does that mean ..."), and the topics come from it."""
    for sentence in re.split(r"(?<=[.?!])\s+", text.strip()):
        if _HOW.search(sentence) and (_TRAIN.search(sentence) or re.match(r"\s*does\s+that\s+mean", sentence, re.I)):
            found = [name for name, rx in _TOPICS if rx.search(sentence)]
            if found:
                return found
    return []


_RESTORE = re.compile(r"\b(bring\s+back|go\s+back\s+to|restore|get\s+back|show\s+me\s+again|return\s+to)\b.*\b(dataset|data\s*set|table|delivery|file|D\d+)\b", re.I)
_WHICH = [("first", re.compile(r"\b(first|original|initial)\b", re.I)), ("previous", re.compile(r"\b(previous|earlier|before|last\s+one|prior)\b", re.I)),
          ("latest", re.compile(r"\b(latest|newest|most\s+recent)\b", re.I))]


def restore_which(text: str) -> dict | None:
    """The restore action's target ({"which": "id", "id": "D1"} / first / previous / latest) for a request to bring back a received dataset; None otherwise."""
    if not _RESTORE.search(text):
        return None
    if m := re.search(r"\bD(\d+)\b", text):
        return {"which": "id", "id": f"D{m.group(1)}", "words": text}
    return {"which": next((name for name, rx in _WHICH if rx.search(text)), "previous"), "id": "", "words": text}
