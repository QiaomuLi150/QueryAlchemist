"""M26-F: typed temporal conditions, read from the user's own words and compared exactly with what the plan states. A VERIFIER, never a repair: nothing here changes a plan.

Every time in this data is an offset from the application it belongs to, negative for the past ("90 days before" is stored as -90). A period is an `Interval` (requirements.py) on ONE
time column: exact Decimal bounds, whether each end counts, a unit, the application as reference. This module adds three things the checker's typed binds cannot give on their own,
because a bind is the checker's reading and a plan that repeats the checker's mistake would agree with it:

  1. `read(quote)`: what the user's words say about a period, in a CLOSED grammar (between two distances before the application, older than N, within N), with the
     direction, the exact magnitudes and, where stated, whether each END counts (per end: "from 217.125 days before it inclusive to 142.75 days before it exclusive").
     Words outside the grammar give NO opinion (an empty list): nothing is inferred and nothing is blocked on them.
  2. `compare(claim, interval)`: the established differences (the plan states something other than the words) and the doubts (the plan fixes something the words leave open).
  3. `describe(interval)` / `describe_column(c)`: the plan's own condition in plain words with the stored convention, for the user to inspect (deterministic, from the typed filters).

The English comparative is never mapped to a SQL comparison directly: "more than 142.75 days before the application" is an interval whose UPPER signed bound is -142.75.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_N = r"(\d+(?:\.\d+)?)"
_UNIT = r"(?:day|month)s?"
_ANCHOR = r"(?:before|prior\s+to|preceding)"
_REF = r"(?:\s+(?:the\s+|this\s+|that\s+|each\s+)?(?:application|it|them|the\s+loan)(?:\s+date)?)?"

# two distances: "from 217.125 days before application inclusive to 142.75 days before it exclusive", "between 365 and 180 days before the application", "365 to 180 days before"
_BETWEEN = re.compile(rf"\b(?:from|between)?\s*{_N}\s*(?:({_UNIT})\s+{_ANCHOR}{_REF}\s*(?:,?\s*(?:inclusive(?:ly)?|exclusive(?:ly)?|included|excluded)\s*)?)?(?:to|and|through|-)\s*{_N}\s*({_UNIT})\s+{_ANCHOR}\b", re.I)
_OLDER = re.compile(rf"\b(?P<w>more\s+than|greater\s+than|longer\s+than|older\s+than|over|at\s+least|no\s+less\s+than|no\s+fewer\s+than)\s+{_N}\s*(?P<u>{_UNIT})\s+{_ANCHOR}\b|"
                    rf"\b{_N}\s*(?P<u2>{_UNIT})\s+or\s+more\s+{_ANCHOR}\b", re.I)
_WITHIN = re.compile(rf"\b(?P<w>within|less\s+than|fewer\s+than|under|inside|at\s+most|no\s+more\s+than)\s+(?:the\s+(?:last|past)\s+)?{_N}\s*(?P<u>{_UNIT})\s+{_ANCHOR}\b", re.I)
_INCL = re.compile(r"\b(?:inclusive(?:ly)?|included|counts?|counted)\b", re.I)
_EXCL = re.compile(r"\b(?:exclusive(?:ly)?|excluded|not\s+included|does\s+not\s+count|doesn'?t\s+count|not\s+counted)\b", re.I)
_JOINT = re.compile(r"\b(?:both\s+)?(?:end\s*points?|ends|bounds|edges)\b|\bboth\b", re.I)


class Claim:
    """What the words say about one period. kind: between | older | within. `ends`: the magnitudes (Decimal). `incl`: per end, in the order of `ends` as `far, near`
    for between (far = the larger distance before the application) and `(bound,)` for the one-sided kinds: True = the end counts, False = it does not, None = not said."""

    def __init__(self, kind: str, ends: tuple, incl: tuple, unit: str, words: str):
        self.kind, self.ends, self.incl, self.unit, self.words = kind, ends, incl, unit, words

    def __repr__(self):
        return f"Claim({self.kind}, {self.ends}, {self.incl}, {self.unit})"


def _d(x: str) -> Decimal | None:
    try:
        return Decimal(x)
    except InvalidOperation:
        return None


def _unit(u: str) -> str:
    return "months" if u.lower().startswith("month") else "days"


def _polarity(text: str) -> bool | None:
    inc, exc = bool(_INCL.search(text)), bool(_EXCL.search(text))
    return True if inc and not exc else False if exc and not inc else None


def _sentence_end(quote: str, at: int) -> int:
    m = re.search(r"[.!?](?=\s|$)", quote[at:])
    return at + m.start() if m else len(quote)


def read(quote: str) -> list[Claim]:
    """The periods the quote states. [] when it states none that the closed grammar reads. Several claims (an "or" between periods) are all returned; callers form no opinion then."""
    q = quote or ""
    out: list[Claim] = []
    taken: list[tuple[int, int]] = []
    for m in _BETWEEN.finditer(q):
        a, b = _d(m.group(1)), _d(m.group(3))
        if a is None or b is None or a == b:
            continue
        unit = _unit(m.group(4) or m.group(2) or "days")
        end = _sentence_end(q, m.end())
        mid_start = m.start(1) + len(m.group(1))                          # the words after the first distance and before the second: that distance's own polarity
        mid = q[mid_start:m.start(3)]
        tail = q[m.end():end]
        joint_tail = tail
        joint = _polarity(joint_tail) if _JOINT.search(joint_tail) else None
        first_word = _polarity(_JOINT.sub(" ", mid))
        second_word = _polarity(_JOINT.sub(" ", re.sub(rf"^.*?{_ANCHOR}{_REF}", "", tail, count=1, flags=re.I))) if not _JOINT.search(tail) else None
        first = first_word if first_word is not None else joint
        second = second_word if second_word is not None else joint
        # "from L .. to H": the first end named is, as a distance, the larger one in the usual phrasing; the polarity follows the NUMBER, not its position
        by_value = {a: first, b: second}
        far = max(a, b)
        near = min(a, b)
        out.append(Claim("between", (far, near), (by_value[far], by_value[near]), unit, q[m.start():end].strip()))
        taken.append((m.start(), m.end()))
    for m in _OLDER.finditer(q):
        if any(s <= m.start() < e or s < m.end() <= e for s, e in taken):
            continue
        n = _d(m.group(2) or m.group(4))
        if n is None:
            continue
        w = (m.group("w") or "or more").lower()
        strict = True if w.split()[0] in ("more", "greater", "longer", "older", "over") else False
        out.append(Claim("older", (n,), (not strict,), _unit(m.group("u") or m.group("u2")), m.group(0)))
    for m in _WITHIN.finditer(q):
        if any(s <= m.start() < e or s < m.end() <= e for s, e in taken):
            continue
        n = _d(m.group(2))
        if n is None:
            continue
        w = m.group("w").lower()
        inc = True if w in ("at most", "no more than") else False if w in ("less than", "fewer than", "under") else None
        out.append(Claim("within", (n,), (inc,), _unit(m.group("u")), m.group(0)))
    return out


def compare(claim: Claim, iv, name: str) -> tuple[list[str], list[str]]:
    """(established, doubts): the plan's interval `iv` (requirements.Interval, signed offsets) against what the words say. Exact (Decimal); never a float."""
    est: list[str] = []
    doubt: list[str] = []
    if iv is None:
        return est, doubt
    unit = iv.unit
    if claim.unit != unit:
        return est, doubt                                                   # another unit than the column's: the conversion is not read here
    if claim.kind == "between":
        far, near = claim.ends
        if not iv.two_sided():
            side = "lower" if iv.low is None else "upper"
            est.append(f"you gave both ends of a period ({near} and {far} {unit} before the application); {name} bounds only one side of it")
            return est, doubt
        if iv.ends() != {far, near}:
            have = sorted(iv.ends())
            est.append(f"you gave the period {near} and {far} {unit} before the application; {name} uses {have[0]} and {have[-1]}")
            return est, doubt
        for label, said, have in (("the farther end", claim.incl[0], iv.low_incl if iv.low == -far else iv.high_incl), ("the nearer end", claim.incl[1], iv.high_incl if iv.high == -near else iv.low_incl)):
            if said is True and not have:
                est.append(f"you said {label} counts; {name} excludes it")
            elif said is False and have:
                est.append(f"you said {label} does not count; {name} includes it")
        return est, doubt
    n = claim.ends[0]
    said = claim.incl[0]
    if claim.kind == "older":
        bound, have_incl, opposite, other = iv.high, iv.high_incl, iv.low, iv.low
        if bound is None:
            est.append(f"you asked for records more than {n} {unit} before the application; {name} " + (f"uses records less than {abs(opposite)} {unit} before it" if opposite is not None else "has no such bound"))
            return est, doubt
        if bound != -n:
            est.append(f"you asked for records more than {n} {unit} before the application; {name} cuts at {abs(bound)} {unit} before it")
            return est, doubt
        if said is not None and said != have_incl:
            est.append(f"you said {n} {unit} " + ("counts" if said else "does not count") + f"; {name} " + ("includes" if have_incl else "excludes") + " it")
        if other is not None:
            doubt.append(f"{name} also limits how far back ({abs(other)} {unit}); you did not")
        return est, doubt
    bound, have_incl, other = iv.low, iv.low_incl, iv.high                  # within
    if bound is None:
        est.append(f"you asked for records within {n} {unit} before the application; {name} " + (f"uses records more than {abs(iv.high)} {unit} before it" if iv.high is not None else "has no such bound"))
        return est, doubt
    if bound != -n:
        est.append(f"you asked for records within {n} {unit} before the application; {name} reaches back {abs(bound)} {unit}")
        return est, doubt
    if said is not None and said != have_incl:
        est.append(f"you said {n} {unit} " + ("counts" if said else "does not count") + f"; {name} " + ("includes" if have_incl else "excludes") + " it")
    return est, doubt


