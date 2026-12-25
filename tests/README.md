# tests/

The offline suite: a scripted or fake model, an embedded disposable PostgreSQL (`pgserver`) with synthetic data, no network and no GPU. `make test` runs it, CI runs it on every push. Run as a non-root user (PostgreSQL refuses to start as root).

Most file names carry the development milestone that added them (`m22`, `m24q_r1`, `v121`); [`docs/PROJECT_HISTORY.md`](../docs/PROJECT_HISTORY.md) explains the milestones. This index groups the files by the part of the system they test.

| Part of the system | Code | Test files |
| --- | --- | --- |
| Whole consultation, end to end | `nl2sql/consultant/service.py` | `test_m22.py`, `test_m22_lifecycle.py`, `test_m24_workflow.py`, `test_m23.py`, `test_release_scenarios.py` |
| Intent, requirements and governance | `requirements.py`, `governance.py`, `intent.py`, `routing.py` | `test_m22_requirements.py`, `test_v12_governance.py`, `test_m26f.py`, `test_m25.py`, `test_operator_guard.py` |
| Planning and context | `consultant.py`, `context.py`, `discovery.py`, `semantics.json`, `concepts.json` | `test_m24_planning.py`, `test_m24_context.py`, `test_m22_discovery.py`, `test_m22_projection.py` |
| Context-window budget | `budget.py` | `test_v11_budget.py`, `test_v11_final.py` |
| SQL compilation and reviewed operators | `compile.py`, `windows.py`, `temporal.py`, `views.py` | `test_m22_4.py`, `test_m22_windows.py`, `test_m22_views.py`, `test_m23.py` |
| Verification and certification | `verify.py`, `dataset.py`, `sqlchecks.py` | `test_m22_measures.py`, `test_m22_certification.py`, `test_m22_closeout.py`, `test_m24_checking.py`, `test_m22_facts.py` |
| Approval gateway and execution | `nl2sql/qa/session.py`, `engine.py`, `authorization.py` | `test_qa_session.py`, `test_m22_authorization.py`, `test_m22_4r1.py`, `test_m22_4r2.py`, `test_m22_identity.py`, `test_qa_probe_policy.py` |
| Access changes and restricted data | `access.py`, `authorization.py` | `test_m22_restricted.py`, `test_m24q.py`, `test_m24q_r1.py`, `test_m22_registry.py` |
| SQL guards and prompt injection | `nl2sql/qa/sqlguard.py`, `nl2sql/diag/arms.py` (`check_sql`) | `test_m22.py` (server functions), `test_prompt_injection.py` |
| Follow-up questions (sandbox) | `sandbox.py`, `sandbox_worker.py` | `test_m22_sandbox.py`, `test_m22_questions.py` |
| Publication, export and restore | `service.py` (`export_to`), `registry.py`, `workspace.py` | `test_m22_export.py`, `test_m22_publication.py`, `test_m22_restore.py`, `test_provenance.py` |
| Methodology guidance and its wording | `methodology.py`, `facts.py`, `wording.py` | `test_m22_methodology.py`, `test_m22_profile_labels.py`, `test_m22_grounding.py` |
| Model client and failure handling | `nl2sql/qa/engine.py` (`LLMChat`) | `test_llm_retry.py`, `test_qa_concurrency.py`, `test_v11_deadlines.py` |
| Concurrency, caches and profiling | `engine.py` (`Engine.slot`), `m21/profiling.py` | `test_qa_concurrency.py`, `test_v11_caches.py`, `test_qa_profiling.py` |
| Corrections after independent reviews | various | `test_m23r1.py`, `test_m23r2.py`, `test_m23r3.py`, `test_v121_corrections.py` |
| Streamlit apps | `app/` | `test_m22_app.py`, `test_qa_app.py` |
| SQL-writing arms and model-SQL verifier (opt-in routes) | `nl2sql/diag/`, `nl2sql/m20/`, `nl2sql/m21/` | `test_diag_*.py`, `test_m20_*.py`, `test_m21_*.py` |
| Evaluation tooling and the component trace | `evaluation/`, `scripts/`, `consultant/trace.py` | `test_m22_evaluator.py`, `test_m22_live_driver.py`, `test_public_tools.py`, `test_trace.py` |

Some rows refer to test files added by open pull requests (`test_prompt_injection.py`, `test_provenance.py`, `test_llm_retry.py`); the index lists them so that it stays correct once they are merged.
