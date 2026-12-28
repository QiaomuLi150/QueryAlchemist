"""The output contract of an agreed specification, and its deterministic check against a candidate statement and its result.

When the analyst and the consultant have settled a specification, it already states what the dataset must contain: the key columns that identify one row (grain), the features by name (each is
the alias of one output column) and, when one is declared, a target. That is the explicit output contract. The statement the model writes must keep it:

  * every key column and every feature name is an output column                       (missing -> defect: an agreed requirement did not survive into the SQL)
  * no other column is returned, apart from ONE column for a declared target            (extra   -> defect, only when the projection is established: a grain key AND features)
  * the key columns come first                                                          (advisory)

Nothing is inferred beyond the specification, nothing is checked for a request that has not established a projection (an exploratory consultation, a direct question, a profile), and nothing
is ever removed from a result after execution: a statement that breaks the contract is refused before approval and sent through the one bounded repair with the exact problem. Whether the
columns MEAN what was agreed (population, definitions, windows) is not decided here; that stays `unestablished` in the verification report."""
from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import expressions as exp

from .sqlcheck import Finding, _first_select
from .spec import declares_target, split_id


@dataclass(frozen=True)
class OutputContract:
    keys: tuple                 # output names of the grain-key columns, in the order the specification gives them
    features: tuple             # feature names, in the order the specification gives them (each is an output column alias)
    target: bool                # the specification declares a target: one further column, whose name the specification does not fix
    established: bool           # a grain key AND at least one feature, AS WRITTEN in the specification (before any de-duplication): only then is the whole projection fixed and an extra column a deviation
    overlap: tuple = ()         # written features that name a grain key (case-insensitively): they are the key column, returned once

    def expected(self) -> list:
        return [*self.keys, *self.features] + (["<one column for the target>"] if self.target else [])

    def as_payload(self) -> dict:
        """What the SQL step is told, derived by code from the specification."""
        return {"columns_in_order": [*self.keys, *self.features], "target_column": "exactly one extra column holding the target" if self.target else "none",
                "other_columns": "not allowed" if self.established else "not constrained"}


def from_spec(spec: dict | None) -> OutputContract | None:
    if not spec:
        return None
    written_keys = [c for c in (parts[1] for parts in (split_id(r) for r in spec.get("grain_key") or []) if parts)]
    written_feats = [str(f["name"]).strip() for f in spec.get("features") or [] if str(f.get("name") or "").strip()]
    established = bool(written_keys and written_feats)                       # decided on the specification as written: a feature that repeats a key must not turn an established projection into an open one
    keys = _unique(written_keys)
    in_keys = {k.lower() for k in keys}
    overlap = _unique(f for f in written_feats if f.lower() in in_keys)
    feats = _unique(f for f in written_feats if f.lower() not in in_keys)    # a feature named like a key is that key column; it is returned once
    target = declares_target(spec)                                           # "None (descriptive dataset)" is no target: it must not open the projection to one unrequested column
    if not written_keys and not written_feats:
        return None
    return OutputContract(keys, feats, target, established, overlap)


def _unique(names) -> tuple:
    """The names without repeats, keeping the first spelling; names are compared case-insensitively, as PostgreSQL folds unquoted identifiers."""
    seen, out = set(), []
    for n in names:
        if n.lower() not in seen:
            seen.add(n.lower())
            out.append(n)
    return tuple(out)


_FUNC_NAME = {exp.Count: "count", exp.Sum: "sum", exp.Avg: "avg", exp.Min: "min", exp.Max: "max", exp.Coalesce: "coalesce", exp.Case: "case", exp.Nullif: "nullif"}


