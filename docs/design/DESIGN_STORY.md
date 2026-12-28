# The design story: from motivation to measured trade-offs

One page that follows the whole engineering arc, and points to the authoritative document for each step. It adds no new claim: every number carries a claim id from the [evidence matrix](../evidence/FINAL_CLAIMS.md), and every decision an `ADR-nn` id from the [decision register](../ARCHITECTURE_DECISIONS.md).

> **What this is.** QueryAlchemist is an experience-augmented, knowledge-grounded AI data consultant for consumer-credit modelling. It turns an analytical objective into grounded recommendations, a versioned specification and a governed analytical dataset. It is a design prototype on an artificial 100-table database, evaluated with one model and small samples. It is not a universal Text-to-SQL system, not a deployed service, and it does not establish that arbitrary SQL means what the analyst intended.

```
Motivation → Problem → Requirements → Data pipeline → Algorithm selection → Architecture
          → Implementation → Alternative designs → Evaluation → Trade-offs → Limitations → Future
```

| Step | In one paragraph | Where it is developed |
|---|---|---|
| **1 Motivation** | A data scientist building a credit model needs more than a query: a target, a population, a grain, features, observation windows that do not leak the future, and an answer to "does the data support any of it?". The request may be complete, partial or exploratory. | [System design §1](../SYSTEM_DESIGN.md) |
| **2 Problem formulation** | Not "map a question to SQL", but "turn an objective into a dataset the analyst can trust enough to approve". A plausible wrong population passes every structural check, so the system is judged on how often a wrong dataset is *published*, whether a non-SQL request is forced into SQL, and whether a changed requirement voids what depended on it, as well as on accuracy. | [System design §1.1](../SYSTEM_DESIGN.md) |
| **3 Requirements** | Fit a 100-table, 950-column catalogue (26,660 tokens) into a 13,384-token input; join only along declared keys; ask, record and revise; reuse institutional knowledge without trusting it blindly; run nothing unseen; end every turn on a slow shared server. | [Traceability map](TRACEABILITY_MAP.md), [requirements record](../REQUIREMENTS_TRACEABILITY.md) |
| **4 Data pipeline** | One original artificial database (100 tables, 950 columns, 140 declared foreign keys, hash-verified on every load); 10,490 exposed construction cases (10,000 questions with SQL, 490 development and validation scenarios) distilled offline, with no model call, into a 192-entry read-only pack. | [System design §3 and §7](../SYSTEM_DESIGN.md), [Knowledge](../KNOWLEDGE.md) |
| **5 Algorithm selection** | BM25 for schema retrieval, a graph over declared keys for join paths and feasibility, a pandas oracle for template admission, exact-or-typed matching for reuse, an approval bound to the statement. Chosen for cost, auditability and dependencies first; each choice was compared with an alternative where the evidence allowed. | [Decision register](../ARCHITECTURE_DECISIONS.md) (23 decisions) |
| **6 Architecture** | One language-model controller with deterministic services around it, not a multi-agent system. Offline construction; authorization-aware retrieval; a relational graph; a typed consultation turn; versioned state; verified reuse; governed execution. | [Diagrams](../../figures/architecture/README.md), [System design §2](../SYSTEM_DESIGN.md) |
| **7 Implementation** | Python 3.12, PostgreSQL (embedded for the demonstration), sqlglot for SQL structure, Streamlit for the page, any OpenAI-compatible endpoint with strict JSON-schema output for the model. Entry point: `app/consultation_app.py`. | [Runtime dependency map](../repository/RUNTIME_DEPENDENCY_MAP.md) |
| **8 Alternative designs** | Full-schema context, dense and hybrid retrieval, schema-only retrieval, raw-history retrieval, LLM-assisted distillation, conversational RAG with tools, history-only state, unrestricted tool use. Each is named in its decision with the condition under which it would be better. | [Decision register](../ARCHITECTURE_DECISIONS.md), [supplementary study](../supplementary/README.md) |
| **9 Evaluation** | Three held-out, separately constructed campaigns, written and scored by an automated, model-based process (never pooled), a development qualification, deterministic tests, and offline scale and reliability measurements. | [Evaluation overview](../evaluation/EVALUATION_OVERVIEW.md) |
| **10 Trade-offs** | Safety and auditability are bought with calls, tokens and latency; several layers did not show an accuracy benefit over simpler ones. | [Mechanism cards below](#the-mechanisms), [Weaknesses and future design](WEAKNESSES_AND_FUTURE_DESIGN.md) |
| **11 Limitations** | Semantic fidelity is never established; one model; small samples; a model-based evaluation process; process-local state; no authenticated identity; one documented defect of v2.0.0 (CORR-01), corrected in 2.0.1. | [Limitations](../LIMITATIONS_AND_BOUNDARIES.md) |
| **12 Future work** | Adaptive execution paths and a verified, qualified rebuild, proposed from the evidence and **not implemented**. | [Weaknesses and future design](WEAKNESSES_AND_FUTURE_DESIGN.md) |

## The mechanisms

Each card answers the same eight questions. "Not established" is as important as "evidence": it is the part a reviewer should push on. Evidence labels: **C** live or held-out comparison, **D** deterministic test or replay, **M** measurement of a mechanism, **req** a hard constraint.

### 1. Retrieval-first schema context (ADR-01, ADR-02, ADR-04)

- **Why.** The whole catalogue is 26,660 tokens; the request limit is 13,384. Retrieval is the only way to make a request, not an optimisation.
- **Alternatives.** The full catalogue every time (the v1.x default on seven tables); BM25F; dense and hybrid rankers; a deterministic clause-by-clause retrieval loop.
- **Implementation.** `retrieval/context.py` (`ContextService`) over the index of `m20/context.py`: a BM25 document per table and per column, anchors (the best table and any scoring at least 30% of it, 2 to 5), bridge tables from the graph, column selection, then a fixed drop order to a 4,000-token budget in which pinned tables are never dropped. `consultation/progressive.py` adds the model's own retrieve queries within 6 provider calls.
- **Cost.** Linear in query terms times postings; median 11.2 ms, P95 42.4 ms on 350 development scenarios [I-E1]. On metadata-only catalogues of 100 to 5,000 tables the median grows from 6.2 to 218.9 ms while the request stays near 2.5K tokens [I-E7]. Context rendering dominates.
- **Evidence.** The window arithmetic (req); scaling curve (M) [I-E7]; the clause loop lowered complete-context recall from 0.4257 to 0.3714 on 350 development scenarios, so it is off by default [I-E1] (dev: the evaluation harness on exposed development scenarios, not held-out evidence).
- **Not established.** A comparison with the full catalogue (impossible here: it never fits). Dense or hybrid retrieval on a large, loosely documented catalogue. On this database the dense and hybrid variants were evaluated offline only: they are not a runtime component ([retrieval study](../supplementary/RETRIEVAL_ALTERNATIVES.md)).
- **Failure modes.** A table whose documentation shares no vocabulary with the request is not retrieved: all required tables were present on the first message of 350 development scenarios about 41 to 43% of the time [C-R01, I-E1]. Lexical retrieval cannot bridge a vocabulary gap.
- **Improvement.** Evaluate hybrid retrieval on the real catalogue before any production use; a stronger insufficiency signal (the present one has precision 55.6%, recall 52.9%, ADR-04); table documentation owned by data stewards.

### 2. Relational graph services over declared keys (ADR-03, ADR-10)

- **Why.** Joins must follow declared keys; feasibility, fan-out and bridge tables must be computed, not claimed.
- **Alternatives.** Schema-only retrieval with the model inferring joins; graph text in the prompt only; inferring edges from similar column names (rejected: an edge exists only if a constraint does).
- **Implementation.** `retrieval/relgraph.py` (`RelationalGraph`): a directed multigraph, one edge per declared foreign key, cardinality from constraints, scope-aware; BFS paths (at most 5 hops, 4 paths), greedy Steiner-style bridge selection, fan-out notes and parallel-key detection. Used by context building, `consultation/spec.py` (feasible, conditional or unsupported), `consultation/sqlcheck.py` and, when references are on, expansion validation.
- **Cost.** Linear in foreign keys to build; path search bounded by hops and path count (worst case exponential, small in practice at low degree); bridges O(|A|² · path search).
- **Evidence.** Held-out coverage of the retrieved pack on 88 requests: BM25 alone 76.14%, with graph services 94.32% (16 discordant requests in favour, 0 against) [I-SUP-E12a, I-SUP-E12b] (C). Separate 60-case graph-service experiment: complete required tables 46/60 to 58/60, 14 recovered, 1 lost [I-SUP-E13a] (C). Structural checker: 10/10 probes, 0 of 59 valid statements blocked [I-SUP-E13b] (D).
- **Not established.** Downstream SQL correctness: these are table-discovery results, and the 8-case live comparison is not distinguishable [I-SUP-E13d]. The text block describing joins gave no accuracy gain when removed (11/18 against 11/18) at 37.4% more prompt tokens [I-E5].
- **Failure modes.** Expansion is expensive and mostly irrelevant: +952 mean tokens, irrelevant share 0.89 [I-SUP-E13a]. A relationship absent from the constraints is invisible. Connectivity is not relevance; a declared key does not guarantee the right grain. The heuristic `fanout_risk` advisory also fires on valid statements.
- **Improvement.** A per-candidate relevance test on expansions; adjudicating the advisories; routing so that requests that do not need joins skip expansion (proposal only).

### 3. Institutional knowledge construction (ADR-05, ADR-06, ADR-18, ADR-19, ADR-23)

- **Why.** Institutions ask similar questions. Raw history is large and unverified; a compact, independently verified pack can be read-only online.
- **Alternatives.** Index the raw 10,490 cases; LLM-assisted distillation; admit knowledge from user confirmations (rejected: confirmation records intent, not correctness).
- **Implementation.** `scripts/build_knowledge.py` calls `knowledge/construct/`: sqlglot AST analysis (exact, concrete and abstract signatures), 63 intents giving 86 patterns with 228 representatives, a pandas oracle against PostgreSQL on four data conditions with typed parameters and SQL mutants, 28 recipes and 12 playbooks through a recurrence filter, a hash-checked pack. No model call.
- **Cost.** About 45 to 47 s per build on one CPU; two builds are byte-identical [F-K11, C-P02]. The pack is 672,593 bytes against about 7.2 MB for the raw index [F-K06, I-E6A].
- **Evidence.** Counts (D): 192 entries (86 patterns, 66 templates, 28 recipes, 12 playbooks) [F-K06]; 82 candidates verified, 66 accepted [F-K07]; 221 of 283 applicable mutants detected [F-K08]. Held-out comparison with raw Q&A: 54.6 times fewer entries, about twice as fast [I-E6A] (C, a different campaign).
- **Not established.** That compression is useful: it is entry-count compression only. That the oracle and the statement do not share a misreading: only 22 intents are verifiable. The 192 knowledge entries are not the 192 evaluation cases of the held-out campaigns; they are different things.
- **Failure modes.** A recurring but wrong statement in the source is kept; 62 of 283 mutants go undetected; pack integrity is a hash chain, not a signature.
- **Improvement.** Human review of each new template; signed packs and rollback; a metric for the share of real requests answered by reuse.

### 4. Verified executable reuse (ADR-15, ADR-16, ADR-17)

- **Why.** Some computations repeat exactly; a verified statement should not depend on a fresh model write.
- **Alternatives.** Always generate; permissive semantic matching; caching results or approvals; user-driven caching.
- **Implementation.** `knowledge/reuse.py` and `experience/xparam.py`: match the analyst's own words (never the model's rewording) exactly (L1) or with typed slots (L2); six gates (domain, permissions now, schema and documentation digests, AST differs only in slot literals, no ambiguity); a reused statement goes through the same static checks, a **new** approval, fresh execution and fresh verification. It is not a result cache.
- **Cost.** Sub-millisecond matching over 66 templates: 0.568 ms mean, 3.193 ms maximum [I-SUP-E14a]. Break-even eligible share for model calls and tokens is zero; for wall time 0.0056% at the mean match time and 0.0315% at the maximum [I-SUP-E14d]. The matrix rests on 4 eligible hits (2 exact, 2 typed-parameter).
- **Evidence.** All 66 templates usable and equal to the reference after the correction [C-T01, C-T02, I-CONF-A1]. Paired live experiment on 10 recurring-request controls: 4 of 4 eligible hits correct, 0 of 6 false reuse; per hit model calls 2.0 to 1.0, prompt tokens −42.1%, processing time −32.6% (20.97 s against 31.11 s) [I-SUP-E14b] (C, four hits, shared host). Offline: 66/66 exact matches, 66/66 refusals under each of three environment changes [I-SUP-E14a] (D).
- **Not established.** The natural recurrence rate in any real workload (unknown); the workload projection [I-SUP-E14c] is arithmetic, not a measurement. Paraphrase reuse: by design 0 of 19 paraphrases were reused [I-E6C-safety].
- **Failure modes.** Narrow coverage (66 templates, literal wording); a template whose verified wording means something else to an analyst; a stale digest silently disables reuse (safe, but invisible).
- **Improvement.** A semantic matcher with its own verification; template coverage grown by reviewed offline builds.

