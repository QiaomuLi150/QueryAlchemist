# Retrieval alternatives (E12): lexical, dense and hybrid schema retrieval

**Status: DRAFT, independent results PENDING.** Dense and hybrid parameters have been set on exposed development material with the live embedder and frozen (§6). The published runtime keeps BM25 whatever this study finds. Dense and hybrid configurations exist only in the evaluator.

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

Any ranker can also be run with the graph on (`R2+G`, `R3+G`). **L1** is the ranking of all tables; **L2** is the context pack the runtime builds from it. Document representation, column selection, budget, anchors, renderer and scope are identical in every configuration; a comparison that changes the document representation is reported as a whole-pipeline alternative, not a ranker comparison. Details, the selection rule and the freeze protocol: [design](SUPPLEMENTARY_COMPARATOR_DESIGN.md) §4.

## 3. Metrics

Table Recall@K · MRR · nDCG@K · complete required-table coverage (L1 and L2) · required-column coverage · explicit against implicit wording · insufficient-context detection (precision and recall of the runtime's flag) · context tokens (mean and P95) · irrelevant tables in the pack · fallback rate · index construction (documents, seconds, bytes) · embedding requests and tokens · query-encoding latency · search latency · end-to-end retrieval latency · client peak memory · GPU snapshot of the conditions.

## 4. Primary comparisons

| # | comparison | primary outcome |
| --- | --- | --- |
| Q1 | R3+G against R0+G (the shipped pipeline) | complete required-table coverage of the final pack, at the token ceiling |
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
| R3+G = R4 | 0.768 | 0.598 | 0.448 | 0.508 | 3,375 |

With the graph on, pipeline coverage by wording: explicit 0.656 (R0+G), 0.602 (R2+G), 0.710 (R3+G); implicit 0.470, 0.483, 0.474. After the pre-registered selection (grid of anchor fraction, dense score and pools; all candidates within the token limit) the chosen settings were R2: anchor 0.7, cosine; R3 and R4: anchor 0.3, z-score, pools 10 and 10, giving pipeline complete 0.503 (R2+G), 0.518 (R3+G and R4) against 0.497 for the shipped pipeline, at 3,425 and 3,355 tokens against 3,181. **What this does and does not say:** on development material hybrid is ahead of BM25 by a few points of complete coverage, mainly on explicit wording, at 5 to 8 percent more tokens; dense alone is level with BM25 and does not help implicit wording once the graph is on (0.483 against 0.470). The gap is small, in-sample and from one embedding model; whether it survives on the independent population is what E12 decides. The frozen settings are in [frozen_retrieval_parameters.json](development_runs/frozen_retrieval_parameters.json) (digest 3382f33a4777dd19).

Cost of dense search here: embedding 100 table documents took 2.2 s; one query encoding about 46 ms; exact search about 0.02 ms; the index of 100 documents of 2048 floats is 0.8 MiB. The run spent 305 embedding requests (48,580 tokens) for the selection, plus 194 requests lost to a caching bug found and fixed on the first run (the command did not save its cache): **499 requests in all** on the shared service.

## 7. Resources and authorisation

BM25 and BM25F: CPU only, milliseconds. Dense and hybrid: one embedding per table document and one per distinct query text; measured with the test double on the development workloads, **about 180 requests (at most 16 texts each) and 880 short texts** for the nine standard configurations, more for the parameter-selection grid. The only embedding model is the shared `Qwen/Qwen3-VL-Embedding-2B` (2048 dimensions); every GPU was at 33 to 100 percent utilisation at preflight. The owner authorised the development calls on 2026-12-27; the embedder refuses to send without that authorisation. Parameters were chosen on exposed development material by the pre-registered rule and **are frozen before the independent run**; changing them afterwards is a new freeze.

## 8. Results (PENDING)

L1 and L2 tables by configuration, by explicit and implicit wording and by number of required tables; the frozen parameter file and its digest; the embedding budget actually spent; cost table. Filled only from the evaluator's own references.
