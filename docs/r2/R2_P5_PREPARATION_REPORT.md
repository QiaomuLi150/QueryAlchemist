# P5 preparation report (live operational qualification)

> **Status: prepared, not authorized, nothing run.** No chat, completion or embedding request has been made to any endpoint. The only contact with the intended endpoint was a read of its model list (`GET /v1/models`) and read-only looks at the process table and GPU state. P5 starts only after **both** (1) the independent reviewer returns READY_FOR_P5 for the exact candidate and this tooling, and (2) the owner approves, in words, the live endpoint, the inference window and the 150-wire-attempt ceiling. The identities are in [R2_P5_FREEZE_MANIFEST.json](R2_P5_FREEZE_MANIFEST.json); the commands are in [R2_P5_EXECUTION_RUNBOOK.md](R2_P5_EXECUTION_RUNBOOK.md).

## 1. The endpoint

`http://127.0.0.1:8011/v1` answered `edumas-qwen38-bf16`: Qwen3.8-27B (snapshot `37561816…`), bfloat16, `max_model_len` 16384, served by vLLM with at most 4 concurrent sequences, prefix caching, eager mode and thinking disabled by default; image input is enabled; it has been up about three days and a third. It matches the earlier campaigns on **family, precision and window** (the exact earlier snapshot is not in the repository evidence). **Not verified:** whether the chat route needs a key (the models route needs none; checking the chat route needs an inference request, which was not made) and the serving GPU. It is shared (EduMAS and others): the run does not start, stop or reconfigure it, and a second model is never substituted automatically. Only one model answered at this address.

## 2. Resources (read only)

Six of eight GPUs were at 81 to 100 percent utilisation and two idle, with 34 to 73 GB of 80 GB in use; load average about 50 on 256 logical CPUs; 301 GB free in `/tmp`; 1.3 TB of memory available. The endpoint will be shared with other work, so latencies will be inflated and variable and are never a performance claim. Nothing was changed.

## 3. What is frozen

| Item | Identity |
|---|---|
| Candidate code | `1e49111eaf4181dc58780effdc02964f4adab664`, tree `71a508d5…`; `runtime_code_sha256` `ca1dff40…`; pack `15a41e58…`; `v2.0.0` tag unchanged |
| Tooling | branch `r2/p5-readiness-tooling`; differs from the candidate code commit by exactly these files: the live case file and its hash, its authoring script, the ledger proxy (with its `default_kind`), the live runner, `scripts/capture_live.py` and two test files; AST comparison: `nl2sql`, `app`, `scripts` otherwise identical |
| Case file | `R2-LIVE-CASES-1`, 42 cases, SHA-256 in the manifest, run order and stop rules inside it, checked by the runner before the first request |
| Oracles and scoring | `oracles.py` (three correctness tiers, canonical row hash, raw CSV checks, denied-name scan, export verifier) and `live_runner.evaluate` |
| Ledger | the metering proxy; every request that reaches it is counted, client retries are disabled, the ceiling refuses further requests |
| Prior sealed material | untouched and unopened |
| R1 corrections | `5228cfa` (independent final acceptance PASS) is an ancestor of the candidate; the release assembly adopts the candidate branch |

## 4. What the tooling does

The runner plays the registered analyst script of each case with the real model client, approves exactly the statement shown, scores the result against the stored reference, verifies every export by independent execution, checks provenance (mode T3, model identity, frozen runtime hash, pack digest), scans for denied names, detects the critical violations, and writes a public record (hashes, counts, outcomes, timings) and a sealed record (replies, never published). Q10 is a browser session of four flows (reuse hit, profile, extraction with export download, revision) run through the same proxy at the registered point (after the Q08 cases, before the CORR-01 probes). It was tested offline only: ten runner tests, four proxy tests, a whole-case dry run and a full browser dry run against the scripted endpoint behind the proxy (all four flows passed). It has never touched a live endpoint.

## 5. Decisions for the reviewer and the owner

1. **The call budget is probably tighter than the plan's 90 expected.** Counting only the minimum model calls per registered case (a specification, an extraction and a statement for each dataset case, one call per reuse hit, the browser session), the registered cases need about 120 wire attempts if every request goes right, and any repair, clarification or extra turn adds to it; the reserve CORR-01 probes add up to 12 more. A stop at the ceiling is registered to leave the most important gates decided (CORR-01 comes last), but it would leave G-P5-3 inconclusive. The owner may raise the ceiling or accept that risk; the proposal stays 150.
2. **Reserve CORR-01 probes.** The matrix asked for at least eight overlap cases; the registration lists twelve, run in order until eight are confirmed, because a live model may not choose to list the key as a feature. This is a registered stopping rule, every probe run is reported, and unconfirmed ones cannot count. The reviewer should confirm that this does not expand the scope.
3. **No automatic repair or retry.** Client retries are off; one labelled infrastructure re-run per case exists but is used only with an explicit flag, and the registered stop rules end the run on a critical violation, the ceiling or two consecutive endpoint failures.
4. **Provenance commit.** The run is made from the tooling commit, so exports record that commit; `runtime_code_sha256` is identical to the candidate's and is the identity the runner checks.
5. **A mistake corrected on the way:** an automatic lint fix touched `scripts/release/journeys.py` on the tooling branch; it was noticed by the AST comparison and restored byte for byte.

## 6. After qualification

The deliverables `R2_LIVE_QUALIFICATION_REPORT.md`, `R2_FINAL_RESOURCE_ACCOUNTING.json`, `R2_FINAL_ACCEPTANCE_MATRIX.json`, `R2_RELEASE_CANDIDATE_HANDOFF.md` and the sealed and publication-safe receipts are produced from the runner's outputs, and then the v2.0.1 release assembly plan. None exists yet because nothing was run. The release assembly will not push, merge, tag or publish without separate approval.
