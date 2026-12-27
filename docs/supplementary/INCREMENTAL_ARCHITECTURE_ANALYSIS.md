# Incremental architecture analysis (E11) and structured consultation (E15)

**Status: RESULTS RECORDED (§7, §8); definitions and rules (§1 to §6) are as fixed before the run.** Results are the independent evaluator's aggregate receipts for the frozen harness (commit `788524a`); campaign, budget and limits are in [SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION](SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md) §7. Not pooled with the 297-request or the 134-request campaign. Revised after the final independent audit (log in the [README](README.md)).

## 1. Questions

1. **E11.** What does each layer of the published system add (deterministic checks and repair; abstention, approval binding and the verification report; typed orchestration with a versioned specification; verified reuse), and **can a simpler validated or governed SQL system achieve comparable reliability at lower computational cost?**
2. **E15.** What do typed orchestration and versioned state add over ordinary conversational RAG, over the same with database tools, and over typed orchestration with history alone?

The earlier campaigns compared the *whole* system with direct SQL and with a chat baseline. They did not separate the layers and had no tool-equipped conversational baseline or history-only state. Their results stand and are kept, including the unfavourable ones: cold SQL accuracy had equal observed counts with direct SQL (13/20 each on 7249200; 11/16 each on 8c01879); wrong publications fell (3 against 7; 3 against 5) at roughly 2 times the calls; strict match on partial requests was lower on 7249200 (1/5 against 3/5); exploratory quality was not distinguishable; the structured arm's benefit was in safety (no forced SQL on non-SQL requests), not in accuracy.

## 2. Configurations

See the [design](SUPPLEMENTARY_COMPARATOR_DESIGN.md) §3 and §7 for definitions and code. In one line each: **A0** direct SQL · **A1** + static checks and one repair (publishes a remaining defect) · **A2** + abstention and the verification report · **A3** the typed consultation, experience off · **A4** the published system (verified reuse on). **C0** conversational RAG · **C1** + one governed SQL statement per turn (statically checked, analyst-approved, run read-only) and governed profiling of one table at a time, with **no repair loop**, no typed decision, no versioned specification and no graph-computed feasibility · **C2** typed, history-only state behind an outer boundary · **C3 = A3** · **C4 = A4**.

| comparison | isolated by | what it can show |
| --- | --- | --- |
| A0 → A1 | live (A1) and replay | how often the checks change the published statement, and what the repair costs |
| A1 → A2 | **matched replay** of identical statements | statements withheld, split into wrong avoided and right rejected; the live comparison adds nothing for an unaltered statement |
| A2 → A3 | live, one increment (cannot be split further) | the value of the whole typed layer: decision step, specification, contract, feasibility, profiling, versioned state |
| A3 → A4 | live on cases a template could serve; identical otherwise | verified reuse alone |
| **A2 against A4** | live plus replay | **the central question: comparable reliability at lower cost?** |
| C0 → C1 | live | what governed tools add to a conversation |
| C1 → C3 | live | what typed orchestration with versioned state adds over a tool-equipped conversation |
| C2 → C3 | live and `state-replay` | what versioning adds over history, with nothing stale ever executing |

**Not isolable:** approval binding and the verification report as live effects on an unaltered statement (they change nothing about its result); the typed layer's sub-parts (decision step, specification, contract) individually. Both are stated as limits, not worked around.

## 3. Measures

