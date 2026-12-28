# Changelog

Each entry follows the text of its GitHub release (the 2.0.0 release page carries a shorter adaptation of its entry). The v1.3.0 text is also kept on its own in [`docs/release/RELEASE_NOTES_v1.3.0.md`](docs/release/RELEASE_NOTES_v1.3.0.md), ready to paste into the release page.

## 2.0.1 (2026-12-28)

A maintenance release of 2.0.0; `v2.0.0`, its release and the institutional pack are unchanged. Full text: [`docs/release/RELEASE_NOTES_v2.0.1.md`](docs/release/RELEASE_NOTES_v2.0.1.md).

- **Corrected:** a row key that is also a feature is one output column (`CORR-01`). A target described as absent no longer lets one unrequested column through.
- **Changed:** the model's decision states what the analyst receives (`none`, `answer` or `dataset`) before the action, and a contradiction is corrected once per turn. A specified dataset without a stated order is ordered by its key. A lookup says that it is a one-off result.
- **Added:** `NL2SQL_LLM_API_KEY`; provenance with version, commit, pack, model and execution mode; clean-up of temporary directories and one state directory per session; an install check, a served-process smoke test, a fast test target and an exact skip guard.
- **Live checks (development qualification):** the original accuracy gate failed twice (4 of 6 requests correct each time); a third set gave 16 of 20, reported and not gated. After the routing fix, a sealed 22-case comparison failed as scored (8 of 9 gates) and met all nine under a ruling the reviewer made after the result; a live repeat of overlap, profiling and browser session passed. The release build differs from the code that ran live only in the version string.

### Documentation

A presentation and navigation overhaul on top of v2.0.0 (runtime `8c01879`, pack `15a41e58…`, both unchanged): a rebuilt README and documentation index, six architecture diagrams with a generator, a design story, a requirement-to-evidence traceability map, an evaluation overview, a quick-start and demonstration guide, a fifth engineering article, and a repository inventory, a runtime dependency map and a restructuring plan. No code in `nl2sql/`, `app/` or `scripts/` changed.

## 2.0.0 (2026-12-27)

A different system from 1.x: the target is the original synthetic 100-table consumer-credit database, and the product is an experience-augmented, knowledge-grounded AI data consultant. Two builds matter: `7249200` (pack `3ca039c9…`) was independently evaluated; the corrected build (commit `8c01879`, pack `15a41e58…`, see [`docs/evidence/RELEASE_CORRECTION.md`](docs/evidence/RELEASE_CORRECTION.md)) fixes what that evaluation found and is the runtime released as 2.0.0.

### What changed
- **Original database.** The verified 100-table fixture (10,000 synthetic rows, 140 foreign keys) is the target, loaded into a disposable PostgreSQL with a read-only role.
- **Retrieval-first context.** BM25 schema retrieval within a 4,000-token budget, a runtime PK/FK graph (declared keys only) for join paths, feasibility and expansion. The full catalogue is no longer the default; it does not fit.
- **Consultation controller.** One typed decision per step (reply, ask, retrieve, recommend, specify, extract, lookup, guide, profile). A versioned workspace with dependency-aware invalidation. Governed profiling. Model-written SQL behind static checks, a dry run and exact-statement approval. A per-property verification report.
- **Institutional knowledge.** A deterministic offline build (no model) turns 10,490 construction cases into 192 entries: 86 patterns, 66 independently verified templates, 28 recipes and 12 playbooks. The online repository is read-only; analyst confirmation records intent only. Verified templates are reused at L1/L2 on the analyst's own words, always re-approved.
- **Bounded turns.** A 240 s processing deadline, at most 4 model calls, 6 retrieval operations and 1 repair per turn; the model client honours the deadline.
- **Documentation.** System design, a 23-entry decision register (alternatives, mechanism, cost, failure modes, evidence class), a technical interview guide, an evidence-to-claim matrix with a checker, four engineering articles (the v1.3.0 edition is kept as history), evaluation and scalability reports.

