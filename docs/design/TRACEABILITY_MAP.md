# Requirements, design and evidence: a traceability map

Three tables, read left to right: a **requirement** leads to a **design response** (a mechanism and where it lives), which is justified by **decisions** (`ADR-nn`, [the register](../ARCHITECTURE_DECISIONS.md)) and **evidence** (claim ids, [the matrix](../evidence/FINAL_CLAIMS.md)), and each row ends with what the evidence does **not** establish. Nothing here is a new claim: the rows restate the register and the matrix, and `python evaluation/tools/check_docs.py` verifies that every id cited exists.

**Evidence labels.** `req` a hard constraint; `D` deterministic (code and tests, not a rate); `M` a measurement of the mechanism itself; `C` a comparison on cases (live or held-out), with its sample size in the claim; `dev` exposed development material (in-sample, never held-out evidence).
**Candidates.** `7249200` is the first independently evaluated candidate (rows `I-*`); `8c01879` is the corrected build released as v2.0.0, confirmed in a separate campaign (`I-CONF-*`); the supplementary study (`I-SUP-*`) ran against v2.0.0 with no code change. The three campaigns are never pooled.

## 1. Requirements to design

| Req | Requirement | Design response | Where | Decisions |
|---|---|---|---|---|
| **REQ-1** | A 100-table, 950-column catalogue (26,660 tokens) must fit a 13,384-token input | Retrieval-first context under a 4,000-token budget, pinned tables, the model's own retrieve queries | `retrieval/context.py`, `m20/context.py`, `consultation/progressive.py` | ADR-01, ADR-02, ADR-04, ADR-09 |
| **REQ-2** | Joins follow declared keys; feasibility is computed, not claimed | A relational graph over declared foreign keys; computed feasibility; declared-join static checks | `retrieval/relgraph.py`, `consultation/spec.py`, `consultation/sqlcheck.py` | ADR-03, ADR-10 |
| **REQ-3** | Objectives are incomplete: ask, record, revise | Typed decisions, a versioned specification, application-built profiling | `consultation/controller.py`, `consultant/workspace.py` | ADR-11, ADR-12, ADR-13, ADR-14 |
| **REQ-4** | Reuse institutional knowledge without trusting it blindly | An offline, model-free construction with independent verification; a read-only pack; optional references | `knowledge/construct/`, `knowledge/repository.py`, `knowledge/service.py` | ADR-05 to ADR-10, ADR-17 to ADR-19, ADR-23 |
| **REQ-5** | A repeated computation should not depend on a fresh model write | Verified executable reuse (L1 exact, L2 typed), gated, re-approved, re-executed | `knowledge/reuse.py`, `experience/xparam.py` | ADR-15, ADR-16, ADR-17 |
| **REQ-6** | Nothing runs unseen; a plausible wrong population must not pass as established | Approval bound to the statement, read-only execution, an output contract, per-property verification with semantic fidelity always `unestablished` | `qa/session.py`, `consultation/contract.py`, `consultation/verify.py` | ADR-20, ADR-22 |
| **REQ-7** | Every turn ends, on a slow shared model server | A 240 s turn clock, 4 model calls, 6 retrieval operations, 1 repair | `consultation/gateway.py`, `consultation/controller.py` | ADR-21 |
| **REQ-8** | A principal sees and affects only what its grants allow | Scope recomputed from the live catalogue each step; redaction; grounding of references against scope | `retrieval/docs.py`, `qa/authorization.py`, `qa/engine.py` | ADR-10, ADR-20 |
| **REQ-9** | Construction is reproducible and auditable | Deterministic build, entry digests, a manifest hash checked on load | `scripts/build_knowledge.py`, `knowledge/repository.py` | ADR-06, ADR-18, ADR-19 |
| **REQ-10** | Claims are measured, labelled and never pooled across candidates | An evidence matrix with a checker; three separate independent campaigns | `evaluation/tools/final_claims.py` | all |

## 2. Design to evidence, requirement by requirement

