# QueryAlchemist

[![ci](https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](.python-version)

**An experience-augmented, knowledge-grounded AI data consultant for consumer-credit modelling.** It turns an analytical objective into grounded recommendations, a versioned specification and a governed analytical dataset, and it reports what it established and what it did not.

> **Read this first.** QueryAlchemist is a design prototype on an artificial 100-table database, evaluated with one language model and small samples. It is **not** a universal Text-to-SQL system, **not** a deployed enterprise service, and it does **not** guarantee that a delivered query means what the analyst intended: semantic fidelity is always reported as unestablished. The architecture is one model-driven controller with deterministic services around it, not a multi-agent system.

| Release | Identity |
|---|---|
| **v2.0.1** (maintenance) | corrects CORR-01 and the routing of table requests; same pack. It was tested live as `2.0.1.dev0`; only the version string differs ([identity](docs/release/RELEASE_IDENTITY_v2.0.1.json), [notes](docs/release/RELEASE_NOTES_v2.0.1.md)) |
| **v2.0.0** | runtime commit `8c01879`, institutional pack SHA-256 `15a41e58…` (`15a41e581e13bd4ea780c9236b5de4cd793cb103439e11a51949376ffae4e20d`); release `ca4fb3b` |

**Three ways to read this repository.** *Two minutes:* this page down to [Selected results](#selected-results). *Ten minutes:* add the [architecture](#system-architecture), the [design story](docs/design/DESIGN_STORY.md) and the [limitations](#trade-offs-and-limitations). *Reproduction and depth:* [Quick start](#quick-start), the [documentation index](docs/README.md), the [articles](#engineering-articles).

## Problem and motivation

A data scientist building a credit model needs more than a query. They choose a target, a population, one row per *what*, features, and observation windows that do not leak the future, and they must find out whether the data supports any of it. The request may be complete, partial or exploratory, and a plausible wrong population passes every structural check. So the system is judged on safety and discipline as well as accuracy: how often a wrong dataset is *published*, whether a request that is not a SQL request is forced into SQL, and whether a changed requirement voids what depended on it.

| The analyst arrives with | QueryAlchemist |
|---|---|
| a fully specified request ("one row per credit account with its limit and worst days past due") | writes the specification and the statement in one turn, and runs it only after approval |
| a partial objective ("compare verified earnings against declarations") | finds what the data offers, asks the one question only the analyst can settle, keeps what is settled |
| an exploratory idea ("something predictive about mortgage escrow, maybe") | compares feasible directions with their data, risks and next step, without forcing SQL |
| "is there enough history for this?" | builds a governed profiling query, runs it after approval, states what is and is not established |
| a question the institution has already verified | reuses the verified statement (exact or typed parameters), re-checked and approved anew |

## End-to-end demonstration

```bash
python -m streamlit run app/consultation_app.py     # scripted demo model: shows the workflow, not model quality
```

A scripted two-minute session (recommend, specify, extract, approve, inspect the delivery and its verification report) runs offline with no model. Reuse, profiling and revision need a deployed model; each is backed by a recorded live run, a deterministic test, or both. The [demonstration guide](docs/demo/DEMONSTRATION_GUIDE.md) maps eight scenarios to what exists, says which are scripted and which are live records, and lists what was **not** captured.

## System architecture

![System architecture](figures/architecture/arch_01_system_overview.png)

*Design diagram, no measurement. Orange: a model reasons. Blue: deterministic code. Green: offline construction. Grey: the analyst decides. Purple: authoritative database. Dashed: off by default (experience references).*

Offline, a model-free build distils 10,490 construction cases into a read-only pack of 192 verified entries. Online, one consultation turn gathers a budgeted context (BM25 over the principal's authorised catalogue plus a relational graph over declared keys), takes **one typed decision** from the model, and carries it out with deterministic code under a 240 s deadline, at most 4 model calls, 6 retrieval operations and 1 repair. Every statement is checked, shown, approved once, executed read-only and verified. More diagrams: [the sequence of a turn](figures/architecture/arch_02_online_sequence.png), [knowledge construction](figures/architecture/arch_03_knowledge_construction.png), [retrieval and the graph](figures/architecture/arch_04_schema_retrieval_graph.png), [verified reuse](figures/architecture/arch_05_verified_reuse.png), [versioned state](figures/architecture/arch_06_versioned_state.png) ([notes](figures/architecture/README.md)).

**Defaults of the released configuration:** BM25 is the shipped ranker; verified-template reuse **on**; experience references **off** (opt-in); the deterministic clause loop **off**; output contract **on**.

## Major technical contributions

1. **Graph-assisted schema discovery.** A 100-table, 950-column catalogue with 140 declared foreign keys does not fit a prompt. BM25 retrieval plus a graph over declared keys (bridge tables, fan-out notes, computed feasibility) raised the pipeline-complete coverage of the retrieved pack on 88 held-out requests from 76.14% to 94.32%, and complete required-table coverage in a separate 60-case experiment from 46/60 to 58/60. These measure *table discovery*, not downstream SQL correctness, and graph expansion is costly. [Article 2](docs/articles/02_enterprise_scale_knowledge_discovery.md)
2. **Institutional knowledge engineering.** 10,490 exposed analytical cases are parsed to SQL ASTs, grouped into patterns and distilled, with no model call, into 192 entries (86 computational patterns, 66 independently verified executable templates, 28 analytical recipes, 12 consultation playbooks). The 192 knowledge entries are not the 192 independent evaluation cases. [Article 3](docs/articles/03_institutional_experience_and_trusted_reuse.md)
3. **Verified executable reuse.** Exact and typed-parameter matching of the analyst's own words, gated by authorization, schema and documentation digests and an AST guard, then a fresh approval and execution. It is not result caching, and the natural recurrence rate is unknown.
4. **Versioned analytical state.** A specification, its artifacts and their dependencies; a changed requirement marks dependents stale. Nothing stale executed in the comparison, because both arms kept an outer safety boundary.
5. **Governed analytical computation.** Structural checks, one bounded repair, approval bound to the exact statement, read-only execution, an output contract, per-property verification and provenance. This establishes *structural validity*, not semantic correctness; the known limitation **CORR-01** (a key column also listed as a feature is requested twice) is in v2.0.0 and corrected in 2.0.1 (8 of 8 live overlap cases without a repeated column). [Article 4](docs/articles/04_governed_analytical_execution.md)
6. **Evidence-driven architectural selection.** A supplementary study compared layers with simpler alternatives and reported what did not help (see the trade-offs below). [Article 5](docs/articles/05_evaluating_architectural_complexity.md)

## Selected results

Every row names its comparator, denominator and candidate. Three independent campaigns are reported separately and **never pooled**; `I-*` ids are rows of the [evidence matrix](docs/evidence/FINAL_CLAIMS.md) (111 rows, verified by `python evaluation/tools/final_claims.py --check`). The cases were built, validated and scored by an automated, **model-based** process; there was no human peer review.

| Question | Result | Comparator and denominator | Candidate | Claim |
|---|---|---|---|---|
| Is the retrieved pack complete? | 76.14% to 94.32% (16 discordant requests in favour, none against) | BM25 alone against BM25 + graph services (shipped); 88 held-out requests | v2.0.0 | I-SUP-E12a |
| Required tables found | 46/60 to 58/60 complete | no graph assistance against graph services; 60 held-out cases, no model | v2.0.0 | I-SUP-E13a |
| What does reuse save per hit? | **4 eligible hits** (2 exact, 2 typed-parameter), 4/4 correct, 0/6 false reuse; per hit calls 2.0 to 1.0, prompt tokens −42.1%, time −32.6%; the matcher's break-even eligible share is 0 for calls and tokens and 0.0056% (mean match time) to 0.0315% (maximum) for time; **the natural recurrence rate is unknown** | reuse off against on; 10 recurring-request controls (4 eligible, 6 not) | v2.0.0 | I-SUP-E14b, I-SUP-E14d |
| Stale artifacts after a revision | 2 of 4 against 0 presented as current | history-only against versioned state; 4 live revision cases | v2.0.0 | I-SUP-E15c |
| Wrong datasets published | 3 against 7, at 2.1 times the calls | full system against direct SQL; 20 requests (correct 13/20 each) | first candidate `7249200` | I-E2 |
| Fully specified extraction, **three tiers**, 40 attempts each | strict: A1 6, A3 2; relaxed computational: A1 32, A3 32 (not distinguishable, **not** equivalent); counting CORR-01 as a failure: A1 32, A3 27 (untested) | A1 direct validated SQL against A3 typed consultation | v2.0.0 | I-SUP-E11a |
| Governed profiling: **C1** (a conversation with governed SQL and one-table profiling, no repair loop) against **C3** (the typed consultation) | **C1 24 of 30, C3 2 of 30** consultation cases (C1 19/20 and C3 2/20 on the 20 requests that call for no dataset query; C1 15/20 and C3 1/20 on the 20 partial requests). **C1 was the cheaper arm:** it used fewer model calls, and C3 took 2.5 to 3.0 times C1's wall time. 0 forced dataset statements in either arm; answerable partial requests 5 (C1) against 4 (C3) computationally correct (1:2, p = 1.0); reply quality **not graded** | 30 consultation cases | v2.0.0 | I-SUP-E15a, I-SUP-E15b |
| Overhead of the full architecture | A3 used 2.26 times the prompt tokens and 2.7 times the wall time of A1 | A3 typed consultation against A1 direct validated SQL; 40 extraction requests | v2.0.0 | I-SUP-E11a |
| Templates usable | 66 of 66 (51 of 66 before a metadata defect was corrected) | the shipped pack | v2.0.0 | C-T01, I-E6C-off |
| Offline regression, **whole package** (it includes the v1.x consultant and the engine arms: 53 of 103 test files import `consultant`) | **development host, restricted assets present:** 2,186 passed, 3 skipped, 1 expected failure (developer-run [C-M01]; reproduced in the independent confirmation, 2,186 passed, 3 skipped, 1 xfailed [I-CONF-E1]). **Public CI, a clean clone without the restricted assets:** 2,178 passed, 11 skipped, 1 xfailed. The same 2,190 tests; the 8 extra skips need assets that are not redistributed | the whole `tests/` suite | v2.0.0 | C-M01, I-CONF-E1, CI run 52162354870 |
| Offline coverage **specific to v2.0.0** | 17 of the 98 test files (187 top-level test functions) cover the consultation, knowledge, release-correction and retrieval-stage code, including the page workflow in process with the scripted model. Limits: the page is not tested as a served process, through a browser or through the real model client; missing PostgreSQL binaries turn these tests into skips; the 109 supplementary evaluator tests are not part of CI (108 pass in a bare run, the 109th needs the restricted assets) | `tests/test_consultation_*`, `test_knowledge_*`, `test_release_correction_*`, `test_retrieval_stage1` | v2.0.0 | C-M01; [evaluator test report](docs/supplementary/SUPPLEMENTARY_COMPARATOR_TEST_REPORT.md) |

All three campaigns: 705 generative requests (297, 134, 274; none failed) over 192 independently constructed cases (56, 36, 100); the supplementary study ran compact subsets, so not every case was run under every comparator. Full tables, negative findings and conditions: [Evaluation overview](docs/evaluation/EVALUATION_OVERVIEW.md).

### What was checked for 2.0.1

The table above measures v2.0.0 and the first candidate, not 2.0.1. The checks below are development qualification: small, on one model, and never pooled with it. The sealed set was written by the independent reviewer; the other cases were written during development.

| Check | Result |
|---|---|
| Live qualification before the routing fix, original gate (5 of 6 requests correct) | **failed twice**, 4 of 6 each time; the first run also failed its clarification gate |
| A third set of 20 requests, after the gate was changed to a reported figure | 16 of 20 correct (95% interval 58% to 92%) |
| Sealed 22-case comparison of the routing fix | **failed as scored, 8 of 9 gates**; 9 of 9 under the reviewer's ruling, made after the result, on how words are counted. Table requests delivered correctly as datasets: 5 of 10 before, 10 of 10 after (p = 0.0625) |
| Live repeat of overlap, profiling and browser session on the final code | passed, 42 requests; known cases, so a regression check |

Details and gaps: [release notes](docs/release/RELEASE_NOTES_v2.0.1.md), [evidence gaps](docs/design/EVIDENCE_GAPS.md).

## Trade-offs and limitations

- **Safety is bought with cost.** The full consultation architecture used 2.1 times the calls and 4.0 times the prompt tokens of direct SQL on 20 requests (first candidate) and 2.26 times the prompt tokens on 40 (v2.0.0). On single-shot extraction the typed layer did **not** show an accuracy benefit.
- **Several layers did not show a benefit on the workloads measured:** dense and hybrid retrieval on top of the graph (1:0, p = 1.0 at +15.7% tokens; not distinguishable, not equivalent, and which tables each recovered was not recorded); experience references (SQL match 0/2 against 0/2 at +17% prompt tokens, so they are **off by default**); the typed layer against a conversation with governed tools.
- **Meaning is not established.** A wrong population passes every structural check; the analyst's approval is the control for meaning.
- **State and identity are prototype-grade.** Process-local state; the principal is configuration; no authentication.
- **The evidence is small.** One model, one run per case and arm, 4 to 40 cases per slice, shared GPUs, an artificial and regular database. Natural recurrence of real requests is unknown.
- **Next.** The evidence motivates *adaptive execution paths*: reuse first, a direct governed path for fully specified requests, a tool-equipped conversation over versioned state, the full turn as fallback. **This is a proposal, not implemented.** [Weaknesses and future design](docs/design/WEAKNESSES_AND_FUTURE_DESIGN.md).

## Quick start

```bash
git clone https://github.com/QiaomuLi150/QueryAlchemist.git && cd QueryAlchemist
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m streamlit run app/consultation_app.py       # the authoritative application
```

- **Real model.** Set `NL2SQL_LLM_URL` and `NL2SQL_LLM_MODEL` to any OpenAI-compatible endpoint with strict JSON-schema output (the development runs used Qwen3.8-27B on vLLM).
- **Tests.** `make test` runs the offline suite on an embedded PostgreSQL (no GPU, no model) and then an exact skip guard; `make test-fast` is the two-minute check. A public clone skips 11 checks that need restricted assets and reports them `NOT_VERIFIED`. Setup, the model contract and troubleshooting: [getting started](docs/guide/GETTING_STARTED.md), [model requirements](docs/guide/MODEL_REQUIREMENTS.md), [troubleshooting](docs/guide/TROUBLESHOOTING.md).
- **Evidence.** `make claims` recomputes the evidence matrix; `python evaluation/tools/make_architecture_diagrams.py --check` checks the diagrams.
- **Rebuilding the knowledge pack** needs evaluation files that are not redistributed: `QA_ORIGINAL_ASSETS_DIR=… python scripts/build_knowledge.py --out DIR`.

[Quick start and demonstration guide](docs/demo/DEMONSTRATION_GUIDE.md) · [Reproduction guide](docs/REPRODUCE.md)

## Repository map

| Path | What it is |
|---|---|
| `app/consultation_app.py` | **the application** (Streamlit). `consultant_app.py` and `qa_app.py` are earlier systems kept for reproducibility |
| `nl2sql/` | the runtime: `consultation/` (controller, gateway, specification, checks), `retrieval/` (schema RAG, graph), `knowledge/` (pack, reuse, offline `construct/`), `qa/` (approval-bound execution), `original_db/` (data identity), plus modules of earlier milestones; see the [dependency map](docs/repository/RUNTIME_DEPENDENCY_MAP.md) |
| `scripts/build_knowledge.py` | the offline knowledge build |
| `docs/` | documentation: [index](docs/README.md), [design](docs/design/), [evaluation](docs/evaluation/), [articles](docs/articles/), [evidence](docs/evidence/), [supplementary study](docs/supplementary/), [repository inventory](docs/repository/) |
| `evaluation/` | harnesses, the frozen supplementary evaluator, receipts, the evidence-matrix tool |
| `figures/` | [architecture diagrams](figures/architecture/) and result figures |
| `tests/` | the regression suite |
| `site/` | the engineering-blog builder (GitHub Pages) |
| `demo/` | scripted demonstrations of the **v1.x** system (historical) |

A full classification, including what is historical, is in [REPOSITORY_INVENTORY.md](docs/repository/REPOSITORY_INVENTORY.md).

## Documentation and engineering articles

| Start with | For |
|---|---|
| [Documentation index](docs/README.md) | everything below, grouped by purpose |
| [Design story](docs/design/DESIGN_STORY.md) | motivation to future work in one page, with a card per mechanism |
| [System design](docs/SYSTEM_DESIGN.md), [decision register](docs/ARCHITECTURE_DECISIONS.md) (23 decisions) | components, algorithms, complexity, alternatives |
| [Traceability map](docs/design/TRACEABILITY_MAP.md) | requirement, design, evidence |
| [Technical interview guide](docs/TECHNICAL_INTERVIEW_GUIDE.md) | hard questions with code references |

<a id="engineering-articles"></a>Five engineering case studies ([index](docs/articles/README.md), also on the [engineering blog](https://qiaomuli150.github.io/QueryAlchemist/)): [1 Inside QueryAlchemist](docs/articles/01_inside_queryalchemist.md) · [2 Schema discovery with lexical retrieval and relational graphs](docs/articles/02_enterprise_scale_knowledge_discovery.md) · [3 Institutional knowledge and verified reuse](docs/articles/03_institutional_experience_and_trusted_reuse.md) · [4 Governed execution and versioned state](docs/articles/04_governed_analytical_execution.md) · [5 Evaluating architectural complexity](docs/articles/05_evaluating_architectural_complexity.md).

## Reproducibility, licence and project boundaries

- **History.** Versions 1.x (v1.2.1, v1.3.0) were a seven-table consultant on a Home Credit-style synthetic sample. Their results describe that system, are kept in [PROJECT_HISTORY.md](docs/PROJECT_HISTORY.md) and the archived editions, and are not evidence about v2.0.0.
- **Data.** The original database is artificial (seed 20261121, SHA-256-verified on every load): its values were fabricated or altered so that no record corresponds to a real person, account or organisation, and its schema and documentation reflect consumer-credit analytics practice. The program that produced it was not recovered. The evaluation question and scenario files are not redistributed; only their hashes are in the repository.
- **Evaluation.** The independent campaigns were automated and model-based, not human peer review or third-party replication. No legal clearance and no production-readiness claim is made.
- **Licence.** Apache-2.0 ([LICENSE](LICENSE)). [Security](docs/guide/SECURITY.md) · [Changelog](CHANGELOG.md) · [Limitations](docs/LIMITATIONS_AND_BOUNDARIES.md)
