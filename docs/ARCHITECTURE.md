# Architecture

> [!NOTE]
> **Historical (v1.x).** This page describes the earlier seven-table consultant (`app/consultant_app.py`, `nl2sql/consultant/`) evaluated on a Home Credit-style synthetic sample. It is kept for the record and for reproducing v1.x results. The current system is described in [the system design](SYSTEM_DESIGN.md).

## Request lifecycle

```mermaid
flowchart TD
    Q[question] --> D{disposition}
    D -- decline --> DEC[declined: nothing executed]
    D -- ask --> CL[clarification, at most 2 rounds]
    CL --> Q
    D -- answer --> SQL[proposed SQL]
    SQL --> S[static checks and EXPLAIN<br/>no data is read]
    S --> A{human approval<br/>bound to sha256 of SQL, schema,<br/>principal, session; TTL; single use}
    A -- reject / expired / schema changed --> STOP[nothing executed]
    A -- edit --> V[re-validate, new approval] --> A
    A -- approve --> X[read-only execution<br/>statement timeout, row cap]
    X --> P[evidence probes under that approval<br/>check_sql, budget, read-only, LIMIT 50, timeout]
    P --> F{defect confirmed<br/>by the evidence?}
    F -- no --> PUB[publication<br/>table, SQL, provenance, chart]
    F -- yes --> R[repaired SQL, not run<br/>result withheld] --> A
```

See the authorization boundary *(research archive, not in this repository)*. The probe and repair steps depend on the selected arm. The recommended arm `A9C5X` (registry `m21`) runs them as drawn: the governed generator (disposition and SQL in
one call), then the evidence-driven verifier (`nl2sql/m20/verify.py`) and at most one targeted repair. `A9QA` (not retained) uses the intent-aware verifier
(`nl2sql/m21/intent.py`) instead, which may first spend one model call asking about an uncertain finding. Asks and declines from the generator are final; repair only runs
on a proposed answer. The default arm `D6` screens in a separate call and has its own verification stages (below).

## Stage timings

With each run the session records, and writes to the audit log as a `profile` event:

| Stage | Meaning |
|---|---|
| `queue` | waiting for a concurrency slot (`QA_MAX_CONCURRENT_RUNS`) |
| `inference` | model calls other than repair calls (count, tokens, ms) |
| `repair` | model calls issued as a targeted repair turn |
| `retrieval` | catalog / schema fingerprint lookups |
| `verification` | arm time not spent in inference, repair or probes |
| `probes` | verification queries after approval |
| `execution_dry_run` | static validation of user-edited SQL |
| `execution_approved` | the approved read-only run |
| `publication` | chart choice and provenance |

`python scripts/profile_report.py <audit dir>` summarises them (p50 / p95 / max).

## Components

