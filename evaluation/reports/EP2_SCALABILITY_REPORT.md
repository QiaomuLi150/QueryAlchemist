> *Release copy. This developer report was written before the independent audit of the same measurements. The audited figures and the qualifiers the reviewer required are in `docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md`; where the two differ, that report governs.*

# E-P2 offline data-plane scalability of frozen V1.2.1: report

Date 2026-12-22. Subject: V1.2.1 `fdd33505765ec67db6b374878a905a2c0ecc652a`, runtime tree `0a085e21...`, clean (each run re-checks). **Offline. Scripted model, deterministic preapproved plans, synthetic data, disposable embedded PostgreSQL 16.2. This is data-plane evidence; it is NOT end-to-end workflow throughput and involves no real model.** Author: the implementer (); **no independent confirmation yet.** Raw records: `evidence/ep2/`; derived tables: `figures/ep2/EP2_TABLES.md`; figures: `figures/ep2/*.svg`; harness: `harness/ep2_dataplane.py`.

## 1. What was run

| item | value |
|---|---|
| source sizes (all seven tables) | **9,761; 98,616; 1,002,315; 10,027,398** rows (1.8 GB database at the largest) |
| applicants / delivered populations | 258 to 258,500 applicants; population = cash-loan applicants with a known outcome and `ext_source_2 >= q`, q chosen so the delivered rows are about **1,000 / 10,000 / 100,000 / all** (exact counts in the tables); the grouped plan always delivers 2 rows. Cells that cannot be populated are absent (no 1,000-row cell at 9.8 K rows; 100,000 only at 10 M) |
| operation families | **F** filter and projection (5 columns); **J** multi-table features (bureau and previous-application aggregates, instalment count; 6 columns, 3 child relations); **T** temporal features (relative-day windows over bureau and instalments, 5 columns); **G** grouped aggregation over a join |
| arms | **D** matched direct PostgreSQL (execute the compiled statement as the read-only role, fetch all rows, write `dataset.csv`); **G** governed V1.2.1 default path (compile, approve with snapshot, execution, verification, profile, guidance, save; then `export_to` the zip of `dataset.csv`, `query.sql`, `specification.json`); **G1** as G with the numeric-library thread variables pinned to 1 (configuration only; run at 1 M and 10 M) |
| repetitions | 5 timed + 1 first execution (rep 0) per cell and arm, each in a fresh child process; arm order rotated each repetition; **546 runs**, every raw record kept |
| cache conditions | database server restarted before the first run of each tier (cold shared buffers, 128 MB); afterwards warm; the OS page cache could not be dropped (no privilege) so "cold" means cold shared buffers only. Rep 0 versus reps 1-5 (governed, 10 M): median ratio 1.06, so cold-start effects are small here |
| PostgreSQL | 16.2, default configuration (`shared_buffers` 128 MB, `work_mem` 4 MB, 2 parallel workers per gather, `max_connections` 100, JIT on) |
| host | shared; 30 cores selected as the least busy at start and enforced with `taskset` for the whole process tree; host load average 27-34 throughout; some small unrelated offline tests (E-P1 selftest, E-P3-A smoke test, negative controls) ran on other cores while the 1 M tier was running; nothing ran beside the 10 M tier |
| budget actually used | scratch peak 1.85 GB (budget 40 GB); builder peak RSS 4.9 GB; wall clock 63 minutes (10 M tier: 110 s to build, 42 min to run); all tier databases dropped; no network, GPU or provider |

## 2. Correctness (independent oracle and negative controls)

**546 of 546 runs delivered a dataset whose canonical digest, column set and row count equal those of an independent pandas oracle** computed from the generated frames (not from PostgreSQL, not from application code), for both arms and all tiers; 0 governed runs failed to publish; the governed statement was byte-identical to the direct statement in every run. Negative controls of the check itself (`receipts/ep2_negative_controls.json`): the digest is invariant to row and column order and **changes** when one value changes by 0.001, a row is dropped, a column is renamed or the population changes (all 4 families). Resource-measurement method validated (`receipts/cpu_method_validation.json`): a single-thread burn reads CPU/wall = 1.00; a 4-worker parallel scan reads 4.97, i.e. exited parallel workers are counted (the gap Stage 1 had).

## 3. Results

All times in seconds, medians of reps 1-5 (ranges in `EP2_TABLES.md`). "Total" for G is generate + approve + export; for D it is execute + fetch + csv write.

### 3.1 Latency, direct versus governed

