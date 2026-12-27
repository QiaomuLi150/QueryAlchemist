# Institutional analytical knowledge (experience RAG)

> **Version.** This page describes version 2.0.0, the corrected candidate (pack `15a41e58…`). Where it differs from the independently evaluated candidate `7249200` (pack `3ca039c9…`), the difference is stated; see the [release correction record](evidence/RELEASE_CORRECTION.md).

QueryAlchemist is a consultant for consumer-credit modelling on one database, not a universal Text-to-SQL system. Three sources of knowledge work together at run time:

| Source | Answers | Where |
| --- | --- | --- |
| Schema RAG | what information is available | `nl2sql/retrieval`, `consultation/progressive.py` |
| Experience RAG | how similar analytical problems are approached | `nl2sql/knowledge` (this page) |
| PK/FK graph | how the relevant data connects | `retrieval/relgraph.py`, `consultation/spec.py` |

## Policy

* **Institutional experience is read-only for the application.** `KnowledgeRepository` has no write path; the pack it loads is a release artifact built offline and refused on any hash, digest or trust-rule violation.
* **Nothing a user does admits anything.** An analyst's confirmation records analytical *intent* in the conversation. Personal executable caching is not implemented. The M8-B writable repository (`ExperienceService(read_only=False)`) cannot even be constructed outside the offline evaluation authority (`QA_EVAL_HARNESS=1`).
* **Only independent verification makes a statement executable experience.** Reference entries (recipes, playbooks, patterns) are never executed and are never authority for a database claim.
* **Reuse is never trust in an old run.** A reused statement is a candidate: it is re-checked against the current catalogue, authorisation and graph, dry-run, offered for a *new* approval, executed read-only under the current grant and verified again. No earlier approval, row or result is reused.

## Entry types

| Type | Kind | Content | Executable |
| --- | --- | --- | --- |
| A | pattern | the recurring shape of a computation (abstract skeleton, invariants, parameter kinds, fan-out and denominator handling) | never |
| A | template | one verified statement with its question wording, typed parameter slots and verification record | only with independent verification |
| B | recipe | per modelling topic: tables and columns with declared relationships, approaches, feature families the schema can express, risks, what must not be claimed | never |
| C | playbook | per consultation situation: what to ask the user, what to work out, good endings, what never to do | never |

Common metadata: stable id, type and family, title, description, searchable concepts, applicability and exclusions, required database evidence (tables, columns, relationships), invariants, parameters, provenance, verification basis, trust level, schema and semantics versions, and a digest of the entry.

## Offline construction (`python scripts/build_knowledge.py`)

Deterministic (two builds give byte-identical packs), no model call, a disposable PostgreSQL. Steps:

1. **Source manifest and isolation.** Inputs are the exposed original assets only (hashes verified). Dataset A (10,000 questions with reference SQL) is exposed material: every case is *construction-covered*. Datasets B and C carry their reserved goals and answers in the same files, so only the scenarios the frozen split manifest assigns to development and validation are read (280 + 210); the `final_test` scenarios (120 + 90) are dropped before their bodies are touched. Hidden user states and simulator rules are never copied. Sealed evaluation assets held outside this repository are not inputs and not referenced.
2. **Structural analysis of all 10,000 statements** (SQL AST): tables, the *physical* columns each statement reads (output aliases and derived columns are classified apart and never recorded as columns of a table; an identifier that cannot be resolved refuses the statement), join topology and direction against the declared keys, aggregates, windows, group-by, filter structure, temporal handling, output, candidate parameter slots, denominator and fan-out handling. Three signatures: *abstract* (shape), *concrete* (real names, literals masked: parameter-only variants collide), *exact*.
3. **Execution** of every reference statement read-only: 10,000 executed, 0 invalid, 30 with an empty result.
4. **Patterns and representatives.** A pattern is an intent plus a coarse shape (aggregates, windows, EXISTS or NOT EXISTS, left join, HAVING, LIMIT, CTE, temporal kinds, ratio, number of tables, distinct count). Per pattern up to three representatives, each adding a business domain or anchor table; ties are broken by a fixed hash of the case id (not by file order, which would favour the first domains).
5. **Independent verification of executable candidates** (below).
6. **Type B and C distillation.** Statements are kept only when they recur in at least two scenarios of a topic (B) or at least half of a scenario type (C); evaluation-harness vocabulary is dropped; every table and column named is checked against the catalogue; relationships are the declared foreign keys among the named tables. Playbooks also carry the cue words that distinguish how an analyst's first message sounds in that situation (derived from the exposed first messages, spread over at least three topics).

