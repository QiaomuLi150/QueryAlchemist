# Live development qualification of the integrated system (final implementation milestone)

> **Version.** This page records development runs of the **pre-evaluation** build (code `a3b4081`, with the qualification pack and, for the shipped-pack confirmation, `29a4675`), before the independent evaluation of `7249200` and before the release corrections. Nothing here is evidence about the corrected candidate; see [evidence/RELEASE_CORRECTION.md](evidence/RELEASE_CORRECTION.md) and [evaluation/FINAL_EVALUATION_REPORT.md](evaluation/FINAL_EVALUATION_REPORT.md).

A bounded, pre-registered comparison of three configurations with the deployed model on **exposed development material only**: D0 (schema RAG and the PK/FK graph), D1 (D0 plus experience references and graph-validated expansion), D2 (D1 plus executable reuse of independently verified templates). The design is in [`evaluation/live/PREREGISTRATION_FINAL.md`](../evaluation/live/PREREGISTRATION_FINAL.md); what changed after it was committed is in [`evaluation/live/DEVIATIONS_FINAL.md`](../evaluation/live/DEVIATIONS_FINAL.md). Scale is small and every cell is one run: results are descriptive and claim no significance.

**Environment.** Qwen3.8-27B in bfloat16 on vLLM 0.28.0 (shared server, not touched), temperature 0, thinking off, strict JSON schema, 16,384-token window, about 8 tokens per second per stream. 96 recorded requests (92 answered; 4 failed: 2 client timeouts at 230 s in the abandoned first Q run, 2 intended 12-second-deadline cases); 347,041 prompt and 37,361 completion tokens; the registered cap was 120. The prompts, retrieval rules and controller were those of commit `a3b4081`; later commits changed only the template pack's instance selection (confirmed live, below), the workspace bookkeeping and the page's model timeout.

## Consultation quality: D0 against D1 (phase Q, held-out topics)

Four topics were held out of the *qualification pack* (the recipes, and the playbook statistics, were built without them) by a rule fixed before any run: `application_funnel`, `delinquency_cure`, `mortgage_escrow`, `shared_account_liability`. Eight scenarios (one Dataset B and one Dataset C scenario per topic; only the first message is sent). They remain exposed, construction-covered material at the family level for playbooks and are not presented as unseen evidence.

| | D0 | D1 |
| --- | --- | --- |
| Runs, model calls | 8, 8 | 8, 9 |
| All required tables in the final context | 4 of 8 | 4 of 8 |
| Required tables found, context of the last decision (first decision) | 24 of 30 (24) | 25 of 30 (23) |
| Context flagged sufficient | 3 of 8 | 3 of 8 |
| Actions | recommend 6, reply 2 | recommend 6, reply 2 |
| SQL forced on an exploratory (C) scenario | 0 of 4 | 0 of 4 |
| Recommended tables inside / outside the verified set | 13 / 19 | 15 / 21 |
| Timeouts | 0 | 0 |

Reading: **references did not improve table coverage or the recommendations on held-out topics.**
- Two D1 runs were offered a neighbouring topic's recipe (`application_funnel` ← `underwriting_decisions`; `delinquency_cure` ← `mortgage_ltv`).
- In the second, the expansion accepted `secured.mortgage_loans` and `secured.properties` (they exist, are authorised and are connected by declared keys). Under the context budget this displaced a required table: the first decision saw 2 of 6 required tables against D0's 3 of 6. The model then asked to retrieve, and its last decision saw 4 of 6.
- Graph validation protects against fabricated or unauthorised tables, not against topical displacement.
- The recipe floor and margin (calibrated offline on other topics) did not prevent the two neighbouring offers on eight held-out messages.
- Playbooks were offered for every scenario. Offline, first-message cue words pick the matching scenario type for 310 of 490 construction messages (two-fold hold-out by topic).

*Correction (publication preparation).* An earlier version of this page reported only the first-decision measure (24 vs 23 of 30) and described the run as "the model proposed profiling a mortgage-valuation table". That detail came from an abandoned earlier run; in the reported run both arms replied. The summary tool had read the context recorded after the first gather, not the context of the turn's last decision. The receipt (`evaluation/receipts/final_milestone/live_qualification.json`) now gives both.

Not measured here: the effect of a recipe for a topic that exists in the pack (the release pack has all 28; offline, the own-topic recipe is the top retrieval for 477 of 490 construction messages, which is a retrieval figure, not a quality result).

## Executable reuse: D1 against D2 (phase R, final code)

Five questions from verified templates: an exact repeat of a verified question, a numeric and a category parameter change, a near miss (one phrase changed) and the same question asked again in the same session. Results are compared with the independent oracle.

| | D1 (references, no reuse) | D2 (references and reuse) |
| --- | --- | --- |
| Delivered, matching the independent reference | 4 of 4 | 4 of 4 |
| Reuse level reached | none | L1 exact, L2 number, L2 category (3 of 4 delivered questions) |
| False reuse (wrong rows, or a near miss reused) | 0 | 0 |
| Model calls for the five questions | 9 | 6 |
| Tokens | 31,763 | 24,566 |
| The near miss | model wrote the statement | no template matched as a whole: the model wrote the statement |

A final confirmation on the *shipped* pack (6 requests) gave the same pattern: L1, L2 (number), L2 (category) all correct at one model call each, the near miss not reused, and the repeat reused at L1.

The fifth question of the main run (the same question again in the same session) was answered by the model with a reply rather than a second lookup in both arms, so no warm repeat was measured. In the first reuse run (before the fix described in the deviations) the model wrote a wrong statement for the record-count question (51 rows counted against 100); the verified template returns the right statement every time it matches. Reuse saved one model call per hit; the remaining call is the decision. Latency differences are within the contention noise of concurrent streams.

## Smoke workflows (final code)

* **Fully specified request.** One turn, two model calls, no question asked: specification, then a statement for approval; after approval the dataset equals the independently written reference on all 100 rows and columns (strict comparison).
* **Revision voids the approval.** A revision after a pending statement: the earlier approval was refused ("the specification changed after this statement was written").
* **Profiling.** The model proposed a profile of `collections.delinquency_events`; the application built the statement (no SQL call), the analyst approved, and the reply states what is established (100 rows, dates 2024-01-01 to 2025-12-28, no missing values in the named columns) and what is not (history per entity, label completeness, point-in-time correctness).
* **Deadline.** A turn with a 12-second deadline ended with `failure=deadline` at 12.0 s, the late reply was discarded, the session stayed usable; it was not reported as a clarification.
* **Streamlit.** The real page, driven by the deployed model: no exceptions; a verified template question reused at L1 and approved; the dataset request produced a specification (no statement in that turn in the final run; in the first Streamlit run it produced one, so this varies); the confirm button is labelled as intent only; both experience switches are shown.

## What this does and does not show

* The mechanics work with a real model: governed reuse is correct and cheaper per hit, profiling and deadlines behave, nothing a user does reaches institutional experience.
* Experience references are not shown to help on held-out topics at this scale, and a neighbouring topic's recipe can displace relevant context.
* Reuse needs the analyst's wording to match a verified template as a whole; a paraphrase gets references only. Template coverage is 66 questions of 10,000.
* Semantic fidelity remains `unestablished` for every delivered dataset; coverage figures are structural.
