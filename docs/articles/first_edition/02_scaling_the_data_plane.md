# Scaling Governed Analytics to Ten Million Records

> **About this article.** The question this article answers: *when an application makes you approve a query and then verifies the result before handing it over, how do the cost and correctness of that approved-to-delivered path change with the amount of data read and the amount delivered?* **"Ten million" is an aggregate:** 546 measured runs used databases of up to 10,027,398 rows summed over 7 tables; the largest single table, `hc.bureau_balance`, has 4,071,666 rows. Every number is substituted from raw receipts by `tools/build_articles.py`. The measurements were audited by an independent reviewer who re-parsed all raw records and required the qualifiers listed in sections 5 and 7. No real model is involved anywhere in this article. The independent review and evaluation used automated, model-based procedures kept separate from the application's development: the workload, the held-out references, the comparator specification and the scoring were authored and sealed before execution, and the application's developers never saw the references. They are not human peer review, and they are not independent third-party replication of the experiments.

## 1. Motivation

A data scientist asks for a modeling dataset and gets a file. Between "approve" and "file" a governed application does a good deal more than run the query: it fixes a consistent snapshot, executes exactly the approved statement, checks the result against what the plan promised, profiles it, records it and writes an export. Once the model that drafted the plan is fast, cached or has already answered, that path is what the user waits for, and it is the only part of the system whose cost grows with the size of the data. If it is slow, people bypass it; if it is wrong, nothing else matters. We wanted to know what it costs, where the cost goes, and whether it stays correct as the data grows.

The subject is the data path of QueryAlchemist, a research prototype for obtaining model-ready datasets through conversation (article 1), frozen at one commit (V1.2.1, `fdd33505765e`).

## 2. The problem

Three questions, in order of how easily they are confused:

1. **Source volume versus delivered volume.** A modeling dataset is usually far smaller than the history it is built from. If we only scale "the database", a slow case could be slow because of what it reads or because of what it delivers. They need separate axes.
2. **Overhead versus floor.** Governance is only an "overhead" relative to something. The floor is the same statement run directly by the same read-only role.
3. **Cost versus correctness.** A path that is fast and delivers a wrong dataset is not fast. Every measured run must also be checked against an independent expected result.

## 3. Alternatives and trade-offs

*Execute first, check afterwards.* Using the outcome of executing candidate queries as evidence is an established idea in Text-to-SQL: execution-guided decoding conditions generation on the results of executing partial queries [R13]. That family of designs is the cheapest and carries no approval gate. *A sandbox.* Executing generated SQL in an isolated copy removes the authorization problem but not the consistency or verification costs, and for datasets of this size it adds a copy. *A semantic layer.* Generating SQL from typed metric definitions [R16] reduces what can go wrong in the query and complements, not replaces, checking the delivered dataset. *The choice made here*: approve the exact statement, run it once on a consistent snapshot as a read-only role, verify the dataset against the plan, and keep every step in the application, at the price of extra reads and extra seconds. This article measures that price; it does not argue that the alternatives are worse.

## 4. Design and implementation

The approved-to-delivered path has these stages, each with its own timer in the application: **compile** (the typed plan becomes SQL through reviewed operators), **approve** (gateway checks, snapshot, then **execute** as one read-only transaction), **verify** (checks of the delivered rows against the plan: population, entity grain, required columns, source values, feature lineage, timing, value ranges), **materialize** (convert the fetched rows to a frame and save the workspace record), **profile and guidance** (statistics and next-step text) and **export** (`dataset.csv`, `query.sql` and `specification.json` in one zip). One verification check matters below: the **timing counterfactual** re-runs the dataset query for history tables that hold rows later than the application date, to confirm that no feature used the future.

## 5. Evaluation method

*Isolating the data plane.* Four families of operation represent what a modeling dataset needs: **filter and projection** (five columns), **multi-table features** (six columns from three child relations), **temporal features** (relative-day windows over two child tables, five columns) and **grouped aggregation** (two rows delivered). Each is a typed plan fed to the application's public interface with a **scripted model**: the plan is fixed and preapproved, so repetitions are identical and no model latency enters the numbers. The data are synthetic (a consumer-credit-style generator); we built four source tiers of 9,761, 98,616, 1,002,315 and 10,027,398 rows.

