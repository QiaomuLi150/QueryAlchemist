"""The construction corpus: source manifest, structural analysis of Dataset A, grouping and representative selection, and the compression report.

Isolation rules (owner, 2026-12-26): construction may read the exposed original assets only. Dataset A (10,000 questions with reference SQL) is exposed material: every case and family in it is
CONSTRUCTION-COVERED, never unseen. Datasets B and C carry their reserved goals and answers in the same files, so they are read here ONLY for the scenarios the frozen split manifest assigns
to `development` and `validation`; the `final_test` scenarios are not read by any construction step (the code reads the split manifest first and drops them before touching their bodies). The
sealed independent-review assets (stage-3 consultation, E2/E3/E4 fresh sets) are not inputs and are not referenced anywhere. Hidden user states and simulator rules are never copied into the
knowledge: only topic-level, schema-grounded statements are retained, with scenario ids kept as provenance."""
from __future__ import annotations

import collections
import hashlib
import json
import re
from pathlib import Path

from ...original_db import identity as ID
from . import sqlstruct as S

A_FILE, B_FILE, C_FILE, M_FILE = ("synthetic_credit_nl2sql_gold_10000.json", "queryalchemist_partial_modeling_400.json", "queryalchemist_exploratory_consultation_300.json",
                                  "queryalchemist_eval_split_manifest.json")
CONSTRUCTION_SPLITS = ("development", "validation")
RESERVED_SPLIT = "final_test"
EXPOSURE_NOTE = {"A": "exposed development material (all 10,000 cases are construction-covered)",
                 "B": "scenario bodies of development and validation are construction-covered; final_test scenarios are reserved and not read",
                 "C": "scenario bodies of development and validation are construction-covered; final_test scenarios are reserved and not read"}


def load_assets(directory: str | Path | None = None) -> dict:
    """Read the four evaluation files from `directory` (QA_ORIGINAL_ASSETS_DIR), verify their hashes, and return A in full and B/C restricted to the construction splits."""
    d = Path(directory) if directory else ID.assets_dir()
    if d is None:
        raise RuntimeError("QA_ORIGINAL_ASSETS_DIR is not set: the construction corpus is not available")
    shas = {}
    for name in (A_FILE, B_FILE, C_FILE, M_FILE):
        shas[name] = ID.sha256_file(d / name)
        if shas[name] != ID.ASSET_SHA256[name]:
            raise ValueError(f"{name}: hash {shas[name][:12]} is not the registered asset")
    man = json.loads((d / M_FILE).read_text())
    keep = {ds: {s: set(ids) for s, ids in sp.items() if s in CONSTRUCTION_SPLITS} for ds, sp in man["splits"].items()}
    out = {"dir": str(d), "sha256": shas, "split_manifest": man}
    a = json.loads((d / A_FILE).read_text())
    out["A"] = a["examples"]
    for key, fn in (("B", B_FILE), ("C", C_FILE)):
        doc = json.loads((d / fn).read_text())
        allowed = set().union(*keep[key].values())
        out[key] = [s for s in doc["scenarios"] if s["scenario_id"] in allowed]
        out[key + "_reserved_count"] = sum(1 for s in doc["scenarios"] if s["scenario_id"] not in allowed)
        del doc                                                                 # the reserved bodies are dropped here and never inspected
        out[key + "_families_reserved"] = sorted({fam for fam, sp in man["family_assignments"][key].items() if sp == RESERVED_SPLIT})
    return out


def source_manifest(assets: dict, holdout_families: tuple = ()) -> dict:
    A, B, C = assets["A"], assets["B"], assets["C"]
    return {
        "inputs": [
            {"asset": A_FILE, "sha256": assets["sha256"][A_FILE], "role": "Dataset A: 10,000 analytical questions with reference SQL", "cases_read": len(A), "exposure": EXPOSURE_NOTE["A"],
             "ids": f"{A[0]['question_id']}..{A[-1]['question_id']}", "families": len({e['intent'] for e in A})},
            {"asset": B_FILE, "sha256": assets["sha256"][B_FILE], "role": "Dataset B: partially specified modelling consultations", "cases_read": len(B), "cases_reserved_not_read": assets["B_reserved_count"],
             "exposure": EXPOSURE_NOTE["B"], "families_read": len({s['scenario_family_id'] for s in B}), "topics_read": len({s['topic_id'] for s in B})},
            {"asset": C_FILE, "sha256": assets["sha256"][C_FILE], "role": "Dataset C: exploratory consultations", "cases_read": len(C), "cases_reserved_not_read": assets["C_reserved_count"],
             "exposure": EXPOSURE_NOTE["C"], "families_read": len({s['scenario_family_id'] for s in C}), "topics_read": len({s['topic_id'] for s in C})},
            {"asset": M_FILE, "sha256": assets["sha256"][M_FILE], "role": "frozen family-isolated split manifest (ids only)"},
            {"asset": "synthetic_credit_database_100_tables.json", "sha256": ID.DB_SHA256, "role": "original database metadata, declared PK/FK relationships and rows (rows used only by the offline verification oracle)"},
        ],
        "construction_splits": list(CONSTRUCTION_SPLITS), "reserved_split_not_read": RESERVED_SPLIT,
        "never_inputs": ["sealed evaluation assets held outside this repository (never opened, never referenced by an input path)", "private reference material outside the project"],
        "holdout_families_excluded_from_this_build": sorted(holdout_families),
        "scenario_ids": {"B": sorted(s["scenario_id"] for s in B), "C": sorted(s["scenario_id"] for s in C)},
        "dataset_a_question_ids_sha256": hashlib.sha256(",".join(e["question_id"] for e in A).encode()).hexdigest(),
        "classification": "every Dataset A case and every B/C scenario read above is construction-covered; B/C final_test scenarios and families are untouched (reserved)",
    }


