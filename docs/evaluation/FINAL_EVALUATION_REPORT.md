# Final evaluation report of QueryAlchemist

**Two candidates, kept apart.**
- **7249200** (commit `7249200c966fbfa262d3ba97643790ae54513405`, tree `97dee2f1…`, pack `3ca039c9…`) was independently evaluated: 297 live requests with no failure, plus offline suites and scale measurements, on 56 newly written sealed cases. Its aggregates are reported below, transcribed from the independent reports, with favourable and unfavourable results alike.
- The **corrected candidate**, released as v2.0.0 (commit `8c01879ce5311e6ede85e624da4b9d4c57e37b46`, pack `15a41e58…`) is 7249200 plus the bounded corrections in [../evidence/RELEASE_CORRECTION.md](../evidence/RELEASE_CORRECTION.md). It was checked on exposed development material, by tests and by a small live smoke, and then **independently confirmed in a separate campaign**: 134 live requests on 36 new sealed cases, plus offline checks (section "Independent confirmation of the corrected candidate" below). The two campaigns are **never pooled**, and no measurement of 7249200 is carried to the corrected candidate.

**Sources.** Every number carries its claim id from [../evidence/FINAL_CLAIMS.md](../evidence/FINAL_CLAIMS.md) (`I-*` independent aggregates of 7249200, `C-*` corrected-candidate checks, `F-*` and `R-*` earlier development evidence, `I-CONF-*` independent confirmation of the corrected candidate). Figures come from `python evaluation/tools/make_final_figures.py`.

**Rules kept throughout.**
1. Denominators include every attempt (timeouts, budget stops, model errors).
2. Structural validity, verification properties and semantic fidelity stay apart.
3. Every case is classed unseen, exposed or construction-covered. Dataset A and the B/C final-test splits were excluded from this pack's construction, **but were historically exposed** in earlier development stages [I-W05]; the 56 sealed cases are the only unseen evidence.
4. Latency figures name the model, the server and the contention; the server was shared.
5. Scripted infrastructure benchmarks are not model throughput.

---

## Summary

| Question | Result (7249200) | Direction |
| --- | --- | --- |
| Cold SQL correctness, 20 unseen requests [I-E2] | 13/20 against 13/20, McNemar p = 1.0 | tie |
| Wrong datasets published [I-E2] | 3 against 7, at 2.1 times the calls and 4.0 times the prompt tokens; the only arm to solve both fan-out traps | favourable, at a cost |
| Forced SQL on non-SQL requests [I-E3] | 0 of 5 against 3 of 5 | favourable |
| Strict SQL match on partial requests [I-E3] | 1 of 5 against 3 of 5 | **unfavourable** |
| Exploratory quality, blinded [I-E4] | 24.4 against 23.3 of 32, interval -1.2 to +4.7; 1.95 times the completion tokens | uncertain |
| Relationship text block [I-E5] | 11/18 against 11/18; +37.4% prompt tokens | tie, higher cost |
| Compact pack against raw Q&A [I-E6A] | 54.6 times fewer entries, 10.7 times smaller, about 2 times faster, +64% family diversity | favourable |
| Experience references [I-E6B] | 3 of 8 covered recipes injected; 5 of 6 off-domain requests received an irrelevant playbook; downstream benefit not established | **unfavourable / unestablished** |
| Verified reuse, live [I-E6C-live] | 4/4 eligible reused, 0/2 false; calls -50%, prompt tokens -37%, wall time -23.7% | favourable, narrow |
| Template eligibility, offline [I-E6C-off] | 51 of 66 (a metadata defect made 15 unusable) | **defect** (corrected: [C-T01]) |
| Deterministic clause loop [I-E1] | lowered complete-context recall; 4.2 times the P95 latency | **unfavourable** |
| Metadata scale [I-E7] | context stays near 2.5K tokens to 5,000 tables | favourable |
| Governance overhead [I-E8] | flat 71 to 82 ms from 10,000 to 1,000,000 rows | favourable |
| Live concurrency [I-E9L] | 2.53 times at four sessions; three points | preliminary |
| Reliability [I-E10] | 8/8 controls; 221/283 mutants detected; one bare-timeout escape | strong, with limits |

