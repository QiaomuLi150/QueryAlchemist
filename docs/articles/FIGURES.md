# Figures of the four articles

For each figure: what it asks, under what conditions, in what unit and over what range, its evidence class and its principal observation. The picture files are in `figures/article1` to `figures/article4`. `figures/covers` holds title cards used when an article is shared elsewhere; they carry no data.

# Article 1

Every figure of the article, with the statement of what it asks, under what conditions, in what unit and over what range, its evidence class and its principal observation. The picture files are in `figures/article1/`. Excerpts of measurement figures are pixel-exact crops of the verified figures of the repository; their boxes and hashes are in the series' figure manifests.

## Figure 1: Where the model's judgement stops and deterministic code starts

- File: `figures/article1/a1_architecture_article.png`
- Question: Which parts of the pipeline use a model, and which parts are reviewed code?
- Conditions: design as implemented in the frozen runtime V1.2.1 (commit fdd33505765e)
- Unit and denominator: not applicable
- Tested range: not applicable
- Evidence class: design diagram: no measurement
- Principal observation: only the confirmed contract passes from interpretation to execution; the model writes none of the SQL on the delivery path
- Source: figures/article1/fig0b_architecture_overview.svg in the repository, redrawn with larger text for the article column; every label is that figure's own text

## Figure 2: One consultation, end to end

- File: `figures/article1/a1_consultation_trace.png`
- Question: What does one consultation produce at each stage, from the objective to the exported files?
- Conditions: the shipped scripted walk-through, synthetic fixture of 3,000 applicants plus 300 held aside, four scripted model requests
- Unit and denominator: not applicable
- Tested range: one consultation (illustration)
- Evidence class: scripted model, synthetic data (a diagram built from a recorded run)
- Principal observation: each requested column can be followed from the analyst's words through the plan and the compiled SQL to the delivered file, and the verification message states its own limit
- Source: editorial_series/receipts/journey_A_capture (replay of the shipped scenario), docs/demo/APPLICATION_WALKTHROUGH.md

## Figure 3: The plan the analyst reviews before any SQL exists

- File: `figures/article1/shot_a02_structured_specification.png`
- Question: What does the analyst see and confirm before SQL is written?
- Conditions: scripted model, synthetic data, real application screen
- Unit and denominator: not applicable
- Tested range: one screen
- Evidence class: scripted model, synthetic data, real application screen (unaltered crop)
- Principal observation: each requested item is listed with the words the analyst wrote and the plan element that implements it
- Source: docs/demo/screenshots/crops/a02_structured_specification.png

## Figure 4: The statement and the approval bound to it

- File: `figures/article1/shot_a03_sql_review_and_approval.png`
- Question: What does the analyst approve?
- Conditions: scripted model, synthetic data, real application screen; long statements scroll sideways
- Unit and denominator: not applicable
- Tested range: one screen
- Evidence class: scripted model, synthetic data, real application screen (unaltered crop)
- Principal observation: the conditions the statement applies are listed, no model wrote the SQL, and the approval identifier is bound to this statement, the analyst's data access and the session
- Source: docs/demo/screenshots/crops/a03_sql_review_and_approval.png

## Figure 5: The published dataset, its checks and what they do not show

- File: `figures/article1/shot_a04_dataset_and_verification.png`
- Question: What does the analyst receive, and what does the system say about its limits?
- Conditions: scripted model, synthetic data, real application screen; the check table scrolls
- Unit and denominator: 3,300 rows, 3 columns
- Tested range: one screen
- Evidence class: scripted model, synthetic data, real application screen (unaltered crop)
- Principal observation: {{x:walk.checks}} of {{x:walk.checks}} checks passed, and the application states that the checks do not show that the definitions match what the analyst meant
- Source: docs/demo/screenshots/crops/a04_dataset_and_verification.png

## Figure 6: Paired evaluation: outcome of every run and cost per supported case

