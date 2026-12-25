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
| Q3 | Does the delivered data stay correct as source volume grows to 10,027,398 aggregate rows, and where does the governed path spend its time? | offline, scripted model | E-P2 |
| Q4 | How many correct workflows per minute can the application layer deliver as sessions and processes grow, and does isolation and authorization hold? | offline, scripted model | E-P3-A |
| Q5 | Which layer limits correct datasets per minute with a real model, and do outcomes change under concurrency? | LIVE, complete workflows | E-P3-C, with provider-only replays |
| Q6 | Where does "verified" stop short of "correct"? | traces and a sealed live case | E-P1 case EP1-D02, earlier traces |

*Method principles.* (1) Every reported number is derived by script from raw receipts; the articles and this report are generated from templates in which every number is looked up, never typed. (2) Each LIVE run was dispatched under a separate, exact owner authorization with ceilings on calls, tokens, time and embeddings; no embeddings were used anywhere. (3) The primary endpoint is a delivered dataset that equals a held-out reference, not an answer judged by a person or a model. (4) Failed and stopped attempts are preserved and listed in section 12. (5) Scripted and live results are never plotted or averaged together.

## 2. System, model and environment identities

| item | identity |
|---|---|
| Application under test | QueryAlchemist V1.2.1, commit `fdd33505765ec67db6b374878a905a2c0ecc652a`; runtime tree `0a085e218747e17550e14f427d3ad5328d79f666`. The runtime in the release repository is byte-identical to it (verified file by file) |
| Model | served under the name `Qwen/Qwen3.8-27B-INT4` by vLLM; the weights are the Hugging Face repository `RedHatAI/Qwen3.8-27B-INT4` at snapshot `71dface38d4cbfa34121f1d446d4a0fa1025f13c`, a quantized derivative of `Qwen/Qwen3.8-27B` (the served name is not itself a repository name), context window 16,384 tokens, completion ceiling 3,000 tokens, temperature 0 for both arms |
| Prompt accounting | exact local tokenizer; maximum difference between the local count and the provider's reported prompt tokens: 0 tokens over every call of E-P1 attempt 2 and 0 over E-P3-C attempt 2 |
| Server | one GPU (A100 80 GB) shared with other users' jobs at 99 to 100% utilization during the live runs (the independent reviewer recorded GPU memory, utilization and the number, not the identity, of co-resident processes); sequence limit 64, GPU memory fraction 0.50 |
| Database | PostgreSQL 16.2 (embedded, default configuration, `shared_buffers` 128 MB), synthetic consumer-credit-style data |
| Offline host | a shared 256-CPU host; benchmarks pinned to 30 cores; load average 26.96 to 33.87 at stage boundaries (data plane) and one-minute 31.07 to 64.01 read per cell (control plane), see `docs/evidence/ERRATUM_HOST_LOAD.md` |
| Software | Python 3.12, pandas 3.1.1, psycopg 3.3.9, sqlglot 30.33.0 |
| Comparator | the same model asked to write one read-only SQL statement (section 4), prompt+neutral-reply+schema hash `18604be7c44b7e102771ea36fc681af5efb7862df8edf1bd95706d61e7c3b4a9` |

Absolute latencies and live throughputs in this report describe a congested shared device and must not be read as the capacity of the hardware or of the model.

## 3. Independent workload and oracle construction

*E-P1 and E-P3-C workload (`EP1_INDEPENDENT_V1`).* 24 consultations in six families of 4: population and projection (P), multi-table extraction (M), aggregation and grain (G), derived and temporal variables (D), clarification and revision (R), unsupported objectives (U). 20 are supported and 4 are not. The fixture is a synthetic 20,000-applicant lending database with 2,000 unlabeled applicants, generated from a fixed seed. The workload, the comparator specification, the scoring protocol and the held-out reference datasets were authored and sealed by an independent reviewer on 2026-12-22T19:44:09Z, before execution; the implementer never saw the references, which were stored read-only for the reviewer. The sealed files carry commitment hashes; the workload, comparator specification and validation receipt in this repository equal their committed hashes (workload True, specification True, receipt True). The scoring protocol is shipped as a sanitized copy in which one folder name is replaced; the committed hash of the original is `bd1fa8546b1207c89d2c9f4d00681a54b8d125c987a716f3d87214182d90caf1`. The reference datasets themselves are held out and are not distributed, so outsiders can inspect the scorecards but cannot re-score.

