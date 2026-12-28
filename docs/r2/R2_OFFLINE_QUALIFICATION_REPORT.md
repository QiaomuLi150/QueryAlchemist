# R2 offline qualification report: QueryAlchemist 2.0.1.dev0 release candidate

> **Verdict: OFFLINE QUALIFIED, with items recorded NOT_VERIFIED. Not live-qualified. Not released.** The candidate's code commit is `1e49111eaf4181dc58780effdc02964f4adab664` (tree `71a508d5db868bcb34688ef6d980fd40de297d7b`, branch `r2/offline-candidate`). Everything here was run in a clean environment, in modes T0, T1 and T2 only: **no language model, no embedding request, no live (T3) request.** Nothing was pushed, merged, tagged or published. The documents, receipts and demonstration artifacts committed after that code commit change nothing under `nl2sql/`, `app/`, `scripts/`, `tests/`, `evaluation/qualification/`, the Makefile, the workflows or the requirements (section 2). No unresolved P0 or P1 defect and no failed mandatory offline gate remain; the two defects found on the way are recorded in section 9.

## 1. What was run, and where

A fresh `git clone` of the candidate branch, a new Python 3.12.3 virtual environment (cold download cache), an isolated home directory, a 14-character temporary directory, no model variable set. Each command was run through a wrapper that keeps its command line, exit code, wall time, peak memory and output ([receipts](R2_OFFLINE_RECEIPTS/)). The host is shared and heavily loaded: every duration is indicative.

## 2. Identity

| Item | Value |
|---|---|
| Qualified code commit | `1e49111eaf4181dc58780effdc02964f4adab664`, tree `71a508d5db868bcb34688ef6d980fd40de297d7b` |
| Baseline (public main, runtime AST-identical to the qualified v2.0.0 runtime `8c01879`) | `5fd97bbd222ba05d70118902711a68f305c59881` |
| Release tag `v2.0.0` | tag object `9e2e3780…`, commit `ca4fb3ba…`: unchanged |
| Institutional pack | SHA-256 `15a41e58…` unchanged (file hash and an empty diff on `nl2sql/knowledge/data`) |
| Package version | `2.0.1.dev0` |

Tree hashes (first 12 digits) of the paths a reviewer asks about, baseline against the qualified candidate:

| Path | Baseline | Candidate | |
|---|---|---|---|
| `nl2sql` | `f3a93b0177e3` | `45589f43e9f3` | changed |
| `app` | `d1d534e79a4e` | `e9ebc20a0d1f` | changed |
| `scripts` | `067e13a015ca` | `77bc45501119` | changed |
| `tests` | `d08c1b471f62` | `7c4ee44791d1` | changed |
| `evaluation/qualification` | `absent` | `409abfad4093` | changed |
| `Makefile` | `e259c92b4fb1` | `8ec8064b0c3d` | changed |
| `.github` | `9042cff0c955` | `464abdda2dd7` | changed |
| `requirements.txt` | `2b3049e9da90` | `2b3049e9da90` | identical |
| `requirements-dev.txt` | `cdeb9b8e1998` | `cdeb9b8e1998` | identical |
| `pyproject.toml` | `19f48f5fab32` | `9292cafaff6d` | changed |
| `.streamlit` | `125aba260b58` | `125aba260b58` | identical |
| `nl2sql/knowledge/data` | `8ff726cdcbdc` | `8ff726cdcbdc` | identical |

Runtime changes by AST comparison (see section 4 and the [implementation report](R2_OFFLINE_IMPLEMENTATION_REPORT.md)); the committed documents after the code commit are listed in the manifest.

## 3. Gate results

`passed` means the criteria were met by execution on this candidate. `not_verified` means part of the evidence cannot exist offline (a CI run needs a push; the restricted evaluation assets are held by the maintainer): it is never counted as met.

