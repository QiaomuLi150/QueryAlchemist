# ADR-0009: Release as an analyst-assisted research prototype; make no autonomous claim

Status: accepted (retrospective record; the decision was taken during development, the evidence is as cited).

## Context
The original autonomous advancement gate failed (B3: 7/12 original-intent successes with two incorrect publications; required at least 8 and zero). The independent M26-F assessment recommended assisted use only.

## Decision
Present the system as a reproducible, analyst-assisted prototype. Freeze LIVE dispatch. Count an executed-but-wrong dataset as a failure. State what is and is not measured: no real-model accuracy for the M26-F mechanism, no human-productivity data, no production-security claim.

## Alternatives considered
- *Continue remediating*: each round fixed the cases measured and exposed new ones; the independent reviewers' disposition was to end the sequence.
- *Claim the best variant's score*: not supported (no statistical superiority; every successive contrast p = 1.0, every pairwise p >= 0.625).

## Evidence and consequences
The artifact's value is the architecture, the failure analysis and the evaluation practice, with a demonstration that is honest about its limits.

## Costs and limits
Remaining limitations are listed in LIMITATIONS.md and SECURITY.md.

## Where to look
`docs/evidence/independent/m26f_OWNER_DECISION.md` (summarized in EVALUATION_REPORT.md); `docs/evidence/paired_live/REPORT.md`.