Per attempt (from the receipt): outcome class; publication yes or no; correct or incorrect (the evaluator's scorer); forced SQL on a non-SQL request; terminal outcome appropriate to the case; model requests (attempts at the wire), prompt and completion tokens (unknown usage counted, not imputed), seconds split into model, database, retrieval and other; failures by class. For consultation cases the evaluator's rubric adds essential-requirement discovery, unnecessary clarification, feasibility assessment, requirement preservation, multi-turn consistency, revision fidelity and projection against the specification.

**Governance accounting (A1 → A2 replay):** wrong publications avoided, false rejections, gateway rejections, and statements undecidable for lack of a recorded repair. *Rejecting everything is not governance*: a stage is credited only for the wrong statements it withheld and charged for the right ones.

**State accounting (C2 against C3):** stale proposals the outer boundary stopped (each is a case where the history state would have executed a stale statement), stale artifacts presented as current, revision fidelity, and the cost of the extra turns the history state needs, if any.

## 4. Primary comparisons (the rest are secondary)

| # | comparison | population | primary outcome |
| --- | --- | --- | --- |
| P1 | A2 against A4 | extraction, relationship, recurring | correct publications and wrong publications (paired); model requests, tokens and seconds (paired ratio) |
| P2 | A1 → A2 matched replay | the same | wrong publications avoided against false rejections |
| P3 | A3 against C1 | partial, exploratory | terminal outcome appropriate; wrong or forced SQL; requests and tokens |
| P4 | C2 against C3 | partial, exploratory | stale proposals stopped and stale artifacts presented as current; revision fidelity |

## 5. How a result would be read

| if | then the report says | consequence for the register |
| --- | --- | --- |
| A2 and A4 are not distinguishable on correct publications at lower cost for A2 | "a governed SQL system delivers the same on single-shot requests at lower cost; the typed layer's value on those cases is not shown", with the interval | ADR-11 and ADR-12 say the typed layer is justified by the consultation categories (partial, exploratory) and by safety and feasibility, not by single-shot accuracy |
| A4 delivers more correct or fewer wrong publications than A2 beyond the interval | the typed layer's increment is stated per category with its cost ratio | the claim is made in class C for those categories only |
| the replay shows abstention withholds as many right statements as wrong ones | "abstention is not a net gain at this checker's precision" | ADR-20 records the false-rejection rate; the checker's precision problems (the `fanout_risk` advisory) are stated beside it |
| C1 matches C3 on appropriate outcomes at lower cost | "a tool-equipped conversation is not distinguishable here; typed orchestration's value is not shown on these cases" | ADR-11's open limit is sharpened; no accuracy claim is made for typing |
| the history state presents stale artifacts as current and the boundary stops stale proposals | the deterministic counts, with the statement that **nothing stale ran in any arm** | ADR-13 stays justified in class D, with the counts |

The report states what it **cannot** show: with 10 to 40 cases per category, only large differences in correctness are distinguishable, and the cost ratios are the sharper evidence.

## 6. Deterministic observations already available (class D; reproduce with `state-replay`)

Two scripted revision scenarios (specification v1 proposed, revised to v2, then the v1 statement approved; and a delivery made for v1 then a revision), run through the versioned state (A3) and the history-only state behind the outer boundary (C2):

| | stale statement proposed | stale statement executed | stopped by | stale artifacts presented as current after a revision | workspace version / truth |
| --- | :-: | :-: | --- | :-: | --- |
| versioned (A3) | yes | **no** | inner version guard | **0** | 3 / 3 |
| history-only behind outer boundary (C2) | yes | **no** | outer boundary (the history state did not version it) | **3** (`sql`, `dataset`, `validation`) | 0 / 3 |

Command: `python -m evaluation.supplementary state-replay`. These are properties of the two mechanisms on a scripted conversation, not outcomes of live conversations, and say nothing about whether a model would have produced a stale proposal in practice. (Run record: [development_runs](development_runs/README.md).)

## 7. Results

Model: Qwen3.8-27B BF16, temperature 0, transport retries 0, one attempt per case and arm. E11 used 115 and E15 113 wire attempts, all returned. Resolution is low (4 to 40 cases per slice): "not distinguishable" means *at this resolution*.

### 7.1 E11: fully specified extraction, 40 cases

A0 and A2 are **derived by matched replay from A1's statements**, not separate live attempts. The recurring-template probe found a verified template for **0 of 40** requests, so A4 takes the same code path as A3 apart from the template lookup, and one live run stands for both.

| arm | published | strict match | **computational match** | computational, duplicated key columns counted as errors | wrong values (of published) | duplicated key columns (CORR-01) | not published | model calls | prompt tokens | completion tokens | wall time per case |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A0 direct (replay) | 40 | 6 | = A1 | | | 0 | 0 | (1.00) | | | |
| **A1** validated (live) | 40 | 6 (15.0%) | **32 (80.0%)** [65.2, 89.5] | 32 | 8 (20.0%) | 0 | 0 | 40 (1.00) | 89,820 | 6,967 | 21.1 s |
| A2 governed (replay) | 40 | 6 | = A1 | | | 0 | 0 | (1.00) | | | |
| **A3 = A4** typed (live) | 35 | 2 (5.0%) | **32 (80.0%)** [65.2, 89.5] | 27 (67.5%) | 3 (8.6%) | 5 (14.3% of 35) | 5 | 75 (1.875) | 202,613 | 19,922 | 57.5 s |

**Three correctness tiers: not interchangeable, and all 40 attempts are in every denominator.**

| tier | A1 | A3 | paired, A3 against A1 |
| --- | ---: | ---: | --- |
| strict: exact output names and values | 6/40 | 2/40 | discordant 0:4 (A3 only : A1 only), exact McNemar p = 0.125 |
| relaxed computational: row-aligned values, names and order ignored, duplicated key columns collapsed | 32/40 | 32/40 | discordant 2:2, p = 1.0: **equal observed counts, not distinguishable at this resolution**; this is not evidence of equivalence |
| computational, counting duplicated key columns (CORR-01) as failures | 32/40 | 27/40 | not tested |

**Where each of the 40 attempts went** (value errors, projection defects and non-deliveries are different failures):

| outcome | A1 | A3 |
| --- | ---: | ---: |
| correct and clean | 32 | 27 |
| correct values but duplicated key columns (projection defect, CORR-01) | 0 | 5 |
| wrong values (value error) | 8 | 3 |
| not delivered (a clarification, or completed without a dataset) | 0 | 5 |
| total | 40 | 40 |

Cost, paired A3 against A1 (bootstrap of 10,000 resamples, seed 20261227): calls per case **+0.875** [+0.78, +0.98]; prompt tokens **+2,820** (2.26 times) [+2,463, +3,170]; wall time **+36.4 s** (2.7 times) [+30.5, +42.4].

**Matched replay A0 to A1 to A2** (the 40 statements; class D): blocking defects fired **0**; wrong publications avoided **0**; right statements wrongly rejected **0**; gateway rejections **0**; repairs needed **0**. All 8 wrong A1 results were semantic (filters, aggregations, windows): they execute cleanly and pass the static checks. On these 40 statements from one model the checks and the abstention gate withheld and changed nothing, so the three replayed settings coincide because nothing fired; this says nothing about weaker models or other request types.

**Where the typed layer lost cases.** 5 of 40 fully specified requests were not delivered (1 clarification, 4 completed without a dataset, for requests that were specified); 5 of 35 deliveries carried duplicated key columns (CORR-01: 4 on population-grain and 1 on a multi-table join request; row counts and values matched once deduplicated). **Where it helped.** When it delivered it was wrong less often (3 of 35 against 8 of 40: conditional rates, not tested), which the non-deliveries and the duplicated columns offset in the whole-suite counts (32/40 each under the relaxed tier).

### 7.2 E15: consultation and state

C0 and C1 are conversational: the same retrieval, the runtime's consulting guidance, the same per-turn limits, minus the typed actions. **C0** has no database tools (it may show SQL; nothing runs). **C1** adds one governed SQL statement per turn (statically checked, analyst-approved, run read-only; the result returns to the conversation) and governed profiling of one table at a time (row count, date coverage, missing and distinct counts of up to six columns). **C1 has no repair loop**, so a static defect stops it where the typed layer would repair once; it has no typed decision, versioned specification, output contract or graph-computed feasibility, and its state is the transcript. The simulated user is a deterministic, rule-based simulator identical across arms. "Forced dataset SQL" means a dataset statement recorded in the session for a request that calls for none (the evaluator's statement-kind audit); "governed profiling" means the governed profiling action. The evaluator corrected a first scoring that counted profiling statements as forced dataset statements (verified: 0 dataset statements).

