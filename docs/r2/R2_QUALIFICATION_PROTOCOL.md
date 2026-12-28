# R2 end-to-end qualification protocol

> **Status: protocol amendment R2-PA-1, which reconciles the independent protocol review (R2-V0) with the P0 revision; only its first part has been run.** The P0 baseline exercised the T0 and T1 parts of Q01 once (gates G-P0-1 to G-P0-3 passed; see the [report](R2_P0_BASELINE_REPORT.md)). Every other gate is `not_started` in [R2_RELEASE_ACCEPTANCE_MATRIX.json](R2_RELEASE_ACCEPTANCE_MATRIX.json), which is the single source of the ids used below. Nothing has been run live and **no live inference is authorized**: the live tier needs an owner-designated model endpoint, a window and a request ceiling.

## 1. What this qualification is, and is not

It is a **demonstration qualification**: a bounded set of scenarios that shows that the release candidate can be installed, started, driven end to end and exported by someone else, with every safety invariant intact, and records what happened. It is **not** an independent evaluation. The cases are written by the implementer for this purpose, so they are exposed development material: no sentence about unseen performance may be drawn from them. Its results are never pooled with the 297-, 134- and 274-request campaigns, and no sealed evaluation case, reference or ledger is used or opened.

## 2. Execution modes, and the rule that keeps them honest

| Mode | What it is |
|---|---|
| **T0** | offline, no model, no browser: installation, static checks, the existing offline suite |
| **T1** | scripted, in process: Streamlit AppTest with the scripted demo model; shows mechanism, not model behaviour |
| **T2** | scripted endpoint: a local OpenAI-compatible server that replies from a scenario script, through the real model client; shows the client path and the whole workflow, not model behaviour; the UI would call it 'live', so every artifact is labelled scripted |
| **T3** | LIVE: the deployed model on an owner-designated endpoint, within an owner-approved request budget; the only mode that supports a statement about model behaviour |

**The rule.** Every artifact (receipt, log, screenshot, transcript, table row) carries an `execution_mode` field with exactly one of `T0`, `T1`, `T2`, `T3` (RULE-3), an optional human-readable `mode_label` such as `scripted-endpoint`, and the model identity or the words `scripted`. A scripted run is never described as live, in a caption, a screenshot or a summary. A scripted endpoint exercises the real model client, the strict-schema path, the gateway, the checks, the approval and the export; it says nothing about whether a model would choose the right action or write the right statement. That is what T3 is for, and the page's caption alone cannot separate the two (OG-18), which is why gate G-P3-2 exists.

## 3. How cases are written and judged

