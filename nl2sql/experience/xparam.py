"""M8-B (flag m8x2): PARAMETERISED ANALYTICAL SOLUTION REUSE - a deliberately NARROW, typed, deterministic mechanism.

Supported (and ONLY these): a literal in a WHERE / HAVING / JOIN-ON comparison of the verified SQL - `column {>,>=,<,<=,=,<>} literal` or `column BETWEEN lo AND hi` - that the user stated in the request
as (a) a number, (b) a quoted or free-text category value or (c) an ISO date. The literal is a PARAMETER only if it maps to exactly ONE token of the request and the request token maps to exactly ONE SQL literal.
Everything else stays FIXED text: a re-asked request must then match the fixed text exactly, otherwise there is no reuse.
NOT parameters (never forced through this path): operators, polarity (with/without), aggregates, grouping, entities, join structure, table/column names, intervals inside strings ('6 months'), LIMIT/NTILE arguments,
percentages, relative dates, anything the request does not state verbatim.

A template = (request skeleton with typed placeholders, SQL literal slots, typed parameter definitions). A new request is accepted only if it matches the skeleton as a WHOLE (regex over the fixed text), every captured value
parses to the declared type and domain, and the bound SQL differs from the verified SQL ONLY in the designated literal nodes (AST diff). Binding builds typed literal nodes (never a text splice of the user string);
the generated SQL is a normal single-literal statement. (Driver-level `%s` binding was not threaded through the validator / EXPLAIN / probe / reflection stages, which operate on SQL text; the AST-diff check is the injection guard.)"""
from __future__ import annotations

import datetime as dt
import json
import re
from decimal import Decimal, InvalidOperation

import sqlglot
from sqlglot import exp

_NUM = re.compile(r"(?<![\w.])(?:\$\s?)?\d[\d,]*(?:\.\d+)?(?![\w.]*\w)")
_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_CMP = (exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ, exp.NEQ)
_STRVAL = re.compile(r"^[\w .,&'/()\-:%+@#]{1,80}$")
MAX_ABS = Decimal("1e15")
SKIP_FN = (exp.Limit, exp.Offset, exp.Interval, exp.Cast)


def parse_number(s: str) -> Decimal | None:
    t = s.strip().replace("$", "").replace(",", "").strip()
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", t):
        return None
    try:
        v = Decimal(t)
    except InvalidOperation:
        return None
    return v if v.is_finite() and abs(v) <= MAX_ABS else None


def _canon_num(v: Decimal) -> str:
    s = format(v.normalize(), "f")
    return s


def _literals(tree) -> list:
    return list(tree.find_all(exp.Literal))


def _context(node) -> tuple[str, exp.Expression] | None:
    """('cmp'|'between', column_node) when this literal is the value side of a supported comparison, else None."""
    cur = node
    p = cur.parent
    if isinstance(p, exp.Neg):
        cur, p = p, p.parent
    if isinstance(p, exp.Cast) or isinstance(p, exp.Interval) or isinstance(p, (exp.Limit, exp.Offset)):
        return None
    if isinstance(p, _CMP):
        other = p.this if p.expression is cur else p.expression
        col = other.find(exp.Column) if isinstance(other, exp.Expression) else None
        if col is not None and not isinstance(other, exp.Literal):
            return "cmp", col
        return None
    if isinstance(p, exp.Between):
        col = p.this.find(exp.Column) if isinstance(p.this, exp.Expression) else None
        return ("between", col) if col is not None else None
    return None


def _value(node) -> tuple[str, Decimal | str] | None:
    neg = isinstance(node.parent, exp.Neg)
    if node.is_string:
        s = node.this
        if _DATE.fullmatch(s):
            return "date", s
        return "string", s
    try:
        v = Decimal(node.this)
    except InvalidOperation:
        return None
    return ("int" if re.fullmatch(r"\d+", node.this) else "decimal"), (-v if neg else v)


def _alias_map(tree) -> dict[str, str]:
    m = {}
    for t in tree.find_all(exp.Table):
        name = ".".join(x for x in (t.args.get("db") and t.args["db"].name, t.name) if x)
        m[(t.alias or t.name).lower()] = name
    return m


