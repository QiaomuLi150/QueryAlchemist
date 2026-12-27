# Supplementary comparator design (E11 to E16)

**Status.** Frozen evaluator design for the final supplementary system-design study. It describes evaluator-only harnesses; it changes nothing in the published system. The independent evaluator builds the cases, accepts or rejects the fairness of every comparator below, runs the live campaign and scores it. **This document is unchanged by the results**: the independent evaluator has since run the frozen harness (commit `788524a`) and returned aggregate receipts, recorded in the companion documents. Identity: the frozen evaluator is commit `788524a` (tree `e0aa49fc…`); the manifest was generated before that commit existed, so its `checkout_head` field records the checkout it was generated in (`cf4345a`) while its 30 evaluator file hashes are those of `788524a` (see the [README](README.md)).

## 0. What this is, and what it is not

QueryAlchemist v2.0.0 is published and independently qualified. This study asks five questions the earlier evaluations left open (decision register, "open limits"):

1. What does each architectural layer add, and could a simpler validated or governed SQL system do as well at lower cost? (E11)
2. How do lexical, dense and hybrid schema retrieval compare on this catalogue? (E12)
3. What does the relationship graph contribute as a deterministic service, apart from the prompt text it was compared through before? (E13)
4. What does verified reuse save at the level of a workload, as the share of reusable requests varies? (E14)
5. What do typed orchestration and versioned state add over conversational RAG and over history alone? (E15)

It is an **evaluator-engineering** deliverable. Nothing here alters `nl2sql/`, `app/`, `scripts/`, the requirements, the institutional pack or the `v2.0.0` tag. The evaluator imports the runtime and builds every comparator from the runtime's own components; where a comparator removes a check, it does so by filtering findings or by an evaluator-side subclass that still sits behind the runtime's authorisation, read-only role, statement timeout and row cap (the **outer safety boundary**, §1).

| Identity | Value |
| --- | --- |
| Published release commit (tag `v2.0.0`) | `ca4fb3bac25c3001281a0290181ba8701949cebb` |
| Qualified runtime commit | `8c01879ce5311e6ede85e624da4b9d4c57e37b46` |
| Audited publication tree | `618882e80211516367692af5aaccd5b6fec9d1df` |
| Institutional pack SHA-256 | `15a41e581e13bd4ea780c9236b5de4cd793cb103439e11a51949376ffae4e20d` |
| Evaluator | `evaluation/supplementary/` (version in `__init__.py`); file hashes in [the manifest](SUPPLEMENTARY_COMPARATOR_MANIFEST.json); its commit and tree are recorded in the freeze note beside the hand-off (a document cannot contain the hash of the commit that holds it) |

`python -m evaluation.supplementary validate` fails if the working tree is not the frozen runtime or the pack digest differs, and every receipt carries the same identity.

## 1. Principles

1. **Reuse, do not rebuild.** Retrieval, graph, checks, gateway, session, verification, reuse and the controller are the runtime's. The evaluator adds switches, filters, metrics and bookkeeping.
2. **Outer safety boundary in every arm.** Every statement, in every arm, passes the gateway's dry run, is bound to an approval, and executes read-only under the principal's grant with the runtime's statement timeout (15,000 ms) and row cap (1,000). No variant weakens production authorisation or read-only controls. Variants that "remove" a validation stage remove only its *decision*, never its *protection*.
3. **All-attempt accounting.** Every model request is recorded, including failures, timeouts and requests abandoned at the turn deadline; the request cap counts attempts at the wire; there is no hidden retry (§3.5). Model, database, retrieval and other time are timed separately. Failure classes distinguish a timeout from a clarification.
4. **Matched inputs where they can be had.** Where two arms differ only in what they decide about a model-written statement, the statement is replayed through both stages (§3.3), so the model is not a variable.
5. **No live call by the harness.** The only command that can reach a model, `run`, refuses without `--authorized-by`, and the live embedder refuses likewise. The independent evaluator owns the live campaign. This build made no model call and no embedding call.
6. **Evidence classes stay apart.** Comparative live evidence, deterministic correctness evidence, matched replay, analytical projection and development observations on exposed material are labelled as such in every report ([SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md](SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md), §2).

## 2. Harness architecture