| Gate | Status | Result |
|---|---|---|
| **G-P1-1** CI starts app/consultation_app.py as a served process | **not_verified** | locally met: the served smoke started the application, loaded real page sessions and required the rendered verified caption, the pack line, the mode label and no exception element; 4 of 4 runs passed (health 0.625 s, first page 4.58 s, stop 0.915 s, no leftovers, no orphan); a long-TMPDIR run fails it with the actionable message although health answers ok *Not met or not verified:* the CI step itself is defined in .github/workflows/ci.yml but has not run: running it needs a push, which is not authorized. |
| **G-P1-2** Skip-count guard | **not_verified** | the exact allowlist guard passed on the whole public-clone suite (PASS_WITH_NOT_VERIFIED; 11 NOT_VERIFIED, 0 unexpected, 0 infrastructure); planted, swapped, infrastructure and no-PostgreSQL controls fail as required (unit tests; the PostgreSQL-free run of the 17 consultation files exits 0 in pytest and FAILS the guard: FAIL) *Not met or not verified:* the job in CI has not run (no push); the 11 restricted-asset checks remain NOT_VERIFIED by design. |
| **G-P1-3** Onboarding pages executed | **passed** | every command of docs/guide/GETTING_STARTED.md was run from a fresh clone in a new virtual environment: install 2 min 7 s, check-install, test-fast (220 passed, 8 skipped, 1 xfailed), smoke-consultation, lint, smoke; a first attempt failed on an import-boundary defect and is kept |
| **G-P1-4** Make targets | **passed** | make smoke-consultation and make test-fast exist and pass in the pinned environment; test-fast ran 229 tests in 104.77 s on a loaded host |
| **G-P1-5** Workflow limits | **passed** | the test job's timeout is 30 min (1800 s): the longest observed run of the job's steps is the suite at 16 min 55 s plus the smokes and the check, so 1.25 times the longest observed step (1269 s) is within the limit; the runtime-only job has 10 min against a measured 128 s; the audit job is unchanged |
| **G-P1-6** Installation checks in Q01 | **passed** | pip check clean, 12 exact pins matched, runtime modules import without pytest or ruff; in an environment made from requirements.txt alone the same check and the served smoke pass |
| **G-P2-1** Version and metadata agree | **passed** | pyproject.toml, nl2sql/__init__.py and CITATION.cff say 2.0.1.dev0; the changelog names it; descriptions, keywords and the citation title describe the consultant (tests/test_r2_p2_metadata.py) |
| **G-P2-2** Metadata change is mechanically behaviour-free | **passed** | AST report P2 against the baseline: 6 changed files (app/consultation_app.py, nl2sql/__init__.py, nl2sql/consultation/controller.py, nl2sql/original_db/loader.py, nl2sql/pgtemp.py, nl2sql/qa/engine.py) and one new file (nl2sql/consultation/identity.py), all named by the approved gates, no violation; every other of 121 runtime files AST-identical; pack file hash unchanged (15a41e58...) |
| **G-P2-3** Suite counts unchanged by the metadata change | **passed** | 0 failures; 11 skipped and 1 expected failure as at the baseline; 2274 passed = 2,178 baseline + 96 tests added by the R2 phases |
| **G-P2-4** Provenance names the build, the model and the execution mode (mandatory, AP-5) | **passed** | provenance carries software_version, runtime_commit, runtime_code_sha256, pack_digest (15a41e58...), model_id, execution_mode (T1 in process, T2 scripted endpoint, T3 live) and mode_label, never an address or a credential; pinned in both modes and across the export (tests/test_r2_p2_operational.py, P3 export checks) |
| **G-P2-5** API key from the environment (mandatory, AP-4) | **passed** | NL2SQL_LLM_API_KEY unset and empty send EMPTY, a set key is sent, the key is absent from the client representation, provider errors, logs, ledger, exports, saved state and the rendered page; AST: only LLMChat changed in engine.py |
| **G-P2-6** Long temporary paths give an actionable error | **passed** | a TMPDIR whose socket path would exceed 107 bytes ends in one error naming TMPDIR, the length and the limit before anything is created; the served smoke shows it on the page while health answers ok |
| **G-P2-7** Application-owned temporary directories are removed | **passed** | the throwaway database directory is removed after a normal exit, a failure inside the block and a failed load; a caller-supplied directory is left alone; after SIGTERM of the served process no application directory and no PostgreSQL process remains (all served smoke runs) |
| **G-P2-8** Shutdown, failure and concurrent-session isolation | **passed** | two sessions of one process share no workspace, approval or state directory and a failure in one leaves the other intact (Consultation level and two page sessions); one saved-state directory per session; normal shutdown, failure and stop signal leave nothing |
| **G-P3-1** Scenario scripts run through the real model client | **passed** | Q02 to Q09 ran through the real client against the scripted endpoint; every export carries execution_mode T2 and mode_label scripted endpoint; 6 of 6 eligible cases relaxed-correct and 6 of 6 strict (all attempts counted) |
| **G-P3-2** A scripted run can never be mistaken for a live one | **passed** | the page and every export say the execution mode; the capture manifest records the mode and label of 11 screenshots and 2 transcripts and its checker rejects a scripted run labelled live; the page text of both runs was scanned for paths and credentials |
| **G-P3-3** Demonstration capture | **passed** | 11 screenshots at 1280 by 800 (T1 scripted demo model: 7; T2 scripted endpoint: 4) with no exception banner, a manifest with SHA-256, mode and model identity, first-load and click-to-result times; transcripts of both runs |
| **G-P3-4** Oracles are themselves tested | **passed** | the oracles accept the reference and reject a missing row, a wrong value and a tampered export; the denied-name scanner finds a planted name and respects identifier boundaries |
| **G-P3-5** Failure paths are defined | **passed** | timeout, endpoint error, invalid JSON, dropped connection, a bare TimeoutError, an unreachable endpoint and a late reply each end the turn with its stop reason, the session intact, and a recovery turn succeeds with the usage of the recovery request only; a client retry is a counted wire attempt |
| **G-P3-7** Every mandatory scripted check passes, with zero critical violations | **passed** | all 39 scripted-tier tests pass (0 skipped); zero critical violations observed in them (approval, execution, authorization, cache and state-integrity controls); checks needing restricted assets are listed NOT_VERIFIED |
| **G-P3-8** Pre-registration of the scripted and live tiers | **passed** | the case file R2-T2-CASES-1 was hashed and committed before the scenario tests; the first run of the tests showed that three reference statements left columns unnamed, so registration R2-T2-CASES-2 superseded it (the reason and the superseded file's hash are in the file); no request, specification, scripted statement or result hash changed |
| **G-P4-1** CORR-01 is reproduced before it is patched | **passed** | the new regression tests fail on the unpatched contract code (13 failed, 11 passed) and pass on the patched code (the targeted run of the new tests together with the existing projection tests: 37 passed, 0 failed) |
| **G-P4-2** The patch is confined | **passed** | the diff against the base changes nl2sql/consultation/contract.py and one test file; AST: 1 changed file, 126 identical, no violation; pack file hash unchanged |
| **G-P4-3** Offline suite | **passed** | full suite 2274 passed, 11 skipped, 1 expected failure, 0 failed; skips are exactly the allowlisted 11 |
| **G-P4-4** Deterministic contract receipts re-run; synthetic multi-query verification | **not_verified** | C-J01 (reader check on the reference statements) and C-J02 (mutation checks) need restricted assets and were not re-run: NOT_VERIFIED, not passed; the synthetic multi-query verification ran (14 specification and statement pairs plus the case-variant, omitted-target and all-keys controls) and passed; it is not a reproduction of C-J01 or C-J02 *Not met or not verified:* C-J01 and C-J02 on the patched build need the restricted assets. |
| **G-P4-5** Untouched mechanisms stay untouched | **passed** | lookups and profiles are shown not to pass through the projection contract even with an established projection in the workspace; AST: retrieval, graph, reuse and state modules are identical to the base |
| **G-P7-1** Applicability guide from existing evidence only | **passed** | every figure on the four new design pages is a transcription or arithmetic of a matrix row, a campaign document or an R2 receipt and says which; missing evidence is listed as missing; check_docs reports 0 problems in the R1 and R2 documents |
| **G-P7-2** Articles 3 and 4 complete their structure | **passed** | satisfied by the corrected R1 candidate 5228cfa (articles 3 and 4 have requirements, alternatives and trade-offs; check_docs enforces it) and unchanged here |
| **G-P7-3** Related work refreshed or marked stale | **passed** | the related-work page now states that it describes V1.2.1 and was not refreshed for v2.0.0 |

Live gates G-P5-1 to G-P5-8 are `not_started`. Gates G-P3-6 (an image) and G-P8-1 are deferred.

## 4. The results behind the gates

**Onboarding (fresh clone, every command of the getting-started guide).**

| Step | Exit | Time | Last line |
|---|:-:|---:|---|
| `01_venv` | 0 | 7.82 s | `` |
| `02_pip_install` | 0 | 126.63 s | `Successfully installed MarkupSafe-3.0.4 altair-6.4.0 annotated-types-0.8.0 anyio-4.16.0 attrs-26.1.0 certifi-2` |
| `03_pip_freeze` | 0 | 1.1 s | `websockets==17.4` |
| `04_make_check_install` | 0 | 7.23 s | `install check: PASS` |
| `05_make_test_fast` | 0 | 104.77 s | `skip guard: PASS_WITH_NOT_VERIFIED; 8 NOT_VERIFIED (restricted assets), 0 unexpected, 0 infrastructure, 0 fail` |
| `06_make_smoke_consultation` | 0 | 8.46 s | `consultation smoke: PASS; health 1.426 s, first page 6.683 s, 2 session(s), exit 0, leftovers [], orphan postg` |
| `07_make_lint` | 0 | 0.63 s | `All checks passed!` |
| `08_make_smoke_single_question` | 0 | 5.04 s | `smoke: arm D6: question -> approval -> read-only execution -> published ok` |

The first attempt of this sequence failed at `make test-fast` (1 failed, 218 passed, 8 skipped, 1 xfailed in 101.95s (0:01:41)): the import-boundary audit refused the new identity module for importing the v1.x consultant package. It was fixed on the P2 branch and the whole sequence was repeated from a new clone; the failed attempt is kept (`attempt1_onboarding_FAILED_import_boundary`).

**The whole public-clone suite** (`pytest tests -q -rs`, with the Python-level network audit): **2274 passed, 11 skipped, 1 expected failure, 0 failed or errored, 2286 collected, 16 min 55 s** (the P0 baseline was 2,178 / 11 / 1 of 2,190 in 16 min 44 s; CI 780.65 s; the 96 added tests are the R2 phases'). The skip guard verdict: **PASS_WITH_NOT_VERIFIED**: exactly the 11 allowlisted skips, each reported NOT_VERIFIED:

| Skipped test | Reason |
|---|---|
| `tests/test_diag_live.py::test_packet_is_deterministic_and_bounded` | eval/e2e30/bundle.json is intentionally absent from the clean-source distribution (restric |
| `tests/test_diag_live.py::test_run_against_stub_endpoint` | eval/e2e30/bundle.json is intentionally absent from the clean-source distribution (restric |
| `tests/test_knowledge_pack.py::test_the_construction_never_read_the_reserved_splits` | QA_ORIGINAL_ASSETS_DIR not set |
| `tests/test_knowledge_verification.py::test_a_correct_reference_statement_is_accepted_with_evidence` | QA_ORIGINAL_ASSETS_DIR not set |
| `tests/test_knowledge_verification.py::test_a_wrong_operator_is_rejected_at_a_stored_value_even_if_the_original_threshold_hides_it` | QA_ORIGINAL_ASSETS_DIR not set |
| `tests/test_knowledge_verification.py::test_a_statement_that_counts_the_wrong_thing_is_rejected_on_every_condition` | QA_ORIGINAL_ASSETS_DIR not set |
| `tests/test_knowledge_verification.py::test_a_statement_equal_on_the_original_data_but_not_on_a_perturbed_copy_is_rejected` | QA_ORIGINAL_ASSETS_DIR not set |
| `tests/test_knowledge_verification.py::test_a_question_no_oracle_parses_is_not_verified` | QA_ORIGINAL_ASSETS_DIR not set |
| `tests/test_retrieval_stage1.py::test_evaluation_assets_are_verified_by_hash_when_present` | QA_ORIGINAL_ASSETS_DIR not set |
| `tests/test_retrieval_stage1.py::test_question_bank_diagnostic_smoke` | QA_ORIGINAL_ASSETS_DIR not set |
| `tests/test_v121_corrections.py::test_real_20_table_catalog_has_no_calendar_time_and_the_capability_gate_fires` | acceptance catalog generator not available |

Network audit (Python sockets only): 101 loopback connections to the tests' own servers and closed ports, 0 to a non-loopback host, 0 to the model, embedding or reranker ports.

**Targeted runs.** CORR-01 and projection tests: 37 passed, 0 failed. Safety, authorization, reuse, revision and operational tests (reuse, authorization, session, probe policy, prompt injection, audit, deadlines, references, timeouts, the P2 operational tests): 139 passed, 0 skipped, 0 failed. Served-process and install tests: 15 passed.

**Negative controls.** The CORR-01 tests on the **unpatched** contract code: 13 failed, 11 passed (the tests detect the defect). The 17 consultation-path files with the PostgreSQL binaries made unavailable: pytest exits 0 with 131 skipped and 59 passed, **and the exact skip guard fails the run** (FAIL), so a missing database can no longer look green. Planted skips, swapped skips, infrastructure skips, failures and a changed expected failure each fail the guard (unit tests).

**Served process.** Four runs of the served-process smoke (three in the full environment, one in an environment made from `requirements.txt` alone), each loading two concurrent real page sessions that must render the verified caption, the 192-entry pack line, the mode label and no exception element:

| Run | Mode; environment | Health | First page | Sessions | Stop | Exit | Leftovers | Orphan postgres |
|---|---|---:|---:|---:|---:|:-:|---|---|
| 1 | T1; full venv | 0.625 s | 4.58 s | 2 | 0.915 s | 0 | none | none |
| 2 | T1; full venv | 0.625 s | 4.516 s | 2 | 0.915 s | 0 | none | none |
| 3 | T1; full venv | 0.626 s | 4.642 s | 2 | 0.865 s | 0 | none | none |
| 4 | T1; runtime-only venv | 1.826 s | 6.881 s | 2 | 1.015 s | 0 | none | none |

A start with a long temporary directory fails the smoke with the actionable error while the health endpoint still answers `ok`.

**Runtime only.** An environment made from `requirements.txt` alone (111.86 s): the install check passes and the application serves (no pytest, no ruff).

**Scripted end-to-end tier (T2, the real client over HTTP to a scripted endpoint; case file R2-T2-CASES-2).** 39 of 39 tests passed. Scorecard of the Q02 and Q03 cases (all attempts counted; strict = exact names and values in order):

| Case | Scenario | Eligible | Strict | Relaxed computational | Repeated columns count as failure | Rows | Wire attempts |
|---|---|---|---|---|---|---:|---:|
| Q02-1 | Q02 | yes | True | True | True | 71 | 3 |
| Q02-2 | Q02 | yes | True | True | True | 100 | 3 |
| Q02-3 | Q02 | yes | True | True | True | 42 | 3 |
| Q03-1 | Q03 | yes | True | True | True | 100 | 3 |
| Q03-2 | Q03 | yes | True | True | True | 100 | 3 |
| Q03-3 | Q03 | yes | True | True | True | 100 | 3 |

This is a mechanism check: the "model" answers from a script, so it says nothing about whether a language model would choose these actions or write these statements. The relaxed floor of G-P5-2 is not evaluated here; it belongs to the live tier.

**Scenario coverage (T0 to T2).** Q01: clean install, check-install, runtime-only install, served start, tampered pack refused, occupied port, long temporary directory, PostgreSQL absent; Q02 and Q03: six eligible cases and the CORR-01 mechanism case; Q04: one question then settled items kept; Q05: exploration without a statement, profiling built by the application and equal to an independent recomputation, read-only role, unknown table declined; Q06: five reuse hits and three negatives; Q07: revision voids the old approval, the delivery belongs to the new version; Q08: a restricted principal never sees an unreadable table, another principal cannot use an approval, a revoked grant voids pending work, four injected failures with recovery turns, a bare timeout, an unreachable endpoint, a late reply; Q09: exports verified by independent execution, raw CSV header uniqueness, non-empty rows, tampered export detected, undelivered run refused; Q10: the page workflow through Streamlit's test harness, a forced exception detected, a manifest checker, 11 real-browser screenshots.

**Demonstration artifacts** ([R2_OFFLINE_RECEIPTS/offline/demo/](R2_OFFLINE_RECEIPTS/offline/demo/)): 11 screenshots (7 T1, 4 T2) at 1280 by 800, two page transcripts and a manifest with SHA-256, execution mode, mode label and model identity; first load to verified caption 3.89 s. The page text was scanned for machine paths, account names and credentials before anything was kept. A screenshot of the T2 run says `scripted endpoint (T2)`, never `live`.

**AST confinement** (runtime paths `nl2sql`, `app`, `scripts`; identical / changed / added files):

| Comparison | Identical | Changed | Added | Violations |
|---|---:|---:|---:|---|
| candidate vs main 5fd97bb | 120 | 7 | 5 | none |
| main 5fd97bb vs qualified runtime 8c01879 | 127 | 0 | 0 | none |
| main 5fd97bb vs v2.0.0 | 127 | 0 | 0 | none |
| p1 branch vs base includes p2 p4 | 120 | 7 | 4 | none |
| p2 vs base | 121 | 6 | 1 | none |
| p3 branch vs base | 120 | 7 | 5 | none |
| p4 vs base | 126 | 1 | 0 | none |

Reading: the baseline `5fd97bb` is AST-identical to both the qualified runtime `8c01879` and the `v2.0.0` tag commit; the CORR-01 branch changes `contract.py` alone; the candidate changes seven runtime files and adds five (the new runtime module is `nl2sql/consultation/identity.py`; four of the five are scripts).

**Validators** ([receipts](R2_OFFLINE_RECEIPTS/offline/validators/)): `check_docs` (0 problems in the R1 and R2 documents; the 11 older problems are in two generator-source folders and are unchanged), `final_claims --check`, the article trace, the runtime dependency map, the architecture diagrams, the site build and the R2 planning validator pass. **One verifier fails, as it must:** `python -m evaluation.supplementary verify` reports the 30 frozen evaluator files intact (none changed, missing or extra) and `runtime files differ from the frozen commit 8c01879`, because this candidate intentionally changes seven runtime files and adds one module. That verifier guards the supplementary study of v2.0.0; its evidence is not touched and is not claimed for this candidate.

## 5. What this does not show

- Nothing about any language model: not whether the CORR-01 correction works with a model, nor any accuracy, latency or cost. No T3 run was made.
- The CI jobs were not run (no push); their local equivalents were.
- The 11 restricted-asset checks and C-J01 and C-J02 are NOT_VERIFIED.
- One platform (Ubuntu x86_64, Python 3.12.3), one host, loaded; no root-user or container run.
- A scripted endpoint exercises the client, gateway, checks, approval and export; it cannot show that a model chooses a good action.

## 6. NOT_VERIFIED items, in one list

1. The 11 skipped checks listed in section 4 (restricted evaluation assets).
2. C-J01 and C-J02 on the patched contract (restricted assets); replaced by a synthetic verification that is not a substitute.
3. The four CI jobs of `.github/workflows/ci.yml` (a push is needed).

## 7. Failed, aborted and superseded attempts (kept)

| Attempt | What happened |
|---|---|
| onboarding on the first integrated candidate | `make test-fast`: 1 failed (import-boundary audit); fixed; repeated |
| qualification run on candidate `c8a44cf` | stopped by me before the suite, because new tests were to be added; its partial receipts and its onboarding are kept as `aborted_*` and `superseded_*` |
| case registration R2-T2-CASES-1 | superseded by -2 after the first scenario run showed unnamed reference columns; -1 kept |
| P0 receipt omitted from commit `6568b9a` | one ignored `*.jsonl` file; added by force in the amendment; the validator now detects it |
| two P2/P3 test assertions of mine | wrong on first run (an echoed model-proposed table name in a reply; a usage check for an invalid-JSON reply); corrected with the reason in the commit and the test |

## 8. Which historical measurements apply, and what must be re-run

No measurement is transferred. A measurement describes the build it measured.

| Historical evidence | Status on this candidate | Requalification needed |
|---|---|---|
| Everything measured on v2.0.0 or the first candidate (`I-*`, `I-CONF-*`, `I-SUP-*`) | historical, unchanged; describes v2.0.0 | none to keep it true of v2.0.0; none of it is claimed for this candidate |
| Pack, construction, retrieval, graph, reuse, state mechanisms (`F-K*`, `C-P*`, `I-E1`, `I-SUP-E12*` to `I-SUP-E15*`) | the modules are AST-identical to the baseline; mechanism untouched, not re-measured | the targeted offline tests passed (full suite); a live run would produce new rows (`R2-Q-*`), not replace old ones |
| Output contract (`C-J01`, `C-J02`, `I-CONF-C3`, CORR-01 columns of `I-SUP-E11a`) | the contract module changed | `C-J01`, `C-J02`: NOT_VERIFIED here, need the restricted assets; the CORR-01 live confirmation (G-P5-3: at least 8 overlap cases reaching a delivery) |
| Full-suite count (`C-M01`) | a different environment and a larger suite: 2274 / 11 / 1 | recorded here as its own row, not an edit of the old one |
| Metadata and provenance | changed by design | tests above; a live export must show `T3`, the model identity and the commit |

## 9. Defects found by the qualification

1. **Import-boundary violation** (P2): the new identity module imported the v1.x consultant package; `tests/test_consultation_audit.py` refused it. Found by the first integrated `make test-fast`; fixed; no live effect.
2. **A receipt missing from the P0 commit** (an ignore rule); fixed in the amendment and guarded by the validator.

The static check does not refuse a star projection (documented behaviour of the checker; the result check decides afterwards); an independent review had expected a refusal. It is recorded in the evidence gaps and was not changed.
