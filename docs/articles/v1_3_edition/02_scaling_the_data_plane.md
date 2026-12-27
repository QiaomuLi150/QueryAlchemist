<sub>QUERYALCHEMIST ENGINEERING SERIES · PART 2 OF 4</sub>

> [!WARNING]
> **Historical edition (v1.3.0, 2026-12-25).** This article describes the earlier seven-table consultant evaluated on a Home Credit-style synthetic sample. Its measurements belong to that version and are not evidence about the current system. The current series is in [the articles index](../README.md).


# Scaling Governed Analytics to Ten Million Records

*How should engineers find and rank the bottlenecks of a governed analytical data path? A measurement of what governance costs as source data and delivered data grow, and which of that cost is worth attacking first.*

<sub>**[Read on the web](https://qiaomuli150.github.io/QueryAlchemist/02-scaling-the-data-plane.html)** · About 16 min read · [All articles](../README.md) · [Evidence trace](../EVIDENCE_TRACE.md) · [Figure notes](../FIGURES.md)</sub>

<table><tr><td>

**In short**

- **Correct first, then timed.** 546 of 546 runs delivered a dataset equal to an independent oracle, on synthetic databases of up to 10,027,398 rows summed over 7 tables, with a scripted model and no model latency. [More](#results)
- **The ratio hides the floor.** The governed path cost 51 to 83 times direct execution at the smallest tier and 5.1 to 10.8 times at the largest, because it has a floor of fixed work; the absolute gap still grew. [More](#the-ratio-hides-the-floor)
- **One check reads source data.** For the multi-table and temporal plans verification is the largest stage at the largest delivered size, and the timing counterfactual grows with source volume; pinning numeric-library threads cut CPU 2.5 to 5.6 times. [More](#from-measurement-to-priorities)
- **Optimizing the query alone would miss most of the cost.** Executing the approved statement was 22% of the approval step for the multi-table plan. The priority list separates measured improvements, hypotheses the evidence supports and untested proposals, and does not trade away verification to buy latency. [More](#from-measurement-to-priorities)

</td></tr></table>

**Priorities at a glance** (details and evidence in [From measurement to priorities](#from-measurement-to-priorities)):

| # | Candidate | Status |
|---|---|---|
| 1 | Pin numeric-library threads | **measured** improvement: 2.5 to 5.6 times less CPU at equal or shorter wall time |
| 2 | Rework the timing counterfactual check (reuse the executed snapshot, or one scan in the database) | **hypothesis** the evidence supports: 73% of verification for the multi-table plan, and the only stage that grows with source volume |
| 3 | Batch or cache the catalogue and gateway statements (173 per approval, 10 reading source data) | **untested** |
| 4 | The profile, guidance, save and gateway stage at large delivered sizes | **evidence-supported**; remedies untested |
| 5 | Export and materialization | **measured cost**, small beside verification at these sizes |

Rule throughout: no optimization may weaken what verification establishes (no sampling of rows as a quiet default).

> [!NOTE]
> **Evidence note.** This article measures the data plane of QueryAlchemist, a research prototype, on synthetic consumer-credit-style data, with a scripted model and fixed, preapproved plans. It says nothing about how long a consultation takes or how many a system can serve; [Article 3](https://qiaomuli150.github.io/QueryAlchemist/03-high-concurrency-llm-analytics.html) covers that. "Ten million" is an aggregate: the largest database holds 10,027,398 rows summed over 7 tables. The measurements were checked by an independent reviewer using automated, model-based procedures (not human peer review, not third-party replication), who re-parsed every raw record and found the same 546 runs.

<details>
<summary>Contents</summary>

- [The ratio hides the floor](#the-ratio-hides-the-floor)
- [From compiled statement to delivered file](#from-compiled-statement-to-delivered-file)
- [How we measured it](#how-we-measured-it)
- [Results](#results)
- [From measurement to priorities](#from-measurement-to-priorities)
- [What this does not show](#what-this-does-not-show)
- [Lessons](#lessons)

</details>

## The ratio hides the floor

At the smallest database we built, the governed path delivered a dataset in 0.30 to 0.86 seconds. The same statement, run directly by the same read-only role, took 6 to 11 milliseconds. The governed path was 51 to 83 times slower. (The V1.2.1 evaluation report quotes 54 to 80 times for this tier because that range comes from the two plans the E-P2 scalability report tabulates there, the filter plan, 54 times, and the multi-table plan, 80 times; the report now says so. The 51 to 83 here covers all four plans: grouped aggregation 51, filter 54, multi-table 80, temporal 83. All four recompute from the raw records.) At the largest database the factor was 5.1 to 10.8, and a reader who stops there concludes that governance gets cheaper as data grows. It does not: the absolute gap grew from a fraction of a second to nearly ten. The multi-table plan delivering every eligible applicant took 12.1 s governed against 2.3 s direct. The ratio fell because the governed path has a floor of fixed work, and the direct run is almost free at the small end.

This article is about that floor and about what sits on top of it. The question is narrow: **when an application compiles a statement, makes you approve exactly that statement and then verifies the result before handing it over, how do the cost and the correctness of that path change with the amount of data read and the amount delivered?** It is a data-plane question. We answer it with a fixed plan and no model in the loop, so the numbers contain no model latency.

### What "ten million" means

The four database tiers hold 9,761, 98,616, 1,002,315 and 10,027,398 rows *in total across 7 base tables*. At the largest tier the applicant table has 258,500 rows and the largest single table, `hc.bureau_balance`, has 4,071,666 (41% of the total); the database is 1.88 GB. A claim about a ten-million-row table would be wrong and we do not make one.

## From compiled statement to delivered file

<p align="center"><img src="../figures/article2/a2_data_path.png" alt="From compiled statement to delivered file, with the stage timers"></p>

**Figure 1. From compiled statement to delivered file, and what is timed.** *Design diagram: no measurement.* Compilation comes before approval; after approval the governed path adds verification, profiling, a workspace record and an export to the one statement the direct reference runs. Conditions: design as implemented in V1.2.1; in the study the approval is scripted and costs no waiting; the direct reference runs the same statement as the same read-only role.


The order matters, because it decides what the timers cover. The application first **compiles** the typed plan into one SQL statement through reviewed operators, and the analyst is shown that exact statement. The analyst **approves** it; in this study the plans are scripted and preapproved, so the approval costs no waiting. The approval then runs one step in which the application **executes** the approved statement once, in one read-only transaction on a consistent snapshot, **verifies** the delivered rows against the plan (population, grain, required columns, source values, feature lineage, timing and value ranges), and profiles the data, writes guidance text, saves the workspace record and runs its own gateway checks (one timer for those four, which we call *profile, guidance, save, gateway*). Finally it **exports** a zip of the dataset, the statement and the specification. Compilation is therefore timed with the governed path but happens before approval. The direct reference starts from the same statement (given, so it has no compile stage) and does the execute-and-fetch step and a CSV write.

One check matters below. The *timing counterfactual* re-runs the dataset query for history tables that hold rows dated later than the application, to confirm that no feature used the future.

*Alternatives.* Executing candidate queries and using the results as evidence is an established idea in text-to-SQL; execution-guided decoding conditions generation on the results of executing partial queries [R13]. That family is cheap and has no approval gate. A sandbox copy removes the authorization question but not the consistency or verification costs, and adds a copy. A metrics layer, which generates SQL from definitions made once [R16], narrows what can go wrong in the query and complements checking the delivered dataset. We chose to approve the exact statement, run it once as a read-only role, verify the result and keep every step in the application, at the price of extra reads and seconds. This article measures that price. It does not argue that the alternatives are worse.

## How we measured it

**Source volume and delivered volume are separate axes.** A modeling dataset is usually far smaller than the history it is built from. If only "the database" is scaled, a slow case may be slow because of what it reads or because of what it delivers. Delivered size is set by a numeric threshold on an external-score column (about 1,000, 10,000, 100,000 rows and "everyone eligible", 211,318 at the largest tier), never by `LIMIT`, so the query still has to find its rows.

**Synthetic data.** A seeded generator builds a consumer-credit-shaped schema (an applicant table and six history tables) with invented values, at four sizes; the same seed reproduces the same database.

**Four families of operation** stand for what a modeling dataset needs: *filter and projection* (five columns), *multi-table features* (six columns from three child relations), *temporal features* (relative-day windows over two child tables, five columns) and *grouped aggregation* (two rows delivered). Each is a typed plan fed to the application's public interface with a scripted model, so repetitions are identical.

**Three arms.** The same compiled statement run *direct* (execute, fetch all rows, write a CSV), *governed* (the default path), and governed with the numeric-library thread variables pinned to one, which is a configuration change only.

**Correctness is a precondition.** For every cell a pandas oracle computes the expected dataset from the generated frames, not from PostgreSQL or application code, and a canonical digest of the delivered rows must equal it. The comparison has its own negative controls: it ignores row and column order and changes when a value moves by 0.001, a row is dropped, a column is renamed or the population changes.

**Repetition and resources.** Five timed repetitions plus a first execution per cell and arm, each in a fresh process with arm order rotated; medians with min and max, never percentiles of five numbers. The host was shared, and its load average was read only at stage boundaries. The run ledger holds eight readings (one-minute 27.37 to 33.41; 26.96 to 33.87 across the one-, five- and fifteen-minute figures), and the four per-tier metadata records add four more, twelve boundary readings in all (one-minute 27.26 to 33.41). The load between those moments is not recorded, so no claim is made about the load during any single timing; the repository's [erratum](https://github.com/QiaomuLi150/QueryAlchemist/blob/main/docs/evidence/ERRATUM_HOST_LOAD.md) corrects earlier statements of it. The benchmark and its database were pinned to 30 cores chosen as least busy at the start. CPU is process-tree CPU including parallel workers that have already exited, validated at 1.00 CPU per wall second for a known single-thread burn and 4.97 for a four-worker scan.

Five qualifiers travel with every number below. (a) The row counts are aggregates over seven tables. (b) "Cold" means cold PostgreSQL shared buffers; the operating-system page cache was not dropped, so first executions are not cold-disk measurements (the first execution of each large governed cell took a median of 1.02 times the median of the timed repetitions, range 0.93 to 1.06 over 13 cells, which is what a warm cache predicts). (c) Unrelated offline tests ran on other cores during the 1 M tier. (d) A skewed fan-out shape was not run. (e) Plans were scripted and preapproved, so this is data-plane cost and not workflow throughput.

## Results

**Every delivered dataset was correct first: 546 of 546 runs equalled the oracle.** A fast path that delivers a wrong dataset is not fast, so this comes before any timing.

### Source volume: latency grows far more slowly than the data

<p align="center"><img src="../figures/article2/a2_fig1_source_volume.png" alt="Latency versus source volume for four plan families" width="619"></p>

**Figure 2. Latency versus source volume.** *Scripted model, offline.* The governed path costs 5.1 to 10.8 times the direct reference at the largest tier and 51 to 83 times at the smallest, where fixed costs dominate. Conditions: scripted deterministic plans, synthetic data, 30 pinned cores on a shared host, medians of 5 repetitions; about 1,000 delivered rows, except the filter, multi-table and temporal points at the smallest tier (hollow: all 211 eligible rows) and the grouped aggregation (2 rows at every tier). Unit: seconds per delivered dataset. Tested range: 9,761 to 10,027,398 aggregate source rows over 7 tables.


Hold the delivered size near 1,000 rows and grow the database tenfold, from 1,002,315 to 10,027,398 rows (a factor of 10.0). The governed latency grew by a factor of 1.56 to 2.14 depending on the plan. The direct reference grew too, but from a very small base. In the filter plan, for example, the governed total was 0.58 s against 0.054 s direct at the largest tier. Two features of the figure are easy to misread. The smallest tier holds only 211 eligible rows, so its filter, multi-table and temporal points deliver all of them instead of about 1,000; they are drawn hollow and are not joined to the lines. And the grouped aggregation delivers two rows at every tier, because its output is a summary and not a population; its line is not comparable in delivered size with the other three. The report on these runs attributes the slow growth to the plans reaching their rows through indexes; the grouped plan, which scans, grew by 2.9 governed and 4.4 direct. The one verification component we can show growing with source volume is the timing counterfactual, below.

### Delivered volume: where the seconds go

<p align="center"><img src="../figures/article2/a2_fig2_delivered_volume.png" alt="Execution, verification and export cost against delivered volume" width="527"></p>

**Figure 3. Delivered volume: where the time goes.** *Scripted model, offline.* For the multi-table and temporal plans verification is the largest stage at the largest delivered size; for plain filtering the largest part is profile, guidance, save and gateway. Conditions: scripted deterministic plans, synthetic data, 10.0 M aggregate source rows, medians of 5 repetitions. Unit: seconds per delivered dataset, by stage. Tested range: 1,000 to 211,318 delivered rows.


At the largest database, delivering 211,318 rows instead of 1,000 (a factor of 211) multiplied the governed latency by 4.3 to 8.8. Between 10,000 and 100,000 delivered rows, each further 1,000 rows cost the governed path 25 to 54 ms and the direct reference 4.3 to 13.8 ms. The stage mix changes with the plan. For the multi-table plan delivering 100,000 rows the governed total was 8.64 s, of which executing the approved statement was 1.81 s and verification 5.22 s: verification was 65% of the approval step and execution only 22%. For the temporal plan verification was 61% and for plain filtering 38%.

| plan | rows delivered | direct, s | governed, s | governed / direct |
|---|---:|---:|---:|---:|
| filter and projection | 1,000 | 0.054 | 0.58 | 10.8 |
| filter and projection | 10,000 | 0.087 | 0.73 | 8.4 |
| filter and projection | 100,000 | 0.478 | 3.00 | 6.3 |
| filter and projection | 211,318 | 0.924 | 5.08 | 5.5 |
| multi-table features | 1,000 | 0.270 | 2.63 | 9.8 |
| multi-table features | 10,000 | 0.450 | 3.75 | 8.3 |
| multi-table features | 100,000 | 1.688 | 8.64 | 5.1 |
| multi-table features | 211,318 | 2.323 | 12.12 | 5.2 |
| temporal features | 1,000 | 0.217 | 2.22 | 10.2 |
| temporal features | 10,000 | 0.392 | 3.43 | 8.8 |
| temporal features | 100,000 | 1.284 | 6.93 | 5.4 |
| temporal features | 211,318 | 1.510 | 9.50 | 6.3 |
| grouped aggregation | 2 | 0.226 | 1.17 | 5.2 |

Medians of five repetitions at the largest tier (10,027,398 aggregate source rows). The ratio falls from about ten at 1,000 delivered rows to between five and six at the largest sizes, and it is not monotone for the temporal plan (5.4 at 100,000 rows, 6.3 for all). That is consistent with a fixed governed floor that matters less as both arms do more work; we did not isolate the floor's parts.

Serialization is a minor but visible part. The governed export is a zip (1.7 MB for 100,000 rows of the filter plan) and the direct reference a bare CSV (6.9 MB); exporting the whole eligible population of the filter plan took 1.02 s, against 0.21 s to write the direct CSV for 100,000 rows.

### Verification: one check dominates, and it reads source data

<p align="center"><img src="../figures/article2/a2_fig3_verification.png" alt="Where verification time goes" width="452"></p>

**Figure 4. Where verification time goes.** *Scripted model, offline.* One check, the timing counterfactual, is most of verification for the multi-table plan, and it grows with source volume because it re-reads history. Conditions: scripted deterministic plans, synthetic data, medians of 5 repetitions. Unit: seconds; share of the approval step. Tested range: source volume 98.6 K to 10.0 M rows; delivered 1,000 to 211,318 rows.


For the multi-table plan delivering 100,000 rows, one check accounts for 73% of verification: the timing counterfactual, 3.8 s of 5.2 s. Because it re-reads history it grows with source volume as well as with delivered volume: for the same 1,000 delivered rows its median is 0.18 s at 98,616 source rows, 0.29 s at 1,002,315 and 1.01 s at 10,027,398. A governed approval of that plan issues 173 PostgreSQL statements, 10 of which read source data; the direct reference issues one by construction.

### CPU, memory and numeric threads

<p align="center"><img src="../figures/article2/a2_fig4_cpu.png" alt="CPU per delivered dataset" width="544"></p>

**Figure 5. CPU per delivered dataset.** *Scripted model, offline.* Pinning numeric-library threads to one cut application CPU by 2.5 to 5.6 times for equal or shorter wall time. Conditions: process-tree CPU including exited parallel workers; scripted plans; 10.0 M source rows. Unit: CPU-seconds per delivered dataset. Tested range: 1,000 to 211,318 delivered rows.


The governed path used several times the CPU of the direct reference, and much of the excess was avoidable. Pinning the numeric-library thread variables (OpenBLAS, OpenMP, MKL and NumExpr set to one) cut the application's CPU by 2.5 to 5.6 times, while the wall time was equal or shorter: with default settings it was 1.02 to 1.21 times the pinned wall time. We did not isolate the mechanism; the usual explanation is that numerical libraries start a thread per core even for short operations, which burns CPU on coordination. This is a configuration finding on this host, and we did not vary the thread count between one and the default.

<p align="center"><img src="../figures/article2/a2_fig4_memory.png" alt="Peak memory per delivered dataset" width="433"></p>

**Figure 6. Peak memory per delivered dataset.** *Scripted model, offline.* Peak application memory stayed at or below 353 MB in the whole data-plane evaluation. Conditions: child-process RSS and PostgreSQL process-tree PSS sampled every 0.1 s; scripted plans; 10.0 M source rows. Unit: MB. Tested range: 1,000 to 211,318 delivered rows.


Memory stayed small. The largest application resident set in the whole evaluation was 353 MB and the largest PostgreSQL proportional memory 244 MB. The PostgreSQL points in the figure are not monotone in delivered rows because a short-lived parallel worker can fall between two samples taken every 0.1 s.

## From measurement to priorities

A latency number says where time went, not what to do about it. Four questions turn these measurements into a ranking: how large is the stage, does it grow with source volume or delivered volume, is it fixed work or variable work, and can it be reduced without weakening what the stage guarantees. The last question is the one that is easiest to forget.

**Fixed work against variable work.** At the largest tier a governed approval of 1,000 filter rows took 0.58 s against 0.054 s direct, a floor of roughly half a second that does not depend on how many rows are delivered. At 211,318 filter rows the gap is 5.08 s against 0.924 s. The floor matters for interactive use, where each consultation delivers one dataset; the variable part matters for batch use, where delivered size dominates. A system that serves both needs both numbers.

**Where the multi-table plan's 12.12 s goes at 211,318 delivered rows** (component medians do not sum exactly to the total): executing and fetching 2.40 s, verification 6.82 s, materialization 0.81 s, profiling and guidance 0.37 s and 0.73 s, export 0.68 s. Verification is 56% of the governed total, and executing the approved statement is 20%. At 100,000 rows the same plan spent 22% of the approval step on execution. Tuning the query alone would have addressed about a fifth to a quarter of it.

**Verification is not overhead to be removed; it is the product.** The timing counterfactual exists to catch a feature built from rows dated after the application. The ranking below changes how the check is computed, never what it establishes. Any change has to keep passing the checker's own negative controls (a moved value, a dropped row, a renamed column, a changed population) and the withholding behaviour on a failed check.

### The priority list

| Priority | Candidate | Basis | Status |
|---|---|---|---|
| 1 | **Numeric-library threading**: pin OpenBLAS, OpenMP, MKL and NumExpr threads to one | CPU per delivered dataset fell 2.5 to 5.6 times at equal or shorter wall time (default 1.02 to 1.21 times the pinned wall) | **measured improvement** on this host; the mechanism and the thread count between one and default were not isolated |
| 2 | **Timing counterfactual**: reuse the executed snapshot's rows instead of a second read, or push the check into the database as one scan | it is 73% of verification for the multi-table plan at 100,000 rows (3.8 s of 5.2 s), and the only stage seen growing with source volume at fixed delivered size (0.18, 0.29, 1.01 s) | **evidence-supported hypothesis** that it dominates and scales with source; no replacement was tried |
| 3 | **Statement count**: a governed approval issued 173 statements, 10 of which read source data | statement counts from the statement log; per-statement time was not measured | **hypothesis**: batching or caching catalogue and gateway checks may help; **untested** |
| 4 | **Profile, guidance, save and gateway** for plain filtering at large delivered sizes | comparable to verification at 100,000 rows and larger at the whole population | **evidence-supported**; remedies untested |
| 5 | **Export and materialization** as delivered size grows | export 1.0 s for the whole eligible population of the filter plan; zip 1.7 MB against a 6.9 MB CSV | **measured cost**; small against verification at these sizes; the 500,000-row export limit was never exercised |

**Not on the list, deliberately:** checking a *sample* of rows instead of all rows. It would cut verification time and weaken exactly the guarantee that makes the dataset deliverable. If a deployment ever needs it, it should be a visible, per-request, analyst-approved mode that is recorded in the specification, not a quiet default.

### What to measure next

Priorities 2 and 3 need per-statement timing; priority 2 needs a skewed fan-out dataset, because a skewed join stresses both the executor and the grain check in a way uniform synthetic data cannot. The data plane also needs a larger tier and a quiet host before any absolute number is quoted as a target.

## What this does not show

It does not show workflow performance: no model call, no analyst, no plan editing and no approval wait is in these numbers. The model's share of a real consultation is the subject of [Article 3](https://qiaomuli150.github.io/QueryAlchemist/03-high-concurrency-llm-analytics.html). It does not show behaviour beyond 10,027,398 aggregate rows or 211,318 delivered rows. It does not show real data distributions: the data are synthetic, so the indexed plans' slow growth with source volume may not hold on real distributions, and a skewed fan-out join, which would stress both the executor and the grain check, was not run. It does not isolate a single database table at ten million rows. And timings come from a shared host, so absolute values describe that host; the shapes (a floor, slow growth with source volume, verification-dominated feature plans) are the findings.

## Lessons

The question was how to identify and prioritize data-plane bottlenecks in a governed analytical system. In order:

1. **Make correctness a gate on every timed cell**, with negative controls on the checker. A fast path that delivers a wrong dataset is not fast.
2. **Scale source and delivered volume separately**, or a slow case cannot be explained. Which axis a stage follows decides whether it matters for your workload.
3. **Report the floor, not only the ratio.** A ratio against a near-free baseline is dominated by the baseline, and a falling ratio can hide a growing absolute gap.
4. **Break the total into stages before choosing what to tune.** Here the query was a fifth of the work; verification was more than half.
5. **Find the one check that reads source data.** It determines whether verification time follows the data you read or the data you deliver.
6. **Check configuration before blaming the database.** A thread setting removed more CPU than any change to the data path could have.
7. **Rank by size, scaling and safety together.** An optimization that weakens the guarantee the stage exists to give is not an optimization of that stage.
8. **Label each recommendation as measured, hypothesis or untested**, so the list can be audited against the evidence.

The measurements, the oracle and the figure sources are in the [repository](https://github.com/QiaomuLi150/QueryAlchemist/tree/v1.2.1-research-prototype/evaluation/evidence/ep2), and the full evaluation report is [here](https://github.com/QiaomuLi150/QueryAlchemist/blob/v1.2.1-research-prototype/docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md).

## References

- [R13] C. Wang et al. Robust text-to-SQL generation with execution-guided decoding. <https://arxiv.org/abs/1807.03100> (abstract and the execution-guided decoding section read).
- [R16] dbt Labs. About MetricFlow. <https://docs.getdbt.com/docs/build/about-metricflow> (full page read).

---


<table>
<tr>
<td width="50%" valign="top"><sub>← PREVIOUS</sub><br><a href="https://qiaomuli150.github.io/QueryAlchemist/01-inside-queryalchemist.html"><img src="../figures/covers/article1_card_1200x627.png" alt="Part 1: Beyond Text-to-SQL: Building a Conversational AI Data Consultant" width="100%"></a></td>
<td width="50%" valign="top" align="right"><sub>NEXT →</sub><br><a href="https://qiaomuli150.github.io/QueryAlchemist/03-high-concurrency-llm-analytics.html"><img src="../figures/covers/article3_card_1200x627.png" alt="Part 3: Scaling an LLM Analytics System: From Serving Throughput to Correct Dataset Delivery" width="100%"></a></td>
</tr>
</table>

<sub>QueryAlchemist engineering series · [All articles](../README.md) · Every result in this article is traced to a shipped record in [EVIDENCE_TRACE.md](../EVIDENCE_TRACE.md); figure conditions are in [FIGURES.md](../FIGURES.md).</sub>