| Path | Role |
|---|---|
| `app/qa_app.py` | Streamlit chat UI: ask, clarify, approve / edit / reject, publication view |
| `nl2sql/qa/session.py` | `QASession`: lifecycle state machine, approval binding, audit log, usage counters |
| `nl2sql/qa/engine.py` | Catalog introspection through the read-only role, value samples, LLM adapter, arm wiring |
| `nl2sql/qa/db.py` | Embedded throwaway PostgreSQL + synthetic fixture + `qa_reader` role |
| `nl2sql/qa/charts.py` | Chart choice for a published table |
| `nl2sql/diag/d6.py` | Arm D6 (stages S, G, V) |
| `nl2sql/diag/arms.py`, `d4.py` | Shared pieces: schema rendering, `check_sql`, SQL analysis, stored-value findings, D0 generation prompt |
| `nl2sql/diag/arms4.py`, `arms6.py` | Arm registries (`QA_ARM` selects an entry; `QA_ARM_REGISTRY` selects `arms6`, `m20` or `m21`) |
| `nl2sql/canon.py`, `nl2sql/m15ir.py` | Catalog view and canonical-plan helpers used by the baseline arms |
| `nl2sql/diag/d7.py`, `arms7.py` | Arm D7 and the registry that extends `arms6` (used by the Track A/B registries) |
| `nl2sql/m20/adaptive.py` | Track A: risk-adaptive test-time computation, arms A0-A4/A4S/A4R/M20, shared candidate selector, call ledger (8-call cap) |
| `nl2sql/m20/context.py` | Track B: adaptive relational context (budget-aware full schema, BM25 anchors, selective FK expansion, join evidence, targeted value discovery) |
| `nl2sql/m20/verify.py` | Track C: static + evidence-driven verification (arms C0-C4), report-only by default |
| `nl2sql/m20/registry.py` | Arm registry for the live driver: all D arms, A arms, B4/B4N and the integrated arm `M20` |
| `nl2sql/qa/config.py` | `QAConfig`: every setting of the app layer, read from environment variables |
| `nl2sql/m21/registry.py` | Arm registry `m21`: `A9C5X` (recommended; from `m20`), `A9QA` (intent-aware repair, not retained), `A1B4` (+ one unconditional self-correction), and every `m20` arm |
| `nl2sql/m21/intent.py`, `intent_arm.py` | Intent-aware verifier (suspicions from the question, confirmed by evidence queries) and its repair arm R5 |
| `nl2sql/m21/repair_arms.py` | Repair arms compared on identical starting SQL |
| `nl2sql/m21/context_arms.py` | Evaluation-only context arms (hybrid retrieval, context budgets); needs an embedding endpoint for uncached texts |
| `nl2sql/m21/profiling.py` | Per-run stage timer |
| `scripts/run_demo.py`, `scripts/qa_fake_llm.py` | Demo / smoke launcher and the fake OpenAI-compatible server |
| `scripts/profile_report.py`, `scripts/defect_class.py` | Latency summary from audit logs; rule-based defect class of a wrong SQL against a reference SQL |
| `nl2sql/pgtemp.py` | Disposable native PostgreSQL (private socket) for tests and evaluation scripts |
| `scripts/diag_live.py` | Live driver: packet freezing, provider gate with exact usage accounting and per-start ceilings, ledger/resume, scoring |
| `scripts/track_{a,b,c}_*.py` | Offline Track A calibration, Track B context study, Track C verification study (scripts not distributed here) |
| `scripts/prepare_*.py`, `scripts/sample_gold.py` | Regeneration of the e2e30 / relationship-critical bundles and the seeded gold sample from the full (not shipped) gold file (scripts not distributed here) |
| `eval/` (development tree; not distributed here) | Synthetic assets only: 100-table catalogue, 300-question gold sample, hand retrieval queries, e2e30 and relationship-critical bundles, one stored baseline run, cached embeddings |

## Run lifecycle (nl2sql/qa/session.py)

States are the constants at the top of `session.py`. `ask` creates a run and proposes; `approve` executes at most once per approval.

```mermaid
stateDiagram-v2
    [*] --> Proposing: ask(question)
    Proposing --> needs_clarification: arm returns ask
    Proposing --> declined: arm returns decline
    Proposing --> awaiting_approval: arm returns answer SQL
    Proposing --> failed: provider / generation error
    needs_clarification --> Proposing: reply(text) (max 2 rounds, then forced answer)
    awaiting_approval --> awaiting_approval: edit_sql (re-validated, new approval)
    awaiting_approval --> rejected: reject
    awaiting_approval --> approval_expired: approve after TTL
    awaiting_approval --> approval_invalidated: digest mismatch (sql or schema changed)
    awaiting_approval --> published: approve (digest ok, executes once)
    awaiting_approval --> failed: execution error / timeout
    failed --> Proposing: retry (NEW run, parent = old run)
    approval_invalidated --> Proposing: retry (NEW run)
    approval_expired --> Proposing: retry (NEW run)
    declined --> [*]
    rejected --> [*]
    published --> [*]
```

Approval digest: `sha256({sql, schema fingerprint, principal, session})`. A second `approve` on a consumed approval is a logged no-op; an
approval by a different principal is denied without consuming it.

## D6 stages (nl2sql/diag/d6.py)

