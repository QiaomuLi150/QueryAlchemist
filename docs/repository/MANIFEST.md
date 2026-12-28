# Manifest: what is in this repository, and what was left out

## Version 2.0.0

| Path | What it is |
| --- | --- |
| `app/consultation_app.py`, `nl2sql/consultation/`, `nl2sql/retrieval/`, `nl2sql/knowledge/`, `nl2sql/original_db/`, `nl2sql/qa/` | the runtime of version 2.0.0 (frozen at `8c01879`, the independently confirmed correction of the first candidate `7249200`) |
| `nl2sql/knowledge/data/` | the institutional pack (SHA-256 `15a41e58…`; the independently evaluated pack was `3ca039c9…`), its manifest and compression report |
| `evaluation/original_assets/` | the original synthetic database fixture and its hash |
| `scripts/build_knowledge.py`, `nl2sql/knowledge/construct/` | the offline knowledge construction |
| `evaluation/live/` | the live qualification drivers, pre-registrations and deviations |
| `evaluation/receipts/final_milestone/` | publication-safe aggregate receipts |
| `evaluation/tools/{final_claims,make_final_figures,experience_retrieval_diagnostics}.py` | the evidence matrix, figures and offline diagnostics |
| `docs/SYSTEM_DESIGN.md`, `docs/ARCHITECTURE_DECISIONS.md`, `docs/articles/` | design documentation |
| `docs/design/`, `docs/evaluation/EVALUATION_OVERVIEW.md`, `docs/demo/DEMONSTRATION_GUIDE.md` | the design story, requirement-to-evidence map, weaknesses and proposed future design, evaluation overview, quick start and demonstration guide |
| `docs/repository/`, `evaluation/tools/{runtime_dependency_map,check_docs}.py` | repository inventory, runtime dependency map (generated and checked), restructuring plan, overhaul report |
| `figures/architecture/`, `evaluation/tools/make_architecture_diagrams.py` | the six architecture diagrams and their generator |
| Left out | the evaluation datasets (hashes only), raw live records (prompts, model replies, dataset text), the independent evaluation's sealed material |

Reading paths: [README.md](../../README.md), then [docs/SYSTEM_DESIGN.md](../../docs/SYSTEM_DESIGN.md), then [docs/articles/](../../docs/articles/README.md), then [docs/evidence/FINAL_CLAIMS.md](../../docs/evidence/FINAL_CLAIMS.md).

## v1.x

The application under `app/` and `nl2sql/` are no longer byte-identical to the frozen V1.2.1 runtime (commit `fdd33505765ec67db6b374878a905a2c0ecc652a`). Version 1.3.0 on `main` adds a lint-only cleanup (unused imports and variables removed in 19 files, no behaviour change) and an operator guard in `nl2sql/consultant/consultant.py` (a plan column whose own words ask to divide one column by another is stopped instead of being given another operator). The release tag `v1.2.1-research-prototype` is **byte-identical** to the frozen commit; the file hashes in [`RELEASE_IDENTITY.json`](../../RELEASE_IDENTITY.json) are those of the frozen commit. After version 1.3.0 the consultant package `nl2sql/m22/` was renamed `nl2sql/consultant/` and the top-level `eval/` modules moved to `evaluation/experiments/`, with no change to their code beyond import paths.

## Reading paths

- **Two minutes:** [README.md](../../README.md) (problem, contributions, architecture, results, articles, repository map), then [docs/demo/APPLICATION_WALKTHROUGH.md](../../docs/demo/APPLICATION_WALKTHROUGH.md).
- **Ten minutes:** [docs/articles/](../../docs/articles/) (four write-ups, each answering one technical question), [demo/transcripts/](../../demo/transcripts/) (four scripted demonstrations), [docs/LIMITATIONS_AND_BOUNDARIES.md](../../docs/LIMITATIONS_AND_BOUNDARIES.md), [docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md](../../docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md), [docs/related-work/](../../docs/related-work/), [docs/evidence/CLAIM_MATRIX.md](../../docs/evidence/CLAIM_MATRIX.md), [figures/](../../figures/).
- **Inspect and reproduce:** [docs/REPRODUCE.md](../../docs/REPRODUCE.md), [evaluation/](../../evaluation/README.md) (harness, raw receipts, reports), [tests/](../../tests/) (the offline suite), [docs/evidence/EVALUATION_REGISTER.md](../../docs/evidence/EVALUATION_REGISTER.md). [docs/README.md](../../docs/README.md) groups every document by purpose.

## What is here, by purpose

| purpose | where |
|---|---|
| essential application code | `app/`, `nl2sql/`, `demo/fixture.json` (synthetic fixture), build configuration |
| reproducibility infrastructure | `tests/`, the `scripts/` that the tests import, and `evaluation/` (`experiments`, the milestone modules that the tests import; `harness`, `ep1`, `live_runners`, `workload`, `l1_harness_v3`, `l2_harness_v2`, `tools`, raw receipts in `evidence` and `receipts`, `data`) |
| representative demonstrations | `demo/` (`run_demos.py` and its transcripts), `docs/demo/` (application walkthrough, sanitized screenshot crops and panels, journey receipts), `figures/` (eleven figures with their verification receipt, and two README excerpts of verified figures in `figures/readme_excerpts/`) |
| documentation and evidence for readers | `docs/` (architecture, decision records, authorization boundary, articles, evaluation report, related work, evidence register, claim matrix) and `evaluation/reports` |

## Left out

This repository is a curated public copy. The main categories not published:

- per-milestone development records, scripts and evaluation modules of earlier stages, and documents tied to earlier layouts or superseded by the four articles;
- large generated outputs of runs (delivered dataset copies, exports and workspace state); the scorecards and run records carry the outcomes;
- raw logs, receipts and host snapshots that embed local paths, command lines or other users' processes: excluded, never edited;
- working documents of the release and review process;
- restricted evidence stubs whose publication permission is unresolved;
- the held-out reference datasets, which the implementers never opened and which are not distributed;
- the independent reviewer's full audit narrative and findings, which are internal review material. An extract of the verified values is shipped (`evaluation/evidence/independent_review/AUDIT_VERIFIED_VALUES.json`), and the qualifiers the audit required are carried into the evaluation report, the register and the claim matrix.

Nothing was modified to hide anything: receipts are copied byte for byte or excluded; code and prose carry only the path and role-name rewrites listed in [docs/release/SANITIZATION_SUMMARY.md](../../docs/release/SANITIZATION_SUMMARY.md).

## Licence, and what was not run

The repository is licensed under the Apache License 2.0 ([LICENSE](../../LICENSE)). The sealed paired evaluation and the complete-workflow concurrency replay were run, and their receipts, including the stopped first attempts, are shipped. The optional 16-client serving replay was deferred and is described only as not run.
