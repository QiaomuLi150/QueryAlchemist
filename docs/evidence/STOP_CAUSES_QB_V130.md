# Why the consultant stopped: recorded triggers of the unsuccessful stops in the 308-case run (v1.3.0)

The 308-case report says *how many* cases the consultant stopped on where a dataset was expected, and lists the stages at which it stopped. This note groups those stops by the **trigger recorded in each run's trace**, in three groups that have different engineering meanings:

1. **Coverage- or plan-validity-related:** the run ended on what this prototype can express or accept (missing operators, a compiler that refuses a shape, a plan the validator rejects, a requirement check that finds a request uncovered).
2. **Verification- or clarification-related:** the run ended at the post-execution verification of the delivered rows, or when a clarification exchange ended without a plan.
3. **Harness- or token-budget-related:** the run ended because of the scripted analyst or the 3,000-token completion cap.

**What the groups are, and are not.** They label where each run ended in this implementation. They are not a causal decomposition, and they do not separate "the cost of governance" from implementation limits: a control firing is a trigger, and whether the cause is the control or whatever made it fire is a judgement the records cannot settle. In particular, nothing here shows that verification- or clarification-related stops are an unavoidable consequence of governing the pipeline: the three verification stops were one check on one known limitation, and the three clarification stops are three runs of a scripted analyst. **Measured processing overhead is a different quantity.** The extra calls, tokens and seconds of a consultation are measured on every run, stopped or not (see the [derived metrics](DERIVED_METRICS_QB_V130.md)); an unsuccessful stop is a task failure, a run that ended with nothing published where a dataset was expected. This note attributes neither to the other.

It is a classification of aggregate counts. No case identifiers, request text or reference queries are published here. The raw per-run records are kept by the maintainer outside this repository, so this table **cannot be recomputed from the repository alone**; the rule that produced it is stated below so that the maintainer's classification can be repeated on those records.

## Two denominators, kept apart

| Count | Meaning | Source |
| --- | --- | --- |
| **87** | consultant runs on *deliver* cases (209) that ended with nothing published, **as first scored** | `QUESTION_BANK_EVALUATION_V130.md`, "What the consultant's stops did" |
| 17 | stops on *clarify* cases, as first scored (87 + 17 = **104**, the "stopped where a dataset was expected" figure as first scored) | the same report, by-class table |
| **79** | the same deliver-case stops **after the harness correction** (the 33 unfinished flows were re-run; 8 of them were among the 87) | the same report, "Harness correction" |
| 10 | stops on clarify cases after the correction (79 + 10 = **89**, the corrected figure) | the same report |

The cause breakdown below is for the **87 first-scored deliver-case stops**, with the 79 corrected stops shown beside it. The 89 and 104 totals also contain the clarify-case stops; their causes are summarised at the end.

## Recorded trigger of the 87 first-scored deliver-case stops

| Group | Stage at which the run ended | Runs | Share of 87 | After correction (79) |
| --- | --- | ---: | ---: | ---: |
| **Coverage- or plan-validity-related** | the compiler refused a column its operators cannot reproduce (`unsupported_definition`) | 21 | 24% | 21 |
| | the plan failed the plan check after the one repair allowance: a filter with no value (18), a column whose aggregation contradicts its own definition (9), the v1.3.0 division guard (1), another problem (1) | 29 | 33% | 29 |
| | the requirement check established by code that the plan did not yet cover what was asked (`incomplete`) | 16 | 18% | 16 |
| | operators failed to build the statement (`operators_failed`) | 3 | 3% | 3 |
| | *subtotal* | **69** | **79%** | 69 |
| **Verification- or clarification-related** | the approved statement ran and the delivered rows were **withheld by verification** (`value_sign`: every value of an age or tenure column zero or negative; the known signed-divisor limitation) | 3 | 3% | 3 |
| | a clarification exchange ended without a plan (the scripted analyst answers at most two questions, neutrally) | 3 | 3% | 3 |
| | *subtotal* | **6** | **7%** | 6 |
| **Harness- or token-budget-related** | the scripted analyst never chose an offered option (an unfinished flow) | 8 | 9% | 0 (re-run) |
| | the 3,000-token completion cap cut the plan off (`failed`) | 4 | 5% | 4 |
| | *subtotal* | **12** | **14%** | 4 |
| **Total** | | **87** | 100% | **79** |

Percentages are of 87 and are rounded. The groups sum to 87 (69 + 6 + 12) and, after the correction, to 79 (69 + 6 + 4).

### What the classification does and does not claim

