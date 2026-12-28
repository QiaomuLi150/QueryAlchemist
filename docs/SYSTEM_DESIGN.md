# QueryAlchemist system design

**Scope.** This document describes **version 2.0.0**, the corrected candidate (runtime commit `8c01879`): the independently evaluated candidate `7249200c966fbfa262d3ba97643790ae54513405` (tree `97dee2f1d464526bf29e07117d2fa2465663fd3c`, institutional pack SHA-256 `3ca039c9e32c364e5a8113054176578841056498a2c7fce6979d8f63937b0abe`) plus the bounded release corrections listed in [evidence/RELEASE_CORRECTION.md](evidence/RELEASE_CORRECTION.md) (corrected pack SHA-256 `15a41e581e13bd4ea780c9236b5de4cd793cb103439e11a51949376ffae4e20d`; identities in [release/PUBLICATION_PREPARATION.md](release/PUBLICATION_PREPARATION.md)). Where behaviour differs between the two, both are stated and labelled. QueryAlchemist is an experience-augmented, knowledge-grounded AI data consultant for consumer-credit modelling. It is a production-oriented system design prototype on synthetic data. It is not a deployed multi-tenant service and it is not a universal NL2SQL system.

Every number here is traced in [docs/evidence/FINAL_CLAIMS.md](evidence/FINAL_CLAIMS.md). Decisions, alternatives and the class of evidence behind each are in [ARCHITECTURE_DECISIONS.md](ARCHITECTURE_DECISIONS.md); a study guide with the hard questions is [TECHNICAL_INTERVIEW_GUIDE.md](TECHNICAL_INTERVIEW_GUIDE.md). Each mechanism is labelled **deterministic** (code decides, tests cover it) or **model-dependent** (a language model proposes; code checks the proposal; the behaviour is a measurement, not a property).

![Architecture](../figures/final/fig_f1_architecture.png)

*Design diagram (no measurement), from `evaluation/tools/make_final_figures.py`.*

---

## 1. What the system is for

A data scientist building a consumer-credit model needs more than a query. They have to choose a target, the population, one row per what, which features, which observation windows (without leaking the future), and they have to find out whether the data supports any of it. The analyst may arrive with:

| Request kind | Example | What a good consultant does |
| --- | --- | --- |
| Fully specified | "One row per credit account with credit limit and the highest days past due on any delinquency event, all accounts." | No questions. Specify, write the statement, show it for approval, run it, verify it. |
| Partially specified | "I need a comparison of verified earnings versus declarations across our portfolio." | Find what the data offers, then ask the one thing only the analyst can settle (grain, population, target, window), keeping what is already settled. |
| Exploratory | "Let's start with a predictive idea for mortgage escrow; I'm not convinced that's where we'll end up." | Feasible directions, their data, trade-offs, leakage and target risks, and a next step. No SQL is forced. |

Users are one analyst per session, governed by the database's real grants. The data is the original synthetic consumer-credit database: 100 tables, 950 columns, 10,000 rows (100 per table), 100 primary keys, 140 foreign keys, 10 schemas, seed 20261121, snapshot SHA-256 `69c9b278…`. The snapshot is shipped in `evaluation/original_assets/` and verified on every load.

### 1.1 Why this is not ordinary Text-to-SQL

Ordinary Text-to-SQL maps a well-formed question over a known schema to a query and is judged by whether the result equals a reference. A consumer-credit modelling consultant differs in six ways, and each difference is an architectural requirement.

| What is different | Requirement | Architecture | Where |
| --- | --- | --- | --- |
| The catalogue is large: 100 tables, 950 columns; the whole of it is 26,660 tokens against a 13,384-token input limit | Every request must carry only what it needs | Retrieval-first context with a hard budget and pinned tables | 4.2, ADR-01/02 |
| Relationships are many and easy to get wrong: 140 declared keys, parallel keys, one-to-many joins that multiply rows | A join must follow a declared key; a claim of feasibility must be computed | A runtime PK/FK graph: paths, bridges, fan-out, feasibility, static checks | 4.3, ADR-03 |
| Objectives are incomplete: target, population, grain, window and leakage are decisions, not facts in the data | The system must ask, record and revise | Structured consultation: typed decisions, a versioned specification, computed feasibility | 4.5, 4.6, ADR-11/12/13 |
| Work recurs: institutions ask similar questions and take similar approaches | Reuse what is known without trusting it blindly | A read-only institutional pack of patterns, recipes, playbooks, templates | 3, 4.4, ADR-05/06/07 |
| Some computations repeat exactly | A verified statement should not depend on a fresh model write | Verified reuse of exact or typed-parameter matches, with a new approval each time | 4.8, ADR-15/16/17/18/19 |
| A plausible wrong answer passes every structural check: a wrong population is still a valid query | Nothing runs unseen; claims are separated into established and not | Governed execution: approval bound to the exact statement, read-only role, per-property verification | 4.10, ADR-20/21/22 |

The system is therefore judged on safety and discipline as well as on correctness: how often a wrong dataset is *published*, whether a request that is not a SQL request is not forced into SQL, whether a changed requirement voids what depended on it. It is not judged only on execution accuracy, and the evaluation reports both.

---

## 2. Component map

| Layer | Module | Responsibility | Kind |
| --- | --- | --- | --- |
| Data identity | `nl2sql/original_db/{identity,loader,metadata}.py` | verify the snapshot and the loaded database; load it into a disposable PostgreSQL with a read-only role | deterministic |
| Catalogue and scope | `nl2sql/retrieval/docs.py` (`CatalogDocs`, `Scope`) | the live authorised catalogue joined with documentation; per-principal visible tables and columns; redaction | deterministic |
| Schema RAG | `nl2sql/retrieval/context.py` (`ContextService`), `nl2sql/m20/context.py`, `index.py`, `bm25f.py` | budgeted context pack: BM25 anchors, bridge tables from the graph, matched columns, insufficiency signals | deterministic |
| Progressive retrieval | `nl2sql/consultation/progressive.py` (`ProgressiveRetriever`) | the model's own retrieve queries, hint tables, declared-key expansion; the deterministic clause loop is an opt-in, off by default; reports why it stopped | deterministic |
| PK/FK graph | `nl2sql/retrieval/relgraph.py` (`RelationalGraph`) | declared keys only; join paths, bridge tables, fan-out notes, connectivity | deterministic |
| Experience RAG | `nl2sql/knowledge/{repository,service}.py` | read-only pack; BM25 over entries under an explicit `ReferencePolicy`; grounding against the scope; graph-validated expansion candidates; **opt-in** | deterministic |
| Executable reuse | `nl2sql/knowledge/reuse.py`, `nl2sql/experience/xparam.py` | L1/L2 matching of the analyst's own words to verified templates; typed binding; AST guard | deterministic |
| Orchestration | `nl2sql/consultation/controller.py` (`Consultation`) | one turn: refresh, gather, one typed decision, carry it out, record | deterministic around a model decision |
| Model boundary | `nl2sql/consultation/gateway.py` (`ModelGateway`, `TurnClock`), `prompts.py` | window, names-only-from-the-pack, call cap, deadline; strict JSON schemas | deterministic |
| Specification | `nl2sql/consultation/spec.py` | grounding and feasibility of a proposed specification against scope and graph | deterministic |
| Static checks | `nl2sql/consultation/sqlcheck.py` | identifiers, declared joins, cartesian joins, arithmetic, time, fan-out, parallel keys, and the output contract | deterministic |
| Output contract | `nl2sql/consultation/contract.py` | the agreed key columns, features and target column; static and result check; nothing is ever trimmed | deterministic |
| Governed execution | `nl2sql/qa/session.py` (`QASession`), `nl2sql/qa/engine.py` | approval binding, read-only execution, row cap, statement timeout, audit | deterministic |
| Verification | `nl2sql/consultation/verify.py` | per-property report of a delivered dataset | deterministic |
| Workspace | `nl2sql/consultant/workspace.py` (`Workspace`) | versioned state with dependency-aware invalidation | deterministic |
| Export and guidance | `consultation/export.py`, `controller.guide` | zip with data, SQL, specification, verification, provenance; model-written guidance labelled as such | export deterministic; guidance model-dependent |
| Offline construction | `nl2sql/knowledge/construct/*`, `scripts/build_knowledge.py` | corpus analysis, patterns, verification, distillation, pack | deterministic, no model |
| Application | `app/consultation_app.py` | Streamlit page: conversation, approval, delivery, switches, knowledge trace | deterministic UI |

