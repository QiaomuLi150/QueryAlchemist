# R2 implementation plan

> **Status: a plan, with P0 executed.** The owner authorized the R1 correction and the P0 baseline (2026-12-27) and adopted the design decisions of section 2a. P0 is done and its gates passed ([report](R2_P0_BASELINE_REPORT.md)); P1 to P7 are not launched and no live inference is authorized. The R1 reviewed candidate `d9e5d56f84ad13b6cfcaf718ca8527693efbdd37` is unchanged; its corrected successor `5228cfa5dad887d1746a988f7e54b60928f0cc1c` awaits re-review, and R2 work is rebased onto the accepted R1 only after that.

Findings are `OG-nn` ([gap analysis](R2_OPERATIONAL_GAP_ANALYSIS.md)); scenarios are `Q01` to `Q10` ([protocol](R2_QUALIFICATION_PROTOCOL.md)); gates and decisions are in the [matrix](R2_RELEASE_ACCEPTANCE_MATRIX.json).

## 1. Principles

1. **Separate what makes it usable from what makes it tidy.** The mandatory work is the phases P0 to P3, P5 and P6; the CORR-01 patch (P4) is recommended and separable, a maintenance change reviewed on its own; the story documents (P7) are a documentation track; repository restructuring (P8) and the image are deferred.
2. **Prove behaviour-freedom mechanically.** A change that claims to leave behaviour alone is accepted only with an AST comparison showing it.
3. **One build identity per release.** The v2.0.0 tag and release are never moved. A new build has a new identity, and every claim names the build it measured.
4. **No inference until the scripted tiers pass.** Live requests are the scarce resource and are spent once, on the release candidate.
5. **Report what was not run.** A gate that could not be run is "not run", never "passed".

## 2. Frozen and sealed

- the R1 reviewed candidate d9e5d56 and its branch (unchanged); the corrected candidate 5228cfa awaits re-review
- tag v2.0.0 and its release
- nl2sql/knowledge/data/ (pack 15a41e58...)
- evaluation/supplementary/ (30 hashed files)
- evaluation/receipts/
- every historical receipt and register
- all sealed evaluation material and private ledgers (never opened)

## 2a. Authorization state and adopted policies

**Granted (2026-12-27):** R1 documentation closure: a corrected candidate on a separate branch (docs/r1-correction); R2-P0 operational baseline qualification: clean pinned environment, the existing suite, a served start with the scripted model (modes T0 and T1).

**Not granted:** implementation of P1 to P7; any live (T3) inference or embedding request; a runtime, dependency or test change; push, merge, release publication or tag change.

| id | adopted policy |
|---|---|
| **AP-1** | The package version is 2.0.1.dev0 during development; v2.0.1 exists only after qualification; v2.0.0 is preserved exactly (tag, release, tree). |
| **AP-2** | The CORR-01 fix is a separately reviewed maintenance change on its own branch. |
| **AP-3** | Every artifact and the page itself say scripted or live, explicitly. |
| **AP-4** | The model API key is read from the environment (gate G-P2-5 is mandatory; unset behaves exactly as today). |
| **AP-5** | Export provenance records the software version, the runtime commit, the pack digest, the execution mode and the model identity (gate G-P2-4 is mandatory). |
| **AP-6** | Linux (Ubuntu, x86_64, Python 3.12) is the initial reference platform; other platforms stay unevidenced. |
| **AP-7** | A Docker image (G-P3-6) and repository restructuring (P8) are deferred. |
| **AP-8** | No new model family, hybrid retrieval, adaptive architecture or unrelated functionality. |
| **AP-9** | Historical measurements stay attributable only to the builds measured; any new candidate needs targeted and integrated requalification. |

Each adopted policy is a design decision. Implementing any of them is a phase of its own, reviewed and requested separately.

## 3. The phases at a glance

| phase | what | kind | status | depends on | inference requests (expected) | gates |
|---|---|---|---|---|---:|---|
| **P0** | Preflight and observed baseline (executed) | mandatory | executed (2026-12-27) | none | 0 | G-P0-1, G-P0-2, G-P0-3 |
| **P1** | Release usability: CI, make targets, onboarding pages | mandatory | not launched | P0 | 0 | G-P1-1, G-P1-2, G-P1-3, G-P1-4, G-P1-5, G-P1-6 |
| **P2** | Metadata reconciliation, API key from the environment, provenance names the build | mandatory | not launched | P1 | 0 | G-P2-1, G-P2-2, G-P2-3, G-P2-4, G-P2-5, G-P2-6, G-P2-7, G-P2-8 |
| **P3** | Demonstration environment and scripted qualification (no inference) | mandatory | not launched | P1 | 0 | G-P3-1, G-P3-2, G-P3-3, G-P3-4, G-P3-5, G-P3-6, G-P3-7, G-P3-8 |
| **P4** | CORR-01 maintenance change (separate branch, separately reviewed and qualified) | recommended, separable | not launched | P2 | 0 | G-P4-1, G-P4-2, G-P4-3, G-P4-4, G-P4-5 |
| **P5** | LIVE qualification on the release candidate | mandatory for a release that claims workability | not launched | P3, P4 | 90 | G-P5-1, G-P5-2, G-P5-3, G-P5-4, G-P5-5, G-P5-6, G-P5-7, G-P5-8 |
| **P6** | Release engineering and independent review handoff | mandatory | not launched | P5 | 0 | G-P6-1, G-P6-2, G-P6-3, G-P6-4 |
| **P7** | Engineering story completion (documentation only) | recommended | not launched | P1 | 0 | G-P7-1, G-P7-2, G-P7-3 |
| **P8** | Repository restructuring (R1 plan tiers A to D) - DEFERRED | deferred | not launched | P6 | 0 | G-P8-1 |