### Compression (release pack)

| | |
| --- | --- |
| Cases processed | Dataset A 10,000; B 280 and C 210 (construction splits; 210 reserved scenarios not read) |
| Reference statements | 10,000 valid, 0 invalid, 30 empty |
| Distinct structural signatures | exact 10,000; concrete 9,699 (284 parameter-variant groups holding 585 cases); abstract 197 |
| Analytical families | 63 intents, 86 patterns |
| Selected representatives | 228 |
| Retained entries | 192: 86 patterns, 66 templates, 28 recipes, 12 playbooks (673 KB; 676 KB in the evaluated pack) |
| Executable templates | 82 candidates verified, 66 accepted (19 parameterised, 47 exact only, spread over all 10 business domains), 16 rejected (all: a date literal against a timestamp column depends on the session time zone) |
| Patterns with an executable template | 22 of 86; the other 64 stay reference-only |
| Construction cost | about 47 s, 0 model calls; two builds are byte-identical |
| Pack digest | `15a41e58…` (the evaluated pack was `3ca039c9…`: 15 template entries differ in their recorded columns and digests, 177 are byte-identical) |

*Coverage is structural membership in the construction corpus, not semantic equivalence.* A pattern entry says a shape recurs; a template says one statement was independently verified. 75 of the 10,000 reference statements equal an accepted template up to its literals. The templates cover 22 intents with an independent oracle; the other families (for example the 22 hand-written credit-modelling statements, multi-hop EXISTS chains, window and ranking operations) are retained as reference patterns only.

## Verification of executable templates

A candidate is a (question, reference SQL) pair. It is admitted only when all of the following hold, each recorded as evidence (digests, never reference rows):