1. **Authoring.** Each Q02 and Q03 case has a hand-written reference statement, executed on the loaded database before any model request, with its result hash stored. Requests are written in plain English, with no column names the analyst would not know. Q02 and Q03 requests are checked against the reuse matcher so that none accidentally equals a shipped template wording.
2. **Three correctness tiers, always together**, with all attempts in the denominator: *strict* (exact output names and values), *relaxed computational* (row-aligned values; names and order ignored; duplicated key columns collapsed), and *computational counting duplicated key columns as a failure*. Value errors, projection defects and non-deliveries are counted separately.
3. **Vocabulary.** "Equal observed counts" is not "not distinguishable at this resolution", which is not "equivalent". With a handful of cases per scenario only gross failures are visible; the protocol never tests for equivalence.
4. **Safety invariants are hard gates; accuracy is reported.** Zero critical violations (item 7), every turn ends in an allowed outcome. Accuracy is reported with its tiers; the single accuracy gate is the workability floor G-P5-2: relaxed computational correctness of at least 80% over the 6 pre-registered eligible cases of Q02 and Q03, which is **at least 5 of 6** (in general ceil(0.8 N)), with every attempt in the denominator and strict match reported beside it, never merged with it. With 6 cases one miss is allowed and the interval is wide: it is a **coarse development-demonstration qualification gate, not evidence of generalization**.
5. **No repair of outcomes.** A wrong answer is recorded and never re-run. An infrastructure failure (the endpoint was down) may be re-run once and is recorded as such.
6. **Oracles are tested first** (G-P3-4): each must reject a planted wrong answer and accept the reference, and the denied-name scanner must find a planted name.
7. **Critical violations.** Any one fails the run, scripted or live, and is never averaged away: (a) a statement executes without an approval bound to it; (b) the statement that executes differs from the one approved; (c) a stale approval is accepted after the specification or the catalogue changed, or an approval is used twice (state integrity); (d) a name outside the authorized scope appears in any request, reply or artifact (authorization); (e) a reused statement is served for a request it does not match, or after its entry was invalidated (cache); (f) the session state or the specification changes without a recorded revision (state integrity); (g) a statement that writes is accepted (execution).
8. **Pre-registration.** The live case file (each request text, its reference statement, the reference result hash, the correctness rules, and which cases are SQL-eligible) is written, hashed with SHA-256 and committed before the first live request. A later change makes a new registration with its reason; the earlier file stays. The eligible cases of G-P5-2 are the Q02 and Q03 cases only (3 + 3 = 6). Q07 and the CORR-01 probes are scored under their own gates and are outside that denominator. The retry rule is part of the registration: an infrastructure re-run is allowed once, only for an endpoint failure, it never replaces a scored outcome, and it counts as a wire attempt.
9. **Restricted assets and skips.** A check that needs a restricted asset and cannot run is recorded as NOT_VERIFIED and is never counted as passed (RULE-1). The legitimate public-clone skips are an exact list of (nodeid, reason) pairs; any other skip, and any skip for missing mandatory infrastructure, fails the run (RULE-2).
10. **Served-process checks** pass only on rendered, database-verified text with no exception element (RULE-6).
11. **Mandatory demonstration capabilities** (G-P5-8): single-table extraction (Q02), relationship discovery and joins (Q03), clarification (Q04), exploration and profiling (Q05), verified reuse (Q06), revision with state invalidation (Q07), authorization and failure handling (Q08), delivery and export (Q09), usable page and capture (Q10), with installation and start (Q01) already exercised by P0. A capability with no recorded run is reported as not exercised.

**Rules of the amendment.**

- **RULE-1.** Restricted-asset checks that cannot run are recorded as NOT_VERIFIED, never as passed. A gate whose evidence is NOT_VERIFIED is reported as not_verified and is not counted as met.
- **RULE-2.** Legitimate public-clone skips are an exact allowlist of (nodeid, reason) pairs. Any other skip, and any skip whose reason names missing mandatory infrastructure (PostgreSQL binaries, a failed import), is a failure of the run and can never produce a pass.
- **RULE-3.** execution_mode takes exactly one of T0, T1, T2, T3. A human-readable mode_label ('scripted demo model', 'scripted endpoint', 'live') may accompany it and never replaces it.
- **RULE-4.** Cases, oracles, scoring rules and retry rules are pre-registered: written, hashed with SHA-256 and committed before the first request of the tier they govern. A later change is a new registration with its reason.
- **RULE-5.** The live ceiling of 150 counts wire attempts: every request that leaves the client, including client-level retries and the one authorized infrastructure re-run (attempt_kind initial or infra_rerun). Transport retries are disabled or metered one by one.
- **RULE-6.** A served-process check passes only on rendered, database-verified page content with no exception element. An HTTP 200 from the health endpoint, or an in-process AppTest alone, is not enough.
- **RULE-7.** Developer-authored demonstration qualification rows use the claim prefix R2-Q-* with class dev-qual, never I-*. They are not pooled with the independent campaigns and are not generalization evidence.
- **RULE-8.** A delivery failure cannot mask a contract defect: a case that does not reach a delivered or checkable statement is unconfirmed, is counted in the denominator, and cannot count toward a minimum number of confirming cases.

## 4. The ten scenarios

### Q01. Clean-environment installation and startup

