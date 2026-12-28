# Runtime dependency map

What the v2.0.0 application loads, which parts of the earlier-milestone packages it actually uses, and who else depends on each package. It exists because directory names such as `diag`, `m20` and `m21` carry development history, not role, and because a restructuring must not assume a module is unused merely because of its name.

**How it was made.** `python -I evaluation/tools/runtime_dependency_map.py` parses every Python file in the repository with `ast` (it imports and executes nothing, so it needs none of the runtime dependencies), writes [runtime_dependency_map.json](runtime_dependency_map.json) and refreshes the generated table at the end of this page; `--check` fails if either has drifted. The classification of each module is a judgement written in the tool; the reachability and the symbol use are computed.

**What the static pass can and cannot say.**
- It reports a module as *loaded* when an `import` statement reaches it from the entry point, at module level (`T`) or inside a function (`L`). A lazy edge depends on a call or a configuration, which a static pass cannot decide.
- *Symbol use* lists the names a default-path module takes from an earlier-milestone package. Attribute access through a variable that is not a module alias is not followed, and a computed `import_module` name is reported as `<computed>`.
- It does not run the application, so it cannot say which functions execute in a given turn. The statements about the default path below are this map **plus a reading of the call sites**. No runtime import trace was taken: the pinned environment (`psycopg`, `sqlglot==30.33.0`, `pgserver`) was not available in the environment used for this work.

## 1. The default v2.0.0 execution path

Entry point: `python -m streamlit run app/consultation_app.py`.

```
app/consultation_app.py
 ├─ original_db.loader.original_database()      disposable PostgreSQL (pgtemp), 100-table fixture, read-only role qa_reader
 │    └─ original_db.identity.verify_database() counts and hashes
 ├─ knowledge.repository.KnowledgeRepository.load()   read-only pack, hash and digest checks
 ├─ knowledge.service.KnowledgeService(references=False, executable=True)
 │    └─ knowledge.reuse.ExecutableReuse  ──▶ experience.xparam (typed slots)
 ├─ qa.engine.Engine(dsn, chat, "R1", registry={"R1": <raises>})        the consultation never uses the engine's arms
 └─ consultation.controller.Consultation.send(text)
      ├─ _ensure_current          engine.schema_fingerprint            catalogue changed? void artifacts and approvals
      ├─ _gather                  consultation.progressive.ProgressiveRetriever
      │                            └─ retrieval.context.ContextService ──▶ m20.context (BM25 index, anchors, bridges, budget)
      │                                                                    retrieval.relgraph (declared-key graph)
      │                                                                    retrieval.docs (scoped catalogue)  retrieval.render
      ├─ _decide                  consultation.gateway.ModelGateway ──▶ qa.engine.LLMChat   (the only model call site besides SQL and guidance)
      ├─ _act: recommend | specify (consultation.spec) | extract | lookup (knowledge.reuse) | profile | guide
      ├─ _generate / _static      consultation.sqlcheck + consultation.contract     (one bounded repair)
      ├─ _submit                  qa.session.QASession.submit ──▶ qa.engine.validate_sql ──▶ diag.arms.check_sql + qa.sqlguard.check_functions + EXPLAIN
      └─ approve(run_id)          qa.session approval binding ──▶ qa.engine.execute (read-only) ──▶ consultation.verify ──▶ consultation.export
 state:  consultant.workspace.Workspace   versioned artifacts and invalidation
```

## 2. What the default path takes from earlier-milestone packages

The consultation controller does not call any engine arm and does not use the v1.x consultant: `tests/test_consultation_audit.py::test_the_consultation_never_uses_the_engine_arms_or_the_seven_table_consultant` asserts that the only `consultant` import in `nl2sql/consultation/` is `consultant.workspace`. The default path nevertheless executes a small number of mechanisms that live in packages named for earlier milestones. These are **shared runtime mechanisms**, not historical alternatives:

