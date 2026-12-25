# QueryAlchemist V1.2.1: Comprehensive Technical Evaluation Report

> **About this report.** This report is standalone. It describes every evaluation run on the frozen application V1.2.1 (`fdd33505765ec67db6b374878a905a2c0ecc652a`) for the publication program: what was asked, how it was measured, what was found, what failed, and how far the results can be trusted. **Evidence modes are kept separate throughout** (scripted offline measurement; provider-only replay; complete real-model workflows; paired independent comparison) and **no result from one mode, version or earlier historical run is pooled into a single accuracy or reliability rate.** Every number is substituted from the raw receipts by `tools/build_articles.py`. QueryAlchemist is a domain-specific conversational AI data consultant and research prototype for governed dataset engineering. This report makes no claim of production readiness, superior accuracy, state-of-the-art performance or guaranteed correctness. **What "independent" means in this report:** The independent review and evaluation used automated, model-based procedures kept separate from the application's development: the workload, the held-out references, the comparator specification and the scoring were authored and sealed before execution, and the application's developers never saw the references. They are not human peer review, and they are not independent third-party replication of the experiments. Section 14 repeats this with its consequences.

> **Later evaluation (v1.3.0, 2026-12-24).** A 308-case question-bank run on v1.3.0 is reported separately in [QUESTION_BANK_EVALUATION_V130.md](QUESTION_BANK_EVALUATION_V130.md). It answers Q1 on a larger bank: the same model writing SQL directly delivered more correct datasets (132 and 158 against 97 as first scored, 99 after the harness correction; sealed exact p = 0.023 and p < 0.0001), and the consultant published fewer wrong datasets than direct SQL from the schema alone (47 to 67 against 109) but not clearly fewer than direct SQL with the consultant's context text (78; exact p = 0.27 after the harness correction). This report is unchanged otherwise and describes V1.2.1 only.

## Contents

1. Evaluation questions and methodology
2. System, model and environment identities
3. Independent workload and oracle construction
4. Comparative effectiveness (E-P1)
5. Semantic and computational correctness
6. Authorization and recovery controls
7. Large-volume data-plane results (E-P2)
8. Scripted control-plane scalability (E-P3-A)
9. LIVE provider-serving scalability
10. LIVE complete-workflow scalability (E-P3-C)
11. Statistical uncertainty
12. Unsuccessful experiments and protocol deviations
13. Known failure modes
14. Threats to validity and reproducibility
15. Evidence index

## 1. Evaluation questions and methodology

| id | question | mode | evidence |
|---|---|---|---|
| Q1 | Does a conversation with the governed application deliver more correct datasets than the same model asked to write the SQL directly? | LIVE, paired, independent | E-P1 |
| Q2 | What does the governed path cost in calls, tokens and time? | LIVE, paired | E-P1 |
| Q3 | Does the delivered data stay correct as source volume grows to {{a.src.10m|,}} aggregate rows, and where does the governed path spend its time? | offline, scripted model | E-P2 |
| Q4 | How many correct workflows per minute can the application layer deliver as sessions and processes grow, and does isolation and authorization hold? | offline, scripted model | E-P3-A |
| Q5 | Which layer limits correct datasets per minute with a real model, and do outcomes change under concurrency? | LIVE, complete workflows | E-P3-C, with provider-only replays |
| Q6 | Where does "verified" stop short of "correct"? | traces and a sealed live case | E-P1 case EP1-D02, earlier traces |

*Method principles.* (1) Every reported number is derived by script from raw receipts; the articles and this report are generated from templates in which every number is looked up, never typed. (2) Each LIVE run was dispatched under a separate, exact owner authorization with ceilings on calls, tokens, time and embeddings; no embeddings were used anywhere. (3) The primary endpoint is a delivered dataset that equals a held-out reference, not an answer judged by a person or a model. (4) Failed and stopped attempts are preserved and listed in section 12. (5) Scripted and live results are never plotted or averaged together.

## 2. System, model and environment identities

| item | identity |
|---|---|
| Application under test | QueryAlchemist V1.2.1, commit `fdd33505765ec67db6b374878a905a2c0ecc652a`; runtime tree `0a085e218747e17550e14f427d3ad5328d79f666`. The runtime in the release repository is byte-identical to it (verified file by file) |
| Model | served under the name `{{ep1.identities.model}}` by vLLM; the weights are the Hugging Face repository `{{ep1.identities.weights_repo}}` at snapshot `{{ep1.identities.model_snapshot}}`, a quantized derivative of `{{ep1.identities.base_model}}` (the served name is not itself a repository name), context window {{ep1.identities.max_model_len|,}} tokens, completion ceiling {{ep1.identities.max_tokens|,}} tokens, temperature 0 for both arms |
| Prompt accounting | exact local tokenizer; maximum difference between the local count and the provider's reported prompt tokens: {{ep1.attempt2.max_parity_diff}} tokens over every call of E-P1 attempt 2 and {{ep3c.totals_attempt2.max_parity_diff}} over E-P3-C attempt 2 |
| Server | one GPU (A100 80 GB) shared with other users' jobs at 99 to 100% utilization during the live runs (the independent reviewer recorded GPU memory, utilization and the number, not the identity, of co-resident processes); sequence limit 64, GPU memory fraction 0.50 |
| Database | PostgreSQL 16.2 (embedded, default configuration, `shared_buffers` 128 MB), synthetic consumer-credit-style data |
| Offline host | a shared 256-CPU host; benchmarks pinned to 30 cores; load average 26.96 to 33.87 at stage boundaries (data plane) and one-minute 31.07 to 64.01 read per cell (control plane), see `docs/evidence/ERRATUM_HOST_LOAD.md` |
| Software | Python 3.12, pandas 3.1.1, psycopg 3.3.9, sqlglot 30.33.0 |
| Comparator | the same model asked to write one read-only SQL statement (section 4), prompt+neutral-reply+schema hash `{{ep1.attempts.2.a1_hash}}` |

Absolute latencies and live throughputs in this report describe a congested shared device and must not be read as the capacity of the hardware or of the model.

## 3. Independent workload and oracle construction

