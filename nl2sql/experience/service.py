"""Verified-experience reuse for the consultation: the recovered M8-B repository (`xrepo`) and parameter templates (`xparam`) applied to analytical SPECIFICATIONS and the SQL that was
approved for them.

What is reused. Never an approval, never rows. A hit only supplies a candidate statement; the consultation then does everything it does for a model-written one: re-check it against the
CURRENT catalogue and graph, dry-run it through the gateway, offer it for a NEW approval (bound to its SQL, the schema, the principal, the session and the specification), execute
under the current grant, and verify the result again.

What may enter. Nothing a user does. The online application reads this repository and never writes it: an analyst's confirmation records analytical INTENT in the conversation and admits nothing.
Executable experience is admitted only by the offline verification and curation authority (`QA_EVAL_HARNESS=1`): `seed`, or `verify_independently` on a candidate collected by a writable
(offline) service. Even then a statement is a candidate only when it ran under an approval, passed the static schema and relationship checks, and NONE of the properties that decide whether
its numbers can be trusted is left open: arithmetic, relationships, temporal handling, grain and features must each be reported without defect (an unresolved fan-out risk, an undetermined
division, the current date, an ambiguous parallel key, a measure that does not match its description, or a window the specification does not state all keep it out); and it carries evidence
of an independent comparison with a reference prepared by the authority (BENCHMARK_VERIFIED / COUNTEREXAMPLE_CHECKED; the repository receives digests, never the reference answers).
The institutional pack (`nl2sql.knowledge`) is the successor for question-keyed templates; this repository keeps the specification-keyed templates and the M8-B mechanisms.
Execution success alone admits nothing.

What counts as the same. The catalogue revision of an experience is a hash of: the authorised catalogue, the authorisation scope, the relationship graph, the documented semantics
and the experience-policy version. Any of them changing makes every older experience stale. Reuse levels:
  exact       the same normalised specification (title and derived table list ignored) under the same revision and principal
  parameter   the specification differs ONLY in typed literals that the verified SQL uses in a WHERE / HAVING comparison (a number, a date, or a category value that exists in the
              column's stored values); the bound statement may differ from the verified one only in those literal nodes (AST check)
  anything else (a feature added or removed, another grain, target or population wording, another operator, other tables) is a MISS, recorded with its reasons."""
from __future__ import annotations

import hashlib
import json
import os
import re

from . import xparam as XP
from . import xrepo as X

EXPERIENCE_V = 3                                    # 3: only independently verified experience is reusable; the online service is read-only
MATERIAL_ADVISORIES = ("fanout_risk", "division_type_unknown", "non_reproducible_time", "parallel_fk", "measure_mismatch")
_NUM = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w.]*\w)")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_QUOTED = re.compile(r"'[^']{1,60}'|\"[^\"]{1,60}\"")


def _norm(x):
    if isinstance(x, str):
        return re.sub(r"\s+", " ", x.strip().lower())
    if isinstance(x, list):
        return [_norm(i) for i in x]
    if isinstance(x, dict):
        return {k: _norm(v) for k, v in sorted(x.items())}
    return x


def canon_spec(spec: dict) -> str:
    """The normalised specification: what the analyst asked for, without its title and the derived table list."""
    return json.dumps(_norm({k: v for k, v in spec.items() if k not in ("title", "tables")}), sort_keys=True, separators=(",", ":"))


def request_text(spec: dict) -> str:
    """A deterministic one-line rendering of the specification's wording (where the parameter literals live)."""
    parts = [f"population: {spec.get('population', '')}", f"grain: {spec.get('grain', '')}", f"key: {', '.join(spec.get('grain_key') or [])}",
             f"target: {(spec.get('target') or {}).get('description', '')} from {(spec.get('target') or {}).get('source', '')}"]
    parts += [f"feature {f.get('name')}: {f.get('definition')} from {', '.join(f.get('sources') or [])}" for f in spec.get("features") or []]
    parts += [f"filter: {x}" for x in spec.get("filters") or []] + [f"time: {x}" for x in spec.get("time_constraints") or []]
    return re.sub(r"\s+", " ", "; ".join(parts)).strip()                       # case is kept: a category value is matched exactly as stored


def family(spec: dict) -> str:
    """The structure of the specification with its literals masked: specifications of one family differ only in literal values."""
    t = canon_spec(spec)
    t = _QUOTED.sub("'?'", _DATE.sub("@", t))
    t = _NUM.sub("#", t)
    return hashlib.sha256(t.encode()).hexdigest()[:16]


