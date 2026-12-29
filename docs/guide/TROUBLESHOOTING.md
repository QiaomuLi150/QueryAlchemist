# Troubleshooting (v2)

| What you see | Cause | What to do |
|---|---|---|
| The page shows `the temporary directory is too long for PostgreSQL's Unix-domain socket ... TMPDIR` | `TMPDIR` is longer than about 69 characters (the socket path may not exceed 107 bytes) | `mkdir -p /tmp/qa && export TMPDIR=/tmp/qa`, then start again |
| Tests error in fixtures with `Unix-domain socket path ... is too long` | the same limit, with deeper test paths (about 57 characters of `TMPDIR`) | a short `TMPDIR` as above |
| Tests stop with `PostgreSQL refuses to run as root`, or the page shows `initdb: error: cannot be run as root` | the process runs as root (for example in a default container or a root shell), and `initdb` refuses root | run as an unprivileged user (`useradd -m qa`, then `su qa`), or use the image from the `Dockerfile`, which runs as a non-root user |
| `no PostgreSQL binaries (set QA_PG_BIN or install the pgserver wheel)` | `pgserver` is missing or its binaries were removed | `pip install -r requirements.txt`; `make check-install`; or point `QA_PG_BIN` at a PostgreSQL 16 `bin` directory |
| `make test` fails the skip guard with `infrastructure_skips` or `files_below_minimum_passes` | the database tests skipped because PostgreSQL could not start; a green pytest would have hidden it | fix PostgreSQL as above; the guard exists for this reason |
| `make test` shows 11 skipped and `NOT_VERIFIED` | checks that need restricted evaluation assets, which a public clone does not contain | expected; they are not passes. Do not add skips to `tests/skip_allowlist.json` without a reason |
| `http://localhost:8501` loads but the health endpoint said `ok` earlier and the page is an error | health reports the web server, not the application | read the page's error; `make smoke-consultation` loads real sessions and shows it |
| `Port 8501 is already in use` | another Streamlit | `--server.port 8502`, or stop the other one (not by killing processes you did not start) |
| `the pack does not match its manifest` or another `IntegrityError` at start | `nl2sql/knowledge/data/` was modified or truncated | `git checkout -- nl2sql/knowledge/data`; the pack is read-only and verified at every load |
| A turn ends with `model_unavailable`, `deadline` or `model_output` | the endpoint was unreachable, too slow (240 s turn deadline) or answered something the strict schema rejects | check `NL2SQL_LLM_URL`, the model name and that the endpoint supports strict JSON-schema output; the session stays intact and the next turn works |
| `context_budget` | a request would not fit the assumed 16,384-token window | use a shorter request, or a model with that window |
| `orig-db-*` and `consultation-*` directories in `TMPDIR` | a process was killed with SIGKILL, or an old version (before 2.0.1) was used | delete them; a normal stop removes them |
| An export's `provenance.json` says `execution_mode: T1` | the scripted demo model answered | set `NL2SQL_LLM_URL` and the model variables for a language model |

More: [GETTING_STARTED.md](GETTING_STARTED.md), [MODEL_REQUIREMENTS.md](MODEL_REQUIREMENTS.md), [../LIMITATIONS_AND_BOUNDARIES.md](../LIMITATIONS_AND_BOUNDARIES.md).
