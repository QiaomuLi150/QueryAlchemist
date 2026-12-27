# Requirements traceability

This page is the permanent record of QueryAlchemist's original product requirements and where each one stands in this repository. It exists because a later milestone narrowed the system to a smaller database and a smaller set of mechanisms without recording that the original requirements were still in force.

**Change control.** No row below may be removed, weakened or replaced without the owner's explicit written approval, recorded in the last column. A status of *deviated* is a gap to close, not a decision. A requirement that is later retired is moved to the section "Retired requirements" with the approval reference; it is never deleted.

**Domain.** QueryAlchemist is specialised for consumer-credit modelling consultations. Universal Text-to-SQL is not a requirement. Domain specialisation does not imply a small database.

**Status vocabulary.**

| Status | Meaning |
| --- | --- |
| Active | Implemented in this repository and used by the default path |
| Present, off | Implemented in this repository, not used by the default path |
| Private only | Implemented and evaluated in the private development history; not in this repository |
| Partial | Some of the requirement is met; the gap is stated |
| Deviated | The current system does something different from the requirement |
| Missing | No implementation located |

## 1. Original database (DB)

| ID | Requirement | Original implementation | Status here | Gap or action | Owner approval to change |
| --- | --- | --- | --- | --- | --- |
| DB-1 | The target database is the original synthetic consumer-credit database: 100 tables, 950 columns, 10,000 rows (100 per table), 140 foreign keys, 100 primary keys, 10 schemas and business domains, generation seed 20261121, SHA-256 `69c9b2780c3a8d90cd2d518af5a294292dc9e6758f66beeffc076480cfd65df7` | `synthetic_credit_database_100_tables.json`, loaded into PostgreSQL by the original dev loader; verified again by loading it and executing every gold query | **Active (Stage 2).** The consultation (`nl2sql/consultation/`, `app/consultation_app.py`) runs on the original database; the loader and identity checks refuse any other file. The seven-table consultant is not used by it and remains only as historical provenance | Stage 3: evaluation on this database; the generator comparison when the original script is supplied | none |
| DB-2 | The original generator script `generate_synthetic_credit_database.py` is preserved | Named in the original task; not found in any worktree, git history, archive or transcript searched | **Located by the owner; to be supplied.** Registered SHA-256 `72dc1e6df7ea587c8676cede18194289e778c451d64b06cc5eff32c7322b700e` | When the file arrives: keep it as an original artifact, run `evaluation/original_assets/check_generator.py` in an isolated directory, and report any difference from the snapshot. The snapshot stays authoritative and is never replaced automatically | none |
| DB-3 | Realistic row-volume scaling of the same 100-table schema (S1 about 100,000 rows, S2 about 1,000,000 rows; S3 about 10,000,000 configured, not run) | Scale benchmark generator, loader and validators (M9-P3-PREP), integrity-tested at S1 and S2 | Private only | Recover and reference the existing generator; do not write another | none |
| DB-4 | Metadata-only catalogs of 100 to 5,000 tables are retrieval benchmarks and are not mistaken for populated databases | M9-P3-PREP catalog generator | Private only | State the distinction wherever the 5,000-table result is quoted | none |
| DB-5 | The model reads through a read-only role limited to authorised relations | Dev loader plus the authorisation work of later milestones | Active (engine) | None for the engine; the consultant layer must stop assuming one schema | none |

## 2. Evaluation assets and discipline (EV)

| ID | Requirement | Original implementation | Status here | Gap or action | Owner approval to change |
| --- | --- | --- | --- | --- | --- |
| EV-1 | Dataset A: 10,000 questions with canonical SQL (4,911 single-table, 5,089 multi-table), grounded in DB-1 | `synthetic_credit_nl2sql_gold_10000.json`, SHA-256 `7a3e6e9d1af97c5d9a111d6b9e0bc34f6ff0d470a4d3ff79af664bc2589030c5`; all 10,000 gold queries execute on the recovered database (30 return no rows) | Private only | Bring the file and its split manifest under the target tree | none |
| EV-2 | Dataset B (400 partially specified modelling conversations) and Dataset C (300 exploratory consultations), with family-isolated development, validation and final splits | `queryalchemist_partial_modeling_400.json`, `queryalchemist_exploratory_consultation_300.json`, `queryalchemist_eval_split_manifest.json`; source database hash matches DB-1 | Private only | As EV-1 | none |
| EV-3 | Historical results, tags and unfavourable outcomes are preserved | Release tags and evidence directories | Active | None | none |
| EV-4 | Exposed or sealed cases are not presented as unseen evidence; the 308-case bank is a historical baseline | Evaluation protocol | Active | A new protocol is needed for the original database | none |
| EV-5 | System-level comparison against strong baselines (direct SQL with full context where it fits, retrieval-augmented SQL, a tool-using agent) under equal permissions, model and context knowledge | M13 protocol | Partial | Re-run on the original database before any claim | none |

