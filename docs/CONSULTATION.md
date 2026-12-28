# The AI Data Consultant on the original database (v2.0.0)

*Reference for the consultation controller. The full design is in [SYSTEM_DESIGN.md](SYSTEM_DESIGN.md); retrieval figures quoted here are Stage 1-2 measurements on the same database.*

One application, `nl2sql/consultation/`, serves the whole consultation over the original 100-table database: it understands an objective, finds the data through retrieval-first context and the declared PK/FK graph, recommends approaches, writes and revises an analytical specification, has the model write governed PostgreSQL, checks it, asks for approval, executes read-only, verifies and exports the dataset, gives guidance, and reuses confirmed work. Run it with `python -m streamlit run app/consultation_app.py` (a scripted demo model answers unless `NL2SQL_LLM_URL` is set). It has no dependency on the seven-table lending consultant.

## The twelve steps and where they happen

| Step | Where | Who decides |
| --- | --- | --- |
| 1 Understand the objective | `controller.send` → one typed model decision per step (reply, ask, retrieve, recommend, specify, extract, lookup, guide, profile), which first states what the analyst receives (nothing, an answer, or a dataset); a dataset sent to lookup is corrected once | the model proposes; the controller carries out |
| 2 Discover through RAG | `progressive.ProgressiveRetriever` over `retrieval.ContextService` | code |
| 3 Establish feasibility | `spec.assess`: every source column must exist for this principal, the tables must be connected by declared keys, a time requirement needs a date column | code, not the model |
| 4 Relationships through the graph | `retrieval.RelationalGraph`: exact keys, join paths, bridge tables, fan-out notes | code |
| 5 Recommend approaches and features | `controller._recommend`: unknown tables are dropped and said so; connectivity is computed | model proposes, code grounds |
| 6 Clarify | the `ask` action ends the turn with one question | model |
| 7 Specify and revise | `controller._specify` and the versioned `Workspace`: a change invalidates the SQL, dataset, validation and guidance built on the old version | code |
| 8 Generate SQL | `controller._generate`: the model writes from a context pack that contains the needed tables and their exact keys | model |
| 9 Validate | `sqlcheck`: identifiers, declared joins, cartesian joins, integer division, unguarded denominators, current-date use, fan-out; the gateway's dry run; one repair, then refusal | code |
| 10 Approve | `QASession.submit(origin=MODEL_SQL)` then `approve`: bound to the SQL, the schema, the principal, the session and the specification digest; single use | the analyst |
| 11 Execute and verify | read-only under the grant; `verify.verify_dataset` reports each property separately | code |
| 12 Deliver | the dataset, `query.sql`, `specification.json`, `verification.json`, `provenance.json` as one zip; guidance written by the model and labelled as such | code |

## Bounded progressive retrieval

A realistic objective does not name its tables (on the development scenarios of Datasets B and C one retrieval finds all required tables in 41% of cases and 73% of required tables). The retriever may, within one `gather`: retrieve the sub-questions the *model* asked for, take the tables the model asked for or the conversation already uses (validated against the scope; tables a specification needs are pinned in place, so a later inclusion cannot drop them), and expand along the declared keys for the insufficiency the pack reports. The deterministic split of the objective into clauses, which the evaluated candidate also performed, is **off by default** in the corrected candidate (it lowered recall: 0.4257 against 0.3714 independently, 0.4114 against 0.3029 in our harness; `RetrievalBudget.clause_decomposition` re-enables it). Budgets: at most 6 retrieval calls, 24,000 tokens of packs built, 4 sub-questions, 2 expansions; per turn at most 3 decisions and 4 model calls. It stops with a reason (`sufficient`, `max_calls`, `no_progress`, `token_budget`, `no_expansion_possible`; the turn adds `decide_budget`, `turn_budget`, `context_budget`, `no_more_retrieval`, `clarification`, `unsupported`, `checks_failed`). What stays unresolved is reported; the controller never invents a column or a relationship.