### Release corrections (after the independent evaluation of `7249200`)
- **Template metadata (P1).** SELECT output aliases had been recorded as physical columns, so 15 of 66 verified templates (five families) were refused at reuse. Source columns are now resolved per SELECT scope; the pack was rebuilt (15 entries changed, 177 identical, byte-identical rebuild); 66 of 66 are eligible and equal to the independent reference.
- **Experience references are opt-in.** Function words are dropped from recipe and playbook queries; playbook floor 4 to 10, pattern floor 12 to 18. On development material: held-out playbook precision 0.69 to 0.91; off-domain requests receiving a reference 12/12 to 0/12. No benefit of injecting references has been shown.
- **Deterministic clause loop off by default.** It lowered complete-context recall (0.4257 to 0.3714 independently) and multiplied tail latency; the model's own retrieve queries, pinned tables and declared-key expansion stay.
- **Output contract.** The agreed key columns, features and one target column are told to the SQL step, checked before approval (one bounded repair), and checked on the result; nothing is ever trimmed.
- **Required tables are pinned in place**, so including one needed table cannot displace another (8 of 350 development scenarios lost a required table; now 0).
- **A client's bare `TimeoutError`** is reported as a provider timeout; the session and agreed requirements are intact.

### Evidence
- Independent evaluation of `7249200`, 297 live requests, none failed: cold SQL accuracy equal to direct SQL (13/20 each) with fewer wrong publications (3 against 7) at about twice the calls; SQL forced on 0 of 5 non-SQL requests against 3 of 5; strict SQL match on partial requests lower (1 of 5 against 3 of 5); exploratory quality uncertain; relationship text block tied at 37% more tokens; references not shown to help; live reuse 4 of 4 eligible, 0 of 2 false; constant context to 5,000 tables; flat governance overhead to 1,000,000 rows; live concurrency 2.53 times at four sessions (preliminary).
- Corrected build: offline suite 2,186 passed, 3 skipped, 1 expected failure; a bounded live smoke of 10 requests (agreed columns kept in 3 of 3; 3 of 3 restored templates reused exactly). **Independent confirmation of the corrected build** (a separate campaign, 134 live requests on 36 new cases, none failed): 66 of 66 templates usable and the five restored families reused live; extraction tied direct SQL on strict match (11/16 each) with fewer wrong publications (3 against 5); multi-turn SQL-eligible 3/4 against 2/4 with no forced SQL; references again showed no downstream benefit (0/2 each) at +17% tokens and stay opt-in; one minor finding, `CORR-01` (a key column also listed as a feature is requested twice), **deliberately not fixed**: the owner decided to ship the confirmed build and document it.

See `docs/evaluation/FINAL_EVALUATION_REPORT.md`, `docs/evidence/RELEASE_CORRECTION.md` and `docs/evidence/FINAL_CLAIMS.md`.

### Known limitations
`CORR-01` (a documented limitation, deliberately left unfixed so that the published build is exactly the confirmed one); semantic fidelity is unestablished; wrong populations (including a specification that drifts from the request) evade structural checks; references can displace context and are unproven; executable coverage is narrow and 62 of 283 template mutants are undetected; no authenticated identity or durable jobs; slow shared-server inference; live concurrency measured at three points. Full list: `docs/LIMITATIONS_AND_BOUNDARIES.md`.

## 1.3.0 (2026-12-25)

