# nl2sql/

The Python package behind the application.

| Where | What it is | Used by default? |
|---|---|---|
| [`consultant/`](consultant/) | The governed data consultant: typed actions, plan versions, reviewed SQL operators, the verifier, export | Yes, it is the product |
| [`qa/`](qa/) | The approval-bound execution gateway: guarded SQL, approvals bound to the exact statement, authorization, the read-only engine | Yes |
| [`diag/`](diag/) | The SQL-writing arms D0 to D7 and the shared SQL checks (`arms.py`: `check_sql`, `render_schema`). The gateway's default arm registry is `arms6.py`, and the consultant's model-written SQL route builds on the D5 governed generator | Yes, in part |
| [`m20/`](m20/) | Adaptive computation, adaptive schema context and evidence-driven SQL verification. `verify.py` checks and repairs model-written SQL; the other arms are opt-in (`QA_ARM_REGISTRY=m20`) | `verify.py`, yes |
| [`m21/`](m21/) | The arm registry that the consultant runs on (arm `A9C5X`), intent-aware verification, the repair arms, and the stage timer (`profiling.py`) | `registry.py` and `profiling.py`, yes |
| `canon.py`, `m15ir.py` | The canonical analytical intent and its typed IR | No: behind the flags `m15canon` and `m15ir`, off by default |
| `pgtemp.py` | A disposable PostgreSQL instance for tests and evaluation scripts | Tests only |

`diag`, `m20` and `m21` carry the names of the development milestones that produced them. They stay as they are because the consultant and the gateway import them on their default path; [`docs/PROJECT_HISTORY.md`](../docs/PROJECT_HISTORY.md) describes those milestones.
