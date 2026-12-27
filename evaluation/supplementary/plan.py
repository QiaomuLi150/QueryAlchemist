"""E16: how the configurations meet the independent population, and what actually has to be run live.

The independent evaluator builds 100 cases in five categories. They are one shared population for E11 to E15, not a Cartesian product: each configuration is applicable to some categories, some arms are
*derived* from another arm's receipts by deterministic replay (no model call), and A4 is redundant with A3 on a request that no verified template can serve.

    extraction     40   a fully specified dataset or query request, single opening message
    partial        20   a partially specified modelling objective that needs a multi-turn consultation
    exploratory    10   an exploratory consultation without a fixed SQL outcome
    relationship   20   requests whose answer depends on relationships, bridge tables or parallel keys
    recurring      10   computations a verified template may serve, with variations

Status codes in the matrix:
    live       the arm is run on the case with a model
    derived    the arm's outcome is obtained by replaying another arm's proposals (replay.py); a live run is optional and only checks the derivation (the model is not exactly repeatable)
    offline    no model call: retrieval, graph, matcher or checker evaluated deterministically against the evaluator's own references
    probe      live only when the reuse probe says a verified template could serve some turn of the case; otherwise the arm is identical to its predecessor and is not repeated
    alias      the same code path and receipts as another entry (C3 is A3, C4 is A4)
    n/a        not meaningful for the category, with the reason in `REASONS`
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .protocols import CATEGORIES, CaseInput

MATRIX = {
    # E11: incremental architecture
    "A0": {"extraction": "derived", "partial": "n/a", "exploratory": "n/a", "relationship": "derived", "recurring": "derived"},
    "A1": {"extraction": "live", "partial": "n/a", "exploratory": "n/a", "relationship": "live", "recurring": "live"},
    "A2": {"extraction": "derived", "partial": "n/a", "exploratory": "n/a", "relationship": "derived", "recurring": "derived"},
    "A3": {"extraction": "live", "partial": "live", "exploratory": "live", "relationship": "live", "recurring": "live"},
    "A4": {"extraction": "probe", "partial": "probe", "exploratory": "probe", "relationship": "probe", "recurring": "live"},
    # E12: retrieval (offline, against the evaluator's references; the opening message of each case)
    "R0": {c: "offline" for c in CATEGORIES} | {"recurring": "offline"},
    "R1": {c: "offline" for c in CATEGORIES},
    "R2": {c: "offline" for c in CATEGORIES},
    "R3": {c: "offline" for c in CATEGORIES},
    "R4": {c: "offline" for c in CATEGORIES},
    # E13: graph services
    "G0": {"extraction": "offline", "partial": "offline", "exploratory": "offline", "relationship": "offline", "recurring": "n/a"},
    "G1": {"extraction": "offline", "partial": "offline", "exploratory": "offline", "relationship": "offline", "recurring": "n/a"},
    "G2": {"extraction": "offline", "partial": "offline", "exploratory": "offline", "relationship": "offline", "recurring": "n/a"},
    "G3": {"extraction": "offline", "partial": "offline", "exploratory": "offline", "relationship": "offline", "recurring": "n/a"},      # optional historical reference (unconditional expansion), not requested
    "V0-V4": {"extraction": "derived", "partial": "n/a", "exploratory": "n/a", "relationship": "derived", "recurring": "derived"},
    # E14: reuse
    "reuse-replay": {"extraction": "probe", "partial": "n/a", "exploratory": "n/a", "relationship": "n/a", "recurring": "offline"},
    # E15: consultation and state
    "C0": {"extraction": "n/a", "partial": "live", "exploratory": "live", "relationship": "n/a", "recurring": "n/a"},
    "C1": {"extraction": "n/a", "partial": "live", "exploratory": "live", "relationship": "n/a", "recurring": "n/a"},
    "C2": {"extraction": "n/a", "partial": "live", "exploratory": "live", "relationship": "n/a", "recurring": "n/a"},
    "C3": {c: ("alias" if c in ("partial", "exploratory") else "n/a") for c in CATEGORIES},
    "C4": {c: ("alias" if c in ("partial", "exploratory") else "n/a") for c in CATEGORIES},
    "state-replay": {c: "offline" for c in CATEGORIES},
}

REASONS = {
    "A0/A1/A2 on partial and exploratory": "they are single-shot SQL systems: they have no way to ask, recommend or profile, so a multi-turn consultation case is outside what they are for (the consultation comparators C0 to C2 cover it)",
    "A1 is the live arm; A0 and A2 are derived": "A0's one call has A1's first prompt, and A2 differs from A1 only in what it does with a statement that still has a defect: one live A1 attempt supplies the matched proposals of all three",
    "A4 is a probe arm": "A4 differs from A3 only by verified executable reuse, which runs a matcher on the analyst's own words and makes no model call: where no template can match, A4 and A3 are the same run",
    "C3 and C4": "C3 is A3 and C4 is A4: the same controller, the same receipts",
    "state-replay": "scripted model, deterministic, independent of the population",
    "E12 and E13 offline": "ranking, retrieval packs, graph discovery and the checker are evaluated without a model against the evaluator's own gold tables, relationships and statements",
}


def matrix_markdown() -> str:
    cols = list(CATEGORIES)
    rows = ["| configuration | " + " | ".join(cols) + " |", "| --- |" + " --- |" * len(cols)]
    for k, v in MATRIX.items():
        rows.append(f"| {k} | " + " | ".join(v[c] for c in cols) + " |")
    return "\n".join(rows)


@dataclass
class PlanItem:
    case_id: str
    arm: str
    attempt_idx: int
    status: str                 # live | derived | offline
    reason: str = ""


def plan_runs(cases: list[CaseInput], *, repeats: int = 1, include_derived_checks: bool = False, reuse_applicable: dict | None = None) -> list[PlanItem]:
    """The live runs (and the derived and offline evaluations) the population requires. `reuse_applicable`: {case_id: bool}, from `ReuseProbe` run by the evaluator on its own case texts;
    a case with no entry is treated as not applicable (A4 then equals A3 and is not scheduled), except in the `recurring` category where A4 is always run."""
    reuse_applicable = reuse_applicable or {}
    out: list[PlanItem] = []
    for c in cases:
        for arm in ("A0", "A1", "A2", "A3", "A4"):
            st = MATRIX[arm][c.category]
            if st == "n/a":
                continue
            if st == "probe":
                if not reuse_applicable.get(c.case_id, c.meta.get("reuse_applicable", False)):
                    out.append(PlanItem(c.case_id, arm, 0, "skipped", "no verified template can serve any turn: identical to A3"))
                    continue
                st = "live"
            if st == "derived" and include_derived_checks:
                st = "live"
            for k in range(repeats if st == "live" else 1):
                out.append(PlanItem(c.case_id, arm, k, st))
        for arm in ("C0", "C1", "C2"):
            if MATRIX[arm][c.category] == "live":
                out += [PlanItem(c.case_id, arm, k, "live") for k in range(repeats)]
    return out


def requests_upper_bound(items: list[PlanItem], cases: list[CaseInput], turns_by_category: dict | None = None, max_calls: int = 4) -> dict:
    """An upper bound on model requests: a typed or conversational turn may use up to `max_calls` requests (the published limit) and a multi-turn attempt as many turns as its category usually
    needs; A0 uses one request and A1 and A2 at most two. A planning figure for the cap, not a prediction: the cap itself is the independent evaluator's."""
    turns = {"extraction": 1, "relationship": 1, "recurring": 1, "partial": 4, "exploratory": 3} | (turns_by_category or {})
    cat = {c.case_id: c.category for c in cases}
    single = {"A0": 1, "A1": 2, "A2": 2}
    by_arm: dict = {}
    for it in items:
        if it.status != "live":
            continue
        per = single.get(it.arm, max_calls * turns.get(cat.get(it.case_id, "extraction"), 1))
        by_arm[it.arm] = by_arm.get(it.arm, 0) + per
    total = sum(by_arm.values())
    return {"by_arm": by_arm, "total": total, "suggested_cap": int(math.ceil(total * 1.1)), "note": "upper bound from the published per-turn limits; the independent evaluator sets the real cap"}
