# ADR-0007: Keep the full authorized schema (or the reviewed semantic layer) as context; do not adopt adaptive retrieval

Status: accepted (retrospective record; the decision was taken during development, the evidence is as cited).

## Context
Schema-linking and retrieval are the usual remedy for large schemas. Here the schemas fit the model's window.

## Decision
The planner sees the full authorized catalogue plus the reviewed semantic layer. Adaptive, hybrid and graph retrieval stay as flagged research code and are not defaults.

## Alternatives considered
- *BM25 + foreign-key graph expansion*: table recall rose from about 0.7 to about 0.95-0.97 offline, but end-to-end accuracy did not follow (100-table catalogue: full 13/30, flat BM25 13/30, expansion 12/30; about 20x fewer tokens at equal accuracy).
- *Adaptive context*: 87% fewer prompt tokens but 14 vs 19 correct on a 58-table blind workload; did not replicate the exposed-data gain.

## Evidence and consequences
Prompt budget is the real constraint: the full schema fits a 16,384-token window up to roughly 106-114 catalogue-style tables. The reviewed semantic layer carries the domain knowledge the schema lacks.

## Costs and limits
A much larger schema would need a retrieval stage the evidence has not validated.

## Where to look
`docs/EVALUATION.md` (Context; Track B).
