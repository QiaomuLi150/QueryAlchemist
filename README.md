# QueryAlchemist

[![ci](https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/QiaomuLi150/QueryAlchemist/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](.python-version)

**An experience-augmented, knowledge-grounded AI data consultant for consumer-credit modelling.**

QueryAlchemist helps an analyst go from a modelling objective to a modelling-ready dataset. It is designed to:
- explore what they want to model;
- discover what the database actually holds;
- assess whether the data can support it;
- recommend grounded approaches;
- clarify and refine requirements into a versioned specification;
- extract the dataset under the analyst's explicit approval;
- reuse institutional knowledge that has been independently verified.

It is a **production-oriented system design prototype** on a synthetic 100-table consumer-credit database. It is not a deployed multi-tenant service, and it is not a universal NL2SQL system.

> [!NOTE]
> **Status.** The system was independently evaluated at commit `7249200` (institutional pack SHA-256 `3ca039c9…`): 297 live requests on new sealed cases, with favourable and unfavourable results alike (below). That evaluation found a metadata defect and several smaller issues, which version 2.0.0 corrects in a bounded pass ([release correction record](docs/evidence/RELEASE_CORRECTION.md); corrected pack `15a41e58…`). **The corrected candidate was then independently confirmed in a separate campaign** (134 live requests on 36 new sealed cases, none failed): a pass with one minor contract bug and no new safety, authorization, cache-integrity or state-integrity violation. No measurement of one version is carried to the other, the two campaigns are never pooled, and every number below is labelled.

![Architecture](figures/final/fig_f1_architecture.png)

*Design diagram, no measurement. Grey: the analyst decides; orange: a language model proposes; blue: deterministic code; green: the offline authority.*

## What it does

| The analyst arrives with | QueryAlchemist |
| --- | --- |
| a fully specified request ("one row per credit account with its limit and worst days past due") | writes the specification and the statement in one turn, asks nothing, and runs it only after approval |
| a partial objective ("compare verified earnings against declarations") | finds what the data offers, asks one question only the analyst can settle, and keeps what is settled |
| an exploratory idea ("something predictive about mortgage escrow, maybe") | compares feasible directions with their data, risks and next step, without forcing SQL |
| "is there enough history for this?" | builds a governed profiling query (rows, date coverage, missingness), runs it after approval, and states what is and is not established |
| a question the institution has already verified | reuses the verified statement (exact or with typed parameters), still re-checked and approved anew |

## How it works

Three knowledge sources feed **one typed decision per step**, and deterministic code carries the decision out:
- **Schema RAG** says what information exists. It uses BM25 over the principal's authorised catalogue, a 4,000-token budget with required tables pinned, and bounded retrieval (the model's own queries and declared-key expansion; the deterministic clause loop is off, because it lowered recall).
- **Experience RAG** says how similar problems are approached. At most one recipe, playbook and computation pattern per turn come from a read-only, independently verified institutional pack, grounded in the current scope. **It is opt-in:** its selection was measured and corrected, but no benefit of injecting references has been shown. Independently verified executable reuse is separate and on by default.
- **The PK/FK graph** says how data connects. It works from declared keys only, and it decides join paths, feasibility, and which tables a recipe may add.

Execution is governed:
- static checks (including that the SQL keeps the columns the analyst agreed) and a dry run come first;
- the analyst approves the exact statement, and the approval is bound to that SQL, schema, principal, session and specification;
- execution is read-only;
- every delivered dataset carries a per-property verification report, in which semantic fidelity is always `unestablished`.

**Release defaults** (the configuration that was independently confirmed, runtime `8c01879`): experience references **off** (opt-in; when switched on they use the selection policy `release_correction_v1`), verified-template reuse **on**, deterministic clause loop **off**, output contract **on**. Every turn runs under a 240-second deadline, at most four model calls, six retrieval operations and one repair.

Full description: [System design](docs/SYSTEM_DESIGN.md) · [Decision register (23 decisions)](docs/ARCHITECTURE_DECISIONS.md) · [Technical interview guide](docs/TECHNICAL_INTERVIEW_GUIDE.md) · [Institutional knowledge](docs/KNOWLEDGE.md).

