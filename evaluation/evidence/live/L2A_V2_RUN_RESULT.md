# `L2-A v2` Execution Result — Provider-Only Serving Replay (`PASS`, Exit `0`)

- **Status:** **`COMPLETED_CLEAN`** (`stopped: null`, `stop_class: null`, exit `0`)
- **Finished (UTC):** `2026-12-22T15:14:58Z` (`458.7 s` harness wall clock; `7m 44s` command duration)
- **Authorization used:** Verbatim `S_A` from `OWNER_AUTHORIZATION_REQUEST_L2V2.md` *(research archive, not in this repository)*
- **Historical `L2 v1` stopped run:** Preserved untouched in `v1_2_1_l2/evidence/l2/` *(research archive, not in this repository)* (`SHA256SUMS: OK`).

## 1. Resource Consumption (Strictly Within Ceilings)

| Metric | `L2-A v2` Used | `L2-A v2` Ceiling | Combined `L2 v2` (`L2-B` + `L2-A v2`) | Combined Ceiling |
|---|---:|---:|---:|---:|
| Chat calls | `42` | `42` | `66` | `74` |
| Prompt tokens | `374,907` | `420,000` | `466,529` | `740,000` |
| Completion tokens | `21,444` | `126,000` | `33,219` | `171,000` |
| Max in-flight completion reservation | `24,000` (`8 × 3,000`) | `126,000` | — | — |
| Non-chat requests (`GET /v1/models`) | `1` | `4` | `2` | `6` |
| Embeddings | `0` | `0` | `0` | `0` |
| Wall clock | `458.7 s` (`7.6 min`) | `2,700 s` (`45 min`) | `711.0 s` (`11.9 min`) | `5,400 s` (`90 min`) |
| Exact prompt-token parity (`max \|prov - local\|`) | **`0` tokens (`42/42`)** | `max(8, 2%)` | **`0` tokens (`66/66`)** | `max(8, 2%)` |

- **Failure taxonomy:** `42/42` `ok` (`40/40` measured, `2/2` warm-up): `0` `truncated`, `0` `invalid_structured`, `0` `other_finish`, `0` `http_5xx`, `0` `http_4xx`, `0` `transport`, `0` `context_budget`, `0` `parity`, `0` `total_over_180s`, `0` budget refusals.
- **Actual completion lengths at `max_tokens=3000`:** `min = 27`, `median = 586`, **`max = 728`** tokens — confirming that v1's `256`/`512` caps truncated real planning responses, while `3,000` provides comfortable headroom with zero truncations.

## 2. Per-Cell Results (Warm-Ups Separate; `n < 20` Descriptive Only)

| Shape | Role | `C` | `n_ok / n` | Wall (s) | Adm / Ach | req/min (Total / Ok) | `TTFT min / P50 / P95 / max (s)` | `Total P50 / P95 / max (s)` | Decode tok/s (mean/req) | `input tok/s` | `output tok/s` | `comp` | `KV max` | `Waiting` | `gen_tps_max` | `pref_hit` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| plain | warmup | `1` | `1 / 1` | `18.57` | `1 / 1.000` | — | `0.291` (n=1) | `18.57` (n=1) | `31.1` | `479.1` | `30.6` | `568` | `5.1%` | `0` | — | `65.3%` |
| plain | measured | `1` | `4 / 4` | `22.92` | `1 / 0.999` | `10.47 / 10.47` | `0.288 / 0.293 / 0.318 / 0.322` | `1.84 / 15.89 / 18.22` | `34.0` | `1,557.5` | `27.6` | `633` | `5.1%` | `0` | `29.8` | `66.4%` |
| plain | measured | `2` | `4 / 4` | `49.61` | `2 / 1.651` | `4.84 / 4.84` | `0.307 / 3.809 / 5.530 / 5.692` | `21.87 / 30.63 / 31.51` | `26.7` | `719.5` | `34.1` | `1,690` | `13.6%` | `0` | `53.0` | `66.2%` |
| plain | measured | `4` | `4 / 4` | `29.58` | `4 / 2.679` | `8.11 / 8.11` | `3.013 / 5.316 / 8.967 / 9.408` | `19.67 / 29.46 / 29.58` | `19.8` | `1,207.5` | `37.9` | `1,122` | `21.8%` | `0` | `61.1` | `66.0%` |
| plain | measured | `8` | `8 / 8` | `46.13` | `8 / 7.189` | `10.41 / 10.41` | `3.516 / 13.009 / 20.162 / 21.157` | `44.09 / 45.76 / 46.13` | `16.6` | `1,548.3` | `86.4` | `3,986` | `37.8%` | **`4`** | `165.9` | `65.8%` |
| schema | warmup | `1` | `1 / 1` | `26.76` | `1 / 1.000` | — | `5.863` (n=1) | `26.76` (n=1) | `29.0` | `333.6` | `22.6` | `606` | `8.2%` | `0` | — | `65.5%` |
| schema | measured | `1` | `4 / 4` | `103.48` | `1 / 1.000` | `2.32 / 2.32` | `0.341 / 2.561 / 4.575 / 4.583` | `26.09 / 29.30 / 29.70` | `28.5` | `345.2` | `25.7` | `2,664` | `9.5%` | `0` | `31.2` | `65.3%` |
| schema | measured | `2` | `4 / 4` | `56.55` | `2 / 1.955` | `4.24 / 4.24` | `0.360 / 2.842 / 5.031 / 5.129` | `27.73 / 28.33 / 28.35` | `24.5` | `631.2` | `42.9` | `2,425` | `14.6%` | `0` | `52.2` | `65.2%` |
| schema | measured | `4` | `4 / 4` | `36.99` | `4 / 3.855` | `6.49 / 6.49` | `0.957 / 7.093 / 9.349 / 9.643` | `35.79 / 36.90 / 36.99` | `22.5` | `964.6` | `70.8` | `2,621` | `22.8%` | `0` | `102.0` | `65.1%` |
| schema | measured | `8` | `8 / 8` | `51.37` | `8 / 7.500` | `9.34 / 9.34` | `1.019 / 10.570 / 18.979 / 20.014` | `47.62 / 50.83 / 51.36` | `17.2` | `1,390.8` | `99.8` | `5,129` | `40.1%` | `0` | `190.4` | `64.9%` |

