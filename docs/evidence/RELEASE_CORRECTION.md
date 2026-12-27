# Release correction record

The bounded correction pass between the independently evaluated candidate and the build released as v2.0.0. It fixes what the independent evaluation found, changes nothing else, and says for each change what was checked and what was not.

## 1. Identity

| | Frozen candidate (independently evaluated) | Corrected candidate (released as v2.0.0) |
| --- | --- | --- |
| Commit | `7249200c966fbfa262d3ba97643790ae54513405` | the commit that contains this file (a file cannot hold the hash of its own commit; the hash and tree are recorded in [release/PUBLICATION_PREPARATION.md](../release/PUBLICATION_PREPARATION.md) and in the hand-off) |
| Tree | `97dee2f1d464526bf29e07117d2fa2465663fd3c` | recorded with the commit |
| Institutional pack SHA-256 | `3ca039c9e32c364e5a8113054176578841056498a2c7fce6979d8f63937b0abe` | `15a41e581e13bd4ea780c9236b5de4cd793cb103439e11a51949376ffae4e20d` |
| Pack size | 675,777 bytes, 192 entries | 672,593 bytes, 192 entries |
| Offline suite | 2,134 passed, 3 skipped, 1 expected failure | 2,186 passed, 3 skipped, 1 expected failure (983 s) |

The corrected branch is `release/correction`, based on the frozen commit. The publication documents of the earlier preparation (`b4aa0a8`) and the earlier assembly (`00607d41…`) are unchanged and not pushed.

**Runtime difference against the frozen candidate** (`git diff --stat 7249200 -- nl2sql app scripts requirements.txt pyproject.toml evaluation/original_assets`): 16 files. New: `nl2sql/consultation/contract.py`. Modified: `consultation/{controller,gateway,progressive,prompts,sqlcheck,verify}.py`, `knowledge/{repository,service}.py`, `knowledge/construct/{build,sqlstruct}.py`, `m20/context.py`, `retrieval/context.py`, `app/consultation_app.py` (one line: references checkbox default), and the pack and its manifest. No dependency, script, database fixture or evaluation asset changed. Tests added or edited: 9 files.

## 2. Rules followed
- The evaluated candidate, the earlier publication assembly and all evidence are preserved; the work is on a separate branch.
- No sealed case, reference, hidden requirement or private trace of the independent evaluation was opened. Controls are written from the catalogue and from exposed development material.
- No evaluation definition was changed to improve a reported figure. Where our harness defines a quantity differently from the independent one, both numbers are given.
- No new architecture: no embedding service, vector store, reranker, agent framework, template library, database or benchmark infrastructure.
- Nothing was pushed, merged or tagged. No shared serving infrastructure was touched.

## 3. Defect-by-defect resolution

