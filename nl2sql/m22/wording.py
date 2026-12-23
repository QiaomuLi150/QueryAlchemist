"""The words a plan is SHOWN in. The plan the model writes keeps its own title, population description and column definitions, because the SQL writer and the checks work from
them; none of those sentences is displayed or exported. What the user reads is built here from the plan's structure: approach, filter, sources, aggregation and no-history rule."""
from __future__ import annotations

import copy
import re

import sqlglot
from sqlglot import expressions as exp

from . import windows as W

_AGG = {"none": "the value of {}", "count": "count of {}", "count_distinct": "number of distinct {}", "sum": "sum of {}", "mean": "mean of {}", "median": "median of {}",
        "min": "minimum of {}", "max": "maximum of {}", "share": "a share computed from {}", "ratio": "a ratio computed from {}"}
_EMPTY = {"zero": "; 0 when there are no records", "null": "; empty when there are no records"}
RULE_NOTE = "Each column is described from its own confirmed definition. Check the SQL, which you see before anything runs."


def title(p: dict) -> str:
    return f"{(p.get('approach_type') or 'analysis').replace('_', ' ').capitalize()} dataset"


def population(p: dict) -> str:
    base = p["unit_table"] if p["grain"] in ("history_record", "group") else "hc.application"
    flt = (p.get("population_filter") or "").strip()
    text = f"rows of {base} where `{flt}`" if flt else f"every row of {base}"
    return text + (", including applicants whose outcome is unknown" if p.get("include_unknown_outcomes") else "")


# Only the figure and its unit are taken from the plan's wording (never the words around them): enough to tell a 90-day window from a 365-day one before approval.
_RANGE = re.compile(r"(?<![\w.])(-?\d{1,4})\s*(?:through|to|and)\s*(-?\d{1,4})[\s-]*(day|month|year)s?\b", re.I)
_SPAN = re.compile(r"(?<![\w.-])(\d{1,4})[\s-]*(day|month|year)s?\b", re.I)


def figures(text: str) -> list[str]:
    ranges = [f"{a} to {b} {u.lower()}s" for a, b, u in _RANGE.findall(text or "")]
    rest = _RANGE.sub(" ", text or "")
    return list(dict.fromkeys(ranges + [f"{n} {u.lower()}{'s' if n != '1' else ''}" for n, u in _SPAN.findall(rest)]))


_OPS = {"=": "is", "!=": "is not", ">": ">", ">=": ">=", "<": "<", "<=": "<=", "in": "is one of", "not_in": "is none of", "is_null": "is empty", "not_null": "is filled in"}
_COMBINED = {"difference": " minus ", "sum": " plus ", "product": " times "}


def definition(c: dict, semantics: dict | None = None) -> str:
    """One column's OWN definition: nothing is borrowed from the rest of the plan."""
    src, agg = c["sources"], c.get("aggregation")
    combined = _COMBINED.get(c.get("combine"))
    operand = f"({src[0]}{combined}{src[1]})" if combined and len(src) == 2 else " and ".join(src)
    text = (f"total of {src[0]} divided by total of {src[1]}" if agg == "ratio" and len(src) == 2 else
            f"fraction (0 to 1) of {operand} equal to 1" if agg == "share" else _AGG.get(agg, "computed from {}").format(operand))
    if c.get("divide_by"):
        text += f" divided by {c['divide_by']:g}"
    if c.get("rounding") == "down":
        text += ", rounded down to a whole number (floor: -1.25 becomes -2)"
    elif c.get("rounding") == "nearest":
        text += ", rounded to the nearest whole number (halves up)"
    history = any(not s.startswith("hc.application.") for s in src)
    if "filters" in c and "window" in c:
        for f in c["filters"]:
            values = "" if f["op"] in ("is_null", "not_null") else " " + ", ".join(f"`{v}`" for v in f["values"])
            text += f"; only records where {f['column'].rpartition('.')[2]} {_OPS.get(f['op'], f['op'])}{values}"
        if w := c["window"]:
            table, col = w["column"].rpartition(".")[0], w["column"].rpartition(".")[2]
            bounds = ""
            if semantics:
                try:
                    r = W.resolve(semantics, table, col, int(w["last"]), include_application=bool(w.get("include_application")))
                    bounds = f" ({col} from {r['low']} to {r['high']}, both included)"
                except (KeyError, ValueError):
                    bounds = " (this window cannot be resolved)"
            text += f"; the last {w['last']} {'months' if col.startswith('months') else 'days'} before the application{bounds}"
        elif history and any(f["column"].rpartition(".")[2].startswith(("days_", "months_")) for f in c["filters"]):
            text += "; only the period the conditions above select"
        elif history:
            text += "; all history on file"
    elif history:
        hint = figures(c.get("definition", ""))
        text += "; window and filters not confirmed" + (f" (its wording mentions {', '.join(hint)}: a hint, not a definition)" if hint else "")
    return text + _EMPTY.get(c.get("when_no_rows"), "")