## 3. Runtime retrieval (RAG)

| ID | Requirement | Original implementation | Status here | Gap or action | Owner approval to change |
| --- | --- | --- | --- | --- | --- |
| RAG-1 | Retrieval-augmented generation is a mandatory runtime component: it retrieves table documentation, columns, business definitions and analytical context without placing the whole catalog in the prompt | v0.3.0 hybrid retrieval (dense + BM25 + rank fusion, metadata expansion); BM25F and graph-aware work in M9-P3-PREP; adaptive budgeted context in M20 | **Active (Stage 2).** Every model request is built from a retrieved, budgeted, authorised context pack; the whole catalogue is only a recorded baseline, reference or controlled fallback and no consultation path renders it (a test makes every whole-catalogue renderer fail across all paths). Provisional default ranker: plain BM25; BM25F selectable | Stage 3: whether model-driven reformulation closes the recall gap on vague objectives (one retrieval finds all required tables in 41% of development scenarios) | none |
| RAG-2 | Retrieval is authorisation-aware: it never indexes, scores or returns anything the principal may not read | Authorised catalog scope (M9-I) | **Active (Stage 2).** The scope is the controller's principal; a changed grant rebuilds everything and voids pending approvals and older experience; identifiers the principal cannot read, tables and columns alike (`deny_columns` is the column-level policy), are masked in conversation state, in the SQL request and in guidance, and a statement naming a denied column is never offered for approval; every approval, confirmation and guidance entry point refreshes the catalogue first | Keep the adversarial tests in every suite | none |
| RAG-3 | Business definitions (descriptions, aliases, grain, units) are retrieved with the tables | Semantic metadata generator and consultant semantic layer | Partial | Stage 1 uses the documented introductions and column descriptions of the original database. Business definitions beyond that text (measures, windows, leakage rules) are not yet structured | none |
| RAG-4 | Retrieval is judged end to end, not by recall alone | M19 to M21 context ablations | Active (as a rule) | Apply it to the original database | none |

## 4. Runtime relationship graph (KG)

| ID | Requirement | Original implementation | Status here | Gap or action | Owner approval to change |
| --- | --- | --- | --- | --- | --- |
| KG-1 | A knowledge graph is built from the database's actual primary and foreign keys (140 edges for DB-1) | `nl2sql/kg.py` (graph with join keys and direction), fast path index in M9-P3-PREP | **Active in the retrieval layer (Stage 1).** `RelationalGraph` is built from the live catalogue's declared constraints: 140 exact edges, schema-qualified, with constraint names, referencing and referenced columns, direction, cardinality from constraints and fan-out risk; parallel keys stay distinct | Stage 2: use it for SQL-time relational grounding in the controller | none |
| KG-2 | The graph gives the model valid relationships, join paths and the intermediate tables a multi-table query needs, at generation time | `find_join_paths`, consultation tools, SQL context edges (v0.3.0 to M8) | **Active (Stage 2).** Join paths and exact keys are in every pack the SQL is generated from; the generated SQL is checked so that every join uses a declared foreign key, and fan-out and integer-division risks are reported | Stage 3: measure join correctness on fresh requests with a live model | none |
| KG-3 | The graph is a runtime mechanism, not an illustrative diagram or static description | As KG-2 | **Active (Stage 2).** The graph gates feasibility (unconnected tables make a specification unsupported) and the SQL checks | Stage 2: confirm in the consultant path | none |

## 5. Analytical SQL generation (SQL)

