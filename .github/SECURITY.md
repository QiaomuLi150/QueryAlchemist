# Security policy

QueryAlchemist is a research prototype, not a production service: it has no authentication and keeps state in the process. Do not point it at a database that holds real personal or financial data.

## Reporting a vulnerability

Please report a vulnerability privately through **Report a vulnerability** on the repository's [Security tab](https://github.com/QiaomuLi150/QueryAlchemist/security), not in a public issue. Include the version or commit, what you did and what happened. Reports are read by the maintainer; there is no promised response time.

## Supported versions

Only the latest release on `main` receives fixes.

## Threat model

The design limits what a steered model can do rather than trusting it: typed actions only, approval bound to the exact statement, read-only execution under a read-only role, a function allowlist, and verification within the approved scope. The details and their evidence are in the [security model](../docs/guide/SECURITY.md) and the [trust boundaries of the system design](../docs/SYSTEM_DESIGN.md#5-trust-boundaries).