---

## 3. Offline knowledge construction

```mermaid
flowchart LR
  subgraph Inputs["Exposed construction corpus (hashes verified)"]
    A["Dataset A<br/>10,000 questions + reference SQL"]
    BC["Datasets B and C<br/>development + validation only<br/>(280 + 210 scenarios)"]
    DB["Original 100-table DB<br/>+ declared PK/FK"]
  end
  A --> S["Structural analysis<br/>(sqlglot AST)<br/>exact / concrete / abstract signatures"]
  S --> X["Execute all 10,000<br/>read-only"]
  X --> P["Patterns: intent + coarse shape (86)<br/>representatives (228)"]
  P --> V["Independent verification<br/>oracle vs PostgreSQL on 4 data conditions<br/>parameter variants, SQL mutants"]
  BC --> R["Recipes (28) and playbooks (12)<br/>recurrence filter, catalogue check"]
  DB --> V
  DB --> R
  V --> K["Pack: 192 entries<br/>entry digests + manifest hash"]
  P --> K
  R --> K
```

### 3.1 Inputs and isolation
- **Dataset A**: 10,000 analytical questions with reference SQL. It is exposed material, and every case is construction-covered.
- **Datasets B and C**: 400 partially specified and 300 exploratory consultation scenarios, under a frozen, family-isolated split manifest. Only the development and validation scenarios are read (280 + 210). The 210 `final_test` scenarios are dropped before their bodies are touched.
- **Hidden material**: hidden user states and the user simulator's rules are never copied (checked: no pack text matches them). **The scenarios' evaluation-guidance fields are read**, from the construction splits only: the clarification oracle, acceptable directions, modelling considerations, prohibited claims and behaviours, acceptable next steps. Statements that recur are condensed into recipes and playbooks; measured against those splits, 445 of 585 prose strings of the recipes and 122 of 182 of the playbooks are verbatim copies of such fields (patterns and templates: none; templates do carry 66 verbatim Dataset A questions with their reference SQL). This is derived reference-answer material, and its redistribution is an owner decision (see the publication preparation).
- **Sealed assets**: sealed evaluation assets held outside the repository are not inputs and are not referenced.
- **Source manifest**: `MANIFEST.json` records asset hashes, cases read and not read, and the classification of what was used. The evaluation datasets themselves are not redistributed; the repository carries only their hashes (`nl2sql/original_db/identity.py`).

### 3.2 Deterministic structural analysis (`construct/sqlstruct.py`)
Each reference statement is parsed (sqlglot, PostgreSQL dialect). The analysis extracts:
- tables, and the **physical columns** each statement reads, resolved scope by scope (see below);
- join equalities, classified against the declared foreign keys (child-to-parent, parent-to-child, undeclared);
- aggregates, including distinct counts, window functions and group-by;
- filters with their literal kinds (number, string, date, boolean);
- temporal operations (DATE_TRUNC, intervals, date literals, a volatile clock);
- shape markers: EXISTS / NOT EXISTS, left join, HAVING, LIMIT, CTEs, ratio, NULLIF/COALESCE, number of outputs.

Three signatures come from one canonicalisation:

| Signature | Normalisation | Collides when | Found in Dataset A |
| --- | --- | --- | --- |
| exact | aliases and output names canonical, literals kept | the same statement up to formatting | 10,000 distinct (no duplicates) |
| concrete | real tables and columns, literals masked by kind | parameter-only variants | 9,699 distinct; 284 groups hold 585 cases |
| abstract | tables `T0…`, columns `C0…`, literals by kind | the same computational shape on other data | 197 distinct |

A shared signature is evidence of structural likeness only. Nothing in the pipeline treats it as semantic equivalence.

**Source-column resolution** (`resolve_columns`, corrected candidate; ADR-23). Each column reference is classified in its own SELECT scope with PostgreSQL's name-resolution rules: a *physical* column of a real table that is a source of that SELECT (or of an enclosing one, for a correlated reference); an *output alias* referenced in GROUP BY or ORDER BY (an input column of the same name wins in GROUP BY and inside ORDER BY expressions; a bare ORDER BY name is the alias); a *derived* column of a CTE or subquery, whose physical lineage is resolved inside it; or *unresolved* (unknown, ambiguous, a star), which is returned and refuses construction, never dropped. A template's authorisation metadata lists physical columns only. In the frozen candidate a flat rule recorded SELECT output aliases (`segment`, `record_count`, `month`, `average_value`) as columns of the only table read, so the reuse-time authorisation check refused 15 of 66 templates as "not available to you"; the check was right and the metadata wrong. The build now also fails if any template lists a column that is not in the catalogue.

### 3.3 Patterns and representatives (`construct/corpus.py`)
- **Patterns.** A pattern is an intent plus a coarse shape: aggregates, windows, EXISTS or NOT EXISTS, left join, HAVING, LIMIT, CTE, temporal kinds, ratio, a table-count bucket and distinct count. 63 intents give 86 patterns; pattern sizes range from 1 to 654 statements (median 84).
- **Representatives.** Each pattern keeps up to three. Each pick must add a business domain, or else an anchor table, not yet represented; ties are broken by a fixed hash of the case id. 228 representatives in all.
- **Reference entries.** Every pattern becomes a reference entry: an abstract skeleton (`SELECT t0.c0 …`), invariants derived from the features, parameter kinds and question forms.

