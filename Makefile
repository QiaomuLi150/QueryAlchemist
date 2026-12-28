# Targets: test, test-fast, check-skips, check-install, smoke-consultation, lint, smoke (single-question app), demo, consultant.  Override the interpreter with PYTHON=/path/to/python.
# The offline Track A/B/C studies and the gold-sample script are not part of this repository (docs/guide/REPRODUCIBILITY.md).
PYTHON ?= python
export PYTHONPATH := $(CURDIR)

.PHONY: consultant consultation knowledge claims figures site test test-fast check-skips check-install smoke-consultation lint smoke demo

# The final candidate's AI Data Consultant (scripted demo model unless NL2SQL_LLM_URL / NL2SQL_LLM_MODEL are set).
consultation:
	$(PYTHON) -m streamlit run app/consultation_app.py

# Rebuild the institutional knowledge pack (needs QA_ORIGINAL_ASSETS_DIR; about 45 s; no model). OUT defaults to a scratch directory.
OUT ?= /tmp/queryalchemist-pack
knowledge:
	$(PYTHON) scripts/build_knowledge.py --out $(OUT)

# The evidence-to-claim matrix: recompute and compare (no writes).
claims:
	$(PYTHON) evaluation/tools/final_claims.py --check

# Final-candidate figures (matplotlib) and the article site (markdown-it-py).
figures:
	$(PYTHON) evaluation/tools/make_final_figures.py
site:
	$(PYTHON) site/build.py

# The whole offline suite, then the exact skip guard (scripts/check_skips.py): only the documented public-clone skips are allowed, and each is reported NOT_VERIFIED.
JUNIT ?= junit.xml
test:
	$(PYTHON) -m pytest tests -q -rs --junitxml=$(JUNIT)
	$(PYTHON) scripts/check_skips.py $(JUNIT)

# A newcomer's quick check (about 2 minutes): the files that exercise the consultation path, the CORR-01 contract tests and the operational tests, then the same skip guard.
FAST_TESTS = tests/test_consultation_*.py tests/test_knowledge_*.py tests/test_release_correction_*.py tests/test_retrieval_stage1.py tests/test_corr01_output_contract.py tests/test_r2_p2_operational.py
test-fast:
	$(PYTHON) -m pytest $(FAST_TESTS) -q -rs --junitxml=$(JUNIT)
	$(PYTHON) scripts/check_skips.py $(JUNIT)

# Check an existing JUnit report (make check-skips JUNIT=path).
check-skips:
	$(PYTHON) scripts/check_skips.py $(JUNIT)

# pip check, the exact pins and the runtime imports (add ARGS=--runtime-only in an environment made from requirements.txt alone).
check-install:
	$(PYTHON) scripts/check_install.py $(ARGS)

# The v2 consultation application as a served process (no model, no browser): health, then two real page sessions that must render the verified database and no exception, then a clean stop.
smoke-consultation:
	$(PYTHON) scripts/consultation_smoke.py

# The AI Data Consultant. Needs a model: NL2SQL_LLM_URL / NL2SQL_LLM_MODEL. Synthetic data unless M22_CSV_DIR points at the Home Credit files.
consultant:
	$(PYTHON) -m streamlit run app/consultant_app.py

# Errors only (syntax, undefined names, invalid comparisons) everywhere, plus unused imports/variables and redefinitions (F401, F841, F811) in app and nl2sql; not a style check.
# F821 is ignored in session.py: lambdas there use the `except ... as e` name and are called inside the handler (false positive).
lint:
	$(PYTHON) -m ruff check --select E9,F63,F7,F82 --per-file-ignores 'nl2sql/qa/session.py:F821' app nl2sql scripts tests
	$(PYTHON) -m ruff check --select F401,F841,F811 app nl2sql

# The EARLIER single-question application (app/qa_app.py, arm D6, e-bike fixture) against the bundled fake LLM. It is not the consultation application: see smoke-consultation.
smoke:
	$(PYTHON) scripts/run_demo.py --smoke

# Uses NL2SQL_LLM_URL if set, otherwise the bundled fake LLM (canned answers).
demo:
	$(PYTHON) scripts/run_demo.py