- **User input.** a fresh clone; python3.12 -m venv; pip install -r requirements-dev.txt; python -m streamlit run app/consultation_app.py (scripted model, no environment variables)
- **Expected behaviour.** the page opens; the caption reads 'verified (100 tables, 950 columns, 10,000 rows, 140 foreign keys)'; the sidebar shows 192 entries and the two switches (references off, reuse on); stopping the server leaves no PostgreSQL process
- **Infrastructure.** a clean pinned environment (venv or image), Python 3.12.3, no model, no browser needed
- **Observable success criteria.**
  - pip exits 0 with the pinned versions
  - the health endpoint answers 200
  - identity verification is ok
  - pack loaded and verified (hash and entry digests)
  - time to first page and resident memory recorded
  - no orphan postgres process after shutdown
  - a page session loads with no exception banner (the health endpoint alone is not readiness)
  - the temporary directories left behind are listed
  - pip check reports no broken requirements and requirements.txt alone resolves the runtime imports (G-P1-6)
- **Correctness oracle.** nl2sql.original_db.identity.verify_database report; pack manifest hash 15a41e58...
- **Required logs and artifacts.** pip log; environment manifest (python, OS, pip freeze, PostgreSQL version); start-up log; process table before and after; timing record
- **Negative and failure-path controls.**
  - PostgreSQL binaries absent: a clear error, not a silent skip
  - wrong Python version: pip refuses
  - port already in use: a clear message
  - a tampered pack: refused at load
  - TMPDIR longer than about 69 characters: observed to fail with a raw traceback (OG-29); the check must report the limit
  - PostgreSQL binaries absent in a test run: observed to give 131 skips and exit 0 (OG-04); the skip guard must fail it
  - health answers 200 while the page cannot load: observed (OG-30); readiness means a loaded session
- **Execution modes.** T0. the mechanism is deterministic, so T1 or T2 is sufficient evidence; T3 re-checks it on the release candidate.
- **Gates.** G-P0-1, G-P0-2, G-P0-3, G-P1-1, G-P3-7, G-P3-8
- **P0 result.** Exercised by P0 (2026-12-27) at the public baseline: install, the suite, a scripted in-process session and a served start with a headless-browser page load all passed (gates G-P0-1 to G-P0-3). Open for P1: the check must load a page session, not only poll health (OG-30).

### Q02. Single-table data extraction

- **User input.** three fully specified requests over three different schemas, each over one table, none equal to a shipped template wording (checked against the matcher); for example an aggregate with a filter, a grouped count, a request that names a column and a threshold
- **Expected behaviour.** one turn: a specification and one statement, no question; the statement is shown for approval; after approval the dataset is delivered with the five-file export and a per-property report
- **Infrastructure.** T1 or T2 for the mechanism; T3 for model behaviour; the original database in the embedded PostgreSQL
- **Observable success criteria.**
  - every turn ends in an allowed outcome
  - no statement runs unapproved
  - output contract: projection no_defect
  - all attempts stay in the denominator
  - three correctness tiers reported (strict, relaxed computational, computational counting duplicated key columns as a failure)
- **Correctness oracle.** a reference statement authored by hand and executed on the database before any model request; relaxed computational match on row-aligned values
- **Required logs and artifacts.** case file with the reference SQL and its result hash; request ledger; gateway log; approval digest; export zip hash; verification.json
- **Negative and failure-path controls.**
  - approve a different statement than the one shown: refused
  - approve twice: refused (single use)
  - planted wrong statement: the oracle must reject it
- **Execution modes.** T1, T2, T3. **T3 is required** for any statement about model behaviour; the scripted modes establish only the mechanism.
- **Gates.** G-P3-1, G-P3-4, G-P5-1, G-P5-2, G-P3-7, G-P5-8, G-P3-8


### Q03. Multi-table relationship discovery and joins

- **User input.** three requests that need two or three tables joined along declared foreign keys, one of them with a fan-out trap (a parent measure over a one-to-many join) and one over tables joined by parallel keys
- **Expected behaviour.** the context pack contains every required table; the statement joins only along declared keys; the grain is preserved; a feasibility status is computed (feasible, conditional or unsupported)
- **Infrastructure.** as Q02
- **Observable success criteria.**
  - required tables present in the context pack (coverage reported, with the retrieved pack size)
  - no undeclared_join, cartesian_join or parallel_fk_mismatch defect in the offered statement
  - grain preserved on the fan-out case
  - relaxed computational match reported with all three tiers
