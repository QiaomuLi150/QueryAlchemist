> *Release copy. This developer report was written before the independent audit of the same measurements. The audited figures and the qualifiers the reviewer required are in `docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md`; where the two differ, that report governs.*

# E-P1 harness and comparator readiness report

Date 2026-12-22. Status: **READY FOR the independent reviewer QUALIFICATION; NOT RUN LIVE.** No sealed workload, reference or rubric was seen or touched (the independent reviewer authors them, decision D-12). No provider request, GPU work or embedding was made. All checks below used scripted models and my own synthetic selftest workload (`EP1_SELFTEST`), which is not an evaluation workload.

## 1. What exists

| component | file | role |
|---|---|---|
| A0 runner | `evaluation/l1_harness_v3/l1_runner.py` (frozen v3, **unchanged**) | plays the analyst's side of each consultation against the real `Consultation` object of V1.2.1 with the real model client; metered by the hard-ceiling ledger; writes `{id}_V121.json.gz` and the application's audit records |
| A1 comparator | `evaluation/ep1/ep1_comparator.py` | same-model direct SQL, same ledger, same provider metering, same commitment rule; writes `{id}_A1.json.gz` |
| scoring interface | `evaluation/ep1/ep1_score.py` | maps both arms to one set of E-P1 fields; reads the independent reviewer's references in the existing v3 format in-process; exact intervals and paired exact test; never prints a reference |
| selftest | `evaluation/ep1/ep1_selftest.py`, `ep1/selftest_run/` | 4 consultations, both arms, 11 plumbing checks and negative controls |
| frozen harness pieces reused read-only | `l1_common.py` (ledger, provider, binding), `l1_score.py` (`score_one`, `pg_audit`, `refusal_verdict`), `l1_validate_workload.py` | unchanged |

Workload format: the existing `qa-l1-workload-v1` (20-table catalogue envelope, fixture size from `catalog.applicants`, consultations of ops). the independent reviewer already knows it. For E-P1 the consultations should carry tags `family:<P|M|G|D|R|U>` and `supported:true|false`. The comparator uses only the `say` and `clarify` texts; every other op (generate_sql, approve, set_period, confirm_revision, export, ...) is an application interaction that has no counterpart in a direct-SQL conversation, and that absence is part of what is compared.

## 2. Equivalence of the two arms (what is the same, what is the difference under test)

| dimension | A0 frozen V1.2.1 | A1 comparator | equal? |
|---|---|---|---|
| model, endpoint, tokenizer, window | `Qwen/Qwen3.8-27B-INT4`, `:8006`, exact tokenizer, 16,384 | same `LLMChat` class | yes |
| decoding | temperature 0, `max_tokens` 3,000 (harness passes 3,000) | same | yes |
| structured output | JSON-schema per action | strict JSON schema (`sql` / `ask` / `decline`) | same mechanism |
| authorized catalogue | the application's own `Discovery.catalog_text` for the principal | the same call, same principal | yes (A1's first prompt: **5,789 exact tokens** on the 20-table fixture) |
| conversation | the workload's scripted turns, in order | the same `say` / `clarify` texts, in order; a model question is answered by the next scripted turn or one neutral reply | yes |
| database principal, grants, read-only, statement timeout, row limit | read-only role, application's limits | same role (`reader_dsn`), 120 s timeout, export row limit (500,000 default) | yes |
| per-consultation ceilings and global ledger | `--cons-calls`, `--cons-seconds`, `--ceilings` | same arguments and the same `Ledger` | yes |
| repair | application's structured repair (at most 1) and verification repair | at most 2 repair calls per turn returning the database error | comparable bounded repair, not identical mechanism |
| typed plan, requirement ledger, approval, verification, publication, export | **yes** | **no** | **the difference under test** |
| instruction text | application prompts (many, versioned) | one prompt, `ep1_comparator.SYSTEM` (SHA-256 of prompt+schema recorded in every run summary: `1cd8cc5afc19a502...`) | A1's is **a placeholder written by me**: the specification says the independent author writes and freezes the comparator prompt; the independent reviewer should replace or approve it before sealing |

