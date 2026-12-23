# QueryAlchemist

**A conversational AI data consultant for governed dataset engineering.**

Through conversation, QueryAlchemist helps a data scientist turn an evolving modeling objective into a verified, model-ready dataset. It agrees a typed specification with the analyst, shows the exact SQL for approval, runs it read-only, checks the result and delivers the dataset with the specification behind it. It is a domain-specific research prototype, evaluated on synthetic consumer-credit-style relational data.

[Demonstration](#application-demonstration) · [Architecture](#architecture-and-engineering-design) · [Evaluation](#evaluation-and-scalability) · [Articles](#engineering-articles) · [Quick start](#quick-start-and-reproduction) · [Limitations](#scope-and-limitations)

## Motivation

Before any model is trained, data scientists work out what data exists, who is in the population, how a row is defined and which features may look back in time. The work is iterative: a changed requirement means redoing earlier work.

QueryAlchemist supports that process through continuous conversation instead of translating one question into one query. In single-turn text-to-SQL the model writes the SQL and the user reads a result. Here the model proposes typed plans, reviewed code writes the SQL, and the analyst confirms the plan and approves the exact statement.

## Application demonstration

The screens are the real Streamlit application on a synthetic lending database, driven by a **scripted model** that replays fixed replies. They show what the application does with a proposal, not how a live model behaves (that is measured under [Evaluation](#evaluation-and-scalability)).

**Define the dataset → Review the SQL → Receive the dataset**

![Panel 1, define the dataset: the objective, the feasibility assessment and the typed specification with each column tied to the user's own words](docs/demo/screenshots/panels/demo_1_define_the_dataset.png)

*The analyst states an objective. The application separates what the data supports from what it does not and proposes a typed specification, each column carrying the analyst's own words.*

![Panel 2, review the SQL: the exact statement, the conditions it applies and the approval bound to it](docs/demo/screenshots/panels/demo_2_review_the_sql.png)

*Reviewed operators, not the model, write the statement; the approval is bound to it. The statement has not run and no analytical read of the source tables has occurred (session-start catalogue sampling is separate). Long statements scroll sideways.*

![Panel 3, receive the dataset: the published dataset, the checks that passed and the application's statement of what they do not show](docs/demo/screenshots/panels/demo_3_receive_the_dataset.png)

*The dataset arrives with its checks and the application's own caveat that they do not show the definitions match what the analyst meant.*

The [application walkthrough](docs/demo/APPLICATION_WALKTHROUGH.md) adds revision, stale approvals, an unsupported objective and a known semantic failure.

## Architecture and engineering design

![QueryAlchemist system architecture: a model-assisted interpretation stage with an iterative review loop produces a versioned intent contract; deterministic application code compiles, approves, executes, verifies and delivers](figures/fig0b_architecture_overview.png)

The model interprets: it proposes one typed action per model call in a loop where the analyst reviews, revises and confirms. Once the contract is confirmed, deterministic code compiles the SQL, binds the approval, executes read-only and verifies; the model writes none of the SQL on this path. Verification checks a dataset against the confirmed contract, not against what the analyst meant. Detail: [`fig0_architecture.png`](figures/fig0_architecture.png), [SVG](figures/fig0b_architecture_overview.svg).

Engineering decisions, not claims of novelty or superiority:

- **Structured planning:** typed actions over the catalog the user may read ([Article 1](docs/articles/01_inside_queryalchemist.md#4-design-and-implementation)).
- **Plan versions and confirmed intent:** each plan change is a new version that makes dependent SQL and datasets stale. The analyst's stated requirement is superseded only by a revision the analyst confirms; a model turn can propose one, never confirm it ([Article 4](docs/articles/04_versioned_intent_contracts.md#4-design-and-implementation)).
- **Deterministic compilation:** reviewed operators write the SQL; the verifier recomputes from structured fields ([SQL engine](docs/guide/SQL_ENGINE.md)).
- **Approval and execution:** a single-use approval bound to the exact SQL, schema, principal and session and voided when the contract changes; read-only execution, with reads reconciled to approved statements and application-initiated reads reported separately ([walkthrough](docs/demo/APPLICATION_WALKTHROUGH.md#2-revising-a-requirement-and-the-stale-approval), [authorization boundary](docs/authorization/BOUNDARY.md)).
- **Separate scalability layers:** data plane, control plane and inference measured on their own ([Article 2](docs/articles/02_scaling_the_data_plane.md), [Article 3](docs/articles/03_high_concurrency_llm_analytics.md)).

## Evaluation and scalability

All results are from the frozen application (V1.2.1) on synthetic data, derived from raw receipts shipped here.

<table>
<tr>
<td><b>10,027,398</b><br>synthetic source rows in aggregate across 7 tables<br><i>offline, data plane</i></td>
<td><b>546 / 546</b><br>correct data-plane benchmark runs, deterministic plans<br><i>offline, data plane</i></td>
</tr>
<tr>
<td><b>552.6</b><br>correct scripted workflows per minute at 8 processes and 32 sessions<br><i>scripted model, <b>control plane only</b></i></td>
<td><b>3.71×</b><br>correct-dataset throughput at 8 concurrent real-model consultations, relative to sequential<br><i>live model, one shared GPU</i></td>
</tr>
</table>

**Against direct LLM-to-SQL** (the same model writing the SQL directly, on the same sealed workload of 24 consultations, 20 of them supported):

| Metric | QueryAlchemist | Direct LLM-to-SQL |
|---|---|---|
| Correct supported cases | 14/20 | 19/20 |
| Incorrect publications | 1/24 | 1/24 |
| Model calls, completion tokens (supported cases) | 2.7×, 19.8× | 1×, 1× |

**No correctness advantage was established.** Where the two differed, direct SQL alone was correct on 6 cases and QueryAlchemist alone on 1 (exact p = 0.125), and QueryAlchemist used materially more inference: over all 24 consultations, 2.25× the calls and 15.6× the completion tokens. Neither superiority nor equivalence is claimed.

![Data-plane latency versus source volume for four plan families, governed and direct, up to 10,027,398 source rows](figures/readme_excerpts/readme_fig1_data_plane.png)

*Governed latency rises gently with source volume. Across the 10,027,398-row tier it is 0.6 to 12 s, 5 to 11 times direct execution.*

| Concurrent real-model consultations | 1 | 4 | 8 |
|---|---|---|---|
| Correct datasets per minute | 0.3438 | 0.9624 | 1.2763 |
| Relative to sequential | 1.00× | 2.80× | 3.71× |

![Real-model correct datasets per minute and model-call latency at 1, 4 and 8 concurrent consultations](figures/readme_excerpts/readme_fig9_concurrency.png)

*19 of 20 consultations had the same outcome class at every level. Nothing above 8 concurrent consultations was measured.*

The evidence comes in four classes that are not interchangeable:

| Class | What was measured | Model |
|---|---|---|
| Offline deterministic data plane | Latency and correctness of the approved-to-delivered path against data volume | scripted plans |
| Scripted-model control plane | Application scalability: 5,663 of 5,663 workflows correct, 0 isolation violations | scripted model |
| Live provider serving | The model server alone, replaying recorded requests: 27.6 to 86.4 output tokens/s from 1 to 8 clients | live model, shared GPU |
| Live application workflows | Whole consultations: the comparison and concurrency results above; an earlier compact-journey run, 1.12 to 3.92 correct workflows/min from 1 to 4 | live model, shared GPU |

**Limits.** Synthetic data; 24 consultations, one run per case and level, on one GPU shared with other jobs at full utilization. Application-initiated reads outside the approval gate (about 47 bounded sampling reads per session) are reported separately, and the concurrency audit reconciles reads wave by wave (pooled), not per principal. Stopped first attempts are published. The independent review used automated, model-based procedures kept separate from development (workload, held-out references, comparator and scoring sealed before execution; references never seen by the developers). It was not human peer review or independent third-party replication. Methods and statistics: [`COMPREHENSIVE_EVALUATION_REPORT.md`](docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md).

## Engineering articles

1. **[Beyond Text-to-SQL: Building a Conversational AI Data Consultant](docs/articles/01_inside_queryalchemist.md)**<br>What it takes to deliver a model-ready dataset through conversation, and how that design compared with asking the same model for SQL.
2. **[Scaling Governed Analytics to Ten Million Records](docs/articles/02_scaling_the_data_plane.md)**<br>How cost and correctness of the approved-to-delivered path change with data volume, up to 10,027,398 rows in aggregate.
3. **[Scaling an LLM Analytics System: From Serving Throughput to Correct Dataset Delivery](docs/articles/03_high_concurrency_llm_analytics.md)**<br>What limits correct datasets per minute (application, model server or both) and how to measure each layer separately.
4. **[When Verified SQL Is Still Wrong: Engineering Versioned Intent Contracts](docs/articles/04_versioned_intent_contracts.md)**<br>What a multi-turn dataset request must preserve, and what "verified" does and does not establish.

## Quick start and reproduction

```bash
git clone https://github.com/QiaomuLi150/QueryAlchemist.git
cd QueryAlchemist
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python showcase/run_demos.py               # four scripted demonstrations, about a minute
python scripts/release/demo_offline.py A   # the journey shown above (scripted model)
python -m pytest -q tests/test_v121_corrections.py
```

Run as a non-root user; nothing above needs a GPU or a model (the model-backed configuration needs an OpenAI-compatible endpoint you provide: [`INSTALL.md`](docs/guide/INSTALL.md)). Reproduce by tier: [`REPRODUCE.md`](docs/REPRODUCE.md). Raw receipts and harnesses: [`evaluation/`](evaluation/). Claims: [claim matrix](docs/evidence/CLAIM_MATRIX.md). Contents: [manifest](MANIFEST.md). `app/` and `nl2sql/` are byte-identical to commit `fdd33505765ec67db6b374878a905a2c0ecc652a` ([`RELEASE_IDENTITY.json`](RELEASE_IDENTITY.json)); held-out references are not distributed.

## Scope and limitations

- **A domain-specific research prototype** on a consumer-credit-style schema and synthetic data. It is not a general text-to-SQL system and has not been qualified for production; no productivity improvement has been measured.
- **Verified is not the same as correct.** In one live case a column requested as a ratio ("divided by") was published as a product after passing 13 of 13 checks: they compare the computation with the confirmed plan, not the plan with the analyst's words, and this version has no per-row quotient ([Article 4](docs/articles/04_versioned_intent_contracts.md), [walkthrough](docs/demo/APPLICATION_WALKTHROUGH.md#4-a-verified-dataset-that-is-wrong-for-the-request)).
- **Small, shared evidence:** 20 supported cases, one run each, a shared GPU, and no correctness advantage over direct LLM-to-SQL.
- **Disclosed, not fixed:** the frozen V1.2.1 has ten known limitations, listed with the precise authorization-boundary wording in [`LIMITATIONS_AND_BOUNDARIES.md`](docs/LIMITATIONS_AND_BOUNDARIES.md).

*Licence: Apache-2.0 ([`LICENSE`](LICENSE)). The schema is modeled on a public consumer-credit dataset; no original data is distributed ([`docs/DATA_PROVENANCE.md`](docs/DATA_PROVENANCE.md)).*
