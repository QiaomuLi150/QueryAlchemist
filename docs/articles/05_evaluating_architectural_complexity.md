<sub>QUERYALCHEMIST ENGINEERING SERIES · PART 5 OF 5</sub>

# Evaluating Architectural Complexity: Learning from What Did Not Help

*A published system was compared, layer by layer, with simpler alternatives. Some layers earned their cost, some did not show it, and the way the results were reported mattered as much as the results.*

<sub>About 10 min read · [All articles](README.md) · [Evidence matrix](../evidence/FINAL_CLAIMS.md) · [Supplementary study](../supplementary/README.md)</sub>

<table><tr><td>

**In short**

- **The question was which layers earn their cost.** Typed orchestration, graph services, dense and hybrid retrieval, verified reuse and versioned state were each compared with a simpler alternative, with the same safety boundary around every comparator and every attempt counted. [More](#the-engineering-problem)
- **Several layers did not show an accuracy benefit.** On 40 fully specified requests the typed layer and direct validated SQL tied on the relaxed computational score (32/40 each, not distinguishable) while the typed layer used 2.26 times the prompt tokens. A tool-equipped conversation handled requests that call for no dataset query at lower cost. [More](#results)
- **Two mechanisms held up.** Verified reuse saved half the model calls on its four eligible requests with no false reuse; versioned state avoided stale artifacts that a history-only conversation presented as current in 2 of 4 revision cases. [More](#results)
- **The reporting rules were fixed first.** "Equal observed counts", "not distinguishable at this resolution" and "identical by construction" are different statements, and three scoring tiers are always shown together. [More](#methodology)

</td></tr></table>

> [!NOTE]
> **Evidence note.** The subject is v2.0.0 (runtime `8c01879`, pack `15a41e58…`) with no code change. 274 of 450 permitted generative requests were used, none failed; E12 made no generative call. One model, one run per case and arm, 4 to 40 cases per slice, 100 cases built, validated and scored by an automated, model-based process with no human peer review; shared, loaded GPUs. This study is **never pooled** with the two earlier campaigns. Every number carries a claim id [I-SUP-R01 and the rows cited below].

## The engineering problem

Complexity accumulates in a system like this one. Each layer (a typed decision step, a relational graph, a verified-reuse path, versioned state, a structural checker) was introduced for a design reason and, where the evidence allowed, compared with an alternative. But the earlier campaigns measured the whole system against direct SQL or a chat baseline; they could not say what each layer contributes on its own, nor whether a simpler design with the same safety would do as well.

That is a different question from "does the system work?". It is the question a reviewer asks of any architecture: *which parts earn their cost, and how do you know?* Answering it honestly means being prepared for answers that do not flatter the design.

## Requirements for the study

1. **Do not change the system.** The subject is the published v2.0.0; the evaluator is a separate harness (`evaluation/supplementary/`, 30 hashed files) that cannot alter runtime behaviour.
2. **Same safety boundary around every comparator.** Each arm sits inside the same outer boundary (read-only execution, approval, authorization), so a comparison of layers is never a comparison of whether something unsafe ran.
3. **Count every attempt.** Every request is metered; a request that is not delivered stays in the denominator. Transport retries are disabled so latency and cost are honest.
4. **A hard budget.** 450 generative requests, set by the owner; compact pre-registered subsets inside it.
5. **Reporting rules written before the run**, including how to word a non-significant result (see [Methodology](#methodology)).
6. **No new inference to repair gaps.** If a measurement was not recorded, the study says so instead of re-running.

## Competing designs

The comparators form two ladders, so each increment isolates one thing.

| Ladder | Rungs | What the step between them isolates |
|---|---|---|
| SQL | **A0** direct SQL, **A1** validated SQL, **A2** governed SQL, **A3** structured consultation, **A4** the published system (A3 plus verified reuse) | the checks (A0 to A1, A1 to A2 by matched replay), the whole typed layer (A2 to A3, one increment that cannot be split), reuse alone (A3 to A4) |
| Conversation | **C0** conversational RAG with no tools, **C1** with governed SQL and one-table governed profiling but **no repair loop**, **C2** typed with history-only state, **C3** typed with versioned state (= A3) | what governed tools add, what typing adds over a tool-equipped conversation, what versioning adds over history |

Retrieval was compared separately (R0 the published BM25, R1 BM25F, R2 dense, R3 hybrid by reciprocal rank fusion, each with graph services off; R0+G is the shipped pipeline and R4 is the hybrid with graph services on), as were three levels of graph assistance (G0, G1, G2). Dense and hybrid rankers exist only in the evaluator: they are **not** runtime components.

## Methodology

**Population.** 100 held-out cases: 40 extraction, 20 partial, 10 exploratory, 20 relationship-critical, 10 recurring. Not every comparison was run on every category: the primary comparison (A2 against A4) ran on extraction only, the relationship-critical cases fed the graph comparison, the recurring cases fed reuse.

**Matched replay.** One live A1 run yields A0, A1 and A2 deterministically (the same statement through the three checking settings), so those rungs cost no extra requests. A4 is scheduled only where a verified template applies; where none does it shares A3's code path.

**Three scoring tiers, always together.** The plain-English requests did not prescribe column names, so a strict tier understates correctness. The study reports (1) *strict* (exact names and values), (2) *relaxed computational* (row-aligned values; names and order ignored; duplicated key columns collapsed), and (3) *computational counting CORR-01 as a failure*, each with all 40 attempts in the denominator, and counts value errors, projection defects and non-deliveries separately.

**Words that mean one thing.** *Equal observed counts*: two arms scored the same number of cases. *Not distinguishable at this resolution*: a paired exact test on the discordant cases could not separate the arms; this is **not** evidence of equivalence, and 40 cases could not show equivalence. *Identical by construction*: reserved for code paths that are literally the same.

**Statistics.** Paired exact McNemar tests on discordant cases; the reuse break-even is `p = t_match / (t_cold − t_hit)`, the share of requests that must be eligible for the matcher's own cost to be repaid.

## Implementation notes

The harness is deliberately plain: a request ledger and a metered chat wrapper count every attempt; the frozen retrieval parameters were fixed on development material and **not** re-selected for the held-out run; the separate evaluator ran the frozen commit and returned aggregates only.

Building it found six defects in the evaluator itself before the freeze, each pinned by a test: a metric that could mark a missing table as found, duplicate texts embedded twice, per-query embedding requests that would have meant hundreds of calls, two mislabelled controls, a reuse control that misread the policy, and a development command that never saved its embedding cache (194 embedding requests whose cache was lost on the first development live run). The cache bug is the reason the freeze was re-cut. [Test report](../supplementary/SUPPLEMENTARY_COMPARATOR_TEST_REPORT.md).

## Results

![Three extraction scoring tiers and schema retrieval coverage](figures/article5/supplementary_summary.png)

**Figure 1. Two separate v2.0.0 comparisons.** *Measured, from the [published aggregate receipt](../../evaluation/receipts/independent/independent_aggregates_supplementary_788524a.json).* Top: all 40 extraction attempts in each arm, including non-deliveries. Bottom: complete schema packs on 88 retrieval requests, not SQL correctness. The panels use different denominators and are not pooled. [Full-size chart](figures/article5/supplementary_summary.png) · [Figure source](figures/article5/make_summary.py).

### Extraction: the typed layer did not show an accuracy benefit

On 40 fully specified requests, direct validated SQL (A1) against the typed consultation (A3) [I-SUP-E11a]:

| Tier or count (all 40 attempts) | A1 | A3 |
|---|---:|---:|
| Delivered a dataset | 40 | 35 |
| **Strict** match (discordant 0:4, p = 0.125) | 6 | 2 |
| **Relaxed computational** match (discordant 2:2, p = 1.0; not distinguishable) | 32 | 32 |
| **Computational, counting CORR-01 as a failure** (untested) | 32 | 27 |
| Wrong values / duplicated key columns / not delivered | 8 / 0 / 0 | 3 / 5 / 5 |
| Prompt tokens / wall seconds | 89,820 / 844.5 | 202,613 / 2,300.6 |

A3 was wrong less often *when it delivered* (3 of 35 against 8 of 40) but delivered less often. In the matched replay of A1's 40 statements through the three checking settings, **no blocking check fired**, so on these statements the settings coincide because nothing fired [I-SUP-E11b]. That says nothing about weaker models.

### Retrieval: the graph helps; a better ranker on top of it is not visible

On 88 held-out requests the retrieved pack was complete for 76.14% of requests with BM25 alone and 94.32% with graph services added (the shipped pipeline; 16 discordant requests in favour, 0 against, p = 3.1e-5). BM25F, dense and hybrid with graph services gave 96.59%, 96.59% and 95.45% complete packs, respectively. Hybrid retrieval with the graph against the shipped pipeline was 1:0 in favour (p = 1.0) at +15.7% tokens; BM25F with the graph was 3:1 (p = 0.63). **Without** the graph, hybrid beat BM25 (9:0, p = 0.0039) [I-SUP-E12a, I-SUP-E12b]. The aggregates do not record which tables each configuration recovered, so "the graph and the hybrid ranker recover the same tables" is **not** a supportable statement. Coverage of the pack is not downstream correctness.

### Graph services: valuable, and expensive

In a separate 60-case experiment with no model call, graph assistance raised complete required-table coverage from 46/60 to 58/60 (14 tables recovered, 1 lost, 12 cases made complete) at +952 mean tokens, with an irrelevant share of 0.89 and no scope leaks [I-SUP-E13a]. The structural checker blocked none of 59 valid statements and passed 10/10 probes, but let 74 of 75 semantic mutants through: it is a **structural** checker [I-SUP-E13b].

### Reuse: a clear win on its narrow domain

Four eligible requests were reused (two exact, two parameterised), all four correct, with 0 false reuse among six negative controls. Per hit, model calls fell from 2.0 to 1.0, prompt tokens by 42.1% and processing time by 32.6% (20.97 s against 31.11 s) [I-SUP-E14b]. Matching costs 0.568 ms on average [I-SUP-E14a]; the break-even eligible share is zero for calls and tokens and 0.0056% (mean match time) to 0.0315% (maximum) for time [I-SUP-E14d]. The projection of savings against the eligible share is arithmetic, not a measurement, and **how often a real analyst recurs is unknown** [I-SUP-E14c].

### Consultation: typing against a conversation with tools

On the 20 requests that call for no dataset query, the conversation with governed tools and no repair loop (C1) ran governed profiling on 19, the typed consultation on 2 (over all 30 consultation cases, 24 against 2), while the typed consultation used 2.5 to 3.0 times the wall time; neither arm forced a dataset statement. On the 10 answerable partial requests 5 against 4 were computationally correct (1:2, p = 1.0) [I-SUP-E15a, I-SUP-E15b]. **Reply quality was not graded**, because the harness stored only a hash and a length of each message. For revisions, history-only state presented stale artifacts as current in 2 of 4 live cases against 0 for versioned state (replay: 3 against 0); nothing stale executed in either arm, because both kept the outer boundary [I-SUP-E15c].

## Failure modes, of the system and of the study

- **CORR-01** reproduced: duplicated key columns on 5 of 35 typed deliveries, 0 of 40 on the direct path. It remained a documented limitation of the frozen v2.0.0 subject; v2.0.1 later corrected it (see the maintenance release follow-up) [I-SUP-E11a, I-CONF-C3].
- **A scoring error was caught and corrected**: governed profiling statements had been counted as forced dataset queries; a statement-kind audit showed the true forced dataset SQL was 0 of 20 in both conversations [I-SUP-L01].
- **A final separate audit** found documentation errors, not data errors: a reversed refusal count, an offline and a live invalidation label that had been conflated, and wording that implied equivalence from a non-significant difference. They were corrected in a documentation-only pass; no receipt and no measurement changed.

## Trade-offs

- The typed layer buys bounded, auditable turns and versioned state; on this workload it did not buy single-shot accuracy, and it costs tokens and time.
- Graph services buy coverage and cost tokens; most of what they add is not needed.
- Reuse is almost free to run and narrow in what it covers.
- A tool-equipped conversation is cheaper and was competitive on the behaviours counted; what it lacks (versioned state, a bounded turn) is where the typed design still has an argument.

## What changed, and what did not

No code, default or decision changed as part of the v2.0.0 study. The register gained a *Supplementary study* line on each decision it bears on. The reading that follows is a design hypothesis, not a result: **a future build could choose an execution path per request** (reuse first, a direct governed path for fully specified requests, a tool-equipped conversation over versioned state for requests that call for no dataset query, the full typed turn as the fallback), each admitted only after its own qualified, held-out evaluation. That is [proposed, not implemented](../design/WEAKNESSES_AND_FUTURE_DESIGN.md).

## Maintenance release follow-up (v2.0.1)

The study above is a frozen v2.0.0 result. It did not qualify the later release. The next change was driven by a concrete failure: the original instructions sent some table requests down the lookup path even when the rows were correct, so the output lacked the agreed dataset contract. A separate development qualification missed its original extraction floor twice (4/6 each, 5/6 required); after that gate was reclassified as a reported measurement, a new set scored 16/20 relaxed and 9/20 strict. The original failures stand, and the 16/20 interval is wide (58%–92%). [Root cause](../r2/R2_F_ROOT_CAUSE_ANALYSIS.md) · [Qualification record](../r2/README.md).

The typed delivery field in v2.0.1 separates the requested form from the action. On a sealed 22-case paired development set, correct table deliveries rose from 5/10 to 10/10 (p = 0.0625); in four gained cases the old code had the right rows and returned an answer instead. Exact lookups remained 4/4. Clarification was 2/3 versus 1/3 as scored, and the whole comparison failed (8/9 gates). A post-run word-count ruling gave 9/9, not a new run or a clean preregistered pass. Prompt and completion tokens increased by 8.5% and 17.8%. A separate repeat of already-known overlap, profiling and browser cases passed its gates; CORR-01 did not recur. [Sealed comparison](../r2/R2_F_RESERVED22_RESULT.md) · [Live repeat](../r2/R2_F_LIVE_REPEAT_RESULT.md).

The release build itself was not run against a model: the final live-tested application differed only in its version string, verified by hash. These are development qualification results, not new held-out generalization evidence; the earlier architectural complexity comparisons and their negative results remain unchanged. Adaptive lightweight execution is still a proposal, not a shipped feature. See [v2.0.1 release notes](../release/RELEASE_NOTES_v2.0.1.md).

## Reproduce

Use a separate checkout of the [supplementary-study merge](https://github.com/QiaomuLi150/QueryAlchemist/commit/610618e73e975a97b000ce68da8919d82d9c1dbc), which contains the frozen harness and the same runtime tree as the v2.0.0 tag. The tag alone predates the supplementary evaluator, and the verifier is expected to reject the changed v2.0.1 runtime on current main. From a clone with the history available:

```bash
git worktree add --detach ../queryalchemist-supplementary 610618e73e975a97b000ce68da8919d82d9c1dbc
cd ../queryalchemist-supplementary
# Set up the environment for this checkout (see the reproduction guide below).
python -m evaluation.supplementary --help                  # the frozen evaluator; the only live command refuses without --authorized-by
python -m evaluation.supplementary verify                  # the 30 hashed evaluator files are unchanged
python evaluation/tools/final_claims.py --check            # the 111-row matrix, including the I-SUP rows
python -m pytest evaluation/supplementary/tests -q         # recorded bare run: 108 pass; the 109th requires QA_ORIGINAL_ASSETS_DIR
```

Use the [reproduction guide](../REPRODUCE.md) and the [supplementary test report](../supplementary/SUPPLEMENTARY_COMPARATOR_TEST_REPORT.md). The restricted held-out assets and raw responses are not distributed; these commands verify the frozen harness and public records, not reproduce every held-out score from scratch. No live request is necessary for these checks.

## Limitations

- One model, one run per case and arm; 4 to 40 cases per slice; only large differences are visible.
- Cases built, validated and scored by an automated, model-based process; no human peer review.
- Not every comparison ran on every category (450-request ceiling).
- Exploratory replies were not quality-graded; live advisory precision was not adjudicated; the overlap of tables recovered by different rankers was not recorded; the natural recurrence rate is unknown.
- Latency was measured on shared, loaded GPUs.

## References

- [Supplementary study](../supplementary/README.md) · [Decision register](../ARCHITECTURE_DECISIONS.md) · [Evaluation overview](../evaluation/EVALUATION_OVERVIEW.md) · [Weaknesses and future design](../design/WEAKNESSES_AND_FUTURE_DESIGN.md)

---

**Series:** [Part 1, Inside QueryAlchemist](01_inside_queryalchemist.md) · [Part 2, Enterprise-scale knowledge discovery](02_enterprise_scale_knowledge_discovery.md) · [Part 3, Institutional experience and trusted reuse](03_institutional_experience_and_trusted_reuse.md) · [Part 4, Governed analytical execution](04_governed_analytical_execution.md)