def derive(request: str, sql: str, allows_negative=None) -> dict | None:
    """Build a template from a (canonical request, verified SQL) pair, or None when nothing is safely parameterisable. Deterministic; no model call.
    Each numeric slot declares its domain. By default a slot keeps the sign of the verified literal: one verified with a non-negative threshold accepts only non-negative values.
    `allows_negative(column) -> bool` declares that the compared column holds negative values (its meaning allows them), which widens that slot to the full range. Negatives are therefore not
    prohibited universally: only where nothing declares them meaningful."""
    try:
        tree = sqlglot.parse_one(sql.rstrip(";"), read="postgres")
    except Exception:
        return None
    amap = _alias_map(tree)
    lits = _literals(tree)
    slots = []
    for i, n in enumerate(lits):
        cx = _context(n)
        v = _value(n)
        if cx is None or v is None:
            continue
        slots.append({"i": i, "kind": v[0], "value": str(v[1]), "op": cx[0] if cx[0] == "between" else type(n.parent if not isinstance(n.parent, exp.Neg) else n.parent.parent).__name__,
                      "column": (amap.get((cx[1].table or "").lower(), cx[1].table or "") + "." + cx[1].name).strip("."), "neg": isinstance(n.parent, exp.Neg)})
    if not slots:
        return None
    # request tokens
    nums = [(m.start(), m.end(), m.group(0), parse_number(m.group(0))) for m in _NUM.finditer(request)]
    claimed: list[tuple[int, int, dict, str]] = []

    def vkey(s):
        return s["kind"] if s["kind"] != "int" else "decimal", s["value"] if s["kind"] in ("string", "date") else _canon_num(Decimal(s["value"]))
    # S2-08: one literal value may appear in several SQL slots. Occurrences with the SAME canonical identity (value, compared column and comparison operator, sign) are one established
    # parameter and are bound together; occurrences of the same value that differ in column or operator are unrelated and stay fixed (never guessed at).
    groups: dict = {}
    for s in slots:
        groups.setdefault(vkey(s), []).append(s)
    for key, grp in groups.items():
        idents = {(g["column"], g["op"], g["neg"]) for g in grp}
        if len(idents) != 1:
            continue                                                         # the same value under different columns/operators: ambiguous -> stays fixed
        s = grp[0]
        if s["kind"] in ("int", "decimal"):
            hits = [(a, b, t) for a, b, t, v in nums if v is not None and _canon_num(v) == _canon_num(Decimal(s["value"]))]
        elif s["kind"] == "date":
            hits = [(m.start(), m.end(), m.group(0)) for m in re.finditer(re.escape(s["value"]), request)]
        else:
            hits = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"(?<![\w])" + re.escape(s["value"]) + r"(?![\w])", request, re.I)]
        if len(hits) != 1:
            continue
        a, b, tok = hits[0]
        claimed.append((a, b, {**s, "slots": [g["i"] for g in grp]}, tok))
    claimed.sort(key=lambda x: x[0])
    for (a1, b1, *_), (a2, b2, *_) in zip(claimed, claimed[1:]):
        if a2 < b1:
            return None                                                      # overlapping spans: refuse
    if not claimed:
        return None
    skel, pos, params = [], 0, []
    for k, (a, b, s, tok) in enumerate(claimed):
        skel.append(("t", request[pos:a])); skel.append(("p", k)); pos = b
        params.append({"name": f"p{k}", "slot": s["i"], "slots": s["slots"], "kind": s["kind"], "column": s["column"], "op": s["op"], "neg": s["neg"], "orig": s["value"], "orig_token": tok,
                       "role": {"string": "category", "date": "date"}.get(s["kind"], "threshold"), "null_policy": "comparison excludes NULL", "domain": _domain(s["kind"], bool(not s["neg"] and s["kind"] in ("int", "decimal") and not (allows_negative and allows_negative(s["column"]))))})
    skel.append(("t", request[pos:]))
    if not any(x[0] == "t" and x[1].strip() for x in skel):
        return None
    return {"v": 1, "skeleton": skel, "params": params, "orig_request": request, "n_slots": len(slots)}


def _domain(kind: str, nonneg: bool = False) -> dict:
    lo = 0 if nonneg else -10**15
    return {"int": {"type": "int", "min": lo, "max": 10**15, "scale": 0}, "decimal": {"type": "decimal", "min": lo, "max": 10**15, "scale": 6},
            "string": {"type": "string", "pattern": _STRVAL.pattern, "max_len": 80}, "date": {"type": "date", "min": "1900-01-01", "max": "2100-12-31"}}[kind]


def _regex(tpl: dict) -> re.Pattern:
    parts = []
    byname = {p["name"]: p for p in tpl["params"]}
    for kind, v in tpl["skeleton"]:
        if kind == "t":
            parts.append(re.escape(v))
        else:
            p = byname[f"p{v}"]
            parts.append(r"((?:\$\s?)?-?\d[\d,]*(?:\.\d+)?)" if p["kind"] in ("int", "decimal") else (r"(\d{4}-\d{2}-\d{2})" if p["kind"] == "date" else r"(.{1,80}?)"))
    return re.compile("^" + "".join(parts) + "$", re.S)


