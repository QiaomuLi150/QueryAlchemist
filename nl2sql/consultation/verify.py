"""What can honestly be said about a delivered dataset. Every property has its own status; none is rolled into a single "verified".

  established     the application itself established it (the gateway, an approval binding, a deterministic check over the result)
  no_defect       a check looked and found nothing wrong; this is weaker than established
  defect          a check found a problem
  unestablished   nothing here can establish it; stated so the analyst does not assume it

Properties: execution (the approved statement ran read-only), authorization (the gateway admitted only the approved statement under the principal's grant), schema and relationship
validity (static checks of the statement: identifiers exist, joins use declared keys), grain (the declared key is unique in the result), population (rows exist, nothing more),
features (declared feature columns are present; null rates and constants reported), temporal handling (advisories), and, always unestablished, whether the statement means what
the analyst asked."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .sqlcheck import Finding

STATUSES = ("established", "no_defect", "defect", "unestablished")


@dataclass
class Property:
    name: str
    status: str
    detail: str = ""

    def as_dict(self) -> dict:
        return dict(name=self.name, status=self.status, detail=self.detail)


@dataclass
class Report:
    properties: list = field(default_factory=list)
    profile: dict = field(default_factory=dict)

    def add(self, name: str, status: str, detail: str = "") -> None:
        assert status in STATUSES
        self.properties.append(Property(name, status, detail))

    def status(self, name: str) -> str:
        return next(p.status for p in self.properties if p.name == name)

    @property
    def defects(self) -> list:
        return [p for p in self.properties if p.status == "defect"]

    def as_dict(self) -> dict:
        return {"properties": [p.as_dict() for p in self.properties], "profile": self.profile}


_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def _spec_dates(spec: dict | None) -> set:
    parts = [str(x) for k in ("filters", "time_constraints") for x in (spec or {}).get(k) or []] + [f"{f.get('definition', '')} {f.get('name', '')}" for f in (spec or {}).get("features") or []]
    parts += [str((spec or {}).get(k, "")) for k in ("population", "objective", "grain")]
    return set(_DATE.findall(" ".join(parts)))


def verify_dataset(spec: dict | None, sql: str, columns: list, rows: list, findings: list[Finding], *, truncated: bool, approval: dict, as_of: str = "") -> Report:
    r = Report()
    names = list(columns)
    r.add("execution", "established", f"the approved statement ran read-only and returned {len(rows)} row(s)" + ("; the result is truncated by the row limit" if truncated else ""))
    r.add("authorization", "established", f"admitted by the gateway for principal {approval.get('approved_by')} under approval {str(approval.get('approval_digest'))[:12]}")
    defects = [f for f in findings if f.severity == "defect"]
    schema = [f for f in defects if f.code in ("unknown_table", "unknown_column", "unparsable")]
    rel = [f for f in defects if f.code in ("undeclared_join", "cartesian_join", "parallel_fk_mismatch")]
    parallel = [f for f in findings if f.code == "parallel_fk"]
    r.add("schema_validity", "defect" if schema else "no_defect", "; ".join(f.detail for f in schema) or "every table and column named exists in the catalogue available to you")
    r.add("relationship_validity", "defect" if rel else ("unestablished" if parallel else "no_defect"),
          "; ".join(f.detail for f in rel) or ("every join uses a declared foreign key, but " + "; ".join(f.detail for f in parallel) if parallel else "every join uses a declared foreign key"))
    arithmetic = [f for f in findings if f.code in ("integer_division", "unguarded_denominator", "division_type_unknown")]
    temporal = [f for f in findings if f.code == "non_reproducible_time"]
    fan = [f for f in findings if f.code == "fanout_risk"]
    r.add("arithmetic", "defect" if any(f.severity == "defect" for f in arithmetic) else ("no_defect" if not arithmetic else "unestablished"), "; ".join(f.detail for f in arithmetic) or "no integer division or unguarded denominator found")
    sql_dates, spec_dates = set(_DATE.findall(sql)), _spec_dates(spec)
    stated_in_words = bool((spec or {}).get("time_constraints")) and not spec_dates
    if temporal:
        r.add("temporal_handling", "unestablished", "; ".join(f.detail for f in temporal))
    elif sql_dates - spec_dates - {as_of} and spec is not None:
        r.add("temporal_handling", "unestablished", "the statement uses date(s) the specification does not state: " + ", ".join(sorted(sql_dates - spec_dates - {as_of})))
    elif spec_dates - sql_dates - {as_of}:
        r.add("temporal_handling", "unestablished", "date(s) the specification states do not appear in the statement: " + ", ".join(sorted(spec_dates - sql_dates - {as_of})))
    elif stated_in_words:
        r.add("temporal_handling", "unestablished", "a time requirement is stated in words ('" + "; ".join(spec["time_constraints"])[:80] + "'); whether the statement implements it is not established")
    else:
        r.add("temporal_handling", "no_defect", ("every date in the statement is stated by the specification and every date it states is used" if sql_dates else "no dates are stated or used") + "; this does not show the window is the intended one")
    key = [k.rpartition(".")[2] for k in (spec or {}).get("grain_key") or []]
    present = [k for k in key if k in names]
    if not key:
        r.add("grain", "unestablished", "no key column was declared for the dataset")
    elif len(present) < len(key):
        r.add("grain", "unestablished", f"declared key column(s) not in the result: {', '.join(k for k in key if k not in names)}")
    else:
        idx = [names.index(k) for k in key]
        seen, dup = set(), 0
        for row in rows:
            t = tuple(row[i] for i in idx)
            dup += t in seen
            seen.add(t)
        status = "defect" if dup else ("no_defect" if not truncated and not fan else "unestablished")
        r.add("grain", status, (f"{dup} duplicated key value(s) among {len(rows)} rows (the declared grain is not one row per key)" if dup else
                               "the declared key is unique in the result" + ("" if not truncated else " (only within the rows returned: the result is truncated)"))
              + ("; a fan-out risk was flagged, so a unique key does not show that the aggregated values are not multiplied: " + "; ".join(f.detail for f in fan) if fan else ""))
    r.add("population", "no_defect" if rows else "defect", f"{len(rows)} row(s)" if rows else "the result is empty: the population filter selects nothing, or a join dropped every row")
    feats = [f["name"] for f in (spec or {}).get("features") or []]
    miss = [f for f in feats if f not in names]
    unused = []
    for f in (spec or {}).get("features") or []:
        for src in f.get("sources") or []:
            tbl, _, col = src.rpartition(".")
            tbl = tbl.rpartition(".")[2]
            if col and not re.search(r"\b" + re.escape(col) + r"\b", sql, re.I) and f["name"] not in unused:
                counts_rows = tbl and re.search(r"\b" + re.escape(tbl) + r"\b", sql, re.I) and re.search(r"count\s*\(\s*\*\s*\)", sql, re.I)      # COUNT(*) over the source table needs no column
                if not counts_rows:
                    unused.append(f["name"])
    mism = [f for f in findings if f.code == "measure_mismatch"]
    if miss:
        r.add("features", "defect", f"declared feature column(s) missing from the result: {', '.join(miss)}")
    elif unused or mism:
        r.add("features", "unestablished", "; ".join(([f"the source column(s) the specification names for {', '.join(unused)} do not appear in the statement"] if unused else []) + [f.detail for f in mism]))
    else:
        r.add("features", "no_defect" if feats else "unestablished", f"all {len(feats)} declared feature column(s) are present and use their declared source columns; this does not show they compute what was meant" if feats else "no feature columns were declared")
    from .contract import result_property
    proj = result_property(list(names), spec)
    if proj:
        r.add("projection", *proj)                                    # the delivered columns are the agreed ones: nothing was added, and nothing is removed after the fact
    prof: dict = {"rows": len(rows), "columns": {}}
    for i, c in enumerate(names):
        vals = [row[i] for row in rows]
        nn = [v for v in vals if v is not None]
        d = {"null_rate": round(1 - len(nn) / len(vals), 4) if vals else None, "distinct": len({str(v) for v in nn})}
        if nn and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in nn):
            d.update(min=min(nn), max=max(nn))
        if nn and d["distinct"] == 1:
            d["constant"] = True
        prof["columns"][c] = d
    r.profile = prof
    r.add("semantic_fidelity", "unestablished", "whether the statement computes what you meant (population, definitions, windows) is not established by any check here; review the SQL and the sample rows")
    return r
