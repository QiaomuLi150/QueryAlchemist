# Retrieval alternatives (E12): lexical, dense and hybrid schema retrieval

**Status: DRAFT, results PENDING.** The published runtime keeps BM25 whatever this study finds. Dense and hybrid configurations exist only in the evaluator.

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

The same ranker with the graph on and off has an identical L1 ranking and very different L2 coverage, which is why graph assistance is its own switch. **Dense and hybrid rows are not shown: the only runs so far used a test-double embedder (mechanics), whose numbers are not evidence.**

## 7. Resources and what needs authorisation

BM25 and BM25F: CPU only, milliseconds. Dense and hybrid: one embedding per table document and one per distinct query text; measured with the test double on the development workloads, **about 180 requests (at most 16 texts each) and 880 short texts** for the nine standard configurations, more for the parameter-selection grid. The only embedding model is the shared `Qwen/Qwen3-VL-Embedding-2B` (2048 dimensions); every GPU was at 33 to 100 percent utilisation at preflight. **Development calls on it need the owner's authorisation**; the embedder refuses to send without it. Parameters are then chosen on exposed development material by the pre-registered rule and **frozen before the independent run**.

## 8. Results (PENDING)

L1 and L2 tables by configuration, by explicit and implicit wording and by number of required tables; the frozen parameter file and its digest; the embedding budget actually spent; cost table. Filled only from the evaluator's own references.
