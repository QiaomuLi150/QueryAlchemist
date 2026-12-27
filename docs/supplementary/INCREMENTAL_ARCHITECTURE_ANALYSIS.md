# Incremental architecture analysis (E11) and structured consultation (E15)

**Status: DRAFT, results PENDING.** Definitions and rules are fixed; every results table is empty until the independent evaluator supplies aggregate receipts. Not pooled with the 297-request or the 134-request campaign.

## 1. Questions

1. **E11.** What does each layer of the published system add (deterministic checks and repair; abstention, approval binding and the verification report; typed orchestration with a versioned specification; verified reuse), and **can a simpler validated or governed SQL system achieve comparable reliability at lower computational cost?**
2. **E15.** What do typed orchestration and versioned state add over ordinary conversational RAG, over the same with database tools, and over typed orchestration with history alone?

The earlier campaigns compared the *whole* system with direct SQL and with a chat baseline. They did not separate the layers and had no tool-equipped conversational baseline or history-only state. Their results stand and are kept, including the unfavourable ones: cold SQL accuracy tied direct SQL (13/20 each on 7249200; 11/16 each on 8c01879); wrong publications fell (3 against 7; 3 against 5) at roughly 2 times the calls; strict match on partial requests was lower on 7249200 (1/5 against 3/5); exploratory quality was not distinguishable; the structured arm's benefit was in safety (no forced SQL on non-SQL requests), not in accuracy.

## 2. Configurations

See the [design](SUPPLEMENTARY_COMPARATOR_DESIGN.md) §3 and §7 for definitions and code. In one line each: **A0** direct SQL · **A1** + static checks and one repair (publishes a remaining defect) · **A2** + abstention and the verification report · **A3** the typed consultation, experience off · **A4** the published system (verified reuse on). **C0** conversational RAG · **C1** + governed SQL and profiling · **C2** typed, history-only state behind an outer boundary · **C3 = A3** · **C4 = A4**.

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

## 7. Results (PENDING)

| table | filled from |
| --- | --- |
| E11 outcome and cost by arm and category | the independent evaluator's A1, A3, A4 receipts; A0 and A2 by replay |
| E11 matched replay: A0, A1, A2 labels | `replay --arm A1` on the same receipts |
| E15 outcome and cost by comparator | C0, C1, C2 receipts; C3 and C4 are the A3 and A4 receipts on the same cases |
| E15 state accounting | C2 receipts' `events` (stale approvals stopped; artifacts presented as current) |
| determinism check | live A0 and A2 attempts against the derivation, if scheduled |
