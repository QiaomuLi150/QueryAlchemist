# Evaluation overview

A two-page map of what was measured, against what, on how many cases, and what it does and does not show. It is a navigation page: every row carries a claim id from the [evidence-to-claim matrix](../evidence/FINAL_CLAIMS.md) (111 rows, checked by `python evaluation/tools/final_claims.py --check`), and the detailed reports are linked at the end. It introduces no new measurement.

## 1. How to read it

- **Three candidates, never pooled.** `7249200` is the first candidate, evaluated on held-out cases (rows `I-*`). `8c01879` is that candidate plus bounded corrections, released as **v2.0.0** and confirmed on held-out cases in a separate campaign (rows `I-CONF-*`). The supplementary study (rows `I-SUP-*`) ran against v2.0.0 with no code change. A result of one candidate is never carried to another, and the three campaigns are never pooled into one accuracy figure.
- **Not every case was run under every comparator.** The supplementary study ran compact, pre-registered subsets inside a 450-request ceiling: 274 of 450 requests were used, and each experiment used the cases suited to it.
- **Evidence classes.** `D` deterministic (code, tests, replays), `M` measurement of a mechanism, `C` comparison on cases (live or held-out), `dev` exposed development material (in-sample), `proj` an arithmetic projection (not a measurement).
- **R2 operational qualification is not an evaluation.** The checks of 2.0.1 are development qualification: a scripted part that says nothing about any model, and live runs with small sets. The original accuracy gate failed twice, and the sealed 22-case comparison failed as scored; both are reported with what followed in the [release notes](../release/RELEASE_NOTES_v2.0.1.md). Their results have class `dev-qual` and are never pooled with the rows above. Every export now names its `execution_mode` so a scripted run cannot be taken for a live one.
- **What "held-out" and "independent" mean here.** The held-out cases, which the claim ids and older reports call *independent*, were written, validated and scored by a separate, **automated, model-based** process kept apart from development; no person graded them, there was no human peer review and no third-party replication ([limitations](../LIMITATIONS_AND_BOUNDARIES.md)). The application, tests and harnesses were themselves developed with AI coding assistants.

## 2. The campaigns

| Campaign | Candidate | Held-out cases | Generative requests | Subject | Claims |
|---|---|---:|---:|---|---|
| First held-out evaluation | `7249200` | 56 sealed cases | 297 (of 800 allowed), none failed | extraction, partial, exploratory, reuse, relationship text, scale, reliability | `I-R01`, `I-E*` |
| Held-out confirmation | `8c01879` (v2.0.0) | 36 sealed cases | 134 (of 190 allowed), none failed | the corrected defaults, restored templates, references, strict relationship diagnostic | `I-CONF-*` |
| Supplementary study E11 to E16 | v2.0.0, no code change | 100 cases (40 extraction, 20 partial, 10 exploratory, 20 relationship-critical, 10 recurring) | 274 (of 450 allowed), none failed; E12 made no generative call | comparators, retrieval rankers, graph services, workload reuse, conversational orchestration | `I-SUP-*` |
| **Inventory only** | | 192 (56 + 36 + 100) | 705 (297 + 134 + 274) | *sums for counting; no result is pooled across them* | |

Also: **whole-package** deterministic regression, which includes the v1.x consultant and the engine arms (53 of 103 test files import `consultant`): on the development host with the restricted assets, 2,186 passed, 3 skipped, 1 expected failure (developer-run [C-M01]; the same figures in the held-out confirmation [I-CONF-E1]); in public CI on a clean clone, 2,178 passed, 11 skipped, 1 xfailed (the same 2,190 tests; the 8 extra skips need assets that are not redistributed). The v2.0.0-specific consultation, knowledge, release-correction and retrieval-stage tests are 17 of the 98 test files (187 top-level test functions); the page is tested in process with the scripted model, not as a served process, and these tests skip, rather than fail, when PostgreSQL binaries are missing. 109 supplementary evaluator tests (not part of CI) passed across offline invocations (one invocation passes 108 and needs `QA_ORIGINAL_ASSETS_DIR` for the 109th; see the [test report](../supplementary/SUPPLEMENTARY_COMPARATOR_TEST_REPORT.md)); a development qualification with the deployed model [F-L01 to F-L13, C-L01]. The **192 evaluation cases are not the 192 knowledge entries** of the institutional pack.

## 3. Results by question

`fav` favourable, `neut` neutral or not distinguishable, `unfav` unfavourable, `open` inconclusive or unmeasured. Denominators are in the matrix rows.

### Does schema discovery work, and what does the graph add?