| Mechanism | Where it lives now | Used by the default path for |
|---|---|---|
| the schema index: table and column BM25, anchors, bridge search, adaptive context, the token budget loop | `nl2sql/m20/context.py` (757 lines) | `retrieval/context.py`, `retrieval/index.py`, `retrieval/render.py` (`ContextConfig`, `ContextResult`, `Evidence`, `Signal`, `adaptive_context`, `expand_context`, `SchemaIndex`, `content_terms`) |
| **the statement gate** `check_sql`: a single SELECT, authorized relations only, no writes or DDL, no catalogue-lookup casts | `nl2sql/diag/arms.py` | `qa/engine.py` (`validate_sql`, authorization of each statement) |
| schema rendering for column text | `nl2sql/diag/arms.py` (`render_schema`) | imported by `m20/context.py` |
| the versioned workspace | `nl2sql/consultant/workspace.py` | `consultation/controller.py` |
| the token counter and context budget check | `nl2sql/consultant/budget.py` | `qa/engine.py`, `retrieval/context.py` |
| the stage timer | `nl2sql/m21/profiling.py` | `qa/session.py` |
| approval-bound execution | `nl2sql/qa/` (engine, session, authorization, config, charts, sqlguard) | everything that runs a statement |
| typed parameter binding for reuse | `nl2sql/experience/xparam.py` | `knowledge/reuse.py` |

Two of these are worth stating plainly, because a reader would not guess them from the names: **the SQL safety gate is in `diag/arms.py`, and the retrieval engine is in `m20/context.py`.**

**Loaded at start-up but not called by the consultation.** `qa/engine.py` imports `diag.arms6.ARMS` for its default arm registry, and `qa/authorization.py` imports `diag.d4` and `m20.verify` for the arm helpers (`propose_deferred`, `review_approved`). Those imports pull in `diag/arms4.py`, `arms6.py`, `arms7.py`, `d4.py`, `d6.py`, `d7.py`, `m20/verify.py` (1,221 lines), and, through `diag/arms.py`, `canon.py` (2,793 lines) and `m15ir.py`. They are classified **loaded** in the table below: present in the process, not used by a consultation turn. The consultation supplies its own stub registry to the engine.

**Reached only through a configuration or a call.** `qa/engine.py::_default_registry` imports `m20.registry`, `m21.registry` or `retrieval.registry` only when `QA_ARM_REGISTRY` is `m20`, `m21` or `recovery`, and `consultation/controller.py::_sql_tables` imports `experience.service` for one helper (`_tables`). Everything those pull in (`m20/adaptive.py`, `m21/intent*.py`, `m21/repair_arms.py`, `experience/service.py`, `experience/xrepo.py`, `retrieval/arms.py`) shows `L` in the table.

## 3. Configuration and dynamic edges

| Switch | Effect | Where |
|---|---|---|
| `NL2SQL_LLM_URL`, `NL2SQL_LLM_MODEL`, `NL2SQL_LLM_TIMEOUT` | a real model instead of the scripted demo model | `app/consultation_app.py` |
| `QA_ARM_REGISTRY` = `m20`, `m21`, `recovery` | selects an engine arm registry (lazy import); **never used by the consultation** | `nl2sql/qa/engine.py`, documented in `nl2sql/qa/config.py` |
| `QA_ARM` | selects an engine arm | `nl2sql/qa/config.py` |
| `QA_EVAL_HARNESS=1` | allows a writable experience repository (offline authority only) | `nl2sql/experience/xrepo.py` |
| `QA_ORIGINAL_ASSETS_DIR` | the evaluation assets for the offline pack build and the 109th evaluator test | `scripts/build_knowledge.py`, `evaluation/supplementary/tests` |
| `m15canon`, `m15ir` flags | the canonical-intent IR (off by default) | `nl2sql/canon.py`, `nl2sql/m15ir.py` |
| computed `import_module` | `nl2sql/consultant/trace.py`, `scripts/diag_live.py`, `evaluation/l1_harness_v3/l1_score.py`, `evaluation/supplementary/__main__.py`, `tests/test_trace.py` | none is on the v2.0.0 consultation path |
| subprocess | `nl2sql/consultant/sandbox_worker.py` is started as a worker process by the v1.x sandbox | v1.x only |

## 4. Who else imports each package

Counts are files that import the package from outside it (computed). The consultation path is a small consumer of the older packages; the **evaluation harnesses and the test suite are the large ones**, which is what constrains any move.