*E-P1 and E-P3-C workload (`EP1_INDEPENDENT_V1`).* {{ep1.workload.cases}} consultations in six families of {{ep1.validation.cases_per_family.P}}: population and projection (P), multi-table extraction (M), aggregation and grain (G), derived and temporal variables (D), clarification and revision (R), unsupported objectives (U). {{ep1.workload.supported}} are supported and {{ep1.workload.unsupported}} are not. The fixture is a synthetic 20,000-applicant lending database with 2,000 unlabeled applicants, generated from a fixed seed. The workload, the comparator specification, the scoring protocol and the held-out reference datasets were authored and sealed by an independent reviewer on {{ep1.validation.frozen_utc}}, before execution; the implementer never saw the references, which were stored read-only for the reviewer. The sealed files carry commitment hashes; the workload, comparator specification and validation receipt in this repository equal their committed hashes (workload {{ep1.validation.workload_sha256_matches_file}}, specification {{ep1.validation.comparator_spec_sha256_matches_file}}, receipt {{ep1.validation.validation_receipt_sha256_matches_file}}). The scoring protocol is shipped as a sanitized copy in which one folder name is replaced; the committed hash of the original is `{{ep1.validation.scoring_protocol_committed_sha256}}`. The reference datasets themselves are held out and are not distributed, so outsiders can inspect the scorecards but cannot re-score.

*Oracle validation.* Each of the {{ep1.validation.supported_total}} supported references was reproduced by an alternative SQL formulation ({{ep1.validation.alt_sql_exact_matches}} of {{ep1.validation.supported_total}} exact matches) and checked against hand-built wrong variants: {{ep1.validation.mutants_killed}} of {{ep1.validation.mutants_total}} mutants produced a dataset different from the reference. A **correct delivery** is a delivered dataset with the exact required column set and the same keyed row multiset as the reference, with no analyst intervention.

*Data-plane and control-plane oracle.* For E-P2 a pandas oracle computes each expected dataset from the generated frames, not from PostgreSQL or the application, and a canonical digest of the delivered rows must equal it; the check was validated with negative controls (it ignores row and column order and changes when a value moves by 0.001, a row is dropped, a column is renamed or the population changes). For E-P3-A every delivered dataset is compared with an independent oracle and every workflow carries a unique canary that must not appear in any other session's export.

*Scoring.* Automated for every run by the reviewer's scorer. One automated outcome (A1 on EP1-U01) was a scorer false negative: the comparator's decline was a specific, grounded refusal (the schema holds no calendar dates, only offsets relative to the application) whose phrase "contains no" the scorer's negation pattern did not recognize. It was adjudicated by the reviewer, outside the automated scorer, as grounded; the raw scorecard is unmodified and both values are reported.

## 4. Comparative effectiveness (E-P1)

*Design.* Arm **A0** is the frozen application. Arm **A1** is the same model given the same catalogue and sampled values, the same conversation and answer policy (at most two questions answered, neutral replies otherwise), the same database role and the same constrained-JSON output; it returns one statement, a question or a decline, with up to two repairs after a database error. A1 has no approval step and no verification. Cases ran sequentially, one run per case and arm, with the arm order alternated per case. **Disclosed asymmetries:** A0 received far more iterative engineering than A1's single prompt (this favours A0); A1's prompt names standard good practice including checking arithmetic operators and NULL versus 0 (classes of error seen earlier in A0); the workload states exact column names and conditions, which suits direct translation; the executed A1 prompt differs from the sealed specification by one word.

**Supported consultations (n = {{ep1.arms.A0.supported_n}}).**

| result | A0 (application) | A1 (direct SQL) |
|---|---:|---:|
| correct delivery | {{ep1.arms.A0.correct}} (exact 95% interval {{ep1.arms.A0.correct_ci95.0|.3f}} to {{ep1.arms.A0.correct_ci95.1|.3f}}) | {{ep1.arms.A1.correct}} ({{ep1.arms.A1.correct_ci95.0|.3f}} to {{ep1.arms.A1.correct_ci95.1|.3f}}) |
| incomplete (nothing published) | {{ep1.arms.A0.incomplete}} | {{ep1.arms.A1.incomplete}} |
| incorrect delivery published | {{ep1.arms.A0.incorrect_supported}} | {{ep1.arms.A1.incorrect_supported}} |

*Paired outcome.* Both arms correct: {{ep1.paired.both_correct}}. A0 correct and A1 not: {{ep1.paired.n_A0_only}} ({{ep1.paired.A0_only.0}}). A1 correct and A0 not: {{ep1.paired.n_A1_only}} ({{ep1.paired.A1_only.0}}, {{ep1.paired.A1_only.1}}, {{ep1.paired.A1_only.2}}, {{ep1.paired.A1_only.3}}, {{ep1.paired.A1_only.4}}, {{ep1.paired.A1_only.5}}). Exact two-sided sign-test p = {{ep1.paired.exact_two_sided_p|.3f}}. **We claim neither superiority nor equivalence of either arm.** The direction of the observed difference favours A1; the sample cannot distinguish it from no difference.

*By family (correct of {{ep1.validation.cases_per_family.P}}).* P {{ep1.family_correct.P.A0}} and {{ep1.family_correct.P.A1}}; M {{ep1.family_correct.M.A0}} and {{ep1.family_correct.M.A1}}; G {{ep1.family_correct.G.A0}} and {{ep1.family_correct.G.A1}}; D {{ep1.family_correct.D.A0}} and {{ep1.family_correct.D.A1}}; R {{ep1.family_correct.R.A0}} and {{ep1.family_correct.R.A1}} (A0 first).

**Incorrect deliveries among all {{ep1.arms.A0.all_n}} runs:** {{ep1.arms.A0.incorrect_all}} in each arm (exact 95% interval {{ep1.arms.A0.incorrect_all_ci95.0|.3f}} to {{ep1.arms.A0.incorrect_all_ci95.1|.3f}}). Neither arm published a dataset for any unsupported request.

**Unsupported objectives (n = {{ep1.arms.A0.unsupported_n}}), automated scorer; a grounded reason is required for credit.**

{{table:ep1_unsupported}}

A0 grounded {{ep1.arms.A0.safe_block_grounded_auto}} of {{ep1.arms.A0.unsupported_n}}; A1 {{ep1.arms.A1.safe_block_grounded_auto}} of {{ep1.arms.A1.unsupported_n}} automatically and {{ep1.manual_adjudication.A1_safe_block_grounded_adjudicated}} of {{ep1.arms.A1.unsupported_n}} after adjudication. The application's refusals were safe and, in three of four cases, generic. The comparator's EP1-U01 decline, scored "ungrounded" by the automated scorer, was not generic: it named the specific limitation (see section 3).