| source rows | delivered | D total | G total | G / D |
|---|---|---|---|---|
| 9,761 | all (211), family F / J | 0.006 / 0.011 | 0.32 / 0.86 | 54x / 80x |
| 98,616 | 1,000 (F / J / T) | 0.010 / 0.025 / 0.021 | 0.34 / 0.96 / 0.91 | 35x / 39x / 44x |
| 1,002,315 | 1,000 (F / J / T) | 0.022 / 0.110 / 0.090 | 0.37 / 1.23 / 1.16 | 17x / 11x / 13x |
| 1,002,315 | all (21,090) | 0.089 / 0.266 / 0.175 | 1.14 / 2.51 / 1.83 | 13x / 9.5x / 10.5x |
| 10,027,398 | 1,000 (F / J / T) | 0.054 / 0.270 / 0.217 | 0.58 / 2.63 / 2.22 | 11x / 9.8x / 10x |
| 10,027,398 | 100,000 (F / J / T) | 0.478 / 1.69 / 1.28 | 3.00 / 8.64 / 6.93 | 6.3x / 5.1x / 5.4x |
| 10,027,398 | all (211,318) (F / J / T) | 0.924 / 2.32 / 1.51 | 5.08 / 12.12 / 9.50 | 5.5x / 5.2x / 6.3x |
| 10,027,398 | grouped aggregate (2 rows) | 0.226 | 1.17 | 5.2x |

Reading: the governance overhead is a **fixed cost of about 0.3 s (F, G) to 0.8 s (J, T) at small sizes** plus a part that grows with data; the ratio to direct execution therefore falls from 50-80x at 10 K rows to 5-6x at 10 M rows, while the **absolute** governed latency at 10 M rows is 0.6-12 s depending on what is delivered.

### 3.2 Source volume and delivered volume are separate factors

* **Source volume at fixed delivered size (about 1,000 rows), 1 M to 10 M source rows (10x):** governed total x1.56 (F), x2.14 (J), x1.91 (T), x2.9 (grouped); direct x2.5 (J) and x4.4 (grouped). Sub-linear because the plans reach their rows through indexes; the grouped plan scans and scales nearly with source size.
* **Delivered volume at fixed source (10 M), 1,000 to 211,318 delivered rows (211x):** governed total x8.8 (F), x4.6 (J), x4.3 (T): **marginal cost 25 ms (F), 54 ms (J), 39 ms (T) per additional 1,000 delivered rows** between 10 K and 100 K (direct: 4.3 ms and 13.8 ms for F and J), i.e. governed marginal cost per row is about 4-6x direct.
* Throughput of the governed path at 10 M source rows: **41,600 delivered rows/s (F, 211 K rows), 17,400 (J), 22,200 (T); 33,300 and 11,600 at 100 K rows (F, J)**.

### 3.3 Where the governed time goes (10 M source rows; stage timers of the application)

| cell | execute | verification (`validate`) | of which timing counterfactual | profile | guidance | save | export | approve total |
|---|---|---|---|---|---|---|---|---|
| F, 100,000 rows | 0.42 | 0.93 | 0.18 | 0.34 | 0.38 | 0.24 | 0.49 | 2.44 |
| J, 1,000 rows | 0.63 | 1.66 | 1.01 | 0.03 | 0.03 | 0.01 | 0.02 | 2.39 |
| J, 100,000 rows | 1.81 | 5.22 | **3.82** | 0.21 | 0.38 | 0.27 | 0.34 | 8.08 |
| T, 100,000 rows | 1.60 | 3.90 | 2.69 | 0.15 | 0.33 | 0.24 | 0.27 | 6.43 |
| grouped, 2 rows | 0.62 | 0.37 | 0.18 | 0.00 | 0.02 | 0.00 | 0.02 | 1.06 |

**Verification is 35-70% of the approval and, for the two feature families, one check dominates it:** the timing counterfactual is 61-73% of verification (3.8 s of 5.2 s for J at 100,000 rows). It **depends on source volume as well as on delivered volume**: for the same 1,000 delivered rows its median is 0.18 s (98 K source rows), 0.29 s (1 M) and 1.01 s (10 M) for J. Execution of the approved statement is 17-26% of the approval for the feature families (58% for the grouped aggregate). The statement trace (repetition 1) shows 118-173 PostgreSQL statements per governed approval of which 3-10 read source data (direct: 1); the governed path returns about 3.4x the tuples of the direct statement (J, 100,000 rows: 18.1 M versus 5.3 M) because verification re-reads.