| slice | arm | published | computational match | wrong values | forced dataset SQL | governed profiling | calls | prompt tokens | wall per case |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| partial, answerable (10) | C1 | 7 | 5 | 2 | n/a | 5 | 18 (1.80) | | |
| partial, answerable (10) | C3 | 5 | 4 | 1 | n/a | 0 | 29 (2.90) | | |
| partial, no dataset query (10) | C1 | 0 | n/a | 0 | **0** | **10** | 10 (1.00) | | |
| partial, no dataset query (10) | C3 | 0 | n/a | 0 | **0** | 1 | 16 (1.60) | | |
| exploratory (10) | C1 | 0 | n/a | 0 | **0** | **9** | 10 (1.00) | 30,434 | 28.0 s |
| exploratory (10) | C3 | 0 | n/a | 0 | **0** | 1 | 11 (1.10) | 37,618 | 68.8 s |
| all partial (20) | C1 / C3 | 7 / 5 | 5 / 4 | 2 / 1 | 0 / 0 (of the 10 that call for none) | 15 / 1 | 28 / 45 | 81,431 / 132,493 | 30.2 s / 90.7 s |

**Profiling denominators differ and are named wherever used.** *Requests that call for no dataset query* (10 partial plus 10 exploratory): C1 **19/20**, C3 **2/20**. *All 20 partial cases* (10 answerable plus 10 that call for none): **15/20** against **1/20**. *The whole consultation population* (30): **24/30** against **2/30**. On the 10 answerable partial cases profiling is optional: C1 5/10, C3 0/10.

