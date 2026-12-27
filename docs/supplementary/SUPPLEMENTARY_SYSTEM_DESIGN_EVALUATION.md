# Supplementary system-design evaluation: evidence structure and analysis plan

**Status: RESULTS RECORDED (2026-12-27); register, interview guide and claims matrix updated; revised after the final independent audit.** Sections 1 to 6 were written, and the analysis rules fixed, before any independent result existed and are unchanged. The independent evaluator then ran the frozen harness (commit `788524a`) and returned aggregate receipts; §7 records them and §8 states what they do to each decision. A final independent audit of the merged tree (`610618e`) accepted the study with documentation corrections only; this revision applies them (log: [README](README.md)). Every number carries its evidence class. Development observations on exposed material (class D) are never mixed with the evaluator's held-out numbers, and nothing here changes the published system.

Companion documents: [design](SUPPLEMENTARY_COMPARATOR_DESIGN.md) · [incremental architecture](INCREMENTAL_ARCHITECTURE_ANALYSIS.md) · [retrieval alternatives](RETRIEVAL_ALTERNATIVES.md) · [graph services](GRAPH_SERVICE_EVALUATION.md) · [workload efficiency](WORKLOAD_EFFICIENCY_REPORT.md).

## 1. The chain from motivation to failure modes

Every design decision is argued along ten links. A decision is only as strong as its weakest link, and the register should say which link is weak.

| # | link | question it answers | where it lives |
| --- | --- | --- | --- |
| 1 | product motivation | who needs this and for what | README, [SYSTEM_DESIGN](../SYSTEM_DESIGN.md) §1 |
| 2 | requirements | what the system must do, and must never do | [REQUIREMENTS_TRACEABILITY](../REQUIREMENTS_TRACEABILITY.md) |
| 3 | data infrastructure | what the database, catalogue, documentation and keys give | [DATA_PROVENANCE](../release/DATA_PROVENANCE.md), `nl2sql/original_db/` |
| 4 | alternatives | what else could have been built | [ARCHITECTURE_DECISIONS](../ARCHITECTURE_DECISIONS.md) "Alternatives" |
| 5 | selected algorithms | what was chosen and why that one | register "Selected" |
| 6 | implementation mechanisms | the code that realises it | §4 below (file and line) |
| 7 | component evaluations | does the part work in isolation | `tests/`, E12, E13, E14 |
| 8 | end-to-end comparisons | does the whole do better than a simpler whole | E11, E15 and the two earlier independent campaigns |
| 9 | computational trade-offs | what it costs in tokens, calls, time, memory | §5 below |
| 10 | failure modes and operating conditions | where it breaks, and under what load or scope | register "Failure modes", [LIMITATIONS](../LIMITATIONS_AND_BOUNDARIES.md) |

## 2. Evidence classes

Every claim about a design decision carries exactly one primary class, and a decision usually mixes several.

| class | meaning | can it justify keeping a mechanism? | can it justify removing one? |
| --- | --- | --- | --- |
| **C** comparative empirical | live, independent, paired against an alternative, on held-out cases | yes, if the difference is distinguishable | yes |
| **D** deterministic correctness | a test or replay shows a property holds (or fails) on constructed or exposed inputs; reproducible byte for byte | for safety and correctness properties | for properties |
| **H** historical | measured on an earlier version or other data; never carried to the published one | context only | context only |
| **M** mathematical or resource constraint | arithmetic, complexity or a hard limit (a window, a deadline) | yes (a constraint is a reason) | no |
| **F** functional requirement | the system must do this regardless of accuracy | yes | no |
| **J** engineering judgement | a reasoned choice with no measurement | weakly | weakly |
| **U** unvalidated hypothesis | a belief no result supports yet | no | no |

**Labels used for the supplementary results.** A live paired comparison with a model in the loop is class C. A held-out paired comparison with **no generative call** (the E12 ranking with an embedder, the E13 discovery comparison) is also reported as class C but is labelled "no generative call" and measures retrieval coverage, not downstream correctness. A replay of statements the model proposed live through the checker (the E11 matched replay, the V0 to V4 variants) is class D. Rows from the evaluator's standalone offline scripts say so.

Two rules follow. **No component is claimed to improve downstream accuracy unless class C says so**; a mechanism kept for safety, auditability or a hard constraint is justified in class D, M or F and says that it is. And **a negative or null result is a result**: it may justify disabling or simplifying a mechanism, and the register must then say so (see §6).

