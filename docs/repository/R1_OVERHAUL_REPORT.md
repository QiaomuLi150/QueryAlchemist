# R1 overhaul report: professional repository presentation

> **Superseded in part.** This report describes the first R1 candidate (`d9e5d56`). The independent review of that candidate (PASS with 4 P2 and 4 P3 findings) and the corrections made to it are recorded in [R1_CORRECTION_REPORT.md](R1_CORRECTION_REPORT.md); the figures and text below are kept as written.

**Scope.** A presentation, navigation, documentation and dependency-inventory milestone on top of v2.0.0. No runtime, evaluator, receipt, pack, tag or release was changed; no inference or embedding request was made; no evaluation case was added; nothing was pushed or merged.

| Identity | |
|---|---|
| Base | `main` = `5fd97bbd222ba05d70118902711a68f305c59881` (tree `f1d465f303bcb25b63332450818d0ef4de2b726a`) |
| Branch | `refs/heads/docs/r1-repository-overhaul` (an isolated worktree) |
| Candidate commit | the single R1 commit on that branch; a file cannot contain its own id, so the commit and tree identities are given in the hand-over message and by `git log` |
| Qualified runtime | `8c01879ce5311e6ede85e624da4b9d4c57e37b46`, unchanged |
| Release | `v2.0.0` → `ca4fb3bac25c3001281a0290181ba8701949cebb`, unchanged |
| Institutional pack SHA-256 | `15a41e581e13bd4ea780c9236b5de4cd793cb103439e11a51949376ffae4e20d`, unchanged |

## 1. Deliverables

| # | Deliverable | Where |
|---|---|---|
| 1 | Professionally presented root README (three reading depths, eleven sections in the requested order) | [README.md](../../README.md) |
| 2 | Documentation landing page with authoritative sources | [docs/README.md](../README.md) |
| 3 | Architecture diagrams (six, one visual language) and their editable source and checks | [figures/architecture/](../../figures/architecture/README.md), `evaluation/tools/make_architecture_diagrams.py` |
| 4 | Quick start and demonstration guide | [docs/demo/DEMONSTRATION_GUIDE.md](../demo/DEMONSTRATION_GUIDE.md) |
| 5 | Concise evaluation overview | [docs/evaluation/EVALUATION_OVERVIEW.md](../evaluation/EVALUATION_OVERVIEW.md) |
| 6 | Reorganized engineering-article navigation, with a fifth article | [docs/articles/README.md](../articles/README.md), [Part 5](../articles/05_evaluating_architectural_complexity.md), `site/build.py` |
| 7 | `REPOSITORY_INVENTORY.md` | [here](REPOSITORY_INVENTORY.md) |
| 8 | `RUNTIME_DEPENDENCY_MAP.md` (generated table, checked) | [here](RUNTIME_DEPENDENCY_MAP.md), `evaluation/tools/runtime_dependency_map.py` |
| 9 | `REPOSITORY_RESTRUCTURING_PLAN.md` | [here](REPOSITORY_RESTRUCTURING_PLAN.md) |
| 10 | `R1_OVERHAUL_REPORT.md` | this file |
| 11 (section 15) | Design story with a card per mechanism; requirement to design to evidence map; weaknesses and an evidence-motivated future design | [docs/design/](../design/DESIGN_STORY.md) |

Also added: `evaluation/tools/check_docs.py` (links, anchors, claim ids, decision ids, cited tests and paths) and update notes where a statement had been overtaken (below).

## 2. Before and after

