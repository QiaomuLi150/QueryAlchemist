<sub>QUERYALCHEMIST ENGINEERING SERIES · PART 4 OF 4</sub>

# Governed Analytical Execution: Specifications, Approval, Verification and Deadlines

*What has to be true before a model-written statement may touch data, what a delivered dataset can honestly claim, and how a turn ends on a slow shared server.*

<sub>About 11 min read · [All articles](README.md) · [Evidence matrix](../evidence/FINAL_CLAIMS.md) · [System design](../SYSTEM_DESIGN.md)</sub>

<table><tr><td>

**In short**

- **Approval is the control for meaning.** Static checks stop a class of defects (unknown names, undeclared joins, integer division); a statement with the wrong population passes them all. So every statement is shown and approved exactly, once, bound to its SQL, schema, principal, session and specification. [More](#the-governed-path)
- **A dataset says what is established, property by property.** Execution and authorization are established; schema, relationships, arithmetic, time, grain, population and features are reported separately; semantic fidelity is always unestablished. [More](#per-property-verification)
- **Every turn ends.** A 240-second deadline is shared by every step and not reset by retries; a late model reply is discarded; a timeout is never reported as a clarification. [More](#deadlines-and-bounded-reasoning)

</td></tr></table>

> [!NOTE]
> **Evidence note.** Mechanisms are established by the offline suite (2,186 passed on the corrected build; 2,134 on the evaluated one) and by live development smoke runs (descriptive). The independent evaluation measured governance overhead and concurrency of the evaluated build [I-E8], [I-E9L]. The corrected build's reliability controls were then independently confirmed on new cases: the bare client timeout is handled, a 0.35 s deadline aborted at 0.351 s with the late reply discarded, no authorization leak, and 0 of 134 live requests timed out [I-CONF-E1], [I-CONF-R01]. Historical v1.x concurrency figures are labelled as such.

## The problem

A language model writes plausible SQL. Plausible is not enough when a dataset will train a credit model. The statement must use only what this analyst may read, join only on real keys, avoid silent integer division and fan-out, and compute the definition the analyst agreed to. When the analyst changes that definition, everything built on the old one must stop being usable. All of this has to hold on a server producing about eight tokens per second.

## The governed path

**Specification.** A proposed specification (population, grain and key, target and source, features and sources, filters, time constraints) is grounded by code: every source column must exist for this principal, the tables must connect through declared keys, and a time requirement needs a date column. The result is feasible, conditional or unsupported; it is computed, never asserted by the model. An unsupported specification is not built.

**Versioned workspace.** Objective, specification, evidence, feasibility, assumptions, references, SQL, dataset, validation and guidance are artifacts with versions.
- A changed specification marks SQL, dataset, validation, guidance and feasibility stale.
- A changed objective marks everything except profiling evidence stale.
- A changed grant marks everything stale.
- Stale artifacts stay in history but can never be approved, exported or used. Approvals are never persisted across a restart.

Live, a revision after a pending statement made the earlier approval fail: "the specification changed after this statement was written" [F-L10].

**Static checks.** Names are resolved per SELECT through CTEs and subqueries.
- **Defects** (never offered): unknown table or column (including an unqualified denied column), undeclared join (also between derived tables), cartesian join, integer division, parallel-key mismatch.
- **Advisories** (shown; they keep the related property unestablished): fan-out risk, unknown division type, unguarded denominator, current-date use, parallel key, measure mismatch.

One repair is allowed, then refusal with the problems shown.

**Approval and execution.** `QASession` binds an approval to the exact SQL, the schema fingerprint, the principal, the session and the specification digest.
- It is single-use and expires after 600 s.
- A wrong principal's attempt does not consume the owner's pending approval, and neither does an unavailable database.
- A changed grant voids pending approvals before anything runs.

Execution is read-only under the principal's grant, with a row cap and a 15,000 ms statement timeout. The timeout is the database's own cancellation; the turn clock does not pre-empt a running statement.

**Reused statements** from verified templates are not exempt. They are re-checked, dry-run, approved anew, executed and verified like any other ([Article 3](03_institutional_experience_and_trusted_reuse.md)).

## Per-property verification

| Property | Status values | Basis |
| --- | --- | --- |
| execution, authorization | established | the gateway and the approval |
| schema_validity, relationship_validity | no_defect / defect / unestablished | static checks against the current catalogue; parallel keys leave it unestablished |
| arithmetic | no_defect / defect / unestablished | integer division, unguarded or untyped denominators |
| temporal_handling | no_defect / unestablished | dates in the statement versus dates the specification states; the current date is never no_defect |
| grain | no_defect / defect / unestablished | uniqueness of the declared key in the result; fan-out risk leaves it unestablished |
| population | no_defect / defect | rows exist |
| features | no_defect / defect / unestablished | declared columns present; named sources used; measure wording |
| semantic_fidelity | unestablished, always | no check can tell what the analyst meant |

The export is a zip of `dataset.csv`, `query.sql`, `specification.json`, `verification.json` and `provenance.json`. Guidance is written by the model from a profile of the delivered columns, never the rows, and labelled unverified.

**Governed profiling.** Data feasibility is a different question from schema feasibility. The `profile` action has code build one read-only statement: row count, date coverage, and missing and distinct counts for up to six columns. It needs approval like any statement, and its reply separates established counts from what remains unknown [F-L09].

## Deadlines and bounded reasoning

**Per-turn limits.**
- One `TurnClock` (240 s) covers every model call, retrieval and check. A retry cannot reset it.
- At most 4 model calls, 6 retrieval operations, 3 decisions and 1 SQL repair.
- Waiting for the analyst's approval is outside the turn.

**How the clock is enforced.**
- The model client receives the deadline. No attempt starts within 0.5 s of it, and each attempt's HTTP timeout is what remains.
- The gateway also waits in a separate thread and abandons a request at the deadline. The HTTP request runs on to its own bounded timeout, but its reply is never read.
- The Streamlit page's client timeout defaults to 230 s.

Live, a turn with a 12-second deadline ended at 12.0 s with `failure=deadline`; the session stayed usable and nothing was presented as a clarification [F-L11]. Earlier in the campaign, before replies were asked to be concise, two decision requests hit the 230 s client timeout while generating 1,500-2,000 tokens at about 8 tokens per second.

**Failure handling.**

| Failure | Result | State |
| --- | --- | --- |
| deadline | `failure=deadline`, concise explanation | kept; late reply discarded |
| model timeout or error (default client) | `model_unavailable` | kept |
| a client raising a bare `TimeoutError` | `model_unavailable`, like the default client's own timeout (**corrected**: in the evaluated build it escaped the turn, an independent finding [I-E10]) | kept |
| oversize or out-of-pack request | `context_budget` | kept |
| call or retrieval cap | `turn_budget` / `retrieval_budget` | kept |
| changed grant or schema | artifacts and approvals set aside | invalidated |

## Results

| Mechanism | Evidence |
| --- | --- |
| approval ownership, staleness, column redaction, CTE fan-out, integer division, negative literals, tampered records | eight reliability controls passed with the runner adapted to the read-only admission policy, independently confirmed on the evaluated build [F-M04], [I-E10]; 221 of 283 mutants of the template verification detected [I-E10M] |
| offline suite | 2,186 passed, 3 skipped, 1 expected failure on the corrected build [C-M01] (2,134 on the evaluated build [F-M01]) |
| fully specified request, live | strictly equal to an independent reference, 100 rows [F-L08] |
| revision, profiling, deadline, live | [F-L10], [F-L09], [F-L11] |

**Concurrency, history only.** The earlier v1.2.1 system on different data showed:
- one execution in 96 of 96 triple-approval races;
- 5,663 scripted workflows correct with no isolation violation;
- 0.34, 0.96 and 1.28 correct datasets per minute at concurrency 1, 4 and 8 with a live model [H-04, H-05].

These numbers describe that system. For the final system, independently: governance adds a flat 71 to 82 ms from 10,000 to 1,000,000 rows [I-E8]; a scripted-model infrastructure benchmark saturates near 4 sessions per second [I-E9i]; live, on a shared four-sequence server, throughput was 0.055, 0.102 and 0.140 sessions per second at 1, 2 and 4 concurrent sessions (2.53 times), three points, preliminary and GPU-bound [I-E9L]. These are two different quantities and neither is a capacity claim.

## Failure analysis

- **Wrong meaning, valid form.** A wrong population, a plausible but wrong measure, or a window the specification does not state can pass. Advisories keep the related property unestablished; the analyst's approval is the remaining control.
- **Displaced intent.** If the model expresses a requirement change as conversation rather than a new specification, nothing is invalidated, because nothing changed in state.
- **Abandoned requests still cost.** The server keeps decoding an abandoned request until its HTTP timeout.

## Reproduce

```
make test                                                       # offline suite, embedded PostgreSQL, scripted model
python -m pytest tests/test_knowledge_controller.py tests/test_stage3a_review_closure.py tests/test_consultation_c.py
python evaluation/live/final_s4.py --out DIR --url URL          # revision smoke (needs a model)
```

## Limitations

- No authenticated identity: the principal is configuration.
- No durable distributed jobs: state is process-local, and approvals do not survive a restart.
- Semantic fidelity of arbitrary SQL is unestablished.
- Not every verification mutant is detected ([Article 3](03_institutional_experience_and_trusted_reuse.md)).
- Shared-server inference is slow; the deadline makes failures honest, not fast.

## References

- [System design, sections 4.6-4.11](../SYSTEM_DESIGN.md) · [Decision register ADR-11 to ADR-14, ADR-20, ADR-21](../ARCHITECTURE_DECISIONS.md) · [CONSULTATION.md](../CONSULTATION.md) · [Security and threat model](../guide/SECURITY.md)

---

**Series:** [Part 1, Inside QueryAlchemist](01_inside_queryalchemist.md) · [Part 2, Enterprise-scale knowledge discovery](02_enterprise_scale_knowledge_discovery.md) · [Part 3, Institutional experience and trusted reuse](03_institutional_experience_and_trusted_reuse.md)