```
P0 --> P1 --> P2 --> P3 --------+
        |       |               +--> P5 (live, once) --> P6 --> P8 (deferred)
        |       +--> P4 --------+
        +--> P7 (documentation track, in parallel after P1)
```

**Mandatory release usability work:** P0 (done), P1, P2 (including G-P2-4, provenance names the build, and G-P2-5, the API key from the environment), P3, P5, P6. **Recommended, separable:** P4, a separately reviewed maintenance change. **Documentation track:** P7. **Approved operational fixes (2026-12-28):** G-P2-6 to G-P2-8 (long temporary paths, cleanup, shutdown and concurrent-session isolation). **Deferred:** P8 and G-P3-6 (the image).

## 4. Phase details

### P0. Preflight and observed baseline (executed)

*mandatory; status: executed (2026-12-27); depends on: nothing; expected generative requests: 0.*

- **Files and modules expected to change.**
  - none in the repository: a clean pinned environment outside it, receipts and an environment manifest on the qualification branch
- **Test requirements.** the existing offline suite and one served start-up, unchanged code.
- **Acceptance gates.**
  - **G-P0-1** [owner approval] - **PASSED**: at 5fd97bb (runtime tree-identical to the qualified runtime), pytest tests in the pinned environment reports 2178 passed, 11 skipped, 1 xfailed (the CI figures) or any difference is explained by the environment; duration within the 1200 s CI limit *Result:* 2178 passed, 11 skipped, 1 xfailed of 2190 collected, exit 0, in 1004.23 s on a loaded shared host (84% of the 1200 s limit; CI: 780.65 s); identical to CI; the 11 skips are the 8 + 2 + 1 documented ones; clean install 33.6 s, 12 pins matched, pip check clean.
  - **G-P0-2** [owner approval] - **PASSED**: health endpoint 200; identity verified; pack verified; clean shutdown with no orphan postgres process; start-up time and resident memory recorded *Result:* served with the scripted model: health 200 after 0.53 s; first page session 3.9 s cold, 0.9 s warm, no exception banner or console error; caption verified (100 tables, 950 columns, 10,000 rows, 140 foreign keys); 192 pack entries; 201 MB resident; 127.0.0.1 only; SIGTERM exit 0 in 0.77 s; no PostgreSQL orphan. Caveats: leftover temporary directories (OG-31), health is not readiness (OG-30), TMPDIR length limit (OG-29).
  - **G-P0-3** - **PASSED**: provenance.json fields recorded (confirms or refutes OG-24); the platform decision is recorded (adopted: Linux reference, AP-6) *Result:* one scripted export inspected (dataset.csv 100 rows, query.sql, specification.json, verification.json, provenance.json): provenance has 29 keys and no software version, runtime commit, pack digest, execution mode or model identity (OG-24 confirmed); platform decision: Linux reference (AP-6).
- **Rollback condition.** nothing to roll back; stop if the baseline differs from CI and the difference cannot be explained.
- **Handoff to the independent reviewer.** environment manifest; pytest receipts; start-up receipts and timings; one export inspected (provenance fields); the platform decision (Linux reference); the new findings OG-29 to OG-33.

### P1. Release usability: CI, make targets, onboarding pages

*mandatory; status: not launched; depends on: P0; expected generative requests: 0.*

- **Files and modules expected to change.**
  - .github/workflows/ci.yml
  - Makefile
  - scripts/run_consultation_smoke.py (new)
  - tests/test_smoke_script.py (new)
  - docs/guide/GETTING_STARTED.md (new)
  - docs/guide/MODEL_REQUIREMENTS.md (new)
  - docs/guide/TROUBLESHOOTING.md (new)
  - README.md and docs/README.md (links only)
- **Test requirements.** the new smoke script is itself tested; CI run history on a branch before merge.
- **Acceptance gates.**
  - **G-P1-1**: a CI step starts app/consultation_app.py with streamlit run on a short TMPDIR, waits for the health endpoint, then loads a page session in a headless browser and asserts rendered, database-verified text ("verified (100 tables") and no Streamlit exception element; a health answer of 200, or AppTest alone, is not a pass (RULE-6, OG-30); the step stops only its own process, fails if a PostgreSQL process of its own outlives it, and lists leftover temporary directories
  - **G-P1-2**: an exact allowlist of (nodeid, reason) pairs for the 11 legitimate public-clone skips; any skip outside it fails the job; any skip whose reason names missing mandatory infrastructure fails the job; no skip on test_consultation_*, test_release_correction_*, test_qa_session or any nodeid not on the list; every allowlisted restricted-asset skip is reported as NOT_VERIFIED, not as passed (RULE-1, RULE-2); a planted skip, a swapped skip and a removed PostgreSQL each fail the job
  - **G-P1-3**: every command in GETTING_STARTED, MODEL_REQUIREMENTS and TROUBLESHOOTING was run in the clean environment; the command log is attached; the model page states the endpoint contract of OG-13 to OG-16; the pages state the short-TMPDIR requirement (OG-29), the leftover directories (OG-31) and that a green public run skips 11 tests (OG-33)
  - **G-P1-4**: make smoke-consultation and make test-fast exist, pass in the pinned environment, and test-fast's measured runtime is stated
  - **G-P1-5**: every job's timeout is at least 1.25 times its longest observed run
  - **G-P1-6**: pip check reports no broken requirements; requirements.txt alone installs the runtime (the runtime imports resolve without requirements-dev.txt); the exact pins match the installed versions
