# Scaling Governed Analytics to Ten Million Records

> **About this article.** The question this article answers: *when an application makes you approve a query and then verifies the result before handing it over, how do the cost and correctness of that approved-to-delivered path change with the amount of data read and the amount delivered?* **"Ten million" is an aggregate:** {{ep2.runs}} measured runs used databases of up to {{a.src.10m|,}} rows summed over {{ep2.tables}} tables; the largest single table, `{{ep2.largest_table.name}}`, has {{ep2.largest_table.rows|,}} rows. Every number is substituted from raw receipts by `tools/build_articles.py`. The measurements were audited by an independent reviewer who re-parsed all raw records and required the qualifiers listed in sections 5 and 7. No real model is involved anywhere in this article. The independent review and evaluation used automated, model-based procedures kept separate from the application's development: the workload, the held-out references, the comparator specification and the scoring were authored and sealed before execution, and the application's developers never saw the references. They are not human peer review, and they are not independent third-party replication of the experiments.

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

*Isolating the data plane.* Four families of operation represent what a modeling dataset needs: **filter and projection** (five columns), **multi-table features** (six columns from three child relations), **temporal features** (relative-day windows over two child tables, five columns) and **grouped aggregation** (two rows delivered). Each is a typed plan fed to the application's public interface with a **scripted model**: the plan is fixed and preapproved, so repetitions are identical and no model latency enters the numbers. The data are synthetic (a consumer-credit-style generator); we built four source tiers of {{a.src.10k|,}}, {{a.src.100k|,}}, {{a.src.1m|,}} and {{a.src.10m|,}} rows.

*What "source rows" means.* Those four numbers are **aggregate row counts across {{ep2.tables}} base tables.** At the largest tier the applicant table has {{ep2.applicants_10m|,}} rows and the largest single table, `{{ep2.largest_table.name}}`, {{ep2.largest_table.rows|,}} ({{a.src.10m|,}} rows in total, a {{ep2.pg_gb_10m|.2f}} GB database). A claim about "a ten-million-row table" would be wrong and we do not make it.

*Delivered volume as a factor.* Delivered size is set by a numeric threshold on an external-score column (about 1,000, 10,000, 100,000 rows and "everyone eligible", {{a.delivered_all.F|,.0f}} at the largest tier), never by `LIMIT`, so the query still has to find its rows. Combinations that cannot be populated are absent from the figures (the smallest tier has only 211 eligible applicants).

*Arms.* The same compiled statement, as the same role, run **direct** (execute, fetch all rows, write a CSV); **governed** (the default path above); and governed with the numeric-library thread variables pinned to one (configuration only).

*Correctness.* For every cell a pandas oracle computes the expected dataset from the generated frames (not from PostgreSQL or application code) and a canonical digest of the delivered rows must equal it; the check has its own negative controls (it ignores row and column order and changes when a value moves by 0.001, a row is dropped, a column is renamed or the population changes).

*Repetition and resources.* Five timed repetitions plus a first execution per cell and arm, each in a fresh process, arm order rotated; medians with min-max, never percentiles of five numbers. The host is shared (load average 27 to 34); the benchmark and its database were pinned to 30 cores chosen as the least busy at the start. CPU is the process-tree CPU including parallel workers that have already exited (validated: 1.00 CPU per wall second for a known single-thread burn, 4.97 for a four-worker scan).

*Qualifiers the independent reviewer required, which travel with every number below.* (a) The row counts are aggregates over seven tables. (b) "Cold" means cold PostgreSQL shared buffers (128 MB); the operating-system page cache was not dropped, so first executions are not cold-disk measurements. The first execution of each large governed cell took a median of {{ep2.rep0_over_median_10m_G.median|.2f}} times the median of the five timed repetitions (range {{ep2.rep0_over_median_10m_G.min|.2f}} to {{ep2.rep0_over_median_10m_G.max|.2f}}, {{ep2.rep0_over_median_10m_G.n}} cells), which is what a warm page cache predicts. (c) Unrelated offline tests ran on other cores during the 1 M tier. (d) A skewed fan-out shape was not run. (e) Plans were scripted and preapproved, so this is data-plane cost and not workflow throughput.

## 6. Results and interpretation

**Correctness first: {{ep2.digest_ok}} of {{ep2.runs}} delivered datasets equalled the oracle.** The reviewer re-parsed every raw record and found the same {{ep2.digest_ok}}.

![Figure 1: source volume versus governed and direct latency](../../../figures/fig1_source_volume_latency.png)

*Source volume.* At about 1,000 delivered rows, going from 1 M to 10 M source rows (10x) multiplies governed latency by {{a.src_growth_x.F|.2f}} (filter), {{a.src_growth_x.J|.2f}} (multi-table) and {{a.src_growth_x.T|.2f}} (temporal), because those plans reach their rows through indexes; the grouped plan, which scans, grows nearly linearly (direct execution {{a.dir.1m.G:fixed|.3f}} s to {{a.dir.10m.G:fixed|.3f}} s).

