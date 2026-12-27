# Documentation index

The root [README](../README.md) is the shortest way in. Pages describing **version 2.0.0** (runtime commit `8c01879`, the independently confirmed correction of the first candidate `7249200`) come first. Pages about earlier versions follow under **History**; each carries a banner saying so.

## Version 2.0.0

| Read | For |
| --- | --- |
| [SYSTEM_DESIGN.md](SYSTEM_DESIGN.md) | the whole architecture: components, interfaces, state, trust boundaries, failure modes, critical paths, deterministic vs model-dependent |
| [ARCHITECTURE_DECISIONS.md](ARCHITECTURE_DECISIONS.md) | 23 decisions, each with alternatives, mechanism, cost, failure modes, evidence class and when an alternative is better |
| [TECHNICAL_INTERVIEW_GUIDE.md](TECHNICAL_INTERVIEW_GUIDE.md) | a study guide: the design, the algorithms, the evidence and the hard questions, with code references |
| [evidence/RELEASE_CORRECTION.md](evidence/RELEASE_CORRECTION.md) | the bounded correction pass after the independent evaluation: defect by defect, defaults, evidence, limits |
| [KNOWLEDGE.md](KNOWLEDGE.md) | institutional knowledge: policy, construction, verification, retrieval, reuse |
| [CONSULTATION.md](CONSULTATION.md) | the consultation controller in reference form |
| [articles/](articles/README.md) | four engineering articles |
| [evidence/FINAL_CLAIMS.md](evidence/FINAL_CLAIMS.md) | the evidence-to-claim matrix (also CSV and JSON), checked by `evaluation/tools/final_claims.py --check` |
| [LIVE_QUALIFICATION_FINAL.md](LIVE_QUALIFICATION_FINAL.md) | the live development qualification (D0/D1/D2), with its pre-registration and deviations |
| [evaluation/FINAL_EVALUATION_REPORT.md](evaluation/FINAL_EVALUATION_REPORT.md), [evaluation/SCALABILITY_REPORT.md](evaluation/SCALABILITY_REPORT.md) | report structures; independent results pending |
| [LIMITATIONS_AND_BOUNDARIES.md](LIMITATIONS_AND_BOUNDARIES.md) | known limitations |
| [REPRODUCE.md](REPRODUCE.md), [demo/DEMO_FINAL.md](demo/DEMO_FINAL.md) | reproduction, demonstration workflows |
| [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md) | the original requirements and where each stands |
| [release/PUBLICATION_PREPARATION.md](release/PUBLICATION_PREPARATION.md) | publication-safety audit, release assembly, outstanding decisions |
| [RETRIEVAL_FIRST_CONTEXT.md](RETRIEVAL_FIRST_CONTEXT.md), [LIVE_QUALIFICATION_STAGE3A.md](LIVE_QUALIFICATION_STAGE3A.md) | stage records of this system (Stages 1 and 3A) |

## History

Versions 1.x (v1.2.1, v1.3.0) were a seven-table consultant with reviewed operators on a Home Credit-style synthetic sample. Their pages and results are kept as published. They are not evidence about the final candidate.

### Start here (v1.x)

1. The root [README](../README.md): the motivation, example workflow, architecture and headline results.
2. [Application walkthrough](demo/APPLICATION_WALKTHROUGH.md): see how an analyst defines, reviews and receives a dataset.
3. [Article 1](articles/v1_3_edition/01_inside_queryalchemist.md): the design and why interpretation is separated from execution.
4. [308-case head-to-head evaluation](evaluation/QUESTION_BANK_EVALUATION_V130.md): the comparative results, trade-offs and failure modes.
5. [Article 4](articles/v1_3_edition/04_versioned_intent_contracts.md): why a verified dataset can still be wrong.
6. [Production readiness](PRODUCTION_READINESS.md): what a deployment would still need, the readiness matrix, proposed metrics and acceptance criteria, and a roadmap.

