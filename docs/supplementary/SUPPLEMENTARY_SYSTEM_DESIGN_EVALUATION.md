# Supplementary system-design evaluation: evidence structure and analysis plan

**Status: DRAFT, results PENDING.** This document fixes *how* the supplementary study connects design decisions to evidence, and *what each outcome would mean*, before any independent result exists. Results are added only from the independent evaluator's aggregate receipts. Where a number appears below it is labelled with its evidence class; development observations on exposed material are not evidence of performance on the independent population.

Companion documents: [design](SUPPLEMENTARY_COMPARATOR_DESIGN.md) · [incremental architecture](INCREMENTAL_ARCHITECTURE_ANALYSIS.md) · [retrieval alternatives](RETRIEVAL_ALTERNATIVES.md) · [graph services](GRAPH_SERVICE_EVALUATION.md) · [workload efficiency](WORKLOAD_EFFICIENCY_REPORT.md).

## 1. The chain from motivation to failure modes

Every design decision is argued along ten links. A decision is only as strong as its weakest link, and the register should say which link is weak.

| # | link | question it answers | where it lives |
| --- | --- | --- | --- |
| 1 | product motivation | who needs this and for what | README, [SYSTEM_DESIGN](../SYSTEM_DESIGN.md) §1 |
| 2 | requirements | what the system must do, and must never do | [REQUIREMENTS_TRACEABILITY](../REQUIREMENTS_TRACEABILITY.md) |
| 3 | data infrastructure | what the database, catalogue, documentation and keys give | [DATA_PROVENANCE](../release/DATA_PROVENANCE.md), `nl2sql/original_db/` |
| 4 | alternatives | what else could have been built | [ARCHITECTURE_DECISIONS](../ARCHITECTURE_DECISIONS.md) "Alternatives" |
| 5 | selected algorithms | what was chosen and why that one | register "Selected" |
| 6 | implementation mechanisms | the code that realises it | §4 below (file and line) |
| 7 | component evaluations | does the part work in isolation | `tests/`, E12, E13, E14 |
| 8 | end-to-end comparisons | does the whole do better than a simpler whole | E11, E15 and the two earlier independent campaigns |
| 9 | computational trade-offs | what it costs in tokens, calls, time, memory | §5 below |
| 10 | failure modes and operating conditions | where it breaks, and under what load or scope | register "Failure modes", [LIMITATIONS](../LIMITATIONS_AND_BOUNDARIES.md) |

## 2. Evidence classes

Every claim about a design decision carries exactly one primary class, and a decision usually mixes several.

| class | meaning | can it justify keeping a mechanism? | can it justify removing one? |
| --- | --- | --- | --- |
| **C** comparative empirical | live, independent, paired against an alternative, on held-out cases | yes, if the difference is distinguishable | yes |
| **D** deterministic correctness | a test or replay shows a property holds (or fails) on constructed or exposed inputs; reproducible byte for byte | for safety and correctness properties | for properties |
| **H** historical | measured on an earlier version or other data; never carried to the published one | context only | context only |
| **M** mathematical or resource constraint | arithmetic, complexity or a hard limit (a window, a deadline) | yes (a constraint is a reason) | no |
| **F** functional requirement | the system must do this regardless of accuracy | yes | no |
| **J** engineering judgement | a reasoned choice with no measurement | weakly | weakly |
| **U** unvalidated hypothesis | a belief no result supports yet | no | no |

Two rules follow. **No component is claimed to improve downstream accuracy unless class C says so**; a mechanism kept for safety, auditability or a hard constraint is justified in class D, M or F and says that it is. And **a negative or null result is a result**: it may justify disabling or simplifying a mechanism, and the register must then say so (see §6).

## 3. What the study can and cannot resolve

The independent population has 100 cases in five categories; per arm and category the samples are 10 to 40. Resolution is low: for a paired difference in a proportion on 40 cases, a 95 percent interval is about ±15 points at best. The study can show **large** differences and **cost** differences (calls, tokens, seconds, which are far less noisy than correctness); it cannot show that two systems are "equal". Every comparison is therefore reported as *a paired difference with its interval and the discordant counts*, and the wording **"not distinguishable at this resolution"** replaces "equal".

**Analysis rules, fixed before any result** (the evaluator may amend them in writing before its first run):