| ID | Requirement | Original implementation | Status here | Gap or action | Owner approval to change |
| --- | --- | --- | --- | --- | --- |
| SQL-1 | The model generates appropriate SQL for dataset extraction. Its expressiveness is not limited to a small set of lending-specific operators | SQL generation pipeline (M2 to M8); governed generator with evidence-driven repair (M20, M21) | **Active (Stage 2).** Flexible, governed LLM-written PostgreSQL is the extraction path; no lending-specific operator vocabulary limits it | Stage 3: quality of live-model SQL on the original database | none |
| SQL-2 | Model-written SQL passes validation, approval, authorisation and read-only execution | Engine, SQL guard, authorisation gateway | Active | Keep unchanged | none |
| SQL-3 | Reviewed deterministic operators remain available for computations they support, and do not define the system's capability | Reviewed operators (M22.4) | Not part of the recovered application. The reviewed lending operators remain in the seven-table consultant; none is needed here | An optional fast path may be added later; it must not restrict expressiveness | none |
| SQL-4 | Semantic repair of generated SQL is evidence-driven and revalidated | M20, M21 | **Partial (Stage 2).** Static schema, relationship, arithmetic and time checks with one repair, and per-property verification, are used. The evidence-driven repair arms (M20, M21) remain in the engine but the consultation does not use them | Stage 3 option: evidence-driven repair over retrieved context | none |

## 6. Consultation (CON)

| ID | Requirement | Original implementation | Status here | Gap or action | Owner approval to change |
| --- | --- | --- | --- | --- | --- |
| CON-1 | The consultant understands modelling objectives; retrieves relevant data; assesses availability and feasibility; recommends approaches and features; discovers relational dependencies through the graph; generates SQL; refines the dataset through conversation; gives modelling guidance after extraction | Consultation agent (M1 to M8), consultant over the M21 engine (M22) | **Active offline (Stage 2).** All twelve steps run in one application, verified with a scripted model on real PostgreSQL and in a Streamlit test | Stage 3: live-model evaluation | none |
| CON-2 | Confirmed requirements persist across turns and revisions invalidate dependent artifacts | Workspace, versioned plans | **Active (Stage 2).** The versioned workspace invalidates SQL, dataset, validation and guidance when the objective, specification or catalogue changes | Remove the single-schema anchor assumptions | none |
| CON-3 | Guidance after extraction is grounded in observed data | Methodology and claim checks | **Active (Stage 2).** Guidance is built from a dataset profile (not rows, not the catalogue), is labelled as model-written and not verified, and sits beside the verification report | As CON-2 | none |

## 7. Verified-experience caching (CA)

| ID | Requirement | Original implementation | Status here | Gap or action | Owner approval to change |
| --- | --- | --- | --- | --- | --- |
| CA-1 | A verified-experience repository supports exact reuse and parameterised reuse of analytical solutions, not a cache of model replies or query results | M8-B (repository, exact reuse, parameterised reuse, hints) | **Active (final implementation milestone).** The institutional pack (`nl2sql/knowledge`) holds independently verified executable templates for L1 exact and L2 parameterised reuse (66 in the release pack); the M8-B repository and parameter templates remain, read-only online, for specification-keyed seeds. Repeated literals bind only as the same established parameter (S2-08). Every other change is a recorded miss | Reuse needs the question wording to match a template as a whole; a paraphrase gets references only. Lookups are not recorded online | none |
| CA-2 | Reuse never carries over an approval or a result: fresh approval, fresh execution, current metadata, permissions and verification policy | M8-B design; M9-I strict mode | **Active (Stage 2).** A hit supplies a candidate statement only; it is re-checked against the current catalogue, offered for a new approval, executed under the current grant and verified again | Keep as a hard rule in any integration | none |
| CA-3 | Admission requires an independent validation basis, not only a passing computation | M8-B admission states | **Active (final implementation milestone).** Resolved by the owner's brief: ordinary user-driven admission is disabled and personal executable caching is not implemented. Analyst confirmation records intent only. Executable experience is admitted only offline, after independent verification (second-implementation oracle on four data conditions, parameter variants, discriminative controls); statements with an open material property are never admitted; the online repository object has no write path and the writable M8-B service cannot be constructed outside the offline authority | Wrong-population SQL cannot enter reuse through confirmation (regression test); an independently verified template is verified for the tested data conditions and values only | owner brief 2026-12-26, section 1 |

