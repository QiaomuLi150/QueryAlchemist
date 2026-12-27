# Live integration qualification (Stage 3A)

> [!NOTE]
> **Superseded settings (Stage 3A record, unchanged below).** Since this run: the analyst-confirmed experience level was removed, and analyst confirmation now records intent only, with admission offline only. The page's model timeout default is 230 s, not 90 s. A turn has at most 4 model calls under a 240 s deadline. See [LIVE_QUALIFICATION_FINAL.md](LIVE_QUALIFICATION_FINAL.md).

A pre-registered smoke campaign that drives the integrated consultation with the deployed language model on the original 100-table database (real PostgreSQL, read-only role, governed approval), plus the Streamlit page. It qualifies the integration for independent evaluation; it is **not** a benchmark: 15 workflows cannot estimate a rate and no figure here is reported as one. Plan and budget: `evaluation/live/PREREGISTRATION.md`; what changed after the first results: `evaluation/live/DEVIATIONS.md`.

## Environment

Served model Qwen3.8-27B in bfloat16 (no quantisation) behind vLLM 0.28.0, 16,384-token window, 4 concurrent sequences, shared with other users and never restarted or reconfigured; one request at a time from the campaign; temperature 0, thinking off, strict JSON schema output, 3,000-token reply limit; client timeout 180 s (one labelled re-run at 420 s). During the campaign the server generated 6.6-9.5 tokens per second per stream (median 8.4). 121 requests were made in the campaign's phases (13 failed, all timeouts); the largest prompt was 5,430 tokens against the application's 13,384-token request limit; the application's token estimate never under-counted the server's count (it over-counts by about 20%).

## Results that matter

| | Outcome |
| --- | --- |
| Direct question on one table; aggregation across three tables; ratio with a fan-out trap; temporal-features dataset | each delivered a result equal to an independently written reference on the fixed candidate (the first run, before the fixes, failed three of these four) |
| Population and grain clarification; requirement revision | each delivered a result equal to its reference on the earlier candidate (not re-run after the fixes); the revision invalidated the earlier approval |
| Payments by region through an intermediate relation | **no result**: retrieval missed the payments table and the model asked a clarifying question instead of retrieving (not re-run; retrieval was not changed) |
| Dataset lifecycle (specification, build, approval, verification, side lookup, guidance, export, confirmation) | complete and correct; the side lookup did not disturb the dataset |
| Unsupported modelling objective | nothing was built |
| Open-ended consultation | three approaches grounded in real tables, none invented; it completed only with a 420 s timeout (about 2,000 reply tokens) |
| Retrieval, first message only, 22 development scenarios the model answered | all required tables found by one retrieval in 6 (27%), by the deterministic loop in 6, after model-directed retrieval in 6; the model chose to retrieve in 1 of 22 and asked or answered instead in the others |
| Exact reuse of independently verified experience | the SQL-generation call was saved (2 model calls against 3 cold; 106 s against 171 s); rows identical to the cold run; a new approval was required and the earlier one was not reused |
| Parameterised reuse | not reached live: a literal that appears several times in a model-written specification defeats template derivation (a known limitation) |
| A near miss (another aggregate) | a recorded miss; the model wrote it |

Execution success, static checks and the analyst's approval are not evidence of correctness: every workflow's result was compared with a reference. `semantic_fidelity` stays unestablished in every report.

## Limits that matter

* At the observed speed any reply of more than about 1,500 tokens cannot finish inside 180 s, and the application's default client timeout is 90 s. One in four probe requests timed out. A deployment on a shared server needs a longer timeout, shorter replies, or streaming.
* One model, one server, a small sample, one labeller for miss classification.
* The static checks cannot see a wrong population, or any error no description or specification contradicts; analyst-confirmed experience can therefore contain one (it is exact-reuse only and labelled).
* Authenticated identity and durable distributed jobs are not restored.