- File: `figures/article1/a1_fig8_outcomes.png`
- Question: On the same 24 consultations, how did the governed application and a direct text-to-SQL comparator differ in outcome and cost?
- Conditions: same model, temperature 0, one run per case and arm, synthetic fixture of 20,000 applicants, shared GPU
- Unit and denominator: outcome per run; cost per supported case
- Tested range: 24 consultations (20 supported, 4 unsupported)
- Evidence class: live end-to-end workflows (real model, shared GPU)
- Principal observation: {{n:ep1.arms.A0.correct}} of {{n:ep1.workload.supported}} against {{n:ep1.arms.A1.correct}} of {{n:ep1.workload.supported}} correct deliveries, {{n:ep1.arms.A0.incorrect_all}} incorrect publication in each arm, discordant consultations {{n:ep1.paired.n_A0_only}} against {{n:ep1.paired.n_A1_only}} (exact p = {{n:ep1.paired.exact_two_sided_p|f3}}); the application used more calls, tokens and time per case
- Source: evaluation/evidence/live/ep1/attempt2 (scorecard.json, ledger.jsonl); figures/article1/fig8_ep1_paired_outcomes.png



---

# Article 2

Every figure of the article, with the statement of what it asks, under what conditions, in what unit and over what range, its evidence class and its principal observation. The picture files are in `figures/article2/`. Excerpts of measurement figures are pixel-exact crops of the verified figures of the repository; their boxes and hashes are in the series' figure manifests.

## Figure 1: From compiled statement to delivered file, and what is timed

- File: `figures/article2/a2_data_path.png`
- Question: In what order do compilation, approval and delivery happen, and which timer covers each stage?
- Conditions: design as implemented in V1.2.1; in the study the approval is scripted and costs no waiting; the direct reference runs the same statement as the same read-only role
- Unit and denominator: not applicable
- Tested range: not applicable
- Evidence class: design diagram: no measurement
- Principal observation: compilation comes before approval; after approval the governed path adds verification, profiling, a workspace record and an export to the one statement the direct reference runs
- Source: nl2sql/consultant/dataset.py and service.py stage timers; evaluation/evidence/ep2 (statement counts)

## Figure 2: Latency versus source volume

- File: `figures/article2/a2_fig1_source_volume.png`
- Question: Holding the delivered size at about 1,000 rows, how does latency change as the source data grows?
- Conditions: scripted deterministic plans, synthetic data, 30 pinned cores on a shared host, medians of 5 repetitions; about 1,000 delivered rows, except the filter, multi-table and temporal points at the smallest tier (hollow: all {{x:ep2.eligible_smallest}} eligible rows) and the grouped aggregation (2 rows at every tier)
- Unit and denominator: seconds per delivered dataset
- Tested range: 9,761 to 10,027,398 aggregate source rows over 7 tables
- Evidence class: scripted model, offline (deterministic plans, synthetic data)
- Principal observation: the governed path costs {{d:ratio10m_min|f1}} to {{d:ratio10m_max|f1}} times the direct reference at the largest tier and {{d:ratio10k_min|f0}} to {{d:ratio10k_max|f0}} times at the smallest, where fixed costs dominate
- Source: evaluation/evidence/ep2/runs_*.jsonl; figures/article2/fig1_source_volume_latency.png

## Figure 3: Delivered volume: where the time goes

- File: `figures/article2/a2_fig2_delivered_volume.png`
- Question: At the largest source tier, how do the stage costs grow with the number of rows delivered?
- Conditions: scripted deterministic plans, synthetic data, 10.0 M aggregate source rows, medians of 5 repetitions
- Unit and denominator: seconds per delivered dataset, by stage
- Tested range: 1,000 to 211,318 delivered rows
- Evidence class: scripted model, offline (deterministic plans, synthetic data)
- Principal observation: for the multi-table and temporal plans verification is the largest stage at the largest delivered size; for plain filtering the largest part is profile, guidance, save and gateway
- Source: evaluation/evidence/ep2/runs_10m.jsonl; figures/article2/fig2_delivered_volume_costs.png

