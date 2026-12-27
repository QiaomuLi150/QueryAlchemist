"""Exposed development workloads for setting parameters and checking the harnesses. Nothing here touches the independent evaluator's population.

    Dataset A   10,000 questions with gold SQL on the original database. Exposed development material (used throughout the earlier systems); the questions often NAME their tables, so the masked
                form (table names removed) is the harder and more realistic one, and unmasked numbers must not be read as an ability to find tables from an analytical request.
    Datasets B and C   realistic partial-modelling and exploratory scenarios. ONLY the development split is read, and only the initial message, the verified tables and the required relationships.
                Validation and final-test scenarios are never opened.

Parsing is the existing diagnostics tool's (`evaluation/tools/retrieval_diagnostics.py`), reused rather than rewritten.
"""
from __future__ import annotations

import json
from pathlib import Path

from evaluation.tools.retrieval_diagnostics import gold_requirements, mask_table_names

from .retrieval import RetrievalCase

GOLD_FILE = "synthetic_credit_nl2sql_gold_10000.json"
SCENARIO_FILES = ("queryalchemist_partial_modeling_400.json", "queryalchemist_exploratory_consultation_300.json")


def dataset_a(assets: Path, ids: set, n: int = 300, mask: bool = True, with_columns: bool = True) -> list[RetrievalCase]:
    """A deterministic stride sample of Dataset A (every k-th question), masked or not, with gold tables and (optionally) gold columns parsed from the canonical SQL."""
    gold = json.loads((Path(assets) / GOLD_FILE).read_text())["examples"]
    stride = max(1, len(gold) // n)
    out = []
    for i, g in enumerate(gold[::stride][:n]):
        req = gold_requirements(g["sql"], ids)
        if not req["tables"]:
            continue
        q = mask_table_names(g["question"], ids) if mask else g["question"]
        out.append(RetrievalCase.of(f"A{i * stride:05d}", q, req["tables"], req["columns"] if with_columns else (), stratum=f"A_{'masked' if mask else 'named'}", joins=req["joins"]))
    return out


def scenarios(assets: Path, limit: int | None = None) -> list[RetrievalCase]:
    """Datasets B and C, development split only: the initial user message and the tables the scenario verifiably requires."""
    out = []
    for name in SCENARIO_FILES:
        for sc in json.loads((Path(assets) / name).read_text())["scenarios"]:
            if sc["split"] != "development":
                continue
            ev = sc.get("verified_feasibility_evidence") or sc.get("gold_database_evidence") or {}
            req = set(ev.get("required_tables") or sc.get("verified_tables") or [])
            rels = [(r["from_table"], tuple(r["from_columns"]), r["to_table"], tuple(r["to_columns"])) for r in ev.get("required_relationships") or []]
            if req:
                out.append(RetrievalCase.of(sc["scenario_id"], sc["initial_user_message"], req, (), stratum=f"{sc['scenario_id'][0]}_scenario", joins=rels))
    return out[:limit] if limit else out


def relationships(assets: Path) -> dict:
    """{scenario_id: [(from_table, from_columns, to_table, to_columns)]} for the development scenarios (E13 path correctness)."""
    out = {}
    for name in SCENARIO_FILES:
        for sc in json.loads((Path(assets) / name).read_text())["scenarios"]:
            if sc["split"] != "development":
                continue
            ev = sc.get("verified_feasibility_evidence") or sc.get("gold_database_evidence") or {}
            out[sc["scenario_id"]] = [(r["from_table"], tuple(r["from_columns"]), r["to_table"], tuple(r["to_columns"])) for r in ev.get("required_relationships") or []]
    return out
