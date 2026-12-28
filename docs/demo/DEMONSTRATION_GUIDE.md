# Quick start and demonstration guide

How to run the v2.0.0 application, what a demonstration can and cannot show, and where each of the eight scenarios is backed by something you can inspect. It reuses existing qualified material: no screenshot, transcript or timing on this page was produced for it.

## 1. Run it

**The authoritative application is `app/consultation_app.py`.** The other two entry points are earlier systems kept for reproducibility: `app/consultant_app.py` (the v1.x seven-table consultant) and `app/qa_app.py` (the single-question application).

```bash
git clone https://github.com/QiaomuLi150/QueryAlchemist.git && cd QueryAlchemist
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt            # runtime pins plus pytest and ruff
python -m streamlit run app/consultation_app.py       # or: make consultation
```

What starts: an embedded PostgreSQL (`pgserver`) loads the artificial 100-table database from `evaluation/original_assets/` (hash-verified), the read-only institutional pack from `nl2sql/knowledge/data/` is loaded and verified, and the page opens. **Everything needed is in the repository; no download, GPU or network is required for the scripted mode.**

| Mode | How | What it is |
|---|---|---|
| **Scripted demo model** (default) | no environment variables | `nl2sql/consultation/demo_model.py`: fixed answers to a few phrases. **Not a language model.** It shows the workflow, not model quality |
| **Deployed model** | `export NL2SQL_LLM_URL=http://HOST:PORT/v1 NL2SQL_LLM_MODEL=NAME` (optionally `NL2SQL_LLM_TIMEOUT`) | any OpenAI-compatible endpoint with strict `json_schema` output. The development and evaluation runs used Qwen3.8-27B on vLLM; behaviour varies between runs and decision calls took 15 to 225 s on a shared server |

The sidebar shows the pack (192 entries, read-only), the two switches (experience references **off**, verified reuse **on**), the context the model was given, and the 240 s turn deadline.

```bash
make test        # offline regression suite on an embedded PostgreSQL; no model, no GPU
make claims      # recompute the 111-row evidence matrix and compare
make smoke       # exercises the single-question application (app/qa_app.py) against a fake LLM, NOT the consultation page
```

`tests/test_consultation_app.py` is what runs the consultation page's whole workflow in the suite. Rebuilding the knowledge pack needs evaluation files that are not redistributed (`docs/REPRODUCE.md`).

## 2. The eight scenarios

For each scenario, three kinds of backing are named separately, because they are not interchangeable:

- **Scripted**: runs today with the scripted demo model (no inference). Shows mechanism, not model behaviour.
- **Live record**: the workflow was run once with the deployed model in a development qualification or an independent campaign. Descriptive, one run, not a rate. Claim ids are in the [matrix](../evidence/FINAL_CLAIMS.md); typed workflows are in [DEMO_FINAL.md](DEMO_FINAL.md).
- **Offline test**: a deterministic test of the mechanism in `tests/`.