## Evidence

All values are traced in [the evidence-to-claim matrix](docs/evidence/FINAL_CLAIMS.md) (`python evaluation/tools/final_claims.py --check` verifies it). `I-*` rows are aggregates of the independent evaluation of `7249200`, transcribed; `C-*` rows are checks of the corrected candidate on development material.

**Independent evaluation of 7249200** (297 live requests, none failed; small samples, wide intervals):

| Question | Result | |
| --- | --- | --- |
| Correct datasets, 20 unseen requests | 13/20 against 13/20 for direct SQL | tie |
| Wrong datasets published | 3 against 7, at 2.1 times the calls | favourable, at a cost |
| SQL forced on a request that is not a SQL request | 0 of 5 against 3 of 5 for a chat baseline | favourable |
| Strict SQL match on partially specified requests | 1 of 5 against 3 of 5 | **unfavourable** (extra or omitted columns) |
| Exploratory consultation, blinded | 24.4 against 23.3 of 32; interval includes zero | uncertain |
| Relationship text block | 11/18 against 11/18, 37% more prompt tokens | no gain |
| Experience references | 3 of 8 covered recipes injected; irrelevant playbooks on 5 of 6 off-domain requests; benefit not established | **unfavourable** |
| Verified reuse, live | 4/4 eligible reused, 0/2 false; 50% fewer calls on those | favourable, narrow |
| Verified templates usable | 51 of 66: a metadata defect disabled 15 | **defect** |
| Scale | context constant to 5,000 tables; governance overhead flat to 1,000,000 rows; live concurrency measured at 3 points | preliminary |
| Reliability | 8/8 controls; 221 of 283 mutants detected | strong, with limits |

**Corrected candidate, independent confirmation** (`8c01879`; a separate campaign, 134 of 190 requests, all ok; release defaults fixed in advance, none tuned on these results):

| Question | Result | |
| --- | --- | --- |
| Verified templates usable | **66 of 66** eligible and executed correctly (the 15 restored); five restored families reused live with one call each; 0 of 1 near miss and 0 of 16 cold requests reused | defect corrected |
| Extraction on 16 new requests | strict match 11/16 against 11/16 for direct SQL; wrong datasets published 3 against 5; delivered 14 against 16; 1.9 times the calls | tie; fewer wrong publications |
| Multi-turn on 8 new cases | SQL-eligible strict match 3/4 against 2/4; SQL forced 0/4 against 1/4; governed profiling of degenerate data 2/2 against 0/2 | favourable, n = 8 |
| Experience references on 12 new cases | off-domain leaks 5 of 6 (first candidate) to 0 of 2; relevant recipe 5/6; **downstream SQL 0/2 against 0/2 at +17% prompt tokens** | no benefit shown; opt-in confirmed |
| New finding `CORR-01` (minor) | a key column also listed as a feature is requested twice; observed twice live; **deliberately not fixed** (it would change the confirmed build); documented limitation | owner decision: leave as a limitation |

**Corrected candidate, development material and tests:**

| Question | Result | |
| --- | --- | --- |
| Templates usable | 66/66 eligible; every statement equals the independent reference; pack rebuild byte-identical | deterministic |
| Reference selection | held-out playbook precision 0.69 to 0.91; off-domain requests receiving a reference 12/12 to 0/12; references opt-in | development estimate |
| Deterministic clause loop | off: complete-context recall 0.30 (loop) to 0.41; P95 192 to 60 ms | development estimate |
| Required tables kept in the SQL context | missing in 8 of 350 scenarios, now 0 | development estimate |
| Agreed output columns | checked before approval; reader equals PostgreSQL on 10,033 of 10,033 statements | deterministic |
| Offline regression | 2,186 passed, 3 skipped, 1 expected failure | developer-run |
| Live smoke with the deployed model | 10 requests, none failed; agreed columns kept in 3 of 3 requests (one a revision); 3 of 3 restored templates reused exactly with no model-written SQL | smoke, not an evaluation |

