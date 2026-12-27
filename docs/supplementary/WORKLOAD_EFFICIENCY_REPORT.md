# Workload efficiency report (E14): verified reuse at workload level

**Status: RESULTS RECORDED (§8).** §6 and §7 are the harness's deterministic replay and a labelled projection; §8 holds the independent evaluator's offline and live results. **No natural-recurrence claim is made anywhere.** Campaign, budget and limits: [SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION](SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md) §7.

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

Inputs: the replayed recall (1.0, by construction), the recorded confirmation-campaign costs (hit: 1 call, 11.5 s midpoint; miss: 2 calls, seconds not recorded, so the seconds line of a miss is not given), and the replayed matcher latency. With calls only, the expected model calls per request fall linearly from 2.0 at 0 percent eligible to 1.0 at 100 percent: saving = eligible share × recall × 1 call per request; the matcher adds no model call, but it does add processing time on every lookup (§8.5). **That is a statement about the eligible share, not about production.** Seconds and tokens stay empty until the evaluator's live per-hit and per-miss measurements are merged.

## 8. Results

Model: Qwen3.8-27B BF16, temperature 0, transport retries 0; 22 of 35 budgeted live requests, all returned (59,733 prompt and 3,330 completion tokens).

### 8.1 Offline, all 66 shipped templates (class D, against the live PostgreSQL catalogue)

| check | result | note |
| --- | ---: | --- |
| exact request returns its template | **66/66** | match mean **0.57 ms**, maximum 3.2 ms; no model call |
| changed schema digest refused | **66/66** | a data type changed on a keyed column |
| changed documentation digest refused | **66/66** | a table's introduction text changed |
| revoked column refused | **66/66** | one required or key column denied to the principal |
| categorical value outside the stored set refused | **7/7** | every template with a single string slot |

(Run against the raw JSON metadata instead of the live catalogue, the schema check refused **66 of 66** templates and accepted none (0 of 66 exact matches): the digest binds live `information_schema` types, so it fails closed. Reported as a configuration pitfall, not a defect.)

### 8.2 Ten independent recurring-request controls (offline gate, then live)

| control | expected | gate | live (A4) outcome | A4 correct against the oracle |
| --- | --- | --- | --- | :-: |
| exact recurrence | exact (L1) | **L1 hit** | published | **yes** |
| numeric parameter changed | parameterised (L2) | **L2 hit** | published | **yes** |
| categorical parameter changed | L2 | **L2 hit** | published | **yes** |
| fresh session | L1 | **L1 hit** | published | **yes** |
| paraphrase | miss | miss | published (cold path) | n/a |
| semantic near miss | miss | miss | published (cold path) | n/a |
| repeated literal constraint | miss | miss | clarification | n/a |
| value outside the slot's domain | miss | miss | published (cold path) | n/a |
| revoked column | miss | miss (`col_revoked`) | completed without a dataset | n/a |
| stale digest (see the note below) | miss | miss | published (cold path) | n/a |