### Understand the design (v1.x and recovery stages)

- [CONSULTANT.md](CONSULTANT.md): the governed consultant (typed plan, workspace, approval, verification) and its stated limits.
- [adr/](adr/README.md): nine decision records, each with the alternatives rejected.
- [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md): the intended deployment scenario, what is implemented against what is proposed, and the acceptance criteria. Nothing proposed is built.
- [authorization/BOUNDARY.md](authorization/BOUNDARY.md): what is and is not inside the approval gate.
- [guide/ARCHITECTURE_GUIDE.md](guide/ARCHITECTURE_GUIDE.md): the system as implemented, with diagrams. [ARCHITECTURE.md](ARCHITECTURE.md) and [guide/SQL_ENGINE.md](guide/SQL_ENGINE.md) describe the single-question engine beneath the consultant (`nl2sql/qa`).
- Figures: the [architecture overview](../figures/fig0b_architecture_overview.png) and the [component-level diagram](../figures/fig0_architecture.png).

### See it working (v1.x and recovery stages)

- [demo/APPLICATION_WALKTHROUGH.md](demo/APPLICATION_WALKTHROUGH.md): the application's screens in order (scripted model, synthetic data), with the receipts they come from.
- [demo/WALKTHROUGH.md](demo/WALKTHROUGH.md): the longer technical walkthrough (15 to 20 minutes). [demo/DEMO_SCENARIOS.md](demo/DEMO_SCENARIOS.md) and [../demo/transcripts/](../demo/transcripts/): four scripted demonstrations.
- [demo/QA_APP.md](demo/QA_APP.md): running the single-question app (`app/qa_app.py`) against a model endpoint.

### Engineering articles (v1.x and recovery stages)

- [articles/](articles/README.md): four articles, each answering one technical question:
  1. [Beyond Text-to-SQL: Building a Conversational AI Data Consultant](articles/v1_3_edition/01_inside_queryalchemist.md)
  2. [Scaling Governed Analytics to Ten Million Records](articles/v1_3_edition/02_scaling_the_data_plane.md)
  3. [Scaling an LLM Analytics System: From Serving Throughput to Correct Dataset Delivery](articles/v1_3_edition/03_high_concurrency_llm_analytics.md)
  4. [When Verified SQL Is Still Wrong: Engineering Versioned Intent Contracts](articles/v1_3_edition/04_versioned_intent_contracts.md)
- [articles/EVIDENCE_TRACE.md](articles/EVIDENCE_TRACE.md): every claim with its evidence class and source. [articles/FIGURES.md](articles/FIGURES.md): what each figure shows and under what conditions. [articles/EDITORIAL_WORKFLOW.md](articles/EDITORIAL_WORKFLOW.md): how the articles are maintained. [articles/first_edition/](articles/first_edition/README.md): the first edition, kept with its generator.

### Evidence and methodology (v1.x and recovery stages)

