# R2 live operational qualification (P5), third run under amendment R2-PA-3 — final reading

**Result: operationally qualified under amendment R2-PA-3, for the maintenance changes. Extraction accuracy is reported at 16 of 20 (80%; 95% interval 58.4% to 91.9%). The original G-P5-2 gate failed twice (4 of 6, 4 of 6) and that is not cancelled.**

Class: development-exposed operational qualification (`dev-qual`, claim prefix `R2-Q-*`), not an independent evaluation, never pooled with `I-*`, `I-CONF-*` or `I-SUP-*`.

**Two reviewer gates were waived.** The independent reviewer reviewed the first run's tooling and protocol only. Amendments R2-PA-2 and R2-PA-3, and the second and third runs, were not reviewed by them; the owner explicitly waived that gate for each run. A reviewer should look at both amendments, in particular the reclassification of G-P5-2, before any release text relies on this verdict.

## What was run

| Item | Value |
|---|---|
| Candidate (qualified code) | `1e49111eaf4181dc58780effdc02964f4adab664`; `runtime_code_sha256` `ca1dff40…`, pack digest unchanged |
| Tooling checkout | `3c919bdc77b1a408edba4ee463535b165da3a8ea`, clean; case file sha256 `5a7050d6…` verified before the first request |
| Registration | R2-LIVE-CASES-3: 20 fresh eligible requests (10 single-table, 10 one-to-many), G-P5-2 reported, ceiling 80 |
| Endpoint | `http://127.0.0.1:8011/v1`, `edumas-qwen38-bf16`, same snapshot as the earlier runs, 16384 window, no API key |
| Window | 2026-12-28, started 05:15:55Z, about 13 minutes |
| Wire attempts | 42 of 80; 0 refused, 0 client retries, 0 re-runs; all 42 answered HTTP 200 |
| Tokens | 112,341 prompt, 10,318 completion |

The endpoint is shared and its GPUs were busy, so latencies are not a performance claim.

## Results

* **G-P5-1 passed:** within the ceiling, no critical violation, all 20 cases run. **Provenance passed.**
* **G-P5-2 reported:** 16 of 20 relaxed-correct (80%, interval 58.4% to 91.9%), 9 of 20 strict. This equals the stated 80% target at the point estimate only; the interval reaches well below it.
* The 4 misses: **3 not delivered as a dataset** (R3L-S3, S6, S9: the model took the one-off lookup path) and **1 delivered wrong** (R3L-J9: right shape and columns, values differ from the reference; not itemised).
* Join requests: 9 of 10 correct. Single-table requests: 7 of 10, the three misses being the lookup path.

## One finding worth acting on

All three single-table misses are requests worded "List the … whose … is at least N". The second run's one lookup-path miss (R2L-S3) had the same wording; the only such request that was delivered as a dataset was the first run's Q02-3. So 4 of the 5 requests in this phrasing were answered as lookups. The other 22 requests in the two later registrations (not worded this way) were all delivered as datasets, and 20 of 22 were correct. I did not re-score anything: the registered scoring counts a lookup answered in place of a dataset as incorrect. The practical reading is that "List …" invites the lookup path, which is a product behaviour to document, and that the reported 80% is for requests of this mixed wording.

## Across the three live runs (descriptive; different wording per registration)

| Run | Registration | Eligible correct (relaxed) | Other |
|---|---|---|---|
| 1 | R2-LIVE-CASES-1 | 4 of 6 | CORR-01 8/8 and 8/8, reuse, revision, authorization, browser session passed; clarification not exercised |
| 2 | R2-LIVE-CASES-2 | 4 of 6 | clarification 3 of 4 asked |
| 3 | R2-LIVE-CASES-3 | 16 of 20 | reported measurement |

Pooled, 24 of 32 (75%, interval 57.9% to 86.7%). Wire attempts across the three runs: 150, tokens 400,125 prompt and 36,023 completion.

## What this does and does not say

* The maintenance changes work live with the real model: the CORR-01 fix held (no repeated key column in any delivered header across 16 CORR-01 cases), reuse, revision and state invalidation, authorization, export and the browser flows behaved as designed, provenance is accurate, and the resource accounting is complete.
* The system answers about four in five of these requests correctly end to end, with a wide interval and a known weak spot (the lookup path for "List …"). It did not meet the original 5-of-6 bar twice, and met the amended 80% report target only at the point estimate.
* Not claimed: independent evaluation; performance; any other model or wording; the 11 restricted-asset checks, C-J01, C-J02 and the CI jobs remain NOT_VERIFIED.

## Release implication

The handoff and the assembly plan treat this as a conditional qualification. The release text must state the measured rate and interval, that the original gate failed twice, that G-P5-2 was reclassified after seeing results, that two runs and two amendments were not reviewed by the independent reviewer, and the "List …" finding.

## Evidence

Public receipts in `docs/r2/R2_LIVE_RECEIPTS_RUN3/` (hashes and counts only, plus a SHA-256 list). Raw replies and session state are in the private qualification folder, hashed and read-only. Final accounting: `R2_FINAL_RESOURCE_ACCOUNTING_RUN3.json`; final matrix: `R2_FINAL_ACCEPTANCE_MATRIX_RUN3.json`.
