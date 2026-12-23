# E-P3-C Complete-Workflow Concurrency Replay Result (`EP1_INDEPENDENT_V1`)

- **Status:** COMPLETE (`EXIT_CODE=0`, `stopped=null`, `40/40` workflow runs finished cleanly across `C=4` and `C=8`, `0` timeouts, `0` prompt-token parity diffs, `max_parity_diff=0`, `max_inflight=8`)
- **Application:** Frozen QueryAlchemist `V1.2.1` (`fdd33505765ec67db6b374878a905a2c0ecc652a`, tree `0a085e218747e17550e14f427d3ad5328d79f666`) — `A0` only
- **Workload:** All `20` supported consultations from `EP1_INDEPENDENT_V1`, `LendingDB(applicants=20000, unlabeled=2000)` (`SEED=22`)
- **Endpoint:** `http://127.0.0.1:8006/v1` (`Qwen/Qwen3.8-27B-INT4`, `max_model_len=16384`, `max_tokens=3000`, `timeout=360 s`, GPU 5 shared `pid 848910`)
- **Window (Attempt 2):** `2026-12-22T23:29:10Z` → `2026-12-22T23:53:51Z` (`1,479.52 s` wall)
- **Prior stopped Attempt 1 preserved unmodified:** `../ep3c/attempt1/` (`SHA256SUMS`: `048abcb755256b901ab968922352c6e39836fc00a580e7dfb99b1e28249fd862`; completed `C4` Wave 1 `4/4` correct in `146.14 s` / `1.64 correct/min`, stopped entering Wave 2 because `pg_monitor.Monitor.statements()` does not advance `self.offset` and v1 lacked a `mon.mark()` reset before each wave).

## 1. Concurrency Scaling Summary (vs Sequential `E-P1 A0` Supported Baseline)

| Concurrency | Waves | Correct (`n=20`) | Incorrect (`n=20`) | Incomplete (`n=20`) | Chat calls | Wall time (s) | **Correct datasets / min** | Relative speedup | Call latency P50 / P95 / Max (s) | Output tok/s (wall) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|
| **`C=1` (seq `E-P1 A0`)** | — | `14 / 20` | `1 / 20` (`D02`) | `5 / 20` | `65` | `2,443.22` | **`0.34`** | `1.00×` | — | `18.08` (`44,171 / 2,443.22`) |
| **`C=4` (`E-P3-C` v2)** | `5` (`4×5`) | `13 / 20` | `1 / 20` (`D02`) | `6 / 20` | `64` | `810.45` | **`0.96`** | **`2.82×`** | `40.89 / 65.44 / 73.19` | `53.25` |
| **`C=8` (`E-P3-C` v2)** | `3` (`8,8,4`) | `14 / 20` | `1 / 20` (`D02`) | `5 / 20` | `65` | `658.16` | **`1.28`** | **`3.76×`** | `46.00 / 86.05 / 93.73` | `67.15` |

## 2. Outcome Consistency Across `C=1`, `C=4`, `C=8`

- **`19 / 20` cases matched identically** across sequential `E-P1 A0`, `C=4`, and `C=8`:
  - Consistent `correct` (`13` cases): `P01–P04, M01–M03, G01, D03–D04, R02–R04`
  - Consistent `incorrect` (`1` case): `EP1-D02` (`approve -> published`, `verified=True`, same operator defect in all 3 runs)
  - Consistent `incomplete` (`5` cases): `D01` (`unverified`), `G02` (`generate_sql -> incomplete`), `G03` (`invalid_plan`), `M04` (`invalid_plan`), `R01` (`ask -> invalid_plan`)
- **Single outcome flip (`1 / 20`):** `EP1-G04` was `correct` in `C=1` and `C=8`, and `incomplete` (`generate_sql -> incomplete`) in `C=4`. Zero new incorrect publications were introduced by concurrency.

## 3. PostgreSQL Authorization Reconciliation (Wave-Level Pooled Audit)

| Level | Waves | Session-start `CATALOG_SAMPLE` reads | Post-session reads total | Authorized execution | Authorized verification | Authorized other | Unauthorized | Ambiguous attribution | Unlogged audit records |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`C=4`** | `5` | `920` (`46 × 20`) | `61` | `15` | `46` | `0` | **`0`** | **`0`** | **`0`** |
| **`C=8`** | `3` | `920` (`46 × 20`) | `66` | `16` | `50` | `0` | **`0`** | **`0`** | **`0`** |

## 4. Combined `E-P3-C` Resource Ledger (Attempt 1 + Attempt 2 vs Authorized Ceilings)

| Resource | Attempt 1 (`ep3c/attempt1/`) | Attempt 2 (`ep3c/attempt2/`) | Combined | Authorized Ceiling |
|---|---:|---:|---:|---:|
| Chat calls | `12` | `129` (`C4`: `64`, `C8`: `65`) | **`141`** | `220` |
| Prompt tokens | `42,080` | `591,264` (`C4`: `294,688`, `C8`: `296,576`) | **`633,344`** | `1,980,000` |
| Completion tokens | `8,054` | `87,354` (`C4`: `43,159`, `C8`: `44,195`) | **`95,408`** | `660,000` |
| Wall time (s) | `156.43` | `1,479.52` | **`1,635.95`** | `3,600` |
| Non-chat requests (`/v1/models`) | `1` | `1` | **`2`** | `2` |
| Embeddings | `0` | `0` | **`0`** | `0` |

## 5. Required Qualifiers & Methodological Limitations
1. **Authorization audit qualifier:** All `8` waves recorded `0` unauthorized analytical reads **after session start** and `0` unlogged audit records. Before task turns began, each session performed `46` bounded `CATALOG_SAMPLE` value-sampling reads (`920` per level). Because `pooled_audit()` reconciles concurrent statements wave-by-wave by exact SQL hash (`ambiguous_attribution = 0` here because queries differed across slots), this establishes pooled wave-level reconciliation rather than kernel-level per-principal isolation.
2. **Wave-tail straggler effect:** Closed waves wait for the slowest consultation per wave; `C=8` Wave 3 only contained `4` cases (`20 = 8 + 8 + 4`), so `C=8` throughput (`1.28 correct/min`) slightly understates steady-state `C=8` saturation.
3. **Ambient GPU 5 contention:** `nvidia-smi` recorded `75,692 → 77,797 MiB / 81,920 MiB` (`99%` utilization) across co-resident processes (`pid 848910` `VLLM::EngineCore` at `34,262 MiB`). Notice `C=1 → C=4 → C=8` achieved **`2.82×` / `3.76×` speedup** rather than linear `4× / 8×` due to shared-GPU compute contention and wave barriers (not isolated hardware capacity).
4. **Sequential baseline comparability:** The `C=1` comparator uses the `20` supported `A0` runs from `E-P1` Attempt 2 (`2,443.22 s` wall, interleaved with `A1` runs on the same shared GPU ~1 hour earlier), so absolute speedup ratios are descriptive rather than strictly controlled randomized A/B measurements.
