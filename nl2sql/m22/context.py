"""M24 reviewed context layer for the consultant's planner (P0-A).

Two things the M23-R3 LIVE diagnostic showed the planner lacked: what ONE ROW of each table is and how it reaches the applicant (U01 planned an
applicant-level measure as one row per earlier application), and how a figure over several months is one column (U03 split one count into one column
per month). This module renders, from `concepts.json` and `semantics.json`:
  - per table: key, notes, snapshot stocks / flows, the past-due rule and time anchors (documented in semantics.json but never shown to the planner
    before M24: the planner prompt asked it to read table notes that the catalog did not contain);
  - the analysis levels, the planning rules and the contrasting examples.

Only what the principal is authorized to read is mentioned (M24-Q, P0-A). Every piece of application-supplied metadata that can reach a model request (a level, a rule,
an example, a global note, a table title, grain or note, a column description, a documented join, an example sentence in a system prompt) is shown WHOLE or
left out WHOLE, never partially redacted, by one test (`permits`): every identifier it depends on must be in the principal's `Scope`, built from the authorized
catalog of the current request. The dependencies are the item's declared structure (a level's `requires`, an example's tables and columns) together with every
relation or column its text names; a referenced relation being authorized never admits an item that also depends on one that is not. Static metadata whose
dependencies cannot be established (a snake_case word that is neither a documented identifier, a catalog identifier nor a word of the plan format) is left out.
What the user wrote is never filtered: this applies to metadata the application supplies.
The examples are plans in the plan format; tests/test_m24_context.py checks each against the catalog, compiles it with the reviewed operators and compares
the result with an independently written SQL reference. Nothing is retrieved at run time: the collection is small enough to show whole."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

CONCEPTS = Path(__file__).resolve().parent / "concepts.json"


@lru_cache(maxsize=1)
def concepts() -> dict:
    return json.loads(CONCEPTS.read_text())


def columns_of(example: dict) -> set[str]:
    """Every schema.table.column an example plan reads."""
    out = set()
    for c in example["plan"]["columns"]:
        out |= set(c["sources"]) | {f["column"] for f in c.get("filters") or []}
    return out


class Scope:
    """What one principal may read now: {relation: columns} of the authorized catalog (Discovery.scope()). Built per request, never cached across principals."""

    def __init__(self, catalog: dict):
        self.columns = {t: frozenset(cs) for t, cs in catalog.items()}
        self.names = frozenset(c for cs in self.columns.values() for c in cs)
        self.short = frozenset(t.partition(".")[2] for t in self.columns)

    def allows(self, ref: str) -> bool:
        """`schema.relation` or `schema.relation.column` is readable."""
        if ref.count(".") == 2:
            t, _, c = ref.rpartition(".")
            return c in self.columns.get(t, ())
        return ref in self.columns

    @classmethod
    def of(cls, authorized, has=None) -> "Scope":
        """From an authorized relation set and a column predicate (the pre-M24-Q calling form): the documented columns of each relation that `has` admits."""
        cols = documented_columns()
        return cls({t: {c for c in cols.get(t, ()) if has is None or has(f"{t}.{c}")} for t in authorized})


@lru_cache(maxsize=1)
def documented_columns() -> dict[str, frozenset]:
    """{relation: columns} the static metadata documents (semantics.json tables and views, and every column a level or example names)."""
    from .data import semantics
    sem = semantics()
    out: dict[str, set] = {}
    for t, m in {**sem["tables"], **sem.get("views", {})}.items():
        out.setdefault(t, set()).update(m.get("columns", {}), m.get("key", []), (m.get("anchors") or {}))
    k = concepts()
    for lv in k["levels"]:
        out.setdefault(lv["table"], set()).update(lv["key"])
    for x in k["contrasts"]:
        for r in columns_of(x):
            t, _, c = r.rpartition(".")
            out.setdefault(t, set()).add(c)
    return {t: frozenset(cs) for t, cs in out.items()}


@lru_cache(maxsize=1)
def documented() -> tuple[frozenset, frozenset, frozenset]:
    """(relations, their unqualified names, column names) the static metadata documents."""
    cols = documented_columns()
    return frozenset(cols), frozenset(t.partition(".")[2] for t in cols), frozenset(c for cs in cols.values() for c in cs)


@lru_cache(maxsize=1)
def format_words() -> frozenset:
    """snake_case words of the plan and requirement formats (field names and enum values): vocabulary of the application, not of the data."""
    from . import consultant as C
    from . import requirements as R
    out: set = set()

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k == "properties":
                    out.update(v)
                if k == "enum":
                    out.update(e for e in v if isinstance(e, str))
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(C.ACTION_SCHEMAS)
    walk(R.SCHEMA)
    return frozenset(w for w in out if "_" in w) - documented()[2]


_QUAL = re.compile(r"(?<![a-z0-9_.])([a-z_][a-z0-9_]*)\.([a-z_][a-z0-9_]*)(?:\.([a-z_][a-z0-9_]*))?(?![a-z0-9_])")
_WORD = re.compile(r"(?<![a-z0-9_.])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![a-z0-9_])")


def _name_sets(scope: Scope, known) -> tuple[frozenset, frozenset, frozenset]:
    """The three catalogue-wide name sets `permits` tests against: documented schemas (plus the scope's and `known`'s), bare identifiers, bare relation names.
    V1.1 / C2: built once per (Scope object, `known`) instead of on every call. Cache identity and lifetime: the cache is an attribute of the Scope instance,
    which `Discovery.scope()` builds for each request from the authorized catalog as it is then; it dies with the instance, is never shared between scopes
    (so never between principals, catalogs or refreshes), and is keyed on the exact `known` set, so a different `known` cannot see another's result. A Scope
    is treated as immutable after construction (nothing in the application writes `columns`/`names`/`short`); the cache is the only thing added to it."""
    key = known if isinstance(known, frozenset) else frozenset(known)
    cache = scope.__dict__.get("_name_sets")
    if cache is None:
        cache = scope.__dict__["_name_sets"] = {}
    hit = cache.get(key)
    if hit is None:
        rels, short, cols = documented()
        schemas = {r.partition(".")[0] for r in rels} | {t.partition(".")[0] for t in scope.columns} | {k.partition(".")[0] for k in key if "." in k}
        bare_known = cols | scope.names | {k.rpartition(".")[2] for k in key if k.count(".") == 2}
        short_known = short | {k.partition(".")[2] for k in key if k.count(".") == 1}
        hit = cache[key] = (frozenset(schemas), frozenset(bare_known), frozenset(short_known))
    return hit


def permits(scope: Scope, text: str, home: str | None = None, requires=(), strict: bool = True, known=frozenset()) -> bool:
    """May this metadata reach a model request of the principal whose scope this is? Every declared dependency (`requires`: relations or columns) and every
    identifier the text names must be readable:
      - `schema.relation[.column]` (a documented schema or one of the catalog): that relation, or that column of it;
      - a bare documented column of `home` (the table the text describes): that column of `home`; any other bare data identifier: readable in some relation;
      - a bare relation name: that relation (in some schema).
    `strict` (static metadata): a snake_case word that is not a documented or catalog identifier nor a word of the plan format cannot be established, so the
    text is left out. Not strict (text the application wrote during this conversation, e.g. an earlier answer): only identifiers known to be data identifiers
    (documented, in the catalog, or in `known`) are checked; other words are names the conversation gave (a plan column's name)."""
    if not all(scope.allows(r) for r in requires):
        return False
    schemas, bare_known, short_known = _name_sets(scope, known)
    words = format_words()
    low = text.lower()
    rest = []
    for m in _QUAL.finditer(low):
        a, b, c = m.groups()
        if a in schemas:
            if not scope.allows(f"{a}.{b}" + (f".{c}" if c else "")):
                return False
        else:                                                         # an alias (x.sk_id_prev) or a number-like word: its parts are bare words
            rest += [w for w in (b, c) if w and "_" in w]
    low = _QUAL.sub(" ", low)
    home_cols = documented_columns().get(home, frozenset()) | scope.columns.get(home, frozenset()) if home else frozenset()
    for w in _WORD.findall(low) + rest:
        if w in words:
            continue
        if w in short_known:
            if w not in scope.short:
                return False
            continue
        if home and w in home_cols:
            if not scope.allows(f"{home}.{w}"):
                return False
            continue
        if w in bare_known:
            if w not in scope.names:
                return False
            continue
        if strict:
            return False
    return True


def scoped(text: str, examples: list[tuple[str, str]], scope: Scope | None) -> str:
    """A fixed prompt whose illustrative examples name data identifiers: each (span, neutral) example is kept when the scope permits it, else replaced by
    its neutral wording. Without a scope (a caller that has none) the prompt is unchanged."""
    if scope is None:
        return text
    for span, neutral in examples:
        if span in text and not permits(scope, span):
            text = text.replace(span, neutral)
    return text


def table_notes(meta: dict, scope: Scope, table: str, full: bool = True) -> list[str]:
    """The documented facts about one table that change how a column over it is defined, each shown only if `permits` (so a principal never learns a
    hidden column's or relation's name from them). `full=False` (a table ranked low for the request) keeps only the structural facts (key, stocks / flows,
    past-due rule), to bound the prompt."""
    ok = lambda text: permits(scope, text, table)
    keep = lambda cols: [c for c in cols if scope.allows(f"{table}.{c}")]
    out = []
    if meta.get("key") and all(scope.allows(f"{table}.{k}") for k in meta["key"]):
        out.append(f"key: {', '.join(meta['key'])}" + (" (logical)" if meta.get("logical_key") else ""))
    snap = meta.get("snapshot") or {}
    if keep(snap.get("stocks") or []):
        out.append(f"monthly stocks (average or take one month, never sum over months): {', '.join(keep(snap['stocks']))}")
    if keep(snap.get("flows") or []):
        out.append(f"monthly flows (may be summed): {', '.join(keep(snap['flows']))}")
    dq = meta.get("delinquent") or {}
    if dq.get("when"):
        out.append(f"past due when {dq['when']}" + (f" ({dq['note']})" if dq.get("note") else ""))
    for col, a in (meta.get("anchors") or {}).items() if full else ():
        if a.get("belongs") and scope.allows(f"{table}.{col}"):
            out.append(f"{col}: {a['belongs']}")
    out += list(meta.get("notes") or []) if full else []
    if full and (meta.get("time") or {}).get("note"):
        out.append(meta["time"]["note"])
    return [n for n in out if ok(n)]


def _column(c: dict) -> str:
    agg = c.get("aggregation", "none")
    src = ", ".join(c["sources"])
    what = src if agg in ("none", "other") else f"{agg} of {src}"
    cond = [f"{f['column'].rpartition('.')[2]} {f['op']} {', '.join(f['values'])}" for f in c.get("filters") or []]
    empty = {"zero": "; no record -> 0", "null": "; no record -> empty"}.get(c.get("when_no_rows"), "")
    return f"{c['name']} = {what}" + (f" where {' and '.join(cond)}" if cond else "") + empty


def render_example(x: dict) -> str:
    p = x["plan"]
    shape = {"applicant": "grain applicant", "history_record": f"grain history_record of {p['unit_table']}",
             "group": f"grain group over {p['unit_table']} by {', '.join(p['group_by'])}"}[p["grain"]]
    who = f"; population_filter {p['population_filter']}" if p.get("population_filter") else ""
    cols = [c for c in p["columns"] if c["name"] not in p.get("group_by", [])]
    return f'{x["id"]} "{x["request"]}" -> {shape}{who}; ' + "; ".join(_column(c) for c in cols) + f'. NOT: {x["not"]}.'


def level_permitted(lv: dict, scope: Scope) -> bool:
    return permits(scope, f"{lv['one_row']}; {lv['reach']}", lv["table"], [lv["table"], *(f"{lv['table']}.{k}" for k in lv["key"]), *lv.get("requires", [])])


def example_permitted(x: dict, scope: Scope) -> bool:
    p = x["plan"]
    return (permits(scope, p.get("population_filter") or "", p["unit_table"], [p["unit_table"], *columns_of(x)])
            and permits(scope, f"{x['request']} {x['not']}"))


def _level(lv: dict, scope: Scope) -> str:
    prefer = f"; prefer {lv['prefer']}" if lv.get("prefer") and permits(scope, lv["prefer"]) else ""
    return f"- {lv['level']}: {lv['table']} (key {', '.join(lv['key']) or 'none'}; {lv['one_row']}{prefer}; reaches the applicant via {lv['reach']})"


def render(scope, has=None, examples: bool = True) -> str:
    """The planner's context block: the levels, rules and (unless `examples` is False, for a prompt near the window) examples the principal's `scope`
    permits. `scope` may also be given as the authorized relations with a column predicate `has` (Scope.of)."""
    if not isinstance(scope, Scope):
        scope = Scope.of(scope, has)
    k = concepts()
    levels = [lv for lv in k["levels"] if level_permitted(lv, scope)]
    shown = [x for x in k["contrasts"] if examples and example_permitted(x, scope)]
    lines = ["ANALYSIS LEVELS (what one row of a table is, and how it reaches the applicant):"]
    lines += [_level(lv, scope) for lv in levels]
    lines.append("PLANNING RULES:")
    lines += [f"- {r}" for r in k["rules"] if permits(scope, r)]
    if shown:
        lines.append("CONTRASTING EXAMPLES (the shape of a correct plan; use the user's own values, periods and names, never these):")
        lines += [f"- {render_example(x)}" for x in shown]
    return "\n".join(lines)