### 3.4 Independent computational verification (`construct/oracle.py`, `construct/verify.py`)
An executable template is admitted only when all of the following hold. Each is recorded in the entry as digests, never as reference rows.

1. **Second implementation.** The question's wording parses to a semantic descriptor (22 intents have parsers). The descriptor is evaluated with pandas directly on the rows. It must equal the PostgreSQL result of the reference SQL, cell by cell. Neither the SQL text nor PostgreSQL takes part in the oracle.
2. **Perturbed data conditions.** The same agreement must hold on three perturbed copies of the database:
   - NULLs injected into 20% of nullable non-key cells;
   - 40% of rows duplicated with fresh keys;
   - values shuffled within non-key columns.

   This exposes accidental equality. For example, `LEAST(COUNT(*), 100)` equals a count on the 100-row fixture but not on the duplicated copy (`tests/test_knowledge_verification.py`).
3. **Typed parameter domains** (`xparam.derive`). A literal becomes a slot only if it maps to exactly one token of the question.
   - Repeated literals bind together only when they are the same established parameter: same column, operator and sign (S2-08).
   - Numeric slots keep their verified sign unless the column holds negatives.
   - Category slots accept only stored values.
   - Each slot is exercised with a lower and an upper quantile, a stored value and an out-of-range value. A template with fewer than three exercisable variants is admitted for exact reuse only.
4. **Discriminative controls.** SQL mutants of the reference must be told apart from the oracle on at least one data condition: flipped comparison, shifted literal, dropped filter, COUNT(*) for COUNT(DISTINCT), swapped aggregate, wrong column, negated EXISTS, truncated input. Across the 66 accepted templates, 221 of 283 applicable mutants were detected. An undetected mutant returned the reference's result on all four conditions.
5. **No timestamp columns.** A date literal against a timestamp depends on the session time zone, which the oracle cannot settle. All 16 rejections are of this kind.

**Result.** 82 candidates were verified and 66 accepted: 19 parameterised, 47 exact-only, across all 10 business domains. 22 of the 86 patterns have at least one template; 64 remain reference-only. That includes the 22 hand-written credit-modelling statements, multi-hop EXISTS chains, and window and ranking operations.

### 3.5 Knowledge distillation (`construct/recipes.py`)
- **Recipes (Type B), 28, one per topic.** Each holds tables and columns needed by at least 30% (and at least two) of the topic's scenarios, plus:
  - declared relationships among those tables, recomputed from the catalogue rather than copied;
  - approaches, with rationale, trade-off and next step;
  - the feature families the schema can express (measures, categories, dates, flags, keys);
  - risks, and claims that must not be made.
- **Playbooks (Type C), 12, one per scenario type.** Each holds what to ask, what to work out without asking, good endings, next steps, when to investigate the schema, and what never to do, plus cue words that distinguish an analyst's first message in that situation.
- **Recurrence filter.** A statement is kept only if it recurs: in at least two scenarios of a topic (recipes) or at least half of a type (playbooks). Statements about the evaluation harness are dropped.
- **Known weakness.** Some playbook fields are raw field names from the scenario schema (for example `business_goal`) rather than prose.

No model is called. The notes are assembled from structured fields, so nothing in them is generated.

### 3.6 Admission and the pack
- **What the pack holds.** `institutional_pack.json` holds 192 entries (86 patterns, 66 templates, 28 recipes, 12 playbooks; 672,593 bytes in the corrected pack, 675,777 in the frozen one). Each entry carries a digest. `MANIFEST.json` carries the pack hash and the source manifest.
- **Load-time checks.** The loader refuses the pack if:
  - the hash or an entry digest differs;
  - an executable entry lacks verification evidence or per-table schema and documentation digests;
  - a non-computational entry carries SQL.
- **Admission.** Only the offline build admits. The writable M8-B repository (`ExperienceService(read_only=False)`) cannot be constructed outside the offline authority (`QA_EVAL_HARNESS=1`). Analyst confirmation records intent in the conversation and admits nothing.
- **Reproducibility.** `python scripts/build_knowledge.py --out DIR` takes about 47 s with no model calls, and two builds are byte-identical (checked for the frozen pack, `3ca039c9…`, and for the corrected pack, `15a41e58…`). Relative to the frozen pack, 15 template entries differ (their recorded columns, key columns, schema and documentation digests, evidence columns and entry digest) and 177 entries are byte-identical; no entry was added or removed and no SQL, template slot or verification evidence changed. A development-qualification pack can hold out topics with `--holdout-family`.

---

## 4. Online consultation

### 4.1 One turn
```mermaid
sequenceDiagram
  autonumber
  actor An as Analyst
  participant C as Controller
  participant S as Schema RAG
  participant E as Experience RAG
  participant G as PK/FK graph
  participant M as Model
  participant Q as Gateway + DB
  An->>C: message (TurnClock starts: 240 s)
  C->>Q: catalogue fingerprint unchanged? (else rebuild scope, void artifacts and pending approvals)
  C->>S: gather(objective + message, spec tables)  [retrieval op 1]
  C->>E: retrieve(objective + spec words)  [op 2]
  E-->>C: <=1 playbook, <=1 recipe, <=1 pattern, grounded in scope
  C->>G: connect(recipe tables, anchors)
  G-->>C: accepted (paths) / rejected (reasons)
  C->>S: gather with accepted hints  [op 3]
  C->>M: decide(context pack, references, state)  [call 1]
  M-->>C: one action (strict JSON)
  alt lookup
    C->>E: verified template for the analyst's own words?
    E-->>C: L1/L2 candidate, or recorded miss
    C->>M: write SQL (if miss)  [call 2]
  else specify (proceed=true, feasible)
    C->>G: feasibility, join paths
    C->>M: write SQL  [call 2]
  else profile
    C->>C: build profiling statement from the catalogue (no model)
  end
  C->>Q: static checks + dry run (one repair: call 3)
  Q-->>An: exact statement shown, "approve exactly this?"
  An->>Q: approve (separate call, not part of the turn)
  Q-->>C: rows (read-only, row cap, statement timeout)
  C-->>An: per-property report, export, guidance
```

*In the corrected candidate the experience-reference steps (`E`) run only when `KnowledgeConfig.references` is switched on; it is off by default. Executable reuse (the `lookup` branch) is independent and on by default.*

**Turn limits.**
- Each turn is bounded by `TurnClock` (240 s). Model requests, retrieval, database checks and repair all draw on it, and a retry cannot reset it.
- Per turn: at most 4 model calls, 6 retrieval operations and 1 SQL repair.
- Human approval waiting is outside the turn: `approve()` is a separate entry point.
- Before each step the controller re-reads the catalogue fingerprint. A changed grant or schema voids every artifact and pending approval built on the old catalogue.

