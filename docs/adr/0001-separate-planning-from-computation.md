# ADR-0001: Separate analytical planning from computation

Status: accepted (retrospective record; the decision was taken during development, the evidence is as cited).

## Context
A language model that both decides what to compute and writes the SQL gives no way to tell, from the output, whether a failure is a wrong *definition* or a wrong *implementation*, and gives the analyst nothing structured to correct.

## Decision
The model proposes a **typed definition** (grain, population, per-column sources, aggregation, filters, window). Deterministic **reviewed operators** (`nl2sql/consultant/compile.py`) compile the confirmed definition to SQL. Model-written SQL stays available as an experimental, approval-gated path.

## Alternatives considered
- *Model writes definition and SQL together* (the governed engine's original design): correct on easy tasks, but a defect is not located, and in the Phase E consultations the model path withheld 4 of 4 results for structural reasons even where the numbers were right.
- *Operators only, no model*: cannot understand an open objective or propose options.
- *Retrieved example SQL* (a query repository, as in vendor products): needs expert curation and a corpus; out of scope for a one-schema prototype.

## Evidence and consequences
On four gold definitions both paths computed correct cells (4/4 each); operators used 0 model calls and 0.1-0.2 s against about 19 s and about 2,800 tokens per definition. This is a computation-stage comparison on *supplied* definitions, not an end-to-end speed-up. Operators faithfully compute omissions: the definition can still be wrong.

## Costs and limits
Plans outside the operators' shape fall to the experimental path or are withheld; coverage is limited to the operator families. The plan schema must stay stable because approvals, the editor and the compiler all depend on it.

## Where to look
EVALUATION_REPORT.md section 5.2 (Phase E E2/E3); `docs/m22_4/PHASE_E_REPORT.md`.