1. Paired by case; one run per case and arm unless repeats are scheduled; repeats of the same case are not independent and are reported as a determinism check.
2. Binary outcomes (correct publication, wrong publication, forced SQL, appropriate terminal outcome): exact McNemar on the discordant pairs, both counts shown. Cost outcomes: the paired mean difference and the ratio with a 95 percent bootstrap interval (10,000 resamples, seed fixed in the receipt).
3. A small number of **primary** comparisons per experiment (listed in each companion document); everything else is secondary and labelled so. No multiplicity adjustment is claimed for secondary comparisons; they are descriptive.
4. Campaigns are **never pooled** with the 297-request or 134-request campaigns, or with each other, and no measurement of one build is carried to another.
5. All attempts count: a failed or timed-out request is in the denominator of cost and, unless the case was never reached, of correctness.
6. Subgroups (category, explicit against implicit wording, one against several required tables) are descriptive.
7. A result that contradicts a documented choice is reported with the same prominence as one that supports it.

## 4. Decision map

For each decision the study can strengthen or weaken: its current evidence (from the register), the link that is weak, the supplementary experiment, and **what outcome would change what** (pre-registered, with the code that realises the decision).

| decision | code | currently | weak link | study | outcome → consequence |
| --- | --- | --- | --- | --- | --- |
| **ADR-01** retrieval-first context | `ContextService.retrieve` `nl2sql/retrieval/context.py:109`; budget in `ContextPolicy` | **M** (full catalogue 26,660 tokens against a 16,384-token window), **D** | none; a constraint | E12 L2 tokens | no outcome removes it; a measured token ceiling stays |
| **ADR-02** BM25 over BM25F and dense | `PlainIndex` `nl2sql/retrieval/index.py:33`; `Bm25fIndex` `:13` | **C** for BM25 against BM25F; **dense "untested"** | 7 | **E12** | dense or hybrid distinguishable better on implicit wording at token parity → record as a measured improvement and a candidate for a separately qualified build, **runtime unchanged**; not distinguishable or worse → ADR-02 strengthened |
| **ADR-03** declared-key graph | `RelationalGraph` `nl2sql/retrieval/relgraph.py:93`; `connect` `:173` | **D** exact; **C tie** for the verbose block (11/18 against 11/18) | 8 (what the graph adds as a service) | **E13** | G2 recovers required tables over G0 in the independent population → graph as a discovery service is justified in class C; no recovery → it stays justified for validation (class D) and the discovery claim is withdrawn |
| **ADR-04** progressive retrieval | `ProgressiveRetriever.gather` `nl2sql/consultation/progressive.py:65` | **C** (clause loop off), **D** | none new | E12 L2 with `progressive` | informational |
| **ADR-10** graph-validated expansion | `_bridge` `nl2sql/m20/context.py:558`, `_neighbours` `:575`, `expand_context` `:660` | **D**; "no relevance test on expansions" | 7 (relevance) | **E13** irrelevant-expansion share | a high irrelevant share is reported as a cost of recovery, with the token overhead; it is a trade-off, not a defect, unless it displaces required tables (displacement is counted) |
| **ADR-11** structured against conversational | `Consultation` `nl2sql/consultation/controller.py:56` | mixed **C** (safety yes, accuracy no) | 8 (exploratory unestablished; no tool-equipped conversational baseline) | **E15** C0 to C4 | the tool-equipped baseline C1 reaching the same safety at lower cost would weaken the case for the typed layer; the register would say which part (typing, state, contract) carries the value |
| **ADR-12** typed against unrestricted ReAct | `ModelGateway.call` `nl2sql/consultation/gateway.py:146` | **D**, **F** (bounded turns) | 8 | E11 A2 → A3, E15 | bounded turns remain justified as **M** and **F**; the accuracy claim is made only if C says so |
| **ADR-13** versioned workspace against history | `Workspace` `nl2sql/consultant/workspace.py:37`; `set_plan` `:99` | **D** only | 8 (no history-only comparison) | **E15** C2 against C3 and `state-replay` | stale artifacts presented as current by the history state, and stale proposals the boundary had to stop, are counted; **no live accuracy claim unless C shows one** |
| **ADR-15** trusted reuse | `ExecutableReuse.match` `nl2sql/knowledge/reuse.py:46`; `Consultation._reuse_verified` `controller.py:461` | **C** (4 of 4 hits, calls −50 percent, on a 7249200 campaign), **D** | 9 (workload level; natural rate unknown) | **E14** | the projection shows where reuse pays for itself as a function of the eligible share, with the measured match overhead; **no natural recurrence rate is claimed** |
| **ADR-16** literal matching | same | **D** (26/26, 35/35, 6/6, 0/19) | none | E14 environment controls | informational |
| **ADR-20** governed execution and report | `QASession.approve` `nl2sql/qa/session.py:377`; `verify_dataset` `nl2sql/consultation/verify.py:61` | **D**, **F** | 8 (live value not isolable) | E11 A1 → A2 replay | gains (wrong publications avoided) and costs (false rejections) of abstention are both counted |
| **ADR-21** deadlines and bounded reasoning | `TurnClock` `gateway.py:52`; `Consultation.send` `controller.py:120` | **D**, **M** | none | ledger and failure classes | informational |
| **ADR-22** output contract | `from_spec` `nl2sql/consultation/contract.py:40`; `projection_findings` `:97` | **D**; **C** on strict match (known limitation CORR-01) | 8 | E11 A2 → A3 on extraction | reported with the typed layer |

