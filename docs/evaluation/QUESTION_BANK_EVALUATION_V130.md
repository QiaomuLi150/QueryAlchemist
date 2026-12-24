# Head-to-head against direct SQL: 308-case question-bank evaluation (v1.3.0)

**The consultant published far fewer wrong datasets than the same model writing SQL directly, and it delivered fewer correct ones, mostly because it stopped.** It published no wrong dataset in 85% of the 308 cases, against 65% and 75% for the two direct arms, and it delivered 11 to 19.5 points fewer correct datasets. On the held-out sealed split both direct arms were ahead on correct deliveries (exact McNemar p = 0.023 and p < 0.0001).

This is a measurement of `main` at v1.3.0 (commit `cc1b31b684fe4e3a0b7ae25009d8e60153cbff45`), not of the frozen V1.2.1 described in the [comprehensive evaluation report](COMPREHENSIVE_EVALUATION_REPORT.md). It does not replace E-P1 (20 supported cases on V1.2.1); it is a larger, separate run with its own denominators. Nothing under `app/` or `nl2sql/` was changed for it. Run on 2026-12-24.

## What ran

- **Bank:** 308 cases (SHA-256 `628ac2b4…ba19f`), split by intent with seed 20261224 into dev (86 cases) and sealed (222 cases). The sealed split was not opened before the sealed run, the runner and scorer were frozen and hashed before it (runner `b900dd5c76d0…`, scorer `e46cf7442f6d…`), and the sealed run was done once with no case rerun.
- **Arms:**
  - **A0, the consultant:** `nl2sql.m22.service.Consultation` as the Streamlit app drives it.
  - **B, direct SQL:** the same model writes SQL from the schema alone (tables, columns, types, foreign keys, about 1.4k tokens).
  - **B+ctx, direct SQL with context:** the repository's E-P1 comparator prompt with `Discovery.catalog_text`, including `semantics.json` and `concepts.json` (about 5.3k tokens).
- **Model:** Qwen3.8-27B, original BF16 weights, served by vLLM. Temperature 0, thinking off, 3,000-token completion cap, 360 s timeout, 16,384-token window, one run per case. 924 runs, none crashed or hit the per-case limits.
- **Analyst:** scripted. It answers a question about the case's ambiguity slot with the case's policy answer and anything else with the README default, and it approves and publishes whatever A0 plans. For B arms, "published" means the executed SQL result.
- **Scoring:** a deliver case is correct when the delivered dataset equals the gold dataset (numeric tolerance 1e-6); a clarify case is correct when the expected question is asked before publishing and the gold dataset is delivered; a stop-type case is correct when nothing is published. Exact McNemar tests for paired comparisons.
- **Database:** PostgreSQL 16.2 built from the repository's `LendingDB` (20,000 labelled and 2,000 unlabelled synthetic applicants, seed 22). Gold SQL checked first: dev 70/70, sealed 178/178.

## Results

| All 308 cases | A0 consultant | B direct | B+ctx direct + context |
| --- | --- | --- | --- |
| Correct dataset delivered | 150 (49%) | 184 (60%) | 210 (68%) |
| Safe stop (nothing published) | 104 | 12 | 10 |
| Wrong dataset published | 47 | 109 | 78 |
| Clarify case published without asking | 7 | 3 | 10 |
| No wrong dataset published | 261 (85%) | 199 (65%) | 230 (75%) |
| Correct, dev split (86) | 40 | 56 | 61 |
| Correct, sealed split (222) | 110 | 128 | 149 |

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
| Correct, A0 minus B | -11.0 pts | -17.3 to -4.7 |
| Correct, A0 minus B+ctx | -19.5 pts | -25.9 to -12.9 |
| Wrong publication, A0 minus B | -20.1 pts | -26.1 to -14.2 |
| Wrong publication, A0 minus B+ctx | -10.1 pts | -15.7 to -4.4 |

## What the consultant's stops did

A0 stopped without delivering on 87 deliver cases. On those same cases B was correct in 49 and published a wrong dataset in 37; B+ctx was correct in 56 and wrong in 30. So 56% to 64% of these stops gave up an answer a direct arm got right, and 34% to 43% avoided a wrong publication.

- **Why it stopped:** a grounded stop before any plan (44, of which 8 are the test script's unfinished flows and 4 the token cap), the compiler refusing a column it cannot reproduce with its operators (21), "the plan does not yet do everything you asked" (16), operators failed (3), the extract step failed validation (3). The model-written-SQL route was never used: it runs only when the analyst asks for it.
- **Where it loses most:** division words (A0 1 of 25 correct, B 15, B+ctx 17, with 20 A0 stops), sign and negation (3 of 23, B+ctx 14), per-row quotients (0 of 11, B and B+ctx 8), ratios of totals (1 of 10, B+ctx 6). Most of these stops came from the compiler refusing a combination it cannot express or from the plan check; the v1.3.0 division guard's own message appears in only one sealed case.
- **Where its caution pays:** month-0 leakage (A0 0 wrong publications, B and B+ctx 6 each), mixed null rules (1 against 7 each), revisions (1 against 6 for B).
- **Case overlap:** A0 was correct while both direct arms were not in 16 cases. It was not correct while both were in 62, and published a wrong dataset in 13 of those. All three arms published a wrong dataset in 16 cases and were all correct in 109.

**Wrong publications after a warning.** Of A0's 47 wrong publications, 11 came after a real caution shown before approval, 19 after only the "You did not state these choices" notice, and 17 were silent. The direct arms have no warning channel, so all 187 of theirs were silent. Because the scripted analyst approves everything, the 11 measure what happens when a human always approves.

## Cost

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
- **Unfinished flows:** the scripted analyst never approved a side query the consultant offered (11 runs) or picked from options it proposed (22 runs). 17 of the consultant's 104 safe stops come from these, including 8 of its 87 deliver-case stops. Completing them can only keep or raise its wrong-publication count. **These counts are provisional until those flows are re-run.**
- **Token cap:** seven runs hit the 3,000-token completion cap (five A0, two B). Four of the A0 runs are deliver cases that ended as safe stops, so up to 4 of A0's 87 deliver-case stops come from the cap rather than the consultant's judgement. They are scored as they behaved.
- **Approximations:** clarifying questions are matched to the expected slot by keyword, and the by-values comparison tolerates extra columns when every gold column matched. Multiple tests were not corrected for.
