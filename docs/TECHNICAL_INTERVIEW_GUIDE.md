# Technical interview guide

A study guide for explaining QueryAlchemist's design, defending its decisions and stating its limits, grounded in the code and the evidence. It contains no claim that the evidence does not carry. Where a result is mixed, the answer says so, because that is also the stronger interview answer.

**Read it with** [SYSTEM_DESIGN.md](SYSTEM_DESIGN.md) (the system), [ARCHITECTURE_DECISIONS.md](ARCHITECTURE_DECISIONS.md) (each decision's alternatives, costs and evidence class) and [evidence/FINAL_CLAIMS.md](evidence/FINAL_CLAIMS.md) (every number with its source).

**Version labels.** *7249200* is the independently evaluated candidate. The *corrected candidate* (runtime commit `8c01879`, the build released as v2.0.0) is 7249200 plus the bounded release corrections (listed in section 13). There are **two separate independent campaigns, never pooled**: 297 live requests on 7249200, and then 134 live requests on the corrected candidate (`8c01879`, 36 new cases, defaults fixed in advance). Development checks of the corrected candidate (on exposed material and tests) are marked as such.

**Supplementary study.** A third, separate independent study (E11 to E16: 274 live requests on 100 new cases, frozen evaluator commit `788524a`, v2.0.0 unchanged) compared the typed layers, retrieval rankers, graph services, reuse and conversational orchestration with simpler alternatives. Its figures are cited as `I-SUP-*` rows, **never pooled** with either campaign, and described in section 12.3 and [supplementary/SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md](supplementary/SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md). Slices have 4 to 40 cases and one strong model ran once per case and arm, so "not distinguishable" always means *at this resolution*.

**Contents**
1. [A 90-second introduction](#1-a-90-second-introduction)
2. [A 5 to 10 minute design walkthrough](#2-a-5-to-10-minute-design-walkthrough)
3. [Requirements and alternative architectures](#3-requirements-and-alternative-architectures)
4. [Database and data engineering](#4-database-and-data-engineering)
5. [Retrieval algorithms](#5-retrieval-algorithms)
6. [Relational graph algorithms](#6-relational-graph-algorithms)
7. [Institutional knowledge construction](#7-institutional-knowledge-construction)
8. [Consultation orchestration](#8-consultation-orchestration)
9. [Verified reuse](#9-verified-reuse)
10. [Reliability and execution governance](#10-reliability-and-execution-governance)
11. [Experimental methodology](#11-experimental-methodology)
12. [Results and trade-offs](#12-results-and-trade-offs)
13. [Failure cases and corrections](#13-failure-cases-and-corrections)
14. [Production extensions](#14-production-extensions)
15. [The hard questions](#15-the-hard-questions)
16. [A reading order for the code](#16-a-reading-order-for-the-code)

---

## 1. A 90-second introduction

QueryAlchemist is an AI data consultant for consumer-credit modelling. A data scientist arrives with an objective such as "I want to model early delinquency", not with a SQL question. The system helps turn that into a specified dataset: it finds the relevant tables in a 100-table, 950-column catalogue, checks that they connect through declared foreign keys, asks only what the data cannot answer, records the agreement as a versioned specification, writes a SQL statement for it, and runs nothing until the analyst approves that exact statement. The result comes with a per-property report that says what is established and what is not; "does it mean what you asked" is always listed as not established.

Three ideas carry it. Context is **retrieved**, because the whole catalogue (26,660 tokens) does not fit a 16,384-token window. Relationships come from a **runtime graph of declared keys**, so a join is never inferred from a column name. Institutional experience is **read-only and verified**: a small pack of patterns, recipes, playbooks and verified SQL templates is built offline with no model call, and a template can be reused only when the analyst's own words match it and a new approval is given.

It is a research prototype, not a deployed service. I measured it against simpler baselines: it makes fewer wrong publications and never forces SQL on a request that is not a SQL request, at about twice the cost, and it did not beat a plain chat baseline on cold SQL accuracy. An independent reviewer found 15 of the 66 verified templates unusable because of a metadata defect; I fixed it, and several smaller things, in a bounded correction pass.

## 2. A 5 to 10 minute design walkthrough

Draw three boxes: **offline build**, **online turn**, **governed execution**.

1. **The problem and the data (1 min).** A synthetic consumer-credit database: 10 schemas, 100 tables, 950 columns, 140 declared foreign keys, 100 rows per table, in PostgreSQL. Plus 10,000 question and reference-SQL pairs (Dataset A) and 700 consultation scenarios (Datasets B and C), of which part is reserved for evaluation and never read by the build.
2. **Offline (2 min).** Parse all 10,000 reference statements with sqlglot into three structural signatures (abstract, concrete, exact). Group them into 86 patterns. For 22 question forms an independent pandas oracle recomputes the answer; a statement becomes a verified template only if it agrees on four data conditions (original, NULLs injected, duplicated rows, shuffled values) and on parameter variants, and the comparison is shown able to detect mutated SQL. Recipes and playbooks are distilled from the construction scenarios by a recurrence filter. Zero model calls; the same input gives a byte-identical 192-entry pack.
3. **One online turn (3 min).** Refresh the authorised catalogue. Retrieve context (BM25, bounded, pinned tables). Show the model that context and the state, and get **one typed decision** from a closed set of nine actions. The controller carries it out: `ask`, `retrieve`, `recommend`, `specify` (the specification is graded feasible, conditional or unsupported by code, from the graph), `lookup`, `profile` (built by the application), `extract`. A statement is checked statically (identifiers exist, joins use declared keys, fan-out, measure mismatch, and the agreed output columns), repaired at most once, dry-run, and offered for approval.
4. **Reuse (1 min).** If the analyst's words match a verified template exactly or in typed slots, the model writes no SQL: the template is a candidate, re-checked against the current schema and documentation digests and this principal's permissions, and still needs a new approval.
5. **Governance and bounds (1 min).** Approval is single-use and bound to the exact statement, schema, principal and specification; execution is read-only with a statement timeout and row cap; every turn has a 240-second deadline and call caps.
6. **Evidence (1 min).** State the honest result: safety and discipline gains, equal cold accuracy, no demonstrated benefit of experience references, a strong and narrow benefit of verified reuse, and what was fixed.

## 3. Requirements and alternative architectures

*Figures in this guide are measurements of the independently evaluated candidate `7249200` unless marked otherwise. Figures marked "corrected" or "confirmation" belong to the corrected candidate: "confirmation" is the separate independent campaign, "corrected" alone is development evidence.*

| Requirement | Consequence | Rejected alternative (and why) |
|---|---|---|
| Catalogue larger than the window | Retrieval-first context, with a hard budget | Full schema in the prompt: 26,660 tokens against a 13,384-token limit |
| Many tables, many relationships | A graph of declared keys | Letting the model infer joins from column names: a similar name is not a relationship |
| Objectives are incomplete | A consultation with a specification, not one-shot SQL | A chat model with retrieved context: cannot invalidate an approval when a requirement changes |
| Work recurs | A read-only institutional pack | Indexing raw past Q&A: repeats shapes, carries scenario answers; 54.6 times more entries (7249200, independent) |
| Repeated computations | Verified reuse of exact or typed-parameter matches | Semantic template matching: a paraphrase can change meaning; the verification covers only the verified wording |
| Analytical risk | Governed execution and per-property verification | Executing model SQL directly: approval is the only control for meaning |
| Slow shared model | Typed actions, caps and a turn deadline | An unrestricted ReAct loop: unbounded calls and model-chosen side effects |

An honest summary of the architecture comparison: the *retrieval* and *governance* decisions follow from hard requirements; the *consultation* and *reuse* decisions have measured evidence with mixed or narrow results; *experience references* are a hypothesis that has not been confirmed and is therefore opt-in.

## 4. Database and data engineering

**The database.** `evaluation/original_assets/synthetic_credit_database_100_tables.json` (SHA-256 `69c9b278…`): 10 schemas (one per business domain), 100 tables, 950 columns, 10,000 rows (100 per table), 100 primary keys, 140 declared foreign keys, seed 20261121, as-of date 2026-10-31. `nl2sql/original_db/identity.py` holds the expected counts and hashes and refuses a file that is not the authoritative snapshot (`verify_json`); `nl2sql/original_db/loader.py::load_original` creates the schemas, tables (declared nullability), loads rows by COPY, then adds the 140 foreign keys, then verifies identity again against the loaded database, and creates a read-only role `qa_reader`. `nl2sql/pgtemp.py` starts a disposable PostgreSQL for tests and builds.

**Metadata and descriptions.** `nl2sql/original_db/data/catalog_metadata.json` carries the documented introductions and column descriptions. `retrieval/docs.py::CatalogDocs` joins the **live** catalogue (the authority for what exists) with the documented words, under an explicit `Scope` (a principal sees only its tables and permitted columns; a sentence that names a table the principal cannot read is replaced, not trimmed).

**The three data sets.** Dataset A: 10,000 questions with reference SQL (4,911 single-table, 5,089 multi-table; every statement executes; 30 return nothing). Dataset B: 400 partially specified modelling scenarios. Dataset C: 300 exploratory consultation scenarios. A split manifest assigns each scenario to development, validation or final test. Reference statements were verified by execution on PostgreSQL.

**Construction and evaluation are kept apart.** The pack is built from Dataset A in full and from the development and validation splits of B and C (280 and 210 scenarios). The final-test splits (120 and 90) are excluded from the build and are never opened by it. **But** Dataset A, and the final-test splits, were seen in earlier stages of development, so they are historically exposed; they are not held-out evidence for this system. The independent evaluation therefore used its own newly written cases.

**Scaled fixtures.** For scale tests the independent evaluation used metadata-only catalogues of 100, 500, 1,000 and 5,000 tables and populated databases of 10,000, 100,000 and 1,000,000 rows. Their construction belongs to that evaluation, not to this repository.

**Trade-offs of synthetic data.** Names are descriptive and documented, so lexical retrieval is favoured; a generator with strong regularity yields only 197 abstract signatures in 10,000 statements, so distillation compresses well and the compression ratio will not transfer to a real warehouse; tables of 100 rows make verification cheap but say nothing about performance or about real-world noise. **The program that generated the original data was not recovered.** Its hash is registered and a copy can be checked, but the snapshot, not a regenerated file, is authoritative; no reproducibility of the original generator is claimed.

## 5. Retrieval algorithms

**Why retrieval at all.** Window arithmetic (section 3). The selection problem is then to rank 100 tables for a vague objective.

**BM25 (`m20/context.py::_BM25`, `SchemaIndex`).** One document per table (name, introduction, column names and descriptions, stored values) and one per column; stemmed terms; k1 = 1.2, b = 0.75; idf `log(1 + (N - df + 0.5)/(df + 0.5))`. The top 5 tables become **anchors**. Indexing is linear in text; a query is linear in terms times postings: 11 ms median, 42 ms P95 here; with 5,000 metadata-only tables the median is 219 ms and the request still about 2.5K tokens.

**BM25F (`retrieval/bm25f.py::CompactBM25F`).** The same idea with per-field weights and consumer-credit aliases. Measured no better on this catalogue; selectable.

**Lexical against dense or hybrid.** Lexical retrieval is deterministic, needs no service, and is auditable; its weakness is vocabulary gaps. The supplementary study ran one (section 12.3): on 88 held-out first messages hybrid retrieval with the graph was **not distinguishable** from the shipped pipeline (1:0 discordant, p = 1.0) and cost 15.7% more context tokens plus an embedding service, while **without** the graph hybrid beat BM25 (9:0, p = 0.0039) [I-SUP-E12a, I-SUP-E12b]. The study recorded coverage totals and paired outcomes, not which tables each configuration recovered, so whether graph and hybrid recover the same tables is unknown, and these are results about the retrieved context, not about downstream correctness. The honest answer is "on this catalogue lexical plus the graph was enough, and adding a hybrid ranker on top was not distinguishable at this resolution; on mostly implicit wording or a catalogue the graph cannot reach, hybrid is the first thing I would test".

**Context-budget allocation (`m20/context.py::_assemble`).** The pack is rendered, then, while it exceeds 4,000 tokens, the least valuable thing is dropped in a fixed order: discovered values, fan-out notes, columns of non-anchor tables, neighbour and expansion tables (latest first), columns of anchors and bridges, join evidence, the weakest anchor. Pinned tables are never dropped.

**Single-shot and explicit progressive retrieval (`consultation/progressive.py`).** Retrieve once; if the pack reports insufficiency, retrieve the model's own queries, then expand along declared keys, within 6 calls. The deterministic clause loop that used to split the objective is off by default (it lowered recall, section 12) and remains an opt-in.

**Pinning (`retrieval/context.py::retrieve`).** Tables a specification needs are `must_include`; they are pinned in place first, then absent ones are included. Reason: a needed table retrieved only as a neighbour used to be dropped by the budget when another needed table was added (8 of 350 development scenarios), producing a refusal "the context budget could not hold every table this needs".

**Context compaction.** Columns are shown by relevance, with "+N more columns not shown" notes; join evidence is compact; reference text is capped at 900 tokens.

**Deterministic graph functions against the text the model sees.** The graph answers questions in code: connected? path? bridge? fan-out? parallel keys? The model sees only a compact text rendering (`JOINS`, `PATHS`, FAN-OUT notes) of what the code computed. The ablation (section 12) concerns that text, not the graph.

## 6. Relational graph algorithms

`retrieval/relgraph.py::RelationalGraph`. A directed multigraph: nodes are tables, one `Edge` per declared foreign key (child, columns, parent, columns, constraint name), and adjacency is a list of `Hop`s walked in either direction. Only declared constraints create edges; a similar column name never does; a key into a table outside the principal's scope does not exist for that principal.

- **Path discovery** (`paths`). Breadth-first over simple paths, at most 5 hops and 4 paths, ranked by length, then fewer to-many hops, then constraint names, with an early exit once the best length is exceeded. Worst case exponential in hops; bounded by the caps and the low degree.
- **Bridge-table selection** (`connect`). Join the anchors into one connected set with the fewest extra tables: repeatedly take the nearest unconnected anchor by shortest path from the connected set. A greedy Steiner-style heuristic, not an optimum; it reports anchors it cannot connect, never fills them in.
- **Parallel foreign keys.** Two tables joined by several constraints give distinct edges and distinct paths. The static check reports "the one used is not established" (advisory) or a mismatch if the specification names another key (defect).
- **Cardinality and fan-out.** Cardinality comes from constraints only: a foreign key containing the child's primary or unique key is one-to-one, else many-to-one. A hop from parent to child that is not one-to-one is a **fan-out hop**: aggregating a parent measure after it counts it once per child. `fanout_notes` produces the warning; `sqlcheck` flags a statement that joins two separate child tables in one aggregate.
- **Scope-aware traversal.** `within` restricts a path search to tables the caller selected, so a path never needs a table the context does not hold.
- **What the supplementary study measured.** As a discovery service the graph took complete required-table coverage on 60 held-out requests from 46/60 to 58/60 (14 recovered, 1 lost) for +952 mean context tokens, and 89% of the tables it added were not required; with a restricted scope there were 0 leaks [I-SUP-E13a]. As a checker it never blocked a valid statement (0 of 59) and caught all 10 structural probes as blocking defects (undeclared and cartesian joins, unknown names, integer division, key mismatch), but 74 of 75 semantic mutants passed. Advisories never block: `parallel_fk` is an expected ambiguity warning on genuine multi-key pairs, `fanout_risk` a heuristic, and about 8 to 10 percent of valid statements carry an advisory, mostly `fanout_risk` [I-SUP-E13b]. It is structural, not semantic.

## 7. Institutional knowledge construction

Code: `nl2sql/knowledge/construct/`. Entry point `scripts/build_knowledge.py`, about 47 s, 0 model calls.

- **Deterministic AST analysis** (`sqlstruct.py::analyse`). Parse with sqlglot (PostgreSQL), resolve every column to physical, alias or derived (section 13, ADR-23), and extract tables, joins (declared or not, with direction), aggregates, windows, filters and candidate parameter slots, temporal and null-handling markers.
- **Three signatures.** *Abstract* (tables, columns, aliases and literals replaced by role tokens: the shape), *concrete* (real tables and columns, literals masked: a parameter-only variant has the same one), *exact* (literals kept). 10,000 statements give 197, 9,699 and 10,000.
- **Representative selection** (`corpus.py::select_representatives`). Per pattern up to three, each adding a business domain or anchor table not yet represented, then the lowest id. Deterministic.
- **Entries.** *Patterns* (86): the shape of a correct statement, as a reference. *Templates* (66): independently verified executable statements. *Recipes* (28) and *playbooks* (12): distilled from construction scenarios (`recipes.py`).
- **Independent verification** (`oracle.py`, `verify.py::verify_template`). For each of 22 question forms a parser reads the question and a pandas function computes the expected result; the SQL result must agree on four data conditions and, for parameterised templates, on at least three parameter variants; SQL mutants must be detected on at least one condition. 82 candidates attempted; 16 rejected for timestamp semantics; 66 accepted. 221 of 283 mutants detected; 62 are not (mostly rows filtered to non-NULL, truncated input, comparison flips, DISTINCT removal), a measured limit.
- **Compact repository against raw Q&A.** 54.6 times fewer entries, 10.7 times smaller, 46 against 28 families among the top results. Compression is not quality: usefulness of references is unconfirmed.
- **Retrieval thresholds and budgets.** `knowledge/service.py::ReferencePolicy`: floors 18, 10 and 18 for recipes, playbooks and patterns; recipe margin 1.4; function words dropped for recipes and playbooks; at most one entry per kind; 900 tokens. Calibrated on exposed development material (ADR-08).
- **Positive and negative transfer.** Positive: a relevant recipe supplies tables and risks. Negative: a neighbouring topic's recipe pulled a wrong table in and displaced a required one (live, 2 of 8 held-out runs); an irrelevant playbook was matched through generic words (5 of 6 off-domain requests, fixed in the corrected policy). Hence references are opt-in.
- **Read-only admission** (`repository.py`, `experience/service.py`). The online repository has no write method; admission needs the offline authority; a pack is verified at load (hash, per-entry digests, trust rules).
- **Integrity and invalidation.** Every executable entry carries a schema digest and a documentation digest per table it reads (`table_digest`, `docs_digest`); at reuse time they must equal the current ones; any change makes the template ineligible.

## 8. Consultation orchestration

`nl2sql/consultation/controller.py::Consultation.send`.

- **Three kinds of request** (from the decision prompt): fully specified (do not ask; build or look up), partially specified (find what the data offers, then ask one focused question about what only the analyst can decide), exploratory (recommend, compare, advise; do not push toward SQL).
- **Five kinds of uncertainty.** Missing *intent* → ask. Missing *discoverable database information* → retrieve or profile. Missing *analytical reasoning* → use references and expertise. An *unsupported* requirement → say so. An *established* requirement → proceed, do not ask again.
- **Typed decisions** (`prompts.py::DECIDE_SCHEMA`): reply, ask, retrieve, recommend, specify, extract, lookup, guide, profile. The deterministic controller owns everything that is checkable: catalogue refresh, retrieval, feasibility (`spec.py::assess`: every source column must exist for the principal; the tables must be connected through declared keys; time constraints need a date column), static SQL checks, approval, execution, verification.
- **Why not unrestricted ReAct.** Bounded cost (4 model calls and 3 decisions per turn), checkable steps, no model-chosen side effects. The cost is autonomy. No comparison with an agent baseline was run; I cannot claim superiority, only a bounded, auditable design.
- **Governed profiling** (`_profile`). The model names a table and up to six columns; code builds one aggregate statement from the catalogue; it passes the same checks and needs approval.
- **Versioned workspace** (`consultant/workspace.py::Workspace`). Artifacts (objective, specification, evidence, feasibility, references, SQL, dataset, validation, guidance) with dependency-aware invalidation: a new specification version sets dependants aside (`set_plan`, `invalidate`). Approvals bind the specification digest, so an approval of an old version does nothing.
- **Requirement preservation.** The specification is passed whole to the SQL step; the corrected candidate also derives an **output contract** from it (`contract.py`): key columns, feature names, one target column. A statement that omits or adds columns is refused before approval with the exact problem and repaired once; the delivered columns are checked again; nothing is ever trimmed.
- **SQL extraction and guidance.** `_extract` builds the pack for the specification's tables, `_generate` calls the model, `_static` checks, one repair on defect. `guide` advises on the delivered dataset from its profile (null rates, ranges), without claiming predictive power.

## 9. Verified reuse

`knowledge/reuse.py::ExecutableReuse.match`, `experience/xparam.py`.

- **Levels.** L0 cold (no reuse); L1 exact (the analyst's words equal the verified wording); L2 typed-parameter (differs only in typed slots); L3 reference-guided generation (references on, model writes SQL).
- **Matching is on the analyst's own words**, never on the model's rewording (a live defect showed a model restating a question into a verified wording).
- **Typed binding.** `xparam.derive/match/bind`: slots are numbers, categories or dates with a verified domain; a numeric slot keeps its verified sign unless its column holds negatives; a category value must exist in the column's stored values; the bound statement may differ from the verified one only in the slots' literal nodes (`_ast_guard`).
- **Eligibility** (`_admissible`): every table readable and every column permitted for this principal; key columns present; schema and documentation digests equal. Anything else is a recorded miss.
- **Then the normal path.** Static re-check, dry run, a **new approval**, fresh execution, fresh verification. Nothing from an earlier run is reused.
- **Knowledge retrieval against automatic reuse.** References are hints and never authorise anything; reuse is the only automatic path to a statement, and it needs verification evidence, an exact-ish match and current digests.
- **Independent verification and read-only admission** are the controls against a wrong template ever existing; digests and permissions are the controls against a right template used wrongly.

## 10. Reliability and execution governance

- **Approval** (`qa/session.py::QASession.approve`). Single-use, 600 s, bound to the digest of the exact statement, the schema fingerprint, the principal, the session and the specification. A different principal cannot spend it.
- **Authorization** (`qa/authorization.py`, `retrieval/docs.py::Scope`). Tables and columns are checked against the principal's grant before anything reaches a model and again at execution.
- **Static checks** (`consultation/sqlcheck.py::check`), resolved per SELECT through CTEs and subqueries, never guessing. **Defects**, which block approval until repaired: unknown table or column, undeclared join, join with no condition, integer division, parallel-key mismatch (the specification names another key), and a statement that breaks the output contract. **Advisories**, reported with the result: unguarded denominator, `CURRENT_DATE` or `now()` instead of the stated as-of date, fan-out risk, a division whose operand types are unknown, an unestablished parallel key, a measure computed with a different aggregate than described, and key columns that are not first.
- **Read-only execution.** A read-only role, a 15,000 ms statement timeout, a 1,000-row cap, a dry-run `EXPLAIN` first. A statement timeout is not a hard cancellation of the application's turn.
- **Per-property verification** (`consultation/verify.py::verify_dataset`). `established`, `no_defect`, `defect` or `unestablished` for execution, authorization, schema, relationships, grain, population, features, projection, temporal handling; `semantic_fidelity` is always `unestablished`.
- **Mutation testing** of the verification (`construct/verify.py::mutants`): 221 of 283 detected; 62 not, listed.
- **Deadlines and retries** (`consultation/gateway.py`). A `TurnClock` of 240 s shared by every step; 4 model calls; 6 retrieval operations; one repair. A request is abandoned at the deadline and its late reply is discarded; a client's bare `TimeoutError` is a provider timeout.
- **Session integrity and recovery.** A failed turn leaves the workspace and agreed specification intact; the next turn works.
- **Semantic limits.** A wrong population passes every check; that is why approval exists and why `semantic_fidelity` is never promoted.

## 11. Experimental methodology

- **Separate construction from evaluation**, and record exposure honestly (section 4).
- **Pre-registered budgets.** Live campaigns have hard request caps, including failures; every attempt is recorded.
- **Independent evaluation.** A separate reviewer wrote new, sealed cases (56 in the confirmation set), ran baselines and the system on a shared model server (297 requests, 0 failures), and reported favourable and unfavourable results alike. The author does not see its sealed material.
- **Comparators.** A direct-SQL baseline, a chat baseline, a baseline with the graph block, the system without references, with references, and with reuse. A comparator that does not apply to a question is not scored.
- **Grading.** SQL equality, execution, reuse, tokens, latency and authorization are deterministic; the consultation-quality rubric was scored by an independent agent, not a human, blinded to the arm.
- **Version discipline.** Every result is labelled with the candidate it measured. A measurement is never carried to a corrected build.
- **What it does not establish.** Statistical power is low (n = 20, 10, 10, 18, 24): confidence intervals are wide and most differences are not significant. Live throughput was measured only to four concurrent sessions on a shared server.

## 12. Results and trade-offs

All rows are about 7249200 unless marked.

| Question | Result | Reading |
|---|---|---|
| Cold SQL correctness, 20 requests | 13/20 against 13/20 (p = 1.0) | No accuracy gain |
| Wrong publications | 3 against 7 | Fewer wrong answers published, at 2.1 times the calls and 4.0 times the prompt tokens |
| Forced SQL on non-SQL requests | 0/5 against 3/5 | Strong discipline |
| Strict SQL match, partial requests | 1/5 against 3/5 | Weaker: extra or omitted columns, a deliberate parallel-key advisory; the output contract targets the first (see the confirmation rows below) |
| Exploratory quality, blinded | 24.4 against 23.3 of 32 (CI -1.2 to +4.7) | Uncertain; 1.95 times the completion tokens |
| Relationship text block | 11/18 against 11/18, +37.4% prompt tokens | No incremental accuracy; graph services retained |
| Compact pack against raw Q&A | 54.6 times fewer entries, 2 times faster, +64% family diversity | Retain |
| References | 3/8 covered recipes injected; 5/6 irrelevant playbooks off-domain; downstream benefit unestablished | Opt-in; selection corrected |
| Verified reuse, live | 4/4 eligible reused, 0/2 false; calls -50%, prompt tokens -37%, wall time -24% | Strong but narrow |
| Template eligibility, offline | 51/66 (defect); corrected candidate 66/66 | Fixed |
| Metadata scale | Constant ~2.5K tokens to 5,000 tables; median 6.2 to 219 ms | Scales |
| Governance overhead | Flat 71 to 82 ms at 10,000 to 1,000,000 rows; verification under 4.1 ms | Cheap |
| Live concurrency | 0.055, 0.102, 0.140 sessions/s at 1, 2, 4 (2.53 times) | GPU-bound; not a capacity claim |
| Reliability controls | 8/8; 297/297 valid responses; one bare-timeout escape (fixed) | Strong |

**Confirmation of the corrected candidate** (`8c01879`; a separate independent campaign, 134 requests, 36 new cases; defaults fixed in advance):

| Question | Result | Reading |
|---|---|---|
| Templates usable | 66/66 eligible and correct; five restored families reused live, 1 call each; 0 false reuse | Defect fixed |
| Extraction, 16 new requests | strict match 11/16 against 11/16; wrong published 3 against 5; delivered 14 against 16; 1.9 times the calls | Same shape as before: tie, fewer wrong publications |
| Multi-turn, 8 new cases | SQL-eligible 3/4 against 2/4; forced SQL 0/4 against 1/4; governed profiling 2/2 against 0/2 | Favourable, tiny sample |
| References on, 12 new cases | leaks 5/6 to 0/2; relevant recipe 5/6; downstream SQL 0/2 against 0/2; +17% prompt tokens | No benefit shown: opt-in confirmed |
| Strict relationship diagnostic | 1/6 in every variant; 30% fewer prompt tokens without the text | The block is redundant for accuracy; graph unaffected |
| Reliability | bare timeout handled; 0.351 s deadline abort; no leak | Confirmed |
| New finding | `CORR-01`: a key column also listed as a feature is requested twice | Minor; documented limitation of v2.0.0, deliberately not fixed there (owner decision); corrected in 2.0.1 |

### 12.1 Requirements, architecture and evidence in one trace

| Requirement | Mechanism (module) | Decision | Experiment | What it showed (7249200) | Corrected candidate |
|---|---|---|---|---|---|
| A 26,660-token catalogue must fit a 13,384-token request | retrieval-first context, BM25, budget, pinned tables (`retrieval/context.py`, `m20/context.py`) | ADR-01, 02, 04 | I-E1, I-E7 | recall 0.43 single-shot; constant ~2.5K tokens to 5,000 tables; clause loop lowered recall | clause loop off; required tables pinned [C-R01, C-X01]; confirmed active, the previously refused case now runs [I-CONF-D2] |
| Joins must follow real relationships | declared-key graph (`retrieval/relgraph.py`), static checks | ADR-03 | I-E5, I-E2 | text block tied (11/18); fan-out traps solved only by the structured workflow | unchanged |
| Objectives are incomplete | typed consultation, versioned workspace, feasibility (`consultation/controller.py`, `spec.py`, `workspace.py`) | ADR-11, 12, 13 | I-E2, I-E3, I-E4 | equal accuracy; fewer wrong publications; no forced SQL; strict match lower; exploratory uncertain | output contract for the strict-match misses [C-J01, C-J02] (live effect unconfirmed) |
| Work recurs | read-only institutional pack (`knowledge/`) | ADR-05, 06, 07, 08, 10 | I-E6A, I-E6B | 54.6 times fewer entries; references not shown to help | references opt-in; selection recalibrated [C-S01 to C-S05]; independently: leaks removed, no downstream benefit, opt-in confirmed [I-CONF-B1] |
| Some computations repeat | verified reuse (`knowledge/reuse.py`, `experience/xparam.py`) | ADR-15, 16, 17, 18, 19, 23 | I-E6C-off, I-E6C-live, I-E10M | live 4/4 reused, 0/2 false, calls -50%; but 15/66 templates unusable | 66/66 eligible, equal to the reference [C-T01, C-T02]; independently 66/66 and five restored families reused live [I-CONF-A1, I-CONF-A3] |
| A plausible wrong answer passes structural checks | approval, read-only execution, per-property verification (`qa/session.py`, `consultation/verify.py`) | ADR-20, 21 | I-E8, I-E10 | flat 71 to 82 ms overhead; 8/8 controls; one bare-timeout escape | timeout handled [C-X02], confirmed [I-CONF-E1]; semantic fidelity still unestablished |

### 12.2 Mechanism cards: why, what the experiments show, what they do not, likely follow-ups

| Mechanism | Why a simpler alternative is not enough | The experiments show | They do not show | Likely follow-ups |
|---|---|---|---|---|
| Retrieval-first context | the catalogue does not fit | context size constant to 5,000 tables; recall about 0.43 single-shot | recall on real warehouse wording; any full-schema comparison (impossible here) | "what if the window were larger?" "how do you know a table was missed?" |
| BM25 | needs no service, deterministic | BM25 scored at or above BM25F (0.4257 against 0.4200; masked 0.625 against 0.574), BM25F not shown better; held-out, hybrid over the graph not distinguishable (1:0, p = 1.0) at +15.7% tokens [I-SUP-E12b] | dense or hybrid on mostly implicit wording without the graph; other embedders | "why not embeddings?" "synonyms?" |
| Declared-key graph | a name is not a relationship | block text 11/18 against 11/18 with no discordant pair; fan-out solved by workflow; discovery 46/60 to 58/60 held-out at +952 tokens, 0 leaks [I-SUP-E13a] | an ablation of the graph itself (only prompt text was varied: a 6-case diagnostic with no foreign-key text, 1/6 in every variant [I-CONF-D1]); that its advisories are precise on live statements (not adjudicated) | "why keep it if the ablation tied?" "undeclared relationships?" |
| Bounded retrieval, clause loop off | an agent loop is unbounded; the clause loop lowered recall | the regression, independently and in our harness | gains from any multi-hop retrieval | "when is progressive retrieval worth it?" |
| Compact pack | raw Q&A repeats shapes and carries answers | 54.6 times fewer entries, 2 times faster, more diverse | that compression preserves usefulness | "what is lost?" |
| References (opt-in) | a recipe could supply tables and risks | selection can be made precise on development material | any downstream benefit; coverage on independent wording | "why ship it off?" |
| Verified reuse | removes a model write for an exact repeat | 4/4 reused live, 0 false; calls -50%; again on v2.0.0: 4/4, 0/6 false, calls -50%, prompt tokens -42%, wall time -33% [I-SUP-E14b] | a natural-workload hit rate; paraphrase handling (0/19 by design) | "why literal matching?" "stale templates?" |
| Independent oracle and mutants | execution is not meaning | wrong operators and capped counts caught; 221/283 mutants | shared misreadings; the 62 undetected | "what does a shared misreading look like?" |
| Typed orchestration | bounded cost, checkable steps | 297/297 valid outputs; wrong publications 3 vs 7; against direct validated SQL on 40 extraction requests: strict 2/40 against 6/40, relaxed computational 32/40 each (not distinguishable), 27/40 against 32/40 counting CORR-01 as a failure, at 2.26 times the prompt tokens [I-SUP-E11a] | superiority to an agent baseline; an advantage over a tool-equipped conversation (not shown on 30 cases) | "why not ReAct?" "why more calls?" |
| Versioned workspace | a transcript cannot void an approval | revision voided v1 twice; a history-only state presented stale artifacts as current in 2 of 4 live revisions against 0 [I-SUP-E15c] | durability across processes; more than four live cases | "what about a restart?" |
| Output contract | agreed columns must survive into the SQL | reader equals PostgreSQL 10,033/10,033; mutation controls | that a model complies more often; request-to-specification drift (seen once in the smoke) | "why not trim columns?" "exploratory requests?" |
| Governed execution | approval is the only control for meaning | flat overhead to 1,000,000 rows; one execution per approval | authentication; production load | "what is the threat model?" |

### 12.3 Supplementary study (v2.0.0; separate independent evidence, never pooled)

274 of 450 live requests, all returned, one strong model, 100 new cases; E12 itself made no generative call (19 held-out embedding requests) [I-SUP-R01]. "Not distinguishable" means at this resolution.

| Question | Result | Reading |
|---|---|---|
| Graph discovery, 60 held-out requests | complete required tables 46/60 without, 49/60 neighbours only, 58/60 published; 14 recovered, 1 lost; +952 mean tokens; irrelevant share 0.89; 0 scope leaks [I-SUP-E13a] | The largest single lever, and not free |
| Retrieval alternatives, 88 held-out first messages | BM25 0.761; with graph (shipped) 0.943 (16:0, p = 3.1e-5); hybrid with graph 0.955 (1:0, p = 1.0, +15.7% tokens); hybrid without graph beats BM25 (9:0, p = 0.0039); BM25F with graph 0.966 (3:1, p = 0.63) [I-SUP-E12a, I-SUP-E12b] | Graph and hybrid each raise coverage over BM25 alone; hybrid on top of the graph is not distinguishable; overlap of recovered tables not recorded; coverage, not correctness; BM25 stays |
| Static checker | 0/59 valid statements blocked, 10/10 probes, 74/75 semantic mutants pass; 14 live advisories on 64 statements, none adjudicated [I-SUP-E13b, I-SUP-E13c] | Structural, not semantic; advisory precision unknown |
| Extraction, typed against direct validated SQL, 40 requests (all attempts counted) | strict 2/40 against 6/40 (0:4, p = 0.125); relaxed computational 32/40 each (2:2, p = 1.0: equal observed counts, not distinguishable); counting CORR-01 as a failure 27/40 against 32/40 (not tested); wrong values 3 against 8, duplicated key columns 5 against 0, not delivered 5 against 0; 2.26 times the prompt tokens, 2.7 times the wall time [I-SUP-E11a] | The typed layer's value on single-shot extraction is not shown |
| Governance by matched replay | 0 of 40 statements triggered a blocking defect; 0 withheld [I-SUP-E11b] | The checks changed nothing on a strong model |
| `CORR-01` | duplicated key columns on 5 of 35 typed deliveries, 0 of 40 direct [I-SUP-E11c] | Documented limitation of v2.0.0, frequency measured; corrected in 2.0.1 |
| Reuse, live | 4/4 hits correct, 0/6 false; calls -50%, prompt tokens -42.1%, wall time -32.6% per hit [I-SUP-E14b] | Strong but narrow; the natural recurrence rate is still unknown |
| Typed against a tool-equipped conversation, 30 cases | no forced dataset SQL in either arm; governed profiling on 19 of 20 requests that call for none, against 2 (24 against 2 over all 30 consultation cases; C1 has one governed SQL statement per turn, one-table profiling and no repair loop); answerable partial requests 5 against 4 (1:2, p = 1.0); about 2.5 times the wall time for the typed layer [I-SUP-E15a, I-SUP-E15b] | The typed layer's advantage over that baseline is not shown; reply quality was not graded |
| Versioned against history-only state, 4 live revisions | stale artifacts presented as current 2 against 0; 3 against 0 in the replay; nothing stale executed in either [I-SUP-E15c] | The best remaining justification for the typed state |

**What it cannot say.** Nothing about weaker models; nothing about the relationship-critical and recurring categories under a direct-against-typed comparison (the 450-request ceiling); nothing about whether profiling was the *appropriate* action or the replies were good (the harness kept no message text); nothing about how often analysts repeat a question; and a natural hit rate was not estimated. The evaluators' cases were built and scored by an automated, model-based process with no human peer review.

**What I would change, in order, if I were allowed another build.** (1) Persist conversation text so exploratory replies can be graded. (2) Route fully specified single-shot extraction to the validated direct path and keep the typed flow for partial, exploratory and revised requests. (3) Fix `CORR-01` (one line) and qualify the build (done since, in 2.0.1). (4) Adjudicate the live fan-out advisories and tighten the rule for parent-to-child joins that share a grandparent. (5) Add a per-candidate relevance test to graph expansion, which now has a measured 0.89 irrelevant share. The others are not made; each needs its own qualification.

## 13. Failure cases and corrections

| Failure | Cause | What changed |
|---|---|---|
| 15/66 templates refused | Output aliases recorded as physical columns by a flat rule | Scope-aware source-column resolution; pack rebuilt; 66/66 eligible; build fails if a template lists a non-catalogue column |
| Recall lowered by progressive retrieval | The deterministic clause loop | Off by default; explicit and model-directed retrieval kept |
| Irrelevant playbooks on off-domain requests | Generic words carried a playbook over a low floor | Function words dropped, floors raised, references opt-in |
| Neighbouring recipe misdirected the context | Overlapping topic vocabulary | Kept as a limit; margin and floor reassessed, unchanged |
| Extra or omitted columns | Nothing checked the projection before approval | Output contract, static and result check, one repair |
| "Context budget could not hold every table" | A needed table retrieved as a neighbour was dropped by the budget | Needed tables pinned in place first |
| Bare `TimeoutError` escaped the turn | Not in the controller's exception list | Translated to a provider timeout in the gateway |
| 62/283 mutants undetected | Fixtures lack NULL-heavy or boundary rows | Measured, disclosed; not closed |
| Retrieval-insufficiency stops; hesitation despite sufficient context | Vocabulary gaps; model action choice | Known limits |
| The contract asks for a key column twice (`CORR-01`) | `from_spec` de-duplicates keys and features separately; the model lists the grain key among the features | Minor, confirmed live (twice), reproduced offline; **not fixed, by the owner's decision**: the one-line fix would change the confirmed runtime and needs its own qualification; the published v2.0.0 build is exactly the confirmed one. Corrected in 2.0.1 |
| A wrong grain chosen at the specification step | One multi-turn confirmation case kept its own contract but returned 45 rows instead of 3 | The contract checks specification-to-SQL, not request-to-specification |
| A specification that adds a requirement the analyst did not state | The model's own specification restricted a population to 'Current' accounts; the SQL kept it (live smoke, one of three) | Known limit: the output contract protects specification-to-SQL, not request-to-specification; the analyst sees both before approving, and `semantic_fidelity` stays unestablished |
| Slow live inference | Shared server, about 8 tokens per second per stream | Deadlines, concise replies; no capacity claim |

## 14. Production extensions

Not implemented; described as design only.

- **Identity and audit.** Authenticated principals and grants from an identity provider; an append-only audit store for approvals, statements and results.
- **Durable sessions and jobs.** A session store shared by processes; cancellable model and database requests; a queue for long turns.
- **Serving.** Several model replicas behind admission control; per-principal rate limits; streaming replies; model-side caching of the static prompt.
- **Retrieval.** Hybrid lexical and dense retrieval evaluated on the real catalogue and on implicit wording (the supplementary study found it not distinguishable once the graph is on, section 12.3); a metadata service that tracks schema changes and re-digests templates.
- **Knowledge operations.** Offline build in CI with review of every new template; signed packs; rollback; a metric for institutional reuse rate on the real workload.
- **Data.** Cost controls and sampled execution for large tables; row-level policy through database roles.
- **Evaluation.** A standing independent regression set, grown from real, reviewed requests.

## 15. The hard questions

*Version note: every figure quoted in the answers below is an independent measurement of `7249200` unless the answer says "corrected" (development evidence on exposed material), "confirmation" (the second campaign) or "supplementary" (the third study, `I-SUP-*`, v2.0.0).*

**Why BM25 rather than dense retrieval?** On this catalogue BM25F, the more elaborate lexical variant, was not better than plain BM25, and neither needs an embedding service. Documentation is descriptive and the retrieval is deterministic and auditable. In the supplementary study I did test it, on 88 held-out first messages: hybrid with the graph was not distinguishable from the shipped pipeline (1:0, p = 1.0) at 15.7% more context and an embedding service, and without the graph hybrid was better (9:0, p = 0.0039). So the claim is "on this catalogue lexical plus the graph was enough, and adding a hybrid ranker on top was not distinguishable at this resolution", not "lexical beats dense" (and not that the two recover the same tables: that was not recorded); with a large, loosely documented catalogue or mostly implicit wording I would test hybrid retrieval first.

**Why keep the knowledge graph when the relationship-block ablation tied?** The ablation removed only the verbose `JOINS`/`PATHS` text while the inline foreign-key hints stayed: 11/18 against 11/18, with 37% more prompt tokens. It says that block is redundant for accuracy, not that the graph is. (The confirmation campaign also ran one strict diagnostic with no foreign-key text on 6 cases: 1/6 in every variant, prompt text only, too small to add to this.) The graph also drives bridge-table selection in the context, the feasibility verdict, the undeclared-join and parallel-key checks, the fan-out notes and the validation of expansions. Those are correctness and safety functions, not accuracy features, and they were not ablated. The block is a candidate for compaction. The supplementary study measured the graph itself: discovery 46/60 to 58/60 on held-out requests for +952 tokens, of which 89% of the added tables were not required, and a checker that blocks no valid statement but catches no semantic error.

**Why a compact repository rather than raw examples?** Raw cases repeat shapes (one pattern holds up to 654 statements) and carry scenario answers; the compact pack is 54.6 times smaller, faster and more diverse, and each entry has provenance and a digest. The weakness is that compression is not quality: the usefulness of references is not established.

**Why literal template matching?** Because the verification covers only the verified wording and values. A paraphrase can change the grain, the population or the operator, and a semantic matcher would turn similarity into authority. Recall is low by design (0 of 19 paraphrases reused); precision matters more when a wrong answer would be reused.

**Why independently verify SQL templates?** Execution success says nothing about meaning; all 10,000 reference statements execute. An independent pandas implementation of the question's meaning, on four data conditions, parameter variants and mutants, catches wrong operators, capped counts and missing DISTINCT. It cannot catch a shared misreading, and 62 of 283 mutants went undetected: it is evidence, not proof.

**Why structured orchestration rather than ReAct?** Bounded cost and checkable steps on a slow shared model, and no model-chosen side effects. The price is autonomy. I did not compare against an agent baseline, so I do not claim it is more accurate, only that it is bounded and auditable. The supplementary study did compare it with direct validated SQL on extraction (equal observed counts, 32/40 each, not distinguishable, at 2.26 times the tokens; 2/40 against 6/40 strict) and with a conversation given governed SQL and profiling but no repair loop (no forced SQL in either; the typed layer's advantage is not shown).

**Why did the complete system use more model calls?** Each turn has a decision call and, when SQL is written, a generation call, plus a repair when a check fails: 42 calls against 20 on the 20-question set. The calls buy the specification, the checks and the discipline. Reuse removes the generation call on a hit (calls -50% on eligible questions), and the clause loop that spent retrieval work is now off.

**Why did consultation accuracy sometimes underperform the baseline?** On partially specified requests the strict SQL match was 1 of 5 against 3 of 5. The misses were two extra columns, one omitted column after a revision, one extra column, and one case where the system raised a parallel-key choice instead of guessing, which a strict matcher scores as a miss. The structured arm also avoided forced SQL (0 of 5 against 3 of 5), and in one case the baseline falsely refused a valid request. The output contract addresses the projection misses. In the independent confirmation the corrected system again tied direct SQL on strict match (11/16 each) and improved the SQL-eligible multi-turn cases (3/4 against 2/4); it also exposed `CORR-01`, a minor bug in the contract's own instruction (a key column also listed as a feature is requested twice), which cost one case. The evaluator's one-line fix is not applied because it would change the frozen runtime.

**Does the typed layer pay for itself?** Not shown on fully specified single-shot extraction, on the evidence (all 40 attempts counted): strict match 2/40 against 6/40; relaxed computational 32/40 each (2:2, p = 1.0: equal observed counts, not distinguishable, which is not equivalence); 27/40 against 32/40 counting CORR-01 as a failure (not tested); 2.26 times the prompt tokens, 2.7 times the wall time, 5 requests not delivered and duplicated key columns on 5 of 35 deliveries (`CORR-01`) [I-SUP-E11a, I-SUP-E11c]. It was wrong less often when it delivered (3/35 against 8/40), which the non-deliveries offset. Its remaining justification is partial, exploratory and revised requests: versioned state (stale artifacts presented as current 2 against 0 on four live revisions), feasibility and bounded, auditable turns. The honest design consequence is to route fully specified single-shot requests to the simpler validated path, in a separately qualified build.

**Why not give a chat model the tools and skip the typed layer?** The study tried it. A conversation with one governed SQL statement per turn and one-table governed profiling (no repair loop) had no dataset SQL on the 20 requests that call for none and profiled on 19 of them, where the typed layer profiled on 2 (24 against 2 over all 30 consultation cases), at lower cost; on answerable requests 5 against 4 were correct (not distinguishable). So the typed layer's safety advantage over a tool-equipped conversation is **not shown**. What I cannot say is whether those replies were good: the harness did not keep their text, so no rubric could be applied. The typed layer keeps versioned state and bounded turns; the conversation had no repair loop.

**How do you prevent incorrect institutional knowledge admission?** Users cannot admit anything: the repository is read-only and confirmation records intent only. Admission needs an offline authority, an independent oracle, four data conditions, parameter variants and discriminating mutants. At load a pack is checked against its hash, each entry against its digest and the trust rules. The residual risks are a compromised offline authority and a shared misreading by oracle and SQL.

**How do you handle schema changes and requirement revisions?** Schema: every turn compares the catalogue fingerprint; a change sets pending approvals aside; each template carries a schema digest and a documentation digest per table and is ineligible if either differs. Requirements: a new specification version invalidates what depends on the old one; an approval binds the specification digest, so approving an old statement after a revision does nothing.

**What would you change for actual enterprise deployment?** Section 14: real identity, durable sessions, cancellable requests, an audit store, serving capacity and admission control, hybrid retrieval tested on the real catalogue, signed packs with review, and a standing independent regression set. I would also keep the references off until a comparison on the real workload justified them.

**What did the independent review find, and what did you do?** A metadata defect disabled 15 of 66 templates (every template of five families). I fixed the root cause in the source-column resolver, rebuilt the pack deterministically and checked all 66 end to end. It also found generic-word leakage in reference selection (corrected, references opt-in), a regression from the clause loop (off), projection drift (output contract), a context-budget displacement (pinning) and a bare-timeout escape (handled). It found that the experience references had no demonstrated benefit and that the relationship text block tied; I report both.

**What did the independent confirmation of the corrected build show?** A separate campaign of 134 requests, none failed, on 36 new cases, with the defaults fixed beforehand. All 66 templates were usable and the five restored families reused live with one call each. Extraction tied direct SQL on strict match (11/16 each) with fewer wrong publications (3 against 5) at 1.9 times the calls; the multi-turn cases favoured the structured system (3/4 against 2/4, no forced SQL, governed profiling 2/2) on a sample of eight. References again showed no downstream benefit (0/2 each) at +17% prompt tokens, so they stay opt-in. One minor bug (`CORR-01`) and one limit (a wrong grain at the specification step is not caught) were found. I did not tune anything on these results, and I did not fix `CORR-01` because that would change the frozen build.

**What did the live smoke of the corrected build show?** Ten requests, none failed. The model kept the agreed output columns on all three first attempts (one after a revision), so the static check and repair never fired; I cannot say the contract changed its behaviour. Three restored template families were reused exactly with no model-written SQL and equal to the reference. One delivered dataset had the agreed columns but 60 of 100 consumers, because the model's own specification had restricted the population; the checks are not designed to catch that, which is why the analyst approves the specification and the statement and why `semantic_fidelity` is never promoted.

**Is it production-ready?** No. It is a governed research prototype with a design that has production extensions identified. It has no authentication, no durable state, and was measured at four concurrent sessions.

## 16. A reading order for the code

1. `nl2sql/original_db/identity.py`, `loader.py` (what data, how verified).
2. `nl2sql/retrieval/docs.py` (scope), `relgraph.py` (graph), `context.py` and `m20/context.py` (retrieval and budget), `interfaces.py` (the pack).
3. `nl2sql/consultation/prompts.py`, `controller.py::send, _gather, _act, _specify, _extract, _generate, _reuse_verified, approve`.
4. `nl2sql/consultation/spec.py`, `sqlcheck.py`, `contract.py`, `verify.py`, `gateway.py`.
5. `nl2sql/consultant/workspace.py` (versioned state), `nl2sql/qa/session.py` (approval and execution).
6. `nl2sql/knowledge/repository.py`, `service.py`, `reuse.py`, `experience/xparam.py`.
7. `nl2sql/knowledge/construct/sqlstruct.py`, `corpus.py`, `oracle.py`, `verify.py`, `recipes.py`, `build.py`.
8. Tests that state the invariants: `tests/test_knowledge_*.py`, `tests/test_consultation_*.py`, `tests/test_release_correction_*.py`, `tests/test_stage3a_controls.py`.
9. Evidence: `evaluation/receipts/`, `docs/evidence/FINAL_CLAIMS.md`.