## 3. What the study can and cannot resolve

The independent population has 100 cases in five categories; per arm and category the samples are 10 to 40. Resolution is low: for a paired difference in a proportion on 40 cases, a 95 percent interval is about ±15 points at best. The study can show **large** differences and **cost** differences (calls, tokens, seconds, which are far less noisy than correctness); it cannot show that two systems are "equal". Every comparison is therefore reported as *a paired difference with its interval and the discordant counts*, and the wording **"not distinguishable at this resolution"** replaces "equal".

**Analysis rules, fixed before any result** (the evaluator may amend them in writing before its first run):

1. Paired by case; one run per case and arm unless repeats are scheduled; repeats of the same case are not independent and are reported as a determinism check.
2. Binary outcomes (correct publication, wrong publication, forced SQL, appropriate terminal outcome): exact McNemar on the discordant pairs, both counts shown. Cost outcomes: the paired mean difference and the ratio with a 95 percent bootstrap interval (10,000 resamples, seed fixed in the receipt).
3. A small number of **primary** comparisons per experiment (listed in each companion document); everything else is secondary and labelled so. No multiplicity adjustment is claimed for secondary comparisons; they are descriptive.
4. Campaigns are **never pooled** with the 297-request or 134-request campaigns, or with each other, and no measurement of one build is carried to another.
5. All attempts count: a failed or timed-out request is in the denominator of cost and, unless the case was never reached, of correctness.
6. Subgroups (category, explicit against implicit wording, one against several required tables) are descriptive.
7. A result that contradicts a documented choice is reported with the same prominence as one that supports it.

## 4. Decision map

For each decision the study can strengthen or weaken: its current evidence (from the register), the link that is weak, the supplementary experiment, and **what outcome would change what** (pre-registered, with the code that realises the decision).

| decision | code | currently | weak link | study | outcome → consequence |
| --- | --- | --- | --- | --- | --- |
| **ADR-01** retrieval-first context | `ContextService.retrieve` `nl2sql/retrieval/context.py:109`; budget in `ContextPolicy` | **M** (full catalogue 26,660 tokens against a 16,384-token window), **D** | none; a constraint | E12 L2 tokens | no outcome removes it; a measured token ceiling stays |
| **ADR-02** BM25 over BM25F and dense | `PlainIndex` `nl2sql/retrieval/index.py:33`; `Bm25fIndex` `:13` | **C** for BM25 against BM25F; **dense "untested"** | 7 | **E12** | dense or hybrid distinguishable better on implicit wording at token parity → record as a measured improvement and a candidate for a separately qualified build, **runtime unchanged**; not distinguishable or worse → ADR-02 strengthened |
| **ADR-03** declared-key graph | `RelationalGraph` `nl2sql/retrieval/relgraph.py:93`; `connect` `:173` | **D** exact; **C tie** for the verbose block (11/18 against 11/18) | 8 (what the graph adds as a service) | **E13** | G2 recovers required tables over G0 in the independent population → graph as a discovery service is justified in class C; no recovery → it stays justified for validation (class D) and the discovery claim is withdrawn |
| **ADR-04** progressive retrieval | `ProgressiveRetriever.gather` `nl2sql/consultation/progressive.py:65` | **C** (clause loop off), **D** | none new | E12 L2 with `progressive` | informational |
| **ADR-10** graph-validated expansion | `_bridge` `nl2sql/m20/context.py:558`, `_neighbours` `:575`, `expand_context` `:660` | **D**; "no relevance test on expansions" | 7 (relevance) | **E13** irrelevant-expansion share | a high irrelevant share is reported as a cost of recovery, with the token overhead; it is a trade-off, not a defect, unless it displaces required tables (displacement is counted) |
| **ADR-11** structured against conversational | `Consultation` `nl2sql/consultation/controller.py:56` | mixed **C** (safety yes, accuracy no) | 8 (exploratory unestablished; no tool-equipped conversational baseline) | **E15** C0 to C4 | the tool-equipped baseline C1 reaching the same safety at lower cost would weaken the case for the typed layer; the register would say which part (typing, state, contract) carries the value |
| **ADR-12** typed against unrestricted ReAct | `ModelGateway.call` `nl2sql/consultation/gateway.py:146` | **D**, **F** (bounded turns) | 8 | E11 A2 → A3, E15 | bounded turns remain justified as **M** and **F**; the accuracy claim is made only if C says so |
| **ADR-13** versioned workspace against history | `Workspace` `nl2sql/consultant/workspace.py:37`; `set_plan` `:99` | **D** only | 8 (no history-only comparison) | **E15** C2 against C3 and `state-replay` | stale artifacts presented as current by the history state, and stale proposals the boundary had to stop, are counted; **no live accuracy claim unless C shows one** |
| **ADR-15** trusted reuse | `ExecutableReuse.match` `nl2sql/knowledge/reuse.py:46`; `Consultation._reuse_verified` `controller.py:461` | **C** (4 of 4 hits, calls −50 percent, on a 7249200 campaign), **D** | 9 (workload level; natural rate unknown) | **E14** | the projection shows where reuse pays for itself as a function of the eligible share, with the measured match overhead; **no natural recurrence rate is claimed** |
| **ADR-16** literal matching | same | **D** (26/26, 35/35, 6/6, 0/19) | none | E14 environment controls | informational |
| **ADR-20** governed execution and report | `QASession.approve` `nl2sql/qa/session.py:377`; `verify_dataset` `nl2sql/consultation/verify.py:61` | **D**, **F** | 8 (live value not isolable) | E11 A1 → A2 replay | gains (wrong publications avoided) and costs (false rejections) of abstention are both counted |
| **ADR-21** deadlines and bounded reasoning | `TurnClock` `gateway.py:52`; `Consultation.send` `controller.py:120` | **D**, **M** | none | ledger and failure classes | informational |
| **ADR-22** output contract | `from_spec` `nl2sql/consultation/contract.py:40`; `projection_findings` `:97` | **D**; **C** on strict match (known limitation CORR-01) | 8 | E11 A2 → A3 on extraction | reported with the typed layer |

