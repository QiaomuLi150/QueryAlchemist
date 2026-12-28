# Engineering decision records

> [!NOTE]
> **Historical (v1.x).** These nine records describe the earlier seven-table consultant (`nl2sql/consultant/`). The decisions of the current system (v2.0.0) are the 23 entries of the [decision register](../ARCHITECTURE_DECISIONS.md).

Retrospective records of the main design decisions and the alternatives that were investigated and rejected or narrowed. Each cites the evidence it rests on; none is a claim of general superiority.

| ADR | Decision |
|---|---|
| [0001](0001-separate-planning-from-computation.md) | Separate analytical planning from computation |
| [0002](0002-approval-bound-gateway.md) | One mandatory execution gateway; exact approval identity |
| [0003](0003-plan-derived-verification-scope.md) | Verification scope comes from the confirmed plan, never from SQL text |
| [0004](0004-replace-not-filter-on-authorization-change.md) | Replace workspace state on an authorization change; do not filter it |
| [0005](0005-grounded-contract-and-typed-resolution.md) | Grounded intent contract inside the plan; typed resolution instead of regeneration |
| [0006](0006-narrow-checking-no-repair-loop.md) | Separate what code can establish from what a model judges; no automatic semantic repair loop |
| [0007](0007-context-full-schema-default.md) | Keep the full authorized schema (or the reviewed semantic layer) as context; do not adopt adaptive retrieval |
| [0008](0008-structured-outputs-for-validity-not-correctness.md) | Use schema-constrained output for validity; do not claim it improves correctness |
| [0009](0009-release-scope-analyst-assisted.md) | Release as an analyst-assisted research prototype; make no autonomous claim |

The source lists at the end of each record cite working documents of earlier stages (for example `docs/m22_4/PHASE_E_REPORT.md` and `docs/EVALUATION.md`). They are not in this repository. The current evaluation record is [../evaluation/COMPREHENSIVE_EVALUATION_REPORT.md](../evaluation/COMPREHENSIVE_EVALUATION_REPORT.md), with the register and claim matrix in [../evidence/](../evidence/).
