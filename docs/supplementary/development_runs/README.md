# Development runs

Deterministic runs of the evaluator's own commands on **exposed development material** (Dataset A, the development split of Datasets B and C) or on controls built from the declared graph and the shipped templates. **They are not held-out evidence and not outcomes of the study**; they show the harness works and record properties of the published runtime that the independent evaluator will meet. No model call and no embedding call was made. Each file begins with `_run`: the command, the runtime commit, the pack digest, the date.

| file | command (from the repository root) | what it is |
| --- | --- | --- |
| `graph.json` | `python -m evaluation.supplementary graph-dev --out graph.json` | E13: discovery G0 to G3 on 550 cases (paired), validation variants V0 to V4 on 170 controls, scope probes, graph scale |
| `reuse.json` | `python -m evaluation.supplementary reuse-replay --out reuse.json` | E14: 720 constructed requests, mixtures 0 to 100 percent, environment controls, oracle correctness, hit path against cold path |
| `state.json` | `python -m evaluation.supplementary state-replay --out state.json` | E15: stale approval and stale artifacts, versioned against history-only behind the outer boundary |
| `retrieval_lexical.json` | `python -m evaluation.supplementary retrieval-dev --embedder synthetic --out retr.json` (lexical rows only) | E12 baseline: BM25 and BM25F with and without graph services on 650 cases. **Dense and hybrid rows are deliberately not recorded**: that run used a hashing test double, whose numbers are mechanics only |
| `scale_clustered.json`, `scale_random.json` | `python evaluation/supplementary/scaleprobe.py --dim 2048 --sizes 100,1000,5000,20000 --queries 30 --structure clustered\|random` (Anaconda interpreter, which has faiss) | dense search mechanism cost on synthetic vectors; not retrieval quality, not a production vector database |

Environment of the runs: the runtime's offline environment (a disposable PostgreSQL with the original database), `QA_ORIGINAL_ASSETS_DIR` pointing at the exposed development assets. Timings are single-machine and vary between runs; counts and rates are deterministic, except approximate-index (HNSW) recall, because faiss graph construction is multithreaded.
