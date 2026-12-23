# The source-read boundary after M22.4-R1

Every statement that reads source data goes through one gate, `Engine._authorized` ([engine.py](../../nl2sql/qa/engine.py)). It names an **operation**. A verification read also names a **family**. The gate refuses unless the calling thread holds a grant built from a consumed, unrevoked approval. Every decision, admitted or denied, is written to the session audit as a `source_statement` event with operation, family, disposition, reason, statement hash and text.

## 1. Operations

| Operation | Admitted when | Sent as |
| --- | --- | --- |
| `approved` | The text is the approved statement, character for character. `statement_id` = SHA-256 of the executable text, i.e. after removing surrounding whitespace and one final semicolon. Literals, quoted identifiers, comments and the line breaks that end them are part of the identity. | Unchanged |
| `verification` | 1. The grant has a scope (not EXACT). 2. The read names a family from §2 that the grant permits. 3. The scope can rewrite it. | Rewritten into the scope |

**Bind parameters.** `Engine.execute` takes no bind parameters. Every value is a literal inside the approved text, and the identity covers it byte for byte. Nothing can be substituted out of band.

**Checks on every admitted statement.** After admission, each statement passes the function allowlist and the relation check against the granted relations.

## 2. Verification-read families (the finite inventory)

| Family | Status | Reads (call sites) | Permitted under | If the gate refuses it |
| --- | --- | --- | --- | --- |
| `reference` | **Required certification** | `dataset.read` (default family):<br>• population membership<br>• row count / entity grain<br>• feature and grouped references<br>• share 0/1 preconditions<br>(`dataset.py`, `verify.py`) | Plan scope | The check is not established → `unestablished` → **the dataset is withheld**. A complete result must be positively certified. |
| `timing` | Optional diagnostic | `methodology.table_timing` (when history rows were recorded); `dataset._timing_check` re-run without late rows | Plan scope | The table is `not_examined`. The `timing` check is **warn** and says "not examined". Nothing is dated on rows outside the scope. |
| `coverage` | Optional diagnostic | `Discovery.count_population` (exact population size); `methodology.coverage` (members with qualifying history) | Plan scope | Population size stays "counted after approval / unknown". The coverage of that table is not reported. |
| `review` | Optional | The M20 evidence review of **model-written** SQL: `Engine.review` → `ProbeExecutor` | Plan scope (model-path datasets); single-relation statement scope; RELATIONS (M21 library) | That probe is refused. The review continues without it or fails. A failed review is audited and adds "could not be verified after execution". |

A verification read that names no family, an unknown family, or a family its grant does not permit is refused before PostgreSQL. This holds for every grant.

**Reviewed-operator datasets.** The `review` family is not used for these. No model wrote the SQL, so the review is skipped (audited `review_skipped`).

## 3. Grants and their scopes

| Approval | Scope (`Grant.scope`) | Families |
| --- | --- | --- |
| Dataset (confirmed plan) | `scope.of_plan` (see the scope rules after this table) | reference, timing, coverage, review |
| Direct source question, **one relation** | `scope.of_statement`: that relation's rows satisfying the statement's whole WHERE clause | review |
| Direct source question, any other shape | EXACT | none (the statement only) |
| M21 QA library (`review_reads="relations"`) | RELATIONS (the granted relations, unrestricted; the library's historical contract) | review |
| Grant built without a scope | EXACT | none |

**`of_plan` scope rules** (each relation a verification statement names is replaced by its in-scope rows):

- **Base relation:** the approved population.
- **History relation read by the plan's columns:** rows of population members that meet at least one of those columns' confirmed conditions.
- **Linking parent, new in R1:** a relation added only because a history relation links to applicants through it by a declared key. Only its rows that link at least one row inside that history relation's scope are included. Being a link does not authorize standalone analysis of the parent's other records. If the parent is also read by its own feature, its scope is its own conditions **or** an eligible child. If the child's scope cannot be stated, the parent is refused.
- **Any other relation, or a statement that cannot be read:** refused.

**`of_statement` rules (narrowed in R1).** A statement scope is stated only for **one supported shape**:

- a single SELECT;
- exactly one schema-qualified relation;
- no join of any kind, and no subquery, CTE, set operation or LATERAL anywhere.

Joins (inner, outer, anti, comma), conditions spanning relations, repeated relations, derived tables, and predicate or scalar subqueries are **EXACT**. Whether a row of one relation reaches the result can depend on rows of another, and no independent per-relation predicate states that. No general SQL scope solver is attempted.

## 4. Provenance (who produced the approved statement)

The route is recorded on the run when it is created: `submit()` → `reviewed_operators`; model proposals → `model_sql`; `edit_sql` → `user_edited`. It is copied into `Approval.origin` and bound into the approval digest. If a run's origin differs from its approval's at the click, the approval is refused (`origin_changed`).

**Reviewed-operator certification requires both conditions:**
- `Approval.origin == reviewed_operators`;
- statement identity with the compiler's output for the approved plan.

SQL equality alone never establishes it. Model-written SQL that equals the compiler's text keeps:
- every model-path obligation (`feature_lineage`, `source_values`, the feature recomputations);
- the evidence review.

The delivery and export record the route (`provenance.origin`, `verification.computation`).

## 5. Reads outside the gate (unchanged, documented exceptions)

| Path | What it touches |
| --- | --- |
| Catalog introspection, `pg_stats`/`pg_class` statistics, privilege and view checks | Catalog only |
| Static checks and `EXPLAIN` (never `ANALYZE`) before approval | Plans only |
| Stored-value discovery (`sample_values`) at start-up and on access change | Bounded distinct values of low-cardinality columns (an exception documented since M22.2) |
| Fixture/view installers, evaluators | Admin and scoring paths; not reachable from a consultation |

This is mediation inside the application, backed by the database's read-only role and grants. It is not a sandbox against code in the same process that opens its own connection.