| Question | Result | Candidate, class | Claim | Reading |
|---|---|---|---|---|
| Retrieved pack complete (88 held-out requests; BM25 against BM25 + graph services, the shipped pipeline) | 76.14% to 94.32% (16 discordant requests in favour, 0 against; p = 3.1e-5) | v2.0.0, C | I-SUP-E12a, I-SUP-E12b | fav; coverage of the pack, **not** downstream SQL correctness |
| Hybrid retrieval on top of the graph | not distinguishable (1:0, p = 1.0) at +15.7% tokens; BM25F with graph 3:1, p = 0.63 | v2.0.0, C | I-SUP-E12b | neut; **overlap of recovered tables not recorded**; dense and hybrid are not runtime components |
| Hybrid without the graph | beats BM25 (9:0, p = 0.0039) | v2.0.0, C | I-SUP-E12b | fav for hybrid |
| Required tables, graph-service experiment (60 held-out cases, no model) | 46/60 to 58/60 complete; 14 recovered, 1 lost; +952 mean tokens; irrelevant share 0.89 | v2.0.0, C | I-SUP-E13a | fav for coverage, **costly**; retrieval level only |
| Structural checker | 10/10 probes; 0 of 59 valid statements blocked; 74 of 75 semantic mutants **not** blocked | v2.0.0, D | I-SUP-E13b | structural, not semantic |
| Scale of retrieval | context near 2.5K tokens from 100 to 5,000 tables; median 6.2 to 218.9 ms | `7249200`, M | I-E7 | metadata-only catalogues |

### Does the knowledge pack help?

| Question | Result | Candidate, class | Claim | Reading |
|---|---|---|---|---|
| Compact pack against raw Q&A | 192 against 10,490 entries; about twice as fast | `7249200`, C | I-E6A | compression, not usefulness |
| Experience references on 12 new cases | SQL match 0/2 against 0/2 at +17% prompt tokens; off-domain leaks 0/2 live | v2.0.0, C | I-CONF-B1, I-CONF-B2 | **no benefit shown**; opt-in |
| Templates usable | 66 of 66 | v2.0.0, D | C-T01, I-CONF-A1 | defect of the first candidate (51 of 66) corrected |
| Independent verification | 66 accepted of 82; 221 of 283 mutants detected | v2.0.0, M | F-K07, F-K08 | 62 mutants undetected |

### What does verified reuse save?

| Question | Result | Candidate, class | Claim | Reading |
|---|---|---|---|---|
| Recurring-request controls (4 eligible, 6 not; paired, reuse off against on) | 4/4 eligible reused (2 exact, 2 parameterised), 4/4 correct, 0/6 false reuse; per hit calls 2.0 to 1.0 (−50%), prompt tokens −42.1%, processing time −32.6% (31.11 s to 20.97 s) | v2.0.0, C | I-SUP-E14b | fav, **four hits on a shared host**; not result caching |
| Matcher cost; break-even | 0.568 ms mean, 3.193 ms maximum; break-even eligible share 0 for calls and tokens, 0.0056% (mean match time) to 0.0315% (maximum) for time | v2.0.0, D and arithmetic | I-SUP-E14a, I-SUP-E14d | the matcher is effectively free |
| Workload projection (saving against the eligible share) | 5.0% of calls saved at 10% eligible; 50% at 100% | proj | I-SUP-E14c | a projection; **the natural recurrence rate is unknown** |

### Does the typed consultation improve outcomes?

| Question | Result | Candidate, class | Claim | Reading |
|---|---|---|---|---|
| Fully specified extraction, 40 requests, **three scoring tiers** (A1 direct validated SQL / A3 typed consultation) | **strict** 6/40 against 2/40 (discordant 0:4, p = 0.125); **relaxed computational** 32/40 each (discordant 2:2, p = 1.0: equal observed counts, not distinguishable at this resolution, **not** equivalence); **counting CORR-01 as a failure** 32/40 against 27/40 (untested). A3 used 2.26 times the prompt tokens and 2.7 times the wall time | v2.0.0, C | I-SUP-E11a | **open**: no single-shot accuracy benefit shown; A1 and A3 deliver 40 and 35 of 40 attempts |
| Wrong datasets published, 20 SQL requests | 3 against 7 for direct SQL at 2.1 times the calls; correct 13/20 each; directional at n = 20 | `7249200`, C | I-E2 | fav on safety, neutral on accuracy |
| Forced SQL on non-SQL requests | 0/5 against 3/5 for a chat baseline | `7249200`, C | I-E3 | fav |
| Strict match on partial requests | 1/5 against 3/5 | `7249200`, C | I-E3 | **unfav** |
| Confirmation, 16 new SQL requests | strict match 11/16 each; wrong published 3 against 5 (system against direct SQL); delivered 14 against 16 | v2.0.0, C | I-CONF-C1 | neut |
| Conversation with governed tools (C1) against typed consultation (C3), requests that call for no dataset query | profiling on 19/20 against 2/20 (all partial 15/20 against 1/20; all 30 consultation cases 24/30 against 2/30); 0 forced dataset statements in either arm; answerable partial 5 against 4 correct (1:2, p = 1.0); fewer calls for C1 | v2.0.0, C | I-SUP-E15a, I-SUP-E15b | **the typed layer's advantage is not shown**; reply quality **not graded** |
| Versioned state against history-only state, revisions | stale artifacts presented as current: 2 of 4 live cases (history) against 0 (versioned); replay 3 against 0; nothing stale executed in either arm | v2.0.0, C and D | I-SUP-E15c | fav for versioned state, **four cases** |