### 5. Typed consultation and bounded turns (ADR-11, ADR-12, ADR-14, ADR-21)

- **Why.** Objectives are incomplete; the system must ask, record and revise, and must not be unbounded.
- **Alternatives.** Conversational RAG; unrestricted tool use (ReAct); a model-written profiling query.
- **Implementation.** `consultation/controller.py` (`Consultation`): per turn, refresh the catalogue fingerprint, gather context, take **one typed decision** (reply, ask, retrieve, recommend, specify, extract, lookup, profile, guide) as strict JSON through `ModelGateway`, then act. Profiling is built by code. At most 4 model calls, 6 retrieval operations and 1 repair; a 240 s deadline.
- **Cost.** 2.1 times the calls and 4.0 times the prompt tokens of direct SQL on 20 held-out SQL requests [I-E2] (directional at this size); 2.26 times the prompt tokens and 2.7 times the wall time of direct validated SQL on 40 extraction requests [I-SUP-E11a].
- **Evidence.** Every generative request of the three held-out campaigns returned: 297, 134 and 274 requests, none failed or timed out [I-R01, I-CONF-R01, I-SUP-R01]. Wrong datasets published: 3 against 7 on 20 requests, directional at this size [I-E2]; forced SQL on non-SQL requests 0/5 against 3/5 [I-E3] (C, small samples; the first two comparisons were measured on the first candidate, not on v2.0.0).
- **Not established.** An accuracy benefit on single-shot extraction. Three scoring tiers, all with 40 attempts in the denominator: strict 6/40 against 2/40; relaxed computational 32/40 each (not distinguishable, not equivalent); counting CORR-01 as a failure 32/40 against 27/40, untested [I-SUP-E11a]. A tool-equipped conversation without a repair loop ran governed profiling on 24 of 30 consultation cases against 2 of 30, at lower cost and with 0 forced dataset statements in either arm; reply quality was not graded [I-SUP-E15b].
- **Failure modes.** The model picks the wrong action; a needed action is missing from the closed set; a long useful reply is cut at the deadline; the HTTP request of an abandoned turn still runs to its own timeout.
- **Improvement.** Adaptive paths that skip the typed layer where it is not shown to help (proposal, [future design](WEAKNESSES_AND_FUTURE_DESIGN.md)); cancellable requests.

