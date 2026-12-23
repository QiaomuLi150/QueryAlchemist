> *Release copy. This developer report was written before the independent audit of the same measurements. The audited figures and the qualifiers the reviewer required are in `docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md`; where the two differ, that report governs.*

# E-P3-A offline control-plane concurrency of frozen V1.2.1: report

Date 2026-12-22. Subject: V1.2.1 `fdd33505765ec67db6b374878a905a2c0ecc652a` (clean, re-checked per run). **Offline. Scripted model, synthetic data (84,464 source rows, 2,200 applicants, 10 fixed variants), disposable PostgreSQL 16.2, 30 pinned cores. This characterizes the application's control plane. It says nothing about LLM serving throughput and must never be quoted as such.** Author: the implementer; **no independent confirmation yet.** Raw records: `evidence/ep3a/cells.jsonl` (78 cell records); tables `figures/ep3a/EP3A_TABLES.md`; figures `figures/ep3a/*.svg`; harness `harness/ep3a_control_plane.py`.

## 1. Design (what "concurrency" means here)

| item | definition |
|---|---|
| workflow | session start (catalogue sync) -> scripted plan -> compile -> approve (execute, verify, publish) -> export. Reviewed operators, default configuration |
| engine | one `Engine` per worker process, as the Streamlit app builds it; one `Consultation` per session; default engine slots (4 concurrent approved executions) |
| offered concurrency | sessions issuing workflows back to back (closed loop): N = 1, 2, 4, 8, 16, 32; in the open loop, Poisson arrivals at 0.5-3 workflows/s |
| admitted concurrency | time-averaged (and maximum) engine slots in use: what passed the approval slot gate (summed over processes) |
| achieved concurrency | time-averaged workflows in execution (sum of workflow durations / wall; Little's law) |
| processes | P = 1, 2, 4, 8 worker processes sharing the same PostgreSQL, sessions divided evenly |
| model | scripted; optional simulated latency of 20 s per model request (a sleep, not computation; calibrated to the L2-B per-call median of 17-21 s) |
| correctness | each delivered dataset's digest equals an independent pandas oracle (the same four families as E-P2); throughput counts **correct** workflows only |
| isolation | each workflow carries a unique canary in its objective; its own export and messages are scanned for foreign canaries; a workflow with one is a violation |
| repetitions | 3 per cell (2 for the slot variant and the simulated-latency cells, 1 for open loop and audits); latency percentiles pooled over repetitions; p95 only with n >= 20, p99 only with n >= 100 |
| scale of the experiment | 69 throughput cells, **5,663 workflows**, plus 144 audited workflows, 96 double-approval runs and 227 fault-injection workflows |
| limits not touched | PostgreSQL `max_connections` 100; engine slot cap 4 (one documented variant with 8); no runtime change; nothing tuned to improve a score |

## 2. Headline results

### 2.1 One process saturates at about 1.1-1.5 workflows per second; processes scale almost linearly

| sessions N | P = 1 | P = 2 | P = 4 | P = 8 |
|---|---|---|---|---|
| 1 | 63.5 | | | |
| 2 | 80.7 | 127.1 | | |
| 4 | 87.5 | 154.4 | 228.0 | |
| 8 | 82.5 | 171.9 | 313.9 | 477.4 |
| 16 | 76.2 | 158.5 | 321.3 | 534.3 |
| 32 | 73.5 | 151.5 | 305.4 | **552.6** |

(correct workflows per minute, medians of 3 repetitions; ranges within about 4% in all cells)

* **A single process peaks at 87.5 correct workflows/min (1.46/s) at 4 sessions and declines slightly to 73.5/min at 32 sessions** (contention). Its CPU use is 1.0 core (application) plus 0.6 core (PostgreSQL): the process is CPU-bound on one core, as in Stage 1 on V1 (about 1.7 workflows/s there; the workflows differ, so this is not a like-for-like comparison).
* **Processes scale with 94% efficiency**: 8 processes at 8 sessions deliver 477 workflows/min = 59.7 per process against 63.5 for one session alone; at 32 sessions 552.6/min with 8 processes against 73.5 with one (7.5x).
* **Latency follows queueing at the process:** median workflow latency 1.10 s (N = 1), 5.8 s (N = 8, P = 1), 12.4 s (N = 16), **24.7 s (N = 32, p95 29.5 s)**; with 8 processes at 32 sessions the median is 3.0 s (p95 4.0 s). Session start, which reads about 47 distinct-value samples per session, rises from 0.13 s alone to 4.4 s at 32 sessions in one process.
* **Slot cap is not the limiter:** raising the documented slot variable from 4 to 8 left throughput unchanged (73.6 versus 76.2 at N = 16; 73.9 versus 73.5 at N = 32). The admitted concurrency maximum is 4 with the default cap (reached from N = 16) and 7-8 with the variant.

### 2.2 With a realistic model latency the control plane is not the bottleneck

With a simulated 20 s per model request (3 requests per workflow), one process delivers **7.4 / 13.6 / 23.9 correct workflows per minute at 8 / 16 / 32 sessions**, median latency 64 / 69 / 75 s, using 0.08-0.32 application cores. That is 9-33% of the same process's measured capacity (73-83 per minute without model latency). The L2-B live measurement at 4 concurrent consultations was 3.9 correct workflows per minute: **the observed live rate is about 5% of one process's control-plane capacity and 0.7% of eight processes'**. The model server, not the application, would bind at these concurrencies (this is a comparison of measured figures, not a prediction of LIVE behaviour).

### 2.3 Open loop and saturation

| arrival rate /s | workflows | correct wf/min | achieved concurrency | median s | p95 s | PG connections max |
|---|---|---|---|---|---|---|
| 0.5 | 30 | 46.0 | 1.1 | 1.3 | 2.5 | 6 |
| 1.0 | 53 | 69.8 | 3.0 | 2.5 | 4.9 | 12 |
| 1.5 | 81 | 78.4 | 18.0 | 13.8 | 21.5 | 40 |
| 2.0 | 95 | 75.2 | 33.1 | 28.8 | 42.9 | 62 |
| 3.0 | 130 | 70.2 | 61.1 | 55.4 | 91.0 | 74 |

One process saturates between 1.0 and 1.5 arrivals per second; beyond that the throughput stays near 70-78 per minute and the latency grows without bound (queueing, not failure): all 389 open-loop workflows were correct, none dropped.

### 2.4 Database connections and locks

About **2 PostgreSQL connections per session** (3.0 at N = 1, 2.0 at N = 2-16, 1.6 at N = 32); the maximum observed was **74** (open loop, 61 workflows in flight) and 69 (32 sessions with simulated model latency), **never reaching `max_connections` 100**; the pre-registered hypothesis that 32 sessions in one process would exhaust the default was **not confirmed** in these runs. Peak active backends 21; **lock waiters: 0 in every sample of every cell**; no connection errors, no timeouts. The number of connections that 100 allows is roughly 45-50 sessions in flight per database at 2 per session (arithmetic, not a measurement).

## 3. Isolation, authorization and failure recovery

| control | result |
|---|---|
| **Isolation** (canaries and digests, all 5,663 correct workflows) | **0 violations**: no foreign canary in any own export or message; each export contains its own canary; 0 incorrect publications; 0 worker failures |
| **Authorization audit at concurrency** (3 passes: 8 sessions x 1 process, 32 x 1, 32 x 4; 144 workflows) | the server's statement log (7,713 source reads) reconciles with the application's audit records: **144 approved executions and 807 verification reads each match one admitted audit record of an approved run with the same statement hash; 6,762 reads are session-start value sampling; 0 unreconciled; 0 audit records without a logged read** |
| **Double approval** (32 sessions x 3 simultaneous approvers, 3 repetitions = 96 runs) | **exactly one execution and one publication in 96/96 runs**; the other approvers were told the approval was already used (`replayed`) |
| **Backend termination** (8 sessions for 40 s, a random PostgreSQL backend killed every 1.5 s; 24-25 kills per run, 3 runs, 227 workflows) | **0 incorrect publications**; every failure was a failed-closed outcome (nothing published); failure kinds: connection lost, `AdminShutdown`, access unavailable at session open, `unverified`, `refused`, `failed`; the next workflow of the same session succeeded in 70%, 59% and 64% of cases against unconditional success rates of 62%, 61% and 54%: **a failure left no degraded session behind** (failures are independent of the previous one at this injection rate) |

Notes: (1) the multiset audit reconciliation proves each read had an approved, admitted, byte-identical statement behind it; it **cannot attribute a read to a particular session** when sessions run identical statements (the v3 one-run-per-hash rule calls those ambiguous, which is why a multiset rule was used; stated openly). (2) **Session-start value sampling is a read of source data with no approval record, by design** (about 47 bounded `SELECT DISTINCT ... LIMIT` statements per session over catalogued columns of the principal's authorized tables, to give the planner value hints). The earlier LIVE audits (L1B/L1C/L1D, V2F, L2-B) excluded session-start statements by starting their statement monitor after the session was created; **"zero unauthorized reads" in those records means zero unauthorized analytical reads after session start**. Public wording must say so. (3) One failure kind (`AttributeError ... 'run_id'`) is raised by the harness itself when a killed connection left no run to approve; it is counted as a failed workflow and is not an application result.

## 4. Hypotheses stated in advance

| hypothesis | result |
|---|---|
| H-P3-1 control-plane capacity exceeds the real-model workflow rate by more than an order of magnitude | **supported by arithmetic**: 73-88 workflows/min per process (up to 553 with 8) against 3.9/min observed live at C = 4; with simulated 20 s model calls one process runs at 9-33% load at 8-32 sessions |
| 32 sessions in one process exhaust 100 connections | **not confirmed**: maximum 74 |
| isolation and authorization hold at every level | **held** in 5,663 workflows, 96 double approvals, 144 audited workflows |
| failure recovery | failures fail closed, no incorrect publication in 227 fault-injected workflows; recovery not worse than baseline |

## 5. Limitations (do not weaken)

1. Scripted model; synthetic fixture of 84 K source rows (workflow cost is dominated by session start, verification and export, not data volume; see E-P2 for volume); 10 variants of four families; the delivered datasets are 100-600 rows.
2. One host, shared (load average 27-34); 30 pinned cores; 3 repetitions per cell, medians with min-max, no confidence intervals.
3. **One journey** (plan, compile, approve, export). Revisions, clarifications and long conversations were not exercised here.
4. Sessions are threads in one process (as Streamlit runs them) and, for P > 1, separate processes sharing one database; not a distributed deployment, no load balancer, no web server in the loop.
5. "Admitted concurrency" is the approval slot gate only; the application has no admission control before it, so offered load beyond capacity shows up as latency, not as rejections (no overload protection was observed or tested).
6. The audit reconciliation is aggregate per cell (multiset), not per session.
7. Fault injection was one kind (backend termination); lock contention, disk and memory pressure, network faults and database restart were not injected.
8. Implementer-authored harness; an independent reviewer later re-parsed every raw record and audited the results (the required qualifiers are in the evaluation report); the experiments were not re-executed independently.
