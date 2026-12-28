# Documentation index

The root [README](../README.md) is the shortest way in. This page groups everything else by purpose and names the **authoritative** source for each topic. Pages describing **version 2.0.0** (runtime commit `8c01879`, institutional pack `15a41e58…`) and its maintenance release [2.0.1](release/RELEASE_NOTES_v2.0.1.md) come first; pages about earlier versions are under [History and archive](#history-and-archive), and each carries a banner saying so.

## Start here

| If you are | Read, in this order |
|---|---|
| **a recruiter** | the [README](../README.md) (value, contributions, measured results), then the [evaluation overview](evaluation/EVALUATION_OVERVIEW.md) |
| **a hiring manager** | the [design story](design/DESIGN_STORY.md), the [architecture diagrams](../figures/architecture/README.md), the [decision register](ARCHITECTURE_DECISIONS.md), then [weaknesses and future design](design/WEAKNESSES_AND_FUTURE_DESIGN.md) |
| **an engineer** | the [quick start](demo/DEMONSTRATION_GUIDE.md), the [runtime dependency map](repository/RUNTIME_DEPENDENCY_MAP.md), [REPRODUCE.md](REPRODUCE.md) |
| **preparing for an interview** | the [technical interview guide](TECHNICAL_INTERVIEW_GUIDE.md) with the [traceability map](design/TRACEABILITY_MAP.md) |

## System design

| Read | For | Authoritative |
|---|---|:-:|
| [design/DESIGN_STORY.md](design/DESIGN_STORY.md) | motivation, problem, requirements, data, algorithms, architecture, alternatives, evaluation, trade-offs, limits and future work in one page, with a card per mechanism | navigation |
| [SYSTEM_DESIGN.md](SYSTEM_DESIGN.md) | components, runtime sequence, trust boundaries, data infrastructure, algorithms and complexity, scalability, a production sketch | **yes** |
| [ARCHITECTURE_DECISIONS.md](ARCHITECTURE_DECISIONS.md) | 23 decisions: requirement, alternatives, mechanism, cost, failure modes, evidence class, when an alternative is better | **yes** |
| [design/TRACEABILITY_MAP.md](design/TRACEABILITY_MAP.md) | requirement to design to evidence, and the 23 decisions to their claim ids | navigation |
| [design/WEAKNESSES_AND_FUTURE_DESIGN.md](design/WEAKNESSES_AND_FUTURE_DESIGN.md) | twelve current weaknesses with evidence; **proposed** adaptive execution paths (not implemented) | |
| [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md) | the original product requirements and where each stands | **yes** |
| [LIMITATIONS_AND_BOUNDARIES.md](LIMITATIONS_AND_BOUNDARIES.md) | what the system does not do and what the evidence does not show | **yes** |
| [../figures/architecture/](../figures/architecture/README.md) | the six architecture diagrams, one visual language, with sources and the command that regenerates them | **yes** |

## Algorithms and implementation

| Topic | Read |
|---|---|
| Schema RAG, BM25 and BM25F, context budgets, progressive retrieval | [SYSTEM_DESIGN.md §4.2 and §8.1](SYSTEM_DESIGN.md), [ADR-01, ADR-02, ADR-04](ARCHITECTURE_DECISIONS.md), [RETRIEVAL_FIRST_CONTEXT.md](RETRIEVAL_FIRST_CONTEXT.md) (stage record) |
| Relational graph algorithms | [SYSTEM_DESIGN.md §4.3 and §8.2](SYSTEM_DESIGN.md), [ADR-03](ARCHITECTURE_DECISIONS.md), [supplementary/GRAPH_SERVICE_EVALUATION.md](supplementary/GRAPH_SERVICE_EVALUATION.md) |
| SQL AST analysis, institutional knowledge construction | [SYSTEM_DESIGN.md §3](SYSTEM_DESIGN.md), [KNOWLEDGE.md](KNOWLEDGE.md), [ADR-05, 06, 18, 19, 23](ARCHITECTURE_DECISIONS.md) |
| Verified executable reuse | [SYSTEM_DESIGN.md §4.8](SYSTEM_DESIGN.md), [ADR-15 to 17](ARCHITECTURE_DECISIONS.md), [supplementary/WORKLOAD_EFFICIENCY_REPORT.md](supplementary/WORKLOAD_EFFICIENCY_REPORT.md) |
| Typed consultation, versioned state | [CONSULTATION.md](CONSULTATION.md), [SYSTEM_DESIGN.md §4.5 and §4.6](SYSTEM_DESIGN.md), [ADR-11 to 14](ARCHITECTURE_DECISIONS.md) |
| SQL governance, approval, verification, deadlines | [SYSTEM_DESIGN.md §4.9 to §4.11](SYSTEM_DESIGN.md), [ADR-20 to 22](ARCHITECTURE_DECISIONS.md), [authorization/BOUNDARY.md](authorization/BOUNDARY.md) |
| Which module runs on the default path | [repository/RUNTIME_DEPENDENCY_MAP.md](repository/RUNTIME_DEPENDENCY_MAP.md) |

## Evaluation

| Read | For |
|---|---|
| [evaluation/EVALUATION_OVERVIEW.md](evaluation/EVALUATION_OVERVIEW.md) | the campaigns, the results by question, the negative and inconclusive findings, the conditions every number inherits |
| [evidence/FINAL_CLAIMS.md](evidence/FINAL_CLAIMS.md) | **the authoritative evidence-to-claim matrix** (111 rows; CSV and JSON beside it); `python evaluation/tools/final_claims.py --check` |
| [evaluation/FINAL_EVALUATION_REPORT.md](evaluation/FINAL_EVALUATION_REPORT.md), [evaluation/SCALABILITY_REPORT.md](evaluation/SCALABILITY_REPORT.md) | the first and the confirmation campaigns, scale and reliability |
| [supplementary/README.md](supplementary/README.md) | the supplementary study (E11 to E16): comparators, retrieval rankers, graph services, workload efficiency, conversational orchestration |
| [evidence/RELEASE_CORRECTION.md](evidence/RELEASE_CORRECTION.md) | the bounded correction after the first independent evaluation |
| [r2/](r2/README.md) | the qualification record of 2.0.1: plans, failed and passed runs, amendments, receipts |
| [LIVE_QUALIFICATION_FINAL.md](LIVE_QUALIFICATION_FINAL.md), [LIVE_QUALIFICATION_STAGE3A.md](LIVE_QUALIFICATION_STAGE3A.md) | the live development qualification and an earlier smoke stage |

## Engineering

| Read | For |
|---|---|
| [demo/DEMONSTRATION_GUIDE.md](demo/DEMONSTRATION_GUIDE.md) | installation, launch, the scripted and live modes, and the eight demonstration scenarios |
| [REPRODUCE.md](REPRODUCE.md) | environment, the database, the pack, the tests, the evidence tools, and the asset restrictions |
| [demo/DEMO_FINAL.md](demo/DEMO_FINAL.md) | the typed live workflows with their evidence |
| [guide/SECURITY.md](guide/SECURITY.md) | the threat model and safe use (partly v1.x) |
| [repository/](repository/REPOSITORY_INVENTORY.md) | the [inventory](repository/REPOSITORY_INVENTORY.md), the [dependency map](repository/RUNTIME_DEPENDENCY_MAP.md), the [restructuring plan](repository/REPOSITORY_RESTRUCTURING_PLAN.md) and the [overhaul report](repository/R1_OVERHAUL_REPORT.md), the [correction report](repository/R1_CORRECTION_REPORT.md) after the independent review and its [reviewer handoff](repository/R1_REVIEWER_HANDOFF.md) |
| [release/PUBLICATION_PREPARATION.md](release/PUBLICATION_PREPARATION.md), [release/DATA_PROVENANCE.md](release/DATA_PROVENANCE.md) | identities, the publication audit, what data is and is not distributed |

## Interview preparation

[TECHNICAL_INTERVIEW_GUIDE.md](TECHNICAL_INTERVIEW_GUIDE.md): the design, the algorithms with complexity, the evidence, the hard questions and the failure modes, with code references. Pair it with the [traceability map](design/TRACEABILITY_MAP.md) and [weaknesses and future design](design/WEAKNESSES_AND_FUTURE_DESIGN.md).

## Engineering articles

[articles/](articles/README.md): five case studies, also published on the [engineering blog](https://qiaomuli150.github.io/QueryAlchemist/). [1 Inside QueryAlchemist](articles/01_inside_queryalchemist.md) · [2 Schema discovery with lexical retrieval and relational graphs](articles/02_enterprise_scale_knowledge_discovery.md) · [3 Institutional knowledge and verified reuse](articles/03_institutional_experience_and_trusted_reuse.md) · [4 Governed execution and versioned state](articles/04_governed_analytical_execution.md) · [5 Evaluating architectural complexity](articles/05_evaluating_architectural_complexity.md).

## History and archive

Everything below is kept as published and is **not evidence about v2.0.0**. Versions 1.x (v1.2.1, v1.3.0) were a seven-table consultant with reviewed operators on a Home Credit-style synthetic sample.

- **Design records of v1.x:** [CONSULTANT.md](CONSULTANT.md), [ARCHITECTURE.md](ARCHITECTURE.md), [guide/ARCHITECTURE_GUIDE.md](guide/ARCHITECTURE_GUIDE.md), [guide/SQL_ENGINE.md](guide/SQL_ENGINE.md), [adr/](adr/README.md) (nine v1.x decision records, distinct from the 23-decision register), [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md), [authorization/BOUNDARY.md](authorization/BOUNDARY.md).
- **Demonstrations of v1.x:** [demo/APPLICATION_WALKTHROUGH.md](demo/APPLICATION_WALKTHROUGH.md), [demo/WALKTHROUGH.md](demo/WALKTHROUGH.md), [demo/DEMO_SCENARIOS.md](demo/DEMO_SCENARIOS.md), [demo/QA_APP.md](demo/QA_APP.md), `../demo/transcripts/`.
- **Evaluation of v1.x:** [evaluation/COMPREHENSIVE_EVALUATION_REPORT.md](evaluation/COMPREHENSIVE_EVALUATION_REPORT.md), [evaluation/QUESTION_BANK_EVALUATION_V130.md](evaluation/QUESTION_BANK_EVALUATION_V130.md), [evidence/EVALUATION_REGISTER.md](evidence/EVALUATION_REGISTER.md), [evidence/CLAIM_MATRIX.md](evidence/CLAIM_MATRIX.md), [evidence/EVIDENCE_INDEX.md](evidence/EVIDENCE_INDEX.md), [evidence/PUBLIC_CLAIMS_AND_AUDIT_COVERAGE.md](evidence/PUBLIC_CLAIMS_AND_AUDIT_COVERAGE.md), [evidence/STOP_CAUSES_QB_V130.md](evidence/STOP_CAUSES_QB_V130.md), [evidence/DERIVED_METRICS_QB_V130.md](evidence/DERIVED_METRICS_QB_V130.md), [evidence/ERRATUM_HOST_LOAD.md](evidence/ERRATUM_HOST_LOAD.md), [PROJECT_HISTORY.md](PROJECT_HISTORY.md).
- **Practical applicability and limits:** [design/WORKLOAD_APPLICABILITY.md](design/WORKLOAD_APPLICABILITY.md), [design/NONFUNCTIONAL_REQUIREMENTS.md](design/NONFUNCTIONAL_REQUIREMENTS.md), [design/RELEASE_ARCHITECTURE.md](design/RELEASE_ARCHITECTURE.md), [design/EVIDENCE_GAPS.md](design/EVIDENCE_GAPS.md).
- **Guides for v2:** [guide/GETTING_STARTED.md](guide/GETTING_STARTED.md) (install, quick check, start, stop), [guide/MODEL_REQUIREMENTS.md](guide/MODEL_REQUIREMENTS.md) (the endpoint contract and the credential), [guide/TROUBLESHOOTING.md](guide/TROUBLESHOOTING.md).
- **Guides written for v1.x:** [guide/INSTALL.md](guide/INSTALL.md), [guide/INSTALL_CHECK.md](guide/INSTALL_CHECK.md), [guide/REPRODUCIBILITY.md](guide/REPRODUCIBILITY.md), [guide/LIMITATIONS.md](guide/LIMITATIONS.md).
- **Related work:** [related-work/RELATED_WORK_AND_DIFFERENTIATION.md](related-work/RELATED_WORK_AND_DIFFERENTIATION.md) (written for frozen V1.2.1), [related-work/REFERENCE_VERIFICATION.md](related-work/REFERENCE_VERIFICATION.md).
- **Release records:** [release/RELEASE_NOTES_v1.3.0.md](release/RELEASE_NOTES_v1.3.0.md), [release/SANITIZATION_SUMMARY.md](release/SANITIZATION_SUMMARY.md), [evidence/REFERENCE_SELECTION.md](evidence/REFERENCE_SELECTION.md).
- **Earlier article editions:** [articles/v1_3_edition/](articles/v1_3_edition/), [articles/first_edition/](articles/first_edition/README.md), [articles/EVIDENCE_TRACE.md](articles/EVIDENCE_TRACE.md), [articles/FIGURES.md](articles/FIGURES.md), [articles/EDITORIAL_WORKFLOW.md](articles/EDITORIAL_WORKFLOW.md).
- **Harnesses and raw receipts:** [../evaluation/](../evaluation/README.md).