def revision(c) -> str:
    """The catalogue revision an experience is admitted under (see the module text)."""
    docs = hashlib.sha256(json.dumps({t: (d["introduction"], sorted(d["columns"].items(), key=lambda kv: kv[0])) for t, d in sorted(c.docs.tables.items())}, sort_keys=True, default=str).encode()).hexdigest()[:12]
    return hashlib.sha256("|".join([c.service.catalog_fp, c.service.scope.digest(), c.service.graph.fingerprint(), docs, str(EXPERIENCE_V)]).encode()).hexdigest()[:20]


class ExperienceService:
    def __init__(self, path, max_candidates: int = 5, read_only: bool = True):
        X.set_path(path)
        self.max_candidates = max_candidates
        if not read_only:
            _require_authority()                      # a writable service is the OFFLINE curation mechanism: it cannot even be constructed outside the evaluation authority
        self.read_only = read_only                    # the online application never admits, sweeps or counts in the repository; only the offline authority (seed, verify) writes
        self.by_run: dict = {}
        self.events: list = []
        self.not_recorded: dict = {}
        self._floor_cache: dict = {}

    # ------------------------------------------------------------------ admission
    MATERIAL = ("arithmetic", "relationship_validity", "temporal_handling", "grain", "features")

    def consider(self, c, info: dict, run_id: str, report) -> dict | None:
        """Record a delivered dataset as a CANDIDATE experience. Defective results, defective statements, anything not specification-driven, and any statement whose material properties are
        not all reported without defect are not recorded (the reasons are kept as an event)."""
        if self.read_only:
            self.events.append({"kind": "not_recorded", "run": run_id, "why": "ordinary admission is disabled"})
            self.not_recorded[run_id] = ["ordinary users cannot admit institutional experience; only the offline verification authority can"]
            return None
        spec, sql = info.get("spec"), info["sql"]
        if not spec or report.defects or any(f.severity == "defect" for f in info["findings"]):
            self.events.append({"kind": "not_recorded", "run": run_id, "why": "defects" if spec else "not a dataset specification"})
            self.not_recorded[run_id] = ["the delivery has defects" if spec else "it is not a dataset specification"]
            return None
        open_ = [f"{p.name}: {p.status}" + (f" ({p.detail[:90]})" if p.detail else "") for p in report.properties if p.name in self.MATERIAL and p.status != "no_defect"]
        if open_:
            self.events.append({"kind": "not_recorded", "run": run_id, "why": "material properties not established", "open": open_})
            self.not_recorded[run_id] = ["not reusable while these are open: " + "; ".join(open_)]
            return None
        keyed = report.status("grain") == "no_defect" and report.status("features") == "no_defect"
        plan = {"spec": spec, "semantics": {"status": "COMPLETE" if keyed else "INCOMPLETE", "missing": [] if keyed else ["a verified grain key and feature columns"]}, "limitations": []}
        rt = request_text(spec)
        out = X.collect(principal=c.principal, session_id=c.session.session_id, request=rt, canon=canon_spec(spec), plan=plan, sql=sql,
                        evidence=[{"level": "EXECUTED", "source": "approved_read_only_run", "detail": {"run": run_id}},
                                  {"level": "STRUCTURALLY_CHECKED", "source": "static_schema_relationship_checks_and_gateway_dry_run"}],
                        fields={"features": [f["name"] for f in spec.get("features") or []], "tables": spec.get("tables", [])}, exact_key=_ek(c, spec), family_key=family(spec),
                        template=XP.derive(rt, sql, self._negatives_fn(c)), artifact_ref=None, record_ref=run_id, turns=1, schema_sha=revision(c), search_text=rt + " " + str(spec.get("title", "")))
        self.by_run[run_id] = out["id"]
        self.events.append({"kind": "recorded", "run": run_id, "id": out["id"], "state": out["state"]})
        return out

    def _negatives_fn(self, c):
        """`allows_negative(column)`: True when the column is numeric, readable by the principal, and its stored values include a negative one (a read-only MIN, cached per catalogue revision):
        the column's meaning then allows negative thresholds and its parameter slots declare the wide domain. Anything not established declares nothing (the slot keeps its verified sign)."""
        cache = self._floor_cache.setdefault(c.service.catalog_fp, {})

        def allows_negative(col: str) -> bool:
            if col in cache:
                return cache[col]
            t, _, name = col.rpartition(".")
            ok = False
            meta = c.meta.get(t)
            if meta and c.service.scope.permits(t, name) and any(k["name"] == name and _num_type(k.get("data_type", "")) for k in meta["columns"]):
                try:
                    import psycopg
                    from psycopg import sql as pgsql
                    sch, _, rel = t.partition(".")
                    with psycopg.connect(c.engine.dsn, options="-c default_transaction_read_only=on -c statement_timeout=3000") as con:
                        v = con.execute(pgsql.SQL("SELECT MIN({}) FROM {}.{}").format(pgsql.Identifier(name), pgsql.Identifier(sch), pgsql.Identifier(rel))).fetchone()[0]
                    ok = v is not None and v < 0
                except Exception:  # noqa: BLE001 - nothing established: nothing declared
                    ok = False
            cache[col] = ok
            return ok
        return allows_negative

    def trust(self, eid: str) -> str:
        d = X.get(eid)
        ev = json.loads((d or {}).get("evidence_json") or "[]")
        lv = {e.get("level") for e in ev}
        return "independently_verified" if lv & {"BENCHMARK_VERIFIED", "COUNTEREXAMPLE_CHECKED"} else "unverified"

    def confirm(self, c, run_id: str) -> dict:
        """An analyst's confirmation of a definition records INTENT (in the conversation); it is never evidence for institutional experience, whatever the mode."""
        return {"state": "NOT_ADMITTED", "failed": ["analyst confirmation records intent only; institutional experience is admitted by the offline verification authority"]}

    def on_catalogue_change(self, c) -> int:
        if self.read_only:                                 # a read-only reader sweeps nothing: every lookup re-validates the revision itself
            return 0
        n = X.revoke_stale_schema(revision(c))
        self.events.append({"kind": "swept_stale", "n": n})
        return n

    # ------------------------------------------------------------------ reuse
    def lookup(self, c, spec: dict) -> dict | None:
        rev, rt, ek, fk = revision(c), request_text(spec), _ek(c, spec), family(spec)
        sid = c.session.session_id
        reasons: list = []
        eid = sql = kind = None
        row, why = X.lookup_exact(c.principal, sid, ek, rev)
        if row is not None and not (bad := X.revalidate(row["id"], c.principal, sid, rev)) and self.trust(row["id"]) == "independently_verified":
            eid, sql, kind = row["id"], row["sql_text"], "exact"
        else:
            reasons += ([f"exact: {'; '.join(bad)}"] if row is not None and bad else [f"exact: {row['id']}: only independently verified experience is reused"] if row is not None else [f"exact: {'; '.join(why)}"])
            for cand in X.template_candidates(c.principal, rt, self.max_candidates):
                state, tj = X.get_template(cand)
                if state != "CACHE_ADMITTED" or not tj:
                    reasons.append(f"{cand}: state {state}" if state != "CACHE_ADMITTED" else f"{cand}: no template")
                    continue
                d = X.get(cand)
                if self.trust(cand) != "independently_verified":
                    reasons.append(f"{cand}: only independently verified experience is reused"); continue
                if d is None or d["family_key"] != fk:
                    reasons.append(f"{cand}: different specification family"); continue
                tpl = json.loads(tj)
                vals = XP.match(tpl, rt)
                if vals is None:
                    reasons.append(f"{cand}: the wording does not match the template as a whole"); continue
                if (bad := X.revalidate(cand, c.principal, sid, rev)):
                    reasons.append(f"{cand}: {'; '.join(bad)}"); continue
                if not self._in_domain(c, tpl, vals):
                    reasons.append(f"{cand}: a value is outside the stored values of its column"); continue
                try:
                    sql = XP.bind(d["sql_text"], tpl, vals)
                except ValueError as e:
                    reasons.append(f"{cand}: binding refused ({e})"); sql = None; continue
                eid, kind = cand, "parameter"
                break
        if eid is None:
            self.events.append({"kind": "miss", "reasons": reasons[:6]})
            return None
        findings = c._static(sql, spec)                             # against the CURRENT catalogue and graph, plus the gateway's dry run
        if any(f.severity == "defect" for f in findings):
            self.events.append({"kind": "rejected_on_recheck", "id": eid, "defects": [f.detail for f in findings if f.severity == "defect"][:3]})
            return None
        if any(t not in c.service.scope.columns for t in _tables(sql)):
            self.events.append({"kind": "rejected_on_recheck", "id": eid, "defects": ["names a table outside the current scope"]})
            return None
        pack = c.retriever.gather(c.ws.objective, must_include=tuple(spec.get("tables") or ())).pack
        if not self.read_only:
            X.mark_used(eid)
        trust = self.trust(eid)
        self.events.append({"kind": "hit", "id": eid, "level": kind, "trust": trust})
        basis = (f"reused from experience {eid} ({kind} match): its result was independently verified against a reference. The statement is offered as a candidate for a new approval; "
                 "nothing from the earlier run (approval, rows) is reused")
        return {"sql": sql, "findings": findings, "repaired": False, "notes": basis, "pack": pack, "reuse": {"id": eid, "level": kind, "trust": trust}}

    # ------------------------------------------------------------------ independent verification (offline authority only)
    def verify_independently(self, c, run_id: str, *, method: str, reference_sha256: str, result_sha256: str, actor: str = "evaluation_harness") -> dict:
        """Attach independent verification to the experience recorded for a delivered run. Callable only under the offline evaluation authority (QA_EVAL_HARNESS=1; xrepo enforces it).
        The caller compared the run's result with a reference IT prepared; only digests of the comparison arrive here, so no reference answer is ever loaded into the serving system."""
        _require_authority()
        eid = self.by_run.get(run_id)
        if eid is None:
            return {"state": "UNKNOWN", "failed": ["this delivery was not recorded as an experience"]}
        out = X.attach_evidence(eid, "BENCHMARK_VERIFIED", "independent_required_output", {"method": method, "reference_sha256": reference_sha256, "result_sha256": result_sha256, "principal": c.principal},
                                actor=actor, current_schema_sha=revision(c))
        self.events.append({"kind": "independently_verified", "run": run_id, "id": eid, "state": out["state"], "failed": out.get("failed", [])})
        return out

    def seed(self, c, spec: dict, sql: str, *, method: str, reference_sha256: str, result_sha256: str, actor: str = "evaluation_harness") -> dict:
        """Admit an analytical template whose SQL the evaluation authority has already verified against its own reference (it executed both and compared them). Same gates as any
        candidate (static checks with the specification, no open material finding) and the same authority requirement; the experience is private to `c.principal`."""
        _require_authority()
        findings = c._static(sql, spec)
        bad = [f"{f.code}: {f.detail[:80]}" for f in findings if f.severity == "defect" or f.code in MATERIAL_ADVISORIES]
        if bad:
            self.events.append({"kind": "seed_refused", "why": bad[:4]})
            return {"state": "REFUSED", "failed": bad}
        rt = request_text(spec)
        out = X.collect(principal=c.principal, session_id=c.session.session_id, request=rt, canon=canon_spec(spec), plan={"spec": spec, "semantics": {"status": "COMPLETE", "missing": []}, "limitations": []},
                        sql=sql, evidence=[{"level": "EXECUTED", "source": "evaluation_authority_run"}, {"level": "STRUCTURALLY_CHECKED", "source": "static_schema_relationship_checks_and_gateway_dry_run"}],
                        fields={"features": [f["name"] for f in spec.get("features") or []], "tables": spec.get("tables", []), "seed": True}, exact_key=_ek(c, spec), family_key=family(spec),
                        template=XP.derive(rt, sql, self._negatives_fn(c)), artifact_ref=None, record_ref="seed", turns=0, schema_sha=revision(c), search_text=rt + " " + str(spec.get("title", "")))
        res = X.attach_evidence(out["id"], "BENCHMARK_VERIFIED", "independent_required_output", {"method": method, "reference_sha256": reference_sha256, "result_sha256": result_sha256, "principal": c.principal},
                                actor=actor, current_schema_sha=revision(c))
        self.events.append({"kind": "seeded", "id": out["id"], "state": res["state"], "failed": res.get("failed", [])})
        return res

    def _in_domain(self, c, tpl: dict, vals: dict) -> bool:
        """Typed numbers and dates are in their domain by construction; a category value must exist among the stored values of its column."""
        samples = getattr(c.engine, "samples", {}) or {}
        for p in tpl["params"]:
            if p.get("kind") == "string":
                t, _, col = (p.get("column") or "").rpartition(".")
                if str(vals[p["name"]][0]) not in set((samples.get(t) or {}).get(col, [])):
                    return False
        return True


def _require_authority() -> None:
    if os.environ.get("QA_EVAL_HARNESS") != "1":
        raise X.XRepoError("independent verification can only be attached by the offline evaluation authority")


def _num_type(t: str) -> bool:
    return t.split("(")[0].strip().lower() in ("smallint", "int", "integer", "bigint", "numeric", "decimal", "real", "double precision", "float")


def _ek(c, spec: dict) -> str:
    return hashlib.sha256("|".join([c.principal, canon_spec(spec), revision(c)]).encode()).hexdigest()[:24]


def _tables(sql: str) -> set:
    import sqlglot
    from sqlglot import expressions as exp
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except Exception:  # noqa: BLE001
        return set()
    ctes = {x.alias_or_name.lower() for x in tree.find_all(exp.CTE)}
    return {f"{t.db}.{t.name}" for t in tree.find_all(exp.Table) if t.db or t.name.lower() not in ctes}
