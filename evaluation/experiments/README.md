# evaluation/experiments/

Experiment modules from development milestones, kept because the offline tests import them (for example `tests/test_m22_4.py`, `tests/test_m25.py` and `tests/test_m26f.py`). They are not part of the application, and they are not the evaluation reported in the README. Until version 1.3.0 they lived in a top-level `eval/` folder.

**Looking for the evaluation?** The harnesses, the sealed workload, the raw receipts and the report generators are in the rest of [`evaluation/`](../README.md).

| folder | what it holds |
|---|---|
| `m22_4/` | Statement-log studies of authorization and non-interference, trusted computation against an oracle, requirement binding, paired timing, and replays of the reviewer's probes |
| `m25/` | Evidence for the analytical output contract: projection, typed intervals, clarification and authorization recovery |
| `m26f/` | The control matrix of the grounded intent contract, its cost receipt, the prompt budget and receipt comparison |