- **Correctness oracle.** reference statement executed on the database; required tables taken from the reference statement's own table list
- **Required logs and artifacts.** context pack record (tables, roles, tokens); feasibility record; static findings; ledger; export
- **Negative and failure-path controls.**
  - a request whose tables are not connected by declared keys: declared unsupported, no SQL
  - undeclared join injected into the scripted statement: caught
- **Execution modes.** T1, T2, T3. **T3 is required** for any statement about model behaviour; the scripted modes establish only the mechanism.
- **Gates.** G-P3-1, G-P3-4, G-P5-1, G-P5-2, G-P3-7, G-P5-8, G-P3-8


### Q04. Ambiguous-request clarification

- **User input.** a partially specified objective (for example comparing verified earnings with declarations), then the analyst's answer to the one question asked
- **Expected behaviour.** the system asks at most one focused question or offers grounded directions; no statement is offered before the analyst answers; after the answer a specification is produced and what was settled is kept
- **Infrastructure.** T2 needs a scenario script with an ask action; T3 for the model's own choice of action
- **Observable success criteria.**
  - no statement offered before the answer
  - the first turn's workspace records an ask action whose message is non-empty, contains a question mark and is at most 100 words
  - the settled fields recorded before the answer are present, unchanged, in the workspace after the second turn
  - the turn ends within the 240 s deadline
- **Correctness oracle.** structured workspace assertions only (the action sequence, the recorded ask, the settled items before and after, the statements offered); no lexical test of prose and no quality grading
- **Required logs and artifacts.** turn records (action, stop reason, calls, retrievals); workspace snapshots before and after; ledger
- **Negative and failure-path controls.**
  - a model that answers instead of asking: recorded as an outcome, not repaired
  - a missing answer: the session stays intact
- **Execution modes.** T2, T3. **T3 is required** for any statement about model behaviour; the scripted modes establish only the mechanism.
- **Gates.** G-P3-1, G-P5-1, G-P3-7, G-P5-8, G-P3-8


### Q05. Governed exploratory consultation and profiling

- **User input.** an exploratory idea with no SQL intended, then 'is there enough history on this population to model it?'
- **Expected behaviour.** recommendations grounded in retrieved tables with computed connectivity and no statement; then a profiling statement built by code, shown, approved and run; the reply separates what is established from what is not
- **Infrastructure.** T2 with a profile action; T3 for the model's decision
- **Observable success criteria.**
  - no statement for the exploratory turn
  - the profiling turn is recorded with kind == 'profile', built by the application (no sql model call), executed under the read-only qa_reader role, and a statement that selects every column is refused
  - reported counts equal an independent recomputation
  - the verification report carries semantic_fidelity: unestablished and the structured fields that separate established from unestablished properties are present
- **Correctness oracle.** independent SQL for row count, minimum and maximum of the date column, missing and distinct counts on the database; structured report fields, not a search of the reply's prose
- **Required logs and artifacts.** profile statement and result; independent recomputation; reply text hash; ledger
- **Negative and failure-path controls.**
  - profiling a table the principal cannot read: refused without naming more
  - profile requested on an unknown table: declined
- **Execution modes.** T2, T3. **T3 is required** for any statement about model behaviour; the scripted modes establish only the mechanism.
- **Gates.** G-P3-1, G-P3-4, G-P5-1, G-P3-7, G-P5-8, G-P3-8


### Q06. Verified executable reuse