def _typed(p: dict, tok: str):
    """Validate a captured token against the parameter domain; returns the typed value or raises ValueError."""
    if p["kind"] in ("int", "decimal"):
        v = parse_number(tok)
        if v is None:
            raise ValueError("not a number")
        if p["kind"] == "int" and v != v.to_integral_value():
            raise ValueError("integer expected")
        if abs(v) > MAX_ABS or (-v.as_tuple().exponent if v.as_tuple().exponent < 0 else 0) > 6:
            raise ValueError("out of domain")
        dom = p.get("domain") or {}
        if v < Decimal(dom.get("min", -10**15)) or v > Decimal(dom.get("max", 10**15)):
            raise ValueError("outside the declared domain")
        return v
    if p["kind"] == "date":
        try:
            d = dt.date.fromisoformat(tok)
        except ValueError:
            raise ValueError("invalid date")
        if not (1900 <= d.year <= 2100):
            raise ValueError("date out of domain")
        return tok
    if not _STRVAL.fullmatch(tok) or "\x00" in tok or tok != tok.strip():
        raise ValueError("string out of domain")
    return tok


def match(tpl: dict, request: str) -> dict | None:
    """Skeleton match of a new canonical request; returns {param name: typed value} or None. A match with ALL values equal to the originals is an exact request (L1), reported as such by the caller."""
    m = _regex(tpl).match(request)
    if not m:
        return None
    out = {}
    for p, tok in zip(tpl["params"], m.groups()):
        try:
            out[p["name"]] = (_typed(p, tok), tok)
        except ValueError:
            return None
    return out


def _lit_node(p: dict, v):
    if p["kind"] in ("int", "decimal"):
        n = exp.Literal.number(_canon_num(abs(v)))
        return exp.Neg(this=n) if v < 0 else n
    return exp.Literal.string(str(v))


def bind(sql: str, tpl: dict, values: dict) -> str:
    """Typed literal substitution on the AST; raises ValueError unless the result differs from the verified SQL only in the designated literal nodes."""
    tree = sqlglot.parse_one(sql.rstrip(";"), read="postgres")
    lits = _literals(tree)
    targets = []
    for p in tpl["params"]:
        for si in p.get("slots") or [p["slot"]]:
            if si >= len(lits):
                raise ValueError("slot no longer present")
            n = lits[si]
            if _context(n) is None:
                raise ValueError("slot no longer a comparison literal")
            targets.append((n.parent if isinstance(n.parent, exp.Neg) else n, p))
    for node, p in targets:
        node.replace(_lit_node(p, values[p["name"]][0]))
    out = tree.sql(dialect="postgres")
    _ast_guard(sql, out, tpl)
    return out


def _skeleton_ast(sql: str, slots: set[int] | None, tpl: dict | None = None) -> str:
    t = sqlglot.parse_one(sql.rstrip(";"), read="postgres")
    lits = _literals(t)
    for i in {si for p in (tpl or {"params": []})["params"] for si in (p.get("slots") or [p["slot"]])}:
        if i < len(lits):
            node = lits[i].parent if isinstance(lits[i].parent, exp.Neg) else lits[i]
            node.replace(exp.Placeholder())
    return t.sql(dialect="postgres")


def _ast_guard(orig: str, bound: str, tpl: dict) -> None:
    """The statement structure must be identical once the designated literals are masked, and must contain no additional statements / comments."""
    if ";" in bound.rstrip(";") or "--" in bound or "/*" in bound:
        raise ValueError("unexpected statement separator or comment in the bound SQL")
    if _skeleton_ast(orig, None, tpl) != _skeleton_ast(bound, None, tpl):
        raise ValueError("bound SQL differs from the verified SQL outside the designated literals")


def substitute_text(obj, pairs: list[tuple[str, str]]):
    """Replace old->new value surfaces inside every string of a JSON-like plan (word-boundary aware for numbers)."""
    def one(s: str) -> str:
        for old, new in pairs:
            if not old or old == new:
                continue
            s = re.sub(r"(?<![\w.])" + re.escape(old) + r"(?![\w]|\.\d)", lambda _m, n=new: n, s)
        return s
    if isinstance(obj, str):
        return one(obj)
    if isinstance(obj, list):
        return [substitute_text(x, pairs) for x in obj]
    if isinstance(obj, dict):
        return {k: substitute_text(v, pairs) for k, v in obj.items()}
    return obj


def surface_pairs(tpl: dict, values: dict) -> list[tuple[str, str]]:
    pairs = []
    for p in tpl["params"]:
        nv, ntok = values[p["name"]]
        ov = p["orig"]
        if p["kind"] in ("int", "decimal"):
            pairs += [(p["orig_token"], ntok), (_canon_num(Decimal(ov)), _canon_num(nv))]
        else:
            pairs.append((str(ov), str(nv)))
            if p["orig_token"] != ov:
                pairs.append((p["orig_token"], str(nv)))
    seen, out = set(), []
    for a, b in pairs:
        if a not in seen:
            seen.add(a); out.append((a, b))
    return out


