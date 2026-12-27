# Engineering articles

Four articles, each answering one technical question about QueryAlchemist. Each title and cover opens the article on the **[QueryAlchemist engineering blog](https://qiaomuli150.github.io/QueryAlchemist/)**; the markdown sources are the files in this folder. Read them in this order; every number in them is traced to a shipped receipt in [EVIDENCE_TRACE.md](EVIDENCE_TRACE.md).

<table>
<tr>
<td width="50%"><a href="https://qiaomuli150.github.io/QueryAlchemist/01-inside-queryalchemist.html"><img src="figures/covers/article1_card_1200x627.png" alt="Part 1: Inside QueryAlchemist"></a></td>
<td width="50%"><a href="https://qiaomuli150.github.io/QueryAlchemist/02-enterprise-scale-knowledge-discovery.html"><img src="figures/covers/article2_card_1200x627.png" alt="Part 2: Enterprise-Scale Knowledge Discovery"></a></td>
</tr>
<tr>
<td width="50%"><a href="https://qiaomuli150.github.io/QueryAlchemist/03-institutional-experience-and-trusted-reuse.html"><img src="figures/covers/article3_card_1200x627.png" alt="Part 3: Institutional Experience and Trusted Reuse"></a></td>
<td width="50%"><a href="https://qiaomuli150.github.io/QueryAlchemist/04-governed-analytical-execution.html"><img src="figures/covers/article4_card_1200x627.png" alt="Part 4: Governed Analytical Execution"></a></td>
</tr>
</table>

| # | Article | The question it answers |
|---|---|---|
| 1 | [Inside QueryAlchemist](01_inside_queryalchemist.md) | How does a consultation turn a modelling objective into a governed dataset, which parts are deterministic, and what has been shown? |
| 2 | [Enterprise-Scale Knowledge Discovery](02_enterprise_scale_knowledge_discovery.md) | How does the system find and connect the right tables when the catalogue does not fit the prompt, and how weak is that step? |
| 3 | [Institutional Experience and Trusted Reuse](03_institutional_experience_and_trusted_reuse.md) | What knowledge is distilled, verified and reused, by whose authority, and what did it buy in a live run? |
| 4 | [Governed Analytical Execution](04_governed_analytical_execution.md) | What must hold before model-written SQL touches data, what can a delivered dataset honestly claim, and how does a turn end? |

Every number in these articles carries a claim id from the [evidence-to-claim matrix](../evidence/FINAL_CLAIMS.md), which `python evaluation/tools/final_claims.py --check` verifies against the shipped pack and receipts.

**Earlier editions.** The v1.3.0 articles (2026-12-25) described an earlier seven-table consultant on a Home Credit-style synthetic sample. They are kept unchanged in [v1_3_edition/](v1_3_edition/) as history; their measurements are not evidence about the current system. Their evidence trace is [EVIDENCE_TRACE.md](EVIDENCE_TRACE.md).

## Supporting files

| File or folder | What it holds |
|---|---|
| [EVIDENCE_TRACE.md](EVIDENCE_TRACE.md), [EVIDENCE_TRACE_VALUES.csv](EVIDENCE_TRACE_VALUES.csv) | The trace of the v1.3.0 edition (historical); `python evaluation/tools/check_article_trace.py` checks it |
| [FIGURES.md](FIGURES.md) | What each figure asks, under what conditions and over what range |
| [EDITORIAL_WORKFLOW.md](EDITORIAL_WORKFLOW.md) | How the articles are maintained and checked |
| `figures/` | The pictures of each article (`article1` to `article4`) and title cards (`covers`, used above and at the end of each article; drawn by `evaluation/tools/make_covers.py`) |
| [receipts/](receipts/README.md) | The capture that Article 1 quotes |
| [first_edition/](first_edition/README.md) | The generated first edition, kept with its generator (historical) |
