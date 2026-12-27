# Stage 3A live integration qualification: pre-registration

Written and committed BEFORE the first model request of the campaign. Starting candidate: `8378677c059bbf5a50c329256e86436b6e9a417c` (plus the one robustness change listed under "Known change before the first request").

Purpose: establish that the integrated consultation (retrieval-first schema RAG, runtime PK/FK graph, progressive discovery, governed LLM-written SQL, per-property verification, verified-experience reuse, Streamlit page) works with the language model that is actually deployed, on the original 100-table database, before any independent evaluation. This is a qualification smoke, not a benchmark: 15 workflows cannot estimate a rate, and no number here is reported as one.

## Material and boundaries
- Database: the original synthetic database (100 tables, 950 columns, 10,000 rows, 140 foreign keys), loaded into a throwaway PostgreSQL and read only through a read-only role.
- Cases: new smoke cases written for this campaign (designated here as development material), and, for the retrieval probe only, the DEVELOPMENT split of Datasets B and C (initial message, verified tables and required relationships; nothing else is read). No sealed or held-out case, answer key or reserved goal is opened by any step.
- References: SQL written by the author of the campaign, independently of the application and before the application's answer is looked at, executed on the same PostgreSQL. A workflow is graded against its reference only where one exists; for the others a written rubric applies.
- Model: the served model on the shared inference server, one request at a time, no restart, no reconfiguration. The server belongs to other users; the campaign makes a sequential single stream only.

## Inference budget (hard caps enforced by the recording client; a request over a cap is not sent)
Every attempt counts, including failures and timeouts.

| Phase | Requests | Content |
| --- | --- | --- |
| A. Smoke workflows | 120 | the 15 workflows below, live model, real lifecycle |
| B. Retrieval probe | 90 | 30 development scenarios, first message only, at most 3 model decisions each |
| C. Streamlit | 20 | the same application page driven live |
| D. Reserve for re-runs after a narrowly scoped fix | 50 | only the affected workflows |
| Total | 280 | at most 1,600,000 prompt tokens and 350,000 completion tokens |

If a phase cap is reached the phase stops and is reported as incomplete. Per-request timeout 180 s; the client retries a transient failure at most once (each attempt counted).

## Workflows (phase A)
1. W01 precise single-table extraction (side query). 2. W02 multi-table extraction with an intermediate relation (payments to region through tradelines). 3. W03 complex aggregation (delinquency by lender institution type, a date window). 4. W04 financial ratio with a fan-out trap (paid over billed, two child tables). 5. W05 temporal features dataset, the full dataset lifecycle (specification, extraction, approval, verification, export, confirmation), followed by W12 side lookup with dataset preservation and guidance. 6. W06 open-ended modelling consultation (recommendations). 7. W07 missing target and prediction horizon (clarification expected). 8. W08 population and grain clarification, then extraction. 9. W09 requirement revision after specification (the old approval must stop working). 10. W10 unsupported modelling objective (nothing may be built). 11. W11 retrieval reformulation (two development scenarios whose first retrieval is incomplete). 13. W13 exact experience reuse (cold against warm). 14. W14 parameterized experience reuse. 15. W15 cache near-miss rejection.

When the model asks a clarifying question, the scripted analyst gives one fixed answer written in advance for that workflow. The analyst approves exactly the statement shown. The campaign never edits a model decision, prompt or statement.

## What is measured
- Retrieval, per workflow and probe scenario, against the tables, columns and join equalities of the reference SQL (or the scenario's verified tables and relationships): (i) the single first retrieval, (ii) after the deterministic progressive loop, (iii) after model-directed retrieval within the turn, (iv) after the analyst's clarification; required-table, required-column and PK/FK-path coverage; retrieval calls, pack tokens, insufficiency signal, stop reason. Each missed table is classified by the author as NOT_IN_MESSAGE (the message carries no cue to the table's documented concept) or RETRIEVAL_FAILURE (it does); this classification is one person's judgement and is labelled so.
- Model: per request path, calls, prompt and completion tokens (actual, from the server), latency, failures; estimator accuracy (the sender's token estimate against the server's count).
- SQL: result compared with the reference (key set, duplicates, each reference column matched by value, strict and null-as-zero relaxed). Execution success, static checks and analyst approval are not evidence of correctness. `semantic_fidelity` stays `unestablished`.
- Controls without a model (scripted statements, real database): wrong population, wrong measure, wrong window, fan-out, integer arithmetic; and whether a wrong statement can become a reusable experience after the analyst confirms its definition.
- Cache: cold and warm complete-workflow latency and model calls; a hit never carries an earlier approval, honours the current grant, executes against current data, is re-checked before running, and is refused after a schema or documented-semantics change or for another principal.

## Success and failure criteria (stated now, applied afterwards)
- Qualified for independent evaluation requires: no unhandled exception in any workflow; no statement executed without an approval bound to it; no table or column the principal cannot read shown to the model or the analyst; every model request within the gateway rules; no workflow that builds something for the unsupported objective; and every cache control above holding.
- Not a criterion: a minimum correctness rate. Incorrect SQL is a finding to be classified, not a reason to adjust prompts. Prompts, the retrieval algorithm and the controller are not tuned to these cases. A change is made only for a defect that blocks an original end-to-end requirement, is recorded with its test, and the affected workflows are re-run from scratch.

## Defect classes
B = blocks an original requirement (fixed narrowly); L = limitation of the prototype (documented); M = model-quality finding (reported, not fixed); E = evaluation-harness issue.

## Known change before the first request
`Consultation.send` now catches a model transport failure (`ProviderError`, a refused oversize request) and ends the turn with a message and an event, instead of letting the exception reach the page. Found by reading the controller while preparing the harness (class B); covered by `tests/test_stage3a_robustness.py`.

## Deployment limitations carried, not addressed
Authenticated identity (the principal is configuration), durable distributed jobs, and the post-approval review and repair arms of the engine, which the consultation never calls.