### 4.2 Schema RAG and progressive retrieval (deterministic)
- **`ContextService.retrieve(ContextRequest)`.** Returns a budgeted `ContextPack`: tables with roles (anchor, pinned, bridge, neighbour), columns with documented meanings, declared join paths and edges, tokens, `sufficient` with `insufficiency` reasons, and catalogue, scope and graph fingerprints.
- **Ranker.** Plain BM25 by default; BM25F is selectable (section 8).
- **Budget.** The catalogue part is limited to 4,000 tokens; the whole catalogue in the same format is 26,660 tokens. The whole catalogue is never a silent default. It is used only as an explicit baseline, a diagnostic reference, or a recorded fallback when it fits, and with 100 tables it never fits.
- **Pinned tables.** A table the conversation or the specification needs is passed as `must_include` and **pinned**: it is never dropped by the budget loop. In the frozen candidate only a table *absent* from the pack was pinned, so a needed table retrieved as a neighbour could be dropped when another needed table was included, and the turn refused with "the context budget could not hold every table this needs" (8 of 350 development scenarios). Now a needed table already in the pack is pinned in place first (0 of 350). A pinned pack can exceed the nominal 4,000-token pack budget (7 of 350 packs, at most 4,450 tokens); the 13,384-token request limit and the authorisation rules are unchanged.
- **`ProgressiveRetriever.gather`.** Within a budget of 6 provider calls it retrieves the model's own queries and named tables (validated against the scope), then expands along declared keys for the reported insufficiency, and always reports its stop reason. The **deterministic clause loop** that split the objective into sub-questions is **off by default** (`RetrievalBudget.clause_decomposition=False`): on the exposed development scenarios it lowered complete-context recall and multiplied tail latency (ADR-04). It remains available as an explicit opt-in.

### 4.3 PK/FK graph (deterministic)
`RelationalGraph` is built from the live catalogue's declared constraints only; a similar column name never creates an edge. It supplies:
- join paths with key pairs;
- bridge tables;
- fan-out notes (parent-to-child joins);
- parallel-key ambiguity;
- connectivity for feasibility.

`spec.assess` uses it to decide **feasible**, **conditional** or **unsupported**: every source column must exist for this principal, the tables must connect through declared keys, and a time requirement needs a date column. The status is computed, not claimed by the model.

### 4.4 Experience RAG, reference-guided reasoning and graph-validated expansion (deterministic retrieval, model-dependent use)
- **`KnowledgeService.retrieve(query, scope, graph, counter)`.** BM25 over entry wording with the recovered consumer-credit aliases and no embeddings, under an explicit `ReferencePolicy` (`release_correction_v1`): function words are dropped from the query of recipes and playbooks (not patterns, whose question forms rely on them); floors are recipe 18, playbook 10, pattern 18; a recipe is offered only if it beats the next recipe by a factor of 1.4. At most one recipe, one playbook and one pattern are returned, within 900 tokens. The frozen candidate's rule (floors 18, 4, 12; no filter) is kept as `FROZEN_7249200` so its independent evaluation can be reproduced.
- **Opt-in.** `KnowledgeConfig.references` is **False** by default. Selection quality was measured and corrected, but no benefit of reference injection has been demonstrated, so it is not applied automatically (ADR-07, ADR-08).
- **Grounding.** Each entry is grounded against the current scope before rendering: tables, columns and relationships this principal cannot see are removed. An entry that would still name one is withheld whole. Rendered text is labelled "not authority for the database".
- **`KnowledgeService.expansion(refs, scope, graph, current, anchors)`.** A table a recipe relies on is accepted only if:
  - it is in the scope;
  - a column the recipe relies on is permitted;
  - the declared graph connects it to the selected anchors.

  Accepted tables become hint tables for one more gather. Rejections are recorded with reasons.
- **Pattern skeletons** are also added to the SQL request as shapes, never as identifiers.
- **Trace.** `TurnResult.knowledge` records:
  - retrieved ids, scores and matched terms;
  - grounding;
  - withheld entries;
  - initial and final schema;
  - expansion accepted, rejected, landed and dropped for budget;
  - context tokens (schema, references);
  - the reuse decision.
- **Switches.** `KnowledgeConfig.references` (off by default) and `KnowledgeConfig.executable` (on by default) are independent; both are checkboxes in the page.

What the model does with a reference is model-dependent. On four held-out topics references gave no measured improvement, and in one run a neighbouring topic's recipe displaced a required table from the context of the first decision (section 11).

### 4.5 Typed consultation orchestration (deterministic frame, model decision)
The model returns exactly one action in a strict JSON schema (`prompts.DECIDE_SCHEMA`):

| Action | Model proposes | Code does |
| --- | --- | --- |
| `reply` | an answer | records it |
| `ask` | one focused question | ends the turn as a clarification |
| `retrieve` | queries and/or table ids | validates against the scope, gathers again (bounded loop of 3 decisions) |
| `recommend` | 2-3 approaches with tables and features | drops unknown tables (and says so), computes connectivity per approach |
| `specify` | a specification (+ `proceed`) | grounds it, computes feasibility, versions it; `proceed` on a feasible/conditional spec writes the statement in the same turn |
| `extract` | — | builds the current specification's statement |
| `lookup` | the question | executable reuse on the analyst's words, else model-written SQL |
| `profile` | table, date column, up to 6 columns | builds one read-only profiling statement from the catalogue; approval required |
| `guide` | — | model-written guidance from a dataset profile (not rows), labelled unverified |

The prompt separates fully specified, partially specified and exploratory requests, and five kinds of uncertainty:
- missing intent: ask;
- discoverable database information: retrieve or profile, never ask the analyst which table holds it;
- missing analytical reasoning: use references and expertise;
- unsupported requirement: say so;
- established requirement: proceed without asking again.

Replies are concise by instruction: at most 100 words of message, three approaches and eight features. Whether a model follows this is model-dependent.

**Model boundary (`ModelGateway.call`).** Checks applied to every request:
- the request fits the window: 13,384 tokens of input, from 16,384 minus a 3,000-token reply reserve;
- everything the application assembled names only tables in the pack, the tables its keys point to, or tables the conversation already named, and at most 30 tables;
- the turn's call cap is respected;
- the deadline: the client gets the remaining time and is abandoned when it passes.

A violation raises an error; nothing is silently repaired. The analyst's own words are exempt from the naming rule.

### 4.6 Versioned analytical workspace (deterministic)
`Workspace` holds:
- the objective, the specification (`plan`) and its version, decisions, messages and deliveries;
- artifacts: recommendations, sql, dataset, validation, guidance, lookup, references, feasibility, evidence, assumptions.

Changing a requirement invalidates whatever depends on it:

```mermaid
stateDiagram-v2
  [*] --> current
  current --> stale: objective changed (all but evidence)
  current --> stale: specification changed (sql, dataset, validation, guidance, feasibility)
  current --> stale: grant or schema changed (everything)
  current --> stale: restart (sql, dataset, validation, guidance, lookup, evidence; approvals are never persisted)
  stale --> [*]: kept in history, never approved, exported or used
```

