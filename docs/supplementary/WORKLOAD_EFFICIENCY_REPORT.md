# Workload efficiency report (E14): verified reuse at workload level

**Status: DRAFT, live results PENDING.** Deterministic replay is recorded; the live ten-case workload and any natural-recurrence claim are the independent evaluator's and are not made here.

## 1. Question

The register measures verified reuse per hit (calls fell 50 percent on four hits of a 7249200 campaign; the confirmation campaign reused all five restored families with one call each) and says: *"a natural-workload hit rate is unknown"* (ADR-15). This study asks the workload-level question: **as the share of requests a verified template could serve varies, what does reuse save, what does it cost, and what must be true for it to be safe?** It does not claim how often analysts recur.

## 2. Evidence kinds, kept apart

| kind | what it is | who supplies it |
| --- | --- | --- |
| **measured live** | calls, tokens and seconds per hit and per miss, and the matched A3-to-A4 difference on hit cases, on the evaluator's model and workload | the independent evaluator's ten recurring cases (`merge_live`) |
| **measured by replay** | deterministic and offline: whether the runtime's matcher accepts or refuses each request of a controlled workload; match latency; whether a reused statement's result equals the construction oracle's; the approval, execution and verification path with a scripted model | this harness |
| **analytical projection** | expected cost per request as a function of the eligible share, built from the replayed hit rate and per-hit and per-miss costs | this harness, labelled "not a measurement" |

A recorded per-hit cost from an earlier campaign enters a projection **only if** pack digest, model identity and defaults digest equal the current run's. The confirmation campaign's recorded figures (one call and 8.9 to 14.0 s per restored-template hit; two calls for the live near miss) satisfy that test for the published build but carry **no token counts**; the projection therefore uses calls and seconds only and says so. A controlled mixture is a **sensitivity axis**, not an estimate of production recurrence.

## 3. Workload design

Pools (66 shipped templates; outcome by construction, from the construction code's own parameter-variant generator): exact · whitespace-only variants · numeric, categorical and date variants · out-of-range values the policy accepts · paraphrases · near misses (a word swapped for its opposite) · repeated literals · values outside the slot's domain · unstored categories · novel requests. Mixtures: **0, 10, 25, 50, 75, 100 percent** eligible, seeded. Environment controls: changed authorisation, schema digest, documentation digest (each must refuse) and a fresh session (must still match). The repository is not expanded and the literal-matching policy is not modified.

## 4. Primary comparisons

| # | outcome |
| --- | --- |
| W1 | false reuse on ineligible requests (must stay 0), match precision, recall on eligible |
| W2 | per-hit and per-miss cost, live (calls, tokens, seconds), and the matched A3 to A4 difference |
| W3 | the projected saving as a function of the eligible share, with its inputs and compatibility check |
| W4 | the cost of the matcher itself and of the approval, execution and verification a hit still goes through |

## 5. How a result would be read

Reuse is **not free of cost**: a hit still takes a new approval, a read-only execution and verification, and the matcher runs on every lookup. The report states the break-even in terms of the eligible share, the matcher's latency and the per-hit saving, and says that nothing is known about the natural share. If the live saving per hit is small compared with the model's own variation, the report says so; if reuse saves a call but not seconds, it says that.

## 6. Deterministic observations already available (class D; exposed material and constructed requests; `reuse-replay`)

720 requests over 12 kinds (Dataset A questions and development scenario messages as novel controls). Run record: [development_runs](development_runs/README.md).

| kind | n | accepted | as constructed |
| --- | ---: | ---: | --- |
| exact wording | 66 | 66 (L1) | hit |
| whitespace only | 66 | 66 (L1) | hit (matching normalises it) |
| numeric / categorical / date variants | 18 / 21 / 18 | 57 (L2) | hit |
| out of range (type-valid) | 12 | 12 (L2) | hit: the policy's domain is type, sign and a magnitude ceiling, not the data's range |
| paraphrase | 132 | 0 | miss |
| near miss | 49 | 0 | miss |
| repeated literal | 39 | 0 | miss |
| value outside the slot's domain | 12 | 0 | miss |
| unstored category | 7 | 0 | miss |
| novel | 280 | 0 | miss |

**False reuse 0 of 519 ineligible requests; recall 201 of 201 eligible; no wrong entry, no level mismatch.** This is a property of the literal-matching policy on requests constructed to test it, **not** evidence about natural requests: a paraphrase is a miss by design, so the real question (how often does an analyst's wording equal a verified one?) is unanswered here. Match latency: P50 0.49 ms, P95 1.8 ms over 66 templates (linear in the number of templates; at 10,000 the same code would take about 75 ms, an extrapolation).

Environment controls, 20 exact requests: changed authorisation 20 of 20 refused; changed schema digest 20 of 20; changed documentation digest 20 of 20; fresh session 20 of 20 still matched. Conditional correctness: of 120 matched requests examined, 68 could be checked against the construction oracle (the oracle's parser claims the rest) and **68 of 68 results equalled the oracle's**.

Mixtures of 400 requests at 0, 10, 25, 50, 75 and 100 percent eligible: 0, 40, 100, 200, 300 and 400 hits respectively, false reuse 0 throughout, match P50 0.49 to 0.54 ms.

**The hit path through the real controller with a scripted model** (median of 5 runs, order alternated; model calls are scripted, so seconds exclude inference): the reuse hit makes **1 model call** against **2** for the cold path on the same request, publishes the same statement, and takes about the same non-model time (0.124 s against 0.117 s): the new approval, read-only execution and verification a hit still performs cost roughly what the cold path's cost, so the saving is the model call, not the approval.

## 7. Projection (illustrative; analytical, not a measurement)

Inputs: the replayed recall (1.0, by construction), the recorded confirmation-campaign costs (hit: 1 call, 11.5 s midpoint; miss: 2 calls, seconds not recorded, so the seconds line of a miss is not given), and the replayed matcher latency. With calls only, the expected model calls per request fall linearly from 2.0 at 0 percent eligible to 1.0 at 100 percent: saving = eligible share × recall × 1 call per request, minus nothing measurable for the matcher. **That is a statement about the eligible share, not about production.** Seconds and tokens stay empty until the evaluator's live per-hit and per-miss measurements are merged.

## 8. Results (PENDING)

Live cost per hit and per miss and the matched A3-to-A4 difference on the ten recurring cases; the recorded-cost compatibility check; the projection table with the evaluator's measured inputs; the oracle-coverage limitation stated beside any correctness claim.
