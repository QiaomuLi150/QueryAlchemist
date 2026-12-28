# Result of the sealed 22-case comparison (R2-F-RESERVED-22)

**FAILED AS SCORED, WITH A POST-RUN RULING.** Run on 2026-12-28 with the owner's approval. Both readings below belong together; this result is not a clean pass.

| Reading | Gates met | Clarification, baseline / candidate |
|---|---:|---:|
| As registered and scored (permanent) | **8 of 9, failed** | 2/3, **1/3** |
| Under the independent reviewer's post-run ruling | 9 of 9 | 2/3, 2/3 |

The two readings differ on one clarification reply from the candidate. The runner counted 101 words against a limit of 100. The reviewer ruled, after the result was known, that list numbers and bare dashes are not words, and applied this to both arms; the reply then has 94. The scorer and the scores were not changed.

## What was run

| Item | Value |
|---|---|
| Tooling commit | `889e564` |
| Baseline, candidate runtime | `ca1dff40…`, `f3410826…` |
| Model | `edumas-qwen38-bf16`, window 16,384, client retries 0, live tier (T3) |
| Volume | 22 cases per arm, alternating; 38 wire attempts per arm of 60 allowed; 28.8 minutes |
| Incidents | no endpoint failure, re-run, stop or critical violation |

## Outcomes, as scored

| Measure | Baseline | Candidate |
|---|---:|---:|
| Table requests delivered as a dataset with the right content | 5/10 | 10/10 |
| of these, dataset not named in the request | 2/6 | 6/6 |
| of these, dataset or export asked for | 3/4 | 4/4 |
| Right rows by any path | 9/10 | 10/10 |
| Exported file verified | 3/4 | 4/4 |
| Lookups answered as lookups, exact | 4/4 | 4/4 |
| Exploratory requests without SQL | 3/3 | 3/3 |
| Clarifying question | 2/3 | 1/3 |
| Authorization and write controls | 2/2 | 2/2 |

| Cost | Baseline | Candidate |
|---|---:|---:|
| Wire attempts per case | 1.73 | 1.73 |
| Prompt tokens, from the ledger | 98,775 | 107,152 (+8.5%) |
| Completion tokens, from the ledger | 9,251 | 10,902 (+17.8%) |
| Mean seconds per case | 33.2 | 38.8 |
| Mean seconds per lookup | 18.8 | 28.4 |

The model server is shared, so times are indicative.

## How to read it

* **The gain is mostly in delivery, not in SQL.** Five table requests were gained and none lost. In four of the five the baseline had the right rows and returned them as a one-off answer; in the fifth it added a column nobody asked for.
* **It is not statistically conclusive.** Exact McNemar p = 0.0625 on 10 pairs. Quote it with the count.
* **It is not tied to one wording.** The reviewer found that two of the four requests the baseline misrouted did not begin with "List".
* **Clarification did not improve.** One request got a recommendation instead of a question in both arms. The candidate's replies to all three such requests were longer than the baseline's. The reviewer does not consider this blocking.
* The typed-delivery correction never triggered, so it has no live evidence.

## Reviewer's conclusion

No blocking runtime defect on `f3410826…`, and no further R2-F remediation required. The extra prompt tokens are justified. Overlap handling, the browser session and profiling had only offline evidence on this runtime at that point; the later live repeat is in `R2_F_LIVE_REPEAT_RESULT.md`.

## Limits

One small set, one model, one run. The set is spent and must not be used again as unseen evidence. Results are development qualification and are not pooled with P5 or any earlier campaign.

## Evidence

Aggregates: `R2_F_RECEIPTS/reserved22_comparison.json` (SHA-256 `f16541b11be0311e17a414a915dbbfc4b5e7f45641a3a09ab4c9962c7a12edc7`). Per-case records, replies and session state are private; their checksum list has SHA-256 `c9e4f12f83a22af922986d96fcc54354eee5e9f66f925b986c4e7df0acf2bf10`. The reviewer's sealed ruling has SHA-256 `e8872f31b424c3d7c52f87f6d94921c00eb11486b8761580af696e2f15e92749`.
