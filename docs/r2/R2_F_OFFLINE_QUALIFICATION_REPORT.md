# R2-F offline qualification report

**Result: passed offline.** Decisions and statements were scripted, so this shows what the code does with a decision. It does not show that a model decides better.

| Check | Result |
|---|---|
| Full suite at `be09aa3` | 2,367 collected: 2,354 passed, 11 skipped, 1 expected failure, 1 failed |
| The one failure | the install check: `ruff` was missing from the interpreter used. With `ruff` 0.17.6 added, that test file passes, 15 of 15 |
| Skipped tests | the 11 documented restricted-asset checks, still NOT_VERIFIED |
| New remediation tests | 49 passed. On the baseline 35 fail and 14 pass |
| New tooling tests | 6 passed |
| Served application smoke | passed: two sessions, clean stop |
| Lint, claims check | passed |
| Planning-document validator | output identical to the baseline's, including its existing machine-path notes |
| Live and embedding requests | 0 |

The suite ran as 20 parallel shards. The first full run, at `db36e60`, also failed four assertions that the offered SQL equals the scripted text exactly. They now expect the same statement plus its key order. The replaced frozen-runtime test now checks that a live P5 run is refused on this runtime.

Nine of the 35 baseline failures are controls of a function the baseline does not have. They show absence, not wrong behaviour.

## Coverage

| Area | Positive | Negative or control |
|---|---|---|
| Explicit dataset or export | corrected and delivered through a specification | repeated contradiction is labelled |
| Implicit table, paraphrased listing | same, two wordings | |
| Scalar lookup | | two calls, no order added, no dataset recorded |
| Exploratory, ambiguous | | one call, no statement, also when a dataset is the eventual aim |
| Authorization | | table outside the grant refused, no SQL call, its name never sent |
| Reuse | verified template offered with one call | |
| Revision and invalidation | revised dataset delivered | stale approval refused |
| Export | key order; same bytes under two forced query plans | |
| Target | 12 phrases of absence | 8 real targets, and a named source |
| Turn limits | | no correction the turn cannot pay for |

## Replay of P5 statements

* 48 specified statements: 46 carried an absent target read as declared; none is refused by the corrected contract.
* Key order leaves the rows of every scored statement identical and removes the dependence on row position in all 11 affected cases.

The machine-readable summary is `R2_F_RECEIPTS/offline_qualification.json`.