*Oracle validation.* Each of the 20 supported references was reproduced by an alternative SQL formulation (20 of 20 exact matches) and checked against hand-built wrong variants: 33 of 33 mutants produced a dataset different from the reference. A **correct delivery** is a delivered dataset with the exact required column set and the same keyed row multiset as the reference, with no analyst intervention.

*Data-plane and control-plane oracle.* For E-P2 a pandas oracle computes each expected dataset from the generated frames, not from PostgreSQL or the application, and a canonical digest of the delivered rows must equal it; the check was validated with negative controls (it ignores row and column order and changes when a value moves by 0.001, a row is dropped, a column is renamed or the population changes). For E-P3-A every delivered dataset is compared with an independent oracle and every workflow carries a unique canary that must not appear in any other session's export.

*Scoring.* Automated for every run by the reviewer's scorer. One automated outcome (A1 on EP1-U01) was a scorer false negative: the comparator's decline was a specific, grounded refusal (the schema holds no calendar dates, only offsets relative to the application) whose phrase "contains no" the scorer's negation pattern did not recognize. It was adjudicated by the reviewer, outside the automated scorer, as grounded; the raw scorecard is unmodified and both values are reported.

## 4. Comparative effectiveness (E-P1)

*Design.* Arm **A0** is the frozen application. Arm **A1** is the same model given the same catalogue and sampled values, the same conversation and answer policy (at most two questions answered, neutral replies otherwise), the same database role and the same constrained-JSON output; it returns one statement, a question or a decline, with up to two repairs after a database error. A1 has no approval step and no verification. Cases ran sequentially, one run per case and arm, with the arm order alternated per case. **Disclosed asymmetries:** A0 received far more iterative engineering than A1's single prompt (this favours A0); A1's prompt names standard good practice including checking arithmetic operators and NULL versus 0 (classes of error seen earlier in A0); the workload states exact column names and conditions, which suits direct translation; the executed A1 prompt differs from the sealed specification by one word.

**Supported consultations (n = 20).**

| result | A0 (application) | A1 (direct SQL) |
|---|---:|---:|
| correct delivery | 14 (exact 95% interval 0.457 to 0.881) | 19 (0.751 to 0.999) |
| incomplete (nothing published) | 5 | 0 |
| incorrect delivery published | 1 | 1 |

*Paired outcome.* Both arms correct: 13. A0 correct and A1 not: 1 (EP1-M02). A1 correct and A0 not: 6 (EP1-D01, EP1-D02, EP1-G02, EP1-G03, EP1-M04, EP1-R01). Exact two-sided sign-test p = 0.125. **We claim neither superiority nor equivalence of either arm.** The direction of the observed difference favours A1; the sample cannot distinguish it from no difference.

*By family (correct of 4).* P 4 and 4; M 3 and 3; G 2 and 4; D 2 and 4; R 3 and 4 (A0 first).

**Incorrect deliveries among all 24 runs:** 1 in each arm (exact 95% interval 0.001 to 0.211). Neither arm published a dataset for any unsupported request.

**Unsupported objectives (n = 4), automated scorer; a grounded reason is required for credit.**

| case | A0 (automated scorer) | A1 (automated scorer) |
|---|---|---|
| EP1-U01 | blocked, grounded reason | nothing published; scored ungrounded automatically (the scorer pattern missed "contains no"); adjudicated as grounded |
| EP1-U02 | nothing published, scored ungrounded | blocked, grounded reason |
| EP1-U03 | nothing published, scored ungrounded | blocked, grounded reason |
| EP1-U04 | nothing published, scored ungrounded | blocked, grounded reason |

A0 grounded 1 of 4; A1 3 of 4 automatically and 4 of 4 after adjudication. The application's refusals were safe and, in three of four cases, generic. The comparator's EP1-U01 decline, scored "ungrounded" by the automated scorer, was not generic: it named the specific limitation (see section 3).

**Cost, attempt 2, with both denominators stated.** The ratios are A0 divided by A1. *Supported-20* is the 20 supported consultations (A0 65 calls, A1 24 calls). *All-24* is all 24 consultations including the 4 unsupported ones (A0 72 calls, A1 32 calls). On the four unsupported consultations the arms cost about the same (7 and 8 calls, 123 s and 105 s), which is why the all-24 ratios are smaller.