### 3.4 CPU and memory

| 10 M source rows | app CPU s (G, default threads) | app CPU s (G1, 1 thread) | wall G / G1 | PostgreSQL CPU s (D / G) |
|---|---|---|---|---|
| F, 100,000 rows | 15.2 | 2.7 | 3.00 / 2.48 | 0.17 / 0.65 |
| J, 100,000 rows | 20.8 | 6.6 | 8.64 / 8.28 | 1.71 / 7.51 |
| J, all rows | 26.9 | 10.1 | 12.12 / 11.82 | -- |
| T, 100,000 rows | 17.0 | 5.3 | 6.93 / 6.53 | -- |
| grouped | 0.8 | 0.8 | 1.17 / 1.15 | 0.66 / 1.37 |

* **Numeric-library thread oversubscription reproduces on V1.2.1**: default threads burn 2.5-5.6x the application CPU for the same or slightly longer wall time (pinning to one thread was never slower and was up to 17% faster). The fix is configuration, not code (`OPENBLAS_NUM_THREADS` etc.).
* Application peak resident memory: 152 MB (idle) to 268 MB at 100,000 delivered rows, **353 MB maximum over all 546 runs**; PostgreSQL tree proportional memory peak 244 MB (default `shared_buffers` 128 MB). Memory is not the limit at 10 M source rows.
* Delivered size: 100,000 rows exported as 1.0-1.7 MB zip (direct CSV 3.5-6.9 MB); workspace state 18-49 KB (the dataset itself is not kept in it); export is linear in delivered rows (0.064 s at 10,000, 0.49 s at 100,000, 1.02 s at 211,318 for F).

## 4. Hypotheses stated in advance

| hypothesis | result |
|---|---|
| H-P2-1 verification dominates governed latency and grows with delivered rows, not source rows | **partly wrong**: verification dominates for J and T (61-70% of approval) and grows with delivered rows, **but its largest part (timing counterfactual) also grows with source rows** |
| H-P2-2 execution grows with source rows only for aggregation and temporal families | direct execution of the grouped plan grows about linearly (0.051 s to 0.226 s, 1 M to 10 M); selective feature queries grow 2-2.5x per 10x |
| H-P2-3 export is linear in delivered rows and small against verification below 100,000 rows | **confirmed**: export 0.34-0.49 s at 100,000 rows against 0.93-5.2 s verification |
| H-P2-4 default numeric threads waste CPU without changing wall time | **confirmed** (and pinning was never slower) |
| H-P2-5 skew raises aggregation and verification more than size | **not tested** (fan-out shape B was not run) |
| H-P2-6 no correctness failure at any size | **confirmed for 546/546 runs** (scripted plans, these four families) |

## 5. Limitations (do not weaken)

1. **Scripted model, deterministic preapproved plans:** says nothing about model latency, conversation, or the planner's behaviour. Not workflow throughput.
2. **Synthetic data**, one generator (about 38.7 source rows per applicant, no skew; the fan-out-heavy skewed shape was not run), four plan families, one PostgreSQL version and default configuration, no tuning.
3. **Shared host** (load 27-34); timings carry that noise; repetition ranges are small (usually within 5-10%) but there are only 5, so medians with min-max, no intervals, no percentiles.
4. OS page cache not dropped; "cold" = cold shared buffers.
5. The stage timers are the application's own and the resource sampler is mine; the CPU method was validated against known loads, not against an independent profiler. Database CPU is process-tree CPU (includes autovacuum and any other backend CPU during the interval; none was observed to matter).
6. The 10 M tier is the largest tried; nothing extrapolates beyond 10 M source rows or 211 K delivered rows. Delivered rows beyond the export limit (500,000) were not exercised.
7. Implementer-authored harness; an independent reviewer later re-parsed every raw record and audited the results (the required qualifiers are in the evaluation report); the experiments were not re-executed independently.
8. Wall times at 1 M were measured while small unrelated offline tests ran on other cores (see section 1).

## 6. Figures

`fig1_latency_vs_source_rows_1000_delivered.svg`, `fig1b_..._10000_delivered.svg` (latency vs source rows, direct vs governed); `fig2_latency_vs_delivered_rows_{1m,10m}_{F,J,T}.svg`; `fig3_governed_stages_10m.svg` (stage bars); `fig4_cpu_seconds_{F,J,T}.svg` (application plus PostgreSQL CPU-seconds, default threads, one thread and direct). The data of every point is in the `<title>` of its marker.
