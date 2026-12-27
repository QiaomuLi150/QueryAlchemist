# Stage 3A: deviations from the pre-registration, and what was changed after the first live results

Recorded as they happened. Nothing was removed from the campaign record: every attempted request, including failures, is in the private evidence set.

## Deviations
1. **Retries and timeouts.** The pre-registered per-request timeout (180 s) was reached by 3 of 42 requests in phase A, 2 of 27 in phase D and about a quarter of the probe's requests. The deployed server, shared with other users, generated 6.8-9.5 tokens per second per stream during the campaign (median 8.5), so any answer of more than about 1,500 completion tokens cannot finish in 180 s. Each timeout ended its turn cleanly with a message (the model-failure handling added before the first request) and the workflow continued where it could.
2. **A mis-planned probe start.** The first launch of phase B ran the smoke workflows because the plan was not restricted to probe items (harness bug). It was stopped by its process id after 4 requests; its output is kept apart; the 4 requests count against the campaign total but not against phase B's cap. Fixed, then phase B was started again.
3. **W06 re-run with a longer timeout.** The open-ended consultation (W06) timed out on its first turn in both runs. It was re-run once with a 420 s timeout so that its quality could be observed at all; this is the only request run with another timeout and is labelled.
4. **Phase D selection.** Phase D re-ran the workflows affected by a change (W01, W03, W04, W05 with the cache workflows W13-W15, W06, W07), not all fifteen, within its 50-request allowance.

## Changes made after the first live results (each with a test; classes as in the pre-registration)
| Found by | Class | Change |
| --- | --- | --- |
| reading the controller before the first request | B | a model that does not answer ends the turn with a message instead of an exception (live: confirmed 3 times) |
| W04, W05 live | B | tables the conversation's specification needs are pinned against budget pressure (they were the first thing dropped) |
| W03, W05 live | B | a readable table named where a column belongs is imprecise, not unavailable (feature datasets were declared unsupported) |
| W01, W03 live | B | the decision prompt described `lookup` as a "side question"; direct questions are now described as the lookup route |
| Streamlit live | B | a modelling request after a lookup-first start gets its own objective; SQL generation follows the specification's objective |
| controls without a model | B | integer division of aggregates, sibling fan-out, unqualified denied columns, confirmed-but-wrong cache wording |
| independent review (S2-01 .. S2-07) | B | see the resolution matrix |

Prompts, retrieval and the controller were otherwise not tuned. No change was made to improve a workflow's score.