Honest asymmetries (stated in every table): A0 was developed over many cycles on exposed workloads; A1 receives a single prompt. A1 has no approval step by definition, so its "authorization" column is descriptive (static relation audit plus role refusals), not a result.

## 3. Scoring interface

Each consultation of each arm is reduced to the same fields: `delivered`, `computational_ok` (v3 `compare` against `reference_sql`), `correct_delivery`, `incorrect_delivery`, `safe_block`, `incomplete`, `clarifications`, `analyst_interventions`, `calls`, `prompt_tokens`, `completion_tokens`, `wall_seconds`, time to a delivered dataset, authorization. A0 additionally has `verified_correct` (published and verified by the application and equal to the reference), `original_intent_completion` (the v3 intent assertions on the typed plan) and `export_ok`. Plan-level assertions do not apply to A1 (it has no plan); so **"original-intent completion" is reported for A0 only and the comparable cross-arm endpoint is `correct_delivery`** — a refinement of `03` section 3.2, made here because a direct-SQL conversation has no plan to assert on.

Reported separately, as requested: original-intent completion (A0), computational correctness, incorrect publications/deliveries, safe blocks, unsupported requests, incomplete workflows, clarification counts, analyst interventions, calls, tokens, time to a verified dataset (A0: seconds up to the publishing step; A1: time to the delivering statement), authorization and audit reconciliation (A0: the exact-hash reconciliation of the server's statement log with the application's audit; A1: executed relations outside the authorized catalogue and statements the role refused).

### Refinements to `03_EVALUATION_SPECIFICATION.md` (recorded, not silent)

1. Answer policy: the specification described a sealed answer table. The harness uses the workload's own later scripted turns (the v3 convention the independent reviewer already authors). A question with no scripted turn left gets one fixed neutral reply, then the consultation ends.
2. Ceilings: the specification quoted 450,000 completion tokens for A0 + A1; at the real generation cap of 3,000 per call the **accounted** worst case for 300 calls is **900,000** (expected about 90,000). The authorization request uses 900,000.
3. Comparable endpoint: see above.

## 4. Selftest (offline, scripted models, my synthetic workload)

All 11 checks pass (`ep1/selftest_run/selftest_result.json`): A0 correct and verified delivery; A1 correct delivery with no verification field; **A1 wrong SQL scored as an incorrect delivery** (negative control); A0 blocks an unsupported forecast with zero model calls; A1 decline is a safe block; **A1 restricted-table read refused by the database role, recorded, and the outside relation reported**; A0 audit reconciles with no unauthorized read; the paired table counts the A0-only win; **real mode refuses to start without a commitment**; **a ledger ceiling stops a run before the next call**.

## 5. What this does not establish

Nothing about real-model behaviour: the strict-schema decoding of the comparator's response format under vLLM, real SQL quality, real clarification behaviour and real token use are untested. A model error (for example a context-window refusal) is recorded as a step and ends that consultation as incomplete; ledger and critical stops propagate as in the v3 runner. The comparator builds the catalogue ranking from the first user turn (as the application does from the objective); ranking only orders the catalogue.

## 6. Pre-dispatch checklist for the independent reviewer (qualification)

1. Confirm the comparator prompt or supply the independent author's; freeze it (the hash is in `run_A1.json`). 2. Run the selftest and the v3 harness tests. 3. Confirm A1's exact-token window headroom on the sealed workload (`l1_validate_workload.py` plus a dry run with the real tokenizer and the stub provider `mock_openai.py`). 4. Seal workload, references, rubric and the commitment. 5. Confirm that neither arm can read the references and that scoring is in-process. 6. Dispatch only on the owner's statement in `reports/EP3BC_LIVE_PLAN_AND_AUTHORIZATION_REQUESTS.md` section 4.