[Release](https://github.com/QiaomuLi150/QueryAlchemist/releases/tag/v1.3.0) · tag `v1.3.0`

The first release since the V1.2.1 research prototype. It adds a head-to-head evaluation against direct SQL, a guard in the consultant, and a tidier repository.

### What changed

- **Head-to-head evaluation (308 cases, real model):** the consultant against the same model writing SQL directly, from the schema alone (B) and with the consultant's own context text (B+ctx). This used Qwen3.8-27B BF16 at temperature 0, with 86 development cases and 222 sealed ones. Results are in [`docs/evaluation/QUESTION_BANK_EVALUATION_V130.md`](https://github.com/QiaomuLi150/QueryAlchemist/blob/v1.3.0/docs/evaluation/QUESTION_BANK_EVALUATION_V130.md).
  - The consultant published fewer wrong datasets than direct SQL from the schema: 67 against 109, a gap of 13.6 points (95% interval 7.2 to 19.7). Against B+ctx the gap was 3.6 points (78 wrong), with an interval that includes zero.
  - It had fewer correct outcomes than either: 144 against 184 and 210. It stopped on 89 cases where a dataset was expected.
  - Adding the consultant's context text to direct SQL raised correct outcomes from 184 to 210 and cut wrong publications from 109 to 78. That holds on one question bank and one model.
- **Operator guard:** a plan column whose own words ask to divide one column by another is now stopped, instead of being given another operator.
- **Repository:**
  - The consultant package is now `nl2sql/consultant/` (it was `nl2sql/m22/`).
  - The milestone experiment modules moved from `eval/` to `evaluation/experiments/`.
  - `nl2sql/README.md` says what each folder does.
- **App:** the "You requested" list now words conditions and periods plainly. The app also has a light theme.
- **Docs:**
  - A README that leads with the result, plus a docs start-here path.
  - A project history page ([`docs/PROJECT_HISTORY.md`](https://github.com/QiaomuLi150/QueryAlchemist/blob/v1.3.0/docs/PROJECT_HISTORY.md)) and `CITATION.cff`.
  - The optional `transformers` pin was raised to 5.25.1 for GHSA-p9cj-vqc4-6qf6. The reported results used 5.16.1.

### Checks

The offline suite passes in CI: 1,890 tests collected, 1,887 passed and 3 skipped for documented reasons. It runs on embedded PostgreSQL with no model.

### Limits

- **Data and model:** all data is synthetic, and the head-to-head is one question bank with one model.
- **Re-run caveats:** the results page lists them, including the 33 consultant flows that were finished and scored after the first pass.
- **Screenshots:** the walkthrough images were retaken in the new theme; journey C's recorded receipt still counts 7 model requests, where the current application makes 6.
- **Frozen release:** V1.2.1 stays available as `v1.2.1-research-prototype`.

Licence: Apache-2.0.

## 1.2.1, research prototype (2026-12-23)

[Release](https://github.com/QiaomuLi150/QueryAlchemist/releases/tag/v1.2.1-research-prototype) · tag `v1.2.1-research-prototype`

A conversational AI data consultant for governed dataset engineering. This is a domain-specific research prototype, frozen at V1.2.1 and evaluated on synthetic consumer-credit-style relational data. It is not a general text-to-SQL system and has not been qualified for production.

### What the evaluation found

- **Against direct LLM-to-SQL** (same model, sealed workload of 24 consultations, 20 supported): the application delivered 14 of 20 supported cases correctly and the direct-SQL comparator 19 of 20; each published 1 incorrect dataset of 24. The difference is not statistically distinguishable at this size (exact p = 0.125). **No correctness advantage was established, and neither superiority nor equivalence is claimed.** The application used 2.71 times the model calls and about 19.8 times the completion tokens on the supported cases (2.25 and 15.6 times over all 24).
- **Data plane (offline, scripted plans):** 546 of 546 benchmark runs correct, on databases of up to 10,027,398 synthetic rows in aggregate across seven tables.
- **Application control plane (scripted model):** 552.6 correct scripted workflows per minute at 8 processes and 32 sessions. This is not real-model throughput.
- **Real-model concurrency (shared GPU, one run per level):** correct-dataset throughput 3.71 times higher at 8 concurrent consultations than sequentially; nothing above 8 was measured.

### How to read the evidence

The independent review and evaluation used automated, model-based procedures kept separate from the application's development: the workload, held-out references, comparator specification and scoring were sealed before execution, and the developers never saw the references. They were not human peer review and not independent third-party replication. The data is synthetic, the live results rest on small samples on one shared GPU, and a dataset that passes the application's checks can still be wrong for the request (see Article 4).

### Where to start

README, then `docs/demo/APPLICATION_WALKTHROUGH.md`, the four articles in `docs/articles/`, and `docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md`. Known limitations: `docs/LIMITATIONS_AND_BOUNDARIES.md`. The held-out reference datasets are not distributed.

Licence: Apache-2.0.