### Governance, reliability and scale

| Question | Result | Candidate, class | Claim | Reading |
|---|---|---|---|---|
| Governance overhead | flat 71 to 82 ms from 10,000 to 1,000,000 rows; results equal an independent reference | `7249200`, M | I-E8 | fav |
| Reliability controls | 8/8 first candidate; confirmed for v2.0.0 | `7249200`, `8c01879`, D | I-E10, I-CONF-E1 | fav |
| Application concurrency | 2.62 sessions per second at 1 to about 4 at 4 to 16 (scripted model) | `7249200`, M | I-E9i | saturates near 4 |
| Serving concurrency (shared model server) | 0.0552, 0.1023, 0.1396 sessions per second at 1, 2, 4 | `7249200`, M | I-E9L | **three points, GPU-bound, preliminary** |
| Defect found by the evaluation | 15 of 66 templates unusable (metadata); bare `TimeoutError` escaped a turn | `7249200` | I-E6C-off, I-E10 | corrected in v2.0.0 |
| Documented limitation | **CORR-01**: a key column also listed as a feature is requested twice | v2.0.0 | I-CONF-C3, I-SUP-E11a | corrected in 2.0.1 |

## 4. Negative and inconclusive findings, stated plainly

1. Additional typed orchestration did **not** establish superior single-shot extraction accuracy (three tiers above).
2. Graph-enabled dense and hybrid retrieval did **not** show a distinguishable improvement over the shipped graph-enabled BM25 pipeline on the held-out workload; this is not a claim of equivalence, and which tables each recovered is unknown.
3. Experience-reference injection did **not** establish downstream quality gains.
4. A tool-equipped conversation was competitive on requests that call for no dataset query, and cheaper; the typed layer's advantage there is not shown.
5. The complete consultation architecture carries a meaningful computational overhead (2.1 times the calls and 4.0 times the prompt tokens on 20 requests; 2.26 times the prompt tokens and 2.7 times the wall time on 40).
6. Strict SQL match on partially specified requests was lower for the typed system (1/5 against 3/5, first candidate).

These results motivate the [adaptive execution paths](../design/WEAKNESSES_AND_FUTURE_DESIGN.md) of the future design, which are **proposed and not implemented**.

## 5. Conditions every number inherits

One 27-billion-parameter model, temperature 0, one run per case and arm, 4 to 40 cases per slice (E12: 88 requests with no model call); shared, loaded GPUs (37 to 100 percent utilised during the supplementary run); an artificial 100-table database with 100 rows per table; automated, model-based case construction and scoring; no legal clearance and no production-readiness claim. Exploratory replies were **not quality-graded** in the supplementary study (the harness stored only a hash and a length). The natural recurrence rate of a real workload is unknown.

## 6. Where the detail is

| For | Read |
|---|---|
| every number, workload, comparator, limitation and reproduction command | [evidence/FINAL_CLAIMS.md](../evidence/FINAL_CLAIMS.md) |
| the first and confirmation campaigns | [FINAL_EVALUATION_REPORT.md](FINAL_EVALUATION_REPORT.md), [SCALABILITY_REPORT.md](SCALABILITY_REPORT.md), [evidence/RELEASE_CORRECTION.md](../evidence/RELEASE_CORRECTION.md) |
| the supplementary study | [supplementary/SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md](../supplementary/SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md), [retrieval](../supplementary/RETRIEVAL_ALTERNATIVES.md), [graph services](../supplementary/GRAPH_SERVICE_EVALUATION.md), [workload efficiency](../supplementary/WORKLOAD_EFFICIENCY_REPORT.md), [incremental architecture](../supplementary/INCREMENTAL_ARCHITECTURE_ANALYSIS.md) |
| what each decision rests on | [design/TRACEABILITY_MAP.md](../design/TRACEABILITY_MAP.md), [ARCHITECTURE_DECISIONS.md](../ARCHITECTURE_DECISIONS.md) |
| v1.x results (a different system) | [PROJECT_HISTORY.md](../PROJECT_HISTORY.md), [evaluation/QUESTION_BANK_EVALUATION_V130.md](QUESTION_BANK_EVALUATION_V130.md) |
