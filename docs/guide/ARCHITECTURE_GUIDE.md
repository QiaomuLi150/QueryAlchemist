# Architecture guide

> [!NOTE]
> **Historical (v1.x).** This page describes the earlier seven-table consultant (`app/consultant_app.py`, `nl2sql/consultant/`) evaluated on a Home Credit-style synthetic sample. It is kept for the record and for reproducing v1.x results. The current system is described in [the system design](../SYSTEM_DESIGN.md).

QueryAlchemist is an **analyst-assisted AI Data Consultant** over a relational database. This guide describes the system **as implemented** in the recommended demonstration version
(RECOMMENDED_VERSION.md *(research archive, not in this repository)*). Where something is experimental, partial or absent, it says so. Diagrams show the actual call structure, not an aspirational one.
Evidence for the statements about behaviour is in EVALUATION_REPORT.md *(research archive, not in this repository)*; limits are in [LIMITATIONS.md](LIMITATIONS.md) and [SECURITY.md](SECURITY.md).

## 1. Problem formulation

A conventional text-to-SQL benchmark item is a single-turn question with one gold query. An analytical objective ("find customers who will struggle to repay and tell me what we can
do") is different in six ways, and each one is a place where a system that only produces valid SQL can still return the wrong thing.

| Dimension | Why a single SQL string does not settle it |
|---|---|
| **Analytical grain** | "Per applicant" and "per credit record" give different row counts and different aggregates. Grain is a property of the *dataset*, not of any one column. |
| **Measures and dimensions** | "Number of bureau credits" needs an aggregation, a source relation, a join path and a rule for applicants with no records (zero or missing). |
| **Population** | Which rows exist at all: all applicants, only those with a known outcome, only cash loans. A hidden `target IS NOT NULL` restriction left behind after the outcome column was removed delivered 300 of 330 applicants in one measured control (M26-F *(research archive, not in this repository)*). |
| **Temporal semantics** | "More than 914 days before the application" is a direction, an exact bound, an inclusivity rule and a time column. A reversed sign, a fractional bound or one strict end among two inclusive ones returns plausible, wrong rows. |
| **Output contract** | Which columns the dataset delivers, in which order, and why each one is there. A column that is both a filter and a requested output is easy to drop; an unrequested operand is easy to leak. |
| **Business-domain grounding** | Stored values, time anchors relative to each application, past-due rules and double-counted payments live in the data's semantics, not its schema. |

On top of the definition sit two process problems: **multi-turn clarification** (the user's later words replace their earlier ones; a stale requirement must stop deciding) and
**governed execution and artifact delivery** (who approved exactly what ran; what a verification query is allowed to read; what the user finally holds and can reproduce).

The system's answer to this is not a better prompt. It is a **separation of roles**: a language model *proposes* a typed analytical definition; deterministic code
*checks, renders, compiles and executes* it; and a human *confirms* the definition and the exact statement.

## 2. System overview

```mermaid
flowchart TB
    U([Analyst]) --> UI["Streamlit app<br/>app/consultant_app.py"]
    UI --> SVC["Consultation service<br/>nl2sql/consultant/service.py<br/>(one model, one typed action per call)"]

    subgraph PROPOSE["Proposal (model) and its deterministic checks"]
        SVC --> CON["consultant.py<br/>typed actions: recommend / plan / revise / question / guide"]
        CON --> LLM[("OpenAI-compatible<br/>chat endpoint")]
        SVC --> DISC["Semantic discovery and grounding<br/>discovery.py, context.py, windows.py, views.py"]
        SVC --> INT["Grounded intent contract<br/>intent.py, temporal.py, requirements.py"]
    end

    subgraph CONFIRM["Confirmation (analyst)"]
        UI -. "typed edits: output, periods<br/>(no model call)" .-> SVC
        UI -. "approve the exact statement" .-> SVC
    end

    subgraph COMPUTE["Computation"]
        SVC --> OPS["Reviewed operators<br/>compile.py -> SQL"]
        SVC -. "experimental, opt-in" .-> MSQL["Model-written SQL<br/>nl2sql/qa arms"]
    end

    subgraph EXEC["Execution and verification (the only path to source data)"]
        OPS --> GW["Execution gateway<br/>qa/authorization.py + qa/engine.py<br/>grant from a consumed approval"]
        MSQL --> GW
        GW --> SCOPE["Scope rewrite for verification<br/>consultant/scope.py"]
        GW --> DB[("PostgreSQL<br/>read-only role<br/>one REPEATABLE READ snapshot")]
        SCOPE --> DB
    end

    SVC --> WS["Analytical workspace<br/>workspace.py, registry.py<br/>versioned, dependency-aware invalidation"]
    SVC --> ACC["Authorization-bound lifecycle<br/>access.py"]
    ACC -. "fingerprint read before every step<br/>and every model request" .-> DB
    WS --> SBX["Dataset sandbox<br/>sandbox.py (SQLite, separate process)"]
    WS --> EXP["Export<br/>dataset.csv, query.sql, specification.json"]
```

What is **not** in the picture: any other path to source data. A model reply is never executed; a statement the model wrote is shown to the analyst and runs only if approved, and the
reviewed operators are the default delivery path.

## 3. The consultation lifecycle

```mermaid
sequenceDiagram
    autonumber
    actor A as Analyst
    participant S as Consultation service
    participant M as Model (typed output)
    participant I as Intent contract (code)
    participant C as Reviewed compiler (code)
    participant G as Execution gateway
    participant P as PostgreSQL

    A->>S: objective, in words
    S->>M: recommend (catalog statistics, no data read)
    M-->>S: options with feasibility
    S->>S: code verifies every column; feasibility is overridden where it is a matter of fact
    A->>S: choose an option
    S->>M: plan (typed: grain, population, columns, basis, scope)
    M-->>S: plan
    S->>I: resolve contract: quotes checked against the user's words, periods read and compared
    I-->>A: plan + contract + held / confirm items
    loop analyst resolves
        A->>S: typed decision (output, period) - no model, approvals go stale
        S->>I: recompute
    end
    A->>S: confirm plan
    S->>C: compile the confirmed plan
    C-->>A: exact statement (not yet run)
    A->>S: approve this statement
    S->>G: approved statement + grant (digest, principal, session, schema fingerprint)
    G->>P: the approved statement, once, in a pinned read-only snapshot
    G->>P: verification reads, rewritten into the approved scope
    P-->>S: rows, check results
    S-->>A: dataset, checks, provenance, guidance, export
```

Every arrow that reaches PostgreSQL passes the gateway. The first read of source data for a request happens at step "approve this statement", never earlier.

## 4. The architecture, component by component

### 4.1 Semantic discovery and grounding

`discovery.py` reads the authorized catalogue (relations the *read-only database role* can `SELECT`), declared keys and short-text stored values. `context.py` gives the planner the
reviewed semantic layer in full: keys and notes, what one row of each table is and how it reaches the applicant, time anchors (every relation counts time relative to each
application, in its own way), monthly stocks and flows, past-due rules, and eight example plans each tested against the data. `views.py` holds verified derived views for three traps
in the data, one of which is payments recorded twice across instalment versions. Planning-time sizes come from `pg_class.reltuples` and `pg_stats`, labelled estimates; exact
counts wait for approval.

This is a **hand-built semantic layer for one schema**, not a general semantic-layer product.

### 4.2 LLM analytical proposals

One model, one typed action per call (`consultant.py`): `recommend`, `plan`, `revise`, `question`, `guide`. There is no router and no second agent. The model's output is a JSON
object conforming to a schema; names of tables and columns are bound to the live catalogue; periods are written as explicit conditions. The model chooses; it does not write prose
that the application presents as fact (option text, contract text and period descriptions are written by code).

### 4.3 Typed analytical definitions

A plan is a structured object: `grain`, `unit_table`, `population`, optional `target`, and per column a definition (sources, aggregation, filters, window, behaviour when no rows). This
object is what the analyst reviews, what the editor changes, what the compiler consumes, and what an approval is bound to (a canonical hash, `workspace._core`, which excludes display-only
fields). A defect is therefore always *located*: in a field of the plan, not in a paragraph.

### 4.4 Grounded intent contracts (M26-F)

Added inside the plan, not beside it. For each delivered column: why it is there (`basis`: requested or added; the user's quote; evidence). Plan-level: `output_scope` (listed or open), `unmet`
(requested fields no column provides) and `excluded`. Code, in `nl2sql/consultant/intent.py`:

- keeps a quote only if the user actually wrote it (whole words, case- and punctuation-insensitive); an unverified claim is never shown or exported as the user's words;
- treats *absence* of a quote as "unverified", never as "not requested";
- applies one delivery rule (requested or confirmed: delivered; added: only if the request is open; unverified: delivered only if open, otherwise a pending decision that blocks the build; excluded: never);
- always keeps the row key and the outcome (verification joins on them), and says so.

Temporal conditions are read from the user's words in a closed grammar (`temporal.py`): direction, exact decimal bounds, per-end inclusivity, one or two bounds, the time column. The reader
returns "no opinion" for anything outside the grammar. It is a **verifier, never a repair**: it can establish a mismatch (which blocks) or raise a doubt (which asks).

### 4.5 Structured analyst resolution

`Consultation.resolve_output` and `Consultation.set_period` change one typed parameter, call no model, do not re-run the requirement check, and mark every earlier statement, approval and dataset
as stale. The Streamlit form (`app/consultant_app.py`, `contract_panel`) renders them. Free-text change requests still go to the model; typed edits are for what the analyst can state exactly.
Because the contract is part of the plan hash, any material contract edit changes the approval identity.

### 4.6 Reviewed computational operators

`compile.py` turns a confirmed plan into SQL deterministically, selecting operator families from the typed column fields (counts and distinct counts over windows, grouped measures, shares,
differences). It is the default delivery path. When a plan falls outside what the operators cover (for example a formula over two relations), the consultant says so; the opt-in alternative is experimental
model-written SQL. Plan shape was a major reason for fallbacks in the Phase E diagnostic (windows written as filters, filter columns listed as sources); a later canonicalisation step (`canonical.py`) rewrites a plan into the shape the operators recognise.

Operators compute *whatever the plan says*, including omissions. They make the computation trustworthy; they do not make the definition right (EVALUATION_REPORT.md *(research archive, not in this repository)*, Phase E).

### 4.7 Experimental model-written SQL

The governed text-to-SQL engine (`nl2sql/qa/`, arms in `nl2sql/diag/`, `nl2sql/m20/`, `nl2sql/m21/`) is retained as an evaluated, **experimental** path: it generates a statement, checks it
statically, shows it, and runs it only after approval. In the Phase E diagnostic (before the later plan canonicalisation) it withheld four of four results for structural reasons even where the numbers were right. The UI labels it "experimental".

### 4.8 Explicit execution approval

An approval is bound to a digest of the SQL, the schema fingerprint, the principal, the session and, for dataset queries, the plan it was written for. It is single-use, expires
(`QA_APPROVAL_TTL`, default 600 s), and is refused if the live schema or the role's privileges have changed. Editing the SQL re-validates it and issues a new approval. A failed or
invalidated run is never reused.

### 4.9 Mandatory execution gateway

```mermaid
flowchart LR
    S["any statement that reads<br/>source data"] --> N{"thread holds a Grant?<br/>(built only from a consumed,<br/>unrevoked approval)"}
    N -- no --> R1["NotAuthorized<br/>nothing sent"]
    N -- yes --> K{"which operation?"}
    K -- "APPROVED" --> E{"character-for-character<br/>the approved statement?"}
    E -- no --> R2["refused"]
    E -- yes --> DB[("read-only transaction<br/>statement timeout")]
    K -- "VERIFICATION" --> F{"names a permitted family<br/>(reference, timing, coverage, review)<br/>and the grant has a scope?"}
    F -- no --> R3["refused (fail closed)"]
    F -- yes --> W["rewrite every relation into the<br/>approved analytical scope<br/>(consultant/scope.py)"]
    W -- "cannot be stated" --> R4["OutOfScope: refused,<br/>check 'not established'"]
    W --> DB
```

Before approval the system may read the catalogue and stored-value lists, check SQL statically, and ask PostgreSQL to *plan* it (`EXPLAIN`, never `ANALYZE`). It may not run the proposed
SELECT, any probe of it, any competing reading, any repaired version, or any population or coverage count. This is mediation *inside the application*, backed by the database role's grants;
it is not a sandbox against code that opens its own connection.

### 4.10 Scoped verification

Verification reads are checks of an approved result, and they obey the approved scope. `scope.of_plan` derives it **only from the confirmed plan** (never from the result being checked, never
from a direct question's SQL): the plan's base relation becomes the rows of the approved population; a history relation becomes the rows of population members that satisfy at least one of the
plan's confirmed conditions; a parent relation read only to link becomes only the rows that link something in scope. A relation whose scope cannot be stated is refused. The consequence
that tests pin down is *logical non-interference*: changing a record outside the scope cannot change any check, diagnostic or validation decision. (It says nothing about timing or other
side channels.)

### 4.11 Snapshot consistency

`Engine.snapshot()` pins one read-only `REPEATABLE READ` transaction; the approved statement and every verification statement run as savepoints inside it, so a delivered dataset and its
checks describe one state of the source. Each statement still passes the gateway.

### 4.12 Computation provenance

The delivered dataset records which operator computed each column from which confirmed definition ("How each column was verified"), what the dataset rests on (verified, assumed, not
established), where each column comes from, and the exact SQL. The export is a zip of `dataset.csv`, `query.sql` and `specification.json` (including the output contract with grounding per column).
An incomplete export is named `dataset_INCOMPLETE.csv` and is never presented as the dataset.

The UI states, after a successful run: *"Those definitions are what you confirmed; the checks do not show that they match what you meant."* That sentence is the honest scope of verification
(section 6).

### 4.13 Analytical artifact publication

Nothing is published without approval. `registry.py` is the single source of truth for which datasets the user received; it keeps rows in memory with an invariant that nothing else holds them.
Validation (duplicate keys, population, outcome, copied values, leakage, timing, column lineage) and profiling run on the extract.

### 4.14 Dataset restoration and follow-up analysis

An earlier plan can be restored together with its dataset *without running anything*. Follow-up questions about an extracted dataset are answered by SQL in an isolated SQLite sandbox in a separate
process over the approved rows only (time, memory and output limits); they never touch PostgreSQL. Questions about the wider database go through the governed engine and need approval; every answer says which
it was and shows the SQL.

### 4.15 Authorization-bound workspace lifecycle

```mermaid
stateDiagram-v2
    [*] --> Bound: new workspace<br/>binding = {principal, login, access fingerprint}
    Bound --> Bound: step starts: fingerprint read,<br/>unchanged
    Bound --> Replaced: fingerprint, principal or login differs<br/>(step does not act: access_changed)
    Bound --> Refused: context cannot be read<br/>(step refused: access_unavailable)
    Refused --> Bound: first successful read, context unchanged
    Refused --> Replaced: first successful read, context differs
    Replaced --> Bound: fresh workspace, only typed user text carried
```

State produced under one authorization context is *replaced*, not filtered, when the context changes. The check lives in the `serialized` decorator that every mutating entry point
already used, and again immediately before each model request (`access.AuthorizedChat`). `Engine.refresh` is all-or-nothing: after a failed refresh the engine holds *no* catalogue
until a refresh succeeds (so a half-refreshed state cannot serve old samples under a new fingerprint).
**Limit:** revocation is not atomic across PostgreSQL and the model provider (see [SECURITY.md](SECURITY.md)).

## 5. Engineering contributions

These are system-design contributions. None is claimed as an unprecedented algorithm; each combines established ideas in a way that the evidence in this repository tests.

**Contribution 1: Hybrid LLM and deterministic computation.** Planning is separated from implementation. The model proposes a typed definition; reviewed operators compute it. On four gold definitions
the operators matched the model-written SQL's cells and cost 0 calls and 0.1-0.2 s versus about 19 s and about 2,800 tokens per definition (Phase E, E2). That is a computation-stage comparison on
supplied definitions, not an end-to-end speed-up. Their larger effect is assurance: the output is certified at the source.

**Contribution 2: Authorization-preserving analytical execution.** Auxiliary verification must obey the approved scope. The failure history (probes that ran before approval; verification that read
outside the approved relations; derived values retained across a grant change) is the motivation, and the design answer is one mandatory gateway, exact statement identity, plan-derived scope, a pinned snapshot, and a
workspace bound to its authorization context. Observed result: 137 reconciled analytical statements and zero unauthorized analytical reads in the fixed-grant synthetic paired run.

**Contribution 3: Mixed-initiative intent resolution.** The definition is typed, so the analyst can change one parameter directly instead of re-prompting. Ten typed decisions produced ten correct assisted
results in independently designed offline controls, each with zero extra model calls, each invalidating the old approval. Human review burden is unmeasured.

**Contribution 4: Reproducible agent evaluation.** Frozen candidate identities, matched variants, separately authored scorers and references, resource ledgers reconciled against the database's own statement log,
and independent re-derivation of failure causes. The practice, and the discipline of counting an executed-but-wrong dataset as a failure, shaped every decision recorded in [adr/](../adr/README.md).

## 6. Why a dataset can pass native verification and still be wrong

Verification here checks **computational correctness** (does the dataset equal an independent recomputation of the confirmed definition?) and **structural invariants** (grain, population, projection, timing, lineage). It does
not check **original-intent correctness**: whether the confirmed definition is what the user meant. Journey C in the demonstration *(research archive, not in this repository)* shows this in the real UI: the user's genuine words are attached to the wrong
source column, all 12 checks pass, and 3,299 of 3,300 delivered rows differ from the request's independent oracle. The grounded contract narrows the gap (a fabricated quote is held; a reversed period is held) but cannot close it.

## 7. What is implemented versus not

| Implemented | Not implemented (and not claimed) |
|---|---|
| Typed plans, grounded contract, typed edits, reviewed operators, approval, gateway, scoped verification, snapshot, provenance, restoration, sandboxed follow-ups, authorization-bound workspace | Authentication (the principal is configured); multi-tenant isolation; row-level policy beyond what the database enforces; atomic revocation; query-cost limits beyond timeout and row cap |
| Experimental model-written SQL behind approval | Autonomous publication; reliable original-intent detection; a general semantic layer; a query repository; human-productivity measurement |
| Offline scripted demonstration and offline tests | A real-model, human-in-the-loop study |

See REPOSITORY_MAP.md *(research archive, not in this repository)* for where each component lives.
