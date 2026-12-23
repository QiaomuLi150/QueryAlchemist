# ADR-0006: Separate what code can establish from what a model judges; no automatic semantic repair loop

Status: accepted (retrospective record; the decision was taken during development, the evidence is as cited).

## Context
A requirement checker that is also a model both blocks and misses. Across the matched LIVE ablation it produced false blocks of correct definitions and false acceptances of wrong ones; repeated automatic repair multiplied calls without a demonstrated gain.

## Decision
The checker's findings are split: **established by code** (blocks the build) versus **the model's own judgement** (shown as "please confirm", never blocking). The checker no longer corrects the plan automatically; the analyst asks for one fix or edits the plan directly.

## Alternatives considered
- *Compute-matched self-correction*: doubling compute added nothing (7 net corrections at 1 round and at 2 rounds).
- *Typed binds from the checker*: in Phase E they changed no definition and only raised false objections (n=4, diagnostic).
- *Intent-aware repair* (M21): met its development rule, did not replicate on a fresh workload (36 vs 37), not retained.

## Evidence and consequences
Fewer silent rewrites; failures are attributable to a stage. Some correct plans are still held (one false hold in the independent M26-F set).

## Costs and limits
Coverage versus correctness: a held plan costs the analyst a decision; an accepted wrong plan costs a wrong dataset.

## Where to look
`docs/EVALUATION.md` (M21); `docs/m22_4/PHASE_E_REPORT.md`; paired report.