*What "source rows" means.* Those four numbers are **aggregate row counts across 7 base tables.** At the largest tier the applicant table has 258,500 rows and the largest single table, `hc.bureau_balance`, 4,071,666 (10,027,398 rows in total, a 1.88 GB database). A claim about "a ten-million-row table" would be wrong and we do not make it.

*Delivered volume as a factor.* Delivered size is set by a numeric threshold on an external-score column (about 1,000, 10,000, 100,000 rows and "everyone eligible", 211,318 at the largest tier), never by `LIMIT`, so the query still has to find its rows. Combinations that cannot be populated are absent from the figures (the smallest tier has only 211 eligible applicants).

*Arms.* The same compiled statement, as the same role, run **direct** (execute, fetch all rows, write a CSV); **governed** (the default path above); and governed with the numeric-library thread variables pinned to one (configuration only).

*Correctness.* For every cell a pandas oracle computes the expected dataset from the generated frames (not from PostgreSQL or application code) and a canonical digest of the delivered rows must equal it; the check has its own negative controls (it ignores row and column order and changes when a value moves by 0.001, a row is dropped, a column is renamed or the population changes).

*Repetition and resources.* Five timed repetitions plus a first execution per cell and arm, each in a fresh process, arm order rotated; medians with min-max, never percentiles of five numbers. The host is shared (load average 27 to 34); the benchmark and its database were pinned to 30 cores chosen as the least busy at the start. CPU is the process-tree CPU including parallel workers that have already exited (validated: 1.00 CPU per wall second for a known single-thread burn, 4.97 for a four-worker scan).

*Qualifiers the independent reviewer required, which travel with every number below.* (a) The row counts are aggregates over seven tables. (b) "Cold" means cold PostgreSQL shared buffers (128 MB); the operating-system page cache was not dropped, so first executions are not cold-disk measurements. The first execution of each large governed cell took a median of 1.02 times the median of the five timed repetitions (range 0.93 to 1.06, 13 cells), which is what a warm page cache predicts. (c) Unrelated offline tests ran on other cores during the 1 M tier. (d) A skewed fan-out shape was not run. (e) Plans were scripted and preapproved, so this is data-plane cost and not workflow throughput.

## 6. Results and interpretation

**Correctness first: 546 of 546 delivered datasets equalled the oracle.** The reviewer re-parsed every raw record and found the same 546.

![Figure 1: source volume versus governed and direct latency](../../../figures/fig1_source_volume_latency.png)

*Source volume.* At about 1,000 delivered rows, going from 1 M to 10 M source rows (10x) multiplies governed latency by 1.56 (filter), 2.14 (multi-table) and 1.91 (temporal), because those plans reach their rows through indexes; the grouped plan, which scans, grows nearly linearly (direct execution 0.051 s to 0.226 s).

*What governance adds* is mostly a fixed cost plus a part that grows with the data. At the smallest tier the governed path is 54x to 80x slower than direct execution, because 0.32 to 0.86 s of fixed work dwarfs a 0.006 to 0.011 s query. At 10,027,398 aggregate source rows the ratio ranges from 5.1x (multi-table, 100,000 rows delivered) to 10.8x (filter, 1,000 rows), and the absolute governed latency is 0.58 s to 12.1 s depending on what is delivered. The ratio shrinks because the floor grows while the fixed cost does not; it is not evidence that governance gets cheaper in absolute terms.

![Figure 2: delivered volume versus stage costs](../../../figures/fig2_delivered_volume_costs.png)

*Delivered volume* is the stronger driver: at 10,027,398 source rows, 1,000 to 211,318 delivered rows multiplies governed time by x8.8 (filter), x4.6 (multi-table) and x4.3 (temporal). Between 10,000 and 100,000 delivered rows each extra 1,000 rows costs 25, 54 and 39 ms governed against 4.3, 13.8 and 9.9 ms direct. Whole-path throughput at the largest tier is 41,610 delivered rows per second (filter) and 17,429 (multi-table).

**The cost components, reported separately** (median seconds at the 10,027,398-row tier, governed arm; the components are medians and do not sum exactly to the median total):

