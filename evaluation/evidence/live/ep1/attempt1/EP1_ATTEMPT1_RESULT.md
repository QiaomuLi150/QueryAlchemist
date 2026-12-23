# `E-P1` Attempt 1 Execution Result — Stopped Cleanly on `A1` Non-Streaming `180 s` Timeout

- **Status:** **`STOPPED_ON_CRITICAL_GUARD`** (`exit 3`, `5m 55s`, **`4 / 300` chat calls used**, **`E-P3-C` NOT started**, **NO retry performed**).
- **Root Cause (Verified from `ledger.jsonl` + vLLM Log):**
  - GPU 5 was heavily congested by external tenants (`80,628 / 81,920 MiB`, `99%` util, `load avg 48.5–57.9`), halving vLLM decode speed to **`13.8–16.6 tok/s`** (vs `~28–36 tok/s` during `L2`).
  - **`EP1-P01__A0` PASSED 100%** (`delivered: true`, `verified: true`, **`correct_delivery: 1/1`**, `pg_ok: true`, `s_other: 0`, `3` calls, **`0`-token parity** on all `3/3` calls: `8217/8217`, `1057/1057`, `1363/1363`, `136.9 s` total).
  - **`EP1-P01__A1`** started cleanly (`5,520` prompt tokens, KV `5.8%`), streamed internally at **`13.8–16.6 tok/s`** (`KV` grew `5.8% → 6.8%` over `180 s`, **never hung or crashed**), and hit the non-streaming **`180 s` client socket timeout** (`APITimeoutError` at `181.586 s`). At `14.6 tok/s`, a full `3,000`-token non-streaming call takes **`~205 s`**, physically exceeding `timeout=180`!
  - Because `APITimeoutError` returned `0` usage and `0` HTTP access lines, `v3` `Provider` raised `CriticalStop: provider prompt tokens 0 differ from the exact local count 5520 by more than 2%` and halted cleanly.

## Resource Usage (Preserved Attempt 1)

| Metric | Used | Ceiling |
|---|---:|---:|
| Chat calls | `4` (`A0: 3`, `A1: 1`) | `300` (`A0: 200`, `A1: 100`) |
| Prompt tokens | `10,637` (`A0: 10,637`, `A1: 0` settled) | `2,500,000` |
| Completion tokens | `1,829` (`A0: 1,829`, `A1: 0` settled) | `900,000` accounted |
| Non-chat (`GET /v1/models`) | `1` | `2` |
| Embeddings | `0` | `0` |
| Wall clock | `354.15 s` (`5.9 min`) | `10,800 s` (`180 min`) |

## Recommended Corrective Fix Before Re-Attempt (Requires Fresh Owner Decision)
1. Increase non-streaming `LLMChat` timeout from `180 s` → **`360 s`** on **both** `A0` and `A1` (covers `3,000` tokens even at `~8.5–15 tok/s` on congested GPU 5).
2. Switch `A1_SCHEMA` to the `anyOf` branch schema from `EP1_COMPARATOR_A1_SPEC.md` so `"sql"` calls cannot generate unbounded text in unused `"reason"`/`"question"` fields.
3. Classify `APITimeoutError` as a terminal failed call (incomplete workflow) rather than masking it as a `CriticalStop` prompt-parity mismatch (`prompt_tokens=0`); keep `CriticalStop` strict on `HTTP 200` parity mismatches, `HTTP 5xx`, dead server, and unauthorized reads.
4. Preserve `ep1/attempt1/` untouched; execute any authorized re-attempt in a new versioned directory `ep1/attempt2/`.