| Req | Evidence that supports the response | Class | Not established |
|---|---|:-:|---|
| **REQ-1** | Window arithmetic; retrieval median 6.2 to 218.9 ms from 100 to 5,000 tables with context near 2.5K tokens [I-E7]; clause loop lowered recall 0.4257 to 0.3714 and is off [I-E1]; held-out pack mean 2,846 tokens against 26,660 [I-SUP-E12b] | req, M, C | A head-to-head with the full catalogue (it never fits). Required tables were all present on the first message in only about 41 to 43% of 350 development scenarios [C-R01, I-E1]. Dense retrieval on a large, loosely documented catalogue |
| **REQ-2** | Graph services raise held-out pipeline coverage 0.7614 to 0.9432 (16:0, p = 3.1e-5) [I-SUP-E12a, I-SUP-E12b]; discovery 46/60 to 58/60 [I-SUP-E13a]; 0 of 59 valid statements blocked, 10/10 probes [I-SUP-E13b] | C, D | Downstream SQL correctness (8 live cases not distinguishable) [I-SUP-E13d]; the text block gave no gain (11/18 against 11/18, +37.4% prompt tokens) [I-E5]; irrelevant expansion share 0.89 and +952 tokens [I-SUP-E13a] |
| **REQ-3** | Wrong datasets published 3 against 7; forced SQL 0/5 against 3/5 [I-E2, I-E3]; multi-turn, 8 cases [I-CONF-C2]; stale artifacts as current 2 of 4 (history) against 0 (versioned) [I-SUP-E15c] | C | Accuracy on single-shot extraction (three tiers, [I-SUP-E11a]); an advantage over a tool-equipped conversation (0 forced statements in either arm, profiling 24/30 against 2/30, replies not graded) [I-SUP-E15b]; exploratory quality [I-E4] |
| **REQ-4** | 192 entries from 10,490 cases [F-K06]; 66 of 82 templates accepted [F-K07]; 221 of 283 mutants detected [F-K08]; 54.6 times fewer entries than raw Q&A [I-E6A]; deterministic rebuild [F-K11, C-P02] | D, M, C | That compression is useful; any benefit of references (SQL 0/2 against 0/2 at +17% prompt tokens) [I-CONF-B1]; coverage beyond 22 verifiable intents |
| **REQ-5** | 66/66 usable [C-T01, I-CONF-A1]; 4/4 live hits correct, 0/6 false reuse, per hit calls −50%, prompt tokens −42.1%, time −32.6% [I-SUP-E14b]; 66/66 offline matches and refusals [I-SUP-E14a]; safety probes [I-E6C-safety] | D, C | The natural recurrence rate (unknown); workload projections [I-SUP-E14c, I-SUP-E14d] are arithmetic, not measurements |
| **REQ-6** | Governance overhead flat at 71 to 82 ms to 1,000,000 rows [I-E8]; result-column reader exact on 10,033 of 10,033 statements [C-J01]; reliability controls 8/8 [I-E10] | D, M | Semantic fidelity of any dataset; static checks withheld nothing and gained nothing on 40 extraction statements [I-SUP-E11b]; CORR-01 (duplicated key columns on 5 of 35 typed deliveries) [I-SUP-E11a, I-CONF-C3] |
| **REQ-7** | Every request returned across the three campaigns [I-R01, I-CONF-R01, I-SUP-R01]; reliability confirmed [I-CONF-E1]; live concurrency to four sessions [I-E9L] | D, M | Capacity above four concurrent sessions; latency on dedicated hardware (all runs shared GPUs) |
| **REQ-8** | Restricted-principal behaviour covered by tests; authorization probe [I-CONF-E1]; 0 scope leaks in graph discovery [I-SUP-E13a] | D | Authenticated identity: the principal is configuration |
| **REQ-9** | Two builds byte-identical; entry digests; manifest hash [F-K11, C-P01, C-P02] | D | Pack authenticity: a hash chain, not a signature |
| **REQ-10** | 111 evidence rows, `final_claims.py --check`; three campaigns of 297, 134 and 274 requests [I-R01, I-CONF-R01, I-SUP-R01] | D | Human review of cases: constructed, validated and scored by an automated, model-based process |

## 3. The 23 decisions and their evidence