How reliable is the "insufficient" flag? On the development scenarios (350, no model): flagged 196, truly missing a required table 206; precision 55.6%, recall 52.9% with the default ranker (BM25F: 54.4% and 62.9%). The deterministic progressive loop does not improve it (precision 57.9%, recall 52.4%; all required tables found 40.0% against 41.1%): the objective simply does not contain the information, so the flag is weak and is used only as a prompt to the model to reformulate or to the analyst to clarify. The checks that gate generation are the deterministic ones on the specification (missing identifiers, unconnected tables), which do not depend on the flag. Whether a model-driven reformulation closes the gap is a Stage 3 measurement.

## Every model request is bounded

All requests pass `ModelGateway`: the request must fit the window (13,384 tokens of input), everything the application assembles (system text, context and the application-built part of the user message, including the specification) may name only the tables of its pack (plus the tables its keys point to and those the conversation already named), at most 30 tables, at most 4 calls per turn. The analyst's own words and the model's own earlier output echoed back for a repair are not filtered for table names (they tell the model nothing new), but identifiers the principal cannot read, tables and columns alike, are masked before anything is echoed. The conversation's specification is summarised structurally within a token budget (never cut mid-structure). Paths: decision, recommendation and specification (one decision call), SQL generation, SQL repair, guidance, lookups. There is no post-approval review call, no engine arm, and no whole-catalogue renderer in the consultation: a test makes every whole-catalogue renderer fail and runs all paths. In a scripted full consultation the requests were 4,455 tokens at most (decision), 4,261 (SQL) and 600 (guidance) naming at most 13 tables, against 26,660 tokens for the whole catalogue.

## What "verified" means

Each delivered dataset carries a report, never a single verdict: `execution` and `authorization` (established by the gateway and the approval binding), `schema_validity` and `relationship_validity` (static checks), `arithmetic`, `temporal_handling`, `grain` (the declared key is unique in the result), `population` (rows exist), `features` (declared columns present, null rates and constants profiled), and `semantic_fidelity`, which is always `unestablished`: nothing here establishes that the statement computes what the analyst meant. A defect found after execution (for example duplicated grain keys) is shown, not hidden.

## Institutional experience and reuse

The application reads institutional experience and never writes it (full description: [KNOWLEDGE.md](KNOWLEDGE.md)). Reuse never carries an approval or a result row: a hit supplies a candidate statement only, which is re-checked against the current catalogue and graph and the gateway's dry run, offered for a new approval, executed under the current grant and verified again.

* **What may become experience.** Nothing a user does. An analyst's confirmation records that the definition is what they meant (intent) and nothing else; a statement with the wrong population is invisible to every structural check, so analyst confirmation could never be a safe basis for reuse. Executable experience is admitted only by the offline verification authority, after an independent comparison with a reference it prepared itself (the repository receives digests, never the reference rows), and only if none of arithmetic, relationships, temporal handling, grain and features is left open.
* **Reference retrieval (L3).** Recipes, playbooks and computation patterns are retrieved for the objective and the conversation state, grounded against the current scope, and shown to the model as hints, never as evidence about this database.
* **Executable reuse (L1 exact, L2 parameterised).** A question that matches a verified template's wording as a whole, with typed values inside their verified domains, under unchanged schema and documentation versions and the principal's current authorisation. Otherwise the model writes the statement (L0, or L3 with references). Every miss is recorded with its reason.
* **Specification-keyed templates (M8-B).** `nl2sql/experience` keeps the specification-keyed repository and parameter templates; it is read-only online, and entries reach it only through `ExperienceService.seed` under the offline authority.
* **Parameters.** A numeric slot keeps the sign it was verified with unless the column holds negative values; a category value must exist in the column's stored values; a repeated literal binds everywhere only when it is the same established parameter. The bound statement may differ from the verified one only in the designated literal nodes (AST check).

## Three kinds of request, five kinds of uncertainty

