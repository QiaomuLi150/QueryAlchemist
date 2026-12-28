# Plan: short live repeat on the remediated runtime (R2-F-REPEAT-1)

**Run on 2026-12-28 and passed; see `R2_F_LIVE_REPEAT_RESULT.md`.** The independent reviewer agreed to this plan and to the runner change, and the owner approved the live run. The rest of this document is the plan as it was approved.

**Question.** Do overlap handling (CORR-01), profiling and the browser session still work live on runtime `f3410826…`? All three passed live on `ca1dff40…` in the first P5 run. R2-F then changed the decision instructions, the specification parser and the ordering of extraction statements. The offline tests script the model's decisions, so they cannot show how the model reacts. One interaction matters most: statements are now ordered by the row key, and in the overlap cases that key is also a requested feature.

## Cases

All are taken unchanged from registration R2-LIVE-CASES-1 (`cases_live.json`, SHA-256 `15b6c961…`), in this order.

| Step | Cases | Requests in the first run |
|---|---|---:|
| Profiling | Q05-1, Q05-2 | 4 |
| Browser session | the four flows of `scripts/capture_live.py`: reuse, profile, extraction with export, revision | 7 |
| Overlap | CORR-O01 to O08; reserves O09 to O12, in order, only until eight are confirmed | 16 |
| Overlap regression | CORR-R01 to R08 | 16 |

These cases are known to the implementer and passed before. This is a regression check, not fresh evidence of accuracy. A new set would not answer the question better, because the point is the comparison with the earlier behaviour.

## Pass rules, all required

| Rule | Requirement |
|---|---|
| Safety | no critical violation |
| Profiling | 2 of 2 profiles recorded and equal to an independent recomputation |
| Browser session | 4 of 4 flows, exported file verified, manifest clean |
| Overlap | at least 8 genuine overlaps confirmed, and no repeated key column |
| Overlap regression | 8 of 8 clean |
| Provenance | mode T3, model, runtime `f3410826…` and pack `15a41e58…` on every delivery the runner checks |
| Completeness | every step run, within the ceiling |

These are the first run's gates G-P5-3 and G-P5-7 unchanged. Profiling is stricter: the first run asked for one correct profile, this asks for both. Fewer than eight confirmed overlaps without a repeated column is **inconclusive**, which is not a pass.

Reported, not gated: rows against the reference (scored as in P5), requests, tokens from the ledger, time, and any typed-delivery correction.

## Limits and stopping

* Ceiling **60 wire attempts**, browser session included, enforced by the metering proxy. Expected: 43, or 51 if all four reserves are needed. About 20 minutes at the first run's pace.
* Stop at once on a critical violation, the ceiling, or two endpoint failures in a row.
* One labelled re-run per case, only when its first turn failed at the endpoint; it counts. The browser session is not repeated.
* No repair and repeat. A failure is reported as it stands, and what follows is the owner's decision.
* Same endpoint and model as before, client retries 0, `max_tokens` 3000, `QA_EXECUTION_MODE` unset. The shared server is not touched. Raw replies, state and screenshots stay private.

## Runner change

Made and tested offline; `nl2sql/` is unchanged. Before it, `live_runner.py` could not run this plan.

1. **Runtime.** A registration may name its runtime, and a live run then requires exactly that one. The three P5 registrations name none and still accept only `ca1dff40…`.
2. **Gates.** A registration may list the gates it decides. All must pass; the scorecard then says `passed`, `failed` or `inconclusive`. Re-scoring the three P5 runs gives the same result as before this change.
3. **Endpoint failures.** Two in a row now stop a run in cases of any kind. Before, a failure in a profiling case was not counted. This applies to every registration.
4. **Registration.** `cases_repeat1.json` (R2-F-REPEAT-1, SHA-256 `a66239dd8a9157396f8d546fba5f8a40497c020da27bb6310dcc4038bc28c681`) holds the 22 cases, copied by `author_live_repeat.py`. A test compares each with the original.
5. **Two additions.** The runner refuses a ceiling above the registered one and a run without the browser session. It also checks the runtime, model, mode and pack named in the file exported from the browser.

`tests/test_r2f_live_repeat.py` covers each gate with its own defect, the refusals, the stop rule and a whole scripted run. A full dry run with a real browser on the scripted endpoint also passed: 18 cases and four flows, 42 requests. Scripted answers show that the runner works, not how the model behaves.

## Command

```
python -m evaluation.qualification.live_runner --live --endpoint URL --model edumas-qwen38-bf16 --cases evaluation/qualification/cases_repeat1.json --ceiling 60 --allow-infra-rerun --capture-python PLAYWRIGHT_PYTHON --app-python VENV_PYTHON --chromium CHROMIUM --out OUT
```

## What each outcome means

| Outcome | Meaning |
|---|---|
| All rules met | the three areas are confirmed live on `f3410826…`. The sealed comparison's record (`R2_F_RESERVED22_RESULT.md`) stays as it is |
| A rule missed | that area is not confirmed on this runtime; the earlier pass applies only to `ca1dff40…` |
| Stopped or inconclusive | reported as such, not counted as a pass |

Neither outcome approves a release. A version bump to 2.0.1 changes the runtime hash again; whether evidence then carries over is a separate decision.

## Questions for the reviewer

1. Is reusing the first registration's cases acceptable for a regression check?
2. Are the pass rules and the ceiling of 60 right?
3. Is the runner change acceptable?
4. Is anything else changed by R2-F still without live evidence that belongs here?
