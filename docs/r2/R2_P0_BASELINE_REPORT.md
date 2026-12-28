# R2-P0 baseline report

> **Status: executed 2026-12-27; gates G-P0-1, G-P0-2 and G-P0-3 passed.** Modes T0 and T1 only: no model or embedding request was made, and the runtime, the tests, the dependencies and the pack were not changed. This branch (`qual/r2-p0-baseline`) holds the receipts. Raw receipts stay in the run directory outside the repository; their SHA-256 are in [R2_P0_RAW_RECEIPT_SHA256.json](R2_P0_RAW_RECEIPT_SHA256.json). Companion files: [environment manifest](R2_P0_ENVIRONMENT_MANIFEST.json), [test receipts](R2_P0_TEST_RECEIPTS/), [start-up receipts](R2_P0_STARTUP_RECEIPTS/), [acceptance matrix](R2_RELEASE_ACCEPTANCE_MATRIX.json), [gap analysis](R2_OPERATIONAL_GAP_ANALYSIS.md), [protocol](R2_QUALIFICATION_PROTOCOL.md), [plan](R2_IMPLEMENTATION_PLAN.md).

## 1. The result on one page

An external engineer who clones the public repository at `5fd97bbd222ba05d70118902711a68f305c59881`, installs the twelve pinned packages into a fresh Python 3.12 environment and runs `pytest tests` gets exactly what the project's CI gets: **2178 passed, 11 skipped, 1 xfailed of 2,190 collected**, in 16 min 44 s on a heavily loaded shared host. The consultation application starts as a served process, answers its health endpoint 0.53 s after launch, loads its first page in 3.9 s, shows the verified database and the 192-entry pack, and stops cleanly in under a second with no PostgreSQL process left behind.

The baseline also produced five facts that the repository does not state (new or upgraded findings in the [gap analysis](R2_OPERATIONAL_GAP_ANALYSIS.md): OG-04, OG-24, OG-29 to OG-31 and OG-33; OG-32 records the positive result above):

1. **The page fails if the temporary-directory path is long** (more than about 69 characters): a raw database traceback at the first session, while the health endpoint still says `ok` (OG-29, OG-30).
2. **Every served start leaves about 49 MB** of temporary files behind, even after a clean stop (OG-31).
3. **A missing PostgreSQL does not fail the tests.** With the binaries made unavailable, 131 of the 190 consultation-path tests skip, 59 pass, and pytest exits 0 (OG-04). A missing `psycopg` or `streamlit` is loud.
4. **A green public run skips the independent verification of templates** (5 tests) and 3 more consultation-path tests, so it covers 181 of the 190 consultation-path tests (OG-33).
5. **The export's provenance cannot identify the build**: none of its 29 keys names the software version, the runtime commit, the pack digest, the execution mode or the model identity, and it records `governed-llm` and `model_sql` for a scripted run (OG-24 confirmed).

