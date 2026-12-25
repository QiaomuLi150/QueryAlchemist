# Engineering articles

Four articles, each answering one technical question about QueryAlchemist. Each title and cover opens the article on the **[QueryAlchemist engineering blog](https://qiaomuli150.github.io/QueryAlchemist/)**; the markdown sources are the files in this folder. Read them in this order; every number in them is traced to a shipped receipt in [EVIDENCE_TRACE.md](EVIDENCE_TRACE.md).

<table>
<tr>
<td width="50%"><a href="https://qiaomuli150.github.io/QueryAlchemist/01-inside-queryalchemist.html"><img src="figures/covers/article1_card_1200x627.png" alt="Part 1: Beyond Text-to-SQL: Building a Conversational AI Data Consultant"></a></td>
<td width="50%"><a href="https://qiaomuli150.github.io/QueryAlchemist/02-scaling-the-data-plane.html"><img src="figures/covers/article2_card_1200x627.png" alt="Part 2: Scaling Governed Analytics to Ten Million Records"></a></td>
</tr>
<tr>
<td width="50%"><a href="https://qiaomuli150.github.io/QueryAlchemist/03-high-concurrency-llm-analytics.html"><img src="figures/covers/article3_card_1200x627.png" alt="Part 3: Scaling an LLM Analytics System: From Serving Throughput to Correct Dataset Delivery"></a></td>
<td width="50%"><a href="https://qiaomuli150.github.io/QueryAlchemist/04-versioned-intent-contracts.html"><img src="figures/covers/article4_card_1200x627.png" alt="Part 4: When Verified SQL Is Still Wrong: Engineering Versioned Intent Contracts"></a></td>
</tr>
</table>

| # | Article | The question it answers | Reading time |
|---|---|---|---|
| 1 | [Beyond Text-to-SQL: Building a Conversational AI Data Consultant](https://qiaomuli150.github.io/QueryAlchemist/01-inside-queryalchemist.html) | When does a governed, analyst-in-the-loop system justify its complexity over a model that writes SQL directly? Requirements, alternatives, two evaluations (E-P1 and 308 cases), and a quality-coverage-cost answer. | 26 min |
| 2 | [Scaling Governed Analytics to Ten Million Records](https://qiaomuli150.github.io/QueryAlchemist/02-scaling-the-data-plane.html) | How should engineers find and prioritize the bottlenecks of a governed analytical data path? Cost against source and delivered volume, and a priority list that separates measured, hypothesised and untested remedies. | 16 min |
| 3 | [Scaling an LLM Analytics System: From Serving Throughput to Correct Dataset Delivery](https://qiaomuli150.github.io/QueryAlchemist/03-high-concurrency-llm-analytics.html) | Why optimize useful completed work rather than token throughput? Three layers of throughput, the throughput-latency trade at each concurrency level, and what a deployment operating envelope would still need. | 19 min |
| 4 | [When Verified SQL Is Still Wrong: Engineering Versioned Intent Contracts](https://qiaomuli150.github.io/QueryAlchemist/04-versioned-intent-contracts.html) | How can an authorized, structured, computationally verified workflow still produce the wrong result? A recorded failure, a hierarchy of five correctness questions, and what a versioned contract can and cannot check. | 19 min |

## Supporting files

| File or folder | What it holds |
|---|---|
| [EVIDENCE_TRACE.md](EVIDENCE_TRACE.md), [EVIDENCE_TRACE_VALUES.csv](EVIDENCE_TRACE_VALUES.csv) | Every claim and number in the articles with its evidence class and source; `python evaluation/tools/check_article_trace.py` checks them |
| [FIGURES.md](FIGURES.md) | What each figure asks, under what conditions and over what range |
| [EDITORIAL_WORKFLOW.md](EDITORIAL_WORKFLOW.md) | How the articles are maintained and checked |
| `figures/` | The pictures of each article (`article1` to `article4`) and title cards (`covers`, used above and at the end of each article; drawn by `evaluation/tools/make_covers.py`) |
| [receipts/](receipts/README.md) | The capture that Article 1 quotes |
| [first_edition/](first_edition/README.md) | The generated first edition, kept with its generator (historical) |
