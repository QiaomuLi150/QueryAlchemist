# ADR-0003: Verification scope comes from the confirmed plan, never from SQL text

Status: accepted (retrospective record; the decision was taken during development, the evidence is as cited).

## Context
Verification reads (population counts, reference recomputation, timing) are auxiliary yet read the source. If they read more than the approval covers, verification becomes a disclosure channel for derived information.

## Decision
The gateway rewrites each verification statement into the **analytical scope of the confirmed plan** (`nl2sql/consultant/scope.py`): the approved population; for history relations the rows satisfying at least one confirmed condition; for linking parents only rows that link something in scope; refuse when scope cannot be stated. A direct source question gets no scope: the approved statement runs alone and is not verified.

## Alternatives considered
- *Infer scope from the approved SQL* (statement-derived scope): withdrawn after it failed on joins, relationship membership and PostgreSQL relation modifiers (`ONLY`, `TABLESAMPLE`).
- *Approximate scope with a coarse relation-level grant*: simple, but admits more than approved.

## Evidence and consequences
Tests pin *logical non-interference*: for a fixed plan, changing a record outside scope cannot change a check or diagnostic. A refused check is reported as *not established*, never as passed.

## Costs and limits
Does not address timing or other side channels. Some optional diagnostics are lost when scope cannot be stated.

## Where to look
`docs/m22_4r1/BOUNDARY.md`; `docs/m22_4r2/DECISION.md`.