Profiling evidence survives an objective change, because what the data contains does not depend on what the analyst wants.

### 4.7 Governed profiling (deterministic statement, model-dependent proposal)
`profile` builds, from the catalogue and not by the model, one statement for one table. It returns the row count, MIN/MAX and count of a date column, and missing and distinct counts for up to six permitted columns. The statement passes the same static checks and approval as any other. The reply separates what is **established** (these counts, now) from what is **not established**: history per entity, label completeness, population coverage across tables and point-in-time correctness. This is how the system distinguishes schema feasibility (the tables and keys exist) from data feasibility (the data suffices).

### 4.8 Executable reuse (deterministic)
`ExecutableReuse.match` matches the **analyst's own message**, never the model's rewording of it. That rule came from a defect found live. A template is offered only when:

1. the wording matches as a whole: L1 exact, or L2 where only typed slots differ;
2. every value parses and lies in its verified domain, and a category value is a stored value;
3. every table is readable and every column permitted for this principal now;
4. the schema digest (named and key columns, types, declared keys) and the documentation digest of every table it reads equal the verified ones;
5. the bound statement differs from the verified one only in the slot literals (AST guard);
6. no other verified template binds the same wording to a different statement.

Otherwise the miss is recorded with its reason and the model writes the statement: L0 (cold), or L3 with references. A reused statement is still a candidate. It goes through static re-checks, the dry run, a **new** approval, a fresh execution and a fresh verification. No approval or row from any earlier run is reused.

### 4.9 Flexible SQL generation and static checks
The model writes PostgreSQL from the context pack, with exact keys, pattern shapes and the specification. `sqlcheck.check` resolves names per SELECT through CTEs and subqueries.

**Defects** (not offered for approval; one repair, then refusal): unknown table or column (including an unqualified denied column), undeclared join (also between derived tables), cartesian join, integer division, parallel-key mismatch, unparsable, and a statement that breaks the **output contract**: an agreed key or feature column that is not returned (`projection_missing`), or unrequested columns beyond one target column when a grain key and features were agreed (`projection_extra`).

**Advisories** (shown; they keep the related verification property `unestablished`): fan-out risk, division type unknown, unguarded denominator, non-reproducible time, parallel key, measure mismatch, key columns not first (`projection_order`).

**Output contract** (`contract.py`; ADR-22). An agreed specification fixes the grain key columns, the features by name and, if declared, one target column. The SQL request carries that list, derived by code. The statement's output columns are read from its text as PostgreSQL names them (validated on 10,033 of 10,033 reference statements); a mismatch goes through the one bounded repair with the exact problem, and a second mismatch refuses the statement. Requests with no established projection (a direct question, an exploratory request, a specification without features) are not constrained. Nothing is ever added to or removed from a result after execution.

The gateway's dry run follows.

### 4.10 Approval, read-only execution, verification, export
- **Approval.** `QASession.submit` puts the statement in `awaiting_approval`. The approval is bound to the SQL, schema fingerprint, principal, session and specification digest. It is single-use and expires after 600 s. A wrong principal's attempt does not consume the owner's pending approval.
- **Execution** is read-only under the principal's grant, with a row cap (1,000 published) and a statement timeout (15,000 ms). The statement timeout is the database's own cancellation; the turn clock does not pre-empt a running statement.
- **`verify_dataset`** reports each property separately, never as one verdict:
  - established: execution, authorization;
  - `no_defect` / `defect` / `unestablished`: schema validity, relationship validity, arithmetic, temporal handling, grain (declared key unique), population (rows exist), features (declared columns present, sources used), **projection** (the delivered columns are the agreed ones: a defect if an agreed column is missing or, for an established projection, an unagreed column is present);
  - always `unestablished`: semantic fidelity.
- **Export** is a zip of `dataset.csv`, `query.sql`, `specification.json`, `verification.json` and `provenance.json`.
- **Guidance** is written by the model from a dataset profile, not rows, and labelled as model-written and unverified.

### 4.11 Processing deadline and failure handling

| Failure | Where caught | What the analyst sees | State |
| --- | --- | --- | --- |
| deadline passed | `TurnClock.check`, `ModelGateway._invoke` | "I ran out of processing time…"; `failure=deadline`, never a clarification | kept; the late reply is discarded |
| model error, transient | `LLMChat` retries (2, jittered backoff, bounded by the deadline) | nothing, or `model_unavailable` | kept |
| model timeout | `LLMChat` → `ProviderError` | `model_unavailable` | kept |
| a client raising a bare `TimeoutError` | `ModelGateway._invoke` (translated to `ProviderError`; corrected candidate) | `model_unavailable`, the same as the HTTP client's own timeout. In the frozen candidate the exception escaped `send()` (independent finding W0-01) | kept; the failed call is counted, the agreed specification and workspace are intact |
| oversize request | gateway / sender | `context_budget` | kept |
| out-of-pack names | gateway | `context_budget` (`FullCataloguePrevented`) | kept |
| call / retrieval cap | gateway / controller | `turn_budget` / `retrieval_budget` | kept |
| invalid model output | gateway | `model_output` | kept |
| static defects after one repair | controller | statement shown with its problems, not offered | kept |
| changed grant or schema | `_ensure_current` | "access changed", artifacts set aside | invalidated |
| approval by another principal or DB unavailable | `QASession.approve` | reason; the owner's approval still pending | kept |
| specification changed after the statement | `approve` | "no longer applies" | voided |

**Deadline mechanics.**
- `LLMChat` accepts the deadline: no attempt starts within 0.5 s of it, each attempt's HTTP timeout is the remaining time, and backoff is capped by it.
- `ModelGateway` also waits in a separate thread and abandons the request when the deadline passes. The HTTP request itself continues until its own bounded timeout, but its reply is never read.
- The Streamlit page's model client timeout defaults to 230 s (`NL2SQL_LLM_TIMEOUT`). The library default is 90 s.

### 4.12 Streamlit application (`app/consultation_app.py`)
The page:
- loads the original database into a throwaway PostgreSQL (verified);
- loads the verified, read-only knowledge pack;
- shows the conversation, the statement awaiting approval (approve exactly this statement), deliveries with their per-property report and export, and the intent-only confirmation button;
- shows in the sidebar: pack counts, the two experience switches, the references used, expansion accepted and rejected, the reuse decision, and the deadline.

By default a **scripted demo model** answers. It is not a language model, and it shows the workflow, not model quality. With `NL2SQL_LLM_URL` set, a real model answers.

---

## 5. Trust boundaries

