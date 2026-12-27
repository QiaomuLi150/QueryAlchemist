# Evidence index

> [!NOTE]
> **Final candidate.** The evidence of the final candidate is in [FINAL_CLAIMS.md](FINAL_CLAIMS.md) (CSV and JSON beside it): `I-*` rows are the independent evaluation of `7249200` (transcribed from `evaluation/receipts/independent/`), `C-*` rows are checks of the corrected release candidate (`evaluation/receipts/release_correction/`, record in [RELEASE_CORRECTION.md](RELEASE_CORRECTION.md)), and `I-CONF-*` rows are its independent confirmation (`evaluation/receipts/independent/independent_aggregates_8c01879.json`). Everything else on this page indexes v1.x evidence.


Maps each public figure and number to its register entry, raw receipt, generator and check. Every path exists in this repository; SHA-256 values are of the files as shipped. `python evaluation/tools/verify_figures.py` re-checks every figure against the receipts (pixel-to-data inversion, recomputation of values from the raw records, stack sums, labels, tested ranges).

| output | register id | raw receipt | generator |
|---|---|---|---|
| Figure 1 source volume vs latency | EP-1 | `evaluation/evidence/ep2/runs_*.jsonl` | `evaluation/tools/make_figures.py fig1` |
| Figure 2 delivered volume vs stage costs | EP-1 | `evaluation/evidence/ep2/runs_10m.jsonl` | `fig2` |
| Figure 3 verification breakdown | EP-1 | `evaluation/evidence/ep2/runs_{100k,1m,10m}.jsonl` | `fig3` |
| Figure 4 CPU and memory | EP-1, EP-2 | `evaluation/evidence/ep2/runs_10m.jsonl; evaluation/receipts/cpu_method_validation.json` | `fig4` |
| Figure 5 throughput vs concurrency and processes | EP-4 | `evaluation/evidence/ep3a/cells.jsonl` | `fig5` |
| Figure 6 latency, connections, saturation | EP-4 | `evaluation/evidence/ep3a/cells.jsonl` | `fig6` |
| Figure 7 existing live serving | F-L2A, F-L2B | `evaluation/evidence/live/l2a|l2b/results_*.json` | `fig7` |
| Figure 8 E-P1 paired outcomes and cost | F-EP1 | `evaluation/evidence/live/ep1/attempt2/{scorecard.json,ledger.jsonl}` | `fig8` |
| Figure 9 E-P3-C workflow scaling | F-EP3C | `evaluation/evidence/live/ep3c/attempt2/{scorecard.json,ep3c_results.json,ledger.jsonl}` | `fig9` |
| Figure 0 (D1) architecture | design | `nl2sql/m22 (frozen runtime; nl2sql/consultant since 1.3.0)` | `fig0` |
| Figure 0b architecture overview | design | `nl2sql/m22 and nl2sql/qa (frozen runtime; nl2sql/m22 is nl2sql/consultant since 1.3.0); every box names code anchors that tools/verify_figures.py checks` | `fig0b` |
| README excerpts of Figures 1 and 9 | SCRIPTED / LIVE | `figures/readme_excerpts/EXCERPTS_MANIFEST.json (panels and hashes); sources figures/fig1_source_volume_latency.svg and figures/fig9_ep3c_workflow_scaling.svg` | `clipped vector views of the verified figures' panels (evaluation/tools/make_article_excerpts.py); nothing redrawn` |
| Application walkthrough screenshots | scripted | `docs/demo/receipts/journey_*.json; docs/demo/screenshots/CROPS_MANIFEST.json` | `scripts/release/journeys.py (originals); crops described in the manifest` |
| Figure 10 outcomes of the 308 cases by arm | O-QB308 | `evaluation/data/question_bank_v130.json` | `evaluation/tools/make_qb_figure.py` |
| Figure 11 quality, coverage and wrong share of published datasets (308 cases) | O-QB308 (derived, arithmetic) | `evaluation/data/question_bank_v130.json`; formulas in `docs/evidence/DERIVED_METRICS_QB_V130.md` | `evaluation/tools/make_editorial_figures.py`; table checked by `evaluation/tools/derive_qb_metrics.py --check` |
| Figure 12 production architecture (implemented against proposed) | design | none: a design diagram, no measurement | `evaluation/tools/make_editorial_figures.py` |
| Figure 13 architecture overview (root README) | design | none: a design diagram, no measurement | `evaluation/tools/make_editorial_figures.py` |
| What the consultation does on `Busy` (limiter timeout) | scripted, offline | none: an injected-error probe, no model | `evaluation/tools/probe_busy_handling.py` (asserts four outcomes; exit code 1 on a difference) |
| Recorded triggers of the stops in the 308-case run (87 first-scored deliver-case stops) | O-QB308 | private per-run records (not distributed); rule and counts in `docs/evidence/STOP_CAUSES_QB_V130.md` | classification by recorded trigger by the maintainer, not a causal decomposition; not recomputable from this repository |
| Derived rates and ratios in the README and articles | O-QB308, F-EP3C, EP-1 (arithmetic) | `docs/evidence/DERIVED_METRICS_QB_V130.md` | `evaluation/tools/derive_qb_metrics.py` |
| Numbers quoted in the articles | all | `evaluation/data/NUMBERS.json` | `evaluation/tools/build_data.py; evaluation/tools/build_articles.py` |