| Aspect | Before | After |
|---|---|---|
| Root README | 143 lines, an evidence-heavy status block, three result tables, no architecture story in order, v1.x history inline | 133 lines in the requested section order, one architecture figure, one results table with comparator, denominator, candidate and claim id, a limitations section, a repository map |
| Architecture figures | three generations; the two v2.0.0 figures do not mark optional mechanisms; the editorial and `fig0*` figures describe v1.x | six figures in one language marking default against optional, sources and a `--check`; the old figures kept and labelled |
| Documentation index | 84 lines mixing v2.0.0 and v1.x, no authoritative-source column, no audience path | grouped by purpose (system design, algorithms, evaluation, engineering, interview), an authoritative column, four audience paths, a complete archive section so nothing is orphaned |
| Design narrative | spread across the system design, the register and the guide | one page following the twelve-step arc, eight mechanism cards each with why, alternatives, implementation, cost, evidence, not established, failure modes and improvement |
| Requirement to evidence | the original requirements record and the register | a map: 10 requirements to design to evidence to *not established*, and the 23 decisions to their claim ids, checked by a tool |
| Weaknesses and future | scattered limitations; a production sketch | twelve weaknesses with evidence; proposed adaptive paths, labelled as not implemented, with what must be shown first |
| Evaluation overview | three reports | one page: the campaigns, results by question with comparator, denominator, candidate and class, the six negative or inconclusive findings, the inherited conditions |
| Demonstration | a v2.0.0 workflow list and v1.x walkthroughs | one guide: the authoritative launch command, eight scenarios mapped to scripted, live-record and offline-test backing, and an explicit list of what is not captured |
| Articles | four; navigation as a list | five, mapped to the five requested themes; a case study of the supplementary study; covers and the blog builder updated; existing page addresses unchanged |
| Repository knowledge | none written down | an inventory in 11 categories, a computed dependency map, a restructuring plan with gates |

## 3. What changed

**New files (36):** `docs/design/` (3), `docs/repository/` (4 documents and the generated JSON), `docs/evaluation/EVALUATION_OVERVIEW.md`, `docs/demo/DEMONSTRATION_GUIDE.md`, `docs/articles/05_evaluating_architectural_complexity.md`, two covers of article 5, `figures/architecture/` (six diagrams in three formats, a manifest and a README), `evaluation/tools/{make_architecture_diagrams,runtime_dependency_map,check_docs}.py`.

**Modified (documentation, presentation, tooling):** `README.md`, `docs/README.md`, `docs/articles/README.md`, the kicker and series line of articles 1 to 4 ("of 5", a link to part 5), the four existing covers (regenerated with "of 5"), `site/build.py` and `site/README.md` (five articles), `evaluation/tools/make_covers.py` (a fifth card), `figures/README.md`, `MANIFEST.md`, `CHANGELOG.md` (an *Unreleased, documentation only* entry), `docs/REPRODUCE.md` (three tool rows), `docs/SYSTEM_DESIGN.md` (one dated update note under section 11, text untouched), `docs/adr/README.md` (a *Historical (v1.x)* banner).

**Verified unchanged** (empty diff against the base): `nl2sql/`, `app/`, `scripts/`, `tests/`, `.github/`, `Makefile`, `requirements*.txt`, `pyproject.toml`, `LICENSE`, `RELEASE_IDENTITY.json`, `evaluation/supplementary/`, `evaluation/receipts/`, `evaluation/live/`, `nl2sql/knowledge/data/`, `docs/evidence/` (all generated claim files), every existing figure.

## 4. Validation

