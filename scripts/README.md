# scripts/

Command-line entry points. Run them from the repository root.

| script | what it does | needs a model |
|---|---|---|
| `run_demo.py` | Starts the single-question app (`app/qa_app.py`), or smoke-checks it (`make demo`, `make smoke`) | no (uses the fake LLM unless `NL2SQL_LLM_URL` is set) |
| `qa_fake_llm.py` | A tiny OpenAI-compatible fake server for offline checks | no |
| `release/demo_offline.py` | The interactive offline demonstration of the AI Data Consultant: the real Streamlit app, embedded PostgreSQL and a scripted model | no |
| `release/journeys.py`, `release/scenarios.py` | The release demonstration: three analyst journeys in Chromium against the real app, and their scripted scenarios | no |
| `release/pairwise.py` | Paired contrasts of the B0-B3 ablation, recomputed from its per-task outcome table (`docs/evidence/paired_live/TABLES.md`, research archive, not in this repository; pass `--tables` to point at a copy) | no |
| `diag_live.py`, `usage_ledger.py` | Live evaluation driver for the diagnostic arms, and the ledger that sums its token usage against ceilings | yes |
| `m22_3/live_check.py` | The M22.3 minimal live check | yes |
| `profile_report.py` | Per-stage latency summary from the QA audit logs | no |
| `defect_class.py` | Classifies a semantically wrong SQL by diffing it against the oracle SQL | no |

The scripted demonstrations D1-D4 are in [`../demo/`](../demo/README.md); the evaluation harnesses are in [`../evaluation/`](../evaluation/README.md).