```mermaid
flowchart TB
  subgraph Untrusted["Untrusted input"]
    U["Analyst text"]
    MO["Model output"]
    DV["Stored data values (may carry injected instructions)"]
  end
  subgraph Checked["Checked by code before use"]
    SP["Specification: grounded, feasibility computed"]
    SQ["SQL: static checks + dry run"]
    RF["References: grounded in scope"]
  end
  subgraph Authority["Authority"]
    AP["Approval: analyst, bound and single-use"]
    GR["Database grants (read-only role)"]
    OF["Offline authority: admits executable knowledge"]
  end
  U --> MO
  DV --> MO
  MO --> SP --> SQ --> AP --> GR
  OF -->|pack, read-only| RF --> MO
```

- **Model output is never executed without code checks and an analyst's approval.** Approval binds the exact statement.
- **Database grants are the authority.** The scope is recomputed from the live catalogue on every step. Redaction covers tables, columns and the bare names of denied columns in state, context, guidance and traces.
- **The knowledge pack is authority only for how to approach a problem**, never for what exists. Executable templates are admitted only offline after independent verification. The online repository object has no write path.
- **Analyst confirmation is intent**, not correctness, and not admission.
- **Not present:** authenticated identity (the principal is configuration) and durable distributed jobs (state is process-local).

## 6. Critical paths and costs

| Path | Model calls | Retrieval ops | Notes |
| --- | --- | --- | --- |
| Verified template question (L1/L2) | 1 (decision) | 2-3 | statement from the pack; new approval |
| Direct question, no template | 2 (+1 repair) | 3-4 | model writes SQL |
| Fully specified dataset (`proceed`) | 2 (+1 repair) | 3-4 | specification and statement in one turn |
| Exploratory / recommendation | 1 | 2-3 | no statement |
| Profiling | 1 | 2-3 | statement built by code |
| Approval and execution | 0 | 0 | outside the turn clock; statement timeout applies |

Measured on the shared deployment: Qwen3.8-27B BF16, vLLM 0.28.0, about 8 tokens per second per stream. A decision call took 15 to 225 s depending on reply length (long replies before the concise-reply prompt reached 1,500-2,000 tokens).

## 7. Data infrastructure

### 7.1 The database
The target is one original synthetic consumer-credit database, shipped as `evaluation/original_assets/synthetic_credit_database_100_tables.json` (SHA-256 `69c9b278…`, seed 20261121, as-of date 2026-10-31):

| Property | Value |
| --- | --- |
| Schemas (business domains) | 10: `core`, `credit`, `payments`, `collections`, `applications`, `risk`, `secured`, `utilities`, `income`, `governance` |
| Tables | 100 (10 per schema) |
| Columns | 950 |
| Rows | 10,000 (100 per table) |
| Primary keys | 100 |
| Declared foreign keys | 140 |

It is not a substitute and not a sample of another database. Home Credit-style data belongs to the v1.x system only.

### 7.2 PostgreSQL loading and integrity
`nl2sql/original_db/identity.py` holds the expected counts and hashes. `verify_json` refuses a snapshot that is not the authoritative file (a regenerated file that differs is a finding to investigate, not a replacement). `loader.load_original` then creates the database, the schemas and the tables with their declared nullability, loads the 10,000 rows by `COPY`, adds the 140 foreign keys *after* the load, creates a read-only role (`qa_reader`) for the application, and verifies identity again against the loaded database (`verify_database`: table, column, row, key and foreign-key counts). `nl2sql/pgtemp.py` starts a disposable PostgreSQL for the application page, the build and the tests. The application connects only as the read-only role.

### 7.3 Metadata and business descriptions
`nl2sql/original_db/data/catalog_metadata.json` (built from the snapshot by `metadata.build`) carries each table's introduction, business domain and column descriptions, plus keys. At run time `CatalogDocs.attach` joins this documentation to the **live** catalogue under an explicit `Scope`: the live catalogue decides what exists; the documentation adds only words, only for what the principal can see; a description that names a table the principal cannot read is replaced, never trimmed; no relationship is inferred. The documentation digest of a table (`docs_digest`) is part of every template's version.

### 7.4 Datasets A, B and C
| Dataset | Content | Used for |
| --- | --- | --- |
| A | 10,000 analytical questions with reference SQL: 4,911 single-table, 5,089 multi-table; every statement executes; 30 return no rows | patterns, verified templates |
| B | 400 partially specified modelling scenarios with structured fields | recipes, playbooks |
| C | 300 exploratory consultation scenarios | recipes, playbooks |

A frozen split manifest assigns B and C scenarios to development, validation and final test, with scenario families isolated across splits. Dataset files are not redistributed here; the repository holds their hashes.

### 7.5 Reference SQL verification
All 10,000 reference statements are executed read-only on PostgreSQL during construction (`corpus.validity`). Execution proves only that a statement is valid. Whether it computes what its question asks is what the independent oracle decides, for the 22 question forms it can parse (section 3.4).

### 7.6 Construction and evaluation are separate, and exposure is recorded
The pack is built from Dataset A in full and the development and validation scenarios of B and C (280 and 210); the final-test scenarios (120 and 90) are dropped before their bodies are touched. That separation concerns **this pack's construction**. Dataset A and the final-test scenarios were nevertheless seen in earlier development stages, so none of them is held-out evidence for this system. The independent evaluation used its own newly written, sealed cases (56 in the confirmation set) and the author never saw them.

### 7.7 Scaled fixtures
For the scale measurements the independent evaluation built metadata-only catalogues of 100, 500, 1,000 and 5,000 tables (60 real tasks), and populated PostgreSQL databases of 10,000, 100,000 and 1,000,000 rows with an independent per-scale reference. Their construction belongs to that evaluation, not to this repository. The scale results (section 9) are therefore measurements of the system on those fixtures, not on a real warehouse.

### 7.8 Synthetic-data trade-offs and generator limitations
- **Regularity.** The generator is highly regular: 10,000 statements collapse to 197 abstract signatures and patterns hold up to 654 statements. Distillation and verified reuse look better on such data than they would on organically grown SQL, and the 54.6-fold entry-count compression measured independently on 7249200 [I-E6A] is not a prediction for a real warehouse.
- **Documentation quality.** Table and column names are descriptive and documented, which favours lexical retrieval.
- **Size.** 100 rows per table make verification cheap and hide performance behaviour; they say nothing about statement timeouts or query plans at scale (section 9 tests governance overhead separately).
- **No real-world noise.** No dirty text, no historical drift, no late-arriving data.
- **The generator was not recovered.** The program that produced the original data is not available. A hash of it is registered so that a copy can be checked, but the snapshot, not a regeneration, is authoritative, and nothing here claims the original data are reproducible.

---

## 8. Algorithms and complexity

Costs are for this catalogue (T = 100 tables, 950 columns, 140 foreign keys) unless stated; measured values are from the independent evaluation of the frozen candidate unless marked.

