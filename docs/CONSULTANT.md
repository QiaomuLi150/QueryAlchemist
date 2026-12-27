# The AI Data Consultant

> [!NOTE]
> **Historical (v1.x).** This page describes the earlier seven-table consultant (`app/consultant_app.py`, `nl2sql/consultant/`) evaluated on a Home Credit-style synthetic sample. It is kept for the record and for reproducing v1.x results. The current system is described in [the system design](SYSTEM_DESIGN.md).

## Design

```
user -> consultant (one model call, one typed action)
          profile     -> database statistics (no query on the data)
          recommend   -> approaches; code verifies every column and overrides feasibility where it is a matter of fact
          plan/revise -> a dataset plan checked against the live catalog; then a second call lists what the user required,
                         in their words, and whether the plan does it
          revert      -> an earlier plan version, with its dataset
          question    -> "dataset": SQL in a sandbox over the extracted rows
                         "all_data": SQL through the governed engine, with approval
        workspace (versioned; changing a requirement withdraws everything built on it)
        confirm -> blocked while a required item is unmet (change it, drop it, or accept a partial plan)
                -> specification + the user's words -> governed SQL engine -> approval -> read-only run -> verification
        validation -> methodology assessment -> guidance -> export
```

- **One model, typed actions.** No router and no second agent.
- **Numbers come from executed queries.** Each answer states its scope, rows, completeness and SQL. Each generated query is
  also checked against the question by a call that did not write it; execution alone does not show it is the right number.
- **Requirements cannot silently disappear.** A quotation must be the user's own words, and "implemented" must point at parts
  the plan really has. The judgement of meaning is still a model's.
- **Verified views** handle three traps in this data, including payments that are recorded twice across instalment versions.
- **Every dataset says what it rests on:** verified, assumed and not established. It is never called leakage-free.
- **Security:** only relations the read-only role can SELECT; a function allowlist blocks server functions; the follow-up
  sandbox is a separate process that can only read the approved rows, with time, memory and output limits.
- **Approvals are not persisted.** A resumed consultation keeps requirements and decisions, never an approval or data.

More: architecture *(research archive, not in this repository)*, view definitions and evidence *(research archive, not in this repository)*,
methodology audit *(research archive, not in this repository)*, authorization boundary *(research archive, not in this repository)*,
M22.3 functional consolidation (development report, not a qualification) *(research archive, not in this repository)*, manual test guide *(research archive, not in this repository)*, minimal live check, 43 calls, one defect found and repaired *(research archive, not in this repository)*.

## What the data can and cannot support

Supported: descriptive analysis, segmentation, card utilization, payment behaviour, factors associated with repayment difficulty, classification datasets.
Not supported: forecasting, trends or survival analysis (no calendar dates); churn, fraud, profit or loss modelling (no such outcome).

## Evaluation

Developer-run, on a 22,000-applicant sample of the Home Credit data with Qwen3.8-27B-INT4. Scored by executable reference
contracts, one run each.

**First consultant release** (48 single-goal scenarios per round): round 1, 28/39 supported requests correct (missed the 80%
target); round 2 after fixes, 38/39.

**Reliability rounds** (44 multi-turn conversations each, written by a separate agent, 90% target): **19/30, 19/30, 22/30 and
25/30 supported requests correct. The target was never reached**, and the last figure used a relaxed scoring rule (23/30 under
the original one). No result was published without approval and no restricted data was exposed. An independent review later
found that the proposed query was nevertheless **executed** before approval during verification; this is fixed
(authorization boundary *(research archive, not in this repository)*). The evaluation figures here predate the fix and were not re-measured.

**This code** replaced the mechanisms behind those failures. It has **development evidence only**: 13/15 developer-written
conversations (datasets 14/14, follow-up answers 15/15, two plans wrongly held back, since fixed), and 8/13 on earlier failed
cases, with two of the remaining five confirmed fixed by rerun. **It has not been qualified on unseen conversations.**

## Limitations

- Not qualified. No human study; expect real use to do worse than scripted tests.
- The requirement check sometimes holds back a correct plan, and cannot protect a requirement it never lists.
- A summary table cannot answer questions about individuals; the answer may need checking.
- Validation does not re-derive aggregates independently.
- Single process, in-memory approvals, no authentication, no row- or column-level policy.
- Results are for one dataset and one model.

## M24 changes (not qualified)

- **Planner context.** The planner now sees the reviewed semantic layer in full (keys, notes, monthly stocks and flows, past-due rules, time anchors), what one row of each table is and how it reaches the applicant, and eight example plans. Each example is tested against the data.
- **Catalog-bound output.** The model can only name tables and columns your role can read. Periods are always written as explicit conditions.
- **The requirement check separates what is established by code (blocks) from its own judgement (shown as "please confirm", never blocking).** It no longer corrects the plan automatically. You can ask for one fix, or edit the plan yourself.
- **The analyst edits the plan in a form.** A draft that fails its checks is kept for you to fix instead of being discarded.

What this does and does not do: m24/CAPABILITIES.md *(research archive, not in this repository)*. Design: m24/ARCHITECTURE.md *(research archive, not in this repository)*. Trade-offs: m24/TRADEOFFS.md *(research archive, not in this repository)*.
