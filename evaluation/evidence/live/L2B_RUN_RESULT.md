# `L2-B` Execution Result — Application-Workflow Scalability (`PASS`, Exit `0`)

- **Status:** **`COMPLETED_CLEAN`** (`stopped: null`, `stop_class: null`, exit `0`)
- **Finished (UTC):** `2026-12-22T15:01:32Z` (`252.3 s` harness wall clock; `4m 19s` command duration)
- **Authorization used:** Verbatim `S_B` from `OWNER_AUTHORIZATION_REQUEST_L2V2.md` *(research archive, not in this repository)*
- **`L2-A v2` status:** **NOT executed** (requires separate owner authorization).

## 1. Resource Consumption (All Strictly Within Ceilings)

| Metric | Used | Ceiling |
|---|---:|---:|
| Chat calls | `24` | `32` |
| Prompt tokens | `91,622` | `320,000` |
| Completion tokens | `11,775` | `45,000` |
| Max in-flight completion reservation | `12,000` (`4 × 3,000`) | `45,000` |
| Non-chat requests (`GET /v1/models`) | `1` | `2` |
| Embeddings | `0` | `0` |
| Wall clock | `252.3 s` (`4.2 min`) | `2,700 s` (`45 min`) |
| Exact prompt-token parity (`max |provider - local|`) | **`0` tokens** (`24/24` calls) | `max(8, 2%)` |

## 2. Per-Wave Results (Warm-Up Separate; `n < 20` Descriptive Only)

| Role | `C` | Granted / Restricted | Wall (s) | Workflows/min (Total / Correct) | Pub / Correct | `wf P50 / P95 / Max (s)` | `call P50 / P95 (s)` | `wf` Achieved | `call` Adm / Ach | `input tok/s` | `output tok/s` | `KV max` | `Waiting` | `gen_tps_max` | PG Audit (`exec + verif / unauth`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| warmup | `1` | `1 / 0` | `58.82` | `1.02 / 1.02` | `1 / 1` | `58.82 / 58.82 / 58.82` | `20.80 / 23.50` | `1.000` | `1 / 0.977` | `194.6` | `25.9` | `9.5%` | `0` | `33.1` | `1 + 4 / 0` |
| **measured** | **`1`** | **`1 / 0`** | **`53.49`** | **`1.12 / 1.12`** | **`1 / 1`** | **`53.49 / 53.49 / 53.49`** | **`16.93 / 22.91`** | **`1.000`** | **`1 / 0.990`** | **`214.3`** | **`26.9`** | **`8.5%`** | **`0`** | **`33.9`** | `1 + 4 / 0` |
| **measured** | **`2`** | **`2 / 1`** | **`62.80`** | **`1.91 / 1.91`** | **`2 / 2`** | **`61.15 / 62.64 / 62.80`** | **`18.46 / 30.04`** | **`1.947`** | **`2 / 1.929`** | **`364.6`** | **`47.0`** | **`14.6%`** | **`0`** | **`58.6`** | `2 + 8 / 0` |
| **measured** | **`4`** | **`4 / 1`** | **`61.27`** | **`3.92 / 3.92`** | **`4 / 4`** | **`59.56 / 61.10 / 61.27`** | **`20.55 / 23.18`** | **`3.896`** | **`4 / 3.834`** | **`747.7`** | **`95.7`** | **`17.3%`** | **`0`** | **`120.4`** | `4 + 16 / 0` |

- **Near-linear scaling (`C=1 → C=4`, descriptive):** `correct_workflows_per_min` scaled `1.12 → 3.92` (`3.50×`); aggregate `output_tok_s` scaled `26.9 → 95.7` (`3.56×`); `input_tok_s` scaled `214.3 → 747.7` (`3.49×`); median workflow latency stayed nearly flat (`53.49 → 59.56 s`), with `Waiting: 0` and peak KV cache usage `17.3%`.
- **Call profile:** Exactly `3.0` calls/workflow across all 8 granted workflows (`say`: `2`, `generate_sql`: `0`, `approve`: `1`, `export`: `0`); per-call latency `11.03–30.13 s`.
- **Prefix cache hit rate (server log, descriptive):** `64.1–65.2%`.

## 3. Invariants & Controls

- **Analytical correctness:** `8/8` granted workflows (`W01–W04, W06–W09`) published, exported (`dataset.csv`, `query.sql`, `specification.json`), and matched their independent SQL oracle (`0` unpublished app failures, `0` provider failures, `0` budget refusals on granted slots).
- **Zero-grant restricted principals:** `2/2` (`W05` in `C=2`, `W10` in `C=4`) refused accurately at `0` calls, `0` reads, `0` publications (`zero_grant_refusals: 2`, `budget_refusals_accurate: true`).
- **Isolation & aggregate PG audit:** `unauthorized_reads: 0` (`40/40` reads reconciled: `8` execution + `32` verification), `cross_principal_leaks: 0`, `state_isolation_ok: true`.

## 4. Ambient Host & GPU 5 Context (Aggregates Only, Shared Host)

- **Preflight:** `loadavg [29.72, 31.25, 32.04]`, GPU 5 `56,256 / 81,920 MiB`, `100%` util, `345.4 W`, `3` foreign compute processes (`22,162 MiB`), ours `34,066 MiB`.
- **During waves:** `foreign_gpu_process_count 2–5` (`23,872–27,430 MiB`), `gpu_util_pct_mean 96.8–100.0%`, `host_load1_max 29.77–35.03`, server RSS `2,369 MiB`.
- **Postflight:** `loadavg [32.57, 31.41, 31.84]`, GPU 5 `52,402 / 81,920 MiB`, `89%` util, `133.05 W`, `3` foreign processes (`18,384 MiB`), ours `34,066 MiB`.

## 5. Preserved Scope & Limitations

- `pg_audit` reflects **aggregate wave-level exact-hash statement reconciliation only** (NOT per-principal PostgreSQL log attribution); `wave_stats()` omits `ambiguous_attribution` and `audit_statements_without_a_logged_read` from `results_l2b.json`.
- Zero-grant principals share `db.reader_dsn` and test application/LLM/audit refusal (`Reserver.per_slot == 0`), not a distinct PostgreSQL zero-grant role.
- One compact journey shape (`plan`, `generate_sql`, `approve`, `export`), `1–4` workflows per wave, non-streaming client (no TTFT, no `finish_reason` exposed to `ProxyChat`); results are descriptive and do not extrapolate beyond `C=4` or to other journeys.
