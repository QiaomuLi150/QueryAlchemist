# evaluation/

The harnesses, the sealed workload, the raw receipts and the report generators that the evaluation rests on. Read the [evaluation report](../docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md) (methods, results by evidence mode, threats to validity) and the [evaluation register](../docs/evidence/EVALUATION_REGISTER.md) (one entry per experiment, with its evidence class and denominators) first; this folder is what they rest on. [REPRODUCE.md](../docs/REPRODUCE.md) says which parts rerun offline and which need a model server or a restricted fixture.

| folder | what it holds |
|---|---|
| `harness/` | The offline experiments, run with a scripted model: the data-plane study E-P2 (`ep2_dataplane.py`, `run_ep2.sh`, negative controls for its correctness check) and the control-plane concurrency study E-P3-A (`ep3a_control_plane.py`, `run_ep3a.sh`), with their report generators and the CPU-method validation |
| `workload/` | The sealed workload of the paired comparison E-P1 (24 consultations, 20 of them supported): the workload, its commitment hashes, the comparator specification, the scoring protocol and the reviewer's reference-validation receipt. The held-out references are not distributed |
| `ep1/` | The direct text-to-SQL comparator, the scoring interface and the self-test of E-P1 |
| `live_runners/` | Runners that drive a live model: the paired comparison (`ep1_live_runner_v2.py` and its post-run scorer) and the complete-workflow concurrency replay E-P3-C (`ep3c_live_runner*.py`). Each needs a model endpoint you provide |
| `l1_harness_v3/`, `l2_harness_v2/` | The application-level harness (L1: the analyst's side of a consultation against the real application object, with a resource ledger) and the serving benchmark L2-A and concurrent application workflows L2-B. Live runs are opt-in flags |
| `evidence/` | Raw receipts of every reported run (`ep2/`, `ep3a/`, `live/ep1/`, `live/ep3c/`, `live/l2a/`, `live/l2b/`) and the extract of the independent audit's verified values (`independent_review/`). Receipts are copied byte for byte |
| `receipts/` | Validation receipts for the CPU method and for the correctness check's negative controls |
| `reports/` | The reports of the offline studies (E-P2, E-P3-A) and the E-P1 harness readiness report |
| `data/` | `NUMBERS.json` and `figure_data.json`: the values the figures and the first-edition articles are generated from |
| `experiments/` | Experiment modules from development milestones (`m22_4/`, `m25/`, `m26f/`) that the offline tests import; [its README](experiments/README.md) says what each holds |
| `tools/` | Generators and checks: `check_article_trace.py` (the revised articles against their evidence trace), `verify_figures.py` (figure accuracy against the raw receipts), `build_articles.py` (the first edition), `build_register.py` and `claim_matrix.py` (the evaluation register and claim matrix in `docs/evidence/`) |

Version suffixes (`l1_harness_v3`, `l2_harness_v2`, `ep1_live_runner_v2`) mark successive versions of a harness; the stopped or corrected earlier attempts are listed in the register and the report. The reports, budgets and first-attempt results in this folder are kept as they were written when the runs were made: they use the project's decision labels (for example "owner decision D-07") and cite table files of the research archive that are not distributed.