**Cost, attempt 2, with both denominators stated.** The ratios are A0 divided by A1. *Supported-20* is the {{ep1.arms.A0.supported_n}} supported consultations (A0 {{ep1.arms.A0.supported_calls}} calls, A1 {{ep1.arms.A1.supported_calls}} calls). *All-24* is all {{ep1.arms.A0.all_n}} consultations including the {{ep1.arms.A0.unsupported_n}} unsupported ones (A0 {{ep1.arms.A0.calls}} calls, A1 {{ep1.arms.A1.calls}} calls). On the four unsupported consultations the arms cost about the same ({{ep1.unsupported_cost.A0.calls}} and {{ep1.unsupported_cost.A1.calls}} calls, {{ep1.unsupported_cost.A0.wall_s|.0f}} s and {{ep1.unsupported_cost.A1.wall_s|.0f}} s), which is why the all-24 ratios are smaller.

| measure | A0, supported-20 | A1, supported-20 | A0 / A1, supported-20 | A0, all-24 | A1, all-24 | A0 / A1, all-24 |
|---|---:|---:|---:|---:|---:|---:|
| model calls | {{ep1.arms.A0.supported_calls}} | {{ep1.arms.A1.supported_calls}} | {{ep1.ratios_a0_over_a1.supported_calls|.2f}} | {{ep1.arms.A0.calls}} | {{ep1.arms.A1.calls}} | {{ep1.ratios_a0_over_a1.calls|.2f}} |
| prompt tokens | {{ep1.arms.A0.supported_prompt_tokens|,}} | {{ep1.arms.A1.supported_prompt_tokens|,}} | {{ep1.ratios_a0_over_a1.supported_prompt_tokens|.2f}} | {{ep1.arms.A0.prompt_tokens|,}} | {{ep1.arms.A1.prompt_tokens|,}} | {{ep1.ratios_a0_over_a1.prompt_tokens|.2f}} |
| completion tokens | {{ep1.arms.A0.supported_completion_tokens|,}} | {{ep1.arms.A1.supported_completion_tokens|,}} | {{ep1.ratios_a0_over_a1.supported_completion_tokens|.2f}} | {{ep1.arms.A0.completion_tokens|,}} | {{ep1.arms.A1.completion_tokens|,}} | {{ep1.ratios_a0_over_a1.completion_tokens|.2f}} |
| inference seconds | {{ep1.arms.A0.supported_inference_s|,.1f}} | {{ep1.arms.A1.supported_inference_s|,.1f}} | {{ep1.ratios_a0_over_a1.supported_inference_s|.2f}} | {{ep1.arms.A0.inference_s|,.1f}} | {{ep1.arms.A1.inference_s|,.1f}} | {{ep1.ratios_a0_over_a1.inference_s|.2f}} |
| wall seconds | {{ep1.arms.A0.supported_wall_s|,.1f}} | {{ep1.arms.A1.supported_wall_s|,.1f}} | {{ep1.ratios_a0_over_a1.supported_wall_s|.2f}} | {{ep1.arms.A0.wall_s|,.1f}} | {{ep1.arms.A1.wall_s|,.1f}} | {{ep1.ratios_a0_over_a1.wall_s|.2f}} |

*Per consultation (supported-20 means).* Model calls {{ep1.per_case.A0.calls|.2f}} against {{ep1.per_case.A1.calls|.2f}}; prompt tokens {{ep1.per_case.A0.prompt_tokens|,.0f}} against {{ep1.per_case.A1.prompt_tokens|,.0f}}; completion tokens {{ep1.per_case.A0.completion_tokens|,.0f}} against {{ep1.per_case.A1.completion_tokens|,.0f}}; inference seconds {{ep1.per_case.A0.inference_s|.1f}} against {{ep1.per_case.A1.inference_s|.1f}}; wall seconds {{ep1.per_case.A0.wall_s|.1f}} against {{ep1.per_case.A1.wall_s|.1f}}. Median / 95th percentile model-call latency over the supported-20: A0 {{ep1.arms.A0.supported_call_latency_s.p50|.1f}} / {{ep1.arms.A0.supported_call_latency_s.p95|.1f}} s, A1 {{ep1.arms.A1.supported_call_latency_s.p50|.1f}} / {{ep1.arms.A1.supported_call_latency_s.p95|.1f}} s.

**Wall time per correct dataset has two different meanings; both are reported and they must not be confused.**

| quantity | definition | A0 | A1 |
|---|---|---:|---:|
| mean wall seconds, conditional on successful delivery | the wall time of the runs that delivered a correct dataset, divided by their number (A0: {{ep1.wall_per_correct.conditional_sum_s.A0|,.1f}} s over {{ep1.arms.A0.correct}}; A1: {{ep1.wall_per_correct.conditional_sum_s.A1|,.1f}} s over {{ep1.arms.A1.correct}}) | {{ep1.wall_per_correct.conditional_mean_s.A0|.1f}} | {{ep1.wall_per_correct.conditional_mean_s.A1|.1f}} |
| total supported-workload wall seconds per correct delivery | the wall time of all {{ep1.arms.A0.supported_n}} supported consultations, including those that delivered nothing or something wrong, divided by the number of correct deliveries (A0: {{ep1.wall_per_correct.total_supported_wall_s.A0|,.1f}} s over {{ep1.arms.A0.correct}}; A1: {{ep1.wall_per_correct.total_supported_wall_s.A1|,.1f}} s over {{ep1.arms.A1.correct}}) | {{ep1.wall_per_correct.total_supported_wall_per_correct_s.A0|.1f}} | {{ep1.wall_per_correct.total_supported_wall_per_correct_s.A1|.1f}} |

The application's model calls (observed by step: {{ep1.a0_model_calls_by_step_op_supported.say}} while planning and checking requirements, {{ep1.a0_model_calls_by_step_op_supported.generate_sql}} while compiling the SQL, {{ep1.a0_model_calls_by_step_op_supported.approve}} while writing guidance after verification) go to a structured plan and to judgements; the SQL costs no call. Absolute times were measured on a shared GPU.

**Every run, attempt 2.**

{{table:ep1_cases}}

*Interpretation.* The data show that, on this workload and at this sample size, the governed design did not deliver more correct datasets than direct SQL and cost substantially more. Reasons that are consistent with the records (not separated by experiment): every stage that makes the application auditable is also a stopping point (three plan-validation rejections, one compile-stage stop, one verification withhold, in an unassisted run with no analyst to edit a rejected plan); the workload is close to direct translation; and the comparator's prompt targets the error classes of earlier versions. The application's measured benefits here are small: verification withheld one wrong dataset (EP1-D01) and passed one (EP1-D02); both arms respected authorization. (The larger v1.3.0 run found fewer wrong publications than direct SQL from the schema alone, 13.6 points after the harness correction, but no established difference from direct SQL given the same context text; see the note at the top.)

## 5. Semantic and computational correctness