| plan, rows delivered | execute and fetch | verification | materialization | profile and guidance | export | median total, governed | median total, direct |
|---|---:|---:|---:|---:|---:|---:|---:|
| filter, 1,000 | 0.14 | 0.24 | 0.01 | 0.03 + 0.03 | 0.02 | 0.58 | 0.054 |
| filter, 100,000 | 0.42 | 0.93 | 0.33 | 0.34 + 0.38 | 0.49 | 3.00 | 0.478 |
| multi-table, 100,000 | 1.81 | 5.22 | 0.40 | 0.21 + 0.38 | 0.34 | 8.64 | 1.688 |
| multi-table, 211,318 | 2.40 | 6.82 | 0.81 | 0.37 + 0.73 | 0.68 | 12.12 | 2.323 |
| temporal, 211,318 | 1.91 | 5.14 | 0.66 | 0.21 + 0.73 | 0.54 | 9.50 | 1.510 |

Materialization is the conversion of the fetched rows to a frame plus saving the workspace record; the direct arm has no equivalent. Export is the zip of the three files; the direct arm writes one CSV in 0.14 s for the multi-table plan at 100,000 rows.

![Figure 3: where verification time goes](../../../figures/fig3_verification_breakdown.png)

*Verification dominates the feature plans.* It is 65% of the approval step for the multi-table plan (100,000 rows) and 61% for the temporal plan, but 38% for plain filtering; executing the approved statement is only 22% of the approval at that point. One check accounts for 73% of verification there: the timing counterfactual (3.8 s of 5.2 s). Because it reads source data, it grows with source volume as well as delivered volume: for the same 1,000 delivered rows its median is 0.18 s at 98,616 source rows, 0.29 s at 1,002,315 and 1.01 s at 10,027,398. A governed approval issues 173 PostgreSQL statements, 10 of which read source data (the direct arm runs one by construction). If one wanted to make this path cheaper, the evidence says to look at that check first, not at the query. We did not change it.

![Figure 4: CPU and memory](../../../figures/fig4_cpu_memory.png)

*CPU and memory.* With default settings the application burned 21 CPU-seconds to deliver the multi-table dataset at 100,000 rows in 8.6 s of wall time; pinning the numeric libraries to one thread cut that to 6.6 CPU-seconds with wall time 8.3 s. Across the six large cells the default used 2.5x to 5.6x the CPU of the pinned configuration, while its wall time was 1.02x to 1.21x that of the pinned one (never shorter): on a shared host that is wasted energy and stolen cores. Memory is not the constraint: the application's peak resident memory over all 546 runs was 353 MB; PostgreSQL's tree peaked at 244 MB proportional memory at default settings.

## 7. Failures, limits and lessons

*Hypotheses that were wrong or only partly right.* We expected verification to grow with delivered rows only; its largest part also grows with source volume. We expected pinning the numeric libraries to one thread to cost wall time; it did not: in the six large cells the pinned configuration was never slower than the default. The earlier offline study of the previous version had missed the CPU of parallel database workers, so we validated the CPU reader on known loads before trusting it; it passed.

*Limits.* Scripted model and fixed plans, so this is not workflow throughput; synthetic data without skew; four plan families; one PostgreSQL version at default configuration; a shared host and five repetitions per cell (medians with ranges, no intervals); the operating-system cache was not dropped; nothing beyond 10,027,398 aggregate source rows or 211,318 delivered rows; skewed fan-out untested; the harness is ours, and although an independent reviewer re-parsed every raw record and confirmed the digests, columns and row counts, the experiments were not re-executed independently. **Design alternatives are analysis only and none was implemented:** bound or skip the counterfactual where the compiler can prove no future rows are read (a safety property, so a proof obligation must replace it), batch the verification reads, stream the export, tune the database. Each would be a new candidate with its own evaluation.

*Lessons.* Separate source volume from delivered volume, and say whether a row count is one table or many. Report governance as a fixed plus a variable part, and a ratio only with the absolute numbers beside it. Find the dominant check with stage timers before designing anything. Measure CPU-seconds, not only wall time. Validate the measurement method on a known load and keep a negative control for the correctness check itself.

## References

[R13] Wang et al., *Robust Text-to-SQL Generation with Execution-Guided Decoding* (arXiv 1807.03100), abstract only. [R16] dbt Labs, *About MetricFlow* (documentation). Full metadata and the depth to which each was read: `docs/related-work/REFERENCE_VERIFICATION.md`.

*Evidence: register entries EP-1, EP-2; figures 1-4; receipts `evaluation/evidence/ep2/`.*