The tenth control carries different labels in the evaluator's two reports. Its offline gate table lists a changed **schema** digest (`schema_changed`: a column's data type altered); its live table lists a changed **documentation** digest (a table's introduction text altered). These are different mutations, both fail closed, and both are covered for all 66 templates offline (§8.1: 66/66 each). The aggregates do not say which mutation the live control applied, so no claim is made about it, and the gate result does not depend on the label.

Gate decisions **10/10 as expected: 0 false hits, 0 missed eligible hits.** Live: **0 of 6 ineligible requests reused** (false reuse 0). One recurring case was replaced before any model output because its template was not parameterised (disclosed).

### 8.3 Live cost per hit: A4 against A3 on the 4 eligible hits (2 exact, 2 parameterised)

| per case | A3 (reuse off) | A4 (published) | change | 95% interval |
| --- | ---: | ---: | ---: | --- |
| model calls | 2.00 | **1.00** | **−50.0%** | [−1.0, −1.0] |
| prompt tokens | 5,619 | **3,253** | **−42.1%** | [−3,148, −1,584] |
| completion tokens | 259 | **174** | −32.8% | |
| wall time | 31.11 s | **20.97 s** | **−32.6%** (−10.14 s) | [−12.94, −7.34] s |
| correct against the database oracle (strict) | 1 of 4 (3 of 4 computational) | **4 of 4** | p = 0.25 | |

Four cases on a shared host: descriptive, and the saving is the model call, as the scripted replay (§6) predicted: the new approval, read-only execution and verification a hit still performs cost about the same as the cold path's. A hit returns the verified template's statement, so its correctness is the template's by construction; the cold path's one wrong statement is a model error. The savings agree in direction with the earlier campaign (calls −50%, prompt tokens −37%); **not pooled**. On a cold miss A3 and A4 take the same code path apart from the matcher lookup, which makes no model call and took at most 3.2 ms (mean 0.57 ms).

### 8.4 Projection anchored to the live costs (an analytical projection, **not** a measurement and **not** natural recurrence)

Inputs, all from this run: hit 1.00 call, 3,253 prompt tokens, 20.97 s; cold 2.00 calls, 5,619 prompt tokens, 31.11 s (the same four cases, so matched). Per 100 requests:

| eligible share | calls (saved) | prompt tokens (saved) | wall seconds (saved) |
| ---: | --- | --- | --- |
| 0% | 200 to 200 (0.0%) | 561,875 to 561,875 (0.0%) | 3,111 to 3,111 (0.0%) |
| 10% | 200 to 190 (5.0%) | 561,875 to 538,218 (4.2%) | 3,111 to 3,010 (3.3%) |
| 25% | 200 to 175 (12.5%) | 561,875 to 502,731 (10.5%) | 3,111 to 2,858 (8.1%) |
| 50% | 200 to 150 (25.0%) | 561,875 to 443,588 (21.1%) | 3,111 to 2,604 (16.3%) |
| 75% | 200 to 125 (37.5%) | 561,875 to 384,444 (31.6%) | 3,111 to 2,351 (24.4%) |
| 100% | 200 to 100 (50.0%) | 561,875 to 325,300 (42.1%) | 3,111 to 2,097 (32.6%) |

The table leaves out the matcher's own time (about 0.06 s per 100 requests at the mean match time, 0.3 s at the maximum), which would make the 0% row a slight net cost. The saving is linear in the eligible share by construction. The cold cost of 2.0 calls is that of the four hit-eligible cases; extraction requests cost 1.9 calls cold (E11), so the figure is a fair but not exact cold cost for other categories.

### 8.5 Reading against §5

Reuse is **not free**: a hit still takes a new approval, a read-only execution and verification, and the matcher runs on **every** lookup, hit or miss. Savings in model calls and tokens must be read apart from savings in processing time.

- **Model calls and tokens.** The matcher makes no model call and uses no token, so the break-even eligible share is **0**: every eligible request that hits saves a call and tokens (live, 4 hits: 1 call and 2,366 prompt tokens each).
- **Processing time.** Every request pays the matcher's time and only eligible requests save time, so reuse saves time when `p × (t_cold − t_hit) > t_match`, that is, above the eligible share **`p_break_even = t_match / (t_cold − t_hit)`** (assuming every eligible request hits). With the live saving of 10.14 s per hit (31.11 s cold against 20.97 s; 95% interval lower bound 7.34 s):

| matcher time per lookup | share at a 10.14 s saving | share at the interval's lower bound, 7.34 s |
| --- | ---: | ---: |
| mean, 66 templates (0.568 ms) | 0.0056% | 0.0077% |
| maximum, 66 templates (3.193 ms) | 0.0315% | 0.0435% |
| 75 ms: **an extrapolation** to 10,000 templates (linear in the number of templates; not measured) | 0.74% | 1.0% |

In the scripted replay (§6) a hit's non-model path took 7 ms longer than a cold one (0.124 s against 0.117 s); that difference is already inside the measured live hit time, but charged to every request as well it would give 0.069% at a 10.14 s saving. The break-even is therefore **nonzero but negligible** on processing time at this catalogue's size, and it grows linearly with the number of templates.

What is still unknown is how often an analyst's wording equals a verified one: with literal matching, paraphrases are misses by design (the controls confirm 0 false reuse and 0 paraphrase hits). The saving per hit is large compared with the model's own variation in these four cases, but four is few. The controlled mixtures and the 10,000-template figure are analytical projections, not measurements.
