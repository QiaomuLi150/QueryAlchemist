# Supplementary comparator test report

Evaluator-only harnesses for E11 to E15 ([design](SUPPLEMENTARY_COMPARATOR_DESIGN.md)). Generated from a recorded run; the counts below are measured, not typed.

## Result

**109 tests.** *Recorded at the freeze:* 109 passed, 0 failed, 0 skipped, 59.7 s of test time (the record did not note the environment variable below; the 109th test passes only with it set). *Independent rerun on the merged tree* (offline; no model or embedding call): a bare invocation gave **108 passed and 1 failed in 34.3 s**. The failure is environmental, not a defect: `test_the_retrieval_dev_command_persists_the_embedding_cache_even_when_the_cap_stops_it` drives `retrieval-dev`, which reads the exposed development assets named by `QA_ORIGINAL_ASSETS_DIR`; re-run alone with the variable set it **passed (27.1 s)**. Together that is 109 of 109 across **two invocations** (61.4 s); no single bare invocation passes all 109, and the documentation revision that records this did not re-run the suite because it changes no code. Lint clean under the repository's CI rules (`ruff --select E9,F63,F7,F82,F401,F841,F811`). The deterministic smoke command passes 11 of 11 checks. **No file of the runtime, its tests, the requirements, the workflows, the receipts or the pack differs from the base commit (published `main`, 6a765a9).** No model call and no embedding call was made.

Environment: Python 3.12.3, numpy 2.5.5, psycopg 3.3.9, sqlglot 30.33.0, openai 3.57.0, pandas 3.1.1, pytest 9.2.0; the runtime's disposable PostgreSQL with the original database loaded once per session; a scripted model; a hashing embedder (test double). The runtime's own suite is not part of this run and was not changed.

Command: `python -m pytest evaluation/supplementary/tests -q` from the repository root, with `QA_ORIGINAL_ASSETS_DIR` set to the exposed development assets (the four evaluation files, hashes verified on read; see [REPRODUCE](../REPRODUCE.md)) for the one asset-dependent test. Time: about 35 s for the 108 tests that need only the offline environment, about 60 s with the asset-dependent test. The repository's own `make test` runs only `tests/`, so these tests are an explicit path and change nothing about its CI.

## Tests by file

| file | tests | failed | what it establishes |
| --- | ---: | ---: | --- |
| `test_configs_identity.py` | 17 | 0 | configurations equal the runtime's real defaults; arms differ only by the declared increments; every finding code of the checker belongs to a family; the working tree is the frozen runtime and pack; a changed pack is detected; the runtime never imports the evaluator |
| `test_consult_plan_cli.py` | 17 | 0 | conversational prompts keep the runtime's guidance and drop the typed actions; C3 and C4 are A3 and A4; applicability matrix and plan; A4 only where a template could apply; request bound; C0 to C2 behave as defined; history-only state leaves artifacts current and the outer boundary stops the stale proposal while nothing stale runs; live run refuses without authorisation; manifest |
| `test_entry_points.py` | 4 | 0 | an arm over a substituted retrieval service; the run and replay commands end to end with a fake model; resumption; the cap stops a run cleanly; C3 and C4 are refused as separate runs |
| `test_graphlab.py` | 9 | 0 | G0 adds nothing through the graph; G2 equals the published retrieval and G1 lies between; scope probe has no leaks; relationship validation detects what schema checks cannot and never refuses a legitimate statement; mutations produce the defect they name; parallel keys; graph scale |
| `test_ledger_systems.py` | 21 | 0 | the request cap counts wire attempts; no hidden retry; resumable ledger; per-arm caps; concurrent requests; failure classes; timers; A0 to A4 behave as defined; A0 and A1 make the same first request; A4 equals A3 where no template applies; a finished attempt is skipped |
| `test_replay.py` | 11 | 0 | stage decisions; the outcome labels keep gains, costs and rejections apart; derived A2 equals a live A2 on the same statements; validation variants are filters |
| `test_retrieval.py` | 20 | 0 | metrics on known rankings (including a missing required table); embedder determinism, cache, authorisation guard and request cap without a network; selection rule and tamper-evident freeze; R0+G reproduces the runtime's context exactly; RRF over the stated pools; graph is a separate switch; document fields; both evaluation layers |
| `test_reuse.py` | 10 | 0 | each kind has the outcome the policy gives it; domain is type, sign and ceiling; environment controls; reused statements equal the oracle; mixtures have the stated share and are reproducible; hit path 1 call against 2; projection arithmetic; recorded costs only under identical configuration; live merge |

## Smoke command

