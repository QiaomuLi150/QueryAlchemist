# Application walkthrough

> [!NOTE]
> **Historical (v1.x).** This page describes the earlier seven-table consultant (`app/consultant_app.py`, `nl2sql/consultant/`) evaluated on a Home Credit-style synthetic sample. It is kept for the record and for reproducing v1.x results. The current system is described in [the system design](../SYSTEM_DESIGN.md).

A guided tour of the QueryAlchemist application through three recorded journeys: delivering a dataset, revising a requirement, and two of the application's limits. It follows the screens in order and says, for each, what the screen shows and what only the recorded run establishes.

## What these screens are

Every screen comes from the real Streamlit application (`app/consultant_app.py`) running in Chromium against an embedded synthetic PostgreSQL database (3,000 labelled and 300 unlabelled applicants). **The model is scripted**: a local endpoint that replays fixed replies. No live model and no provider took part; the receipt of every journey records `live_model_calls = 0`.

| Journey | Scenario | Model | Model requests | Receipt |
|---|---|---|---:|---|
| A | Deliver a dataset end to end | scripted | 4 | [`journey_A.json`](receipts/journey_A.json) |
| B | Revise a requirement; a stale approval | scripted | 3 | [`journey_B.json`](receipts/journey_B.json) |
| C | An unsupported objective; a verified dataset that is wrong | scripted | 7 in the receipt; 6 in the current application (see C01) | [`journey_C.json`](receipts/journey_C.json) |

**What this shows:** what the application does with a proposal: how it presents it, what it holds back, what it computes, and what it refuses. **What this does not show:** how a real model proposes plans, accuracy on unseen requests, or how people use the controls. Those questions are measured with a live model in the [evaluation report](../evaluation/COMPREHENSIVE_EVALUATION_REPORT.md). The scripted model is *told* which plan to propose, so a journey cannot say how often a real model would propose it.

The images are crops of the original full-page captures: the sidebar and the header strip are left out, and no pixel inside a crop is altered. [`screenshots/CROPS_MANIFEST.json`](screenshots/CROPS_MANIFEST.json) records, for each crop, the original capture (by hash), the crop box and the journey receipt. "Source reads" below means analytical reads of the source tables recorded by the database's own statement log; catalogue introspection, `EXPLAIN`, and the bounded value-sampling at session start are not counted (the [authorization boundary](../authorization/BOUNDARY.md) covers them).

## 1. End-to-end dataset delivery

*Journey A. Analyst's request:* "Which of our customers might struggle to repay? Give me, for each applicant, the income and the number of bureau credits opened more than 365 days before the application."

### 1.1 Consultation and feasibility (A01)

![A01: the objective and the proposed analyses with feasibility](screenshots/crops/a01_objective_and_feasibility.png)

*Scripted model.* The application lists the proposed analyses. The scripted model called the forecasting option feasible; the application's own check against the catalogue overrides it, because this data holds only times relative to each application. The option is labelled "not supported by this data" and cannot be chosen. Model requests so far: 1. Source reads: 0.

### 1.2 The structured specification (A02)

![A02: the dataset plan with each column's definition and the user's own words](screenshots/crops/a02_structured_specification.png)

*Scripted model.* The plan is data, not prose: a population, a row grain and, per column, a definition and the definition it is computed from. Each requested item appears under "You requested → in the plan" with the words the analyst wrote. The period is shown in words and as stored (`days_credit < -365`: more than 365 days before the application, 365 itself not counted). Model requests so far: 3 (the proposal, the plan and the requirement check). Source reads: 0.

### 1.3 SQL review and approval (A03)

![A03: the exact statement, the conditions it applies and the approval bound to it](screenshots/crops/a03_sql_review_and_approval.png)

*Scripted model.* After the analyst confirms the plan, reviewed operators, with no model, write the statement. The page shows the conditions it applies, the statement and the approval identifier, which is bound to this exact SQL, the analyst's data access and the session, and expires. The receipt records no analytical read of the source tables at this step (source reads: 0; catalogue sampling at session start is counted separately). The application scrolls long statements sideways; the full text is in the SQL tab and in the export.

### 1.4 The dataset and its verification (A04)