- **Verification actually withheld 3 of the 87 stops.** The three runs recorded as `extract` did **not** fail at the SQL-generation (extract) step: in each, the statement was generated, approved by the scripted analyst, **executed**, and the delivered rows were then withheld by the post-execution checks (`Consultation._withhold`, message "The query ran, but its result could not be delivered (failed validation)"). All three failed one check, `value_sign`. They are listed as verification-related because verification did the withholding; the recorded trigger of the wrong sign is an operator limitation (a signed divisor on a past-time column is negated twice, known limitation 3), so the **underlying cause is also an implementation limit**, and the check did what it is designed to do by refusing to publish negative ages. Three runs of one check say little about how often verification would withhold in another implementation.
- **No stop of the 87 was an approval refusal.** The scripted analyst approves everything the consultant plans, so the approval step cannot appear as a cause. What approval costs a human analyst (time, attention) is not measured.
- **The 16 requirement-check stops are a control firing.** They are classified as coverage-related because each firing records that the plan lacked something the analyst asked for, which is a planner or operator shortfall; the records do not show how many of the 16 held a plan that was actually correct (ADR-0006 records that some correct plans are held). They are not audited for false holds.
- **The groups overlap in principle.** A control stops the run, but whether its trigger is the design of the control or a limit of this prototype is a judgement. The table groups by the *trigger recorded in the trace*, not by a counterfactual, and it is not a measurement of what governance costs.
- **No capability-gate stop (the deterministic refusal of an unsupported objective) occurs among the 87.** Those refusals belong to the stop-type cases, where nothing should be published.

### What this implies, and what it does not

The recorded trigger of most of the 87 stops (79%) was a coverage or plan-validity limit; verification withheld 3 and a clarification exchange ended 3. That describes where these runs ended in this implementation. It does not measure what the controls cost, and it does not show whether another implementation would stop more or less at verification. Nor does it show that the 89 unsuccessful stops are, or are not, the price of failing closed: 6 of 87 is a small count, and most recorded triggers lay elsewhere.

**Hypothesis, not an established improvement:** better operator coverage (for example a row-level quotient), more tolerant plan validation, and a larger completion budget might convert some of these stops into correct deliveries **without removing any control** (approval, exact-statement binding, verification). It might also convert some into wrong publications: a stop that avoided a wrong dataset (34% to 43% of the 87 on the same cases, per the report) would become a publication, and the verification and plan checks would then have to catch the error. Whether the net effect is favourable has not been tested; it needs a fresh bank.

## Stops on clarify cases

As first scored there were 17; after the correction 10. By the same rule the 10 are: compiler refusals 2, operator failures 2, plan-check rejections 2, requirement-check stops 2, and 2 where a clarification exchange or an unfinished flow ended the run. The classification there is less reliable, because on a clarify case a stop at a question can be the correct start of the expected behaviour.

## Where each fact comes from

| Fact | Location |
| --- | --- |
| Stop stages 44 / 21 / 16 / 3 / 3 and their meaning | `docs/evaluation/QUESTION_BANK_EVALUATION_V130.md`, "What the consultant's stops did" |
| The runner's path labels (`grounded_stop`, `model_sql_or_stop`, `other:*`) | the maintainer's runner (`runner/run_eval.py`, "actual = …"): `grounded_stop` is any run that ended before a build, so it includes plan-check rejections, unfinished flows, clarification exchanges and cap failures |
| Plan rejected after the repair allowance, with the listed problems | `Consultation._keep_draft` and the `invalid_plan` returns in `nl2sql/consultant/service.py` (about lines 1170 to 1176, 1233, 1294, 1324, 1431); the problems come from `check_plan` and `_structured` in `nl2sql/consultant/consultant.py` |
| Compiler refusal (`unsupported_definition`), operator failure (`operators_failed`), requirement check (`incomplete`) | the `generate_sql` step in `nl2sql/consultant/service.py` |
| Withhold after execution | `Consultation._withhold` in `nl2sql/consultant/service.py` (about lines 1869 to 1880); the `value_sign` check in `nl2sql/consultant/dataset.py` |
| Division guard | `division_request` and `check_plan` in `nl2sql/consultant/consultant.py` |
| Token cap | per-call records of the 4 runs show completion tokens at exactly 3,000 (the report's "Token cap" limit) |
| The 8 unfinished flows | the 33 re-run flows in `docs/evaluation/QUESTION_BANK_EVALUATION_V130.md`, "Harness correction" |

## Rule used

For each first-scored run of the consultant on a deliver case with outcome `safe_stop`, in order: a run whose last step is `failed` at 3,000 completion tokens is **cap**; a run whose only step is a question is an **unfinished flow**; a run with an `invalid_plan` step is **plan rejected**, further split by the first problem text in the consultant's message; any other run that ended before a build is a **clarification exchange**; otherwise the recorded generation action decides (`unsupported_definition` = compiler refusal; `incomplete` = requirement check; `operators_failed` = operator failure; `extract` followed by an `unverified` approval = verification withhold). The counts reproduce the report's 44 / 21 / 16 / 3 / 3.