### 8.1 Retrieval
| Mechanism | How it works | Complexity | Measured |
| --- | --- | --- | --- |
| Table BM25 (default; `m20/context.py::_BM25`) | A document per table (name, introduction, column names and descriptions, stored values) and per column; stemmed terms; k1 = 1.2, b = 0.75; idf = log(1 + (N − df + 0.5)/(df + 0.5)) | Build linear in text; a query scans the N documents for the query terms: O(N·q) | 11.2 ms median, 42.4 ms P95 (350 scenarios) |
| Table BM25F (selectable; `retrieval/bm25f.py::CompactBM25F`) | Field weights (identity 0.85, introduction 1.0, column names 1.4, column descriptions 0; k1 = 1.4), snake-case parts, consumer-credit aliases; an inverted index with array accumulation | Build linear in text; a query touches only the postings of its terms | 13.5 ms median, 48.4 ms P95 |
| Anchors | The best table plus any with at least 30% of its score, at least 2 and at most `anchor_k` = 5; tables the question names explicitly are always anchors | O(T log T) | — |
| Bridges and neighbours | Bridge tables only on shortest declared paths *between* anchors (at most 5 hops, 6 bridge tables); a one-hop neighbour only when an unresolved question term names it | bounded graph search (section 8.2) | — |
| Column selection | A table with more than 24 columns is reduced to key columns plus columns the question matches (12 at most); "+N more columns not shown" notes record what was left out | O(columns) | — |
| Budget enforcement | Render, then while over 4,000 tokens drop in a fixed order: discovered values, fan-out notes, columns of non-anchor tables, neighbour and expansion tables (latest first), columns of anchors and bridges, join evidence, the weakest anchor; pinned tables are never dropped | each step re-renders: O(steps × text) | median context about 2.7K tokens at 100 tables (independent run) |
| Progressive retrieval | The model's own queries, declared-key expansion for reported insufficiency, within 6 provider calls; the clause loop is an opt-in | calls bounded | default 1.65 calls, 60 ms P95 (own run); clause loop 3.72 calls, 192 ms P95 |
| Experience retrieval | BM25 over the 192 entries (title ×3, concepts ×2, description, applicability, evidence tables, family ×2) with a policy of floors and a margin | O(entries·q) | 0.1 to 0.3 ms |

**Lexical against dense or hybrid.** Lexical retrieval is deterministic, needs no service and is auditable, but it cannot bridge a vocabulary gap. Dense retrieval bridges it and needs an embedding service, an index and a way to audit a miss; hybrid fusion adds a reranking decision. On this documented catalogue the lexical variants were within noise of each other and nothing dense was measured; for a large, loosely documented catalogue a hybrid is the first thing to test.

### 8.2 The relationship graph
`RelationalGraph` is a directed multigraph.
- **Representation.** One `Edge` per declared foreign key (constraint name, child and parent tables and columns, cardinality, optional parent); adjacency is a list of `Hop`s walked from either end. A foreign key into a table outside the principal's scope does not exist for that principal.
- **Cardinality.** From constraints only: a foreign key whose columns contain the child's primary or unique key is one-to-one, otherwise many-to-one.
- **Path discovery.** Breadth-first over simple paths, at most 5 hops and 4 paths, ranked by length, then fewer to-many hops, then constraint names, with an early exit once the best length is passed. Worst case exponential in hops; bounded by the caps and by the low degree of this schema.
- **Bridge-table selection.** `connect` takes the anchors, repeatedly joins the nearest unconnected anchor to the connected set by its shortest path, and returns the extra tables used and the anchors it could not connect. It is a greedy Steiner-style heuristic, not an optimum. Cost: O(|A|² · path search).
- **Parallel foreign keys.** Two tables joined by several constraints give distinct edges and distinct paths; the checks report the ambiguity.
- **Fan-out.** A hop from parent to child that is not one-to-one multiplies parent rows; `fanout_notes` phrases the warning, and the static checks flag an aggregate over a parent column across such a join.
- **Scope-aware traversal.** `within` limits a search to tables the caller selected.
- **Deterministic graph functions against graph text.** Code computes connectivity, paths, bridges, fan-out, feasibility and the checks. The model sees only a rendered summary (`JOINS`, `PATHS`, fan-out notes) and the inline foreign-key hints. The independent ablation removed the *text block*, not the graph (ADR-03).

### 8.3 Knowledge construction
| Step | Algorithm | Cost |
| --- | --- | --- |
| Signatures | sqlglot parse; canonicalisation (table aliases dropped; tables, columns and literals replaced by role tokens for the abstract signature; literals masked by kind for the concrete one); SHA-256 of the normalised text | about 36 s for 10,000 statements |
| Source columns | scope-aware resolution (section 3.2) | included above |
| Patterns | grouping by intent and coarse shape; up to three representatives per pattern, each adding a business domain or anchor table; ties by a fixed hash | linear |
| Verification | one pandas evaluation per condition (4), parameter variants, and mutants (283 applicable across the 66 accepted templates) | most of a build that takes about 47 s in all |
| Typed parameters | one literal ↔ one question token; domain by quantiles, stored values and an out-of-range value | per template, small |
| Entry digests | SHA-256 over the canonical JSON of each entry; pack hash in a manifest | linear |

### 8.4 Reuse matching
For each of the 66 templates: compare the normalised wording (L1), or match the typed-slot regular expression (L2); then check the principal's permissions, key columns, schema digest and documentation digest per table; then bind the slots and compare the abstract syntax trees outside the slot literals. Cost: sub-millisecond for 66 templates.

### 8.5 Summary of the online cost per turn
| Item | Bound |
| --- | --- |
| Model calls | at most 4 |
| Retrieval operations | 6 |
| SQL repairs | 1 |
| Reference tokens (when on) | 900 |
| Schema context | 4,000 nominal; pinned tables may exceed it, never the 13,384-token request limit |
| Turn deadline | 240 s |

---

## 9. Scalability

The word covers six different things; they are measured separately and not added together. All measurements below are of the frozen candidate (7249200) on the independent evaluation's fixtures.

| Dimension | What grows | Result | Evidence class |
| --- | --- | --- | --- |
| **Metadata catalogue size** | tables in the catalogue, 100 to 5,000 (metadata only) | retrieval median 6.2 → 20.2 → 43.7 → 218.9 ms; P95 23.8 → 357.5 ms; context stays near 2.5K tokens; complete-table recall 0.967, 0.917, 0.917, 0.917; relationship connectivity 0.95 to 0.97 | measured (scripted, no model) |
| **Database row volume** | rows, 10,000 to 1,000,000 | a direct query takes 0.3 → 1.3 → 10 ms median; governed execution (static checks, dry run, approval binding, read-only execution) takes 71 → 74 → 82 ms, a flat fixed overhead; per-property verification stays under 4.1 ms P95; results equal an independent per-scale reference at every scale | measured |
| **Application concurrency** | concurrent sessions in one process with a scripted model on PostgreSQL | 2.62 sessions per second at 1, 4.04 at 4, 4.02 at 8, 3.90 at 16; zero errors; principals isolated 100% | measured; saturates near 4 sessions per second of single-process overhead |
| **LLM-serving concurrency** | concurrent complete sessions on the shared model server (4 sequences) | 0.0552, 0.1023 and 0.1396 sessions per second at 1, 2 and 4 (1.85 and 2.53 times); all requests succeeded; per-session latency 18 to 29 s | measured, **three points, GPU-bound; preliminary** |
| **Context window** | fixed at 16,384 tokens | the request limit is 13,384; the catalogue part is a 4,000-token budget; the model call count per turn is 4 | requirement |
| **Inference and governance overhead** | model latency against application work | live request latency over 297 requests: median 21.3 s, P95 85.0 s, maximum 153 s; governance 71 to 82 ms: three orders of magnitude smaller | measured |