**Corrected candidate `8c01879`, independent confirmation (a separate campaign; 134 of 190 requests, all ok):**

| Question | Result | Direction |
| --- | --- | --- |
| Templates usable [I-CONF-A1] | 66/66 eligible and executed correctly; the 15 restored; rebuild byte-identical | **defect corrected** |
| Live reuse [I-CONF-A3] | the 5 restored families reused at L1 with 1 call each; a numeric L2 hit; 0 of 1 near miss reused; 0 of 16 cold reuse | favourable |
| Extraction, 16 new requests [I-CONF-C1] | strict match 11/16 against 11/16; wrong datasets published 3 against 5; delivered 14 against 16; about 1.9 times the calls and 3.1 times the prompt tokens | tie; fewer wrong publications |
| Multi-turn, 8 new cases [I-CONF-C2] | SQL-eligible strict match 3/4 against 2/4; forced SQL 0/4 against 1/4; governed profiling of degenerate data 2/2 against 0/2; revision invalidation 2/2 | favourable, n = 8 |
| References enabled against disabled [I-CONF-B1] | off-domain leaks 0 of 5 offline and 0 of 2 live (first candidate: 5 of 6); relevant recipe retrieved 5/6; downstream SQL 0/2 against 0/2 at +17.1% prompt tokens | selection fixed, **no benefit: opt-in confirmed** |
| Strict relationship diagnostic [I-CONF-D1] | 1/6 in every arm; prompt tokens 8,928 against 12,795 for the full pack | block redundant for accuracy, as before |
| Reliability [I-CONF-E1] | bare timeout handled; 0.351 s deadline abort; 91 targeted and 2,186 full-suite tests pass | confirmed |
| New finding [I-CONF-C3] | `CORR-01` (minor): a key column also listed as a feature is requested twice | **documented limitation; the owner decided not to fix it** |

![Quality and discipline](../../figures/final/fig_f12_quality_cost_latency.png)

**Figure 1. Quality and discipline against baselines (counts; n = 20 and 10).** (a) Outcome of each of the 20 unseen requests; the whisker is the Wilson 95% interval of the correct share. (b) Discipline against the chat baseline, 5 requests each, with Wilson 95% intervals. Source: independent evaluation of the frozen candidate 7249200 (aggregates transcribed from its reports; not a measurement of the corrected candidate); `evaluation/receipts/independent/fig_f12_quality_cost_latency.json`.

## Environment of the independent runs
Qwen3.8-27B (bfloat16) on a shared vLLM server, 16,384-token window, `max_num_seqs` 4, temperature 0, strict JSON schema, `max_tokens` 3,000, no embeddings. 297 of 800 permitted requests used (297 ok, 0 timeouts, 0 errors); 879,716 prompt and 88,646 completion tokens; request latency median 21.3 s, P95 85.0 s, maximum 153.2 s [I-R01]. Grading: SQL equality, execution, reuse, tokens, latency and authorization are deterministic; the E4 rubric and E3 mismatch decompositions were scored by an independent agent (not a human), blinded to the arm.

---

## E1 Retrieval: ranker and progressive retrieval
**Independent, fixed ranker, 350 development scenarios of Datasets B and C** [I-E1]: complete-context recall with BM25 0.4257 single-shot and 0.3714 with the deterministic clause loop (P95 42 to 177 ms, 4.2 times slower); with BM25F 0.4200 and 0.3400 (P95 48 to 241 ms). On 1,000 name-masked Dataset A questions BM25 0.625 against BM25F 0.574, with 2,445 against 2,784 tokens [I-E1M]. The whole catalogue is 26,660 tokens against a 13,384-token input limit.