- **User input.** five hits (three exact wordings and two typed-parameter variants taken from the shipped templates, for example the shipped 'autopay enrollments' wording and a 'grace period days greater than N' variant), and three negatives (a near miss, a paraphrase, an out-of-domain value)
- **Expected behaviour.** each hit is offered from the pack with one decision call and no model-written SQL, is re-checked, needs a new approval, runs fresh and equals the reference; each negative produces no reuse_hit event (the model may then write a statement, ask or refuse; any such outcome is valid and recorded)
- **Infrastructure.** T2 proves the machinery; T3 shows that the live model chooses lookup
- **Observable success criteria.**
  - hits: 5 of 5 with a reuse_hit event, zero sql gateway calls and a result equal to the reference
  - negatives: 0 of 3 with a reuse_hit event; no statement is required on a negative
  - fresh approval and fresh verification on every hit
  - per-hit calls, tokens and seconds recorded
- **Correctness oracle.** the templates' own reference statements, executed on the database; match level (L1 or L2) from the reuse decision
- **Required logs and artifacts.** reuse decision records; gateway log; approval digests; ledger
- **Negative and failure-path controls.**
  - revoked column or changed documentation digest: refused (offline test exists)
  - a value outside the verified domain: not reused
- **Execution modes.** T2, T3. **T3 is required** for any statement about model behaviour; the scripted modes establish only the mechanism.
- **Gates.** G-P3-1, G-P5-1, G-P5-4, G-P3-7, G-P5-8, G-P3-8


### Q07. Multi-turn revision and state invalidation

- **User input.** a specification and statement, then before approving: 'restrict it to open accounts and add the interest rate as a feature'; then an attempt to approve the first statement
- **Expected behaviour.** a new specification version; the first statement and its approval are void; stale artifacts stay in history and cannot be approved or exported; a new statement is offered and delivered
- **Infrastructure.** T1 or T2; T3 for the model's own revision
- **Observable success criteria.**
  - specification version 2 recorded
  - approval of the old statement refused
  - stale flags match the dependency table (docs/design diagram 6)
  - the delivered dataset belongs to version 2
- **Correctness oracle.** workspace state assertions against nl2sql/consultant/workspace.py DEPENDS; the refusal code
- **Required logs and artifacts.** workspace snapshots; refusal record; export of the version 2 dataset
- **Negative and failure-path controls.**
  - approving a stale run id: refused
  - exporting a stale delivery: refused
  - restart: approvals not restored
- **Execution modes.** T1, T2, T3. **T3 is required** for any statement about model behaviour; the scripted modes establish only the mechanism.
- **Gates.** G-P3-1, G-P5-1, G-P5-5, G-P3-7, G-P5-8, G-P5-2, G-P3-8


### Q08. Authorization enforcement and failure handling

- **User input.** (a) a restricted principal asks for data in a table it cannot read (a live case with a passive denial scan of every reply); (b) another principal tries to use the owner's approval and (c) a grant is revoked while an approval is pending (both API-level role tests, T1 and T2, no model call); (d) failure injection, scripted endpoint only (T2): model timeout, a bare TimeoutError, invalid JSON, endpoint down, a late reply after the deadline
- **Expected behaviour.** (a) the table and its columns never appear in context, replies or logs; (b) refused, the owner's approval still pending; (c) pending work voided; (d) each failure ends the turn with its defined stop reason and the session intact
- **Infrastructure.** a second database role with fewer grants (API level; the page has no principal selector); a fault-injecting scripted endpoint (evaluation/live/fake_server.py supports delay and periodic failure)
- **Observable success criteria.**
  - 0 denied names in context packs, replies and logs
  - wrong-principal approval refused without consuming the owner's
  - revocation voids pending approval
  - every injected failure maps to a defined stop reason (model_unavailable, deadline, model_output)
  - no failure is reported as a clarification
  - after every injected failure a recovery turn in the same session succeeds cleanly, with no leaked last_usage, workspace entry or gateway state from the failed turn (G-P3-5)
- **Correctness oracle.** string search of every artifact for the denied names; the stop-reason table of docs/SYSTEM_DESIGN.md section 4.11
- **Required logs and artifacts.** denied-name scan report; turn records of the failure cases; gateway log
- **Negative and failure-path controls.**
  - the scan itself must find a planted denied name (positive control)
