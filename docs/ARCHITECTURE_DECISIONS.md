# Architecture decision register

Twenty-three decisions behind the corrected candidate, released as v2.0.0 (see [SYSTEM_DESIGN.md](SYSTEM_DESIGN.md) for the system, [TECHNICAL_INTERVIEW_GUIDE.md](TECHNICAL_INTERVIEW_GUIDE.md) for the study guide, and [evidence/FINAL_CLAIMS.md](evidence/FINAL_CLAIMS.md) for every number with its source).

## How to read an entry

Every entry answers the same ten questions, in this order: **Requirement** (what had to be true), **Alternatives**, **Selected** (what is implemented), **Mechanism** (the algorithm), **Motivation** (why this and not the others), **Operating conditions**, **Cost** (computation and operation), **Failure modes**, **Justification** (the class of evidence, then the evidence), and **An alternative is preferable when**. Open limits close each entry.

**Classes of justification.** Each entry names the classes it rests on. They are not interchangeable, and a decision does not need a favourable live experiment to be sound.

| Class | Meaning |
|---|---|
| **Current-candidate comparative** | A measured comparison on this system, with the alternative as the other arm. |
| **Historical comparative** | A measured comparison on an earlier version or another data set (v1.x, a seven-table sample, private development history). Design history only; never transferred to this candidate. |
| **Deterministic** | Correctness or safety shown by code and tests: an invariant, not a rate. |
| **Algorithmic** | Complexity, resource use or a measured scaling curve of the mechanism itself. |
| **Requirement** | A hard product constraint (a window size, a database, an owner rule). The decision follows from it. |
| **Hypothesis / default** | An engineering judgement or a chosen setting with no comparison behind it. Said plainly. |

**Version labels.** Three versions appear. **7249200** is the frozen candidate that was independently evaluated (297 live requests, plus offline suites). **Corrected candidate** (runtime commit `8c01879`, pack `15a41e58…`; the build released as v2.0.0) is 7249200 plus the bounded release corrections (identity in [release/PUBLICATION_PREPARATION.md](release/PUBLICATION_PREPARATION.md)); it was checked on development material and by tests, and then **independently confirmed in a separate campaign** (134 live requests on 36 new cases; `I-CONF-*` rows), whose results are cited per decision as *confirmation*. **v1.x** is the earlier, different system. A measurement of one version is never carried to another: where a decision changed, both are stated.

**Supplementary study.** After the release a further independent study (E11 to E16, 274 live requests on 100 new cases, frozen evaluator commit `788524a`; design, results and limits in [supplementary/SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md](supplementary/SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md)) compared the typed layers, retrieval rankers, graph services, workload-level reuse and conversational orchestration with simpler alternatives. It changed no code and no decision; it adds a *Supplementary study* line to the entries it bears on (`I-SUP-*` rows), never pooled with the two campaigns or with development observations, with four to forty cases per slice and one strong model, so "not distinguishable" means *at this resolution*.

**Independent evidence** is cited as `I-*` rows of the matrix (`I-CONF-*` for the corrected candidate; the two campaigns are never pooled). Those aggregates were produced by a separate reviewer with its own held-out cases and are transcribed, not recomputed, here.

