# QueryAlchemist

[![ci](https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](.python-version)
[![Version: 1.3.0](https://img.shields.io/badge/version-1.3.0-lightgrey.svg)](CHANGELOG.md)

**A conversational AI data consultant for governed dataset engineering.**

QueryAlchemist helps a data scientist turn a modeling objective into a model-ready dataset through conversation. It helps the analyst discover relevant data, clarify requirements, define features and historical windows, and agree an extraction plan. The analyst reviews the exact SQL before execution and receives the dataset with its specification and verification results.

It is a research prototype evaluated on synthetic consumer-credit-style relational data. It is not production-qualified, and on several measures reported below it did not beat simpler baselines.

[See a consultation](#application-demonstration) · [Requirements](#requirements-and-what-is-met) · [Architecture and trade-offs](#architecture) · [Evaluation](#evaluation) · [Production considerations](#from-prototype-to-production) · [Engineering articles](#engineering-articles) · [Run locally](#quick-start-and-reproduction)

## The problem

A data scientist receives an objective such as "which customers might struggle to repay?" and must then find the relevant tables, learn their definitions, decide the population and the grain of one row, construct and aggregate features, set historical windows that do not leak the future, decide what a missing value means, and revise all of this as the data becomes clearer. The result must be a reproducible dataset.

The hard part is not producing executable SQL. A valid query can silently choose the wrong grain, reach past the prediction date, or turn a zero into a NULL. A single-turn Text-to-SQL interface answers one question; it has nowhere to keep an evolving definition, ask what is ambiguous, or invalidate earlier work when a requirement changes. QueryAlchemist makes the **dataset specification**, not one statement, the object of the conversation, and ties approval and verification to it.

**Intended value:** fewer silent definition errors and a traceable dataset. **Demonstrated value:** an evaluation of correctness, cost, scale and authorization on synthetic data (below). No analyst productivity, adoption or production impact has been measured.

## Application demonstration

> **Analyst:** Which of our customers might struggle to repay? Give me each applicant's income and the number of bureau credits opened more than 365 days before their application.

**Modeling objective → dataset specification → SQL review → governed execution → dataset and provenance.** One row per applicant; income and a historical credit count; credits counted only if opened strictly more than 365 days before the application (`days_credit < -365`). The analyst confirms the plan and approves the exact SQL; the governed path runs it read-only and checks the result.

![QueryAlchemist displaying the objective, feasibility assessment and structured dataset specification](docs/demo/screenshots/panels/demo_1_define_the_dataset.png)

*Actual Streamlit application, scripted model, synthetic data. This shows the workflow, not live-model accuracy; live-model results are in the [evaluation](#evaluation).*

The recorded journey delivers **3,300 rows × 3 columns** with `dataset.csv`, `query.sql` and `specification.json`, compared with a reference query in the demonstration harness.

[Full walkthrough](docs/demo/APPLICATION_WALKTHROUGH.md) · [Review SQL](docs/demo/screenshots/panels/demo_2_review_the_sql.png) · [Receive dataset](docs/demo/screenshots/panels/demo_3_receive_the_dataset.png)

## Requirements and what is met

| Requirement | Status |
| --- | --- |
| **Functional:** domain-aware discovery; iterative clarification; structured feature and population definitions; revision with dependency invalidation; SQL generation, review and approval; governed execution with computational verification; reproducible delivery | **Implemented and tested.** Confirmed revision covers typed period edits only; the operator vocabulary is limited (no row-level quotient) |
| **Semantic reliability** | **Measured, not met:** 99 of 308 cases delivered a correct dataset; a verified plan can still be wrong |
| **Authorization and execution integrity** | **Implemented and audited, with stated limits:** configured (not authenticated) principal, no TLS, in-memory state |
| **Traceability and reproducibility** | **Implemented:** exact-statement approval; exported plan and checks |
| **Resource efficiency** | **Measured, unfavourable:** several times the tokens and seconds of direct SQL |
| **Data-volume scalability, concurrency, failure containment** | **Measured within a tested envelope** (10.0 M aggregate rows; 8 live consultations; fail-closed under injected database faults). Admission control, restart recovery and tail-latency objectives are **aspirational** |

## Architecture

![QueryAlchemist architecture: conversational interpretation, versioned intent, SQL compilation, approval, execution, verification and delivery](docs/articles/figures/article1/a1_architecture_article.png)

The system separates **interpretation** from **execution**. The LLM proposes typed actions and plans. Application code manages state and compiles the default SQL with reviewed operators; no model writes the delivery SQL. Approval binds to the exact statement and execution context, a read-only gateway runs it, and verification decides whether the dataset is delivered. Verification checks the confirmed plan, not whether the plan captures the analyst's intent.

**Active in the released path:** typed plans, versioned intent, deterministic compilation, approval-bound execution, plan-derived verification, full-catalogue context with a reviewed semantic layer. **Historical experiments, not in the default path:** schema retrieval, verified-experience reuse, an automatic semantic repair loop ([project history](docs/PROJECT_HISTORY.md)).

**Stack:** Python · PostgreSQL · Streamlit · OpenAI-compatible endpoint · vLLM · SQLGlot · Pydantic · pytest. [Component diagram](figures/fig0_architecture.png) · [Consultant internals](docs/CONSULTANT.md) · [Decision records](docs/adr/README.md)

### Design decisions and trade-offs

None is claimed to be universally better; each row says when the alternative wins.

| Chosen (over) | Benefit | Cost, and when the alternative is better | Evidence |
| --- | --- | --- | --- |
| Conversational planning (over single-turn SQL) | Ambiguity surfaces; definitions persist | Stops and extra calls; single-turn wins when the request is already precise | 308 cases: fewer correct datasets than direct SQL |
| Typed plans (over free SQL) | A defect locates to a stage; the analyst edits a structure | Limited operator coverage; free SQL wins outside the operators | [ADR-0001](docs/adr/0001-separate-planning-from-computation.md); 1 of 25 division-word cases correct |
| Semantic context (over schema-only prompts) | Large gain for any arm | Needs a maintained catalogue | Direct SQL: 184 → 210 correct outcomes |
| Full authorized catalogue (over adaptive retrieval) | No retrieval error | Prompt size; retrieval for much larger schemas | [ADR-0007](docs/adr/0007-context-full-schema-default.md): recall rose, accuracy did not |
| Human approval (over autonomous execution) | The approved statement is the one that runs | Analyst time (unmeasured); autonomy for low-risk reads | [ADR-0002](docs/adr/0002-approval-bound-gateway.md), [0009](docs/adr/0009-release-scope-analyst-assisted.md) |
| Deterministic verification (over model-only checks) | Not subject to the generator's blind spot | Checks the plan, not intent | [ADR-0006](docs/adr/0006-narrow-checking-no-repair-loop.md); [Article 4](docs/articles/04_versioned_intent_contracts.md) |
| Fail closed (over best effort) | No unchecked data delivered | Lower coverage: 89 unsuccessful stops | 0 wrong publications under injected database kills |
| Concurrent inference (over sequential) | More completed work per minute | Slower individual calls | 3.71× at 8 in flight; median call 31.0 → 46.0 s |

## Evaluation

Each result names its version and workload; V1.2.1 and v1.3.0 numbers are never pooled.

| Question | Result | Scope |
| --- | --- | --- |
| Does it complete analytical tasks? | 144/308 correct outcomes, 99 correct datasets; direct SQL 184 and 210 | v1.3.0, live model |
| Does governed computation implement confirmed plans? | **546/546** datasets matched an oracle; **5,663/5,663** workflows correct across all 69 measured cells | V1.2.1, scripted plans |
| Are approval boundaries preserved? | **96/96** runs with three simultaneous approvers executed once; no unauthorized analytical read after session start in audited runs | V1.2.1; pooled reconciliation |
| How do source and delivered volume matter? | **10,027,398** aggregate rows, 7 tables; governed cost 5.1–10.8× direct at the largest tier | V1.2.1, scripted |
| How do concurrent workloads behave? | Peak **552.6** correct workflows/min; **3.71×** correct datasets/min at 8 live consultations | V1.2.1; scripted peak; live, 20 consultations per level |
| What does extra orchestration cost? | 2.71× the calls and 19.80× the completion tokens of direct SQL | V1.2.1 E-P1; v1.3.0: 15.9k tokens per case against 2.6k and 7.9k |
| Evidence for the business objective? | None measured | Intended value only |

Regression suite: **1,887 passed**, 3 documented skips (v1.3.0, offline CI).

### Quality, coverage and cost: the 308-case comparison

**308 cases × 3 arms = 924 initial live-model runs** (Qwen3.8-27B BF16, synthetic data): the consultant; direct SQL from the schema alone; direct SQL with the consultant's semantic context.

| 308 cases per arm | Consultant, first scored | Consultant, corrected | Direct SQL | Direct SQL + context |
| --- | ---: | ---: | ---: | ---: |
| Correct outcomes | 150 | 144 | 184 | 210 |
| ↳ Correct datasets delivered | 97 | 99 | 132 | 158 |
| ↳ Correctly stopped | 53 | 45 | 52 | 52 |
| Stopped where delivery was expected | 104 | 89 | 12 | 10 |
| Wrong datasets published | 47 | 67 | 109 | 78 |
| Right data, required question missed | 7 | 8 | 3 | 10 |
| Publication coverage | 49.0% | 56.5% | 79.2% | 79.9% |
| Wrong share of published | 31.1% | 38.5% | 44.7% | 31.7% |

![Publication coverage, correct deliveries and wrong share of published datasets, by arm](figures/editorial/fig11_quality_coverage_cost.svg)

*First scored* is the pre-registered result. *Corrected* completes 33 flows the scripted analyst had left unfinished: a harness correction, not a new held-out result. Formulas: [derived metrics](docs/evidence/DERIVED_METRICS_QB_V130.md).

- **Unfavourable:** the consultant delivered fewer correct datasets than both direct arms. A wrong-publication advantage over context-enriched SQL was not established (−3.6 points, exact p = 0.27), and some of its reduction in wrong publications accompanies lower coverage.
- **Conditional rates are descriptive.** The arms published different subsets, so the wrong share compares different cases. After correction the consultant's share (38.5%) exceeds that of SQL with context (31.7%).
- **Favourable:** it published fewer wrong datasets than schema-only SQL (−13.6 points).
- **Context mattered most:** adding semantic context to direct SQL raised correct outcomes 184 → 210 and cut wrong publications 109 → 78. The experiment does not separate the effect of context from that of orchestration.
- **Cost (first scored):** 15.9k tokens and 108 s per case, against 2.6k and 16 s, and 7.9k and 15 s.

The results motivate narrower orchestration and broader operator coverage; they do not establish superiority. Detail: [308-case report](docs/evaluation/QUESTION_BANK_EVALUATION_V130.md) · [V1.2.1 report](docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md) · [register](docs/evidence/EVALUATION_REGISTER.md) · [claim matrix](docs/evidence/CLAIM_MATRIX.md)

## From prototype to production

**Implemented and measured:** the mechanisms above, within the stated envelopes. **Not qualified for production:** authentication and TLS, durable and multi-tenant state, atomic revocation, admission control, query-cost control, tamper-evident audit, tail-latency objectives, and any productivity claim. The [production-readiness document](docs/PRODUCTION_READINESS.md) gives a deployment architecture, readiness matrix, proposed metrics and objectives, acceptance criteria and a roadmap. Nothing in it is built.

## Engineering articles

| Article | Engineering question |
| --- | --- |
| [Beyond Text-to-SQL: Building a Conversational AI Data Consultant](docs/articles/01_inside_queryalchemist.md) | When does a governed conversational system justify its complexity? |
| [Scaling Governed Analytics to Ten Million Records](docs/articles/02_scaling_the_data_plane.md) | How should data-plane bottlenecks be found and prioritized? |
| [Scaling an LLM Analytics System: From Serving Throughput to Correct Dataset Delivery](docs/articles/03_high_concurrency_llm_analytics.md) | Why optimize completed useful work rather than token throughput? |
| [When Verified SQL Is Still Wrong: Engineering Versioned Intent Contracts](docs/articles/04_versioned_intent_contracts.md) | How can an authorized, verified workflow still be wrong? |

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

The first demo command runs four scripted demonstrations; the second opens the interactive consultant (open the printed URL, Ctrl-C to stop). Run as a non-root user. No GPU or model is required.

Run a targeted regression suite with `python -m pytest -q tests/test_v121_corrections.py`. For live use, supply an OpenAI-compatible model endpoint. Reproduce the frozen V1.2.1 experiments from the source archive (ZIP or tarball) of the [V1.2.1 release](https://github.com/QiaomuLi150/QueryAlchemist/releases/tag/v1.2.1-research-prototype), not from current `main` or a git clone; the harnesses check the frozen runtime hashes.

[Installation](docs/guide/INSTALL.md) · [Reproduction by tier](docs/REPRODUCE.md) · [Changelog](CHANGELOG.md)

## Repository map

[`app/`](app/) Streamlit interface · [`nl2sql/consultant/`](nl2sql/consultant/) plans, compiler, verification · [`nl2sql/qa/`](nl2sql/qa/) approval-bound gateway · [`nl2sql/`](nl2sql/README.md) other folders · [`evaluation/`](evaluation/README.md) harnesses and receipts · [`tests/`](tests/) offline tests · [`docs/`](docs/README.md) guides, decisions, articles, evidence

## Scope and limitations

- **Research scope:** one domain, synthetic data, one model; no production qualification, universal accuracy or measured analyst productivity.
- **Semantic correctness:** a requested ratio was published as a product in V1.2.1 after 13 of 13 checks passed. V1.3.0 adds a guard for column-by-column division, not a quotient operator; whether a quotient operator improves end-to-end accuracy needs fresh evaluation.
- **Evaluation limits:** one model, one run per case, a scripted analyst that approves everything, two server environments (wording and server are confounded in the sealed split), and a workload written with access to the semantic files. Aggregates are public; raw case records and held-out references are not.
- **Evidence boundaries:** no scale claim beyond the measured envelope; component experiments are separate from release evaluations.

The application, tests and harnesses were developed by the maintainer working with AI coding assistants. Separate model-based review procedures were used; these are not human peer review or independent third-party replication.

[Known limitations](docs/LIMITATIONS_AND_BOUNDARIES.md) · [Security](docs/guide/SECURITY.md) · [Data provenance](docs/release/DATA_PROVENANCE.md) · [Documentation index](docs/README.md)

Apache-2.0 ([LICENSE](LICENSE)). No original consumer-credit dataset records are distributed.
