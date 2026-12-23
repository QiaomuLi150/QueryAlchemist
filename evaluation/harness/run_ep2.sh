#!/bin/bash
# E-P2 driver: build, run and drop one tier at a time, all under the 30-core affinity. Usage: run_ep2.sh  (from NL2SQL_system after `. v1_1_env/activate.sh`)
set -u
H=$(cd "$(dirname "$0")" && pwd); E=$H/../evidence/ep2; mkdir -p $E /tmp/qa_ep
CORES=${EP_CORES:-0-$(( $(nproc) < 30 ? $(nproc) - 1 : 29 ))}   # set EP_CORES to pin the benchmark to specific cores
for T in 10k 100k 1m 10m; do
  ARMS=D,G; [ "$T" = "1m" -o "$T" = "10m" ] && ARMS=D,G,G1
  echo "== $(date -u +%FT%TZ) tier $T build" | tee -a $E/ledger.log
  /usr/bin/time -v taskset -c $CORES $PY $H/ep2_dataplane.py build --tier $T > $E/build_$T.log 2> $E/build_$T.time
  cp /tmp/qa_ep/spec_$T.json $E/spec_$T.json
  echo "   disk $(du -sm /tmp/qa_ep | cut -f1) MB; load $(cut -d' ' -f1-3 /proc/loadavg)" | tee -a $E/ledger.log
  echo "== $(date -u +%FT%TZ) tier $T run arms=$ARMS" | tee -a $E/ledger.log
  taskset -c $CORES $PY $H/ep2_dataplane.py run --tier $T --reps 5 --arms $ARMS --out $E/runs_$T.jsonl > $E/run_$T.log 2>&1
  echo "   disk $(du -sm /tmp/qa_ep | cut -f1) MB; load $(cut -d' ' -f1-3 /proc/loadavg)" | tee -a $E/ledger.log
  taskset -c $CORES $PY $H/ep2_dataplane.py drop --tier $T
  echo "== $(date -u +%FT%TZ) tier $T dropped" | tee -a $E/ledger.log
done
echo "== $(date -u +%FT%TZ) DONE" | tee -a $E/ledger.log