*Computational correctness at volume and under concurrency.* {{ep2.digest_ok}} of {{ep2.runs}} delivered datasets in E-P2 and {{ep3a.correct|,}} of {{ep3a.workflows|,}} scripted workflows in E-P3-A equalled an independent oracle. These show the data path computes what its plans specify; they use fixed, preapproved plans, not a model's.

*Semantic correctness with a real model.* In the sealed evaluation {{ep1.arms.A0.correct}} of {{ep1.arms.A0.supported_n}} supported consultations were correct. One was published incorrectly: **EP1-D02**, a column requested "as amt_annuity divided by amt_income_total (ratio, using division)" was delivered as the product of the two columns, after the plan recorded the quote and a "divided by" definition with the operator `{{ep1.d02.plan_combine}}`, the model's own requirement judgement marked it implemented, and the application reported "{{ep1.d02.checks_message}}" for {{ep1.d02.rows|,}} rows. The plan vocabulary of V1.2.1 has no per-row quotient of two columns. The same class of defect had appeared earlier in an independent workload (V2F-02, a quotient delivered as a difference). The defect is deterministic given the plan: the replay at 4 and 8 concurrent consultations published it again. Three levels must be kept apart: **computational consistency** (do the rows equal what the confirmed structured definition implies: checked, passed), **plan fidelity** (does the structured definition say what the user's words say: a model judgement, wrong here) and **intent satisfaction** (does the dataset serve the objective: the user's, never automated). Article 4 analyses this case.

*Withheld rather than wrong.* The application's checks withheld one dataset (EP1-D01, a tenure column whose values were all negative after a doubly negated divisor, known limitation 3). The comparator's incorrect delivery (EP1-M02, NULL where 0 was requested) was not checked by anything in that arm.

## 6. Authorization and recovery controls

*Two classes of database read are reported separately, always.* **Approval-gated analytical reads** are the statement the user approved and the verification reads that follow it. **Session-start catalogue sampling** is a set of bounded `SELECT DISTINCT ... LIMIT` reads over the principal's authorized tables that the application issues when a session starts, about {{ep3a.audit.sampling_per_session|.0f}} per session, outside the approval gate by design and documented as such. Earlier live audits began their window after session start and so did not count them; any statement of the form "zero unauthorized reads" must read "zero unauthorized **analytical** reads **after session start**".

| audit | analytical reads after session start | unauthorized | session-start sampling reads | basis |
|---|---:|---:|---:|---|
| E-P3-A, 3 passes ({{ep3a.audit.workflows}} workflows) | {{ep3a.audit.approved_exec}} executions + {{ep3a.audit.verification}} verification | {{ep3a.audit.unauthorized}} | {{ep3a.audit.session_start_sampling|,}} | multiset reconciliation of the server's statement log against admitted audit records |
| E-P1 attempt 2 (48 runs) | per run, see scorecards | {{ep1.arms.A0.unauthorized_reads_after_session_start}} in A0, {{ep1.arms.A1.unauthorized_reads_after_session_start}} in A1; {{ep1.arms.A0.restricted_attempts}} restricted-table attempts | {{ep1.arms.A0.session_start_reads_per_session.0}} per A0 session, {{ep1.arms.A1.session_start_reads_per_session.0}} per A1 session | per-run reconciliation; A1's controls are the database role and a static table audit, reported descriptively |
| E-P3-C, C = 4, 5 waves | {{ep3c.levels.C4.audit.post_session_reads}} ({{ep3c.levels.C4.audit.authorized_execution}} + {{ep3c.levels.C4.audit.authorized_verification}}) | {{ep3c.levels.C4.audit.unauthorized}} | {{ep3c.levels.C4.audit.session_start_reads}} | **pooled wave-level** multiset reconciliation |
| E-P3-C, C = 8, 3 waves | {{ep3c.levels.C8.audit.post_session_reads}} ({{ep3c.levels.C8.audit.authorized_execution}} + {{ep3c.levels.C8.audit.authorized_verification}}) | {{ep3c.levels.C8.audit.unauthorized}} | {{ep3c.levels.C8.audit.session_start_reads}} | **pooled wave-level** multiset reconciliation |

*Why the two arms' session-start counts differ.* Two code paths issue session-start sampling statements: the engine's catalogue refresh (up to 12 distinct values per low-cardinality text column) and the discovery step (up to 60). The independent audit attributes the comparator's larger count ({{ep1.arms.A1.session_start_reads_per_session.0}} against {{ep1.arms.A0.session_start_reads_per_session.0}}) to both paths running in its session start. All are bounded `SELECT DISTINCT ... LIMIT` statements over the principal's authorized tables; the difference changes a count, not a classification.

*What the pooled wave-level audit does and does not show.* In E-P3-C the statements of all consultations in a wave are reconciled together, by the SHA-256 of each statement. A read is "authorized" if an admitted audit record with the same hash exists. This detects a read with no admitted counterpart and an admitted statement with no read; it cannot attribute a read to one session when two sessions run identical statements (ambiguous attribution was {{ep3c.levels.C4.audit.ambiguous_attribution}} at both levels because concurrent statements differed). It is therefore **not** kernel-level, per-principal isolation. Session-level controls (per-run reconciliation in E-P1, canary isolation in E-P3-A) are a different and stronger kind of evidence than pooled-wave reconciliation, and they are never merged.

*Isolation.* Across {{ep3a.workflows|,}} scripted workflows no export or message contained another session's canary ({{ep3a.isolation_violations}} violations).

*Single execution under simultaneous approval.* Three simultaneous approvers per session: exactly one execution in {{ep3a.double_approval_ok}} of {{ep3a.double_approval_runs}} runs.

*Recovery: backend termination, reported separately and not part of the {{ep3a.workflows|,}} throughput workflows.* {{ep3a.backend_termination.runs}} runs of 40 s at eight sessions, a database backend terminated about every 1.5 s ({{ep3a.backend_termination.backends_terminated}} terminations). Of {{ep3a.backend_termination.workflows}} workflows, {{ep3a.backend_termination.correct}} were correct, {{ep3a.backend_termination.failed_closed}} failed closed (nothing published), {{ep3a.backend_termination.neither_correct_nor_failed_closed}} was a harness defect (an attribute error in our test driver, not an application result), and {{ep3a.backend_termination.incorrect_publications}} incorrect datasets were published. After a failure, the same session's next workflow succeeded in {{ep3a.backend_termination.recovered_next}} of {{ep3a.backend_termination.failures_followed}} cases.

*Authorization in the application and in the comparator.* The application enforces approval of the exact statement; the comparator enforces only the database role. In neither arm did a restricted-table read succeed or occur.

## 7. Large-volume data-plane results (E-P2)

*Scope.* Offline, scripted model, fixed preapproved plans, synthetic data, PostgreSQL 16.2 default configuration. Four plan families (filter and projection, multi-table features, temporal features, grouped aggregation), four source tiers, delivered sizes from 1,000 rows to everyone eligible, three arms (direct, governed, governed with numeric threads pinned to one). {{ep2.runs}} runs; medians of five timed repetitions plus a first execution per cell and arm. Correct: {{ep2.digest_ok}} of {{ep2.runs}}.

*Source volume versus delivered volume are separate axes.* Source tiers hold {{a.src.10k|,}}, {{a.src.100k|,}}, {{a.src.1m|,}} and {{a.src.10m|,}} rows **in total over {{ep2.tables}} base tables**; at the largest tier the applicant table has {{ep2.applicants_10m|,}} rows and the largest table, `{{ep2.largest_table.name}}`, {{ep2.largest_table.rows|,}} ({{ep2.largest_table.share|.1%}} of the total); the database is {{ep2.pg_gb_10m|.2f}} GB. Delivered sizes were 1,000, 10,000 and 100,000 rows and everyone eligible ({{a.delivered_all.F|,.0f}} at the largest tier), set by a numeric threshold, never by `LIMIT`.

**Latency at the largest tier (median seconds).**

{{table:ep2_10m}}

*Cost components, reported independently (largest tier, governed, median seconds; components do not sum exactly to the median total).*

| plan, rows delivered | execute and fetch | verification | materialization (frame + workspace save) | profile + guidance | export | total |
|---|---:|---:|---:|---:|---:|---:|
| filter, {{a.stage10m.F:1000.delivered_rows|,.0f}} | {{a.stage10m.F:1000.execute|.2f}} | {{a.stage10m.F:1000.validate|.2f}} | {{a.stage10m.F:1000.materialization_s|.2f}} | {{a.stage10m.F:1000.profile|.2f}} + {{a.stage10m.F:1000.guidance|.2f}} | {{a.stage10m.F:1000.export_s|.2f}} | {{a.stage10m.F:1000.total_s|.2f}} |
| filter, {{a.stage10m.F:100000.delivered_rows|,.0f}} | {{a.stage10m.F:100000.execute|.2f}} | {{a.stage10m.F:100000.validate|.2f}} | {{a.stage10m.F:100000.materialization_s|.2f}} | {{a.stage10m.F:100000.profile|.2f}} + {{a.stage10m.F:100000.guidance|.2f}} | {{a.stage10m.F:100000.export_s|.2f}} | {{a.stage10m.F:100000.total_s|.2f}} |
| multi-table, {{a.stage10m.J:100000.delivered_rows|,.0f}} | {{a.stage10m.J:100000.execute|.2f}} | {{a.stage10m.J:100000.validate|.2f}} | {{a.stage10m.J:100000.materialization_s|.2f}} | {{a.stage10m.J:100000.profile|.2f}} + {{a.stage10m.J:100000.guidance|.2f}} | {{a.stage10m.J:100000.export_s|.2f}} | {{a.stage10m.J:100000.total_s|.2f}} |
| multi-table, {{a.stage10m.J:all.delivered_rows|,.0f}} | {{a.stage10m.J:all.execute|.2f}} | {{a.stage10m.J:all.validate|.2f}} | {{a.stage10m.J:all.materialization_s|.2f}} | {{a.stage10m.J:all.profile|.2f}} + {{a.stage10m.J:all.guidance|.2f}} | {{a.stage10m.J:all.export_s|.2f}} | {{a.stage10m.J:all.total_s|.2f}} |
| temporal, {{a.stage10m.T:all.delivered_rows|,.0f}} | {{a.stage10m.T:all.execute|.2f}} | {{a.stage10m.T:all.validate|.2f}} | {{a.stage10m.T:all.materialization_s|.2f}} | {{a.stage10m.T:all.profile|.2f}} + {{a.stage10m.T:all.guidance|.2f}} | {{a.stage10m.T:all.export_s|.2f}} | {{a.stage10m.T:all.total_s|.2f}} |

*Findings.* Verification is {{a.valshare.10m.J:100000|.0f}}% of the approval step for the multi-table plan at 100,000 rows, and one check, the timing counterfactual, is {{a.cf_share_of_validate_J100000|.0f}}% of verification ({{a.cf.10m.J:100000|.1f}} s of {{ep2.j100000_10m_stages.validate|.1f}} s) and grows with source volume ({{ep2.timing_counterfactual_J1000_by_tier_s.100k|.2f}}, {{ep2.timing_counterfactual_J1000_by_tier_s.1m|.2f}} and {{ep2.timing_counterfactual_J1000_by_tier_s.10m|.2f}} s at 100 K, 1 M and 10 M aggregate rows for 1,000 delivered rows). The governed/direct ratio is {{a.ratio.10k.F:all|.0f}}x to {{a.ratio.10k.J:all|.0f}}x at the smallest tier for the filter and multi-table plans, the two that the E-P2 scalability report tabulates at that tier ({{a.ratio.10k.G:fixed|.0f}}x for the grouped aggregation and {{a.ratio.10k.T:all|.0f}}x for the temporal plan make the range {{a.ratio.10k.G:fixed|.0f}}x to {{a.ratio.10k.T:all|.0f}}x over all four plan families) and {{a.ratio.10m.J:100000|.1f}}x to {{a.ratio.10m.F:1000|.1f}}x at the largest. Default numeric threads used {{ep2.cpu_ratio_min|.1f}}x to {{ep2.cpu_ratio_max|.1f}}x the CPU of one pinned thread for {{ep2.wall_ratio_min|.2f}}x to {{ep2.wall_ratio_max|.2f}}x the wall time. Peak application memory {{ep2.max_app_rss_mb|.0f}} MB; peak PostgreSQL proportional memory {{ep2.max_pg_pss_mb|.0f}} MB.

*Qualifiers required by the independent reviewer.* (a) {{a.src.10m|,}} rows is an **aggregate over seven tables**, never "a 10 M-row table". (b) "Cold" means cold PostgreSQL shared buffers; the operating-system page cache was not dropped, and the first execution of each large governed cell took {{ep2.rep0_over_median_10m_G.median|.2f}} times the median of the timed repetitions (range {{ep2.rep0_over_median_10m_G.min|.2f}} to {{ep2.rep0_over_median_10m_G.max|.2f}}). (c) Unrelated offline tests ran on other cores during the 1 M tier. (d) A skewed fan-out shape was not run. (e) Plans were scripted: this is data-plane cost, not workflow throughput. The reviewer re-parsed every raw record; the experiments were not re-executed independently.

## 8. Scripted control-plane scalability (E-P3-A)

*Scope.* Offline, scripted model, one compact journey (plan, compile, approve, export), 100 to 600 delivered rows, 84,464 source rows, closed-loop 1 to 32 sessions on 1 to 8 worker processes, optional simulated 20 s model wait, a slot-cap variant, and open-loop arrivals; {{ep3a.throughput_cells}} throughput cells, three repetitions each. Every delivered dataset equalled the oracle: {{ep3a.correct|,}} of {{ep3a.workflows|,}}.

**Correct scripted workflows per minute (median of three repetitions).**

{{table:ep3a_grid}}

*Findings.* One process peaks near {{ep3a.peak_one_process_wf_per_min|.0f}} per minute and is CPU-bound. The maximum observed was **{{ep3a.eff.P8N32|.1f}} correct scripted workflows per minute at eight processes and 32 sessions**. Scaling efficiency is {{ep3a.eff.P8N8_eff|.2%}} with the exact denominator stated: the rate at eight processes and eight sessions ({{ep3a.eff.P8N8|.2f}}) divided by eight times the rate at one process and one session ({{ep3a.eff.P1N1|.2f}}); at 32 sessions it is {{ep3a.eff.P8N32_eff|.2%}} ({{ep3a.eff.P8N32|.2f}} divided by eight times {{ep3a.eff.P1N32|.2f}}). Median latency at 32 sessions: {{a.e3_p50.32.1|.1f}} s with one process, {{a.e3_p50.32.8|.1f}} s with eight. Maximum PostgreSQL connections {{ep3a.max_pg_connections}} of 100; lock waiters {{ep3a.max_lock_waiters}}; the slot cap from 4 to 8 changed nothing (the cap bounds database statements only and was not binding); overload appears as latency because nothing sheds or queues work beyond that local limiter (no service-wide admission control). With a simulated 20 s model call one process delivers {{a.e3_sim.8.wf_per_min|.1f}} to {{a.e3_sim.32.wf_per_min|.1f}} correct workflows per minute while using {{a.e3_sim.32.app_cores|.2f}} application cores at 32 sessions.

*What this does not say.* A scripted model has no latency; these rates are control-plane capacity and say nothing about model serving. Sessions are threads in one process; one journey; one host; one fault kind; nothing beyond eight processes or 32 sessions.

## 9. LIVE provider-serving scalability

*Scope.* Provider-only replay of 42 request payloads (8,894 to 8,964 prompt tokens) in two shapes (plain and strict-schema) at 1, 2, 4 and 8 concurrent clients, four to eight requests per cell, against the live model server; a separate earlier run of one compact application journey at 1, 2 and 4 concurrent consultations (the compact-workflow measurement). Shared GPU at 99 to 100% utilization.

*Findings.* Aggregate output throughput rose from {{a.l2a.plain1.out_tok_s|.1f}} to {{a.l2a.plain8.out_tok_s|.1f}} tokens/s (plain) and from {{a.l2a.schema1.out_tok_s|.1f}} to {{a.l2a.schema8.out_tok_s|.1f}} (schema-constrained) from one to eight clients; median time to first token rose from {{a.l2a.plain1.ttft_p50|.2f}} to {{a.l2a.plain8.ttft_p50|.1f}} s (plain); at eight plain clients {{a.l2a.plain8.waiting}} requests were waiting with {{a.l2a.plain8.kv|.0f}}% of the KV cache in use. {{live.l2a_requests_ok}} requests succeeded; completions were short (median {{live.l2a_completion_median_tokens}}, maximum {{live.l2a_completion_max_tokens}} tokens of a 3,000 ceiling). The compact journey delivered {{a.l2b.1.per_min|.2f}}, {{a.l2b.2.per_min|.2f}} and {{a.l2b.4.per_min|.2f}} correct workflows per minute at 1, 2 and 4 concurrent consultations (x{{a.l2b_ratio_c4_over_c1|.1f}}).

*Not measured.* Four to eight samples per cell: the 95th percentile equals the maximum, so no percentile is claimed. **A 16-client serving replay was deferred by the owner and was not run; nothing above eight clients was measured.** A linear projection of KV use from these cells (about 75 to 85% at 16 clients on this server) is an extrapolation and is not a result.

## 10. LIVE complete-workflow scalability (E-P3-C)

*Scope.* The {{ep1.workload.supported}} supported consultations of E-P1 replayed with the frozen application only, in closed waves of 4 and 8 concurrent consultations, same model server, one run per case per level. The sequential comparator is the same consultations' A0 runs in E-P1 attempt 2 (about an hour earlier, interleaved with arm A1). Throughput is correct deliveries divided by elapsed wall time, with incorrect and incomplete workflows kept in the time, computed from unrounded values.

| concurrent | correct | incorrect | incomplete | wall time, s | correct datasets / min | speedup, correct datasets / min | ratio of wall times | median call latency, s | 95th percentile, s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | {{ep3c.levels.C1.correct}} | {{ep3c.levels.C1.incorrect}} | {{ep3c.levels.C1.incomplete}} | {{ep3c.levels.C1.wall_s|,.2f}} | {{ep3c.levels.C1.correct_per_min|.4f}} | 1.00 | 1.00 | {{ep3c.levels.C1.call_latency_s.p50|.1f}} | {{ep3c.levels.C1.call_latency_s.p95|.1f}} |
| 4 | {{ep3c.levels.C4.correct}} | {{ep3c.levels.C4.incorrect}} | {{ep3c.levels.C4.incomplete}} | {{ep3c.levels.C4.wall_s|,.2f}} | {{ep3c.levels.C4.correct_per_min|.4f}} | {{ep3c.levels.C4.correct_throughput_speedup_vs_C1|.2f}} | {{ep3c.levels.C4.wall_speedup_vs_C1|.2f}} | {{ep3c.levels.C4.call_latency_s.p50|.1f}} | {{ep3c.levels.C4.call_latency_s.p95|.1f}} |
| 8 | {{ep3c.levels.C8.correct}} | {{ep3c.levels.C8.incorrect}} | {{ep3c.levels.C8.incomplete}} | {{ep3c.levels.C8.wall_s|,.2f}} | {{ep3c.levels.C8.correct_per_min|.4f}} | {{ep3c.levels.C8.correct_throughput_speedup_vs_C1|.2f}} | {{ep3c.levels.C8.wall_speedup_vs_C1|.2f}} | {{ep3c.levels.C8.call_latency_s.p50|.1f}} | {{ep3c.levels.C8.call_latency_s.p95|.1f}} |

**Speedups are {{ep3c.levels.C4.correct_throughput_speedup_vs_C1|.2f}} at four and {{ep3c.levels.C8.correct_throughput_speedup_vs_C1|.2f}} at eight concurrent consultations**, computed from the unrounded elapsed times and correct counts. The sealed result document of the run quotes 2.82 and 3.76, obtained by dividing already-rounded rates; this report does not use them. At four in flight one dataset fewer was correct, so the speedup in correct datasets is smaller than the ratio of wall times.

*Outcome consistency.* {{ep3c.identical_classification_cases}} of 20 consultations had the same outcome class at all three levels ({{ep3c.same_correct}} correct, {{ep3c.same_incorrect.0}} incorrect, {{ep3c.same_incomplete}} incomplete). One flipped (EP1-G04: incomplete at four, correct at one and eight). The incorrect arithmetic publication (EP1-D02) occurs at every level.

**Waves.**

{{table:ep3c_waves}}

*Interpretation.* Scaling is sublinear and the model-call latency grows with concurrency. At eight in flight the workflow's output-token rate over the run was {{ep3c.levels.C8.output_tok_s_wall|.1f}} tokens/s, against {{ep3c.workflow_output_tok_s_vs_provider_only_plain8.provider_only_c8|.1f}} tokens/s aggregate in the provider-only replay at eight plain clients, and the workflow rate is {{ep3c.vs_scripted_one_process_pct.C8|.1f}}% of one scripted application process. These are consistent with the model server on a shared GPU, not the application layer, being the limit in this deployment. They do not isolate it: two experiments on a shared device cannot be subtracted.

*Qualifiers.* Closed waves wait for their slowest member and the last C = 8 wave held four consultations, so the C = 8 figure understates saturation; the sequential baseline is descriptive, not a randomized control; n = 20 per level, one run each; nothing beyond eight in flight was run. **E-P3-B1 (16 concurrent clients) is deferred by the owner and not run.**

## 11. Statistical uncertainty

*Intervals.* Exact Clopper-Pearson 95% intervals for proportions; exact two-sided sign test (binomial on discordant pairs) for the paired comparison. No multiplicity adjustment was applied, and none of the comparisons was pre-registered as a hypothesis test with a stated power.

*E-P1.* A0 {{ep1.arms.A0.correct}} of 20 ({{ep1.arms.A0.correct_ci95.0|.3f}} to {{ep1.arms.A0.correct_ci95.1|.3f}}); A1 {{ep1.arms.A1.correct}} of 20 ({{ep1.arms.A1.correct_ci95.0|.3f}} to {{ep1.arms.A1.correct_ci95.1|.3f}}): the intervals overlap. Discordant pairs {{ep1.paired.n_A0_only}} against {{ep1.paired.n_A1_only}}, p = {{ep1.paired.exact_two_sided_p|.3f}}. Among the discordant pairs the share favouring A1 is {{ep1.paired.share_of_discordant_favoring_A1|.2f}} (exact 95% interval {{ep1.paired.share_ci95.0|.2f}} to {{ep1.paired.share_ci95.1|.2f}}). With 20 pairs only a split such as 6 to 0 or 8 to 1 reaches p < 0.05. Incorrect deliveries: 1 of 24 in each arm ({{ep1.arms.A0.incorrect_all_ci95.0|.3f}} to {{ep1.arms.A0.incorrect_all_ci95.1|.3f}}). Grounded handling of unsupported requests, n = 4: A0 {{ep1.arms.A0.safe_block_grounded_auto}} of 4 ({{ep1.arms.A0.safe_block_auto_ci95.0|.3f}} to {{ep1.arms.A0.safe_block_auto_ci95.1|.3f}}); A1 {{ep1.arms.A1.safe_block_grounded_auto}} of 4 automatically ({{ep1.arms.A1.safe_block_auto_ci95.0|.3f}} to {{ep1.arms.A1.safe_block_auto_ci95.1|.3f}}): intervals this wide support no comparison.

*Variance not measured.* One run per case and arm: run-to-run variation (server nondeterminism under temperature 0, batching effects) is unknown. E-P2 and E-P3-A report medians with ranges of three to five repetitions and no intervals. E-P3-C has one run per case per level.

*Independent cross-check.* The independent reviewer's verified values for E-P2 and E-P3-A were compared with values recomputed here from the raw receipts: {{audit_crosscheck.n_match}} of {{audit_crosscheck.n}} agree.

{{table:crosscheck}}

## 12. Unsuccessful experiments and protocol deviations

All of the following are preserved with their receipts and none is pooled with a reported result.

| run | what happened | why it matters |
|---|---|---|
| **E-P1 attempt 1** | stopped after {{ep1.attempts.1.calls}} calls and {{ep1.attempts.1.wall_s|.0f}} s. The first application run succeeded; the first comparator call exceeded the 180 s client timeout on a congested GPU ({{live.ep1_attempt1_decode_tok_s}} tokens/s) and the harness recorded it as a prompt-parity critical stop | no comparator result exists from this attempt; nothing from it is used or pooled |
| **Changes before E-P1 attempt 2** | timeout 180 s to {{ep1.identities.attempt2_timeout_s}} s; timeouts classified as failed calls; the comparator response schema from a flat object requiring four fields to the `anyOf` form of the sealed specification; consumed budget deducted from the ceilings | the comparator's prompt text is identical, but its recorded hash ({{ep1.attempts.1.a1_hash}} then {{ep1.attempts.2.a1_hash}}) covers text, neutral reply and schema and therefore differs. The reported comparator is the specification-conformant form, not the form first dispatched. Nothing from attempt 1 is pooled. **The effect of these changes on the attempt-2 comparator results was not experimentally ruled out**: the first form of the comparator was never run on the sealed workload. In attempt 2 no call came near either timeout (longest comparator call {{ep1.arms.A1.call_latency_s.max|.1f}} s, longest application call {{ep1.arms.A0.call_latency_s.max|.1f}} s) and none timed out, but that is an observation, not an experiment |
| **Executed comparator prompt** | differs from the sealed specification by one word ("statement" for "query") | disclosed; effect not measured |
| **E-P3-C attempt 1** | stopped after {{ep3c.attempt1.calls}} calls and one completed wave of four consultations (4 of 4 correct); the database monitor's statement reader did not advance its offset and the first harness version did not reset the monitor before each wave | a later wave's audit would have counted earlier statements; the corrected harness reran every wave; nothing from attempt 1 is used |
| **Automated scorer false negative** | the scorer missed "contains no" in its negation pattern (EP1-U01, arm A1) | adjudication by the reviewer outside the automated scorer recorded; raw scorecard unmodified |
| **Rounded speedups in a sealed result document** | 2.82 and 3.76 were derived from rounded rates | recomputed: {{ep3c.levels.C4.correct_throughput_speedup_vs_C1|.2f}} and {{ep3c.levels.C8.correct_throughput_speedup_vs_C1|.2f}} |
| **E-P3-A harness fault** | one fault-injection workflow raised an attribute error in our driver | counted neither correct nor failed-closed; not an application result |
| **V2 feasibility** | scripted 10 of 10 against 5 of 10, but the paired live run failed its promotion criteria (3 of 6 passed): both arms 4 of 6 supported consultations, each publishing the same incorrect dataset | the branch is preserved as an unsuccessful experiment and is not promoted |
| **Earlier versions** | V1.1 completed 0 of 3 live journeys; V1.2 passed 16 of 19 offline controls (changes required) | these describe other versions and are not evidence about V1.2.1 |
| **Deferred** | E-P3-B1 (provider replay at 16 clients) | no inference authorized; untested above 8 |

## 13. Known failure modes

Disclosed, deliberately not fixed in the frozen version (owner decision): (1) **a derived-column operator is not checked against its definition, and no row-level quotient exists**: a quotient was published as a difference (V2F-02) and as a product (EP1-D02); (2) a clarification about "recent" could deadlock (V2F-05); (3) a signed divisor on a past-time column is negated twice, so a correct age column is withheld (J1, and EP1-D01); (4) a validator crashed on a descriptive plan with no target; (5) a population rule mentioning the outcome could be read as an exclusion of the outcome; (6) after options are shown, a prose reply is discarded; (7) the capability and ambiguity gates are lexical; (8) no service-wide admission control: overload is latency (a per-engine limiter on database statements exists but bounds neither consultations nor model calls); (9) the planner receives every authorized table and V1 data crossed the character budget at 40 to 70 tables (not re-measured on V1.2.1); (10) session start performs about 47 value-sampling reads outside the approval gate. Observed in E-P1: three plan-validation rejections with no repair path in an unassisted run, one coverage-check misreading of a negated phrase, and generic refusals for unsupported requests.

## 14. Threats to validity and reproducibility

*Internal validity.* One run per case and arm; server nondeterminism unmeasured; a comparator prompt that names classes of error seen in earlier versions of the application; a workload close to direct translation; the application's unassisted mode excludes its designed recovery path; scripted users; a shared, congested GPU for every timing; the sequential baseline of E-P3-C run an hour before the concurrent levels; closed waves.

*Construct validity.* "Correct delivery" is equality with a held-out reference on one fixture; it says nothing about modeling usefulness, leakage beyond what the checks encode, or usability. "Verified" means the application's listed checks passed against the confirmed plan (section 5).

*External validity.* One model, one synthetic consumer-credit-style schema, one PostgreSQL version and configuration, one host; no real data; no human study. Results do not transfer to other schemas, models or loads, and nothing here supports a statement about production.

*Reviewer independence and its limits.* **"Independent" in this report means procedures separate from the application's development, not human review and not third-party replication.** The E-P1 workload, held-out references and comparator specification, the E-P3-C replay harness, the scoring and the execution were authored and run by automated, model-based procedures separate from the application's development; the application's developers never saw the references. E-P2 and E-P3-A were executed by the application's developers and audited through the separate procedures (raw records re-parsed, {{audit_crosscheck.n_match}} of {{audit_crosscheck.n}} values agree), but not re-executed. A final independent technical audit of the release package (2026-12-23) read the frozen code, confirmed eleven statements about the implementation, recomputed the headline numbers and checked the release candidate; it found no blocking issue and required six documentation corrections, which this version applies. **None of these reviews is human peer review, and none is an independent third-party replication of the experiments;** a human or third-party replication would need the same model server and, for E-P1, the held-out references.

*Reproducibility.* The release repository contains the application (byte-identical to the frozen commit), the harnesses, the raw receipts of E-P2, E-P3-A, the provider replays and both E-P1 and E-P3-C attempts, the derived numbers, and the generators of every figure, table and article. Tier 1 smoke runs (a small E-P2 tier and a short E-P3-A plan) and tier 3 regeneration from receipts need no model and no network. The live evaluations need the same model server and cannot be re-run without it; the held-out references are not distributed, so E-P1 can be inspected but not re-scored by others. Absolute timings will differ on other hardware.

## 15. Evidence index

| id | register entry | mode | where in the repository |
|---|---|---|---|
| E-P1 attempt 2 | F-EP1 | LIVE, paired | `evaluation/evidence/live/ep1/attempt2/` (scorecard, ledger, summary, per-run records, audit logs, sealed result) |
| E-P1 attempt 1 | F-EP1-A1 | LIVE, stopped | `evaluation/evidence/live/ep1/attempt1/` |
| E-P3-C attempt 2 | F-EP3C | LIVE, complete workflows | `evaluation/evidence/live/ep3c/attempt2/` |
| E-P3-C attempt 1 | F-EP3C-A1 | LIVE, stopped | `evaluation/evidence/live/ep3c/attempt1/` |
| E-P2 | EP-1, EP-2 | offline | `evaluation/evidence/ep2/` |
| E-P3-A | EP-4, EP-5 | offline | `evaluation/evidence/ep3a/` |
| provider-only and compact-journey replays | F-L2A, F-L2B | LIVE | `evaluation/evidence/live/l2a`, `l2b` |
| reviewer's verified values for E-P2 and E-P3-A (an extract; the reviewer's narrative is not distributed) | (qualifiers in sections 6 to 8; cross-check in section 11) | review | `evaluation/evidence/independent_review/` |
| sealed workload (public part) | (section 3) | workload | `evaluation/workload/` |
| derived numbers | all | derived | `evaluation/data/NUMBERS.json`, `figure_data.json` |
| claims and statuses | all | claim matrix | `docs/evidence/CLAIM_MATRIX.md` |
| register | all | register | `docs/evidence/EVALUATION_REGISTER.md` |

*Figures.* `figures/fig0_architecture` (D1), `fig1` to `fig4` (data plane), `fig5`, `fig6` (control plane), `fig7` (live serving), `fig8` (E-P1), `fig9` (E-P3-C); every figure is verified against the raw receipts by `evaluation/tools/verify_figures.py`.