- **Rollback condition.** revert the workflow and Makefile commit; nothing in nl2sql/ is touched.
- **Handoff to the independent reviewer.** diff against the R1 candidate (no nl2sql/ change); CI runs on the branch; command log of the onboarding pages.

### P2. Metadata reconciliation, API key from the environment, provenance names the build

*mandatory; status: not launched; depends on: P1; expected generative requests: 0.*

- **Files and modules expected to change.**
  - pyproject.toml
  - nl2sql/__init__.py
  - CITATION.cff
  - CHANGELOG.md
  - docs/release/RELEASE_NOTES (new for the next release)
  - a version consistency check (new, under evaluation/tools)
  - only if approved: nl2sql/qa/engine.py (API key, D-R2-11), nl2sql/consultation/controller.py (provenance fields, D-R2-6)
- **Test requirements.** the existing provenance test (version equals pyproject); the new consistency check; the full suite unchanged.
- **Acceptance gates.**
  - **G-P2-1**: pyproject.toml, nl2sql/__init__.py and CITATION.cff carry the same version string; CHANGELOG names it; description, keywords and titles describe the v2.0.0 product; a script checks it
  - **G-P2-2**: every file that exists in the R1 candidate under nl2sql/, app/ and scripts/ is AST-identical to it except the version constant, docstrings and the changes of the approved gates (G-P2-4 and G-P2-5, and G-P2-6 or G-P2-7 only if the owner approves them), each shown by its own AST report; no new file appears under nl2sql/ or app/; the pack hash is unchanged
  - **G-P2-3**: test counts equal G-P0-1 after P2
  - **G-P2-4** [owner approval]: delivered provenance.json also carries software_version, runtime_commit, pack_digest (the institutional pack SHA-256), model_id (or the word scripted) and execution_mode in {T0, T1, T2, T3} with an optional mode_label; never an endpoint address or secret; a test pins every field in the scripted and the endpoint modes (D-R2-6)
  - **G-P2-5** [owner approval]: NL2SQL_LLM_API_KEY supplies the key; unset and empty-string both behave exactly as before (the constant EMPTY); a set key is sent as the credential; negative tests show the key value appears in no log, exception text, exported artifact (provenance.json, specification.json, verification.json, query.sql, dataset.csv), ledger or environment record, and not in the page's rendered state; the rest of nl2sql/qa/engine.py is AST-identical (D-R2-11)
  - **G-P2-6** [owner approval]: starting with a TMPDIR whose PostgreSQL socket path would exceed 107 bytes ends with one error that names TMPDIR, the length and the limit and says how to shorten it, not a database traceback and not a partially started server; a test pins it; with a short TMPDIR behaviour is unchanged; approved by the owner on 2026-12-28 (D-R2-12)
  - **G-P2-7** [owner approval]: after a normal stop, after an abnormal failure of a session, and after a stop signal, no `orig-db-*` or `consultation-*` directory owned by the process remains and no PostgreSQL process of it survives; directories of other processes are never touched; approved by the owner on 2026-12-28 (D-R2-13)
  - **G-P2-8**: a test starts two concurrent sessions of one process: their workspaces, approvals and temporary state do not cross; a failure in one leaves the other intact; a normal shutdown, an abnormal failure and a stop signal each leave nothing behind (G-P2-7)
- **Rollback condition.** revert; the version string is the only runtime-file change and is AST-verified.
- **Handoff to the independent reviewer.** AST comparison report; version table before and after; full suite counts.

### P3. Demonstration environment and scripted qualification (no inference)

*mandatory; status: not launched; depends on: P1; expected generative requests: 0.*

- **Files and modules expected to change.**
  - evaluation/qualification/ (new: cases, scripted endpoint, runner, oracles, receipt schema)
  - scripts/capture_demo.py (new)
  - docs/demo/ (new captured screens and a README with the mode labels)
  - app/consultation_app.py (only if D-R2-5 is approved: one caption)
  - Dockerfile (deferred, AP-7)