*(Note: `plain C=1` had `comp=633` across 4 requests — three short `ask` replies + one `plan` — explaining its higher `req/min` vs `C=2`; aggregate `output_tok_s` increased monotonically in both shapes. `access_lines == n` for every cell.)*

## 3. Descriptive Saturation & Prefix-Cache Observations

- **Saturation flags (`n < 20`, descriptive only):**
  - `plain`: first flagged at `C=2` (`TTFT P95 > 3× C=1 median 0.293 s`; `C=8` reached `Waiting: 4`, `queue_wait_s_p50 = 12.716 s`).
  - `schema`: first flagged at `C=4` (`TTFT P95 > 3× C=1 median 2.561 s`; `C=8` reached `queue_wait_s_p50 = 8.009 s`, `KV max 40.1%`, `Waiting: 0`).
- **Pooled measured regime TTFT (`controlled_causal_ablation: false`, descriptive only):**
  - `plain` `shared_catalog` (`n=10`): `P50=3.264 s`, `P95=16.204 s`, `min=0.288 s`, `max=18.314 s`, `mean=5.470 s` vs `reordered_catalog` (`n=10`): `P50=6.730 s`, `P95=19.343 s`, `min=0.291 s`, `max=21.157 s`, `mean=8.444 s`.
  - `schema` `shared_catalog` (`n=10`): `P50=1.113 s`, `P95=11.025 s`, `min=0.341 s`, `max=13.760 s`, `mean=3.161 s` vs `reordered_catalog` (`n=10`): `P50=7.533 s`, `P95=18.683 s`, `min=4.476 s`, `max=20.014 s`, `mean=9.307 s`.

## 4. Ambient Host & GPU 5 Context (Aggregates Only, Shared Host)

- **Preflight:** `loadavg [36.53, 34.13, 32.80]`, GPU 5 `56,340 / 81,920 MiB`, `99%` util, `133.38 W`, `3` foreign processes (`22,306 MiB`), ours `34,066 MiB`.
- **During cells:** `foreign_gpu_process_count 3–5` (`23,858–25,178 MiB` max), `gpu_util_pct_mean 99.9–100.0%`, `host_load1_max 36.23–38.47`.
- **Postflight:** `loadavg [34.05, 35.61, 34.20]`, GPU 5 `56,854 / 81,920 MiB`, `99%` util, `136.29 W`, `4` foreign processes (`22,680 MiB`), ours `34,194 MiB`.

## 5. Preserved Limitations

Provider-only measurement of one INT4 vLLM server on a shared multi-tenant host/GPU; `n=4–8` requests per cell makes P95 descriptive/near-max; prefix-cache observations are descriptive (`controlled_causal_ablation: false`); ambient load is recorded as context and never corrected for; does not extrapolate beyond `C=8` or to other request shapes.