def time_notes(p: dict, semantics: dict) -> list[str]:
    """How time is counted in each history relation the plan reads, from the documented anchors."""
    out = []
    for t in sorted({s.rpartition(".")[0] for c in p.get("columns", []) for s in c["sources"]} - {"hc.application"}):
        meta = semantics.get("tables", {}).get(t) or semantics.get("views", {}).get(t) or {}
        for col, a in (meta.get("anchors") or {}).items():
            out.append(f"`{t}.{col}` counts {a['unit']} relative to the application: {a['belongs']}")
    return out


def columns_block(p: dict, semantics: dict, unverifiable: list[str] | None = None) -> str:
    lines = [f"- `{c['name']}`: {definition(c, semantics)}" for c in p["columns"]]
    notes = time_notes(p, semantics)
    block = "**Columns:**\n" + "\n".join(lines) + (("\n\n**Time:** " + "; ".join(notes) + ".") if notes else "")
    if unverifiable:
        block += ("\n\n**Cannot be verified:** " + "; ".join(unverifiable) + ". A dataset with these columns will not be certified or delivered; "
                  "state the exact period and conditions, or remove them.")
    elif any(any(not s.startswith("hc.application.") for s in c["sources"]) for c in p["columns"]):
        block += "\n\nAfter the query runs, each history figure is recomputed from the definition above and must match."
    return block + "\n\n_Which records count is set by the SQL: check it before you approve it._"


def sql_conditions(sql: str) -> list[str]:
    """The conditions the query actually applies, read from the SQL itself: filters, HAVING, FILTER and CASE conditions, and join conditions that do more than match keys."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except Exception:  # noqa: BLE001
        return []
    found = [w.this for w in tree.find_all(exp.Where, exp.Having)] + [i.this for case in tree.find_all(exp.Case) for i in case.args.get("ifs", [])]
    found += [j.args["on"] for j in tree.find_all(exp.Join) if j.args.get("on") is not None]
    out = []
    for cond in found:
        for part in (cond.flatten() if isinstance(cond, exp.And) else [cond]):
            if isinstance(part, exp.EQ) and isinstance(part.this, exp.Column) and isinstance(part.expression, exp.Column):
                continue
            out.append(part.sql(dialect="postgres"))
    return list(dict.fromkeys(out))


def shown(p: dict | None) -> dict | None:
    if not p:
        return p
    out = copy.deepcopy(p)
    out.update(title=title(p), population=population(p), temporal="")
    for c in [*out.get("columns", []), *(out.get("output") or {}).get("left_out", [])]:
        c["definition"] = definition(c)
        c.get("basis", {}).pop("claimed", None)                 # what the model claimed the user said is never shown or exported as if it were their words
    return out


def verification(validation: dict) -> str:
    """What a certified delivery's checks established, and what they did not."""
    cov = validation.get("coverage") or []
    copied = sum(x["how"].startswith("copied") for x in cov)
    recomputed = sum(x["how"].startswith("recomputed") for x in cov)
    operated = sum(x["how"].startswith("computed by a reviewed operator") for x in cov)
    parts = ([f"{copied} column(s) compared with the source row by row"] if copied else []) + ([f"{recomputed} recomputed from the definitions in the plan"] if recomputed else []) \
        + ([f"{operated} computed by reviewed operators from the definitions in the plan (tested against an independent reference, not recomputed now)"] if operated else [])
    return (("Verification: " + " and ".join(parts) + ". ") if parts else "") + "Those definitions are what you confirmed; the checks do not show that they match what you meant."
