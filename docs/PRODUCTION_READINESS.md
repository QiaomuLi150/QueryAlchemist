# From research prototype to production: deployment architecture, operational constraints and acceptance criteria

> [!NOTE]
> **Historical (v1.x).** This page describes the earlier seven-table consultant (`app/consultant_app.py`, `nl2sql/consultant/`) evaluated on a Home Credit-style synthetic sample. It is kept for the record and for reproducing v1.x results. The current system is described in [the system design](SYSTEM_DESIGN.md).

QueryAlchemist is a research prototype. This page does not describe a deployed service and does not claim production readiness. It states what a deployment would have to add, what the existing evidence already says about each requirement, and the acceptance criteria that would have to be met before anyone relied on the system. Everything marked *proposed* is a proposal that has not been built, tested or evaluated.

How to read the labels: **measured** means a result in the [evaluation register](evidence/EVALUATION_REGISTER.md) or the [308-case report](evaluation/QUESTION_BANK_EVALUATION_V130.md), with its version and workload; **implemented** means present in the code and covered by tests; **proposed** means neither. V1.2.1 and v1.3.0 results are never combined.

## 1. Intended deployment scenario

The environment the design is aimed at, not one in which it runs:

- an enterprise data science group with **authenticated analysts**;
- **governed relational databases** exposed through a read-only role scoped to what each analyst may see;
- a **domain semantic catalog** (definitions, grain, temporal conventions, missing-value rules) maintained by data owners;
- **potentially sensitive data**, so the model endpoint is an approved, contractually trusted service;
- **many concurrent consultations**, each long-lived (minutes) and dominated by model latency;
- **auditable delivery**: every dataset can be traced to a plan, a statement, an approver and a verification result.

The unit of work is a consultation that ends in an approved, verified dataset or a recorded refusal. That makes the operating metrics different from those of a single-turn SQL service: the interesting quantities are completed, correct datasets and the cost of the stops, not queries per second.

## 2. Current architecture against the proposed deployment architecture

![Design diagram: implemented and evaluated components, implemented but incompletely qualified components, and proposed production infrastructure](../figures/editorial/fig12_production_architecture.png)

*Design diagram, no measurement. Solid dark boxes: implemented and evaluated. Light boxes with a solid border: implemented but not fully qualified. Dashed boxes: proposed, not built. Status uses fill and outline only, no hue. [SVG](../figures/editorial/fig12_production_architecture.svg) · [PDF](../figures/editorial/fig12_production_architecture.pdf)* Source: `evaluation/tools/make_editorial_figures.py`.

What the diagram says in words:

- **Evaluated:** the approval-bound execution gateway, the read-only execution path, plan-derived verification and the governed database path. They were exercised offline with scripted plans (data plane, 10,027,398 aggregate rows; control plane, 5,663 workflows) and, for the gateway, in live consultations.
- **Implemented, not fully qualified:** the orchestration (one process, in-memory sessions, approvals and plan state, a configured rather than authenticated principal, a per-engine limiter on concurrent database statements, described precisely below), the Streamlit UI (driven only by scripted journeys), and the model endpoint (measured live at one to eight consultations in flight on a shared GPU).
- **Proposed:** identity and TLS, an API gateway with admission control, a durable session and approval store, an inference gateway, query cost control, secure artifact delivery, a tamper-evident audit sink, observability, and a semantic-catalog and regression pipeline. None exists in this repository.

### 2.1 The local concurrency limiter, exactly

What exists today is a **local, per-engine limiter on database statements**, not admission control. It is implemented in `nl2sql/qa/engine.py` (`Engine.slot`) and configured in `nl2sql/qa/config.py`:

- A `BoundedSemaphore` of `QA_MAX_CONCURRENT_RUNS` slots (default **4**), one per `Engine`, so one per process in the evaluated application.
- A caller waits at most `QA_QUEUE_TIMEOUT_S` (default **30 s**) for a slot; if none frees up the call raises `Busy` ("the system is busy…").
- Slots are taken inside `Engine.execute()` (the approved statement **and** every verification statement, one slot each) and `Engine.propose()` (the single-question route's proposal phase).

What it does **not** bound:

- **Model calls.** The consultant calls the model directly (`Consultation._model`); no slot is held.
- **Reads that bypass `execute()`.** `ProbeExecutor` reads (verification probes and the population count) call the engine's internal `_select` without a slot, and so do session-start catalogue samples.
- **Whole consultations.** A slot is held for one statement, not for a consultation; a consultation that is planning, waiting for a model reply or waiting for its analyst holds none.
- **Waiting threads.** The semaphore has no queue bound: any number of threads may wait, each up to 30 s.
- **Concurrency across processes or replicas.** Each process has its own semaphore: eight worker processes admit up to 8 × 4 = 32 concurrent statements, and nothing coordinates them.
- **Rate or backpressure.** Nothing limits how fast consultations start, and nothing pushes back on the model or database tier when either is slow.

Recorded behaviour (scripted control plane, V1.2.1, `evaluation/evidence/ep3a/cells.jsonl`): with 32 sessions in one process and the default cap of 4, **29.3 to 29.5 consultations were in flight on average while the average number of occupied slots was 2.31 to 2.43, and at most 4 in each of three repetitions**; with a cap of 8 (two repetitions) the figures were 29.7 to 29.9, 2.48 to 2.66 and a maximum of 7 or 8. No `Busy` failure and no failed workflow was recorded in these cells. Raising the cap from 4 to 8 gave no throughput gain (73.6 and 73.9 correct workflows per minute at 16 and 32 sessions, against 76.2 and 73.5 with the default), which shows only that the cap was **not the binding constraint** in a CPU-bound scripted test. It does not show that the limiter protects the service from overload. The `Busy` path is exercised by unit tests (`tests/test_qa_concurrency.py`), not by any recorded load test.

**What a `Busy` does today.** No recorded load test reached it. The first two points below are reproduced by `python evaluation/tools/probe_busy_handling.py` (scripted model, embedded database, `Busy` injected at `Engine.execute`; not part of the test suite); the third is read from the code only:

- On the approved statement, `QASession._execute` turns it into a failed run of kind "busy" with the message "the system is busy … please retry".
- On a verification read after approval, nothing handles `Busy` specifically. The per-check handlers in `dataset.validate` catch it as an ordinary failure: a required certification check that cannot be carried out is *not established* and the delivered rows are **withheld**; anything not caught there reaches the outer handler in the consultation's extraction step, which withholds the rows as well. Under sustained saturation the limiter therefore fails closed on verification, which a deployment would see as withheld datasets ("population: could not be established: reference query failed: the system is busy"), not as an overload signal.
- A diagnostic read (the timing counterfactual) that raises is recorded as a warning in the code and does not withhold the dataset; the probe's plan did not reach that check, so this one is not confirmed.

**Proposed, and distinct from the above:** service-wide admission control (a bounded queue with a stated policy), per-principal rate limits, backpressure from the model and database tiers to the edge, cancellation of abandoned consultations, and a consultation-level concurrency bound. None exists.

## 3. Production-readiness matrix

### 3.1 Summary: the most important gaps and the deployment gates they would block

Three **proposed** deployment gates, used only to order the gaps. They are not evidence that a pilot has occurred or is approved.

- **Supervised pilot:** a small named group, one approved read-only role, one approved model endpoint, a loopback or otherwise protected network, a human reviewing every plan, statement and dataset, synthetic or low-sensitivity data first.
- **Broader internal deployment:** many analysts in one organisation, real data under the data owner's policy, several consultations at once.
- **Multi-tenant production service:** separate teams or customers sharing the service, with isolation guarantees.

| Gap (the matrix below has the evidence) | Must be closed before | Why |
| --- | --- | --- |
| Every plan, statement and dataset reviewed by a person | Pilot | Verification checks the plan, not the analyst's intent; 38.5% of the datasets the corrected consultant published were wrong on a synthetic bank (descriptive) |
| Approved model endpoint and a data-flow review | Pilot | Stored values and verification rows can reach prompts |
| Request classes limited to those that meet a per-class acceptance test on a fresh bank | Pilot | Most stops are coverage limits; no class has been qualified on realistic data |
| Verified identity and TLS | Broader internal | The principal is configured, not authenticated; no TLS |
| Durable session and approval state, restart recovery | Broader internal | State is in process memory; restart was not tested |
| Service-wide admission control, a bound on whole consultations, cancellation | Broader internal | The local limiter bounds database statements only |
| Observability, alerting and a path for reporting a wrong publication | Broader internal | No metrics export, tracing or alerts |
| Tamper-evident audit with retention | Broader internal | The audit is local JSONL |
| Query-cost control and sustained-load latency objectives | Broader internal | Only a timeout and a row cap; skew and P99 untested |
| Dependency and security maintenance, threat-model review | Broader internal | No scanning policy or review |
| Isolation across processes and replicas; per-principal audit reconciliation | Multi-tenant | One process; reconciliation is pooled |
| Atomic revocation (or a stated, bounded window) | Multi-tenant | Revocation is not atomic across PostgreSQL and the model provider |
| Per-tenant resource groups and quotas | Multi-tenant | No tenant model |

### 3.2 Detailed matrix

The *existing evidence* column states scope and version. The *acceptance criterion* column is **proposed**: thresholds written as `τ` are for the data owner and security owner to set; none is a result.

| Dimension | Implemented mechanism | Existing evidence | Remaining gap | Proposed acceptance criterion |
| --- | --- | --- | --- | --- |
| **Semantic correctness** | Typed plans with the analyst's quoted words; reviewed operators; plan check with an operator guard for column-by-column division; verification against the confirmed plan ([ADR-0001](adr/0001-separate-planning-from-computation.md), [0005](adr/0005-grounded-contract-and-typed-resolution.md), [0006](adr/0006-narrow-checking-no-repair-loop.md)) | v1.3.0, 308 cases: 99 correct datasets delivered, 67 wrong publications (21.8% of cases; 38.5% of the 174 published datasets), with a scripted analyst. V1.2.1, E-P1: a quotient published as a product after 13 of 13 checks ([Article 4](https://qiaomuli150.github.io/QueryAlchemist/04-versioned-intent-contracts.html)) | Verification checks the plan, not the analyst's intent. No quotient operator. One model, synthetic data, AI-written bank | On a **fresh** question bank over realistic data, the upper 95% bound on the wrong share of published datasets is below τ for each request class the service is allowed to publish; classes that miss it stop or require a human check |
| **Analytical coverage** | Operator families; clarification; unsupported-request refusal | v1.3.0: 99 of 308 correct deliveries, 89 unsuccessful stops (of the 87 first-scored deliver-case stops, the recorded trigger of 69 was a coverage or plan-validity limit and of 3 a verification withhold; [triggers](evidence/STOP_CAUSES_QB_V130.md)); division words 1 of 25 correct | Many stops are the compiler refusing a shape it cannot express | Per-class delivery rate reported with the wrong share, and a stated list of request classes in scope; no class goes live on coverage alone |
| **Human-in-the-loop effectiveness** | Plan review, exact-statement approval, typed edits | Not measured with people. In the scripted run, 11 of 47 wrong publications (as first scored) followed a real caution that an always-approving analyst ignored | The analyst's catch rate, effort and time are unknown | A human-assisted study against manual and LLM-assisted SQL workflows: catch rate of wrong plans, time to accepted dataset, and corrections per dataset, with the reviewer population stated |
| **Authentication and authorization** | A read-only database role bounds what the model can see; one gate refuses analytical reads without a grant ([ADR-0002](adr/0002-approval-bound-gateway.md)) | Audits found no unauthorized analytical read after session start (V1.2.1 audits and the paired live run, pooled reconciliation; see [SECURITY](guide/SECURITY.md)) | The principal is configured (`QA_PRINCIPAL`), not authenticated; no TLS; the LLM client sends a placeholder key | Every request carries a verified identity; the database role is derived from it; an access-control test suite fails closed on a missing or forged identity; no plaintext listener |
| **Tenant and session isolation** | Per-session state, approval digests bind principal and session | 0 cross-session canary violations in 5,663 scripted workflows (threads in one process) | One process; no multi-tenant model; audit reconciliation is pooled per wave, not per principal | Cross-tenant leakage tests over separate processes and replicas; per-principal audit reconciliation with zero ambiguity |
| **Data privacy and model-endpoint trust** | Local model endpoint in all evaluations; verification reads are scope-limited ([ADR-0003](adr/0003-plan-derived-verification-scope.md)) | The limit is documented: stored values of short text columns and verification rows can reach prompts | Value sampling at session start is outside the approval gate (about 47 bounded reads per session); no data-classification policy | A documented data-flow review approved by the data owner; sampling restricted to approved columns; endpoint contract and retention terms recorded before launch |
| **Approval integrity** | Approval digest over SQL, schema fingerprint, principal, session and plan; single use; expiry; stale on any plan change ([ADR-0002](adr/0002-approval-bound-gateway.md), [0004](adr/0004-replace-not-filter-on-authorization-change.md)) | 96 of 96 simultaneous-approver runs executed exactly once (V1.2.1, scripted); regression tests for stale approvals | Single-use is enforced in one process's memory; revocation is not atomic between PostgreSQL and the model provider | Single-use and staleness enforced in a shared durable store under concurrent replicas, verified by a fault-injection suite |
| **State durability and restart recovery** | None (in-memory) | Backend termination every 1.5 s: of 227 workflows 134 correct, 92 failed closed, 0 wrong publications (V1.2.1, 3 runs). Application restart was not tested | A restart loses sessions and approvals | After a process kill, every open consultation resumes or fails closed; no approval becomes replayable; measured recovery time |
| **Query resource controls** | Statement timeout (default 15 s), interactive row cap (1,000), export limit (500,000 rows), function allowlist, read-only transaction | Data plane to 211,318 delivered rows and 10,027,398 aggregate source rows; peak application memory 353 MB | No cost model, no per-role resource groups, skewed joins not run, export limit never reached | Plan-cost rejection, per-role resource limits, and a skew test; a runaway statement is cancelled within a stated bound without affecting other sessions |
| **Concurrency and admission control** | A per-engine limiter on database statements (default 4 slots, 30 s wait, then `Busy`); see 2.1. It does not bound consultations, model calls, probe reads, queue depth or other processes | Scripted control plane (V1.2.1): one process saturates near 88 workflows/min; 29.3 to 29.5 consultations in flight against 2.31 to 2.43 occupied slots on average (4 at most); raising the cap from 4 to 8 gave no throughput gain because the cap was not binding; no `Busy` failure was recorded; overload appeared as latency | No service-wide admission control, rate limiting, backpressure, fairness, load shedding or queue bound; a `Busy` on a verification read withholds the dataset; the limiter's protective effect under overload was not demonstrated | Under a sustained overload test, excess load is rejected or queued by a stated policy across processes and admitted work meets its latency objective |
| **Tail latency** | Timeouts on statements and model calls | Live model calls: median 31.0 s and P95 50.2 s sequential; 46.0 s and 85.8 s at 8 in flight (V1.2.1, 20 consultations per level, shared GPU) | No P99; samples too small; no open-loop live test | P50/P95/P99 of time-to-accepted-dataset measured over a load profile with at least hundreds of consultations on a dedicated endpoint |
| **Cost efficiency** | Operators compile SQL with no model call | v1.3.0: 15.9k tokens and 108 s per case against 2.6k and 16 s (schema-only SQL) and 7.9k and 15 s (SQL with context); V1.2.1 E-P1: 2.71× the calls, 19.80× the completion tokens | No monetary cost per accepted dataset; the cost of unsuccessful stops is not separated | Cost per accepted dataset, with the cost of stops and rejected plans included, reported per request class |
| **Observability** | Stage timers, usage ledger and a per-session audit | Used in the evaluations | No metrics export, tracing, dashboards or alerts | Dashboards and alerts for the metrics in section 4, with a tested alert for a wrong-publication report and an approval-integrity violation |
| **Audit integrity** | One `source_statement` event per decision, reconciled against PostgreSQL's statement log in the evaluations | Reconciliation found 0 unauthorized analytical reads (pooled, V1.2.1) | The audit log is local JSONL, not tamper-evident; no retention policy | Append-only, signed or externally anchored audit; retention and access policy; reconciliation automated daily |
| **Data lineage and reproducibility** | Each delivery exports `dataset.csv`, `query.sql` and `specification.json` (plan, grounding, checks, schema fingerprint, approval digest, and a `provenance` block: package version, git commit when run from a checkout, a hash of the runtime code including its prompts, hashes of `semantics.json` and `concepts.json`, the model name and the export time) | Evaluation receipts and harness hashes are published | Model replays at temperature 0 are not bit-identical (32 of 33 reached the same point). No source-data snapshot identifier is recorded, and prompts are versioned only through the runtime code hash | Export records model, prompt and catalog versions and a source-data snapshot; a delivered dataset can be regenerated from its specification and compared |
| **Dependency and security maintenance** | Pinned requirement files; offline CI (1,887 tests passed, 3 skipped, at the last CI run on main) | CI on every change | No vulnerability-management process, no review of the Streamlit exposure model | A dependency-update and scanning policy, threat model review and a penetration test before any exposure beyond loopback |

## 4. Operational metrics and service-level objectives

**Measured today** (and where): correct datasets per minute at 1, 4 and 8 consultations in flight (V1.2.1 E-P3-C); correct scripted workflows per minute by processes and sessions (E-P3-A); model-call median and P95 latency (E-P3-C); data-plane latency by stage (E-P2); correct, wrong, stopped and clarification-miss counts per arm (v1.3.0). **Prospective:** everything else in the table.

| Metric | Status | Definition |
| --- | --- | --- |
| Correct datasets per minute | measured (small samples) | Correct deliveries ÷ elapsed wall time, with wrong and incomplete workflows in the time |
| Publication coverage | measured, v1.3.0 | Published datasets ÷ cases (56.5% after correction; see [derived metrics](evidence/DERIVED_METRICS_QB_V130.md)) |
| Wrong share of published datasets | measured, v1.3.0 | Wrong ÷ published (38.5% corrected consultant; descriptive) |
| Task completion and required-clarification success | partly measured | Correct outcomes ÷ cases; clarify cases answered with the required question first |
| Analyst intervention and correction effort | prospective | Edits, rejected plans and corrections per accepted dataset; needs a human study |
| Time to accepted dataset | prospective | Start of consultation to an approved, verified, delivered dataset, including analyst wait |
| P50 / P95 / P99 latency | prospective | Per consultation and per model call, from an open-loop load test |
| Queue depth and waiting time | prospective | Per admission queue and per inference queue |
| Inference resource consumption | prospective | Tokens, GPU seconds and KV-cache use per accepted dataset |
| Database load | prospective | CPU, memory and connection use by the read-only role; the scripted test peaked at 74 of 100 connections |
| Timeouts, cancellations, recoveries | prospective | Counts and recovery time per cause |
| Unauthorized analytical execution | measured as zero in audits (pooled); prospective for production | Any analytical read without an admitted approval; a hard invariant, not a rate |
| Cost per accepted dataset | prospective | Total inference and database cost ÷ accepted datasets, stops included |

**Illustrative objectives, not achieved service levels, and requiring stakeholder approval and operational validation:**

| Objective | Illustrative form | Baseline from the evidence |
| --- | --- | --- |
| Unauthorized analytical execution | zero, as an invariant with an alert | zero in every recorded audit (pooled reconciliation) |
| Wrong share of published datasets | below a data-owner threshold τ per request class, upper confidence bound | 38.5% (consultant, corrected) and 31.7% (direct SQL with context), descriptive, on a synthetic bank |
| Time to accepted dataset | P95 below a threshold set with analysts | unmeasured with analysts; about 122 s mean wall time per supported consultation, scripted analyst, V1.2.1 |
| Overload behaviour | a stated reject-or-queue policy | latency growth, no rejection (V1.2.1) |

## 5. Evidence-driven deployment strategy

**Interactive and batch workloads differ.** The live concurrency result suggests why. Going from sequential to 4 and then 8 consultations in flight raised correct datasets per minute by 2.80× and 3.71× (V1.2.1, 20 consultations per level, one run each), while the median model call slowed from 31.0 s to 40.4 s and 46.0 s. From 4 to 8 in flight throughput rose 1.33× while closed waves took about 1.5 times as long on average (the two full waves of 8 averaged 241 s; the five waves of 4 averaged 162 s; a consultation run alone took about 122 s on average). For an analyst waiting at a screen, the lower concurrency point is the better experience; for an unattended batch of dataset requests, the higher one yields more completed work per minute. These are descriptions of a shared GPU and a small sample, **not capacity figures**.

- **Operating points.** Choose concurrency from a measured latency objective, not from peak throughput. Establishing an envelope needs: an open-loop arrival test on a dedicated endpoint, at least 16 and 32 in flight, a P99 estimate from hundreds of consultations, and repeated runs to measure variance. None exists.
- **Backpressure and overload.** The only overload behaviour measured is latency growth; the local limiter (2.1) was not the binding constraint in any recorded test and covers database statements only. A deployment needs an admission policy at the gateway (bounded queue, per-user limit, a reject-with-retry-after response), a bound on whole consultations, cancellation of abandoned consultations, and timeout budgets that span the model call, the statement and the verification. *Proposed.*
- **Bounded resource use.** The control plane was CPU-bound near 88 workflows per minute per process while the application used 0.32 cores when each model call took 20 s (scripted), so on the tested configuration model serving, not application CPU, is the likelier first limit (consistent with the measurements, not isolated by them). Pin numeric-library threads (CPU fell 2.5 to 5.6× at equal or shorter wall time). Statements are bounded today by a timeout, a row cap and the local limiter; plan-cost bounds are *proposed*.
- **Idempotency and recovery.** Approvals are single-use and bound to an exact statement, which is the right primitive for idempotent execution; it must move from process memory to a durable store before a restart can be safe. *Proposed.* Fail-closed behaviour under backend termination is measured (0 wrong publications in 227 workflows), application restart is not.
- **Approval invalidation and revocation.** Replace-not-filter on an access change ([ADR-0004](adr/0004-replace-not-filter-on-authorization-change.md)) is implemented; revocation is not atomic across PostgreSQL and the model provider, and row-level-security and view-definition changes are only partly detected. A deployment must treat the access-fingerprint check as a mitigation and state the residual window.
- **Schema change and catalog maintenance.** The planner receives the full authorized catalogue and the reviewed semantic layer ([ADR-0007](adr/0007-context-full-schema-default.md)); the context-enriched direct-SQL arm shows the semantic layer matters (correct outcomes 184 to 210 on 308 cases). So the catalog is a release artifact: it needs an owner, review, versioning and a regression run before each change, and a retrieval stage has not been validated for schemas beyond the measured range (the full schema fit a 16,384-token window up to roughly 106 to 114 catalogue-style tables in one earlier measurement).
- **Secure artifact delivery.** The export is three files; a deployment needs authenticated, expiring downloads and a retention policy. *Proposed.*
- **Canary and regression monitoring.** A fixed, sealed-style question bank re-run on every model, prompt or catalog change, compared on correct deliveries and wrong share together, with a rollback rule. The 308-case bank is a template, not a gate: its sealed split is used up.

## 6. Prioritized roadmap

Ordered by risk and engineering value, not convenience. Nothing here is implemented by this change.

| # | Item | Motivating evidence | Direction | Acceptance criteria |
| --- | --- | --- | --- | --- |
| 1 | **Semantic representation coverage and prevention of incorrect publication** | 67 wrong publications of 174 published (corrected); division words 1 of 25 correct; verified-but-wrong EP1-D02 | Add the missing operators (row-level quotient first) *with* a stop for unsupported operations; check the operator against the quoted words; show the analyst the words beside the operation | On a fresh bank, delivery rate on the new classes rises and the wrong share of published datasets does not; each new operator ships with regression cases for its failure modes |
| 2 | **Selective orchestration, fairly compared with context-enriched direct SQL under equal governance** | The consultant's wrong-publication lead over SQL with context was not established (exact p = 0.27); direct SQL with context delivered more correct datasets; the consultant cost 2.0× the tokens and 7.2× the seconds | Route precisely specified, low-risk requests to a lighter path; ask more on ambiguous ones; stronger review on complex definitions; the same authorization, approval and verification gates on every route | A new bank, pre-registered; arms under the same approval and verification controls; non-inferior correct deliveries and a lower wrong share than context-enriched SQL at lower cost, or the route is dropped |
| 3 | **Human-assisted evaluation** | Everything so far used a scripted analyst; effort and catch rate are unmeasured | A study of analysts using the tool, manual SQL and LLM-assisted SQL, on the same tasks | Reported time to accepted dataset, wrong-dataset rate after review, and correction effort, with the analyst population and training stated |
| 4 | **Production identity, isolation, durable state and audit** | Configured principal, in-memory state, local audit, no TLS ([SECURITY](guide/SECURITY.md)) | Authenticated identity, per-principal roles, a durable approval store, append-only audit, TLS | The security rows of the matrix pass; a restart and a replay test leave no replayable approval |
| 5 | **Admission control, sustained load and monitoring** | Overload shows as latency; the live samples are small and one-shot | Gateway admission control, cancellation, timeout budgets, an open-loop load test on a dedicated endpoint, dashboards | A documented operating envelope with P50/P95/P99 and a stated overload policy, from repeated runs |
| 6 | **Large-schema and realistic-distribution evaluation** | Synthetic data, one schema; skewed joins not run; the full-schema prompt has a measured limit | Evaluation on a larger schema and realistic skew; a retrieval stage only if the full catalogue stops fitting, validated end to end | End-to-end accuracy, not retrieval recall, is the acceptance measure (the earlier retrieval experiments raised recall without raising accuracy) |

### Dependencies between roadmap items

- **1 before any expansion of autonomous coverage.** Semantic representation and publication correctness come first: widening what the system may publish without a person is only safe once the wrong share of published datasets is bounded for the classes involved.
- **1 before 2, and 2 only under equal governance.** Selective orchestration must be compared with context-enriched direct SQL with the *same* mandatory approval, authorization and verification boundaries on every route; otherwise any difference is a difference of governance, not of routing.
- **4 before distributed recovery and isolation qualification.** Durable state and verified identity must exist before replicas, restart recovery or cross-tenant isolation can be tested.
- **5 depends on 4 and needs telemetry.** Admission controls, cancellation and observability must exist before a sustained production-load acceptance test means anything; the test is what sets their thresholds.
- **3 can run in parallel with 1 and 2** (it needs a stable tool and a fixed task set) and informs the acceptance criteria of 5.
- **6 is independent** but should follow 1: new schemas and realistic distributions are worth testing once the failure classes of the current ones are understood.

## 7. What this page does not claim

It does not claim that the prototype is qualified for production, that any service level has been achieved, that the proposed components exist, or that the roadmap items would deliver the benefits expected of them. The evidence base is synthetic data, one model, one run per case, shared servers and a scripted analyst; the [limitations](LIMITATIONS_AND_BOUNDARIES.md) and [security](guide/SECURITY.md) pages list what a reader must not rely on.
