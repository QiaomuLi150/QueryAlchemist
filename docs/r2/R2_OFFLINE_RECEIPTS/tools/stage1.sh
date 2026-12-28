#!/bin/bash
# Clean-environment onboarding run on the candidate clone: every command of docs/guide/GETTING_STARTED.md, in order, with receipts.
set -u
QR=<QUAL>
export RECEIPTS=$QR/receipts/onboarding HOME=$QR/home TMPDIR=<TMP>/tmp PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PIP_CACHE_DIR=$QR/pipcache
unset NL2SQL_LLM_URL NL2SQL_LLM_MODEL NL2SQL_LLM_API_KEY QA_EXECUTION_MODE QA_PG_BIN QA_ORIGINAL_ASSETS_DIR
rm -rf $QR/pipcache $QR/cand/.venv
cd $QR/cand
Q=$QR/receipts/tools/qrun.sh
$Q 01_venv /usr/bin/python3.12 -m venv .venv
$Q 02_pip_install .venv/bin/pip install --no-input -r requirements-dev.txt
$Q 03_pip_freeze .venv/bin/pip freeze
$Q 04_make_check_install make check-install PYTHON=.venv/bin/python
$Q 05_make_test_fast make test-fast PYTHON=.venv/bin/python JUNIT=$RECEIPTS/test_fast_junit.xml
$Q 06_make_smoke_consultation make smoke-consultation PYTHON=.venv/bin/python
$Q 07_make_lint make lint PYTHON=.venv/bin/python
$Q 08_make_smoke_single_question make smoke PYTHON=.venv/bin/python
echo STAGE1 DONE
