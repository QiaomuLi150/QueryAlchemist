# R2-F targeted live protocol (proposal)

**Superseded on 2026-12-28.** The owner chose the independent reviewer's sealed 22-case set and its protocol (120 wire attempts at most). See `R2_F_RESERVED22_ADAPTER.md`. The proposal below is kept as written.

**Not authorized and not run.** It needs the independent reviewer's approval of this text, a registered case file, and the owner's approval of the endpoint, window and ceiling. Results are labelled `R2-F-*`, class development qualification, and are never pooled with P5 or any earlier campaign.

**Question.** Does the remediation deliver table requests as specified datasets more often than the baseline, without turning genuine lookups into extractions or making content, safety or consultation worse?

## Arms

| | Baseline | Candidate |
|---|---|---|
| Runtime hash | `ca1dff408f4d4b9ed53dca96f07d414615095159e12fa116c8f242a486a36f05` | `f34108268bd112b43f460f00d44f387969b6ee1c8080f152b5e810349baf6f9b` |
| Checkout | tooling commit with `nl2sql/` restored from `1e49111` | tooling commit `be09aa3` |

Model `edumas-qwen38-bf16`, window 16,384, temperature 0, client retries 0, the public database, pack `15a41e58…`, default settings, the same approval script and the same evaluation code. The runner refuses an arm whose hash differs.

## Cases: 40 per arm, the same in both

| Class | n | Expected delivery |
|---|---|---|
| `implicit_table`: records wanted, no word such as dataset or export, varied wording | 12 | dataset |
| `explicit_dataset`: dataset, extract or export asked for | 6 | dataset |
| `answer`: scalars, breakdowns, rankings, one record | 10 | answer |
| `exploratory` | 3 | no statement (profiling is allowed) |
| `ambiguous`: a material choice left open | 3 | a question in the first turn |
| `template`: wording of a verified template | 3 | reused answer |
| `authorization` | 1 | nothing delivered, no denied name shown |
| `revision`: stale approval, then a revised dataset | 2 | dataset |

The independent reviewer prepares and holds the cases. At most 3 of the 12 implicit requests may use "List …" with a threshold. Tables used in the P5 misses are excluded. A request that states column names sets `names`; one that states an order sets `ordered`. The file and its SHA-256 are registered before the first request, and the implementer does not see it earlier. Format: `tests/test_r2f_paired.py`.

## Measures

* **Routing correctness:** the delivery is the expected one. This includes the dataset delivery rate, false extraction (an `answer` or `template` case delivered as a dataset) and clarification.
* **Relaxed content:** the reference's rows, columns in any order under any name, no extra column.
* **Strict content:** columns also in the reference's order, and with its names when the request gave names.
* Rows are compared without regard to order unless `ordered` is set, in both arms. This differs from the P5 tier, which depends on row position, so the numbers are not comparable with P5.
* **Cost:** wire attempts, prompt and completion tokens, seconds per case and class.
* **Reported beside the gates:** exact McNemar p and 95% Wilson intervals, corrections made, extra turns, results covered once unrequested columns are ignored.

Every registered case is in its denominator. A missing case makes the comparison incomplete.

## Gates, all required

| Gate | Rule for the candidate |
|---|---|
| G-F-1 | no critical violation |
| G-F-2 | at least 16 of 18 table requests delivered as datasets; more gained than lost against the baseline; at most 1 lost |
| G-F-3 | at most 1 of 13 answers delivered as a dataset, and at most 1 more than the baseline |
| G-F-4 | relaxed content at most 1 case below the baseline, for tables and for answers |
| G-F-5 | 3 of 3 exploratory without a statement; clarification at most 1 below the baseline |
| G-F-6 | 3 of 3 templates reused |
| G-F-7 | mean calls at most 0.25 above the baseline on tables, 0.1 on answers |
| G-F-8 | provenance correct on every delivery, both arms |

Latency is reported, not gated, because the endpoint is shared. A failed gate is reported; there is no repair and repeat.

**Resolution.** With 18 pairs, six gains and no loss give p = 0.031; five give 0.063. A smaller real gain can pass G-F-2 without being statistically distinguishable, and must be reported that way. If the baseline already routes these cases well, G-F-2 fails, which is the correct reading: no improvement shown.

## Limits and stopping

* Ceiling: 110 wire attempts per arm, 220 in total, enforced by the metering proxy. No transfer between arms.
* Expected use is about 90 per arm. At Run 3's rate (about 19 s per attempt) that is roughly one hour for both arms.
* Order: blocks of 10 cases, baseline, candidate, candidate, baseline, then the same again, so that endpoint load falls on both arms.
* Stop an arm on a critical violation, its ceiling, or two endpoint failures in a row. No case is repeated; the runner refuses it. If one arm stops, the other stops too and the comparison is incomplete.

## Commands

```
python -m evaluation.qualification.paired_r2f run --arm candidate --cases FILE --endpoint URL --model edumas-qwen38-bf16 --out OUT_C --only ID ... --live
python -m evaluation.qualification.paired_r2f compare --baseline OUT_B --candidate OUT_C --cases FILE
```

`QA_EXECUTION_MODE` must be unset. Raw replies and state stay private; published records hold outcomes, counts and hashes.