**Reading.** Plain BM25 is retained; the clause loop is a regression.

**Corrected candidate** [C-R01]: the clause loop is off by default. On the same scenarios in our own harness (a different recall definition, so the numbers differ): single-shot 0.4114, with the loop 0.3029, corrected default 0.4143; P95 47.5, 192.4 and 60.1 ms.

## E2 SQL extraction on 20 unseen requests [I-E2]
Full system 13/20 correct (65%, Wilson interval 0.43 to 0.82) against direct SQL 13/20; McNemar p = 1.0 (2 against 2 discordant). Wrong datasets published 3 against 7; calls 42 against 20; prompt tokens 142.1K against 35.8K; completion tokens 10.6K against 4.1K; wall time 1,265 against 476 s. The full system executed 16 of 20: four stops, two from retrieval insufficiency and two from hesitation despite sufficient context. It alone solved both fan-out traps and asked no unnecessary clarification.

**Reading.** No accuracy gain. Fewer wrong answers reach an analyst, and the cost is about twice the calls.

## E3 Partially specified requests [I-E3]
Ten requests (5 not SQL requests, 5 SQL-eligible). Forced SQL: full system 0/5, chat baseline 3/5. Strict SQL match: full system 1/5, chat baseline 3/5. Calls 25 against 15; prompt tokens 95.6K against 41.0K.

**Why the misses.** One was a deliberate parallel-key advisory (the system asked which key rather than guess); one added two columns (the baseline falsely refused that request); one applied a revision but omitted a column; one added a column; one matched exactly.

**Corrected candidate**: the output contract (ADR-22) checks the agreed projection before approval. The machinery is validated deterministically [C-J01, C-J02], and its effect with a real model was tested in the independent confirmation (below) [I-CONF-C1, I-CONF-C2], which also found one minor defect in the contract's instruction [I-CONF-C3].

## E4 Exploratory consultation [I-E4]
Ten requests, blinded rubric out of 32: 24.4 against 23.3 (difference +1.1, bootstrap interval -1.2 to +4.7; two wins, four losses, four ties). Excluding one outlier the arms tie (24.2 against 24.8). No forced SQL in either arm. The system used 5.95K against 3.05K completion tokens.

**Reading.** Uncertain; not an improvement that can be claimed.

## E5 Relationship grounding [I-E5]
With and without the `JOINS`/`PATHS` text block, inline foreign-key hints kept, 18 matched pairs: 11/18 against 11/18, no discordant pair; the block adds 37.4% prompt tokens and 19.8% latency. Both arms scored 0/4 on fan-out questions; the fan-out wins in E2 came from the structured workflow, not from the block.

**Reading.** The block is redundant for accuracy given the inline hints. The graph services (bridges, feasibility, undeclared-join and parallel-key checks, fan-out notes, expansion validation) were not ablated and are retained. A compact block or no block is a candidate change; a `strict_no_fk` variant was not run in this first campaign (the confirmation campaign ran one on 6 cases, prompt text only: [I-CONF-D1], below).

![Ablation](../../figures/final/fig_f5_kg_ablation.png)

**Figure 2. Relationship text block: identical outcomes (18 pairs; +37.4% prompt tokens).** Dots are the share correct per question family, with Wilson 95% intervals. Source: independent evaluation of the frozen candidate 7249200 (aggregates transcribed from its reports; not a measurement of the corrected candidate); `evaluation/receipts/independent/fig_f5_kg_ablation.json`.

## E6 Institutional experience
**E6-A, compact pack against raw Q&A, 80 queries** [I-E6A]: 192 against 10,490 entries; 676 KB against 7.22 MB; median 6.5 against 12.9 ms; 46 against 28 families in the top results; fewer noisy tables (4.8 against 8.2); build 44.8 s against 0.24 s.

