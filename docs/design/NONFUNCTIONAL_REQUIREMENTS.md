# Non-functional requirements and limits

**No numeric targets were ever set** for latency percentiles, throughput, availability or cost per turn. Without a target nothing can pass or fail, so this page does not invent any. What exists is the set of limits the system enforces, and what is known about each. A target is the owner's to set (see [the evidence gaps](EVIDENCE_GAPS.md)).

## Limits the system enforces

| Quality | Enforced limit | Where | Evidence |
|---|---|---|---|
| **Safety of execution** | read-only database role; one exact statement per approval, single use, bound to the specification version and the catalogue fingerprint; statement timeout 15 s; 1,000 published rows | `nl2sql/qa/session.py`, `nl2sql/consultation/controller.py` | offline tests |
| **Authorization** | a principal sees only the tables and columns its grant allows, in context, replies and exports; a changed grant sets pending work aside | `nl2sql/consultation/controller.py` | offline tests, including a denied-name scan |
| **Bounded turns** | 240 s processing deadline; at most 4 model calls, 6 retrievals and 1 repair per turn; approval waiting time is not counted | ADR-21 | offline tests; timeouts end a turn with a defined stop reason and the session intact |
| **Bounded context** | a 16,384-token window assumed (13,384 input, 3,000 reply); a request that cannot fit is refused by the sender | `nl2sql/consultation/gateway.py` | offline tests |
| **Honesty of the report** | semantic correctness is always `unestablished`; guidance is labelled unverified; an export names its execution mode | `nl2sql/consultation/verify.py`, `identity.py` | offline tests |
| **Privacy of the credential** | the model API key is read from `NL2SQL_LLM_API_KEY`, never logged, shown, exported or put in provenance | `nl2sql/qa/engine.py` | negative tests across logs, exceptions, exports and page state |
| **Network exposure** | the server binds 127.0.0.1 and has no authentication; remote access is a deliberate override | `.streamlit/config.toml` | observed in the R2 baseline |
| **Platform** | Python 3.12.x; Linux x86_64 checked; the disposable PostgreSQL needs a socket path of at most 107 bytes (a `TMPDIR` of about 69 characters or fewer) | `pyproject.toml`; `nl2sql/pgtemp.py` | R2 baseline; other platforms untested |
| **Persistence** | none: the database is rebuilt at every start, the pack is read-only, a stop removes the temporary directories (a SIGKILL cannot) | `nl2sql/original_db/loader.py`, `app/consultation_app.py` | offline tests |

## What is known about quality attributes that have no limit

- **Latency**: measured with one model on a shared host (median about 21.6 s per request); no target.
- **Throughput and concurrency**: no live measurement; scripted and provider-only replays only.
- **Reliability beyond the tests**: 8 control cases and 705 returned requests across the independent campaigns, no soak or long-run test.
- **Cost**: tokens measured, money not computed.
- **Availability and recovery**: a single process with a disposable database; nothing survives a restart by design.

## Limitations of the design (read with the [limitations page](../LIMITATIONS_AND_BOUNDARIES.md))

It targets one artificial database and has no external-database option. It establishes structural validity, never that a statement means what the analyst meant. It depends on a model that supports strict JSON-schema output. The static gate does not refuse a star projection; the result check decides afterwards. It is not hardened for hostile users or the public internet.
