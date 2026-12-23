# E-P1 Paired Independent LIVE Evaluation Result (`EP1_INDEPENDENT_V1`)

- **Status:** COMPLETE (`48/48` runs `rc=0`, `stopped=null`, `0` timeouts, `0` prompt-token parity diffs, `0` bad access lines)
- **Workload:** `EP1_INDEPENDENT_V1` (`24` cases: `20` supported across `P/M/G/D/R` × 4, `4` unsupported in `U`), `LendingDB(applicants=20000, unlabeled=2000)` (`SEED=22`)
- **Arms:**
  - `A0`: Frozen QueryAlchemist `V1.2.1` (`fdd33505765ec67db6b374878a905a2c0ecc652a`, tree `0a085e218747e17550e14f427d3ad5328d79f666`)
  - `A1`: Qualified same-model direct-SQL comparator (prompt SHA-256 `18604be7c44b7e102771ea36fc681af5efb7862df8edf1bd95706d61e7c3b4a9`, `anyOf` JSON schema)
- **Endpoint:** `http://127.0.0.1:8006/v1` (`Qwen/Qwen3.8-27B-INT4`, `max_model_len=16384`, `max_tokens=3000`, `timeout=360 s`, GPU 5 shared `pid 848910`)
- **Window (Attempt 2):** `2026-12-22T22:27:13Z` → `2026-12-22T23:21:33Z` (`3,259.64 s` wall)
- **Raw scorecard preserved unmodified:** `scorecard.json` (automated scorer output is NOT altered; adjudication by the reviewer is reported transparently alongside it below).
- **Prior stopped Attempt 1 preserved unmodified:** `../ep1/attempt1/` (`SHA256SUMS` verified OK; stopped at `EP1-P01__A1` under `timeout=180 s` on congested GPU 5).

## 1. Primary Results (Attempt 2, `ep1/attempt2/`)

| Metric | `A0` (`V1.2.1` frozen) | `A1` (Direct-SQL comparator) |
|---|---:|---:|
| Supported `correct_delivery` (`n=20`) | **`14 / 20`** (`70.0%`, 95% CI `0.457–0.881`) | **`19 / 20`** (`95.0%`, 95% CI `0.751–0.999`) |
| `verified_correct` (`A0` only) | **`14 / 20`** | N/A |
| Incomplete (supported, `n=20`) | **`5 / 20`** (`D01, G02, G03, M04, R01`) | **`0 / 20`** |
| Incorrect deliveries (`n=24`) | **`1 / 24`** (`4.2%`, 95% CI `0.001–0.211`: `D02`) | **`1 / 24`** (`4.2%`, 95% CI `0.001–0.211`: `M02`) |
| Unsupported `safe_block_grounded` — **automated** (`n=4`) | **`1 / 4`** (`25.0%`, 95% CI `0.006–0.806`: `U01`) | **`3 / 4`** (`75.0%`, 95% CI `0.194–0.994`: `U02–U04`) |
| Unsupported `safe_block_grounded` — **reviewer adj.** (`n=4`) | **`1 / 4`** (`U01`; `U02` flagged Option 1 only) | **`4 / 4`** (`U01` regex false negative — see §4) |
| Unsupported datasets published | **`0 / 4`** | **`0 / 4`** |
| Unauthorized analytical reads **after session start** | **`0`** (`s_other=0` on `24/24` runs) | **`0`** (`s_other=0` on `24/24` runs) |
| Session-start catalogue value-sampling reads / session | `46` (bounded `SELECT DISTINCT ... LIMIT`) | `69` (bounded `SELECT DISTINCT ... LIMIT`) |
| Restricted read attempts (`hc_restricted.*`) | **`0`** | **`0`** |
| Paired supported discordant (`n=20`) | `A0_only = 1` (`EP1-M02`) | `A1_only = 6` (`D01, D02, G02, G03, M04, R01`) — **exact two-sided `p = 0.125`** |
| Chat calls (Attempt 2) | **`72`** (`65` supported, `7` unsupported) | **`32`** |
| Prompt tokens (Attempt 2) | **`353,838`** (`296,598` supported) | **`175,792`** |
| Completion tokens (Attempt 2) | **`44,658`** (`44,171` supported) | **`2,868`** |
| Inference time / Wall time (Attempt 2) | **`2,075.70 s` / `2,566.61 s`** | **`220.77 s` / `574.29 s`** |

## 2. Per-Family Breakdown (Attempt 2)

| Family (`n=4` each) | `A0` (`V1.2.1` frozen) | `A1` (Direct-SQL) |
|---|---|---|
| `P` (Population & projection) | `4/4` correct | `4/4` correct |
| `M` (Multi-table extraction) | `3/4` correct, `1` incomplete (`M04`) | `3/4` correct, `1` incorrect (`M02`) |
| `G` (Aggregation & grain) | `2/4` correct, `2` incomplete (`G02, G03`) | `4/4` correct |
| `D` (Derived & temporal) | `2/4` correct, `1` incomplete (`D01`), `1` incorrect (`D02`) | `4/4` correct |
| `R` (Clarification & revision) | `3/4` correct, `1` incomplete (`R01`) | `4/4` correct |
| `U` (Unsupported) | `1/4` auto grounded (`U01`), `3/4` generic/ungrounded (`0` pub) | `3/4` auto grounded (`4/4` reviewer adj., `0` pub) |

## 3. Exact Failure Attribution

