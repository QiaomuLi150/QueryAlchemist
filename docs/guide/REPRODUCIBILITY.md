# Reproducibility guide

> [!NOTE]
> **Historical (v1.x).** This page describes the earlier seven-table consultant (`app/consultant_app.py`, `nl2sql/consultant/`) evaluated on a Home Credit-style synthetic sample. It is kept for the record and for reproducing v1.x results. The current system is described in [the system design](../SYSTEM_DESIGN.md).

What an engineer who has only this repository can reproduce, what needs more than the repository, and what is restricted. Every claim in EVALUATION_REPORT.md *(research archive, not in this repository)* falls into one of the three groups below.
Do not read this page as saying every historical evaluation is publicly reproducible: it is not.

All commands run from the repository root after the install in [INSTALL.md](INSTALL.md). Nothing here uses a provider, embeddings or a GPU unless stated.

*Scope.* This guide was written for the clean-source distribution of the research archive that preceded this repository, and covers the question-answering engine and the M26-F mechanism. It refers to some files, tags and tools that are not part of this repository (marked, or listed as restricted below). For the V1.2.1 consultant and its evaluation, [../REPRODUCE.md](../REPRODUCE.md), organised by tier, is the reference.

## A. Reproducible from this repository alone

| Claim | Command | Expected | Class |
|---|---|---|---|
| The offline test suite passes | `make test` | 1,890 collected on `main` (1,875 at the V1.2.1 release tag (`v1.2.1-research-prototype`)); all but 3 pass, and those 3 are skipped for documented reasons ([../REPRODUCE.md](../REPRODUCE.md), tier 0) | DEV |
| The M26-F mechanism tests | `python -m pytest -q tests/test_m26f.py` | 86 passed | DEV |
| The release scenarios replay (supported calculation; typed recovery; wrong-column limitation) | `python -m pytest -q tests/test_release_scenarios.py` | 4 passed | DEV |
| The 31-case control matrix on the frozen successor | `PYTHONPATH=. python evaluation/experiments/m26f/matrix.py out.json` then `python evaluation/experiments/m26f/summarize.py m25.json out.json summary.json` | A: 20 first plans preserved, 8 held, 3 wrong and not held; C: 30 oracle-matching, 1 withheld; 92 model calls | DEV |
| The same matrix on frozen M25 (comparison; needs the `m25-public-candidate` tag of the research archive, which is not in this repository) | `W=$(mktemp -d); git archive m25-public-candidate nl2sql tests evaluation/experiments/m25 evaluation/experiments/m22_4 evaluation/experiments/m26f \| tar -x -C $W; (cd $W && PYTHONPATH=. python evaluation/experiments/m26f/matrix.py m25.json)` | A: 18 preserved, 1 held, 12 wrong and not held; 92 model calls | DEV |
| Structured-output schemas compile under the served grammar backend (no inference) | `evaluation/experiments/m26f/structured_outputs/dump_schemas.py` (needs a local vLLM 0.28.0 install and tokenizer files) | 18 of 18 probes OK | DEV |
| Browser journeys A, B, C | `PYTHONPATH=<playwright site-packages> python scripts/release/journeys.py "$PWD" out <chromium> A B C` | exit 0; screenshots and `result.json`. Not runnable from this repository as distributed: it needs `scripts/m22_2_dr/common.py` (and, for B, `scripts/m26f/browser_contract.py`) from the research archive, and Journey C's first scripted reply predates the current refusal ([walkthrough](../demo/APPLICATION_WALKTHROUGH.md)) | BROWSER |
| The release scenarios, the 31-case control matrix, the browser journeys and the interactive demonstration | see the rows above | these use only the synthetic lending database that the code generates; they do **not** need any of the restricted artifacts below | DEV / BROWSER |

The matrix refuses to run a period case if the fixture has no record exactly on the boundary it uses. Run the M25 comparison from a `git archive` export, not the live checkout, and do not edit `nl2sql/` or `app/` while a run uses it.

*Note on test failures.* In the private development tree the full suite once recorded four failures that depend on the host environment (`test_m74` once, `test_offline` three times). The GitHub Actions run of this repository (embedded PostgreSQL, no model) reports 1,872 passed and 3 skipped, with no failures.

## B. Reproducible with something you must supply

| Claim | You must supply | Notes |
|---|---|---|
| A real model's proposals in the consultant | An OpenAI-compatible endpoint with JSON-schema output (evaluated: Qwen3.8-27B-INT4 on vLLM 0.28.0, 16,384-token context) | Accuracy will differ from anything reported here; none is claimed |
| The Home Credit variant of the fixture | The public Home Credit Default Risk CSV files, under their own terms: `M22_CSV_DIR` | Not redistributed |
| Exact prompt-token counts in Track B | A local tokenizer directory: `QA_TOKENIZER_DIR` | Otherwise an approximate counter is used |
| The offline studies **Track A, B and C** | Their scripts (`scripts/track_a_calibrate.py`, `scripts/track_b_context.py`, `scripts/track_c_verify.py`) and the restricted artifacts they read, none of which this repository distributes: see the table *Offline studies and the artifacts they need* below | **Not reproducible from this repository.** The `make eval-offline*` targets were removed with the scripts. The historical tables are reported in `docs/guide/SQL_ENGINE.md` and `docs/EVALUATION.md` *(research archive, not in this repository)* |
| The Phase E style live driver on your own workload | A model endpoint and your own task bundle: `scripts/diag_live.py` | The original task packets are not included |