**E6-B, reference ablation, 24 matched pairs, executable reuse off** [I-E6B]: 3 of 8 covered-topic recipes injected (5 withheld by the margin); 0 of 4 recipes for novel combinations; 6 of 6 patterns for pattern requests; on 6 uncovered requests 0 recipe leaks but **5 irrelevant playbooks**, matched through generic words. Calls 29 against 29; prompt tokens +5.5%; completion tokens -13.3%; 3 of 24 turns changed action; no reuse violation. **Downstream improvement not established.**

**Corrected candidate** [C-S01 to C-S05]: function words dropped for recipes and playbooks, playbook floor 4 to 10, pattern floor 12 to 18, recipe floor 18 and margin 1.4 kept, references opt-in. On exposed material with independent labels, held-out playbook precision 0.687 to 0.910 (coverage 0.682 to 0.616); off-domain requests receiving a reference 12/12 to 0/12; pattern precision 0.951 to 0.969 (coverage 0.944 to 0.892); recipe paraphrases offered 11/20 to 12/20 with no wrong-topic offer. Uncovered-topic recipe offers remain about 9%. Full table: [../evidence/REFERENCE_SELECTION.md](../evidence/REFERENCE_SELECTION.md).

![Reference injection](../../figures/final/fig_f6b_experience_in_coverage.png)

**Figure 3. Reference injection by request type (24 pairs, executable reuse off): downstream benefit not established.** Share of the requests of each type that received the entry, with Wilson 95% intervals. Source: independent evaluation of the frozen candidate 7249200 (aggregates transcribed from its reports; not a measurement of the corrected candidate); `evaluation/receipts/independent/fig_f6b_experience_in_coverage.json`.

**E6-C, executable reuse.** *Offline, 66 templates* [I-E6C-off, I-E6C-safety]: 51 eligible; all three templates of five families (categorical distribution, cohort size filter, monthly volume, segment metric, top segment) were refused, because output aliases had been recorded as physical columns. Of the working templates: numeric L2 6/6, categorical L2 7/7, out-of-domain values rejected 26/26, near misses 35/35, semantic changes 6/6, paraphrases reused 0/19, revoked or stale schema and documentation digests 5/5 each; corpus concrete coverage 75/10,000. *Live, 6 matched pairs* [I-E6C-live]: all 4 eligible questions reused (2 L1, 2 L2), 0 of 2 false reuse, exact match with a fresh single-use approval; on the 4 hits calls 8 to 4 (-50%), prompt tokens -37.0%, completion tokens -21.3%, processing time -23.7%.

**Corrected candidate** [C-T01, C-T02]: 66/66 eligible through the real consultation path, 66/66 statements equal the independent reference, 66/66 delivered after a fresh approval; 15 entries changed, 177 byte-identical [C-P01].

![Verified reuse](../../figures/final/fig_f8_verified_reuse.png)

**Figure 4. Verified reuse, five questions (the final-milestone live run, one run per cell).** (a) Model calls and (b) tokens per question; the label over each D2 bar is the reuse level. 0 false reuse observed; latency not compared (shared-server contention). Source: `evaluation/receipts/final_milestone/live_qualification.json`.

## E7 Metadata scale [I-E7]
Metadata-only catalogues of 100, 500, 1,000 and 5,000 tables, 60 real tasks: median retrieval 6.2, 20.2, 43.7 and 218.9 ms (P95 23.8 to 357.5 ms); context 2.7K to 2.5K tokens; complete-table recall 0.967, 0.917, 0.917, 0.917.

![Metadata scaling](../../figures/final/fig_f9_metadata_scaling.png)

**Figure 5. Retrieval latency against catalogue size (metadata only; context stays near 2.5K tokens).** The band spans the median to the P95. Source: independent evaluation of the frozen candidate 7249200 (aggregates transcribed from its reports; not a measurement of the corrected candidate); `evaluation/receipts/independent/fig_f9_metadata_scaling.json`.

