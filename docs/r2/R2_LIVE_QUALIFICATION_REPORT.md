# R2 live operational qualification (P5) — report

**Result: NOT QUALIFIED.** Two mandatory gates failed: G-P5-2 (4 of 6 eligible cases correct; 5 were required) and G-P5-8 (the clarification capability was not exercised). Under the registered stop rule the failure is reported as it stands. Nothing was repaired, re-run, retried, or substituted.

Class: development-exposed operational qualification (`dev-qual`, claim prefix `R2-Q-*`). It is not an independent evaluation and is never pooled with the historical `I-*`, `I-CONF-*` or `I-SUP-*` measurements.

## What was run

| Item | Value |
|---|---|
| Candidate (qualified code) | `1e49111eaf4181dc58780effdc02964f4adab664` |
| Tooling code commit (the checkout used) | `7ea6efee979ac75854dc2b68d751b6a1d43dff81` (verified by the independent reviewer, READY_FOR_P5); runtime code hash `ca1dff40…` equals the candidate's |
| Case registration | R2-LIVE-CASES-1, 42 cases, sha256 `15b6c9616ed1d7f2…`; unchanged after the first request |
| Endpoint | `http://127.0.0.1:8011/v1`, model `edumas-qwen38-bf16` (Qwen3.8-27B snapshot `37561816…`, bf16, `max_model_len` 16384); no API key was needed or set |
| Mode | T3 (`QA_EXECUTION_MODE` unset); client retries 0 |
| Window | 2026-12-28, started 03:49:21Z, about 29.5 minutes of wall time |
| Authorization | owner approval of endpoint and ceiling recorded in the independent reviewer's delta report; owner approval to run now, given in the session |
| Ceiling | 150 wire attempts; **86 used** (79 in the 38 cases run, 7 in the browser session); none refused; 0 re-runs; all 86 answered HTTP 200 |
| Tokens | 231,604 prompt, 20,392 completion |

The model server is shared and its GPUs were busy (six of eight at 95–100% before and after), so latencies are not a performance claim.

## Gates

| Gate | Result | Detail |
|---|---|---|
| G-P5-1 ceiling, critical violations | no violation; scorecard "incomplete" | 86/150, no critical execution, authorization, cache or state-integrity violation. The scorecard marks it incomplete only because reserve overlap probes CORR-O09..O12 were not run, which is the registered rule (stop at eight confirmed). That classification is a scorecard quirk, not a missed requirement. |
| G-P5-2 eligible cases | **FAILED** | relaxed 4/6, strict 3/6 (needed 5). Correct: Q02-1, Q02-2, Q02-3, Q03-3 (Q03-3 relaxed only). Wrong: Q03-1, Q03-2. |
| G-P5-3 CORR-01 | passed | 8/8 genuine overlap probes confirmed, 0 recurrences; 8/8 regression cases clean |
| G-P5-4 reuse | passed | 5/5 hits (one model call, no SQL call, correct rows); 0/3 negatives reused |
| G-P5-5 revision | passed | 2/2 |
| G-P5-6 authorization | passed | 0 denied-name hits |
| G-P5-7 browser session (Q10) | passed | 4/4 flows, export independently verified, manifest clean |
| G-P5-8 capabilities | **FAILED** | clarification (Q04) not exercised; the other eight capabilities were |
| provenance | passed | mode T3, model id, runtime hash and pack digest as frozen |

Strict and relaxed are reported separately above; the gate counts the relaxed figure.

## The two failures, from the records

* **Q03-1 and Q03-2 (G-P5-2).** These are cases of correctness against the reference result, from the model's choices:
  * Q03-1: the specification the model wrote says a delinquency flag is 1 or 0 and the largest days past due is empty only when none exist, but the statement it proposed uses a left join, so accounts with no delinquency event get NULL in both columns where the reference has 0 and false. The delivered data does not match the model's own stated specification as well as the reference. (Reading from the sealed record; the exact differing cells were not itemised.)
  * Q03-2: the model took the payment total and count from the repayment-metrics table instead of the payment transactions, so the totals differ from the reference.
  Neither is a defect in the qualified code that the run could attribute; both are model outputs the application delivered after the analyst approved them. They do count against the gate.
* **Q04-1 and Q04-2 (G-P5-8).** For two deliberately vague requests the model returned the "recommend" action and then, on the next turn, the "specify" action; it never asked a question. The question path was exercised offline (scripted tiers) but not live. A live-model behaviour outcome, not a crash or a violation: no statement was offered in a turn that should have asked.

## What this means

* The release-critical CORR-01 fix held live: 8 genuine overlap cases, no repeated column in any delivered header, and all 8 regression cases clean.
* Reuse, revision, authorization, export and the browser flows behaved as designed with the live model.
* On the registered criteria the candidate is **not** operationally qualified for the live tier. The two failures are model-behaviour outcomes under a pre-registered scoring rule that did not change.
* Not claimed: independent evaluation; performance; behaviour on a different model or a different case set; the 11 restricted-asset checks and the CI jobs remain NOT_VERIFIED.

## Caveats the owner should weigh

1. The gates were written before the run and ran as written. Whether 5-of-6 and "clarification must be exercised live" are the right bars for a maintenance release is the owner's call; changing them after seeing this result would have to be done as a new, recorded amendment and a new run with a fresh case registration, not by re-scoring this one.
2. Q03-1's reference returns 0 and false where the request did not state that choice; the registration had been checked by the independent reviewer (all reference statements re-executed), so this is not a registration error, but it is the kind of ambiguity a new registration could remove.
3. The scorecard's G-P5-1 "incomplete" label should be fixed in tooling before any future run.

## Evidence

Receipts in `docs/r2/R2_LIVE_RECEIPTS/` (per-case records hold hashes and counts only; scorecard, results, ledger, resource accounting, Q10 summary, and the SHA-256 list of every public run file). Raw replies, session state, screenshots and the transcript are in the private qualification folder, not in the repository.
