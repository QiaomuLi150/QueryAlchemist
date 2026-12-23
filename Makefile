# Targets: test, lint, smoke, demo, consultant.  Override the interpreter with PYTHON=/path/to/python.
# The offline Track A/B/C studies and the gold-sample script are not part of this repository (docs/guide/REPRODUCIBILITY.md).
PYTHON ?= python
export PYTHONPATH := $(CURDIR)

.PHONY: consultant test lint smoke demo

test:
	$(PYTHON) -m pytest tests -q

# The AI Data Consultant. Needs a model: NL2SQL_LLM_URL / NL2SQL_LLM_MODEL. Synthetic data unless M22_CSV_DIR points at the Home Credit files.
consultant:
	$(PYTHON) -m streamlit run app/consultant_app.py

# Errors only (syntax, undefined names, invalid comparisons) everywhere, plus unused imports/variables and redefinitions (F401, F841, F811) in app and nl2sql; not a style check.
# F821 is ignored in session.py: lambdas there use the `except ... as e` name and are called inside the handler (false positive).
lint:
	$(PYTHON) -m ruff check --select E9,F63,F7,F82 --per-file-ignores 'nl2sql/qa/session.py:F821' app nl2sql scripts tests
	$(PYTHON) -m ruff check --select F401,F841,F811 app nl2sql

# Offline: app health + one question through approval and publication, against the bundled fake LLM.
smoke:
	$(PYTHON) scripts/run_demo.py --smoke

# Uses NL2SQL_LLM_URL if set, otherwise the bundled fake LLM (canned answers).
demo:
	$(PYTHON) scripts/run_demo.py