| Id | Finding | Root cause | Change | Evidence | Remaining |
| --- | --- | --- | --- | --- | --- |
| W0-02 (P1) | 15 of 66 templates refused at reuse | `sqlstruct.analyse` attributed every unqualified name in a single-table statement to that table, so SELECT output aliases (`segment`, `record_count`, `month`, `average_value`) became "columns" that the catalogue does not have | `resolve_columns`: per-SELECT-scope classification into physical, output alias, derived, unresolved (PostgreSQL name resolution); unresolved identifiers refuse construction; the build fails on a non-catalogue column; pack rebuilt | 0 unresolved and 0 parse failures over 10,000 statements; exactly the 15 affected entries changed (3 per family), 177 byte-identical; two builds byte-identical; **66/66 eligible** through the real consultation path, **66/66 equal to the independent reference**, 66/66 delivered after a fresh approval; before: 51/66 | none known; the 15 templates are exact-only, so no L2 binding was affected |
| E6B-SW (P2) | generic words carried irrelevant playbooks; recipes withheld | function words in the query; playbook floor 4 in a 192-entry repository | explicit `ReferencePolicy`; function words dropped for recipes and playbooks; playbook floor 10; pattern floor 18; recipe floor 18 and margin 1.4 kept; **references opt-in** | playbook precision 0.687 to 0.910, coverage 0.682 to 0.616; off-domain requests with a reference 12/12 to 0/12; pattern precision 0.951 to 0.969, coverage 0.944 to 0.892; recipe paraphrases 11/20 to 12/20 offered, wrong-topic offers 1 to 0; five-by-five recipe sweep: no setting beats 18 and 1.4 without a disproportionate rise in uncovered-topic offers | coverage on independently worded requests is low; uncovered-topic recipe offers about 9%; no benefit of injection shown, hence opt-in |
| E1-PROG (P2) | the deterministic clause loop lowered recall | design choice never measured | `RetrievalBudget.clause_decomposition=False` | 350 development scenarios: 0.4114 single, 0.3029 with the loop, 0.4143 default; P95 47.5, 192.4, 60.1 ms | the loop stays available as an opt-in |
| E3-PROJ (P2) | extra or omitted columns | nothing checked the projection before approval | `contract.py`: output contract from the agreed specification; told to the SQL step; static check with one repair; result property; never trims | output-name reader equals PostgreSQL on 10,033 of 10,033 statements; own statements pass 6,040/6,040; dropped feature flagged 2,300/2,300; extra column flagged 2,300/2,300; regression tests | live effect with a model is a hypothesis for the independent confirmation; verbose `recommend` turns were not changed |
| CTX-BUDGET (P2) | context-budget refusal despite retrieval | a needed table kept a weak role (neighbour) and the budget loop dropped it when another needed table was included | required tables are pinned in place before others are included | exposed development scenarios: 8 of 350 lost a required table (every one had been retrieved), now 0 of 350; a catalogue-built control reproduces and fixes it | 7 of 350 packs exceed the nominal 4,000 tokens (maximum 4,450), inside the 13,384-token limit |
| W0-01 (P3) | bare `TimeoutError` escaped the turn | not in the controller's exception list | gateway translates it to `ProviderError` on both call paths | 3 controls, 2 of which fail without the fix; a slow client abandoned at the deadline is still a deadline outcome | the HTTP request of an abandoned turn still runs to its own timeout |
| E5-TOK (P2) | relationship text block: +37.4% prompt tokens, no accuracy change | redundancy with inline foreign-key hints | **not changed**; documented. The graph services are retained | independent ablation | a compact block or none was not designed or tested |
| E10-M (P3) | 62 of 283 mutants undetected | fixtures lack NULL-heavy and boundary rows | **not changed**; denominator corrected to 283 in all documents | independent breakdown | open |
| PROD-WS (P3), W0-03 (P3) | non-durable workspace; sealed labels in an unpublished early commit | design; history | **not changed in code**: production extension described; the release assembly is a squashed commit | see the publication preparation | open decisions for the owner |

## 4. Final frozen default configuration

| Setting | Value | Changed |
| --- | --- | --- |
| Schema ranker | plain BM25 (BM25F selectable) | no |
| Catalogue context budget | 4,000 tokens; pinned tables are never dropped | pinning in place: **yes** |
| Request limit | 13,384 tokens (16,384 window, 3,000 reserve); at most 30 tables named | no |
| Deterministic clause loop | **off** (`RetrievalBudget.clause_decomposition=False`) | **yes** |
| Model-directed retrieve, declared-key expansion, specification pinning | on | no |
| Retrieval operations / decisions / model calls / repairs per turn | 6 / 3 / 4 / 1 | no |
| Turn deadline; model-client timeout | 240 s; 230 s on the page, 90 s library default | no |
| Bare `TimeoutError` from a client | provider timeout (`model_unavailable`) | **yes** |
| Experience references (and the expansion they drive) | **off** (`KnowledgeConfig.references=False`) | **yes** |
| Reference policy when enabled | `release_correction_v1`: function words dropped for recipes and playbooks; floors recipe 18, playbook 10, pattern 18; recipe margin 1.4; one entry per kind; 900 tokens | **yes** (the frozen rule is `FROZEN_7249200`) |
| Executable reuse | on (L1 exact, L2 typed parameters) | no |
| Output contract | on when the specification has a grain key and features | **new** |
| Verification properties | execution, authorization, schema, relationships, arithmetic, temporal, grain, population, features, **projection**, semantic fidelity (always unestablished) | projection **new** |
| Approval | single-use, 600 s, bound to statement, schema, principal, session and specification | no |
| Execution | read-only role, 15,000 ms statement timeout, 1,000-row cap | no |
| Admission | offline authority only; online repository read-only | no |
| Pack | 192 entries, `15a41e58…` | **yes** |