- [evaluation/COMPREHENSIVE_EVALUATION_REPORT.md](evaluation/COMPREHENSIVE_EVALUATION_REPORT.md): methods, results by evidence mode, uncertainty, unsuccessful attempts and threats to validity.
- [evidence/EVALUATION_REGISTER.md](evidence/EVALUATION_REGISTER.md): every experiment, with its evidence class, denominators and limits. [evidence/CLAIM_MATRIX.md](evidence/CLAIM_MATRIX.md): claims against evidence. [evidence/EVIDENCE_INDEX.md](evidence/EVIDENCE_INDEX.md): each public figure and number to its register entry, receipt, generator and check. [evidence/PUBLIC_CLAIMS_AND_AUDIT_COVERAGE.md](evidence/PUBLIC_CLAIMS_AND_AUDIT_COVERAGE.md): the corrected wording of the authorization and reliability claims and what the audit covered. [evidence/ERRATUM_HOST_LOAD.md](evidence/ERRATUM_HOST_LOAD.md): a correction to the reported host load.
- [evidence/STOP_CAUSES_QB_V130.md](evidence/STOP_CAUSES_QB_V130.md): why the consultant stopped on the 308-case run, grouped by recorded trigger (coverage- or plan-validity-related, verification- or clarification-related, harness- or token-budget-related; not a causal decomposition), with the classification rule and code locations.
- [evidence/DERIVED_METRICS_QB_V130.md](evidence/DERIVED_METRICS_QB_V130.md): publication coverage, conditional rates and other derived ratios, each with its formula; `python evaluation/tools/derive_qb_metrics.py --check` reproduces them.
- [evaluation/QUESTION_BANK_EVALUATION_V130.md](evaluation/QUESTION_BANK_EVALUATION_V130.md): the 308-case head-to-head of v1.3.0 against direct SQL, with the harness correction and case-level changes. [PROJECT_HISTORY.md](PROJECT_HISTORY.md): earlier milestones (M4, M6-A, M8-B, M9) whose records are private, with their setups and limits.
- [related-work/RELATED_WORK_AND_DIFFERENTIATION.md](related-work/RELATED_WORK_AND_DIFFERENTIATION.md): how the design follows or differs from established approaches. [related-work/REFERENCE_VERIFICATION.md](related-work/REFERENCE_VERIFICATION.md): a statement-by-statement check of every sentence that cites a source.
- [../evaluation/](../evaluation/README.md): harnesses, the sealed workload and the raw receipts.

### Reproduce and install (v1.x and recovery stages)

- [REPRODUCE.md](REPRODUCE.md): what reruns offline, by tier. [guide/REPRODUCIBILITY.md](guide/REPRODUCIBILITY.md): what can be reproduced from this repository alone, what needs more, and what is restricted. [guide/INSTALL.md](guide/INSTALL.md): installation and configurations. [guide/INSTALL_CHECK.md](guide/INSTALL_CHECK.md): the developer's clean-environment check.

### Limits, security and provenance (v1.x and recovery stages)

- [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md): the original product requirements (database, runtime retrieval, relationship graph, SQL generation, consultation, caching, governance, evaluation), where each one stands, and the rule that none is removed or replaced without the owner's written approval.
- [RETRIEVAL_FIRST_CONTEXT.md](RETRIEVAL_FIRST_CONTEXT.md): Stage 1 of the architectural recovery: retrieval, the PK/FK relationship graph and budgeted, authorised context construction over the original database, with its interfaces, guarantees, diagnostics and limits.
- [CONSULTATION.md](CONSULTATION.md): Stage 2: the AI Data Consultant on the original database: the twelve-step workflow, bounded progressive retrieval, governed LLM SQL with static checks, per-property verification, export, verified-experience reuse, and the rules every model request obeys.
- [LIVE_QUALIFICATION_STAGE3A.md](LIVE_QUALIFICATION_STAGE3A.md): Stage 3A: the pre-registered live smoke campaign with the deployed model, what it showed about retrieval, SQL correctness, reuse and timeouts, and its limits.
- [KNOWLEDGE.md](KNOWLEDGE.md): the institutional analytical knowledge (experience RAG): policy (read-only online, nothing a user does admits anything), the three entry types, the offline construction and its compression report, independent verification of executable templates, reference retrieval, graph-validated expansion, executable reuse and its limits.
- [LIMITATIONS_AND_BOUNDARIES.md](LIMITATIONS_AND_BOUNDARIES.md): the limits of the frozen V1.2.1, the precise authorization-boundary wording, and what "independent" means. [guide/LIMITATIONS.md](guide/LIMITATIONS.md): one list of what the system does not do and what the evidence does not show. [guide/SECURITY.md](guide/SECURITY.md): the security model and safe use.
- [release/DATA_PROVENANCE.md](release/DATA_PROVENANCE.md): what data is, and is not, distributed. [release/SANITIZATION_SUMMARY.md](release/SANITIZATION_SUMMARY.md): how this public copy was prepared.
