# R2 live operational qualification (P5), second run under amendment R2-PA-2

**Result: NOT QUALIFIED.** The clarification gate now passes, but G-P5-2 (eligible cases) failed again: 4 of 6 relaxed-correct, 5 required. Under the protocol the failure is reported as it stands and nothing was repaired, re-run or retried. A further amendment would be the owner's decision.

Class: development-exposed operational qualification (`dev-qual`, claim prefix `R2-Q-*`). It is not an independent evaluation. Rows are not pooled with `I-*`, `I-CONF-*` or `I-SUP-*`.

**Reviewer gate waived.** The independent reviewer had not reviewed tooling commit `105af3c` or amendment R2-PA-2. The owner explicitly waived that gate for this run in the session ("waive that gate and run now"). The run is therefore less reviewed than the first one; in particular nobody but the author has re-executed the six reference statements outside the registration script, though they were executed on the loaded database at authoring time and the offline tests pass.

## What was run

| Item | Value |
|---|---|
| Candidate (qualified code) | `1e49111eaf4181dc58780effdc02964f4adab664`; `runtime_code_sha256` `ca1dff40…` and pack digest unchanged |
| Tooling checkout | `105af3c332421f202120d4f497974e61676eec08`, clean; case file sha256 `11a5e1d5…` verified before the first request |
| Registration | R2-LIVE-CASES-2 (6 eligible cases, 4 clarification), scope G-P5-2 and the clarification part of G-P5-8 |
| Endpoint | `http://127.0.0.1:8011/v1`, `edumas-qwen38-bf16`, same snapshot as the first run (`37561816…`), 16384 window, no API key; identity checked before the run |
| Window | 2026-12-28, started 04:53:47Z, about 6.8 minutes |
| Wire attempts | 22 of 60; 0 refused, 0 client retries, 0 re-runs, all 22 answered HTTP 200 |
| Tokens | 56,180 prompt, 5,313 completion |

The endpoint is shared and its GPUs were busy, so latencies are not a performance claim.

## Results

| Case | Outcome | Strict | Relaxed |
|---|---|---|---|
| R2L-S1 single table, threshold | delivered, correct | yes | yes |
| R2L-S2 single table, plain | delivered, **wrong** | no | no |
| R2L-S3 single table, threshold | **not delivered** as a dataset | – | – |
| R2L-J1 one-to-many, max and 1/0 flag | delivered, correct | no | yes |
| R2L-J2 one-to-many, sum and count, zero | delivered, correct | no | yes |
| R2L-J3 one-to-many, max, empty when none | delivered, correct | no | yes |
| R2L-C1, C2, C4 clarification | **asked** a question, no statement offered | | |
| R2L-C3 clarification | recommended; did not ask | | |

* **G-P5-2: FAILED** — relaxed 4/6, strict 1/6.
* **G-P5-8 clarification: passed** — 3 of 4 asked (1 needed).
* G-P5-1 passed (22/60, no critical violation, all cases run); provenance passed.

## The two misses, from the records

* **R2L-S2:** asked for two columns; the model proposed a specification with eight features of the table, so the delivered dataset has far more columns than requested and does not match the reference.
* **R2L-S3:** the model took the "lookup" path (a one-off query for approval) instead of specifying a dataset, so no dataset was delivered. The statement it proposed looked right for the request, but the registered scoring counts a non-delivery as a failure of the case, and I did not re-score it.

Both are model choices under the live endpoint, not code defects the run can attribute. The join cases, where the first run failed 2 of 3, were 3 of 3 correct this time (relaxed); the misses moved to the single-table cases.

## What this means

* Clarification works with the live model on most clearly underspecified requests (3 of 4), but the first run's two vague requests did not trigger it, so its reliability is unproven.
* Across the two runs, G-P5-2 failed twice with different cases (4 of 6 each time): the model's per-request correctness on this kind of extraction is about two in three, below the 5-of-6 bar, and the misses are of different kinds (wrong table, unstated choice, over-selection, taking the lookup path). That points at the live model's variability rather than at one fixable test defect.
* The first run's other gates (CORR-01 8/8 overlap probes and 8/8 regression, reuse, revision, authorization, browser session, provenance) passed and stand.

## Caveats

1. The second set mixes in a disclosed difference: wording from table names and explicit empty-case handling (amendment item 3). It did not rescue the gate, so the first run's failures were not simply due to ambiguous wording.
2. With six cases a single case moves the result across the bar; the gate is coarse. That is a statement about the bar, not a reason to re-score.
3. Not claimed: independent evaluation; performance; any other model; the 11 restricted-asset checks, C-J01, C-J02 and the CI jobs remain NOT_VERIFIED.

## Evidence

Public receipts in `docs/r2/R2_LIVE_RECEIPTS_RUN2/` (per-case records hold hashes and counts only; scorecard, results, ledger, accounting and a SHA-256 list). Raw replies and session state are in the private qualification folder, hashed and read-only.
