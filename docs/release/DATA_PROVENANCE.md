# Data provenance

## Final candidate (original synthetic database)

| question | answer |
|---|---|
| What data does the final candidate use? | `evaluation/original_assets/synthetic_credit_database_100_tables.json`: 100 tables, 950 columns, 10,000 rows (100 per table), 140 foreign keys, seed 20261121, SHA-256 `69c9b278…`. The database is artificial: its values were fabricated or altered so that no record corresponds to a real person, account or organisation, and it is verified by SHA-256 on every load. Its schema and documentation reflect consumer-credit analytics practice. The program that produced it was not recovered. This is the maintainer's statement; the repository cannot show it. It is loaded and verified by hash on every run. |
| Is it row-level data? | Yes, synthetic. It is the second row-level file in the repository besides `demo/fixture.json`. |
| Which evaluation material is included? | The four evaluation files (Datasets A, B, C and the split manifest) are **not** included; their hashes are in `nl2sql/original_db/identity.py`. The institutional knowledge pack contains derived material: 66 Dataset A question wordings with reference SQL, abstract skeletons, representative ids, and recipes and playbooks assembled from recurring statements of the development and validation scenarios of Datasets B and C. Reserved scenarios, hidden user states and answers are not included. |
| Can the generator be reproduced? | The original generator has not been recovered and verified; no equivalence of any generator to the fixture is claimed. |

## v1.x (earlier versions)

**No original source data is distributed in this repository.** The schema that the application works on is modeled on a public consumer-credit dataset (the *Home Credit Default Risk* competition data, hosted on Kaggle), which is named here for attribution. The repository contains none of that dataset's files, none of its rows and no database built from it.

| question | answer |
|---|---|
| Is any file of the original dataset included? | No. There is no Parquet, SQLite or database file in the repository, and the only CSV files are the evaluation register and the claim matrix in `docs/evidence/`. |
| Is any row-level data included? | One file exists to hold table rows: `demo/fixture.json`, an invented e-bike repair shop (customers, bikes, mechanics, jobs, parts) whose e-mail-shaped strings use the reserved documentation domains example.org and example.net. It has nothing to do with the original dataset. The evaluation receipts hold counts, digests, SQL statements and application messages; any value they quote comes from the generated synthetic data. |
| What data did the reported evaluations use? | **Synthetic data, generated at run time.** The data-plane and control-plane measurements, the sealed paired evaluation and the concurrency replay create their database through `LendingDB(path, applicants=..., unlabeled=...)` (directly or through the harness helper `build_db`) with no `csv_dir`, which selects the seeded generator in `nl2sql/consultant/data.py` (`_frames_synthetic`: "same schema, invented values"). The provider-replay request corpus was built from a synthetic catalogue. The generated data is not stored in the repository; it is reproducible from the seed. |
| What from the original dataset is mirrored? | The table and column names, data types and category labels, so that questions written against the original schema apply to the synthetic data. `nl2sql/consultant/semantics.json` and `concepts.json` document the schema for the application's planner. |
| Can the original data be used? | The code includes an optional loader (`python -m nl2sql.consultant.data --csv-dir DIR`) for a copy that the user obtains from the source and uses under the source's own terms. No result reported in this repository used it. |
| What about the older developer evaluations that some documents mention? | Frozen documents (for example `docs/CONSULTANT.md` and `docs/guide/INSTALL.md`) mention earlier developer-run evaluations on a sample of the original data. That sample and its outputs are not included, and none of its results is used in this repository's evidence. |

The dataset's name appears in a small number of files, including frozen source files that cannot be edited without breaking byte-identity with the frozen version. Any use of the original dataset is governed by its own terms.
