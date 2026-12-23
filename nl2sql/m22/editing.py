"""M24 (P0-D): the analyst's plan editor, as data. The Streamlit app shows a plan (or a draft that failed its checks) as a header and one table row per
column; the analyst edits cells and the edited rows become a plan again, which `Consultation.edit_plan` checks like any plan (no model call).

Conditions are written one per line or separated by ";":  <column> <op> <value>[, <value> ...]   e.g.  months_balance >= -3; credit_active != Closed
Operators: = != > >= < <= in not_in is_null not_null (also typed as ≥ ≤ ≠ <>). Who is included is the population filter; its wording is derived from it. Values are kept exactly as typed (only surrounding spaces are removed): a literal is never reparsed
as a number here, so "-1.00000000000000001" stays as written. A column may be bare (resolved against the column's own source table by check_plan)."""
from __future__ import annotations

import re

from . import consultant as C
from . import verify as V
from . import wording as P

HEADER = ["title", "approach_type", "grain", "unit_table", "group_by", "population", "population_filter", "target", "include_unknown_outcomes", "temporal"]
ROW = ["name", "definition", "sources", "aggregation", "when_no_rows", "combine", "divide_by", "rounding", "conditions", "window"]
_OP = "|".join(re.escape(o) for o in sorted(V.OPS, key=len, reverse=True))
_COND = re.compile(rf"^\s*(?P<column>[A-Za-z_][\w.]*)\s+(?P<op>{_OP})(?:\s+(?P<values>.*?))?\s*$")
_WINDOW = re.compile(r"^\s*(?P<column>[A-Za-z_][\w.]*)\s+last\s+(?P<last>\d+)(?P<incl>\s+including\s+the\s+application)?\s*$", re.I)


class EditError(ValueError):
    pass


def conditions_text(filters: list[dict]) -> str:
    return "; ".join(f"{f['column']} {f['op']}" + (f" {', '.join(map(str, f.get('values') or []))}" if f.get("values") else "") for f in filters or [])


_ALIASES = {"≥": ">=", "≤": "<=", "≠": "!=", "<>": "!="}          # what a rendered caption or a habit may suggest
_ALIAS_AT = re.compile(r"^(\s*[A-Za-z_][\w.]*\s+)(≥|≤|≠|<>)(?=\s|$)")


def parse_conditions(text: str) -> list[dict]:
    out = []
    for part in [p for p in re.split(r"[;\n]", text or "") if p.strip()]:
        part = _ALIAS_AT.sub(lambda m: m.group(1) + _ALIASES[m.group(2)], part, count=1)          # the operator position only, never inside a value
        m = _COND.match(part)
        if not m:
            raise EditError(f"cannot read the condition {part.strip()!r}: write <column> <op> <value>, with op one of {', '.join(V.OPS)}")
        op, values = m.group("op"), m.group("values") or ""
        vals = [v.strip() for v in values.split(",")] if op in ("in", "not_in") else ([values.strip()] if values.strip() else [])
        if op in ("is_null", "not_null") and vals:
            raise EditError(f"{op} takes no value: {part.strip()!r}")
        if op not in ("is_null", "not_null") and not vals:
            raise EditError(f"the condition {part.strip()!r} has no value")
        out.append({"column": m.group("column"), "op": op, "values": vals})
    return out


def window_text(w: dict | None) -> str:
    return f"{w['column']} last {w['last']}" + (" including the application" if w.get("include_application") else "") if w else ""


def parse_window(text: str) -> dict | None:
    if not (text or "").strip():
        return None
    m = _WINDOW.match(text)
    if not m:
        raise EditError(f"cannot read the period {text.strip()!r}: write <time column> last <N>, or leave it empty and put the period in the conditions")
    return {"column": m.group("column"), "last": int(m.group("last")), "include_application": bool(m.group("incl"))}


def to_form(plan: dict) -> tuple[dict, list[dict]]:
    """(header, rows) of a plan or draft, for the editor."""
    head = {k: plan.get(k, "" if k != "include_unknown_outcomes" else False) for k in HEADER}
    head["group_by"] = ", ".join(plan.get("group_by") or [])
    rows = []
    for c in plan.get("columns", []):
        rows.append({"name": c.get("name", ""), "definition": c.get("definition", ""), "sources": ", ".join(c.get("sources", [])),
                     "aggregation": c.get("aggregation", "none"), "when_no_rows": c.get("when_no_rows", "not_applicable"), "combine": c.get("combine", "none"),
                     "divide_by": "" if c.get("divide_by") in (None, "") else str(c["divide_by"]), "rounding": c.get("rounding") or "none",
                     "conditions": conditions_text(c.get("filters") or []), "window": window_text(c.get("window"))})
    return head, rows


def from_form(head: dict, rows: list[dict]) -> dict:
    """The plan the edited header and rows describe. Raises EditError with a plain explanation when a cell cannot be read."""
    p = {k: head.get(k) for k in HEADER}
    p["group_by"] = [g.strip() for g in str(head.get("group_by") or "").split(",") if g.strip()]
    p["include_unknown_outcomes"] = bool(head.get("include_unknown_outcomes"))
    for k in ("title", "population", "population_filter", "target", "temporal", "unit_table"):
        p[k] = str(p.get(k) or "").strip()
    if p["grain"] not in ("applicant", "history_record", "group"):
        raise EditError("grain must be applicant, history_record or group")
    if p["approach_type"] not in C.APPROACHES:
        raise EditError(f"approach must be one of {', '.join(C.APPROACHES)}")
    cols = []
    for i, r in enumerate(rows, 1):
        if not str(r.get("name") or "").strip():
            continue                                                       # an empty row added by the editor
        sources = [s.strip() for s in str(r.get("sources") or "").split(",") if s.strip()]
        if not sources:
            raise EditError(f"column {r['name']}: give at least one source (schema.table.column)")
        div = str(r.get("divide_by") or "").strip()
        try:
            divide_by = float(div) if div else None
        except ValueError:
            raise EditError(f"column {r['name']}: divide_by must be a number or empty") from None
        try:
            filters, window = parse_conditions(str(r.get("conditions") or "")), parse_window(str(r.get("window") or ""))
        except EditError as e:
            raise EditError(f"column {r['name']}: {e}") from None
        cols.append({"name": str(r["name"]).strip(), "definition": str(r.get("definition") or "").strip() or str(r["name"]).strip(), "sources": sources,
                     "aggregation": r.get("aggregation") or "none", "when_no_rows": r.get("when_no_rows") or "not_applicable",
                     "combine": r.get("combine") or "none", "divide_by": divide_by, "rounding": r.get("rounding") or "none", "filters": filters, "window": window})
    if not cols:
        raise EditError("a plan needs at least one column")
    p["columns"] = cols
    p["population"] = P.population(p)                     # who is included, in words, is derived from the filter: it can never contradict it
    return p
