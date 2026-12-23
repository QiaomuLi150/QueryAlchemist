"""Canonical form of a column definition: the same meaning, written in the shape the reviewed operators and the checks recognise (M23).

Phase E showed correct definitions failing for their SHAPE, not their meaning: a count that listed its filter columns as extra sources ("the way its source columns
are combined is not declared"). ONE rewrite, demonstrably meaning-preserving for every row the database may hold and shown to the user, is applied by
`consultant.check_plan`:

  sources   a plain COUNT whose every listed source is provably non-empty in each counted record (the relation's catalog primary key; a column a comparison
            filter or the window already requires to have a value; the applicant key where the count is joined to applicants on it) counts the same records
            whichever source is read: it becomes the count of records. Nothing else is reduced: a key, a filter column or any other source may be the measured
            operand of a sum, mean, minimum, maximum, share or distinct count, so a multi-source aggregate is kept as written and the user is asked which column
            is measured (M23-R2, correcting R1-Q1). No literal is read or changed by this rewrite.

M23-R3 (correcting R2-Q1): the earlier rewrite of time filters into a window ("last N") is REMOVED. It reconstructed integer bounds from the filter literals
(`-1.00000000000000001` became -1 through a binary float, widening the period), and equivalence also depended on the column's type. A period written as
filters is now kept exactly as written - literal text, operator and inclusivity - and compiled from those filters (verify.conditions renders the literal as
written). Nothing else is rewritten: no general SQL or semantic normalisation. `column` returns what changed, in words, for the plan message."""
from __future__ import annotations

import copy

def _table(c: dict) -> str | None:
    t = {s.rpartition(".")[0] for s in c.get("sources", [])}
    return t.pop() if len(t) == 1 else None


_NOT_NULL_OPS = {"=", "!=", ">", ">=", "<", "<=", "in", "not_in"}       # a record passing one of these comparisons has a value in that column


def _primary_key(t: str, disc) -> str | None:
    """The relation's single-column CATALOG primary key (a database constraint: never empty), or None."""
    pk = ((getattr(disc, "tables", {}) or {}).get(t) or {}).get("primary_key") or []
    return f"{t}.{pk[0]}" if len(pk) == 1 else None


def sources_reduced(c: dict, disc, unit: str | None = None) -> tuple[dict, str] | None:
    """(the column as a count of records, the note) for a plain COUNT whose every listed source is provably non-empty in each counted record; None otherwise
    (the definition is kept as written).

    M23-R2 (correcting R1-Q1): no operand is chosen. count(s) counts the records where s has a value, so when EVERY listed source provably has a value in every
    counted record, each reading of the definition (count of any one source, or of records) gives the same number, and the rewrite changes nothing. Provably:
      - the relation's catalog primary key (a constraint);
      - a column that one of the column's own comparison filters, or its window, requires to have a value;
      - the applicant key `sk_id_curr` of a history relation counted per applicant or per group joined on it (`unit` differs from the relation): the statement
        keeps only records whose key matches a member.
    Any other aggregate (sum, mean, min, max, share, count_distinct) is never reduced: any of its sources, including a key or a filter column, may be what is
    measured, so the plan keeps it and asks which ONE column is measured."""
    t = _table(c)
    src = c.get("sources") or []
    if not t or len(src) < 2 or c.get("combine", "none") != "none" or c.get("aggregation") != "count":
        return None
    pk = _primary_key(t, disc)
    present = {f.get("column") for f in c.get("filters") or [] if f.get("op") in _NOT_NULL_OPS} | ({pk} if pk else set())
    if c.get("window"):
        present.add(c["window"]["column"])                         # a record inside a window has a value in its time column
    if unit and unit != t:
        present.add(f"{t}.sk_id_curr")
    if any(s not in present for s in src):
        return None                                                # count(s) of a possibly-empty source may differ from the count of records: kept, asked
    keep = pk or src[0]
    out = copy.deepcopy(c)
    out["sources"] = [keep]
    dropped = ", ".join(s.rpartition(".")[2] for s in src if s != keep)
    return out, f"{c['name']}: a count of its records ({dropped}: every counted record has a value in them, so they count the same records)"


def column(c: dict, disc, unit: str | None = None) -> tuple[dict, list[str]]:
    """The canonical form of one checked column, and what was changed. `unit`: the plan's unit table."""
    if not ("filters" in c and "window" in c):
        return c, []
    r = sources_reduced(c, disc, unit)
    return (r[0], [r[1]]) if r else (c, [])
