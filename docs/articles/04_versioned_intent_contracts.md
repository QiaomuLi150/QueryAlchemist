# When Verified SQL Is Still Wrong: Engineering Versioned Intent Contracts

*A recorded failure, five layers of correctness, and what a contract between interpretation and execution can and cannot check.*

**QueryAlchemist engineering series, part 4 of 4** · about 16 min read · [all articles](README.md)

> **Evidence note.** The central case is an observed failure of the frozen QueryAlchemist prototype (V1.2.1) with a real model, preserved in the sealed record of an independent paired evaluation: the plan, every message shown, the statement and the check results. Descriptions of the application's internals come from that frozen code and from those records. The independent review used automated, model-based procedures kept separate from development; it was not human peer review and not third-party replication. Screens marked *scripted* come from a walk-through in which a script replays fixed model replies; one of them is a staged failure, not an observed one, and is labelled as such. All data are synthetic.

**In short**

- **Verified is not correct.** A column requested as a ratio was computed as a product, passed 13 of 13 checks and was published: the checks compare the computation with the confirmed plan, not the plan with the analyst's words. [More](#the-recorded-trace)
- **A representation gap became a silent substitution.** The plan vocabulary has no per-row quotient of two columns, so the model chose a representable operator while the definition in words still said what the analyst asked. [More](#why-verification-could-not-catch-it)
- **What the contract does and does not do.** Plan versions, analyst-confirmed revisions and approval bound to the version are implemented and tested; they protect the contract from drifting, not from being wrong when written. A successor branch with five repairs failed its promotion criteria, and v1.3.0 adds a guard for this case. [More](#what-the-contract-does-implement)

<details>
<summary>Contents</summary>

- [Thirteen checks passed, and the dataset was wrong](#thirteen-checks-passed-and-the-dataset-was-wrong)
- [Five questions that are not the same question](#five-questions-that-are-not-the-same-question)
- [The recorded trace](#the-recorded-trace)
- [Why verification could not catch it](#why-verification-could-not-catch-it)
- [Where this sits among related designs](#where-this-sits-among-related-designs)
- [What the contract does implement](#what-the-contract-does-implement)
- [The repair that did not promote](#the-repair-that-did-not-promote)
- [What generalizes](#what-generalizes)
- [Limits](#limits)
- [Update (v1.3.0, 2026-12-23)](#update-v130-2026-12-23)

</details>

## Thirteen checks passed, and the dataset was wrong

An analyst asked for a column computed as one amount divided by another: "Compute annuity_to_income_ratio as amt_annuity divided by amt_income_total (ratio, using division)". The application planned the dataset, compiled SQL from the plan, ran it as approved (authorized), checked the result against the plan (verified) and published 3,994 rows. The message on the delivery page read: "13 of 13 checks passed ... the checks do not show that they match what you meant". The column had been computed by multiplication.

Nothing in that sequence misbehaved by its own rules. The plan recorded an operator, the compiler honoured it, the verifier recomputed the column from the same plan and agreed, and the system said in its own words what that agreement was worth. This article takes the failure apart. **The question is what "verified" establishes, and what has to sit between a person's words and the SQL so that the gap is closed and not merely reported.**

Three words have to be kept apart from here on. **Verified** means the delivered data match the confirmed plan: a statement about computation. **Authorized** means this exact statement was approved to run, once, for this person and session. **Correct**, in the sense that matters to the analyst, means the dataset is what they meant: semantic correctness. The application checks the first two. It can only report on the third, and in this case it said so.

## Five questions that are not the same question

![Five layers of correctness and what checks each](figures/article4/a4_five_layers.png)

**Figure 1. Five questions that are not the same question.** *Observed real-model failure, from the sealed per-run record.* Layers 3, 4 and 5 reported success against a plan whose operator contradicted the request; nothing deterministic compared the operation the request names with the operator in the plan. Conditions: the sealed record of EP1-D02, arm A0 (governed application, attempt 2). Tested range: one consultation.


A delivered dataset answers to five different questions, and a program can check some of them and not others.

1. **User intent.** Is this what the analyst meant? Only the analyst can answer.
2. **Structured plan.** Does the typed plan represent that intent? A model proposes the plan; a plan check and the analyst review it.
3. **SQL computation.** Does the SQL compute what the plan says? Reviewed operators write it and are tested against an independent reference.
4. **Execution authorization.** May this exact statement run, once, for this person and session? An approval bound to the statement answers it.
5. **Dataset verification.** Does the delivered data match the plan? The verifier recomputes each column from the plan's structured fields.

Layers 3, 4 and 5 are deterministic and each is tested; all three check *against layer 2*. Between layers 1 and 2 the code does check structure (named columns, the quoted words each column rests on, exclusions, periods), but the comparison that would have caught this failure, the operation the request names against the operator in the plan, is made by a model's coverage judgement and by whoever reads the plan. In the failed case layers 3, 4 and 5 were all correct and layer 2 was not.

## The recorded trace

![Trace of the failed consultation from request to published dataset](figures/article4/a4_failure_trace.png)

**Figure 2. A ratio that became a product: the recorded trace.** *Observed real-model failure, from the sealed per-run record.* The plan recorded combine: product beside a definition saying 'divided by'; the plan text shown said 'times'; the SQL multiplied; 13 of 13 checks passed; 3,994 rows were published. Conditions: one live consultation of the paired evaluation, governed application, scripted analyst. Unit: one consultation. Tested range: one consultation (observed failure).


The plan column, as recorded (abridged):

```json
{
  "name": "annuity_to_income_ratio",
  "definition": "The annuity of the current loan divided by the applicant's total income.",
  "sources": [
    "hc.application.amt_annuity",
    "hc.application.amt_income_total"
  ],
  "aggregation": "none",
  "combine": "product",
  "basis": {
    "quote": "Compute annuity_to_income_ratio as amt_annuity divided by amt_income_total (ratio, using division)"
  }
}
```

Two representations of one fact disagree: the definition says "divided by" and the operator field says `product`. Nothing compares them, by design. The verifier takes `sources`, `aggregation`, `combine`, `filters` and `when_no_rows` and recomputes the column; it never parses the free-text definition, because parsing English would bring a lexical front end's failure modes into the one component meant to be deterministic. That choice is also exactly why a mismatch between the English and the fields cannot be seen by it.

The statement the reviewed operators compiled, as recorded:

```sql
SELECT a.sk_id_curr, a.target, (a.amt_annuity * a.amt_income_total) AS annuity_to_income_ratio, (a.amt_credit - a.amt_goods_price) AS credit_goods_gap
  FROM (SELECT *
  FROM hc.application
  WHERE name_family_status = 'Civil marriage'
  AND target IS NOT NULL) AS a
```

What the reviewer was shown deserves the same attention. The plan was rendered as "the value of (hc.application.amt_annuity times hc.application.amt_income_total)". Directly below, the requirement list repeated the analyst's words and, for this column, said "implemented: in the plan: the value of (hc.application.amt_annuity times hc.application.amt_income_total) ... combine: product". **The model's coverage judgement marked the requirement implemented, beside text that says "times".** Code requires only that the plan elements the judgement names exist, and stops counting the verdict when they change; it does not read what the operator means. The evaluation's scripted analyst confirmed the plan neutrally and did not read it. So the record shows that the system published the dataset; it does not show that a person would have missed "times". That was not measured.

## Why verification could not catch it

The plan vocabulary is small on purpose. For a column computed from two columns of the same record, `combine` is `none`, `difference`, `sum` or `product`, with an optional constant to divide by. **There is no per-row quotient of two columns.** A ratio of totals over a history table exists as an aggregation, and the verifier's own message says that for application columns "only a column, or a difference, sum or product of two, optionally divided by a constant" can be reproduced. The request therefore had no exact representation. The plan schema has a place for requested fields that no catalogue column provides (`unmet`), but none designed for an operation the vocabulary cannot express. The model chose a representable operator.

That is a *representation gap*, and it produced a silent substitution: the nearest available operator, with a definition in words that still said what the analyst asked. The same family of failure appears in other forms in the records:

| case | what happened | mechanism | who noticed |
|---|---|---|---|
| EP1-D02 (sealed evaluation) | a quotient computed as a product, passed verification, published | no quotient operator; nothing compares operator and definition | nobody in the run |
| V2F-02 (independent live workload) | a quotient computed as a difference, passed verification, published, by the frozen application and by a repaired branch | as above | nobody in the run |
| EP1-D01 (sealed evaluation) | a tenure column withheld | a negative divisor negated twice; the sign check refused the result | the verifier |
| C1, C4, C5 (diagnostic) | builds blocked on a "leave out the outcome" item | one plan field for two roles of a variable; words bound by anchor, not by polarity | the plan check |

Each of the two independent workloads contains exactly one request for a per-row quotient of two columns, and every application run on such a request published a wrong dataset. That is two requests, not a frequency, and the table is a taxonomy drawn from small, partly development-exposed runs, not a rate. The defect also did not move with concurrency: in the live replay with 1, 4 and 8 consultations in flight it was an incorrect publication at every level, the only one of its kind.

![Outcome of each consultation at 1, 4 and 8 in flight](figures/article4/a4_fig9_outcomes.png)

**Figure 3. One consultation fails at every concurrency level.** *Live end-to-end workflows.* Consultation D02 is an incorrect publication at all three levels; 19 of 20 consultations have the same outcome class at all levels (the grid is panel C of the repository figure for this replay; panels A and B, throughput and call latency, are in Article 3). Conditions: live replay of the same 20 supported consultations, frozen application, one run per consultation and level. Unit: outcome per consultation and level. Tested range: 1, 4 and 8 consultations in flight.


A model-judged check does not repair this. The coverage judgement and the plan came from the same model reading the same plan, so the judge inherited the blind spot of the artefact it judged. It is a useful signal and not independent proof.

## Where this sits among related designs

Conversational text-to-SQL work tracks state across turns, for example with a task of SQL-grounded dialogue-state tracking [R8]; other systems let a user inspect and edit a step-by-step explanation of a generated query before relying on it [R17] or study questions that admit more than one reading [R18]. Guidance on excessive agency recommends human approval for high-impact actions [R19], and agentic designs trade latency, cost and compounding error for flexibility [R20]. The contract described next differs in what it binds: it ties the approval to execute a statement to a *version of the analyst's requirements*. In a limited review we found no source that does this, which is a statement about the review and not a claim of novelty.

## What the contract does implement

The design response to *drift* (a later message silently replacing an earlier one) and *stale approval* (a statement approved for requirements that have since changed) is a versioned contract. It is implemented in V1.2.1 and asserted by regression tests.

![Plan version, confirmed intent version and approval](figures/article4/a4_versions.png)

**Figure 4. Two version counters: only the analyst moves intent.** *Design diagram: no measurement.* A model turn can propose a revision but never confirm one; an approval is valid for one intent version and one exact statement. Conditions: design as implemented in V1.2.1.


**Evidence-bound requirements.** Each requirement is a typed record with the analyst's own quotation, bound by whole words, and every plan column carries a `basis` quoting the words it rests on or marking itself as added.

**Versioned plans.** A change to the plan's core increments the plan version, keeps the earlier plan in history, marks the artifacts built from it stale and clears the plan confirmation.

**Confirmed intent revisions, scoped supersession.** A typed period edit that disagrees with the analyst's words becomes a *proposed* revision: the original requirement stays in force and the build is held. Only the analyst's confirmation supersedes it, the intent version then advances, an earlier confirmed revision of the same requirement and column becomes *superseded* and unconfirmed ones *void*. A model turn can propose and can never confirm; confirming is refused while a model turn is running.

**Single-use, version-bound approvals.** An approval is bound to the exact SQL, the schema fingerprint, the principal and the session. It is refused if its artifact belongs to an earlier intent version ("that query belongs to an earlier version of the plan and can no longer be approved"), and a replay of an approval that was already used changes nothing.

**Fail-closed execution and verification.** If a check fails the result is withheld: nothing is kept, shown or exported.

Regression tests in the repository assert these behaviours, among them that the model cannot confirm or supersede (`test_the_model_cannot_confirm_or_supersede`), that a confirmed revision makes an earlier approval stale (`test_a_confirmed_revision_then_stale_approval_and_execution_integrity`), that a material edit invalidates a pending approval so the statement cannot run (`test_a_material_edit_invalidates_a_pending_approval_and_the_statement_cannot_run`) and that a replayed approval does not run again (`test_an_approval_is_bound_to_its_exact_text_and_is_not_replayed`).

Two scripted screens show the visible side of this. The analyst changes a confirmed period while a statement waits for approval; the plan is rebuilt and the changed item is held because it now contradicts the analyst's words, and the earlier statement and its Approve button are gone.

![Screenshot: the plan after a changed parameter, with the changed item held](figures/article4/shot_b05_plan_after_parameter_change.png)

**Figure 5. A changed parameter: the plan is rebuilt and the item is held.** *Scripted model, synthetic data, real application screen.* The changed item is marked not implemented because it contradicts the analyst's own words (the right-hand column of the table is cut off by the crop of the screen). Conditions: (Journey B).


![Screenshot: no approval offered after the change](figures/article4/shot_b05_no_approval_offered.png)

**Figure 6. No approval is offered for the earlier statement.** *Scripted model, synthetic data, real application screen.* The earlier statement and its Approve button are gone and the earlier statement did not run (analytical source reads: 0). Conditions: scripted model, synthetic data (Journey B).


**Scope, stated plainly.** The revision mechanism covers *typed period edits on a history column*, the one kind of edit that can contradict a stated requirement in a way the code can read. A quotient, a different operator or a different population has no such machinery: for those, the plan check and the analyst are the only control. That is why the contract did not protect the case above.

**What real-model evidence exists for these mechanisms.** Three things, which should not be blurred.

1. *The sealed paired evaluation did not exercise typed revision confirmation.* Three of four revision dialogues (a changed period, a changed population, added columns) were delivered correctly, which exercises superseding an earlier requirement within a conversation. But the scripted analyst never typed a period edit and never confirmed a proposed revision, so the explicit confirmation step has no record there, and there is no long dialogue.
2. *Two earlier live runs did exercise it, and succeeded.* Journey J2 of the first regression demonstrations (a conditional window with a typed period revision) and consultation C3 of the seven-consultation diagnostic (a revision of a period filter) each ran a typed period edit followed by an explicit confirmation of the proposed revision, with no model call for those two steps, and published the revised dataset. These are single, development-exposed diagnostic runs, described in the evaluation register (entries F-L1B and F-L1C); their per-run records are in the project's research archive and not in the public repository.
3. *Neither supports a rate.* The evidence supports no retention rate over long conversations. The mechanisms are proven at the level of code and tests, and thinly on live runs: one confirmed-revision path in each of two diagnostic runs, and none in the sealed evaluation.

### A staged failure, labelled as one

The next screen is not an observed failure. A scripted model was told to attach the analyst's genuine words, "the income", to a column whose source is the credit amount. The quotation is genuine, so the plan is not held, the statement runs, and the page reports 12 of 12 checks passed. Against an independent oracle for the original request, 3,299 of 3,300 rows differ. It illustrates a failure class and cannot be read as a rate.

![Screenshot: 12 of 12 checks passed and the dataset published](figures/article4/shot_c03_published_but_wrong.png)

**Figure 7. Staged illustration: verified and published, and wrong.** *Staged failure illustration.* The page reports 12 of 12 checks passed and the caveat that the checks do not show the definitions match what was meant; against an independent oracle 3,299 of 3,300 rows differ. Conditions: scripted model told to propose the wrong source (a staged failure). Unit: 3,300 rows.


## The repair that did not promote

After the diagnostic runs we built a small successor branch (the repairs exist in that branch only; none is in V1.2.1) with five repairs: a single sign authority, a validator that accepts `target = None`, polarity for exclusions with an explicit "outcome not delivered" decision, a rule that after options or a question a build request cannot be answered with free text, and a three-valued capability gate. Against 15 scripted scenarios built from the exposed failures it completed 10/10 supported scenarios correctly against 5/10 for the frozen application, and an independent reviewer reproduced that exactly. It is not evidence of real-model improvement: a scripted scenario replays an imperfect proposal and cannot show whether a different real proposal will arrive.

The live test was fixed in advance. On an independent workload, both arms completed 4/6 supported consultations correctly; the improvement was zero against a required two; both published the one incorrect dataset, the V2F-02 quotient. The branch met 3 of 6 promotion criteria. **Promotion failed**, the branch is preserved as an unsuccessful experiment, and the frozen V1.2.1 remains the released prototype. One repair did work live: a deterministic refusal of an unsupported calendar cohort at zero model calls. Then the sealed evaluation found the same operator defect again in the frozen application, a class the successor had not addressed. The owner's decision was to disclose that defect and not to fix it in the frozen version.

## What generalizes

Item 6 describes what is implemented in V1.2.1; items 2 to 4 are remedies that are proposed and not built; items 1, 5 and 7 are lessons.

1. **Give "verified" a subject, and say it in the message.** Ours said what it verified. The line that saved the system from overclaiming was the line most likely to be skimmed after thirteen green checks.
2. **A representation gap becomes a silent substitution.** If the plan cannot say what the person said, the system must stop or ask, not round to the nearest operator. This is the central design lesson and it is *proposed, not built*: an explicit "unsupported operation" response, or a quotient operator.
3. **Redundant representations need a consistency check.** A definition in words and an operator in a field will eventually disagree. Derive one from the other, or compare them. A deterministic check that the operator named in the plan is compatible with the arithmetic words in the quote is proposed, not built.
4. **Show the words and the operation side by side.** Putting the analyst's quotation next to the compiled operation in the plan view is cheaper than any model check and reaches layer 1. Proposed, not built.
5. **A model-judged check inherits the blind spot of what it judges.** Do not count it as a second opinion when the judge and the author are the same model reading the same artefact.
6. **Version the contract and bind approval to the version.** This is implemented, tested and has nothing to say about the failure above, which is a different kind of problem: versioning protects the contract from drifting, not from being wrong when written.
7. **Scripted tests built from known failures prove the repair, not the system.** Our successor passed its own scenarios and still repeated the failure that mattered.

| | Implemented in V1.2.1 | Proposed, not built |
|---|---|---|
| Typed requirements with the analyst's quotation | yes | |
| Plan versions, stale marking, history | yes | |
| Confirmed intent revisions for period edits, model cannot confirm | yes | |
| Approval bound to SQL, access, session and intent version; single use | yes | |
| Fail-closed verification | yes | |
| An operator for a per-row quotient, or an "unsupported operation" response | | yes |
| Deterministic check of operator against the quoted arithmetic words | | yes |
| Words and compiled operation shown side by side | | yes |

## Limits

Internals are described from code and traces. The failure gallery comes from small, partly development-exposed live runs, and the raw planner output was not kept in the earlier runs, so the planner's side is inferred. The sealed evaluation has 20 supported cases and one run each (a later 308-case run on v1.3.0 measured the gap directly: 0 of 11 per-row quotient cases and 1 of 25 division-word cases correct, against 8 and 15 to 17 for direct SQL), and no counterfactual was run on EP1-D02: we do not know why the model chose `product`, whether a different prompt would have produced a quotient, or whether a person would have caught the plan text. The successor was one bounded attempt.

[Article 1](01_inside_queryalchemist.md) puts this failure in the context of the paired evaluation it comes from; [Article 3](03_high_concurrency_llm_analytics.md) shows it recurring at every concurrency level. The code, the preserved record of EP1-D02 and the tests are in the [repository](https://github.com/QiaomuLi150/QueryAlchemist/tree/v1.2.1-research-prototype/evaluation/evidence/live/ep1/attempt2).

## Update (v1.3.0, 2026-12-23)

The explicit unsupported-operation response listed among the remedies above is now built, in part. `check_plan` (`nl2sql/consultant/consultant.py`) rejects a row-level column of two or more sources whose own quoted words contain a strong division word (divided by, divide, division, quotient, ratio, " / ") unless the divisor is a numeric constant. The rejection says that this version cannot divide one column by another and that no other operator may stand in; it reaches the analyst the same way other unsupported requests do. It does not add a quotient operator, it does not check the other operators against their words, and it leaves aggregated ratio and share columns alone. The regression tests (`tests/test_operator_guard.py`) replay the recorded EP1-D02 column; the V2F-02 test is a labelled reconstruction, because that case's receipt is not shipped. The text of this article describes the frozen V1.2.1 and is unchanged. Pull request: [#5](https://github.com/QiaomuLi150/QueryAlchemist/pull/5).


**Measured effect (2026-12-24).** In the 308-case question-bank run on v1.3.0 (as first scored), the consultant was correct in 1 of 25 division-word cases and stopped on 20; the direct-SQL arms were correct in 15 and 17. Most of those stops came from the compiler, which cannot express a row-level quotient, and from the plan check; the guard's own message appears in only one sealed case. A quotient operator is what would turn them into deliveries. [Question-bank evaluation](../evaluation/QUESTION_BANK_EVALUATION_V130.md)
## References

- [R8] T. Yu et al. CoSQL: a conversational text-to-SQL challenge towards cross-domain natural language interfaces to databases. <https://arxiv.org/abs/1909.05378> (abstract only: includes a task of SQL-grounded dialogue-state tracking).
- [R17] Y. Tian et al. Interactive text-to-SQL generation via editable step-by-step explanations. <https://arxiv.org/abs/2305.07372> (abstract and body sections 1 and 3: users edit a step-by-step explanation of a generated query to fix errors).
- [R18] A. Bhaskar et al. Benchmarking and improving text-to-SQL generation under ambiguity. <https://arxiv.org/abs/2310.13659> (abstract only).
- [R19] OWASP Gen AI Security Project. LLM06:2025 Excessive Agency. <https://genai.owasp.org/llmrisk/llm062025-excessive-agency/> (full page read: limit what an LLM component may call, and require human approval for high-impact actions).
- [R20] Anthropic Engineering. Building effective agents. <https://www.anthropic.com/engineering/building-effective-agents> (full page read).

---

**QueryAlchemist engineering series** · ← [Part 3: Scaling an LLM Analytics System](03_high_concurrency_llm_analytics.md) · [All articles](README.md)  
Every result in this article is traced to a shipped record in [EVIDENCE_TRACE.md](EVIDENCE_TRACE.md); figure conditions are in [FIGURES.md](FIGURES.md).
