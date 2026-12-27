# The governed SQL engine and its evaluation arms

> [!NOTE]
> **Historical (v1.x).** This page describes the earlier seven-table consultant (`app/consultant_app.py`, `nl2sql/consultant/`) evaluated on a Home Credit-style synthetic sample. It is kept for the record and for reproducing v1.x results. The current system is described in [the system design](../SYSTEM_DESIGN.md).

*This page is the previous top-level README, kept in full. It describes the single-question governed SQL engine (`nl2sql/qa`), the evaluated arms, the offline studies and the configuration table. The recommended entry point is now the analyst-assisted consultant: see the repository [README](../../README.md).*

---

# QueryAlchemist

QueryAlchemist is a conversational **AI Data Consultant** over a relational database. You arrive with a goal that is not yet a query ("we lose money
on borrowers who don't pay, what can we do?"). It looks at what data actually exists, proposes analytical or modelling approaches with their
feasibility, turns your choice into a dataset plan you can change, writes the SQL, waits for your approval, runs it read-only, checks the resulting
dataset, advises on next steps from what the data shows, and lets you export all of it.

The SQL layer underneath is a governed natural-language-to-SQL engine, also usable on its own.

## Run the consultant

Needs Python 3.12 and an OpenAI-compatible model endpoint that supports JSON-schema output (evaluated with Qwen3.8-27B-INT4 on vLLM).

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
export NL2SQL_LLM_URL=http://localhost:8000/v1 NL2SQL_LLM_MODEL=<model name>
make consultant        # first start generates a synthetic lending database
```

Without further settings it uses **synthetic** data. The evaluation used the public Home Credit Default Risk files, which are not redistributed here;
if you have them, set `M22_CSV_DIR=/path/to/csvs`. The app has no authentication and listens on 127.0.0.1 only.

What happens in a session:

1. You describe a goal. It profiles the data and offers approaches marked feasible, conditional or not supported, with observed evidence.
2. You pick one, or argue with it. It drafts a dataset plan: row grain, population, target, and a definition for every column.
3. You change anything in plain language. The changes are listed back to you, and everything you did not mention is kept. It shows
   what you asked for, in your words, next to whether the plan does it; if something you required is missing, it says the plan is
   incomplete.
4. You confirm; the engine writes SQL; **nothing runs against the database until you approve that exact statement**.
5. The result is checked (duplicate keys, population, outcome, copied values, leakage, timing, column lineage) and profiled, and you get guidance.
6. Ask follow-up questions. Questions about the data you extracted are answered by SQL in an isolated read-only sandbox over those
   rows; questions about the wider database need your approval. Every answer says which it was and shows the SQL.
7. Change your mind (stale results are withdrawn), or download the data, SQL and specification.

How it works and what it cannot do: [docs/CONSULTANT.md](../CONSULTANT.md).

---

## The SQL engine on its own

A user asks a business question; the engine decides whether to answer, ask a clarifying question or decline, proposes a read-only SQL query, waits
for explicit human approval, executes it under a read-only role, and publishes the result with provenance and an optional chart. This demo ships with
a small synthetic e-bike-shop database on an embedded throwaway PostgreSQL.

## Three engineering ideas

### 1. Capability-preserving adaptive harness
- The model's plain SQL-generation call is treated as the baseline capability and is kept as-is (stage G in `nl2sql/diag/d6.py`).
- Extra machinery is added around it, not inside it, so it cannot lower what the plain call already gets right.
- Disposition (answer / ask / decline) is a separate, optional screening call (stage S), whose output carries no answer SQL.
- If the screen output is unparsable, the harness fails open to plain generation instead of vetoing answerable work.
- No extra reasoning is spent on the first generation; one escalated repair call is made only when a verification signal fires.
- Variants share one function and differ by flags: D6 (screen + generate + verify), D6A (no screen), D6S (no verify).
- Call count is bounded (`MAX_CALLS = 4`).

### 2. Governed relational context
- The model sees only the authorized schema: exactly the relations the configured read-only database role can SELECT.
- Stored-value samples are rendered next to columns so filters use values that exist in the data.
- A restricted table exists in the demo fixture, is invisible to the model, and is blocked twice (statement check and database privilege).
- Every statement passes `check_sql` (one SELECT, authorized relations only, no writes), a read-only transaction, and a statement timeout.
- Approvals are bound to a digest of SQL, schema fingerprint, principal and session; any change invalidates the approval.
- Approvals are single-use, expire after a TTL, and every step is written to a JSONL audit log.

### 3. Risk-adaptive verification
- Verification is selective and uses language-independent signals only: reserved-word alias rewrite, stored-value mismatches,
  empty results, execution errors and ranking-measure completion.
- Ambiguity is called material only if the competing readings, executed on the data, return different results: code decides, not the model.
- Immaterial ambiguity proceeds silently; material ambiguity becomes a clarification question (up to 2 rounds).
- The human approval step is the last gate: the user sees the exact SQL and can edit it, which re-validates it and issues a new approval.
- Failed or invalidated runs are never reused; a retry creates a new run.

## Architecture

```mermaid
flowchart LR
    U[User question] --> UI[Streamlit app]
    UI --> SES[QASession<br/>lifecycle, approval, audit]
    SES --> ENG[Engine<br/>catalog, probe policy, concurrency]
    ENG --> ARM[Arm: disposition, SQL,<br/>static checks]
    ARM --> LLM[(OpenAI-compatible endpoint)]
    ARM -->|EXPLAIN only| DB[(PostgreSQL, read-only role)]
    SES -->|approved SQL, then<br/>evidence probes| DB
    SES --> PUB[Publication]
```

Full lifecycle diagram and components: [docs/ARCHITECTURE.md](../ARCHITECTURE.md).

## Quickstart (fake LLM, no model needed)

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
make test      # offline tests: scripted model, real embedded PostgreSQL
make smoke     # app health + one question through approval and publication
make demo      # open the app; without NL2SQL_LLM_URL it uses the bundled fake LLM
```

The fake LLM (`scripts/qa_fake_llm.py`) returns canned answers for the demo data. It shows the workflow, not model quality. Try "How many bikes of each type
do we have?", "What is our revenue?" (asks for clarification) and "What is each mechanic's hourly wage?" (declines).

Tested on CPython 3.12.3, Linux x86_64 (see `.python-version`; other versions and platforms are untested). `pgserver` ships an embedded PostgreSQL; it needs a
writable temp directory and a non-root user. A developer install check is recorded in [docs/guide/INSTALL_CHECK.md](INSTALL_CHECK.md).

## Quickstart (OpenAI-compatible endpoint)

The endpoint must support chat completions with `response_format` of type `json_schema`.

```bash
export NL2SQL_LLM_URL=http://localhost:8000/v1     # your endpoint
export NL2SQL_LLM_MODEL=<model name served there>
make demo
```

## Recommended arm (opt-in)

```bash
QA_ARM=A9C5X QA_ARM_REGISTRY=m21 make demo
```

`A9C5X` generates with the governed prompt (answer / ask / decline plus SQL in one call), looks for specific defects in the SQL and confirms them with read-only evidence
queries, and makes one targeted repair only for confirmed findings; the repaired SQL is adopted only if it passes the security check, executes and passes revalidation.
It is behind flags: the default remains `D6`. On the final fresh synthetic workload it answered 37 of 40 answerable tasks, the same as plain direct generation, with
3 incorrect publications against 6 for the governed agent without repair; no difference was statistically significant (see docs/EVALUATION.md *(research archive, not in this repository)*).
A later intent-aware variant (`A9QA`) did not replicate its development gain and is not recommended.

Engineering write-ups: evidence-driven repair *(research archive, not in this repository)*, when orchestration hurts *(research archive, not in this repository)*,
context compression *(research archive, not in this repository)*, with a claim register *(research archive, not in this repository)*.

## Configuration

Everything is set through environment variables (`nl2sql/qa/config.py`); none is required.

| Variable | Default | Meaning |
|---|---|---|
| `QA_ARM` | `D6` | arm name |
| `QA_ARM_REGISTRY` | empty | empty = D arms; `m20` or `m21` add the later arms |
| `QA_DB_URL` | empty (embedded demo DB) | DSN of a **read-only** role; the authorized tables are the relations it can SELECT |
| `QA_PRINCIPAL` | `demo_user` | principal bound into every approval |
| `QA_APPROVAL_TTL` | `600` | approval lifetime, seconds |
| `QA_ROW_CAP` | `1000` | maximum published rows |
| `QA_STATEMENT_TIMEOUT_MS` | `15000` | timeout of the approved query |
| `QA_PROBE_BUDGET` | `40` | verification queries allowed after one approval |
| `QA_PROBE_TIMEOUT_MS` | `5000` | timeout of one probe |
| `QA_MAX_CONCURRENT_RUNS` | `4` | simultaneous proposal / execution slots; excess requests queue |
| `QA_QUEUE_TIMEOUT_S` | `30` | wait for a slot before a "busy" failure |
| `QA_AUDIT_DIR` | `<system temp>/qa_audit` | JSONL audit files, one per session |
| `QA_LOG_LEVEL` | `WARNING` | level of the `nl2sql.qa` logger |
| `NL2SQL_LLM_URL` | `http://localhost:8006/v1` | chat endpoint |
| `NL2SQL_LLM_MODEL` | `Qwen/Qwen3.8-27B-INT4` | model name sent to the endpoint |
| `NL2SQL_LLM_TIMEOUT` | `90` | request timeout, seconds |

Only for the evaluation-only context arms (`nl2sql/m21/context_arms.py`): `NL2SQL_M21_EMB_URL`, `NL2SQL_M21_EMB_MODEL`, `NL2SQL_M21_EMB_CACHE` (default
`eval/out/context/emb_cache`), `NL2SQL_M21_EMB_SEEDS`, `NL2SQL_M21_EMB_MAX_REQUESTS`, `NL2SQL_M21_EMB_MAX_TEXTS`, `NL2SQL_M21_EMB_FROZEN`.

## Security model

- The database role is the boundary: connect with a role that can only SELECT what the user may see. The model is shown only those relations.
- Every statement passes `check_sql` (one SELECT, authorized relations only, no writes) and runs with `default_transaction_read_only` and a statement timeout.
- **Nothing reads data for a request before you approve it.** Before approval SQL is checked statically and planned with `EXPLAIN`. The one exception is the
  list of stored values of short text columns, read at startup and when access changes (details and limits *(research archive, not in this repository)*).
- Verification queries run only after approval, within the approved relations, with a query budget, `LIMIT 50` and a timeout. Their rows are not published or
  logged, but can influence prompts sent to the model endpoint, as can the stored values. A corrected query needs a new approval.
- Nothing is published without approval. An approval is bound to the SQL, schema fingerprint, principal and session, expires, and is used at most once; a changed
  schema or revoked privilege prevents execution.
- Every step is appended to a JSONL audit log.
- Not provided: authentication (the principal is configured, not verified), TLS, multi-tenant isolation, row-level policy beyond what the database enforces,
  query cost limits beyond timeout and row cap.

## Run the tests

```bash
make test            # or: python -m pytest tests -q
make lint            # errors only (ruff E9, F63, F7, F82)
```

The tests need no LLM endpoint, browser or network. CI (`.github/workflows/ci.yml`) runs `make lint`, `make test` and `make smoke` on Python 3.12.
The browser qualification scripts of the research archive (`scripts/qa_browser_qualification*.py`) are not distributed here. The shipped browser journeys are `scripts/release/journeys.py` (they need `playwright` and a headless browser).

## The offline studies (Track A / B / C)

The repository also carries three feature-flagged research modules (`nl2sql/m20/`: adaptive test-time computation, adaptive relational context, evidence-driven
verification) and a minimal evaluation harness with synthetic assets only (`eval/`: a 100-table synthetic catalogue, a seeded 300-question gold sample, a
relationship-critical bundle and a 30-case end-to-end bundle, plus one stored baseline run). Install the pinned dependencies and run the tests:

```bash
pip install -r requirements-dev.txt
make test
```

The Track A, B and C studies themselves are **not reproducible from this repository**: their scripts (`scripts/track_a_calibrate.py`, `scripts/track_b_context.py`,
`scripts/track_c_verify.py`) and the restricted inputs they read are not distributed, so the former `make eval-offline*` targets were removed
([REPRODUCIBILITY.md](REPRODUCIBILITY.md) lists what each study needs).

Results and caveats: docs/EVALUATION.md *(research archive, not in this repository)* (section "M20 engineering qualification") and docs/m20/ *(research archive, not in this repository)*.
The pooled headline numbers also used two small held-out workloads that are not shipped.

Environment variables used by the harness (all optional):

| Variable | Used by | Meaning |
|---|---|---|
| `NL2SQL_LLM_URL`, `NL2SQL_LLM_MODEL` | app, `scripts/diag_live.py` | OpenAI-compatible chat endpoint and model name |
| `QA_PG_BIN` | tests, Track C, driver | PostgreSQL `bin` directory; default: the binaries bundled with the `pgserver` wheel |
| `QA_TOKENIZER_DIR`, `QA_TOKENIZER_PYTHON` | Track B, bundle preparation | local Hugging Face tokenizer directory (and an interpreter with `transformers`, see `requirements-optional.txt`) for exact prompt-token counts; unset = approximate counter |
| `QA_EMBED_URL`, `QA_EMBED_MODEL` | Track B | embedding endpoint, only for texts missing from `eval/trackB/emb_cache.*` |
| `QA_GOLD_FULL` | `scripts/prepare_*.py` (not distributed here) | path of the full gold question file (not shipped), to regenerate the bundles and the 300-question sample |
| `QA_EVAL_OUT`, `QA_RUNS_DIR` | scripts | output / runs directories (default `eval/out`) |

### Live evaluation
`scripts/diag_live.py` freezes a run packet (`prepare`, no inference) and then, with `--live`, runs the arms against your endpoint with per-start and per-invocation
token/call/wall ceilings and a resumable ledger:

```bash
python scripts/diag_live.py prepare --bundle <your task bundle>.json --cases <ids> --arms D0,B4 --arms-module nl2sql.m20.registry --out eval/out/packet.json
python scripts/diag_live.py run --live --bundle <your task bundle>.json --packet eval/out/packet.json --out eval/out/run1
```

The driver writes per-start records and a ledger to `--out`. The analysis script of the research archive (`scripts/analyze_runs.py`) is not distributed here.

**Not included:** the blind task workloads and held-out small workloads of the original development (held out), the run outputs of the live comparisons
(`eval/runs/graph-e2e/`, one baseline run on a 100-table bundle, is **omitted from the clean-source distribution**), the full 10,000-question gold file (the scripts that regenerate the sample from it are not distributed here), the model weights and tokenizer, and the fresh blind comparison analysis (to be added when published).

## Known limitations

- Single-process demo: sessions, approvals and runs are in memory; the audit log is the only persisted record.
- No real authentication: the principal is configured, not verified.
- Query cost is bounded only by the statement timeout and the row cap.
- The demo database is tiny and synthetic; behaviour on large real schemas is not covered here.
- `nl2sql/canon.py` is carried over unchanged from a larger codebase; only the parts used by the arms are exercised, and some of its
  other functions import modules that are not part of this repository.
- The LLM client sends a placeholder API key ("EMPTY"), which suits local servers; edit `nl2sql/qa/engine.py` for hosted endpoints that need a key.
- CI runs against a scripted / fake model only; it says nothing about answer quality. Results and caveats: docs/EVALUATION.md *(research archive, not in this repository)*.
- Concurrency is bounded within one process; there is no load testing or horizontal scaling.

## License

Apache License 2.0 ([LICENSE](../../LICENSE)). The demo fixture (`demo/fixture.json`) is synthetic and authored in-house.
