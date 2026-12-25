# QueryAlchemist

[![ci](https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](.python-version)
[![Version: 1.3.0](https://img.shields.io/badge/version-1.3.0-lightgrey.svg)](CHANGELOG.md)

**A conversational AI data consultant for governed dataset engineering.**

QueryAlchemist helps a data scientist in an enterprise data team turn a modeling objective into a model-ready dataset through conversation, against governed relational data and a domain's own definitions. It helps the analyst discover relevant data, clarify requirements, define features and historical windows, and agree an extraction plan. The analyst reviews the exact SQL before execution and receives the dataset with its specification and verification results.

It is a research prototype evaluated on synthetic consumer-credit-style relational data. It is not production-qualified, and on several measures reported below it did not beat simpler baselines.

[See a consultation](#application-demonstration) · [Requirements](#requirements-and-what-is-met) · [Architecture and trade-offs](#architecture) · [Evaluation](#evaluation) · [Production considerations](#from-prototype-to-production) · [Engineering articles](#engineering-articles)  
[Repository map](#repository-map) · [Decision records](docs/adr/README.md) · [Evidence register](docs/evidence/EVALUATION_REGISTER.md) · [Production-readiness analysis](docs/PRODUCTION_READINESS.md) · [Run locally](#quick-start-and-reproduction)

## The problem

A data scientist receives an objective such as "which customers might struggle to repay?" and must then find the relevant tables, learn their definitions, decide the population and the grain of one row, construct and aggregate features, set historical windows that do not leak the future, decide what a missing value means, and revise all of this as the data becomes clearer. The result must be a reproducible dataset. The intended setting is an enterprise data team with governed relational databases, role-scoped read access and domain-specific definitions; no such deployment exists, and none was evaluated.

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

Each item follows one chain: the problem a data scientist meets, the engineering requirement it creates, the mechanism implemented, and the evidence available.

- **Silent definition errors** (grain, population, leakage, zero against NULL) → semantic reliability
  - *Mechanism:* Typed dataset plan, each column tied to the analyst's own words; reviewed operators; clarification before building
  - *Evidence and status:* Implemented and tested. **Measured, not met:** 99 of 308 cases delivered a correct dataset; a verified plan can still be wrong
- **Requirements change** as the data is understood → revision with dependency invalidation
  - *Mechanism:* Versioned plan and intent; a changed plan makes earlier statements, approvals and datasets stale
  - *Evidence and status:* Implemented and tested. Confirmed revision covers typed period edits only
- **A schema lacks domain knowledge** → semantic grounding
  - *Mechanism:* Authorized catalogue plus a reviewed semantic layer (grain, temporal and missing-value rules)
  - *Evidence and status:* Implemented. **Measured:** the layer lifts direct SQL from 184 to 210 correct outcomes
- **The model must not widen access; the approved statement must be the statement that runs** → authorization and execution integrity
  - *Mechanism:* Read-only role, one gateway, exact-statement single-use approval, plan-scoped verification reads
  - *Evidence and status:* Implemented and audited, with stated limits: configured (not authenticated) principal, no TLS, in-memory state
- **A dataset must be explainable and repeatable** → traceability and reproducibility
  - *Mechanism:* `dataset.csv`, `query.sql`, `specification.json`; one audit record per statement
  - *Evidence and status:* Implemented. A source-data snapshot identifier is not among the documented export contents
- **Governance must stay affordable and scale** → efficiency, data volume, concurrency
  - *Mechanism:* Compiled SQL (no model call writes it); a per-engine limiter on database statements
  - *Evidence and status:* **Measured within an envelope:** 10.0 M aggregate rows; 8 live consultations; several times the tokens and seconds of direct SQL
- **Failures must not publish bad data** → failure containment
  - *Mechanism:* Fail closed: a failed check withholds the result
  - *Evidence and status:* Measured: 0 wrong publications in 227 workflows under injected database faults. Restart recovery, service-wide admission control and tail-latency objectives are **aspirational**

## Architecture

![Interpretation and execution are separate: a model proposes a structured plan; the analyst confirms a contract; deterministic code compiles, approves, executes, verifies and delivers](figures/editorial/fig13_architecture_overview.png)

*Overview (design diagram, no measurement). Colour shows who acts: the analyst, a model, deterministic code. [SVG](figures/editorial/fig13_architecture_overview.svg) · [PDF](figures/editorial/fig13_architecture_overview.pdf)*

<details>
<summary>Detailed architecture diagram (wide figure; best on a desktop screen)</summary>

![QueryAlchemist architecture: conversational interpretation, versioned intent, SQL compilation, approval, execution, verification and delivery](figures/fig0b_architecture_overview.png)

*Design diagram of the frozen V1.2.1 runtime; it reports no measurement. Only the confirmed contract crosses from interpretation to execution. [SVG](figures/fig0b_architecture_overview.svg) · [PDF](figures/fig0b_architecture_overview.pdf)*

</details>

The system separates **interpretation** from **execution**. The LLM proposes typed actions and plans. Application code manages state and compiles the default SQL with reviewed operators; no model writes the delivery SQL. Approval binds to the exact statement and execution context, a read-only gateway runs it, and verification decides whether the dataset is delivered. Verification checks the confirmed plan, not whether the plan captures the analyst's intent.

**Active in the released path:** typed plans, versioned intent, deterministic compilation, approval-bound execution, plan-derived verification, full-catalogue context with a reviewed semantic layer. **Historical experiments, not in the default path:** schema retrieval, verified-experience reuse, an automatic semantic repair loop ([project history](docs/PROJECT_HISTORY.md)).

**Stack:** Python · PostgreSQL · Streamlit · OpenAI-compatible endpoint · vLLM · SQLGlot · Pydantic · pytest. [Component diagram](figures/fig0_architecture.png) · [Consultant internals](docs/CONSULTANT.md) · [Decision records](docs/adr/README.md)

### Design decisions and trade-offs

None is claimed to be universally better; each item says when the alternative wins and what the 308-case run (v1.3.0, live model) or another record established. "First scored" means the pre-registered scoring; see the [terms](#evaluation).

1. **Conversational planning (over single-turn SQL)**
   - *Benefit:* Ambiguity surfaces before computing; the definition persists and can be revised
   - *Cost, and when the alternative is better:* Extra calls and stopping points. Single-turn wins when the request is already precise
   - *What the evidence established:* Precisely worded requests: direct SQL 96 and 100 of 104 correct. Loosely worded: direct SQL published a wrong dataset in 101 and 74 of 204 cases, the consultant in 41 (all first scored; per-wording results after the correction are not published)

2. **Typed plans and reviewed operators (over free SQL)**
   - *Benefit:* A defect locates to a stage; the analyst edits a structure
   - *Cost, and when the alternative is better:* Limited coverage. Free SQL wins outside the operator vocabulary
   - *What the evidence established:* 1 of 25 division-word cases correct. The recorded trigger of 69 of the 87 first-scored deliver-case stops was coverage or plan validity ([triggers](#why-the-consultant-stopped))

3. **Semantic context (over schema-only prompts)**
   - *Benefit:* Large gain, and **separable from orchestration**: the direct-SQL arm could use the same context
   - *Cost, and when the alternative is better:* Needs an owner, versioning and regression tests
   - *What the evidence established:* Direct SQL: 184 → 210 correct outcomes, 109 → 78 wrong publications. Context alone removed 31 wrong publications; the experiment does not separate context from orchestration

4. **Full authorized catalogue (over adaptive retrieval)**
   - *Benefit:* No retrieval error
   - *Cost, and when the alternative is better:* Prompt size; retrieval may be needed for much larger schemas
   - *What the evidence established:* [ADR-0007](docs/adr/0007-context-full-schema-default.md): table recall rose offline, end-to-end accuracy did not

5. **Human approval (over autonomous execution)**
   - *Benefit:* The approved statement is the one that runs
   - *Cost, and when the alternative is better:* Analyst time (unmeasured). Approval confirms the statement, not that the plan matches intent. Autonomy may suit low-risk reads
   - *What the evidence established:* The benchmark analyst approved everything: of 47 first-scored wrong publications, 11 followed a real caution, 19 only a notice, 17 were silent. Whether a human would catch them was not measured ([ADR-0002](docs/adr/0002-approval-bound-gateway.md), [0009](docs/adr/0009-release-scope-analyst-assisted.md))

6. **Deterministic verification (over model-only checks)**
   - *Benefit:* Not subject to the generator's blind spot
   - *Cost, and when the alternative is better:* Checks the plan, not intent. A model checker may still be wanted for what code cannot decide
   - *What the evidence established:* A model-based checker both blocked correct and accepted wrong definitions ([ADR-0006](docs/adr/0006-narrow-checking-no-repair-loop.md)); a ratio published as a product passed 13 of 13 checks ([Article 4](docs/articles/04_versioned_intent_contracts.md))

7. **Fail closed (over best effort)**
   - *Benefit:* No unchecked data delivered
   - *Cost, and when the alternative is better:* Withholds some correct data. Best effort wins where a partial answer is acceptable
   - *What the evidence established:* 0 wrong publications under injected database faults. **Verification withheld 3 of the 87 first-scored stops**; the recorded trigger of most stops was coverage or plan validity, so these runs do not show what fail-closed verification costs

8. **Concurrent inference (over sequential)**
   - *Benefit:* More completed work per minute
   - *Cost, and when the alternative is better:* Slower individual calls
   - *What the evidence established:* 3.71× at 8 in flight; median call 31.0 → 46.0 s (V1.2.1, 20 consultations per level)


**What the evidence implies for the design.** The comparison does not say "governance or no governance", and it does not measure what the controls cost. It shows where the consultant's runs stopped: for most of its stops the recorded trigger was a coverage or plan-validity limit of this prototype, so broader operator coverage is the first thing to try; it might recover correct deliveries without removing a control, or might turn stops into wrong publications that the controls must then catch (a hypothesis, not an established improvement). The semantic context is a separate asset that every route should use. And because on precise requests the full pipeline mainly added stops, while on loosely worded ones it published fewer wrong datasets (as first scored), a **selective** design is worth testing: a lighter path for precise low-risk requests, more clarification for ambiguous ones, stronger review for complex definitions, and the same authorization and execution gates on every route. It is proposed, not built, and nothing here validates it.

## Evaluation

Each result names its version and workload; V1.2.1 and v1.3.0 numbers are never pooled.

**Terms.** **Correct outcome:** a correct dataset delivered, or a correct stop where nothing should be published; **correct dataset delivery** counts only the first. **Wrong publication:** a published dataset that differs from the reference (or any dataset where none should be published). **Publication coverage:** published datasets ÷ cases. **Wrong share of published:** wrong publications ÷ published datasets; descriptive only, because the arms publish different subsets. **Unsuccessful stop:** a run that ended with nothing published where a dataset was expected. **First scored:** the pre-registered scoring; **corrected:** after completing 33 flows the scripted analyst had left unfinished (a harness correction, not a new held-out result). **Scripted analyst:** a script that answers questions and approves whatever the consultant plans. **Oracle:** an independent computation of the expected dataset. **E-P1:** the earlier paired evaluation of 24 consultations on V1.2.1. **Pooled reconciliation:** the database statement log matched to approved statements in aggregate, not per user.

| Question, *version and mode* | Result |
| --- | --- |
| **Does it complete analytical tasks?** *v1.3.0, live model, 308 cases* | 144 correct outcomes and 99 correct datasets (first scored: 150 and 97); direct SQL 184 and 210 outcomes, 132 and 158 datasets |
| **Does governed computation implement confirmed plans?** *V1.2.1, scripted plans* | **546/546** datasets matched an oracle; **5,663/5,663** workflows correct across all 69 measured cells |
| **Are approval boundaries preserved?** *V1.2.1, scripted; pooled reconciliation* | **96/96** runs with three simultaneous approvers executed once; no unauthorized analytical read after session start in audited runs |
| **How do source and delivered volume matter?** *V1.2.1, scripted* | **10,027,398** aggregate rows over 7 tables; governed cost 5.1–10.8× direct at the largest tier |
| **How do concurrent workloads behave?** *V1.2.1; scripted peak, live 20 consultations per level* | Peak **552.6** correct workflows/min (scripted); **3.71×** correct datasets/min at 8 live consultations |
| **What does extra orchestration cost?** *V1.2.1 E-P1 and v1.3.0* | E-P1: 2.71× the calls and 19.80× the completion tokens of direct SQL. 308 cases: 15.9k tokens per case against 2.6k and 7.9k |
| **Evidence for the business objective?** | None measured; intended value only |

Regression suite: **1,887 passed**, 3 documented skips (v1.3.0, offline CI).

### Quality, coverage and cost: the 308-case comparison

**308 cases × 3 arms = 924 initial live-model runs.** *v1.3.0 · live model Qwen3.8-27B BF16 · scripted analyst · synthetic data.* The consultant; direct SQL from the schema alone; direct SQL with the consultant's semantic context.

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

Formulas and intervals: [derived metrics](docs/evidence/DERIVED_METRICS_QB_V130.md).

- **Unfavourable:** the consultant delivered fewer correct datasets than both direct arms. A wrong-publication advantage over context-enriched SQL was not established (−3.6 points, exact p = 0.27), and some of its reduction in wrong publications accompanies lower coverage.
- **Conditional rates are descriptive.** The arms published different subsets, so the wrong share compares different cases. After correction the consultant's share (38.5%) exceeds that of SQL with context (31.7%); as first scored the two were nearly equal (31.1% and 31.7%).
- **Favourable:** it published fewer wrong datasets than schema-only SQL (−13.6 points).
- **Context mattered most:** semantic context raised direct SQL from 184 to 210 correct outcomes and cut wrong publications from 109 to 78. The experiment does not separate the effect of context from that of orchestration.
- **Cost (first scored):** 15.9k tokens and 108 s of wall time per case (means of 308 runs), against 2.6k and 16 s, and 7.9k and 15 s. Servers were shared, so the seconds are indicative.

#### Why the consultant stopped

The 87 first-scored stops on *deliver* cases (not the 89 corrected stops over all case types, which add 10 stops on *clarify* cases) fall into three groups by the trigger recorded in each run's trace ([evidence](docs/evidence/STOP_CAUSES_QB_V130.md)). The groups are not a causal decomposition and do not measure what governance costs:

- **Coverage- or plan-validity-related: 69 of 87 (79%).** The compiler refused a shape it cannot express (21); the plan was rejected after one repair, mostly a filter with no value (29); the requirement check found the plan incomplete (16); operators failed (3).
- **Verification- or clarification-related: 6 (7%).** Verification withheld the rows after execution (3, all one sign check); a clarification exchange ended without a plan (3).
- **Harness- or token-budget-related: 12 (14%).** The scripted analyst left a flow unfinished (8, re-run in the correction); the 3,000-token cap cut a plan off (4).

After the correction the deliver-case stops are 79. The classification is by recorded trigger, and the 16 requirement-check stops were not audited for false holds. The processing overhead (tokens and seconds per case, above) is a different quantity from these task failures, and the groups attribute neither to the other. **Hypothesis, not established:** broader operator and plan coverage might recover some correct deliveries without removing a control.

The results motivate narrower orchestration and broader operator coverage; they do not establish superiority. Detail: [308-case report](docs/evaluation/QUESTION_BANK_EVALUATION_V130.md) · [V1.2.1 report](docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md) · [register](docs/evidence/EVALUATION_REGISTER.md) · [claim matrix](docs/evidence/CLAIM_MATRIX.md)

## From prototype to production

**Implemented and measured:** the mechanisms above, within the stated envelopes. **Not qualified for production:** authentication and TLS, durable and multi-tenant state, atomic revocation, admission control, query-cost control, tamper-evident audit, tail-latency objectives, and any productivity claim. A per-engine limiter bounds concurrent database statements (default 4, 30 s wait, then a "busy" error); it does not bound whole consultations, model calls, probe reads, queue depth or concurrency across processes, adds no rate limiting or backpressure, and is not service-wide admission control. The [production-readiness document](docs/PRODUCTION_READINESS.md) gives a deployment architecture, readiness matrix, proposed metrics and objectives, acceptance criteria and a roadmap. Nothing in it is built.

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

[`app/`](app/) Streamlit interface · [`nl2sql/consultant/`](nl2sql/consultant/) plans, compiler, verification · [`nl2sql/qa/`](nl2sql/qa/) approval-bound gateway · [`nl2sql/`](nl2sql/README.md) other folders · [`evaluation/`](evaluation/README.md) harnesses and receipts · [`tests/`](tests/) offline tests · [`docs/`](docs/README.md) guides, [decision records](docs/adr/README.md), articles, [evidence register](docs/evidence/EVALUATION_REGISTER.md)

## Scope and limitations

- **Research scope:** one domain, synthetic data, one model; no production qualification, universal accuracy or measured analyst productivity.
- **Semantic correctness:** a requested ratio was published as a product in V1.2.1 after 13 of 13 checks passed. V1.3.0 adds a guard for column-by-column division, not a quotient operator; whether a quotient operator improves end-to-end accuracy needs fresh evaluation.
- **Evaluation limits:** one model, one run per case, a scripted analyst that approves everything, two server environments (wording and server are confounded in the sealed split), and a workload written with access to the semantic files. Aggregates are public; raw case records and held-out references are not.
- **Evidence boundaries:** no scale claim beyond the measured envelope; component experiments are separate from release evaluations.

The application, tests and harnesses were developed by the maintainer working with AI coding assistants. Separate model-based review procedures were used; these are not human peer review or independent third-party replication.

[Known limitations](docs/LIMITATIONS_AND_BOUNDARIES.md) · [Security](docs/guide/SECURITY.md) · [Data provenance](docs/release/DATA_PROVENANCE.md) · [Documentation index](docs/README.md)

Apache-2.0 ([LICENSE](LICENSE)). No original consumer-credit dataset records are distributed.
