# Engineering articles

Five case studies, each following one engineering question from the problem to its measured limits. Every article states the problem, its requirements and the alternatives it weighed, and ends with its limitations; trade-offs and failure modes have their own sections where the subject has them (articles 2 to 5 carry a trade-offs section, and 1, 2, 4 and 5 a failure-analysis section; article 3 states its failure modes under trade-offs and limitations). `python evaluation/tools/check_docs.py` checks that every article has requirements, alternatives and limitations headings. Each title and cover opens the article on the **[QueryAlchemist engineering blog](https://qiaomuli150.github.io/QueryAlchemist/)**; the markdown sources are the files in this folder. Historical evaluation numbers point to claim ids in the [evidence matrix](../evidence/FINAL_CLAIMS.md), which `python evaluation/tools/final_claims.py --check` verifies. The separately labelled v2.0.1 updates link to the [release notes](../release/RELEASE_NOTES_v2.0.1.md) and [qualification records](../r2/README.md).

<table>
<tr>
<td width="50%"><a href="https://qiaomuli150.github.io/QueryAlchemist/01-inside-queryalchemist.html"><img src="figures/covers/article1_card_1200x627.png" alt="Part 1: Inside QueryAlchemist"></a></td>
<td width="50%"><a href="https://qiaomuli150.github.io/QueryAlchemist/02-enterprise-scale-knowledge-discovery.html"><img src="figures/covers/article2_card_1200x627.png" alt="Part 2: Enterprise-Scale Knowledge Discovery"></a></td>
</tr>
<tr>
<td width="50%"><a href="https://qiaomuli150.github.io/QueryAlchemist/03-institutional-experience-and-trusted-reuse.html"><img src="figures/covers/article3_card_1200x627.png" alt="Part 3: Institutional Experience and Trusted Reuse"></a></td>
<td width="50%"><a href="https://qiaomuli150.github.io/QueryAlchemist/04-governed-analytical-execution.html"><img src="figures/covers/article4_card_1200x627.png" alt="Part 4: Governed Analytical Execution"></a></td>
</tr>
<tr>
<td width="50%"><a href="https://qiaomuli150.github.io/QueryAlchemist/05-evaluating-architectural-complexity.html"><img src="figures/covers/article5_card_1200x627.png" alt="Part 5: Evaluating Architectural Complexity"></a></td>
<td width="50%"></td>
</tr>
</table>

## Reading order and themes

| # | Theme | Article | The question it answers |
|---|---|---|---|
| 1 | **Designing a knowledge-grounded analytical consultant** | [Inside QueryAlchemist](01_inside_queryalchemist.md) | How does a consultation turn a modelling objective into a governed dataset, which parts are deterministic, and what has been shown? |
| 2 | **Scaling schema discovery with lexical retrieval and relational graphs** | [Enterprise-Scale Knowledge Discovery](02_enterprise_scale_knowledge_discovery.md) | How does the system find and connect the right tables when the catalogue does not fit the prompt, and how weak is that step? |
| 3 | **Distilling institutional knowledge and reusing verified computations** | [Institutional Experience and Trusted Reuse](03_institutional_experience_and_trusted_reuse.md) | What knowledge is distilled, verified and reused, by whose authority, and what did it buy in a live run? |
| 4 | **Designing governed agentic execution and versioned state** | [Governed Analytical Execution](04_governed_analytical_execution.md) | What must hold before model-written SQL touches data, what can a delivered dataset honestly claim, and how does a turn end? |
| 5 | **Evaluating architectural complexity and learning from negative results** | [Evaluating Architectural Complexity](05_evaluating_architectural_complexity.md) | Which layers earned their cost against simpler alternatives, and how should a result that did not help be reported? |

Parts 1 to 4 describe the system and its first two held-out campaigns (automated, model-based evaluation, not human peer review). Part 5 examines the later supplementary study of v2.0.0; the [evaluation overview](../evaluation/EVALUATION_OVERVIEW.md) puts all three campaigns side by side without pooling them. The v2.0.1 maintenance-release follow-ups in Parts 1, 4 and 5 explain what changed and what the separate development qualification showed. They do not update the historical scores. Start with the [release](https://github.com/QiaomuLi150/QueryAlchemist/releases/tag/v2.0.1) or [demonstration guide](../demo/DEMONSTRATION_GUIDE.md) to try the current prototype.

## Articles and reference documents

The articles argue; the reference documents specify. To avoid saying everything twice, an article links to the reference page for the full detail and keeps only what the argument needs.

| For the full detail | Read |
|---|---|
| the component map, algorithms, complexity, trust boundaries | [System design](../SYSTEM_DESIGN.md) |
| every decision with its alternatives and evidence class | [Decision register](../ARCHITECTURE_DECISIONS.md) |
| requirement to design to evidence | [Traceability map](../design/TRACEABILITY_MAP.md) |
| every number and how to reproduce it | [Evidence matrix](../evidence/FINAL_CLAIMS.md) |
| interview-style questions with code references | [Technical interview guide](../TECHNICAL_INTERVIEW_GUIDE.md) |

**Earlier editions.** The v1.3.0 articles (2026-12-25) described an earlier seven-table consultant on a Home Credit-style synthetic sample. They are kept unchanged in [v1_3_edition/](v1_3_edition/) as history; their measurements are not evidence about the current system. The addresses of their pages redirect to the series index.

## Supporting files

| File or folder | What it holds |
|---|---|
| [EVIDENCE_TRACE.md](EVIDENCE_TRACE.md), [EVIDENCE_TRACE_VALUES.csv](EVIDENCE_TRACE_VALUES.csv) | The trace of the v1.3.0 edition (historical); `python evaluation/tools/check_article_trace.py` checks it |
| [FIGURES.md](FIGURES.md) | What each figure asks, under what conditions and over what range |
| [EDITORIAL_WORKFLOW.md](EDITORIAL_WORKFLOW.md) | How the articles are maintained and checked |
| `figures/` | Historical article pictures; Part 5's receipt-derived summary plot and generator; the title cards (`covers`, drawn by `evaluation/tools/make_covers.py`) |
| [receipts/](receipts/README.md) | The capture that Article 1 quotes |
| [first_edition/](first_edition/README.md) | The generated first edition, kept with its generator (historical) |

The blog is built from these files by `python site/build.py` (`pip install markdown-it-py`); the build fails on a broken local page link, asset or anchor (repository links are checked separately by the documentation checker), and the old addresses of the 1.3 series are kept as short notices.
