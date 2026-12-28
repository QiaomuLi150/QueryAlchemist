# Reproducing QueryAlchemist

This guide covers **version 2.0.0**, the corrected candidate (runtime commit `8c01879`, institutional pack SHA-256 `15a41e581e13bd4ea780c9236b5de4cd793cb103439e11a51949376ffae4e20d`; identities in [release/PUBLICATION_PREPARATION.md](release/PUBLICATION_PREPARATION.md)). The independently evaluated candidate was commit `7249200`, tree `97dee2f1`, pack `3ca039c9e32c364e5a8113054176578841056498a2c7fce6979d8f63937b0abe`; to reproduce its pack, check out that commit. The v1.x reproduction tiers follow at the end, as history.

## 1. Environment

| Need | Version used | Notes |
| --- | --- | --- |
| Python | 3.12.3 | `requirements.txt` pins the runtime; `requirements-dev.txt` adds pytest and ruff |
| PostgreSQL | 16.2, embedded via `pgserver` 0.1.4 | started per process on a private Unix socket; no system PostgreSQL needed |
| Model (optional) | any OpenAI-compatible endpoint with strict `json_schema` output | development runs: Qwen3.8-27B bfloat16 on vLLM 0.28.0, 16,384-token window |
| Figures (optional) | matplotlib >= 3.5 (Python >= 3.9) | `evaluation/tools/make_final_figures.py` imports nothing from the repository |
| Resources | CPU only for everything offline | the offline suite took about 15 minutes on a shared 256-core host; the pack build about 45 s; the Streamlit page loads the database in a few seconds |

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
```

## 2. The original database

The authoritative fixture is `evaluation/original_assets/synthetic_credit_database_100_tables.json`: 100 tables, 950 columns, 10,000 rows, 140 foreign keys, seed 20261121, SHA-256 `69c9b278…` in `SHA256SUMS`. It is never regenerated or edited, and a file that differs is refused.

```bash
python -m nl2sql.original_db.loader --report load.json      # disposable PostgreSQL, load, verify identity before and after, tear down
```

The generator script that produced the fixture has not been recovered and verified (registered SHA-256 `72dc1e6d…`). `evaluation/original_assets/check_generator.py` compares a supplied copy with the fixture. Until then, no equivalence between any generator and the fixture is claimed; the fixture itself is the reproduction basis.

## 3. The institutional knowledge pack

The shipped pack is `nl2sql/knowledge/data/`. Rebuilding it needs the four evaluation files. They are not redistributed (Datasets B and C hold reserved goals and answers), and their hashes are in `nl2sql/original_db/identity.py`.

```bash
export QA_ORIGINAL_ASSETS_DIR=/path/to/the/four/evaluation/files     # hashes verified on read
python scripts/build_knowledge.py --out /tmp/pack                    # about 45 s, no model, disposable PostgreSQL
sha256sum /tmp/pack/institutional_pack.json                          # 15a41e581e13bd4ea780c9236b5de4cd793cb103439e11a51949376ffae4e20d (the evaluated pack, at 7249200, is 3ca039c9…)
cmp /tmp/pack/MANIFEST.json nl2sql/knowledge/data/MANIFEST.json      # identical; CORPUS_REPORT.json differs only in elapsed_s
```

`--holdout-family B:<topic>:<type>` builds a development-qualification pack without the named topics.

## 4. Running the application

```bash
python -m streamlit run app/consultation_app.py                                   # scripted demo model (not a language model)
NL2SQL_LLM_URL=http://host:port/v1 NL2SQL_LLM_MODEL=name python -m streamlit run app/consultation_app.py
```

| Setting | Default | Meaning |
| --- | --- | --- |
| `NL2SQL_LLM_URL`, `NL2SQL_LLM_MODEL` | unset → scripted demo model | the endpoint and served model name |
| `NL2SQL_LLM_TIMEOUT` | 230 s on this page (library default 90 s) | per-attempt client timeout; the 240 s turn deadline still bounds every attempt |
| `NL2SQL_LLM_RETRIES` | 2 | transient failures only, never after a timeout, never past the deadline |
| `QA_STATEMENT_TIMEOUT_MS` | 15000 | database statement timeout of an approved run |
| `QA_ROW_CAP` | 1000 | rows published at most (truncation is reported) |
| sidebar switches | both on | experience references; verified-template reuse |

The turn limits (240 s deadline, 4 model calls, 6 retrieval operations, 1 repair) are constructor arguments of `Consultation` and are not environment settings.

## 5. Tests and checks

```bash
make test                                                      # offline suite; 2,186 passed, 3 skipped, 1 expected failure on the corrected candidate (2,134 on 7249200)
QA_ORIGINAL_ASSETS_DIR=... make test                           # also runs the asset-dependent tests
QA_ORIGINAL_ASSETS_DIR=... python -m pytest evaluation/supplementary/tests -q   # the supplementary evaluator's 109 tests (not part of make test); 108 need only the offline environment, one needs the assets (see docs/supplementary/SUPPLEMENTARY_COMPARATOR_TEST_REPORT.md)
make lint
python evaluation/tools/final_claims.py --check                # every recomputable claim against the shipped pack and receipts
python evaluation/tools/check_article_trace.py                 # the v1.3.0 article trace (historical)
python site/build.py                                           # the article site; fails on any broken link (needs markdown-it-py)
```

## 6. Evaluation commands

| What | Command | Needs |
| --- | --- | --- |
| Schema-retrieval diagnostics (Stages 1-2) | `python evaluation/tools/retrieval_diagnostics.py` | assets |
| Experience-retrieval diagnostics (offer rule, playbook cues) | `python evaluation/tools/experience_retrieval_diagnostics.py --out FILE` | assets |
| Live development qualification (D0/D1/D2) | `python evaluation/live/final_campaign.py --out DIR --url URL` (pre-registration: `evaluation/live/PREREGISTRATION_FINAL.md`) | assets, a model |
| Its summary | `python evaluation/live/summarize_final.py --q DIR --r DIR --s DIR --out FILE` | the run directories |
| Revision smoke, Streamlit smoke | `python evaluation/live/final_s4.py --out DIR`, `python evaluation/live/run_streamlit_final.py --out DIR` | a model |
| Figures | `python evaluation/tools/make_final_figures.py` | matplotlib |
| Evidence matrix | `python evaluation/tools/final_claims.py` | — |
| Architecture diagrams (generate, check) | `python evaluation/tools/make_architecture_diagrams.py [--check]` | matplotlib >= 3.5, **not** in `requirements-dev.txt` (install it separately) |
| Runtime dependency map (generate, check) | `python -I evaluation/tools/runtime_dependency_map.py [--check]` | — (static, imports nothing) |
| Documentation links, claim ids, cited tests | `python evaluation/tools/check_docs.py` | — |

Live results cannot be reproduced exactly: the server was shared and decoding was not deterministic across runs. The aggregate receipts are in `evaluation/receipts/final_milestone/`; message text and dataset content are not published.

## Historical: reproduction of the v1.x results (v1.2.1, v1.3.0)

The tiers below reproduce the earlier seven-table consultant's results. They do not involve the final candidate.

Everything offline reproduces on one machine with Python 3.12 and no network, GPU or model server. Versions used for all recorded results: Python 3.12.3; PostgreSQL 16.2 (embedded via `pgserver` 0.1.4); `psycopg` 3.3.9; `pandas` 3.1.1; `numpy` 2.5.5; `psutil` 7.2.2; `sqlglot` 30.33.0; `streamlit` 1.67.0; `pytest` 9.2.0; `jsonschema` 4.26.0. Install `requirements.txt` and `requirements-dev.txt` into a fresh virtual environment. Figures need only the standard library plus an optional headless Chromium for PNG output.

Hardware of the recorded runs: one shared 256-CPU / 2 TB host, 30 cores pinned for the benchmarks; its load average was read at stage boundaries in the data-plane run (26.96 to 33.87) and before and after each cell in the control-plane run (one-minute 31.07 to 64.01); see [`evidence/ERRATUM_HOST_LOAD.md`](evidence/ERRATUM_HOST_LOAD.md). Absolute times differ on other hosts; digests, counts, correctness and the shapes of the curves should not.

The application (`app/`, `nl2sql/`) at the V1.2.1 release tag (`v1.2.1-research-prototype`) is byte-identical to the frozen commit `fdd33505765ec67db6b374878a905a2c0ecc652a`; `RELEASE_IDENTITY.json` lists the SHA-256 of every file of that commit and the evaluation harness refuses to run if one differs. `main` (version 1.3.0) differs from them: a lint-only cleanup of 19 files and an operator guard in `nl2sql/consultant/consultant.py` (which changes behaviour: a plan column asking to divide one column by another is stopped), so run the evaluation harness from the source archive of the release tag `v1.2.1-research-prototype` (the ZIP or tarball on the release page), not from `main`. Use the archive, not a git checkout of the tag: inside a git checkout the harness checks for the private frozen commit itself and refuses to start.

| tier | what it reproduces | command (from the repository root) | time on the recorded host | needs |
|---|---|---|---|---|
| 0 | the offline test suite (1,890 collected on `main`, 1,875 at the V1.2.1 release tag (`v1.2.1-research-prototype`); all but 3 pass, and those 3 are skipped for documented reasons: two need a restricted fixture and one needs an acceptance generator that is not included) | `ls tests/test_*.py > /tmp/all.txt && split -n l/6 -d /tmp/all.txt /tmp/sh_ && for f in /tmp/sh_0?; do pytest -q -p no:cacheprovider $(cat $f) & done; wait` | 25-260 s per shard in parallel | Python env, embedded PostgreSQL |
| 0b | demonstration scenarios D1-D4 (transcripts are regenerated byte-identically) | `python demo/run_demos.py` | about 1 minute | same |
| 1a | E-P2 data plane | `bash evaluation/harness/run_ep2.sh` (builds, runs and drops one tier at a time; set `EP_SCRATCH` to a local disk with 10 GB free and optionally `EP_CORES`); smoke: `python evaluation/harness/ep2_dataplane.py build --tier 10k` then `... run --tier 10k --reps 1 --out out.jsonl` | 63 min (10 K and 100 K tiers alone: 6 min) | 30 cores recommended, 8 GB RAM |
| 1b | E-P3-A control plane | `bash evaluation/harness/run_ep3a.sh`; smoke: `python evaluation/harness/ep3a_control_plane.py --plan quick --out out.jsonl --applicants 1000` | 67 min (smoke: 2 min) | same |
| 1c | measurement validation | `python evaluation/harness/validate_cpu.py ...`, `python evaluation/harness/negative_controls_ep2.py out.json` | 1 min | same |
| 2 | evaluations that need a model endpoint (E-P1 paired comparison, E-P3-C complete-workflow concurrency, the earlier provider-only replays) | `evaluation/live_runners/` (the runners as executed, with local paths rewritten), `evaluation/l1_harness_v3/`, `evaluation/l2_harness_v2/`; an OpenAI-compatible endpoint serving the same model class (window 16,384, exact tokenizer directory in `QA_TOKENIZER_DIR`) is required, and each runner refuses to start without its commitment and stops on token-parity, server, restricted-read or budget guards. **The held-out reference datasets of E-P1 are not distributed**, so the post-scoring scripts are included for inspection only | hours | a model endpoint that you provide; not runnable from this repository alone |
| 3 | tables, register, claim matrix, the first-edition articles (`docs/articles/first_edition`, historical), the evaluation report and figures from the shipped receipts, no run. The revised articles in `docs/articles` are edited text; `python evaluation/tools/check_article_trace.py` checks them against their evidence trace (see `docs/articles/EDITORIAL_WORKFLOW.md`) | `python evaluation/tools/build_data.py && python evaluation/tools/make_figures.py && python evaluation/tools/make_qb_figure.py && python evaluation/tools/make_article_excerpts.py && python evaluation/tools/article_diagrams.py && python evaluation/tools/make_editorial_figures.py && python evaluation/tools/write_captions.py && python evaluation/tools/verify_figures.py && python evaluation/tools/build_register.py && python evaluation/tools/claim_matrix.py && python evaluation/tools/build_articles.py` | about 1 minute | standard library; cairosvg and Pillow (`requirements-optional.txt`) for the PNG and PDF figures; the Inter font for figure layouts that match the shipped ones |

Checks a reader can run on any tier-1 output: every delivered dataset's digest equals the oracle (`digest_ok` in each record); `python evaluation/tools/verify_figures.py` reports 0 failures (335 checks at v1.3.0; read-only, `--write` refreshes `figures/FIGURE_VERIFICATION.json`: pixel-to-data inversion, recomputation of values from the raw records and ledgers with separate code, stack sums, labels, ranges), and `python evaluation/tools/make_editorial_figures.py --check` (read-only, standard library) verifies the numbers drawn in the editorial chart `figures/editorial/fig11`, which `verify_figures.py` does not cover, against the derived-metrics module and `docs/evidence/DERIVED_METRICS_QB_V130.md`; regenerated tier-3 data, tables, register, claim matrix, evaluation report and first-edition articles are byte-identical to the shipped ones, and `python evaluation/tools/build_articles.py --check` verifies the last two without writing anything (the two v1.3.0 cross-references in the V1.2.1 report are literal text in its source, `docs/evaluation/src/`, not values derived from receipts). **The figure images are not byte-reproducible across machines; the rest of tier 3 is.** Measured on a clean clone with Python 3.12.3, cairosvg 2.9.1 and Pillow 13.0.0 on a host without the Inter font (`evaluation/tools/diagram.py` measures text with the Inter files in `/usr/share/fonts/opentype/inter/`, and the figures name Inter first), running every generator of this tier including `make_article_excerpts.py` and `article_diagrams.py`: the data, captions, register, claim matrix, evaluation report and first-edition articles (14 files) and every plotted-values file (`figures/*.points.json`) regenerated byte for byte, as did the SVG of six measurement figures and the SVG and PNG of the three editorial figures. 89 files differed, and each difference is explained. 23 SVGs have the same words in the same order and different geometry (label wrapping, box sizes and margins are decided from the font's measured widths), and one has two fewer number labels (a count is drawn only if it fits its bar by those widths); the 24 PNGs and 24 PDFs beside those SVGs follow them. Six PNGs whose SVG is identical differ only near glyphs (99.8% to 99.9% of the differing pixels lie within 7 px of a glyph, the text being drawn in DejaVu Sans instead of Inter), and the six PDFs beside them embed DejaVu Sans where the committed ones embed Inter. Three editorial PDFs differ only in their creation time, and the two `EXCERPTS_MANIFEST.json` files only in the hashes of the regenerated figures. After the regeneration `verify_figures.py` still reports 0 failures, so the plotted values are unchanged. Whether the layout differences disappear when Inter is installed was not tested. Expect differences in those bytes, not in the values.

What a reader cannot reproduce: the live results exactly (non-identical decoding on a shared device), and anything that depends on the held-out references of E-P1, whose commitment hashes are in `evaluation/workload/EP1_commitment.json`. A reader can re-derive every table, number, figure and claim from the shipped scorecards, ledgers and records.

## Reproducing the release corrections
Each check below writes a JSON receipt; the committed receipts are in `evaluation/receipts/release_correction/`. They need `QA_ORIGINAL_ASSETS_DIR` and a disposable PostgreSQL, and make no model call.
```
python evaluation/tools/check_template_eligibility.py [--pack DIR]               # 66 templates through the real consultation path: eligible, equal to the reference, delivered
python evaluation/tools/retrieval_diagnostics.py --insufficiency --out FILE        # single-shot, clause loop, corrected default
python evaluation/tools/reference_selection_eval.py --out FILE --sweeps FILE2      # frozen against corrected reference policy, and the calibration grids
python evaluation/tools/required_table_pinning_check.py --out FILE                 # required tables in the SQL context, legacy against corrected order
python evaluation/tools/projection_extractor_check.py --out FILE                   # output-column reader against PostgreSQL; mutation control
python evaluation/live/correction_smoke.py --out FILE                              # bounded live smoke (at most 20 model requests; needs an endpoint)
```
Details and the defect-by-defect record: [evidence/RELEASE_CORRECTION.md](evidence/RELEASE_CORRECTION.md).

