# Retrieval alternatives (E12): lexical, dense and hybrid schema retrieval

**Status: RESULTS RECORDED (§8).** Dense and hybrid parameters were set on exposed development material with the live embedder and frozen (§6); the independent evaluator then ran them **unchanged** on held-out requests. The published runtime keeps BM25 whatever this study finds. Dense and hybrid configurations exist only in the evaluator. Campaign, budget and limits: [SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION](SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md) §7.

## 1. Question

Does a dense or hybrid ranker find the tables an analytical request needs better than the published BM25, on this 100-table catalogue, at what cost in context tokens, index construction, embedding compute and latency, and does it matter for the final context the model sees? The register's only statement on dense retrieval is *"Dense retrieval on the original database is untested"* (ADR-02).

## 2. Configurations and layers

| | ranker | graph services |
| --- | --- | :-: |
| R0 | published BM25 | off |
| R1 | BM25F (field-aware, with aliases) | off |
| R2 | dense embedding | off |
| R3 | hybrid: reciprocal rank fusion of BM25 and dense | off |
| R4 | hybrid | **on** |
| R0+G | the shipped pipeline | on |

Any ranker can also be run with the graph on (`R2+G`; hybrid with the graph is named **R4**, which is the same configuration as `R3+G`). **L1** is the ranking of all tables; **L2** is the context pack the runtime builds from it. Document representation, column selection, budget, anchors, renderer and scope are identical in every configuration; a comparison that changes the document representation is reported as a whole-pipeline alternative, not a ranker comparison. Details, the selection rule and the freeze protocol: [design](SUPPLEMENTARY_COMPARATOR_DESIGN.md) §4.

## 3. Metrics

