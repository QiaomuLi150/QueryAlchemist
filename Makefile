# Targets: test, lint, smoke, demo, eval-offline-a, eval-offline-b, eval-offline-c.  Override the interpreter with PYTHON=/path/to/python.
PYTHON ?= python
export PYTHONPATH := $(CURDIR)

.PHONY: consultant test lint smoke eval-offline eval-offline-a eval-offline-b eval-offline-c demo sample-gold

test:
	$(PYTHON) -m pytest tests -q

# The AI Data Consultant. Needs a model: NL2SQL_LLM_URL / NL2SQL_LLM_MODEL. Synthetic data unless M22_CSV_DIR points at the Home Credit files.
consultant:
	$(PYTHON) -m streamlit run app/consultant_app.py

# Errors only (syntax, undefined names, invalid comparisons); not a style check.
# F821 is ignored in session.py: lambdas there use the `except ... as e` name and are called inside the handler (false positive).
lint:
	$(PYTHON) -m ruff check --select E9,F63,F7,F82 --per-file-ignores 'nl2sql/qa/session.py:F821' app nl2sql scripts tests

# Offline: app health + one question through approval and publication, against the bundled fake LLM.
smoke:
	$(PYTHON) scripts/run_demo.py --smoke

# Track A: calibration of the risk signals on stored model SQL (synthetic subset). Output: eval/out/trackA
eval-offline-a:
	$(PYTHON) scripts/track_a_calibrate.py

# Track B: context-selection recall/size study (cached embeddings, no network; approximate token counts unless QA_TOKENIZER_DIR is set). Output: eval/out/trackB
eval-offline-b:
	$(PYTHON) scripts/track_b_context.py --no-embed

# Track C: evidence-driven verifier on controls, stored outputs and counterfactual fixtures (disposable PostgreSQL). Output: eval/out/trackC
eval-offline-c:
	$(PYTHON) scripts/track_c_verify.py

eval-offline: eval-offline-a eval-offline-b eval-offline-c

# Uses NL2SQL_LLM_URL if set, otherwise the bundled fake LLM (canned answers).
demo:
	$(PYTHON) scripts/run_demo.py

# Needs the full synthetic gold file (not shipped): make sample-gold GOLD=/path/to/gold.json
sample-gold:
	$(PYTHON) scripts/sample_gold.py --gold $(GOLD)
