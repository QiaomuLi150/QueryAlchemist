# ADR-0004: Replace workspace state on an authorization change; do not filter it

Status: accepted (retrospective record; the decision was taken during development, the evidence is as cited).

## Context
After an access change the consultation kept titles, row counts, totals and guidance produced under the old grants. A text filter that removed *names* of revoked objects let derived values (a count, a total) through.

## Decision
Bind the workspace to `{principal, login, access fingerprint}`. Before every step, and again immediately before every model request, read the fingerprint; on any difference replace all application-derived state, carrying only the user's typed words (same principal and login only). If the context cannot be read, refuse the step.

## Alternatives considered
- *Content classification* of retained text (name filter): rejected, because nothing decides whether a retained value is sensitive.
- *Invalidate only artifacts*: left conversation, plan and deliveries visible.

## Evidence and consequences
Reuses the fingerprint already bound into every approval digest. After a failed refresh the engine holds no catalogue until a refresh succeeds (M25), so a half-refreshed state cannot serve old samples under a new fingerprint.

## Costs and limits
Revocation is not atomic across PostgreSQL and the model provider. Row-level-security and view-definition changes are only partly detected by the fingerprint. Independent end-to-end recovery clearance is incomplete.

## Where to look
`docs/m24q_r1/ARCHITECTURE.md`; `docs/m25/ARCHITECTURE.md` (P2); `docs/evidence/independent/m25_REPORT.md` (summarized in SECURITY.md).
