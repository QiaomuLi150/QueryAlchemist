# Scalability report

**Status.** Scale was measured by the independent evaluation on the frozen candidate **7249200** (aggregates transcribed here; claim ids `I-*` in [../evidence/FINAL_CLAIMS.md](../evidence/FINAL_CLAIMS.md)). The corrected candidate (the build released as v2.0.0) changes none of the scaling mechanisms except two bounded ones named below, and has not been re-measured at scale: its scale results are **not** claimed. Earlier versions' results (v1.x on a seven-table sample) are history and do not transfer.

"Scalability" is six different quantities here. They are reported separately; scripted infrastructure benchmarks are not model throughput.

| Dimension | What grows | Result | Claim |
| --- | --- | --- | --- |
| Metadata catalogue size | tables, 100 to 5,000 (metadata only) | median retrieval 6.2 to 218.9 ms; context stays near 2.5K tokens | I-E7 |
| Database row volume | rows, 10,000 to 1,000,000 | governed overhead flat at 71 to 82 ms; verification under 4.1 ms | I-E8 |
| Application concurrency | sessions in one process, scripted model | saturates near 4 sessions per second | I-E9i |
| LLM-serving concurrency | live sessions on a shared 4-sequence server | 0.055, 0.102, 0.140 sessions per second at 1, 2, 4 | I-E9L |
| Context window | fixed 16,384 tokens | 13,384-token request limit; 4,000-token catalogue budget | requirement |
| Inference against governance overhead | model latency against application work | model median 21.3 s per request; governance 71 to 82 ms | I-R01, I-E8 |

## S1 Metadata scalability (catalogue size) [I-E7]
- **Method.** The final-runtime context service on catalogues of 100, 500, 1,000 and 5,000 tables, 60 real tasks, the added tables metadata only (no rows), no model.
- **Result.**

| Tables | Build ms | Median / P95 ms | Median / P95 tokens | All required tables | Required-table fraction | Path connectivity |
| --- | --- | --- | --- | --- | --- | --- |
| 100 | 49.9 | 6.2 / 23.8 | 2,682 / 3,845 | 0.967 | 0.990 | 0.950 |
| 500 | 126.4 | 20.2 / 49.6 | 2,597 / 3,902 | 0.917 | 0.971 | 0.967 |
| 1,000 | 308.1 | 43.7 / 97.2 | 2,597 / 3,902 | 0.917 | 0.968 | 0.967 |
| 5,000 | 1,341.5 | 218.9 / 357.5 | 2,489 / 3,801 | 0.917 | 0.968 | 0.967 |

- **Reading.** Latency grows roughly linearly with the number of tables (35 times from 50 times the tables); the request size does not grow, because the budget fixes it. Recall dropped from 0.967 to 0.917 between 100 and 500 tables and then held.
- **Limits.** Padding tables carry no data and may be easier or harder to tell apart than real ones. The original 100-table catalogue was not changed.
- **Figure.** `fig_f9_metadata_scaling`.

## S2 Data-plane scalability (row volume) [I-E8]
- **Method.** Populated PostgreSQL 16.2 databases of the same schema at 10,000, 100,000 and 1,000,000 rows; direct execution against governed execution plus per-property verification; an independent per-scale reference matched at every scale.
- **Result.**

| Rows | Direct median / P95 ms | Governed median / P95 ms | Verification median / P95 ms |
| --- | --- | --- | --- |
| 10,000 | 0.28 / 0.40 | 71.3 / 86.1 | 0.21 / 0.23 |
| 100,000 | 1.26 / 2.31 | 73.7 / 80.0 | 0.09 / 0.86 |
| 1,000,000 | 10.28 / 18.67 | 82.4 / 96.9 | 0.09 / 4.11 |

- **Reading.** Governance adds a fixed cost of about 70 ms (static checks, dry run, approval binding, role switching) that does not grow with the data; direct execution grows with the data and would eventually dominate. At these sizes governance, not the query, is most of the database time, and both are three orders of magnitude below one model request.
- **Limits.** One query shape; 1,000,000 rows is small for a warehouse; no 10,000,000-row run was made. The v1.x seven-table runs (to 10 million aggregate rows) describe another system.
- **Figure.** `fig_f10_database_scaling`.

## S3 Concurrency and latency [I-E9i, I-E9L, I-R01]
- **Scripted model, real PostgreSQL, 1 to 16 concurrent sessions.** 2.62, 4.04, 4.02 and 3.90 sessions per second; no errors; principals isolated 100%. It measures the application, the database and Python; it saturates near 4 sessions per second.
- **Live, full system, shared server (`max_num_seqs` 4), 1, 2 and 4 concurrent sessions.** 0.0552, 0.1023 and 0.1396 sessions per second (1.85 and 2.53 times one session); every session succeeded; per-session wall time 18 to 29 s. Across all 297 independent requests the latency was median 21.3 s, P95 85.0 s, maximum 153.2 s.
- **Reading.** A live deployment is limited by the model server long before it is by this application. Three points on a shared server are preliminary and are **not** a capacity claim; behaviour beyond four concurrent sessions, or on a dedicated server, is unmeasured.
- **Figure.** `fig_f11_concurrency` (live only; the scripted figure is in the table above).

## Confirmation of the corrected candidate [I-CONF-R01]
The independent confirmation of `8c01879` made 134 live requests on the same shared server (`max_num_seqs` 4), with no timeout and no request over the request limit: latency median 20.1 s, P95 70.1 s, maximum 116.5 s (the first campaign: 21.3, 85.0 and 153.2 s). It did not repeat the catalogue-size, row-volume or concurrency measurements, so those results remain those of 7249200. A strict relationship diagnostic used 8,928 prompt tokens without the foreign-key text against 12,795 with the full first-candidate pack [I-CONF-D1].

## What changed in the corrected candidate that touches scale
- **Required-table pinning** can make a pack exceed its nominal 4,000-token budget: 7 of 350 development packs, at most 4,450 tokens, within the unchanged 13,384-token request limit [C-X01].
- **The deterministic clause loop is off by default**, which lowers retrieval work: 1.65 retrieval calls per gather and P95 60 ms against 3.72 calls and 192 ms in our own harness [C-R01].
Neither was measured at 500 to 5,000 tables.

## What a filled report must state
- Workload, catalogue and row counts, principal scope.
- Model, server, `max_num_seqs`, other traffic and host load.
- Denominators including every timeout and failure.
- Whether a result was measured on 7249200, on the corrected candidate, or is history.