## 7b. Institutional knowledge and consultation (KN)

| ID | Requirement | Status here | Evidence | Gap or action | Owner approval to change |
| --- | --- | --- | --- | --- | --- |
| KN-1 | Experience is a compact, representative collection discovered offline from the whole construction corpus (A: 10,000; B and C construction splits), not stored question-answer pairs | **Active.** 192 entries from 10,490 cases: 86 patterns, 66 verified templates, 28 recipes, 12 playbooks | `docs/KNOWLEDGE.md`, `nl2sql/knowledge/data/CORPUS_REPORT.json`, `scripts/build_knowledge.py` | Coverage is structural, not semantic equivalence; 64 of 86 patterns stay reference-only | owner brief 2026-12-26 |
| KN-2 | Construction is isolated from evaluation: construction-covered cases are classified as such; reserved and sealed assets are not read; hidden states and scenario answers are not kept | **Active** | source manifest in `MANIFEST.json`; `tests/test_knowledge_pack.py` | The qualification pack additionally excludes held-out topics | owner brief |
| KN-3 | Three entry types (A computational, B recipes, C playbooks) in one repository with one retrieval interface | **Active** | `nl2sql/knowledge/repository.py` | Retrieval is BM25; no embedding comparison was made by design | owner brief |
| KN-4 | The online application has read-only access to institutional experience; ordinary users cannot admit | **Active** | `tests/test_knowledge_controller.py`, `tests/test_stage3a_controls.py` | Pack authenticity depends on file permissions (hash chain, no signature) | owner brief |
| KN-5 | Executable templates only after independent verification; reference-only otherwise | **Active** | `construct/verify.py`, `construct/oracle.py` | The oracle covers 22 intents | owner brief |
| KN-6 | Experience RAG, schema RAG and the PK/FK graph work together; experience-derived tables are authorised and graph-grounded; traces recorded | **Active** | `consultation/controller.py _gather`, `knowledge/service.py expansion`; `TurnResult.knowledge` | | owner brief |
| KN-7 | Fully specified, partially specified and exploratory requests are handled differently; uncertainty is typed; profiling is governed; feasibility separates established from assumed | **Active** (behaviour measured live, see the report) | `consultation/prompts.py`, `controller._profile` | Behaviour is model-dependent | owner brief |
| KN-8 | End-to-end processing deadline, call and retrieval caps, one repair; late replies cannot change finished state | **Active** | `gateway.TurnClock`, `tests/test_knowledge_controller.py` | | owner brief |
| KN-9 | Independent switches for experience references and executable reuse | **Active** | `knowledge.service.KnowledgeConfig` | | owner brief |

## 8. Execution governance (GV)

| ID | Requirement | Original implementation | Status here | Gap or action | Owner approval to change |
| --- | --- | --- | --- | --- | --- |
| GV-1 | Authorisation and scope enforcement from the database's real grants | M9-I catalog scope; engine authorisation gateway (M22.4) | Active (gateway); Partial (identity) | Identity is the principal the application is configured with; authenticated identity (M9-I) is not restored | none |
| GV-2 | Durable state: jobs, fenced workers, transactional publication, telemetry | M9-I control plane | Private only | State in the repository is in-memory; restoring it is a separate decision | none |
| GV-3 | Approval-bound, read-only, time-bounded execution; dataset verification; provenance; reproducible export | Engine, consultant, export | Active | None | none |
| GV-4 | Context-budget management and bounded concurrency | V1.1 | Active | Context-budget management exists (V1.1). Retrieval-first context now enforces its own catalogue-part budget with the same estimator and reports `budget_exceeded` instead of exceeding it silently | none |
| GV-5 | Observability: traces of which component contributed to each step | Trace module | **Active (Stage 2).** Retrieval traces and counters, per-request model-gateway records (path, tokens, tables named), experience events | Retrieval trace (ranking, anchors, paths, tokens, latency, fallback) and process counters exist (Stage 1); graph and cache counters for the controller are Stage 2 | none |

## Retired requirements

None. No retirement has been approved.