[Final evaluation report](docs/evaluation/FINAL_EVALUATION_REPORT.md) · [Scalability report](docs/evaluation/SCALABILITY_REPORT.md) · [Release correction record](docs/evidence/RELEASE_CORRECTION.md) · [Live development qualification](docs/LIVE_QUALIFICATION_FINAL.md)

## Quick start

```bash
git clone https://github.com/QiaomuLi150/QueryAlchemist.git && cd QueryAlchemist
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m streamlit run app/consultation_app.py       # scripted demo model: shows the workflow, not model quality
```

- **Real model.** Set `NL2SQL_LLM_URL` and `NL2SQL_LLM_MODEL` to any OpenAI-compatible endpoint with strict JSON-schema output (the development runs used Qwen3.8-27B on vLLM).
- **Switches.** The sidebar switches experience references and verified-template reuse on and off independently.
- **Tests.** `make test` runs the offline suite on an embedded PostgreSQL, with no GPU and no model.
- **Rebuilding the knowledge pack** needs the evaluation assets, which are not redistributed: `QA_ORIGINAL_ASSETS_DIR=… python scripts/build_knowledge.py --out DIR`.

[Reproduction guide](docs/REPRODUCE.md) · [Demonstration workflows](docs/demo/DEMO_FINAL.md)

## Engineering articles

1. [Inside QueryAlchemist](docs/articles/01_inside_queryalchemist.md): architecture, consultation, what is deterministic and what is not.
2. [Enterprise-scale knowledge discovery](docs/articles/02_enterprise_scale_knowledge_discovery.md): schema retrieval, graph grounding, progressive retrieval, context budgets.
3. [Institutional experience and trusted reuse](docs/articles/03_institutional_experience_and_trusted_reuse.md): distillation, independent verification, reuse.
4. [Governed analytical execution](docs/articles/04_governed_analytical_execution.md): specifications, approval, verification, deadlines.

## Limitations

- **Correctness.** The semantic fidelity of arbitrary SQL is unestablished. Wrong populations can pass every structural check; the analyst's approval is the control for meaning.
- **Experience.** References have not been shown to improve reasoning and can displace relevant context; they are opt-in. Executable coverage is narrow: 66 templates, literal wording only. Not every verification mutant was detected (221 of 283).
- **Engineering.** No authenticated identity: the principal is configuration. No durable distributed jobs: state is process-local. Pack integrity is a hash chain, not a signature. Cancelling an abandoned turn does not cancel its HTTP request.
- **Environment.** Inference on a shared server was slow (about 8 tokens per second per stream), and development latencies are not comparable across runs. The data is synthetic (100 rows per table), and the evidence comes from one model and small samples.

Full list: [docs/LIMITATIONS_AND_BOUNDARIES.md](docs/LIMITATIONS_AND_BOUNDARIES.md).

## History

Versions 1.x (v1.2.1, v1.3.0) were a seven-table consultant with reviewed SQL operators on a Home Credit-style synthetic sample. Their results describe that system and are not evidence about this one. Examples:
- 99 correct datasets of 308 against 132 and 158 for direct SQL;
- 546/546 datasets equal to an oracle up to about ten million aggregate rows;
- 96/96 single executions under concurrent approval.

They are kept in [docs/PROJECT_HISTORY.md](docs/PROJECT_HISTORY.md), the [v1.3.0 article edition](docs/articles/v1_3_edition/), [docs/evaluation/](docs/evaluation/) and [docs/evidence/EVALUATION_REGISTER.md](docs/evidence/EVALUATION_REGISTER.md). The v1.x application remains in the repository (`app/consultant_app.py`, `nl2sql/consultant/`) for reproducibility of those results.

## Data, licence and authorship

The original database is artificial (seed 20261121, SHA-256-verified on every load): its values were fabricated or altered so that no record corresponds to a real person, account or organisation, and its schema and documentation reflect consumer-credit analytics practice. The program that produced it was not recovered. No consumer-credit dataset records are distributed. The evaluation question and scenario files are not redistributed; only their hashes are in the repository.

Apache-2.0 ([LICENSE](LICENSE)). [Documentation index](docs/README.md) · [Security](docs/guide/SECURITY.md) · [Changelog](CHANGELOG.md)