*What governance adds* is mostly a fixed cost plus a part that grows with the data. At the smallest tier the governed path is {{a.ratio.10k.F:all|.0f}}x to {{a.ratio.10k.J:all|.0f}}x slower than direct execution, because {{a.gov.10k.F:all|.2f}} to {{a.gov.10k.J:all|.2f}} s of fixed work dwarfs a {{a.dir.10k.F:all|.3f}} to {{a.dir.10k.J:all|.3f}} s query. At {{a.src.10m|,}} aggregate source rows the ratio ranges from {{a.ratio.10m.J:100000|.1f}}x (multi-table, 100,000 rows delivered) to {{a.ratio.10m.F:1000|.1f}}x (filter, 1,000 rows), and the absolute governed latency is {{a.gov.10m.F:1000|.2f}} s to {{a.gov.10m.J:all|.1f}} s depending on what is delivered. The ratio shrinks because the floor grows while the fixed cost does not; it is not evidence that governance gets cheaper in absolute terms.

![Figure 2: delivered volume versus stage costs](../../../figures/fig2_delivered_volume_costs.png)

*Delivered volume* is the stronger driver: at {{a.src.10m|,}} source rows, 1,000 to {{a.delivered_all.J|,.0f}} delivered rows multiplies governed time by x{{a.deliv_growth_x.F|.1f}} (filter), x{{a.deliv_growth_x.J|.1f}} (multi-table) and x{{a.deliv_growth_x.T|.1f}} (temporal). Between 10,000 and 100,000 delivered rows each extra 1,000 rows costs {{a.marg_gov_ms_per_1000.F|.0f}}, {{a.marg_gov_ms_per_1000.J|.0f}} and {{a.marg_gov_ms_per_1000.T|.0f}} ms governed against {{a.marg_dir_ms_per_1000.F|.1f}}, {{a.marg_dir_ms_per_1000.J|.1f}} and {{a.marg_dir_ms_per_1000.T|.1f}} ms direct. Whole-path throughput at the largest tier is {{a.thr_rows_s.10m.F:all|,.0f}} delivered rows per second (filter) and {{a.thr_rows_s.10m.J:all|,.0f}} (multi-table).

**The cost components, reported separately** (median seconds at the {{a.src.10m|,}}-row tier, governed arm; the components are medians and do not sum exactly to the median total):

| plan, rows delivered | execute and fetch | verification | materialization | profile and guidance | export | median total, governed | median total, direct |
|---|---:|---:|---:|---:|---:|---:|---:|
| filter, {{a.stage10m.F:1000.delivered_rows|,.0f}} | {{a.stage10m.F:1000.execute|.2f}} | {{a.stage10m.F:1000.validate|.2f}} | {{a.stage10m.F:1000.materialization_s|.2f}} | {{a.stage10m.F:1000.profile|.2f}} + {{a.stage10m.F:1000.guidance|.2f}} | {{a.stage10m.F:1000.export_s|.2f}} | {{a.stage10m.F:1000.total_s|.2f}} | {{a.stage10m.F:1000.direct_total_s|.3f}} |
| filter, {{a.stage10m.F:100000.delivered_rows|,.0f}} | {{a.stage10m.F:100000.execute|.2f}} | {{a.stage10m.F:100000.validate|.2f}} | {{a.stage10m.F:100000.materialization_s|.2f}} | {{a.stage10m.F:100000.profile|.2f}} + {{a.stage10m.F:100000.guidance|.2f}} | {{a.stage10m.F:100000.export_s|.2f}} | {{a.stage10m.F:100000.total_s|.2f}} | {{a.stage10m.F:100000.direct_total_s|.3f}} |
| multi-table, {{a.stage10m.J:100000.delivered_rows|,.0f}} | {{a.stage10m.J:100000.execute|.2f}} | {{a.stage10m.J:100000.validate|.2f}} | {{a.stage10m.J:100000.materialization_s|.2f}} | {{a.stage10m.J:100000.profile|.2f}} + {{a.stage10m.J:100000.guidance|.2f}} | {{a.stage10m.J:100000.export_s|.2f}} | {{a.stage10m.J:100000.total_s|.2f}} | {{a.stage10m.J:100000.direct_total_s|.3f}} |
| multi-table, {{a.stage10m.J:all.delivered_rows|,.0f}} | {{a.stage10m.J:all.execute|.2f}} | {{a.stage10m.J:all.validate|.2f}} | {{a.stage10m.J:all.materialization_s|.2f}} | {{a.stage10m.J:all.profile|.2f}} + {{a.stage10m.J:all.guidance|.2f}} | {{a.stage10m.J:all.export_s|.2f}} | {{a.stage10m.J:all.total_s|.2f}} | {{a.stage10m.J:all.direct_total_s|.3f}} |
| temporal, {{a.stage10m.T:all.delivered_rows|,.0f}} | {{a.stage10m.T:all.execute|.2f}} | {{a.stage10m.T:all.validate|.2f}} | {{a.stage10m.T:all.materialization_s|.2f}} | {{a.stage10m.T:all.profile|.2f}} + {{a.stage10m.T:all.guidance|.2f}} | {{a.stage10m.T:all.export_s|.2f}} | {{a.stage10m.T:all.total_s|.2f}} | {{a.stage10m.T:all.direct_total_s|.3f}} |

