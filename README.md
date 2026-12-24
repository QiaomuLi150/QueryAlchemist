# QueryAlchemist

[![ci](https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](.python-version)
[![Release: v1.2.1-research-prototype](https://img.shields.io/badge/release-v1.2.1--research--prototype-lightgrey.svg)](https://github.com/QiaomuLi150/QueryAlchemist/tree/v1.2.1-research-prototype)
[![Engineering articles: 4](https://img.shields.io/badge/engineering%20articles-4-orange.svg)](docs/articles/README.md)

**A conversational AI data consultant for governed dataset engineering.**

**What this shows.** A governed LLM pipeline can pass every check and still ship the wrong dataset; this repository has the evidence, the failure and the design response.

Through conversation, QueryAlchemist helps a data scientist turn an evolving modeling objective into a verified, model-ready dataset. It agrees a typed specification with the analyst, shows the exact SQL for approval, runs it read-only, checks the result and delivers the dataset with the specification behind it. It is a domain-specific research prototype, evaluated on synthetic consumer-credit-style relational data. The product is the consultant (`app/consultant_app.py`); `app/qa_app.py` is the earlier single-question interface to the engine beneath it.

### In short

1. **Problem.** Building a model's training table from bureau-style relational data takes decisions (population, grain, look-back windows, what a missing value means), and SQL that runs and returns plausible rows can still get them wrong, silently.
2. **Design.** The model proposes a typed plan; reviewed code, not the model, compiles the SQL; the analyst approves the exact statement; the result is verified against the plan before delivery.
3. **Trade-off.** It is built to stop rather than publish a dataset it cannot stand behind, and it pays for that in coverage and time.
4. **Result.** On 308 cases, the same model writing SQL directly had more correct outcomes (184 and 210 against 144) and delivered more correct datasets (132 and 158 against 99). The consultant published fewer wrong datasets than SQL written from the schema alone (67 against 109), but not clearly fewer than SQL written with the consultant's own context layer (78), at several times the cost per correct case.
5. **Lesson and next step.** On this bank and model, most of the protection came from the context layer (table meanings, grain, null rules), which any SQL generator can use. Next: a quotient operator and narrower stops on precisely worded requests, where most of the lost answers are ([details](docs/evaluation/QUESTION_BANK_EVALUATION_V130.md)).

![Outcome of each of the 308 cases for the consultant, as first scored and after the harness correction, and for two direct-SQL arms](figures/fig10_question_bank_outcomes.svg)

[Problem](#the-problem) · [Contributions](#engineering-contributions) · [Architecture](#architecture) · [Results](#evaluation-highlights) · [Articles](#engineering-articles) · [Repo map](#repository-map) · [Demo](#application-demonstration) · [Quick start](#quick-start-and-reproduction) · [Limitations](#scope-and-limitations)

- **Built:** typed dataset specifications agreed in conversation; SQL compiled by reviewed code, not the model; exact-statement approval; read-only execution; verification against the confirmed plan; reproducible delivery.
- **Measured:** data-plane scaling to 10,027,398 rows; scripted control-plane concurrency; real-model serving and concurrent consultations; a 308-case head-to-head against the same model writing SQL directly.
- **Found:** growing the source data tenfold raised governed latency 1.56 to 2.14 times at about 1,000 delivered rows (scripted, offline); model inference is the likely limit under concurrency; and one dataset that passed every check yet was wrong for the request. Against the same model writing SQL directly, the consultant got fewer of 308 cases right and published fewer wrong datasets only than SQL written without its context layer, so on this bank most of the protection came from that layer.
- **Articles:** [Beyond Text-to-SQL](docs/articles/01_inside_queryalchemist.md) · [Scaling Governed Analytics to Ten Million Records](docs/articles/02_scaling_the_data_plane.md) · [Scaling an LLM Analytics System](docs/articles/03_high_concurrency_llm_analytics.md) · [When Verified SQL Is Still Wrong](docs/articles/04_versioned_intent_contracts.md)

## How this was built and checked

The application, its tests and the evaluation harnesses were developed by the maintainer working with AI coding assistants. The independent review was not a human peer review and not a third-party replication: it used automated, model-based procedures kept separate from development (the workload, held-out references and scoring were sealed before execution, and the developers never saw the references). The project was developed in a private repository; this repository is the public release snapshot of V1.2.1.

## The problem

Before a model is trained, a data scientist turns an objective ("which customers might struggle to repay?") into a table, and every step is a decision: the **population** (who is in, who is held out), the **observation grain** (one row per applicant, not per credit), how each **feature** is aggregated, the **historical window** it may look back over (never past the event it predicts) and what a **missing value** means (no bureau record: NULL or zero?). The decisions are iterative, and a changed requirement invalidates earlier work.

Single-turn text-to-SQL answers one question with one query and keeps no agreed specification. A revised requirement leaves earlier SQL and datasets in place, and a statement that runs and returns plausible rows can still have changed the grain, leaked future history or turned a zero into a NULL. QueryAlchemist is designed to make the dataset specification, not the query, the object the conversation produces: the model proposes typed plans, reviewed code writes the SQL, and the analyst confirms the plan and approves the exact statement.

## Engineering contributions

Engineering decisions, not claims of novelty or superiority. Each entry says what the mechanism achieves and where it stops.

- **Conversational dataset specification.** The objective becomes a typed plan (population, grain, column sources, aggregations, historical windows, missing-value rule), each column tied to the analyst's own words. *Limit:* the operator vocabulary is small by design; a per-row quotient, for one, cannot be expressed. [Article 1](docs/articles/01_inside_queryalchemist.md)
- **Interpretation separated from execution.** The model proposes one typed action per call and executes nothing; by default it writes none of the delivery SQL (an opt-in model-SQL route is off and sits behind the same approval). *Limit:* only the plan check and the analyst stop a wrong but representable plan. [ADR-0001](docs/adr/0001-separate-planning-from-computation.md)
- **Versioned intent contracts.** Each change to a plan's core makes dependent SQL and datasets stale; a requirement is superseded only by a revision the analyst confirms, never by a model turn. *Limit:* implemented for typed period edits only. [Article 4](docs/articles/04_versioned_intent_contracts.md#what-the-contract-does-implement)
- **Governed SQL and authorization.** A single-use approval bound to the exact statement, schema, principal and session; a read-only role with a statement timeout and row cap; reads reconciled with approved statements. *Limit:* reconciliation is in aggregate, not per principal, and session-start sampling sits outside the gate. [Authorization boundary](docs/authorization/BOUNDARY.md)
- **Verification and reproducible delivery.** Delivered rows are recomputed from the confirmed plan and a failing result is withheld; delivery is the dataset, its SQL and a specification of the plan, checks and approval. *Limit:* the data match the plan, not necessarily what the analyst meant. [SQL engine guide](docs/guide/SQL_ENGINE.md)
- **Layer-by-layer scalability.** The data plane, the control plane and model serving are measured separately; in the first two, a result counts only if the delivered dataset equals an independent oracle. *Limit:* tested ranges only. [Article 2](docs/articles/02_scaling_the_data_plane.md), [Article 3](docs/articles/03_high_concurrency_llm_analytics.md)
- **Failure analysis.** Stopped attempts, corrected benchmarks and a repair that failed its promotion criteria are published with the results. [Evaluation report](docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md)

## Architecture

![System architecture: model-assisted interpretation with a review loop produces a versioned intent contract; deterministic code compiles, approves, executes, verifies and delivers](docs/articles/figures/article1/a1_architecture_article.png)

The model interprets: it proposes one typed action per model call in a loop where the analyst reviews, revises and confirms. Once the contract is confirmed, deterministic code compiles the SQL, binds the approval, executes read-only and verifies, against the confirmed contract and not against what the analyst meant. Nine [decision records](docs/adr/) give the reasoning and the alternatives rejected, for example [planning separate from computation](docs/adr/0001-separate-planning-from-computation.md), [one approval-bound execution gateway](docs/adr/0002-approval-bound-gateway.md) and [no automatic semantic repair loop](docs/adr/0006-narrow-checking-no-repair-loop.md). See also [`CONSULTANT.md`](docs/CONSULTANT.md) and the component-level [`fig0_architecture.png`](figures/fig0_architecture.png).

## Evaluation highlights

All results are on synthetic data. Those above the head-to-head subsection are from the frozen application (V1.2.1) and derive from the raw receipts shipped here; the head-to-head ran on v1.3.0 (`main`). Each is labelled *scripted* (no model latency) or *real model* (a live model on one shared GPU, small samples); the two are never combined.

- **Data plane (scripted, offline).** 546 of 546 runs delivered a dataset equal to an independent pandas oracle, on synthetic databases of up to 10,027,398 rows over 7 tables. Growing the database tenfold at about 1,000 delivered rows raised governed latency 1.56 to 2.14 times; delivering 211 times more rows raised it 4.3 to 8.8 times. The governed path costs 51 to 83 times direct execution at the smallest tier and 5.1 to 10.8 times at the largest, because of a fixed floor; at the largest delivered size verification is the largest stage for the multi-table and temporal plans. Pinning numeric-library threads cut CPU 2.5 to 5.6 times. Figures: [Article 2](docs/articles/02_scaling_the_data_plane.md).
- **Control plane (scripted model).** 5,663 of 5,663 workflows correct with 0 isolation violations; 552.6 correct workflows per minute at 8 processes and 32 sessions, a control-plane figure and not model throughput. [Article 3](docs/articles/03_high_concurrency_llm_analytics.md)
- **Real model (shared GPU, small samples).** Served alone, aggregate output rose from 27.6 to 86.4 tokens per second from 1 to 8 clients as the time to the first token grew. Whole consultations delivered 0.34, 0.96 and 1.28 correct datasets per minute at 1, 4 and 8 in flight (3.71 times sequential); inference is the likely limit, and nothing above 8 was measured.
- **Authorization and verification.** Three simultaneous approvers produced one execution in 96 of 96 runs (scripted). No unauthorized analytical read after session start was found in the audited runs (reconciled in aggregate, not per principal; about 47 session-start catalogue samples per session are reported separately). Verification withheld one wrong result and passed one wrong dataset: a requested ratio published as a product after 13 of 13 checks. [Article 4](docs/articles/04_versioned_intent_contracts.md)

![Real-model correct datasets per minute and call latency at 1, 4 and 8 concurrent consultations](docs/articles/figures/article3/a3_fig9_workflows.png)

*Real model, one shared GPU, one run per level; 19 of 20 consultations had the same outcome class at every level.*

### Head-to-head against direct SQL (real model, v1.3.0, 308 cases)

**The same model writing SQL directly gets more cases right than the consultant, and once it is given the consultant's context text it publishes about as few wrong datasets.** Three arms ran a 308-case question bank (86 dev, 222 sealed) with one model (Qwen3.8-27B, BF16, temperature 0, one run per case) and a scripted analyst: **A0**, the consultant; **B**, the same model writing SQL from the schema alone; **B+ctx**, the same with the consultant's catalogue and semantics text.

| All 308 cases | A0, as first scored | A0, harness-corrected | B direct | B+ctx direct + context |
|---|---|---|---|---|
| Correct outcome (dataset delivered or rightly stopped) | 150 | 144 | 184 | 210 |
| of which a correct dataset delivered | 97 | 99 | 132 | 158 |
| Stopped where a dataset was expected | 104 | 89 | 12 | 10 |
| Wrong dataset published | 47 | 67 | 109 | 78 |
| Right data, but the required question not asked | 7 | 8 | 3 | 10 |
| No wrong dataset published | 85% | 78% | 65% | 75% |

**How to read the outcomes.** A *correct outcome* is either a correct dataset delivered (on deliver and clarify cases) or a correct stop (on cases where nothing should be published). A *wrong publication* is a published dataset that does not equal the reference, or any dataset published on a case where nothing should be. A *clarify miss* is a published dataset that equals the reference but came without the question the case required first. Neither a wrong publication nor a clarify miss is acceptable behaviour; they are counted apart because only the first hands over wrong data.

The first-scored column is the pre-registered result. The scripted analyst had left 33 consultant flows unfinished (an offered option never picked, a side query never approved); completing them is the harness correction, and for sealed cases it is a correction, not a new sealed result.

- **Statistics.** On the sealed split's 148 paired deliver cases, exact McNemar tests favour the direct arms, with or without the correction: 22 cases only A0 got right against 41 only B got right (p = 0.023), and 10 against 48 for B+ctx (p < 0.0001). After the correction, a bootstrap over the 204 intents puts A0's wrong publications 13.6 points below B (95% interval -19.7 to -7.2) and 3.6 points below B+ctx (-9.4 to +2.3, exact p = 0.27), and its correct outcomes 13.0 and 21.4 points below. No correction for multiple tests.
- **Wording decides much of it.** On precisely worded requests the direct arms are near-perfect (96 and 100 of 104 correct) and the consultant stopped on 45 of 104 (as first scored). On loosely worded requests the direct arms often publish a plausible dataset that means something else.
- **Where it loses.** Division words (1 of 25 correct, against 15 and 17), per-row quotients (0 of 11) and ratios of totals (1 of 10), which its operators cannot yet express (as first scored). Its caution helps on month-0 leakage cases (no wrong dataset, against 6 each for the direct arms).
- **Approving everything has a cost.** Completing the unfinished flows under an approve-everything policy made the consultant publish on 8 cases where nothing should be published (5 after its own warning), and 9 of 10 approved side queries returned the wrong shape.
- **Cost.** As first scored, 32.6k tokens and about 222 s per correct case, against 4.4k tokens and 27 s (B) and 11.6k tokens and 22 s (B+ctx), on shared servers.

*Limits:* synthetic Home Credit-style data; a bank written by an AI session that had read the consultant's semantics files; one model, one run per case, and replays that are not bit-identical; a scripted analyst who approves whatever the consultant plans; side-query results scored as published; in the sealed split, wording is confounded with which of two servers ran the case (the single-server dev run shows the same pattern); 4 of the consultant's 87 first-scored deliver-case stops came from the 3,000-token cap. The maintainer hand-checked the 40-case spot check, the model-judged rubric verdicts and the 195 clarifying-question rows and changed no outcome. Full results: [question-bank evaluation](docs/evaluation/QUESTION_BANK_EVALUATION_V130.md).

The [evidence register](docs/evidence/EVALUATION_REGISTER.md) lists every experiment with its evidence class, denominators and limits, including stopped first attempts; the [evaluation report](docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md) gives methods, statistics and threats to validity.

## Engineering articles

1. **[Beyond Text-to-SQL: Building a Conversational AI Data Consultant](docs/articles/01_inside_queryalchemist.md)** · 17 min read<br>Why a modeling dataset is more than one query, and how the pipeline separates interpretation from execution.
2. **[Scaling Governed Analytics to Ten Million Records](docs/articles/02_scaling_the_data_plane.md)** · 13 min read<br>What the path from a compiled statement to a delivered file costs as source volume and delivered volume grow separately: a fixed floor, one verification check that reads source data, and a threading effect on CPU.
3. **[Scaling an LLM Analytics System: From Serving Throughput to Correct Dataset Delivery](docs/articles/03_high_concurrency_llm_analytics.md)** · 14 min read<br>Three layers of "throughput" with different denominators, a benchmark that failed on its own token caps, and why eight concurrent consultations scaled sublinearly.
4. **[When Verified SQL Is Still Wrong: Engineering Versioned Intent Contracts](docs/articles/04_versioned_intent_contracts.md)** · 16 min read<br>A ratio computed as a product passed 13 of 13 checks and was published: the recorded trace, five layers of correctness, what the contract does and does not cover, and a repair that failed its promotion criteria.

The [articles page](docs/articles/README.md) lists all four; every number in them is traced to a shipped record in the [evidence trace](docs/articles/EVIDENCE_TRACE.md). The [first edition](docs/articles/first_edition/) of the articles and its generator are preserved; [how the articles are maintained](docs/articles/EDITORIAL_WORKFLOW.md).

## Repository map

- **Design rationale:** [`docs/adr/`](docs/adr/), [`docs/CONSULTANT.md`](docs/CONSULTANT.md), [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) (the question-answering engine beneath the consultant).
- **Core implementation:** [`nl2sql/m22/`](nl2sql/m22/) is the consultant (typed actions in `consultant.py` and `service.py`, plan versions in `workspace.py`, reviewed SQL operators in `compile.py`, the verifier in `verify.py`; `m22` is a development milestone label); [`nl2sql/qa/`](nl2sql/qa/) is the approval-bound execution gateway; [`app/consultant_app.py`](app/consultant_app.py) is the product's Streamlit interface (`app/qa_app.py` is the earlier single-question interface to the engine in `nl2sql/qa/`).
- **Tests:** [`tests/`](tests/) holds the offline suite, 1,889 tests collected on `main`, 1,886 passing and 3 skipped for documented reasons (1,875 collected at the release tag), on embedded PostgreSQL with no model; it runs in CI. The contract's regression tests include [`test_v121_corrections.py`](tests/test_v121_corrections.py), [`test_m26f.py`](tests/test_m26f.py) and [`test_m22_4r1.py`](tests/test_m22_4r1.py).
- **Methodology and results:** the [evaluation report](docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md), the [claim matrix](docs/evidence/CLAIM_MATRIX.md), and the raw receipts and harnesses in [`evaluation/`](evaluation/).
- **Reproduction and limits:** [`docs/REPRODUCE.md`](docs/REPRODUCE.md) by tier, [`docs/LIMITATIONS_AND_BOUNDARIES.md`](docs/LIMITATIONS_AND_BOUNDARIES.md). Everything else: the [documentation index](docs/README.md) and the [manifest](MANIFEST.md).

## Application demonstration

The screens are the real Streamlit application on a synthetic lending database, driven by a **scripted model** that replays fixed replies. They show what the application does with a proposal, not how a live model behaves (that is measured above). An analyst moves from an objective to a delivered dataset in three steps: **define the dataset, review the SQL, receive the dataset**.

![Panel 1, define the dataset: objective, feasibility assessment and typed specification](docs/demo/screenshots/panels/demo_1_define_the_dataset.png)

*The analyst states an objective. The application separates what the data supports from what it does not and proposes a typed specification, each column carrying the analyst's own words.*

![Panel 2, review the SQL: the exact statement, its conditions and the bound approval](docs/demo/screenshots/panels/demo_2_review_the_sql.png)

*Reviewed operators, not the model, write the statement; the approval is bound to it. The statement has not run and no analytical read of the source tables has occurred (session-start catalogue sampling is separate). Long statements scroll sideways.*

![Panel 3, receive the dataset: the dataset, its checks and what they do not show](docs/demo/screenshots/panels/demo_3_receive_the_dataset.png)

*The dataset arrives with its checks and the application's own caveat that they do not show the definitions match what the analyst meant.*

The [application walkthrough](docs/demo/APPLICATION_WALKTHROUGH.md) adds revision, stale approvals, an unsupported objective and a known semantic failure; four scripted demonstrations are in [`demo/transcripts/`](demo/transcripts/).

## Quick start and reproduction

```bash
git clone https://github.com/QiaomuLi150/QueryAlchemist.git
cd QueryAlchemist
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python demo/run_demos.py               # four scripted demonstrations, about a minute
python scripts/release/demo_offline.py A   # interactive: the journey shown above (scripted model); open the printed URL, Ctrl-C to stop
python -m pytest -q tests/test_v121_corrections.py
```

Run as a non-root user; nothing above needs a GPU or a model (the model-backed configuration needs an OpenAI-compatible endpoint you provide: [`INSTALL.md`](docs/guide/INSTALL.md)). `app/` and `nl2sql/` are no longer byte-identical to the frozen V1.2.1 runtime (commit `fdd33505765ec67db6b374878a905a2c0ecc652a`): version 1.3.0 on `main` adds a lint-only cleanup (19 files, no behaviour change) and an operator guard in `nl2sql/m22/consultant.py` that stops a plan column asking to divide one column by another; the release tag is byte-identical to the frozen commit ([`RELEASE_IDENTITY.json`](RELEASE_IDENTITY.json)); held-out references are not distributed. The reproduction guide, by tier, is [`docs/REPRODUCE.md`](docs/REPRODUCE.md). The evaluation harness checks those frozen-runtime hashes, so run it from the source archive of the release tag `v1.2.1-research-prototype`, not from `main`.

## Scope and limitations

- **A domain-specific research prototype** on a consumer-credit-style schema and synthetic data. It is not a general text-to-SQL system and has not been qualified for production; no productivity improvement has been measured.
- **Verified is not the same as correct.** In one live case a column requested as a ratio ("divided by") was published as a product after passing 13 of 13 checks: they compare the computation with the confirmed plan, not the plan with the analyst's words, and this version has no per-row quotient ([Article 4](docs/articles/04_versioned_intent_contracts.md), [walkthrough](docs/demo/APPLICATION_WALKTHROUGH.md#4-a-verified-dataset-that-is-wrong-for-the-request)).
- **Fewer right datasets, and on this bank the safety is mostly the context layer.** Against the same model writing SQL directly, the consultant (v1.3.0) delivered 99 correct datasets of 308 against 132 and 158. It published fewer wrong datasets than SQL from the schema alone (67 against 109) but not clearly fewer than SQL given its context text (78). It stops too often, above all on division and ratio requests ([question-bank evaluation](docs/evaluation/QUESTION_BANK_EVALUATION_V130.md)).
- **Shared evidence, tested ranges only:** one model, one run per case, on shared GPUs. Nothing was measured beyond 32 sessions, 8 processes, 8 concurrent real-model consultations or 10,027,398 aggregate rows.
- **Disclosed, not fixed:** the frozen V1.2.1 has ten known limitations, listed with the precise authorization-boundary wording in [`LIMITATIONS_AND_BOUNDARIES.md`](docs/LIMITATIONS_AND_BOUNDARIES.md).

*Licence: Apache-2.0 ([LICENSE](LICENSE)). The schema is modeled on a public consumer-credit dataset; no original data is distributed ([data provenance](docs/release/DATA_PROVENANCE.md)).*
