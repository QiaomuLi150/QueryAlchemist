#!/bin/bash
# E-P3-A driver (after `. v1_1_env/activate.sh` from NL2SQL_system). Runs the full cell plan on the 30-core affinity set; databases and temp dirs are created under /tmp/qa_ep and removed at the end.
set -u
H=$(cd "$(dirname "$0")" && pwd); E=$H/../evidence/ep3a; mkdir -p $E /tmp/qa_ep
CORES=${EP_CORES:-0-$(( $(nproc) < 30 ? $(nproc) - 1 : 29 ))}   # set EP_CORES to pin the benchmark to specific cores
echo "== $(date -u +%FT%TZ) E-P3-A start; load $(cut -d' ' -f1-3 /proc/loadavg)" | tee -a $E/ledger.log
EP_SCRATCH=/tmp/qa_ep taskset -c $CORES $PY $H/ep3a_control_plane.py --plan full --reps 3 --applicants 2000 --out $E/cells.jsonl > $E/run.log 2>&1
echo "== $(date -u +%FT%TZ) E-P3-A cells done; scratch $(du -sm /tmp/qa_ep | cut -f1) MB" | tee -a $E/ledger.log
rm -rf /tmp/qa_ep/pg_ep3a /tmp/qa_ep/ep3a-*
echo "== $(date -u +%FT%TZ) DONE" | tee -a $E/ledger.log
