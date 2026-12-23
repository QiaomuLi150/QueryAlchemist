# ADR-0002: One mandatory execution gateway; exact approval identity

Status: accepted (retrospective record; the decision was taken during development, the evidence is as cited).

## Context
Early versions ran the proposed SQL, probes of it and repaired variants *before* any approval, because the tests counted publications, not reads. An independent review found it.

## Decision
Every statement that reads source data passes one gate (`Engine._authorized`) that refuses unless the calling thread holds a **Grant**, built only from a consumed, unrevoked approval whose digest covers SQL, schema fingerprint, principal, session and (for datasets) the plan. The approved statement is admitted only character-for-character and never rewritten. Approvals are single-use and expire.

## Alternatives considered
- *Static checking plus read-only role only*: does not stop a verifier or repairer from reading data the user has not approved.
- *Approval per session, not per statement*: lets later statements vary silently.

## Evidence and consequences
Judged by PostgreSQL's own statement log (not application counters): in a real-browser reproduction, 43 statements naming source relations (the proposed query among them) ran before any click on the flawed candidate; 0 after the fix. In the paired LIVE run, 137 analytical statements reconciled to their admissions and 32 deliveries to their approved proposal ids; zero extra, missing or unclassified.

## Costs and limits
Mediation inside the application, backed by the database role; not a defence against code that opens its own connection. The principal is configured, not authenticated.

## Where to look
`docs/m22_2/AUTHORIZATION.md`; `docs/m24q_r1/AUDIT.md`; paired report (`docs/evidence/paired_live/REPORT.md`).
