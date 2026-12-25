# QueryAlchemist

[![ci](https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](.python-version)
[![Version: 1.3.0](https://img.shields.io/badge/version-1.3.0-lightgrey.svg)](CHANGELOG.md)

**A conversational AI data consultant for governed dataset engineering.**

QueryAlchemist helps data scientists in enterprise data teams turn a modeling objective into a model-ready dataset, through conversation, against governed relational data and a domain's own definitions. It discovers relevant data, clarifies requirements, defines features and historical windows, and agrees an extraction plan; the analyst reviews the exact SQL before execution and receives the dataset with its specification and verification results.

A modeling objective is not one SQL query, so this is not single-turn Text-to-SQL ([why](#the-problem)). It is a research prototype evaluated on synthetic consumer-credit-style data and is not production-qualified. **In brief (v1.3.0, 308 cases, live model):** it delivered fewer correct datasets than the same model writing SQL directly (99 against 132 and 158), at two to six times the tokens, and published fewer wrong datasets than schema-only SQL but not than context-enriched SQL ([evaluation](#evaluation)).

[See a consultation](#application-demonstration) · [Requirements](#how-the-requirements-are-met) · [Architecture and trade-offs](#architecture) · [Evaluation](#evaluation) · [Production considerations](#from-prototype-to-production) · [Engineering articles](#engineering-articles) · **[Engineering blog](https://qiaomuli150.github.io/QueryAlchemist/)**  
[Repository map](#repository-map) · [Decision records](docs/adr/README.md) · [Evidence register](docs/evidence/EVALUATION_REGISTER.md) · [Production-readiness analysis](docs/PRODUCTION_READINESS.md) · [Run locally](#quick-start-and-reproduction)

## The problem

A data scientist receives an objective such as "which customers might struggle to repay?" and must decide the population, the grain of one row, the features, historical windows that do not leak the future, and what a missing value means. The intended setting is an enterprise data team with governed relational databases, role-scoped read access and domain-specific definitions; no such deployment exists or was evaluated.

The hard part is not producing executable SQL. A valid query can silently choose the wrong grain, reach past the prediction date or turn a zero into a NULL, and a single-turn tool has nowhere to keep an evolving definition, ask what is ambiguous, or mark earlier work stale when a requirement changes. QueryAlchemist makes the **dataset specification**, not one statement, the object of the conversation, and ties approval and verification to it.

## Application demonstration

> **Analyst:** Which of our customers might struggle to repay? Give me each applicant's income and the number of bureau credits opened more than 365 days before their application.

**Objective → dataset specification → SQL review → governed execution → dataset and provenance.** The analyst confirms a typed plan (one row per applicant) and approves the exact SQL; the governed path runs it read-only and checks the result.

![QueryAlchemist displaying the objective, feasibility assessment and structured dataset specification](docs/demo/screenshots/panels/demo_1_define_the_dataset.png)

*Actual Streamlit application, scripted model, synthetic data: the workflow, not live-model accuracy.* The recorded journey delivers **3,300 rows × 3 columns** (`dataset.csv`, `query.sql`, `specification.json`), checked against a reference query.

[Full walkthrough](docs/demo/APPLICATION_WALKTHROUGH.md) · [Review SQL](docs/demo/screenshots/panels/demo_2_review_the_sql.png) · [Receive dataset](docs/demo/screenshots/panels/demo_3_receive_the_dataset.png)

## How the requirements are met

**Silent definition errors:** a typed dataset plan tied to the analyst's own words, reviewed operators, clarification before building (**not met**: 99 of 308 cases delivered a correct dataset). **Changing requirements:** versioned plan and intent mark earlier statements, approvals and datasets stale. **Missing domain knowledge:** an authorized catalogue and a reviewed semantic layer. **Access and execution integrity:** a read-only role, one gateway, exact-statement single-use approval. **Traceability:** the exported dataset, SQL and specification. **Cost, scale and failure:** compiled SQL (no model writes it), a per-engine statement limiter, fail-closed verification. [Requirement-by-requirement table](https://qiaomuli150.github.io/QueryAlchemist/01-inside-queryalchemist.html#requirements).

## Architecture

![Interpretation and execution are separate: a model proposes a structured plan; the analyst confirms a contract; deterministic code compiles, approves, executes, verifies and delivers](figures/editorial/fig13_architecture_overview.png)

*Overview (design diagram, no measurement). Colour shows who acts: the analyst, a model, deterministic code. [SVG](figures/editorial/fig13_architecture_overview.svg) · [PDF](figures/editorial/fig13_architecture_overview.pdf)*

<details>
<summary>Detailed architecture diagram (wide figure; best on a desktop screen)</summary>

![QueryAlchemist architecture: conversational interpretation, versioned intent, SQL compilation, approval, execution, verification and delivery](figures/fig0b_architecture_overview.png)

*Design diagram of the frozen V1.2.1 runtime; it reports no measurement. Only the confirmed contract crosses from interpretation to execution. [SVG](figures/fig0b_architecture_overview.svg) · [PDF](figures/fig0b_architecture_overview.pdf)*

</details>

The system separates **interpretation** from **execution**: the model proposes typed actions and plans, application code compiles the default SQL with reviewed operators (no model writes the delivery SQL), and approval, a read-only gateway and verification stand between the plan and the delivered dataset. Verification checks the confirmed plan, not whether the plan captures the analyst's intent. **Stack:** Python, PostgreSQL, Streamlit, an OpenAI-compatible endpoint (vLLM), SQLGlot, Pydantic, pytest.

[Consultant internals](docs/CONSULTANT.md) · [Decision records](docs/adr/README.md) · [Component diagram](figures/fig0_architecture.png) · [Experiments outside the default path](docs/PROJECT_HISTORY.md)

### Design decisions and trade-offs

Mechanism, principal benefit and principal limitation of each; alternatives, numbers and caveats are in [Article 1](https://qiaomuli150.github.io/QueryAlchemist/01-inside-queryalchemist.html#the-eight-design-decisions-in-detail).

1. **Conversational planning (over single-turn SQL).** Ambiguity surfaces before computing, and the definition persists and can be revised. Limitation: extra calls and stopping points; on precisely worded requests direct SQL was near-perfect.
2. **Typed plans with reviewed operators (over free SQL).** A defect locates to a stage and the analyst edits a structure. Limitation: reach ends at the operator vocabulary (1 of 25 division-word cases correct).
3. **A reviewed semantic layer (over schema-only prompts).** The largest single gain (direct SQL: 184 to 210 correct outcomes), separable from the pipeline. Limitation: it needs an owner, versioning and regression tests.
4. **The full authorized catalogue (over adaptive retrieval).** No retrieval error ([ADR-0007](docs/adr/0007-context-full-schema-default.md)). Limitation: prompt size; much larger schemas may need retrieval.
5. **Exact-statement human approval (over autonomous execution).** The approved statement is the one that runs ([ADR-0002](docs/adr/0002-approval-bound-gateway.md)). Limitation: it confirms the statement, not that the plan matches intent; analyst effort was not measured.
6. **Deterministic verification (over a model checker).** No shared blind spot with the generator ([ADR-0006](docs/adr/0006-narrow-checking-no-repair-loop.md)). Limitation: it checks the plan, not intent (a ratio published as a product passed 13 of 13 checks).
7. **Fail closed (over best effort).** No unchecked data is delivered (0 wrong publications under injected database faults). Limitation: some correct data is withheld.
8. **Concurrent inference (over sequential).** More completed work per minute (3.71× at 8 in flight). Limitation: each call is slower (median 31.0 to 46.0 s).

**What the evidence implies.** The comparison does not say "governance or no governance" and does not measure what the controls cost. Most stops had a coverage or plan-validity trigger, so broader operator coverage comes first (a hypothesis); the semantic context is a separate asset every route should use; and a **selective** design, with a lighter path for precise low-risk requests and the same authorization and execution gates everywhere, is worth testing. It is proposed, not built.

## Evaluation

V1.2.1 and v1.3.0 numbers are never pooled, and component experiments are separate from release evaluations. A **correct outcome** is a correct dataset delivered or a correct stop where nothing should be published; **correct datasets** counts only the first. An **unsuccessful stop** ended with nothing published where a dataset was expected; a **wrong publication** differs from the reference; a **question missed** is a correct dataset published without a question the case required. **First scored** is the pre-registered scoring; **corrected** completes 33 flows the scripted analyst left unfinished. Coverage, wrong share and the formulas: [derived metrics](docs/evidence/DERIVED_METRICS_QB_V130.md#terms).

| Question, *version and mode* | Result |
| --- | --- |
| **Does it complete analytical tasks?** *v1.3.0, live, 308 cases* | 99 correct datasets after correction (97 first scored), against 132 and 158 for direct SQL |
| **Does governed computation implement confirmed plans?** *V1.2.1, scripted* | **546/546** datasets matched an independent computation; **5,663/5,663** workflows correct over 69 cells |
| **Are approval boundaries preserved?** *V1.2.1, scripted* | **96/96** runs with three simultaneous approvers executed once; no unauthorized analytical read after session start in audited runs |
| **How do source and delivered volume matter?** *V1.2.1, scripted* | **10,027,398** aggregate rows over 7 tables; governed cost 5.1–10.8× direct at the largest tier |
| **How do concurrent workloads behave?** *V1.2.1; scripted and live* | Peak **552.6** correct workflows/min (scripted); **3.71×** correct datasets/min at 8 live consultations |
| **What does extra orchestration cost?** *V1.2.1 paired evaluation (E-P1)* | 2.71× the calls and 19.80× the completion tokens of direct SQL (the 308-case cost is below) |
| **Evidence for the business objective?** | None measured; intended value only |

Regression suite: **1,887 passed**, 3 documented skips (v1.3.0, offline CI).

### Quality, coverage and cost: the 308-case comparison

**308 cases × 3 arms = 924 initial live-model runs** (v1.3.0, Qwen3.8-27B BF16, scripted analyst, synthetic data): the consultant; direct SQL from the schema alone; direct SQL with the consultant's semantic context.

| Outcomes of 308 cases | Correct datasets | Unsuccessful stops | Correct outcomes | Correct stops |
| --- | ---: | ---: | ---: | ---: |
| Consultant, first scored | 97 | 104 | 150 | 53 |
| Consultant, corrected | 99 | 89 | 144 | 45 |
| Direct SQL | 132 | 12 | 184 | 52 |
| Direct SQL + context | 158 | 10 | 210 | 52 |

| What was published | Wrong share of published | Published (coverage) | Wrong (of 308) | Question missed |
| --- | ---: | ---: | ---: | ---: |
| Consultant, first scored | 31.1% | 151 (49.0%) | 47 (15.3%) | 7 |
| Consultant, corrected | 38.5% | 174 (56.5%) | 67 (21.8%) | 8 |
| Direct SQL | 44.7% | 244 (79.2%) | 109 (35.4%) | 3 |
| Direct SQL + context | 31.7% | 246 (79.9%) | 78 (25.3%) | 10 |

![Datasets published, correct datasets delivered and wrong share of published datasets, by arm](figures/editorial/fig11_quality_coverage_cost.png)

*Hollow bar: the consultant as first scored (the pre-registered result). The wrong share compares different published subsets, so it describes and does not explain. [SVG](figures/editorial/fig11_quality_coverage_cost.svg) · [PDF](figures/editorial/fig11_quality_coverage_cost.pdf) · [outcome of every case, with intervals (wide figure)](figures/fig10_question_bank_outcomes.png)*

- **The trade-off:** the consultant published about half the cases (direct SQL about 80%), so part of its lower count of wrong publications accompanies lower coverage, and it cost 15.9k tokens and 108 s per case against 2.6k and 16 s, and 7.9k and 15 s (first scored; shared servers, so seconds are indicative). That overhead is measured on every run and is a different quantity from the stops.
- **Unfavourable:** it delivered fewer correct datasets than both direct arms. A wrong-publication advantage over context-enriched SQL was not established (−3.6 points, exact p = 0.27), and after correction its wrong share (38.5%) exceeds that of SQL with context (31.7%).
- **Favourable:** it published fewer wrong datasets than schema-only SQL (−13.6 points). **Context mattered most:** it raised direct SQL from 184 to 210 correct outcomes and cut wrong publications from 109 to 78; the experiment does not separate context from orchestration.
- **Why it stopped:** of the 87 first-scored stops on deliver cases (the table's 104 add 17 on clarify cases; after the correction, 79 and 10 make the 89), 69 (79%) were coverage- or plan-validity-related, 6 (7%) verification- or clarification-related and 12 (14%) harness- or token-budget-related. The groups are the trigger recorded in each trace, not a causal decomposition of what governance costs. [Stop-cause note](docs/evidence/STOP_CAUSES_QB_V130.md).

The results motivate narrower orchestration and broader operator coverage; they do not establish superiority. Detail: [Article 1](https://qiaomuli150.github.io/QueryAlchemist/01-inside-queryalchemist.html#quality-coverage-and-cost-the-308-case-run) · [308-case report](docs/evaluation/QUESTION_BANK_EVALUATION_V130.md) · [V1.2.1 report](docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md) · [register](docs/evidence/EVALUATION_REGISTER.md) · [claim matrix](docs/evidence/CLAIM_MATRIX.md)

## From prototype to production

**Implemented and measured within the stated envelopes; not qualified for production.** Main blockers: no authentication or TLS (the principal is configured); sessions, plans and approvals in process memory (no restart recovery or multi-tenant state); no atomic revocation; no service-wide admission control (a per-engine limiter bounds concurrent database statements only, with no rate limiting or backpressure); no query-cost control; a non-tamper-evident audit log; no tail-latency objectives; no productivity claim. The [production-readiness document](docs/PRODUCTION_READINESS.md) gives the deployment architecture, readiness matrix, proposed objectives and roadmap; none of it is built.

## Engineering articles

Each title opens the article on the **[QueryAlchemist engineering blog](https://qiaomuli150.github.io/QueryAlchemist/)**; the markdown sources are in [docs/articles](docs/articles/).

| Article | Engineering question |
| --- | --- |
| [Beyond Text-to-SQL: Building a Conversational AI Data Consultant](https://qiaomuli150.github.io/QueryAlchemist/01-inside-queryalchemist.html) | When is a governed conversational system worth its complexity? |
| [Scaling Governed Analytics to Ten Million Records](https://qiaomuli150.github.io/QueryAlchemist/02-scaling-the-data-plane.html) | How are data-plane bottlenecks found and prioritized? |
| [Scaling an LLM Analytics System: From Serving Throughput to Correct Dataset Delivery](https://qiaomuli150.github.io/QueryAlchemist/03-high-concurrency-llm-analytics.html) | Why optimize completed useful work, not token throughput? |
| [When Verified SQL Is Still Wrong: Engineering Versioned Intent Contracts](https://qiaomuli150.github.io/QueryAlchemist/04-versioned-intent-contracts.html) | How can a verified workflow still be wrong? |

[Article index](docs/articles/README.md) · [Evidence trace](docs/articles/EVIDENCE_TRACE.md) · [Project history](docs/PROJECT_HISTORY.md) · [First edition](docs/articles/first_edition/)

## Quick start and reproduction

```bash
git clone https://github.com/QiaomuLi150/QueryAlchemist.git
cd QueryAlchemist
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python demo/run_demos.py
python scripts/release/demo_offline.py A
```

The first demo command runs four scripted demonstrations; the second opens the interactive consultant. Run as a non-root user. No GPU or model is required. A targeted regression run: `python -m pytest -q tests/test_v121_corrections.py`. For live use, supply an OpenAI-compatible endpoint. Reproduce the frozen V1.2.1 experiments from the source archive of the [V1.2.1 release](https://github.com/QiaomuLi150/QueryAlchemist/releases/tag/v1.2.1-research-prototype), not from `main` or a git clone (the harnesses check the frozen runtime hashes).

[Installation](docs/guide/INSTALL.md) · [Reproduction by tier](docs/REPRODUCE.md) · [Changelog](CHANGELOG.md)

## Repository map

[`app/`](app/) Streamlit interface · [`nl2sql/consultant/`](nl2sql/consultant/) plans, compiler, verification · [`nl2sql/qa/`](nl2sql/qa/) approval-bound gateway · [`nl2sql/`](nl2sql/README.md) other folders · [`evaluation/`](evaluation/README.md) harnesses and receipts · [`tests/`](tests/) offline tests · [`docs/`](docs/README.md) guides, [decision records](docs/adr/README.md), articles, [evidence register](docs/evidence/EVALUATION_REGISTER.md)

## Scope and limitations

- **Research scope:** one domain, synthetic data, one model; no universal accuracy, scale claim beyond the measured envelope or measured analyst productivity.
- **Semantic correctness:** verification checks the plan, not intent (decision 6); V1.3.0 adds a guard for column-by-column division, not a quotient operator.
- **Evaluation limits:** one model, one run per case, a scripted analyst that approves everything, two server environments, and a workload written with access to the semantic files; raw case records and held-out references are not public.

The application, tests and harnesses were developed by the maintainer working with AI coding assistants. Separate model-based review procedures were used; these are not human peer review or independent third-party replication.

[Known limitations](docs/LIMITATIONS_AND_BOUNDARIES.md) · [Security](docs/guide/SECURITY.md) · [Data provenance](docs/release/DATA_PROVENANCE.md) · [Documentation index](docs/README.md)

Apache-2.0 ([LICENSE](LICENSE)). No original consumer-credit dataset records are distributed.