def unchanged(tpl: dict, values: dict) -> bool:
    for p in tpl["params"]:
        v = values[p["name"]][0]
        if p["kind"] in ("int", "decimal"):
            if _canon_num(v) != _canon_num(Decimal(p["orig"])):
                return False
        elif str(v) != str(p["orig"]):
            return False
    return True


# ---------------------------------------------------------------------------------------------- deterministic follow-up modification
_STRUCT = re.compile(r"\b(greater|less|more|fewer|above|below|over|under|at least|at most|without|with|exclude|excluding|include|including|only|not|no|average|avg|sum|total|count|distinct|group|per|each|by)\b", re.I)
_GENERIC = {"threshold", "cutoff", "cut", "off", "limit", "minimum", "maximum", "min", "max", "value", "amount", "number", "level", "figure", "bound", "it", "that", "the", "to", "a", "an", "of", "in"}
_MOD = re.compile(r"^(?:actually[, ]+|please[, ]+|ok(?:ay)?[, ]+|and[, ]+)*(?:please )?(?:change|set|make|update|raise|lower|adjust|use|switch)\s+(?P<what>.+?)\s*(?:\bto\b|\bat\b|=)\s*(?P<val>\S.*?)\s*[.!]?$", re.I)
_MAKEIT = re.compile(r"^(?:actually[, ]+|please[, ]+|ok(?:ay)?[, ]+)*(?:please )?(?:make|set|change) it\s+(?P<val>\S+)\s*[.!]?$", re.I)
_INSTEAD = re.compile(r"^(?:actually[, ]+|please[, ]+|ok(?:ay)?[, ]+)*(?:please )?use\s+(?P<new>\S.*?)\s+instead of\s+(?P<old>\S.*?)\s*[.!]?$", re.I)
_VALTOK = re.compile(r"^(?:\$\s?)?-?\d[\d,]*(?:\.\d+)?$|^\d{4}-\d{2}-\d{2}$|^'[^']{1,80}'$|^\"[^\"]{1,80}\"$")


def parse_modification(text: str, tpl: dict) -> tuple[dict, str] | tuple[None, str]:
    """Return ({param name: (typed, token)}, reason) for an UNAMBIGUOUS single-parameter modification of the template, else (None, why). Everything uncertain falls back to the normal pipeline."""
    t = " ".join(text.strip().split())
    m = _INSTEAD.match(t)
    if m:
        new, old = m.group("new").strip(), m.group("old").strip()
        cand = []
        for p in tpl["params"]:
            if p["kind"] in ("int", "decimal"):
                ov = parse_number(old)
                if ov is not None and _canon_num(ov) == _canon_num(Decimal(p["orig"])): cand.append(p)
            elif old.strip("'\"").lower() == str(p["orig"]).lower():
                cand.append(p)
        if len(cand) != 1:
            return None, "the value to replace does not identify exactly one parameter"
        return _typed_mod(cand[0], new)
    if _STRUCT.search(t):
        return None, "wording may change the analytical structure"
    m = _MOD.match(t) or _MAKEIT.match(t)
    if not m:
        return None, "not a recognised modification form"
    what, val = (m.groupdict().get("what") or "it").strip().lower(), m.group("val").strip()
    if not _VALTOK.match(val):
        return None, "the new value is not a plain number, ISO date or quoted value"
    kind = "date" if _DATE.fullmatch(val) else ("string" if val[:1] in "'\"" else "num")
    comp = [p for p in tpl["params"] if (kind == "num" and p["kind"] in ("int", "decimal")) or (kind == "date" and p["kind"] == "date") or (kind == "string" and p["kind"] == "string")]
    words = [w for w in re.findall(r"[a-z0-9]+", what) if w not in _GENERIC]
    if words:
        comp = [p for p in comp if any(w in re.sub(r"[^a-z0-9]+", " ", p["column"].lower()).split() or any(w.rstrip("s") == c.rstrip("s") for c in re.sub(r"[^a-z0-9]+", " ", p["column"].lower()).split()) for w in words)]
    if len(comp) != 1:
        return None, "the modification does not identify exactly one parameter"
    return _typed_mod(comp[0], val)


def _typed_mod(p: dict, val: str):
    v = val.strip().strip("'\"") if p["kind"] == "string" else val
    try:
        return {p["name"]: (_typed(p, v), v)}, ""
    except ValueError as e:
        return None, f"invalid value ({e})"


def complete_values(tpl: dict, change: dict) -> dict:
    """All parameter values: the changed one(s) plus the originals for the rest."""
    out = {}
    for p in tpl["params"]:
        if p["name"] in change:
            out[p["name"]] = change[p["name"]]
        else:
            o = p["orig"]
            out[p["name"]] = ((Decimal(o) if p["kind"] in ("int", "decimal") else o), p["orig_token"])
    return out


def dumps(tpl: dict) -> str:
    return json.dumps(tpl, sort_keys=True, default=str)