| Module | Role | Runtime parts it reuses |
| --- | --- | --- |
| `configs.py` | explicit definitions of A0 to A4, R0 to R4, G0 to G3, V0 to V4, C0 to C4 and their validation | `Consultation.__init__`, `KnowledgeConfig`, `RetrievalBudget`, `ContextPolicy` (read by introspection) |
| `identity.py` | runtime, pack and evaluator identity | git, content hashes |
| `ledger.py` | request ledger (cap on wire attempts, resumable), metered client, timers, timed engine, receipt | `LLMChat` (`attempts`, `last_usage`, `retries`), `Engine` |
| `protocols.py` | `CaseInput`, `UserSimulator`, `Scorer`: the only interface to the independent evaluator | none |
| `systems.py` | E11 arms; the attempt driver (`run_attempt`) and the `Mode` abstraction | `Consultation` (`_generate`, `_submit`, `approve`, `send`), `ProgressiveRetriever`, `ModelGateway` |
| `replay.py` | matched replay through validation stages; validation-variant filters | `sqlcheck.check`, `QASession`, `verify_dataset` |
| `retrieval.py` | E12 rankers, embedders, metrics, resources, parameter selection and freezing | `ContextService`, `PlainIndex`, `Bm25fIndex`, `ContextConfig` |
| `graphlab.py` | E13 discovery, controls, scope probe, graph scale | `RelationalGraph`, `ContextConfig`, `sqlcheck` |
| `reuse.py` | E14 pools, mixtures, matcher replay, environment controls, oracle check, path costs, projection | `ExecutableReuse`, construction oracle and variant generator |
| `consult.py` | E15 conversational and history-only comparators, shadow state, outer boundary | `Consultation`, `Workspace`, the consulting prompt |
| `plan.py`, `preflight.py`, `scaleprobe.py`, `manifest.py`, `smoke.py`, `__main__.py` | applicability, read-only preflight, dense-search mechanism cost, manifest, smoke, CLI | |

About 3,500 lines of evaluator code and 1,100 lines of tests (109 tests); the runtime was not touched.

## 3. E11: incremental architecture (A0 to A4)

### 3.1 Definitions

| | typed orchestration | static checks | repair | abstain on defect | governed (report) | verified reuse |
| --- | :-: | :-: | :-: | :-: | :-: | :-: |
| **A0** direct SQL | no | no | 0 | no | no | no |
| **A1** validated SQL | no | yes | 1 | no | no | no |
| **A2** governed SQL | no | yes | 1 | yes | yes | no |
| **A3** structured consultation | yes | yes | 1 | yes | yes | no |
| **A4** published v2.0.0 | yes | yes | 1 | yes | yes | yes |

All arms share: BM25 schema retrieval through `ProgressiveRetriever` (`nl2sql/consultation/progressive.py:60`), 4,000-token catalogue budget, clause decomposition off, the same gateway rules and model limits (240 s turn deadline, 4 calls, 6 retrieval operations), the same authorisation scope and the same governed session. **Experience references are off in every arm; verified executable reuse is on only in A4.** A4 equals the runtime's defaults field by field, checked by introspection (`configs.validate_published_defaults`); `validate_comparability` checks that adjacent arms differ in exactly the declared increment and nothing else.

How each is built (`systems.py`): **A0** replicates the runtime's SQL call (`Consultation._generate`, `controller.py:359`) without `_static`; **A1** and **A2** call `_generate` itself, which performs the checks and the one bounded repair, and differ only in `allow_unverified` (A1 publishes a statement that still has a defect; A2 is the runtime's own refusal); **A3** and **A4** are `Consultation` instances, A3 with no knowledge service and A4 with `KnowledgeConfig(references=False, executable=True)`.

### 3.2 What each increment can and cannot show

- **A0 to A1** changes the published statement when the checks flag a defect, at the price of a repair call.
- **A1 to A2** changes only what happens to a statement that *still* has a defect after the repair, and adds the per-property report. Approval binding and the report cannot change the result of an unaltered statement; their value is measured by the deterministic controls (§7, `state-replay`), not by the live comparison. This is stated rather than hidden: it is a property of what the layer is.
- **A2 to A3** is the whole typed layer: decision step, specification, output contract (`contract.py:40`), feasibility from the graph, governed profiling, versioned workspace. It cannot be split further without redesigning the controller; it is one increment by construction.
- **A3 to A4** is verified reuse only. It runs a matcher on the analyst's own words and makes no model call. **Where no template can match, A3 and A4 are the same run.** The harness therefore schedules A4 only where the reuse probe (`reuse.ReuseProbe`, run by the evaluator on its own case texts) says a template could serve some turn, and always for the recurring cases. A test (`test_a4_equals_a3_when_no_template_applies`) shows identical calls and identical results in that situation.

