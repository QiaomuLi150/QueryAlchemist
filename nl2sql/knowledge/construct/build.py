"""Offline construction of the institutional knowledge pack (one command: `python scripts/build_knowledge.py`).

    corpus (exposed assets) -> source manifest -> structural analysis of all 10,000 reference statements -> execution of every reference on PostgreSQL -> patterns and representatives ->
    independent verification of executable candidates (four data conditions, parameter variants, discriminative controls) -> Type B recipes and Type C playbooks (construction splits only)
    -> pack + manifest (hash, entry digests) + compression report.

No model is called. The pack contains no hidden state, no scenario answer and no reference rows; an executable template carries digests of its verification, never the reference answers."""
from __future__ import annotations

import hashlib
import json
import re
import tempfile
import time
from pathlib import Path

from ...original_db import identity as ID
from ...original_db.loader import original_database
from ...qa.engine import Engine
from ...retrieval.context import ContextService
from ...retrieval.docs import CatalogDocs
from .. import KNOWLEDGE_SCHEMA_V
from ..repository import PACK_NAME, MANIFEST_NAME, docs_digest, entry_digest, table_digest
from . import corpus as C
from . import oracle as O
from . import recipes as R
from . import sqlstruct as S
from . import verify as V

REPO = Path(__file__).resolve().parents[3]
BUILDER_VERSION = "kb-1"


MAX_TEMPLATES_PER_PATTERN, MAX_TRIES_PER_PATTERN = 3, 10


def _verification_order(members: list, reps: list) -> list:
    """Candidates for verification: the selected representatives first, then the other members that add a business domain, then the rest (all in id order)."""
    seen = {r["domain"] for r in reps}
    rest = sorted((m for m in members if m not in reps), key=lambda r: (r["domain"] in seen, C.spread(r["id"])))
    return list(reps) + rest


def _humanise(s: str) -> str:
    return s.replace("_", " ")


def _question_form(rec: dict, cat_tables: dict) -> str:
    q = rec["question"]
    for t in rec["tables"]:
        phrase = t.split(".")[-1].replace("_", " ")
        q = re.sub(r"\b" + re.escape(phrase) + r"\b", "{table}", q, count=1)
    cols = sorted({c for t in rec["tables"] for c in cat_tables.get(t, [])}, key=len, reverse=True)
    for c in cols:
        p = c.replace("_", " ")
        if len(p) > 5 and re.search(r"\b" + re.escape(p) + r"\b", q):
            q = re.sub(r"\b" + re.escape(p) + r"\b", "{column}", q, count=1)
    q = re.sub(r"(equal to |classified as |classified |set to |of )([A-Z0-9][^?]*?)(?= for | by | via | based| among| within|\?|$)", lambda m: m.group(1) + "{value}" if m.group(2)[:1].isupper() or m.group(2)[:1].isdigit() else m.group(0), q)
    q = re.sub(r"\d{4}-\d{2}-\d{2}", "{date}", q)
    q = re.sub(r"(?<![\w{])-?\d+(?:\.\d+)?(?![\w}])", "{number}", q)
    return q


def _invariants(f: S.Features) -> list[str]:
    s, out = f.shape, []
    if s["exists"]:
        out.append("The population is the rows of the anchor table; conditions on related tables are tested with EXISTS along declared foreign keys, so related rows never multiply the anchor rows.")
    if s["not_exists"]:
        out.append("Absence of a related row is tested with NOT EXISTS along a declared foreign key.")
    if s["joins_count"] and not s["exists"]:
        out.append("Tables are joined only along declared foreign keys" + ("; distinct entity keys are counted so that joined rows do not inflate the count." if s["distinct_count"] else "."))
    if s["distinct_count"]:
        out.append("Counts distinct entity keys, not joined rows.")
    if s["ratio"]:
        out.append("A ratio's denominator is protected with NULLIF(denominator, 0) and the numerator is cast so integer division cannot truncate." if s["nullif"] else "The statement computes a ratio: check the denominator for zero and integer division.")
    if f.windows:
        out.append(f"Uses window function(s) {', '.join(f.windows)}; ties are broken by a key so the result is deterministic.")
    if "date_trunc" in f.temporal:
        out.append("Time is bucketed into calendar months with DATE_TRUNC on a stated date column.")
    if "date_literal" in f.temporal:
        out.append("A date boundary is a stated literal, never the current date.")
    if f.aggregates:
        out.append("Aggregates: " + ", ".join(f.aggregates) + ".")
    if s["having"]:
        out.append("Groups are filtered after aggregation with HAVING.")
    if s["limit"]:
        out.append("A top-N list is ordered explicitly with a deterministic tie-break before LIMIT.")
    return out


