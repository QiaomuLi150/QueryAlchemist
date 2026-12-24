# Engineering articles

Four articles, each answering one technical question about QueryAlchemist. Read them in this order; every number in them is traced to a shipped receipt in [EVIDENCE_TRACE.md](EVIDENCE_TRACE.md).

<table>
<tr>
<td width="50%"><a href="01_inside_queryalchemist.md"><img src="figures/covers/article1_card_1200x627.png" alt="Part 1: Beyond Text-to-SQL: Building a Conversational AI Data Consultant"></a></td>
<td width="50%"><a href="02_scaling_the_data_plane.md"><img src="figures/covers/article2_card_1200x627.png" alt="Part 2: Scaling Governed Analytics to Ten Million Records"></a></td>
</tr>
<tr>
<td width="50%"><a href="03_high_concurrency_llm_analytics.md"><img src="figures/covers/article3_card_1200x627.png" alt="Part 3: Scaling an LLM Analytics System: From Serving Throughput to Correct Dataset Delivery"></a></td>
<td width="50%"><a href="04_versioned_intent_contracts.md"><img src="figures/covers/article4_card_1200x627.png" alt="Part 4: When Verified SQL Is Still Wrong: Engineering Versioned Intent Contracts"></a></td>
</tr>
</table>

| # | article | the question it answers | read |
|---|---|---|---|
| 1 | [Beyond Text-to-SQL: Building a Conversational AI Data Consultant](01_inside_queryalchemist.md) | What a governed, analyst-in-the-loop pipeline adds to a language model that writes SQL, and what a paired evaluation says it did and did not deliver. | 17 min |
| 2 | [Scaling Governed Analytics to Ten Million Records](02_scaling_the_data_plane.md) | What the governed path from a compiled statement to a delivered file costs as source data and delivered data grow, against running the same statement directly. | 13 min |
| 3 | [Scaling an LLM Analytics System: From Serving Throughput to Correct Dataset Delivery](03_high_concurrency_llm_analytics.md) | Three layers of "throughput", three different denominators, and the one number a data scientist cares about. | 14 min |
| 4 | [When Verified SQL Is Still Wrong: Engineering Versioned Intent Contracts](04_versioned_intent_contracts.md) | A recorded failure, five layers of correctness, and what a contract between interpretation and execution can and cannot check. | 16 min |

## Supporting files

| file or folder | what it holds |
|---|---|
| [EVIDENCE_TRACE.md](EVIDENCE_TRACE.md), [EVIDENCE_TRACE_VALUES.csv](EVIDENCE_TRACE_VALUES.csv) | Every claim and number in the articles with its evidence class and source; `python evaluation/tools/check_article_trace.py` checks them |
| [FIGURES.md](FIGURES.md) | What each figure asks, under what conditions and over what range |
| [EDITORIAL_WORKFLOW.md](EDITORIAL_WORKFLOW.md) | How the articles are maintained and checked |
| `figures/` | The pictures of each article (`article1` to `article4`) and title cards (`covers`, used above) |
| [receipts/](receipts/README.md) | The capture that Article 1 quotes |
| [first_edition/](first_edition/README.md) | The generated first edition, kept with its generator (historical) |