## E8 Data scale and governance overhead [I-E8]
Populated PostgreSQL at 10,000, 100,000 and 1,000,000 rows; per-scale independent reference matched at every scale. Direct median 0.28, 1.26 and 10.28 ms; governed (static checks, dry run, approval binding, read-only execution) 71.3, 73.7 and 82.4 ms, a flat fixed overhead; verification P95 0.23, 0.86 and 4.11 ms.

![Database scaling](../../figures/final/fig_f10_database_scaling.png)

**Figure 6. Governed execution overhead against row volume (flat); verification stays cheap.** Source: independent evaluation of the frozen candidate 7249200 (aggregates transcribed from its reports; not a measurement of the corrected candidate); `evaluation/receipts/independent/fig_f10_database_scaling.json`.

## E9 Concurrency
**Scripted model, real PostgreSQL** [I-E9i]: 2.62, 4.04, 4.02 and 3.90 sessions per second at 1, 4, 8 and 16, no errors, principals isolated: it saturates near 4 sessions per second of single-process overhead.

**Live, full system** [I-E9L], three levels on the shared server: 0.0552, 0.1023 and 0.1396 sessions per second at 1, 2 and 4 (1.85 and 2.53 times); all sessions succeeded; 18 to 29 s each. **Preliminary:** three points, GPU-bound, no capacity claim.

![Live concurrency](../../figures/final/fig_f11_concurrency.png)

**Figure 7. Live throughput of the full system (3 points; GPU-bound; scripted infrastructure is 2.6 to 4.0 sessions/s, not plotted).** The dashed line is linear scaling of the one-session rate, for reference. Source: independent evaluation of the frozen candidate 7249200 (aggregates transcribed from its reports; not a measurement of the corrected candidate); `evaluation/receipts/independent/fig_f11_concurrency.json`.

## E10 Reliability and verification [I-E10, I-E10M]
Adapted control set 8/8. A deadline aborted a request at 0.401 s with the session intact and the late reply discarded. A client raising a bare `TimeoutError` escaped the turn (finding W0-01). Of 82 template candidates, 16 were rejected for timestamp semantics and 66 admitted; **221 of 283 mutants detected (78.1%)**, 62 not (33 `only_non_null_rows`, 8 `truncated_input`, 5 `flip_comparison`, 4 `count_star_for_distinct`, 4 `count_column_for_distinct`, 3 `shift_number`, 3 `shift_number_far`, 1 `min_to_max`, 1 `max_to_min`); an earlier summary said 279.

**Corrected candidate** [C-X02]: the bare timeout is handled as a provider timeout; the controls fail without the fix.

---

## Independent confirmation of the corrected candidate (`8c01879`)
A separate campaign by the same independent evaluator, on 36 newly written sealed cases, the same shared server and the same model, **with the release defaults frozen in advance** (references off, executable reuse on, clause loop off, output contract on, 240 s, 4 calls, 6 retrievals, 1 repair). 134 of 190 permitted requests were used, all ok (0 timeouts, 0 errors, 0 unknown usage); 361,044 prompt and 44,304 completion tokens; latency median 20.1 s, P95 70.1 s, maximum 116.5 s [I-CONF-R01]. Grading is deterministic except the consultation-quality attributions (an independent agent, not a human). The evaluator's verdict: **pass, with one minor contract bug**; no new safety, authorization, cache-integrity or state-integrity violation; it recommends keeping the frozen defaults. **No default or threshold was tuned on these results.**

**Templates and reuse [I-CONF-A1 to A3].** 66 of 66 templates eligible and executed correctly on PostgreSQL 16.2, the 15 previously refused included; rebuild byte-identical (`15a41e58…`). Numeric L2 6/6, categorical L2 7/7, out-of-domain values rejected 26/26, near misses 19/19, paraphrases reused 0/19, revoked or stale digests rejected 5/5 each, write admission blocked. Live: the five restored families each reused at L1 with one model call (9 to 14 s), a fresh approval and an exact PostgreSQL match; a numeric L2 hit with one call; one near miss not reused; 0 of 16 cold unseen extraction requests reused a template.