def _param_kinds(f: S.Features) -> list[dict]:
    return [{"kind": lt["kind"], "compared": lt["op"], "role": {"string": "category value", "date": "date boundary", "bool": "flag", "int": "count or threshold", "number": "threshold"}.get(lt["kind"], lt["kind"])}
            for lt in f.literals if lt["op"] != "limit"][:4]


def _pattern_entry(pid: str, members: list, reps: list, cat_cols: dict) -> dict:
    r0 = reps[0]
    f0 = r0["f"]
    intent = r0["intent"]
    forms = list(dict.fromkeys(_question_form(r, cat_cols) for r in reps))[:3]
    sk = S.skeleton(r0["sql"])
    domains = sorted({m["domain"] for m in members})
    title = f"Computation pattern: {_humanise(intent)}"
    return {
        "id": f"KE-A-{pid[2:]}", "type": "A", "kind": "pattern", "family": intent, "domain": "", "pattern": pid, "title": title,
        "description": f"A recurring analytical computation ({_humanise(intent)}) seen in {len(members)} reference statements across {len(domains)} business domains. It shows the shape of a correct statement; it is a reference, not an executable template.",
        "concepts": R._words(intent, forms[0], " ".join(f0.aggregates), " ".join(f0.windows), " ".join(f0.temporal)),
        "applicability": [f"Question form: {x}" for x in forms],
        "exclusions": ["Table and column names in the skeleton are roles (T0, C0, ...), not identifiers: take real names only from the catalogue.", "Do not treat a structurally similar statement as semantically equivalent without checking the grain, population and measure."],
        "evidence": {"tables": [], "columns": [], "relationships": []},
        "body": {"skeleton": sk, "invariants": _invariants(f0), "parameter_kinds": _param_kinds(f0), "tables_involved": len(f0.tables),
                 "handling": {"null_or_denominator": bool(f0.shape["nullif"] or f0.shape["coalesce"]), "fanout": "exists" if f0.shape["exists"] or f0.shape["not_exists"] else ("distinct" if f0.shape["distinct_count"] else "single-grain")}},
        "provenance": {"representatives": [r["id"] for r in reps], "members": len(members), "domains": len(domains), "asset": "Dataset A (exposed; construction-covered)"},
        "trust": "reference", "executable": None}


def _template_entry(rec: dict, ver: dict, pid: str, ctx: ContextService, docs: CatalogDocs, fk: S.FkIndex) -> dict:
    f = rec["f"]
    meta = {t["table_id"]: t for t in ctx.tables}
    used_tables = [t for t in f.tables if t in ctx.scope.columns]
    cols = {t: sorted(set(f.columns.get(t, []))) for t in used_tables}                  # every table the statement reads, with the PHYSICAL columns it names (possibly none: COUNT(*))
    for t, cs in cols.items():                                                          # invariant: a recorded column is a column of the catalogue (an output alias recorded here made a template unusable)
        missing = [c for c in cs if c not in ctx.scope.columns[t]]
        if missing:
            raise RuntimeError(f"{rec['id']}: {t} lists non-catalogue column(s) {missing}: source-column resolution is wrong")
    keyed = {t: sorted(set(c) | set(meta[t].get("primary_key") or [])) for t, c in cols.items()}       # a table's key is always part of the version it was verified against
    sd = {t: table_digest(meta[t], c) for t, c in keyed.items()}
    dd = {t: docs_digest(docs.tables.get(t) or {}, c) for t, c in keyed.items()}
    ev_cols = []
    for t, cs in cols.items():
        types = {c["name"]: c.get("data_type", "") for c in meta[t]["columns"]}
        ev_cols += [{"table_id": t, "column_name": c, "data_type": types.get(c, "")} for c in cs]
    tpl = ver["evidence"].get("template")
    ev = ver["evidence"]
    q = rec["question"]
    return {
        "id": f"KE-A-{rec['id'][-5:]}", "type": "A", "kind": "template", "family": rec["intent"], "domain": rec["domain"], "pattern": pid,
        "title": f"Verified computation: {q[:110]}", "description": f"An independently verified executable statement for: {q}",
        "concepts": R._words(rec["intent"], q),
        "applicability": [f"The analyst asks exactly: {q}" + (" (or the same question with other values for its typed parameters)" if tpl else "")],
        "exclusions": ["Reused only when the wording matches as a whole and every parameter is in its verified domain.", "A new approval, current authorization and a fresh execution are always required."],
        "evidence": {"tables": sorted(cols), "columns": ev_cols, "relationships": R._relationships(sorted(cols), fk)},
        "body": {"invariants": _invariants(f), "parameter_kinds": _param_kinds(f)},
        "executable": {"request_kind": "question", "orig_request": q, "sql": rec["sql"].strip().rstrip(";"), "template": tpl, "tables": used_tables, "columns": cols, "key_columns": keyed, "schema_digests": sd, "docs_digests": dd,
                       "verification": {"accepted": True, "method": V.METHOD, "conditions": ev["conditions"], "parameters": {k: v for k, v in ev["parameters"].items() if k != "slots"} | {"slots": ev["parameters"]["slots"]},
                                        "controls": ev["controls"], "limits": ["Agreement was shown on four data conditions and the tested parameter values, not on every possible data state.",
                                                                              "Wording is matched literally: a paraphrase is not reused."]}},
        "provenance": {"question_id": rec["id"], "asset": "Dataset A (exposed; construction-covered)", "pattern": pid},
        "trust": "independently_verified"}