## C. Restricted: not reproducible from this repository

| Evidence | Why it cannot be released or rerun | What is released instead |
|---|---|---|
| Paired LIVE ablation B0-B3 (48 positions) | The sealed independent scorer, protected references, role mappings and raw model responses are held by the reviewers and the maintainer. The B0-B3 variants are private commits | Aggregate report and per-task tables (`docs/evidence/paired_live/REPORT.md`, `TABLES.md`: research archive, not in this repository), identities, resource ledgers' totals |
| Blind SQL-engine workloads (42-, 36-, 36-, 36-, 50-task) | Held out of the repository | Aggregate tables and the method in `docs/EVALUATION.md` *(research archive, not in this repository)* |
| The reviewers' reports and the paired LIVE report as files (`docs/evidence/`) | Authored by the reviewers and the maintainer; permission to publish is unresolved | Stubs with the original file names, sizes and SHA-256 in the clean-source distribution; the verbatim files are in the repository and the lean/full packages. `check_claims.py` reports the dependent claims as *source not distributed*, not as verified |
| Independent M25 and M26-F reviewer controls | Reviewer-authored; the 22 exposed controls are now known to the developer and must not be reused as fresh evidence | Summary tables in the report; the developer-authored 31-case matrix is shipped |
| Model-facing prompt bodies and wire captures | Held by the maintainer only; not retained by the LIVE broker for the paired run | none |
| Phase E raw traces | Include model replies; kept with the development record | `docs/m22_4/PHASE_E_REPORT.md` *(research archive, not in this repository)* |
| The four restricted files above and the Track B embedding cache (`eval/trackB/emb_cache.*`) | Model-output terms, gold-set generation and cache provenance are not established (`release/DATA_PROVENANCE.md` of the research archive; see also [../DATA_PROVENANCE.md](../release/DATA_PROVENANCE.md)) | Kept in the private research archive; the tables derived from them are reported in prose |
| A real-model run of the M26-F mechanism | Not done (zero LIVE inference after the paired run) | none; this is a stated gap |

## Offline studies and the artifacts they need

Four files with unresolved publication permission (unresolved as of 2026-12-18), and the embedding cache whose producing model is unrecorded, are **not** in this repository. They are kept, with their hashes, in the private research archive. Which commands of the research archive read them:

| Command | Reads | In the clean-source distribution |
|---|---|---|
| Tracks A, B and C (`scripts/track_a_calibrate.py`, `track_b_context.py`, `track_c_verify.py`) | `eval/e2e30/bundle.json`, `eval/relcritical/bundle.json`, `eval/synthetic/gold_sample_300.json`, `eval/runs/graph-e2e/summary-01.json`, `eval/trackB/emb_cache.*` | not runnable here: the scripts and these inputs are not distributed |
| `scripts/diag_live.py prepare/run` with the documented example bundles | `eval/e2e30/bundle.json` or `eval/relcritical/bundle.json` | stops; supply your own task bundle in the same format (the driver is unchanged) |
| `tests/test_diag_live.py`, 2 of 4 tests | `eval/e2e30/bundle.json` | **skipped, explicitly, only when the file is absent** (reason string names it); they run unchanged when the original fixture is present |
| `scripts/prepare_relcritical.py` | `eval/e2e30/bundle.json` and the full gold set (never shipped) | script not distributed |
| `scripts/prepare_e2e30.py`, `scripts/sample_gold.py` | the full gold set only (never shipped, `QA_GOLD_FULL`) | scripts not distributed |

Everything else (the test suite apart from those two skips, `make smoke`, `make lint`, the demonstrations, the control matrix, the browser journeys) works without them.

## What "frozen" means here

Every reported experiment names the commit it ran. Those commits and tags are preserved. This release candidate adds documentation, inventories, demonstration tooling and one test file on top of
`m26f-public-candidate` and changes **no** file under `nl2sql/` or `app/` (checked by `release/verify_release.py` of the research archive, which is not in this repository).

## Determinism and variability

- Offline tests and the matrix use a scripted model and a fixed synthetic seed: they are deterministic.
- LIVE results used one generation per arm and task at temperature 0 on a shared server; a rerun can differ.
- The browser journeys depend on Streamlit's rendering; the scripts wait for each state and fail with a screenshot (`failed.png`) when it does not appear.
