<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="figures/brand/banner-dark.png">
    <img alt="QueryAlchemist: an LLM agent that turns a credit-modelling goal into a verified dataset" src="figures/brand/banner-light.png" width="900">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/QiaomuLi150/QueryAlchemist/releases"><img alt="Release" src="https://img.shields.io/github/v/release/QiaomuLi150/QueryAlchemist?sort=semver"></a>
  <a href=".python-version"><img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-blue.svg"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-blue.svg"></a>
  <a href="https://qiaomuli150.github.io/QueryAlchemist/"><img alt="Engineering blog" src="https://img.shields.io/badge/blog-5_articles-0072B2.svg"></a>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#system-architecture">Architecture</a> ·
  <a href="#selected-results">Results</a> ·
  <a href="#trade-offs-and-limitations">Limitations</a> ·
  <a href="https://qiaomuli150.github.io/QueryAlchemist/">Blog</a> ·
  <a href="docs/README.md">Docs</a> ·
  <a href="#citation">Citation</a>
</p>

**QueryAlchemist is an LLM agent that turns a credit-modelling objective into a verified, analysis-ready dataset.** It grounds every decision in retrieval over the database schema and its foreign-key graph, agrees a versioned dataset specification with the analyst, and runs SQL only through a governed path, reusing a verified query whenever a request matches one.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="figures/brand/highlights-dark.png">
    <img alt="Held-out results, v2.0.0: 94% complete schema retrieval with the foreign-key graph, up from 76% (76% fewer misses); 97% of required tables found with no model call, up from 77%; 50% fewer model calls, 42% fewer prompt tokens and 33% less time when a request matches a verified query; governed profiling in 80% of consultations on the lean governed path against 7% for the full pipeline" src="figures/brand/highlights-light.png" width="100%">
  </picture>
</p>

<p align="center"><sub>v2.0.0, held-out evaluation with Qwen3.8-27B on a synthetic credit database. Sample sizes: <a href="#selected-results">Selected results</a> · scope: <a href="#trade-offs-and-limitations">Trade-offs and limitations</a></sub></p>

### Key capabilities

| Capability | What it does |
|---|---|
| **Graph-assisted schema RAG** | BM25 over tables and columns plus a graph of declared foreign keys finds bridge tables and join paths that lexical retrieval alone misses. |
| **Verified-query reuse** | A request that matches a verified query, exactly or with typed parameters, reuses it instead of generating new SQL. |
| **Governed execution** | Every statement is statically checked, approved by the analyst as written, run read-only and verified; each turn runs under hard budgets. |
| **Versioned specification** | Targets, populations, features and windows live in a versioned specification; a changed requirement marks dependent work stale. |
| **Ablation-driven design** | Each layer was measured live against a simpler alternative, and the findings drive the [adaptive routing roadmap](docs/design/WEAKNESSES_AND_FUTURE_DESIGN.md). |

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="figures/architecture/readme/overview-dark.png">
    <img alt="System overview: offline knowledge construction; one consultation turn (gather context, decide, act, SQL from a verified template or the model); governed execution (static checks, approval, read-only run, verify, export)" src="figures/architecture/readme/overview-light.png" width="100%">
  </picture>
</p>

<p align="center"><sub>One consultation turn in steps 1 to 8 (design diagram). Experience references, off by default, are left out; the <a href="figures/architecture/README.md">six detailed diagrams</a> show every component and switch.</sub></p>

## Quick start

```bash
git clone https://github.com/QiaomuLi150/QueryAlchemist.git && cd QueryAlchemist
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m streamlit run app/consultation_app.py       # opens the app with a scripted demo model
```

Or with Docker: `docker build -t queryalchemist . && docker run --rm -p 8501:8501 queryalchemist`.

The scripted session (recommend, specify, extract, approve, inspect the delivery and its verification report) runs offline with no model. To use a real model, set `NL2SQL_LLM_URL` and `NL2SQL_LLM_MODEL` to any OpenAI-compatible endpoint with strict JSON-schema output.

<details>
<summary>Tests, evidence checks and the knowledge build</summary>

