# Current architectural weaknesses and an evidence-motivated future design

> **Status of this page.** Part 1 describes the **implemented and qualified** system (v2.0.0, runtime `8c01879`). Part 2 is a **proposal**: nothing in it is implemented, nothing in it was measured, and no number is projected beyond arithmetic already in the evidence. A future build would be a separate, independently qualified release.

## 1. Weaknesses of the current architecture

Each row states the weakness, the evidence behind it, and the consequence for a reader deciding how far to trust the system. The evidence is the same matrix used everywhere else; unfavourable results are listed as prominently as favourable ones.

| # | Weakness | Evidence | Consequence |
|---|---|---|---|
| 1 | **Meaning is never established.** A plausible wrong population passes every structural check; semantic fidelity is always `unestablished`. | The checker blocked 1 of 75 semantic mutants and 0 of 59 valid statements [I-SUP-E13b]; one multi-turn structured miss chose a wrong grain while keeping its own contract [I-CONF-C2] | The analyst's approval is the only control for meaning. The system reduces the chance of publishing a wrong dataset (3 against 7 on 20 requests, first candidate [I-E2]) but does not remove it |
| 2 | **The full consultation architecture is expensive.** | 2.1 times the calls and 4.0 times the prompt tokens of direct SQL on 20 requests [I-E2]; 2.26 times the prompt tokens and 2.7 times the wall time on 40 extraction requests [I-SUP-E11a] | Latency and cost grow with layers whose accuracy benefit was not shown on single-shot extraction |
| 3 | **Additional typed orchestration did not establish a single-shot accuracy benefit.** | Strict 6/40 against 2/40; relaxed computational 32/40 each (not distinguishable at this resolution, not equivalent); counting CORR-01 as a failure 32/40 against 27/40 (untested); all 40 attempts in every denominator [I-SUP-E11a] | The typed layer's remaining justification is safety, auditability and versioned state, not accuracy on this workload |
| 4 | **A tool-equipped conversation was competitive and cheaper on requests that call for no dataset query.** | Governed profiling on 24 of 30 consultation cases against 2 of 30; 0 forced dataset statements in either arm; 10 answerable partial requests 5 against 4 computationally correct (1:2, p = 1.0); fewer calls [I-SUP-E15a, I-SUP-E15b] | The advantage of typed orchestration over such a conversation is not shown on 30 cases. Reply quality was **not graded**, so "competitive" refers to behaviour counts only |
| 5 | **Table discovery is weak on the first message and graph expansion is costly.** | All required tables on the first message in about 41 to 43% of 350 development scenarios [C-R01, I-E1]; graph services lift held-out coverage 0.761 to 0.943 but add +952 mean tokens with an irrelevant share of 0.89 [I-SUP-E12a, I-SUP-E13a] | Coverage of the retrieved pack is not downstream correctness; most expansion is not needed |
| 6 | **Dense and hybrid retrieval did not beat the shipped graph-enabled BM25 on the held-out workload.** | With the graph, hybrid against the shipped pipeline 1:0, p = 1.0 at +15.7% tokens; BM25F with the graph 3:1, p = 0.63; without the graph, hybrid beat BM25 9:0 (p = 0.0039) [I-SUP-E12b] | Not distinguishable is not equivalent. Which tables each ranker recovered was not recorded, so their overlap is unknown. Implicit wording without the graph would favour hybrid |
| 7 | **Experience references show no downstream benefit.** | SQL match 0/2 against 0/2 at +17% prompt tokens [I-CONF-B1]; 3 of 8 covered recipes injected on the first candidate [I-E6B] | Off by default. The whole experience-reference path adds complexity whose value is unproven |
| 8 | **Executable reuse is narrow and its natural rate is unknown.** | 66 templates, literal wording or typed slots; 75 of 10,000 construction statements equal a template up to literals [F-K09]; 0 of 19 paraphrases reused [I-E6C-safety]; 4 live hits [I-SUP-E14b] | Large per-hit savings (calls −50%, prompt tokens −42.1%), but nobody knows how often a real analyst recurs |
| 9 | **CORR-01 is a known defect of v2.0.0, corrected in 2.0.1.** | A key column also listed as a feature is requested twice: 5 of 35 typed deliveries, 0 of 40 on the direct path [I-SUP-E11a, I-CONF-C3] | Left in v2.0.0 so that the published build is exactly the confirmed one; in 2.0.1, 8 of 8 live overlap cases had no repeated column |
| 10 | **State and identity are not production-grade.** | Process-local workspace; approvals never persisted; the principal is configuration; pack integrity is a hash chain, not a signature [ADR-13, ADR-17, ADR-20] | Not a multi-user service; see [system design §10](../SYSTEM_DESIGN.md) for the production sketch |
| 11 | **The evidence is small, single-model and model-assisted.** | One 27-billion-parameter model, one run per case and arm, 4 to 40 cases per slice; cases built, validated and scored by an automated process with no human peer review; shared, loaded GPUs [I-SUP-R01] | Only large differences are visible; "not distinguishable" always means at this resolution |
| 12 | **The data are artificial and regular.** | 100 rows per table; 10,000 statements collapse to 197 abstract signatures [F-K03] | Compression, verification and reuse look better here than on organically grown SQL |