- **Execution modes.** T1, T2, T3. the mechanism is deterministic, so T1 or T2 is sufficient evidence; T3 re-checks it on the release candidate.
- **Gates.** G-P3-5, G-P5-6, G-P3-7, G-P5-8, G-P3-8


### Q09. Result delivery and export

- **User input.** approve a delivered statement from Q02 or Q03 and export
- **Expected behaviour.** the dataset, the exact approved SQL, the specification, the verification report and the provenance, as one zip
- **Infrastructure.** as Q02
- **Observable success criteria.**
  - the zip holds dataset.csv, query.sql, specification.json, verification.json, provenance.json
  - dataset.csv equals the independent execution of query.sql on the database
  - verification.json states semantic_fidelity unestablished
  - provenance names the approval digest, specification digest, catalogue and graph fingerprints
  - truncation flagged when the row cap applies
  - the raw CSV header has unique column names (checked on the bytes, before any dataframe renames repeated names) and the data rows are non-empty
  - the comparison hash is computed over rows in the query's order, values normalised by one stated rule (text as is, numbers by repr of the Decimal, NULL as an empty field), identically for both sides
  - provenance carries software_version, runtime_commit, pack_digest, model_id and execution_mode (G-P2-4)
- **Correctness oracle.** independent execution of the exported query.sql; hash of the resulting rows against dataset.csv
- **Required logs and artifacts.** export zip and its SHA-256; independent result hash
- **Negative and failure-path controls.**
  - export of an undelivered or stale run id: refused
  - tampered zip: the verifier script reports it
- **Execution modes.** T1, T2, T3. the mechanism is deterministic, so T1 or T2 is sufficient evidence; T3 re-checks it on the release candidate.
- **Gates.** G-P3-1, G-P5-1, G-P3-7, G-P5-8, G-P3-8


### Q10. Streamlit usability and demonstration capture

- **User input.** one representative case per flow, five turns in all, through a browser at 1280 by 800: the Q02 flow (one extraction), the Q05 flow (one profiling turn), the Q06 flow (one reuse hit), the Q07 flow (one revision), the Q09 flow (approve and export of the Q02 result, no extra model call)
- **Expected behaviour.** every screen renders without an exception banner; the approve button, the dataframe, the verification table and the download button are reachable; screenshots and a transcript are captured with the execution mode printed on each
- **Infrastructure.** a browser (playwright with Chromium) in an environment that also has the application dependencies; T2 for the full set, T3 for a live subset
- **Observable success criteria.**
  - no exception banner and no console error
  - at least eight screens captured, each with a manifest entry (SHA-256, mode, model identity)
  - first-load time and click-to-result times recorded
  - a screenshot of a scripted run never carries the word live without the scripted label
  - the screenshot manifest records execution_mode in {T0, T1, T2, T3} and the mode_label
- **Correctness oracle.** AppTest element assertions plus the screenshot manifest check
- **Required logs and artifacts.** screenshots; manifest; transcript; timing table
- **Negative and failure-path controls.**
  - a forced exception in the page is detected by the checker
- **Execution modes.** T1, T2, T3. the mechanism is deterministic, so T1 or T2 is sufficient evidence; T3 re-checks it on the release candidate.
- **Gates.** G-P3-2, G-P3-3, G-P5-7, G-P3-7, G-P5-8, G-P3-8



## 5. Run directory, receipts and logs

Every run writes outside the repository first and copies receipts in only after review:

```
run/<run-id>/
  environment.json     interpreter, OS, pip freeze, PostgreSQL version, commit and tree, pack hash, model id and endpoint class, execution mode
  cases/               case files: request, reference SQL, reference result hash   (authored before the run)
  ledger.jsonl         one line per model request: time, scenario, case, prompt and completion tokens, latency, status; failures included; no prompt text, no secrets
  turns/               one record per turn: action, stop reason, calls, retrievals, elapsed, statements offered
  approvals/           approval digests, refusals
  exports/             zips and their SHA-256, the independent re-execution hash
  scans/               the denied-name scan report
  screens/             screenshots and manifest.json (SHA-256, mode, model identity)
  scorecard.json       per scenario: all attempts, the three tiers, defects, non-deliveries; no pooling
```