## Receipt checksums

| file | SHA-256 |
|---|---|
| `evaluation/evidence/ep2/runs_10k.jsonl` | `b4c25a447d96a92bdddac0a97946ab530148b81162b0e69cc4b0f363fcd443d2` |
| `evaluation/evidence/ep2/runs_100k.jsonl` | `96275382af31aa40d23aceb1dc568ae7ecebc3174ebb52dba4088b11be3c15fc` |
| `evaluation/evidence/ep2/runs_1m.jsonl` | `a1a1186b1932bfd934e447b62e98c60cf20ee719e9ca858c696918a8cae29689` |
| `evaluation/evidence/ep2/runs_10m.jsonl` | `35445adfad7456f021f7f43c768b7f90d0c9b3140ff2c77b740ae12626fa0488` |
| `evaluation/evidence/ep3a/cells.jsonl` | `9691c2606145b6d80a698e59e9203db060518cc44cc9ec2d78f7531e43a60225` |
| `evaluation/evidence/live/l2a/results_l2a.json` | `9d211719607b6b2a759498f7629e2ce43df7cb0d6830f9919349121f863a2bbc` |
| `evaluation/evidence/live/l2b/results_l2b.json` | `5d03f9201761deeb07f94cf0ba41a29b0d5cf5ccb723cde0f62cf25b51da34db` |
| `evaluation/evidence/live/ep1/attempt2/scorecard.json` | `2109927c83ba9ed3e2f13b3e6ca591a13f3b7d6a90c55f534ade53b7d42b6bec` |
| `evaluation/evidence/live/ep1/attempt2/ledger.jsonl` | `f5d4583c5da7863435ad920f54aaca5a70eab69fa362a55844e1822b89200e1a` |
| `evaluation/evidence/live/ep3c/attempt2/scorecard.json` | `bbad58a0ef426dc874dc03bd37f49a67439af5701d201ba260bed799a6bc745c` |
| `evaluation/evidence/live/ep3c/attempt2/ep3c_results.json` | `7a402e327f418fe0d312e14b8a3199f627f73709daa44a817dc920906f05f2c0` |
| `evaluation/evidence/live/ep3c/attempt2/ledger.jsonl` | `d8b70b822986aed48bd654747a0b83ecb690e76770ecf40763908686f580a939` |
| `evaluation/data/figure_data.json` | `e97d69dba6fa0ec60f7015a28c09244870604b58f50cf9ddb432539c818cb635` |
| `evaluation/data/NUMBERS.json` | `2e5cb783c4315db33dff1f54354acc54ce3d057362062a11cd0bc4c94d0ebebb` |

## Where the rest lives

- Offline-stage reports: `evaluation/reports/EP2_SCALABILITY_REPORT.md`, `EP3A_CONCURRENCY_REPORT.md`, `EP1_HARNESS_READINESS.md`.
- Live measurements on the frozen application: `evaluation/evidence/live/` (`ep1/` and `ep3c/` with both attempts each; `l2a/`, `l2b/` provider-only and compact-journey replays); the earlier live diagnostics are summarized in the register (they remain in the internal research archive).
- The comprehensive evaluation report: `docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md`; the reviewer's verdict file: `evaluation/evidence/independent_review/`; the public part of the sealed workload: `evaluation/workload/`.
- Wording of every public claim and the coverage of each audit: `docs/evidence/PUBLIC_CLAIMS_AND_AUDIT_COVERAGE.md`; claim-by-claim status: `docs/evidence/CLAIM_MATRIX.md`.
