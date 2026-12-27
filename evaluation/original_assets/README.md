# Original database snapshot

`synthetic_credit_database_100_tables.json` is the original synthetic consumer-credit database, preserved byte for byte (SHA-256 in `SHA256SUMS`). It is the authoritative snapshot: nothing regenerates or edits it, and a regenerated file that differs is investigated and reported, never swapped in.

| Property | Value |
| --- | --- |
| Tables | 100 (10 schemas, one per business domain, 10 tables each) |
| Columns | 950 |
| Rows | 10,000 (exactly 100 per table) |
| Primary keys | 100 (one single-column key per table) |
| Foreign keys | 140 |
| Seed | 20261121 |
| As-of date | 2026-10-31 |

The database is artificial: its values were fabricated or altered so that no record corresponds to a real person, account or organisation. Its schema and documentation reflect consumer-credit analytics practice. The program that produced it was not recovered. The JSON carries the table and column documentation, the declared keys and the rows.

The evaluation files that accompany it (Dataset A, 10,000 questions with canonical SQL; Dataset B, 400 partially specified modelling conversations; Dataset C, 300 exploratory consultations; the frozen split manifest) are kept outside this directory because Datasets B and C hold reserved goals and reference answers that the serving pipeline must never load. Their identities are in `nl2sql/original_db/identity.py`; tools that read them take the directory from `QA_ORIGINAL_ASSETS_DIR`.

Scaled variants of the same schema (about 100,000 and 1,000,000 rows) come from the M9-P3-PREP generator in the private development history; they are variants of this schema, not replacements for it.