| Package | Imported from outside by (files) | Notes |
|---|---|---|
| `consultant` | tests 53, `evaluation/experiments` 17, `evaluation/l1_harness_v3` 5, harnesses 4, `evaluation/live_runners` 4, scripts 3, `evaluation/l2_harness_v2` 3, app 1 (`consultant_app`), demo 1, and from the default path `consultation` 1, `qa` 1, `retrieval` 1 | v1.x consultant; on the default path only `workspace` and `budget` |
| `diag` | tests 16, `nl2sql`: `consultant` 3, `m20` 4, `m21` 4, `qa` 2, `retrieval` 1 | 15 test files import `diag.arms` |
| `m20` | tests 9, `m21` 5, `retrieval` 3, `qa` 2, `evaluation/supplementary` 3 (frozen), `evaluation/tools` 2 | `m20/context.py` is the shared piece |
| `m21` | tests 5, `qa` 2, `retrieval` 1, `consultant` 1, app 1 (`qa_app`) | only `profiling.py` is on the default path |
| `experience` | tests 7, `knowledge` 2, `consultation` 1, `evaluation/live` 1, `evaluation/tools` 1 | `xparam` is core; `service` and `xrepo` are historical |
| `knowledge` | tests 6, `evaluation/supplementary` 6 (frozen), `evaluation/live` 4, `evaluation/tools` 4, app 1, scripts 1 | |
| `original_db` | tests 16, `evaluation/tools` 5, `evaluation/live` 4, `evaluation/supplementary` 5 (frozen), app 1 | |
| `retrieval` | `evaluation/supplementary` 11 (frozen), tests 12, `consultation` 5, `evaluation/tools` 3, `knowledge` 2, `qa` 1, `evaluation/live` 1 | |
| `qa` | tests 41, `evaluation/*` many (supplementary 8, live 6, experiments 6), `consultant` 10, app 3, scripts 2 | |

**The frozen evaluator.** `evaluation/supplementary/` is hash-verified (30 files, `python -m evaluation.supplementary verify`) and cannot be edited. It imports, among others, `nl2sql.consultant.workspace`, `nl2sql.consultation.{controller,gateway,progressive,prompts,sqlcheck,verify}`, `nl2sql.knowledge.{repository,reuse,service,construct.*}`, `nl2sql.m20.context`, `nl2sql.original_db.{identity,loader}`, `nl2sql.pgtemp`, `nl2sql.qa.{engine,session,authorization}` and `nl2sql.retrieval.{context,docs,index,relgraph}`. **Every one of those dotted paths must keep importing, unchanged in behaviour, after any restructuring.** The live drivers in `evaluation/live/` and the pre-registrations that name them have the same constraint.

## 5. Packaging

`pyproject.toml` packages `nl2sql*` only (`[tool.setuptools.packages.find] include = ["nl2sql*"]`) with package data for `nl2sql.consultant` (`*.json`: the reviewed semantic layer and concept rules, needed by the v1.x consultant), `nl2sql.original_db` (`data/*.json`: catalogue metadata) and `nl2sql.knowledge` (`data/*.json`: the pack, manifest and corpus report). `app/`, `scripts/`, `evaluation/`, `tests/`, `demo/` and `site/` are not packaged. Consequences for a move:
- a module moved to a new package is picked up automatically by `find` if it stays under `nl2sql/`; **package data is keyed by package name**, so moving a package that carries JSON requires editing `pyproject.toml`;
- the installed version label is `1.3.0` (`pyproject.toml`, `nl2sql/__init__.py`, `CITATION.cff`) while the release is v2.0.0; `tests/test_provenance.py` requires the first two to agree. This is a labelling question for the owner, not a dependency.

## 6. Test coupling

Test files that import each `nl2sql` package (computed): `consultant` 53, `qa` 41, `diag` 16, `original_db` 16, `consultation` 14, `retrieval` 12, `m20` 9, `experience` 7, `knowledge` 6, `pgtemp` 6, `m21` 5. The consultation-path tests (`test_consultation_*`, `test_knowledge_*`, `test_release_correction_*`, `test_retrieval_stage1`) are a minority of the 103 test files: most of the suite exercises the v1.x consultant and the engine arms, which is why the 2,186-test figure is not a measure of the consultation path alone.

## 7. Generated module table

Regenerate with `python -I evaluation/tools/runtime_dependency_map.py`; check with `--check`. Classes: **core** written for the v2.0.0 architecture and executed on its default path; **shared** earlier-milestone code the default path executes; **loaded** earlier-milestone code imported at start-up and not called by the consultation; **data** database identity, loading and metadata; **offline** knowledge construction; **test-infra** the disposable PostgreSQL; **historical** v1.x consultant and experimental arms.

<!-- BEGIN GENERATED: module table -->

**Summary** (`T` = imported at module level, `L` = imported inside a function, `-` = not reached; computed from the import graph)

