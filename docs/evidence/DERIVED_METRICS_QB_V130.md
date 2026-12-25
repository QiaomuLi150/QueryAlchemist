# Derived metrics for the 308-case evaluation (v1.3.0) and related ratios

These rates are arithmetic on counts that are already published; no new measurement was made and no published count or score was changed. They exist so that the README, the articles and the production-readiness document can quote publication coverage and conditional rates with a stated numerator, denominator and formula.

- **Application version:** v1.3.0 (commit `cc1b31b684fe4e3a0b7ae25009d8e60153cbff45`), live model Qwen3.8-27B BF16, one run per case, synthetic data, scripted analyst.
- **Source of the counts:** [`evaluation/data/question_bank_v130.json`](../../evaluation/data/question_bank_v130.json); the same counts appear in [QUESTION_BANK_EVALUATION_V130.md](../evaluation/QUESTION_BANK_EVALUATION_V130.md).
- **Reproduce:** `python evaluation/tools/derive_qb_metrics.py --check` (standard library only). It prints the table below and fails if this page's table differs from what the counts give.
- **Figure:** [`figures/editorial/fig11_quality_coverage_cost.svg`](../../figures/editorial/fig11_quality_coverage_cost.svg), drawn from the same counts by `evaluation/tools/make_editorial_figures.py`.

## How the five outcomes relate

Every case in every arm has exactly one of five outcomes, so the five counts add up to 308 (checked by the script):

| Outcome | Meaning |
| --- | --- |
| correct dataset delivered | the published dataset equals the reference (and, on a clarify case, the required question was asked first) |
| correct stop | nothing published, on a case where nothing should be |
| unsuccessful stop | nothing published, on a case where a dataset was expected |
| clarification miss | a dataset equal to the reference was published without the question the case required |
| wrong publication | a published dataset that differs from the reference, or any dataset on a stop-type case |

**Correct outcome** is *correct dataset delivered* plus *correct stop*. It is never the same thing as a correct dataset delivery.

## Table

| Measure (formula) | A0 consultant, first scored | A0 consultant, corrected | B direct SQL | B+ctx direct SQL + context |
|---|---|---|---|---|
| Correct outcome: (delivered + correct stop) / 308 | 150 = 48.7% | 144 = 46.8% | 184 = 59.7% | 210 = 68.2% |
| Correct dataset delivered: delivered / 308 | 97 = 31.5% | 99 = 32.1% | 132 = 42.9% | 158 = 51.3% |
| Correct stop: correct stop / 308 | 53 = 17.2% | 45 = 14.6% | 52 = 16.9% | 52 = 16.9% |
| Unsuccessful stop (stopped where a dataset was expected) / 308 | 104 = 33.8% | 89 = 28.9% | 12 = 3.9% | 10 = 3.2% |
| Wrong publication / 308 | 47 = 15.3% | 67 = 21.8% | 109 = 35.4% | 78 = 25.3% |
| Clarification miss / 308 | 7 = 2.3% | 8 = 2.6% | 3 = 1.0% | 10 = 3.2% |
| Publication coverage: (delivered + clarify miss + wrong) / 308 | 151 = 49.0% | 174 = 56.5% | 244 = 79.2% | 246 = 79.9% |
| Wrong share of published: wrong / published | 47/151 = 31.1% | 67/174 = 38.5% | 109/244 = 44.7% | 78/246 = 31.7% |
|   Wilson 95% interval of that share (descriptive) | 24.3% to 38.9% | 31.6% to 45.9% | 38.6% to 50.9% | 26.2% to 37.8% |

## How to read the conditional rate

