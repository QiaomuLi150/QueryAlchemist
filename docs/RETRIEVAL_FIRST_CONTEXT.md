# Retrieval-first context (Stage 1 of the architectural recovery)

> [!NOTE]
> **Stage 1 record.** The mechanisms described here are part of the final candidate; the measurements belong to Stage 1 (`92f43b2`) on the same database. Final-candidate context: [the system design, section 4.2](SYSTEM_DESIGN.md#42-schema-rag-and-progressive-retrieval-deterministic).

Retrieval is a core runtime component of QueryAlchemist: the catalogue part of a model request is built from what the objective needs (table introductions, column metadata and documented meanings, exact relationships and join paths), not from the whole catalogue. This page describes what exists, how a request flows, what is guaranteed, what is measured, and what Stage 2 still has to integrate.

The target database is the original synthetic consumer-credit database (100 tables, 950 columns, 10,000 rows, 140 foreign keys). See [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md) for the requirements this work answers to.

## Components

| Component | Where | Origin |
| --- | --- | --- |
| Original database identity, loader, verification | `nl2sql/original_db/` | Loader logic of the original development loader; identity checks new |
| Authoritative snapshot and its checksum | `evaluation/original_assets/` | The original file, byte for byte; never regenerated here |
| Catalog documents and authorisation scope | `nl2sql/retrieval/docs.py` | New; joins the live catalogue with the documented metadata |
| Field-aware BM25F with consumer-credit aliases | `nl2sql/retrieval/bm25f.py` | Recovered (M9-P3-PREP.3, commit 9389f42); only the tokenizer import changed |
| Adaptive context: anchors, bridge tables, neighbours, sufficiency, expansion, budget enforcement | `nl2sql/m20/context.py` | Recovered, already in this repository; three small adaptations (renderer hook, no whole-catalogue shortcut, "include" expansion) |
| Relationship graph and join-path index | `nl2sql/retrieval/relgraph.py` | Role and result shape recovered from the original graph (`kg.py`, `FastGraphIndex`); rewritten without its `networkx` dependency |
| Index (BM25F ranking inside the adaptive context) | `nl2sql/retrieval/index.py` | New glue |
| Pack renderer | `nl2sql/retrieval/render.py` | New |
| Context service, policy, fallback, counters | `nl2sql/retrieval/context.py`, `trace.py` | New |
| Contract for the consultation controller and the experience cache | `nl2sql/retrieval/interfaces.py` | New |
| Engine arm `R1` (D0 generation over the retrieved pack) | `nl2sql/retrieval/arms.py`, `registry.py` | New; `QA_ARM_REGISTRY=recovery` |
| Deterministic diagnostics | `evaluation/tools/retrieval_diagnostics.py` | New |
| Generator reproducibility harness | `evaluation/original_assets/check_generator.py` | New |

## How a request flows

1. The engine introspects the catalogue as the read-only role sees it (`Engine.tables`). Nothing else is ever indexed.
2. `ContextService` builds, once per catalogue fingerprint: the scope, the documented tables, the BM25F index and the relationship graph. A different grant or schema gives a different fingerprint and a new service.
3. `retrieve(question)` ranks tables (plain BM25 by default; BM25F over table identity, introduction and column names, with aliases such as borrower to consumer, is selectable), picks anchors, adds the tables that connect them along declared foreign keys, adds a neighbour that an unmatched question term names, and chooses columns by BM25 over names and documented meanings.
4. If something is unresolved (terms nothing matched, anchors with no declared path) it expands, at most twice. Anything still unresolved is reported in `insufficiency`.
5. The pack text is rendered and counted with the V1.1 token estimator; the adaptive context drops detail in a fixed order to fit the budget, and reports `budget_exceeded` when it cannot.
6. The pack carries the selected tables, the columns, the exact edges, the join paths with their bridge tables and fan-out notes, the ranking, the latency, and the fallback record.

## Context policy

The retrieved pack is the standard path. The full authorised catalogue is available in three recorded ways only:

* an explicit baseline (`mode="full"`), returned as `full_baseline` and refused as insufficient when it does not fit the budget;
* a diagnostic reference (`reference()`);
* a controlled fallback, taken only when retrieval could not establish sufficiency, the policy allows it (`allow_full_fallback`), and the whole catalogue fits `fallback_budget`. The pack says `mode = fallback_full` and carries the reasons; a process counter increments. On the 100-table database the whole catalogue is far over any request budget, so the fallback cannot happen there; it exists for small authorised scopes.

## Relationship graph guarantees

An edge exists only for a declared foreign key, with its constraint name, its schema-qualified tables and its exact referencing and referenced columns. Parallel foreign keys between the same two tables are separate edges and give separate paths. Every hop states its direction (to parent or to children). Cardinality comes from constraints: a foreign key that is the child's primary key (or contains a declared unique key) is one-to-one, otherwise many-to-one. Walking from parent to children is marked as a fan-out risk, with a note that says how to avoid double counting. A key into a table the principal cannot read does not exist for that principal. Similar column names never create a relationship.

## Authorisation

The scope is derived from the live catalogue and can additionally deny single columns. A denied column disappears from the text, from the keys and edges that use it, and from the join paths. A documented sentence that names a table outside the scope (the description of a foreign-key column names its parent) is replaced, not trimmed. Stored-value hints are limited to permitted columns. The adversarial tests run fifteen requests that name hidden tables, columns and synonyms, and assert that no hidden table identifier or bare table name appears in the text, the trace, the edges, the paths or the ranking.

## Interfaces for Stage 2

`ContextProvider.retrieve(ContextRequest)`, `.expand(pack, signal)`, `.reference()`; `ContextPack` with `key_material()` and `fingerprint()` (catalogue, scope, graph, selected tables and columns: what an experience cache must match before it may reuse anything) and `trace()`. A request can carry `must_include` tables (those a conversation already uses) and the signal `include:<table>` adds a table with its connecting tables. Nothing in a pack carries an approval, a result or a credential.

## Observability

Per request: ranking, anchors, unmatched terms, evidence kinds, expansion steps, join paths, token count against the budget, latency by stage, the fallback decision, the catalogue, scope and graph fingerprints (`pack.trace()`). Per process: counters for retrievals, insufficient packs, fallbacks, expansions, budget overruns, baselines and references (`nl2sql.retrieval.trace.snapshot()`).

## Diagnostics (development material, not held-out evidence)

`evaluation/tools/retrieval_diagnostics.py`, offline, catalogue budget 4,000 tokens, the whole 100-table catalogue rendered in the same format is 26,660 tokens. Reference = tables, columns and join keys parsed from the canonical SQL; the pack is built from the question alone. The first rows are for BM25F; the default ranker since Stage 2 is plain BM25 (figures in the paragraph below the table).

| Material | n | Table recall | Join keys grounded by declared keys in the pack | Tokens p50 / p95 | Latency p50 / p95 | Flagged insufficient | Fallback |
| --- | ---: | ---: | ---: | --- | --- | ---: | ---: |
| Dataset A, questions as written (they name their tables) | 10,000 | 99.93% | 99.92% | 2,579 / 3,821 | 6.3 / 26.8 ms | 9.1% | 0 |
| Dataset A, table names removed (single-table questions only: 4,911) | 4,911 | 90.1% | 90.1% | | | | 0 |
| Datasets B and C, development scenarios, initial message only | 350 | 41.4% (share of required tables 74.7%) | | 3,756 / 3,978 | 24.3 / 46.2 ms | 67.7% | 0 |

With the table names removed, the multi-table Dataset A questions no longer say which tables they use (the names were the only evidence of the joined tables), so their recall (3% to 35%) is not a meaningful measure and is not reported as one. The plain BM25 ranker gives 99.91% on the questions as written, 93.8% on the single-table masked questions and 41.1% on the scenarios; BM25F is therefore not better on this catalogue; plain BM25 is the provisional default from Stage 2 and BM25F stays selectable (`ContextPolicy.ranker`, default `bm25` since Stage 2).

## Known limits

* BM25F is no better than the adaptive context's plain BM25 on the development material for this catalogue (the BM25F gains were measured on a catalogue with many distractor tables). Both are available (`diagnostics --index bm25|bm25f`).
* A vague first message retrieves only part of what a consultation will need; recall on the development scenarios of Datasets B and C is much lower than on questions that name their tables. Progressive retrieval across turns is Stage 2.
* One known miss is kept as a strict expected failure in the tests: "payment amounts by lender" ranks the tradelines and applications tables above `payments.payment_transactions`.
* Cardinality knows only primary keys and declared unique keys; it never claims that a parent has children.
* The engine's post-approval review and the repair arms still render the whole catalogue (`nl2sql/qa/authorization.py`); for the 100-table database that is a Stage 2 change.
* Value discovery probes and dense retrieval are not enabled in Stage 1.
* Dataset A questions usually name their tables; its numbers are development diagnostics, not held-out evidence.