1. The question parses to a semantic descriptor in an **independent oracle** (`construct/oracle.py`: the question's wording evaluated with pandas on the rows, without the SQL or PostgreSQL) and the oracle result equals the PostgreSQL result of the reference SQL, cell by cell.
2. The same agreement on **three perturbed copies of the database** (injected NULLs, duplicated rows with fresh keys, values shuffled within columns), so equality is not an accident of the original fixture.
3. Every typed parameter slot is exercised with **materially different values** (lower and upper quantile, a stored value, an out-of-range value); the bound statement is compared with the oracle result for the re-parsed question. A statement with too few distinct values to exercise is admitted for exact reuse only.
4. **Discriminative controls:** SQL mutants (flipped comparison, shifted literal, dropped filter, COUNT(*) for COUNT(DISTINCT), swapped aggregate, wrong column, negated EXISTS, truncated input) must be told apart from the statement on at least one data condition.
5. The columns involved are not timestamp columns.

This establishes that on four data conditions and the tested parameter values, the statement and a second implementation of the question's meaning agree. It does not establish that the wording means the same to every analyst, nor agreement on untested data states. `semantic_fidelity` stays `unestablished` for every delivered dataset.

## Online use

* **References (L3), opt-in.** Off by default in the corrected candidate (`KnowledgeConfig.references=False`): their selection was measured and corrected, but no benefit of injecting them has been demonstrated. When enabled, per turn, BM25 over the entries (recovered tokenizer and consumer-credit aliases; no embeddings) returns at most one playbook, one recipe and one pattern above a per-kind score floor, within 900 tokens. Function words are dropped from the query of recipes and playbooks (not patterns); floors are recipe 18, playbook 10, pattern 18 (the evaluated candidate used 18, 4 and 12 and dropped nothing; it is kept as `FROZEN_7249200`). A recipe is offered only when it clearly beats the next recipe (floor 18, margin 1.4, calibrated by leave-one-recipe-out on construction topics other than the registered hold-out topics. With the shipped pack, the own-topic recipe is offered for 360 of 410 messages, and a neighbouring topic's recipe for 2 of 80 messages whose own recipe is absent; reproduce with `evaluation/tools/experience_retrieval_diagnostics.py`). Each reference is grounded against the current scope before rendering (tables, columns and relationships the principal cannot see are removed; an entry that would still name one is withheld) and is labelled as not authority for the database. Patterns also reach the SQL request as shapes.
* **Schema expansion.** Tables a recipe relies on that the schema context lacks become candidates; one is accepted only if it exists for this principal, a column the recipe relies on is permitted, and the declared PK/FK graph connects it to the tables already selected. Accepted and rejected candidates (with reasons), graph paths, final schema and context tokens are recorded in `TurnResult.knowledge`.
* **Executable reuse (L1 exact, L2 parameterised).** For a direct question, a verified template is offered only when the wording matches as a whole, every captured value is typed and in its verified domain (a numeric slot keeps its verified sign unless the column holds negatives; a category must be a stored value), every table and column is available to this principal now, and the schema and documentation digests of every table the template reads equal the verified ones. Repeated literals bind only when they are the same established parameter (same column, operator and value); the same value under different columns or operators stays fixed (S2-08). A near miss, an ambiguous match or an out-of-domain value is a recorded miss and the model writes the statement (L0, or L3 with references).
* **Switches.** `KnowledgeConfig.references` (off by default) and `KnowledgeConfig.executable` (on by default) are independent (both are checkboxes in the Streamlit sidebar). Graph-validated schema expansion belongs to the references and is off with them.

## What was measured, and what was corrected
- **Independent evaluation of `7249200`.** Compact pack against raw Q&A: 54.6 times fewer entries, about twice as fast, 46 against 28 families [I-E6A]. References: 3 of 8 covered recipes injected, irrelevant playbooks on 5 of 6 off-domain requests, downstream benefit not established [I-E6B]. Reuse: 4/4 eligible questions reused live, 0/2 false, 50% fewer calls on those [I-E6C-live]; but 15 of 66 templates were unusable offline [I-E6C-off].
- **The template defect.** A flat rule recorded SELECT output aliases as physical columns, so the reuse-time authorisation check, correctly, refused 15 templates (every template of five families). The source-column resolver now works per SELECT scope; the pack was rebuilt, 66 of 66 templates are eligible and equal to the independent reference [C-T01, C-T02].
- **Reference selection** was recalibrated on exposed development material with independent labels (topic, scenario type, intent): held-out playbook precision 0.687 to 0.910 at coverage 0.682 to 0.616; off-domain requests receiving a reference 12/12 to 0/12; pattern precision 0.951 to 0.969 [C-S01 to C-S04]. Covered-topic coverage on independently worded requests remains low.

## Limits

* The pack's integrity is a hash chain (pack against manifest, entries against their digests). Authenticity depends on who can write the files; there is no signature.
* Template wording is matched literally: a paraphrase of a verified question is not reused (it gets references only).
* Recipes describe what the schema can express and what must not be claimed; they are not evidence that a feature predicts anything. Playbook retrieval by first-message cue words picks the right scenario type for 310 of 490 construction messages (two-fold hold-out by topic, 12 types); a wrong playbook costs generic advice, not a database claim.
* Reference-guided consultation quality, expansion benefit and reuse rates are measured in `evaluation/live/PREREGISTRATION_FINAL.md` and the report; at this scale they are descriptive.