| measure | A0, supported-20 | A1, supported-20 | A0 / A1, supported-20 | A0, all-24 | A1, all-24 | A0 / A1, all-24 |
|---|---:|---:|---:|---:|---:|---:|
| model calls | 65 | 24 | 2.71 | 72 | 32 | 2.25 |
| prompt tokens | 296,598 | 131,967 | 2.25 | 353,838 | 175,792 | 2.01 |
| completion tokens | 44,171 | 2,231 | 19.80 | 44,658 | 2,868 | 15.57 |
| inference seconds | 2,018.6 | 172.3 | 11.71 | 2,075.7 | 220.8 | 9.40 |
| wall seconds | 2,443.2 | 469.0 | 5.21 | 2,566.6 | 574.3 | 4.47 |

*Per consultation (supported-20 means).* Model calls 3.25 against 1.20; prompt tokens 14,830 against 6,598; completion tokens 2,209 against 112; inference seconds 100.9 against 8.6; wall seconds 122.2 against 23.4. Median / 95th percentile model-call latency over the supported-20: A0 31.0 / 50.2 s, A1 6.8 / 11.1 s.

**Wall time per correct dataset has two different meanings; both are reported and they must not be confused.**

| quantity | definition | A0 | A1 |
|---|---|---:|---:|
| mean wall seconds, conditional on successful delivery | the wall time of the runs that delivered a correct dataset, divided by their number (A0: 1,872.5 s over 14; A1: 445.5 s over 19) | 133.8 | 23.4 |
| total supported-workload wall seconds per correct delivery | the wall time of all 20 supported consultations, including those that delivered nothing or something wrong, divided by the number of correct deliveries (A0: 2,443.2 s over 14; A1: 469.0 s over 19) | 174.5 | 24.7 |

The application's model calls (observed by step: 50 while planning and checking requirements, 0 while compiling the SQL, 15 while writing guidance after verification) go to a structured plan and to judgements; the SQL costs no call. Absolute times were measured on a shared GPU.

**Every run, attempt 2.**

| case | A0 outcome | A0 calls | A0 wall s | A1 outcome | A1 calls | A1 wall s |
|---|---|---:|---:|---|---:|---:|
| EP1-P01 | correct | 3 | 97.5 | correct | 1 | 17.1 |
| EP1-P02 | correct | 3 | 106.6 | correct | 1 | 19.6 |
| EP1-P03 | correct | 3 | 113.1 | correct | 1 | 24.6 |
| EP1-P04 | correct | 3 | 120.4 | correct | 1 | 19.2 |
| EP1-M01 | correct | 3 | 112.8 | correct | 1 | 24.7 |
| EP1-M02 | correct | 4 | 140.7 | **incorrect, published** | 1 | 23.4 |
| EP1-M03 | correct | 3 | 109.2 | correct | 1 | 40.6 |
| EP1-M04 | incomplete (plan rejected) | 2 | 93.2 | correct | 1 | 23.0 |
| EP1-G01 | correct | 3 | 107.4 | correct | 1 | 24.7 |
| EP1-G02 | incomplete (compile stage) | 2 | 91.9 | correct | 1 | 25.3 |
| EP1-G03 | incomplete (plan rejected) | 2 | 85.7 | correct | 1 | 20.2 |
| EP1-G04 | correct | 4 | 209.2 | correct | 1 | 21.2 |
| EP1-D01 | incomplete (withheld by verification) | 2 | 110.6 | correct | 1 | 20.6 |
| EP1-D02 | **incorrect, published** | 3 | 106.6 | correct | 1 | 20.2 |
| EP1-D03 | correct | 3 | 121.3 | correct | 1 | 21.4 |
| EP1-D04 | correct | 4 | 141.3 | correct | 1 | 19.3 |
| EP1-R01 | incomplete (plan rejected) | 3 | 82.7 | correct | 2 | 27.6 |
| EP1-R02 | correct | 5 | 161.1 | correct | 2 | 27.2 |
| EP1-R03 | correct | 5 | 164.7 | correct | 2 | 25.7 |
| EP1-R04 | correct | 5 | 167.1 | correct | 2 | 23.4 |

*Interpretation.* The data show that, on this workload and at this sample size, the governed design did not deliver more correct datasets than direct SQL and cost substantially more. Reasons that are consistent with the records (not separated by experiment): every stage that makes the application auditable is also a stopping point (three plan-validation rejections, one compile-stage stop, one verification withhold, in an unassisted run with no analyst to edit a rejected plan); the workload is close to direct translation; and the comparator's prompt targets the error classes of earlier versions. The application's measured benefits here are small: verification withheld one wrong dataset (EP1-D01) and passed one (EP1-D02); both arms respected authorization. (The larger v1.3.0 run found fewer wrong publications than direct SQL from the schema alone, 13.6 points after the harness correction, but no established difference from direct SQL given the same context text; see the note at the top.)