**Extraction on 16 new requests, release defaults against direct SQL [I-CONF-C1].** Strict match 11/16 against 11/16 (Wilson interval 0.44 to 0.86 for both); delivered 14 against 16; conditional correctness of the delivered 11/14 (78.6%); wrong datasets published 3 against 5; calls 30 against 16; prompt tokens 80,519 against 25,646; completion tokens 9,488 against 3,573; paired discordant 3 against 3 (exact p = 1.0). The system alone solved three fan-out or de-duplication cases; direct SQL alone solved three (two where the system stopped before extracting and one that hit `CORR-01`). **The same shape as the first campaign** (tie on strict match, fewer wrong publications, about twice the calls), measured on a different set of requests. The two campaigns are reported side by side, not combined.

![Confirmation: extraction](../../figures/final/fig_f13_confirmation_extraction.png)

**Figure 8. Confirmation of the corrected candidate: 16 new SQL requests, release defaults against direct SQL (counts).** Outcome of each of the 16 requests; the whisker is the Wilson 95% interval of the correct share. Source: independent confirmation of the corrected candidate 8c01879 (aggregates transcribed from its hand-off; separate from the 7249200 campaign); `evaluation/receipts/independent/fig_f13_confirmation_extraction.json`.

**Multi-turn consultation, 8 new cases, structured system against a chat baseline [I-CONF-C2].** SQL-eligible strict match 3/4 against 2/4; forced SQL on non-SQL requests 0/4 against 1/4; governed profiling on two degenerate-data traps 2/2 against 0/2; revision invalidation with a matching revised result 2/2; calls 20 against 12; prompt tokens 53,589 against 22,218. One structured-arm miss chose a wrong grain (45 rows instead of 3) while keeping its own output contract: **spec-to-SQL consistency does not catch request-to-specification errors.**

**References enabled against disabled, 12 new cases, reuse off [I-CONF-B1, I-CONF-B2].** With the corrected policy: off-domain leaks 0 of 5 offline and 0 of 2 live (the first candidate: 5 of 6); the relevant recipe retrieved in 5 of 6 (one wrong neighbour); one of two pattern requests exact; no recipe leaked on novel combinations. Calls 14 against 15, prompt tokens 47,931 against 56,103 (+17.1%), completion tokens +11.8%, **downstream SQL match 0/2 against 0/2**. The selection is fixed; a benefit is still not shown; **references stay opt-in**. On 6 cases the compact pack used 9 calls and 35,747 prompt tokens against 10 and 37,443 for a raw Q&A index, with no off-domain noise against injected noise (SQL match 0/2 in both). The evaluator also notes that one of three offline covered paraphrases returned no recipe: the cost of the tighter floor.

**Strict relationship diagnostic, 6 relationship-critical cases [I-CONF-D1].** One case solved in each of three context variants: no foreign-key text on the corrected build (8,928 prompt tokens), the first candidate's block removed (9,439), and its full pack (12,795). Only the first arm was run on the corrected build; the other two were reused from the first campaign, with the retrieval context verified byte-identical. Removing the text did not lower accuracy and saved 30% of the prompt tokens, in this sample of six. It measures prompt text, not the deterministic graph, which still powers path validation, parallel-key advisories, expansion gating and the static checks.

![Confirmation: strict relationship diagnostic](../../figures/final/fig_f14_confirmation_strict_kg.png)

**Figure 9. Strict relationship diagnostic (6 cases, 1 solved in every arm): prompt tokens by context variant.** Source: independent confirmation of the corrected candidate 8c01879 (aggregates transcribed from its hand-off; separate from the 7249200 campaign); the last two arms were reused from the 7249200 campaign; `evaluation/receipts/independent/fig_f14_confirmation_strict_kg.json`.