Table Recall@K · MRR · nDCG@K · complete required-table coverage (L1 and L2) · required-column coverage · explicit against implicit wording · insufficient-context detection (precision and recall of the runtime's flag) · context tokens (mean and P95) · irrelevant tables in the pack · fallback rate · index construction (documents, seconds, bytes) · embedding requests and tokens · query-encoding latency · search latency · end-to-end retrieval latency · client peak memory · GPU snapshot of the conditions.

## 4. Primary comparisons

| # | comparison | primary outcome |
| --- | --- | --- |
| Q1 | R4 (hybrid with the graph, = R3+G) against R0+G (the shipped pipeline) | complete required-table coverage of the final pack, at the token ceiling |
| Q2 | R2 against R0, R3 against R0 (rankers alone) | complete@10 and MRR at L1 |
| Q3 | implicit wording only | the same two, since lexical matching is expected to fail on paraphrase |
| Q4 | cost | tokens, encoding latency, index construction, embedding requests |

## 5. How a result would be read

- **Hybrid distinguishable better on implicit wording at token parity** → recorded in ADR-02 as a measured alternative with its cost, **not adopted into the runtime**; adopting it is a separate, authorised, separately qualified build (an embedding dependency on a shared GPU is a deployment decision, not a result).
- **Not distinguishable** → ADR-02 is strengthened: the simpler lexical ranker is justified by cost and dependency, and "dense is untested" becomes "not distinguishable at this resolution on the independent population".
- **Dense worse** → recorded with the stratum where it fails.
- **Whatever happens**: the BM25 runtime is unchanged; the register states the comparison's resolution (10 to 40 cases per category) and that dense results depend on one embedding model on a shared GPU.

## 6. Deterministic and development facts already available

**Mechanism cost of dense search (class M and D; `scaleprobe`, synthetic vectors of 2048 dimensions, single thread; not retrieval quality, not a production vector database).**

| documents | exact search P50 (ms) | HNSW P50 (ms), recall@20 against exact (clustered) | exact index (MiB) |
| ---: | ---: | --- | ---: |
| 100 | 0.029 | 0.054, 1.00 | 0.8 |
| 1,000 | 0.079 | 0.150, 1.00 | 7.8 |
| 5,000 | 0.169 | 0.927, 1.00 | 39.1 |
| 20,000 | 0.592 | 0.999, 1.00 | 156.2 |

On i.i.d. random vectors (the worst case for an approximate index) HNSW recall was 0.80 at 5,000 and 0.42 at 20,000 (faiss graph construction is multithreaded and not exactly reproducible, so recall and build times vary slightly between runs). At this catalogue's size approximate search has nothing to offer, and the search itself is not the cost: the query encoding is.

**The lexical rankers on exposed development material** (class D, deterministic, no embedding; 350 development scenarios of Datasets B and C and 300 masked Dataset A questions; not held-out evidence; `retrieval-dev`). BM25F against BM25 is not a new comparison: the register already holds the independent result (I-E1M). Shown for the harness's baseline only:

| config | MRR | Recall@5 | complete@10 | pipeline complete | tokens mean |
| --- | ---: | ---: | ---: | ---: | ---: |
| R0 BM25, no graph | 0.758 | 0.585 | 0.409 | 0.328 | 1,703 |
| R0+G BM25, graph (shipped) | 0.758 | 0.585 | 0.409 | 0.497 | 3,181 |
| R1 BM25F, no graph | 0.707 | 0.539 | 0.368 | 0.301 | 1,704 |
| R1+G BM25F, graph | 0.707 | 0.539 | 0.368 | 0.481 | 3,383 |

The same ranker with the graph on and off has an identical L1 ranking and very different L2 coverage, which is why graph assistance is its own switch. The earlier test-double runs of dense and hybrid are not evidence and are not shown; the live runs follow.

**Dense and hybrid with the live embedder** (class D, exposed development material, 650 cases of which 93 explicit and 557 implicit wording; `Qwen/Qwen3-VL-Embedding-2B`, 2048 dimensions, shared GPU; **parameters chosen in-sample, so these numbers are optimistic for R2 to R4**; record: [retrieval_live_embedder.json](development_runs/retrieval_live_embedder.json)). Default parameters:

| config | MRR | Recall@5 | complete@10 | pipeline complete | tokens mean |
| --- | ---: | ---: | ---: | ---: | ---: |
| R0 BM25, no graph | 0.758 | 0.585 | 0.409 | 0.328 | 1,703 |
| R2 dense, no graph | 0.742 | 0.582 | 0.414 | 0.315 | 1,812 |
| R3 hybrid, no graph | 0.768 | 0.598 | 0.448 | 0.352 | 1,877 |
| R0+G shipped pipeline | 0.758 | 0.585 | 0.409 | 0.497 | 3,181 |
| R2+G | 0.742 | 0.582 | 0.414 | 0.500 | 3,413 |
| R4 (= R3+G, hybrid with graph) | 0.768 | 0.598 | 0.448 | 0.508 | 3,375 |

With the graph on, pipeline coverage by wording: explicit 0.656 (R0+G), 0.602 (R2+G), 0.710 (R4); implicit 0.470, 0.483, 0.474. After the pre-registered selection (grid of anchor fraction, dense score and pools; all candidates within the token limit) the chosen settings were R2: anchor 0.7, cosine; R3 and R4: anchor 0.3, z-score, pools 10 and 10, giving pipeline complete 0.503 (R2+G), 0.518 (R3+G and R4) against 0.497 for the shipped pipeline, at 3,425 and 3,355 tokens against 3,181. **What this does and does not say:** on development material hybrid is ahead of BM25 by a few points of complete coverage, mainly on explicit wording, at 5 to 8 percent more tokens; dense alone is level with BM25 and does not help implicit wording once the graph is on (0.483 against 0.470). The gap is small, in-sample and from one embedding model; whether it survives on the independent population is what E12 decides. The frozen settings are in [frozen_retrieval_parameters.json](development_runs/frozen_retrieval_parameters.json) (digest 3382f33a4777dd19).

Cost of dense search here: embedding 100 table documents took 2.2 s; one query encoding about 46 ms; exact search about 0.02 ms; the index of 100 documents of 2048 floats is 0.8 MiB. The run spent 305 embedding requests (48,580 tokens) for the selection, plus 194 requests lost to a caching bug found and fixed on the first run (the command did not save its cache): **499 requests in all** on the shared service.

## 7. Resources and authorisation

BM25 and BM25F: CPU only, milliseconds. Dense and hybrid: one embedding per table document and one per distinct query text; measured with the test double on the development workloads, **about 180 requests (at most 16 texts each) and 880 short texts** for the nine standard configurations, more for the parameter-selection grid. The only embedding model is the shared `Qwen/Qwen3-VL-Embedding-2B` (2048 dimensions); every GPU was at 33 to 100 percent utilisation at preflight. The owner authorised the development calls on 2026-12-27; the embedder refuses to send without that authorisation. Parameters were chosen on exposed development material by the pre-registered rule and **are frozen before the independent run**; changing them afterwards is a new freeze. The independent run used them unchanged (§8.1).

## 8. Results

### 8.1 Held-out run with the live embedder (class C, no generative call)

88 independent requests that name required tables (40 extraction, 20 partial, 8 exploratory, 20 relationship-critical; 67 explicit and 21 implicit wording by the runtime's mention detector); **only the first visible message** of each is used, so nothing a later clarification revealed leaks in. Embedder `Qwen/Qwen3-VL-Embedding-2B` on the shared service, parameters from the frozen file (digest `3382f33a4777dd19`, **not re-selected**). Embedding spent: **19 requests** (6 for the 88 questions, 13 single-text expansion queries; 856 lookups answered from the development cache; 0 document requests).

| config | MRR | Recall@5 | complete@10 | **pipeline complete** | explicit (67) | implicit (21) | tokens mean (P95) | irrelevant tables |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| R0 BM25, no graph | 0.970 | 0.887 | 0.864 | 0.761 | 0.761 | 0.762 | 1,769 (2,725) | 2.32 |
| **R0+G the shipped pipeline** | 0.970 | 0.887 | 0.864 | **0.943** | 0.955 | 0.905 | 2,846 (3,891) | 4.53 |
| R1 BM25F, no graph | 0.944 | 0.926 | 0.909 | 0.864 | 0.881 | 0.810 | 1,812 (2,622) | 2.34 |
| R1+G BM25F with graph | 0.944 | 0.926 | 0.909 | **0.966** | 0.970 | 0.952 | 2,780 (3,889) | 4.40 |
| R2 dense, no graph | 0.980 | 0.941 | 0.955 | 0.909 | 0.940 | 0.810 | 2,256 (2,817) | 3.09 |
| R2+G dense with graph | 0.980 | 0.941 | 0.955 | 0.966 | 0.985 | 0.905 | 3,214 (3,928) | 5.32 |
| R3 hybrid, no graph | 0.980 | 0.929 | 0.943 | 0.864 | 0.866 | 0.857 | 2,238 (2,766) | 3.14 |
| **R4 hybrid with graph** | 0.980 | 0.929 | 0.943 | 0.955 | 0.970 | 0.905 | 3,294 (3,930) | 5.50 |

Pipeline complete is the share of requests whose final context pack holds every required table. One request is 1.1 points; one implicit-wording request is 4.8 points.

Paired exact McNemar on pipeline complete (n = 88, discordant counts `a only : b only`):

| contrast | discordant | p | reading |
| --- | ---: | ---: | --- |
| R0+G against R0 (the graph alone) | **16 : 0** | **3.1e-5** | +18.2 points |
| R3 against R0 (hybrid, no graph) | **9 : 0** | **0.0039** | +10.2 points |
| **R4 against R0+G (hybrid over the shipped pipeline)** | 1 : 0 | **1.0** | not distinguishable; +448 tokens (+15.7%), +0.97 irrelevant tables |
| R2+G against R0+G | 2 : 0 | 0.50 | not distinguishable; +368 tokens |
| R1+G against R0+G | 3 : 1 | 0.63 | not distinguishable; −66 tokens (−514 against R4) |

**Primary comparisons.** *Q1* (R4, hybrid with the graph, against R0+G): not distinguishable at 88 requests, at +15.7% tokens. *Q2* (rankers alone, L1): dense and hybrid rank the required tables higher (complete@10 0.955 and 0.943 against 0.864; MRR 0.980 and 0.980 against 0.970); the evaluator did not report a paired test at L1. *Q3* (implicit wording, 21 requests): with the graph all four rankers lie between 0.905 and 0.952, and without it hybrid is highest (0.857 against 0.762); with 21 requests none of these gaps can be told from chance. *Q4* (cost): see §8.3.

**What this says.** Graph assistance and a hybrid ranker **each raise complete coverage over BM25 alone** (16:0 and 9:0). Adding the hybrid ranker on top of the graph showed 1 discordant request against 0 (p = 1.0): **not distinguishable at 88 requests**, at +15.7% context, an embedding dependency on a shared GPU and a query encoding per request. **The aggregates record coverage totals and paired outcomes only, not which tables each configuration recovered, so whether the graph and the hybrid ranker recover the same tables, overlapping tables or different ones is not known.** This is a result about the retrieved context: whether the model then writes correct SQL was not measured here (no generative call). It does **not** show that dense retrieval is useless: the held-out requests are mostly explicit (76%), and a catalogue or workload where the graph does not reach would differ. One embedding model and one frozen setting were tested.

### 8.2 Offline run with a local encoder (class D on exposed material; zero network and zero generative calls; **not pooled with §8.1**)

`BAAI/bge-base-en-v1.5` (768 dimensions, CPU), equal-weight reciprocal rank fusion (k = 60) with no tuning, measured by the evaluator on exposed development scenarios and a masked-question set. These numbers describe how rankers behave on *implicit wording*, which the held-out set contains little of; they are not held-out evidence.

| suite | R0 | R1 BM25F | R1 + graph | R2 dense | R3 hybrid | R4 hybrid + graph |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| implicit wording, 350 scenarios: complete required tables @8 | 0.246 | 0.229 | 0.474 | 0.371 | 0.351 | **0.531** |
| multi-hop questions with relationship evidence removed, 126: complete @8 | 0.127 | 0.135 | **0.643** | 0.159 | 0.159 | 0.635 |

On implicit wording dense beats BM25F at five tables (50:16, p = 3.3e-5) and hybrid beats it again (37:4); the graph then adds the most (R4 against R3, 74:11, p < 1e-6). On the 126 stripped multi-hop questions **the graph is by far the larger effect** (0.135 to 0.643): dense and hybrid raised coverage only from 0.135 to 0.159. Dense alone is **worse** on exact-schema relationship requests (complete@5 0.500 against 0.750, 0:5, p = 0.0625, 20 requests), which hybrid repairs.

### 8.3 Cost

| | R0 BM25 | R1 BM25F | R2 dense | R3 hybrid | graph step |
| --- | --- | --- | --- | --- | --- |
| build (100 documents) | 137 ms | 195 ms | 1.0 s model load + 24 s CPU encode (local encoder); 2.2 s on the shared embedder (development) | R1 + R2 | +1.3 ms |
| index | 2.8 MB peak build | 72 KB postings | 307 KB matrix (768-d) | both | 140 edges |
| query P50 / P95 | 0.30 / 0.47 ms | 0.19 / 0.25 ms | **50.8 / 59.6 ms** on CPU (a dot product is 0.04 ms; the encoding is the cost); about 46 ms on the shared embedder | R1 + R2 + 0.07 ms | +3 to +5 ms (P95 10 to 12 ms) |
| dependencies | standard library | numpy | embedding model | both | none |

Context tokens: §8.1. Dense query latency was measured on a CPU; GPU serving would be lower and was not measured for the local encoder.

### 8.4 Consistency with the development run (§6)

On exposed development material the graph raised pipeline coverage by 16.9 points (0.328 to 0.497) and hybrid with the graph (the frozen settings) added 2.1 points over the shipped pipeline (1.1 at default settings); on the held-out requests the graph added **18.2** points and hybrid added **1.1**. The effects agree; the absolute levels do not (the held-out requests are more explicit and easier), so levels are never compared across the two.

### 8.5 Reading against §5

The case "not distinguishable" occurred **for the graph-enabled pipeline**: ADR-02 is strengthened on cost and dependency, and "dense retrieval is untested" becomes "dense and hybrid are not distinguishable from the shipped pipeline on 88 held-out requests (1:0, p = 1.0) at +15.7% tokens; without the graph hybrid is better (9:0, p = 0.0039)". BM25F is not distinguishable from BM25 once the graph is on (3:1, p = 0.63). These are retrieval-coverage results, not downstream analytical correctness. **The BM25 runtime is unchanged.** The resolution is 88 requests, one embedding model, one frozen setting, mostly explicit wording.
