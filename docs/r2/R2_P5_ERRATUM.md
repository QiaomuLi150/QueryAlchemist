# Erratum to the P5 records

Written 2026-12-28 after the independent reviewer's audit. The original reports, registrations, receipts and scores are unchanged; this file corrects two statements in them. Neither changes a score, a gate or a verdict.

## 1. Token totals were too low

The reported totals added up the per-case records. Run 1's browser session (seven requests) is not a case record, so its tokens were left out. The ledger holds every request.

| Run | Requests | Reported prompt / completion | From the ledger |
|---|---:|---:|---:|
| 1 | 86 | 231,604 / 20,392 | **256,638 / 21,695** |
| 2 | 22 | 56,180 / 5,313 | 56,180 / 5,313 |
| 3 | 42 | 112,341 / 10,318 | 112,341 / 10,318 |
| All | 150 | 400,125 / 36,023 | **425,159 / 37,326** |

The difference is 25,034 prompt and 1,303 completion tokens. Request counts were correct.

Affected: `R2_LIVE_QUALIFICATION_REPORT.md`, `R2_RELEASE_CANDIDATE_HANDOFF.md`, `R2_FINAL_RESOURCE_ACCOUNTING.json`, `R2_LIVE_RECEIPTS/resource_accounting.json` (Run 1), and `R2_LIVE_QUALIFICATION_REPORT_RUN3.md`, `R2_FINAL_RESOURCE_ACCOUNTING_RUN3.json` (all runs). The runner now takes totals from the ledger.

## 2. The second registration was not fully disjoint from the first

`R2_P5_AMENDMENT_2.md` says its tables are disjoint from everything the first registration used. One is not: `core.consumer_demographics` is in R2L-S2 and in the first registration's reuse case Q06-hit-3. The requests differ, and Q06-hit-3 was answered from a verified template. A comparison of the table names in the three case files finds no other overlap; the third registration shares no table with the first two.

## Related finding, not a correction

The recorded "wrong values" outcome of R3L-J9 comes from comparing rows by position when the statement states no order (`R2_F_ROOT_CAUSE_ANALYSIS.md`, section 2). The recorded score stays as it was.