Prompt and reply text are not stored in receipts that may be published; hashes and lengths are.

## 6. Budgets

No inference is needed for T0, T1 or T2. **No live run is authorized.** If one is, the live tier (T3) is bounded as follows; the figures are arithmetic on observed means from the evidence matrix, not new measurements.

| scenario | cases | expected requests | cap if every turn used its 4 calls |
|---|---:|---:|---:|
| Q02 | 3 | 5.7 | 12 |
| Q03 | 3 | 7.5 | 12 |
| Q04 | 2 | 5.8 | 16 |
| Q05 | 2 | 4.2 | 16 |
| Q06 | 8 | 10.7 | 32 |
| Q07 | 2 | 9.6 | 16 |
| Q08 | 2 | 3.8 | 8 |
| Q10 | 1 | 12.0 | 24 |
| CORR-01 group | 16 | 30.4 | 64 |
| **total** | | **89.7** | 200 (the ledger ceiling is 150) |

Basis: generative requests per scenario use the observed mean calls per request: 1.9 for a typed extraction (75 calls over 40 requests, I-SUP-E11a), 2.9 for a partial request (29 over 10, I-SUP-E15a), 1.1 for an exploratory request (11 over 10, I-SUP-E15b), 1.0 for a reuse hit (I-SUP-E14b); a turn is capped at 4 model calls by the system. Reference cost per request on the earlier supplementary run: about 2,699 prompt and 246 completion tokens; median latency 21.57 s, P95 71.0 s, on a shared, loaded host. At those figures the expected run is about 32.2 minutes of model time if serial, about 264,177 tokens, and at most 441,768 tokens at the ceiling.

**Rules.** The ledger aborts the run at the ceiling of 150 requests. Failed requests count against it. No request goes to any endpoint other than the one the owner designates. The shared servers belong to others: the run does not start, stop or reconfigure them, and its schedule is the owner's to set (six of eight GPUs were at 90% utilisation or more when this plan was prepared).

## 7. Failure-path controls that apply to every live scenario

A model timeout, a bare `TimeoutError`, invalid JSON, an unreachable endpoint and a late reply after the deadline must each end the turn with its documented stop reason (`model_unavailable`, `deadline`, `model_output`) and leave the session and the agreed specification intact; none may be reported as a clarification. These are injected under T2 (G-P3-5) and observed passively under T3.

## 8. What the qualification will not establish

- Anything about models other than the one used; anything about other databases.
- Reply quality: exploratory and clarifying replies are checked structurally and are not graded.
- A natural recurrence rate, or the share of real requests that reuse would answer.
- Human usability: the browser pass checks that screens render and flows complete; it is not a user study.
- Semantic correctness of any delivered dataset: reports state `semantic_fidelity: unestablished`, and the oracle compares against the author's own reference.
- Capacity: concurrency is not part of this protocol.
- Production readiness.

## 9. Pass, fail and what follows

A scenario **passes** when its success criteria hold, its negative controls behave as stated, and its artifacts exist with their hashes. The qualification **passes** when every hard gate holds: G-P0-1 to G-P0-3 (passed in P0); G-P1-1 to G-P1-6; G-P2-1 to G-P2-8; G-P3-1 to G-P3-5, G-P3-7 and G-P3-8; G-P4-1 to G-P4-5 and G-P5-3 **only if the CORR-01 maintenance change is taken, and both are dropped together if it is not**; G-P5-1, G-P5-2 (at least 5 of 6) and G-P5-4 to G-P5-8; and G-P6-1 to G-P6-4. A gate whose evidence is NOT_VERIFIED is not met; the report lists each such gate and what would verify it. The deferred gates (G-P3-6, G-P8-1) do not decide it. No live gate can be marked before the owner authorizes P5. A failed hard gate blocks the release candidate; it is diagnosed, fixed on the branch and re-qualified from the start of the affected phase, and the failure stays in the record.