- **Tests.** `make test` runs the offline suite on an embedded PostgreSQL (no GPU, no model) and then an exact skip guard; `make test-fast` is the two-minute check. A public clone skips 11 checks that need restricted assets and reports them `NOT_VERIFIED`. The container runs as a non-root user, because the embedded PostgreSQL refuses root; the [Dockerfile](Dockerfile) lists the test commands.
- **Evidence.** `make claims` recomputes the evidence matrix; `python evaluation/tools/make_architecture_diagrams.py --check` checks the diagrams.
- **Knowledge pack.** Rebuilding it needs evaluation files that are not redistributed: `QA_ORIGINAL_ASSETS_DIR=… python scripts/build_knowledge.py --out DIR`.
- **Scenarios.** Reuse, profiling and revision need a deployed model; each is backed by a recorded live run, a deterministic test, or both. The [demonstration guide](docs/demo/DEMONSTRATION_GUIDE.md) maps eight scenarios to what exists and lists what was **not** captured.
- **Guides.** [Getting started](docs/guide/GETTING_STARTED.md) · [model requirements](docs/guide/MODEL_REQUIREMENTS.md) · [troubleshooting](docs/guide/TROUBLESHOOTING.md) · [reproduction guide](docs/REPRODUCE.md)

</details>

## Problem and motivation

A data scientist building a credit model needs more than a query. They choose a target, a population, one row per *what*, features, and observation windows that do not leak the future, and they must find out whether the data supports any of it. The request may be complete, partial or exploratory, and a plausible wrong population passes every structural check. So the system is judged on safety and discipline as well as accuracy: how often a wrong dataset is *published*, whether a request that is not a SQL request is forced into SQL, and whether a changed requirement voids what depended on it.

| The analyst arrives with | QueryAlchemist |
|---|---|
| a fully specified request ("one row per credit account with its limit and worst days past due") | writes the specification and the statement in one turn, and runs it only after approval |
| a partial objective ("compare verified earnings against declarations") | finds what the data offers, asks the one question only the analyst can settle, keeps what is settled |
| an exploratory idea ("something predictive about mortgage escrow, maybe") | compares feasible directions with their data, risks and next step, without forcing SQL |
| "is there enough history for this?" | builds a governed profiling query, runs it after approval, states what is and is not established |
| a question the institution has already verified | reuses the verified statement (exact or typed parameters), re-checked and approved anew |

## System architecture