- **Published datasets** is `delivered + clarification miss + wrong`, which equals `308 − correct stop − unsuccessful stop`. The script checks both forms.
- **Wrong share of published** is a conditional rate. The arms publish different subsets of the 308 cases (174, 244 and 246 datasets), and a stop is a decision about which cases to answer. A lower share can come from publishing only the easy cases, so the shares are **descriptive, not a causal comparison**. The paired, intent-clustered comparison of wrong publications over all 308 cases (consultant minus direct SQL with context −3.6 points, interval −9.4 to +2.3, exact p = 0.27, after the correction) is the evaluation report's, and is not recomputed here.
- The Wilson intervals are for a single proportion. They ignore the pairing of cases between arms and the dependence between the two wordings of one intent, so they are narrower than a clustered interval would be. They are given so a reader can see that the corrected consultant's 38.5% and the context-enriched arm's 31.7% are not separated by these counts alone.
- After the harness correction the consultant's wrong share of published datasets (38.5%) is **higher** than that of direct SQL with context (31.7%), although its wrong-publication rate over all cases (21.8% against 25.3%) is lower. The two statements use different denominators and both are true. As first scored (31.1% against 31.7%) the two shares were nearly equal.

## Other derived ratios used in the documentation

| Quantity | Formula | Result | Source of the inputs |
| --- | --- | --- | --- |
| Consultant tokens per case against schema-only SQL and against SQL with context (308-case run, as first scored) | 15,894 ÷ 2,648; 15,894 ÷ 7,903 | 6.0×; 2.0× | **unrounded** means of the per-run usage records (prompt plus completion tokens) of the 308 runs of each arm; the records are kept by the maintainer outside this repository. The rounded means in the report (15.9k, 2.6k, 7.9k) would give 6.1× and 2.0× |
| Consultant wall seconds per case against both direct arms | 108.18 ÷ 15.86; 108.18 ÷ 14.94 | 6.8×; 7.2× | unrounded means of the per-run wall seconds; shared servers, indicative |
| Consultant tokens and wall seconds per *correct outcome* against both direct arms | tokens 32,635 ÷ 4,432 and ÷ 11,591; seconds 222.1 ÷ 26.6 and ÷ 21.9 | tokens 7.4× and 2.8×; seconds 8.4× and 10.1× | the same records: total tokens or seconds of all 308 runs ÷ the arm's correct outcomes (150, 184, 210) |
| Concurrency efficiency of live complete workflows at 8 in flight (E-P3-C, V1.2.1) | speed-up ÷ concurrency = 3.7122 ÷ 8 (unrounded speed-up) | 46% (46.4%) | COMPREHENSIVE_EVALUATION_REPORT section 10; `NUMBERS.json` |
| Concurrency efficiency at 4 in flight | 2.7993 ÷ 4 | 70% (70.0%) | the same |
| Scripted control-plane efficiency at 8 processes, 8 sessions (E-P3-A, V1.2.1) | 477.45 ÷ (8 × 63.45), as reported | 94.06% | COMPREHENSIVE_EVALUATION_REPORT section 8 |
| Wrong publications removed by context alone, and the consultant's count below schema-only SQL (corrected) | 109 − 78; 109 − 67 | 31; 42 | table above |
| Throughput gain from 4 to 8 in flight (E-P3-C, V1.2.1) | 1.2763 ÷ 0.9624 | 1.33× | COMPREHENSIVE_EVALUATION_REPORT section 10 |
| Mean wave time, 5 waves of 4 and 2 full waves of 8, against mean wall time of one consultation run alone | (122.96 + 166.69 + 158.29 + 163.41 + 199.10) ÷ 5 = 162.1 s; (212.82 + 269.56) ÷ 2 = 241.2 s; ÷ 122.2 s (E-P1 attempt 2, supported-20 mean) | 1.33× and 1.97× the single run; 1.49× between the two | wave table of section 10; E-P1 cost table. Closed waves wait for their slowest member, so a wave time bounds, and overstates, a typical member's time |
| Median and P95 model-call slowdown from 4 to 8 in flight (E-P3-C, V1.2.1) | 46.0 ÷ 40.412; 85.772 ÷ 65.320 | +14% (13.8%); +31% (31.3%) | unrounded latencies in `NUMBERS.json` (`ep3c.levels.C4/C8.call_latency_s`) |
| Verification and execution share of the governed total, multi-table plan, 211,318 delivered rows, largest tier (E-P2, V1.2.1) | 6.82 ÷ 12.124; 2.40 ÷ 12.124 | 56% (56.3%); 20% (19.8%) | medians of the five repetitions in `runs_10m.jsonl` (cell `J:all`, governed arm); the stage medians do not sum exactly to the total median |
| Fixed governed floor, filter plan, 1,000 delivered rows, largest tier (E-P2, V1.2.1) | 0.5796 s − 0.0538 s | about 0.53 s | medians of the five repetitions in `runs_10m.jsonl` (cell `F:1000`) |
| Median model-call latency growth, 1 to 8 in flight | 46.0 s ÷ 31.0 s | 1.48× | COMPREHENSIVE_EVALUATION_REPORT section 10 |

