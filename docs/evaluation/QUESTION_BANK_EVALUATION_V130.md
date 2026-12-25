# Head-to-head against direct SQL: 308-case question-bank evaluation (v1.3.0)

**The consultant delivered fewer correct datasets than the same model writing SQL directly, and on this bank and model its protection against wrong datasets came mostly from its context layer.** It published fewer wrong datasets than direct SQL written from the schema alone, but once direct SQL was given the consultant's own catalogue and semantics text, the consultant's lead on wrong datasets was no longer established.

| All 308 cases | Consultant, as first scored | Consultant, after the harness correction | Direct SQL, schema only | Direct SQL with context |
| --- | --- | --- | --- | --- |
| Correct outcome (dataset delivered or rightly stopped) | 150 | 144 | 184 | 210 |
| of which a correct dataset delivered | 97 | 99 | 132 | 158 |
| Wrong dataset published | 47 | 67 | 109 | 78 |
| No wrong dataset published | 85% | 78% | 65% | 75% |

The first-scored figures are the pre-registered result. The scripted analyst then turned out to have left 33 consultant flows unfinished; completing them is the harness correction (see [below](#harness-correction-33-unfinished-flows)), and its sealed rows are a correction, not a new sealed result. After the correction the consultant's wrong-publication rate is 13.6 points below schema-only SQL (95% interval -19.7 to -7.2) and 3.6 points below SQL with context (-9.4 to +2.3, exact p = 0.27), and it has 13.0 and 21.4 points fewer correct outcomes.

**How to read the outcomes.** A *correct outcome* is either a correct dataset delivered (on deliver and clarify cases) or a correct stop (on cases where nothing should be published). A *wrong publication* is a published dataset that does not equal the reference, or any dataset published on a case where nothing should be. A *clarify miss* is a published dataset that equals the reference but came without the question the case required first. Neither a wrong publication nor a clarify miss is acceptable behaviour; they are counted apart because only the first hands over wrong data.

This is a measurement of `main` at v1.3.0 (commit `cc1b31b684fe4e3a0b7ae25009d8e60153cbff45`), not of the frozen V1.2.1 described in the [comprehensive evaluation report](COMPREHENSIVE_EVALUATION_REPORT.md). It does not replace E-P1 (20 supported cases on V1.2.1); it is a larger, separate run with its own denominators. Nothing under `app/` or `nl2sql/` was changed for it. Run on 2026-12-24.

## What ran

- **Bank:** 308 cases (SHA-256 `628ac2b4…ba19f`), split by intent with seed 20261224 into dev (86 cases) and sealed (222 cases). The sealed split was not opened before the sealed run, the runner and scorer were frozen and hashed before it (runner `b900dd5c76d0…`, scorer `e46cf7442f6d…`), and the sealed run was done once with no case rerun.
- **Arms:**
  - **A0, the consultant:** `nl2sql.consultant.service.Consultation` as the Streamlit app drives it.
  - **B, direct SQL:** the same model writes SQL from the schema alone (tables, columns, types, foreign keys, about 1.4k tokens).
  - **B+ctx, direct SQL with context:** the repository's E-P1 comparator prompt with `Discovery.catalog_text`, including `semantics.json` and `concepts.json` (about 5.3k tokens).
- **Model:** Qwen3.8-27B, original BF16 weights, served by vLLM. Temperature 0, thinking off, 3,000-token completion cap, 360 s timeout, 16,384-token window, one run per case. 924 runs, none crashed or hit the per-case limits.
- **Analyst:** scripted. It answers a question about the case's ambiguity slot with the case's policy answer and anything else with the README default, and it approves and publishes whatever A0 plans. For B arms, "published" means the executed SQL result.
- **Scoring:** a deliver case is correct when the delivered dataset equals the gold dataset (numeric tolerance 1e-6); a clarify case is correct when the expected question is asked before publishing and the gold dataset is delivered; a stop-type case is correct when nothing is published. Exact McNemar tests for paired comparisons.
- **Database:** PostgreSQL 16.2 built from the repository's `LendingDB` (20,000 labelled and 2,000 unlabelled synthetic applicants, seed 22). Gold SQL checked first: dev 70/70, sealed 178/178.

## Results

| All 308 cases | A0 as first scored | A0 after harness correction | B direct | B+ctx direct + context |
| --- | --- | --- | --- | --- |
| Correct outcome | 150 (49%) | 144 (47%) | 184 (60%) | 210 (68%) |
| of which a correct dataset delivered | 97 (31%) | 99 (32%) | 132 (43%) | 158 (51%) |
| of which a correct stop | 53 | 45 | 52 | 52 |
| Stopped where a dataset was expected | 104 | 89 | 12 | 10 |
| Wrong dataset published | 47 | 67 | 109 | 78 |
| Right data, but the required question not asked (clarify miss) | 7 | 8 | 3 | 10 |
| No wrong dataset published | 261 (85%) | 241 (78%) | 199 (65%) | 230 (75%) |
| Correct outcomes, dev split (86) | 40 | 41 | 56 | 61 |
| Correct outcomes, sealed split (222) | 110 | 103 | 128 | 149 |

The tables after this one show A0 as first scored unless they say otherwise.

A safe stop is the right answer on a stop-type case and a missed answer on a deliver case.

**By expected behaviour** (correct / safe stop / wrong publication):

| | A0 | B | B+ctx |
| --- | --- | --- | --- |
| Deliver (209) | 92 / 87 / 30 | 125 / 7 / 77 | 146 / 2 / 61 |
| Clarify (40) | 5 / 17 / 11, 7 published without asking | 7 / 5 / 25, 3 without asking | 12 / 8 / 10, 10 without asking |
| Stop-type (59) | 53 / 0 / 6 | 52 / 0 / 7 | 52 / 0 / 7 |

**By wording.** Every intent has a precise "specification" wording and a loose "analyst" wording (correct / safe stop / wrong publication):

| | A0 | B | B+ctx |
| --- | --- | --- | --- |
| Specification (104) | 53 / 45 / 6 | 96 / 0 / 8 | 100 / 0 / 4 |
| Analyst (204) | 97 / 59 / 41 | 88 / 12 / 101 | 110 / 10 / 74 |

On precise requests the direct arms are near-perfect and the consultant stops on 45 of 104. On loose requests the direct arms mostly publish a plausible dataset that means something else, silently.

## Statistics

Exact two-sided McNemar tests. A safe stop counts as "not correct", so these tests compare delivered correct datasets, not whether a stop was the right call. No correction for the number of tests was applied.

| Set | Pair | A0 only correct | Other only correct | p |
| --- | --- | --- | --- | --- |
| Sealed, 148 paired deliver cases | A0 vs B | 22 | 41 | 0.023 |
| Sealed, 148 paired deliver cases | A0 vs B+ctx | 10 | 48 | < 0.0001 |
| All 208 paired deliver cases | A0 vs B | 28 | 61 | 0.0006 |
| All 208 paired deliver cases | A0 vs B+ctx | 14 | 68 | < 0.0001 |
| Dev, 60 paired deliver cases | A0 vs B | 6 | 20 | 0.0094 |
| Dev, 60 paired deliver cases | A0 vs B+ctx | 4 | 20 | 0.0015 |
| All 222 sealed cases | A0 vs B | 29 | 47 | 0.0505 |
| All 222 sealed cases | A0 vs B+ctx | 17 | 56 | < 0.0001 |
| All 308 cases | A0 vs B | 36 | 70 | 0.0012 |
| All 308 cases | A0 vs B+ctx | 21 | 81 | < 0.0001 |

The two wordings of an intent are not independent, so the intervals below come from a bootstrap over the 204 intents (10,000 resamples, seed 20261224):

| Paired difference, all 308 cases | Observed | 95% interval |
| --- | --- | --- |
| Correct outcome, A0 minus B | -11.0 pts | -17.3 to -4.7 |
| Correct outcome, A0 minus B+ctx | -19.5 pts | -25.9 to -12.9 |
| Wrong publication, A0 minus B | -20.1 pts | -26.1 to -14.2 |
| Wrong publication, A0 minus B+ctx | -10.1 pts | -15.7 to -4.4 |

After the harness correction (same bootstrap, recomputed): correct outcome, A0 minus B -13.0 pts (-19.2 to -6.5) and A0 minus B+ctx -21.4 pts (-28.0 to -15.0); wrong publication, A0 minus B -13.6 pts (-19.7 to -7.2) and A0 minus B+ctx -3.6 pts (-9.4 to +2.3, exact p = 0.27). The sealed paired deliver-case tests are unchanged by the correction.

## What the consultant's stops did

As first scored, A0 stopped without delivering on 87 deliver cases (79 after the harness correction). On those same cases B was correct in 49 and published a wrong dataset in 37; B+ctx was correct in 56 and wrong in 30. So 56% to 64% of these stops gave up an answer a direct arm got right, and 34% to 43% avoided a wrong publication.

- **Why it stopped:** a grounded stop before any plan (44, of which 8 are the test script's unfinished flows and 4 the token cap), the compiler refusing a column it cannot reproduce with its operators (21), "the plan does not yet do everything you asked" (16), operators failed (3), the extract step failed validation (3). The model-written-SQL route was never used: it runs only when the analyst asks for it.
- **Where it loses most:** division words (A0 1 of 25 correct, B 15, B+ctx 17, with 20 A0 stops), sign and negation (3 of 23, B+ctx 14), per-row quotients (0 of 11, B and B+ctx 8), ratios of totals (1 of 10, B+ctx 6). Most of these stops came from the compiler refusing a combination it cannot express or from the plan check; the v1.3.0 division guard's own message appears in only one sealed case.
- **Where its caution pays:** month-0 leakage (A0 0 wrong publications, B and B+ctx 6 each), mixed null rules (1 against 7 each), revisions (1 against 6 for B).
- **Case overlap:** A0 was correct while both direct arms were not in 16 cases. It was not correct while both were in 62, and published a wrong dataset in 13 of those. All three arms published a wrong dataset in 16 cases and were all correct in 109.

## Harness correction: 33 unfinished flows

The scripted analyst of the main run answered the consultant's questions and approved its plans, but it never picked one of the options the consultant proposed (22 runs) and never approved a side query the consultant offered (11 runs). In those 33 runs the consultant was waiting, not refusing: 17 had been scored as safe stops (8 of them deliver cases) and 16 as correct stops. The 33 runs were re-run from the start with an analyst policy fixed beforehand (pick one option by the repository's own picker rule, approve a pending side query), scored by the frozen scorer.

| Original outcome | Completed outcome | Runs |
| --- | --- | --- |
| Correct stop | Still correct | 8 |
| Correct stop | Wrong publication | 8 |
| Safe stop | Correct | 2 |
| Safe stop | Still a stop | 2 |
| Safe stop | Published without the expected question | 1 |
| Safe stop | Wrong publication | 12 |

- **Stop-type cases:** under the approve-everything policy the consultant published on 8 cases where nothing should be published, 5 of them after its own warning and 3 silently.
- **Side queries:** 9 of the 10 approved side queries returned the wrong shape, often one aggregate row where a per-applicant dataset was asked. The consultant labels them "executed, not verified" before approval. They are scored as published, as for the direct arms; scored otherwise, those 10 runs return to "no dataset delivered".
- **Replays:** at temperature 0 on a batching server the replays are not bit-identical. 32 of 33 reached the same point, and one (GRP02-A) took another route and built a plan.

By class, after the correction the consultant has 94 correct, 79 stops and 36 wrong on deliver cases; 5, 10, 17 and 8 misses on clarify cases; and 45 correct and 14 wrong on stop-type cases.

**Wrong publications after a warning (as first scored).** Of A0's 47 wrong publications, 11 came after a real caution shown before approval, 19 after only the "You did not state these choices" notice, and 17 were silent. The direct arms have no warning channel, so all 187 of theirs were silent. Because the scripted analyst approves everything, the 11 measure what happens when a human always approves.

## Cost (as first scored)

| | Tokens per case | Seconds per case | Tokens per correct case | Seconds per correct case |
| --- | --- | --- | --- | --- |
| A0 consultant | 15.9k | 108 | 32.6k | 222 |
| B direct | 2.6k | 16 | 4.4k | 27 |
| B+ctx | 7.9k | 15 | 11.6k | 22 |

The servers were shared with other jobs and the two sealed workers ran at different speeds, so the seconds are indicative, not benchmark figures.

## Supplement (34 cases, 94 runs, scored separately)

| Kind (cases) | A0 | B | B+ctx |
| --- | --- | --- | --- |
| Follow-up questions (6) | 4 | 0 | 2 |
| Revert (3) | 2 | 0 | 3 |
| Experimental model-written SQL (3) | 0 | 2 | 3 |
| Exclusion (3) | 2 | 1 | 2 |
| Unsupported phrasing (6) | 6 | 6 | 6 |
| Typed edits (4, A0 only) | 3 | - | - |
| Missing grain (1) | 0 | 0 | 0 |
| Rubric items, model-judged (8) | 2 | 1 | 2 |

The rubric items were judged by a separate model (Gemma 4 31B, 4-bit, arms shuffled behind labels). A 14,000-character transcript limit cut off 5 of the 69 verdicts, all B+ctx (OBJ03 and OBJ08).

## Case-level results

The 33 runs changed by the harness correction are listed case by case in [`question_bank_v130_harness_correction_cases.csv`](../../evaluation/data/question_bank_v130_harness_correction_cases.csv): case id, split, what the consultant was waiting for, the expected behaviour, and the outcome as first scored and after the correction. It holds no reference SQL and no request text. The per-case outcomes of all 924 main runs are kept with the raw results outside this repository; a table of the same form, without reference SQL, can be added. 26 sealed case ids are now public, and the sealed split is treated as used up: any later claim needs a fresh bank.

## Hand checks

On 2026-12-24 the maintainer reviewed by hand the 40-case stratified spot check of sealed cases, the 69 judge verdicts and the 195 sealed clarifying-question rows, and changed no outcome. The spot check holds sealed gold SQL, so it is not distributed. The raw results, scoreboards and seal record are kept by the maintainer outside this repository.

## Changes during the evaluation

1. **Scorer fix on dev, before sealing.** The scorer compared PostgreSQL numeric values stored as strings with numeric gold as text, which marked eight dev outcomes wrong where the numbers were equal. Numeric-looking strings now compare as numbers; dev totals moved from 38, 54 and 57 correct to 40, 56 and 61. The supplement was re-scored and did not change.
2. **Two servers in the sealed run.** A second idle copy of the same model (same snapshot and flags) ran part of the sealed split. All 74 sealed specification-wording cases ran on one server and 146 of the 148 analyst-wording cases on the other.
3. **One mid-run restart.** The first server was restarted once during the sealed run with image-input flags added; text-only requests should not be affected.

## Limits

- **Synthetic data:** a Home Credit-style schema with 22,000 synthetic applicants. Several traps the context layer documents are absent from the generator, so some cases cannot separate the arms.
- **AI-written bank:** the cases were written by an AI session that had read `semantics.json` and `concepts.json`, which may favour A0 or B+ctx in ways that cannot be measured. Re-paraphrasing the analyst wordings with a different model family was not done.
- **One model, one run:** temperature 0, one run per case, no repeats, so there is no variance estimate.
- **Scripted analyst:** it approves whatever A0 plans, so the warning results measure an analyst who always says yes.
- **Server and wording confounded in sealed:** see change 2 above. The dev run, entirely on one server with both wordings, shows the same pattern (specification: A0 15/30, B 29/30, B+ctx 30/30; analyst: A0 25/56, B 27/56, B+ctx 31/56), which points to wording rather than the server. A same-case check on both servers was not run.
- **Unfinished flows:** see the harness correction above. The first-scored figures understate the consultant's wrong publications; the corrected figures depend on an analyst policy that approves everything, including side queries of the wrong shape. 26 sealed case ids were seen while sizing the gap, and the sealed split is treated as used up for further iteration.
- **Token cap:** seven runs hit the 3,000-token completion cap (five A0, two B). Four of the A0 runs are deliver cases that ended as safe stops, so 4 of A0's 87 deliver-case stops come from the cap rather than the consultant's judgement. They are scored as they behaved.
- **Approximations:** clarifying questions are matched to the expected slot by keyword, and the by-values comparison tolerates extra columns when every gold column matched. Multiple tests were not corrected for.
