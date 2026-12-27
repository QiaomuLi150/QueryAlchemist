# Pre-registration: bounded development qualification of the integrated system

Written before any model request of this milestone. Exposed development material only; no sealed evaluation asset is read or referenced.

## Question
Does institutional experience (references; verified templates) help the consultation, and does it do harm? Three arms, same model, database, authorisation and deadline settings:

| Arm | Schema RAG + PK/FK graph | Experience-reference retrieval and expansion | Executable reuse |
| --- | --- | --- | --- |
| D0 | yes | no | no |
| D1 | yes | yes | no |
| D2 | yes | yes | yes |

## Material
* **Held-out topics.** Topics present in both Dataset B and Dataset C (construction splits), sorted; every fifth; the first four. Fixed by this rule before any run. The recipes of those topics are removed from the *qualification pack* (built by the same command with `--holdout-family`); the release pack contains them. Playbooks (strategies per scenario type) and computation patterns stay, because they are not topic-specific. A held-out topic is therefore unseen as a recipe but its scenarios are still **construction-covered** material at the family level for playbooks: it is exposed material and is reported as such, not as unseen evidence.
* **Scenarios.** For each held-out topic, the first variant of one Dataset B scenario and one Dataset C scenario (8 scenarios). Only `initial_user_message` is sent. Gold fields (required tables, required clarifications, acceptable directions) are used only to score, never given to the system.
* **Reuse workload.** Verified templates of the qualification pack: an exact repeat, a numeric parameter change, a category parameter change, a near miss (one phrase changed) and a second exact repeat in the same session.
* **Smoke workflows.** A fully specified dataset request, a revision that must void the earlier approval, a profiling request, and a turn with a short deadline.

## Budget (hard caps, failures and timeouts count)
120 attempted model requests in total: phase Q (consultation quality) 56, phase R (reuse) 30, phase S (smoke) 22. Prompt tokens at most 1,000,000, completion tokens at most 200,000. If a cap is reached the campaign stops and reports what was completed. The processing deadline is the product default (240 s), the client timeout 230 s; the shared server is not touched.

## Measures
* Q (D0 vs D1): required-table coverage of the final schema context; context sufficiency flag; action taken (ask, recommend, specify, profile); for exploratory scenarios whether a statement was forced; for partial scenarios whether a question was asked and whether it concerns what only the analyst can settle; recommended tables outside the verified set; model calls, tokens, latency, timeouts.
* R (D1 vs D2): reuse level reached; model calls, tokens, latency cold against warm; correctness of the delivered rows against the independent oracle; false reuse (a reused statement whose rows differ from the oracle, or a reuse of a near miss).
* S: fully specified request reaches a statement for approval without a question; the statement's rows against an independently written reference; the earlier approval is refused after a revision; the profile is approved and its established / not-established wording is present; a turn that cannot finish within its deadline ends with `failure=deadline` and a usable session.

## Interpretation rules
* Scale is small (8 scenarios, a handful of reuse questions, one model, one run per cell): differences are descriptive. No significance is claimed.
* A timeout or budget-exhaustion case stays in every denominator.
* Retrieval coverage, a coverage proxy, is not semantic correctness. Semantic fidelity remains `unestablished` for every delivered dataset.
* The release pack is not evaluated here on held-out material; its recipes cover the construction topics by design.