# ------------------------------------------------------------------------------------------ analysis of Dataset A
def pattern_key(e: dict, f: S.Features) -> tuple:
    s = f.shape
    return (e["intent"], tuple(f.aggregates), tuple(f.windows), s["exists"] > 0, s["not_exists"] > 0, s["left_join"], s["having"], s["limit"], s["ctes"] > 0, tuple(f.temporal), s["ratio"],
            min(len(f.tables), 3), s["distinct_count"])


def pattern_id(k: tuple) -> str:
    return "P-" + k[0] + "-" + hashlib.sha256(json.dumps(k, default=str).encode()).hexdigest()[:6]


def analyse_corpus(A: list, fk: S.FkIndex) -> list:
    recs = []
    for e in A:
        f = S.analyse(e["sql"], fk)
        recs.append({"id": e["question_id"], "intent": e["intent"], "domain": e["business_domain"], "difficulty": e["difficulty"], "question": e["question"], "sql": e["sql"],
                     "tables": e["gold_table_candidates"], "f": f, "pattern": pattern_key(e, f) if f.ok else None})
    return recs


def validity(recs: list, dsn: str, limit_ms: int = 20000) -> dict:
    """Execute every reference statement read-only. Records ok / empty / error per case."""
    import psycopg
    out = {"executed": 0, "errors": 0, "empty": 0, "error_ids": [], "empty_ids": []}
    with psycopg.connect(dsn, options=f"-c default_transaction_read_only=on -c statement_timeout={limit_ms}") as con:
        for r in recs:
            try:
                rows = con.execute(r["sql"]).fetchall()
                out["executed"] += 1
                r["valid"], r["n_rows"] = True, len(rows)
                if not rows:
                    out["empty"] += 1
                    out["empty_ids"].append(r["id"])
            except Exception as e:  # noqa: BLE001
                con.rollback()
                r["valid"], r["n_rows"], r["error"] = False, 0, str(e)[:100]
                out["errors"] += 1
                out["error_ids"].append(r["id"])
    return out


def groups(recs: list) -> dict:
    ok = [r for r in recs if r["f"].ok]
    c_exact, c_conc, c_abs = (collections.Counter(r["f"].exact_sig for r in ok), collections.Counter(r["f"].concrete_sig for r in ok), collections.Counter(r["f"].abstract_sig for r in ok))
    pats = collections.defaultdict(list)
    for r in ok:
        pats[pattern_id(r["pattern"])].append(r)
    qmask = collections.Counter(re.sub(r"\d{4}-\d{2}-\d{2}|-?\d+(?:\.\d+)?", "#", r["question"]) for r in ok)
    return {
        "cases": len(recs), "parsed": len(ok), "unparsed": len(recs) - len(ok),
        "distinct_exact_signatures": len(c_exact), "exact_duplicate_groups": sum(1 for v in c_exact.values() if v > 1),
        "distinct_concrete_signatures": len(c_conc), "parameter_variant_groups": sum(1 for v in c_conc.values() if v > 1), "cases_in_parameter_variant_groups": sum(v for v in c_conc.values() if v > 1),
        "distinct_abstract_signatures": len(c_abs), "distinct_analytical_families_by_intent": len({r["intent"] for r in ok}), "distinct_patterns": len(pats),
        "distinct_masked_questions": len(qmask), "undeclared_join_cases": sum(1 for r in ok if r["f"].undeclared_joins),
        "cases_per_pattern": {"min": min(len(v) for v in pats.values()), "max": max(len(v) for v in pats.values()), "median": sorted(len(v) for v in pats.values())[len(pats) // 2]},
        "patterns": {p: len(v) for p, v in sorted(pats.items())},
    }


def spread(case_id: str) -> int:
    """A fixed pseudo-random order over case ids. Ties between equally useful candidates are broken by it, not by id order (which would favour the first business domains of the file)."""
    return int(hashlib.sha256(case_id.encode()).hexdigest()[:8], 16)


def select_representatives(recs: list, k_max: int = 3) -> dict:
    """Per pattern, a small set of representatives chosen for coverage: each pick adds a business domain not yet represented (then a new anchor table, then the lowest id). Deterministic."""
    pats = collections.defaultdict(list)
    for r in recs:
        if r["f"].ok and r.get("valid", True):
            pats[pattern_id(r["pattern"])].append(r)
    chosen = {}
    for pid, members in sorted(pats.items()):
        members = sorted(members, key=lambda r: r["id"])
        pick, doms, tabs = [], set(), set()
        while members and len(pick) < k_max:
            best = max(members, key=lambda r: ((r["domain"] not in doms), (r["f"].shape["anchor_table"] not in tabs), -spread(r["id"])))
            if pick and best["domain"] in doms and best["f"].shape["anchor_table"] in tabs:
                break
            pick.append(best)
            doms.add(best["domain"])
            tabs.add(best["f"].shape["anchor_table"])
            members.remove(best)
        chosen[pid] = pick
    return chosen
