# R2 release-candidate hand-off after the live qualification attempt

**Status: the candidate is NOT live-qualified after two live runs. Do not assemble or publish v2.0.1 from these results.** (Update: a second run under amendment R2-PA-2, with the reviewer gate waived by the owner, passed the clarification gate but failed G-P5-2 again, 4 of 6; see `R2_LIVE_QUALIFICATION_REPORT_RUN2.md`. The options at the end are updated below.) Nothing has been pushed, merged, tagged or released. Everything is local.

## Identities (unchanged)

* Base main `5fd97bbd222ba05d70118902711a68f305c59881`; qualified runtime `8c01879…`; tag `v2.0.0` untouched; pack digest `15a41e58…` unchanged.
* R1 correction `5228cfa…` (accepted by the independent reviewer) is an ancestor of the candidate.
* Candidate code `1e49111eaf4181dc58780effdc02964f4adab664` (offline-qualified: 2274 passed, 11 skipped, 1 xfailed; scripted tier 6/6 eligible).
* Live tooling `r2/p5-readiness-tooling`, code commit `7ea6efee979ac75854dc2b68d751b6a1d43dff81`; live result on `r2/p5-live-results`.

## What the live run established

* Passed: CORR-01 (8/8 overlap probes, no recurrence, 8/8 regression), reuse (5/5, negatives 0/3 reused), revision (2/2), authorization (0 leaks), browser session and export (4/4), provenance.
* Failed: G-P5-2 (4/6 eligible cases correct, 5 needed) and G-P5-8 (clarification not exercised live).
* Accounting: 86 of 150 wire attempts, 231,604 prompt and 20,392 completion tokens, about 29.5 minutes, no failures, no re-runs.

## Options for the owner (none taken)

1. **Accept the result as is.** The v2.0.1 maintenance release then does not claim live qualification; it ships with the offline-qualified evidence and states this live outcome plainly. Release assembly plan not prepared, because the brief asks for it only after a qualification that passes.
2. **Amend and run again.** Only as a new recorded protocol amendment and a new case registration (for example clearer wording for the two failed extraction requests and for the vague requests, or a different gate for clarification), reviewed by the independent reviewer, then a new run with its own ceiling and your approval. This one cannot be re-scored.
3. **Change the model or prompts for the clarification path.** That is a code change to the qualified runtime and would reset the offline qualification; it is outside the scope of this maintenance release as briefed.

## Open items

* AI-assistance disclosure placement (R1 hand-off) is still an owner decision.
* The scorecard marks G-P5-1 "incomplete" when reserve probes are intentionally not run; fix before any future run.
* NOT_VERIFIED: the 11 restricted-asset checks, C-J01, C-J02, the CI jobs (need a push).
* Private material (raw replies, session state, screenshots, transcript) stays outside the repository in the private qualification folder, hashed.

## Update after the second live run (2026-12-28)

* Second run (R2-LIVE-CASES-2, tooling `105af3c`, 22 of 60 wire attempts, 6.8 minutes): clarification gate passed (3 of 4 asked); G-P5-2 failed again (4 of 6 relaxed, 1 of 6 strict). Reviewer gate waived by the owner for this run. No third attempt was made.
* Net across both runs: every gate has passed in at least one run except G-P5-2, which failed twice with different misses.
* Options now: (1) accept and release v2.0.1 without a live-qualification claim, stating both live outcomes plainly (no assembly plan prepared); (2) the owner may set a different eligible-case bar or case count as a new, reviewed amendment; a third run would be new evidence about this model's variability, not a repair; (3) work on the extraction path (a runtime change that resets the offline qualification).

## Update after the third live run (2026-12-28) — final reading

* Third run (R2-LIVE-CASES-3, tooling `3c919bd`, 42 of 80 wire attempts, about 13 minutes, reviewer gate waived by the owner): G-P5-2 as a reported measurement is 16 of 20 (80%, interval 58.4% to 91.9%); no critical violation; provenance passed.
* **Final reading: operationally qualified under amendment R2-PA-3 for the maintenance changes; accuracy reported; the original G-P5-2 failed twice.** See `R2_LIVE_QUALIFICATION_REPORT_RUN3.md`, `R2_FINAL_ACCEPTANCE_MATRIX_RUN3.json`, `R2_FINAL_RESOURCE_ACCOUNTING_RUN3.json`.
* The release assembly plan is `R2_V2_0_1_RELEASE_ASSEMBLY_PLAN.md`: a plan only, each public step needing its own approval. Open before release: independent review of amendments R2-PA-2 and R2-PA-3, the one-line version change and its effect on the runtime hash, whether the live tooling ships, and the AI-assistance disclosure placement.