## 5. Computational trade-offs (complexity and measured cost)

Notation: N tables (100 here), q query terms, d embedding dimension (2048), a anchors (at most 5), T templates (66), m model calls per turn (at most 4). Measured values are single-machine, single-thread development observations (class D, exposed material) and say which command reproduces them.

| operation | complexity | measured here | note |
| --- | --- | --- | --- |
| BM25 table score (`_BM25.score`, `m20/context.py:125`) | O(N · q) (every document and query term) | retrieval P50 6.3 ms at N = 100 with the full pipeline (`retrieval-dev`) | linear in N; a postings index would make it sublinear and is not needed at N = 100 |
| dense exact search | O(N · d) plus one query encoding (a model forward pass) | about 0.03 ms at N = 100, about 0.6 ms at N = 20,000 (`scaleprobe`, d = 2048) | the cost is the encoding, not the search |
| HNSW | O(log N) per query, O(N log N) build | slower than exact up to N = 20,000 at d = 2048; build about 1.5 s at 20,000 | no benefit at this scale |
| reciprocal rank fusion | O(N log N) sort | negligible | |
| graph build | O(N + E) | 0.9 ms at N = 100, 114 ms at N = 5,000 (7,000 edges) | synthetic replication of the real structure |
| graph connect (`connect`, `relgraph.py:173`) | O(a² · (N + E)) worst case, a ≤ 5 | P50 0.8 ms at N = 100; 4.4 to 4.5 ms at N = 500 to 5,000 | copies do not connect to each other: a lower bound |
| context size | O(1) in N by budget (4,000 tokens) | the full catalogue is 26,660 tokens and grows about 266 tokens per table | the reason retrieval-first exists (M) |
| graph-assisted expansion | adds up to 6 bridge tables | +1,510 tokens mean (P95 +2,332) against no graph step, on 550 exposed cases | a cost of recovery, see [GRAPH_SERVICE_EVALUATION](GRAPH_SERVICE_EVALUATION.md) |
| consultation turn | at most m = 4 model calls, 6 retrievals, 1 repair, 240 s | the bound, not a measurement | M and F |
| template match | O(T · \|request\|) (one regular expression per template) | P50 0.49 ms, P95 1.8 ms at T = 66 | linear in T; at T = 10,000 the same code would take about 75 ms (extrapolation, not measured); an index would be needed |
| verification | O(rows · columns), at most 1,000 rows | milliseconds | |

## 6. What each outcome would change in the register and the guide

*Written before the results; the edits below have since been applied to the register, the guide and the claims matrix (`I-SUP-*` rows). §8 states which of them the results called for.* After the independent receipts arrive, the register and the interview guide are updated **only** where the study changes what can be said. The runtime is not changed by any outcome of this study. Planned edits, by outcome:

- A decision's *Justification* gains a line in the class that the new evidence has, with the claim id (`I-SUP-*` rows, added to the matrix by the same generator) and the sentence "not pooled with the earlier campaigns".
- An *Open limit* that the study closes is removed; one it sharpens is rewritten with the number.
- A mechanism that the study shows does not improve downstream accuracy is described as kept for safety, auditability or a constraint, **and the register says that its accuracy benefit is not established**, or "is not distinguishable from zero at this resolution". A mechanism that helps on one category and not another is described by category.
- A suspected defect the study finds in a published mechanism is recorded as a limitation, never silently fixed; the runtime changes only by a separate, authorised, separately qualified build.
- The interview guide's trade-off tables and "what I would do differently" are updated with the same numbers and labels.

## 7. Results

### 7.1 The campaign

| item | value |
| --- | --- |
| subject | v2.0.0: release `ca4fb3b`, runtime `8c01879`, pack `15a41e58…`; **no runtime edit** |
| harness | frozen evaluator commit `788524af81f4760a175293203a3fd6d776378564`, tree `e0aa49fced7ae2652b2aa7ff8f7674c4add951f1`; retrieval parameters digest `3382f33a4777dd19`, **not re-selected** for the held-out run |
| model | Qwen3.8-27B BF16 on the shared server, temperature 0, thinking off, 3,000 completion tokens, **transport retries 0** |
| population | 100 independent cases: 40 extraction, 20 partial, 10 exploratory, 20 relationship-critical, 10 recurring |
| generative budget | **274 of 450** wire attempts (E11 115 of 175, E13 24 of 65, E14 22 of 35, E15 113 of 130, E12 none, reserve unused); 274 of 274 returned, **0 failed, 0 timed out, 0 with unknown usage**; 739,599 prompt and 67,364 completion tokens; latency P50 21.6 s, P95 71.0 s, maximum 149.6 s |
| embedding | 19 held-out requests to the shared embedding service (the development run's 499 requests are separate) |
| isolation | **never pooled** with the 297-request and the 134-request campaigns, or with the development observations |
| receipt | aggregate hand-off, schema `publication-safe-supplementary-handoff-v1`, SHA-256 `d2a7e89cda25c7c4b740c6c7888316dcfa5ee8705f6989f986e842f5da44615c`; it contains no prompts, SQL, hidden states, rubrics or case identifiers |

The full matrix would have needed about 2,220 requests; the evaluator ran compact pre-registered subsets inside the 450-request ceiling the owner set. **Primary comparison P1 (A2 against A4) was therefore run on extraction only** (A1 live, A3 live, A0 and A2 by replay of A1's statements; A4 is A3 on these requests because no verified template applied to any of the 40, so the two share one code path apart from the template lookup); the relationship-critical cases were used for the graph comparison (E13) and the recurring cases for reuse (E14).

### 7.2 Headline by experiment

| experiment | result (evidence class) | companion |
| --- | --- | --- |
| **E11** extraction, 40 cases (all attempts in every denominator) | three correctness tiers, **not interchangeable**: *strict* (exact output names and values) A1 **6/40**, A3 **2/40** (discordant 0:4, p = 0.125); *relaxed computational* (row-aligned values) **32/40 each**, discordant 2:2, p = 1.0, equal observed counts that are **not distinguishable at this resolution**; *computational counting CORR-01 as a failure* **32/40 against 27/40** (not tested). Of the 40 attempts: wrong values A1 8, A3 3; CORR-01 duplicated key columns 0 and 5; not delivered 0 and 5. A3 used **2.26 times the prompt tokens and 2.7 times the wall time** (class C). Matched replay of A1's statements through A0, A1 and A2: **0 of 40** triggered a blocking check, so on these 40 statements the three settings coincide because nothing fired (class D) | [INCREMENTAL_ARCHITECTURE_ANALYSIS](INCREMENTAL_ARCHITECTURE_ANALYSIS.md) |
| **E12** retrieval, 88 held-out requests | graph assistance: **0.761 to 0.943 pipeline-complete (16:0, p = 3.1e-5)**; hybrid with graph against the shipped pipeline **1:0, p = 1.0 at +15.7% tokens**; without the graph hybrid beats BM25 (9:0, p = 0.0039); the aggregates do not record which tables each configuration recovered (class C: held-out paired comparison, no generative call; ranking and context coverage, not downstream correctness) | [RETRIEVAL_ALTERNATIVES](RETRIEVAL_ALTERNATIVES.md) |
| **E13** graph services | discovery, 60 held-out cases: **46/60 to 58/60 complete** (14 required tables recovered, 1 lost, 12 cases made complete) at **+952 mean tokens** with an **irrelevant share of 0.89**, 0 scope leaks (class C: held-out paired comparison, no model call; retrieval coverage, not downstream correctness); checker: 10/10 structural probes, **0 of 59 valid statements blocked**, 74 of 75 semantic mutants not blocked (class D); 8 live cases: not distinguishable | [GRAPH_SERVICE_EVALUATION](GRAPH_SERVICE_EVALUATION.md) |
| **E14** reuse | **4 of 4 eligible hits** (2 exact, 2 parameterised), 4 of 4 correct against the database oracle, **0 of 6 false reuses**; per hit **calls 2.0 to 1.0, prompt tokens −42.1%, seconds −32.6%**; offline 66/66 exact matches and 66/66 refusals under each of three environment changes (classes C and D) | [WORKLOAD_EFFICIENCY_REPORT](WORKLOAD_EFFICIENCY_REPORT.md) |
| **E15** consultation | on the 20 requests that call for no dataset query (10 partial, 10 exploratory), the conversation with one governed SQL statement per turn and one-table governed profiling and **no repair loop** (C1) had **0** dataset statements and ran governed profiling on **19**; the typed consultation (C3) had **0** and profiled on **2**, at 2.5 to 3.0 times the wall time (over all 30 consultation cases 24 against 2; over all 20 partial cases 15 against 1); on the 10 answerable partial requests 5 against 4 computationally correct (1:2, p = 1.0); history-only state presented **stale artifacts as current in 2 of 4 revision cases, versioned state in 0** (class C; profiling counts are behaviour counts, and the quality of the replies was **not** graded, §7.3 item 4) | [INCREMENTAL_ARCHITECTURE_ANALYSIS](INCREMENTAL_ARCHITECTURE_ANALYSIS.md) §7 |

### 7.3 Limits that apply to every number above

1. **Resolution.** Slices have 4 to 40 cases (E12: 88 requests with no model call). Only large differences are visible; "not distinguishable" always means *at this resolution*, never "equal".
2. **One model, one run.** For the live rows (E11, the E13 live subset, E14 live, E15), one strong 27-billion-parameter model at temperature 0, one attempt per case and arm; E12 and the E13 discovery comparison made no generative call. That no blocking check fired on 40 extraction statements says nothing about weaker models.
3. **Three correctness tiers, never interchangeable.** The plain-English requests did not prescribe output column names, so the *strict* tier (exact names and values) understates correctness (A1 6/40, A3 2/40); the *relaxed computational* tier (row-aligned values, names and order ignored, duplicated key columns collapsed) gives 32/40 and 32/40; the *computational tier counting CORR-01 as a failure* (a duplicated key column is a projection defect) gives 32/40 and 27/40. All three are shown wherever E11 is reported, with all 40 attempts in the denominator; value errors, projection defects and non-deliveries are counted separately. The evaluator corrected one post-run scoring error (governed profiling statements counted as forced dataset queries); the corrected scoring is the one reported.
4. **Exploratory replies were not quality-graded.** The harness stores only a hash and a length for each conversational message, so the planned blinded rubric could not be applied and **no score was estimated or filled in**. E15 therefore reports behaviour (publications, forced dataset statements, governed profiling), not whether the replies were good. Recorded as a harness limitation in the [test report](SUPPLEMENTARY_COMPARATOR_TEST_REPORT.md).
5. **Scope.** See §7.1: not every comparison was run on every category.
6. **Conditions.** The shared GPUs were 37 to 100 percent utilised during the live run; latencies reflect a shared host.
7. **Provenance of the cases.** The cases were built, validated against the database and scored by an automated, model-based process; **there was no human peer review**, no legal clearance and no production-readiness claim. Six non-discriminating mutants and one recurring template were revised **before any model output** was observed.
9. **Equal, not distinguishable, identical.** *Equal observed counts* means two arms scored the same number of cases (32/40 each). *Not distinguishable at this resolution* means a paired test on the discordant cases could not separate the arms (2:2, p = 1.0); it is **not evidence of equivalence**, and 40 cases could not show equivalence. *Identical by construction* is reserved for code paths that are the same: A3 and A4 on a request where no template applies (apart from the template lookup), and C3 and C4, which are A3 and A4 by definition. A0, A1 and A2 coincide on the 40 replayed statements because no check fired (observed, not by construction).
8. **Development numbers are in-sample.** The earlier dense and hybrid tables in the companion documents were measured on exposed material with the parameters chosen there; they are kept as development records and are labelled so.

## 8. What the results do to each decision

*Readings only. The register, the guide and the claims matrix record the same readings; the runtime is unchanged by any entry below. "Class" is the class of the new evidence.*

| decision | what the study found | class | reading |
| --- | --- | :-: | --- |
| **ADR-01** retrieval-first | held-out context pack mean 2,846 tokens (P95 3,891) against a 26,660-token catalogue | M, D | unchanged; a constraint |
| **ADR-02** BM25 | dense and hybrid **with** the graph are not distinguishable from the shipped pipeline (1:0, p = 1.0) at +15.7% tokens and an embedding dependency; **without** the graph hybrid is better (9:0, p = 0.0039); BM25F with the graph is not distinguishable from BM25 with the graph (3:1, p = 0.63) | C | "dense is untested" becomes a measurement: graph assistance and a hybrid ranker each raise coverage over BM25 alone, and adding the hybrid ranker on top of the graph is not distinguishable; which tables each recovered was not recorded, so their overlap is unknown. Coverage is not downstream correctness. BM25 stays justified by cost and dependency on this catalogue; implicit-wording workloads without the graph would favour hybrid |
| **ADR-03** declared-key graph | discovery recovers required tables (46/60 to 58/60) and the pipeline gain is significant (16:0); the blocking checks caught every structural probe with no valid statement blocked; about 8 to 10 percent of valid statements carry a nonblocking advisory, mostly the heuristic `fanout_risk` | C (discovery), D (validation) | the highest-value component; its price is +952 tokens and an irrelevant expansion share of 0.89; a declared key does not guarantee a correct grain |
| **ADR-04** progressive retrieval | held-out pipeline coverage 0.95 to 0.97 with the clause loop off | C | unchanged |
| **ADR-10** graph-validated expansion | irrelevant share 0.89 measured; displacement 1 required table lost against 14 recovered | C, D | the "no relevance test" limit is replaced by the measured share |
| **ADR-11** structured against conversational | a conversation with governed SQL and one-table profiling (no repair loop) had no dataset statement for requests that call for none and profiled far more often than the typed consultation, at lower cost; accuracy on answerable requests not distinguishable | C | the typed layer's advantage in safety or accuracy over a tool-equipped conversation is **not shown** on these 30 cases; reply quality was not graded; the layer's remaining justification is versioned state (ADR-13) and bounded, auditable turns |
| **ADR-12** typed turns | on fully specified extraction equal observed counts (A1 32/40, A3 32/40, not distinguishable; strict 6/40 against 2/40; 32/40 against 27/40 counting CORR-01 as a failure) at 2.26 times the tokens; A3 was less often wrong when it delivered (3/35 against 8/40) but delivered less often | C | the typed layer's value is **not shown on single-shot extraction**; a future build could route such requests to the simpler path (a separate, qualified build, not made here) |
| **ADR-13** versioned workspace | live: stale artifacts presented as current 2 of 4 (history) against 0 (versioned); deterministic 3 against 0; nothing stale executed in either | D, C (4 cases) | the strongest justification for typed state; the live evidence is four cases |
| **ADR-15** trusted reuse | 4/4 hits correct, 0/6 false reuse, per hit calls −50%, prompt tokens −42.1%, seconds −32.6% | C, D | unchanged and strengthened; **the natural recurrence rate is still unknown** |
| **ADR-16** literal matching | paraphrase, near miss, repeated literal and invalid domain all missed (0/6 live, 0/519 replay) | D | unchanged |
| **ADR-20** governed execution | no statement was withheld or wrongly rejected on extraction (gains 0, costs 0); tool access enabled profiling (4/4 against 0/4); the checker is structural: 74/75 semantic mutants pass | D, C | kept for authorisation, structure and profiling; **no accuracy gain from static checks is established** |
| **ADR-21** deadlines | 274/274 returned, 0 timeouts, maximum 149.6 s against a 240 s turn deadline | D, M | unchanged |
| **ADR-22** output contract | **CORR-01 reproduced: duplicated key columns on 5 of 35 typed deliveries (14.3%), 0 of 40 on the direct path**; counting them as failures the typed layer scores 27/40 against 32/40 (not tested) | C | stays a documented limitation; the frequency is now measured; fixing it is a separate qualified build and an owner decision |
