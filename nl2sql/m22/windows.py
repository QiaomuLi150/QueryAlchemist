"""Time in this data is relative to each application, and every relation counts it its own way. The semantic layer documents that (`anchors`, `snapshot`, `delinquent`
in semantics.json); this module turns the documentation into three things, so that nothing is left to a model's habit:

  resolve   "the last N months/days before the application" as inclusive bounds on a column, from the relation's own documented anchor
            (a monthly table whose latest month is -1 has no month 0; bureau_balance's month 0 is the application month and is left out unless asked for;
            day 0 is the application day itself, which is not before it)
  notes     the facts about the relations a dataset reads, written for the SQL engine: where the windows start and end, that a list of months is used exactly
            as given, that a snapshot table has one row per entity per month (the current value is the latest row of EACH entity, judged after it is chosen),
            that a balance is a stock and is never summed over months, and that a month observed is not a month delinquent
  calendar  words that name a calendar date or period, which this data cannot answer: they have to be asked about, not guessed
"""
from __future__ import annotations

import re


def meta(semantics: dict, table: str) -> dict:
    return semantics.get("tables", {}).get(table) or semantics.get("views", {}).get(table) or {}


def anchors_of(semantics: dict, table: str) -> dict[str, dict]:
    return meta(semantics, table).get("anchors") or {}


def resolve(semantics: dict, table: str, column: str, length: int, *, include_application: bool = False) -> dict:
    """The last `length` periods before the application, as inclusive bounds on `column`: {"low", "high", "unit", "periods"}.
    The application's own period (month 0 of bureau_balance) is included only when asked for, and only where the relation has one."""
    a = anchors_of(semantics, table).get(column)
    if a is None:
        raise KeyError(f"{table}.{column} has no documented time anchor")
    if include_application and not a.get("application_period"):
        raise ValueError(f"{table}.{column} has no period for the application itself")
    high = a["latest"] if (include_application or not a.get("application_period")) else a["latest"] - 1
    if length < 1:
        raise ValueError("a window is at least one period long")
    return {"column": column, "low": high - length + 1, "high": high, "unit": a["unit"], "periods": length}


def predicate(semantics: dict, table: str, column: str, length: int, *, include_application: bool = False) -> str:
    w = resolve(semantics, table, column, length, include_application=include_application)
    return f"{column} BETWEEN {w['low']} AND {w['high']}"


def month_list(months: list[int]) -> str:
    """An explicit list of months is kept exactly as given: months_balance IN (-1, -3, -6). Never a range, which would add the months in between."""
    return "IN (" + ", ".join(str(int(m)) for m in months) + ")"


def allowed_high(a: dict) -> int:
    """The highest value that is strictly before the application: what a window of history may reach."""
    return a["latest"] - 1 if a.get("application_period") else a["latest"]


# ------------------------------------------------------------------ notes for the SQL engine
def notes(semantics: dict, tables: list[str]) -> list[str]:
    out: list[str] = []
    for t in tables:
        m = meta(semantics, t)
        for col, a in (m.get("anchors") or {}).items():
            hi = allowed_high(a)
            if a["unit"] == "months":
                out.append(f"{t}.{col}: {a['belongs']}. The last N months before the application are {col} BETWEEN -N AND {hi}"
                           f"{' (month 0, the application month, is left out unless the user asks for it)' if a.get('application_period') else ''}. "
                           f"Months the user lists one by one (for example 1, 3 and 6 months before) are used exactly as given ({col} IN (-1, -3, -6)), never widened to a range.")
            else:
                out.append(f"{t}.{col}: {a['belongs']}. Day 0 is the application day itself, not before it: the last N days before the application are {col} BETWEEN -N AND {hi}.")
        s = m.get("snapshot")
        if s:
            ent, per = ", ".join(s["entity"]), s["period"]
            out.append(f"{t} holds snapshots, one row per ({ent}) per month. The current value of a ({ent}) is its row with the highest {per}: choose that row FIRST, then judge it "
                       f"(its status, its balance); filtering before choosing picks an older month and presents it as the latest. Combine the entities of an applicant after that.")
            if s.get("stocks"):
                out.append(f"{t}: {', '.join(s['stocks'])} {'is' if len(s['stocks']) == 1 else 'are'} a balance or level at the end of a month, not an amount that flows: never SUM "
                           f"{'it' if len(s['stocks']) == 1 else 'them'} over months (use the latest month's value, or an average or maximum over months).")
            if s.get("flows"):
                out.append(f"{t}: {', '.join(s['flows'])} happen within a month and can be summed over months.")
        d = m.get("delinquent")
        if d:
            out.append(f"{t}: {d['note']} (delinquent means {d['when']}). A count of records or months on file is not a count of delinquent ones, and the second needs the condition.")
    return out


# ------------------------------------------------------------------ calendar words
_MONTHS = r"(?:january|february|march|april|june|july|august|september|october|november|december)"
_CALENDAR = re.compile(
    rf"\b(?:calendar\s+(?:year|month|quarter)|fiscal|year[- ]to[- ]date|ytd|this\s+year|current\s+year|last\s+calendar|(?:in|since|during|before|after|from|until)\s+(?:{_MONTHS}|(?:19|20)\d\d)|"
    rf"{_MONTHS}\s+(?:19|20)?\d\d\b|\bq[1-4]\b|(?:first|second|third|fourth)\s+quarter|weekdays?|weekends?|holidays?|seasonal\w*|christmas|summer|winter)\b", re.I)


def calendar_words(text: str) -> str:
    """The words that name a calendar date or period ("since March 2015", "this year", "Q3"), or "": this data has no calendar dates."""
    m = _CALENDAR.search(text or "")
    return m.group(0) if m else ""
