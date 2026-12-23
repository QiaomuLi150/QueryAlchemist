# Erratum: the host load average of the offline experiments

Date 2026-12-23. Documentation only; no experiment was re-run and no reported result changes. The load average is descriptive context for the timings: it was never subtracted or corrected for.

## What the raw records say

| experiment | raw record | readings | one-minute load average | all three windows (1, 5, 15 minutes) |
|---|---|---|---|---|
| E-P2 data plane | `evaluation/evidence/ep2/ledger.log` (eight readings) and the four `evaluation/evidence/ep2/*.meta.json` (`load_avg_start`) | twelve, taken at stage boundaries only (the start of each tier's build and run); the run records themselves carry no load field | 27.26 to 33.41 | 26.96 to 33.87 |
| E-P3-A control plane | `evaluation/evidence/ep3a/cells.jsonl` (`load_avg_before`, `load_avg_after` on each of the 69 measured cells) | 138 | 31.07 to 64.01 | 31.07 to 64.01 (one-minute), 32.24 to 51.52 (five-minute), 33.39 to 45.11 (fifteen-minute) |

In the control-plane experiment the load rose over the run (first cell 31.07, last cell 55.18, highest reading 64.01), and 87 of the 138 one-minute readings were above 34. The load is not mainly this experiment's own: its processes used at most 6.24 cores and its database 4.08, against a host load of 31 to 64.

## What the documents say, and what is wrong

* `evaluation/reports/EP2_SCALABILITY_REPORT.md` says "host load average 27-34 throughout". The range matches the readings, but they were taken at stage boundaries only, so "throughout" is not supported: the load between the boundaries is not recorded.
* `evaluation/reports/EP3A_CONCURRENCY_REPORT.md` says "load average 27-34". The raw cell records show 31.07 to 64.01; the statement appears to have been carried over from the data-plane report.
* `docs/REPRODUCE.md`, `docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md` and `docs/evidence/EVALUATION_REGISTER.md` (entries EP-1 and EP-4) say "27-38" (27 to 38). It matches neither experiment: the data-plane maximum is 33.87, the control-plane range is 31.07 to 64.01. The only 38 in the shipped records is the maximum one-minute load during the live L2-A v2 cells (`host_load1_max` 36.23 to 38.47 in `evaluation/evidence/live/L2A_V2_RUN_RESULT.md`), a different experiment. How "27-38" was arrived at cannot be established from the records.

The two sealed experiment reports are left as they are; this erratum is their correction. The other documents are corrected in place.

## Reproduce

The ranges can be recomputed with a few lines of Python from `evaluation/evidence/ep2/ledger.log`, `evaluation/evidence/ep2/*.meta.json` and `evaluation/evidence/ep3a/cells.jsonl`; the recomputation used for this note reads only those records. Nothing here needs a run.