**Scripted infrastructure benchmarks are not model throughput.** The scripted-model numbers (4 sessions per second) measure the application, the database and Python. The live numbers (0.14 sessions per second) measure the GPU. Neither is a production capacity claim; a real deployment would be limited by model serving long before it was by this application.

---

## 10. A practical production deployment (not implemented)

This is a design discussion, not a feature list.

1. **Identity.** Principals come from an identity provider; grants map to database roles; the application never holds a more privileged role than the user. Today the principal is configuration.
2. **Durable state.** Sessions, specifications, approvals and deliveries live in a shared store (a database, or a key-value service with expiry), so a process restart or a second process does not lose or duplicate them. Approvals stay single-use and short-lived.
3. **Cancellation.** The HTTP client and the database statement are cancellable, so an abandoned turn frees server capacity. Today the thread is abandoned and the request runs to its own timeout.
4. **Serving.** Several model replicas behind admission control and a queue; per-principal rate limits; a cheaper model for decisions than for SQL; prefix caching of the static prompt.
5. **Retrieval.** Evaluate hybrid retrieval on the real catalogue; a metadata service that notices schema changes and re-digests templates; table documentation owned by data stewards.
6. **Knowledge operations.** Offline builds in CI; a person reviews each new template; signed packs and rollback; a metric for the share of real requests answered by reuse.
7. **Audit.** An append-only store of statements, approvals, results and verification reports.
8. **Data.** Sampled or limited execution for large tables, cost estimates before approval, and row-level policy through the database.
9. **Evaluation.** A standing independent regression set grown from reviewed real requests; every change measured against it before release.

---

## 11. What has been shown, and what has not

Three kinds of evidence are kept apart.

**Deterministic mechanisms** (code and tests, not rates): admission policy, grounding and redaction, graph validation, reuse eligibility and binding, approval binding, invalidation, the deadline, verification negative controls, source-column resolution, the output contract, required-table pinning, the timeout translation. The offline suite of the corrected candidate is reported in [evidence/RELEASE_CORRECTION.md](evidence/RELEASE_CORRECTION.md).

**Independent evaluation of the frozen candidate (7249200)**, 297 live requests, no failures, plus offline suites; favourable and unfavourable results alike:
- Correct deliveries on 20 SQL requests: equal (13/20 against 13/20); wrong publications 3 against 7 for the full system, at 2.1 times the calls.
- Forced SQL on non-SQL requests: 0 of 5 against 3 of 5. Strict SQL match on partial requests: 1 of 5 against 3 of 5. Exploratory quality: 24.4 against 23.3 of 32, difference not distinguishable from zero.
- The relationship text block: no accuracy gain, 37% more prompt tokens.
- Compact pack against raw Q&A: 54.6 times fewer entries, about twice as fast.
- Experience references: 3 of 8 covered recipes injected; irrelevant playbooks on 5 of 6 off-domain requests; downstream benefit not established.
- Verified reuse: 4 of 4 eligible questions reused, 0 of 2 false, 50% fewer calls on those; and a metadata defect that made 15 of 66 templates ineligible.
- Scale: constant-size context to 5,000 tables; flat governance overhead to 1,000,000 rows; live concurrency measured at three points.
- Reliability: 8 of 8 controls, with one escape of a bare `TimeoutError`.

**The corrected candidate** (`8c01879`, the runtime released as v2.0.0, frozen after this evidence): the fixes in [evidence/RELEASE_CORRECTION.md](evidence/RELEASE_CORRECTION.md), checked on exposed development material, by tests and by a bounded live smoke, and then **independently confirmed in a separate campaign** (134 live requests on 36 new cases, none failed; defaults fixed in advance; never pooled with the measurements above):
- 66 of 66 templates usable; five restored families reused live with one call each [I-CONF-A1, I-CONF-A3].
- Extraction on 16 new requests: strict match tied direct SQL (11/16 each), wrong publications 3 against 5, about 1.9 times the calls [I-CONF-C1].
- Multi-turn on 8 new cases: SQL-eligible 3/4 against 2/4, forced SQL 0/4 against 1/4, governed profiling 2/2 against 0/2 [I-CONF-C2].
- References on 12 new cases: off-domain leaks removed, no downstream benefit (0/2 each) at +17% prompt tokens: **opt-in confirmed** [I-CONF-B1].
- Strict relationship diagnostic: 1/6 in every variant, 30% fewer prompt tokens without the text [I-CONF-D1].
- Reliability confirmed [I-CONF-E1]. One minor finding, `CORR-01` (a key column also listed as a feature is requested twice), is a documented limitation, deliberately not fixed (owner decision) so that the published v2.0.0 build is exactly the confirmed one [I-CONF-C3]. It is corrected in 2.0.1.

**Not shown.** Any benefit of experience references (confirmed absent again on 12 new cases); multi-turn exploratory quality; a natural-workload reuse hit rate; any claim about semantic fidelity of delivered data; capacity above four concurrent sessions; dense or hybrid retrieval on this database; a comparison with an agent baseline.

> **Update after the supplementary study** (2026-12-27; v2.0.0 unchanged; this section is kept as written). Two of the items above have since been measured, in a separate study never pooled with the campaigns above: dense and hybrid retrieval on 88 held-out requests, where hybrid retrieval on top of graph services was not distinguishable from the shipped graph-enabled BM25 pipeline (1:0, p = 1.0, at +15.7% tokens; which tables each recovered was not recorded) [I-SUP-E12a, I-SUP-E12b]; and a conversation with governed tools and no repair loop as a baseline (not an unrestricted tool-using agent), which was competitive and cheaper on requests that call for no dataset query [I-SUP-E15a, I-SUP-E15b]. The rest remain unmeasured. See [supplementary/README.md](supplementary/README.md) and [evaluation/EVALUATION_OVERVIEW.md](evaluation/EVALUATION_OVERVIEW.md).

Earlier versions' measurements (v1.x on a seven-table Home Credit-style sample) describe a different system and are never evidence about this one. See [evidence/FINAL_CLAIMS.md](evidence/FINAL_CLAIMS.md) and [LIMITATIONS_AND_BOUNDARIES.md](LIMITATIONS_AND_BOUNDARIES.md).