The decision prompt separates *fully specified* requests (no questions: a direct question is looked up; a dataset request whose specification is feasible proceeds from specification to a statement for approval in the same turn), *partially specified* modelling objectives (discover what the data offers, then ask one focused question about what only the analyst can settle, preserving what is settled) and *exploratory* consultations (feasible directions, comparison, target, grain, population, leakage and availability, a practical next step; SQL is never forced). Uncertainty is typed: missing intent is asked; discoverable database information is retrieved or profiled and is not asked of the analyst; missing analytical reasoning comes from the references; unsupported requirements are explained; established requirements are not asked again.

**Governed profiling.** Table existence does not show that data suffice for a model. The `profile` action builds, from the catalogue and not by the model, one read-only statement for one table (row count, date coverage, missing and distinct counts of up to six named columns). It passes the same static checks and the same approval, and the reply states what is established and what is not (history per entity, label completeness, population coverage, point-in-time correctness).

## Processing deadline

One configurable deadline covers the whole user turn (default 240 s): model requests, retrieval, database checks and repair draw on it, a retry never resets it, and the model client bounds its own attempts by it. Also per turn: at most 4 model calls, 6 retrieval operations and 1 SQL repair. Human approval waiting is not part of a turn. When the deadline passes the turn ends with `stop_reason="deadline"` and `failure="deadline"`, a late model reply is discarded and cannot change a finished turn, the session and everything already agreed are kept, and the reply says it ran out of time (it never presents a timeout as a clarification).

## What the static checks and the verification report claim

Names are resolved per SELECT and followed through CTEs and subqueries to the base column they pass through. Defects block a statement from being offered: unknown table or column (including an unqualified name no table in scope has, which is how a denied column is stopped), a join that is not a declared key (also between CTEs and subqueries), a join without a condition, integer division of integer expressions (columns, counts, sums, literals), and a join on a key other than the one the specification names where several declared keys link two tables. Advisories are shown with the statement: fan-out (an aggregate over a column that is multiplied by a child table, followed through CTEs; two child tables of one parent in one aggregating query), a division whose operand types cannot be determined, the current date, a parallel key whose choice is not established, a measure computed with a different aggregate than its description. The verification report never rolls up: `grain` is unestablished when a fan-out risk was flagged (a unique key does not show the values are not multiplied), `temporal_handling` is unestablished when the statement uses dates the specification does not state, or the specification states a window in words only, `relationship_validity` is unestablished when a parallel key was used, `features` is unestablished when a declared source column is not used or a measure does not match. `semantic_fidelity` is always unestablished. Wrong populations, wrong measures expressed in a way no description contradicts, and windows that happen to equal the stated dates are not detectable here.

## Known limits

* The scripted demo model is not a model. Live results with the deployed model are in the Stage 3A report; the live model's quality is a measurement, not a property of this document.
* The static checks catch a class of defects, not wrong meaning; approval by the analyst remains the control for meaning.
* Institutional experience is built offline from the construction corpus; the application never adds to it.
* Authenticated identity and durable distributed jobs are not restored (the principal is configuration; state is process-local). Column-level privileges in PostgreSQL that leave a table with only some readable columns hide the whole table from the catalogue; column-level policy is expressed as `deny_columns`.
* Wrong populations and any error no description or specification contradicts are not detectable by the static checks; a wrong population can be delivered and confirmed as intent, but it can never become reusable experience.
* `QASession` returns rows up to the engine's row limit; truncation is reported.
* The reviewed lending operators and the seven-table consultant are not part of this application.

## Output contract (corrected candidate)
When a specification has a grain key and features, those columns are the agreed output: the SQL step is told them, a statement that omits an agreed column or returns unrequested columns (beyond one target column) is refused before approval and repaired once with the exact problem, and the delivered columns are checked again as a verification property `projection`. Requests with no established projection are not constrained, and nothing is ever added to or removed from a result after execution. See `nl2sql/consultation/contract.py` and [ADR-22](ARCHITECTURE_DECISIONS.md#adr-22).

## Timeouts
A model client that gives up with a bare `TimeoutError` is reported like the HTTP client's own timeout (`model_unavailable`); the failed call counts against the turn's cap, the agreed specification and workspace are intact, and the next turn works. A request still outstanding at the turn deadline is abandoned and its late reply is never read.