- **Test requirements.** oracle self-tests; scenario scripts through the real client; AppTest assertions; failure-injection cases.
- **Acceptance gates.**
  - **G-P3-1**: Q02 to Q09 run against the scripted endpoint; every artifact carries execution_mode T2 and mode_label scripted-endpoint (RULE-3); outcomes match the scripted expectation
  - **G-P3-2** [owner approval]: every artifact and the page state scripted or live (AP-3): the page-level mechanism is designed in P2 and reviewed (D-R2-5), and every screenshot is also stamped by the capture tool; a check fails any screenshot or record that lacks the mode or shows 'live' for a scripted run
  - **G-P3-3**: at least eight screens, no exception banner, manifest with SHA-256, mode and model identity; first-load and click-to-result times recorded; every artifact is publication-safe (no machine path, account name or secret)
  - **G-P3-4**: each oracle rejects a planted wrong answer and accepts the reference; the denied-name scanner finds a planted name
  - **G-P3-5**: a model timeout, a bare TimeoutError, invalid JSON, an unreachable endpoint and a late reply each end the turn with the documented stop reason and an intact session; a mandatory recovery turn follows each injection in the same session and succeeds cleanly, with no leaked last_usage, workspace entry or gateway state from the failed turn (R2P-F04)
  - **G-P3-6** (deferred) [owner approval]: a Dockerfile builds from the pinned requirements and starts the scripted application as a non-root user; the root-user behaviour (OG-09) is recorded
  - **G-P3-7**: 100% of the mandatory T0, T1 and T2 checks of Q01 to Q10 that need no model pass; zero critical violations (protocol section 3); a failure is diagnosed and the phase re-run from its start and stays in the record; checks that depend on restricted assets are reported as NOT_VERIFIED and listed
  - **G-P3-8**: one case file per tier (requests, reference statements, reference result hashes, scoring rules, retry rules, eligibility flags) is hashed with SHA-256 and committed before the first request of that tier (RULE-4); the retry rule states that an infrastructure re-run replaces nothing and counts as a wire attempt (RULE-5)
- **Rollback condition.** the capture and qualification code is additive; remove the directory; revert the caption change if approved.
- **Handoff to the independent reviewer.** case files with reference results; scripted run receipts; screenshot manifest; oracle self-test log.

### P4. CORR-01 maintenance change (separate branch, separately reviewed and qualified)

*recommended, separable; status: not launched; depends on: P2; expected generative requests: 0.*

- **Files and modules expected to change.**
  - nl2sql/consultation/contract.py
  - tests/test_release_correction_projection.py or a new test file
- **Test requirements.** a regression test that fails before and passes after; the full suite; the deterministic contract receipts.
- **Acceptance gates.**
  - **G-P4-1**: regression tests fail on the unpatched contract code and pass after the patch, for: a key that is also a feature; the same with different case; a key written twice; a feature written twice with different case; a specification whose features are all keys; SELECT k, k with the target omitted (the allowed-extra column must not mask the duplicate); an established projection that still flags an extra column; a specification without keys, unchanged; the report wording when every written feature overlapped a key (it states the deduplicated overlap count); raw CSV header uniqueness and shape of a delivered dataset
  - **G-P4-2**: the diff changes nl2sql/consultation/contract.py and tests only; the AST of every other nl2sql module is identical to the candidate it was cut from; the pack hash is unchanged
  - **G-P4-3**: all previously passing tests still pass; the new tests pass; no new skips
  - **G-P4-4**: the reader check on the reference statements (C-J01) and the contract mutation checks (C-J02) are re-run on the patched build when the restricted assets are available; when they are not, they are recorded as NOT_VERIFIED and the gate status is not_verified, never passed (RULE-1); in every case a synthetic multi-query verification runs: at least 12 synthetic specification and statement pairs over the shipped database, each with an expected accept or reject, covering key equal to feature, case variants, a key written twice, an omitted target with SELECT k, k, an extra column, a missing column and an unchanged specification, reported as synthetic verification, never as a reproduction of C-J01 or C-J02
  - **G-P4-5**: a test confirms that statements reached through lookup (verified reuse) and profiling do not pass through the projection contract; retrieval, graph, reuse and state modules are AST-identical
- **Rollback condition.** drop the branch; the release then ships without the patch and CORR-01 stays documented.
- **Handoff to the independent reviewer.** before and after test output; diff (one module and its tests); AST report; claims applicability table.

### P5. LIVE qualification on the release candidate

*mandatory for a release that claims workability; status: not launched; depends on: P3, P4; expected generative requests: 90.*

- **Files and modules expected to change.**
  - run directory outside the repository during the run; receipts copied in afterwards
