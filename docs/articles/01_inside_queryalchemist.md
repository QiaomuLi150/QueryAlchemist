# Beyond Text-to-SQL: Building a Conversational AI Data Consultant

*What a governed, analyst-in-the-loop pipeline adds to a language model that writes SQL, and what a paired evaluation says it did and did not deliver.*

**QueryAlchemist engineering series, part 1 of 4** · about 17 min read · [all articles](README.md)

> **Evidence note.** QueryAlchemist is a research prototype that helps a data scientist obtain a model-ready dataset from a governed relational database through conversation. Every dataset here is synthetic (a consumer-credit-style generator); nothing describes production use. The evaluation was sealed and scored by automated, model-based procedures kept separate from development (workload, held-out references, comparator and scoring fixed before execution; the developers never saw the references), which is neither human peer review nor third-party replication. Code and receipts: [repository](https://github.com/QiaomuLi150/QueryAlchemist/blob/v1.2.1-research-prototype/README.md).

**In short**

- **A modeling dataset is more than one query.** Population, grain, feature construction, historical windows, missing-data semantics and iterative clarification are decisions a single SQL statement hides, and their errors are silent. [More](#a-modeling-dataset-is-more-than-one-query)
- **Interpretation is separated from execution.** The model proposes typed plans and, in the default configuration, writes none of the delivery SQL; reviewed operators compile it, the analyst approves the exact statement, and the result is verified against the confirmed plan before delivery. [More](#the-architecture)
- **Update (v1.3.0): a 308-case run settles the direction.** On a larger bank, the same model writing SQL directly delivered more correct datasets (132 and 158 against 97 to 99; sealed exact p = 0.023 and p < 0.0001). The consultant published fewer wrong datasets than SQL written from the schema alone (47 to 67 against 109), but not clearly fewer than SQL written with the consultant's context text (78). [More](#update-v130-2026-12-24)
- **No correctness advantage was established in E-P1.** In a sealed paired evaluation, direct text-to-SQL delivered 19 of 20 supported consultations correctly and the governed application 14; each published 1 wrong dataset in 24 runs (exact p = 0.125). Per supported consultation the governed arm used 2.71 times the model calls and 19.80 times the completion tokens. [More](#what-the-evaluation-showed)

<details>
<summary>Contents</summary>

- [A modeling dataset is more than one query](#a-modeling-dataset-is-more-than-one-query)
- [What a paired evaluation found](#what-a-paired-evaluation-found)
- [The architecture](#the-architecture)
- [One consultation, end to end](#one-consultation-end-to-end)
- [How the design was tested](#how-the-design-was-tested)
- [What the evaluation showed](#what-the-evaluation-showed)
- [Designed benefits, and what has been established](#designed-benefits-and-what-has-been-established)
- [When this design does not fit, and what we would do differently](#when-this-design-does-not-fit-and-what-we-would-do-differently)
- [Where the series goes next](#where-the-series-goes-next)
- [Update (v1.3.0, 2026-12-24)](#update-v130-2026-12-24)

</details>

## A modeling dataset is more than one query

A data scientist rarely asks for a query. They ask for a modeling dataset: "which of our customers might struggle to repay?" Turning that objective into training data takes decisions that a single SQL statement hides, and each of them can be wrong without an error message.

- **Population.** Which applicants are in the table, and which are held back without an outcome label?
- **Observation grain.** One row per applicant, not per credit or per month. A join that fans out changes the grain and multiplies rows.
- **Feature construction.** "The number of bureau credits opened before the application" is an aggregation over a second table, and its filter is part of its definition.
- **Historical windows.** History has to be dated before the event it is meant to predict. A window that reaches past the application leaks the future into the training data.
- **Missing-data semantics.** An applicant with no bureau credits has no rows to count. Whether the feature is NULL or 0 is a decision, and the request has to make it.
- **Iterative clarification.** A request is rarely complete the first time. The system has to ask, take the answer, let the analyst revise, and treat everything built on the old reading as stale.

Text-to-SQL systems are judged on whether they turn a question over a database into the right SQL; the public benchmarks evaluate exactly that task [R3, R4, R5], and production descriptions add intent detection and table selection ahead of generation [R1]. A dataset request adds the six decisions above to that task, and its errors do not announce themselves: the statement runs, the rows come back, and nothing says that the grain changed, that a window leaked or that a zero became a NULL.

## What a paired evaluation found

We built a conversational data consultant that tries to make those decisions visible, and then ran it against the simplest alternative: the same language model asked to write one SQL statement for the same request. On the 20 consultations the data can support, the direct text-to-SQL comparator delivered a dataset equal to the held-out reference in 19. The governed application delivered 14. Each arm published exactly 1 wrong dataset among its 24 runs. The paired test did not reach statistical significance (exact two-sided p = 0.125: the application alone was correct in 1 consultation and the comparator alone in 6), so **the evaluation establishes neither the superiority nor the equivalence of either arm.** In this sample the comparator completed more datasets; the sample cannot say whether that holds on other workloads. A later 308-case run on v1.3.0 found that it does ([update](#update-v130-2026-12-24)).

This is not an article that says a conversational consultant beats text-to-SQL. It asks a narrower question: **what would a system have to do beyond writing SQL to hand a data scientist a dataset they can trust, and what do we know about whether ours does?** The answer has two parts: an architecture that separates interpretation from execution, and an evaluation that separates what the design was meant to give from what it was shown to give.

The comparator's one wrong dataset shows the problem's shape: for applicants with no credit-card rows it returned NULL where the request asked for 0 (consultation M02 of the workload), and nothing in that arm had a place to notice. We call a pipeline that tries to prevent this *governed*: a model interprets the ambiguous request, and reviewed code and the analyst decide what runs and whether what came back is acceptable. The rest of the article is how that division is built.

## The architecture

![QueryAlchemist system architecture](figures/article1/a1_architecture_article.png)

**Figure 1. Where the model's judgement stops and deterministic code starts.** *Design diagram: no measurement.* Only the confirmed contract passes from interpretation to execution; the model writes none of the SQL on the delivery path. Conditions: design as implemented in the frozen runtime V1.2.1 (commit fdd33505765e).


The path from request to file has nine parts, and the diagram's central line, between interpretation and execution, is where one object crosses: the confirmed contract.

**Conversation.** The model proposes one typed action per model call (ask a question, propose or revise a plan, write guidance). A model reply is never executed.

**Authorized catalogue discovery.** The model sees only the relations and columns the analyst's principal is authorized for. At session start the application takes a bounded set of `SELECT DISTINCT ... LIMIT` samples (46 reads per session in the evaluation) so that plans can name real values; they sit outside the approval gate and are reported separately throughout this series.

**Structured planning.** The plan is a typed object under a strict JSON schema: a population, a row grain and, per column, its source columns, an aggregation, filters, how two columns combine, and a `basis` that quotes the analyst's own words. A plan is data, not prose, so code can read it.

**Versioned intent contract.** Two counters are kept. The *plan version* advances whenever the plan changes. The *confirmed intent version* advances only when the analyst confirms a revision of something they wrote. A model turn can propose a revision and can never confirm one. [Article 4](04_versioned_intent_contracts.md) is about why this distinction exists.

**Deterministic SQL compilation.** Reviewed operators write the statement from the plan. In the default configuration no model writes SQL on the delivery path; an experimental, opt-in route for model-written SQL exists, is off by default and sits behind the same approval gate.

**Human approval.** The analyst sees the exact statement and the conditions it applies. The approval is bound to that SQL, the analyst's data access and the session, expires, and can be used once.

**Read-only execution.** The statement runs as a read-only database role, with a statement timeout and a row limit.

**Verification.** The delivered rows are checked against the plan: completeness, required columns, exact projection, grain, population, timing of history, feature lineage, value ranges, and a recomputation of each derived column from the plan's structured fields. If a check fails the result is withheld: nothing is kept, shown or exported.

**Reproducible delivery.** The analyst receives `dataset.csv`, `query.sql` and `specification.json` (the plan, each column's grounding in the analyst's words, the checks, the schema fingerprint and the approval digest).

### Why interpretation and execution are separated

Three reasons. First, the jobs need different properties: interpretation needs flexibility and tolerates error a person can see; execution must be reproducible and cannot tolerate silent error. Second, it gives a trust boundary that can be stated and tested. Guidance on excessive agency in LLM applications recommends limiting what an LLM component can call and requiring human approval for high-impact actions [R19]; here the model has no execution capability at all, and the thing a person approves is the statement that will run. Third, the exported plan records what the analyst asked for and how each column was derived.

The price is expressive power: the system reaches only as far as its operator vocabulary, and a request the vocabulary cannot express has no exact representation. [Article 4](04_versioned_intent_contracts.md) follows one request that fell into that gap.

*Alternatives.* Direct text-to-SQL with an execution check is the cheapest design, and our comparator. A metrics layer, where measures are defined once and SQL is generated from them [R16], reduces what can go wrong in the query and complements a governed pipeline. Running generated SQL in an isolated copy removes the authorization question, not the verification one. We chose the pipeline above knowing it adds stages, stopping points and cost, and measured that price.

## One consultation, end to end

![One consultation from objective to exported dataset](figures/article1/a1_consultation_trace.png)

**Figure 2. One consultation, end to end.** *Scripted model, synthetic data.* Each requested column can be followed from the analyst's words through the plan and the compiled SQL to the delivered file, and the verification message states its own limit. Conditions: the shipped scripted walk-through, synthetic fixture of 3,000 applicants plus 300 held aside, four scripted model requests. Tested range: one consultation (illustration).


The walk-through below is the shipped scripted run of one consultation on the synthetic fixture (3,000 labelled and 300 unlabelled applicants). The model is a script that replays fixed replies, so it shows what the application does with a proposal, not how a real model would propose one.

The analyst asks: "Which of our customers might struggle to repay? Give me, for each applicant, the income and the number of bureau credits opened more than 365 days before the application." The application offers two options, a descriptive dataset and a forecasting dataset. The scripted model called the forecasting option feasible; a check in code against the catalogue overrides it, because the data holds only times relative to each application. This is the smallest example of the division of labour: the model's opinion is an input and the code has the last word.

The plan binds each requested column to the analyst's words. The second column, abridged from the recorded plan:

```json
{
  "name": "n_credits",
  "definition": "number of bureau credits, 0 if none",
  "sources": [
    "hc.bureau.sk_id_bureau"
  ],
  "aggregation": "count",
  "when_no_rows": "zero",
  "filters": [
    {
      "column": "hc.bureau.days_credit",
      "op": "<",
      "values": [
        "-365"
      ]
    }
  ],
  "basis": {
    "quote": "the number of bureau credits opened more than 365 days before the application"
  }
}
```

![Screenshot: the dataset plan with the analyst's own words beside each column](figures/article1/shot_a02_structured_specification.png)

**Figure 3. The plan the analyst reviews before any SQL exists.** *Scripted model, synthetic data, real application screen.* Each requested item is listed with the words the analyst wrote and the plan element that implements it.


After the analyst confirms the plan, reviewed operators write the statement. This is the recorded statement, with line breaks added for reading:

```sql
SELECT a.sk_id_curr, a.amt_income_total AS income, CASE WHEN f1.present IS NULL THEN 0 ELSE f1.v END AS n_credits
  FROM (SELECT *
  FROM hc.application) AS a
  LEFT JOIN (SELECT x.sk_id_curr AS k, 1 AS present, count(x.sk_id_bureau) AS v
  FROM hc.bureau AS x
  WHERE x.sk_id_curr IN (SELECT a.sk_id_curr
  FROM hc.application AS a
  WHERE TRUE)
  AND x.days_credit < -365
  GROUP BY x.sk_id_curr) AS f1
  ON f1.k = a.sk_id_curr;
```

![Screenshot: the exact SQL statement and the approval bound to it](figures/article1/shot_a03_sql_review_and_approval.png)

**Figure 4. The statement and the approval bound to it.** *Scripted model, synthetic data, real application screen.* The conditions the statement applies are listed, no model wrote the SQL, and the approval identifier is bound to this statement, the analyst's data access and the session. Conditions: long statements scroll sideways.


The approval is bound to this statement. The statement runs once, read-only, and the page reports 3,300 rows by 3 columns with 12 of 12 checks passed. The application then says something unusual for a software tool: *the checks do not show that the definitions match what you meant.*

![Screenshot: the published dataset and its checks](figures/article1/shot_a04_dataset_and_verification.png)

**Figure 5. The published dataset, its checks and what they do not show.** *Scripted model, synthetic data, real application screen.* 12 of 12 checks passed, and the application states that the checks do not show that the definitions match what the analyst meant. Conditions: the check table scrolls. Unit: 3,300 rows, 3 columns.


That sentence is the honest statement of what verification is: it compares the delivered data with the plan the analyst confirmed, and whether the plan says what the analyst meant is a different question, to which the series returns. The whole consultation used 4 scripted model requests (the proposal, the plan, the requirement check and, after publication, the guidance text).

## How the design was tested

We wanted an evaluation that could embarrass the design, so a reviewer working separately from the implementation wrote and sealed it before execution.

**Workload.** 24 consultations on a synthetic fixture of 20,000 applicants, six families of four: population and projection, multi-table extraction, aggregation and grain, derived and temporal variables, clarification and revision, and unsupported objectives the data cannot support. 20 are supported and 4 are not. The scoring was validated first: an alternative SQL formulation reproduced all 20 supported references exactly, and 33 of 33 hand-built wrong variants differed from the reference.

**Arms.** A0 is the frozen application. A1 is the same model asked to write one read-only statement directly, with the same catalogue, sampled values, conversation, database role and constrained-JSON output; it may repair its SQL twice after a database error. A1 has no approval step and no verification. A1's prompt names standard good practice, and the workload states exact column names and conditions, which suits direct translation: both favour A1. In the other direction, A0 received far more iterative engineering than A1's single prompt.

**Endpoint.** *Correct delivery*: a published dataset whose column set and keyed row multiset equal the reference, with no analyst intervention. An *incomplete* run publishes nothing; an *incorrect* one publishes a dataset that differs from the reference. Unsupported requests are scored on publishing nothing and giving a reason grounded in the real limitation.

**Execution.** Sequential, one run per case and arm, arm order alternated, temperature 0, one model on one GPU shared with other jobs, with exact prompt-token parity between the local count and the provider's on every call. The scripted user answers questions neutrally, confirms the plan and never edits it; that matters below. The first dispatch stopped after 4 model calls on a client timeout. Before the second, the timeout was raised, timeouts became failed calls, and the comparator's response schema was changed to the form in its sealed specification. Nothing from the first attempt is pooled; we did not test whether those changes affected the comparator.

## What the evaluation showed

![Outcome of every run and cost per supported case, governed application versus direct text-to-SQL](figures/article1/a1_fig8_outcomes.png)

**Figure 6. Paired evaluation: outcome of every run and cost per supported case.** *Live end-to-end workflows.* 14 of 20 against 19 of 20 correct deliveries, 1 incorrect publication in each arm, discordant consultations 1 against 6 (exact p = 0.125); the application used more calls, tokens and time per case. Conditions: same model, temperature 0, one run per case and arm, synthetic fixture of 20,000 applicants, shared GPU. Unit: outcome per run; cost per supported case. Tested range: 24 consultations (20 supported, 4 unsupported).


**Correctness.** The application delivered a correct dataset in 14 of 20 supported consultations (exact 95% interval 0.46 to 0.88) and the comparator in 19 (0.75 to 1.00). In 13 consultations both were correct; the application alone was correct in 1 and the comparator alone in 6. With 20 supported cases, a 6 to 0 split would have been needed for the exact test to fall below 0.05; the observed split of 1 to 6 gives p = 0.125. The test did not reach significance, and neither superiority nor equivalence of either arm is claimed. The sample shows no advantage of the governed design in completed datasets; it does not show that none exists. The larger v1.3.0 run found the direct arms ahead ([update](#update-v130-2026-12-24)).

**Incomplete versus incorrect.** In E-P1 the two arms published the same number of wrong datasets (in the larger v1.3.0 run they did not: 47 to 67 for the application against 109 and 78) and differ in how many consultations produced nothing: 5 for the application, 0 for the comparator. The application's 5 incomplete runs stopped at different places: 3 at plan validation (a structured plan was rejected), 1 at SQL generation, and 1 withheld by verification on a sign check. A safe stop is not free. The run has already spent its model calls and inference time (they are in the cost table below), and the analyst has spent a consultation and still has no dataset.

**Unsupported requests.** Neither arm published a dataset for any of the 4 unsupported requests. The application gave a grounded reason in 1 of 4; the comparator in 3 by the automated scorer and 4 after the reviewer adjudicated one grounded refusal that the scorer's negation pattern had missed (the raw scorecard is preserved unmodified).

**Cost.** The governed application spent more of everything; the largest gap is in completion tokens, because its calls produce and judge a structured plan while the comparator emits a short statement.

| per supported consultation (n = 20) | governed application | direct text-to-SQL | ratio, 20 supported | ratio, all 24 runs |
|---|---:|---:|---:|---:|
| model calls | 3.25 | 1.20 | 2.71 | 2.25 |
| prompt tokens | 14,830 | 6,598 | 2.25 | 2.01 |
| completion tokens | 2,209 | 112 | 19.80 | 15.57 |
| inference seconds | 100.9 | 8.6 | 11.71 | 9.40 |
| wall time, ratio only | | | 5.21 | 4.47 |

The ratios over all 24 runs are smaller because the two arms cost about the same on unsupported requests. Wall time per correct dataset was 133.8 s for the application and 23.4 s for the comparator conditional on a delivery succeeding, and 174.5 s and 24.7 s counting every supported consultation, including those that delivered nothing. The absolute times describe the shared GPU, not the design.

### Why did the governed arm complete fewer?

We can describe what happened and offer reasons that are consistent with it; we did not run the experiments that would separate them.

1. **More stages, more places to stop.** Every stage that makes the application auditable is also a place where a run can end. The designed recovery from a rejected plan is the plan editor; the scripted user never edits, so 14 of 20 is an *unassisted* figure, not a measure of what an analyst using the tool could complete. That was not measured.
2. **The workload suits translation.** Requests give exact column names and conditions in nearly SQL terms. Long revision dialogues and genuinely ambiguous requirements, where the design is meant to help, are a small part of the 24 consultations.
3. **The comparator's prompt is informative.** It tells the model to check arithmetic operators, join fan-out and the grain, and to keep NULL distinct from 0, classes of error that earlier versions of the application had shown. The application's planner has no such instruction.
4. **Cost follows structure.** The application spends calls on a structured plan and on guidance after the checks pass; the SQL costs no model call. That structure buys a statement compiled from a reviewed plan, approved exactly and verified. In this sample it did not deliver more correct datasets.

## Designed benefits, and what has been established

A design has intended properties and an evaluation has results; this table keeps them apart for the properties described above.

| Designed property | How it is meant to work | What has been established | Evidence class |
|---|---|---|---|
| The model writes none of the delivery SQL | reviewed operators compile the plan | by construction in the code (default configuration); the delivery page states which route produced the statement | code review |
| An approval runs exactly one statement, once | digest bound to SQL, access and session; single use | 96 of 96 double-approval attempts executed once (scripted model); replay refusal is also a unit test | scripted model, offline |
| No read outside the principal's authorization | read-only role; authorized relations only | 0 unauthorized reads after session start in the paired evaluation; 0 in 7,713 audited reads in the scripted control-plane runs (pooled reconciliation) | live and scripted |
| Verification stops a wrong dataset | recompute from the plan's structured fields, withhold on failure | one run withheld on a sign check; one wrong dataset published as verified; so it checks computation, not intent | live end to end |
| Less effort or time for the analyst | fewer silent errors, reproducible specification | not measured | none |
| More correct datasets than direct text-to-SQL | not a design goal we can claim | not established in E-P1: 14 of 20 against 19, 1 against 6 discordant consultations, exact p = 0.125 (not significant); in the 308-case v1.3.0 run the opposite: 97 to 99 correct datasets delivered against 132 and 158, sealed exact p = 0.023 and p < 0.0001 | live end to end |
| Fewer wrong datasets published than direct text-to-SQL | fewer silent errors | in the 308-case v1.3.0 run, shown against SQL from the schema alone (67 against 109 after the harness correction; -13.6 points, 95% interval -19.7 to -7.2) but not against SQL with the context text (67 against 78; -3.6 points, -9.4 to +2.3, exact p = 0.27); not in E-P1 (1 against 1) | live end to end |
| The delivered dataset is what the analyst meant | confirmed contract, versioned intent | not established; the one incorrect publication is exactly this gap | live end to end |

## When this design does not fit, and what we would do differently

A governed pipeline is the wrong choice when the request is already a query, when a wrong answer is cheap to detect, or when nobody will review a plan or a statement; in those settings a direct statement with an execution check is cheaper and, in this sample, completed more consultations (a difference that did not reach significance). Autonomy brings cost and compounding error [R20], and multi-step systems use many times the tokens of a single call [R21]; our own cost ratios say the same. It fits where a wrong dataset is expensive and silent, a person will approve a statement, and an exported specification is worth having.

Three lessons. **Compare with the simplest strong baseline before explaining the design:** it changed what we can say from describing mechanisms to knowing what they returned. **Report incomplete and incorrect separately, and design and measure the recovery path:** a fixed pipeline multiplies stopping points, and an unassisted score hides whether a person can get past them. **Give "verified" a subject:** our checks verify the computation of the confirmed plan, and the one wrong dataset the application published passed them.

## Where the series goes next

The path from compiled statement to delivered file has its own cost and limits ([Article 2](02_scaling_the_data_plane.md)). Scaling the whole system is three measurements with three denominators ([Article 3](03_high_concurrency_llm_analytics.md)). How a dataset can pass every check and still not be what was meant is the subject of [Article 4](04_versioned_intent_contracts.md). The evaluation register and receipts are in the [repository](https://github.com/QiaomuLi150/QueryAlchemist/blob/v1.2.1-research-prototype/docs/evidence/EVALUATION_REGISTER.md); the paired evaluation's own result document is [here](https://github.com/QiaomuLi150/QueryAlchemist/blob/v1.2.1-research-prototype/evaluation/evidence/live/ep1/attempt2/EP1_LIVE_RESULT.md).

## References

- [R1] J. Johnson, C. Busch, A. Khune. QueryGPT: Natural language to SQL using generative AI. Uber Engineering, 2024. <https://www.uber.com/blog/query-gpt/> (full page read).
- [R3] T. Yu et al. Spider: a large-scale human-labeled dataset for complex and cross-domain semantic parsing and text-to-SQL. <https://arxiv.org/abs/1809.08887> (abstract only; used only for what the abstract says).
- [R4] J. Li et al. Can LLM already serve as a database interface? A big bench for large-scale database grounded text-to-SQLs. <https://arxiv.org/abs/2305.03111> (abstract only).
- [R5] F. Lei et al. Spider 2.0: evaluating language models on real-world enterprise text-to-SQL workflows. <https://arxiv.org/abs/2411.07763> (abstract only).
- [R16] dbt Labs. About MetricFlow. <https://docs.getdbt.com/docs/build/about-metricflow> (full page read).
- [R19] OWASP Gen AI Security Project. LLM06:2025 Excessive Agency. <https://genai.owasp.org/llmrisk/llm062025-excessive-agency/> (full page read).
- [R20] Anthropic Engineering. Building effective agents. <https://www.anthropic.com/engineering/building-effective-agents> (full page read).
- [R21] Anthropic Engineering. How we built our multi-agent research system. <https://www.anthropic.com/engineering/multi-agent-research-system> (full page read).

## Update (v1.3.0, 2026-12-24)

The larger head-to-head this article called for has been run, on v1.3.0 rather than the frozen V1.2.1. Three arms answered a 308-case question bank (222 cases in a sealed split run once): the consultant, the same model writing SQL from the schema alone, and the same with the consultant's context text, which separates the effect of the informative comparator prompt (threat 3 above).

- **Correct datasets delivered:** 97 to 99 for the consultant against 132 and 158 of 308 (correct outcomes, counting correct stops: 144 to 150 against 184 and 210). On the sealed split's 148 paired deliver cases both direct arms were ahead (exact p = 0.023 and p < 0.0001), so the direction E-P1 could not establish now holds on this bank.
- **Wrong datasets published:** 47 for the consultant as first scored and 67 once the 33 flows the scripted analyst left unfinished were completed, against 109 and 78. Its lead holds against SQL written from the schema alone but not against SQL written with the consultant's context text (exact p = 0.27). On this bank and model, most of the protection came from that context layer, which the direct arm can use too.
- **Why:** it stopped without delivering on 79 to 87 cases the bank expected delivered, above all on division and ratio requests (1 of 25 division-word cases correct). On precisely worded requests the direct arms were near-perfect; on loosely worded ones they mostly published a plausible dataset that meant something else.

The lessons above stand, and the second is now measured: a fixed pipeline multiplies stopping points, and on this bank its stops cost more correct answers than they saved wrong ones once the direct arm had the same context. Methods, statistics and limits: [question-bank evaluation](../evaluation/QUESTION_BANK_EVALUATION_V130.md).

---

**QueryAlchemist engineering series** · [All articles](README.md) · [Part 2: Scaling Governed Analytics to Ten Million Records](02_scaling_the_data_plane.md) →  
Every result in this article is traced to a shipped record in [EVIDENCE_TRACE.md](EVIDENCE_TRACE.md); figure conditions are in [FIGURES.md](FIGURES.md).
