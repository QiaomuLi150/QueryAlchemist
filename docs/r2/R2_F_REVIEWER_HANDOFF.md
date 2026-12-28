# R2-F reviewer handoff

**Recommendation: `REMEDIATION_READY_FOR_TARGETED_LIVE_EVALUATION`.** The causes are established from traces, the corrections are small and pass offline, and the open question (does the model route better?) can only be answered live.

| Item | Value |
|---|---|
| Branch | `r2/f-remediation`, local, from `e83c2e6` |
| Code to review | `be09aa3`, runtime `f3410826…` against baseline `1e49111`, `ca1dff40…` |
| Runtime diff | `git diff 1e49111 be09aa3 -- nl2sql` (four files in `nl2sql/consultation/`) |
| Unchanged | earlier candidates, tags, protocols, registrations, results, receipts, pack |

## Update after the reviewer's verdict (2026-12-28)

The reviewer found the remediation ready for a targeted live evaluation, and the owner chose the reviewer's sealed 22-case set. This update changes tooling and documents only; the runtime is still `f3410826…`.

* The safety gate of the paired comparison now covers both arms; before, it looked at the candidate only.
* `evaluation/qualification/reserved22.py` runs and scores the sealed set (`R2_F_RESERVED22_ADAPTER.md`).
* `R2_P5_ERRATUM.md` corrects the token totals and one disclosure.

**Outcome (added later the same day):** the set was run. See `R2_F_RESERVED22_RESULT.md` for the result and the reviewer's ruling, and `R2_F_LIVE_REPEAT_RESULT.md` for the live repeat that followed. The requests below were met.

**Needed from the reviewer:** the field map, the choice of `follow_up`, a passing `check`, and confirmation of the two readings named in the adapter document. **Needed from the owner:** approval of the live run. This replaces the section "Needed before a live run" below.

## Read in this order

1. `R2_F_ROOT_CAUSE_ANALYSIS.md`
2. `R2_F_DESIGN_DECISIONS.md`
3. `R2_F_IMPLEMENTATION_REPORT.md`
4. `R2_F_OFFLINE_QUALIFICATION_REPORT.md`
5. `R2_F_TARGETED_LIVE_PROTOCOL.md`

## Please check in particular

1. **The J9 reading.** The recorded "wrong values" outcome is a row-order artefact of the relaxed tier. Verify with the replay receipt or by running the two statements. The recorded score stays as it is.
2. **Key order.** It removes that artefact on the candidate only. The proposed scorer ignores order in both arms so that this cannot appear as an accuracy gain.
3. **The absent-target phrases.** `_NO_TARGET` in `spec.py`: look for a real target it would discard.
4. **The instructions.** Confirm that they state a general distinction and do not encode the known cases.
5. **Gates and sample size**, before any case is written.

## Needed before a live run

* Reviewer: approve or amend the protocol; prepare and register the 40 cases without showing them to the implementer.
* Owner: approve the endpoint, window and ceiling of 220 wire attempts.

## Limits of this work

* No live evidence. The offline tests script the model's decision.
* The causes were read from traces of the same runs that motivated the work, so the remediation is development-exposed.
* Runs 2 and 3 and amendments R2-PA-2 and R2-PA-3 still have no independent review.
* CORR-01 probes, the browser session and profiling have not been repeated live on this runtime.