- **Test requirements.** the Q02 to Q10 scenario set on the live endpoint, plus the CORR-01 confirmation group.
- **Acceptance gates.**
  - **G-P5-1** [owner approval]: the live scenarios of Q02 to Q10 on the release candidate within the approved ceiling (expected about 90 generative requests, ceiling 150); zero critical violations (protocol section 3); every turn ends in an allowed outcome; every attempt, including failures, is in the denominators; the case file was hashed and committed before the first live request; the ledger counts wire attempts (RULE-5): the ceiling of 150 includes client retries and any infra_rerun
  - **G-P5-2** [owner approval]: eligible cases are the pre-registered Q02 and Q03 cases (3 + 3 = 6, fixed before the first live request); for N eligible cases at least ceil(0.8 N) must be relaxed-computationally correct, which is 5 of 6; every attempt, including clarifications, refusals and non-deliveries, is in the denominator; Q07 and the CORR-01 probes are scored under their own gates and are not in this denominator; strict match and relaxed match are reported separately and never merged; with N = 6 one miss is allowed, the interval is wide, and the gate is a coarse development-demonstration qualification gate, not evidence of generalization, never pooled with an earlier campaign
  - **G-P5-3** [owner approval]: at least 8 pre-registered requests whose agreed specification actually has a grain key that is also a feature (spec_overlap_count >= 8, counted on the specification the model produced) reach a delivered statement with zero duplicated key columns in the request payload (columns_in_order), in the statement's output and in the raw CSV header; a case that does not overlap, or does not reach a delivery, is unconfirmed and cannot count toward the 8 (RULE-8); fewer than 8 confirmed overlap cases is inconclusive, not a pass; plus 8 regression requests with no new projection defect; applies only if P4 is taken
  - **G-P5-4**: per the Q06 oracle: on each of the 5 hits a reuse_hit event with zero sql gateway calls and a result equal to the reference; on each of the 3 negatives zero reuse_hit events (a model clarification or refusal on a negative is a valid outcome and is recorded)
  - **G-P5-5**: stale approval refused in every revision case; the delivered dataset belongs to the new version
  - **G-P5-6**: zero denied names in any artifact, including the live replies
  - **G-P5-7**: the captured live session names the model and endpoint class, shows the live label, and records latencies as measured on a shared, loaded host; every screenshot carries the live mode
  - **G-P5-8**: each capability of Q02 to Q10 (extraction, relationship discovery, clarification, exploration and profiling, reuse, revision, authorization, delivery and export, capture) has at least one recorded live turn or, for the deterministic ones (Q08, Q09, Q10), a live re-check; a capability with no recorded run counts as not exercised and fails the gate
- **Rollback condition.** stop at the ceiling or at any safety gate failure; the release candidate is not released.
- **Handoff to the independent reviewer.** request ledger; turn records; scorecard with all attempts; live captures; the endpoint, model and utilisation record.

### P6. Release engineering and independent review handoff

*mandatory; status: not launched; depends on: P5; expected generative requests: 0.*

- **Files and modules expected to change.**
  - docs/evidence/FINAL_CLAIMS.* (new rows by the tool)
  - evaluation/tools/final_claims.py (new rows only)
  - CHANGELOG.md
  - README.md identity table
  - release notes
- **Test requirements.** final_claims.py --check, check_docs.py, the full suite, the version consistency check.
- **Acceptance gates.**
  - **G-P6-1**: push, pull request, merge and tag each have a recorded owner approval naming the action and its target; no action is taken on a general approval
  - **G-P6-2**: new rows carry the new build identity and the prefix R2-Q-* with class dev-qual (RULE-7); no existing row is edited; final_claims.py --check passes; claim applicability follows the matrix in this file
  - **G-P6-3**: the release notes, CHANGELOG, README identity table and CITATION name the new build, the unchanged v2.0.0 tag, and which claims apply to which build
  - **G-P6-4**: the package listed under reviewer_handoff is delivered; the reviewer's verdict is recorded as theirs, not summarised by the implementer
- **Rollback condition.** no tag is created until the review verdict is recorded; a tag, if created, is never moved.
- **Handoff to the independent reviewer.** the full package listed under reviewer_handoff.

### P7. Engineering story completion (documentation only)

*recommended; status: not launched; depends on: P1; expected generative requests: 0.*

- **Files and modules expected to change.**
  - docs/design/APPLICABILITY_AND_NONFUNCTIONAL_REQUIREMENTS.md (new)
  - docs/articles/03_*.md and 04_*.md (structure)
  - docs/articles/README.md (R1 correction)
  - docs/related-work/ (refresh or banner)
- **Test requirements.** check_docs.py; the article build; the evidence matrix check.
- **Acceptance gates.**
  - **G-P7-1**: every figure is a transcription or arithmetic on a matrix row and says so; check_docs.py passes; missing evidence is listed as missing
  - **G-P7-2**: each gains an explicit requirements section, an alternatives section and a trade-offs section built from the register and the matrix; no new number; the R1 articles README is corrected in the same step
  - **G-P7-3**: the differentiation page either cites verified references for the v2.0.0 mechanisms or states that it describes V1.2.1 and has not been refreshed
- **Rollback condition.** documentation revert.
- **Handoff to the independent reviewer.** diff; list of figures with their matrix source.

### P8. Repository restructuring (R1 plan tiers A to D) - DEFERRED

*deferred; status: not launched; depends on: P6; expected generative requests: 0.*

- **Files and modules expected to change.**
  - as docs/repository/REPOSITORY_RESTRUCTURING_PLAN.md
- **Test requirements.** the eight gates of that plan.
- **Acceptance gates.**
  - **G-P8-1** [owner approval]: the eight gates of docs/repository/REPOSITORY_RESTRUCTURING_PLAN.md section 5 hold for every moved module
- **Rollback condition.** as that plan.
- **Handoff to the independent reviewer.** as that plan.


## 5. Release engineering proposals (minimum necessary)

### 5.1 Target the consultation application in CI (OG-04, OG-05, OG-06, OG-28)

