# ADR-0008: Use schema-constrained output for validity; do not claim it improves correctness

Status: accepted (retrospective record; the decision was taken during development, the evidence is as cited).

## Context
Constrained decoding guarantees the reply parses against a schema. It does not make the content true.

## Decision
Model replies are typed JSON with catalogue-bound identifiers and explicit periods. The constrained-output path is kept because it prevents parse failures; the project does not claim an accuracy effect.

## Alternatives considered
- *Free-form output with repair retries*: more parse failures (8 of 40 unconstrained versus 0 of 40 guided in an earlier consultant prototype's pilot; token use and latency equal).
- *Treat constraints as the fix for semantic errors*: contradicted by the paired ablation: the arm that added identifier constraints and a period representation (B2) scored 6/12, the same as the preceding arm, and gained one task while losing another.

## Evidence and consequences
Every variant in the paired run still failed projection and boundary semantics despite valid structured output. The M26-F schema additions were checked to compile under the served grammar backend (18 of 18 probes, CPU compile only, no inference).

## Costs and limits
A grammar-compile check is not an accuracy measurement.

## Where to look
`docs/evidence/paired_live/REPORT.md`; `docs/m26f/` (structured-output probes). The earlier-prototype pilot is a private development record, not in this repository.