### 6. Versioned analytical state (ADR-13)

- **Why.** A changed requirement must void the artifacts that depended on it.
- **Alternatives.** Conversation history alone.
- **Implementation.** `consultant/workspace.py` (`Workspace`): an objective, a versioned specification and ten artifact kinds with an explicit dependency table; a change marks dependents stale, they stay in history and can never be approved, exported or used. Approvals are never persisted. [Diagram 6](../../figures/architecture/README.md).
- **Cost.** Negligible; state to manage; persisted only when a state directory is given.
- **Evidence.** History-only state presented stale artifacts as current in 2 of 4 live revision cases, versioned state in 0; in the deterministic replay 3 against 0 [I-SUP-E15c] (C, four cases; D). Nothing stale executed in either arm, because both kept the same outer safety boundary.
- **Not established.** Value at scale or across sessions: four live cases; state is process-local with no durable store.
- **Failure modes.** A change the model does not express as a new specification is not detected as one.
- **Improvement.** A durable shared store with expiry; approvals kept single-use and short-lived.

### 7. Governed analytical computation (ADR-20, ADR-22)

- **Why.** A plausible wrong population passes every structural check; nothing may run unseen.
- **Alternatives.** Execute model SQL directly; filter or trim results after the fact (rejected: nothing is ever added to or removed from a result).
- **Implementation.** `consultation/sqlcheck.py` (names, declared joins, cartesian joins, integer division, parallel keys, fan-out advisories), `consultation/contract.py` (the agreed key, feature and target columns), one bounded repair, `qa/session.py` (approval bound to SQL, schema fingerprint, principal, session and specification digest; single use; 600 s), read-only execution under the principal's grant with a row cap and statement timeout, `consultation/verify.py` (per-property report; semantic fidelity is always `unestablished`), export with provenance.
- **Cost.** A flat 71 to 82 ms of governance at 10,000 to 1,000,000 rows [I-E8]; verification under 4.1 ms P95 at 1,000,000 rows.
- **Evidence.** The result-column reader equals PostgreSQL on 10,033 of 10,033 reference statements [C-J01] (D). Checker: 0 of 59 valid statements blocked, 1 of 75 semantic mutants blocked [I-SUP-E13b] (D): **structural validity, not semantic correctness**. Reliability controls 8/8 [I-E10].
- **Not established.** Semantic correctness of any delivered dataset. No accuracy gain from the static checks was established (none were withheld or wrongly rejected on extraction). The live precision of the advisories was not adjudicated.
- **Failure modes.** A wrong population passes. **CORR-01** (a key column also listed as a feature is requested twice) is a documented limitation of v2.0.0, corrected in 2.0.1: duplicated key columns on 5 of 35 typed deliveries, 0 of 40 on the direct path [I-SUP-E11a, I-CONF-C3]. No authenticated identity; the principal is configuration.
- **Improvement.** An identity provider mapped to database roles; durable audit.