Materialization is the conversion of the fetched rows to a frame plus saving the workspace record; the direct arm has no equivalent. Export is the zip of the three files; the direct arm writes one CSV in {{a.stage10m.J:100000.direct_csv_write_s|.2f}} s for the multi-table plan at 100,000 rows.

![Figure 3: where verification time goes](../../../figures/fig3_verification_breakdown.png)

*Verification dominates the feature plans.* It is {{a.valshare.10m.J:100000|.0f}}% of the approval step for the multi-table plan (100,000 rows) and {{a.valshare.10m.T:100000|.0f}}% for the temporal plan, but {{a.valshare.10m.F:100000|.0f}}% for plain filtering; executing the approved statement is only {{a.exec_share.10m.J:100000|.0f}}% of the approval at that point. One check accounts for {{a.cf_share_of_validate_J100000|.0f}}% of verification there: the timing counterfactual ({{a.cf.10m.J:100000|.1f}} s of {{ep2.j100000_10m_stages.validate|.1f}} s). Because it reads source data, it grows with source volume as well as delivered volume: for the same 1,000 delivered rows its median is {{ep2.timing_counterfactual_J1000_by_tier_s.100k|.2f}} s at {{a.src.100k|,}} source rows, {{ep2.timing_counterfactual_J1000_by_tier_s.1m|.2f}} s at {{a.src.1m|,}} and {{ep2.timing_counterfactual_J1000_by_tier_s.10m|.2f}} s at {{a.src.10m|,}}. A governed approval issues {{a.pg_statements.J:100000.total}} PostgreSQL statements, {{a.pg_statements.J:100000.source_reads}} of which read source data (the direct arm runs one by construction). If one wanted to make this path cheaper, the evidence says to look at that check first, not at the query. We did not change it.

![Figure 4: CPU and memory](../../../figures/fig4_cpu_memory.png)

*CPU and memory.* With default settings the application burned {{a.app_cpu.J:100000.G|.0f}} CPU-seconds to deliver the multi-table dataset at 100,000 rows in {{a.wall.J:100000.G|.1f}} s of wall time; pinning the numeric libraries to one thread cut that to {{a.app_cpu.J:100000.G1|.1f}} CPU-seconds with wall time {{a.wall.J:100000.G1|.1f}} s. Across the six large cells the default used {{ep2.cpu_ratio_min|.1f}}x to {{ep2.cpu_ratio_max|.1f}}x the CPU of the pinned configuration, while its wall time was {{ep2.wall_ratio_min|.2f}}x to {{ep2.wall_ratio_max|.2f}}x that of the pinned one (never shorter): on a shared host that is wasted energy and stolen cores. Memory is not the constraint: the application's peak resident memory over all {{ep2.runs}} runs was {{ep2.max_app_rss_mb|.0f}} MB; PostgreSQL's tree peaked at {{ep2.max_pg_pss_mb|.0f}} MB proportional memory at default settings.

## 7. Failures, limits and lessons

*Hypotheses that were wrong or only partly right.* We expected verification to grow with delivered rows only; its largest part also grows with source volume. We expected pinning the numeric libraries to one thread to cost wall time; it did not: in the six large cells the pinned configuration was never slower than the default. The earlier offline study of the previous version had missed the CPU of parallel database workers, so we validated the CPU reader on known loads before trusting it; it passed.

*Limits.* Scripted model and fixed plans, so this is not workflow throughput; synthetic data without skew; four plan families; one PostgreSQL version at default configuration; a shared host and five repetitions per cell (medians with ranges, no intervals); the operating-system cache was not dropped; nothing beyond {{a.src.10m|,}} aggregate source rows or {{a.delivered_all.J|,.0f}} delivered rows; skewed fan-out untested; the harness is ours, and although an independent reviewer re-parsed every raw record and confirmed the digests, columns and row counts, the experiments were not re-executed independently. **Design alternatives are analysis only and none was implemented:** bound or skip the counterfactual where the compiler can prove no future rows are read (a safety property, so a proof obligation must replace it), batch the verification reads, stream the export, tune the database. Each would be a new candidate with its own evaluation.

*Lessons.* Separate source volume from delivered volume, and say whether a row count is one table or many. Report governance as a fixed plus a variable part, and a ratio only with the absolute numbers beside it. Find the dominant check with stage timers before designing anything. Measure CPU-seconds, not only wall time. Validate the measurement method on a known load and keep a negative control for the correctness check itself.

## References

[R13] Wang et al., *Robust Text-to-SQL Generation with Execution-Guided Decoding* (arXiv 1807.03100), abstract only. [R16] dbt Labs, *About MetricFlow* (documentation). Full metadata and the depth to which each was read: `docs/related-work/REFERENCE_VERIFICATION.md`.

*Evidence: register entries EP-1, EP-2; figures 1-4; receipts `evaluation/evidence/ep2/`.*