## 5. Computational trade-offs (complexity and measured cost)

Notation: N tables (100 here), q query terms, d embedding dimension (2048), a anchors (at most 5), T templates (66), m model calls per turn (at most 4). Measured values are single-machine, single-thread development observations (class D, exposed material) and say which command reproduces them.

| operation | complexity | measured here | note |
| --- | --- | --- | --- |
| BM25 table score (`_BM25.score`, `m20/context.py:125`) | O(N · q) (every document and query term) | retrieval P50 6.3 ms at N = 100 with the full pipeline (`retrieval-dev`) | linear in N; a postings index would make it sublinear and is not needed at N = 100 |
| dense exact search | O(N · d) plus one query encoding (a model forward pass) | about 0.03 ms at N = 100, about 0.6 ms at N = 20,000 (`scaleprobe`, d = 2048) | the cost is the encoding, not the search |
| HNSW | O(log N) per query, O(N log N) build | slower than exact up to N = 20,000 at d = 2048; build about 1.5 s at 20,000 | no benefit at this scale |
| reciprocal rank fusion | O(N log N) sort | negligible | |
| graph build | O(N + E) | 0.9 ms at N = 100, 114 ms at N = 5,000 (7,000 edges) | synthetic replication of the real structure |
| graph connect (`connect`, `relgraph.py:173`) | O(a² · (N + E)) worst case, a ≤ 5 | P50 0.8 ms at N = 100; 4.4 to 4.5 ms at N = 500 to 5,000 | copies do not connect to each other: a lower bound |
| context size | O(1) in N by budget (4,000 tokens) | the full catalogue is 26,660 tokens and grows about 266 tokens per table | the reason retrieval-first exists (M) |
| graph-assisted expansion | adds up to 6 bridge tables | +1,510 tokens mean (P95 +2,332) against no graph step, on 550 exposed cases | a cost of recovery, see [GRAPH_SERVICE_EVALUATION](GRAPH_SERVICE_EVALUATION.md) |
| consultation turn | at most m = 4 model calls, 6 retrievals, 1 repair, 240 s | the bound, not a measurement | M and F |
| template match | O(T · |request|) (one regular expression per template) | P50 0.49 ms, P95 1.8 ms at T = 66 | linear in T; at T = 10,000 the same code would take about 75 ms (extrapolation, not measured); an index would be needed |
| verification | O(rows · columns), at most 1,000 rows | milliseconds | |

## 6. What each outcome would change in the register and the guide

After the independent receipts arrive, the register and the interview guide are updated **only** where the study changes what can be said. The runtime is not changed by any outcome of this study. Planned edits, by outcome:

- A decision's *Justification* gains a line in the class that the new evidence has, with the claim id (`I-SUP-*` rows, added to the matrix by the same generator) and the sentence "not pooled with the earlier campaigns".
- An *Open limit* that the study closes is removed; one it sharpens is rewritten with the number.
- A mechanism that the study shows does not improve downstream accuracy is described as kept for safety, auditability or a constraint, **and the register says that its accuracy benefit is not established**, or "is not distinguishable from zero at this resolution". A mechanism that helps on one category and not another is described by category.
- A suspected defect the study finds in a published mechanism is recorded as a limitation, never silently fixed; the runtime changes only by a separate, authorised, separately qualified build.
- The interview guide's trade-off tables and "what I would do differently" are updated with the same numbers and labels.

## 7. Results (PENDING)

| experiment | companion | status |
| --- | --- | --- |
| E11 incremental architecture | [INCREMENTAL_ARCHITECTURE_ANALYSIS](INCREMENTAL_ARCHITECTURE_ANALYSIS.md) | PENDING the independent receipts |
| E12 retrieval alternatives | [RETRIEVAL_ALTERNATIVES](RETRIEVAL_ALTERNATIVES.md) | PENDING the independent population; development parameters set with the live embedder and frozen |
| E13 graph services | [GRAPH_SERVICE_EVALUATION](GRAPH_SERVICE_EVALUATION.md) | PENDING; deterministic development observations recorded |
| E14 workload efficiency | [WORKLOAD_EFFICIENCY_REPORT](WORKLOAD_EFFICIENCY_REPORT.md) | PENDING the live ten-case workload; deterministic replay recorded |
| E15 consultation and state | [INCREMENTAL_ARCHITECTURE_ANALYSIS](INCREMENTAL_ARCHITECTURE_ANALYSIS.md) §6 | PENDING; deterministic state scenarios recorded |
