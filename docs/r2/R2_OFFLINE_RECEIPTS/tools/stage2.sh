#!/bin/bash
# Offline readiness on the candidate clone, after stage1 (the clean venv exists).
set -u
QR=<QUAL>
export HOME=$QR/home TMPDIR=<TMP>/tmp PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
unset NL2SQL_LLM_URL NL2SQL_LLM_MODEL NL2SQL_LLM_API_KEY QA_EXECUTION_MODE QA_PG_BIN QA_ORIGINAL_ASSETS_DIR
cd $QR/cand
PY=$QR/cand/.venv/bin/python
Q=$QR/receipts/tools/qrun.sh
R=$QR/receipts/offline; mkdir -p $R
# ---- targeted
export RECEIPTS=$R/targeted
$Q corr01 $PY -m pytest tests/test_corr01_output_contract.py tests/test_release_correction_projection.py -q -rs -p no:cacheprovider --junitxml=$R/targeted/corr01.xml
$Q safety_authorization_reuse_revision $PY -m pytest tests/test_knowledge_reuse.py tests/test_m22_authorization.py tests/test_qa_session.py tests/test_qa_probe_policy.py tests/test_prompt_injection.py tests/test_consultation_audit.py tests/test_consultation_c.py tests/test_release_correction_references.py tests/test_release_correction_timeout.py tests/test_v11_deadlines.py tests/test_r2_p2_operational.py -q -rs -p no:cacheprovider --junitxml=$R/targeted/safety.xml
$Q served_process_and_install $PY -m pytest tests/test_r2_p1_release_engineering.py -q -rs -p no:cacheprovider --junitxml=$R/targeted/p1.xml
for i in 1 2 3; do $Q served_smoke_run$i $PY scripts/consultation_smoke.py --report $R/targeted/served_smoke_run$i.json; done
# ---- the unpatched control for G-P4-1
rm -rf $QR/unpatched; mkdir $QR/unpatched; git archive HEAD | tar -x -C $QR/unpatched; (cd $QR/unpatched && git -C $QR/cand show r2/base:nl2sql/consultation/contract.py > nl2sql/consultation/contract.py 2>/dev/null || git -C <CANDIDATE-REPO> show r2/base:nl2sql/consultation/contract.py > nl2sql/consultation/contract.py)
export RECEIPTS=$R/negative_controls
(cd $QR/unpatched && $Q corr01_on_the_unpatched_contract $PY -m pytest tests/test_corr01_output_contract.py -q -p no:cacheprovider --junitxml=$R/negative_controls/corr01_unpatched.xml)
# ---- missing PostgreSQL must not look green
CONS=$(cat <P0>/receipts/test/consultation_files.txt | tr '\n' ' ')
QA_PG_BIN=/nonexistent $Q no_postgres_run $PY -m pytest $CONS -q -rs -p no:cacheprovider --junitxml=$R/negative_controls/no_postgres.xml
$Q no_postgres_guard $PY scripts/check_skips.py $R/negative_controls/no_postgres.xml --report $R/negative_controls/no_postgres_guard.json
# ---- runtime only
export RECEIPTS=$R/runtime_only
rm -rf $QR/rt; $Q venv /usr/bin/python3.12 -m venv $QR/rt
$Q pip_install_requirements_txt $QR/rt/bin/pip install --no-input -r requirements.txt
$Q check_install_runtime_only $QR/rt/bin/python scripts/check_install.py --runtime-only
$Q served_smoke $QR/rt/bin/python scripts/consultation_smoke.py --report $R/runtime_only/served_smoke.json
# ---- scripted end-to-end qualification and capture
export RECEIPTS=$R/scripted
QA_R2_SCORECARD=$R/scripted/scorecard.json $Q p3_scenarios $PY -m pytest tests/test_r2_p3_scripted_qualification.py -q -rs -p no:cacheprovider --junitxml=$R/scripted/p3.xml
SC=<SCRATCH>
PW_CHROMIUM_EXE=<PLAYWRIGHT_CACHE>/chromium_headless_shell-1248/chrome-headless-shell-linux64/chrome-headless-shell $Q capture $SC/pwenv/bin/python scripts/capture_demo.py $R/demo --app-python $PY
# ---- the whole suite, with the Python-level network audit
export RECEIPTS=$R/full NET_AUDIT_DIR=$R/full/net
mkdir -p $R/full/net
PYTHONPATH=$QR/cand:$QR/receipts/tools $Q suite $PY -m pytest tests -q -rs -p no:cacheprovider --junitxml=$R/full/junit.xml --durations=30
$Q suite_skip_guard $PY scripts/check_skips.py $R/full/junit.xml --report $R/full/skip_guard.json
echo STAGE2 DONE
