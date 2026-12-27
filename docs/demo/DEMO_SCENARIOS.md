# Demonstration scenarios (all offline unless marked)

> [!NOTE]
> **Historical (v1.x).** This page describes the earlier seven-table consultant (`app/consultant_app.py`, `nl2sql/consultant/`) evaluated on a Home Credit-style synthetic sample. It is kept for the record and for reproducing v1.x results. The current system is described in [the system design](../SYSTEM_DESIGN.md).

Every scripted scenario drives the **public `Consultation` API** that the Streamlit buttons call, with a scripted model: they show mechanisms, not model capability. Transcripts of D1-D4 were generated in this stage (`demo/transcripts/`).

| id | scenario | what it shows | command | duration | status |
|---|---|---|---|---|---|
| D1 | one consultation to a verified, exported modeling dataset | typed plan, SQL shown before anything runs, approval gate, 14 verification checks, delivered rows, export zip (`dataset.csv`, `query.sql`, `specification.json`) | `python demo/run_demos.py d1` | 20 s | **run; transcript written** |
| D2 | unsupported objective refused with zero model calls | deterministic capability gate with a quoted, typed explanation and an alternative; nothing published | `... d2` | 5 s | **run** |
| D3 | single-use approval under three simultaneous clicks | one execution, two `replayed` | `... d3` | 5 s | **run** |
| D4 | a wrong dataset is withheld, not published | model-written SQL that forgets the population rule is executed, fails the population check (279 rows outside the population), and **nothing is delivered** | `... d4` | 10 s | **run** |
| D5 | scale demonstration | the E-P2 10 K and 100 K tiers (about 6 minutes) or the 1 M tier (about 12 minutes) with direct versus governed latency and the oracle check | `bash evaluation/harness/run_ep2.sh` (edit the tier list in the script) | 6-12 min | harness run; shortened driver not yet packaged |
| D6 | concurrency demonstration | 8 sessions x 1 and 8 processes: throughput, latency, connections, isolation canaries | `python evaluation/harness/ep3a_control_plane.py --plan quick ...` | 2 min | harness run |
| D7 | the Streamlit application with a scripted model | the interface a data scientist would use (plan review, SQL approval, export) | `scripts/release/journeys.py` (scripted browser journeys) or `streamlit run app/consultant_app.py` | 5 min | **not run in this stage**; the application's own scripted browser journeys exist |
| D8 | a real-model consultation | the end-to-end experience with Qwen3.8-27B-INT4 | requires a model endpoint | 5 min | **not included** until E-P1 provides evidence; any live demo must state its mode and n |

Presentation rules: each demo screen carries its evidence class ("scripted model" / "LIVE"); the D4 transcript is deliberately shown next to D1 so the audience sees what verification prevents; the known limitations list is shown with the demos, not after them.