| ADR | Decision | Selected | Evidence (claim ids) | Class |
|---|---|---|---|:-:|
| 01 | Retrieval-first against full-schema context | retrieval under a budget | I-E7, I-E1, C-X01, I-SUP-E12b | req, M, D |
| 02 | BM25 against BM25F and dense | BM25 default; BM25F selectable; dense not shipped | I-E1, I-E1M, I-SUP-E12a, I-SUP-E12b, I-SUP-E12c | C |
| 03 | Explicit PK/FK grounding against schema-only | declared-key graph | I-E5, I-CONF-D1, I-SUP-E13a, I-SUP-E13b, I-SUP-E13d | C, D |
| 04 | Single-shot against progressive retrieval | model-directed progressive; clause loop off | I-E1, C-R01, I-CONF-D2 | C (dev) |
| 05 | Compact knowledge against raw Q&A | 192-entry pack | F-K06, I-E6A, F-K09, F-K10 | M, C |
| 06 | Deterministic against LLM-assisted construction | no model call | F-K11, C-P02 | D |
| 07 | Experience references against schema-only | opt-in | I-E6B, I-CONF-B1, I-CONF-B2, F-L01, F-L02, F-L03 | C |
| 08 | Reference selection policy | floors and margin | C-S01, C-S02, C-S03, C-S04, C-S05, F-R02, F-R03 | dev |
| 09 | Reference context budget | 900 tokens | none (a default, untuned) | default |
| 10 | Graph-validated expansion | accept only scoped, permitted, connected tables | F-L03, I-SUP-E13a | D, C |
| 11 | Structured consultation against conversational RAG | typed consultation | I-E2, I-E3, I-E4, I-CONF-C1, I-CONF-C2, I-SUP-E15a, I-SUP-E15b | C (mixed) |
| 12 | Typed orchestration against unrestricted ReAct | nine actions, strict JSON | I-E10, I-CONF-R01, I-SUP-E11a, I-SUP-R01 | D, C |
| 13 | Versioned workspace against history alone | versioned workspace | I-CONF-C2, I-SUP-E15c | D, C |
| 14 | Application-built against model-generated profiling | application-built | F-L09, I-CONF-C2, I-SUP-E15b | D, C |
| 15 | Trusted executable reuse against fresh generation | L1 and L2 reuse | C-T01, C-T02, I-E6C-live, I-CONF-A3, I-SUP-E14a, I-SUP-E14b, I-SUP-E14c, I-SUP-E14d | C, D |
| 16 | Literal against permissive matching | literal | I-E6C-safety, I-CONF-A2, I-SUP-E14a | D |
| 17 | Independent admission against user-driven caching | offline admission only | I-E10 | D |
| 18 | Independent oracle against execution success | pandas oracle | F-K07, C-T02 | D |
| 19 | Perturbed-data and parameter-variant verification | four conditions, variants, mutants | F-K08, I-E10M | D, M |
| 20 | Governed execution and per-property verification | approval-bound, read-only | I-E8, I-E10, I-O1, I-CONF-E1, I-SUP-E13b | D, M |
| 21 | Processing deadlines and bounded reasoning | 240 s, 4 calls, 6 retrievals, 1 repair | I-E10, I-E9L, I-CONF-E1, F-L11, I-SUP-R01 | D, M |
| 22 | Output contract of an agreed specification | contract from the specification | C-J01, C-J02, C-L01, I-CONF-C3, I-SUP-E11a, I-SUP-L01 | D, C |
| 23 | Scope-aware source-column resolution | per-SELECT resolution | C-P01, C-T01, F-K07 | D |

## How to use this map

- **In an interview.** Pick a requirement, state the design response, then say what the evidence shows and, in the same breath, what it does not. The right-hand column of table 2 is where a reviewer will push.
- **To check a number.** Find the claim id in the [matrix](../evidence/FINAL_CLAIMS.md) (it carries the workload, comparator, metric, limitation and the command that reproduces it).
- **To follow a decision.** Open the decision in the [register](../ARCHITECTURE_DECISIONS.md): it lists the alternatives, the mechanism, the cost, the failure modes and when an alternative would be preferable.
