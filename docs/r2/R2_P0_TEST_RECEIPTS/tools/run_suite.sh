#!/usr/bin/env bash
# The existing regression suite, exactly as the Makefile's `test` target runs it (python -m pytest tests -q, PYTHONPATH=checkout), plus reporting flags only
# (-rsxX for skip and xfail reasons, --junitxml, --durations) and the network audit instrumentation. No test, marker, option or environment is changed to obtain a result.
# usage: run_suite.sh <label> [extra pytest args...]      env: P0 (run root), R (receipts root)
set -u
LABEL="$1"; shift
SUBJECT="$R/subject"; OUT="$R/receipts/test/$LABEL"; mkdir -p "$OUT/net"
cd "$SUBJECT"
for v in $(env | grep -E '^(NL2SQL|QA_|STREAMLIT|PG)' | cut -d= -f1); do unset "$v"; done      # none should be set; make sure
if [ -n "${NEG_QA_PG_BIN:-}" ]; then export QA_PG_BIN="$NEG_QA_PG_BIN"; echo "NEGATIVE CONTROL: QA_PG_BIN=$QA_PG_BIN" > "$OUT/negative_control.txt"; fi
if [ -n "${EXTRA_PYTHONPATH:-}" ]; then echo "NEGATIVE CONTROL: EXTRA_PYTHONPATH=$EXTRA_PYTHONPATH (a stub package that raises ImportError)" >> "$OUT/negative_control.txt"; fi   # only for the labelled negative control
export HOME="$P0/home" TMPDIR="${RUN_TMP:-$P0/tmp}" PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 PYTHONPATH="${EXTRA_PYTHONPATH:+$EXTRA_PYTHONPATH:}$SUBJECT:$R/receipts/tools" NET_AUDIT_DIR="$OUT/net"
date -u +%FT%TZ > "$OUT/started_at.txt"
git -C "$SUBJECT" rev-parse HEAD > "$OUT/commit.txt"
printf '%s\n' "cd $SUBJECT && $P0/venv/bin/python -m pytest $* -q -rsxX -p no:cacheprovider --junitxml=$OUT/junit.xml --durations=30" > "$OUT/command.txt"
/usr/bin/time -v "$P0/venv/bin/python" -m pytest "$@" -q -rsxX -p no:cacheprovider --junitxml="$OUT/junit.xml" --durations=30 > "$OUT/pytest_stdout.txt" 2> "$OUT/pytest_stderr_and_time.txt"
echo $? > "$OUT/exit_code.txt"
date -u +%FT%TZ > "$OUT/finished_at.txt"
git -C "$SUBJECT" status --short > "$OUT/subject_status_after.txt"
