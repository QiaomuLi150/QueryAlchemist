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
  <a href="#trade-offs-and-scope">Scope</a> ·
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

<p align="center"><sub>v2.0.0, held-out evaluation with Qwen3.8-27B on a synthetic credit database. Sample sizes: <a href="#selected-results">Selected results</a> · scope: <a href="#trade-offs-and-scope">Trade-offs and scope</a></sub></p>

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
- **Knowledge pack.** Rebuilding it uses the private evaluation files: `QA_ORIGINAL_ASSETS_DIR=… python scripts/build_knowledge.py --out DIR`.
- **Scenarios.** Reuse, profiling and revision need a deployed model; each is backed by a recorded live run, a deterministic test, or both. The [demonstration guide](docs/demo/DEMONSTRATION_GUIDE.md) maps eight scenarios to the scripted run, live record or test behind each.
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

As the overview diagram above shows, a model-free offline build distils 10,490 exposed analytical cases into a read-only pack of 192 entries, including 66 independently verified executable templates. Online, one consultation turn gathers a budgeted context (BM25 over the principal's authorised catalogue plus a relational graph over declared keys), takes **one typed decision** from the model, and carries it out with deterministic code under a 240 s deadline, at most 4 model calls, 6 retrieval operations and 1 repair. Every statement is checked, shown, approved once, executed read-only and verified. It is a single model-driven controller with deterministic services around it. More diagrams: [the detailed overview](figures/architecture/arch_01_system_overview.png), [the sequence of a turn](figures/architecture/arch_02_online_sequence.png), [knowledge construction](figures/architecture/arch_03_knowledge_construction.png), [retrieval and the graph](figures/architecture/arch_04_schema_retrieval_graph.png), [verified reuse](figures/architecture/arch_05_verified_reuse.png), [versioned state](figures/architecture/arch_06_versioned_state.png) ([notes](figures/architecture/README.md)).

**Defaults of the released configuration:** BM25 is the shipped ranker; verified-template reuse **on**; experience references **off** (opt-in); the deterministic clause loop **off**; output contract **on**.

## Technical contributions

1. **Graph-assisted schema discovery.** A 100-table, 950-column catalogue with 140 declared foreign keys is too large for a single prompt. BM25 retrieval plus a graph over declared keys (bridge tables, fan-out notes, computed feasibility) raised the pipeline-complete coverage of the retrieved pack on 88 held-out requests from 76.14% to 94.32%, and complete required-table coverage in a separate 60-case experiment from 46/60 to 58/60. Both measure *table discovery*, the input to SQL generation; graph expansion adds context tokens. [Article 2](docs/articles/02_enterprise_scale_knowledge_discovery.md)
2. **Institutional knowledge engineering.** 10,490 exposed analytical cases are parsed to SQL ASTs, grouped into patterns and distilled, with no model call, into 192 entries (86 computational patterns, 66 independently verified executable templates, 28 analytical recipes, 12 consultation playbooks). The knowledge entries and the 192 held-out evaluation cases are separate sets. [Article 3](docs/articles/03_institutional_experience_and_trusted_reuse.md)
3. **Verified executable reuse.** Exact and typed-parameter matching of the analyst's own words, gated by authorization, schema and documentation digests and an AST guard, then a fresh approval and execution, so each reuse runs on current data.
4. **Versioned analytical state.** A specification, its artifacts and their dependencies; a changed requirement marks dependents stale. In the comparison, versioned state presented no stale artifact as current, against 2 of 4 with history alone.
5. **Governed analytical computation.** Structural checks, one bounded repair, approval bound to the exact statement, read-only execution, an output contract, per-property verification and provenance. Verification establishes *structural validity*, and the analyst's approval confirms meaning. Release 2.0.1 corrects **CORR-01**, a key column also listed as a feature being requested twice in v2.0.0 (8 of 8 live overlap cases now without a repeated column). [Article 4](docs/articles/04_governed_analytical_execution.md)
6. **Evidence-driven architectural selection.** A supplementary study compared each layer with a simpler alternative and identified where the simpler path performs as well (see the trade-offs below). [Article 5](docs/articles/05_evaluating_architectural_complexity.md)

## Selected results

Each row names its comparator, denominator and candidate; `I-*` ids are rows of the [evidence matrix](docs/evidence/FINAL_CLAIMS.md) (111 rows, checked by `python evaluation/tools/final_claims.py --check`). The three campaigns (705 live requests in all) are reported separately and **never pooled**. The cases were built, validated and scored by an automated, **model-based** process. Every result and the conditions it inherits: [evaluation overview](docs/evaluation/EVALUATION_OVERVIEW.md).

| Question | Result | Comparator and denominator | Claim |
|---|---|---|---|
| Is the retrieved schema complete? | 76% to 94% of requests, 76% fewer misses (76.14% to 94.32%; 16 discordant in favour, none against) | BM25 alone against BM25 + graph services; 88 held-out requests | I-SUP-E12a |
| Are the required tables found? | 77% to 97% complete (46/60 to 58/60) | no graph assistance against graph services; 60 held-out cases, no model | I-SUP-E13a |
| What does reuse save per hit? | calls −50% (2.0 to 1.0), prompt tokens −42.1%, time −32.6%; 100% of eligible hits correct (4/4), 0% false reuse (0/6) | reuse off against on; 10 recurring-request controls | I-SUP-E14b |
| Does a revision leave stale work? | 50% of stale artifacts presented as current, against 0% (2 of 4 against 0) | history only against versioned state; 4 live revision cases | I-SUP-E15c |
| Typed consultation or a simpler conversation? | the conversation with governed tools did better: governed profiling in 80% of cases against 7% (24 of 30 against 2 of 30), with fewer model calls; 0 forced dataset statements in either; reply quality outside the scoring | C1 against C3; 30 consultation cases | I-SUP-E15a, I-SUP-E15b |
| What does the full architecture cost? | 2.26 times the prompt tokens and 2.7 times the wall time, with the same relaxed computational match on fully specified extraction (80% each, 32/40) | A3 typed consultation against A1 direct validated SQL; 40 extraction requests | I-SUP-E11a |
| Wrong datasets published | 15% against 35% of requests (3 against 7), at 2.1 times the calls; 65% correct each (13/20); directional at this sample size | full system against direct SQL; 20 requests, first candidate `7249200` | I-E2 |
| Offline regression | 2,384 tests; public CI on a clean clone of `main`: 2,372 passed, 11 skipped (restricted assets), 1 expected failure | the whole `tests/` suite | [CI](https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml) |

Version 2.0.1's development qualification, gate by gate, is in the [release notes](docs/release/RELEASE_NOTES_v2.0.1.md).

## Trade-offs and scope

- **Governance has a measured cost.** The full consultation architecture used 2.1 times the calls and 4.0 times the prompt tokens of direct SQL on 20 requests (first candidate) and 2.26 times the prompt tokens on 40 (v2.0.0). On fully specified single-shot extraction, direct validated SQL reached the same relaxed match rate, which is why the roadmap routes those requests to a direct governed path.
- **Ablations show where a simpler path is enough:** dense and hybrid retrieval on top of the graph (1:0 discordant, p = 1.0, at +15.7% tokens); experience references (SQL match 0/2 against 0/2 at +17% prompt tokens, so they ship **off by default**); and a conversation with governed tools in place of the typed layer for consultation.
- **Meaning stays with the analyst.** Structural checks confirm names, joins and the output contract; the analyst's approval confirms that a population means what they intended.
- **Prototype-grade state and identity.** State is process-local and the principal comes from configuration; authentication is outside the prototype's scope.
- **Research scope.** A research system on a synthetic 100-table credit database, evaluated with one model, one run per case and arm, 4 to 88 cases per slice, on shared GPUs; the cases were written and scored by an automated, model-based process. How often real requests recur is the next measurement.
- **Next.** The evidence motivates *adaptive execution paths*: reuse first, a direct governed path for fully specified requests, a tool-equipped conversation over versioned state, and the full turn as fallback. This is the proposed next design: [weaknesses and future design](docs/design/WEAKNESSES_AND_FUTURE_DESIGN.md).

## Documentation and engineering articles

| Start with | For |
|---|---|
| [Documentation index](docs/README.md) | everything below, grouped by purpose |
| [Design story](docs/design/DESIGN_STORY.md) | motivation to future work in one page, with a card per mechanism |
| [System design](docs/SYSTEM_DESIGN.md), [decision register](docs/ARCHITECTURE_DECISIONS.md) (23 decisions) | components, algorithms, complexity, alternatives |
| [Traceability map](docs/design/TRACEABILITY_MAP.md) | requirement, design, evidence |
| [Technical interview guide](docs/TECHNICAL_INTERVIEW_GUIDE.md) | hard questions with code references |

<a id="engineering-articles"></a>Five engineering case studies ([index](docs/articles/README.md), also on the [engineering blog](https://qiaomuli150.github.io/QueryAlchemist/)): [1 Inside QueryAlchemist](docs/articles/01_inside_queryalchemist.md) · [2 Enterprise-scale knowledge discovery](docs/articles/02_enterprise_scale_knowledge_discovery.md) · [3 Institutional experience and trusted reuse](docs/articles/03_institutional_experience_and_trusted_reuse.md) · [4 Governed analytical execution](docs/articles/04_governed_analytical_execution.md) · [5 Evaluating architectural complexity](docs/articles/05_evaluating_architectural_complexity.md).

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
- **History.** Versions 1.x (v1.2.1, v1.3.0) were a seven-table consultant on a Home Credit-style synthetic sample. Their results describe that system and are kept in [PROJECT_HISTORY.md](docs/PROJECT_HISTORY.md) and the archived editions.
- **Data.** The original database is artificial (seed 20261121, SHA-256-verified on every load): its values were fabricated or altered so that no record corresponds to a real person, account or organisation, and its schema and documentation reflect consumer-credit analytics practice. The evaluation question and scenario files are kept private; the repository holds their hashes.
- **Evaluation.** The held-out campaigns were written and scored by an automated, model-based process.
- **Licence.** Apache-2.0 ([LICENSE](LICENSE)). [Security](docs/guide/SECURITY.md) · [Changelog](CHANGELOG.md) · [Scope and boundaries](docs/LIMITATIONS_AND_BOUNDARIES.md)