**Contents**
1. [Retrieval-first versus full-schema context](#adr-01)
2. [BM25 versus BM25F and dense retrieval](#adr-02)
3. [Explicit PK/FK grounding versus schema-only retrieval](#adr-03)
4. [Single-shot versus progressive retrieval](#adr-04)
5. [Compact institutional knowledge versus raw historical Q&A](#adr-05)
6. [Deterministic versus LLM-assisted knowledge construction](#adr-06)
7. [Experience-reference retrieval versus schema-only reasoning](#adr-07)
8. [Reference selection: floors, margin and query terms](#adr-08)
9. [Reference context budget](#adr-09)
10. [Graph-validated schema expansion](#adr-10)
11. [Structured consultation versus conversational RAG](#adr-11)
12. [Typed orchestration versus unrestricted ReAct](#adr-12)
13. [Versioned workspace versus conversation history](#adr-13)
14. [Application-built versus model-generated profiling](#adr-14)
15. [Trusted executable reuse versus fresh SQL generation](#adr-15)
16. [Literal template matching versus permissive semantic matching](#adr-16)
17. [Independent institutional admission versus user-driven caching](#adr-17)
18. [Independent oracle versus SQL execution success](#adr-18)
19. [Perturbed-data and parameter-variant verification](#adr-19)
20. [Governed execution and per-property verification](#adr-20)
21. [Processing deadlines and bounded reasoning](#adr-21)
22. [Output contract of an agreed specification](#adr-22)
23. [Scope-aware source-column resolution](#adr-23)

---

<a id="adr-01"></a>
## ADR-01 Retrieval-first versus full-schema context
- **Requirement.** Every model request must carry the tables and keys it needs and fit a 16,384-token window with room for a 3,000-token reply, over a 100-table, 950-column catalogue.
- **Alternatives.** (a) The full authorised catalogue in every request (the v1.x default, chosen when the target was a seven-table sample). (b) Retrieval-first context under a token budget. (c) The full catalogue as a controlled fallback when retrieval is insufficient and it fits.
- **Selected.** (b), with (c) allowed only when the whole catalogue fits the budget; every fallback is recorded. With 100 tables it never fits, so it never happens.
- **Mechanism.** `ContextService.retrieve` ranks tables by BM25 (ADR-02), selects up to 5 anchors, adds bridge tables only on shortest declared-key paths between anchors, adds a one-hop neighbour only when an unresolved question term names it, renders columns and join evidence, and enforces a 4,000-token budget with a fixed drop order: discovered values, fan-out notes, columns of non-anchor tables, neighbour and expansion tables (latest first), columns of anchors and bridges, join evidence, the weakest anchor. A table the conversation needs is **pinned** and is never dropped (corrected candidate: a required table already present only as a neighbour is pinned in place before another required table is included).
- **Motivation.** The full catalogue in the context format is 26,660 tokens against a 13,384-token input limit. It cannot be sent; retrieval is not an optimisation here, it is the only way to make a request.
- **Operating conditions.** Catalogues larger than the window. This one already exceeds it.
- **Cost.** One BM25 pass and a bounded graph search per retrieval: median 11 ms, P95 42 ms on this catalogue (I-E1). With metadata-only catalogues of 100 to 5,000 tables, median latency rises from 6.2 ms to 218.9 ms while the request stays near 2.5K tokens (I-E7). Context rendering is the dominant term.
- **Failure modes.** A table whose documentation shares no vocabulary with the request is not retrieved. On first messages of 350 development scenarios all required tables were found 41% of the time (the share of required tables found was about 74%). In the independent run, two of four non-executed cases of the 20-question set were retrieval-insufficiency stops (I-E2). Before the correction, a required table retrieved only as a neighbour could be dropped by the budget when another required table was included, and the turn then refused ("the context budget could not hold every table this needs"): 8 of 350 development scenarios; now 0 of 350, at the price of 7 packs (of 350) exceeding the nominal 4,000-token pack budget, at most 4,450 tokens, still far inside the 13,384-token hard limit.
- **Justification.** *Requirement* (window arithmetic) and *Algorithmic* (I-E7 scaling) carry it. *Deterministic* for the pinning and the drop order (tests). The retrieval miss rate is *current-candidate* evidence of a limit, not of a benefit.
- **Supplementary study (v2.0.0).** The shipped pipeline's context packs on 88 held-out requests held a mean 2,846 tokens [I-SUP-E12b], against the full catalogue of this database that does not fit the window (above). Unchanged: a requirement.
- **An alternative is preferable when** the catalogue plus a reply fits the window with room to spare (a catalogue of roughly ten tables: the v1.x case), or a larger-window model is served. Full-schema context then removes retrieval misses entirely and is simpler.
- **Open limits.** No head-to-head with the full catalogue is possible on this database. A larger window changes the trade-off and is untested.

<a id="adr-02"></a>
## ADR-02 BM25 versus BM25F and dense retrieval
- **Requirement.** Rank tables and columns for a consumer-credit objective without a model call, deterministically, without a new service.
- **Alternatives.** (a) Hybrid dense plus BM25 with rank fusion and a reranker (the private v0.3.0 default, with an embedding service and a vector store). (b) Field-aware BM25F with consumer-credit aliases. (c) Plain BM25 over table and column text.
- **Selected.** (c) by default; (b) selectable (`ContextPolicy.ranker`); (a) not ported.
- **Mechanism.** `SchemaIndex` builds one BM25 document per table (name, introduction, column names and descriptions, stored values) and one per column, with stemmed terms, k1 = 1.2, b = 0.75 and the usual `log(1 + (N - df + 0.5) / (df + 0.5))` idf. A query scores every table; the top-k become anchors. BM25F weights fields separately and expands aliases.
- **Motivation.** On this catalogue BM25F was not better, and BM25 needs nothing outside the process.
- **Operating conditions.** A documented catalogue of descriptive names, where query words and documentation words overlap.
- **Cost.** Indexing is linear in catalogue text and runs at start-up; a query is linear in query terms times postings. Measured: 11.2 ms median, 42.4 ms P95 (BM25) against 13.5 and 48.4 ms (BM25F) on 350 development scenarios (I-E1).
- **Failure modes.** Lexical matching misses paraphrases and domain synonyms ("provenance" against "lineage").
- **Justification.** *Current-candidate comparative.* Independent, fixed-ranker run: complete-context recall 0.4257 (BM25) against 0.4200 (BM25F) on 350 development scenarios; on 1,000 name-masked Dataset A questions 0.625 against 0.574 (+5.1 points), with 2,445 against 2,784 tokens (I-E1, I-E1M). Our own run: 93.8% against 90.1% table recall on 4,911 masked single-table questions (R-02). *Historical comparative:* BM25F's private-development gains were measured on catalogues padded with invented distractor tables, a condition absent here (H-06). **No dense or hybrid comparison was part of the two independent campaigns; the supplementary study measured one (below).**
- **Supplementary study (v2.0.0).** On 88 held-out first messages, with the live embedder and settings frozen on development material (no re-selection, no generative call), complete required-table coverage of the final pack was **0.761** for BM25, **0.943** with the graph (the shipped pipeline; 16:0 discordant, p = 3.1e-5), **0.955** for hybrid with the graph (against the shipped pipeline 1:0, p = 1.0, at +448 tokens or +15.7%) and 0.966 for BM25F with the graph (3:1, p = 0.63). Without the graph hybrid beats BM25 (9:0, p = 0.0039), so graph assistance and a hybrid ranker each raise coverage over BM25 alone, and adding the hybrid ranker on top of the graph is not distinguishable; which tables each recovered was not recorded, so their overlap is unknown [I-SUP-E12a, I-SUP-E12b]. On exposed development material with a local encoder (not held-out) dense and hybrid help implicit wording, and on questions stripped of relationship evidence the graph is the only lever [I-SUP-E12c]. Class: current-candidate comparative for the held-out run (paired, no generative call; retrieval coverage of the pack, not downstream correctness); the others are development observations.
- **An alternative is preferable when** the vocabulary gap is large (users describe tables in words the documentation never uses), the catalogue grows into thousands of loosely documented tables, or an embedding service already exists. Then hybrid retrieval, evaluated on that catalogue, is the first thing to try.
- **Open limits.** Dense and hybrid retrieval were measured once: 88 held-out requests, 67 of them explicit wording, one embedding model on a shared GPU, one frozen setting. Without graph assistance, or on mostly implicit wording, the comparison is still open.

<a id="adr-03"></a>
## ADR-03 Explicit PK/FK grounding versus schema-only retrieval
- **Requirement.** Joins must follow real relationships. A feasibility claim must reflect whether the tables connect. A measure aggregated across a one-to-many join must be flagged.
- **Alternatives.** (a) Give the model the retrieved tables and let it infer joins from column names. (b) A runtime graph of declared PK/FK only, used for bridge tables, join paths, connectivity, fan-out notes and the static checks.
- **Selected.** (b).
- **Mechanism.** `RelationalGraph` is a directed multigraph with one edge per declared foreign key (140 here), keeping the constraint name so parallel keys stay distinct. Cardinality comes from constraints only (a foreign key whose columns contain the child's primary or unique key is one-to-one, otherwise many-to-one). `paths` is a breadth-first search over simple paths bounded by 5 hops, at most 4 paths, ranked by length, then fewer to-many hops, then constraint names. `connect` joins the anchors greedily: nearest unconnected anchor first, shortest path from the connected set (a Steiner-style heuristic). A hop from parent to child that is not one-to-one is a fan-out risk, and a note is produced.
- **Motivation.** A similar column name is not a relationship. Undeclared joins are a defect class a deterministic check can stop before approval.
- **Operating conditions.** A database with declared constraints. Here: 140 foreign keys, 100 tables, 10 schemas.
- **Cost.** Building the graph is linear in the number of foreign keys. A path search is bounded by `max_hops` and `limit`; the worst case is exponential in hops, in practice small because the catalogue's degree is low. Graph services run inside the retrieval budget measured above.
- **Failure modes.** A relationship present in the data but not in the constraints is invisible. Parallel foreign keys between two tables are ambiguous: reported as an advisory, and `relationship_validity` stays unestablished until the analyst chooses.
- **Justification.** *Deterministic* (path, bridge, fan-out and check tests; 140 of 140 foreign keys exact). *Current-candidate comparative*, and it is a tie: with the PK/FK `JOINS`/`PATHS` text block stripped and inline foreign-key hints kept, 11/18 against 11/18, no discordant pair, while the block costs 37.4% more prompt tokens and 19.8% more time (I-E5). The two fan-out traps of the 20-question set were solved by the structured workflow, not by the block (I-E2). A parallel-key advisory was emitted live (I-E3).
- **Confirmation (corrected candidate).** A strict diagnostic on 6 relationship-critical cases solved 1 of 6 in every variant: no foreign-key text (8,928 prompt tokens, run on the corrected build), the block removed (9,439) and the full pack (12,795; the last two reused from the first campaign, context verified identical): the text saved 30% of tokens; accuracy was 1 of 6 in every variant, not distinguishable at n = 6 [I-CONF-D1]. It measures prompt text, not the graph, which still powers path validation, parallel-key advisories, expansion gating and the static checks.
- **Supplementary study (v2.0.0).** *Discovery* (60 held-out requests, no model): complete required tables **46/60 without the graph, 49/60 with neighbours only, 58/60 with the published retrieval**: 14 required tables recovered, 1 lost, 12 cases made complete, at +952 mean context tokens, with an irrelevant share of 0.89 and 0 leaks under a restricted scope [I-SUP-E13a]; the pipeline gain on 88 requests is significant (16:0, p = 3.1e-5) [I-SUP-E12b]; these are retrieval-coverage results, not downstream correctness. *Validation*: 10/10 structural probes caught as blocking defects, **0 of 59 valid statements blocked** (6 carried a nonblocking advisory), 74 of 75 semantic mutants not blocked (the checker is structural, not semantic) [I-SUP-E13b]; on 64 live statements no variant found a blocking defect and the relationship checks raised 14 `fanout_risk` and 2 `parallel_fk` nonblocking advisories that schema checks cannot raise, whose precision was not adjudicated [I-SUP-E13c]; 8 live cases, downstream correctness not distinguishable [I-SUP-E13d]. Class: current-candidate comparative (discovery), deterministic (validation).
- **An alternative is preferable when** the block's tokens matter more than its redundancy (a compact edge list or no block when inline hints remain), or the schema has no declared constraints (then the graph is empty and a learned or documented relationship source is needed).
- **Open limits.** The `fanout_risk` advisory annotates valid statements: 5 of 60 development gold statements and 9 of 19 direct parent-to-child joins that share a grandparent (development controls), and 4 of 59 held-out valid statements; its precision on live proposals was not adjudicated. The verbose block is retained for now; its removal without inline hints was tested only once, on 6 cases in the confirmation campaign (1 of 6 in every variant, varying prompt text only [I-CONF-D1]); the first campaign's 18-pair ablation kept the inline hints. A different block format was deliberately not designed in this release.

<a id="adr-04"></a>
## ADR-04 Single-shot versus progressive retrieval
- **Requirement.** First messages rarely name their tables; the context must be able to improve across steps and turns, within a bounded cost.
- **Alternatives.** (a) One retrieval per request. (b) An agent loop that searches until the model is satisfied. (c) A bounded deterministic loop (the objective split into clauses, hint tables, declared-key expansion). (d) Single-shot retrieval plus an explicit, model-directed `retrieve` action and declared-key expansion.
- **Selected.** (d) in the corrected candidate. The deterministic clause loop of (c) is off by default (`RetrievalBudget.clause_decomposition=False`) and remains available as an explicit opt-in.
- **Mechanism.** `ProgressiveRetriever.gather` retrieves once; if the pack is insufficient it retrieves the model's own `retrieve.queries` (and, only on opt-in, the objective's clauses), merges the anchors, then expands along declared foreign keys for the reported insufficiency, within 6 provider calls and a token budget, stopping with a recorded reason. Specification tables are pinned.
- **Motivation.** The clause loop was a design choice made before it could be measured. It was then measured, and it lowered recall.
- **Operating conditions.** Vague objectives, a slow shared model.
- **Cost.** The clause loop made 3.7 retrieval calls on average and multiplied tail latency (P95 192 ms against 47 ms single-shot); without it the default costs 1.65 calls and 60 ms P95.
- **Failure modes.** The model answers or asks instead of retrieving (it chose to retrieve in 1 of 22 live scenarios, R-06). The insufficiency flag is weak (precision 55.6%, recall 52.9%).
- **Justification.** *Current-candidate comparative*, twice. Independent, fixed ranker, 350 development scenarios: complete-context recall 0.4257 single-shot, 0.3714 with the clause loop; P95 42 to 177 ms, 4.2 times slower (I-E1). Our own run on the same scenarios: 0.4114 single, 0.3029 with the clause loop, 0.4143 with the corrected default (receipt `progressive_retrieval_bm25`). The two harnesses differ in definition; the direction agrees. *Deterministic* for the unchanged paths (explicit queries, pinned tables, expansion, budgets), checked by tests.
- **Confirmation.** The corrected default (clause loop off, required tables pinned) was confirmed active, and the previously refused context-budget case now executes; 0 of 134 live requests overflowed the request limit [I-CONF-D2, I-CONF-R01]. The confirmation did not repeat the retrieval-recall comparison on a separate workload.
- **Supplementary study (v2.0.0).** The shipped pipeline (clause loop off) reached 0.943 pipeline-complete coverage on 88 held-out first messages [I-SUP-E12a]. Informational: no clause-loop comparison was repeated.
- **An alternative is preferable when** a multi-hop exploration really is needed and the budget allows it (an agent loop with a stronger model), or when objectives are consistently long and clause-structured: the opt-in remains for that comparison.
- **Open limits.** The corrected default is validated on development material and tests only.

<a id="adr-05"></a>
## ADR-05 Compact institutional knowledge versus raw historical Q&A
- **Requirement.** Reuse what an institution knows about approaching problems without making the prompt a store of past answers.
- **Alternatives.** (a) Index all 10,490 construction cases as question-answer examples. (b) Distil a small set of patterns, verified templates, recipes and playbooks.
- **Selected.** (b): 192 entries (86 patterns, 66 templates, 28 recipes, 12 playbooks).
- **Mechanism.** Structural analysis groups 10,000 statements into 197 abstract signatures (9,699 concrete, 10,000 exact); patterns keep up to three representatives chosen to add a business domain; recipes and playbooks are distilled from construction scenarios by a recurrence filter and catalogue checks.
- **Motivation.** Raw cases repeat one shape hundreds of times (a pattern holds up to 654 statements) and carry scenario-specific answers. Distilled entries are small, grounded and auditable.
- **Operating conditions.** A corpus with strong regularity.
- **Cost.** Offline build about 45 s against 0.24 s to index raw cases; load 118 ms; 676 KB against 7.22 MB.
- **Failure modes.** A pattern merges shapes that differ in meaning or splits one into near-duplicates; compression drops rare detail.
- **Justification.** *Current-candidate comparative*, independent: 54.6 times fewer entries, 10.7 times smaller, about twice as fast (6.5 against 12.8 ms median), 46 against 28 families in the top results, 4.8 against 8.2 noisy tables, over 80 queries (I-E6A). *Usefulness is not shown* (ADR-07). 22 of 86 patterns have a verified template.
- **Confirmation.** On 6 new cases the compact pack used 9 calls and 35,747 prompt tokens against 10 and 37,443 for a raw Q&A index, with no off-domain noise against injected noise; downstream SQL match was 0/2 in both [I-CONF-B2].
- **An alternative is preferable when** the corpus is small, irregular or fresh (distillation would invent regularity), or wording similarity to a past answer is exactly what is wanted and an approved, human-curated example set exists.
- **Open limits.** Compression is not quality. 75 of 10,000 statements equal a template up to literals (corpus membership, not a hit rate).

<a id="adr-06"></a>
## ADR-06 Deterministic versus LLM-assisted knowledge construction
- **Requirement.** Construction must not invent tables, relationships or claims, and must be reproducible.
- **Alternatives.** (a) A model summarises clusters into recipes and templates. (b) Deterministic assembly from structured fields, a recurrence filter and catalogue checks.
- **Selected.** (b): 0 model calls.
- **Mechanism.** sqlglot parse trees give signatures and features; scenario metadata gives recipes; every table, column and relationship is checked against the catalogue; the pack is serialised with sorted keys and carries a manifest hash and a digest per entry.
- **Motivation.** A generated claim cannot be audited against the catalogue the way an assembled one can, and a model makes the build non-reproducible.
- **Operating conditions.** Structured scenario metadata exists (Datasets B and C carry structured fields).
- **Cost.** About 45 s per build on one CPU; no GPU.
- **Failure modes.** A recurring but wrong statement in the source scenarios is kept. Playbook prose is plain, with some raw field names.
- **Justification.** *Deterministic*: two consecutive builds of the corrected pack are byte-identical (pack `15a41e58…`); the 7249200 pack (`3ca039c9…`) is likewise reproducible. *Hypothesis* that model-assisted distillation would not read better in a way that matters.
- **An alternative is preferable when** the source material is unstructured text that no rule can assemble; then a model pass is needed, with the same catalogue check as a gate.
- **Open limits.** The question generator that produced the original data set was not recovered (see the data section of the system design).

<a id="adr-07"></a>
## ADR-07 Experience-reference retrieval versus schema-only reasoning
- **Requirement.** Help the model approach familiar problems: which tables a topic usually needs, approaches, risks, what not to claim.
- **Alternatives.** (a) Schema RAG and the graph only. (b) Schema RAG plus experience references and graph-validated expansion.
- **Selected.** (b) as an **opt-in** feature in the corrected candidate (`KnowledgeConfig.references=False` by default; 7249200 had it on). Executable reuse (ADR-15) is independent and stays on.
- **Mechanism.** BM25 over the pack's references (title, concepts, description, applicability, evidence tables, family), a selection policy (ADR-08), grounding against the current catalogue and scope, compact rendering within a 900-token budget, and expansion candidates validated against the graph (ADR-10).
- **Motivation.** Engineering hypothesis: a relevant recipe supplies tables and risks the first message does not mention.
- **Operating conditions.** The relevant recipe exists in the pack and the request is worded near it.
- **Cost.** About 0.1 to 1 ms of retrieval; up to 900 prompt tokens; the independent run saw +5.5% prompt tokens and -13.3% completion tokens over 24 pairs (I-E6B).
- **Failure modes.** A neighbouring topic's recipe displaces relevant context (2 of 8 held-out runs); an irrelevant playbook is matched through generic words (5 of 6 off-domain requests before the correction).
- **Justification.** *Current-candidate comparative*, and it does not support an automatic default. Own development run on four held-out topics: all required tables found in 4/8 runs in both arms; required tables 25/30 against 24/30 at the last decision of each turn and 23/30 against 24/30 at the first (F-L01, F-L02). Independent run over 24 matched pairs: 3 of 8 covered-topic recipes injected (5 withheld by the margin), 0 of 4 recipes for novel combinations, 6 of 6 patterns for pattern requests, 0 of 6 recipe leaks on uncovered topics but **5 of 6 irrelevant playbooks**; calls 29 against 29; 3 of 24 turns changed action; **downstream improvement not established** (I-E6B).
- **Confirmation (corrected candidate).** On 12 new cases (reuse off) the corrected policy removed the off-domain leaks (0 of 2 live, 0 of 5 offline) and retrieved the relevant recipe in 5 of 6 (one wrong neighbour), at **+17.1% prompt tokens and +11.8% completion tokens, with downstream SQL match 0/2 in both arms**. The evaluator concluded that references stay opt-in [I-CONF-B1]. This is the confirmation of the decision, not of a benefit.
- **An alternative is preferable when** the pack is large and well matched to the workload and the requests resemble past work; then references are cheap and plausibly useful. Not before an independent comparison shows it on that workload.
- **Open limits.** In-coverage benefit is unmeasured on the corrected selection. It is switchable so that the independent comparison of enabled and disabled can be run without changing code.

<a id="adr-08"></a>
## ADR-08 Reference selection: floors, margin and query terms
- **Requirement.** Offer a reference only when it is about the request; otherwise stay silent.
- **Alternatives.** (a) Top-k above a low floor. (b) One recipe, a floor, a margin over the next recipe (7249200: floors 18 / 4 / 12 for recipes / playbooks / patterns, margin 1.4). (c) The same with function words dropped from the query of recipes and playbooks, and higher floors for playbooks (10) and patterns (18): `release_correction_v1`.
- **Selected.** (c), as an explicit `ReferencePolicy`; (b) is kept as `FROZEN_7249200` so the independent result can be reproduced.
- **Mechanism.** `search_references` runs BM25 per kind with the query terms the policy ignores for that kind removed; `choose` keeps hits at or above their kind's floor, requires a recipe to beat the next recipe by the margin, and takes at most one per kind.
- **Motivation.** In a 192-entry repository a few generic words ("across", "analyze", "predict") are rare enough to carry a playbook over a floor of 4: independent finding E6B-SW. Function words were helping patterns (question forms such as "What is the average ...") and hurt only the others, so the filter is per kind.
- **Operating conditions.** Overlapping topic vocabularies (applications and underwriting; mortgages and collateral).
- **Cost.** Negligible (0.2 ms P95); a higher floor means more abstention (32% for playbooks), which is the cheap error.
- **Failure modes.** Two strongly overlapping topics give a confident wrong winner (about 9% of uncovered-topic messages still receive a neighbouring recipe in our harness); recipe coverage is far lower on wording unlike the construction scenarios.
- **Justification.** *Current-candidate comparative*, on exposed development material with independent labels, in-sample caveat stated (receipts `reference_selection*`; full metric table in [evidence/REFERENCE_SELECTION.md](evidence/REFERENCE_SELECTION.md)). Playbook precision on held-out topics 0.687 to 0.910 (coverage 0.682 to 0.616); off-domain requests receiving a playbook 12 of 12 to 0 of 12; pattern precision 0.951 to 0.969 (coverage 0.944 to 0.892); recipe paraphrases 11/20 to 12/20 offered with 1 wrong-topic offer removed. Floor and margin were swept jointly (five floors by five margins, with and without the filter): none beats 18 and 1.4 without a disproportionate rise in uncovered-topic offers; floor 22, which the independent report suggested, cuts paraphrase coverage to 5/20. The independent offline sweep (n = 140) measured 83.6% own and 36.4% false offers at 18 and 1.4, and 74.3% and 17.9% at 22; the harnesses differ. *Hypothesis* where the evidence is in-sample: the numbers are development estimates and the policy was fixed before the independent confirmation cases and is not to be tuned on them.
- **Confirmation.** The policy was fixed before the 36 confirmation cases and not tuned on them: off-domain leaks 5 of 6 (first candidate) to 0 of 2 live; 5 of 6 relevant recipes on independently written cases (against 3 of 8 for the first candidate on its cases: different populations, not pooled); one of three offline covered paraphrases returned nothing, the cost of the tighter floor [I-CONF-B1].
- **An alternative is preferable when** wording drifts from the construction vocabulary (then a semantic matcher may be needed, with its cost) or a topic is common enough to justify a hand-written trigger.
- **Open limits.** Coverage on independently worded requests is low (3 of 8 independently, 12 of 20 on our paraphrases).

<a id="adr-09"></a>
## ADR-09 Reference context budget
- **Requirement.** References must not crowd out schema context.
- **Alternatives.** Unbounded references; a fixed token budget per turn.
- **Selected.** 900 tokens, at most one entry per kind, against a 4,000-token schema budget.
- **Mechanism.** Each selected entry is rendered compactly with only grounded tables named; an entry that would exceed the remaining budget is dropped whole and recorded.
- **Motivation.** Default.
- **Operating conditions.** Rendered sizes: recipes 221 to 509 tokens (median 418), playbooks 146 to 264 (median 252), patterns 40 to 234 (median 122): a median recipe, playbook and pattern come to about 790.
- **Cost.** At most 900 prompt tokens per turn when enabled.
- **Failure modes.** A useful entry dropped for budget.
- **Justification.** *Hypothesis / default*; no budget sweep was run. Reference tokens consumed per offer are reported with the selection evidence.
- **An alternative is preferable when** a larger window is served or references prove valuable enough to displace schema detail.
- **Open limits.** Untuned.

<a id="adr-10"></a>
## ADR-10 Graph-validated schema expansion
- **Requirement.** A recipe may suggest tables but must never become a source of fabricated or unauthorised relationships.
- **Alternatives.** (a) Add every table a recipe names. (b) Add only tables that exist for the principal, have a permitted relied-on column, and connect to the selected anchors through declared keys.
- **Selected.** (b). Accepted and rejected candidates are recorded with reasons. It runs only when references are on.
- **Mechanism.** `KnowledgeService.expansion` grounds each recipe's tables against the scope, then asks the graph to connect them to the anchors; accepted tables are passed to the retriever as hint tables.
- **Motivation.** Experience is not authority for the database.
- **Operating conditions.** Any principal scope, including restricted ones.
- **Cost.** One graph connection per candidate; at most one extra retrieval.
- **Failure modes.** Topical displacement that validation cannot catch because the tables exist and connect: live, an accepted expansion displaced a required table from the first decision's context (F-L03).
- **Justification.** *Deterministic* (a restricted principal receives neither the tables nor their names; tests).
- **Supplementary study (v2.0.0).** Measured on 60 held-out requests: **89% of the tables the graph step added were not required**, while it recovered 14 required tables and lost 1: the cost of recovery is +952 mean tokens, and displacement was rare here [I-SUP-E13a]. Class: current-candidate comparative.
- **An alternative is preferable when** relevance can be tested as well as existence, for example with a calibrated relevance score per candidate.
- **Open limits.** There is still no per-candidate relevance test on expansions; the irrelevant share is now measured (0.89 on 60 held-out requests), as a cost and not a defect, and displacement was 1 required table lost against 14 recovered.

<a id="adr-11"></a>
## ADR-11 Structured consultation versus conversational RAG
- **Requirement.** Help an analyst through an objective, not only answer questions; keep requirements, evidence and approvals coherent across turns.
- **Alternatives.** (a) A chat model with retrieved context and free-form answers (the independent baseline `B1-CHAT`). (b) A consultation with a specification, computed feasibility, profiling, versioned state and governed delivery.
- **Selected.** (b).
- **Mechanism.** One typed decision per step (ADR-12) over a versioned workspace (ADR-13), with deterministic `spec.assess` for feasibility.
- **Motivation.** A dataset hides decisions (grain, population, windows, target) that must be stated, checked and changeable. Free text cannot be invalidated when a requirement changes.
- **Operating conditions.** Modelling objectives that take several turns.
- **Cost.** More model calls and tokens: 2.1 times the calls and 4.0 times the prompt tokens on the 20-question set; 1.95 times the completion tokens on exploratory requests; the corrected candidate adds a few tokens for the output contract.
- **Failure modes.** The model chooses the wrong action (asks when it should retrieve; repeated asks).
- **Justification.** *Current-candidate comparative*, mixed and stated as such (I-E2, I-E3, I-E4). On 20 independent SQL requests, correct deliveries 13/20 against 13/20 (McNemar p = 1.0) and **wrong publications 3 against 7**, with both fan-out traps solved only by the structured arm, at 2.1 times the calls. On 10 partially specified requests the structured arm forced SQL on **0 of 5** non-SQL cases against 3 of 5, but matched the reference SQL on **1 of 5** against 3 of 5: its misses were extra or omitted columns (ADR-22) and a deliberate parallel-key advisory. On 10 exploratory requests a blinded rubric scored 24.4 against 23.3 out of 32 (difference +1.1, bootstrap CI -1.2 to +4.7: uncertain), and without one outlier the arms tied (24.2 against 24.8).
- **Confirmation (corrected candidate).** On 16 new SQL requests the structured system again tied direct SQL on strict match (11/16 against 11/16) with fewer wrong publications (3 against 5), at 1.9 times the calls and 3.1 times the prompt tokens; on 8 multi-turn cases it matched the SQL-eligible reference 3/4 against 2/4, forced SQL on 0/4 against 1/4 and revised correctly 2/2 [I-CONF-C1, I-CONF-C2]. The two campaigns are not pooled; the shape is the same.
- **Supplementary study (v2.0.0).** On the 20 held-out requests that call for no dataset query, a conversation equipped with one governed SQL statement per turn and one-table governed profiling, and **no repair loop**, had **0** dataset statements and ran governed profiling on **19**; the typed consultation had **0** and profiled on **2** (24 against 2 over all 30 consultation cases), at about 2.5 times the wall time on the exploratory requests. On 10 answerable partial requests 5 against 4 were computationally correct (1:2 discordant, p = 1.0), at 1.1 more calls per case for the typed layer. A conversation without tools profiled on 0 of 4 [I-SUP-E15a, I-SUP-E15b]. **The typed layer's advantage over a tool-equipped conversation is not shown on these 30 cases**; the replies were not quality-graded (the harness did not keep their text), so behaviour, not appropriateness, was measured. What remains of its justification is versioned state (ADR-13) and bounded, auditable turns. Class: current-candidate comparative (behavioural).
- **An alternative is preferable when** requests are single-turn questions with a clear answer; a chat model with retrieved context is then cheaper and, on the evidence, no less correct.
- **Open limits.** The benefit is in safety (fewer wrong publications, no forced SQL), not in accuracy. It was not established for exploratory quality, and against a conversation that has the governed tools the safety advantage is not shown either (supplementary study).

<a id="adr-12"></a>
## ADR-12 Typed orchestration versus unrestricted ReAct
- **Requirement.** Bounded cost, checkable steps, no model-chosen side effects.
- **Alternatives.** (a) A ReAct-style agent with tools chosen freely. (b) One typed decision per step from a closed set, carried out by code.
- **Selected.** (b): nine actions (reply, ask, retrieve, recommend, specify, extract, lookup, guide, profile), strict JSON schema, at most 3 decisions and 4 model calls per turn.
- **Mechanism.** The model returns an object validated against `DECIDE_SCHEMA`; the controller maps the action to a deterministic handler. No action runs SQL; execution is a separate approval-bound path.
- **Motivation.** Code can check each action before acting, the worst-case cost per turn is known, and a malformed or hostile model output cannot trigger a side effect.
- **Operating conditions.** A slow, shared model (about 8 tokens per second per stream).
- **Cost.** Less autonomy: multi-step investigations take more turns.
- **Failure modes.** A needed action is missing from the closed set; the model mis-classifies a request (hesitation on two of the 20 independent questions despite sufficient context).
- **Justification.** *Deterministic* (every action path is tested) and *Algorithmic* (bounded calls). Live reliability: 297 of 297 independent requests returned valid, schema-conforming output with no timeout (I-E10). *Historical comparative* only for ReAct: a private comparison exists in development history and is not re-verified. **No comparison with an agent baseline on this candidate.**
- **Supplementary study (v2.0.0).** The closest measured comparison is direct validated SQL, not an agent. On 40 fully specified extraction requests (all attempts counted) the correctness tiers were: strict 6/40 against 2/40 (0:4, p = 0.125); relaxed computational **32/40 each** (equal observed counts, discordant 2:2, p = 1.0: **not distinguishable**, and not evidence of equivalence); computational counting `CORR-01` as a failure 32/40 against 27/40 (not tested); the typed path used 2.26 times the prompt tokens and 2.7 times the wall time, was wrong less often when it delivered (3/35 against 8/40) and delivered less often (5 non-deliveries). A deterministic replay of the 40 statements found no blocking defect in any of them [I-SUP-E11a, I-SUP-E11b]. The typed layer's value on single-shot extraction is not shown; a future build could route such requests to the simpler path (a separate, qualified build, not made here). Class: current-candidate comparative; bounded turns stay justified as *Algorithmic* and *Requirement*.
- **An alternative is preferable when** the task is open-ended exploration with cheap, read-only tools and a fast model, where an agent's flexibility is worth its unbounded cost.
- **Open limits.** Still unmeasured against an agent baseline; measured against direct validated SQL on extraction only (not on the relationship-critical or recurring categories).

<a id="adr-13"></a>
## ADR-13 Versioned workspace versus conversation history alone
- **Requirement.** When a requirement changes, nothing built on the old one may be approved, exported or used.
- **Alternatives.** (a) The transcript as state. (b) A versioned workspace with artifacts and dependency-aware invalidation.
- **Selected.** (b): objective, specification, evidence, feasibility, assumptions, references, SQL, dataset, validation, guidance.
- **Mechanism.** Every artifact records the specification version it depends on; a new specification version sets dependants aside; an approval binds the specification digest.
- **Motivation.** A transcript cannot mark an approval invalid.
- **Operating conditions.** Revisions mid-consultation.
- **Cost.** State to manage; persisted only when a state directory is given.
- **Failure modes.** A change the model does not express as a new specification is not detected as one. State is process-local: there is no durable multi-process store.
- **Justification.** *Deterministic*, and observed live twice on the independent cases (a revision invalidated version 1 in both).
- **Confirmation.** Both revision cases of the multi-turn confirmation invalidated version 1 and matched the revised result [I-CONF-C2].
- **Supplementary study (v2.0.0).** On four live revision cases the history-only state (the same outer boundary) presented **stale artifacts as current in 2** and the versioned state in **0**; the deterministic replay gives 3 against 0 (the statement, the dataset and the validation); **nothing stale executed in either arm** [I-SUP-E15c]. Class: deterministic, with a four-case live signal; the strongest justification for the typed state.
- **An alternative is preferable when** a deployment runs several processes: a durable session store (a database or a key-value service) becomes necessary; the design is unchanged.
- **Open limits.** The live evidence is four cases. No durable store; approvals are never persisted across a restart by design.

<a id="adr-14"></a>
## ADR-14 Application-built versus model-generated profiling
- **Requirement.** Establish data availability (rows, date coverage, missingness) before claiming feasibility.
- **Alternatives.** (a) The model writes profiling SQL. (b) The model names a table and columns; code builds the statement from the catalogue.
- **Selected.** (b).
- **Mechanism.** `_profile` builds one `SELECT COUNT(*), MIN/MAX/COUNT(date), COUNT(*)-COUNT(col), COUNT(DISTINCT col)` statement from catalogue-validated names, then runs the usual static checks and approval.
- **Motivation.** Profiling is a fixed computation; building it deterministically removes a class of model SQL errors.
- **Operating conditions.** One table per request, up to 6 columns.
- **Cost.** One governed query per profile.
- **Failure modes.** The model profiles a table that does not settle the question. Cross-table coverage and history per entity are not profiled.
- **Justification.** *Deterministic* (tests) with one live run: proposed, built without a model SQL call, approved and run, reply separating established from not established (F-L09).
- **Confirmation.** On two degenerate-data traps the structured system ran a governed, approved profile in 2 of 2; the chat baseline in 0 of 2 [I-CONF-C2].
- **An alternative is preferable when** profiling needs multi-table or entity-level logic that a fixed template cannot express.
- **Open limits.** Feasibility beyond counts stays unestablished.

<a id="adr-15"></a>
## ADR-15 Trusted executable reuse versus fresh SQL generation
- **Requirement.** Questions the institution has verified should not depend on a fresh model write.
- **Alternatives.** (a) Always generate. (b) Reuse a verified template when eligible, with the same static checks and a new approval; otherwise generate.
- **Selected.** (b): L1 exact, L2 typed-parameter, L3 reference-guided generation, L0 cold.
- **Mechanism.** `ExecutableReuse.match` compares the analyst's own words with each template's verified wording; an exact match is L1, a match differing only in typed slots is L2. Eligibility then requires every table readable and every column permitted for this principal, the key columns present, the schema digest (named columns, types, keys, declared foreign keys) and the documentation digest of every table to equal the verified ones, every value to parse into its slot's verified domain, and the bound statement to differ from the verified one only in the slots' literal nodes (an AST check). The statement is then a candidate: static checks, dry run, a new approval, a fresh execution and a fresh verification follow.
- **Motivation.** A verified statement removes one model call and one source of error for an exactly matching question.
- **Operating conditions.** The analyst's wording matches a template exactly or in typed slots; 66 templates exist over 22 intents.
- **Cost.** A match is linear in templates (66) and sub-millisecond. Offline construction needs a PostgreSQL instance, pandas and about 45 s.
- **Failure modes.** A template whose verified wording means something else to an analyst; narrow coverage (0.75% of statements are concrete-template members); recall is by design low (paraphrases: 0 of 19 reused).
- **Justification.** *Current-candidate comparative.* Independent live, six matched pairs: all 4 eligible questions were reused (2 L1, 2 L2), 0 of 2 near-misses or paraphrases were wrongly reused, and on the 4 hits calls fell 50% (8 to 4), prompt tokens 37.0%, completion tokens 21.3% and processing time 23.7% (I-E6C-live). **A defect in 7249200**: 15 of 66 templates (every template of five families) were refused because SQL output aliases had been recorded as physical columns (ADR-23); offline eligibility was 51/66. In the corrected candidate it is **66/66**, and every template's statement equals the independent reference on the original database (receipts `template_eligibility_*`); the live effect of the restored families is a smoke result, not a comparison. Our own earlier small run: 6 calls with reuse against 9 without; 0 false reuse (F-L05, F-L06).
- **Confirmation (corrected candidate).** 66 of 66 templates eligible and executed correctly on PostgreSQL, the 15 restored; the five restored families each reused live at L1 with one call and a fresh approval; a numeric L2 hit; no near miss reused; 0 of 16 cold requests reused a template [I-CONF-A1, I-CONF-A3]. Call, token and time savings were not re-measured in the confirmation.
- **Supplementary study (v2.0.0).** Live on 4 eligible recurring requests (2 exact, 2 parameterised): all reused, all correct against the database oracle, **0 of 6 ineligible requests reused**; per hit calls fell from 2.0 to 1.0 (-50%), prompt tokens 42.1% and wall time 32.6%; the matcher runs on every lookup and makes no model call (at most 3.2 ms, mean 0.57 ms), so the break-even eligible share is 0 for calls and tokens and between 0.006% and 0.03% for wall time [I-SUP-E14a, I-SUP-E14b, I-SUP-E14d]. This re-measures what the confirmation did not (per-hit savings) on the published build; it is not pooled with the 7249200 figures. The projection (calls saved: 5% at 10% eligible, 25% at 50%, 50% at 100%) is analytical, not a recurrence rate [I-SUP-E14c]. Class: current-candidate comparative.
- **An alternative is preferable when** requests rarely repeat institutional question forms, or the institution has no offline verification capacity: then reuse never fires and generation is simpler.
- **Open limits.** A natural-workload hit rate is unknown (the study measures the saving per hit and the share of eligible requests as a sensitivity axis, not how often analysts recur); four live hits are few. Latency was affected by serving contention in every live run.

<a id="adr-16"></a>
## ADR-16 Literal template matching versus permissive semantic matching
- **Requirement.** Similarity may retrieve a reference; it must not authorise execution.
- **Alternatives.** (a) Embedding or paraphrase matching to templates. (b) Whole-wording match with typed slots only, on the analyst's own words (not the model's rewording).
- **Selected.** (b).
- **Mechanism.** `xparam.derive/match/bind`: slots are typed literals (number, category, date) with a verified domain (a numeric slot keeps its verified sign unless its column holds negatives; a category value must exist in the column's stored values); a repeated value binds only when it is the same established parameter; an unrecognised suffix is a miss.
- **Motivation.** A paraphrase can change grain, population or operator. The verification covers only the verified wording and values.
- **Operating conditions.** Analysts repeat institutional question forms sometimes.
- **Cost.** Low recall by construction.
- **Failure modes.** None observed for false reuse; paraphrases receive references or generation instead.
- **Justification.** *Deterministic*, independent offline: out-of-domain values rejected 26/26, near-misses rejected 35/35, semantic changes 6/6, revoked table or column and stale schema or documentation digest 5/5 each, paraphrases 0/19 reused (I-E6C-safety); live 0/2 false reuse.
- **Supplementary study (v2.0.0).** Live, the paraphrase, near-miss, repeated-literal and out-of-domain controls were all missed (0 of 6 ineligible requests reused), and the offline gates refused a changed schema, documentation or column grant on 66 of 66 templates and an invalid categorical value on 7 of 7 [I-SUP-E14a, I-SUP-E14b].
- **An alternative is preferable when** an institution accepts reviewing each match: a semantic matcher can propose, a human confirm. It is a different product.
- **Open limits.** A semantic matcher was explicitly not built in this release.

<a id="adr-17"></a>
## ADR-17 Independent institutional admission versus user-driven caching
- **Requirement.** Ordinary users must not be able to poison shared experience by confirming wrong SQL.
- **Alternatives.** (a) Admit a delivered statement when the analyst confirms its definition. (b) Admit only through an offline verification authority; the online repository is read-only; confirmation records intent.
- **Selected.** (b).
- **Mechanism.** `KnowledgeRepository` has no write method; the writable service needs the offline authority (`QA_EVAL_HARNESS=1`) to exist at all; a pack is verified at load (hash against manifest, every entry against its digest, trust rules).
- **Motivation.** A wrong-population statement passes every structural check; under (a) it became reusable after confirmation, under (b) it cannot.
- **Operating conditions.** Any.
- **Cost.** No personal reuse; new institutional knowledge waits for an offline build.
- **Failure modes.** A compromised offline authority, or write access to the pack files (integrity is a hash chain, not a signature).
- **Justification.** *Deterministic*: an ordinary writable service is refused (`XRepoError`) and the repository has no write path (tests; independent confirmation I-E10).
- **An alternative is preferable when** every user is trusted and personal reuse matters more than shared integrity.
- **Open limits.** Pack authenticity rests on file permissions.

<a id="adr-18"></a>
## ADR-18 Independent oracle versus SQL execution success
- **Requirement.** "It ran" is not "it computes what the question asks".
- **Alternatives.** (a) Admit templates that execute. (b) Admit only when a second implementation of the question's meaning agrees.
- **Selected.** (b): a pandas evaluation of the question's parsed wording on the rows.
- **Mechanism.** For each of 22 intents a parser reads the question and a pandas function computes the expected answer on the same data; a template is admitted only if the SQL result agrees on every condition (ADR-19).
- **Motivation.** Execution success says nothing about meaning; all 10,000 reference statements execute.
- **Operating conditions.** Question forms the oracle can parse: 22 intents.
- **Cost.** Offline only; the build runs about 45 s.
- **Failure modes.** The oracle and the SQL share a misreading of the wording.
- **Justification.** *Deterministic* (wrong operators and counts rejected; a timestamp-boundary ambiguity was found and excluded: 16 candidates rejected). In the corrected candidate all 66 admitted statements again equal the oracle on the original database.
- **An alternative is preferable when** the question forms are not parseable; then human review per template is the alternative.
- **Open limits.** Only 22 intents are verifiable.

<a id="adr-19"></a>
## ADR-19 Perturbed-data and parameter-variant verification
- **Requirement.** Distinguish real equivalence from accidental equality on one fixture.
- **Alternatives.** One data condition; several perturbed conditions plus parameter variants and mutants.
- **Selected.** Four conditions (original, injected NULLs, duplicated rows with fresh keys, shuffled values), parameter variants per slot (at least three are required for a parameterised template, otherwise exact-only), and SQL mutants.
- **Mechanism.** The oracle and the SQL must agree on every condition and variant; mutants of the SQL (comparison flips, dropped DISTINCT, shifted numbers, truncated input and similar) must be detected on at least one condition for a template to be admitted.
- **Motivation.** A count capped at the fixture size, a missing DISTINCT or a wrong operator can agree on the original data.
- **Operating conditions.** Small fixture tables (100 rows each).
- **Cost.** Four loaded databases during the build.
- **Failure modes.** Data conditions that do not exercise the difference.
- **Justification.** *Deterministic* and a measured limit. 82 candidates were attempted; 16 rejected for timestamp semantics, 66 accepted. **221 of 283 applicable mutants are detected (78.1%)**; the 62 not detected are `only_non_null_rows` (33), `truncated_input` (8), `flip_comparison` (5), `count_star_for_distinct` (4), `count_column_for_distinct` (4), `shift_number` (3), `shift_number_far` (3), `min_to_max` (1) and `max_to_min` (1). Earlier text quoted 279; the shipped pack gives 283 (I-E10M).
- **An alternative is preferable when** the fixtures can include NULL-heavy or boundary rows designed for each mutant class (that would close the main gap) or the mutant is shown equivalent with a database witness.
- **Open limits.** No adversarial data generation.

<a id="adr-20"></a>
## ADR-20 Governed execution and per-property verification
- **Requirement.** Nothing runs without the analyst's approval of the exact statement; a delivered dataset says what is and is not established.
- **Alternatives.** (a) Execute model SQL directly. (b) Approval bound to the SQL, schema, principal, session and specification; read-only execution; a per-property report.
- **Selected.** (b).
- **Mechanism.** `QASession` records a digest of the exact statement, the schema fingerprint, the principal and the specification digest; an approval is single-use with a 600 s lifetime; the statement runs under a read-only role with a 15,000 ms statement timeout and a 1,000-row cap, after a dry-run `EXPLAIN`. `verify_dataset` reports execution, authorization, schema and relationship validity, grain, population, features, projection (ADR-22) and temporal handling, and always `semantic_fidelity: unestablished`.
- **Motivation.** Approval is the control for meaning; static checks catch only a class of defects.
- **Operating conditions.** A read-only role; shared database.
- **Cost.** Independent measurement: governance adds a flat 71 to 82 ms at 10,000 to 1,000,000 rows per table, where a direct query takes 0.3 to 10 ms; verification is under 4.1 ms at 1,000,000 rows (I-E8).
- **Failure modes.** A wrong population passes every check. No authenticated identity: the principal is configuration. A statement timeout bounds a running query only through the database.
- **Justification.** *Deterministic* and *Algorithmic*: one execution in a race of simultaneous approvals; a changed grant or revision voids pending approvals; an unauthorised-column request refused without leaking its name; governed execution of an approved statement ran cleanly (I-O1). Results matched an independent per-scale oracle at all three data scales (I-E8).
- **Supplementary study (v2.0.0).** On 40 extraction statements the static checks and the abstention gate withheld nothing (0 wrong avoided, 0 right rejected); every wrong result was semantic. The checker is structural: 74 of 75 semantic mutants passed with no blocking defect [I-SUP-E11b, I-SUP-E13b]. A conversation given the governed profiling tool profiled on 4 of 4 requests, one without it on 0 of 4 [I-SUP-E15b]. Kept for authorisation, structure and profiling; **no accuracy gain from static checks is established**.
- **An alternative is preferable when** the data are public and throw-away: direct execution of read-only SQL is simpler. It is not appropriate where an analyst's decision follows from the result.
- **Open limits.** Authentication, audit storage and durable approvals belong to a production extension.

<a id="adr-21"></a>
## ADR-21 Processing deadlines and bounded reasoning
- **Requirement.** A turn must end, with integrity, within a known time on a shared, slow server.
- **Alternatives.** (a) Per-request timeouts only. (b) A turn deadline shared by every step, with caps on calls, retrievals and repairs.
- **Selected.** (b): 240 s, 4 model calls, 6 retrieval operations, 1 repair. The page's model client allows 230 s; the library default is 90 s.
- **Mechanism.** `TurnClock` is shared by retrieval, model requests, database checks and repair. `ModelGateway._invoke_once` runs each request in a daemon thread and abandons it at the deadline; its late reply is never read. A client's bare `TimeoutError` is reported as a provider timeout (`model_unavailable`).
- **Motivation.** Long replies at about 8 tokens per second exceeded per-request timeouts: two client timeouts at 230 s in the first run.
- **Operating conditions.** Shared inference.
- **Cost.** Long, useful replies can be cut off. An abandoned HTTP request still consumes server time until its own timeout (the thread is not cancelled).
- **Failure modes.** A running database statement is not pre-empted by the clock; its statement timeout bounds it. In 7249200 a client raising a bare `TimeoutError` escaped the turn (finding W0-01); the corrected candidate handles it (tests fail without the fix).
- **Justification.** *Deterministic* (deadline tests; an abandoned request at 0.401 s with the session intact, and its late reply discarded) and an observed live behaviour: a 12 s deadline ended a turn at 12.0 s (F-L11). Reliability controls 8/8 pass (I-E10). *Algorithmic*: live throughput, below.
- **Confirmation (corrected candidate).** The bare client timeout is handled as `model_unavailable`; a 0.35 s deadline aborted at 0.351 s with the late reply discarded; 0 of 134 live requests timed out, median latency 20.1 s and P95 70.1 s [I-CONF-E1, I-CONF-R01].
- **Supplementary study (v2.0.0).** 274 of 274 live requests returned (0 failed, 0 timed out, 0 unknown usage) with transport retries set to 0; latency P50 21.6 s, P95 71.0 s, maximum 149.6 s against the 240 s turn deadline, on GPUs 37 to 100 percent utilised [I-SUP-R01].
- **An alternative is preferable when** requests are cancellable (an abortable HTTP client or a job queue): then a deadline can free server capacity, not only the session.
- **Open limits.** Live concurrency was measured only to four sessions: 0.0552 sessions per second at one, 0.1023 at two (1.85 times), 0.1396 at four (2.53 times); the scripted-model infrastructure saturates near 4 sessions per second (I-E9i, I-E9L). These are different quantities; neither is a production capacity claim. Live latency over 297 requests: median 21.3 s, P95 85.0 s, maximum 153 s.

<a id="adr-22"></a>
## ADR-22 Output contract of an agreed specification
- **Requirement.** What the analyst and the consultant agreed must survive into the SQL: required output columns, their names, the grain, and the target.
- **Alternatives.** (a) Trust the model to follow the specification (7249200). (b) Check the projection after execution only (7249200 did this for features). (c) Derive an explicit contract from the specification, tell the SQL step, check the candidate statement before approval, check the delivered columns after execution, and never edit a result.
- **Selected.** (c).
- **Mechanism.** `contract.from_spec` reads the grain key, the feature names and the declared target. `projection_findings` reads the output columns of the statement as PostgreSQL names them, then flags an omitted key or feature (defect), unrequested columns beyond one target column (defect, only when both a grain key and features are agreed: an *established* projection) and a key that is not first (advisory). A defect goes through the existing single bounded repair with the exact problem; a second defect refuses the statement. `result_property` checks the delivered columns. The SQL request carries the contract as data.
- **Motivation.** The independent partial-consultation run found extra or omitted columns in several delivered datasets, which count as mismatches against the reference and, more importantly, as an agreed requirement that did not survive.
- **Operating conditions.** A specification with a grain key and features. Exploratory requests, direct questions and profiles have no contract and are not constrained.
- **Cost.** A parse per candidate statement; about 60 more prompt tokens; occasionally one more model call for a repair, within the call cap.
- **Failure modes.** A legitimate helper column is refused (the analyst revises the specification). The target column's name is not fixed by the specification, so only one extra column is allowed for it. A statement with a star cannot be read statically; the result check decides afterwards. Whether the columns *mean* what was agreed stays unestablished.
- **Justification.** *Deterministic*: the reader names columns exactly as PostgreSQL does on 10,033 of 10,033 reference statements; with a contract derived from each statement's own columns, 6,040 of 6,040 pass, and 2,300 of 2,300 dropped-feature and 2,300 of 2,300 extra-column mutations are flagged (receipt `projection_extractor`). Regression tests cover the repair, the refusal after a second defect, a revision, and unconstrained requests. **Live effect**: a bounded smoke and then the independent confirmation (below). The smoke (3 requests, one a revision) found the model kept the contract on every first attempt, so the repair path was not exercised, and one delivered dataset kept the agreed columns but restricted the population because the model's own *specification* had added an unrequested filter (C-L01): the contract protects the specification-to-SQL step, not the request-to-specification step.
- **Confirmation and a finding.** On 16 new requests strict match tied direct SQL (11/16 each) with wrong publications 5 to 3; on 4 SQL-eligible multi-turn cases 3/4 against 2/4 [I-CONF-C1, I-CONF-C2]. **`CORR-01` (minor):** `OutputContract.from_spec` de-duplicates keys and features separately, so when the model lists the grain key among the features the SQL step is told to return that column twice; observed twice live, each failing a strict shape comparison [I-CONF-C3]. I reproduced it offline. The one-line fix (drop keys from the features) would change the frozen runtime and is **not applied**: an owner decision, and a patched build would need its own qualification. The contract also cannot catch a wrong grain chosen at the specification step (one live miss: 45 rows instead of 3).
- **Supplementary study (v2.0.0).** `CORR-01` reproduced on the independent population: duplicated key columns on **5 of 35 typed deliveries (14.3%) and 0 of 40 on the direct path**; the typed layer's strict match is 2/40 against 6/40, and its computational match is 32/40 against 32/40 when they are ignored (not distinguishable) and 27/40 against 32/40 when counted as failures (not tested) [I-SUP-E11a, I-SUP-E11c]. It remains a documented limitation (owner decision); the frequency is now measured.
- **An alternative is preferable when** the projection is genuinely open (exploration): leave it free, as here. Or when columns must be trimmed to a fixed schema downstream: that belongs in an explicit, logged post-processing step, never silently in the result.
- **Open limits.** `CORR-01` (measured frequency above) is a documented limitation of v2.0.0 (owner decision: the published build is exactly the confirmed one, so it is not fixed there); 2.0.1 corrects it (a key that is also a feature is one column; 8 of 8 live overlap cases without a repeated column), so the figures above describe v2.0.0 only; the contract does not check the request-to-specification step.

<a id="adr-23"></a>
## ADR-23 Scope-aware source-column resolution
- **Requirement.** A template's authorisation metadata must list the physical columns it reads, exactly: no alias, no derived name, nothing missing.
- **Alternatives.** (a) Attribute every unqualified name in a single-table statement to that table (7249200). (b) Resolve each reference in its own SELECT scope with PostgreSQL's name-resolution rules; report what cannot be resolved.
- **Selected.** (b).
- **Mechanism.** `sqlstruct.resolve_columns` walks the sqlglot scopes. A column is **physical** (a column of a real table that is a source of its own SELECT, or of an enclosing SELECT for a correlated reference), an **output alias** (used in GROUP BY or ORDER BY; an input column of the same name wins in GROUP BY and inside ORDER BY expressions, a bare ORDER BY name is the alias), a **derived** column (a CTE or subquery output, resolved inside it), or **unresolved** (unknown, ambiguous, a star), which is reported and refuses construction. The build fails if a template lists a column that is not in the catalogue.
- **Motivation.** The flat rule recorded `segment`, `record_count`, `month` and `average_value` (output aliases) as columns of the table, so the authorisation check at reuse time refused the template as "not available to you". The check was right; the metadata was wrong.
- **Operating conditions.** Any reference SQL.
- **Cost.** Offline only: analysing the 10,000 reference statements takes about 36 s of a build that still totals about 47 s; online cost none (the metadata is in the pack).
- **Failure modes.** A construct the resolver does not know (a new SQL feature) is reported as unresolved and the statement is not admitted; it is never guessed.
- **Justification.** *Deterministic* and a corrected current-candidate finding. 0 unresolved and 0 parse failures over 10,000 reference statements; exactly the 15 affected templates changed (3 in each of 5 families) and 177 entries are byte-identical; two builds are byte-identical; 66 of 66 templates are eligible for exact reuse through the real consultation path and equal to the independent reference on the original database. No authorisation was weakened: the same check now sees the true columns.
- **An alternative is preferable when** the pipeline uses a different SQL parser with built-in lineage; the invariant (physical columns only, nothing dropped silently) is what matters.
- **Open limits.** The corrected pack digest is `15a41e58…`; the previous one (`3ca039c9…`) is superseded.
