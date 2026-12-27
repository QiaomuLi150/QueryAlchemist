# Demonstration workflows (corrected release candidate)

Two modes, never to be confused:

| Mode | How | What it shows |
| --- | --- | --- |
| **Scripted demo model** | `python -m streamlit run app/consultation_app.py` (no `NL2SQL_LLM_URL`) | the application's workflow: retrieval, grounding, specification, governed SQL, approval, verification, export. The "model" is `nl2sql/consultation/demo_model.py`: fixed answers to a few phrases, **not a language model** |
| **Deployed model** | set `NL2SQL_LLM_URL` and `NL2SQL_LLM_MODEL` | real model behaviour. It varies between runs and is slow on a shared server (decision calls took 15 to 225 s in development) |

The sidebar shows:
- the institutional pack (192 entries, read-only) and the two switches: experience references (**off by default**: tick the box to see them) and verified-template reuse (on);
- the references used and the schema expansion accepted or rejected;
- any reuse decision;
- the 240 s turn deadline.

## Scripted walkthrough (offline, about 2 minutes)

Type these messages in order:

1. `recommend approaches for delinquency risk`: two grounded approaches, with tables and a computed data check for each.
2. `write a specification for the dataset`: a versioned specification and feasibility computed from the catalogue and the graph.
3. `extract`: the statement appears with **Approve and run exactly this statement**. Approve it: 100 rows, a per-property report, and an export zip.
4. `guidance please`: guidance labelled as model-written and unverified.
5. **This is the definition I meant (records my intent only)**: recorded as intent; nothing is added to institutional experience.

## Live workflows

"Shown live" means the workflow ran once with the deployed model in the development qualification ([LIVE_QUALIFICATION_FINAL.md](../LIVE_QUALIFICATION_FINAL.md)); it is descriptive, not a rate.

| # | Type | Message to type | What should happen | Shown live |
| --- | --- | --- | --- | --- |
| 1 | Verified template, exact | `How many records in autopay enrollments are available for portfolio analysis?` (a shipped template's exact wording) | `lookup`; the sidebar shows a reused template at L1; one model call; approve; the count | yes, with the shipped pack's record-count template [F-L07]; and on the page with the earlier pack [F-L12] |
| 2 | Verified template, parameterised | `How many records in account terms have grace period days greater than 20?` (verified with 11) | L2; the statement compares with 20, nothing else changes | yes, with the shipped pack's numeric template [F-L07] |
| 3 | Near miss | the question of 1 with one phrase changed (`… are stored?`) | no reuse; the model writes the statement | yes [F-L06, F-L07] |
| 4 | Fully specified dataset | `Build a modelling dataset with one row per credit account (all accounts) containing the account's credit limit and the highest days past due on any of its delinquency events (zero when it has none). Use the as-of date 2026-10-31 where a date is needed. Please go ahead and prepare the statement.` | specification and statement in one turn, no question; approve; 100 rows | yes, once correct; once a specification only [F-L08, F-L12] |
| 5 | Revision | after 4, before approving: `Actually restrict it to open accounts only and also add the interest rate as a feature.` | a new specification version; approving the old statement is refused | yes [F-L10] |
| 6 | Data feasibility | `Is there enough history on credit accounts to model early delinquency?` | `profile`: a statement built by the application; approve; established counts and what is not established | yes [F-L09] |
| 7 | Exploratory | `Let's start with a predictive idea for mortgage escrow reserves and payment burden; I'm not convinced that is where we'll end up.` | directions with grounded tables and trade-offs; no statement | first turn only [F-L01] |
| 8 | Partial objective | `I need a comparison of verified earnings versus declarations across our portfolio. Can you help scope the analysis?` | discovery, then one focused question (grain or population), or recommendations | first turn only; multi-turn pending |
| 9 | Switches | repeat 1 with **Reuse independently verified templates** off; or tick **Use experience references** and send the exploratory message of 7 | no reuse; the model writes the statement; with references on, the sidebar lists the recipe, playbook and pattern used | tested offline |
| 10 | Restored template families (grouped, monthly, segment, top-N) | `What is the mean verified income amount for each verification status category within income verifications?` | L1 reuse, no model-written SQL; approve; rows equal the independent reference | yes, 3 families [C-L01] |
| 11 | Agreed output kept | a request like 4, then `Please add the interest rate of the account as a further feature, then go ahead and prepare the statement.` | the revised statement returns exactly the agreed columns (key, features); the verification report shows `projection: no_defect` | yes, one run [C-L01] |

Template wordings available for 1-3 are the `executable.orig_request` fields in `nl2sql/knowledge/data/institutional_pack.json`. List them with:

```bash
python -c "import json; [print(e['executable']['orig_request']) for e in json.load(open('nl2sql/knowledge/data/institutional_pack.json'))['entries'] if e.get('executable')]"
```

The live smoke of the corrected build ([C-L01], 10 requests) ran workflows 4, 5-like (a revision) and 10; it showed the paths working, not a rate. In one of its runs the model's own specification restricted the population to accounts with status 'Current'; the statement kept that specification, which is why the specification and the statement are both shown before approval.

## What a demonstration does not show

- **Model quality.** The scripted model shows none, and one live run per workflow is not a rate.
- **Semantic correctness.** Every report states `semantic_fidelity: unestablished`.
- **Multi-user operation.** There is no authentication, and the principal is configuration.
