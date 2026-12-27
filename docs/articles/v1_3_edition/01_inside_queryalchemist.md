<sub>QUERYALCHEMIST ENGINEERING SERIES · PART 1 OF 4</sub>

> [!WARNING]
> **Historical edition (v1.3.0, 2026-12-25).** This article describes the earlier seven-table consultant evaluated on a Home Credit-style synthetic sample. Its measurements belong to that version and are not evidence about the current system. The current series is in [the articles index](../README.md).


# Beyond Text-to-SQL: Building a Conversational AI Data Consultant

*When does a governed, analyst-in-the-loop system justify its complexity over a language model that writes SQL directly? A design, two evaluations, and an honest answer.*

<sub>**[Read on the web](https://qiaomuli150.github.io/QueryAlchemist/01-inside-queryalchemist.html)** · About 26 min read · [All articles](../README.md) · [Evidence trace](../EVIDENCE_TRACE.md) · [Figure notes](../FIGURES.md)</sub>

<table><tr><td>

**In short**

- **A modeling dataset is more than one query.** Population, grain, feature construction, historical windows, missing-data semantics and iterative clarification are decisions a single SQL statement hides, and errors in them are silent. [More](#the-problem-is-dataset-engineering-not-sql)
- **We separated interpretation from execution.** The model proposes typed plans; reviewed operators compile the SQL; the analyst approves the exact statement; the result is verified against the confirmed plan. [More](#the-design)
- **It delivered fewer correct datasets than direct SQL, at several times the cost.** On 308 cases the same model writing SQL directly delivered 132 and 158 correct datasets against 99 for the consultant. The consultant published fewer wrong datasets than schema-only SQL (67 against 109) but not established fewer than SQL given its own context text (78; exact p = 0.27), and part of that protection is lower publication coverage. The recorded trigger of most of its stops was a coverage or plan-validity limit of the prototype; verification withheld 3 of 87. [More](#quality-coverage-and-cost-the-308-case-run)
- **Where the complexity pays, and where it does not.** The evidence supports a narrower claim than "governance helps": it pays when a wrong dataset is costly and silent and the request is loosely worded, and costs only stops when the request is already precise. A selective design follows from this; it is proposed, not built. [More](#when-is-the-complexity-justified)

</td></tr></table>

> [!IMPORTANT]
> **The conclusion, up front.** On this evidence the governed pipeline is not justified by correct-dataset throughput: direct SQL delivered more. Where it stopped, the recorded trigger was mostly a coverage or plan-validity limit of this prototype (69 of the 87 first-scored deliver-case stops, 79%); verification or a clarification exchange ended 6 (7%). That describes where these runs ended, not what governance costs, and it makes broader operator and plan coverage the first thing to try: it might recover correct deliveries without removing a control, or might expose wrong ones that the controls must catch, and neither is established. The semantic context is a separate asset that every route should use. Because precise requests gained little from the full pipeline, a **selective** design, which spends extra process only where a request is loose, complex or costly to get wrong, is worth testing. It is proposed, not built, and nothing here validates it.

> [!NOTE]
> **Evidence note.** QueryAlchemist is a research prototype that helps a data scientist obtain a model-ready dataset from a governed relational database through conversation. Every dataset here is synthetic (a consumer-credit-style generator); nothing describes production use. Two evaluations are reported and kept apart: **E-P1** (frozen V1.2.1, 24 sealed consultations, 2026-12-22) and a **308-case question-bank run** on v1.3.0 (2026-12-24). Both were sealed and scored by automated, model-based procedures kept separate from development, which is neither human peer review nor third-party replication. This article was revised on 2026-12-25 to integrate the v1.3.0 run into the argument and again to group the consultant's stops by their recorded triggers; no measured value changed, but the token ratio was recomputed from unrounded per-run means (6.0 rather than 6.1 against schema-only SQL). Code and receipts: [repository](https://github.com/QiaomuLi150/QueryAlchemist/blob/v1.2.1-research-prototype/README.md).

<details>
<summary>Contents</summary>

- [The problem is dataset engineering, not SQL](#the-problem-is-dataset-engineering-not-sql)
- [Requirements](#requirements)
- [Alternatives we considered](#alternatives-we-considered)
- [The design](#the-design)
- [One consultation, end to end](#one-consultation-end-to-end)
- [How the design was evaluated](#how-the-design-was-evaluated)
- [E-P1: the first paired evaluation (V1.2.1)](#e-p1-the-first-paired-evaluation-v121)
- [Quality, coverage and cost: the 308-case run](#quality-coverage-and-cost-the-308-case-run)
- [How the larger experiment changed our conclusions](#how-the-larger-experiment-changed-our-conclusions)
- [Designed benefits, and what has been established](#designed-benefits-and-what-has-been-established)
- [When is the complexity justified?](#when-is-the-complexity-justified)
- [Lessons](#lessons)
- [Where the series goes next](#where-the-series-goes-next)

</details>

## The problem is dataset engineering, not SQL

A data scientist rarely asks for a query. They ask for a modeling dataset: "which of our customers might struggle to repay?" Turning that objective into training data takes decisions that one SQL statement hides, and each can be wrong without an error message.

- **Population.** Which applicants are in the table, and which are held back without an outcome label?
- **Observation grain.** One row per applicant, not per credit or per month. A join that fans out changes the grain and multiplies rows.
- **Feature construction.** "The number of bureau credits opened before the application" is an aggregation over a second table, and its filter is part of its definition.
- **Historical windows.** History has to be dated before the event it is meant to predict. A window that reaches past the application leaks the future into the training data.
- **Missing-data semantics.** An applicant with no bureau credits has no rows to count. Whether the feature is NULL or 0 is a decision, and the request has to make it.
- **Iterative clarification.** A request is rarely complete the first time. The system has to ask, take the answer, let the analyst revise, and treat everything built on the old reading as stale.

Text-to-SQL systems are judged on whether they turn a question over a database into the right SQL; the public benchmarks evaluate exactly that task [R3, R4, R5], and production descriptions add intent detection, table selection and curated metadata ahead of generation [R1, R28]. A dataset request adds the six decisions above, and its errors do not announce themselves: the statement runs, the rows come back, and nothing says that the grain changed, that a window leaked or that a zero became a NULL.

The consequence is a different unit of work. The thing the analyst and the system must agree on is the *dataset specification*; SQL is one rendering of it. A single-turn interface has nowhere to hold that specification across turns, to ask about what is ambiguous before computing, or to mark earlier work stale when a requirement changes.

## Requirements

We wrote down what such a system would have to do before choosing a design, and we separate what the prototype implements and tests from what remains aspirational.

| Requirement | Why it matters | Status in the prototype |
|---|---|---|
| Domain-aware data discovery | The model must see real relations, keys and domain conventions | implemented: authorized catalogue plus a reviewed semantic layer |
| Iterative clarification | Requests are incomplete | implemented; clarification gates are lexical (known limitation) |
| Structured population and feature definitions | Code must be able to read the definition | implemented: typed plan with the analyst's quoted words per column |
| Revision with dependency invalidation | A changed requirement must make earlier work stale | implemented for typed period edits; other revisions re-plan ([Article 4](https://qiaomuli150.github.io/QueryAlchemist/04-versioned-intent-contracts.html)) |
| SQL generation, review and approval | The thing approved must be the thing that runs | implemented: exact-statement, single-use approval |
| Governed execution and computational verification | No unapproved reads; no unchecked delivery | implemented and evaluated |
| Reproducible delivery | The dataset must be regenerable and explicable | implemented: `dataset.csv`, `query.sql`, `specification.json` |
| Semantic reliability | The delivered dataset is the one the analyst meant | **not met** on the 308-case bank (see below) |
| Authorization and execution integrity | The model must not enlarge what the analyst may read | implemented, audited; the principal is configured, not authenticated |
| Resource efficiency, data-volume scalability, concurrent workloads, failure containment | A service must be affordable and stay up | measured in [Articles 2 and 3](https://qiaomuli150.github.io/QueryAlchemist/02-scaling-the-data-plane.html); no service-wide admission control, no restart recovery |

Two things about this list shaped the design. Semantic reliability cannot be checked by code alone, because only the analyst knows what they meant. And authorization is a property of the execution path, not of the model, which is why the model is kept off that path.

## Alternatives we considered

| Design | What it gets right | What it leaves open | What the 308-case run measured |
|---|---|---|---|
| **Direct text-to-SQL with an execution check** | Cheapest, fastest, strong when the request is precise. It is our comparator | No place for an evolving definition; silent semantic errors; no approval step | schema only: 132 correct datasets delivered, 109 wrong publications |
| **Direct SQL with a rich semantic prompt** (catalogue, definitions, conventions) | Captures most of what the domain knowledge adds, at low cost | Same: one statement, no approval or verification | with the consultant's context: 158 delivered, 78 wrong |
| **A metrics layer** [R16] | Measures are defined once; SQL is generated from them | Covers recurring measures, not one-off dataset definitions; complements rather than replaces the rest | not evaluated |
| **Autonomous agentic pipeline** | Handles open-ended tasks | Cost and compounding error grow with autonomy [R20, R21]; harder to bound what runs | not evaluated |
| **Governed consultation** (this system) | Interpretation and execution are separate; a person approves the exact statement; delivery is checked and traceable | More stages, more stopping points, more cost; reach limited to the operator vocabulary | 99 delivered, 67 wrong, 89 unsuccessful stops (corrected scoring) |

We chose the last knowing it adds stages and cost. The first two are measured against it below, which is the point of building the comparison.

## The design

<p align="center"><img src="../figures/article1/a1_architecture_article.png" alt="QueryAlchemist system architecture"></p>

**Figure 1. Where the model's judgement stops and deterministic code starts.** *Design diagram: no measurement.* Only the confirmed contract passes from interpretation to execution; the model writes none of the SQL on the delivery path. Conditions: design as implemented in the frozen runtime V1.2.1 (commit fdd33505765e).

**Conversation.** The model proposes one typed action per call (ask, propose or revise a plan, write guidance). A model reply is never executed.

**Authorized catalogue and semantic context.** The model sees only the relations and columns the analyst's principal is authorized for, together with a reviewed semantic layer: relationships, observation grain, temporal conventions and missing-value rules. At session start the application takes a bounded set of `SELECT DISTINCT ... LIMIT` samples (46 reads per session in the evaluation) so plans can name real values; they sit outside the approval gate and are reported separately throughout this series. We kept the full authorized catalogue as context rather than adopting retrieval: retrieval raised table recall offline but did not raise end-to-end accuracy ([ADR-0007](../../adr/0007-context-full-schema-default.md)).

**Structured planning and the versioned contract.** The plan is a typed object: a population, a row grain and, per column, its sources, aggregation, filters, how two columns combine, and a `basis` that quotes the analyst's own words. The *plan version* advances whenever the plan changes; the *confirmed intent version* advances only when the analyst confirms a revision. [Article 4](https://qiaomuli150.github.io/QueryAlchemist/04-versioned-intent-contracts.html) is about why this distinction exists.

**Deterministic compilation, approval, execution.** Reviewed operators write the statement. The analyst sees the exact SQL and the conditions it applies. The approval is bound to that SQL, the analyst's data access and the session, expires, and works once. The statement runs as a read-only role with a timeout and a row limit.

**Verification and delivery.** Delivered rows are checked against the plan (completeness, columns, grain, population, timing of history, lineage, ranges, recomputation of derived columns). A failed check withholds the result. The analyst receives the dataset, the SQL and the specification.

### Why interpretation and execution are separate

The jobs need different properties: interpretation needs flexibility and tolerates errors a person can see; execution must be reproducible and cannot tolerate silent error. The separation gives a trust boundary that can be stated and tested. Guidance on excessive agency recommends limiting what an LLM component can call and requiring human approval for high-impact actions [R19]; here the model has no execution capability, and the thing a person approves is the statement that will run. The price is expressive power: the system reaches only as far as its operator vocabulary, and a request it cannot express has no exact representation.

### Semantic context is an engineering asset

The 308-case run (below) measured what the context layer is worth independently of the pipeline. The same model, writing SQL directly, went from 184 to 210 correct outcomes and from 109 to 78 wrong publications when given the consultant's catalogue and semantics text. Context alone removed 31 wrong publications from direct SQL (109 to 78); the consultant's count is 42 below schema-only SQL (67 against 109). Most of the observed protection is therefore available without the pipeline, which makes the semantic layer an artifact that needs an owner, versioning and regression tests like any other.

### Human-in-the-loop governance

A person reviews the plan, approves the statement and can edit typed parameters. The design intent is that the analyst's attention goes where a model cannot help: whether the definition says what they meant. What the evaluations measured is narrower, because the analyst was scripted. Its policy (approve everything the consultant plans) means the results show what happens when a human *always approves*, not what a careful reviewer would catch. Analyst effort, catch rate and time were not measured.

## One consultation, end to end

<p align="center"><img src="../figures/article1/a1_consultation_trace.png" alt="One consultation from objective to exported dataset"></p>

**Figure 2. One consultation, end to end.** *Scripted model, synthetic data.* Each requested column can be followed from the analyst's words through the plan and the compiled SQL to the delivered file, and the verification message states its own limit. Conditions: the shipped scripted walk-through, synthetic fixture of 3,000 applicants plus 300 held aside, four scripted model requests. Tested range: one consultation (illustration).

The model in this walk-through is a script that replays fixed replies, so it shows what the application does with a proposal, not how a real model would propose one. The analyst asks: "Which of our customers might struggle to repay? Give me, for each applicant, the income and the number of bureau credits opened more than 365 days before the application." The application offers two options, a descriptive dataset and a forecasting dataset. The scripted model called the forecasting option feasible; a check in code against the catalogue overrides it, because the data holds only times relative to each application. This is the smallest example of the division of labour: the model's opinion is an input and the code has the last word.

The plan binds each requested column to the analyst's words, and reviewed operators write the statement after the analyst confirms the plan. The recorded plan column and the recorded SQL for this consultation, and its first two screens (Figures 3 and 4), are collapsed below; the [application walkthrough](../../demo/APPLICATION_WALKTHROUGH.md) has the full sequence.

<details>
<summary>The recorded plan column and the SQL statement</summary>

The second column, abridged from the recorded plan:

```json
{
  "name": "n_credits",
  "definition": "number of bureau credits, 0 if none",
  "sources": ["hc.bureau.sk_id_bureau"],
  "aggregation": "count",
  "when_no_rows": "zero",
  "filters": [{"column": "hc.bureau.days_credit", "op": "<", "values": ["-365"]}],
  "basis": {"quote": "the number of bureau credits opened more than 365 days before the application"}
}
```

The recorded statement, with line breaks added for reading:

```sql
SELECT a.sk_id_curr, a.amt_income_total AS income, CASE WHEN f1.present IS NULL THEN 0 ELSE f1.v END AS n_credits
  FROM (SELECT * FROM hc.application) AS a
  LEFT JOIN (SELECT x.sk_id_curr AS k, 1 AS present, count(x.sk_id_bureau) AS v
  FROM hc.bureau AS x
  WHERE x.sk_id_curr IN (SELECT a.sk_id_curr FROM hc.application AS a WHERE TRUE)
  AND x.days_credit < -365
  GROUP BY x.sk_id_curr) AS f1
  ON f1.k = a.sk_id_curr;
```

</details>

<details>
<summary>Figures 3 and 4: the plan and the SQL review (screens of the same consultation)</summary>

<p align="center"><img src="../figures/article1/shot_a02_structured_specification.png" alt="Screenshot: the dataset plan with the analyst's own words beside each column"></p>

**Figure 3. The plan the analyst reviews before any SQL exists.** *Scripted model, synthetic data, real application screen.* Each requested item is listed with the words the analyst wrote and the plan element that implements it.

<p align="center"><img src="../figures/article1/shot_a03_sql_review_and_approval.png" alt="Screenshot: the exact SQL statement and the approval bound to it"></p>

**Figure 4. The statement and the approval bound to it.** *Scripted model, synthetic data, real application screen.* The conditions the statement applies are listed, no model wrote the SQL, and the approval identifier is bound to this statement, the analyst's data access and the session. Conditions: long statements scroll sideways.

</details>

The approval is bound to the exact statement. It runs once, read-only, and the page reports 3,300 rows by 3 columns with 12 of 12 checks passed. The application then says something unusual for a software tool: *the checks do not show that the definitions match what you meant.*

<p align="center"><img src="../figures/article1/shot_a04_dataset_and_verification.png" alt="Screenshot: the published dataset and its checks"></p>

**Figure 5. The published dataset, its checks and what they do not show.** *Scripted model, synthetic data, real application screen.* 12 of 12 checks passed, and the application states that the checks do not show that the definitions match what the analyst meant. Conditions: the check table scrolls. Unit: 3,300 rows, 3 columns.

That sentence is the honest statement of what verification is: it compares the delivered data with the plan the analyst confirmed. Whether the plan says what the analyst meant is a different question, to which [Article 4](https://qiaomuli150.github.io/QueryAlchemist/04-versioned-intent-contracts.html) is devoted. The whole consultation used 4 scripted model requests (the proposal, the plan, the requirement check and, after publication, the guidance text).

## How the design was evaluated

We wanted evaluations that could embarrass the design, so reviewers working separately from the implementation wrote and sealed both before execution. They answer different questions and are never pooled.

| | **E-P1** | **308-case question bank** |
|---|---|---|
| Application | frozen V1.2.1 | v1.3.0 (`main`, commit `cc1b31b`) |
| Model | Qwen3.8-27B-INT4 | Qwen3.8-27B BF16 |
| Cases | 24 consultations (20 supported, 4 unsupported), one run per case and arm | 308 cases, one run per case and arm, 924 runs |
| Arms | application (A0); direct SQL (A1) | application (A0); direct SQL from the schema (B); direct SQL with the consultant's context (B+ctx) |
| Database | 20,000 labelled and 2,000 unlabelled synthetic applicants | the same fixture family (seed 22), 20,000 and 2,000 |
| Analyst | scripted: neutral answers, confirms the plan, never edits | scripted: answers the ambiguity slot, approves everything planned |
| Question | does the application deliver more correct datasets than the same model writing SQL? | the same, at larger scale, and separating context from orchestration |

In both, a *correct delivery* is a published dataset equal to a held-out reference; an *incomplete* run or *stop* publishes nothing; an *incorrect* or *wrong* publication differs from the reference. Both use exact paired tests. Neither measured a human analyst.

## E-P1: the first paired evaluation (V1.2.1)

On the 20 supported consultations the direct text-to-SQL comparator delivered a dataset equal to the held-out reference in 19. The governed application delivered 14 (exact 95% interval 0.46 to 0.88, against 0.75 to 1.00). Each arm published exactly 1 wrong dataset among its 24 runs. The paired test did not reach significance (exact two-sided p = 0.125: the application alone was correct in 1 consultation and the comparator alone in 6), so **E-P1 establishes neither the superiority nor the equivalence of either arm.**

<p align="center"><img src="../figures/article1/a1_fig8_outcomes.png" alt="Outcome of every run and cost per supported case, governed application versus direct text-to-SQL" width="683"></p>

**Figure 6. Paired evaluation (E-P1): outcome of every run and cost per supported case.** *Live end-to-end workflows.* 14 of 20 against 19 of 20 correct deliveries, 1 incorrect publication in each arm, discordant consultations 1 against 6 (exact p = 0.125); the application used more calls, tokens and time per case. Conditions: same model, temperature 0, one run per case and arm, synthetic fixture of 20,000 applicants, shared GPU. Unit: outcome per run; cost per supported case. Tested range: 24 consultations (20 supported, 4 unsupported).

The comparator's one wrong dataset shows the problem's shape: for applicants with no credit-card rows it returned NULL where the request asked for 0 (consultation M02), and nothing in that arm had a place to notice. The application's 5 incomplete runs stopped at different places: 3 at plan validation, 1 at SQL generation, 1 withheld by verification on a sign check. A safe stop is not free: the run has spent its calls and the analyst has spent a consultation and has no dataset.

**Cost.** The application spent more of everything; the largest gap is completion tokens, because its calls produce and judge a structured plan while the comparator emits a short statement.

| per supported consultation (n = 20) | governed application | direct text-to-SQL | ratio, 20 supported | ratio, all 24 runs |
|---|---:|---:|---:|---:|
| model calls | 3.25 | 1.20 | 2.71 | 2.25 |
| prompt tokens | 14,830 | 6,598 | 2.25 | 2.01 |
| completion tokens | 2,209 | 112 | 19.80 | 15.57 |
| inference seconds | 100.9 | 8.6 | 11.71 | 9.40 |
| wall time, ratio only | | | 5.21 | 4.47 |

Wall time per correct dataset was 133.8 s for the application and 23.4 s for the comparator conditional on a delivery succeeding, and 174.5 s and 24.7 s counting every supported consultation. The absolute times describe the shared GPU, not the design.

**Why it completed fewer.** We offered reasons consistent with the record but ran no experiment to separate them: more stages mean more places to stop, and the scripted user never edits a plan, so 14 of 20 is an *unassisted* figure; the workload gives exact column names and conditions in nearly SQL terms, which suits translation; the comparator's prompt tells the model to check arithmetic operators, join fan-out and NULL versus 0, error classes earlier versions of the application had shown. Disclosed asymmetries run both ways: the application received far more iterative engineering than the comparator's single prompt.

E-P1 left an open question: was the comparator ahead because direct translation suits the workload, or because it had better context? The 308-case run was designed to answer it.

## Quality, coverage and cost: the 308-case run

Three arms answered a 308-case question bank (a sealed split of 222 cases was run once): the consultant, the same model writing SQL from the schema alone (about 1.4k prompt tokens), and the same model given the consultant's catalogue and semantics text (about 5.3k). The scripted analyst on the first run left 33 consultant flows unfinished (it never chose between offered options and never approved a side query); completing them is a **harness correction**, not a new sealed result. We report both versions. Every denominator below is all 308 cases unless stated.

| Outcome (308 cases) | Consultant, first scored | Consultant, corrected | Direct SQL | Direct SQL + context |
|---|---:|---:|---:|---:|
| Correct outcomes (delivered or rightly stopped) | 150 | 144 | 184 | 210 |
| ↳ Correct datasets delivered | 97 | 99 | 132 | 158 |
| ↳ Correctly stopped | 53 | 45 | 52 | 52 |
| Stopped where a dataset was expected | 104 | 89 | 12 | 10 |
| Wrong datasets published | 47 | 67 | 109 | 78 |
| Right data, required question not asked | 7 | 8 | 3 | 10 |
| Publication coverage (published ÷ 308) | 49.0% | 56.5% | 79.2% | 79.9% |
| Wrong share of published datasets | 31.1% | 38.5% | 44.7% | 31.7% |

*Correct outcomes* and *correct dataset deliveries* are different counts: a correct stop is a correct outcome and delivers nothing. Coverage and the wrong share are arithmetic on these counts (formulas in the [derived-metrics note](../../evidence/DERIVED_METRICS_QB_V130.md)); a published dataset is a delivery, a clarification miss or a wrong publication.

<p align="center"><img src="../../../figures/editorial/fig11_quality_coverage_cost.png" alt="Publication coverage, correct deliveries and wrong share of published datasets, by arm" width="430"></p>

**Figure 7. Quality, coverage and what was published.** *Live end-to-end, v1.3.0, 308 cases.* After correction the consultant published the fewest datasets (56.5% of cases); 38.5% of what it published was wrong, against 44.7% for schema-only SQL and 31.7% for SQL with context. Conditions: one model, one run per case, scripted analyst, synthetic data. Unit: share of cases, or share of published datasets. The wrong share compares different published subsets and is descriptive.

**What the numbers say, favourable and unfavourable alike.**

- The governed architecture delivered **fewer correct datasets than both direct alternatives**: 99 against 132 and 158. On the sealed split's 148 paired deliver cases the direct arms were ahead (exact p = 0.023 against schema-only SQL, p < 0.0001 against SQL with context); the correction does not change those tests.
- It published **fewer wrong datasets than schema-only SQL**: 67 against 109, a paired difference of −13.6 points (95% interval −19.7 to −7.2).
- A wrong-publication advantage **over SQL given the same context was not established**: 67 against 78, −3.6 points (interval −9.4 to +2.3, exact p = 0.27). As first scored the gap was −10.1 points; the harness correction removed most of it.
- **Some of the reduction in wrong publications accompanies lower coverage.** The consultant stopped on 89 cases where a dataset was expected, against 12 and 10. As first scored, it stopped on 87 deliver cases; on those same cases schema-only SQL was correct in 49 and wrong in 37, and SQL with context was correct in 56 and wrong in 30. So 56% to 64% of the consultant's stops gave up an answer a direct arm got right, and 34% to 43% avoided a wrong publication. What the stops' recorded triggers were is a separate question, answered below: mostly coverage or plan validity.
- **The conditional comparison does not favour the consultant.** The wrong share of what each arm published is 38.5%, 44.7% and 31.7%. These rates compare different subsets and are descriptive, not causal. They give no sign that the datasets the consultant does publish are more likely to be right than those of SQL with context; the comparison is descriptive.
- **Semantic context substantially improved direct SQL**: correct outcomes 184 to 210 (+14.1% relative), wrong publications 109 to 78 (−28.4%).
- **The experiment does not isolate causes.** It does not decompose the effect of context from the effect of orchestration; B+ctx has the consultant's context but not its typed plan, approval or verification.

**Where it lost and where it did not.** On precisely worded requests the direct arms were near-perfect (as first scored, of 104 specification-worded cases: B 96, B+ctx 100 correct, the consultant 53 with 45 stops). On loosely worded "analyst" requests the direct arms mostly published a plausible dataset that meant something else (wrong publications of 204: B 101, B+ctx 74, the consultant 41, as first scored; per-wording rows after the correction were not published). The consultant's biggest losses were division and ratio requests: 1 of 25 division-word cases correct, against 15 and 17, mostly because the compiler cannot express a row-level quotient. Its caution paid in month-0 leakage (0 wrong publications against 6 and 6), mixed null rules (1 against 7 and 7) and revisions.

**Resource cost (as first scored; means over the 308 per-run records).** The consultant used 15,894 tokens and 108 s of wall time per case, against 2,648 tokens and 16 s for schema-only SQL and 7,903 tokens and 15 s with context. That is 6.0 and 2.0 times the tokens and 6.8 and 7.2 times the seconds (ratios of the unrounded means; the rounded 15.9k, 2.6k and 7.9k give 6.1 and 2.0). Per correct outcome the consultant used 32.6k tokens and 222 s against 4.4k and 27 s and 11.6k and 22 s. The servers were shared, so the seconds are indicative. The deployment implication is plain: a governed consultation costs minutes of inference per dataset and should be reserved for requests where the extra controls are worth it.

### Why the consultant stopped: the recorded triggers

Unsuccessful stops are task failures, and they are not all one thing. The 87 first-scored stops on *deliver* cases (the 89 corrected stops over all case types also include 10 on *clarify* cases) fall into three groups by the trigger recorded in each run's trace (details and the rule: [stop causes](../../evidence/STOP_CAUSES_QB_V130.md)). The groups label where each run ended in this implementation; they are not a causal decomposition, and they do not separate what governance costs from what the prototype cannot yet do.

| Recorded trigger | Runs of 87 | What happened |
|---|---:|---|
| **Coverage- or plan-validity-related** | 69 (79%) | the compiler refused a column its operators cannot express (21); the plan was rejected after one repair, mostly a filter with no value (29); the requirement check found the plan did not cover the request (16); operators failed (3) |
| **Verification- or clarification-related** | 6 (7%) | verification withheld the executed rows (3, all one sign check); a clarification exchange ended without a plan (3) |
| **Harness- or token-budget-related** | 12 (14%) | the scripted analyst left a flow unfinished (8; re-run in the correction); the 3,000-token cap cut a plan off (4) |

Three points of care. The three verification withholds are real verification (the statement ran and the rows were then withheld) and all three were one sign check, whose root cause is an operator limitation: the control did its job on a defect the prototype has, and three runs of one check say little about how often verification would withhold in another implementation. None of the 87 was an approval refusal, because the scripted analyst approves everything. And the classification is by the recorded trigger: the 16 requirement-check stops were not audited for false holds.

**Overhead and failures are different quantities.** The extra calls, tokens and seconds of a consultation (about 6.0 times the tokens and 6.8 times the seconds of schema-only SQL, above) are measured on every run, stopped or not. An unsuccessful stop is a task failure. This classification attributes neither to the other, so it says nothing about how much of the overhead the controls account for. What it does show is where these runs ended: for 79% the recorded trigger was a coverage or plan-validity limit. That is a hypothesis-generating result, not an established one: broader operator coverage, more tolerant plan validation and a larger completion budget might recover some correct deliveries without removing a control, and might convert some stops that avoided a wrong dataset into wrong publications that approval and verification would then have to catch. Which effect dominates has not been tested; it needs a fresh bank.

## How the larger experiment changed our conclusions

Before the 308-case run, E-P1 let us write that the evidence established neither superiority nor equivalence. That was the correct reading of 20 cases, and the 308-case run replaced it:

1. **The direction E-P1 could not establish now holds on this bank.** Direct SQL delivers more correct datasets.
2. **"Fewer wrong publications" splits in two.** It holds against schema-only SQL and does not hold against SQL with context. The earlier suspicion that the comparator's informative prompt explained its E-P1 lead was partly right: context, available to the direct arm, accounts for much of the protection.
3. **The cost of a stop became visible.** In E-P1 the application's 5 incomplete runs looked like a footnote; at 308 cases, stops are 29% of cases and the main reason for lower delivery. Their recorded triggers were mostly coverage or plan-validity limits (above).
4. **The loss concentrates.** Division and ratio words, sign and negation, and per-row quotients account for much of the gap, so the remedy is operator coverage, not more pipeline.

What did not change: the pipeline's value is not measured in correct deliveries alone. The consultant's checks, approval binding and traceable specification are properties the direct arms do not have, and none of the three evaluations measured what they are worth to an analyst.

## Designed benefits, and what has been established

| Designed property | How it is meant to work | What has been established | Evidence class |
|---|---|---|---|
| The model writes none of the delivery SQL | reviewed operators compile the plan | by construction in the code (default configuration); the delivery page states which route produced the statement | code review |
| An approval runs exactly one statement, once | digest bound to SQL, access and session; single use | 96 of 96 double-approval attempts executed once (scripted model); replay refusal is also a unit test | scripted model, offline |
| No read outside the principal's authorization | read-only role; authorized relations only | 0 unauthorized reads after session start in the paired evaluation; 0 in 7,713 audited reads in the scripted control-plane runs (pooled reconciliation) | live and scripted |
| Verification stops a wrong dataset | recompute from the plan's structured fields, withhold on failure | one run withheld on a sign check; one wrong dataset published as verified; so it checks computation, not intent | live end to end |
| Less effort or time for the analyst | fewer silent errors, reproducible specification | not measured | none |
| More correct datasets than direct text-to-SQL | not a design goal we can claim | not established in E-P1 (14 of 20 against 19, p = 0.125); the opposite on 308 cases: 99 against 132 and 158 | live end to end |
| Fewer wrong datasets published than direct text-to-SQL | fewer silent errors | against schema-only SQL, yes (67 against 109); against SQL with context, not established (67 against 78, exact p = 0.27); not in E-P1 (1 against 1) | live end to end |
| The delivered dataset is what the analyst meant | confirmed contract, versioned intent | not established; the E-P1 incorrect publication is exactly this gap | live end to end |

### The eight design decisions in detail

The README states each decision in one line. Here each comes with its benefit, its cost and when the alternative is better, and what the evidence established. None is claimed to be universally better. The numbers are from the 308-case run (v1.3.0, live model) unless another record is named; "first scored" means the pre-registered scoring (see the [terms](../../evidence/DERIVED_METRICS_QB_V130.md#terms)).

1. **Conversational planning (over single-turn SQL)**
   - *Benefit:* Ambiguity surfaces before computing; the definition persists and can be revised
   - *Cost, and when the alternative is better:* Extra calls and stopping points. Single-turn wins when the request is already precise
   - *What the evidence established:* Precisely worded requests: direct SQL 96 and 100 of 104 correct. Loosely worded: direct SQL published a wrong dataset in 101 and 74 of 204 cases, the consultant in 41 (all first scored; per-wording results after the correction are not published)

2. **Typed plans and reviewed operators (over free SQL)**
   - *Benefit:* A defect locates to a stage; the analyst edits a structure
   - *Cost, and when the alternative is better:* Limited coverage. Free SQL wins outside the operator vocabulary
   - *What the evidence established:* 1 of 25 division-word cases correct. The recorded trigger of 69 of the 87 first-scored deliver-case stops was coverage or plan validity ([triggers](#why-the-consultant-stopped-the-recorded-triggers))

3. **Semantic context (over schema-only prompts)**
   - *Benefit:* Large gain, and **separable from orchestration**: the direct-SQL arm could use the same context
   - *Cost, and when the alternative is better:* Needs an owner, versioning and regression tests
   - *What the evidence established:* Direct SQL: 184 → 210 correct outcomes, 109 → 78 wrong publications. Context alone removed 31 wrong publications; the experiment does not separate context from orchestration

4. **Full authorized catalogue (over adaptive retrieval)**
   - *Benefit:* No retrieval error
   - *Cost, and when the alternative is better:* Prompt size; retrieval may be needed for much larger schemas
   - *What the evidence established:* [ADR-0007](../../adr/0007-context-full-schema-default.md): table recall rose offline, end-to-end accuracy did not

5. **Human approval (over autonomous execution)**
   - *Benefit:* The approved statement is the one that runs
   - *Cost, and when the alternative is better:* Analyst time (unmeasured). Approval confirms the statement, not that the plan matches intent. Autonomy may suit low-risk reads
   - *What the evidence established:* The benchmark analyst approved everything: of 47 first-scored wrong publications, 11 followed a real caution, 19 only a notice, 17 were silent. Whether a human would catch them was not measured ([ADR-0002](../../adr/0002-approval-bound-gateway.md), [0009](../../adr/0009-release-scope-analyst-assisted.md))

6. **Deterministic verification (over model-only checks)**
   - *Benefit:* Not subject to the generator's blind spot
   - *Cost, and when the alternative is better:* Checks the plan, not intent. A model checker may still be wanted for what code cannot decide
   - *What the evidence established:* A model-based checker both blocked correct and accepted wrong definitions ([ADR-0006](../../adr/0006-narrow-checking-no-repair-loop.md)); a ratio published as a product passed 13 of 13 checks ([Article 4](https://qiaomuli150.github.io/QueryAlchemist/04-versioned-intent-contracts.html))

7. **Fail closed (over best effort)**
   - *Benefit:* No unchecked data delivered
   - *Cost, and when the alternative is better:* Withholds some correct data. Best effort wins where a partial answer is acceptable
   - *What the evidence established:* 0 wrong publications under injected database faults. **Verification withheld 3 of the 87 first-scored stops**; the recorded trigger of most stops was coverage or plan validity, so these runs do not show what fail-closed verification costs

8. **Concurrent inference (over sequential)**
   - *Benefit:* More completed work per minute
   - *Cost, and when the alternative is better:* Slower individual calls
   - *What the evidence established:* 3.71× at 8 in flight; median call 31.0 → 46.0 s (V1.2.1, 20 consultations per level)

## When is the complexity justified?

Taking the evidence at face value, a governed conversational pipeline is **not justified by correct-dataset throughput**: on both evaluations the direct arms delivered more. Its case rests on other properties, and the evaluation says when they matter:

- **A wrong dataset is expensive and silent**, so that withholding some answers is worth losing others. As first scored, the consultant's stops on deliver cases gave up a correct answer in 56% to 64% of them and avoided a wrong publication in 34% to 43%. Whether that trade is good depends on the cost of each error, which no experiment here measured. And because the recorded trigger of 79% of those stops was a coverage or plan-validity limit, the trade the experiment shows is mostly between *this prototype's coverage* and wrong publications; it does not isolate what the controls themselves cost.
- **Requests are loosely worded.** This is where the direct arms did worst. On precise requests the pipeline mostly added stops.
- **A person will actually review a plan and approve a statement.** The design's controls only work through that person, and our analyst was a script.
- **Audit, authorization and reproducibility are requirements**, not features: exact-statement approval, a specification export and a bounded read path are things direct SQL does not provide.
- **The semantic context is maintained.** It was the largest single lever in the data, and direct SQL can use it too.

Keep three things apart when deciding. **Processing overhead** (the extra calls, tokens and seconds of every consultation) is measured: 6.0 times the tokens and 6.8 times the seconds of schema-only SQL. **Unsuccessful stops** are task failures: 89 of 308 cases after the correction. And the **recorded triggers** of those stops were mostly an immature operator vocabulary, which, if reduced, would change the comparison with direct SQL in a way we have not measured; verification- or clarification-related triggers were few (6 of 87) and too few to generalize from.

It is the wrong choice when the request is already a query, when a wrong answer is cheap to detect, or when nobody will review: autonomy and orchestration bring cost and compounding error [R20] and multi-step systems use many times the tokens of one call [R21], as our own cost ratios confirm. A fair statement of our position is that orchestration should be earned per request, not applied to every one.

### A proposed direction: selective orchestration

**This is a proposal. It is not implemented, and its superiority has not been demonstrated.** The wording split suggests a router that applies different amounts of process to different requests:

- **Precisely specified, low-risk requests** take a short path: compile, show the exact statement, execute, verify, with no additional clarification rounds.
- **Ambiguous objectives** receive clarification before any plan is built.
- **High-risk or complex definitions** (ratios, windows, revisions, anything near an unsupported operator) receive stronger review: the words and the operation shown side by side, and a stop if the operator is not representable.
- **Every route keeps the same authorization and execution controls.** The approval gate, the read-only role and the audit are not optional on the short path.

The honest comparison for it is not against schema-only SQL. It is against direct SQL with the same context *under the same governance controls*, on a fresh bank, with the correct-delivery rate and the wrong share of published datasets reported together. If the selective design does not beat context-enriched direct SQL with approval and verification added, the simpler system wins.

## Lessons

- **Compare with the simplest strong baseline before explaining the design.** Twice it changed what we could say.
- **Separate the effect of context from the effect of orchestration.** They arrive together in a pipeline, and they are not the same thing. B+ctx exists because E-P1 could not tell them apart.
- **Report coverage with every error rate.** A system that stops more will look safer unless you also say what it answered. Conditional rates compare different subsets; report them as descriptions.
- **Report incomplete and incorrect separately, and design and measure the recovery path.** A fixed pipeline multiplies stopping points, and an unassisted score hides whether a person can get past them.
- **Give "verified" a subject.** Our checks verify the computation of the confirmed plan; the one wrong dataset E-P1 published passed them.
- **Keep the correction next to the original.** Our scripted analyst left 33 flows unfinished; the pre-registered result and the corrected one are both in the record, and the correction made the consultant's numbers worse.

## Where the series goes next

The path from compiled statement to delivered file has its own cost and limits ([Article 2](https://qiaomuli150.github.io/QueryAlchemist/02-scaling-the-data-plane.html)). Scaling the whole system is three measurements with three denominators ([Article 3](https://qiaomuli150.github.io/QueryAlchemist/03-high-concurrency-llm-analytics.html)). How a dataset can pass every check and still not be what was meant is the subject of [Article 4](https://qiaomuli150.github.io/QueryAlchemist/04-versioned-intent-contracts.html). What a deployment would still need is in the [production-readiness document](../../PRODUCTION_READINESS.md). The full 308-case statistics, harness correction and limits are in the [question-bank evaluation](../../evaluation/QUESTION_BANK_EVALUATION_V130.md); the E-P1 result document is [here](https://github.com/QiaomuLi150/QueryAlchemist/blob/v1.2.1-research-prototype/evaluation/evidence/live/ep1/attempt2/EP1_LIVE_RESULT.md).

## References

- [R1] J. Johnson, C. Busch, A. Khune. QueryGPT: Natural language to SQL using generative AI. Uber Engineering, 2024. <https://www.uber.com/blog/query-gpt/> (full page read).
- [R3] T. Yu et al. Spider: a large-scale human-labeled dataset for complex and cross-domain semantic parsing and text-to-SQL. <https://arxiv.org/abs/1809.08887> (abstract only; used only for what the abstract says).
- [R4] J. Li et al. Can LLM already serve as a database interface? A big bench for large-scale database grounded text-to-SQLs. <https://arxiv.org/abs/2305.03111> (abstract only).
- [R5] F. Lei et al. Spider 2.0: evaluating language models on real-world enterprise text-to-SQL workflows. <https://arxiv.org/abs/2411.07763> (abstract only).
- [R16] dbt Labs. About MetricFlow. <https://docs.getdbt.com/docs/build/about-metricflow> (full page read).
- [R19] OWASP Gen AI Security Project. LLM06:2025 Excessive Agency. <https://genai.owasp.org/llmrisk/llm062025-excessive-agency/> (full page read).
- [R20] Anthropic Engineering. Building effective agents. <https://www.anthropic.com/engineering/building-effective-agents> (full page read).
- [R21] Anthropic Engineering. How we built our multi-agent research system. <https://www.anthropic.com/engineering/multi-agent-research-system> (full page read).
- [R28] A. Chen et al. Practical text-to-SQL for data analytics. LinkedIn Engineering, 2024. <https://www.linkedin.com/blog/engineering/ai/practical-text-to-sql-for-data-analytics> (full page read: table metadata and personalized retrieval, and a benchmark tailored to the application with periodic expert review).

---


<table>
<tr>
<td width="50%"></td>
<td width="50%" valign="top" align="right"><sub>NEXT →</sub><br><a href="https://qiaomuli150.github.io/QueryAlchemist/02-scaling-the-data-plane.html"><img src="../figures/covers/article2_card_1200x627.png" alt="Part 2: Scaling Governed Analytics to Ten Million Records" width="100%"></a></td>
</tr>
</table>

<sub>QueryAlchemist engineering series · [All articles](../README.md) · Every result in this article is traced to a shipped record in [EVIDENCE_TRACE.md](../EVIDENCE_TRACE.md); figure conditions are in [FIGURES.md](../FIGURES.md).</sub>
