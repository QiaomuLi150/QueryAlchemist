# ADR-0005: Grounded intent contract inside the plan; typed resolution instead of regeneration

Status: accepted (retrospective record; the decision was taken during development, the evidence is as cited).

## Context
Heuristic output projection (M25) decided which columns to keep from the checker's *silence*. Independent controls showed it dropped requested fields (a field that was also a filter; an operand the user separately asked for). Regenerating a whole plan to fix one field also risks changing what was right.

## Decision
Record **why** each column is there in the plan (`basis`: requested or added, a quote verified against the user's actual words), with `output_scope`, `unmet`, `excluded`. Keep one delivery rule in code. Read temporal conditions from the user's words in a closed grammar and compare exactly. Let the analyst change a typed parameter (`resolve_output`, `set_period`) without a model call; any such change goes through the plan hash and makes earlier approvals stale.

## Alternatives considered
- *Extend the M25 heuristic*: more rules on the same silence signal; rejected after the independent projection controls.
- *A separate intent representation beside the plan* (Option C): a second source of truth to keep in sync; rejected as unnecessary restructuring.
- *Another automatic whole-plan repair loop*: explicitly out of scope; see ADR-0006.

## Evidence and consequences
Independent fresh controls (21): incorrect publications without correction 17 -> 7; correct final publications after supplied assistance 11 -> 16; ten typed decisions gave ten correct assisted results with zero extra model calls. Exposed temporal controls 4/10 -> 10/10.

## Costs and limits
Depends on the model declaring grounding truthfully (unmeasured: no LIVE inference). A genuine quote can ground the wrong field. Requested fields can disappear if both witnesses stay silent. Temporal reading is a closed grammar. The row key and outcome are always delivered. Prompt and schema grew; one planning call crosses the compact-catalogue budget.

## Where to look
`docs/m26f/`; `docs/evidence/independent/m26f_REPORT.md` (summarized in EVALUATION_REPORT.md section 5.7).
