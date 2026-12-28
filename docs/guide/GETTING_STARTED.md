# Getting started (v2: the AI Data Consultant)

This page is for someone who has just cloned the repository. It installs the pinned runtime, runs a quick check, starts the application with the scripted demo model, and stops it. Every command below was run in a clean environment before this page was accepted (the command log is part of the offline qualification receipts, `docs/r2/`). The older v1.x pages in this folder keep their banner and are not the way to start v2.

## What you need

- Linux (Ubuntu 24.04, x86_64) is the platform that has been checked. Other platforms are untested.
- Python 3.12.x exactly (`>=3.12,<3.13`).
- Network access to PyPI for the install. **No system PostgreSQL is needed**: the `pgserver` wheel brings PostgreSQL 16, and the application starts a private, disposable server (a Unix socket, no TCP port) and loads the shipped 100-table database into it on every start. Nothing persists.
- No model is needed for this page. Without `NL2SQL_LLM_URL` the application answers with a scripted demo model, which is not a language model (see [MODEL_REQUIREMENTS.md](MODEL_REQUIREMENTS.md) to use a real one).

## 1. Install

```bash
git clone https://github.com/QiaomuLi150/QueryAlchemist.git
cd QueryAlchemist
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
make check-install PYTHON=.venv/bin/python        # pip check, the 12 exact pins, the runtime imports
```

`requirements.txt` alone is enough to **run** the application; `requirements-dev.txt` adds pytest and ruff for the tests. Expect the install to take one to two minutes (2 min 16 s was measured on a loaded shared host with a cold download cache).

## 2. Keep the temporary directory path short

The private PostgreSQL socket lives under `TMPDIR`, and a Unix socket path may not exceed 107 bytes. The application needs a `TMPDIR` of about 69 characters or fewer; the tests need about 57. The default `/tmp` is fine. If yours is longer (a deep scratch path, some CI runners), set a short one:

```bash
mkdir -p /tmp/qa && export TMPDIR=/tmp/qa
```

If it is too long the application stops at start with one message that names `TMPDIR`, the length and the limit.

## 3. Quick check (about two minutes)

```bash
make test-fast PYTHON=.venv/bin/python
```

This runs the files that exercise the consultation path, the CORR-01 contract tests and the operational tests, then the exact skip guard. A clean public clone shows **8 skipped** in this subset (11 in the whole suite): checks that need restricted evaluation assets that the repository does not contain. The guard prints each as `NOT_VERIFIED`; that is expected and is not a pass for those checks. Any other skip, or a skip because PostgreSQL could not start, fails the run.

The whole offline suite is `make test` (about 13 minutes on a CI runner; expect 2,178 or more passed, 11 skipped, 1 expected failure).

## 4. Start the application

```bash
.venv/bin/python -m streamlit run app/consultation_app.py
```

Open `http://localhost:8501`. The first page load creates the database (a few seconds). The caption should read `Original synthetic consumer-credit database: verified (100 tables, 950 columns, 10,000 rows, 140 foreign keys) | model: scripted demo model (not a language model) (T1)`. The sidebar shows 192 institutional entries.

Try, in this order: `Recommend approaches for delinquency risk`, `Write a specification for a delinquency dataset`, `extract`, then **Approve and run exactly this statement**, then `guide me`. The scripted model answers these phrases only; it cannot ask, retrieve or profile (a language model can).

Streamlit's health endpoint (`/_stcore/health`) answers `ok` as soon as the web server is up, **before** the page has loaded the database. Do not use it as proof that the application works; load the page, or run the served-process check below.

## 5. Check the served process without a browser

```bash
make smoke-consultation PYTHON=.venv/bin/python
```

It starts the application on a free port with its own short temporary directory, loads two real page sessions over the websocket, requires the verified-database caption, the pack line and the execution mode on each and no exception element, stops the server with SIGTERM, and fails if anything of its own outlived it. It takes about ten seconds.

## 6. Stop

Press Ctrl+C (or send SIGTERM). The application stops its PostgreSQL and removes the temporary directories it created. A SIGKILL cannot be handled and leaves them in `TMPDIR`; delete the `orig-db-*` and `consultation-*` directories there.

## What the scripted run does and does not show

It shows the mechanism: retrieval, the specification, a governed statement with its checks, exact-statement approval, the verification report and the five-file export. Provenance in that export says `execution_mode: T1`. It shows nothing about how a language model behaves. See [MODEL_REQUIREMENTS.md](MODEL_REQUIREMENTS.md) and the [limitations](../LIMITATIONS_AND_BOUNDARIES.md).