![A04: the published dataset with its checks and the application's statement about what the checks do not show](screenshots/crops/a04_dataset_and_verification.png)

*Scripted model.* The approved statement ran once, read-only. The page reports 3,300 rows by 3 columns, the checks that passed (12 of 12; the check table scrolls, so ten rows are visible here) and a sentence about their limit: *"Those definitions are what you confirmed; the checks do not show that they match what you meant."* Source reads at this step: 5, including the approved statement. The fourth and last model request, the dataset guidance, comes after publication.

### 1.5 Provenance and export (A05)

![A05: the SQL tab, the extraction and the approval that authorized it, and the download](screenshots/crops/a05_sql_tab_and_provenance.png)

*Scripted model.* The SQL tab names the extraction and the approval that authorized it, and offers `dataset.csv`, `query.sql` and `specification.json` as one download. The journey script then compares the exported `dataset.csv` row by row with an independent plain-SQL oracle, and checks that the output contract is exact. That comparison is not visible in a screenshot (the captures of the SQL tab and of the export look the same); the receipt records that no assertion failed.

## 2. Revising a requirement and the stale approval

*Journey B. Analyst's request:* "For each applicant, give me the income and the number of bureau credits opened more than 914 days before the application." The scripted model proposes a plan that is wrong in two ways the analyst can see.

### 2.1 The plan is held (B01)

![B01: the requirement ledger with two requests marked not implemented](screenshots/crops/b01_requirements_not_implemented.png)

*Scripted model.* The requirement ledger compares the plan with the analyst's words. One request is marked *not implemented* because the plan wrote the period in the wrong direction ("less than 914 days before"); another because a column rests on words nobody wrote, so its claimed quotation is not shown as the analyst's.

![B01: the plan is incomplete; the offered actions](screenshots/crops/b01_plan_is_incomplete.png)

*Scripted model.* No SQL is written. The offered actions are to change the plan, ask the consultant to fix the open items, or accept a partial plan.

The next two steps are decisions the analyst types: leave the unsupported column out, and set the period from typed values. Neither asks the model: the receipt shows the model-request count unchanged at 2 from B01 through B05.

### 2.2 The statement waits for approval (B04)

![B04: the statement waiting for approval, with its approval identifier](screenshots/crops/b04_statement_awaits_approval.png)

*Scripted model.* The plan is complete, the statement is written, and an approval identifier is bound to it. Source reads: 0.

### 2.3 A changed parameter voids the earlier approval (B05)

While the statement waits, the analyst changes a confirmed parameter: the near end of the period now counts.

![B05: the plan after the change, with the changed item marked not implemented](screenshots/crops/b05_plan_after_parameter_change.png)

*Scripted model.* The plan is rebuilt, and the changed item is held again because it now contradicts the analyst's words ("914 days does not count").

![B05: the workspace status after the change](screenshots/crops/b05_sidebar_status.png)

*Scripted model.* The workspace marks the query as out of date: *"the extraction plan changed"*.

![B05: the actions offered after the change; no approval](screenshots/crops/b05_no_approval_offered.png)

*Scripted model.* The earlier statement and its Approve button are gone, and the earlier statement did not run (analytical source reads: 0). The interface shows the stale approval as unusable. The application's refusal of a replayed approval identifier is asserted in the test suite (`tests/test_m26f.py`), not by pressing a button that no longer exists.

### 2.4 Restore, approve again, publish (B06)

![B06: the item to confirm, the choices the analyst did not state, and the published result](screenshots/crops/b06_reapproved_and_published.png)

*Scripted model.* The analyst restores the exact period. A new statement is written, approved, run and verified. The page still asks the analyst to confirm the item the automatic check could not, and lists the choices the analyst did not state, before reporting the result and its caveat. Source reads at this step: 5. Model requests in the whole journey: 3 (the proposal, the requirement check and, once after publication, the guidance); no typed decision asked a model.

## 3. An unsupported objective

*Journey C, first consultation. Analyst's request:* "Forecast next quarter's defaults for me."

![C01: the forecasting objective declined as not supported by this data, with the reason and what the data can support](screenshots/crops/c01_unsupported_objective.png)

*Scripted model, not consulted.* The application declines the objective itself, before any model request: its check against the data finds that a forecast needs calendar dates and that this data has only times relative to each application. The reply says so and offers what the data can support. No option can be chosen and no dataset is produced. Model requests: 0. Source reads: 0. (The receipt, recorded before this check moved into code, counts one model request at this step, which is why it gives journey C 7 requests where the current application makes 6.) The refusal is a check in code against the data, not a statement by the model, and the gate is lexical, so some phrasings of an unsupported objective are missed (see [`LIMITATIONS_AND_BOUNDARIES.md`](../LIMITATIONS_AND_BOUNDARIES.md)).

## 4. A verified dataset that is wrong for the request

*Journey C, second consultation. Analyst's request:* "Give me, for each applicant, the income and the number of bureau credits opened more than 365 days before the application." The scripted model is told to propose a plan that attaches the analyst's genuine words, "the income", to a column whose source is the credit amount.

### 4.1 The plan is not held (C02)

![C02: the income column is defined as the credit amount, and the plan is not held](screenshots/crops/c02_plan_with_wrong_source.png)

*Scripted model, scripted failure.* The quotation is genuine and the checker agrees, so the plan is not held. The mismatch is visible to a reader: the column named `income` is defined as "the value of `hc.application.amt_credit`". Nothing in the application's checks compares the words "the income" with the meaning of that field.

### 4.2 Verified and published (C03)

![C03: 12 of 12 checks passed and the dataset published, with the caveat about what the checks do not show](screenshots/crops/c03_published_but_wrong.png)

*Scripted model, scripted failure.* The analyst approves, the statement runs, and the application reports "12 of 12 checks passed" and publishes 3,300 rows. The page looks like a correct delivery, and that is the point: nothing on it says the dataset is wrong. The caveat in the message is accurate and is all the page offers. The journey script compares the delivered values with an independent oracle for the original request: 3,299 of 3,300 rows differ. That comparison is made by the script, not shown in the interface. The figure illustrates a failure class; it is not a failure rate, because the scripted model was told to propose the wrong plan.

### 4.3 What the dataset rests on, after a revision (C04)

The analyst, reading the source of the column named `income`, asks for a revision. A source-column fix is not a typed decision: it needs a model request and a new approval, and the corrected dataset equals the oracle (asserted by the script).

![C04: the Guidance tab of the later dataset: what is verified, what is assumed and what is not established](screenshots/crops/c04_what_the_dataset_rests_on.png)

*Scripted model.* This capture is the Guidance tab of the later dataset (version 3), not the revision itself. It separates what was *verified* from what is *assumed* and what is *not established*, which is the application's way of stating the limits of a published dataset.

### 4.4 The live counterpart

The scripted failure above is a staged illustration. The same class of failure occurred with a live model in the sealed evaluation: a column requested as a ratio ("divided by") was published as a product, after passing 13 of 13 checks, and a ratio of two columns was published as a difference in an earlier workload. The plan vocabulary of this version has no per-row quotient, and the verifier checks computation against the confirmed plan, never the plan against the analyst's words. No screenshot of the live failure exists; it is documented from the recorded plan, statement and message in [Article 4](https://qiaomuli150.github.io/QueryAlchemist/04-versioned-intent-contracts.html#the-recorded-trace).

## Reproducing the journeys

- **Interactively, no browser tooling:** `python scripts/release/demo_offline.py A` (or `B`, `C`) starts the synthetic database, the scripted model and the application, and prints the messages to type and the buttons to press ([`docs/guide/INSTALL.md`](../guide/INSTALL.md)).
- **Automated, with assertions:** `scripts/release/journeys.py` drives Journeys A and C in a real browser and writes receipts like the ones linked above. It needs Playwright and a Chromium build, neither of which is installed by default. Journey B's automated run belongs to an earlier milestone and is not included; its recorded receipt is. As distributed, the script does not run on its own: it imports a helper module (`scripts/m22_2_dr/common.py`) from the research archive that is not in this repository, and its scripted reply for C01 predates the application's own refusal of that objective, so Journey C stops at C02. The screenshots above were retaken for version 1.3.0 with a patched copy.
- **The mechanism behind each step:** the longer [technical walkthrough](WALKTHROUGH.md) maps the same journeys onto the code.