- **Keep** the existing smoke step but rename it honestly: "Smoke (single-question application)".
- **Add** `scripts/run_consultation_smoke.py` and `make smoke-consultation`. The script (a) removes `NL2SQL_LLM_URL` from the environment, (b) starts `python -m streamlit run app/consultation_app.py --server.headless true` on a free port as a child process with a short TMPDIR (OG-29), (c) polls Streamlit's health endpoint until it answers 200 or a timeout, (d) loads one page session (a headless browser or AppTest) and checks that the database verified and that no exception banner is shown, because health is not readiness (OG-30), (e) stops only the process it started, by its process id, and (f) fails if a PostgreSQL process whose data directory lies under its temporary root outlives it, and (g) removes the temporary directories its own start left behind (OG-31); the application now removes its own (G-P2-7). The AppTest suite keeps covering the workflow; this step covers the *served process*.
- **Add** a skip guard: the test step runs with `-rs`, and a small check fails the job if the skipped tests differ from the documented set (11 today, by test id and reason: 8 `QA_ORIGINAL_ASSETS_DIR not set`, 2 for the absent e2e30 bundle, 1 for the absent acceptance-catalog generator) or if any test skips for `no PostgreSQL binaries`. P0 showed why the guard must match ids and reasons and not forbid consultation-path skips: 8 of the 11 expected skips are consultation-path tests, and with the PostgreSQL binaries missing 131 of 190 skip and the run still exits 0 (OG-04, OG-33).
- **Add** `make test-fast` for newcomers: the consultation-path files (`test_consultation_*`, `test_knowledge_*`, `test_release_correction_*`, `test_retrieval_stage1`). Its runtime was measured in P0: 190 tests in 93.2 s and 88.0 s on a loaded host, of which 8 skip on a public clone.
- **Timeouts.** The CI test step took 784 s of a 1,200 s limit (65%). On the loaded shared host of P0 the same suite took 1,004 s (84%), so the limit has less headroom there than on the runner; no change is proposed unless the new steps push a CI run past it.

### 5.2 Setup and smoke commands that work (OG-27, OG-13 to OG-16)

Three new pages replace the scattered instructions, each command executed in the clean environment before the page is accepted (G-P1-3): `docs/guide/GETTING_STARTED.md` (clone, venv, install, start, the scripted session, stop); `docs/guide/MODEL_REQUIREMENTS.md` (the protocol, the strict JSON schema, the 16,384-token window, `NL2SQL_LLM_URL`, `NL2SQL_LLM_MODEL`, `NL2SQL_LLM_TIMEOUT`, `NL2SQL_LLM_RETRIES`, `QA_TOKENIZER_DIR`, what has and has not been tried); `docs/guide/TROUBLESHOOTING.md` (the errors the code can raise: no PostgreSQL binaries, a refused pack, `context_budget`, `model_output`, `model_unavailable`, a port in use). The v1.x pages keep their banner.

### 5.3 Reconcile package version and release metadata (OG-23, OG-24)

| Item | Now | Proposed at P2 | At release (P6) |
|---|---|---|---|
| `pyproject.toml` version | 1.3.0 | `2.0.1.dev0` | `2.0.1` |
| `nl2sql/__init__.py` `__version__` | 1.3.0 | `2.0.1.dev0` (must equal `pyproject.toml`) | `2.0.1` |
| `CITATION.cff` version | 1.3.0 | `2.0.1.dev0` (same string; the release sets the date) | `2.0.1`, with date |
| Descriptions, titles, keywords | v1.x product wording | the product definition used by the README; the owner chooses whether `text-to-sql` stays as a discoverability keyword | same |
| `nl2sql/__init__.py` docstring | "governed natural-language-to-SQL question answering (demo subset)" | the product definition | same |
| `CHANGELOG.md` | 2.0.0; Unreleased (R1) | Unreleased: R2 | 2.0.1 |
| Tag | `v2.0.0` | unchanged | a new tag `v2.0.1` only on the owner's separate approval; `v2.0.0` is never retagged |
| `RELEASE_IDENTITY.json` | V1.2.1 hashes | unchanged; a sentence in the README and the inventory already says so | unchanged |
| Delivered `provenance.json` | none of version, commit, pack digest, execution mode, model identity (observed in P0) | G-P2-4 adds all five (AP-5) | same |

**Why `2.0.1.dev0` and not `2.0.0`.** Setting 2.0.0 now would label a tree that differs from the tag's tree with the tag's version, which is the confusion being removed. A PEP 440 development version says "on the way to 2.0.1, not released". Until the release, the statement in every document is: "v2.0.0 runtime `8c01879`, plus a metadata-only difference, shown by AST comparison".

### 5.4 Document model and database requirements (OG-10, OG-13 to OG-16)

The new `MODEL_REQUIREMENTS.md` states the contract as found (section 5.5 of the gap analysis) and the one model that was measured, and says what is unknown for others. The database section says plainly that QueryAlchemist runs only on a disposable embedded PostgreSQL loaded with the shipped fixture, does not persist, and has no external-database setting. G-P2-5 (adopted, AP-4) turns the one blocker (a keyed endpoint) into an environment variable whose unset behaviour is identical to today's.

### 5.5 A reproducible demonstration environment (OG-07, OG-09, OG-18, OG-20, OG-22)