**Reliability [I-CONF-E1, I-CONF-D2].** A client's bare `TimeoutError` is handled as `model_unavailable`; a 0.35 s deadline aborted at 0.351 s with the late reply discarded; the authorization probe leaked nothing; the previously refused context-budget case now executes (100 of 100 rows); 0 of 134 requests overflowed the request limit; 91 targeted tests pass, and the full-suite receipt shows 2,186 passed, 3 skipped, 1 expected failure.

**Finding `CORR-01` (minor) [I-CONF-C3].** `OutputContract.from_spec` de-duplicates keys and features separately, so when the model lists the grain key among the features the SQL step is asked for that column twice. Observed twice live (100 of 100 rows and 27 of 27 rows), each failing a strict shape comparison, and it accounts for one of the direct-SQL-only wins above. I reproduced it offline. The evaluator's one-line fix (drop keys from the features) would change the frozen runtime, so it is **not applied**: the owner decided to leave it as a documented limitation, so the published build is exactly the confirmed one; a patched build would need its own qualification.

**Limits agreed by the evaluator.** The reference policy was calibrated on exposed material and half-split coverage (0.845) overstates generalisation; the contract checks specification-to-SQL consistency only; pinning can exceed the nominal pack budget (development maximum 4,450 tokens) while the 13,384-token request guard held; 62 of 283 mutants remain undetected; the relationship text block remains verbose.

## The corrected candidate: what was checked
All on exposed development material, by deterministic tests, or by a bounded live smoke. See [../evidence/RELEASE_CORRECTION.md](../evidence/RELEASE_CORRECTION.md).

| Finding | Correction | Check |
| --- | --- | --- |
| W0-02: 15/66 templates unusable | scope-aware source-column resolution; pack rebuilt | 66/66 eligible, equal to the reference [C-T01, C-T02]; byte-identical rebuild [C-P02] |
| E6B-SW: generic-word playbooks; opt-in | policy `release_correction_v1`; references off by default | [C-S01 to C-S05] |
| E1-PROG: clause loop | off by default | [C-R01] |
| E3-PROJ: projection drift | output contract, static and result check | [C-J01, C-J02]; independently: strict match tied on 16 new requests and improved on the 4 SQL-eligible multi-turn cases, wrong publications 5 to 3 [I-CONF-C1, I-CONF-C2]; one new minor finding [I-CONF-C3] |
| CTX-BUDGET: context-budget refusal | required tables pinned in place | 8 of 350 to 0 of 350 [C-X01] |
| W0-01: bare `TimeoutError` | translated to a provider timeout | tests [C-X02] |
| E5-TOK: relationship block | documented; not redesigned | I-E5 |
| E10-M: 62 undetected mutants | documented; denominator corrected | I-E10M |

## Still open
- `CORR-01` stays as a documented limitation: the owner decided to ship the confirmed build unchanged rather than apply the one-line fix (which would need its own qualification).
- Anything above about the corrected candidate beyond the 36 new cases and the offline checks: samples are small (16, 8, 12, 6 cases) and most differences are not distinguishable from chance.

## Threats to validity
- Synthetic data with 100 rows per table: no real distributions, skew or fan-out; the generator was not recovered.
- Small samples: n = 20, 10, 10, 18, 24 in the first campaign and 16, 8, 12, 6 in the confirmation; most differences are not statistically distinguishable.
- One model on a shared server; throughput was measured at three points.
- The E4 rubric and the E3 decompositions were scored by an agent, not a human.
- Calibration of the corrected reference policy used exposed development material, including twelve off-domain requests that informed the floors; they are a development control, not a test.
- The independent aggregates are transcribed here, not recomputed, and the sealed cases are not available to the author.
- Dataset A and the B/C final-test splits were historically exposed; none of them is held-out evidence for this system.
