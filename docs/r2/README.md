# Qualification record of 2.0.1

How 2.0.1 was planned, checked and corrected, failures included. For the short version read the [release notes](../release/RELEASE_NOTES_v2.0.1.md). These documents were written as the work went on: each describes the state on its date, and several older ones are superseded by later ones.

| Topic | Read |
|---|---|
| Plan and rules | [gap analysis](R2_OPERATIONAL_GAP_ANALYSIS.md), [protocol](R2_QUALIFICATION_PROTOCOL.md), [implementation plan](R2_IMPLEMENTATION_PLAN.md) |
| Offline qualification | [implementation report](R2_OFFLINE_IMPLEMENTATION_REPORT.md), [qualification report](R2_OFFLINE_QUALIFICATION_REPORT.md) |
| Live runs before the routing fix | [run 1, not qualified](R2_LIVE_QUALIFICATION_REPORT.md), [run 2, not qualified](R2_LIVE_QUALIFICATION_REPORT_RUN2.md), [run 3, accuracy reported](R2_LIVE_QUALIFICATION_REPORT_RUN3.md), amendments [2](R2_P5_AMENDMENT_2.md) and [3](R2_P5_AMENDMENT_3.md), [erratum](R2_P5_ERRATUM.md) |
| The routing fix | [root causes](R2_F_ROOT_CAUSE_ANALYSIS.md), [design](R2_F_DESIGN_DECISIONS.md), [implementation](R2_F_IMPLEMENTATION_REPORT.md), [offline qualification](R2_F_OFFLINE_QUALIFICATION_REPORT.md) |
| Live checks of the fix | [sealed comparison](R2_F_RESERVED22_RESULT.md) (failed as scored, with a later ruling), [live repeat](R2_F_LIVE_REPEAT_RESULT.md) (passed) |

## Notes for readers

* **Commits.** The development history was not published. Commit ids such as `1e49111`, `be09aa3` or `3583e7b` name local commits and do not resolve in this repository. The hashes of the runtime, the pack and the case files can be checked against the files here.
* **Edited for publication.** In the three `resource_accounting.json` receipts the local path of the model cache is shortened, so they no longer match the hash in the `PUBLIC_RUN_SHA256SUMS.txt` beside them. In two JSON records the reviewer's short name is replaced by "reviewer". Nothing else in them changed.
* **Not included.** Model replies, session state, live screenshots and the reviewer's sealed cases.
* **Token totals.** Use the [erratum](R2_P5_ERRATUM.md); the first and third reports state totals that are too low.