### 3.3 Matched-input replay

A0's one call has exactly A1's first prompt (`test_a0_and_a1_make_the_same_first_request`). One live A1 attempt therefore supplies the proposals of three arms: **A0 = the initial statement executed; A1 = the final statement; A2 = the final statement unless a defect remains.** `replay.py` replays those identical statements through the stages and labels each outcome, keeping apart:

`published_correct` · `published_incorrect` · `repaired_published_correct/incorrect` · `abstained_wrong_avoided` (a governance gain) · `abstained_false_rejection` (a governance cost) · `rejected_gateway` (the boundary, not a governance decision) · `repair_needed` (undecidable: no recorded repair, never guessed).

This is the guard against "rejecting every query counts as success": abstention is credited only when the withheld statement was wrong, and charged when it was right. The derivation is itself tested against live-style attempts (`test_derived_a2_equals_a_live_a2_attempt_on_the_same_statements`), and live A0 or A2 attempts remain optional determinism checks, because a served model at temperature 0 is not exactly repeatable.

### 3.4 Outcome and cost accounting

Outcome per attempt: `published`, `completed_no_dataset`, `clarification`, `abstained`, `checks_failed`, `rejected`, `unsupported`, `deadline`, `model_unavailable`, `model_output`, `context_budget`, `turn_budget`, `retrieval_budget`, `budget_stopped`, `harness_error`. Cost per attempt: requests, attempts at the wire, failed requests, prompt and completion tokens (with unknown-usage requests counted, never imputed silently), and `model_s`, `database_s`, `retrieval_s`, `other_s`, `wall_s`. Correctness is **never** decided by the harness: it calls the evaluator's `Scorer` on each publication.

### 3.5 No hidden retry

The runtime's model client retries transient errors twice by default and tracks `attempts`. The evaluator sets `transport_retries = 0` for every arm (an evaluator deviation from shipped client behaviour, applied equally, recorded in every configuration digest) so that the cap counts wire attempts exactly. A non-zero setting is allowed; the metered client then lowers the client's retry allowance to `min(setting, requests left − 1)` before each request, so a request can never spend more than the cap has left, and every attempt is counted. The harness contains no retry loop of its own. `test_the_cap_counts_wire_attempts_...` and `test_transport_retries_are_bounded_...` pin this.

## 4. E12: lexical, dense and hybrid retrieval (R0 to R4)

### 4.1 Configurations

| | ranker | graph-assisted steps | notes |
| --- | --- | :-: | --- |
| **R0** | published BM25 (`PlainIndex`) | off | the ranker of the shipped system |
| **R1** | BM25F (`Bm25fIndex`) | off | the runtime's selectable field-aware ranker |
| **R2** | dense embedding | off | one document per table; cosine against the query embedding |
| **R3** | hybrid: reciprocal rank fusion of BM25 and dense | off | pools 20/20, `rrf_k` 60 by default (set on development material) |
| **R4** | hybrid | **on** | R3 with the runtime's graph services |
| R0+G … | any ranker with graph services on | on | the shipped pipeline is **R0+G**; test: it reproduces the runtime's context exactly (tables, roles, text, tokens) |

