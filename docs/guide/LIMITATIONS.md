# Known limitations

> [!NOTE]
> **Historical (v1.x).** This page describes the earlier seven-table consultant (`app/consultant_app.py`, `nl2sql/consultant/`) evaluated on a Home Credit-style synthetic sample. It is kept for the record and for reproducing v1.x results. The current system is described in [the system design](../SYSTEM_DESIGN.md).

A single list of what the system does not do and what the evidence does not show. Security-specific limits are in [SECURITY.md](SECURITY.md).

## Product limitations (observed in independent controls and LIVE runs)

| Limitation | Example | Counted as |
|---|---|---|
| **Incorrect initial semantic interpretation** | The model proposes a plan for the wrong question; nothing in the checks can tell | Incorrect publication if unnoticed |
| **A genuine quotation attached to the wrong field** | The user's real words "the income" ground a column whose source is the credit amount. All checks pass; 3,299 of 3,300 rows differ from the request | Incorrect publication (Journey C) |
| **A filter phrase treated as an output** | A phrase that establishes a population filter is delivered as a column | Incorrect publication |
| **Unreported omitted requirements** | A requested field absent from the plan and absent from the model's own declarations is not flagged; an incomplete dataset publishes | Incorrect publication |
| **Requested field mislabelled as the model's own addition**, with the checker silent | The contract drops the column (M25's heuristic kept it) | Incorrect publication; one typed decision restores it |
| **Temporal expressions outside the closed grammar** | Signed-offset phrasing; two disjoint intervals on one field; no parser opinion, so a wrong plan can publish | Incorrect publication |
| **False blocks** | A correct definition whose quote is a truthful paraphrase is held; a superseded interval can keep blocking after an explicit replacement | False block |
| **Internal-key and output-projection limits** | The row key and the outcome are always delivered, because verification joins on them | Documented limit |
| **Operator coverage** | Plans outside the reviewed operators' shapes fall to the experimental path or are withheld; formulas over two relations are not covered | Withheld |
| **Unsupported analyses** | Forecasting, trends, survival (no calendar dates); churn, fraud, profit/loss (no such outcome) | Correct refusal |
| **A summary table cannot answer questions about individuals** | | |
| **Validation does not re-derive aggregates independently** beyond the supported measures | | |

## Evidence limitations

- **No statistical superiority** among B0-B3 (12 tasks per arm; every successive paired contrast p = 1.0; B0 vs B3 is 3 wins to 1 loss, p = 0.625; all six pairwise contrasts have p >= 0.625).
- **The M26-F benefit on first proposals is a hypothesis:** it requires truthful grounding declarations from a real model; no LIVE inference tested it.
- **Human review burden and productivity are unmeasured.** Typed decisions are counted as actions, not time. Scripted interventions are not users.
- The 22 exposed reviewer controls are regression evidence only; they can no longer measure generalization.
- Synthetic fixtures, one model, one dataset family, one developer; single generation per cell.
- The blind workloads of the earlier SQL-engine evaluation are not distributed.
- The fresh blind workload in the engine era was easier than designed (direct generation 37 of 40), compressing every difference.

## Operating limitations

- Single process; in-memory approvals; no horizontal scaling or load test.
- Tested on CPython 3.12.3, Linux x86_64 only.
- Demonstrations that use a scripted model are not evidence about any real model.
- One planning call crosses the compact-catalogue prompt budget in the M26-F build (6 of 31 to 7 of 31 compact calls in the scripted wire comparison); its effect on model quality is unmeasured.

## Claims that must not be made

- That the system is autonomously correct, or "solves" NL2SQL.
- That any variant is statistically better than another.
- That the system is secure for production, multi-tenant or regulated use.
- That it improves analyst productivity or reduces review time.
- That the M26-F mechanism improves a real model's first-proposal accuracy.
- That a published dataset is correct because native verification passed.