**What this does not show.** Nothing about model behaviour; nothing about any platform other than Ubuntu 24.04 on x86_64; nothing about a dedicated host (timings come from a machine with a load average near 246 on 256 logical CPUs); nothing about concurrency; nothing the Python-level network audit cannot see (the database client's own traffic). Section 14 lists the limits.

## 2. Subject and identity

| Item | Value |
|---|---|
| Baseline | public `main` at `5fd97bbd222ba05d70118902711a68f305c59881` (`v2.0.0-13-g5fd97bb`), tree `f1d465f303bcb25b63332450818d0ef4de2b726a` |
| How it was obtained | `git clone https://github.com/QiaomuLi150/QueryAlchemist.git subject`, then `git checkout --detach 5fd97bb…`: a public clone, as an outside engineer would do it; `origin/main` was at the baseline when the clone was taken |
| Checkout state | clean (`git status --short` empty) after every run |
| Qualified runtime `8c01879…` | the paths `nl2sql`, `app`, `scripts`, `requirements.txt`, `requirements-dev.txt`, `pyproject.toml`, `.streamlit` and `nl2sql/knowledge/data` are **tree-identical** (content-addressed tree hashes compared across repositories, because that commit lives in the private development history). `tests`, `Makefile`, `.github` and `requirements-optional.txt` differ, as expected of later commits |
| Release `v2.0.0` (`ca4fb3b…`) | `nl2sql`, `app`, `scripts`, `requirements.txt` and `pyproject.toml` are tree-identical |
| R1 candidates | `d9e5d56` (reviewed) and `5228cfa` (corrected): `nl2sql`, `app`, `scripts`, `tests`, `.github`, `Makefile`, `requirements*.txt`, `pyproject.toml` and `.streamlit` are tree-identical to the baseline, so everything measured here applies to them for those paths and to nothing that changes them |
| Institutional pack | SHA-256 `15a41e581e13bd4ea780c9236b5de4cd793cb103439e11a51949376ffae4e20d` (the manifest in the pack directory is part of the identical tree) |

The matrix first named the R1 candidate as the subject of G-P0-1. The assignment pinned the baseline instead, and the baseline is what an outside engineer actually clones; because the paths that matter are tree-identical, nothing is lost. Receipt: [05_identity_check.txt](R2_P0_TEST_RECEIPTS/environment/05_identity_check.txt).

## 3. Environment

| Item | Value |
|---|---|
| Operating system | Ubuntu 24.04.4 LTS, Linux 6.8.0-137-generic x86_64 |
| Processor and memory | AMD EPYC 7742 64-Core Processor, 2 sockets, 2 threads per core, 256 logical CPUs; 2015 GiB total (free -g total; a shared machine, so the application and the tests never see more than a small part) |
| Load | load average 246, 175, 134 (1, 5 and 15 minutes) at the start; recorded once, at the start; not sampled during the runs |
| Storage | virtual environment and temporary directory on local ext4; the checkout and the receipts on a network file system |
| Python | 3.12.3 (`/usr/bin/python3.12`), pip 24.0; the machine's default `python3` belonged to an unrelated project's environment and was not used |
| Isolation | a new virtual environment outside every repository and every shared environment; `PYTHONNOUSERSITE=1`, `PIP_REQUIRE_VIRTUALENV=1`, an empty home directory, a short temporary directory (14 characters) |
| Network during install | PyPI reachable |
| Variables that change behaviour | none set (`NL2SQL_*`, `QA_*`, `STREAMLIT_*`, `PG*` all unset or cleared); no model endpoint configured |

The full record is [R2_P0_ENVIRONMENT_MANIFEST.json](R2_P0_ENVIRONMENT_MANIFEST.json); the frozen package list is [04_pip_freeze.txt](R2_P0_TEST_RECEIPTS/environment/04_pip_freeze.txt).

## 4. Clean installation

`pip install -r requirements-dev.txt` into the new environment with an empty download cache: exit 0 in **33.64 s** (peak memory 230 MiB), **56 packages** in all, **all 12 pins matched exactly**, `pip check` reports no broken requirements. The environment occupies 620 MB and the download cache 158 MB. PostgreSQL 16.2 comes inside the `pgserver` wheel (`postgres`, `initdb`, `pg_ctl` and `psql` present); no system PostgreSQL is needed or used. `matplotlib`, `markdown-it-py` and `playwright` are not installed by the requirement files (they are needed only for the figures, the site build and the browser tooling).

## 5. The existing regression suite

Command: `pytest tests -q -rsxX -p no:cacheprovider --junitxml=… --durations=30`, from the checkout root ([command.txt](R2_P0_TEST_RECEIPTS/full/command.txt)).

| Outcome | Count |
|---|---:|
| passed | 2178 |
| failed | 0 |
| errors | 0 |
| skipped | 11 |
| xfailed | 1 |
| unexpectedly passed | 0 |
| collected | 2,190 |

Exit code 0; pytest reports `2178 passed, 11 skipped, 1 xfailed in 1004.23s (0:16:44)`; the wall clock including start-up and teardown was 1007 s, peak memory of the pytest process 304 MiB. The CI run on the latest main (run 52162354870) reports 2,178 passed, 11 skipped, 1 xfailed in 780.65 s: **the counts are identical** and the duration is 29% longer on this loaded host, 84% of the 1,200 s workflow limit.

**The 11 skips, by reason** (the same three reasons as CI):

| Count | Reason | Where |
|---:|---|---|
| 8 | QA_ORIGINAL_ASSETS_DIR not set | `test_knowledge_pack` (1), `test_knowledge_verification` (5), `test_retrieval_stage1` (2) |
| 2 | eval/e2e30/bundle.json is intentionally absent from the clean-source distribution (restricted fixture); see release/EXCLUSIONS.md | `test_diag_live` (2) |
| 1 | acceptance catalog generator not available | `test_v121_corrections` (1) |

**The xfail** is `test_retrieval_stage1::test_known_miss_payment_amounts_by_lender_bm25f`: a known limitation recorded in the Stage 1 report (the phrase "payment amounts" ranks two other tables above `payment_transactions` under BM25F).

**Network.** The audit logged 7 loopback connections to 3 ephemeral ports (the tests' own local servers), no connection to a non-loopback host, and none to the model, embedding or reranker ports (8006, 8011, 8001, 8002). It sees Python-level sockets only (section 14).

**A failed first attempt is kept.** The first suite run used a long temporary directory and was interrupted by the operator after 61.7 s with 3 failed, 356 passed, 8 skipped, 85 errors, all from the Unix-socket limit (OG-29). It is preserved as [attempt1_INVALID_long_tmpdir](R2_P0_TEST_RECEIPTS/attempt1_INVALID_long_tmpdir/) and is not the baseline; the valid run is the second.

## 6. Consultation-specific coverage

The 17 files that exercise the v2.0.0 consultation path (`test_consultation_*`, `test_knowledge_*`, `test_release_correction_*`, `test_retrieval_stage1`; list in [consultation_files.txt](R2_P0_TEST_RECEIPTS/consultation_files.txt)) hold **190 tests: 181 passed, 8 skipped, 1 xfailed**. Two separate runs gave the same counts in 93.22 s and 88.02 s (reproduced identically), which is the length of a quick check for a newcomer (OG-28). The other 81 test modules (2,000 tests) belong to the earlier milestones and the evaluation machinery.

| File | passed | skipped | xfailed |
|---|---:|---:|---:|
| `test_consultation_app` | 2 | 0 | 0 |
| `test_consultation_a` | 13 | 0 | 0 |
| `test_consultation_b` | 14 | 0 | 0 |
| `test_consultation_c` | 13 | 0 | 0 |
| `test_consultation_audit` | 3 | 0 | 0 |
| `test_knowledge_controller` | 19 | 0 | 0 |
| `test_knowledge_pack` | 15 | 1 | 0 |
| `test_knowledge_reuse` | 14 | 0 | 0 |
| `test_knowledge_sql_lineage` | 15 | 0 | 0 |
| `test_knowledge_template_eligibility` | 2 | 0 | 0 |
| `test_knowledge_verification` | 0 | 5 | 0 |
| `test_release_correction_context` | 5 | 0 | 0 |
| `test_release_correction_projection` | 13 | 0 | 0 |
| `test_release_correction_references` | 8 | 0 | 0 |
| `test_release_correction_retrieval` | 6 | 0 | 0 |
| `test_release_correction_timeout` | 3 | 0 | 0 |
| `test_retrieval_stage1` | 36 | 2 | 1 |

The 8 skips are all restricted-asset skips: `test_knowledge_verification` runs none of its 5 tests, which is the independent verification of executable templates (a correct statement accepted, wrong ones rejected, including on perturbed copies of the data). Only `test_consultation_app` drives the page itself in the suite (2 tests, in process).

## 7. Can a missing dependency masquerade as success?

The same 190 tests, run with one dependency made unavailable at a time by an environment variable or an import stub placed outside the repository ([tools](R2_P0_TEST_RECEIPTS/tools/)):

| Dependency made unavailable | Exit code | Result |
|---|:-:|---|
| PostgreSQL binaries (`QA_PG_BIN` set to a missing path) | **0** | 59 passed, **131 skipped** ("no PostgreSQL binaries": 130) |
| `pgserver` import fails | **0** | 59 passed, **131 skipped** |
| `psycopg` import fails | 2 | collection error: loud |
| `streamlit` import fails | 2 | collection error: loud |

**A broken or missing PostgreSQL install is silent.** Every test that needs the database skips, including both tests of the consultation page, and the run is green. CI has no guard on the skip count. A guard must compare the skipped tests with the documented set (by id and reason), not forbid consultation-path skips, because 8 of the 11 expected skips are consultation-path tests (OG-04, OG-33; gate G-P1-2).

## 8. Scripted smoke without a model (T1)

One full consultation through Streamlit's `AppTest` with the scripted demo model and no endpoint: recommend, specify, extract, approve, export, guide. It completed in **3.043 s** (first page including database load 2.452 s; recommend 0.061 s; specify 0.049 s; extract 0.195 s; approve and run 0.215 s; export 0.001 s; guide 0.069 s), with no exception and no Python-level socket event.

- **Delivery.** 100 rows; the export is `dataset.csv`, `query.sql`, `specification.json`, `verification.json`, `provenance.json`.
- **Verification report.** execution established, authorization established, schema_validity no_defect, relationship_validity no_defect, arithmetic no_defect, temporal_handling no_defect, grain no_defect, population no_defect, features no_defect, projection no_defect, semantic_fidelity unestablished. The report says `semantic_fidelity: unestablished`, as it should.
- **Gateway.** 6 model requests were made by the application to its scripted model, all bounded (largest request 4978 tokens, at most 13 table names in a request).
- **Provenance (OG-24).** 29 keys. None is a software version, a runtime commit, a pack digest, an execution mode or a model identity; `path` is `governed-llm` and `origin` is `model_sql` for a run whose model is the scripted demo model, so the file alone cannot tell scripted from live. The page caption does say "scripted demo model (not a language model)" in this mode. Receipt: [scripted_smoke.json](R2_P0_STARTUP_RECEIPTS/scripted_smoke/scripted_smoke.json).

## 9. The application as a served process

Command, from the checkout root, with the scripted model (no endpoint variable) and a free port: `python -m streamlit run app/consultation_app.py --server.headless true --server.port 58955 --browser.gatherUsageStats false`.

| Observation | Value |
|---|---|
| Health endpoint (`/_stcore/health`) | 200 `ok` after 0.531 s |
| First page session (cold), headless Chromium | title and caption visible after 3.902 s, which includes creating the database, loading 10,000 rows and verifying identity and pack |
| Second session (warm) | 0.918 s |
| Page content | "Original synthetic consumer-credit database: verified (100 tables, 950 columns, 10,000 rows, 140 foreign keys)"; model caption "scripted demo model (not a language model)"; sidebar "192 entries (A/pattern 86, A/template 66, B/recipe 28, C/playbook 12)"; references off, reuse on |
| Errors | no exception banner and no console error in either session; 2 of 2 sessions clean |
| Resident memory | 54.8 MB before the first session, 200.8 MB after it (application 186 MB, PostgreSQL 15 MB), 206.3 MB after the second |
| Listening | 127.0.0.1:58955 only |
| Stop | SIGTERM, exit code 0 after 0.765 s, no forced kill; PostgreSQL stopped with it; **no orphan process** |
| Left behind | `orig-db-*` 49.3 MB and an empty `consultation-*` directory in the temporary directory (OG-31) |
| Python-level network events | none to a model or embedding endpoint |

**Negative control: a long temporary directory (111 characters).** The health endpoint still answered 200 `ok` after 0.53 s, but the first page session showed `psycopg.OperationalError: connection is bad: Unix-domain socket path … is too long (maximum 107 bytes)` with a raw traceback, in both sessions, and each attempt left 37.5 MB behind. The server itself kept running and stopped cleanly. The socket path is `<TMPDIR>/orig-db-XXXXXXXX/socket/.s.PGSQL.5432`, so the page needs TMPDIR of at most about 69 characters and the tests (deeper paths) about 57 (OG-29, OG-30). Receipts: [served_normal](R2_P0_STARTUP_RECEIPTS/served_normal/), [served_NEGATIVE_long_tmpdir](R2_P0_STARTUP_RECEIPTS/served_NEGATIVE_long_tmpdir/) (server logs, health and browser records, process tables; the two screenshots of the long-directory control are withheld because they show machine paths, as the note in that folder explains).

## 10. Findings added or upgraded

New: **OG-29** socket-path limit, **OG-30** health is not readiness, **OG-31** leftover directories, **OG-32** the baseline reproduces CI, **OG-33** a green public run skips template verification. Upgraded to observed, with the observation in the last column of the gap analysis: OG-03, OG-04, OG-11, OG-24, OG-28. Updated without a label change: OG-01, OG-06, OG-08, OG-09, OG-12, OG-18; OG-26 is resolved by the corrected R1 candidate. The statements and sources are in [the gap analysis](R2_OPERATIONAL_GAP_ANALYSIS.md), section 4.

## 11. Gates

| Gate | Result | Evidence |
|---|---|---|
| G-P0-1 | **passed** | 2178 passed, 11 skipped, 1 xfailed of 2190 collected, exit 0, in 1004.23 s on a loaded shared host (84% of the 1200 s limit; CI: 780.65 s); identical to CI; the 11 skips are the 8 + 2 + 1 documented ones; clean install 33.6 s, 12 pins matched, pip check clean |
| G-P0-2 | **passed** | served with the scripted model: health 200 after 0.53 s; first page session 3.9 s cold, 0.9 s warm, no exception banner or console error; caption verified (100 tables, 950 columns, 10,000 rows, 140 foreign keys); 192 pack entries; 201 MB resident; 127.0.0.1 only; SIGTERM exit 0 in 0.77 s; no PostgreSQL orphan. Caveats: leftover temporary directories (OG-31), health is not readiness (OG-30), TMPDIR length limit (OG-29) |
| G-P0-3 | **passed** | one scripted export inspected (dataset.csv 100 rows, query.sql, specification.json, verification.json, provenance.json): provenance has 29 keys and no software version, runtime commit, pack digest, execution mode or model identity (OG-24 confirmed); platform decision: Linux reference (AP-6) |

## 12. How to repeat this

```
git clone https://github.com/QiaomuLi150/QueryAlchemist.git subject && cd subject && git checkout --detach 5fd97bbd222ba05d70118902711a68f305c59881
/usr/bin/python3.12 -m venv VENV   # Python 3.12.x only (requires-python >=3.12,<3.13)
PIP_REQUIRE_VIRTUALENV=1 PYTHONNOUSERSITE=1 VENV/bin/python -m pip install --no-input -r requirements-dev.txt
mkdir -p /tmp/qa-p0/tmp   # keep TMPDIR short: at most about 57 characters for the tests and 69 for the application (report section 9)
env -u NL2SQL_LLM_URL -u NL2SQL_LLM_MODEL TMPDIR=/tmp/qa-p0/tmp PYTHONPATH=$PWD VENV/bin/python -m pytest tests -q -rsxX -p no:cacheprovider --junitxml=junit.xml   # expect: 2178 passed, 11 skipped, 1 xfailed
env -u NL2SQL_LLM_URL TMPDIR=/tmp/qa-p0/tmp VENV/bin/python -m streamlit run app/consultation_app.py --server.headless true --server.port 8599 --browser.gatherUsageStats false   # health: GET /_stcore/health; the page loads the database on the first session
```

Expect 2178 passed, 11 skipped, 1 xfailed (about 13 to 17 minutes), and, for the served start, a health answer within a second and a first page within a few seconds on an unloaded machine. The tools used for the audit, the smoke, the served probe and the browser probe are in [R2_P0_TEST_RECEIPTS/tools/](R2_P0_TEST_RECEIPTS/tools/); they live outside the repository and are not part of any candidate.

## 13. Attempts that failed, were aborted or were invalid (all kept)

| Attempt | What happened | Why it is not the baseline |
|---|---|---|
| suite, attempt 1 | 3 failed, 356 passed, 8 skipped, 85 errors in 61.7 s, then interrupted by the operator | a temporary directory 111 characters long made the PostgreSQL socket path 161 bytes (limit 107); a configuration fault of the run, and OG-29 |
| served, attempts 0 and 1 | the controlling script ended its own shell | a defect of the script, which matched every process whose command line named the temporary root; the application had started and answered; fixed before the recorded run |
| scripted smoke, attempt 1 | a relative-path error in the script | a defect of the script, fixed; its stderr is kept |

None of these changed the subject: the checkout was clean after every run.

## 14. Limits

- One host, shared and heavily loaded (load average about 246 on 256 logical CPUs, sampled once at the start). Every duration here is slower and more variable than on dedicated hardware, and none is a performance claim.
- One platform (Ubuntu 24.04, x86_64, Python 3.12.3) and an unprivileged user: macOS, Windows, ARM and root-user behaviour remain unevidenced (OG-08, OG-09).
- The full suite ran once validly; the consultation subset twice. Flakiness over many runs is not measured.
- The network audit is a Python-level hook (`sitecustomize`) in the processes that inherit it. It records connects and name lookups made from Python; it would not see traffic from the C library inside the database client, and it blocks nothing. The statement "no request reached a model" rests on the absence of any endpoint setting, the audit, and the absence of such a port in the loopback list.
- The browser pass used a headless Chromium of an older build than the browser library expected (no installation was made); it checked that the page rendered and showed no error banner, not usability.
- The health-endpoint and TMPDIR observations come from this version of Streamlit (1.67.0) and pgserver (0.1.4).
- The smoke exercises the scripted demo model, which covers four of nine actions (OG-19); it says nothing about whether a language model would act or write correctly.

## 15. Consequences for the plan

The matrix, protocol and plan in this branch carry them: the revised qualification gates (100% of mandatory scripted checks, zero critical violations, an 80% relaxed-computational minimum on pre-registered live cases with every attempt included, no CORR-01 recurrence on targeted probes, every mandatory capability exercised); the adopted policies AP-1 to AP-9; the corrected skip guard (G-P1-2), the page-session smoke (G-P1-1) and the setup pages (G-P1-3); two optional runtime gates awaiting the owner (G-P2-6 for the limit message, G-P2-7 for removing the directories). **Open for the owner:** D-R2-4 (the live endpoint, window and ceiling, and whether any live run is authorized), D-R2-12 and D-R2-13. P1 to P7 are not launched.

## 16. Receipts and verification

| Where | What |
|---|---|
| [R2_P0_TEST_RECEIPTS/](R2_P0_TEST_RECEIPTS/) | environment records, the full run, the two consultation runs, four negative controls, the invalid first attempt, tools; each folder lists a `SHA256SUMS` |
| [R2_P0_STARTUP_RECEIPTS/](R2_P0_STARTUP_RECEIPTS/) | the scripted smoke, the served run, the long-directory control, two aborted attempts with their reasons, the diagnostic trial |
| [R2_P0_RAW_RECEIPT_SHA256.json](R2_P0_RAW_RECEIPT_SHA256.json) | SHA-256 of every raw receipt kept outside the repository |

The copies here differ from the raw receipts only by the replacement of machine paths and account names with placeholders (`<SCRATCH>`, `<P0>`, `<HOME>`, `<user>`). `python docs/r2/validate_r2_planning.py` checks the matrix, the documents, the folder hashes and that no machine-specific text remains.
