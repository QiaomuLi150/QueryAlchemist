# QueryAlchemist

[![ci](https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](.python-version)
[![Version: 1.3.0](https://img.shields.io/badge/version-1.3.0-lightgrey.svg)](CHANGELOG.md)

**A conversational AI data consultant for governed dataset engineering.**

QueryAlchemist helps data scientists turn a high-level modeling objective into a structured, model-ready dataset through conversation. Instead of translating a single question into SQL, it helps the analyst discover relevant data, clarify requirements, define features and historical windows, and agree on an extraction plan. The analyst reviews the generated SQL before execution and receives the dataset together with its specification and verification results.

The project explores how to combine LLM-driven interpretation with deterministic data engineering. It is a domain-specific research prototype evaluated on synthetic consumer-credit-style relational data, not a general-purpose or production-qualified system.

[See a consultation](#application-demonstration) · [Architecture](#architecture) · [Evaluation](#evaluation-highlights) · [Engineering articles](#engineering-articles) · [Run locally](#quick-start-and-reproduction)

## The problem

Before training a model, data scientists need to decide which observations belong in the dataset, what each row represents, how features are calculated, which historical records are eligible, and how missing values should be interpreted. These decisions evolve as analysts learn more about the data.

A syntactically valid SQL statement can silently violate those requirements. QueryAlchemist makes the **dataset specification**, rather than a single SQL statement, the object of the conversation. Changes to that specification can invalidate earlier work; approval and verification are tied to the resulting plan.

## Application demonstration

> **Analyst:** Which of our customers might struggle to repay? Give me each applicant's income and the number of bureau credits opened more than 365 days before their application.

| Dataset requirement | Proposed specification |
| --- | --- |
| Population and grain | One row per applicant |
| Features | Income and historical bureau credit count |
| Time boundary | Credits opened strictly more than 365 days before application (`days_credit < -365`) |

The analyst reviews the specification, confirms the plan, and approves the exact SQL. The governed path then executes the query read-only and checks the resulting dataset.

![QueryAlchemist displaying the objective, feasibility assessment and structured dataset specification](docs/demo/screenshots/panels/demo_1_define_the_dataset.png)

*Actual Streamlit application, scripted model, synthetic data. This demonstration shows the workflow, not live-model accuracy.*

The recorded journey delivers **3,300 rows and 3 columns**, with three downloadable artifacts: `dataset.csv`, `query.sql` and `specification.json`. The exported dataset is compared with a reference query in the demonstration harness.

[Full application walkthrough](docs/demo/APPLICATION_WALKTHROUGH.md) · [Review SQL](docs/demo/screenshots/panels/demo_2_review_the_sql.png) · [Receive dataset](docs/demo/screenshots/panels/demo_3_receive_the_dataset.png)

## Architecture

![QueryAlchemist architecture: conversational interpretation, versioned intent, SQL compilation, approval, execution, verification and delivery](figures/fig0b_architecture_overview.png)

*Design diagram of the frozen V1.2.1 runtime; it reports no measurement. Colour shows who acts (analyst, model, deterministic code); only the confirmed contract crosses from interpretation to execution. [SVG](figures/fig0b_architecture_overview.svg) · [PDF](figures/fig0b_architecture_overview.pdf) · [all captions](figures/CAPTIONS.md)*

The system separates **interpretation** from **execution**. The LLM proposes typed actions and plans; application code manages state and compiles the default governed SQL. Human approval binds to the exact statement and execution context. A read-only database gateway executes it, and verification determines whether the dataset can be delivered. Verification checks the confirmed plan, not whether that plan fully captures the analyst's intent.

**Stack:** Python · PostgreSQL · Streamlit · OpenAI-compatible LLM endpoint · vLLM · SQLGlot · Pydantic · pytest.

[Component-level architecture](figures/fig0_architecture.png) · [Consultant internals](docs/CONSULTANT.md) · [Architecture decision records](docs/adr/README.md)

## Engineering contributions

| Area | Implemented mechanisms |
| --- | --- |
| Agentic AI | Multi-turn consultation, typed model actions, clarification, deterministic state transitions and human-in-the-loop decisions. |
| Context engineering | Authorized schema discovery, relational semantics, observation grain, temporal constraints and missing-value conventions. |
| Governed data engineering | Versioned plans, confirmed period revisions, deterministic SQL compilation, single-use approval, read-only execution and verification against the plan. |
| LLM evaluation | Paired model comparisons, reference datasets, statistical tests, failure taxonomy, regression controls and documented unsuccessful experiments. |
| ML systems and LLMOps | Context budgeting, concurrent sessions, resource accounting, audit records, access control and separate data-plane, control-plane and inference benchmarks. |

The [project history](docs/PROJECT_HISTORY.md) also documents earlier experiments on deterministic orchestration, schema retrieval, analytical intent contracts and verified-experience reuse. Those component-level results are not measurements of the current application; the retrieval and reuse mechanisms are not part of the released default path.

## Evaluation highlights

### Scale and engineering reliability

| Evidence | Measured result | Scope |
| --- | --- | --- |
| Database volume | **10,027,398** aggregate source rows; **546/546** datasets matched a reference oracle | V1.2.1, synthetic data, scripted plans, 7 tables |
| Application concurrency | **552.6** correct workflows/min at the peak; **5,663/5,663** workflows correct across all 69 measured cells | V1.2.1, scripted model; peak at 32 sessions and 8 processes |
| Complete workflows | **3.71×** correct-dataset throughput | V1.2.1, live model, 8 concurrent vs sequential consultations |
| Authorization | **96/96** runs with three simultaneous approvers executed the statement exactly once | V1.2.1, scripted model |
| Regression suite | **1,887 passed**, 3 documented skips | V1.3.0, offline CI |

The scripted control-plane result excludes real-model inference. The live concurrency experiment ran on a shared GPU, with one replay per concurrency level; nothing above eight concurrent live consultations was measured. In audited runs, no unauthorized analytical read after session start was found; reconciliation was aggregate, not per principal, and bounded catalogue sampling at session start is a separate class of read.

[Comprehensive evaluation report](docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md) · [Evidence register](docs/evidence/EVALUATION_REGISTER.md) · [Authorization boundary](docs/authorization/BOUNDARY.md)

### Comparative LLM evaluation

**308 cases × 3 arms = 924 initial live-model runs** using Qwen3.8-27B BF16 and synthetic relational data. The experiment compares the V1.3.0 consultant with the same model generating SQL from the schema alone or with the consultant's semantic context.

| Outcome (308 cases per arm) | Consultant | Direct SQL | Direct SQL + context |
| --- | ---: | ---: | ---: |
| Correct task outcomes | 144 | 184 | 210 |
| ↳ Correct datasets delivered | 99 | 132 | 158 |
| ↳ Correctly stopped | 45 | 52 | 52 |
| Stopped where delivery was expected | 89 | 12 | 10 |
| Wrong datasets published | 67 | 109 | 78 |
| Right data, required clarification missed | 8 | 3 | 10 |

![Comparative outcomes for the three architectures, including original and harness-corrected consultant scores](figures/fig10_question_bank_outcomes.png)

*The table uses the harness-corrected consultant scores. The original pre-registered score was 150 correct outcomes and 47 wrong publications; 33 unfinished flows were subsequently completed and scored. The correction is not a new held-out result. Panel (b) shows each arm's wrong-publication share with a 95% Wilson interval from the same counts; the paired tests between arms are in the full evaluation.*

**What we learned:** adding semantic context to direct SQL increased correct outcomes from 184 to 210 (+14.1% relative) and reduced wrong publications from 109 to 78 (−28.4% relative). The consultant published fewer wrong datasets than schema-only SQL, but delivered fewer correct datasets, consumed more inference resources, and had no statistically established wrong-publication advantage over context-enriched SQL. The experiments motivate narrower orchestration and broader operator coverage, rather than establishing superiority.

[Full 308-case evaluation](docs/evaluation/QUESTION_BANK_EVALUATION_V130.md) · [Published aggregate results](evaluation/data/question_bank_v130.json) · [Harness correction cases](evaluation/data/question_bank_v130_harness_correction_cases.csv)

## Engineering articles

Four technical deep dives covering the design, measurements and failure analysis:

| Article | Engineering question |
| --- | --- |
| [Beyond Text-to-SQL: Building a Conversational AI Data Consultant](docs/articles/01_inside_queryalchemist.md) | Why separate intent interpretation from computation? |
| [Scaling Governed Analytics to Ten Million Records](docs/articles/02_scaling_the_data_plane.md) | How do source volume, delivered volume and verification affect cost? |
| [Scaling an LLM Analytics System: From Serving Throughput to Correct Dataset Delivery](docs/articles/03_high_concurrency_llm_analytics.md) | Where does concurrency help, and what limits useful throughput? |
| [When Verified SQL Is Still Wrong: Engineering Versioned Intent Contracts](docs/articles/04_versioned_intent_contracts.md) | Why can an authorized, verified result still be semantically incorrect? |

[Article index](docs/articles/README.md) · [Evidence trace](docs/articles/EVIDENCE_TRACE.md) · [First edition](docs/articles/first_edition/)

## Quick start and reproduction

```bash
git clone https://github.com/QiaomuLi150/QueryAlchemist.git
cd QueryAlchemist
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python demo/run_demos.py
python scripts/release/demo_offline.py A
```

The first demo command runs four scripted demonstrations; the second opens the interactive consultant (open the printed URL, Ctrl-C to stop). Run as a non-root user. No GPU or model is required for these demos.

Run a targeted regression suite with `python -m pytest -q tests/test_v121_corrections.py`. For live use, supply an OpenAI-compatible model endpoint. Reproduce the frozen V1.2.1 experiments from the source archive (ZIP or tarball) of the [V1.2.1 release](https://github.com/QiaomuLi150/QueryAlchemist/releases/tag/v1.2.1-research-prototype), not from current `main` or a git clone; the harnesses check the frozen runtime hashes.

[Installation](docs/guide/INSTALL.md) · [Reproduction by tier](docs/REPRODUCE.md) · [Changelog](CHANGELOG.md)

## Repository map

| Directory | Purpose |
| --- | --- |
| [`app/`](app/) | Streamlit consultant and earlier single-question interface |
| [`nl2sql/consultant/`](nl2sql/consultant/) | Typed plans, workflow state, compiler, verification and export |
| [`nl2sql/qa/`](nl2sql/qa/) | Approval-bound SQL execution gateway |
| [`nl2sql/`](nl2sql/README.md) (other folders) | SQL-writing arms, SQL verification and repair, stage timing: earlier milestones that the default path still uses |
| [`evaluation/`](evaluation/README.md) | Benchmarks, harnesses, available receipts and scoring summaries |
| [`tests/`](tests/) | Offline regression and safety tests |
| [`docs/`](docs/README.md) | Technical guides, design decisions, articles and evidence |

## Scope and limitations

- **Research scope:** one domain and synthetic data; no production qualification, universal accuracy or measured analyst productivity improvement.
- **Semantic correctness:** a requested ratio was published as a product in V1.2.1 despite passing 13 of 13 checks. V1.3.0 adds an operator guard for column-by-column division, not a quotient operator. Confirmed intent revisions cover typed period edits only.
- **Evaluation limits:** the 308-case bank uses one model, one initial run per case, a scripted analyst and two server environments; wording and server are confounded in the sealed split. The workload was authored with access to the semantic files. Its aggregate results and correction-case summaries are public, but the full raw case records and held-out references are not distributed.
- **Evidence boundaries:** no inference-scale claim beyond the measured envelope. Earlier component experiments are separate from current-release evaluations.

The application, its tests and the evaluation harnesses were developed by the maintainer working with AI coding assistants. Separate model-based review and evaluation procedures were used; these are not human peer review or independent third-party replication.

[Known limitations](docs/LIMITATIONS_AND_BOUNDARIES.md) · [Data provenance](docs/release/DATA_PROVENANCE.md) · [Full documentation index](docs/README.md)

Apache-2.0 ([LICENSE](LICENSE)). No original consumer-credit dataset records are distributed.