| class | modules | lines |
|---|---:|---:|
| core | 27 | 3,965 |
| shared | 16 | 3,088 |
| loaded | 9 | 5,417 |
| data | 4 | 274 |
| offline | 7 | 1,757 |
| test-infra | 1 | 74 |
| historical | 49 | 14,242 |
| **total** | **113** | **28,817** |

| module | lines | class | consultation app | v1.x app | single-question app | role |
|---|---:|---|:-:|:-:|:-:|---|
| `nl2sql/__init__.py` | 3 | shared | T | T | T | package marker |
| `nl2sql/canon.py` | 2793 | loaded | T | T | T | canonical intent IR; imported at module level by diag.arms (a flag, off by default, enables its use) |
| `nl2sql/consultant/__init__.py` | 1 | historical | T | T | L | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/access.py` | 98 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/budget.py` | 158 | shared | T | T | L | token counting and the context budget check |
| `nl2sql/consultant/canonical.py` | 71 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/claims.py` | 91 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/compare.py` | 35 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/compile.py` | 193 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/consultant.py` | 692 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/context.py` | 265 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/data.py` | 260 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/dataset.py` | 595 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/discovery.py` | 261 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/editing.py` | 111 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/evaluate.py` | 337 | historical | - | - | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/facts.py` | 180 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/faults.py` | 49 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/governance.py` | 340 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/groups.py` | 100 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/intent.py` | 319 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/ledger.py` | 128 | historical | - | L | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/methodology.py` | 531 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/provenance.py` | 70 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/questions.py` | 117 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/registry.py` | 93 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/requirements.py` | 1235 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/routing.py` | 48 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/sandbox.py` | 137 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/sandbox_worker.py` | 132 | historical | - | - | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/scope.py` | 177 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/service.py` | 2089 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/sqlchecks.py` | 362 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/temporal.py` | 190 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/trace.py` | 96 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/trajectory.py` | 340 | historical | - | - | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/verify.py` | 415 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/views.py` | 222 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/windows.py` | 93 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/wording.py` | 141 | historical | - | T | - | the v1.x seven-table consultant (typed plans, reviewed operators, export) |
| `nl2sql/consultant/workspace.py` | 144 | shared | T | T | - | the versioned workspace: artifacts, dependencies, invalidation |
| `nl2sql/consultation/__init__.py` | 2 | core | T | - | - | the consultation controller, model gateway, specification, static checks, output contract, verification, export |
| `nl2sql/consultation/contract.py` | 162 | core | T | - | - | the consultation controller, model gateway, specification, static checks, output contract, verification, export |
| `nl2sql/consultation/controller.py` | 627 | core | T | - | - | the consultation controller, model gateway, specification, static checks, output contract, verification, export |
| `nl2sql/consultation/demo_model.py` | 51 | core | T | - | - | the consultation controller, model gateway, specification, static checks, output contract, verification, export |
| `nl2sql/consultation/export.py` | 22 | core | T | - | - | the consultation controller, model gateway, specification, static checks, output contract, verification, export |
| `nl2sql/consultation/gateway.py` | 177 | core | T | - | - | the consultation controller, model gateway, specification, static checks, output contract, verification, export |
| `nl2sql/consultation/identity.py` | 74 | core | T | - | - | the consultation controller, model gateway, specification, static checks, output contract, verification, export |
| `nl2sql/consultation/progressive.py` | 119 | core | T | - | - | the consultation controller, model gateway, specification, static checks, output contract, verification, export |
| `nl2sql/consultation/prompts.py` | 57 | core | T | - | - | the consultation controller, model gateway, specification, static checks, output contract, verification, export |
| `nl2sql/consultation/spec.py` | 136 | core | T | - | - | the consultation controller, model gateway, specification, static checks, output contract, verification, export |
| `nl2sql/consultation/sqlcheck.py` | 418 | core | T | - | - | the consultation controller, model gateway, specification, static checks, output contract, verification, export |
| `nl2sql/consultation/verify.py` | 141 | core | T | - | - | the consultation controller, model gateway, specification, static checks, output contract, verification, export |
| `nl2sql/diag/__init__.py` | 0 | shared | T | T | T | package marker |
| `nl2sql/diag/arms.py` | 437 | shared | T | T | T | contains check_sql, the single-SELECT, authorized-relations statement gate, and the arm helpers |
| `nl2sql/diag/arms4.py` | 6 | loaded | T | T | L | SQL-writing arms D0 to D7 and arm registries; imported by qa.engine, not called by the consultation |
| `nl2sql/diag/arms6.py` | 6 | loaded | T | T | L | SQL-writing arms D0 to D7 and arm registries; imported by qa.engine, not called by the consultation |
| `nl2sql/diag/arms7.py` | 6 | loaded | L | T | L | SQL-writing arms D0 to D7 and arm registries; imported by qa.engine, not called by the consultation |
| `nl2sql/diag/d4.py` | 674 | loaded | T | T | T | SQL-writing arms D0 to D7 and arm registries; imported by qa.engine, not called by the consultation |
| `nl2sql/diag/d6.py` | 215 | loaded | T | T | L | SQL-writing arms D0 to D7 and arm registries; imported by qa.engine, not called by the consultation |
| `nl2sql/diag/d7.py` | 105 | loaded | L | T | L | SQL-writing arms D0 to D7 and arm registries; imported by qa.engine, not called by the consultation |
| `nl2sql/experience/__init__.py` | 0 | core | T | - | - | package marker |
| `nl2sql/experience/service.py` | 282 | historical | L | - | - | the M8-B experience service; the controller takes one helper (_tables) from it |
| `nl2sql/experience/xparam.py` | 370 | core | T | - | - | typed parameter derivation and binding for executable reuse |
| `nl2sql/experience/xrepo.py` | 694 | historical | L | - | - | the writable M8-B experience repository (admission by user confirmation); read-only construction only offline |
| `nl2sql/knowledge/__init__.py` | 5 | core | T | - | - | institutional pack: repository, reference retrieval, executable reuse |
| `nl2sql/knowledge/construct/__init__.py` | 1 | offline | - | - | - | offline knowledge construction: AST analysis, patterns, oracle, verification, recipes |
| `nl2sql/knowledge/construct/build.py` | 258 | offline | - | - | - | offline knowledge construction: AST analysis, patterns, oracle, verification, recipes |
| `nl2sql/knowledge/construct/corpus.py` | 158 | offline | - | - | - | offline knowledge construction: AST analysis, patterns, oracle, verification, recipes |
| `nl2sql/knowledge/construct/oracle.py` | 398 | offline | - | - | - | offline knowledge construction: AST analysis, patterns, oracle, verification, recipes |
| `nl2sql/knowledge/construct/recipes.py` | 231 | offline | - | - | - | offline knowledge construction: AST analysis, patterns, oracle, verification, recipes |
| `nl2sql/knowledge/construct/sqlstruct.py` | 353 | offline | - | - | - | offline knowledge construction: AST analysis, patterns, oracle, verification, recipes |
| `nl2sql/knowledge/construct/verify.py` | 358 | offline | - | - | - | offline knowledge construction: AST analysis, patterns, oracle, verification, recipes |
| `nl2sql/knowledge/repository.py` | 199 | core | T | - | - | institutional pack: repository, reference retrieval, executable reuse |
| `nl2sql/knowledge/reuse.py` | 111 | core | T | - | - | institutional pack: repository, reference retrieval, executable reuse |
| `nl2sql/knowledge/service.py` | 227 | core | T | - | - | institutional pack: repository, reference retrieval, executable reuse |
| `nl2sql/m15ir.py` | 391 | loaded | T | T | T | typed IR helpers imported by canon |
| `nl2sql/m20/__init__.py` | 6 | shared | T | T | T | package marker (imports m20.context) |
| `nl2sql/m20/adaptive.py` | 558 | historical | L | T | L | adaptive computation arms and their registry |
| `nl2sql/m20/context.py` | 757 | shared | T | T | T | the schema index: table and column BM25, anchors, bridge search, adaptive context (the engine under retrieval/) |
| `nl2sql/m20/registry.py` | 109 | historical | L | T | L | adaptive computation arms and their registry |
| `nl2sql/m20/verify.py` | 1221 | loaded | T | T | T | SQL verifier and repair of the engine arms; imported by qa.authorization, used by its arm helpers |
| `nl2sql/m21/__init__.py` | 1 | shared | T | T | T | package marker |
| `nl2sql/m21/context_arms.py` | 207 | historical | - | - | - | intent-aware verification, repair arms and the M21 arm registry |
| `nl2sql/m21/intent.py` | 1148 | historical | L | T | L | intent-aware verification, repair arms and the M21 arm registry |
| `nl2sql/m21/intent_arm.py` | 76 | historical | L | T | L | intent-aware verification, repair arms and the M21 arm registry |
| `nl2sql/m21/profiling.py` | 69 | shared | T | T | T | the stage timer used by qa.session |
| `nl2sql/m21/registry.py` | 34 | historical | L | T | L | intent-aware verification, repair arms and the M21 arm registry |
| `nl2sql/m21/repair_arms.py` | 368 | historical | L | T | L | intent-aware verification, repair arms and the M21 arm registry |
| `nl2sql/original_db/__init__.py` | 3 | data | T | L | L | snapshot identity, loader into a disposable PostgreSQL, catalogue metadata |
| `nl2sql/original_db/identity.py` | 110 | data | T | L | L | snapshot identity, loader into a disposable PostgreSQL, catalogue metadata |
| `nl2sql/original_db/loader.py` | 124 | data | T | - | - | snapshot identity, loader into a disposable PostgreSQL, catalogue metadata |
| `nl2sql/original_db/metadata.py` | 37 | data | T | L | L | snapshot identity, loader into a disposable PostgreSQL, catalogue metadata |
| `nl2sql/pgtemp.py` | 74 | test-infra | T | - | - | disposable PostgreSQL (pgserver) used by the application page, builds and tests |
| `nl2sql/qa/__init__.py` | 1 | shared | T | T | T | approval-bound execution: engine (catalogue, validate, execute), session (approval binding), authorization, config, charts, SQL guard |
| `nl2sql/qa/authorization.py` | 179 | shared | T | T | T | approval-bound execution: engine (catalogue, validate, execute), session (approval binding), authorization, config, charts, SQL guard |
| `nl2sql/qa/charts.py` | 62 | shared | T | T | T | approval-bound execution: engine (catalogue, validate, execute), session (approval binding), authorization, config, charts, SQL guard |
| `nl2sql/qa/config.py` | 135 | shared | T | T | T | approval-bound execution: engine (catalogue, validate, execute), session (approval binding), authorization, config, charts, SQL guard |
| `nl2sql/qa/db.py` | 76 | historical | - | - | L | demo database of the single-question application (qa_app) |
| `nl2sql/qa/engine.py` | 572 | shared | T | T | L | approval-bound execution: engine (catalogue, validate, execute), session (approval binding), authorization, config, charts, SQL guard |
| `nl2sql/qa/session.py` | 524 | shared | T | T | T | approval-bound execution: engine (catalogue, validate, execute), session (approval binding), authorization, config, charts, SQL guard |
| `nl2sql/qa/sqlguard.py` | 40 | shared | T | T | L | approval-bound execution: engine (catalogue, validate, execute), session (approval binding), authorization, config, charts, SQL guard |
| `nl2sql/retrieval/__init__.py` | 3 | core | T | L | L | schema RAG, catalogue documentation, PK/FK graph, BM25F, context rendering |
| `nl2sql/retrieval/arms.py` | 68 | historical | L | L | L | engine arm R1 of the recovery stage (QA_ARM_REGISTRY=recovery); the consultation does not use engine arms |
| `nl2sql/retrieval/bm25f.py` | 333 | core | T | L | L | schema RAG, catalogue documentation, PK/FK graph, BM25F, context rendering |
| `nl2sql/retrieval/context.py` | 174 | core | T | L | L | schema RAG, catalogue documentation, PK/FK graph, BM25F, context rendering |
| `nl2sql/retrieval/docs.py` | 138 | core | T | L | L | schema RAG, catalogue documentation, PK/FK graph, BM25F, context rendering |
| `nl2sql/retrieval/index.py` | 38 | core | T | L | L | schema RAG, catalogue documentation, PK/FK graph, BM25F, context rendering |
| `nl2sql/retrieval/interfaces.py` | 67 | core | T | L | L | schema RAG, catalogue documentation, PK/FK graph, BM25F, context rendering |
| `nl2sql/retrieval/registry.py` | 8 | historical | L | L | L | arm registry of the recovery stage |
| `nl2sql/retrieval/relgraph.py` | 209 | core | T | L | L | schema RAG, catalogue documentation, PK/FK graph, BM25F, context rendering |
| `nl2sql/retrieval/render.py` | 81 | core | T | L | L | schema RAG, catalogue documentation, PK/FK graph, BM25F, context rendering |
| `nl2sql/retrieval/trace.py` | 24 | core | T | L | L | schema RAG, catalogue documentation, PK/FK graph, BM25F, context rendering |

<!-- END GENERATED: module table -->