def build(out_dir: str | Path, assets_dir: str | None = None, *, holdout_families: tuple = (), max_verify: int | None = None, log=print) -> dict:
    t_start = time.time()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    assets = C.load_assets(assets_dir)
    if holdout_families:                                              # a development-qualification build never sees the held-out topics: not for recipes, and not for playbook statistics either
        held = {s["topic_id"] for s in assets["B"] + assets["C"] if s["scenario_family_id"] in holdout_families}
        assets["B"] = [s for s in assets["B"] if s["topic_id"] not in held]
        assets["C"] = [s for s in assets["C"] if s["topic_id"] not in held]
    manifest_src = C.source_manifest(assets, holdout_families)
    meta = json.loads((REPO / "nl2sql" / "original_db" / "data" / "catalog_metadata.json").read_text())
    fk = S.FkIndex(meta)
    cat_cols = {t["table_id"]: [c["name"] for c in t["columns"]] for t in meta["tables"]}
    log("analysing Dataset A ...")
    recs = C.analyse_corpus(assets["A"], fk)
    doc = json.loads(ID.SNAPSHOT.read_text())
    docs = CatalogDocs.from_metadata()
    with original_database() as db, tempfile.TemporaryDirectory() as wd:
        log(f"[{time.time() - t_start:.0f}s] executing all reference statements ...")
        val = C.validity(recs, db.reader_dsn)
        stats = C.groups(recs)
        reps = C.select_representatives(recs)
        engine = Engine(db.reader_dsn, lambda *a, **k: "", "R1", registry={"R1": lambda *a, **k: (_ for _ in ()).throw(RuntimeError("construction never uses the engine's arms"))})
        ctx = ContextService.from_engine(engine, docs=docs)
        log(f"[{time.time() - t_start:.0f}s] loading the four data conditions ...")
        lab = V.Lab(db, doc, wd)
        by_pid: dict = {}
        for r in recs:
            if r["f"].ok:
                by_pid.setdefault(C.pattern_id(r["pattern"]), []).append(r)
        entries, attempted, rejected = [], 0, []
        for pid, members in sorted(by_pid.items()):
            entries.append(_pattern_entry(pid, members, reps[pid], cat_cols))
        supported = set(O.supported_intents())
        log(f"[{time.time() - t_start:.0f}s] verifying executable candidates ...")
        for pid, picks in sorted(reps.items()):
            if picks[0]["intent"] not in supported:
                continue
            done, tried, anchors = 0, 0, set()
            for rec in _verification_order(by_pid[pid], picks):
                if done >= MAX_TEMPLATES_PER_PATTERN or tried >= MAX_TRIES_PER_PATTERN or (max_verify is not None and attempted >= max_verify):
                    break
                if rec["f"].shape["anchor_table"] in anchors:
                    continue                                         # one accepted template per anchor table: coverage, not repetition
                attempted += 1
                tried += 1
                if rec["f"].unresolved:                                  # an identifier that is neither a physical column, an alias nor a derived column is never dropped silently
                    rejected.append({"id": rec["id"], "intent": rec["intent"], "reasons": ["unresolved identifiers: " + "; ".join(f"{u['name']} ({u['reason']})" for u in rec["f"].unresolved[:3])]})
                    continue
                ver = V.verify_template(lab, rec, allows_negative=None)
                if ver["accepted"]:
                    entries.append(_template_entry(rec, ver, pid, ctx, docs, fk))
                    done += 1
                    anchors.add(rec["f"].shape["anchor_table"])
                else:
                    rejected.append({"id": rec["id"], "intent": rec["intent"], "reasons": ver["reasons"][:3]})
        lab.close()
        catalog_fp = ctx.catalog_fp
    log("distilling recipes and playbooks ...")
    recipes = R.build_recipes(assets["B"], assets["C"], fk, meta, exclude_families=holdout_families)
    playbooks = R.build_playbooks(assets["B"], assets["C"])
    entries += recipes + playbooks
    for e in entries:
        e["schema_version"] = {"catalogue_source_sha256": ID.DB_SHA256, "construction_catalog_fingerprint": catalog_fp, "knowledge_schema": KNOWLEDGE_SCHEMA_V}
        e["semantics_version"] = hashlib.sha256(json.dumps({t: (d["introduction"], sorted(d["columns"].items())) for t, d in sorted(docs.tables.items())}, sort_keys=True, default=str).encode()).hexdigest()[:16]
        e["digest"] = entry_digest(e)
    pack = {"schema_version": KNOWLEDGE_SCHEMA_V, "builder": BUILDER_VERSION, "entries": entries}
    pack_p = out_dir / PACK_NAME
    pack_p.write_text(json.dumps(pack, sort_keys=True, indent=0, default=str))
    elapsed = round(time.time() - t_start, 1)
    kinds = {}
    for e in entries:
        kinds[f"{e['type']}/{e['kind']}"] = kinds.get(f"{e['type']}/{e['kind']}", 0) + 1
    execs = [e for e in entries if e.get("executable")]
    exec_sigs = {S.analyse(e["executable"]["sql"], fk).concrete_sig for e in execs}
    pat_with_exec = {e["pattern"] for e in execs}
    report = {
        "builder": BUILDER_VERSION, "elapsed_s": elapsed, "model_calls": 0,
        "corpus": {"dataset_a_cases": stats["cases"], "dataset_b_construction_scenarios": len(assets["B"]), "dataset_b_reserved_not_read": assets["B_reserved_count"],
                   "dataset_c_construction_scenarios": len(assets["C"]), "dataset_c_reserved_not_read": assets["C_reserved_count"]},
        "reference_statements": {"executed": val["executed"], "invalid": val["errors"], "empty_result": val["empty"], "invalid_ids": val["error_ids"][:20]},
        "structure": {k: v for k, v in stats.items() if k != "patterns"},
        "selection": {"patterns": len(by_pid), "representatives": sum(len(v) for v in reps.values()), "rule": "per pattern up to 3 instances, each adding a business domain or anchor table not yet represented"},
        "retained": {"entries": len(entries), "by_type_kind": kinds, "index_bytes": pack_p.stat().st_size},
        "executable": {"attempted": attempted, "accepted": len(execs), "rejected": len(rejected), "parameterised": sum(1 for e in execs if e["executable"]["template"]),
                       "exact_only": sum(1 for e in execs if not e["executable"]["template"]), "rejection_reasons": _tally(r["reasons"][0] for r in rejected if r["reasons"])},
        "coverage": {"cases_in_patterns_with_a_reference_entry": sum(len(v) for v in by_pid.values()), "patterns_with_executable_template": len(pat_with_exec),
                     "patterns_without_executable_template": sorted(set(by_pid) - pat_with_exec),
                     "cases_equal_to_an_accepted_template_by_concrete_signature": sum(1 for r in recs if r["f"].ok and r["f"].concrete_sig in exec_sigs),
                     "note": "Coverage counts structural membership in the construction corpus. It is not semantic equivalence: a pattern entry says the shape recurs, a template says one statement was independently verified."},
        "rejected_examples": rejected[:15], "holdout_families": sorted(holdout_families),
    }
    manifest = {"schema_version": KNOWLEDGE_SCHEMA_V, "builder": BUILDER_VERSION, "pack_sha256": hashlib.sha256(pack_p.read_bytes()).hexdigest(), "entry_count": len(entries), "kinds": kinds,
                "source_manifest": manifest_src, "catalogue_source_sha256": ID.DB_SHA256, "construction_catalog_fingerprint": catalog_fp, "model_calls": 0,
                "trust_policy": "executable entries only with independent verification evidence; references never executable; online application read-only"}
    (out_dir / "CORPUS_REPORT.json").write_text(json.dumps(report, indent=1, default=str))
    (out_dir / MANIFEST_NAME).write_text(json.dumps(manifest, indent=1, default=str))
    log(json.dumps({"entries": len(entries), "kinds": kinds, "executable": report["executable"]}, default=str))
    return {"report": report, "manifest": manifest}


def _tally(it) -> dict:
    out: dict = {}
    for x in it:
        k = re.sub(r"\d+", "#", x)[:90]
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))