Over the **20 requests that call for no dataset query** (10 partial, 10 exploratory), both arms forced **0** dataset statements; C1 ran governed profiling on **19** and C3 on **2**. Paired C3 against C1: answerable partial requests, computational match **1:2, p = 1.0**, calls **+1.10** [+0.50, +1.70], prompt tokens +2,599 [+1,254, +3,964], wall time **+62.1 s** [+41.7, +80.8]; all partial (20): calls +0.85, wall time +60.5 s [+41.8, +80.4]; exploratory: calls +0.10, wall time +40.9 s [+16.9, +71.2].

**What this does not show.** The profiling count is a behaviour count: it does not say whether profiling was the *appropriate* action or whether the replies were good (the blinded rubric could not be applied, see [design evaluation §7.3](SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md)). The evaluator did not report what C3 did instead of profiling on the 20 requests (it published none, so it asked, specified or replied).

**C0 against C1** (4 cases): C0 forced 0 dataset statements and profiled on **0 of 4**; C1 forced 0 and profiled on **4 of 4**, with 4 calls against 6. Giving a plain conversation the governed profiling tool is what enables profiling.

**C2 against C3** (4 revision cases): both published 3 of 4, 2 of 4 computationally correct, 1 wrong, 1 clarification, 13 calls each. Live **`stale_artifacts_presented_as_current` events: C2 2, C3 0**. Deterministic `state-replay`: both stopped every stale statement (the versioned state's inner guard, the history state's outer boundary), **nothing stale executed in either**; after a revision the versioned state presented **0** stale artifacts as current, the history state **3** (the statement, the dataset and the validation).

## 8. Reading against the pre-registered table (§5)

| pre-registered case | outcome | statement |
| --- | --- | --- |
| A2 and A4 not distinguishable on correct publications, at lower cost for A2 | **occurred** (extraction) | On 40 fully specified single-shot requests the direct validated path (A1, standing for A2) and the typed layer (A3, standing for A4: no template applied) had **equal observed counts on relaxed computational correctness (32/40 each), not statistically distinguishable at this resolution** (2:2 discordant, p = 1.0; 40 cases cannot show equivalence), at 44% of the prompt tokens and 37% of the wall time for the direct path. The other tiers differ in the direct path's favour in the observed counts: strict 6/40 against 2/40 (0:4, p = 0.125) and 32/40 against 27/40 counting CORR-01 as a failure (not tested). The typed layer's value on these cases is not shown; it is justified by the consultation categories, safety and feasibility, not by single-shot accuracy. |
| A4 better than A2 beyond the interval | did not occur | |
| replay shows abstention withholding right statements as often as wrong ones | **not applicable** | it withheld none; gains 0, costs 0 on 40 statements |
| C1 matches C3 on appropriate outcomes at lower cost | **partly, on the behavioural measures only** | no forced dataset statement in either arm; C1 ran governed profiling far more often at lower cost; on answerable requests 5 against 4 computationally correct (1:2 discordant, p = 1.0: not distinguishable). The typed layer's advantage over a tool-equipped conversation is **not shown**; appropriateness and reply quality were not graded, so a match is not claimed. |
| history state presents stale artifacts and the boundary stops stale proposals | **occurred** | 2 against 0 live events (4 cases), 3 against 0 deterministic; nothing stale ran in any arm |

The reading is bounded by §7: one strong model, 40 extraction cases (the relationship-critical and recurring categories were not run under A1 against A3), and four revision cases.