## 2. Proposal: adaptive execution paths

### 2.1 The idea

The evidence says the layers do not earn their cost on every request. The cheap path is as good as the expensive one on single-shot extraction; a tool-equipped conversation handles requests that call for no dataset query at lower cost; reuse is strictly cheaper when it applies; and the strongest justification for typing is versioned state under revision. A future build could therefore **choose an execution path per request** instead of always running the full typed turn.

```
                      request
                         │
              deterministic pre-checks (reuse match on the analyst's own words)
                 │ hit                         │ miss
         verified reuse path            path selector (one small decision)
                                   ┌────────────┼───────────────┐
                           direct governed   tool-equipped     full typed consultation
                           SQL path          conversation      with versioned state
                                   └────────────┼───────────────┘
                         the same outer boundary on every path:
         static checks · output contract · analyst approval · read-only execution · verification
```

### 2.2 Candidate paths, and the evidence that motivates each

| Path | What it would do | Motivating evidence | What would have to be shown first |
|---|---|---|---|
| **Verified reuse before the decision call** | Run the exact or typed-slot match on the analyst's own words **before** any model call, so a hit costs no decision call | Per hit, calls 2.0 to 1.0, prompt tokens −42.1%, time −32.6%; the matcher costs 0.568 ms on average and its break-even for calls and tokens is zero [I-SUP-E14b, I-SUP-E14a, I-SUP-E14d] | Equality of the delivered statement and approval flow with the present reuse path; the same false-reuse record (0 of 6 live, 0 of 519 replayed) |
| **Direct governed SQL for fully specified requests** | One model call writes the statement from a graph-assisted context pack; the output contract is derived by code; checks and approval as now | Relaxed computational 32/40 each against the typed layer at 2.26 times the prompt tokens and 2.7 times the wall time [I-SUP-E11a] | A pre-registered non-inferiority comparison on a larger held-out set, with CORR-01 handled; a measured routing accuracy for "fully specified" |
| **Tool-equipped conversation for requests that call for no dataset query** | A conversation whose only tools are governed profiling and governed single statements, **with** the versioned workspace kept as its state layer | Governed profiling 24/30 against 2/30 at lower cost, 0 forced dataset statements in both arms [I-SUP-E15b]; versioned state avoided stale artifacts in 4 of 4 revision cases where history-only presented them in 2 of 4 [I-SUP-E15c] | Blinded grading of reply quality (not done in the study); a repair loop or its justified absence |
| **Full typed consultation** | Keep as is for revisions, relationship-critical requests and anything the selector is unsure about | Versioned state; bounded, auditable turns; the safety record [I-E2, I-E3, I-SUP-E15c] | Nothing new: it remains the fallback |
| **Adaptive retrieval depth** | Skip graph expansion when the first pack is already complete; escalate to a hybrid ranker only on a reliable insufficiency signal | Expansion adds +952 tokens with 0.89 irrelevant [I-SUP-E13a]; hybrid helps without the graph (9:0) but not on top of it (1:0) [I-SUP-E12b] | A better insufficiency signal (the present one has precision 55.6% and recall 52.9%, ADR-04); the overlap of recovered tables, which the study did not record |

### 2.3 Rules the design would have to keep

1. **One boundary, every path.** No path may bypass approval, read-only execution, the static checks or the output contract. The supplementary study kept the same outer boundary in every comparator for exactly this reason.
2. **The selector is a measured component.** Its accuracy, cost and failure behaviour are evaluated like any other; a wrong choice must fall back to a safer, richer path within the same turn clock.
3. **No default changes without a qualified build.** A change is a separate release, independently evaluated on new cases with defaults fixed in advance, as v2.0.0 was.
4. **Retire what does not earn its cost.** Experience references, the clause loop and BM25F are already off by default; a future build should decide to delete or to prove them.
5. **Fix known defects in the same qualified build, not silently.** A relevance test for graph expansions (CORR-01 was handled this way in 2.0.1).

### 2.4 Production considerations that are independent of the paths

Identity from an identity provider mapped to database roles; a durable, shared state store with expiry; cancellable model and database requests; admission control and per-principal limits; signed packs and reviewed template admission; an append-only audit store; a standing independent regression set grown from reviewed real requests. These are described in [system design §10](../SYSTEM_DESIGN.md) and are **not implemented**.

### 2.5 What this page does not claim

It does not claim that adaptive paths would be cheaper, as accurate or safer than the current turn: that is exactly what would have to be measured. It does not claim the selector can be built reliably. It does not claim any of the evidence generalises beyond one model, one artificial database and small samples.
