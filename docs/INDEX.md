# Documentation index

- Start with the architecture overview (`../figures/fig0b_architecture_overview.png`) and the component-level D1 diagram (`../figures/fig0_architecture.png`). `CONSULTANT.md`: the design of the governed consultant (typed plan, workspace, approval, verification) and its stated limits. `ARCHITECTURE.md`: the question-answering engine underneath it (run lifecycle, approval binding, audit log, stage timers). `DEMO.md`, `INSTALL_CHECK.md`: running it.
- `adr/`: nine decision records. `authorization/BOUNDARY.md`: what is and is not inside the approval gate.
- `articles/`: four engineering write-ups, each answering one technical question (final drafts for owner approval; none awaits evidence). `evaluation/`: the comprehensive technical evaluation report (methodology, results by evidence mode, uncertainty, unsuccessful attempts, threats to validity, evidence index).
- `related-work/`: a focused review and a statement-by-statement verification of every sentence that cites a source, with an honest account of how the design follows or differs from established approaches.
- `evidence/`: evaluation register, claim and evidence matrix, public-claims wording with audit coverage.
- `demo/APPLICATION_WALKTHROUGH.md`: the application's screens in order (scripted model, synthetic data), with the receipts they come from; `demo/WALKTHROUGH.md`: the longer technical walkthrough. `LIMITATIONS_AND_BOUNDARIES.md`: the known limitations of the frozen application and the precise authorization-boundary wording.
- `REPRODUCE.md`, `DEMO_SCENARIOS.md`: how to rerun and what to demonstrate. `DATA_PROVENANCE.md`: what data is, and is not, distributed.
- `guide/`: installation, security notes, SQL engine, limitations, reproducibility.