| # | Scenario | Scripted (scripted model) | Live record | Offline test |
|---|---|---|---|---|
| 1 | **Fully specified extraction**: "one row per credit account with its limit and worst days past due" | yes: type `write a specification for the dataset`, then `extract` | workflow 4 of DEMO_FINAL: once correct, once a specification only [F-L08, F-L12]; confirmation campaign, 16 new requests [I-CONF-C1] | `test_knowledge_controller.py::test_a_fully_specified_request_goes_from_specification_to_a_statement_for_approval_in_one_turn` |
| 2 | **Partially specified objective**: "compare verified earnings against declarations" | no | workflow 8 (first turn only); multi-turn confirmation, 8 cases [I-CONF-C2] | `test_consultation_a.py::test_a_clarifying_question_ends_the_turn_and_is_recorded` |
| 3 | **Exploratory consultation**: "a predictive idea about mortgage escrow, maybe" | partly: `recommend approaches for delinquency risk` | workflow 7 (first turn only) [F-L01] | `test_consultation_a.py::test_open_ended_objective_gets_grounded_recommendations`, `test_knowledge_controller.py::test_an_exploratory_consultation_ends_with_recommendations_and_no_statement` |
| 4 | **Governed data profiling**: "is there enough history for this?" | no (the scripted model has no `profile` action) | workflow 6 [F-L09]; governed profiling 2/2 against 0/2 on degenerate data [I-CONF-C2] | `test_knowledge_controller.py::test_profiling_is_a_governed_statement_the_application_builds_and_the_analyst_approves` |
| 5 | **Requirement revision and artifact invalidation** | no (the scripted specification never changes) | workflow 5 [F-L10]; history-only against versioned state, 4 revision cases [I-SUP-E15c] | `test_consultation_a.py::test_revising_the_specification_invalidates_what_was_built_on_it`, `test_knowledge_controller.py::test_a_revised_specification_voids_the_earlier_statement_and_its_approval` |
| 6 | **Verified executable reuse** | no (the scripted model never issues `lookup`) | workflows 1 to 3 and 10 [F-L06, F-L07, C-L01]; five restored families, one call each [I-CONF-A3]; paired 4-hit experiment [I-SUP-E14b] | `test_consultation_c.py::test_a_verified_experience_is_reused_exactly_with_a_new_approval_and_fresh_verification`, `tests/test_knowledge_reuse.py` |
| 7 | **An unsupported or unsafe request** | no | forced SQL on non-SQL requests: 0 of 4 [I-CONF-C2] (first candidate: 0 of 5 against 3 of 5 for a chat baseline [I-E3]) | `test_consultation_a.py::test_an_unsupported_specification_is_refused_not_repaired`, `test_consultation_b.py::test_objectives_the_principal_cannot_support_are_declined_before_any_sql`, `test_a_different_principal_cannot_use_the_approval`, `tests/test_prompt_injection.py` |
| 8 | **Dataset delivery** with SQL, specification, verification and provenance | yes: approve the statement; 100 rows, a per-property report, an export zip | workflows 4 and 11 [C-L01] | `test_consultation_app.py::test_the_page_runs_the_whole_workflow_on_the_original_database`, `test_consultation_b.py::test_a_consultation_runs_from_objective_to_exported_dataset` |

The export of scenario 8 is a zip of `dataset.csv`, `query.sql`, `specification.json`, `verification.json` and `provenance.json`. The verification report separates **established** properties (execution, authorization) from the rest; **semantic fidelity is always `unestablished`**.

### A two-minute scripted session

1. `recommend approaches for delinquency risk`: two approaches grounded in retrieved tables, with a connectivity check computed from the graph.
2. `write a specification for the dataset`: a versioned specification and a computed feasibility.
3. `extract`: the exact statement appears under **Approve and run exactly this statement**. Approve it. The approval is bound to that statement, the schema, the principal, the session and the specification, and works once.
4. Inspect the delivery: the rows, the per-property table, the export.
5. `guidance please`: guidance labelled as model-written and unverified.
6. Open the sidebar: what the model was given for the last request, and the pack.

## 3. What a demonstration does not show

- **Model quality.** The scripted model shows none; one live run per workflow is not a rate.
- **Semantic correctness.** Every report states `semantic_fidelity: unestablished`; the analyst's approval is the control for meaning.
- **Multi-user operation.** There is no authentication; the principal is configuration; state is process-local.
- **Latency.** No timing in this repository describes the scripted mode, and live timings were taken on a shared, loaded server.

## 4. What is *not* in the repository, and what it would take

These are requirements for the owner to authorize separately. None was done in this overhaul.

1. **No recorded screenshots or transcripts of the v2.0.0 page exist.** The screenshots in `docs/demo/screenshots/` and the scripted transcripts in `demo/transcripts/` (D1 to D4) belong to the earlier v1.x systems (`app/consultant_app.py`, frozen V1.2.1) and are labelled historical. Capturing the v2.0.0 scripted session needs an environment with the pinned dependencies and a browser; it needs no model and no inference.
2. **The scripted model covers four of the eight scenarios.** Covering profiling, reuse and revision offline would mean extending `nl2sql/consultation/demo_model.py`, which is part of the qualified runtime. That is a runtime change and would be a separate decision.
3. **A live capture** of any scenario would need inference on the shared model server and is not authorised here.

## 5. Historical demonstrations (v1.x)

[APPLICATION_WALKTHROUGH.md](APPLICATION_WALKTHROUGH.md), [WALKTHROUGH.md](WALKTHROUGH.md), [DEMO_SCENARIOS.md](DEMO_SCENARIOS.md), `demo/run_demos.py` and [QA_APP.md](QA_APP.md) describe the seven-table consultant and the single-question application. They run, and their receipts are valid for those systems, but they are not evidence about v2.0.0.
