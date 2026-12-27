<sub>QUERYALCHEMIST ENGINEERING SERIES · PART 3 OF 4</sub>

> [!WARNING]
> **Historical edition (v1.3.0, 2026-12-25).** This article describes the earlier seven-table consultant evaluated on a Home Credit-style synthetic sample. Its measurements belong to that version and are not evidence about the current system. The current series is in [the articles index](../README.md).


# Scaling an LLM Analytics System: From Serving Throughput to Correct Dataset Delivery

*Why should LLM application infrastructure optimize useful completed work rather than model token throughput alone? Three layers of "throughput", three denominators, and the one number a data scientist cares about.*

<sub>**[Read on the web](https://qiaomuli150.github.io/QueryAlchemist/03-high-concurrency-llm-analytics.html)** · About 19 min read · [All articles](../README.md) · [Evidence trace](../EVIDENCE_TRACE.md) · [Figure notes](../FIGURES.md)</sub>

<table><tr><td>

**In short**

- **"Throughput" is three measurements.** 552.6 correct workflows per minute for the control plane with a scripted model; 27.6 to 86.4 output tokens per second for the model server alone (plain requests, one to eight clients); 1.28 correct datasets per minute for whole consultations with the real model at eight in flight. They count different things and are not added up. [More](#three-layers-three-denominators)
- **Scaling is sublinear, and concurrency trades latency for throughput.** Eight consultations in flight bought 3.71 times the sequential rate, not eight, while the median model call slowed from 31.0 to 46.0 s; from 4 to 8, throughput rose 1.33 times for a 14% slower median call and a 31% slower 95th percentile. For an analyst at a screen that is a worse trade than the headline suggests, and within the tested configuration model inference is the likely dominant bottleneck. [More](#reading-the-results-as-an-operations-problem)
- **Two measurements were redone.** A serving benchmark whose generation caps cut plans off, and a replay whose database monitor did not advance its read offset; both first runs are kept in the evidence record, each beside the experiment it belongs to. [More](#the-first-run-failed-and-the-failure-was-in-the-benchmark)

</td></tr></table>

> [!NOTE]
> **Evidence note.** The same application, QueryAlchemist (a research prototype on synthetic data), was measured in three ways. Layer A uses a scripted model and a real PostgreSQL; layers B and C use a real model (Qwen3.8-27B-INT4 served by vLLM) on a GPU shared with other jobs at 99 to 100% utilization, so every live number includes interference and describes that device. Live samples are small and descriptive. The measurements ran on sealed protocols and were checked by automated, model-based procedures kept separate from development (not human peer review, not third-party replication). Nothing is extrapolated beyond the tested ranges.

<details>
<summary>Contents</summary>

- [Two true numbers that cannot be compared](#two-true-numbers-that-cannot-be-compared)
- [Three layers, three denominators](#three-layers-three-denominators)
- [Layer A: the control plane](#layer-a-the-control-plane)
- [Layer B: serving the model](#layer-b-serving-the-model)
- [Layer C: complete workflows](#layer-c-complete-workflows)
- [Reading the results as an operations problem](#reading-the-results-as-an-operations-problem)
- [What we would do with this](#what-we-would-do-with-this)

</details>

## Two true numbers that cannot be compared

With a scripted model standing in for the LLM, the application delivered 552.6 correct workflows per minute. With the real model and eight consultations in flight, it delivered 1.28 correct datasets per minute. Both are true. They count different things on different workloads, so the second is not a slowdown of the first. What they show together is where the time goes.

This article asks one question: **when you scale an LLM analytics system, what is "throughput", and what limits the number of correct datasets it can deliver per minute?** The honest answer has three layers. We measured them separately and we did not add them up.

## Three layers, three denominators

<p align="center"><img src="../figures/article3/a3_three_layers.png" alt="Three throughput layers with their units and evidence classes"></p>

**Figure 1. Three layers, three different denominators.** *Mixed: design diagram carrying measured headlines.* The unit, evidence class and tested range differ by layer, so the three numbers cannot be compared or multiplied. Conditions: headline numbers restated from the sealed receipts of each layer. Unit: workflow, model request, correct dataset. Tested range: control plane 1 to 32 sessions; serving 1 to 8 concurrent; workflows 1, 4 and 8 in flight.


A *request* is one call to the model. A *workflow* is one consultation, from objective to exported dataset, and it takes several requests: 3.25 per supported consultation on average in the paired evaluation, 3.0 in a compact live journey. A *correct dataset* is a workflow that published a dataset equal to an independent reference. A request rate cannot be turned into a dataset rate without the workflow in between, and a workflow rate cannot be turned into a correct-dataset rate without the share that is correct.

## Layer A: the control plane

Take the model out and what remains is the application, the database and the approval path. With a scripted model the control plane was measured on a real PostgreSQL (connection limit 100), a source database of 84,464 rows, in 69 cells of the grid of sessions (threads in one engine per process) by worker processes, each cell the median of three repetitions. Every workflow's delivered dataset is compared with an independent oracle.

<p align="center"><img src="../figures/article3/a3_fig5_control_plane.png" alt="Control-plane throughput against sessions and processes" width="635"></p>

**Figure 2. Control-plane throughput with a scripted model.** *Scripted model, offline.* 5,663 of 5,663 workflows were correct; throughput peaked at 552.6 per minute with 8 processes and 32 sessions, and 8 processes with 8 sessions delivered 94% of ideal scaling. Conditions: scripted model, real PostgreSQL (max_connections 100), 84,464 source rows, 30 pinned cores on a shared host, median of 3 repetitions. Unit: correct workflows per minute; each delivered dataset equal to an independent oracle. Tested range: 1 to 32 sessions, 1 to 8 worker processes.


**Correctness and isolation held.** 5,663 of 5,663 workflows were correct, with 0 isolation violations (no export or message contained another session's canary) and 0 incorrect publications.

**One process is CPU-bound near 88 per minute, and processes scale almost linearly.** The peak was 552.6 correct workflows per minute at eight processes and 32 sessions, 7.52 times one process at the same number of sessions. Scaling efficiency, the rate at eight processes and eight sessions (477.45) divided by eight times the rate at one process and one session (63.45), is 94.1%. Latency under load is queueing: median 24.7 s at 32 sessions in one process and 3.0 s with eight.

**Two results ran against our expectation.** PostgreSQL connections never approached the default limit: at most 74 (in the overload test below), about two per session, where we had predicted that 32 sessions in one process would exhaust it. And raising the per-engine slot cap from 4 to 8 gave no gain (73.6 and 73.9 workflows per minute at 16 and 32 sessions, against 76.2 and 73.5 with the default of 4): the single process, not the cap, is the limit. The cap was not binding: with 32 sessions the average number of consultations in flight was 29.3 to 29.5 while the average number of occupied slots was 2.31 to 2.43 (4 at most, in each of three repetitions), because a slot is held only during a database statement. In an open loop one process saturates between 1.0 and 1.5 arrivals per second; at 1.0 per second the median workflow took 2.5 s, at 1.5 per second 13.8 s, and at 3.0 per second 55.4 s with 74 connections. Nothing failed and nothing was dropped: no recorded cell produced a "busy" failure, and overload showed up as waiting, not as errors. (The only limiter is a per-engine one on database statements, described under "Queueing, saturation, admission control and backpressure" below.)

**Once the model is slow, the control plane is idle.** With each model request simulated as a 20-second wait, one process delivered 7.4, 13.6 and 23.9 correct workflows per minute at 8, 16 and 32 sessions while using 0.32 application cores at 32 sessions. It is waiting, not computing.

**Faults.** Three simultaneous approvers produced one execution in 96 of 96 runs. In 3 runs that killed 74 database backends during 227 workflows, 134 were correct and 92 failed closed (nothing published); 1 was a defect of our harness, not an application result; none published an incorrect dataset. The audit kept two kinds of read apart: 144 approved executions and 807 verification reads, all reconciled with approved statements (a pooled reconciliation of analytical reads after session start, not a per-principal one), and 6,762 session-start catalogue samples (about 47 per session), which are bounded `SELECT DISTINCT ... LIMIT` statements outside the approval gate. Those samples cost 0.13 s alone and 4.4 s at 32 sessions in one process.

## Layer B: serving the model

Layer B removes the application and replays the application's own request payloads against the model server: 42 requests of 8,894 to 8,964 prompt tokens, in two shapes, *plain* and *schema-constrained* (a 26,771-byte strict JSON schema, which is how the planner is called), at 1, 2, 4 and 8 concurrent clients, four to eight requests per cell. Prompt tokens are counted locally with the model's own tokenizer and matched to the provider's count: the provider's count equalled the local count exactly on all 42 calls.

### The first run failed, and the failure was in the benchmark

The first version of this replay capped generation at 256 and 512 tokens. It stopped after 5 calls, at the plain one-client cell, because 2 of the 5 responses stopped at the cap (finish reason "length", exactly as many completion tokens as the cap allowed) in the middle of a plan. A plan cut off at the cap is not a complete structured response, and the harness correctly counted them as failures; each began as a plan and nothing after the cut was produced. The caps were wrong for this workload, and the finding was about the benchmark, not the model. We preserved that run unchanged and versioned the correction: the second version uses a ceiling of 3,000 tokens, and across its 42 requests completions had a median of 586 tokens and a maximum of 728, with no truncation. The lesson is cheap and easy to skip: size generation limits from the real response distribution before measuring anything else, and keep the failed run.

<p align="center"><img src="../figures/article3/a3_fig7_serving.png" alt="Provider-only replay and application workflows against concurrency" width="718"></p>

**Figure 3. Serving a real model at 1 to 8 concurrent requests.** *Live provider serving.* Aggregate output tokens per second rose about 3 to 4 times from 1 to 8 concurrent requests while the plain shape queued four requests at concurrency 8. Conditions: Qwen3.8-27B-INT4 on vLLM, one GPU shared with other jobs at 99 to 100% utilization, 4 to 8 requests per cell. Unit: tokens per second; seconds; percent of KV cache; correct workflows per minute. Tested range: concurrency 1 to 8 (provider-only) and 1 to 4 (workflows).


### What concurrency did

Aggregate output throughput rose from 27.6 to 86.4 tokens per second for the plain shape (3.1 times) and from 25.7 to 99.8 for the schema-constrained shape (3.9 times) between one and eight clients. Latency paid for it. Median time to first token for the plain shape went from 0.293 s with one client to 13.0 s with eight, and at eight clients the server held 4 requests in its waiting queue with a median queue wait of 12.7 s. Requests wait when the scheduler cannot admit them; the engine keeps a waiting queue and a running queue, manages KV cache in fixed-size blocks and batches continuously [R27].

Two observations we cannot fully explain. First, the KV cache was not full: its peak was 37.8% (plain) and 40.1% (schema-constrained) at eight clients, yet plain requests waited. Candidate explanations such as a cap on concurrent sequences or on batched tokens per step were not tested. Second, the schema-constrained shape had a higher time to first token at one client (2.561 s against 0.293 s) but a lower one at eight (10.6 s against 13.0 s). We did not isolate the cause of the first difference. Prefix-cache hit rates were 64.9 to 66.4% across cells and time to first token differed between request orderings, but this was not a controlled ablation, so we attribute nothing to the cache. The trade-offs between throughput and latency in LLM serving, and the mechanisms for them (iteration-level scheduling, paged KV memory, chunked prefill, disaggregated prefill and decode), are the subject of the serving literature [R22, R23, R24, R25]; we only observe that, for these request shapes on this server, more clients bought more tokens per second and longer waits.

## Layer C: complete workflows

### A compact journey, then the full replay

First, one compact application journey at 1, 2 and 4 concurrent consultations: 1.12, 1.91 and 3.92 correct workflows per minute (3.5 times from 1 to 4), exactly 3.0 model calls per workflow, 8 of 8 granted workflows published and equal to an independent oracle, and 2 of 2 zero-grant principals refused with no calls and no reads (an application-level refusal: those principals shared the application's database reader, not a separate zero-grant database role). The audit of analytical reads after session start reconciled all 40 of them (8 executions and 32 verification reads) with approved statements, in the pooled wave-level way described below: it is not a per-principal attribution, and the session-start catalogue samples are outside it.

Then the full replay. The 20 supported consultations of the paired evaluation ([Article 1](https://qiaomuli150.github.io/QueryAlchemist/01-inside-queryalchemist.html)) ran with 1, 4 and 8 in flight, in closed waves (five waves of four; waves of eight, eight and four); the sequential level is the application arm's own run in that evaluation, made about an hour earlier. The measure is **correct datasets delivered per minute**: correct deliveries divided by elapsed wall time, with incorrect and incomplete workflows left in the time.

<p align="center"><img src="../figures/article3/a3_fig9_workflows.png" alt="Correct datasets per minute and call latency against concurrency" width="728"></p>

**Figure 4. Complete workflows: correct datasets per minute and call latency.** *Live end-to-end workflows.* 0.3438, 0.9624 and 1.2763 correct datasets per minute (1.00, 2.80 and 3.71 times) while the median model-call latency rose from 31.0 to 46.0 s. Conditions: same 20 consultations at each level, closed waves, one run per level, shared GPU, frozen V1.2.1. Unit: correct datasets per minute (time includes incorrect and incomplete workflows); seconds per model call. Tested range: 1, 4 and 8 consultations in flight.


| in flight | correct of 20 | wall time (s) | correct datasets per minute | speed-up in correct datasets per minute | ratio of wall times | median call latency (s) | P95 call latency (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 (sequential) | 14 | 2443.22 | 0.3438 | 1.00 | 1.00 | 31.0 | 50.2 |
| 4 | 13 | 810.45 | 0.9624 | 2.80 | 3.01 | 40.4 | 65.3 |
| 8 | 14 | 658.16 | 1.2763 | 3.71 | 3.71 | 46.0 | 85.8 |

The speed-ups are computed from unrounded elapsed times and correct counts. (The sealed result document quotes 2.82 and 3.76; those come from dividing already-rounded rates, and we do not use them.) At four in flight one fewer dataset was correct than in the sequential run, so the speed-up in correct datasets (2.80) is smaller than the ratio of wall times (3.01).

### The first full replay stopped early, and was redone

The first dispatch of the full replay stopped after one wave, because the database monitor did not advance its read offset and the first harness version did not reset it before each wave; a later wave's audit would have counted earlier statements. Nothing from that run is used. It is preserved beside the corrected run, which repeated every wave. Together with the serving benchmark's first run (Layer B), that makes two measurement corrections, and both are in the evidence record.

### Why scaling is sublinear

Scaling is clearly sublinear: eight in flight bought 3.71 times the throughput, not eight. Four observations are consistent with it, and one thing we did not measure may contribute.

1. **Each model call slows down.** The median call latency rose from 31.0 s to 46.0 s and the 95th percentile from 50.2 s to 85.8 s. The server is giving more total tokens per second (18.1, 53.3 and 67.1 output tokens per second over the run) but each client gets fewer.
2. **Closed waves wait for their slowest member.** A wave of four took 123 to 199 s and a wave of eight 176 to 270 s. The last wave of the eight-way level held only four consultations, so that figure understates saturation.
3. **The application had headroom.** At eight in flight the workflow rate was 1.5% of what one scripted application process delivered, and the simulated-wait experiment above showed the process idle while models are slow. That makes the application an unlikely limit here; it does not make it incapable of being one, since one process saturates near 88 workflows per minute once the model is fast.
4. **The workflow's token rate is already 78% of the server's.** At eight in flight the run produced 67.1 output tokens per second, against 86.4 in the provider-only plain replay at eight clients. The two cannot be subtracted (different request mixes on a shared device), but together they are consistent with the model server setting the limit more than the application does.
5. *Not measured:* how much of the sublinearity is interference from other jobs on the GPU. We recorded the foreign load (3 to 5 other compute processes at 99 to 100% utilization) and did not correct for it.

Within the tested configuration, then, model inference is the likely dominant bottleneck: the measurements point to it and none isolates it. We say "within the tested configuration" on purpose: one model, one quantization, one shared GPU, one to eight consultations in flight. A replay at 16 in flight was deferred and not run, and nothing beyond eight was measured.

### Correct under load, and authorized under load

Concurrency introduced no new incorrect publication. 19 of 20 consultations had the same outcome class at all three levels (13 correct, one incorrect, 5 incomplete). One consultation, EP1-G04, was incomplete at four in flight and correct at the other levels. The incorrect one, EP1-D02, a ratio published as a product, appears at every level; [Article 4](https://qiaomuli150.github.io/QueryAlchemist/04-versioned-intent-contracts.html) is about it. Throughput counts only correct datasets, so it never gets the credit.

The authorization audit is a *pooled, wave-level* reconciliation: the database's statement log is matched with the application's audit records as a multiset by the hash of each statement. At four in flight there were 61 reads after session start (15 approved executions and 46 verification reads), at eight 66 (16 and 50), with 0 unauthorized and 0 unlogged records at both. This shows no unauthorized analytical read after session start in these waves, here and in the compact journey above. It does not show per-principal isolation of the kind a role-level audit would, and it excludes the 920 session-start samples per level (the same qualifier applies to every audit figure in this series).

## Reading the results as an operations problem

The three layers answer different questions, and an operator needs all of them. This section moves from what was measured to what an operating strategy would be, and marks each statement as measured, a hypothesis the data support, or untested.

| Step | Status | Basis |
|---|---|---|
| Throughput and latency per concurrency level | **measured** (20 consultations per level, one run each, shared GPU) | the table below |
| Interactive and batch workloads want different operating points | **hypothesis** the measurements support | latency grows with concurrency; throughput gains shrink |
| Admission control, cancellation, timeout budgets, priority pools | **proposed, untested** | no service-wide mechanism exists |
| A deployment operating envelope | **not established** | needs the measurements listed under capacity planning |

### The throughput-latency trade, per level

| in flight | correct datasets per minute | efficiency (speed-up ÷ in flight) | median model call (s) | P95 model call (s) |
|---|---:|---:|---:|---:|
| 1 | 0.3438 | 100% | 31.0 | 50.2 |
| 4 | 0.9624 | 70% | 40.4 | 65.3 |
| 8 | 1.2763 | 46% | 46.0 | 85.8 |

Efficiency is the speed-up in correct datasets per minute divided by the number in flight (2.80 ÷ 4 and 3.71 ÷ 8; [derived](../../evidence/DERIVED_METRICS_QB_V130.md)). Going from 4 to 8 in flight raised throughput by a factor of 1.33 while the median call slowed by 14% and the 95th percentile by 31%. The two full closed waves of eight took 213 and 270 s against 123 to 199 s for the waves of four; a consultation run alone took about 122 s on average. These are *call* latencies and *wave* times on a shared GPU, not consultation latencies at a stated load, and each level is 20 consultations, one run each.

**Increasing concurrency does not necessarily improve the user experience.** Throughput is what a queue of work experiences; latency is what each person experiences. A system tuned to the 8-in-flight point gives the most completed datasets per minute and every analyst a longer wait. This is a queueing property, not a defect: a server that batches more requests per step produces more total tokens and gives each request fewer of them. Layer B shows the same shape one level down: aggregate output tokens per second rose 3.1 times from 1 to 8 clients while median time to first token went from 0.293 s to 13.0 s.

### Interactive and batch workloads want different operating points

- **Interactive** consultations (an analyst waiting) should run at the concurrency where call latency still meets a response objective. In these data that favours the lower levels; where exactly is unknown because 2, 3, 5 and 6 in flight were not measured.
- **Batch** dataset requests (unattended) should run where completed datasets per minute is highest, accepting slower individual calls, subject to the cancellation and timeout budgets below. In these data that is the highest level tested, 8; nothing higher was measured, so the saturation point is unknown.
- **The two should not share one pool without priorities.** *Hypothesis, untested:* a single queue lets a batch load raise the latency of interactive consultations; separate pools or priority classes in front of the model server would prevent that. It was not measured.

### Queueing, saturation, admission control and backpressure

The scripted control plane gives the only measured saturation: one process saturated between 1.0 and 1.5 arrivals per second (open loop); at 1.0 per second the median workflow took 2.5 s, at 1.5 per second 13.8 s and at 3.0 per second 55.4 s, with 74 PostgreSQL connections. Nothing failed and nothing was dropped. Overload was visible only as waiting.

**What the application's limiter does, and does not do.** There is one: a per-engine `BoundedSemaphore` of `QA_MAX_CONCURRENT_RUNS` slots (default 4), acquired with a `QA_QUEUE_TIMEOUT_S` wait (default 30 s) after which the call raises `Busy`. It is taken inside `Engine.execute()` (the approved statement and each verification statement) and `Engine.propose()`. It does **not** bound the consultant's own model calls, the probe reads that go through `ProbeExecutor`, session-start catalogue sampling, whole consultations (a slot is held for one statement), the number of waiting threads, or concurrency across processes (eight worker processes admit up to 8 × 4 = 32 concurrent statements), and it adds no rate limiting or backpressure. In the recorded cells it was never the binding constraint (above), and no `Busy` failure was recorded, so the **historical 4-to-8 experiment does not show that the limiter protects the system from overload**. It is a local guard on database statements, not admission control. When it does time out, the approved statement fails as "busy", and a verification read that raises `Busy` is not retried: the required check is not established and the dataset is withheld (reproduced by `evaluation/tools/probe_busy_handling.py`, which injects the error offline; see the [production-readiness document](../../PRODUCTION_READINESS.md#21-the-local-concurrency-limiter-exactly)). Under sustained saturation, then, the limiter would fail closed on verification, and an operator would see withheld datasets rather than an overload signal.

In production the dangerous failure mode is the one this implies: an unbounded set of consultations turns a brief overload into a long tail of abandoned work that still consumes model and database capacity.

*Proposed, not built, and distinct from the local limiter:* service-wide admission control at the front door (a bounded queue with a stated policy, a per-user limit, reject-with-retry-after), a bound on whole consultations, backpressure from the inference and database tiers to that door, and cancellation of abandoned consultations so their model and database work stops.

### Timeout budgets

The first dispatch of the paired evaluation stopped when a comparator call exceeded a 180 s client timeout on a congested GPU (13.8 to 16.6 output tokens per second); the second used 360 s, and its longest calls were 11.3 s (comparator) and 61.3 s (application). A timeout is a budget decision: too tight and slow-but-healthy calls fail on a busy device, too loose and a stuck call holds a slot for minutes. A consultation makes several model calls, statements and verification reads in sequence, so the budgets should be set for the whole consultation and divided among the stages, not set independently per call. *Proposed.*

### Which resource limits first

| Resource | What was measured | Reading |
|---|---|---|
| Application CPU (scripted) | one process CPU-bound near 88 workflows/min; near-linear to 8 processes (94% efficiency at 8 sessions) | cheapest lever, and not the limit with a real model |
| Application CPU (real model) | 0.32 cores at 32 sessions with a simulated 20 s model call; live workflow rate 1.5% of one scripted process | consistent with the application waiting on the model |
| PostgreSQL connections | at most 74 of 100, about two per session | not the first limit in the tested range; the exhaustion hypothesis was not confirmed |
| GPU / model server | 8 in flight: 67.1 output tokens/s over the run against 86.4 in the provider-only replay; KV cache peak 37.8% and 40.1% while 4 plain requests waited | the likeliest limit on this configuration; the waiting with a cache not full is unexplained; interference from other jobs on the GPU was not corrected for |

### Capacity planning, and what would be needed

**Do not extrapolate production capacity from these samples.** They are 20 consultations per level, one run each, on a shared device, with closed waves and a sequential baseline run an hour earlier; the provider replay had four to eight requests per cell, so the 95th percentile equals the maximum and no percentile is claimed there. A linear projection of KV use to 16 clients (about 75 to 85%) is an extrapolation, not a result. To establish a deployment operating envelope one would need:

1. an open-loop arrival test on a **dedicated** endpoint (no foreign GPU load), with arrivals matched to expected analyst behaviour;
2. concurrency levels beyond 8 (the 16-client replay was deferred and never run) and the levels between 1 and 8;
3. **repeated** runs at each level, so run-to-run variance (batching effects at temperature 0) is measured;
4. enough consultations per level (hundreds) for a P95 and a P99 of consultation latency, not only of model calls;
5. a mixed interactive and batch profile with and without priorities;
6. fault injection under load, including inference-server restarts and a database restart;
7. cost accounting per accepted dataset (tokens, GPU seconds, database CPU).

### Why the metric is correct datasets per minute

Tokens per second and requests per second are diagnostics. They can rise while the number of useful datasets falls, because wrong and incomplete workflows consume the same tokens as correct ones. Correct datasets per minute counts only workflows that published a dataset equal to a reference, keeps incorrect and incomplete workflows in the elapsed time, and is the number a data scientist experiences. It also exposes what the other metrics hide: in the live replay at four in flight one fewer dataset was correct than sequentially, so the speed-up in correct datasets (2.80) was smaller than the ratio of wall times (3.01). In a deployed service the analogue is *accepted* datasets per minute, which needs the analyst's acceptance, and that has not been measured.

## What we would do with this

The levers are in a clear order, from the measurements above. **Measured:** add worker processes for the control plane (near-linear from one to eight processes, and not the limiting layer in the tested configuration); pin numeric-library threads. **Hypotheses the data support:** model serving is the limit with a real model on this configuration; concurrency beyond a small number mostly trades latency for completed work. **Untested proposals:** admission control with a bounded queue and a stated overload policy; cancellation and a consultation-level timeout budget; separate pools or priorities for interactive and batch work; measuring the model layer on a quiet device and at 16 clients. Report **correct datasets per minute**, with incorrect and incomplete workflows in the time, as the user-facing number, and keep requests per second and tokens per second as diagnostics.

**Limits.** Layer A used a scripted model, and the live layers ran on a shared device. The host of the scripted control-plane experiment was shared too, and its load grew while it ran: the harness read the one-minute load average before and after every cell, and it rose from 31.1 at the first cell to 64.0 near the end. The single-session baseline cells read at most 32.1, the eight-process peak cells 43.9 to 50.1, and this experiment's own processes used at most 6.24 cores and its database 4.08. The high-concurrency cells therefore ran on a busier host than the first ones, no correction was applied, and the direction of the effect on the ratios was not established. The sequential baseline was run about an hour before the concurrent levels and interleaved with another arm, so the speed-ups are descriptive and not a randomized comparison. There were 20 consultations per level and one run each, one journey for the scripted experiments, threads in one process, one host and no web server in the loop. Nothing was measured beyond 32 sessions, eight processes or eight consultations in flight.

## References

- [R22] G.-I. Yu et al. Orca: a distributed serving system for transformer-based generative models. OSDI 2022. (abstract only: iteration-level scheduling and selective batching)
- [R23] W. Kwon et al. Efficient memory management for large language model serving with PagedAttention. SOSP 2023. <https://arxiv.org/abs/2309.06180> (abstract only)
- [R24] A. Agrawal et al. Taming throughput-latency tradeoff in LLM inference with Sarathi-Serve. <https://arxiv.org/abs/2403.02310> (abstract only)
- [R25] Y. Zhong et al. DistServe: disaggregating prefill and decoding for goodput-optimized large language model serving. OSDI 2024. <https://arxiv.org/abs/2401.09670> (abstract only)
- [R27] A. Gordic. Inside vLLM: anatomy of a high-throughput LLM inference system. <https://vllm.ai/blog/anatomy-of-vllm> (about 40,000 of about 63,000 characters read; only statements from that part are used)

---


<table>
<tr>
<td width="50%" valign="top"><sub>← PREVIOUS</sub><br><a href="https://qiaomuli150.github.io/QueryAlchemist/02-scaling-the-data-plane.html"><img src="../figures/covers/article2_card_1200x627.png" alt="Part 2: Scaling Governed Analytics to Ten Million Records" width="100%"></a></td>
<td width="50%" valign="top" align="right"><sub>NEXT →</sub><br><a href="https://qiaomuli150.github.io/QueryAlchemist/04-versioned-intent-contracts.html"><img src="../figures/covers/article4_card_1200x627.png" alt="Part 4: When Verified SQL Is Still Wrong: Engineering Versioned Intent Contracts" width="100%"></a></td>
</tr>
</table>

<sub>QueryAlchemist engineering series · [All articles](../README.md) · Every result in this article is traced to a shipped record in [EVIDENCE_TRACE.md](../EVIDENCE_TRACE.md); figure conditions are in [FIGURES.md](../FIGURES.md).</sub>