As the overview diagram above shows, a model-free build offline distils 10,490 construction cases into a read-only pack of 192 verified entries. Online, one consultation turn gathers a budgeted context (BM25 over the principal's authorised catalogue plus a relational graph over declared keys), takes **one typed decision** from the model, and carries it out with deterministic code under a 240 s deadline, at most 4 model calls, 6 retrieval operations and 1 repair. Every statement is checked, shown, approved once, executed read-only and verified. It is one model-driven controller with deterministic services around it, not a multi-agent system. More diagrams: [the detailed overview](figures/architecture/arch_01_system_overview.png), [the sequence of a turn](figures/architecture/arch_02_online_sequence.png), [knowledge construction](figures/architecture/arch_03_knowledge_construction.png), [retrieval and the graph](figures/architecture/arch_04_schema_retrieval_graph.png), [verified reuse](figures/architecture/arch_05_verified_reuse.png), [versioned state](figures/architecture/arch_06_versioned_state.png) ([notes](figures/architecture/README.md)).

**Defaults of the released configuration:** BM25 is the shipped ranker; verified-template reuse **on**; experience references **off** (opt-in); the deterministic clause loop **off**; output contract **on**.

## Technical contributions

1. **Graph-assisted schema discovery.** A 100-table, 950-column catalogue with 140 declared foreign keys does not fit a prompt. BM25 retrieval plus a graph over declared keys (bridge tables, fan-out notes, computed feasibility) raised the pipeline-complete coverage of the retrieved pack on 88 held-out requests from 76.14% to 94.32%, and complete required-table coverage in a separate 60-case experiment from 46/60 to 58/60. These measure *table discovery*, not downstream SQL correctness, and graph expansion is costly. [Article 2](docs/articles/02_enterprise_scale_knowledge_discovery.md)
2. **Institutional knowledge engineering.** 10,490 exposed analytical cases are parsed to SQL ASTs, grouped into patterns and distilled, with no model call, into 192 entries (86 computational patterns, 66 independently verified executable templates, 28 analytical recipes, 12 consultation playbooks). The 192 knowledge entries are not the 192 held-out evaluation cases. [Article 3](docs/articles/03_institutional_experience_and_trusted_reuse.md)
3. **Verified executable reuse.** Exact and typed-parameter matching of the analyst's own words, gated by authorization, schema and documentation digests and an AST guard, then a fresh approval and execution. It is not result caching, and the natural recurrence rate is unknown.
4. **Versioned analytical state.** A specification, its artifacts and their dependencies; a changed requirement marks dependents stale. Nothing stale executed in the comparison, because both arms kept an outer safety boundary.
5. **Governed analytical computation.** Structural checks, one bounded repair, approval bound to the exact statement, read-only execution, an output contract, per-property verification and provenance. This establishes *structural validity*, not semantic correctness; the known limitation **CORR-01** (a key column also listed as a feature is requested twice) is in v2.0.0 and corrected in 2.0.1 (8 of 8 live overlap cases without a repeated column). [Article 4](docs/articles/04_governed_analytical_execution.md)
6. **Evidence-driven architectural selection.** A supplementary study compared layers with simpler alternatives and reported what did not help (see the trade-offs below). [Article 5](docs/articles/05_evaluating_architectural_complexity.md)

## Selected results

Each row names its comparator, denominator and candidate; `I-*` ids are rows of the [evidence matrix](docs/evidence/FINAL_CLAIMS.md) (111 rows, checked by `python evaluation/tools/final_claims.py --check`). The three campaigns (705 live requests in all) are reported separately and **never pooled**. The cases were built, validated and scored by an automated, **model-based** process, with no human review. Every result, every negative finding and the conditions they inherit: [evaluation overview](docs/evaluation/EVALUATION_OVERVIEW.md).

| Question | Result | Comparator and denominator | Claim |
|---|---|---|---|
| Is the retrieved schema complete? | 76% to 94% of requests, 76% fewer misses (76.14% to 94.32%; 16 discordant in favour, none against) | BM25 alone against BM25 + graph services; 88 held-out requests | I-SUP-E12a |
| Are the required tables found? | 77% to 97% complete (46/60 to 58/60) | no graph assistance against graph services; 60 held-out cases, no model | I-SUP-E13a |
| What does reuse save per hit? | calls −50% (2.0 to 1.0), prompt tokens −42.1%, time −32.6%; 100% of eligible hits correct (4/4), 0% false reuse (0/6); natural recurrence unknown | reuse off against on; 10 recurring-request controls | I-SUP-E14b |
| Does a revision leave stale work? | 50% of stale artifacts presented as current, against 0% (2 of 4 against 0) | history only against versioned state; 4 live revision cases | I-SUP-E15c |
| Typed consultation or a simpler conversation? | the conversation with governed tools did better: governed profiling in 80% of cases against 7% (24 of 30 against 2 of 30), with fewer model calls; 0 forced dataset statements in either; reply quality not graded | C1 against C3; 30 consultation cases | I-SUP-E15a |
| What does the full architecture cost? | 2.26 times the prompt tokens and 2.7 times the wall time, with no accuracy gain on fully specified extraction | A3 typed consultation against A1 direct validated SQL; 40 extraction requests | I-SUP-E11a |
| Wrong datasets published | 15% against 35% of requests (3 against 7), at 2.1 times the calls; 65% correct each (13/20); directional only at this size | full system against direct SQL; 20 requests, first candidate `7249200` | I-E2 |
| Offline regression | 2,190 tests; public CI on a clean clone: 2,178 passed, 11 skipped (restricted assets), 1 expected failure | the whole `tests/` suite | C-M01, I-CONF-E1 |

Version 2.0.1 was checked by development qualification only, on small sets with one model; its results, including two failed gates, are in the [release notes](docs/release/RELEASE_NOTES_v2.0.1.md).

## Trade-offs and limitations

- **Safety is bought with cost.** The full consultation architecture used 2.1 times the calls and 4.0 times the prompt tokens of direct SQL on 20 requests (first candidate) and 2.26 times the prompt tokens on 40 (v2.0.0). On single-shot extraction the typed layer did **not** show an accuracy benefit.
- **Several layers did not show a benefit on the workloads measured:** dense and hybrid retrieval on top of the graph (1:0, p = 1.0 at +15.7% tokens; not distinguishable, not equivalent, and which tables each recovered was not recorded); experience references (SQL match 0/2 against 0/2 at +17% prompt tokens, so they are **off by default**); the typed layer against a conversation with governed tools.
- **Meaning is not established.** A wrong population passes every structural check; the analyst's approval is the control for meaning.
- **State and identity are prototype-grade.** Process-local state; the principal is configuration; no authentication.
- **Not a deployed service.** It is a research system on an artificial database; the evaluation cases were written and scored by an automated, model-based process, not graded by people.
- **The evidence is small.** One model, one run per case and arm, 4 to 40 cases per slice, shared GPUs, an artificial and regular 100-table database. Natural recurrence of real requests is unknown.
- **Next.** The evidence motivates *adaptive execution paths*: reuse first, a direct governed path for fully specified requests, a tool-equipped conversation over versioned state, the full turn as fallback. **This is a proposal, not implemented.** [Weaknesses and future design](docs/design/WEAKNESSES_AND_FUTURE_DESIGN.md).

## Documentation and engineering articles

| Start with | For |
|---|---|
| [Documentation index](docs/README.md) | everything below, grouped by purpose |
| [Design story](docs/design/DESIGN_STORY.md) | motivation to future work in one page, with a card per mechanism |
| [System design](docs/SYSTEM_DESIGN.md), [decision register](docs/ARCHITECTURE_DECISIONS.md) (23 decisions) | components, algorithms, complexity, alternatives |
| [Traceability map](docs/design/TRACEABILITY_MAP.md) | requirement, design, evidence |
| [Technical interview guide](docs/TECHNICAL_INTERVIEW_GUIDE.md) | hard questions with code references |

<a id="engineering-articles"></a>Five engineering case studies ([index](docs/articles/README.md), also on the [engineering blog](https://qiaomuli150.github.io/QueryAlchemist/)): [1 Inside QueryAlchemist](docs/articles/01_inside_queryalchemist.md) · [2 Schema discovery with lexical retrieval and relational graphs](docs/articles/02_enterprise_scale_knowledge_discovery.md) · [3 Institutional knowledge and verified reuse](docs/articles/03_institutional_experience_and_trusted_reuse.md) · [4 Governed execution and versioned state](docs/articles/04_governed_analytical_execution.md) · [5 Evaluating architectural complexity](docs/articles/05_evaluating_architectural_complexity.md).

## Repository map

<details>
<summary>What each top-level folder holds</summary>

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

</details>

## Citation

If you refer to QueryAlchemist, please cite it with GitHub's *Cite this repository* button (it reads [CITATION.cff](CITATION.cff)) or:

```bibtex
@software{queryalchemist2026,
  author  = {{QiaomuLi150}},
  title   = {QueryAlchemist: an LLM agent for verified dataset engineering in consumer-credit modelling},
  version = {2.0.1},
  year    = {2026},
  url     = {https://github.com/QiaomuLi150/QueryAlchemist},
  license = {Apache-2.0}
}
```

## Release, reproducibility and licence

- **Releases.** [v2.0.1](docs/release/RELEASE_NOTES_v2.0.1.md), a maintenance release that stops a key column from being repeated in some datasets and corrects the routing of table requests ([identity](docs/release/RELEASE_IDENTITY_v2.0.1.json)). The v2.0.0 runtime commit and knowledge-pack digest are in [publication preparation](docs/release/PUBLICATION_PREPARATION.md). Every release is listed in the [changelog](CHANGELOG.md).

- **History.** Versions 1.x (v1.2.1, v1.3.0) were a seven-table consultant on a Home Credit-style synthetic sample. Their results describe that system, are kept in [PROJECT_HISTORY.md](docs/PROJECT_HISTORY.md) and the archived editions, and are not evidence about v2.0.0.
- **Data.** The original database is artificial (seed 20261121, SHA-256-verified on every load): its values were fabricated or altered so that no record corresponds to a real person, account or organisation, and its schema and documentation reflect consumer-credit analytics practice. The program that produced it was not recovered. The evaluation question and scenario files are not redistributed; only their hashes are in the repository.
- **Evaluation.** The held-out campaigns were written and scored by an automated, model-based process, not by human peer review or third-party replication. No legal clearance and no production-readiness claim is made.
- **Licence.** Apache-2.0 ([LICENSE](LICENSE)). [Security](docs/guide/SECURITY.md) · [Changelog](CHANGELOG.md) · [Limitations](docs/LIMITATIONS_AND_BOUNDARIES.md)
