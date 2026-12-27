# Installation and quick start

> [!NOTE]
> **Historical (v1.x).** This page describes the earlier seven-table consultant (`app/consultant_app.py`, `nl2sql/consultant/`) evaluated on a Home Credit-style synthetic sample. It is kept for the record and for reproducing v1.x results. The current system is described in [the system design](../SYSTEM_DESIGN.md).

Three configurations (see RECOMMENDED_VERSION.md *(research archive, not in this repository)*). Start with the first; it needs nothing but Python.

## Supported environment

- **Tested:** CPython 3.12.3 on Linux x86_64 (`.python-version`). Other versions and platforms are untested.
- Runs as a **non-root** user with a writable temporary directory: `pgserver` ships an embedded PostgreSQL that refuses to start as root.
- No GPU, no network and no model are needed for configuration 1.
- Exact pinned versions used for every reported result are in `requirements.txt` (streamlit 1.67.0, psycopg 3.3.9, pgserver 0.1.4, openai 3.57.0, pydantic 2.14.4, pandas 3.1.1, sqlglot 30.33.0, numpy 2.5.5, requests 2.34.2); test and lint tools in `requirements-dev.txt` (pytest 9.2.0, ruff 0.17.6).

```bash
git clone <this repository> queryalchemist && cd queryalchemist
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
```

> If your machine routes loopback through a proxy, set `NO_PROXY=127.0.0.1,localhost`. Everything below talks to `127.0.0.1` only.

## 1. Offline scripted demonstration (no model)

```bash
make test                                         # offline suite: scripted model, real embedded PostgreSQL
make smoke                                        # app health + one SQL-engine question through approval and publication
python scripts/release/demo_offline.py A          # open http://127.0.0.1:8501 and follow the printed steps
python scripts/release/demo_offline.py B          # structured error recovery
python scripts/release/demo_offline.py C          # limitations
```

`demo_offline.py` starts an embedded synthetic PostgreSQL (3,000 + 300 applicants), a **scripted** model on loopback, and the real Streamlit app. It prints the messages to type and the buttons to press; the scripted model only has the
replies for that path. See ../demo/README.md *(research archive, not in this repository)* for what to expect at each step. Without a model, the consultant app itself (`make consultant`) cannot answer: it needs configuration 2.

Optional, for the automated browser journeys (`scripts/release/journeys.py`): `pip install playwright` and a Chromium or `chrome-headless-shell` build (neither is pinned or installed by default).

## 2. Local model-backed research configuration

You must provide the model. Nothing in this repository downloads or serves one.

| Requirement | Detail |
|---|---|
| Endpoint | OpenAI-compatible chat completions with `response_format` of type `json_schema` (structured output) |
| Evaluated with | Qwen3.8-27B-INT4 served by vLLM 0.28.0, 16,384-token context, temperature 0 |
| Licence | Model weights and tokenizer carry **their own licence**. Check it before use; it is not covered by this repository |
| Data | Synthetic by default (a seeded generator); every evaluation reported in this repository used it. Earlier developer-run evaluations that some documents mention used a sample of the public Home Credit Default Risk data; that data is not distributed here and none of those results is part of this repository's evidence ([`DATA_PROVENANCE.md`](../release/DATA_PROVENANCE.md)). An optional loader reads a copy you obtain yourself, under its own terms: `M22_CSV_DIR=/path/to/csvs` |

```bash
export NL2SQL_LLM_URL=http://localhost:8000/v1 NL2SQL_LLM_MODEL=<model name served there>
make consultant                                   # first start loads a synthetic lending database (5,000 + 500 applicants) into a temp directory
```

The LLM client sends a placeholder API key (`EMPTY`), which suits local servers; hosted endpoints need a code change (`nl2sql/qa/engine.py`) and a data-handling decision, because stored values and verification
rows can reach the endpoint (see [SECURITY.md](SECURITY.md)).

### Configuration (environment variables; none required)

| Variable | Default | Meaning |
|---|---|---|
| `NL2SQL_LLM_URL`, `NL2SQL_LLM_MODEL`, `NL2SQL_LLM_TIMEOUT` | `http://localhost:8006/v1`, `Qwen/Qwen3.8-27B-INT4`, 90 (consultant app: 180) | chat endpoint |
| `QA_DB_URL` | empty: embedded synthetic database | DSN of a **read-only** role; the authorized tables are what it can `SELECT` |
| `M22_CSV_DIR`, `M22_PGDATA` | empty; temp directory | Home Credit CSV folder; data directory of the embedded database |
| `M22_STATE_DIR` | temp directory | saved consultations (no approval or data is persisted) |
| `QA_PRINCIPAL` | `demo_user` | principal bound into every approval (configured, not authenticated) |
| `QA_APPROVAL_TTL` | `600` | approval lifetime, seconds |
| `QA_REVIEWED_OPERATORS` | `1` | `0` sends every plan to experimental model-written SQL |
| `QA_ROW_CAP`, `QA_STATEMENT_TIMEOUT_MS`, `QA_PROBE_BUDGET` | `1000`, `15000`, `40` | publication, timeout and verification-query limits |
| `QA_AUDIT_DIR` | temp directory | JSONL audit files, one per session |
| `QA_PG_BIN` | the `pgserver` wheel's binaries | PostgreSQL `bin` directory for tests and offline studies |

Full table: `README.md` and `nl2sql/qa/config.py`.

## 3. Historical experimental environment

Documented for provenance, **not required** for any quick start: a shared GPU server running vLLM, a fixed-grant disposable PostgreSQL copy, network-isolated driver and application namespaces, reviewer-held scorers and sealed
workload packets, and a university file-system layout that several historical `REPRODUCE.md` files in `docs/m*/` refer to. Those paths do not apply to a public install. See [REPRODUCIBILITY.md](REPRODUCIBILITY.md).

## Troubleshooting

| Symptom | Cause |
|---|---|
| embedded PostgreSQL fails to start | running as root, or no writable temp directory; use a normal user and set `TMPDIR` |
| `streamlit` port busy | pass `--port` to `demo_offline.py`, or `--server.port` to streamlit |
| the app hangs on "Preparing the database" | the first start loads the data; loading a CSV copy you supply through `M22_CSV_DIR` takes a minute or more |
| offline demo shows "no reply left" | the scripted model only holds the replies for the printed path; restart and follow the steps in order |
| browser journeys cannot find Chromium | install Playwright and pass the browser binary as the third argument |