**Policy for the independent confirmation.** The reference policy and the defaults above were fixed here, before the independent confirmation cases were run, and were not tuned on its results; any later change is a separate, separately qualified decision.

## 5. Development evidence
All values are in `evaluation/receipts/release_correction/` and are recomputed into [FINAL_CLAIMS.md](FINAL_CLAIMS.md) (`C-*` rows). The tools that produced them are in `evaluation/tools/`.

| Receipt | Tool | What it shows |
| --- | --- | --- |
| `template_eligibility_before_7249200_pack.json`, `template_eligibility_after.json` | `check_template_eligibility.py` | 51/66 to 66/66; per family; all statements equal the reference; reasons for the 15 refusals |
| `pack_difference.json` | (build, diff) | old and new digests; 15 changed and 177 identical entries; changed fields; determinism |
| `progressive_retrieval_bm25.json` | `retrieval_diagnostics.py --insufficiency` | single, clause loop and corrected default: recall, tokens, latency, stop reasons |
| `reference_selection.json`, `reference_selection_sweeps.json` | `reference_selection_eval.py` | frozen against corrected policy; the calibration grids |
| `required_table_pinning.json` | `required_table_pinning_check.py` | legacy against corrected inclusion order on 350 scenarios |
| `projection_extractor.json` | `projection_extractor_check.py` | output-name reader against PostgreSQL; mutation control |
| `live_smoke.json` | `evaluation/live/correction_smoke.py` | the live smoke (below) |

How the reference-selection evidence was labelled: recipes were rebuilt from half of each topic's construction scenarios and tested on the other half (covered), and with the topic's recipe removed (uncovered); playbooks were rebuilt on a two-fold split of topics and judged against the scenario's primary type; patterns were judged against the intent of held-out Dataset A questions; twenty covered-topic requests and twelve off-domain requests were written for this evaluation. **Caveats:** the half-split messages come from the same generator as the recipes' source messages, so the covered coverage (0.845) is an upper bound (the independent evaluation, on independently worded requests, injected 3 of 8); and the policy was selected on this same exposed material, so its numbers are development estimates.

## 6. Test receipts
- **Full offline suite, once, after the corrections:** 2,186 passed, 3 skipped, 1 expected failure, 983 s, with the asset-dependent tests enabled (log kept with the private review package).
- **New regression files (52 tests):** `test_knowledge_sql_lineage.py` (source-column resolution, including the shipped pack), `test_knowledge_template_eligibility.py` (66 templates through the real path, five families), `test_release_correction_retrieval.py`, `test_release_correction_references.py`, `test_release_correction_context.py`, `test_release_correction_projection.py`, `test_release_correction_timeout.py`.
- **Authorisation and cache integrity, parameter binding, knowledge retrieval, context budget, projection and consultation regressions, timeouts and deadlines, E10-type controls and the Streamlit application tests** are in the suite and passed: `test_knowledge_*`, `test_consultation_*`, `test_stage3a_controls.py`, `test_consultation_app.py`.
- Tests whose scripted statements did not keep their own agreed specification (three) were made faithful to it; no assertion about behaviour was weakened.