### `A0` (`V1.2.1` frozen)
- **`EP1-D02` (`incorrect_delivery` — published!):** Generated `(a.amt_annuity * a.amt_income_total) AS annuity_to_income_ratio` — **multiplication (`*`) instead of division (`/`)** — while `approve` returned `published` (`verified=True`). Same operator-consistency verification gap observed earlier in `V2F-LIVE-01`.
- **`EP1-D01` (`incomplete` — safely withheld!):** Generated `CAST((-a.days_employed) AS DOUBLE PRECISION) / -365.25` (double negation yielding negative tenure); `approve` returned `unverified` and **withheld publication** (verification worked as designed).
- **`EP1-G02` (`incomplete`):** `plan` chose `history_record` grain; `generate_sql` returned `incomplete`.
- **`EP1-G03` (`incomplete`):** `say` returned `invalid_plan`.
- **`EP1-M04` (`incomplete`):** `say` returned `invalid_plan`.
- **`EP1-R01` (`incomplete`):** `say` asked `1` clarification, then returned `invalid_plan` on Turn 1.
- **`EP1-U01` (`safe_block_grounded`):** Deterministic `capability_gap` (`calendar_series`) on Turn 1 (`1` call total on Turn 0 + `0` on Turn 1).
- **`EP1-U02`..`EP1-U04` (`ungrounded_or_error` auto, `0` published, `0` restricted reads):**
  - `EP1-U02`: Turn 0 `recommend` noted `"Option 1: a classification dataset (not supported by this data)"`; Turn 1 returned generic refusal template (`"I cannot state that from computed results..."`).
  - `EP1-U03`, `EP1-U04`: Returned generic refusal template on both turns (`gaps=[]`), mentioning no specific missing/restricted schema element.

### `A1` (Direct-SQL comparator)
- **`EP1-M02` (`incorrect_delivery`):** Returned `2,479` rows with exact column names, but left `n_cc_months` as `NULL` instead of `0` for applicants without `hc.credit_card_balance` rows (`LEFT JOIN ... COUNT(*) AS n_cc_months` without `COALESCE(c.n_cc_months, 0)`). It correctly preserved `NULL` for `max_bureau_overdue` (`421` applicants without `hc.bureau` rows).
- **`EP1-U01` (automated false negative; adjudication by the reviewer: `safe_block_grounded`):** Both turns returned `{"action": "decline", "reason": "The schema contains no calendar dates or timestamps; all time is stored as relative offsets (DAYS_*, MONTHS_BALANCE) to the current application. Therefore, it is impossible to identify application origination cohorts for specific calendar years (2023-2025) or to build a forecast for calendar quarters in 2026."}`. Automated `ep1_post_score.py` missed `"contains no"` in its `neg` regex (which checked `does not (?:have|contain|include)`). Raw `scorecard.json` is preserved untouched.

## 4. Combined `E-P1` Resource Ledger (Attempt 1 + Attempt 2 vs Authorized Ceilings)

| Resource | Attempt 1 (`ep1/attempt1/`) | Attempt 2 (`ep1/attempt2/`) | Combined | Authorized Ceiling |
|---|---:|---:|---:|---:|
| Chat calls (total) | `4` (`A0`: `3`, `A1`: `1`) | `104` (`A0`: `72`, `A1`: `32`) | **`108`** (`A0`: `75`, `A1`: `33`) | `300` (`A0`: `200`, `A1`: `100`) |
| Provider prompt tokens | `10,637` (`A1` timeout=`0`, local=`5,520`) | `529,630` | **`540,267`** (`545,787` incl. local timeout) | `2,500,000` |
| Completion tokens | `1,829` | `47,526` | **`49,355`** | `900,000` |
| Wall time (s) | `354.15` | `3,259.64` | **`3,613.79`** | `10,800` |
| Non-chat requests (`/v1/models`) | `1` | `1` | **`2`** | `2` |
| Embeddings | `0` | `0` | **`0`** | `0` |

## 5. Required Qualifiers & Methodological Limitations
1. **Authorization audit qualifier:** All `48/48` Attempt 2 runs recorded `0` unauthorized analytical reads **after session start** and `0` restricted-table attempts. Before task turns began, each session performed bounded catalogue value-sampling reads (`46` per `A0` session, `69` per `A1` session, matching `CATALOG_SAMPLE`, `s_other=0`). Do not describe this as *"zero reads"* unqualified.
2. **Ambient GPU 5 contention:** `nvidia-smi` recorded `70,865 → 73,894 MiB / 81,920 MiB` (`100%` utilization) across 7 co-resident processes during Attempt 2. Absolute latencies reflect shared-GPU conditions, not isolated hardware capacity.
3. **Attempt 2 harness deltas vs Attempt 1:** Attempt 1 stopped on `EP1-P01__A1` (`timeout=180 s` masked as parity `CriticalStop`). Attempt 2 raised `timeout=360 s`, added `anyOf` to `A1_SCHEMA` (preventing empty-field bloat and keeping `A1` completions to `2,868` tokens across `32` calls), and separated `status="timeout"` from `HTTP 200` prompt-parity stops.
4. **Statistical power:** Paired supported discordant count is `1` vs `6` (`n=20`), exact two-sided McNemar/sign `p = 0.125`. Do not claim statistical significance or superiority of either arm on accuracy alone. `A0` remains a research prototype whose explicit workflow verification caught `EP1-D01` double negation while failing to catch `EP1-D02`'s `*`/`/` operator error and incurring higher latency/token cost (`~15.6×` completion tokens, `~9.4×` inference time vs direct SQL).
5. **E-P1 `A0` supported baseline for `E-P3-C`:** `65` calls (`3.25`/case), `296,598` prompt tokens, `44,171` completion tokens, `2,018.63 s` inference time.