```mermaid
flowchart TD
    Q[question + authorized schema + value samples] --> S{S: screen enabled?}
    S -- no --> G
    S -- yes --> SC[S: screen call<br/>ANSWER / ASK / DECLINE<br/>no answer SQL, readings only for ASK]
    SC -->|unparsable| G
    SC -->|DECLINE| DEC[abstain: decline]
    SC -->|ANSWER| G
    SC -->|ASK with >= 2 readings| RD[execute each reading<br/>read-only, check_sql]
    RD --> MAT{results differ?}
    MAT -- yes --> ASK[ask: material, return clarification]
    MAT -- no --> G
    SC -->|ASK without readings| ASK2[ask: unverified]
    G[G: generate - D0 mechanism<br/>one call, JSON sql] --> V{V: verify enabled?}
    V -- yes --> VF[complete ranking measure<br/>execute, stored-value findings,<br/>empty-result signal]
    V -- no --> EX[execute]
    VF --> SIG{signal?}
    EX --> SIG
    SIG -- none --> ANS[answer]
    SIG -- yes, first attempt --> ESC[one escalated repair call<br/>analysis-first schema] --> G2[re-check once]
    G2 --> ANS
    SIG -- yes, last attempt --> LAST[answer-empty if rows were returned,<br/>else error / abstain]
```

Safety invariant: `check_sql` and the caller's read-only executor are applied to every statement, including the readings. Total model calls
per question are capped by `MAX_CALLS = 4`. Variants: `D6` (S+G+V), `D6A` (G+V), `D6S` (S+G).

## Track A/B/C modules and the evaluation harness (`nl2sql/m20/`, `scripts/`)

The application uses these modules only when `QA_ARM_REGISTRY` is `m20` or `m21`; the evaluation driver selects them with `--arms-module nl2sql.m20.registry`. Further flags
(`NL2SQL_M20_CONTEXT`, `QA_M20_VERIFY` / `m20v` in `QA_FLAGS`).

```mermaid
flowchart LR
    Q[question + authorized schema] --> B[Track B: context<br/>full schema if it fits, else BM25 anchors,<br/>FK bridges, join evidence, value discovery]
    B --> G[generation: D0 or D5 mechanism]
    G --> A{Track A: tier}
    A -->|low / medium| ONE[greedy, plus one T=0.7 sample at medium]
    ONE --> DIS{candidates disagree?}
    DIS -- yes --> MORE[up to 5 candidates, shared selector]
    DIS -- no --> SEL
    MORE --> SEL[selected SQL]
    SEL --> C[Track C: static findings + read-only evidence queries]
    C -->|confirmed finding| REP[repair instruction / report]
    C -->|none| OUT[execute and publish]
```

- **Track A** (`adaptive.py`): every model call goes through a ledger that enforces an 8-call cap; the tier is chosen by a risk score only when `risk_gate=True` (off by default: the signals did not discriminate). The single candidate selector is shared by A3, A4 and A4R so arms differ only in how many candidates they draw.
- **Track B** (`context.py`): a pure function of question, schema metadata and stored-value samples; value discovery uses an injected read-only runner and authorized selected tables only; a hard token budget drops content in a fixed order.
- **Track C** (`verify.py`): static AST findings are confirmed or refuted by read-only evidence queries re-checked with `check_sql`; only confirmed findings produce a repair instruction.
- **Harness**: `scripts/diag_live.py` freezes a packet (arms, starts, ceilings, bundle hash), loads a bundle's fixture into a disposable PostgreSQL with a read-only role, runs the arms through a gate that counts the endpoint's reported tokens against per-start and per-invocation ceilings, appends every event to a ledger (resume skips consumed starts) and writes per-start records scored against stored expected rows. The offline studies (`track_a_calibrate.py`, `track_b_context.py`, `track_c_verify.py`) need no model; `scripts/analyze_runs.py` and `scripts/usage_ledger.py` summarise run directories. Of these, only `scripts/usage_ledger.py` is distributed here; the three Track scripts and `scripts/analyze_runs.py` are not.