## Figure 4: Where verification time goes

- File: `figures/article2/a2_fig3_verification.png`
- Question: Which verification check accounts for the verification time, and what does it scale with?
- Conditions: scripted deterministic plans, synthetic data, medians of 5 repetitions
- Unit and denominator: seconds; share of the approval step
- Tested range: source volume 98.6 K to 10.0 M rows; delivered 1,000 to 211,318 rows
- Evidence class: scripted model, offline (deterministic plans, synthetic data)
- Principal observation: one check, the timing counterfactual, is most of verification for the multi-table plan, and it grows with source volume because it re-reads history
- Source: evaluation/evidence/ep2/runs_*.jsonl; figures/article2/fig3_verification_breakdown.png

## Figure 5: CPU per delivered dataset

- File: `figures/article2/a2_fig4_cpu.png`
- Question: How much CPU does a governed dataset use compared with the direct reference, and what does pinning numeric-library threads change?
- Conditions: process-tree CPU including exited parallel workers; scripted plans; 10.0 M source rows
- Unit and denominator: CPU-seconds per delivered dataset
- Tested range: 1,000 to 211,318 delivered rows
- Evidence class: scripted model, offline (deterministic plans, synthetic data)
- Principal observation: pinning numeric-library threads to one cut application CPU by {{n:ep2.cpu_ratio_min|f1}} to {{n:ep2.cpu_ratio_max|f1}} times for equal or shorter wall time
- Source: evaluation/evidence/ep2/runs_10m.jsonl; figures/article2/fig4_cpu_memory.png

## Figure 6: Peak memory per delivered dataset

- File: `figures/article2/a2_fig4_memory.png`
- Question: How much memory does the governed path need as the delivered size grows?
- Conditions: child-process RSS and PostgreSQL process-tree PSS sampled every 0.1 s; scripted plans; 10.0 M source rows
- Unit and denominator: MB
- Tested range: 1,000 to 211,318 delivered rows
- Evidence class: scripted model, offline (deterministic plans, synthetic data)
- Principal observation: peak application memory stayed at or below {{n:ep2.max_app_rss_mb|f0}} MB in the whole data-plane evaluation
- Source: evaluation/evidence/ep2/runs_10m.jsonl; figures/article2/fig4_cpu_memory.png



---

# Article 3

Every figure of the article, with the statement of what it asks, under what conditions, in what unit and over what range, its evidence class and its principal observation. The picture files are in `figures/article3/`. Excerpts of measurement figures are pixel-exact crops of the verified figures of the repository; their boxes and hashes are in the series' figure manifests.

## Figure 1: Three layers, three different denominators

- File: `figures/article3/a3_three_layers.png`
- Question: What does 'throughput' count at the control plane, at model serving and for complete workflows?
- Conditions: headline numbers restated from the sealed receipts of each layer
- Unit and denominator: workflow, model request, correct dataset
- Tested range: control plane 1 to 32 sessions; serving 1 to 8 concurrent; workflows 1, 4 and 8 in flight
- Evidence class: mixed: design diagram carrying measured headlines
- Principal observation: the unit, evidence class and tested range differ by layer, so the three numbers cannot be compared or multiplied
- Source: see the three layer figures that follow

## Figure 2: Control-plane throughput with a scripted model

