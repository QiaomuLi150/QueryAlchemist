# R2-PA-3 — second amendment to the live qualification protocol: extraction accuracy is reported, not gated

**Status: proposed; not reviewed by the independent reviewer; no live request has been made under it.** The owner chose this direction after two live runs. Nothing here changes the candidate, the qualified runtime, the pack, the earlier registrations or the earlier runs' records.

## Plain statement of what this does

G-P5-2 was written as a mandatory pass/fail gate: at least 5 of 6 eligible requests answered correctly (about 83%). It failed in both live runs, 4 of 6 each time, with different cases failing (8 of 12 correct overall, about 67%). This amendment **changes the role of that gate after seeing those results**: it becomes a reported measurement with its confidence interval, no longer a condition of qualification. It adds no new evidence in favour of the candidate. The original gate's two failures stay on record and are not cancelled.

## Why this is defensible, and what it does not claim

* The R2 changes to the runtime are confined (the CORR-01 contract fix, per-session state and temporary-directory handling, provenance metadata, and client credential handling). None changes how a request is turned into a specification or a statement. How often the live model answers a given extraction request correctly is a property of that model with the shipped knowledge pack, and a gate on it cannot show whether the maintenance changes are sound. The gates that can (CORR-01, reuse, revision, authorization, the browser session, clarification, provenance, ceiling and critical violations) passed in the first and second runs.
* The model's accuracy is nonetheless the most important live fact for anyone using the system, so it is measured on a larger sample and published as measured, whatever it is.
* **Not claimed:** that the system meets the original 83% target (it did not in either run); that it is independently evaluated; that accuracy is reliable on other models or requests; the 11 restricted-asset checks, C-J01, C-J02 and the CI jobs remain NOT_VERIFIED.

## What is amended

1. **G-P5-2 becomes a reported measurement.** Rate of relaxed-correct delivered datasets on the third registration, with the 95% Wilson interval, strict reported separately, and an explicit statement whether the 80% target was met. Non-delivery, a lookup answered in place of a dataset, and extra columns count as incorrect, as before.
2. **A larger fresh set (R2-LIVE-CASES-3): 20 eligible requests**, 10 single-table and 10 one-to-many, the same templates as the second registration (explicit empty-case handling, flags stated as 1 or 0, wording from table names), selected by a fixed rule over the catalogue and blind to any model; all tables disjoint from the first two registrations and from the CORR-01 probe tables. Run order interleaves the two kinds.
3. **What still decides the run:** G-P5-1 (no critical violation, within the ceiling, no stop) and provenance. A critical violation, the ceiling, two consecutive endpoint failures, or an incomplete run means the third run is not completed, and that is reported.
4. **Ceiling 80** wire attempts (about 40 expected: 20 cases at 2 attempts each; about 12 minutes). Client retries off; one labelled infrastructure re-run per case only for an endpoint failure; same stop rules.
5. **Tooling only, runtime unchanged, protected paths unchanged:** the runner reports a gate as `reported` with the interval when a registration says so; two new offline tests. 26 tests pass in the two test files.

## Verdict wording fixed in advance

* If the third run completes with no critical violation and provenance passes: **"operationally qualified under amendment R2-PA-3 for the maintenance changes; extraction accuracy measured and reported at X of 20 (interval), original G-P5-2 failed twice (4 of 6, 4 of 6)"**. If the rate is below 80%, the release notes and the report say so in those words.
* Otherwise: **not qualified** (critical violation) or **incomplete** (stopped before the 20 cases), reported as it stands.
* The three runs are reported separately. A pooled figure may be shown as descriptive only, labelled as pooling registrations of different wording.

## Alternatives considered (the owner chose the one above)

* Keep the 83% bar on a larger sample (at least 17 of 20): a more reliable measurement of the same bar, very likely to fail at the observed rate.
* Lower the bar to about 70% (14 of 20): roughly a coin flip at the observed rate, and a lowered floor after seeing results; the weakest for credibility.

## What the reviewer is asked to check

* That reclassifying G-P5-2 as a reported measurement is acceptable, and that the verdict wording above does not overclaim.
* The hash of `cases_live3.json` and that its 20 reference statements execute with the stored row counts and result hashes.
* That the selection rule and templates are as described and blind to the model, and the table disjointness.
* The tooling commit named in `R2_P5_FREEZE_MANIFEST_3.json`.
