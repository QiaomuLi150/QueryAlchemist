# R2-PA-2 — amendment to the live qualification protocol after the first live run

**Status: proposed; not yet reviewed by the independent reviewer; no live request has been made under it.** Nothing here changes the candidate, the qualified runtime, the pack, the first registration or the first run's record.

## Why

The first live run (registration R2-LIVE-CASES-1, 86 of 150 wire attempts, 2026-12-28) failed two mandatory gates: G-P5-2 (4 of 6 eligible cases correct; 5 needed) and G-P5-8 (the clarification capability was not exercised). The owner decided to amend the protocol and run again.

## What is amended

1. **Scope of the second run.** Only the two failed gates: G-P5-2 and the clarification part of G-P5-8. Every other gate (CORR-01, reuse, revision, authorization, browser session, provenance) passed in the first run on the same runtime (`runtime_code_sha256` `ca1dff40…`, pack digest unchanged) and is not re-decided; their first-run results stand, are quoted with the first run's registration and commit, and are not pooled with the second run's. If the reviewer requires a full re-run instead, the second registration is a subset of one and the ceiling would go back to 150 with a new freeze; I would not run it without that decision.
2. **Fresh eligible cases (R2L-S1..S3, R2L-J1..J3), not rewordings of the failed ones.** Same mix as before: three single-table requests (two with a numeric threshold, one plain) and three one-to-many requests across a declared foreign key. Selection is a fixed rule over the catalogue (sorted table ids, fixed offsets, tables disjoint from everything the first registration used, thresholds at the median with a non-trivial split), and the request text is a fixed template; the reference statements are written by the same rule and execute on the loaded database. No case was chosen after seeing a model's answer, and the model was not consulted.
3. **Disclosed differences that change difficulty** (the reviewer may reject either):
   * every request now states what to return when there is nothing to aggregate (zero, or empty), and a flag is stated as 1 or 0. In the first run one failure came from an unstated choice here;
   * the wording is built from table names, which points closer to the schema than the first registration's business wording. This makes finding the right table somewhat easier, which is also what the first run's second failure (the wrong source table) turned on.
4. **Clarification: four hand-written, clearly underspecified requests (R2L-C1..C4), pass if the model asks a question in at least one of the four** (a question mark, at most 100 words, no statement offered in that turn). All four always run and the count is reported. I wrote them knowing the model recommended instead of asking on the two earlier vague requests, so they were made more clearly underspecified, which is a bias the reviewer should weigh. The floor of one in four is a weakening of "always asks"; it gates the capability's presence under the live model, not its reliability.
5. **Tooling** (tooling-only commit; runtime unchanged; protected paths unchanged): the runner accepts `--cases FILE` (hash checked) and decides only the gates a registration's `scope` names, marking the others `not_in_scope`; and reserve overlap probes that the registered rule skips are no longer listed as not run (fixes the first run's G-P5-1 "incomplete" label). Four new offline tests cover it (24 pass in the two test files).
6. **Ceiling:** 60 wire attempts (about 30 expected: ten cases at 2–3 attempts each). Same stop rules: critical violation, ceiling, or two consecutive endpoint failures; one labelled infrastructure re-run per case only for an endpoint failure; client retries disabled.

## Unchanged

Candidate `1e49111…`, runtime, pack, scoring tiers (the gate counts the relaxed computational tier; strict reported separately), the 5-of-6 floor, the approval rule, the critical-violation list, the endpoint and model (`edumas-qwen38-bf16`, 16384 window, no key), no repair-and-retry, class `dev-qual` (not an evaluation).

## How the result will be reported

Both runs are reported side by side. If the second run clears both amended gates with no critical violation, the verdict is **qualified under amendment R2-PA-2 after one failed run**, never a clean pass, and the first run's failures stay on record. If either gate fails again the verdict is **not qualified** and I stop; a further amendment would be the owner's decision. Raw replies and session state stay in the private qualification folder.

## What the reviewer is asked to check

* The hash of `cases_live2.json`, and that the six reference statements (the four clarification cases have none) execute with the stored row counts and result hashes.
* That the selection rule and templates are as described and blind to the model.
* That the two difficulty changes in item 3 and the one-in-four floor in item 4 are acceptable, or what to change.
* That a subset run (item 1) is acceptable given the identical runtime hash.
* The tooling commit named in `R2_P5_FREEZE_MANIFEST_2.json`.
