# QueryAlchemist Phase D: governed question-answering demo

> [!NOTE]
> **Historical (v1.x).** This page describes the earlier seven-table consultant (`app/consultant_app.py`, `nl2sql/consultant/`) evaluated on a Home Credit-style synthetic sample. It is kept for the record and for reproducing v1.x results. The current system is described in [the system design](../SYSTEM_DESIGN.md).

Lifecycle: question -> screen (ANSWER / ASK / DECLINE) -> multi-turn clarification -> proposed SQL -> approval -> read-only execution -> publication
(table + SQL + provenance + optional chart) -> error recovery (retry creates a NEW run).

## Run

```bash
python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt          # or use an existing venv
export NL2SQL_LLM_URL=http://localhost:8000/v1          # your OpenAI-compatible endpoint
export NL2SQL_LLM_MODEL=Qwen/Qwen3.8-27B-INT4           # default shown
streamlit run app/qa_app.py
```

All variables are listed in the README ("Configuration"). Without a model, `make demo` uses a fake LLM.

Common ones: `QA_ARM` (registry entry of `nl2sql.diag.arms6.ARMS`, default `D6`; `D6A` = no screen), `QA_DB_URL` (DSN of an external
database; connect with a read-only role: the authorized tables are exactly the relations that role can SELECT; default is an embedded throwaway Postgres
with the synthetic fixture in `demo/fixture.json`), `QA_PRINCIPAL` (default `demo_user`), `QA_APPROVAL_TTL` seconds (600), `QA_ROW_CAP` (1000),
`QA_STATEMENT_TIMEOUT_MS` (15000), `NL2SQL_LLM_TIMEOUT` seconds (90), `QA_AUDIT_DIR` (JSONL audit files, default system temp dir).

Example: "How many bikes of each type do we have?" (ANSWER, bar chart), "What is our revenue?" (ASK: labour vs parts), "What is each mechanic's hourly wage?" (DECLINE).

## Tests (offline: scripted chat, real embedded Postgres, no LLM, no network)

```bash
python -m pytest tests/test_qa_session.py tests/test_qa_app.py -q
```

## Design

- `nl2sql/qa/engine.py`: catalog introspection through the read-only role, stored-value samples, LLM adapter (strict `json_schema`, temperature 0),
  pluggable arm. The arm runs against a proposal-phase executor (read-only transaction, `LIMIT 50`, 5 s); the approved SQL is executed again verbatim
  with the final row cap and statement timeout. Rows seen during proposal are never displayed.
- `nl2sql/qa/session.py`: state machine, approval binding `sha256({sql, schema fingerprint, principal, session})`, TTL, single-use approval (a second
  approve is a logged no-op), JSONL audit log, per-session usage counters.
- Security layers for every statement: `check_sql` (one SELECT, authorized relations only, no writes), read-only role with SELECT on authorized tables only,
  `default_transaction_read_only`, statement timeout.

## Known limitations

- Single-process demo: sessions, approvals and runs live in memory (the audit log is the only persisted record). The approval check is server-side
  in the session object; there is no real authentication (the principal is configured, not verified).
- The model's answer SQL is a read-only query on authorized tables, but cost is bounded only by the statement timeout and row cap.
- Clarification is limited to 2 rounds; then the no-screen variant must answer. The ASK path reuses the screen's readings only as text context.
- Embedded Postgres needs the `pgserver` wheel and a writable temp dir; the demo data is tiny and synthetic.
- Accuracy is that of the arm (D6) on the model in use; this demo has not been validated live against the LLM endpoint in this branch.

## Experimental: evidence-driven repair (flagged)

`QA_ARM=A9C5X QA_ARM_REGISTRY=m21 streamlit run app/qa_app.py` runs the governed single agent with the evidence-driven verifier (version 2.0) and one targeted repair per answer. The verifier only acts when a read-only evidence query on authorized data confirms a defect; the repaired SQL is adopted only if it passes the security check, executes and no confirmed finding remains. Every statement still goes through the same proposal, approval and read-only execution lifecycle. It is OFF by default; the default arm is unchanged. Measured trade-offs are in `docs/EVALUATION.md` *(research archive, not in this repository)*.

## Recommended opt-in arm

`QA_ARM=A9C5X QA_ARM_REGISTRY=m21 make demo` (governed generator + evidence-driven repair; see README).