## Processing overhead and unsuccessful stops are different quantities

The token and second ratios above are **processing overhead**: means over all 308 runs of an arm, stopped or not, of how much model work and wall time a consultation takes. An **unsuccessful stop** is a **task failure**: a run that ended with nothing published where a dataset was expected. Neither is derived from the other. The [stop-cause note](STOP_CAUSES_QB_V130.md) groups the stops by the trigger recorded in each trace; that grouping does not attribute any part of the overhead to a control and does not decompose what governance costs. A stopped run's tokens and seconds are part of the overhead means, and the per-correct-outcome ratios divide the total of all runs by the arm's correct outcomes, so they include the work spent on runs that stopped.

## Rounded and unrounded inputs

- **Unrounded:** every token and second ratio of the 308-case run, the E-P2 stage shares and floor, the E-P3-C efficiencies and latency slowdowns.
- **From published two-decimal values:** the mean wave times (the wave table of the V1.2.1 report gives each wave to two decimals) and the 4-to-8 throughput gain (1.2763 ÷ 0.9624 = 1.326, from four-decimal rates). These are arithmetic on published values, not a recomputation from the raw records.
- **Where the report's rounded figures give a different result,** it is stated beside the unrounded one (the token ratio against schema-only SQL is 6.0× from the per-run records and 6.1× from the rounded means).

No ratio combines the two versions, and most divide two numbers measured in the same run or the same table. The exceptions are the rows that rest on the C = 1 baseline of E-P3-C (the two concurrency efficiencies, the mean-wave comparison and the 1-to-8 call-latency growth): they divide an E-P3-C measurement by one from the sequential E-P1 attempt 2 runs, the baseline the V1.2.1 report itself uses, run about an hour earlier and descriptive rather than a randomized control. The first three combine per-case means from one run of one version (v1.3.0); the fourth subtracts counts from the same run; the V1.2.1 rows (all but the first four) are V1.2.1 measurements and are never combined with the 308-case figures.

## Terms

The README and the articles use these terms. The five outcomes, publication coverage and the wrong share are defined above.

- **Correct outcome:** a correct dataset delivered, or a correct stop where nothing should be published. **Correct dataset delivery** counts only the first.
- **Unsuccessful stop:** a run that ended with nothing published where a dataset was expected. It is a task failure, not the same quantity as processing overhead.
- **Wrong publication:** a published dataset that differs from the reference (or any dataset where none should be published). **Clarification miss** (the README's "question missed"): a dataset equal to the reference published without the question the case required.
- **Publication coverage:** published datasets ÷ cases. **Wrong share of published:** wrong publications ÷ published datasets; descriptive only, because the arms publish different subsets.
- **First scored:** the pre-registered scoring. **Corrected:** after completing the 33 flows the scripted analyst had left unfinished (a harness correction, not a new held-out result).
- **Scripted analyst:** a script that answers questions and approves whatever the consultant plans. **Oracle:** an independent computation of the expected dataset.
- **E-P1:** the earlier paired evaluation of 24 consultations on V1.2.1. **Pooled reconciliation:** the database statement log matched to approved statements in aggregate, not per user.
- **Processing overhead:** the extra calls, tokens and seconds of a consultation, measured on every run (see the section above). **Recorded trigger:** where a stopped run's trace ended (see the [stop-cause note](STOP_CAUSES_QB_V130.md)).

## Limits

- The counts come from one run per case on one model; there is no variance estimate (see the evaluation report's limits).
- The sealed split is treated as used up, and the harness correction is a correction of the scripted analyst, not a new sealed result.
- Publication coverage depends on the scripted analyst's policy (approve everything the consultant plans). With a human who declines weak plans, coverage and the wrong share would both move; this was not measured.