`python -m evaluation.supplementary smoke` (6.1 s):

| check | |
| --- | --- |
| runtime and pack are the frozen v2.0.0 runtime | pass |
| configurations match the runtime defaults and are comparable | pass |
| A1 repairs a defect and publishes | pass |
| A2 abstains when the defect survives the repair | pass |
| A3 delivers through the typed consultation | pass |
| matched replay separates the stages | pass |
| hybrid retrieval builds a context through the runtime pipeline | pass |
| C0 conversational reply, no dataset | pass |
| history-only state never executes a stale statement and the outer boundary stops it | pass |
| versioned state presents no stale artifact as current | pass |
| relationship validation flags declared fan-out that schema checks pass | pass |

## Defects the tests found in the harness while it was being built

The checks were useful: six real defects in the evaluator itself were found and fixed before the freeze, each now pinned by a test or by a stronger assertion.

1. **A required table absent from a ranking counted as found whenever K exceeded the ranking's length** (rank was set to length + 1). Missing tables now have infinite rank and `complete_at` is `None`. (Not reachable with full 100-table rankings, but a metric that can be wrong is not acceptable.)
2. **Duplicate texts inside one embedding batch were embedded twice** by the cache wrapper: wasted load on a shared embedding service. Each distinct uncached text is now embedded once.
3. **Query texts were embedded one request each**, which would have meant hundreds of requests on the shared service. The development command now embeds every case question in one batched pass; the request count was measured (about 180 for the nine standard configurations) instead of estimated, after an estimate of 47 was found to be wrong by a factor of four.
4. **Two mis-labelled controls.** A mutant that joined a table to a CTE built from itself was labelled "undeclared join" (it is a self-comparison the declared-key check does not address), and "legitimate" fan-out controls included parent and child tables linked by several declared keys (for which the checker is right to say the key used is not established). The generators now exclude both, and the per-group breakdown keeps gold-derived and graph-derived controls apart.
5. **The out-of-range reuse control was wrong about the policy**: a type-valid value beyond the data's range is accepted (the policy's domain is type, sign and a magnitude ceiling). It became an eligible kind, and genuine invalid-domain controls were built from the domain rules.

6. **The retrieval development command never saved its embedding cache**, found on the first live run: 194 paid-for requests on the shared embedding service were lost. The command now saves the cache even when a cap or an error stops it (test: `test_the_retrieval_dev_command_persists_the_embedding_cache_even_when_the_cap_stops_it`).

## What these tests do not cover

- **The live paths**: a real model through `LLMChat`, a real embedding service, the network, GPU conditions and the shared servers' behaviour. They are the independent evaluator's, by design and by the owner's instruction; the guards that stop the harness reaching them (`--authorized-by`, `authorized_by`) are tested.
- **faiss**: the HNSW branch of `scaleprobe.py` runs in the Anaconda interpreter only (it is absent from the runtime's environment); it was exercised by hand there, and its results are recorded in the development runs, not asserted by a test.
- **Dense and hybrid retrieval quality**: tested for mechanics with a hashing embedder (fusion arithmetic, the full ranking, the cache, the guard, the frozen-parameter file) and never for quality, which needs the real embedder.
- **Model nondeterminism**: the derivation of A0 and A2 from A1 is tested on scripted statements; whether a served model reproduces its first statement is what the optional live checks are for.

## Development runs (class D; exposed material; no model, no embedding)

[development_runs/](development_runs/README.md) records `graph-dev`, `reuse-replay`, `state-replay`, the lexical configurations of `retrieval-dev` and the scale probe, each with its command and the runtime identity.

## Findings from the live campaign (harness limitations; no code changed, the freeze stands)

The independent evaluator's live run (commit `788524a`, 274 requests, all returned) exposed two limitations of the harness that its tests could not. Both were disclosed by the evaluator; neither changes a number in the companion documents beyond what is stated there.

1. **Conversational messages are not persisted.** A `Receipt` stores a hash and a length for each message (`text_sha`, `text_len`, `systems.py`), so the blinded rubric planned for the exploratory conversations could not be applied after the run, and **no score was estimated or filled in**. The study reports behaviour counts for those cases instead ([evaluation §7.3](SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md)). A future freeze should persist the message text under the same access controls as the receipts.
2. **The recorded run list omits the action kind.** The list built from the session's runs (`systems.py`, around line 281) does not carry `"kind"`, so a first scoring that read it counted governed profiling statements as forced dataset statements. The evaluator verified the statement kinds directly (0 dataset statements) and corrected the scoring before reporting. The `kind` is recorded in the proposals (`systems.py`, around line 253).