def _num(x: Decimal) -> str:
    s = format(x.normalize(), "f")
    return s


def describe(iv) -> str:
    """The plan's condition, in words, with the stored convention. Deterministic, from the typed interval (no model)."""
    if iv is None:
        return ""
    lo = None if iv.low is None else _num(abs(iv.low))
    hi = None if iv.high is None else _num(abs(iv.high))
    inc = lambda b: "counted" if b else "not counted"
    if iv.two_sided():
        text = (f"between {lo} and {hi} {iv.unit} before the application (the farther end {inc(iv.low_incl)}, the nearer end {inc(iv.high_incl)})")
    elif iv.high is not None:
        text = f"more than {hi} {iv.unit} before the application" if not iv.high_incl else f"{hi} {iv.unit} or more before the application"
        text += f" ({hi} itself {inc(iv.high_incl)})"
    else:
        text = f"less than {lo} {iv.unit} before the application" if not iv.low_incl else f"{lo} {iv.unit} or less before the application"
        text += f" ({lo} itself {inc(iv.low_incl)})"
    ops = []
    if iv.low is not None:
        ops.append(f"{iv.field} {'>=' if iv.low_incl else '>'} {iv.low}")
    if iv.high is not None:
        ops.append(f"{iv.field} {'<=' if iv.high_incl else '<'} {iv.high}")
    return f"records {text}; stored as {' and '.join(ops)} ({iv.field} is {iv.unit} relative to the application, negative before it)"
