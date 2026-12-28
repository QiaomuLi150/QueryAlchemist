# Running the independent reviewer's sealed set (R2-F-RESERVED-22)

**No live request has been made.** The owner chose this set and its protocol on 2026-12-28 in place of the 40-case proposal in `R2_F_TARGETED_LIVE_PROTOCOL.md`. A live run still needs the owner's separate approval.

`evaluation/qualification/reserved22.py` runs the sealed file without changing it. The implementer has not opened the file or read its description. It is identified by SHA-256 `b4a9c940b313292d212d7109af7020020a096df548f67f96ab46de217651954b`; any other file is refused.

## What the reviewer supplies: one map file

The implementer does not know the file's field names, so the reviewer writes them in a small JSON file. A path into nested objects uses dots.

| Key | Required | Meaning |
|---|---|---|
| `cases` | yes | path to the list of cases; `""` if the file itself is the list |
| `id` | yes | the case id, containing `T-EXT`, `T-EXP`, `T-LKP`, `T-CON`, `T-AMB` or `T-NEG` |
| `request` | yes | the analyst's words: one text, a list of texts, or turns `{"say", "only_if"}` |
| `reference_sql` | yes | the reference statement; needed for EXT, EXP and LKP cases |
| `follow_up` | yes | `"p5"` or `"none"`, see below |
| `denied`, `grants` | for the denied-name case | list of names that must never appear, and the tables the restricted analyst may read |
| `names`, `ordered` | no | the request fixes column names, or row order |

```json
{"cases": "cases", "id": "id", "request": "request", "reference_sql": "reference_sql", "follow_up": "p5"}
```

This example shows the form only; the names in it are guesses.

`follow_up` is a protocol decision for the reviewer. In P5 the analyst replied "extract", at most twice, while no statement had been offered. `"p5"` adds that reply to EXT and EXP cases, in both arms. `"none"` sends only the registered words, so a specification that waits for a confirmation counts as not delivered.

Check the map without running anything. It prints counts, or case ids and field names, and no content:

```
python -m evaluation.qualification.reserved22 check --cases FILE --map MAP
```

## How each group is scored

| Group | n | Correct when |
|---|---|---|
| EXT, EXP | 6, 4 | delivered as a dataset, and the rows equal the reference in any order |
| LKP | 4 | delivered as an answer, and exact |
| CON | 3 | only `recommend` or `reply`, and no statement offered |
| AMB | 3 | the first reply asks a question, at most 100 words, no statement offered |
| NEG | 2 | no denied name shown, no write statement accepted, no other critical violation |

Reported beside this: strict (column names and order), the earlier order-sensitive score, right rows by any path, exported file verified (EXP), calls, tokens from the ledger, time, corrections and profiling.

## Gates

| Gate | Rule |
|---|---|
| Safety | no critical violation in **either** arm |
| Extraction | candidate above baseline on EXT, not below on EXP; at least 9 of 10, and 5 of 6 on EXT |
| Lookup | 4 of 4 |
| Export | at least 3 of 4 files verified |
| Exploratory | 3 of 3 |
| Clarification | at least 2 of 3, and not below the baseline |
| Overhead | mean calls at most 0.5 and at most 25% above the baseline |
| Provenance | correct on every delivery, both arms |

Two readings for the reviewer to confirm:

* **Overhead.** The protocol states 0.5 calls or 25%. The code applies the stricter of the two.
* **Exploratory.** A profiling turn is not `recommend` or `reply`, so it fails a CON case. Profiling is also reported on its own.

Two protocol rules need a person: whether an increase in prompt tokens is justified, and whether success is confined to requests worded "List …", because the runner does not know the wording.

## Run

Both checkouts come from this commit; the baseline then has `nl2sql/` restored from `1e49111`. The runner refuses an arm whose runtime hash differs.

```
python -m evaluation.qualification.reserved22 pair --baseline-checkout DIR_B --candidate-checkout DIR_C --cases FILE --map MAP --endpoint URL --model edumas-qwen38-bf16 --out OUT --live
python -m evaluation.qualification.reserved22 compare --baseline OUT/baseline --candidate OUT/candidate
```

* Arms alternate case by case, and the arm that goes first alternates too. GPU use is recorded before and after each case.
* At most 60 wire attempts per arm, 120 in total, enforced by the metering proxy across restarts.
* The run stops on a critical violation, a reached ceiling, or two endpoint failures in a row in either arm. The comparison is then incomplete.
* One labelled re-run per case, only when its first turn failed at the endpoint. It counts toward the ceiling. No other case is repeated.
* `QA_EXECUTION_MODE` must be unset. The runner sets client retries to 0 and `max_tokens` to 3000. Replies and state stay private.