- File: `figures/article3/a3_fig5_control_plane.png`
- Question: How many correct workflows per minute can the application and database deliver when the model costs nothing?
- Conditions: scripted model, real PostgreSQL (max_connections 100), 84,464 source rows, 30 pinned cores on a shared host, median of 3 repetitions
- Unit and denominator: correct workflows per minute; each delivered dataset equal to an independent oracle
- Tested range: 1 to 32 sessions, 1 to 8 worker processes
- Evidence class: scripted model, offline (deterministic plans, synthetic data)
- Principal observation: {{n:ep3a.correct|int}} of {{n:ep3a.workflows|int}} workflows were correct; throughput peaked at {{n:ep3a.n32.P8.wf_per_min|f1}} per minute with 8 processes and 32 sessions, and 8 processes with 8 sessions delivered {{n:ep3a.eff.P8N8_eff|pct0}} of ideal scaling
- Source: evaluation/evidence/ep3a/cells.jsonl; figures/article3/fig5_throughput_concurrency.png

## Figure 3: Serving a real model at 1 to 8 concurrent requests

- File: `figures/article3/a3_fig7_serving.png`
- Question: How do output tokens per second, time to first token and KV-cache use change with concurrency for the request shapes of this application?
- Conditions: Qwen3.8-27B-INT4 on vLLM, one GPU shared with other jobs at 99 to 100% utilization, 4 to 8 requests per cell
- Unit and denominator: tokens per second; seconds; percent of KV cache; correct workflows per minute
- Tested range: concurrency 1 to 8 (provider-only) and 1 to 4 (workflows)
- Evidence class: live provider serving (real model, no application, shared GPU)
- Principal observation: aggregate output tokens per second rose about 3 to 4 times from 1 to 8 concurrent requests while the plain shape queued four requests at concurrency 8
- Source: evaluation/evidence/live/L2A_V2_RUN_RESULT.md, L2B_RUN_RESULT.md; figures/article3/fig7_live_model_serving.png

## Figure 4: Complete workflows: correct datasets per minute and call latency

- File: `figures/article3/a3_fig9_workflows.png`
- Question: When 1, 4 or 8 consultations are in flight, how many correct datasets per minute does the whole system deliver, and how long does one model call take?
- Conditions: same 20 consultations at each level, closed waves, one run per level, shared GPU, frozen V1.2.1
- Unit and denominator: correct datasets per minute (time includes incorrect and incomplete workflows); seconds per model call
- Tested range: 1, 4 and 8 consultations in flight
- Evidence class: live end-to-end workflows (real model, shared GPU)
- Principal observation: {{n:ep3c.levels.C1.correct_per_min|f4}}, {{n:ep3c.levels.C4.correct_per_min|f4}} and {{n:ep3c.levels.C8.correct_per_min|f4}} correct datasets per minute ({{n:ep3c.levels.C1.correct_throughput_speedup_vs_C1|f2}}, {{d:ep3c_speed4|f2}} and {{d:ep3c_speed8|f2}} times) while the median model-call latency rose from {{d:ep3c_p50_c1|f1}} to {{d:ep3c_p50_c8|f1}} s
- Source: evaluation/evidence/live/ep3c/attempt2; figures/article3/fig9_ep3c_workflow_scaling.png



---

# Article 4

Every figure of the article, with the statement of what it asks, under what conditions, in what unit and over what range, its evidence class and its principal observation. The picture files are in `figures/article4/`. Excerpts of measurement figures are pixel-exact crops of the verified figures of the repository; their boxes and hashes are in the series' figure manifests.

## Figure 1: Five questions that are not the same question

- File: `figures/article4/a4_five_layers.png`
- Question: Which layers of correctness can a program check, and what did each report in the failed consultation?
- Conditions: the sealed record of EP1-D02, arm A0 (governed application, attempt 2)
- Unit and denominator: not applicable
- Tested range: one consultation
- Evidence class: observed real-model failure, from the sealed per-run record
- Principal observation: layers 3, 4 and 5 reported success against a plan whose operator contradicted the request; nothing deterministic compared the operation the request names with the operator in the plan
- Source: evaluation/evidence/live/ep1/attempt2/runs/EP1-D02__A0/record.json

## Figure 2: A ratio that became a product: the recorded trace

