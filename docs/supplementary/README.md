# Supplementary system-design study (E11 to E16)

An evaluator-engineering deliverable. **It changes nothing in the published system** (v2.0.0: runtime commit `8c01879`, pack `15a41e58…`); the evaluator lives in `evaluation/supplementary/` and the independent evaluator runs every live comparison. No result exists yet: results sections are marked PENDING.

| document | what it is |
| --- | --- |
| [SUPPLEMENTARY_COMPARATOR_DESIGN.md](SUPPLEMENTARY_COMPARATOR_DESIGN.md) | the frozen design: every configuration, what is held constant, what is derived, applicability, interface instructions, commands, resources, isolation limitations |
| [SUPPLEMENTARY_COMPARATOR_MANIFEST.json](SUPPLEMENTARY_COMPARATOR_MANIFEST.json) | machine-readable: identity, configuration digests, evaluator file hashes, commands, applicability matrix, limitations |
| [SUPPLEMENTARY_COMPARATOR_TEST_REPORT.md](SUPPLEMENTARY_COMPARATOR_TEST_REPORT.md) | the harness's own tests, smoke run, defects found while building it, what is not covered |
| [SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md](SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md) | evidence structure: the chain from motivation to failure modes, evidence classes, decision map with code anchors, complexity, analysis rules fixed in advance |
| [INCREMENTAL_ARCHITECTURE_ANALYSIS.md](INCREMENTAL_ARCHITECTURE_ANALYSIS.md) | E11 and E15 (draft, results pending) |
| [RETRIEVAL_ALTERNATIVES.md](RETRIEVAL_ALTERNATIVES.md) | E12 (draft, results pending) |
| [GRAPH_SERVICE_EVALUATION.md](GRAPH_SERVICE_EVALUATION.md) | E13 (draft, independent results pending; deterministic observations recorded) |
| [WORKLOAD_EFFICIENCY_REPORT.md](WORKLOAD_EFFICIENCY_REPORT.md) | E14 (draft, live results pending; deterministic replay recorded) |
| [development_runs/](development_runs/README.md) | the recorded deterministic runs the drafts cite |

Run `python -m evaluation.supplementary --help` from the repository root. The harness never reaches a model on its own: the only live command refuses without `--authorized-by`.