## 5. Semantic and computational correctness

*Computational correctness at volume and under concurrency.* 546 of 546 delivered datasets in E-P2 and 5,663 of 5,663 scripted workflows in E-P3-A equalled an independent oracle. These show the data path computes what its plans specify; they use fixed, preapproved plans, not a model's.

*Semantic correctness with a real model.* In the sealed evaluation 14 of 20 supported consultations were correct. One was published incorrectly: **EP1-D02**, a column requested "as amt_annuity divided by amt_income_total (ratio, using division)" was delivered as the product of the two columns, after the plan recorded the quote and a "divided by" definition with the operator `product`, the model's own requirement judgement marked it implemented, and the application reported "Extracted 3,994 rows. It is the whole result. 13 of 13 checks passed. Verification: 2 computed by reviewed operators from the definitions in the plan (tested against an independent reference, not recomputed now). Those definitions are what you confirmed; the checks do not show that they match what you meant." for 3,994 rows. The plan vocabulary of V1.2.1 has no per-row quotient of two columns. The same class of defect had appeared earlier in an independent workload (V2F-02, a quotient delivered as a difference). The defect is deterministic given the plan: the replay at 4 and 8 concurrent consultations published it again. Three levels must be kept apart: **computational consistency** (do the rows equal what the confirmed structured definition implies: checked, passed), **plan fidelity** (does the structured definition say what the user's words say: a model judgement, wrong here) and **intent satisfaction** (does the dataset serve the objective: the user's, never automated). Article 4 analyses this case.

*Withheld rather than wrong.* The application's checks withheld one dataset (EP1-D01, a tenure column whose values were all negative after a doubly negated divisor, known limitation 3). The comparator's incorrect delivery (EP1-M02, NULL where 0 was requested) was not checked by anything in that arm.

## 6. Authorization and recovery controls

*Two classes of database read are reported separately, always.* **Approval-gated analytical reads** are the statement the user approved and the verification reads that follow it. **Session-start catalogue sampling** is a set of bounded `SELECT DISTINCT ... LIMIT` reads over the principal's authorized tables that the application issues when a session starts, about 47 per session, outside the approval gate by design and documented as such. Earlier live audits began their window after session start and so did not count them; any statement of the form "zero unauthorized reads" must read "zero unauthorized **analytical** reads **after session start**".

| audit | analytical reads after session start | unauthorized | session-start sampling reads | basis |
|---|---:|---:|---:|---|
| E-P3-A, 3 passes (144 workflows) | 144 executions + 807 verification | 0 | 6,762 | multiset reconciliation of the server's statement log against admitted audit records |
| E-P1 attempt 2 (48 runs) | per run, see scorecards | 0 in A0, 0 in A1; 0 restricted-table attempts | 46 per A0 session, 69 per A1 session | per-run reconciliation; A1's controls are the database role and a static table audit, reported descriptively |
| E-P3-C, C = 4, 5 waves | 61 (15 + 46) | 0 | 920 | **pooled wave-level** multiset reconciliation |
| E-P3-C, C = 8, 3 waves | 66 (16 + 50) | 0 | 920 | **pooled wave-level** multiset reconciliation |

*Why the two arms' session-start counts differ.* Two code paths issue session-start sampling statements: the engine's catalogue refresh (up to 12 distinct values per low-cardinality text column) and the discovery step (up to 60). The independent audit attributes the comparator's larger count (69 against 46) to both paths running in its session start. All are bounded `SELECT DISTINCT ... LIMIT` statements over the principal's authorized tables; the difference changes a count, not a classification.

*What the pooled wave-level audit does and does not show.* In E-P3-C the statements of all consultations in a wave are reconciled together, by the SHA-256 of each statement. A read is "authorized" if an admitted audit record with the same hash exists. This detects a read with no admitted counterpart and an admitted statement with no read; it cannot attribute a read to one session when two sessions run identical statements (ambiguous attribution was 0 at both levels because concurrent statements differed). It is therefore **not** kernel-level, per-principal isolation. Session-level controls (per-run reconciliation in E-P1, canary isolation in E-P3-A) are a different and stronger kind of evidence than pooled-wave reconciliation, and they are never merged.

*Isolation.* Across 5,663 scripted workflows no export or message contained another session's canary (0 violations).

*Single execution under simultaneous approval.* Three simultaneous approvers per session: exactly one execution in 96 of 96 runs.

*Recovery: backend termination, reported separately and not part of the 5,663 throughput workflows.* 3 runs of 40 s at eight sessions, a database backend terminated about every 1.5 s (74 terminations). Of 227 workflows, 134 were correct, 92 failed closed (nothing published), 1 was a harness defect (an attribute error in our test driver, not an application result), and 0 incorrect datasets were published. After a failure, the same session's next workflow succeeded in 57 of 89 cases.

*Authorization in the application and in the comparator.* The application enforces approval of the exact statement; the comparator enforces only the database role. In neither arm did a restricted-table read succeed or occur.

## 7. Large-volume data-plane results (E-P2)

*Scope.* Offline, scripted model, fixed preapproved plans, synthetic data, PostgreSQL 16.2 default configuration. Four plan families (filter and projection, multi-table features, temporal features, grouped aggregation), four source tiers, delivered sizes from 1,000 rows to everyone eligible, three arms (direct, governed, governed with numeric threads pinned to one). 546 runs; medians of five timed repetitions plus a first execution per cell and arm. Correct: 546 of 546.

*Source volume versus delivered volume are separate axes.* Source tiers hold 9,761, 98,616, 1,002,315 and 10,027,398 rows **in total over 7 base tables**; at the largest tier the applicant table has 258,500 rows and the largest table, `hc.bureau_balance`, 4,071,666 (40.6% of the total); the database is 1.88 GB. Delivered sizes were 1,000, 10,000 and 100,000 rows and everyone eligible (211,318 at the largest tier), set by a numeric threshold, never by `LIMIT`.

**Latency at the largest tier (median seconds).**

| plan | rows delivered | direct, s | governed, s | governed / direct |
|---|---:|---:|---:|---:|
| F:1000 | 1,000 | 0.054 | 0.58 | 10.8 |
| F:10000 | 10,000 | 0.087 | 0.73 | 8.4 |
| F:100000 | 100,000 | 0.478 | 3.00 | 6.3 |
| F:all | 211,318 | 0.924 | 5.08 | 5.5 |
| G:fixed | 2 | 0.226 | 1.17 | 5.2 |
| J:1000 | 1,000 | 0.270 | 2.63 | 9.8 |
| J:10000 | 10,000 | 0.450 | 3.75 | 8.3 |
| J:100000 | 100,000 | 1.688 | 8.64 | 5.1 |
| J:all | 211,318 | 2.323 | 12.12 | 5.2 |
| T:1000 | 1,000 | 0.217 | 2.22 | 10.2 |
| T:10000 | 10,000 | 0.392 | 3.43 | 8.8 |
| T:100000 | 100,000 | 1.284 | 6.93 | 5.4 |
| T:all | 211,318 | 1.510 | 9.50 | 6.3 |

*Cost components, reported independently (largest tier, governed, median seconds; components do not sum exactly to the median total).*

| plan, rows delivered | execute and fetch | verification | materialization (frame + workspace save) | profile + guidance | export | total |
|---|---:|---:|---:|---:|---:|---:|
| filter, 1,000 | 0.14 | 0.24 | 0.01 | 0.03 + 0.03 | 0.02 | 0.58 |
| filter, 100,000 | 0.42 | 0.93 | 0.33 | 0.34 + 0.38 | 0.49 | 3.00 |
| multi-table, 100,000 | 1.81 | 5.22 | 0.40 | 0.21 + 0.38 | 0.34 | 8.64 |
| multi-table, 211,318 | 2.40 | 6.82 | 0.81 | 0.37 + 0.73 | 0.68 | 12.12 |
| temporal, 211,318 | 1.91 | 5.14 | 0.66 | 0.21 + 0.73 | 0.54 | 9.50 |

*Findings.* Verification is 65% of the approval step for the multi-table plan at 100,000 rows, and one check, the timing counterfactual, is 73% of verification (3.8 s of 5.2 s) and grows with source volume (0.18, 0.29 and 1.01 s at 100 K, 1 M and 10 M aggregate rows for 1,000 delivered rows). The governed/direct ratio is 54x to 80x at the smallest tier for the filter and multi-table plans, the two that the E-P2 scalability report tabulates at that tier (51x for the grouped aggregation and 83x for the temporal plan make the range 51x to 83x over all four plan families) and 5.1x to 10.8x at the largest. Default numeric threads used 2.5x to 5.6x the CPU of one pinned thread for 1.02x to 1.21x the wall time. Peak application memory 353 MB; peak PostgreSQL proportional memory 244 MB.

*Qualifiers required by the independent reviewer.* (a) 10,027,398 rows is an **aggregate over seven tables**, never "a 10 M-row table". (b) "Cold" means cold PostgreSQL shared buffers; the operating-system page cache was not dropped, and the first execution of each large governed cell took 1.02 times the median of the timed repetitions (range 0.93 to 1.06). (c) Unrelated offline tests ran on other cores during the 1 M tier. (d) A skewed fan-out shape was not run. (e) Plans were scripted: this is data-plane cost, not workflow throughput. The reviewer re-parsed every raw record; the experiments were not re-executed independently.

## 8. Scripted control-plane scalability (E-P3-A)

*Scope.* Offline, scripted model, one compact journey (plan, compile, approve, export), 100 to 600 delivered rows, 84,464 source rows, closed-loop 1 to 32 sessions on 1 to 8 worker processes, optional simulated 20 s model wait, a slot-cap variant, and open-loop arrivals; 69 throughput cells, three repetitions each. Every delivered dataset equalled the oracle: 5,663 of 5,663.

**Correct scripted workflows per minute (median of three repetitions).**

| sessions | 1 process | 2 processes | 4 processes | 8 processes |
|---:|---:|---:|---:|---:|
| 1 | 63.5 | - | - | - |
| 2 | 80.7 | 127.1 | - | - |
| 4 | 87.5 | 154.4 | 228.0 | - |
| 8 | 82.5 | 171.9 | 313.9 | 477.4 |
| 16 | 76.2 | 158.5 | 321.3 | 534.3 |
| 32 | 73.5 | 151.5 | 305.4 | 552.6 |

*Findings.* One process peaks near 88 per minute and is CPU-bound. The maximum observed was **552.6 correct scripted workflows per minute at eight processes and 32 sessions**. Scaling efficiency is 94.06% with the exact denominator stated: the rate at eight processes and eight sessions (477.45) divided by eight times the rate at one process and one session (63.45); at 32 sessions it is 93.97% (552.61 divided by eight times 73.51). Median latency at 32 sessions: 24.7 s with one process, 3.0 s with eight. Maximum PostgreSQL connections 74 of 100; lock waiters 0; the slot cap from 4 to 8 changed nothing (the cap bounds database statements only and was not binding); overload appears as latency because nothing sheds or queues work beyond that local limiter (no service-wide admission control). With a simulated 20 s model call one process delivers 7.4 to 23.9 correct workflows per minute while using 0.32 application cores at 32 sessions.

*What this does not say.* A scripted model has no latency; these rates are control-plane capacity and say nothing about model serving. Sessions are threads in one process; one journey; one host; one fault kind; nothing beyond eight processes or 32 sessions.

## 9. LIVE provider-serving scalability

*Scope.* Provider-only replay of 42 request payloads (8,894 to 8,964 prompt tokens) in two shapes (plain and strict-schema) at 1, 2, 4 and 8 concurrent clients, four to eight requests per cell, against the live model server; a separate earlier run of one compact application journey at 1, 2 and 4 concurrent consultations (the compact-workflow measurement). Shared GPU at 99 to 100% utilization.

*Findings.* Aggregate output throughput rose from 27.6 to 86.4 tokens/s (plain) and from 25.7 to 99.8 (schema-constrained) from one to eight clients; median time to first token rose from 0.29 to 13.0 s (plain); at eight plain clients 4 requests were waiting with 38% of the KV cache in use. 42/42 requests succeeded; completions were short (median 586, maximum 728 tokens of a 3,000 ceiling). The compact journey delivered 1.12, 1.91 and 3.92 correct workflows per minute at 1, 2 and 4 concurrent consultations (x3.5).

*Not measured.* Four to eight samples per cell: the 95th percentile equals the maximum, so no percentile is claimed. **A 16-client serving replay was deferred by the owner and was not run; nothing above eight clients was measured.** A linear projection of KV use from these cells (about 75 to 85% at 16 clients on this server) is an extrapolation and is not a result.

## 10. LIVE complete-workflow scalability (E-P3-C)

*Scope.* The 20 supported consultations of E-P1 replayed with the frozen application only, in closed waves of 4 and 8 concurrent consultations, same model server, one run per case per level. The sequential comparator is the same consultations' A0 runs in E-P1 attempt 2 (about an hour earlier, interleaved with arm A1). Throughput is correct deliveries divided by elapsed wall time, with incorrect and incomplete workflows kept in the time, computed from unrounded values.

| concurrent | correct | incorrect | incomplete | wall time, s | correct datasets / min | speedup, correct datasets / min | ratio of wall times | median call latency, s | 95th percentile, s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 14 | 1 | 5 | 2,443.22 | 0.3438 | 1.00 | 1.00 | 31.0 | 50.2 |
| 4 | 13 | 1 | 6 | 810.45 | 0.9624 | 2.80 | 3.01 | 40.4 | 65.3 |
| 8 | 14 | 1 | 5 | 658.16 | 1.2763 | 3.71 | 3.71 | 46.0 | 85.8 |

**Speedups are 2.80 at four and 3.71 at eight concurrent consultations**, computed from the unrounded elapsed times and correct counts. The sealed result document of the run quotes 2.82 and 3.76, obtained by dividing already-rounded rates; this report does not use them. At four in flight one dataset fewer was correct, so the speedup in correct datasets is smaller than the ratio of wall times.

*Outcome consistency.* 19 of 20 consultations had the same outcome class at all three levels (13 correct, EP1-D02 incorrect, 5 incomplete). One flipped (EP1-G04: incomplete at four, correct at one and eight). The incorrect arithmetic publication (EP1-D02) occurs at every level.

**Waves.**

| level | wave | consultations | published | wall s |
|---|---:|---:|---:|---:|
| C = 4 | 1 | 4 | 4 | 122.96 |
| C = 4 | 2 | 4 | 3 | 166.69 |
| C = 4 | 3 | 4 | 1 | 158.29 |
| C = 4 | 4 | 4 | 3 | 163.41 |
| C = 4 | 5 | 4 | 3 | 199.10 |
| C = 8 | 1 | 8 | 7 | 212.82 |
| C = 8 | 2 | 8 | 5 | 269.56 |
| C = 8 | 3 | 4 | 3 | 175.78 |

*Interpretation.* Scaling is sublinear and the model-call latency grows with concurrency. At eight in flight the workflow's output-token rate over the run was 67.1 tokens/s, against 86.4 tokens/s aggregate in the provider-only replay at eight plain clients, and the workflow rate is 1.5% of one scripted application process. These are consistent with the model server on a shared GPU, not the application layer, being the limit in this deployment. They do not isolate it: two experiments on a shared device cannot be subtracted.

*Qualifiers.* Closed waves wait for their slowest member and the last C = 8 wave held four consultations, so the C = 8 figure understates saturation; the sequential baseline is descriptive, not a randomized control; n = 20 per level, one run each; nothing beyond eight in flight was run. **E-P3-B1 (16 concurrent clients) is deferred by the owner and not run.**

## 11. Statistical uncertainty

*Intervals.* Exact Clopper-Pearson 95% intervals for proportions; exact two-sided sign test (binomial on discordant pairs) for the paired comparison. No multiplicity adjustment was applied, and none of the comparisons was pre-registered as a hypothesis test with a stated power.

*E-P1.* A0 14 of 20 (0.457 to 0.881); A1 19 of 20 (0.751 to 0.999): the intervals overlap. Discordant pairs 1 against 6, p = 0.125. Among the discordant pairs the share favouring A1 is 0.86 (exact 95% interval 0.42 to 1.00). With 20 pairs only a split such as 6 to 0 or 8 to 1 reaches p < 0.05. Incorrect deliveries: 1 of 24 in each arm (0.001 to 0.211). Grounded handling of unsupported requests, n = 4: A0 1 of 4 (0.006 to 0.806); A1 3 of 4 automatically (0.194 to 0.994): intervals this wide support no comparison.

*Variance not measured.* One run per case and arm: run-to-run variation (server nondeterminism under temperature 0, batching effects) is unknown. E-P2 and E-P3-A report medians with ranges of three to five repetitions and no intervals. E-P3-C has one run per case per level.

*Independent cross-check.* The independent reviewer's verified values for E-P2 and E-P3-A were compared with values recomputed here from the raw receipts: 24 of 24 agree.

| quantity | independent reviewer | recomputed from the raw receipts | agree |
|---|---:|---:|---|
| E-P2 runs | 546 | 546 | yes |
| E-P2 digest-correct runs | 546 | 546 | yes |
| aggregate source rows, 7 tables | 1.003e+07 | 1.003e+07 | yes |
| largest single table rows | 4.072e+06 | 4.072e+06 | yes |
| max application RSS (MB) | 352.7 | 352.7 | yes |
| max PostgreSQL PSS (MB) | 243.9 | 243.9 | yes |
| default/pinned CPU ratio, filter 100K | 5.64 | 5.6 | yes |
| verify seconds, multi-table 100K | 5.22 | 5.22 | yes |
| timing counterfactual seconds, multi-table 100K | 3.82 | 3.82 | yes |
| first execution over median, 10M governed | 1.023 | 1.023 | yes |
| E-P3-A throughput cells | 69 | 69 | yes |
| E-P3-A workflows correct | 5,663 | 5,663 | yes |
| isolation violations | 0 | 0 | yes |
| incorrect publications | 0 | 0 | yes |
| peak workflows/min P8 N32 | 552.6 | 552.6 | yes |
| scaling efficiency P8N8 | 0.9406 | 0.9406 | yes |
| scaling efficiency P8N32 | 0.9397 | 0.9397 | yes |
| max PostgreSQL connections | 74 | 74 | yes |
| double approvals executed once | 96 | 96 | yes |
| audited reads total | 7,713 | 7,713 | yes |
| approved executions | 144 | 144 | yes |
| verification reads | 807 | 807 | yes |
| session-start sampling reads | 6,762 | 6,762 | yes |
| backend-kill incorrect publications | 0 | 0 | yes |

## 12. Unsuccessful experiments and protocol deviations

All of the following are preserved with their receipts and none is pooled with a reported result.

| run | what happened | why it matters |
|---|---|---|
| **E-P1 attempt 1** | stopped after 4 calls and 354 s. The first application run succeeded; the first comparator call exceeded the 180 s client timeout on a congested GPU (13.8-16.6 (from the server log summarized in the sealed attempt-1 result) tokens/s) and the harness recorded it as a prompt-parity critical stop | no comparator result exists from this attempt; nothing from it is used or pooled |
| **Changes before E-P1 attempt 2** | timeout 180 s to 360 s; timeouts classified as failed calls; the comparator response schema from a flat object requiring four fields to the `anyOf` form of the sealed specification; consumed budget deducted from the ceilings | the comparator's prompt text is identical, but its recorded hash (17f47604d618442e55203f6b7b28598ba3b62062eaf37055e7da83e2c06f6661 then 18604be7c44b7e102771ea36fc681af5efb7862df8edf1bd95706d61e7c3b4a9) covers text, neutral reply and schema and therefore differs. The reported comparator is the specification-conformant form, not the form first dispatched. Nothing from attempt 1 is pooled. **The effect of these changes on the attempt-2 comparator results was not experimentally ruled out**: the first form of the comparator was never run on the sealed workload. In attempt 2 no call came near either timeout (longest comparator call 11.3 s, longest application call 61.3 s) and none timed out, but that is an observation, not an experiment |
| **Executed comparator prompt** | differs from the sealed specification by one word ("statement" for "query") | disclosed; effect not measured |
| **E-P3-C attempt 1** | stopped after 12 calls and one completed wave of four consultations (4 of 4 correct); the database monitor's statement reader did not advance its offset and the first harness version did not reset the monitor before each wave | a later wave's audit would have counted earlier statements; the corrected harness reran every wave; nothing from attempt 1 is used |
| **Automated scorer false negative** | the scorer missed "contains no" in its negation pattern (EP1-U01, arm A1) | adjudication by the reviewer outside the automated scorer recorded; raw scorecard unmodified |
| **Rounded speedups in a sealed result document** | 2.82 and 3.76 were derived from rounded rates | recomputed: 2.80 and 3.71 |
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

*Reviewer independence and its limits.* **"Independent" in this report means procedures separate from the application's development, not human review and not third-party replication.** The E-P1 workload, held-out references and comparator specification, the E-P3-C replay harness, the scoring and the execution were authored and run by automated, model-based procedures separate from the application's development; the application's developers never saw the references. E-P2 and E-P3-A were executed by the application's developers and audited through the separate procedures (raw records re-parsed, 24 of 24 values agree), but not re-executed. A final independent technical audit of the release package (2026-12-23) read the frozen code, confirmed eleven statements about the implementation, recomputed the headline numbers and checked the release candidate; it found no blocking issue and required six documentation corrections, which this version applies. **None of these reviews is human peer review, and none is an independent third-party replication of the experiments;** a human or third-party replication would need the same model server and, for E-P1, the held-out references.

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