### 8. Experience references (ADR-07, ADR-08, ADR-09, ADR-10), optional, off by default

- **Why.** Recipes and playbooks might improve reasoning on partially specified or exploratory requests.
- **Alternatives.** Schema-only reasoning (the default now).
- **Implementation.** `knowledge/service.py`: BM25 over entries under an explicit `ReferencePolicy` (floors, a 1.4 margin), at most one recipe, playbook and pattern within 900 tokens, grounded against the scope; graph-validated schema expansion.
- **Cost.** 0.1 to 1 ms of retrieval; up to 900 prompt tokens (+17% prompt tokens measured on 12 confirmation cases [I-CONF-B1]).
- **Evidence.** Selection quality improved on development material (off-domain requests receiving a reference 12/12 to 0/12) [C-S02]; on 12 new cases leaks fell to 0/2 live.
- **Not established.** Any downstream benefit: SQL match 0/2 against 0/2 [I-CONF-B1]. That is why references are **off by default**.
- **Failure modes.** A neighbouring topic's recipe displaces a required table; an irrelevant playbook matches through generic words.
- **Improvement.** A relevance test per candidate; evaluate with enabled and disabled arms on a larger set (the switch exists for exactly that comparison).

## Reading this page critically

The pattern across the cards is deliberate: the **deterministic mechanisms** (budgeted retrieval, the relational graph, approval binding, verified reuse, versioned state, deadlines) are justified by tests, algorithmic cost and, where it exists, held-out evidence; the **model-dependent behaviours** are reported as measurements with their denominators. Where a layer did not show an accuracy benefit over a simpler one, this page says so, and the [future design](WEAKNESSES_AND_FUTURE_DESIGN.md) takes those results as its starting point rather than defending the current architecture.
