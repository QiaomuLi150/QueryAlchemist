# Documentation index

Pages are grouped by what a reader wants to do. The root [README](../README.md) is the shortest way in; [MANIFEST.md](../MANIFEST.md) lists what the repository contains and what was left out.

Some pages cite working documents of earlier stages that are not in this repository (in places marked *(research archive, not in this repository)*); they are not published. The claims of the README and of the four articles are traced to files that are shipped ([articles/EVIDENCE_TRACE.md](articles/EVIDENCE_TRACE.md)). In the evaluation documents, "owner" means the project maintainer who authorised or dispatched a run, as distinct from the independent reviewer.

## Start here

1. The root [README](../README.md): the motivation, example workflow, architecture and headline results.
2. [Application walkthrough](demo/APPLICATION_WALKTHROUGH.md): see how an analyst defines, reviews and receives a dataset.
3. [Article 1](https://qiaomuli150.github.io/QueryAlchemist/01-inside-queryalchemist.html): the design and why interpretation is separated from execution.
4. [308-case head-to-head evaluation](evaluation/QUESTION_BANK_EVALUATION_V130.md): the comparative results, trade-offs and failure modes.
5. [Article 4](https://qiaomuli150.github.io/QueryAlchemist/04-versioned-intent-contracts.html): why a verified dataset can still be wrong.
6. [Production readiness](PRODUCTION_READINESS.md): what a deployment would still need, the readiness matrix, proposed metrics and acceptance criteria, and a roadmap.

## Understand the design

- [CONSULTANT.md](CONSULTANT.md): the governed consultant (typed plan, workspace, approval, verification) and its stated limits.
- [adr/](adr/README.md): nine decision records, each with the alternatives rejected.
- [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md): the intended deployment scenario, what is implemented against what is proposed, and the acceptance criteria. Nothing proposed is built.
- [authorization/BOUNDARY.md](authorization/BOUNDARY.md): what is and is not inside the approval gate.
- [guide/ARCHITECTURE_GUIDE.md](guide/ARCHITECTURE_GUIDE.md): the system as implemented, with diagrams. [ARCHITECTURE.md](ARCHITECTURE.md) and [guide/SQL_ENGINE.md](guide/SQL_ENGINE.md) describe the single-question engine beneath the consultant (`nl2sql/qa`).
- Figures: the [architecture overview](../figures/fig0b_architecture_overview.png) and the [component-level diagram](../figures/fig0_architecture.png).

## See it working

- [demo/APPLICATION_WALKTHROUGH.md](demo/APPLICATION_WALKTHROUGH.md): the application's screens in order (scripted model, synthetic data), with the receipts they come from.
- [demo/WALKTHROUGH.md](demo/WALKTHROUGH.md): the longer technical walkthrough (15 to 20 minutes). [demo/DEMO_SCENARIOS.md](demo/DEMO_SCENARIOS.md) and [../demo/transcripts/](../demo/transcripts/): four scripted demonstrations.
- [demo/QA_APP.md](demo/QA_APP.md): running the single-question app (`app/qa_app.py`) against a model endpoint.

## Engineering articles

- [articles/](articles/README.md): four articles, each answering one technical question:
  1. [Beyond Text-to-SQL: Building a Conversational AI Data Consultant](https://qiaomuli150.github.io/QueryAlchemist/01-inside-queryalchemist.html)
  2. [Scaling Governed Analytics to Ten Million Records](https://qiaomuli150.github.io/QueryAlchemist/02-scaling-the-data-plane.html)
  3. [Scaling an LLM Analytics System: From Serving Throughput to Correct Dataset Delivery](https://qiaomuli150.github.io/QueryAlchemist/03-high-concurrency-llm-analytics.html)
  4. [When Verified SQL Is Still Wrong: Engineering Versioned Intent Contracts](https://qiaomuli150.github.io/QueryAlchemist/04-versioned-intent-contracts.html)
- [articles/EVIDENCE_TRACE.md](articles/EVIDENCE_TRACE.md): every claim with its evidence class and source. [articles/FIGURES.md](articles/FIGURES.md): what each figure shows and under what conditions. [articles/EDITORIAL_WORKFLOW.md](articles/EDITORIAL_WORKFLOW.md): how the articles are maintained. [articles/first_edition/](articles/first_edition/README.md): the first edition, kept with its generator.

## Evidence and methodology

- [evaluation/COMPREHENSIVE_EVALUATION_REPORT.md](evaluation/COMPREHENSIVE_EVALUATION_REPORT.md): methods, results by evidence mode, uncertainty, unsuccessful attempts and threats to validity.
- [evidence/EVALUATION_REGISTER.md](evidence/EVALUATION_REGISTER.md): every experiment, with its evidence class, denominators and limits. [evidence/CLAIM_MATRIX.md](evidence/CLAIM_MATRIX.md): claims against evidence. [evidence/EVIDENCE_INDEX.md](evidence/EVIDENCE_INDEX.md): each public figure and number to its register entry, receipt, generator and check. [evidence/PUBLIC_CLAIMS_AND_AUDIT_COVERAGE.md](evidence/PUBLIC_CLAIMS_AND_AUDIT_COVERAGE.md): the corrected wording of the authorization and reliability claims and what the audit covered. [evidence/ERRATUM_HOST_LOAD.md](evidence/ERRATUM_HOST_LOAD.md): a correction to the reported host load.
- [evidence/STOP_CAUSES_QB_V130.md](evidence/STOP_CAUSES_QB_V130.md): why the consultant stopped on the 308-case run, grouped by recorded trigger (coverage- or plan-validity-related, verification- or clarification-related, harness- or token-budget-related; not a causal decomposition), with the classification rule and code locations.
- [evidence/DERIVED_METRICS_QB_V130.md](evidence/DERIVED_METRICS_QB_V130.md): publication coverage, conditional rates and other derived ratios, each with its formula; `python evaluation/tools/derive_qb_metrics.py --check` reproduces them.
- [evaluation/QUESTION_BANK_EVALUATION_V130.md](evaluation/QUESTION_BANK_EVALUATION_V130.md): the 308-case head-to-head of v1.3.0 against direct SQL, with the harness correction and case-level changes. [PROJECT_HISTORY.md](PROJECT_HISTORY.md): earlier milestones (M4, M6-A, M8-B, M9) whose records are private, with their setups and limits.
- [related-work/RELATED_WORK_AND_DIFFERENTIATION.md](related-work/RELATED_WORK_AND_DIFFERENTIATION.md): how the design follows or differs from established approaches. [related-work/REFERENCE_VERIFICATION.md](related-work/REFERENCE_VERIFICATION.md): a statement-by-statement check of every sentence that cites a source.
- [../evaluation/](../evaluation/README.md): harnesses, the sealed workload and the raw receipts.

## Reproduce and install

- [REPRODUCE.md](REPRODUCE.md): what reruns offline, by tier. [guide/REPRODUCIBILITY.md](guide/REPRODUCIBILITY.md): what can be reproduced from this repository alone, what needs more, and what is restricted. [guide/INSTALL.md](guide/INSTALL.md): installation and configurations. [guide/INSTALL_CHECK.md](guide/INSTALL_CHECK.md): the developer's clean-environment check.

## Limits, security and provenance

- [LIMITATIONS_AND_BOUNDARIES.md](LIMITATIONS_AND_BOUNDARIES.md): the limits of the frozen V1.2.1, the precise authorization-boundary wording, and what "independent" means. [guide/LIMITATIONS.md](guide/LIMITATIONS.md): one list of what the system does not do and what the evidence does not show. [guide/SECURITY.md](guide/SECURITY.md): the security model and safe use.
- [release/DATA_PROVENANCE.md](release/DATA_PROVENANCE.md): what data is, and is not, distributed. [release/SANITIZATION_SUMMARY.md](release/SANITIZATION_SUMMARY.md): how this public copy was prepared.
