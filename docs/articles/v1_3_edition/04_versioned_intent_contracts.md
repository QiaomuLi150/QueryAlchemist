<sub>QUERYALCHEMIST ENGINEERING SERIES · PART 4 OF 4</sub>

> [!WARNING]
> **Historical edition (v1.3.0, 2026-12-25).** This article describes the earlier seven-table consultant evaluated on a Home Credit-style synthetic sample. Its measurements belong to that version and are not evidence about the current system. The current series is in [the articles index](../README.md).


# When Verified SQL Is Still Wrong: Engineering Versioned Intent Contracts

*How can a structured, authorized and computationally verified LLM workflow still produce the wrong result? A recorded failure, a ladder of five correctness questions, and what a contract between interpretation and execution can and cannot check.*

<sub>**[Read on the web](https://qiaomuli150.github.io/QueryAlchemist/04-versioned-intent-contracts.html)** · About 19 min read · [All articles](../README.md) · [Evidence trace](../EVIDENCE_TRACE.md) · [Figure notes](../FIGURES.md)</sub>

<table><tr><td>

**In short**

- **Verified is not correct.** A column requested as a ratio was computed as a product, passed 13 of 13 checks and was published: the checks compare the computation with the confirmed plan, not the plan with the analyst's words. [More](#the-recorded-trace)
- **A representation gap became a silent substitution.** The plan vocabulary has no per-row quotient of two columns, so the model chose a representable operator while the definition in words still said what the analyst asked. [More](#why-verification-could-not-catch-it)
- **What the contract does and does not do.** Plan versions, analyst-confirmed revisions and approval bound to the version are implemented and tested; they protect the contract from drifting, not from being wrong when written. A successor branch with five repairs failed its promotion criteria, and v1.3.0 adds a guard that stops this case instead of substituting an operator. The guard is narrow and lexical (a handful of phrasings, read from the model's own quote) and it removes a representation limitation only in part; it does not restore correct deliveries by itself, and no fresh evaluation says whether it improves accuracy. [More](#what-changed-in-v130)
- **Passing one rung of correctness says nothing about the next.** Authorization, valid SQL, computational consistency, fidelity to the request and suitability for the objective are separate questions with separate checkers, and one ladder orders them. [More](#five-questions-one-ladder)

</td></tr></table>

> [!NOTE]
> **Evidence note.** The central case is an observed failure of the frozen QueryAlchemist prototype (V1.2.1) with a real model, preserved in the sealed record of an independent paired evaluation: the plan, every message shown, the statement and the check results. Descriptions of the application's internals come from that frozen code and from those records. The independent review used automated, model-based procedures kept separate from development; it was not human peer review and not third-party replication. The article was revised on 2026-12-25 to integrate the v1.3.0 operator guard and the 308-case measurements (quoted as first scored) into the argument; the recorded failure and its figures are unchanged. Screens marked *scripted* come from a walk-through in which a script replays fixed model replies; one of them is a staged failure, not an observed one, and is labelled as such. All data are synthetic.

<details>
<summary>Contents</summary>

- [Thirteen checks passed, and the dataset was wrong](#thirteen-checks-passed-and-the-dataset-was-wrong)
- [Five questions, one ladder](#five-questions-one-ladder)
- [The recorded trace](#the-recorded-trace)
- [Why verification could not catch it](#why-verification-could-not-catch-it)
- [Where this sits among related designs](#where-this-sits-among-related-designs)
- [What the contract does implement](#what-the-contract-does-implement)
- [The repair that did not promote](#the-repair-that-did-not-promote)
- [What changed in v1.3.0](#what-changed-in-v130)
- [What generalizes](#what-generalizes)
- [Limits](#limits)

</details>

## Thirteen checks passed, and the dataset was wrong

An analyst asked for a column computed as one amount divided by another: "Compute annuity_to_income_ratio as amt_annuity divided by amt_income_total (ratio, using division)". The application planned the dataset, compiled SQL from the plan, ran it as approved (authorized), checked the result against the plan (verified) and published 3,994 rows. The message on the delivery page read: "13 of 13 checks passed ... the checks do not show that they match what you meant". The column had been computed by multiplication.

Nothing in that sequence misbehaved by its own rules. The plan recorded an operator, the compiler honoured it, the verifier recomputed the column from the same plan and agreed, and the system said in its own words what that agreement was worth. This article takes the failure apart. **The question is what "verified" establishes, and what has to sit between a person's words and the SQL so that the gap is closed and not merely reported.**

Three words have to be kept apart from here on. **Verified** means the delivered data match the confirmed plan: a statement about computation. **Authorized** means this exact statement was approved to run, once, for this person and session. **Correct**, in the sense that matters to the analyst, means the dataset is what they meant: semantic correctness. The application checks the first two. It can only report on the third, and in this case it said so.

## Five questions, one ladder

<p align="center"><img src="../figures/article4/a4_five_layers.png" alt="Five layers of correctness and what checks each"></p>

**Figure 1. Five questions that are not the same question.** *Observed real-model failure, from the sealed per-run record.* Layers 3, 4 and 5 reported success against a plan whose operator contradicted the request; nothing deterministic compared the operation the request names with the operator in the plan. Conditions: the sealed record of EP1-D02, arm A0 (governed application, attempt 2). Tested range: one consultation. The figure's layers are numbered by position in the pipeline; the table below orders the same five questions as rungs of a ladder.

A delivered dataset answers to five different questions, and a program can check some of them and not others. The figure draws them in the order they occur in the pipeline. The table orders the *same five questions* by what passing each one establishes, as a ladder: **a pass on one rung says nothing about the rungs above it.** There is one framework with two orderings; the second column gives each rung's layer in the figure.

| Rung | The question (figure layer) | What checks it here | What passing establishes | What passing does not establish | In EP1-D02 |
|---|---|---|---|---|---|
| 1. **Authorization** | May this exact statement run, once, for this person and session? (layer 4) | approval bound to SQL, access, principal and session; read-only role; one gate | no analytical read outside the approved statement and its scoped verification | that the statement is valid, or does what anyone asked | passed |
| 2. **Executable SQL and structural validity** | Is it one valid, read-only statement over authorized relations, compiled by reviewed operators? (layer 3, the compile half) | static checks, function allowlist, `EXPLAIN`, compiler | the database can run it and it came from the plan | that the plan is what the delivered rows were supposed to compute | passed |
| 3. **Computational consistency** | Do the delivered rows equal what the confirmed structured plan implies? (layer 5) | verification recomputes each column from the plan's fields | the compile and execution did what the *plan* says | that the plan says what the *words* say | passed (13 of 13 checks) |
| 4. **Semantic fidelity to the original request** | Does the plan say what the analyst's words say? (layer 2) | quotes bound to columns; a model's coverage judgement; the analyst reading the plan | each requirement has a plan element grounded in the analyst's own quotation | that the plan element does the named operation | **failed**: operator `product` for "divided by" |
| 5. **Suitability for the intended analytical objective** | Is this the dataset the modeling task needs? (layer 1) | only the analyst | nothing is automated at this level | | not assessed |

Rungs 1 to 3 are deterministic and each is tested; all three check *against rung 4's output*, the plan. Between rungs 4 and 5 the code does check structure (named columns, the quoted words each column rests on, exclusions, periods), but the comparison that would have caught this failure, the operation the request names against the operator in the plan, is made by a model's coverage judgement and by whoever reads the plan. In the failed case rungs 1 to 3 were all correct and rung 4 was not; rung 5 was never reached. Every deterministic check sits on rungs 1 to 3, and a pass at any rung is silent about the next.

## The recorded trace

<p align="center"><img src="../figures/article4/a4_failure_trace.png" alt="Trace of the failed consultation from request to published dataset"></p>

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

<p align="center"><img src="../figures/article4/a4_fig9_outcomes.png" alt="Outcome of each consultation at 1, 4 and 8 in flight" width="353"></p>

**Figure 3. One consultation fails at every concurrency level.** *Live end-to-end workflows.* Consultation D02 is an incorrect publication at all three levels; 19 of 20 consultations have the same outcome class at all levels (the grid is panel C of the repository figure for this replay; panels A and B, throughput and call latency, are in Article 3). Conditions: live replay of the same 20 supported consultations, frozen application, one run per consultation and level. Unit: outcome per consultation and level. Tested range: 1, 4 and 8 consultations in flight.


A model-judged check does not repair this. The coverage judgement and the plan came from the same model reading the same plan, so the judge inherited the blind spot of the artefact it judged. It is a useful signal and not independent proof.

## Where this sits among related designs

Conversational text-to-SQL work tracks state across turns, for example with a task of SQL-grounded dialogue-state tracking [R8]; other systems let a user inspect and edit a step-by-step explanation of a generated query before relying on it [R17] or study questions that admit more than one reading [R18]. Guidance on excessive agency recommends human approval for high-impact actions [R19], and agentic designs trade latency, cost and compounding error for flexibility [R20]. The contract described next differs in what it binds: it ties the approval to execute a statement to a *version of the analyst's requirements*. In a limited review we found no source that does this, which is a statement about the review and not a claim of novelty.

## What the contract does implement

The design response to *drift* (a later message silently replacing an earlier one) and *stale approval* (a statement approved for requirements that have since changed) is a versioned contract. It is implemented in V1.2.1 and asserted by regression tests.

<p align="center"><img src="../figures/article4/a4_versions.png" alt="Plan version, confirmed intent version and approval"></p>

**Figure 4. Two version counters: only the analyst moves intent.** *Design diagram: no measurement.* A model turn can propose a revision but never confirm one; an approval is valid for one intent version and one exact statement. Conditions: design as implemented in V1.2.1.


**Evidence-bound requirements.** Each requirement is a typed record with the analyst's own quotation, bound by whole words, and every plan column carries a `basis` quoting the words it rests on or marking itself as added.

**Versioned plans.** A change to the plan's core increments the plan version, keeps the earlier plan in history, marks the artifacts built from it stale and clears the plan confirmation.

**Confirmed intent revisions, scoped supersession.** A typed period edit that disagrees with the analyst's words becomes a *proposed* revision: the original requirement stays in force and the build is held. Only the analyst's confirmation supersedes it, the intent version then advances, an earlier confirmed revision of the same requirement and column becomes *superseded* and unconfirmed ones *void*. A model turn can propose and can never confirm; confirming is refused while a model turn is running.

**Single-use, version-bound approvals.** An approval is bound to the exact SQL, the schema fingerprint, the principal and the session. It is refused if its artifact belongs to an earlier intent version ("that query belongs to an earlier version of the plan and can no longer be approved"), and a replay of an approval that was already used changes nothing.

**Fail-closed execution and verification.** If a check fails the result is withheld: nothing is kept, shown or exported.

Regression tests in the repository assert these behaviours, among them that the model cannot confirm or supersede (`test_the_model_cannot_confirm_or_supersede`), that a confirmed revision makes an earlier approval stale (`test_a_confirmed_revision_then_stale_approval_and_execution_integrity`), that a material edit invalidates a pending approval so the statement cannot run (`test_a_material_edit_invalidates_a_pending_approval_and_the_statement_cannot_run`) and that a replayed approval does not run again (`test_an_approval_is_bound_to_its_exact_text_and_is_not_replayed`).

Two scripted screens show the visible side of this. The analyst changes a confirmed period while a statement waits for approval; the plan is rebuilt and the changed item is held because it now contradicts the analyst's words, and the earlier statement and its Approve button are gone.

<p align="center"><img src="../figures/article4/shot_b05_plan_after_parameter_change.png" alt="Screenshot: the plan after a changed parameter, with the changed item held"></p>

**Figure 5. A changed parameter: the plan is rebuilt and the item is held.** *Scripted model, synthetic data, real application screen.* The changed item is marked not implemented because it contradicts the analyst's own words (the right-hand column of the table is cut off by the crop of the screen). Conditions: (Journey B).


<p align="center"><img src="../figures/article4/shot_b05_no_approval_offered.png" alt="Screenshot: no approval offered after the change"></p>

**Figure 6. No approval is offered for the earlier statement.** *Scripted model, synthetic data, real application screen.* The earlier statement and its Approve button are gone and the earlier statement did not run (analytical source reads: 0). Conditions: scripted model, synthetic data (Journey B).


### What the versioned contract protects against, and what it cannot

| It protects against | It cannot protect against |
|---|---|
| **Drift**: a later message silently replacing an earlier requirement | A plan that was wrong *when written* (the EP1-D02 operator) |
| **Stale approval**: a statement approved for requirements that have since changed | A request the vocabulary cannot represent being rounded to the nearest operator |
| **Model-confirmed intent**: a model turn marking its own proposal as the analyst's | A genuine quotation attached to the wrong field (the staged failure below) |
| **Replay**: an approval used twice, or after the plan changed | Correlated checks: a model judging a plan it also wrote |
| **Silent supersession**: an earlier confirmed revision disappearing without trace | Whether the objective itself is the right one (rung 5) |

**Scope, stated plainly.** The revision mechanism covers *typed period edits on a history column*, the one kind of edit that can contradict a stated requirement in a way the code can read. A quotient, a different operator or a different population has no such machinery: for those, the plan check and the analyst are the only control. That is why the contract did not protect the case above.

**What real-model evidence exists for these mechanisms.** Three things, which should not be blurred.

1. *The sealed paired evaluation did not exercise typed revision confirmation.* Three of four revision dialogues (a changed period, a changed population, added columns) were delivered correctly, which exercises superseding an earlier requirement within a conversation. But the scripted analyst never typed a period edit and never confirmed a proposed revision, so the explicit confirmation step has no record there, and there is no long dialogue.
2. *Two earlier live runs did exercise it, and succeeded.* Journey J2 of the first regression demonstrations (a conditional window with a typed period revision) and consultation C3 of the seven-consultation diagnostic (a revision of a period filter) each ran a typed period edit followed by an explicit confirmation of the proposed revision, with no model call for those two steps, and published the revised dataset. These are single, development-exposed diagnostic runs, described in the evaluation register (entries F-L1B and F-L1C); their per-run records are in the project's research archive and not in the public repository.
3. *Neither supports a rate.* The evidence supports no retention rate over long conversations. The mechanisms are proven at the level of code and tests, and thinly on live runs: one confirmed-revision path in each of two diagnostic runs, and none in the sealed evaluation.

### A staged failure, labelled as one

The next screen is not an observed failure. A scripted model was told to attach the analyst's genuine words, "the income", to a column whose source is the credit amount. The quotation is genuine, so the plan is not held, the statement runs, and the page reports 12 of 12 checks passed. Against an independent oracle for the original request, 3,299 of 3,300 rows differ. It illustrates a failure class and cannot be read as a rate.

<p align="center"><img src="../figures/article4/shot_c03_published_but_wrong.png" alt="Screenshot: 12 of 12 checks passed and the dataset published"></p>

**Figure 7. Staged illustration: verified and published, and wrong.** *Staged failure illustration.* The page reports 12 of 12 checks passed and the caveat that the checks do not show the definitions match what was meant; against an independent oracle 3,299 of 3,300 rows differ. Conditions: scripted model told to propose the wrong source (a staged failure). Unit: 3,300 rows.


## The repair that did not promote

After the diagnostic runs we built a small successor branch (the repairs exist in that branch only; none is in V1.2.1) with five repairs: a single sign authority, a validator that accepts `target = None`, polarity for exclusions with an explicit "outcome not delivered" decision, a rule that after options or a question a build request cannot be answered with free text, and a three-valued capability gate. Against 15 scripted scenarios built from the exposed failures it completed 10/10 supported scenarios correctly against 5/10 for the frozen application, and an independent reviewer reproduced that exactly. It is not evidence of real-model improvement: a scripted scenario replays an imperfect proposal and cannot show whether a different real proposal will arrive.

The live test was fixed in advance. On an independent workload, both arms completed 4/6 supported consultations correctly; the improvement was zero against a required two; both published the one incorrect dataset, the V2F-02 quotient. The branch met 3 of 6 promotion criteria. **Promotion failed**, the branch is preserved as an unsuccessful experiment, and the frozen V1.2.1 remains the released prototype. One repair did work live: a deterministic refusal of an unsupported calendar cohort at zero model calls. Then the sealed evaluation found the same operator defect again in the frozen application, a class the successor had not addressed. The owner's decision was to disclose that defect and not to fix it in the frozen version.

## What changed in v1.3.0

The explicit unsupported-operation response proposed after the sealed evaluation is now built, in part ([pull request #5](https://github.com/QiaomuLi150/QueryAlchemist/pull/5)). `check_plan` (`nl2sql/consultant/consultant.py`) rejects a row-level column of two or more sources whose own quoted words contain a strong division word (divided by, divide, division, quotient, ratio, " / ") unless the divisor is a numeric constant. The rejection says this version cannot divide one column by another and that no other operator may stand in; it reaches the analyst the way other unsupported requests do. The regression tests (`tests/test_operator_guard.py`) replay the recorded EP1-D02 column; the V2F-02 test is a labelled reconstruction, because that case's receipt is not shipped.

**What the guard is.** It converts one silent substitution into a visible stop, for one family of words. It does **not** add a quotient operator, does not check the other operators against their words, and leaves aggregated ratio and share columns alone. The article above describes the frozen V1.2.1 and is otherwise unchanged.

**How narrow the guard is.** It is lexical, and it reads only the model's own declared quote. We probed the function directly on crafted columns (no model, no database):

- **It fires** when the column's quote contains "divided by", "divide", "division", "quotient", "ratio" or a slash with a space on each side; the column has two or more distinct sources; and its aggregation is none or other (a column aggregated as a mean, sum, count, share or ratio is never examined).
- **It does not fire** on other ways of asking for a quotient: "per", "over", "relative to", "as a share or percentage of", "how many times", "divided into", "rate", the sign "÷", or a slash without spaces (`annuity/income`).
- **It does not read the column's definition or name**, only the quote. A quote with no division word beside a definition that says "divided by" passes, and so does a column with no quote (one the model marks as its own addition) or no basis.
- **The constant-divisor exemption is a pattern, not a check.** Before searching for a division word the guard deletes every "divided by" that is followed by a digit, whatever follows the digit: "divided by 12" is rightly allowed, but so are "divided by 12 months of income", "divided by 3 times income" and "divided by 2nd_income", and "divided by 12 and by income" slipped through.
- **It can fire when the word is only mentioned:** a quote such as "not their ratio" was stopped.
- **It is a plan-time check, not a check on the SQL.** `division_request` is called from `check_plan` and nowhere else. Nothing compares the arithmetic of a compiled statement, or of SQL written on the opt-in model-written route, with the analyst's words (`sqlchecks.py` has no such check), and aggregated ratio and share columns are excluded by design.

So the guard turns the recorded failure and its near variants into a stop. It is not a general check that operators match their words, and its coverage of the phrasings a real analyst might use has not been measured.

**What it does not show.** In the 308-case run on v1.3.0 (as first scored) the consultant was correct in 1 of 25 division-word cases and stopped on 20; direct SQL was correct in 15 and 17. Per-row quotients: 0 of 11 correct, against 8 and 8. Most of those stops came from the compiler, which cannot express a row-level quotient, and from the plan check; the guard's own message appears in only one sealed case. The guard therefore turns the failure mode of EP1-D02 into a stop, not into a delivery.

**A quotient operator is not an accuracy claim.** Adding one would remove a representation limitation: a request the vocabulary could not express would become expressible. Whether that restores correct end-to-end deliveries is a separate, untested question. The model still has to choose the operator, the plan check still has to accept the plan, the verifier has to recompute the column, and a new operator carries its own failure modes (a zero divisor, NULL semantics, sign conventions). The improvement, if any, needs a fresh evaluation on a bank that has not been used for iteration; the 308-case sealed split is used up.

## What generalizes

Items 1 to 4 and 6 are lessons about design; 5 and 7 are about checking. The table that follows separates what is built from what is proposed.

1. **Give "verified" a subject, and say it in the message.** Ours said what it verified. The line that kept the system from overclaiming was the line most likely to be skimmed after thirteen green checks.
2. **Prefer typed representations, and make their edges visible.** A typed plan is what lets code read, version and compile a definition. Its edge is the vocabulary: a request outside it must stop or ask, not round to the nearest operator. A representation gap becomes a silent substitution unless the system has an explicit "unsupported operation" response. Ours exists now for division words only.
3. **Redundant representations need a consistency check.** A definition in words and an operator in a field will eventually disagree. Derive one from the other, or compare them. The v1.3.0 guard does this for one family of arithmetic words; the general check is proposed.
4. **Show the words and the operation side by side.** Putting the analyst's quotation next to the compiled operation is cheaper than any model check and reaches rung 5 of the ladder. Proposed.
5. **Do not count correlated checks as independent.** A model-judged check inherits the blind spot of what it judges when the judge and the author are the same model reading the same artefact. Use it as a signal, not a second opinion.
6. **Version the contract and bind approval to the version.** Implemented and tested; it protects against drift and stale approvals, which are different problems from a plan that was wrong when written.
7. **Keep recorded failures as regression tests, and do not mistake them for a measure of the system.** The EP1-D02 column is replayed in a test and cannot silently regress. But scripted tests built from known failures prove the repair, not the system: our successor branch passed its own scenarios and still repeated the failure that mattered, and the V2F-02 test is a reconstruction. What detects the next, unseen failure is a fresh evaluation.

| | Built (V1.2.1) | Built (v1.3.0) | Proposed, not built |
|---|---|---|---|
| Typed requirements with the analyst's quotation | yes | | |
| Plan versions, stale marking, history | yes | | |
| Confirmed intent revisions for period edits; the model cannot confirm | yes | | |
| Approval bound to SQL, access, session and intent version; single use | yes | | |
| Fail-closed verification | yes | | |
| An explicit "unsupported operation" response | | for division words only | other operators |
| Deterministic check of the operator against the quoted arithmetic words | | for division words only | the general check |
| An operator for a per-row quotient | | | yes; accuracy effect untested |
| Words and compiled operation shown side by side | | | yes |

## Limits

Internals are described from code and traces. The failure gallery comes from small, partly development-exposed live runs, and the raw planner output was not kept in the earlier runs, so the planner's side is inferred. The sealed evaluation has 20 supported cases and one run each, and no counterfactual was run on EP1-D02: we do not know why the model chose `product`, whether a different prompt would have produced a quotient, or whether a person would have caught the plan text. The 308-case figures quoted above are as first scored, one run per case, and the bank was written with access to the semantic files. The successor was one bounded attempt.

[Article 1](https://qiaomuli150.github.io/QueryAlchemist/01-inside-queryalchemist.html) puts this failure in the context of the paired evaluations it comes from; [Article 3](https://qiaomuli150.github.io/QueryAlchemist/03-high-concurrency-llm-analytics.html) shows it recurring at every concurrency level. The code, the preserved record of EP1-D02 and the tests are in the [repository](https://github.com/QiaomuLi150/QueryAlchemist/tree/v1.2.1-research-prototype/evaluation/evidence/live/ep1/attempt2).

## References

- [R8] T. Yu et al. CoSQL: a conversational text-to-SQL challenge towards cross-domain natural language interfaces to databases. <https://arxiv.org/abs/1909.05378> (abstract only: includes a task of SQL-grounded dialogue-state tracking).
- [R17] Y. Tian et al. Interactive text-to-SQL generation via editable step-by-step explanations. <https://arxiv.org/abs/2305.07372> (abstract and body sections 1 and 3: users edit a step-by-step explanation of a generated query to fix errors).
- [R18] A. Bhaskar et al. Benchmarking and improving text-to-SQL generation under ambiguity. <https://arxiv.org/abs/2310.13659> (abstract only).
- [R19] OWASP Gen AI Security Project. LLM06:2025 Excessive Agency. <https://genai.owasp.org/llmrisk/llm062025-excessive-agency/> (full page read: limit what an LLM component may call, and require human approval for high-impact actions).
- [R20] Anthropic Engineering. Building effective agents. <https://www.anthropic.com/engineering/building-effective-agents> (full page read).

---


<table>
<tr>
<td width="50%" valign="top"><sub>← PREVIOUS</sub><br><a href="https://qiaomuli150.github.io/QueryAlchemist/03-high-concurrency-llm-analytics.html"><img src="../figures/covers/article3_card_1200x627.png" alt="Part 3: Scaling an LLM Analytics System: From Serving Throughput to Correct Dataset Delivery" width="100%"></a></td>
<td width="50%"></td>
</tr>
</table>

<sub>QueryAlchemist engineering series · [All articles](../README.md) · Every result in this article is traced to a shipped record in [EVIDENCE_TRACE.md](../EVIDENCE_TRACE.md); figure conditions are in [FIGURES.md](../FIGURES.md).</sub>
