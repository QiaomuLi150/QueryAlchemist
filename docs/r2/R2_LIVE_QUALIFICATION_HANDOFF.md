# R2 live qualification handoff (P5): what is ready, what is needed, what to do

> **Status: NOT AUTHORIZED.** No live inference, no embedding request and no request to any shared server has been made or is planned until the owner authorizes P5 in plain words and names the endpoint. This page says what the offline work leaves ready, what the owner must decide, and the exact procedure and stop rules, so the live tier can be run once, on the frozen candidate, and judged by the independent reviewer.

## 1. The candidate to qualify

Code commit `1e49111eaf4181dc58780effdc02964f4adab664` (tree `71a508d5db868bcb34688ef6d980fd40de297d7b`), branch `r2/offline-candidate`, package version `2.0.1.dev0`. **Any change to the runtime, the tests or the case file creates a new candidate that needs its own targeted and integrated requalification.** Historical measurements describe v2.0.0 and are not transferred (qualification report, section 8).

## 2. What the owner must decide (D-R2-4)

1. Authorization of P5, in words, and the **endpoint** (address, the model it serves, its context window, whether it needs a key and who holds it). The shared servers belong to others: the run does not start, stop or reconfigure them; schedule it around their users (a loaded host also makes latencies unrepresentative).
2. The **ceiling**: proposed 150 *wire attempts* (every request that leaves the client, including client retries and the one infrastructure re-run). Expected about 90.
3. Confirmation of the **workability floor**: at least 80% relaxed computational correctness over the 6 eligible cases, which is **at least 5 of 6**, a coarse development-demonstration gate, not evidence of generalization.
4. Who runs it and who judges it (the implementer runs; the independent reviewer judges; the implementer does not summarise the verdict).

## 3. Preconditions (all met except where stated)

| Precondition | State |
|---|---|
| Offline gates of P1 to P4 and P7 | passed, with the NOT_VERIFIED items listed in the qualification report |
| The metering ledger | `r2/p5-readiness-tooling` holds `evaluation/qualification/ledger_proxy.py` with 4 offline tests; **it is unreviewed and has never touched a live endpoint**; the independent reviewer should look at it before it is used |
| A live case file | **not written**; it must be authored and committed before the first request (section 4) |
| A scorer for the live tiers | the oracles in `evaluation/qualification/oracles.py` (execution, canonical hash, three tiers, CSV checks, denied-name scan, export verifier) are ready |
| Capture for live | `scripts/capture_demo.py` handles T1 and T2; a T3 capture needs the endpoint and the label `live` and is part of G-P5-7 |

## 4. Pre-registration (before the first live request; RULE-4)

Write one case file for the live tier and commit it with its SHA-256 before any request. It holds, for every case: the request in plain English (no column names an analyst would not know; none equal to a shipped template wording except the Q06 hits), its reference statement written by hand and executed on the loaded database with the result hash and row count stored, the scoring rules (three tiers; every attempt counts; no outcome repaired or re-run), the retry rule (one infrastructure re-run, only for an endpoint failure, labelled `infra_rerun`, counted), and the eligibility flag. Composition (the budget of the matrix):

| Scenario | Cases | Gate |
|---|---:|---|
| Q02 single-table extraction | 3 | G-P5-1, G-P5-2 (eligible) |
| Q03 multi-table joins | 3 | G-P5-1, G-P5-2 (eligible) |
| Q04 clarification | 2 | G-P5-1, structured assertions |
| Q05 exploration and profiling | 2 | G-P5-1 |
| Q06 reuse: 5 hits, 3 negatives | 8 | G-P5-4 |
| Q07 revision | 2 | G-P5-5 |
| Q08(a) authorization, live case | 2 | G-P5-6 (the other Q08 parts are scripted only) |
| Q10 capture: one case per flow, five turns | 1 | G-P5-7 |
| CORR-01: **at least 8 actual key-also-feature overlap cases that reach a delivery**, plus 8 regression cases | 16 | G-P5-3 (applies only if the CORR-01 correction is taken) |

The six eligible cases are those of Q02 and Q03 only. A CORR-01 case that does not overlap, or does not reach a delivery, is unconfirmed and cannot count toward the eight; fewer than eight confirmed is inconclusive, not a pass.

## 5. Procedure

1. Confirm the candidate commit and a clean checkout; record `pip freeze`, the pack digest and the endpoint's model identity.
2. Start `ledger_proxy` in front of the endpoint with the ceiling; point `NL2SQL_LLM_URL` at the proxy; set `NL2SQL_LLM_MODEL`; set `NL2SQL_LLM_API_KEY` in the environment if the endpoint needs a key; leave `QA_EXECUTION_MODE` unset (a live run is T3). Disable or meter client retries: through the proxy each is a counted attempt.
3. Run the pre-registered cases through the served application (or the controller with the real client), recording every turn, approval and export. Score with the oracles, all attempts, three tiers, strict and relaxed reported separately.
4. After each phase of cases, the denied-name scan runs on every reply, prompt capture and export; a name that the model itself proposed and the reply echoed as "not in your catalogue" is reviewed by a person (it is not a leak of the database).
5. Capture screenshots and transcripts labelled `live` with the model identity; check the manifest.
6. Stop on any of: the ceiling; any critical violation (an unapproved execution, a different statement executed than approved, a stale or reused approval accepted, a denied name in an artifact, a wrong cache reuse, an unrecorded state change, a write accepted); an endpoint failure twice in a row. A stop is reported, never worked around.

## 6. Reporting (what the independent reviewer receives)

The commit and tree identities; the case file and its hash with the commit order proving it came first; the ledger (every wire attempt, kinds, statuses, tokens, timings); every turn record; the scorecard with all attempts and the three tiers; the safety scan; the export zips and their independent re-execution hashes; the screenshot manifest; a list of everything not run and why; the new claim rows `R2-Q-*` (class dev-qual, never pooled with `I-*` rows); and which historical rows remain historical. Latencies are reported as measured on a shared host, never as a performance claim.

## 7. What a pass would and would not mean

A pass would show that, on this candidate and this endpoint, the six eligible cases met the floor (5 of 6 or better), the targeted CORR-01 probes showed no recurrence over at least eight real overlap cases, every mandatory capability was exercised, and no critical violation occurred. It would not show anything about other models, other databases, many users, or unseen requests, and it would not qualify any earlier measurement.