def output_names(sql: str) -> list | None:
    """The output columns of the statement as [(name, underlying column name or '')], as PostgreSQL names them; None when they cannot be read from the text (a star, a parse failure)."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except sqlglot.errors.ParseError:
        return None
    sel = _first_select(tree)
    if sel is None:
        return None
    out = []
    for e in sel.expressions:
        if isinstance(e, exp.Star) or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star)):
            return None
        inner = e.this if isinstance(e, exp.Alias) else e
        base = inner.name if isinstance(inner, exp.Column) else ""
        if isinstance(e, exp.Alias):
            name = e.alias
        elif isinstance(e, exp.Column):
            name = e.name
        else:
            name = _FUNC_NAME.get(type(e)) or (e.key if isinstance(e, exp.Func) else "") or "?column?"
        out.append((name, base))
    return out


def _match(contract: OutputContract, outs: list) -> tuple[dict, list, list]:
    """Assign output columns to contract entries. Returns ({entry: position}, unmatched outputs, missing entries)."""
    at: dict = {}
    taken: set = set()
    for entry, is_key in [(k, True) for k in contract.keys] + [(f, False) for f in contract.features]:
        for i, (name, base) in enumerate(outs):
            if i in taken:
                continue
            if name.lower() == entry.lower() or (is_key and base.lower() == entry.lower()):      # a key may be returned under an alias of its column
                at[entry] = i
                taken.add(i)
                break
    extra = [outs[i][0] for i in range(len(outs)) if i not in taken]
    missing = [e for e in [*contract.keys, *contract.features] if e not in at]
    return at, extra, missing


def _repeats(contract: OutputContract, outs: list, at: dict) -> list:
    """Output columns that repeat an agreed column: unmatched, and named like a contract entry or reading the same column as a key. The one column allowed for a target is never a repeat."""
    names = {e.lower() for e in [*contract.keys, *contract.features]}
    keys = {k.lower() for k in contract.keys}
    used = set(at.values())
    return [n for i, (n, base) in enumerate(outs) if i not in used and (n.lower() in names or (base and base.lower() in keys))]


def projection_findings(sql: str, spec: dict | None) -> list[Finding]:
    """Static check of a candidate statement against the output contract of its specification (no findings when there is no contract or the projection cannot be read)."""
    c = from_spec(spec)
    outs = output_names(sql) if c else None
    if c is None or outs is None:
        return []
    at, extra, missing = _match(c, outs)
    found = []
    if missing:
        found.append(Finding("projection_missing", "defect", f"the agreed output has {', '.join(missing)} but the statement does not return " + ("it" if len(missing) == 1 else "them")
                                                             + f" (it returns: {', '.join(n for n, _ in outs)}); return exactly: {', '.join(c.expected())}"))
    allowed = 1 if c.target else 0
    repeated = _repeats(c, outs, at)
    if repeated:
        found.append(Finding("projection_extra", "defect", f"the statement returns {', '.join(repeated)} more than once; each agreed column appears exactly once; return exactly: {', '.join(c.expected())}"))
    others = [e for e in extra if e not in repeated]
    if c.established and len(others) > allowed:
        found.append(Finding("projection_extra", "defect", f"the statement returns {len(others)} column(s) that were not agreed: {', '.join(others)}; the agreed output is exactly: {', '.join(c.expected())}"
                                                           + ("" if not c.target else " (the one extra column allowed is the target)")))
    if c.keys and not missing and any(k in at for k in c.keys) and sorted(at[k] for k in c.keys) != list(range(len(c.keys))):
        found.append(Finding("projection_order", "advisory", f"the key column(s) {', '.join(c.keys)} are not the first column(s) of the result"))
    return found


def in_key_order(sql: str, spec: dict | None) -> str:
    """The statement with its rows ordered by the grain key, when the specification has one and the statement states no order and no limit. Without an order PostgreSQL returns rows as the
    plan happens to produce them, so the same approved statement could export different files (and, above the row limit, different rows). The order is part of the text the analyst approves.
    A statement that already orders or limits its rows, or whose output cannot be read, is returned unchanged."""
    c = from_spec(spec)
    outs = output_names(sql) if c and c.keys else None
    if not outs:
        return sql
    tree = sqlglot.parse_one(sql, read="postgres")
    if not isinstance(tree, (exp.Select, exp.Union)) or any(tree.args.get(k) is not None for k in ("order", "limit", "offset", "fetch")):
        return sql
    at, _, _ = _match(c, outs)
    if any(k not in at for k in c.keys):
        return sql
    return f"{sql}\nORDER BY {', '.join(str(at[k] + 1) for k in c.keys)}"


def result_property(names: list, spec: dict | None) -> tuple[str, str] | None:
    """(status, detail) of the delivered columns against the contract, for the verification report; None when there is no contract. Reads the result's column names only."""
    c = from_spec(spec)
    if c is None:
        return None
    outs = [(n, n) for n in names]
    at, extra, missing = _match(c, outs)
    if missing:
        return "defect", f"agreed column(s) missing from the result: {', '.join(missing)}"
    repeated = _repeats(c, outs, at)
    if repeated:
        return "defect", f"column(s) returned more than once: {', '.join(repeated)}"
    others = [e for e in extra if e not in repeated]
    if c.established and len(others) > (1 if c.target else 0):
        return "defect", f"column(s) in the result that were not agreed: {', '.join(others)}"
    return "no_defect", f"the result has the {len(c.keys)} key and {len(c.features)} feature column(s) the specification agreed" + (" and one further column for the target" if c.target and extra else "") \
        + (f"; {len(c.overlap)} written feature(s) ({', '.join(c.overlap)}) name a grain key and appear once, as the key" if c.overlap else "") \
        + ("; extra columns are not constrained for this request" if extra and not c.established else "")
