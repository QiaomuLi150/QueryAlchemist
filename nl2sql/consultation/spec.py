"""The analytical specification and its deterministic grounding and feasibility.

The model proposes a specification (population, grain, target, features and the columns they come from). Code decides what is true about it: every source column must exist
in the principal's catalogue; the tables it needs must be connected by declared foreign keys; temporal requirements need a date column. Nothing is invented to make a
specification feasible: unknown identifiers are reported as missing, and an unconnected pair of tables is reported as having no declared path."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from ..retrieval.docs import Scope
from ..retrieval.relgraph import RelationalGraph

SPEC_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["title", "objective", "population", "grain", "grain_key", "target", "features", "filters", "time_constraints", "tables"],
    "properties": {
        "title": {"type": "string"}, "objective": {"type": "string"}, "population": {"type": "string"}, "grain": {"type": "string"},
        "grain_key": {"type": "array", "items": {"type": "string"}},
        "target": {"type": "object", "additionalProperties": False, "required": ["description", "source"],
                   "properties": {"description": {"type": "string"}, "source": {"type": "string"}}},
        "features": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["name", "definition", "sources"],
                                                "properties": {"name": {"type": "string"}, "definition": {"type": "string"}, "sources": {"type": "array", "items": {"type": "string"}}}}},
        "filters": {"type": "array", "items": {"type": "string"}}, "time_constraints": {"type": "array", "items": {"type": "string"}},
        "tables": {"type": "array", "items": {"type": "string"}}}}


def split_id(ref: str) -> tuple[str, str] | None:
    """"schema.table.column" -> ("schema.table", "column"); None when it is not of that form."""
    t, _, c = (ref or "").strip().rpartition(".")
    return (t, c) if t.count(".") == 1 and c else None


@dataclass
class Feasibility:
    status: str                                      # feasible | conditional | unsupported
    reasons: list = field(default_factory=list)       # why not plainly feasible
    missing: list = field(default_factory=list)       # identifiers the catalogue does not offer this principal
    tables: list = field(default_factory=list)
    bridge_tables: list = field(default_factory=list)
    paths: list = field(default_factory=list)         # JoinPath.as_dict
    unconnected: list = field(default_factory=list)
    fanout_notes: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return dict(self.__dict__)


# A target field that says there is none ("None (descriptive dataset)", "N/A", "Not a modelling target; ..."). Narrow on purpose: the phrase must be about the target itself or stand alone, so
# "None of the payments was late" and "No payment received in 90 days" stay targets.
_NO_TARGET = re.compile(r"\s*(?:(?:none|null|n/a|not applicable)\s*(?:$|[.;:,(\[\u2013\u2014-])"
                        r"|(?:no|not an?)\s+(?:(?:modell?ing|prediction|predictive|supervised|explicit)\s+)?target\s*(?:$|[.;:,(\[\u2013\u2014-]|(?:is|was)\b|(?:defined|declared|stated|specified|requested|needed|required)\b))", re.I)


def declares_target(spec: dict | None) -> bool:
    """Whether the specification asks for a target column. A named source always does; words alone do unless they say that there is no target."""
    t = (spec or {}).get("target") or {}
    if str(t.get("source") or "").strip():
        return True
    words = str(t.get("description") or "").strip()
    return bool(words) and not _NO_TARGET.match(words)


def spec_refs(spec: dict) -> list[str]:
    refs = list(spec.get("grain_key") or []) + [s for f in spec.get("features") or [] for s in f.get("sources") or []]
    tgt = (spec.get("target") or {}).get("source")
    if tgt:
        refs.append(tgt)
    return refs


def assess(spec: dict, scope: Scope, graph: RelationalGraph, tables_meta: dict, max_hops: int = 5) -> Feasibility:
    """`tables_meta`: {table_id: table dict} of the authorised, documented catalogue."""
    missing, tabs, table_level = [], [], []
    for ref in dict.fromkeys(spec_refs(spec)):
        parts = split_id(ref)
        if parts and scope.permits(*parts):
            tabs.append(parts[0])
        elif (ref or "").strip() in scope.columns:                       # a readable TABLE named where a column belongs: well-formed, just imprecise (found live: feature datasets with no target)
            tabs.append(ref.strip())
            table_level.append(ref.strip())
        else:
            missing.append(ref)
    for t in spec.get("tables") or []:
        if t in scope.columns:
            tabs.append(t)
        else:
            missing.append(t)
    tabs = list(dict.fromkeys(tabs))
    f = Feasibility("feasible", missing=sorted(set(missing)), tables=tabs)
    reasons = []
    if f.missing:
        reasons.append("not available in the catalogue for this principal: " + ", ".join(f.missing))
    if not tabs:
        reasons.append("the specification names no source column that exists")
    conn = graph.connect(tabs, max_hops=max_hops, within=None) if len(tabs) > 1 else {"paths": [], "bridge_tables": [], "unconnected": []}
    f.paths, f.bridge_tables, f.unconnected = [p.as_dict() for p in conn["paths"]], conn["bridge_tables"], conn["unconnected"]
    if f.unconnected:
        reasons.append("no declared foreign-key path (within %d hops) connects: %s" % (max_hops, ", ".join(f.unconnected)))
    f.fanout_notes = graph.fanout_notes(conn["paths"])
    status = "unsupported" if (f.missing or not tabs or f.unconnected) else "feasible"
    soft = []
    if spec.get("time_constraints"):
        dated = any(str(c.get("data_type", "")).lower().startswith(("date", "timestamp")) for t in tabs + f.bridge_tables for c in (tables_meta.get(t) or {}).get("columns", []))
        if not dated:
            soft.append("a time requirement is stated but none of the tables used has a date column")
    if declares_target(spec) and not (spec.get("target") or {}).get("source"):
        soft.append("the target is described but no source column is given for it")
    if not spec.get("grain_key"):
        soft.append("no key column identifies one row of the dataset (grain)")
    if table_level:
        soft.append("a source names a table, not a column (" + ", ".join(table_level) + "): the column that defines it is not stated")
    if f.fanout_notes:
        soft.append("the joins walk to many rows per parent: aggregate before joining, or the grain will be multiplied")
    if soft and status == "feasible":
        status = "conditional"
    f.status, f.reasons = status, reasons + soft
    return f


def digest(spec: dict) -> str:
    import hashlib
    return hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


def summarize(spec: dict | None, counter, max_tokens: int = 700) -> str:
    """A structured, budget-aware rendering of a specification for the model's conversation state. It is never cut mid-structure: the detail is reduced in steps
    (definitions shortened, then features listed by name and sources, then fewer features with the number omitted stated) until it fits `max_tokens`."""
    if not spec:
        return "(none yet)"
    feats = list(spec.get("features") or [])
    tgt = spec.get("target") or {}

    def render(detail: int, keep: int) -> str:
        lines = [f"title: {spec.get('title', '')}", f"population: {spec.get('population', '')}", f"grain: {spec.get('grain', '')}", f"grain_key: {', '.join(spec.get('grain_key') or []) or 'not stated'}",
                 f"target: {tgt.get('description') or 'none'}" + (f" <- {tgt['source']}" if tgt.get("source") else "")]
        for f in feats[:keep]:
            d = (f.get("definition") or "")
            d = d if detail == 0 else d[:60] + ("..." if len(d) > 60 else "") if detail == 1 else ""
            lines.append(f"feature {f.get('name')}" + (f": {d}" if d else "") + f" <- {', '.join(f.get('sources') or [])}")
        if len(feats) > keep:
            lines.append(f"({len(feats) - keep} more feature(s) not shown here)")
        for label, key in (("filters", "filters"), ("time", "time_constraints")):
            if spec.get(key):
                lines.append(f"{label}: " + "; ".join(spec[key]))
        return "\n".join(lines)
    for detail, keep in ((0, len(feats)), (1, len(feats)), (2, len(feats)), (2, 12), (2, 6), (2, 3), (2, 0)):
        text = render(detail, keep)
        if counter(text) <= max_tokens:
            return text
    return text
