# Security model, safe use and known limitations

QueryAlchemist is a **research prototype**. It demonstrates an authorization-preserving execution design; it is **not** a production security product. This page states what the design does, what the evidence covers,
and what it does not.

## What the design enforces (and the evidence)

| Property | Mechanism | Evidence |
|---|---|---|
| The database role is the boundary | The model sees only relations the configured read-only role can `SELECT`; every statement is checked (one SELECT, authorized relations only, function allowlist) and runs in a read-only transaction with a timeout | Zero restricted rows returned in every blind comparison; restricted relation blocked twice (statement check and database privilege) |
| No analytical read before approval | One execution gateway refuses unless a grant exists; before approval only catalogue and stored-value reads, static checks and `EXPLAIN` | PostgreSQL's statement log: 0 source reads before approval in the native control; 137 analytical statements reconciled in the paired LIVE run with zero unauthorized reads |
| Exact statement identity | The approved statement runs character-for-character, once; the approval digest covers SQL, schema fingerprint, principal, session and plan; it expires | Tests, paired run (32 deliveries matched their approved proposal ids and SQL) |
| Verification obeys the approved scope | Verification reads are rewritten into the confirmed plan's scope or refused; scope is never derived from SQL text or from the result being checked | Logical non-interference tests; *not* a defence against timing or other side channels |
| Stale state does not survive an access change | Workspace bound to principal, login and access fingerprint; checked before every step and every model request; state replaced, not filtered; all-or-nothing catalogue refresh | Handoff recovery receipts; independent cache-state checks; browser route |
| A changed definition invalidates its approval | The grounded contract is part of the plan hash; typed edits mark earlier statements, approvals and datasets stale | Independent native control: the old approval returned `stale`, zero analytical reads before the new approval |

## Known limitations (do not rely on these)

| # | Limitation |
|---|---|
| 1 | **No authentication.** The principal is configured (`QA_PRINCIPAL`), not verified. No TLS. The app must listen on loopback only |
| 2 | **No multi-tenant isolation.** One process; sessions, approvals and runs are in memory; one configured application principal |
| 3 | **Revocation is not atomic.** A privilege revoked after the last access-fingerprint read and before the model provider receives a request is not detected for that request. PostgreSQL still refuses every statement the role can no longer run |
| 4 | **Limited detection of row-level-security and view-definition changes.** The fingerprint covers relations, columns, keys and `SELECT` privileges, with security-invoker views the role cannot plan excluded; view bodies and RLS policies are not fingerprinted |
| 5 | **Derived information can reach the model endpoint.** Stored values of short text columns (read at startup and when access changes) and verification rows can influence prompts sent to the model. Use a model endpoint you trust with the data |
| 6 | **Mediation, not a sandbox.** The gateway protects against the application's own paths. It does not protect against code that opens its own database connection |
| 7 | **Independent end-to-end clearance of authorization recovery is incomplete.** Defensive cache-state checks pass; the application-level recovery receipts show no revoked markers; a new independent reproduction of the historical disclosure and grant-change sequence, and new outgoing-payload captures for it, were not performed |
| 8 | **No query-cost control** beyond the statement timeout and row cap; the function allowlist narrows server functions but is not a cost model |
| 9 | **Side channels** (timing, error behaviour) are outside what the non-interference tests state |
| 10 | **Placeholder client key.** The LLM client sends `EMPTY` as the API key |
| 11 | **Audit log is local JSONL**, not tamper-evident |
| 12 | The model prompt bodies of the paired LIVE run were not retained, which limits retrospective disclosure reconstruction for that run |

Historical, **resolved** findings (each fixed and re-tested, described in the articles and `docs/m22_2`, `docs/m24q*`): proposal-time verification that executed the proposed query before approval; verification reading outside the approved
relations; derived values (a count, a total, a title) retained across a grant change; a revoked stored value sent after a failed refresh. "Resolved" means fixed in the frozen candidate and covered by tests and, where stated, an independent
check; it does not mean the class of problem is closed in general.

## Safe-use guidance

1. Use **synthetic data**. Do not point the app at production, regulated or personal data.
2. Connect with a **dedicated read-only role** granted only what the user may see.
3. Run on `127.0.0.1`. Do not expose the port. Do not put the app behind a shared reverse proxy as if it provided authentication.
4. Use a **local model endpoint**; treat any hosted endpoint as a data disclosure.
5. Keep an analyst in the loop: read the definition, the contract and the exact statement before approving. Verification does not establish that a definition matches what you meant.
6. Treat every delivered dataset as a draft until reviewed.

## Reporting

This repository has no security reporting channel yet; that is an open owner decision (`release/OWNER_CHECKLIST.md`).
