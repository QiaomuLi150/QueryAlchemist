# R2 protocol amendment R2-PA-1: report

> **Status.** Stage A of the 2026-12-28 assignment. It reconciles the independent protocol review R2-V0 (0 P0, 3 P1, 6 P2, 3 P3), which examined planning commit `95ca91f`, with the P0 revision `6568b9a17df3d65d5725252a2504be307646b395`. Documents and receipts only; no runtime change, no model or embedding request, nothing pushed.

## 1. Identity of the amended protocol

Base: `6568b9a17df3d65d5725252a2504be307646b395` (itself on `95ca91f`). The amendment commit's id is reported with the branch (`r2/protocol-amendment`); the content it fixes is:

| File | SHA-256 |
|---|---|
| `R2_RELEASE_ACCEPTANCE_MATRIX.json` | `b8db4b4e97cc0de01b377308541f5c5c480a0c8a55203f9b47ce26f8593fa2d6` |
| `R2_QUALIFICATION_PROTOCOL.md` | `795d787219d875e852f803ad0a0bc9dec818abfd5efa2275b8aba41a91879e34` |
| `R2_IMPLEMENTATION_PLAN.md` | `a614cfa697a3a85b1aedece2c6c5586ca55861818aa0de67e0a14b9589887c71` |
| `R2_OPERATIONAL_GAP_ANALYSIS.md` | `106da6a8d7ee9b3970acba7a3db0bf4b4e4837b9a595857782556f8a9d20a6b8` |
| `R2_PROTOCOL_FINDINGS_DISPOSITION.json` | `8c8c43aef45fe5e233903325d04832366ea43aff9bedb57e6b141180f48eabfc` |
| `validate_r2_planning.py` | `176929e490cc13c91adb50b3b15a566dae773ad3f93fded6645328166f23b84a` |
| `R2_COLLECTION_RECEIPTS/consultation_collection_reconciliation.json` | `50740c97da721bd3126748a7bd594703ed91b67eabcf3a003d91777c478ef84a` |

## 2. What was already resolved, and what was not

`6568b9a` already resolved R2P-F12 (the P0 export confirmed that provenance names no build), the 80% value of R2P-F01, the page-session and id-and-reason parts of R2P-F03, the five provenance fields (including execution mode and model identity), and G-P2-1 to G-P2-5 in the section 9 list of R2P-F05. Nothing was redone for those. Everything else was open, and is amended below; the per-finding record is [R2_PROTOCOL_FINDINGS_DISPOSITION.json](R2_PROTOCOL_FINDINGS_DISPOSITION.json). **No P0 or P1 finding remains unresolved in the protocol.** Verification of each amended gate happens in its phase, as the last column of the record says.

## 3. The amendments

| Finding | Amendment |
|---|---|
| R2P-F01 (P1) | G-P5-2 is **at least 5 of 6** over the six pre-registered eligible Q02 and Q03 cases (ceil(0.8 N) in general); every attempt is in the denominator; Q07 and the CORR-01 probes are scored elsewhere; strict and relaxed are reported separately; the gate is a coarse development-demonstration qualification gate, with one allowed miss and a wide interval, not evidence of generalization. D-R2-8 is closed. |
| R2P-F02 (P1) | G-P5-3 requires at least 8 requests whose produced specification really overlaps a key and a feature, each reaching a delivery with no duplicated key column in the payload, the statement output and the raw CSV header; a case that does not overlap or does not deliver is unconfirmed and cannot count (RULE-8); fewer than 8 is inconclusive. G-P4-4 records NOT_VERIFIED, never a pass, when restricted assets are absent, and always runs a synthetic multi-query verification of at least 12 pairs. G-P4-1 names the omitted-target `SELECT k, k`, case-variant and wording regressions. |
| R2P-F03 (P1) | G-P1-1 asserts rendered, database-verified text and no exception element. G-P1-2 is an exact (nodeid, reason) allowlist of the 11 legitimate skips with zero others and no infrastructure skip. G-P1-6 adds `pip check` and a runtime-only requirements check. G-P2-5 adds empty-string fallback and negative secret-leak tests over logs, exceptions, exports, ledger, environment record and page state. G-P2-4 names software version, runtime commit, pack digest, model_id and execution_mode. |
| R2P-F04 | Q08 is split: (a) live, (b) and (c) API role tests, (d) T2 fault injection; every injection is followed by a recovery turn that must succeed cleanly. |
| R2P-F05 | Section 9 now lists G-P1-1..6, G-P2-1..8, the P3 gates, G-P6-1..4, and ties G-P4-1..5 and G-P5-3 together on P4. |
| R2P-F06 | Q09 checks unique raw CSV headers, non-empty rows and a stated row-hash rule; Q06 checks reuse_hit with zero sql calls on hits and none on negatives, without requiring a statement. |
| R2P-F07 | RULE-3: execution_mode is exactly T0, T1, T2 or T3, with an optional mode_label. |
| R2P-F08 | Q10 is one case per flow, five turns; Q01 and Q09 make no model call; RULE-5 counts every wire attempt, including client retries and the one infrastructure re-run, against 150. |
| R2P-F09 | Q04 and Q05 use structured workspace and report assertions. |
| R2P-F10 | RULE-7: claim prefix R2-Q-*, class dev-qual. |
| R2P-F11 | Carried into G-P4-1 and implemented in P4. |

The owner's ten instructions map to gates and rules in the same record (`owner_instructions`). The rules RULE-1 to RULE-8 are listed in the protocol, section 3. Gates added: G-P1-6, G-P2-8, G-P3-8; G-P2-6 and G-P2-7 are no longer optional (approved 2026-12-28); the gate status vocabulary gains `not_verified`.

## 4. Test-count reconciliation

[consultation_collection_reconciliation.json](R2_COLLECTION_RECEIPTS/consultation_collection_reconciliation.json) holds the receipt: pytest collects **190** tests in the 17 consultation-path files. Static top-level `test_` functions number 187; the three-test difference is parametrisation in `test_retrieval_stage1`. The independent review's figure of 155 and the R1 report's 187 are static counts and neither is the executed count; **collected and executed counts are the ones used from here on.**

## 5. A defect in 6568b9a, found here

One P0 receipt (`R2_P0_TEST_RECEIPTS/full/net/3484155.jsonl`) is listed in its folder's `SHA256SUMS` but was left out of commit `6568b9a` by the repository's `*.jsonl` ignore rule, so the validator fails in a clean checkout of that commit although it passed in the working tree. The amendment adds the file with force, and the validator now fails when a listed receipt is not tracked by git.

## 6. Limits

The amendment changes gate wording, not evidence. Nothing here has been executed beyond the validator; every amended gate is verified in its phase. The 80% floor over six cases is, as stated, coarse. Live gates remain unstarted and unauthorized.
