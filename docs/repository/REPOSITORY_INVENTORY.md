# Repository inventory

A classification of everything in the repository at `main` = `5fd97bb` (919 tracked files, 26.9 MB), made so that a restructuring can be planned from facts. Nothing was moved, renamed or deleted to produce it.

**Method.** The file list is `git ls-files`; the Python import structure is computed by [`evaluation/tools/runtime_dependency_map.py`](../../evaluation/tools/runtime_dependency_map.py) (an `ast` pass: nothing is imported or executed); non-Python assets were classified by reading their README, their producer and their consumers. Directory names were **not** trusted: a module was classified by what imports it and what it does, not by its milestone name. Limits: the analysis is static, so it cannot say which functions run in a given turn (see [the dependency map](RUNTIME_DEPENDENCY_MAP.md)), and no runtime import trace was taken because the pinned environment was not available.

## 1. The eleven categories

| # | Category | Where | Notes |
|---|---|---|---|
| 1 | **Final application entry points** | `app/consultation_app.py` | the only entry point of v2.0.0. `app/consultant_app.py` (v1.x consultant) and `app/qa_app.py` (single-question application) are entry points of **earlier** systems, see category 7 |
| 2 | **Active runtime dependencies** | `nl2sql/consultation/` (11 modules), `nl2sql/retrieval/` (9 of 11), `nl2sql/knowledge/` (`repository`, `service`, `reuse`, package), `nl2sql/experience/xparam.py`, `nl2sql/original_db/`, `nl2sql/pgtemp.py` | 26 modules classified *core* plus 4 *data*, about 4,100 lines |
| 3 | **Shared runtime mechanisms from earlier milestones** | `nl2sql/qa/` (7 modules), `nl2sql/m20/context.py`, `nl2sql/diag/arms.py`, `nl2sql/consultant/{workspace,budget}.py`, `nl2sql/m21/profiling.py`, package markers | 16 modules, about 3,100 lines. Includes the SQL statement gate (`diag.arms.check_sql`) and the schema index (`m20.context`) |
| 4 | **Offline knowledge-construction infrastructure** | `nl2sql/knowledge/construct/` (7 modules), `scripts/build_knowledge.py`, `evaluation/original_assets/` (inputs) | no model; about 1,750 lines |
| 5 | **Data assets and metadata** | `evaluation/original_assets/` (the 100-table fixture and its hashes), `nl2sql/original_db/data/` (catalogue metadata), `nl2sql/knowledge/data/` (the pack, manifest, corpus report), `nl2sql/consultant/*.json` (v1.x semantic layer), `demo/fixture.json` (v1.x e-bike fixture) | the evaluation question files are **not** redistributed (hashes only) |
| 6 | **Evaluation harnesses** | `evaluation/supplementary/` (frozen, 30 hashed files), `evaluation/live/` (live drivers and pre-registrations), `evaluation/tools/` (evidence matrix, figures, diagnostics), and the v1.x harnesses `evaluation/{experiments,ep1,harness,l1_harness_v3,l2_harness_v2,live_runners,workload}` | 341 files; the v1.x harnesses serve v1.x receipts and some tests |
| 7 | **Historical implementations and experimental alternatives** | `nl2sql/consultant/` (37 of 39 modules, 10.6k lines), `nl2sql/diag/{d4,d6,d7,arms4,arms6,arms7}.py`, `nl2sql/m20/{adaptive,registry,verify}.py`, `nl2sql/m21/{intent,intent_arm,repair_arms,registry,context_arms}.py`, `nl2sql/experience/{service,xrepo}.py`, `nl2sql/retrieval/{arms,registry}.py`, `nl2sql/canon.py`, `nl2sql/m15ir.py`, `nl2sql/qa/db.py`, `app/consultant_app.py`, `app/qa_app.py`, `demo/`, `scripts/{release,m22_3,...}` | about 20k lines. Of these, 9 modules (5,417 lines) are *loaded* at start-up by default-path imports without being called by the consultation |
| 8 | **Regression tests** | `tests/` (103 files) | most target the v1.x consultant and the engine arms; the consultation-path tests are a minority |
| 9 | **Documentation and engineering articles** | `docs/` (198 files), root `*.md`, `site/` (the article builder) | v2.0.0 pages, v1.x pages with banners, five articles, two archived editions |
| 10 | **Generated artifacts** | `docs/evidence/FINAL_CLAIMS.{csv,json,md}`, `docs/repository/runtime_dependency_map.json`, `figures/**` (svg, pdf, png, `*.points.json`), `figures/architecture/MANIFEST.json`, `docs/articles/figures/covers/`, `docs/articles/EVIDENCE_TRACE_VALUES.csv`, `evaluation/receipts/**`, `evaluation/data/` | each has a generator or a producer; none is edited by hand |
| 11 | **Potentially redundant or obsolete** | see [section 5](#5-candidates-for-redundancy-or-obsolescence) | nothing was removed; each candidate has a reason it is still here |

## 2. The `nl2sql/` package in numbers

Computed; 112 modules and 28,672 lines. The last column counts modules reached from `app/consultation_app.py` at module level (T), inside a function (L), or not at all.

| package | modules | lines | classes | loaded by the consultation app (T / L / not) |
|---|---:|---:|---|---|
| `consultant` | 39 | 10,916 | historical 37, shared 2 | 3 / 0 / 36 |
| `canon` (module) | 1 | 2,793 | loaded 1 | 1 / 0 / 0 |
| `knowledge` | 11 | 2,299 | offline 7, core 4 | 4 / 0 / 7 |
| `m20` | 5 | 2,651 | shared 2, historical 2, loaded 1 | 3 / 2 / 0 |
| `m21` | 7 | 1,903 | historical 5, shared 2 | 2 / 4 / 1 |
| `consultation` | 11 | 1,876 | core 11 | 11 / 0 / 0 |
| `qa` | 8 | 1,581 | shared 7, historical 1 | 7 / 0 / 1 |
| `diag` | 8 | 1,449 | loaded 6, shared 2 | 6 / 2 / 0 |
| `experience` | 4 | 1,346 | core 2, historical 2 | 2 / 2 / 0 |
| `retrieval` | 11 | 1,143 | core 9, historical 2 | 9 / 2 / 0 |
| `m15ir` (module) | 1 | 391 | loaded 1 | 1 / 0 / 0 |
| `original_db` | 4 | 266 | data 4 | 4 / 0 / 0 |
| `pgtemp` (module) | 1 | 55 | test-infra 1 | 1 / 0 / 0 |
| package root | 1 | 3 | shared 1 | 1 / 0 / 0 |

By class: core 3,855 lines, shared 3,080, loaded 5,417, data 266, offline 1,757, test-infra 55, historical 14,242. **About half of the package's lines are the v1.x consultant and experimental arms that the v2.0.0 application never calls; a further fifth is imported at start-up without being called.** The per-module table is in the [dependency map](RUNTIME_DEPENDENCY_MAP.md#7-generated-module-table).

## 3. The contested directories, answered

| Question | Answer |
|---|---|
| **`nl2sql/consultant/` against `nl2sql/consultation/`** | Different systems. `consultation/` is the v2.0.0 controller (11 modules, 1,876 lines, the default path). `consultant/` is the v1.x seven-table consultant (typed plans, reviewed SQL operators, export; 39 modules, 10,916 lines), kept for v1.x reproducibility and imported by 53 test files and the v1.x harnesses. The v2.0.0 controller takes exactly two modules from it: `workspace.py` (the versioned state) and `budget.py` (token budget). A test asserts that no other `consultant` import exists in `consultation/` |
| **`nl2sql/diag/`** | Names the development milestone that wrote the SQL-writing arms D0 to D7. On the default path it is *shared* through one file, `arms.py`, which holds `check_sql` (the single-SELECT, authorized-relations statement gate) and `render_schema`. The other six modules (`d4`, `d6`, `d7`, `arms4`, `arms6`, `arms7`) are loaded because `qa/engine.py` imports the default arm registry, and are not called by the consultation |
| **`nl2sql/m20/`** | `context.py` (757 lines) is the **schema index** the `retrieval/` package is built on (BM25 documents, anchors, bridge search, budget loop): shared and executed. `verify.py` (1,221 lines) is the SQL verifier of the engine arms, imported by `qa/authorization.py` and not called by the consultation. `adaptive.py` and `registry.py` are experimental arms reached only through `QA_ARM_REGISTRY` |
| **`nl2sql/m21/`** | `profiling.py` (the stage timer) is used by `qa/session.py`. The rest (`intent`, `intent_arm`, `repair_arms`, `registry`, `context_arms`) are intent-aware repair arms and the M21 registry, reached only through `QA_ARM_REGISTRY=m21` or by tests |
| **`nl2sql/experience/`** | `xparam.py` (typed parameter derivation and binding) is **core**: the offline verifier and the online reuse both use it. `service.py` and `xrepo.py` are the M8-B writable experience repository (admission by confirmation, the model the v2.0.0 design rejected); the controller takes one helper (`_tables`) from `service.py` |
| **The three Streamlit entry points** | `consultation_app.py` is v2.0.0. `consultant_app.py` is the v1.x consultant and is what `scripts/release/{journeys,demo_offline}.py` and the screenshots in `docs/demo/` drive. `qa_app.py` is the single-question application, driven by `make smoke`, `scripts/run_demo.py` and the CI smoke job |
| **Historical documentation that still describes an earlier default architecture** | `docs/ARCHITECTURE.md`, `CONSULTANT.md`, `PRODUCTION_READINESS.md`, `guide/*` (except `SECURITY.md`, partly), `demo/{APPLICATION_WALKTHROUGH,WALKTHROUGH,DEMO_SCENARIOS,QA_APP}.md` and `nl2sql/README.md`. The docs carry a *Historical (v1.x)* banner; **`nl2sql/README.md` does not and is stale** (it says the consultant is "the product" and that `diag`, `m20` and `m21` are "used by default") |

## 4. Findings

Observations a maintainer or a reviewer should know. None changes a number or a claim.

| # | Finding | Consequence |
|---|---|---|
| F1 | The SQL statement gate (`check_sql`) lives in `nl2sql/diag/arms.py`, a file named for an experimental arm | a restructuring that "quarantines the arms" would, if done by directory, remove the safety gate |
| F2 | The retrieval engine lives in `nl2sql/m20/context.py`; `retrieval/` wraps it | same risk; and `retrieval/` alone does not show the algorithm |
| F3 | 5,417 lines in 9 modules are imported at start-up but not called (`canon`, `m15ir`, `diag/*`, `m20/verify`) | import-time cost and reader confusion, not behaviour |
| F4 | `nl2sql/README.md` describes the v1.x defaults | stale for v2.0.0; **not edited here** because `nl2sql/` is the qualified runtime path (R2 item) |
| F5 | `demo/` (D1 to D4), `docs/demo/screenshots/`, `app/consultant_app.py`, `scripts/release/` belong to the v1.x consultant | no recorded screenshot or transcript of the v2.0.0 page exists |
| F6 | `make smoke` and the CI smoke job run `app/qa_app.py`, not the consultation page | the consultation page is covered by `tests/test_consultation_app.py` only |
| F7 | Package metadata says version `1.3.0` (`pyproject.toml`, `nl2sql/__init__.py`, `CITATION.cff`); the release is v2.0.0; `tests/test_provenance.py` requires the first two to agree | an owner decision: changing it edits protected files |
| F8 | Three generations of architecture figures coexist; `fig_f1` and `fig_f2` do not mark optional mechanisms | [a new, consistent set](../../figures/architecture/README.md) was added; old figures kept (referenced by receipts) |
| F9 | `docs/adr/` (nine v1.x decisions) and `docs/ARCHITECTURE_DECISIONS.md` (23 v2.0.0 decisions) are both "decision records" | a banner was added to `docs/adr/README.md` |
| F10 | `docs/SYSTEM_DESIGN.md` section 11 "Not shown" (no dense or hybrid result, no agent baseline) predates the supplementary study | a dated update note was added; the text was not rewritten |
| F11 | CI runs lint, the offline tests, the single-question smoke and a dependency audit; it does not run the evaluator tests, the evidence-matrix check, the diagram check, the dependency-map check or a link check | proposed for R2 (workflow files are protected in R1) |
| F12 | `RELEASE_IDENTITY.json` at the root carries the file hashes of **V1.2.1**, not v2.0.0 (its own note says so) | easy to misread next to a v2.0.0 identity; the v2.0.0 identity is in the README, the system design and `docs/release/PUBLICATION_PREPARATION.md` |
| F13 | Most of the test suite (53 of 103 files import `consultant`) exercises the v1.x consultant and the arms | "2,186 tests" is a measure of the whole package, not of the consultation path |

## 5. Candidates for redundancy or obsolescence

Nothing was removed. Each item is here for a stated reason, and the right-hand column says what R2 would do (see [the plan](REPOSITORY_RESTRUCTURING_PLAN.md)).

| Candidate | Why it looks obsolete | Why it is still here | R2 treatment |
|---|---|---|---|
| `nl2sql/consultant/` (except `workspace`, `budget`) | v1.x system | 53 test files; v1.x receipts reproduce through it; imported by the v1.x harnesses | move under a `legacy` namespace with import shims, or leave and mark |
| `nl2sql/diag/{d4,d6,d7,arms4,arms6,arms7}`, `m20/{adaptive,registry,verify}`, `m21/{intent,intent_arm,repair_arms,registry,context_arms}` | engine arms not used by the consultation | 16 + 9 + 5 test files import them; `qa/engine.py` imports a registry at module level | decouple the module-level import first, then move |
| `nl2sql/canon.py`, `nl2sql/m15ir.py` | an off-by-default IR | imported at module level by `diag/arms.py` | move with `diag` |
| `nl2sql/experience/{service,xrepo}.py` | the writable repository design the release rejected | one helper is imported by the controller; 7 test files | extract the helper, then move |
| `nl2sql/retrieval/{arms,registry}.py` | recovery-stage engine arm | lazily reachable by configuration | move with the arms |
| `evaluation/{experiments,ep1,harness,l1_harness_v3,l2_harness_v2,live_runners,workload}` | v1.x evaluation | their receipts and several tests | relocate under a historical folder with the receipts' paths preserved |
| `app/consultant_app.py`, `app/qa_app.py`, `scripts/run_demo.py`, `scripts/release/`, `scripts/qa_fake_llm.py` | earlier systems | the CI smoke job, the v1.x screenshots, `make consultant` | keep the commands working; mark |
| `demo/`, `docs/demo/screenshots/`, `docs/articles/{first_edition,v1_3_edition}`, `figures/fig0*`..`fig10*`, `figures/readme_excerpts/`, `figures/editorial/` | v1.x | referenced by receipts, registers and the archived editions | documentation relocation with stubs only if links can be preserved |
| `docs/evidence/{CLAIM_MATRIX,EVALUATION_REGISTER,EVIDENCE_INDEX}.*` | v1.x registers | `FINAL_CLAIMS` is the v2.0.0 matrix | keep; already bannered |
| `RELEASE_IDENTITY.json` | V1.2.1 hashes | read by `evaluation/harness/common.py` and cited by `docs/repository/MANIFEST.md` and `docs/REPRODUCE.md` | keep; document |

## 6. What is not in this repository

By design (see [MANIFEST.md](MANIFEST.md)): the evaluation datasets (hashes only), raw live records, the independent evaluator's sealed material and private ledgers, working documents of the release and review process, and the generator program of the original data, which was not recovered.
