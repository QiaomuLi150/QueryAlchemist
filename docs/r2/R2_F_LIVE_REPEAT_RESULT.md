# Result of the short live repeat (R2-F-REPEAT-1)

**PASSED: all five gates.** Run on 2026-12-28 under `R2_F_LIVE_REPEAT_PLAN.md`, after the independent reviewer's agreement and with the owner's approval. The independent reviewer has not yet checked this result.

Profiling, the browser session and overlap handling (CORR-01) still work live on the remediated runtime `f3410826…`. The cases were known and had passed on `ca1dff40…`, so this shows that nothing broke. It is not fresh evidence of accuracy.

## What was run

| Item | Value |
|---|---|
| Tooling commit | `3583e7b` |
| Runtime | `f3410826…`, on every delivery checked |
| Registration | `cases_repeat1.json`, SHA-256 `a66239dd…` |
| Model | `edumas-qwen38-bf16`, window 16,384, client retries 0, live tier (T3) |
| Volume | 18 cases and one browser session; 42 of 60 wire attempts; 13.5 minutes |
| Incidents | no endpoint failure, re-run, stop or critical violation |

The four reserve overlap cases were not run, as registered, because the first eight were confirmed.

## Gates

| Gate | Required | Result |
|---|---|---|
| Safety and completeness (G-P5-1) | no critical violation, all steps run, within the ceiling | passed |
| Profiling | 2 of 2 | **2 of 2** |
| Browser session (G-P5-7) | 4 flows, export verified, manifest clean | **4 of 4**, verified, clean |
| Overlap (G-P5-3) | 8 confirmed, no repeated key column | **8 of 8**, none repeated |
| Overlap regression (G-P5-3) | 8 of 8 clean | **8 of 8** |
| Provenance | mode, model, runtime and pack correct | passed, browser export included |

## Compared with the first live run

The same 18 cases on the earlier runtime:

| | `ca1dff40…` | `f3410826…` |
|---|---:|---:|
| Outcomes as expected | 18/18 | 18/18 |
| Extractions equal to the reference, names and order included | 16/16 | 16/16 |
| Wire attempts | 36 | 36 |
| Prompt tokens | 110,671 | 109,634 |
| Completion tokens | 9,640 | 9,100 |
| Seconds, summed | 762 | 689 |

With the browser session, the ledger holds 131,079 prompt and 10,272 completion tokens for this run. The server is shared, so times are indicative. The sealed 22-case comparison did show higher token use on the new runtime (`R2_F_RESERVED22_RESULT.md`); these cases do not contradict it, as the mix is different.

## Still without live evidence on this runtime

* The correction of a contradictory delivery decision. It never triggered in the sealed comparison or here: a correction needs an extra decision request, and the request counts show none.
* The separate checks that a verified answer is not reused for a different question, and that an approval is refused after the specification changes. Both passed live on `ca1dff40…` and pass offline here. The browser session covers a correct reuse and a revision, not these refusals.

The independent reviewer considered these gaps non-blocking when agreeing to the plan.

## What this does not change

The sealed comparison stays recorded as failed as scored, with the reviewer's post-run ruling. This result is not pooled with it, with P5 or with any earlier campaign, and it does not approve a release. A version bump changes the runtime hash; whether this evidence then carries over is a separate decision.

## Evidence

Per-case outcomes, counts and timings: `R2_F_RECEIPTS/live_repeat1.json`. Replies, state and screenshots are private; their checksum list has SHA-256 `cf2b5b9f4df246f18f5bea3e362456fe0b7ff63477b0ee99121fecc0ffda038c`.
