# R2-F root cause analysis

**Finding.** The routing misses come from the decision instructions, not from a model that ignored them. The one "wrong values" case has correct values. The strict misses are column names the requests never gave. While checking these, two further contract defects were found.

Basis: the private traces of the three P5 runs, the runtime at `1e49111` (`runtime_code_sha256` `ca1dff40…`), and a replay of the delivered statements on the public database. No model was called. **No recorded score, scorer, oracle or reference is changed:** Run 3 stays 16 of 20 relaxed and 9 of 20 strict. The replay figures below are diagnostic.

| # | Observation | First incorrect stage | Root cause | Kind |
|---|---|---|---|---|
| 1 | R3L-S3, S6, S9 (and R2L-S3) answered as lookups | workflow decision | instructions assign "rows" to `lookup` and reserve `specify` for modelling; the decision never states what the analyst receives | prompt taxonomy, missing delivery semantics |
| 2 | R3L-J9 "wrong values" | scoring, not the product | the relaxed tier compares rows by position; the statement states no order | evaluation expectation, plus unordered exports |
| 3 | 7 strict misses in Run 3 | scoring, not the product | reference names such as `has_child` were never in the request | evaluation expectation |
| 4 | "Target: None (descriptive dataset)" | output contract | any text in the target counted as a declared target | deterministic contract defect |

## 1. Request-to-workflow routing

The decision path of the four lookup-path cases is the same:

| Stage | What happened | Correct? |
|---|---|---|
| Request | records meeting a condition, with two named columns | |
| Intent | read correctly: right table, filter and columns | yes |
| **Workflow decision** | **`lookup`** | **first incorrect stage** |
| Specification | none, so no grain key, output contract, version or revision | consequence |
| Dispatch | the controller carried out `lookup` as told | yes |
| SQL and execution | one approved statement; the rows equal the reference in all four | yes |
| Delivery | exportable, but reported as "no key column was declared", not counted as a dataset, and introduced as "for specification v1", which did not exist | mislabelled |

The baseline instructions said:

> lookup: the analyst asks a question whose answer is a query result (**rows**, a count, an aggregate, a ranking) … use specify **only for a dataset to be built for modelling**.

A request for records that does not mention modelling is therefore a lookup by the letter of the instructions. "I need one row per …" and "For each …" were specified anyway because they state a grain. "List the … whose …" sits on the boundary: Run 1 has the same form routed to `specify` (Q02-3 and the first turn of Q07-2).

| Candidate cause | Verdict |
|---|---|
| Ambiguous taxonomy, prompt instructions | **confirmed, primary**: the text above |
| Missing delivery-mode semantics, decision schema | **confirmed, contributing**: nothing in the decision says "dataset", so code could not notice the mismatch |
| Evaluation expectations | **contributing**: the requests do not say "dataset"; the scorer counts a lookup as a miss although the rows are right |
| Model classification error | not supported as the main cause: the choice follows the instructions |
| Controller dispatch | excluded |

What was lost was the governed form of the delivery (key, contract, version, revision), not the numbers.

## 2. R3L-J9

Specification, join path, cardinality, grain, aggregation and SQL are all correct. The statement is a left join from provider to account with `MAX` grouped by provider. Its 100 rows equal the reference rows. They were returned in hash order, while the reference ends with `ORDER BY 1` and the relaxed tier compares column vectors row by row.

The replay shows this is not particular to J9. Ten other join statements that scored correct live score wrong on replay for the same reason, and J9 itself scores correct once ordered. The tier's outcome depends on the database's plan at that moment.

There is no SQL semantic defect here to correct. There is a product weakness: the same approved statement can export differently ordered files and, above the row limit, different rows.

## 3. Strict misses in Run 3

| Cases | Discrepancy | Class |
|---|---|---|
| J1, J4, J7, J10 | flag column named for its content (for example `has_balance_record`) where the reference says `has_child` | column alias |
| J2, J5, J8 | count column named for its content (for example `ead_record_count`) where the reference says `child_count` | column alias |

All seven have the same column order, row order, types and values as the reference, with no missing or extra column. The names came from the authoring script and no request stated them, so no correction is justified.

## 4. A stated absence of a target

When a request has no target, the model writes that in words. The contract read any words as a declared target. It then told the SQL step to return "exactly one extra column holding the target" and allowed one unrequested column. This applied to **46 of the 48** specified statements replayed. No live delivery was wrong because of it, but the check against unrequested columns was off by one in nearly every dataset.

## 5. Other P5 misses, not corrected

| Case | First incorrect stage | Why it is left |
|---|---|---|
| Q03-1 | SQL: the flag is empty where its own specification says 0 | model error in the statement; a value-level check of free-text definitions is not reliable |
| Q03-2 | specification: wrong source table for "amount paid" | semantic choice of a plausible but different table, which no structural check can settle |
| R2L-S2 | specification: six unrequested columns | one instruction sentence added; whether it helps is for the live evaluation |

## 6. Where the time goes

E11, per request: direct A1 used 1 call, 2,246 prompt and 174 completion tokens, 21.1 s. Typed A3 used 1.875 calls, 5,065 prompt and 498 completion tokens, 57.5 s. Completion tokens rose 2.9 times and time 2.7 times, so the time follows the generated text more closely than the call count.

Run 3 by step (shared endpoint, so indicative only):

| Path | Decision | SQL | Total |
|---|---|---|---|
| Specified dataset (17) | 30.2 s, 407 completion tokens | 11.3 s, 145 | about 41 s |
| Lookup (3) | 8.8 s, 114 | 8.0 s, 103 | about 17 s |

Writing the specification is the main cost. Both paths make two calls.

## Evidence

`R2_F_RECEIPTS/trace_replay_eligible.json` (32 eligible cases) and `R2_F_RECEIPTS/contract_replay_specified.json` (48 specified statements).