- File: `figures/article4/a4_failure_trace.png`
- Question: Where, between the request and the published file, did the representation change?
- Conditions: one live consultation of the paired evaluation, governed application, scripted analyst
- Unit and denominator: one consultation
- Tested range: one consultation (observed failure)
- Evidence class: observed real-model failure, from the sealed per-run record
- Principal observation: the plan recorded combine: product beside a definition saying 'divided by'; the plan text shown said 'times'; the SQL multiplied; 13 of 13 checks passed; {{n:ep1.d02.rows|int}} rows were published
- Source: evaluation/evidence/live/ep1/attempt2/runs/EP1-D02__A0/record.json

## Figure 3: One consultation fails at every concurrency level

- File: `figures/article4/a4_fig9_outcomes.png`
- Question: Is the incorrect publication in the paired evaluation a one-off?
- Conditions: live replay of the same 20 supported consultations, frozen application, one run per consultation and level
- Unit and denominator: outcome per consultation and level
- Tested range: 1, 4 and 8 consultations in flight
- Evidence class: live end-to-end workflows (real model, shared GPU)
- Principal observation: consultation D02 is an incorrect publication at all three levels; 19 of 20 consultations have the same outcome class at all levels (the grid is panel C of the repository figure for this replay; panels A and B, throughput and call latency, are in Article 3)
- Source: evaluation/evidence/live/ep3c/attempt2; figures/article4/fig9_ep3c_workflow_scaling.png

## Figure 4: Two version counters: only the analyst moves intent

- File: `figures/article4/a4_versions.png`
- Question: What changes the plan version, what changes the confirmed intent version, and what invalidates an approval?
- Conditions: design as implemented in V1.2.1
- Unit and denominator: not applicable
- Tested range: not applicable
- Evidence class: design diagram: no measurement
- Principal observation: a model turn can propose a revision but never confirm one; an approval is valid for one intent version and one exact statement
- Source: nl2sql/consultant/workspace.py, nl2sql/consultant/service.py

## Figure 5: A changed parameter: the plan is rebuilt and the item is held

- File: `figures/article4/shot_b05_plan_after_parameter_change.png`
- Question: What does the analyst see when a confirmed period is changed while a statement waits for approval?
- Conditions: scripted model, synthetic data, real application screen (Journey B)
- Unit and denominator: not applicable
- Tested range: one screen
- Evidence class: scripted model, synthetic data, real application screen (unaltered crop)
- Principal observation: the changed item is marked not implemented because it contradicts the analyst's own words (the right-hand column of the table is cut off by the crop of the screen)
- Source: docs/demo/screenshots/crops/b05_plan_after_parameter_change.png

## Figure 6: No approval is offered for the earlier statement

- File: `figures/article4/shot_b05_no_approval_offered.png`
- Question: Can the earlier statement still be approved?
- Conditions: scripted model, synthetic data (Journey B)
- Unit and denominator: not applicable
- Tested range: one screen
- Evidence class: scripted model, synthetic data, real application screen (unaltered crop)
- Principal observation: the earlier statement and its Approve button are gone and the earlier statement did not run (analytical source reads: 0)
- Source: docs/demo/screenshots/crops/b05_no_approval_offered.png

## Figure 7: Staged illustration: verified and published, and wrong

- File: `figures/article4/shot_c03_published_but_wrong.png`
- Question: What does the delivery page say when a verified dataset does not answer the request?
- Conditions: scripted model told to propose the wrong source (a staged failure)
- Unit and denominator: 3,300 rows
- Tested range: one screen
- Evidence class: staged failure illustration (scripted)
- Principal observation: the page reports {{x:walk.c03_checks}} of {{x:walk.c03_checks}} checks passed and the caveat that the checks do not show the definitions match what was meant; against an independent oracle {{x:walk.c03_differ}} of {{x:walk.c03_rows}} rows differ
- Source: docs/demo/screenshots/crops/c03_published_but_wrong.png