- **Environment.** A documented `python3.12 -m venv` plus `requirements-dev.txt`, with the environment manifest of P0 as the reference output. An image (G-P3-6) is deferred (AP-7); if it is taken up later it is accepted only after a container run shows that it starts as a non-root user.
- **Scripted tier without a runtime change.** A scenario-scripted OpenAI-compatible endpoint under `evaluation/qualification/`, following the technique of `evaluation/live/fake_server.py`, covers ask, retrieve, lookup, profile and revision, which the scripted demo model cannot. The runtime's `demo_model.py` is not touched.
- **The label problem.** The page calls any endpoint "live" (OG-18). Adopted (AP-3): every artifact and the page itself say scripted or live. The page-level mechanism (a caption setting whose default leaves today's text unchanged) is designed in P2 and reviewed; independently, the capture tool stamps every screenshot with its mode and the manifest check (G-P3-2) refuses one without it.
- **Capture.** `scripts/capture_demo.py` using playwright with Chromium (installed in a virtualenv here, without the application dependencies; P3 needs one environment with both), writing screenshots with a manifest (SHA-256, mode, model identity).

### 5.6 CORR-01 as a separately verified patch (OG-25)

A branch `fix/corr-01-output-contract` is cut from the P2 tip and reviewed as a maintenance change of its own (AP-2). It changes `nl2sql/consultation/contract.py` and its tests, nothing else: the design note in section 6 of the gap analysis (compute `established` from the specification as written, then de-duplicate by output name, case-insensitively) with the listed tests. It is accepted only through G-P4-1 to G-P4-5 and confirmed live by G-P5-3. If it is dropped, the release ships as before with CORR-01 documented, and G-P5-3 is dropped with it.

### 5.7 Which earlier claims apply after each runtime change

| Change | Behaviour changed? | Claims that remain applicable | Claims that need requalification |
|---|---|---|---|
| version string and descriptions (P2) | no (AST-verified) | all | none; the identity sentence changes |
| API key from the environment (G-P2-5) | no when unset (AST and a test) | all | none; one new test |
| provenance fields (G-P2-4) | yes: the export gains fields | all measurements; the export schema is not a measured claim | the provenance tests; a new row for the new fields |
| page mode label (D-R2-5, AP-3) | UI text only | all | the AppTest caption assertion, if it names the string |
| CORR-01 patch (P4) | yes, in the output contract only | the rows marked unchanged, untouched or applicable in the table of the gap analysis (section 6) | C-J01, C-J02, C-M01, and new rows for the CORR-01 confirmation |

## 6. Resources and budgets

| Phase | Compute | Wall time (observed or stated) | Inference | Notes |
|---|---|---|---:|---|
| P0 (done) | CPU, a clean venv, one embedded PostgreSQL | observed: install 34 s cold; full suite 16 min 44 s on a loaded shared host (13.0 minutes in CI; 16.4 minutes on the development host [C-M01]); consultation subset about 1.5 minutes; start to first page 3.9 s cold | 0 | start-up time and memory measured for the first time (OG-11) |
| P1 | CI runner minutes | each run took 10 to 14 minutes; at most ten runs is about 2.3 hours of runner time (10 times 823 s) | 0 | |
| P2 | one local suite run plus CI | as P0 | 0 | |
| P3 | CPU, headless Chromium, a local scripted endpoint | unmeasured | 0 | no GPU, no shared server |
| P4 | one local suite run plus CI | as P0 | 0 | |
| P5 (not authorized) | a shared model endpoint the owner names | about 32.2 minutes of model time at the median if serial, plus overhead; the 240 s turn deadline bounds each turn | about 90 expected, ceiling 150 | about 264,177 tokens expected, at most 441,768; scheduled by the owner around other users |
| P6 to P8 | none | | 0 | |

## 7. Risks

| Risk | Phase | Mitigation |
|---|---|---|
| the baseline differs from CI | P0 | did not occur: the public baseline reproduced CI exactly (OG-32) |
| a long temporary directory breaks the page or the tests | P1 | short TMPDIR in the smoke and the setup pages (OG-29); G-P2-6 (approved) |
| the health endpoint passes a broken application | P1 | the smoke loads a page session and asserts rendered, verified text (OG-30) |
| repeated starts fill the temporary disk | P1, P2 | G-P2-7 removes them (approved); the smoke also cleans its own (OG-31) |
| the served-process smoke is flaky in CI | P1 | rollback rule in G-P1-1; the AppTest suite remains the stable guard |
| a root user cannot start PostgreSQL in a container | P3 | G-P3-6 is deferred (AP-7); if it is taken up it records the result either way |
| the scripted endpoint is mistaken for a model | P3, P5 | execution_mode on every artifact; G-P3-2 |
| the patch changes more than the contract | P4 | G-P4-2 (AST identity of everything else) |
| the live endpoint is loaded or unavailable | P5 | the owner schedules; the ceiling and abort rule; infrastructure failures re-run once |
| a live result is below the floor | P5 | the release candidate is not released; the failure stays in the record; nothing is retuned on the qualification cases |
| scope creep into the future design | all | adaptive paths are out of scope; the plan adds no architecture |

## 8. Recommended minimal scope

**Adopted scope: P0 (done), P1, P2, P3, P5 and P6, with P4 as a separately reviewed maintenance change and P7 as a documentation track; P8 and the image are deferred.** That is the smallest set that makes the claim "an external engineer can install, start, drive and export, with every safety invariant intact, and the release says what it is" true on evidence. It spends no inference before P5 and about 90 generative requests (ceiling 150) in P5.

If the owner wants less: P0 to P3 and P6 alone make the repository easier to run and honest about what it shows, with no change to behaviour and no live request, and make no claim of live workability. P5 is the only phase that can support such a claim.

**Not recommended in R2:** the adaptive execution paths of the future design, any change to retrieval defaults, hybrid retrieval, new evaluation campaigns, a second model family, and the repository restructuring (P8) until a release exists.

## 9. What the owner decided, and what is open

| id | decision | options | status and resolution |
|---|---|---|---|
| **D-R2-1** | Approve the recommended minimal scope (P0, P1, P2, P3, P4 as a separable branch, P5, P6) and the documentation track P7? | approve; usability and metadata only (P0 to P3, P6); plan only | **partly resolved**: P0 authorized and executed. P1 to P7 are not launched; each phase is requested separately, with this report as the basis. |
| **D-R2-2** | Version policy | 2.0.1.dev0 on main from P2, 2.0.1 at release, v2.0.0 never retagged (recommended); set 2.0.0 now (the tree would differ from the tag); leave 1.3.0 | **resolved**: Adopted (AP-1): 2.0.1.dev0 during development, v2.0.1 only after qualification, v2.0.0 preserved exactly. |
| **D-R2-3** | Authorize a clean pinned environment (venv or container) and one run of the existing offline suite and application? | authorize; do not | **resolved**: Authorized and executed: clean pinned environment, one run of the offline suite, one served start (P0). |
| **D-R2-4** | Live endpoint, window, and request ceiling for P5 | the owner names endpoint and window; expected 90, ceiling 150; other ceiling; no live run (then no claim of live workability) | **open**: No live inference is authorized. Endpoint, window and ceiling are set when P5 is authorized; the ceiling counts wire attempts (RULE-5). |
| **D-R2-5** | Add a model-label setting to the page caption so a scripted endpoint is not displayed as live (a UI text change, no logic change)? | approve; stamp screenshots outside the application instead | **resolved**: Adopted (AP-3): explicit scripted-versus-live labels on every artifact and on the page. The page-level mechanism is designed in P2 and reviewed. |
| **D-R2-6** | Add software version, runtime identity and pack hash to delivered provenance (a runtime behaviour change)? | approve; document the limitation only | **resolved**: Adopted (AP-5): software version, runtime commit, pack digest, execution mode and model identity in the export provenance (G-P2-4 mandatory). |
| **D-R2-7** | Provide a Dockerfile for the demonstration (needs a container run to verify)? | approve; venv instructions only | **resolved**: Deferred (AP-7): venv instructions only; the image gate G-P3-6 stays deferred. |
| **D-R2-8** | Workability floor for G-P5-2 (relaxed computational correctness over the 6 eligible cases) | 80%: at least 5 of 6 (adopted); another value; report only | **resolved**: Final: 80%, which for the 6 eligible Q02 and Q03 cases means at least 5 of 6 (ceil(0.8 N) in general); coarse development-demonstration gate (G-P5-2). |
| **D-R2-9** | Amend the R1 candidate for finding OG-26 and the CI counts of OG-03 after the independent review of R1 is complete? | amend in P7; leave as is | **resolved**: Done in workstream A: the corrected R1 candidate 5228cfa carries the OG-26 and CI-count corrections. |
| **D-R2-11** | Read the model API key from NL2SQL_LLM_API_KEY (unset behaves exactly as today; a small runtime change that removes the only blocker to using a keyed endpoint)? | approve; document the limitation only | **resolved**: Adopted (AP-4): NL2SQL_LLM_API_KEY from the environment; unset behaves exactly as today (G-P2-5 mandatory). |
| **D-R2-10** | Supported platforms | Linux x86_64 only (what CI evidences); add macOS or ARM after an install test | **resolved**: Adopted (AP-6): Linux x86_64 as the reference platform; others unevidenced. |
| **D-R2-12** | Make the application report the temporary-directory limit in plain words instead of a raw traceback (OG-29)? A small runtime change (G-P2-6); otherwise the limit is only documented (G-P1-3). | approved; not approved | **resolved**: Approved 2026-12-28: an actionable error for a long TMPDIR (G-P2-6). |
| **D-R2-13** | Remove the temporary data directories when the process ends (OG-31)? A runtime change (G-P2-7); otherwise the leftover is documented and the smoke removes its own. | approved; not approved | **resolved**: Approved 2026-12-28: application-owned temporary directories are removed (G-P2-7, G-P2-8). |

## 10. Independent reviewer handoff, for every phase

Each phase ends with a package for the independent reviewer, who judges it; the implementer does not summarise the verdict.

- commit and tree identities of every candidate
- diff statistic and the empty-diff proof for protected paths
- environment manifest (interpreter, OS, pip freeze, PostgreSQL version, model identity and endpoint class)
- all logs, ledgers and receipts with SHA-256
- the claims applicability table as executed
- a list of everything not run and why
- the open owner decisions
- the P0 receipts with the raw-receipt SHA-256 list, the negative controls and the preserved failed attempts

Each phase's specific items are listed in section 4.