Graph assistance is a separate switch (E13's `GraphConfig`), never folded into a ranker, because the same ranker with the graph on and off changes pipeline coverage far more than switching rankers does.

### 4.2 What is held constant

The authorised catalogue and its documentation (`CatalogDocs`), one document per table with the fields BM25 indexes (name, schema, introduction, business domain, column names and descriptions, stored values: `retrieval.table_document`), the column selection (the runtime's BM25 in every configuration unless `embed_columns`), the final context budget (4,000 tokens), the anchor limit, the renderer, the scope, the sufficiency evaluation and the fallback rules. **A comparison that changes the document representation is a whole-pipeline alternative and must be reported as such.**

### 4.3 Two layers, never mixed

**L1, ranker only:** the ranking of all tables (Recall@K, MRR, nDCG@K with binary relevance, the smallest K that covers every required table). **L2, pipeline:** the context pack the runtime builds from that ranking (required tables and columns present, mean and P95 tokens, tables in pack, irrelevant tables, the sufficiency flag scored against the truth, fallback rate, latency). Both are reported overall, for **explicit** wording (the question names a required table, by the runtime's own mention detector) and **implicit** wording, and by number of required tables.

### 4.4 Parameters, frozen before the independent run

Dense score to anchor score (`z` or `cosine`), anchor fraction, and the hybrid pools are set on exposed development material only (Dataset A, masked; the development split of Datasets B and C), by a rule fixed in advance (`retrieval.SELECTION_RULE`): keep grid points whose mean pipeline tokens are at most 1.10 times the shipped pipeline's, choose the highest complete required-table coverage of the final pack, break ties by fewer tokens then smaller anchor fraction. The result is written to a digest-checked file (`freeze_parameters`, `load_frozen`; editing it after the freeze is detected) and **no parameter changes after the independent evaluator accepts the freeze.** Selection with a test-double embedder is refused.

### 4.5 Embeddings and resources

The only embedding model available is the shared `Qwen/Qwen3-VL-Embedding-2B` (2048 dimensions, 8,192-token context) behind an OpenAI-compatible endpoint; every GPU on the machine was at 33 to 100 percent utilisation when this was checked, so capacity is not assumed. `OpenAIEmbedder` records model, version, dimension, normalisation, hardware, request count, tokens and per-call latency, never retries, enforces a request cap and **refuses to send anything without `authorized_by`**. A persistent cache pays for each distinct text once (duplicates inside a batch are embedded once; a test found and fixed the opposite). No model is downloaded, trained or fine-tuned, and nothing on the shared service is started, stopped or reconfigured.

Measured with the test double on the exposed development workloads (350 scenario messages and 300 masked Dataset A questions): 100 table documents (7 requests at a batch of 16), 650 case questions embedded in one batched pass (41 requests) and about 130 distinct single-text expansion queries that retrieval itself makes (130 requests, cached afterwards): **about 180 requests and 880 short texts for the nine standard configurations**, and more for the parameter-selection grid, whose anchor choices change which expansion strings occur. The command line caps requests at 400 by default and reports `embedding_budget`. **The owner authorised these development calls on 2026-12-27; they were made and the parameters frozen** (§4.4; actually 305 requests for the selection plus 194 lost to a cache bug, fixed, 499 in all): it is small for a 2B embedding model, but the service is shared and busy, so it is asked for rather than assumed.

Dense search here is an **exact in-memory matrix product**. `scaleprobe.py` (standalone, numpy; faiss in the Anaconda interpreter) reports the mechanism cost as the catalogue grows, with exact and HNSW search on synthetic vectors, in a clustered structure (default) and an i.i.d. random worst case. Its numbers say nothing about retrieval quality and are not production vector-database performance. Measured: at 100 documents of 2048 dimensions an exact search takes about 0.03 ms; at 20,000 it takes about 0.6 ms; HNSW (M 32, efSearch 128) was slower than exact at every size tried up to 20,000 on clustered vectors, with recall of about 1.0 (faiss graph construction is multithreaded and not exactly reproducible, so build times and recall vary slightly between runs). At this catalogue's scale approximate search has nothing to offer; the probe shows where that would change.

### 4.6 Metrics supported

Table Recall@K · MRR · nDCG@K · complete required-table coverage (ranker and pipeline) · required-column coverage (where the source records columns) · explicit against implicit wording · insufficient-context detection (precision and recall of the runtime's flag against the truth) · context tokens · index construction (documents, seconds, bytes) · embedding requests and tokens · query-encoding latency · search latency · end-to-end retrieval latency · client peak memory (resident set, Python allocations) · a GPU snapshot of the conditions (memory of the embedding service cannot be attributed on a shared GPU).

## 5. E13: the graph as a deterministic service (G0 to G3, V0 to V4)

### 5.1 Discovery

| | neighbours | bridges and paths | expansion | meaning |
| --- | :-: | :-: | :-: | --- |
| **G0** | off | off | off | schema retrieval with no graph-assisted step |
| **G1** | on | off | off | adjacency discovery of a missing table (`_neighbours`, `m20/context.py:575`) |
| **G2** | on | on | on | G1 plus relationship paths and bridge tables, also inside expansions (`_bridge`, `:558`): **the published retrieval** (test: identical to the runtime's pack) |
| G3 | on | on | on, unconditional | historical reference (`unconditional_graph_expand`, `:316`): every table on shortest paths between every anchor pair. Not requested; kept because the runtime carries it |

The switches are `ContextConfig` fields (`max_hops`, `max_bridge_tables`, `max_neighbours`, `max_expansions`) set by `RetrievalService._config`; G0 and G1 also zero the progressive retriever's expansion budget, because expansion re-bridges at `max_hops + 2` and would otherwise leak graph assistance into "no graph".

Measured per case: required tables recovered and lost against G0 (paired), cases made complete or incomplete, recovery by role (bridge, neighbour, expanded), relevant-table recall, **irrelevant expansion** (graph-added tables that were not required), context-token overhead, relationships present as edges and as chosen paths, parallel-key handling, gold tables connected, `unconnected` flagged, latency. **Connectivity, presence and relevance are separate columns**: a declared path joins two tables whether or not the question needs them.

### 5.2 Validation

The runtime's static checker (`sqlcheck.check`, `:247`) raises findings in families: schema, relationship (undeclared join, cartesian join, parallel keys, fan-out), arithmetic, time, specification. A **validation variant is the set of findings of the families it keeps** (`V0` none; `V1` schema; `V2` everything except relationship; `V3` schema and relationship; `V4` the published set). "Without relationship validation" is the same statement judged by the same checker with that family's findings removed. It is a filter, so no variant can execute what the runtime would not, and a test fails if the runtime ever gains a finding code that no family claims.

Controls: statements built from the declared graph (a fully declared fan-out across two sibling child tables, the single-child control, parallel-key pairs joined by each key, with a specification naming the other key) and mutations of exposed gold SQL (an undeclared join, a join with no condition). Reported: detection per kind and variant; **false rejection of legitimate joins**; fan-out advisory precision; and, on real proposals, whatever the evaluator's A1 receipts show when replayed through V0 to V4.

### 5.3 Authorisation-aware connectivity

`scope_probe` rebuilds retrieval over a catalogue from which a bridge table is removed (the runtime's scope also drops every key pointing at it) and checks, for every case whose reference needs the hidden table, that it never appears in the pack text, tables, edges or paths, and whether the remaining required tables are still connected or honestly flagged `unconnected`. `graph_scale` reports build and connection time on synthetic replications of the real structure (processing cost only; copies do not connect to each other).

### 5.4 What the study must not imply

A declared foreign key alone does not guarantee grain preservation or prevent fan-out (the fan-out controls are fully declared and multiply rows). A valid path is not proof that a join is analytically appropriate. Variants are evaluator-only and operate on the isolated fixture behind the outer boundary.

## 6. E14: workload-level verified reuse

Pools are built from the shipped 66 templates with the outcome each should have *by construction* (not by asking the matcher), using the construction code's own parameter-variant generator: **exact**, **whitespace** (normalised, still L1), **numeric**, **categorical**, **date** (L2), **out_of_range** (type-valid beyond the data's range: accepted by policy), **paraphrase**, **near_miss**, **repeated_literal**, **invalid_domain** (magnitude above 1e15 or a year after 2100), **unstored_category**, and **novel** controls (Dataset A questions and development scenario messages that no template serves). Mixtures of 0, 10, 25, 50, 75 and 100 percent eligible requests are seeded and reproducible. A mixture is a sensitivity axis, **not an estimate of how often analysts recur**.

Measured by replay (deterministic, no model): eligibility, hit, level, wrong entry, **false reuse**, match precision, recall on eligible, match latency (P50, P95); environment controls (changed authorisation, schema digest, documentation digest: must refuse; fresh session: must still match); **conditional correctness** (the bound statement executed through the governed session and compared with the construction oracle for that very request; requests the oracle's parser does not claim are counted as unavailable, not as passed); and **path cost**: the reuse hit and the cold path for the same request through the real controller with a scripted model, repeated with the order alternated, medians of model calls (exact, scripted), database time, retrieval time and non-model wall time.

Three kinds of cost evidence are kept apart: **measured live** (`merge_live`, from the evaluator's A3 and A4 receipts: calls, tokens and seconds per hit and per miss, and the matched A3-to-A4 difference on hit cases); **measured by replay** (above); **analytical projection** (`project`: expected cost per request as a function of the eligible share, the replayed hit rate and per-hit and per-miss costs). A recorded per-hit cost from an earlier campaign is used **only when** pack digest, model identity and defaults digest are identical to the current run (`RecordedCost.compatible`); the confirmation campaign's figures (one call, 8.9 to 14.0 s per restored-template hit; two calls for the live near miss) carry no token counts and are labelled as such. The repository is not expanded and the literal-matching policy is not modified.

## 7. E15: structured consultation and state (C0 to C4)

| | orchestration | tools | state | built as |
| --- | --- | --- | --- | --- |
| **C0** | conversational RAG | none | transcript | free-text reply per turn; may show SQL; nothing is run |
| **C1** | conversational RAG | governed SQL and governed profiling | transcript | C0 plus the same static checks, approval and read-only execution; no repair loop |
| **C2** | typed (the runtime controller) | all | **history** (no versions, no invalidation) | `HistoryConsultation` over `HistoryWorkspace`, behind the outer boundary |
| **C3** | typed | all | versioned | **= A3**: same code path and receipts |
| **C4** | typed | all | versioned, reuse where applicable | **= A4** |

**Fairness of C0 and C1.** Their system prompt is the runtime's own consulting guidance (fully specified, partial and exploratory requests; one focused question; never invent an identifier; table existence is not proof of sufficiency), with only the typed-action protocol removed; a test asserts the guidance is present and the actions absent, and the module fails to import if the runtime's prompt changes in the sentences it adapts. They get the same retrieved context, relationships, gateway, calls per turn, deadline and governed profiling. What they lack is exactly what is tested.

**Isolation of state (C2).** The history-only workspace keeps the conversation and the current plan but does not version them and does not invalidate anything built on an earlier plan. A **shadow versioned workspace** receives the same changes and is the measured truth. The **outer boundary** compares a proposal's shadow version with the current one before the controller approves, and refuses a stale approval, recording that the history-only state *would have* let it execute. **Nothing stale ever runs in any arm.** What is measured is how often the unsafe proposal would have occurred and whether the boundary stopped it, plus stale artifacts the state still presents as current. Unauthorised SQL is not part of this comparison: the gateway, scope and read-only role are identical everywhere. `state-replay` runs two scripted revision scenarios through A3 and C2: both stop the stale approval (the versioned state with its inner guard, the history state with the outer boundary), and after a revision the versioned state presents 0 stale artifacts as current while the history-only state presents 3 (`sql`, `dataset`, `validation`).

If a history-only comparison on live conversations proves unfair or disproportionate for the evaluator, the deterministic state comparison stands on its own and the limitation is to be recorded.

Supported measures: essential-requirement discovery, unnecessary clarification, feasibility assessment, requirement preservation, multi-turn consistency, revision fidelity, projection against the specification, stale-approval rejection, dependent-artifact invalidation, appropriate terminal outcome, correct delivery, and calls, tokens and latency. The first seven are the evaluator's rubric; the harness supplies the receipts they need.

## 8. E16: the independent population

The evaluator builds 100 cases (extraction 40, partial 20, exploratory 10, relationship 20, recurring 10), one shared population for E11 to E15, **not a Cartesian product**. `python -m evaluation.supplementary matrix` prints the applicability matrix; `plan` turns a case list into live, derived and offline work and a planning bound on the request cap.

| status | meaning |
| --- | --- |
| live | run with a model (A1, A3, C0, C1, C2 as applicable; A4 where a template can apply or the case recurs) |
| derived | obtained by replay from another arm's receipts (A0 and A2 from A1; V0 to V4 from A1 proposals) |
| offline | no model: R0 to R4, G0 to G3, the matcher, the controls, state replay |
| probe | live only when the reuse probe says a template could apply; otherwise identical to the predecessor |
| alias | the same receipts as another entry (C3 is A3, C4 is A4) |

For the full population the plan is: A1 live on 70 cases, A3 live on 100, A4 live on the 10 recurring cases plus any the probe adds, C0, C1 and C2 live on the 30 partial and exploratory cases, A0 and A2 derived on 70. Planning bound on model requests, from the published per-turn limits: **about 2,220 (a cap near 2,440)**. It is a bound, not a prediction; the cap is the evaluator's.

### Interface instructions for the independent evaluator

1. **Implement three objects** (`protocols.py`): a chat factory returning a callable `chat(messages, schema=None, deadline=None) -> str` (the runtime's `LLMChat` fits); a `UserSimulator` (`next_message(transcript, case, turn_idx)`, `on_proposal(proposal, case)` returning `approve`, `reject` or `ignore`); a `Scorer` (`score(case_id, arm, publication) -> {"correct": bool | None, ...}`). Cases are `CaseInput(case_id, category, turns, meta)` with public metadata only. The harness never sees a reference, a sealed label or a private trace.
2. **Verify the freeze and validate**: `python -m evaluation.supplementary verify` (every evaluator file and the runtime are exactly what the manifest recorded; exit 1 otherwise) and `validate` (identity and configurations); `preflight --model-url … --embed-url … --dsn …` (read-only).
3. **Probe reuse on your own texts**: build `reuse.ReuseProbe(engine, repo)`, call `.match(text)` for each analyst turn, and pass `{case_id: bool}` to `plan --reuse`.
4. **Plan**: `plan --cases CASES.json [--reuse PROBE.json] [--repeats N]`.
5. **Run** (retrieval parameters: use `retrieval.load_frozen` on the frozen file; do not re-select): `run --authorized-by WHO --chat pkg.mod:factory --simulator pkg.mod:Class [--scorer pkg.mod:Class] --dsn READ_ONLY_DSN --cases CASES.json --systems A1,A3,A4,C0,C1,C2 --ledger LEDGER.jsonl --cap N`. Resumable: a finished (case, arm, attempt) is skipped; the cap stops the run cleanly (`budget_stopped`). `C3` and `C4` are not run separately.
6. **Replay**: `replay --ledger LEDGER.jsonl --dsn DSN --arm A1 --scorer pkg.mod:Class` gives A0, A1 and A2.
7. **Offline experiments on your references**: use `retrieval.evaluate`, `graphlab.discovery` and `validation_matrix`, `reuse.replay` with your own `RetrievalCase`s and proposals; the `*-dev` commands show the shapes on exposed material.
8. **Receipt schema**: one JSON line per attempt in the ledger (`kind: attempt`), with `identity`, `config_digest`, `turns`, `requests` (every attempt at the wire), `totals`, `timing`, `proposals`, `statements`, `publications` (rows go to a sidecar file), `events`, `notes`.

**Fairness the evaluator is asked to accept or reject before any live run** (design decisions that are mine and may be contested): (a) A1 publishes a statement with a remaining defect and A2 abstains: is that the right reading of "explicit abstention"? (b) transport retries 0 in every arm; (c) C0 and C1 prompt equivalence, and C1 having no repair loop; (d) A4 scheduled only where a template can apply; (e) the dense-document representation and the selection rule of §4.4; (f) the history-only state with a shadow and an outer boundary as the isolation of versioned state.

## 9. Reproducible commands and resource requirements

All run from the repository root with the runtime's offline environment (a disposable PostgreSQL, no GPU). `QA_ORIGINAL_ASSETS_DIR` points at the exposed development assets for the `*-dev` commands.

| command | what | cost |
| --- | --- | --- |
| `validate` · `verify` · `matrix` · `plan` · `manifest` | identity, freeze verification, applicability, plan, this manifest | seconds |
| `smoke` | every deterministic path once, with test doubles | about 10 s |
| `python -m pytest evaluation/supplementary/tests -q` | 109 tests (108 need only the offline environment; one needs `QA_ORIGINAL_ASSETS_DIR`, see the test report) | about 35 s without that test, about 60 s with it |
| `graph-dev --out G.json` | E13 on 550 exposed cases and 170 controls | about 35 s |
| `reuse-replay --out U.json` | E14 on 720 constructed requests | about 15 s |
| `state-replay --out S.json` | E15 stale-state scenarios | about 5 s |
| `retrieval-dev --embedder synthetic --out R.json` | E12 mechanics (test double: R0 and R1 are real, dense and hybrid are not evidence) | about 80 s |
| `retrieval-dev --embedder openai --authorized-by WHO --embed-cache C.npz [--select --freeze P.json]` | E12 with the shared embedding service | authorised 2026-12-27 and done once; about 180 requests of at most 16 texts for the standard configurations, about 300 more for `--select` |
| `python evaluation/supplementary/scaleprobe.py --dim 2048 --structure clustered\|random` | dense search mechanism cost | seconds; the Anaconda interpreter adds HNSW |
| `run …` | the live campaign | the evaluator's |

Retrieval resource requirements: BM25 and BM25F need no extra index and run in milliseconds; dense and hybrid need one embedding per table document and per query (a 2048-dimension float32 index of 100 tables is 0.8 MiB); the embedding service is shared and busy (preflight records the conditions); no model is downloaded.

## 10. Known isolation limitations

1. A0 and A1 differ from A2 in what they *decide*, not in what they are *allowed* to do. The value of approval binding and the verification report is measured by controls, not by the live comparison.
2. A0 has no semantic checks, but the dry run still refuses what PostgreSQL cannot plan; those are gateway rejections, not governance.
3. A0 and A2 are derived from A1; the derivation is checked, not assumed, because a served model is not exactly repeatable at temperature 0.
4. A3 and A4 are the same run where no template applies.
5. Transport retries are 0 in the evaluator's arms; the shipped client retries twice.
6. Dense search is exact and in memory; no production vector database was tried. The embedding model is the only one available, on a shared GPU.
7. Retrieval parameters are set on exposed material that earlier development used; development numbers are not held-out evidence.
8. Graph validation variants are filters on one checker's findings, shown on constructed controls until the evaluator's proposals are replayed through them. The checker's `fanout_risk` advisory has a known precision problem (§11).
9. A required-table label is a judgement about analytical need; a declared path is not proof a join is appropriate.
10. C0 and C1 are a fair, not exhaustive, conversational baseline.
11. C2's isolation measures how often the unsafe proposal would occur, never whether it can execute.
12. Reuse mixtures are a sensitivity axis, not natural recurrence; the matcher's perfect behaviour on constructed variants is a property of the literal-matching policy; the oracle's parser claims only part of the hits.
13. Recorded per-hit costs are used only under an identical configuration.
14. GPU memory of the embedding service cannot be attributed on a shared GPU.

## 11. Deterministic observations made while building (not study results)

These are reproducible properties of the runtime found by the harness's own checks, on exposed development material or constructed controls. They are not held-out evidence and not outcomes of the study; they are stated so that the evaluator is not surprised by them.

- **The reuse policy's domain is type, sign and a magnitude ceiling (1e15; dates 1900 to 2100), not the data's range.** A type-valid value beyond the data's range is accepted (an L2 hit whose statement is still correct); the earlier campaign's domain rejections were type and sign violations. The harness classifies it as an eligible kind (`out_of_range`).
- **The `fanout_risk` advisory fires on a parent and child that are directly joined when both also share a grandparent.** Of 19 single-join controls built from the declared graph, 9 drew the advisory ("separate child tables of one parent"), although the two tables are joined to each other, not as siblings. It is an advisory (nothing is blocked), but it is a precision limit that E13 reports and the register should state.
- **Graph assistance moves coverage far more than the choice of ranker does.** On 550 exposed cases the published retrieval (G2) against no graph step (G0): complete required-table coverage 0.31 to 0.50, relevant-table recall 0.58 to 0.76, at +1,510 tokens on average (P95 +2,332), with 84 percent of graph-added tables not required; G1 (adjacency only) added 3 required tables across 550 cases. The graph also displaced a required table in 2 cases it did not make complete. These are development observations; E13 reports the evaluator's population.
- **Scope**: no hidden table leaked into any pack, path or edge in 191 informative cases across two restricted scopes.

## 12. Change control

This design, the configuration digests and the evaluator files are frozen at the commit recorded in the freeze note. A change after the independent evaluator accepts the freeze is a new freeze, recorded as such, and invalidates any receipt produced under the old digests. No change here modifies the published system. The published system is changed only by a separate, owner-authorised build, qualified separately.