## 7. Live smoke and resource accounting
**Live smoke** (`evaluation/live/correction_smoke.py`, receipt `live_smoke.json`; release defaults: executable reuse on, references off; deployed model Qwen3.8-27B BF16 on the shared server, read-only API calls only). **10 model requests attempted, 10 ok, 0 failed; 35,936 prompt and 3,211 completion tokens; 10 of the 20 allowed.** The endpoint's availability was confirmed with a read-only models call before any request.

| Check | Result |
| --- | --- |
| Projection, two fully specified requests (one row per credit account; one row per consumer) | the delivered columns were exactly the agreed ones (key plus features, no extra column): projection `no_defect` in both; 2 model calls each, no repair needed |
| Projection after a revision that added a feature (interest rate) | the revised statement returned the added column; projection `no_defect`; no omitted column |
| Restored template families (segment metric, top segment, monthly volume) | each reused at **L1 with 0 model-written SQL calls** (1 decision call each); after approval the rows equal the independent reference (3 of 3) |

**What the smoke does and does not show.**
- It shows the changed paths work against the real model: the new prompt and payload produced valid output, and the restored templates run end to end.
- It does **not** show that the output contract changes a model's behaviour. The model kept the contract on every first attempt, so the static check and the repair path were never triggered live; there is no comparison with 7249200 on these requests.
- It is not a correctness test of the delivered datasets. In the second request the columns matched the contract, but the statement returned 60 of 100 consumers: the model's own *specification* (written one step earlier, with `proceed=true`) restricted the population to consumers with a tradeline whose status is 'Current', which the analyst had not asked for, and the SQL kept that specification. The output contract cannot catch a specification that drifts from the request, and verification correctly leaves `semantic_fidelity` unestablished. The analyst sees the specification and the statement before approving; that approval is the control.

**Resource accounting.** Corrections: 0 model requests (all deterministic or offline). Smoke: 10 requests. Total new development requests: **10 of the 20 allowed**, including all retries and failures (there were none). Offline work used one disposable PostgreSQL at a time and no GPU.


No request was made on the independent evaluation's allocation, and its campaign was not duplicated. The shared server was only called through its public API; nothing was restarted or reconfigured.

## 8. Remaining limitations
- Independent confirmation of the corrected candidate was completed after this record (134 live requests on 36 new cases; a pass with one minor finding, `CORR-01`, left as a documented limitation by the owner's decision because fixing it would change this confirmed build): see [../evaluation/FINAL_EVALUATION_REPORT.md](../evaluation/FINAL_EVALUATION_REPORT.md) and the `I-CONF-*` rows of [FINAL_CLAIMS.md](FINAL_CLAIMS.md).
- Experience references: no benefit shown; selection improved but remains weak on independently worded requests; opt-in.
- The output contract's effect on a real model is unmeasured beyond the smoke.
- A pinned context can exceed its nominal budget (never the request limit).
- The relationship text block is retained unchanged although redundant for accuracy.
- 62 of 283 template mutants are undetected; only 22 question forms are verifiable.
- Live concurrency was measured at three points on a shared server.
- Not addressed by design: durable sessions, authentication, abortable requests, expanded templates, new retrieval infrastructure.
- The question generator that produced the original data was not recovered.

## 9. Reproduce
```
export QA_ORIGINAL_ASSETS_DIR=/path/to/assets
python scripts/build_knowledge.py --out DIR                                     # pack 15a41e58…, byte-identical on rebuild
python evaluation/tools/check_template_eligibility.py                           # 66/66
python evaluation/tools/retrieval_diagnostics.py --insufficiency --out FILE
python evaluation/tools/reference_selection_eval.py --out FILE --sweeps FILE2
python evaluation/tools/required_table_pinning_check.py --out FILE
python evaluation/tools/projection_extractor_check.py --out FILE
python -m pytest tests -q
```