| Check | Result |
|---|---|
| Evidence matrix `final_claims.py --check` | 111 rows, no missing or stale output |
| Article trace `check_article_trace.py` | 503 traced values, 1,013 checks passed, 0 failed |
| Documentation `check_docs.py` | the R1 documents: 0 problems (every relative link and anchor resolves, every cited claim id and decision id exists, every cited test and path exists). Whole repository: 11 pre-existing broken links, all in two generator-source folders (`docs/articles/first_edition/src/`, `docs/evaluation/src/`), **identical on the unchanged base tree and not touched** |
| GitHub Pages build `site/build.py` | five articles, three notice pages for the old 1.3 addresses, 17 images, all links and anchors resolve (markdown-it-py 3.0.0 here; CI pins 4.4.0) |
| Diagrams | generated; `--check`: six diagrams, no text outside its box; regeneration byte-identical (SHA-256 manifest equal) |
| Dependency map | `--check` passes; 112 `nl2sql` modules classified, none unclassified |
| Frozen evaluator `python -m evaluation.supplementary verify` | ok: 30 files, 0 changed, 0 missing, 0 extra |
| Runtime and pack identity | `nl2sql/`, `app/`, `scripts/`, `requirements*.txt`, `pyproject.toml` and the pack have empty diffs against the base, and the base runtime tree equals `8c01879`'s; pack hash `15a41e58…` is the one recorded in the manifest |
| Lint of the new Python | `pyflakes` clean (ruff was not available in this environment; the repository's `make lint` was not run) |
| Publication safety | the added and changed text was scanned for personal data, employer or partner names, sealed-case identifiers, attribution lines, the banned data-description wording and unsupported superlatives: none in R1 text. Two older sentences in articles 2 and 3, which R1 did not edit, use the word "invented" (about metadata-only catalogues and about distilled notes, not about the database values) and were left as published |

## 5. What was *not* run, and why

- **The test suite and the 109 evaluator tests.** The pinned environment (`psycopg`, `sqlglot==30.33.0`, `pgserver`, `streamlit`) was not available, and no dependency was installed. R1 changed no tested code, but this is a statement about the diff, not a test result. The documentation records the test-environment requirement as it stands (108 tests pass in a bare invocation; the 109th needs `QA_ORIGINAL_ASSETS_DIR`).
- **A runtime import trace.** The dependency map is static; it says which modules *can* be loaded and which symbols are taken, not which functions run in a turn.
- **Screenshots, transcripts or timings of the v2.0.0 page.** None exist, and capturing them was not authorized (see section 7).

## 6. Corrections and checks of the brief's numbers

| Item | Check |
|---|---|
| 192 independently constructed cases | 56 (first campaign) + 36 (confirmation) + 100 (supplementary study: 40 extraction, 20 partial, 10 exploratory, 20 relationship-critical, 10 recurring) = 192. Reported per campaign, never pooled; the 192 *knowledge entries* are a different count |
| 705 generative requests | 297 + 134 + 274 = 705 [I-R01, I-CONF-R01, I-SUP-R01]; the supplementary E12 made none and used 19 held-out embedding requests |
| 76.14% to 94.32% on 88 requests | 67/88 and 83/88; the matrix gives 0.7614 and 0.9432 [I-SUP-E12a], with 16 discordant requests in favour and 0 against |
| 46/60 to 58/60 | [I-SUP-E13a] |
| 109 evaluator tests "across offline invocations" | accurate: one bare invocation passes 108; 109 only across two invocations |
| "Experience references off, reuse on, clause decomposition off, BM25 shipped" | read from `consultation_app.py` (`references=False, executable=True`) and the system design |

**Wording decisions.** The brief names the supplementary graph result "complete-context coverage"; the matrix defines it as *pipeline-complete coverage of the retrieved pack*, and the documents use that with "table discovery, not downstream SQL correctness". The README states the AI-assistance disclosure in its last section, as the brief asks; the maintainer had removed an earlier paragraph from the README in PR 37, so this is a decision to confirm (D7 in the plan).

## 7. Open items for the owner

1. **R2** and its scope (the plan's D1 to D3: whether to do it, how to name the resulting build, the `1.3.0` version label).
2. **Authorization to capture** the scripted v2.0.0 session (screenshots and a transcript): it needs the pinned environment and a browser, and no model.
3. **Authorization to extend the scripted demo model** (`nl2sql/consultation/demo_model.py`, a runtime file) so profiling, reuse and revision can be shown offline.
4. **CI additions** (evaluator tests, `check_docs.py`, diagram and dependency-map checks): `.github/` was left unchanged.
5. **Placement of the AI-assistance disclosure** (above).
6. **Pre-existing:** `nl2sql/README.md` is stale (v1.x defaults) and was not edited because it lies under the qualified runtime path; `docs/SYSTEM_DESIGN.md` carries only an update note.

## 8. Limits of this overhaul

It improves how the work is presented and navigated; it does not make any claim stronger. Every number is a transcription of a matrix row, the three campaigns are not pooled, the negative and inconclusive findings are in the README as well as in the reports, and the future design is labelled a proposal. The static dependency analysis is only as good as its method (section 5).
