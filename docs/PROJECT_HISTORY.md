# Project history: earlier milestones

QueryAlchemist was built in stages before the consultant in this repository took its current form. Four earlier milestones produced results that are often quoted about the project. They are recorded here with their setup, baseline and limits, so they are not mistaken for results of the released application.

**These records are not in this repository.** The commits and result files named below belong to the private development repository and cannot be checked from here. The numbers are as the maintainer's own audit of those records reports them. Nothing on this page is a property of v1.2.1 or v1.3.0; for the released application, see the [evaluation register](evidence/EVALUATION_REGISTER.md) and the [question-bank evaluation](evaluation/QUESTION_BANK_EVALUATION_V130.md).

| Milestone | What changed | Setup and baseline | Result | Limits | In the released application? |
| --- | --- | --- | --- | --- | --- |
| M4: deterministic-first orchestration | The application, not the model, handles state transitions, policy decisions and tool dispatch; the model is called only for semantic steps | 25 scripted multi-turn scenarios (40 turns), against the earlier model-driven decision loop | LLM calls per turn 6.1 to 2.5 (-59%); prompt tokens 560,262 to 168,829 (-70%); completion 20/25 to 23/25; P50 turn latency 28.2 s to 24.0 s | scripted scenarios; earlier code | the principle is kept (typed actions, deterministic control); the figures are not re-measured |
| M6-A: typed analytical intent contract | A typed contract (population, grain, measures, filters, time conditions) between the request and SQL generation | about 300 text-to-SQL questions, against direct generation from the same request | correct SQL 121/300 (40.3%) to 156/299 (52.2%), about +29% relative on the 299 paired questions; generation and validation failures 49 to 20 (-59%); LLM calls per task 2.07 to 3.04 | an earlier pipeline; more calls per task; not comparable with the v1.3.0 evaluation, where the consultant delivered fewer correct datasets than direct SQL | evolved into the versioned intent contracts and typed plans |
| M8-B: verified-experience reuse | A previously verified analytical structure is reused, with parameter binding, near-miss rejection and authorization checks, instead of rerunning the full pipeline | eligible repeated requests, against the full pipeline (medians, excluding the human approval wait) | exact repeats 25.16 s to 0.19 s; value changes 22.03 s to 0.13 s; parameter variations 26.03 s to 0.21 s; modifications 38.41 s to 1.07 s; LLM calls on exact repeats 4.05 to 0.03; warm exact lookup P95 3.982 ms at 100,000 records; 0 of 400 hostile bindings reached the binding stage | repeats only; modification repeats stay above 1 s | no: the reuse cache is not part of the released application |
| M9-P3-PREP.2: schema retrieval at scale | Field-aware BM25F retrieval with metadata preferences and graph-aware reranking (foreign keys, hub damping) | a 5,000-table synthetic catalogue; Recall@8 against the earlier retriever | adversarial regression split (exposed during development) 59.03% to 74.86% (+26.8% relative); adversarial held-out 72.56% to 79.89% (+10.1%); standard held-out 74.89% to 79.67% (+6.4%); retrieval P95 55.18 ms | the +26.8% is on the exposed split; most of the gain came from metadata preferences, graph reranking added little; a later live SQL experiment showed no end-to-end accuracy gain | no: the released application uses the full authorized catalogue ([ADR-0007](adr/0007-context-full-schema-default.md)) |

## How these relate to the released design

- **Kept:** deterministic control around a model that proposes typed actions (M4), and a typed contract between the request and the SQL (M6-A), now versioned and approval-bound.
- **Not kept:** the reuse cache (M8-B) and the retrieval pipeline (M9). The schemas of this domain fit the model's window, and retrieval did not improve end-to-end accuracy ([ADR-0007](adr/0007-context-full-schema-default.md)).
- **Superseded as evidence:** the released consultant is measured in the [question-bank evaluation](evaluation/QUESTION_BANK_EVALUATION_V130.md), where it delivered fewer correct datasets than the same model writing SQL directly. The M6-A improvement was against a different baseline and pipeline and does not carry over.


## After v1.3.0: the architectural recovery and the final candidate

The v1.x consultant had narrowed the project to a seven-table sample and dropped runtime retrieval, the relationship graph and verified-experience reuse. In the recovery the original 100-table database became the target again, and those components were restored:

| Stage | Commit | What it added | Record |
| --- | --- | --- | --- |
| 1 | `92f43b2` | original-database identity and loader, retrieval-first context (BM25/BM25F, PK/FK graph, scope) | `docs/RETRIEVAL_FIRST_CONTEXT.md` |
| 2 | `8378677` | consultation controller, governed model SQL with static checks, per-property verification, M8-B reuse, Streamlit page | `docs/CONSULTATION.md` |
| 3A | `c5a41ff` | live qualification with the deployed model; review findings closed | `docs/LIVE_QUALIFICATION_STAGE3A.md` |
| final | `7249200` | institutional knowledge (offline build, independent verification, read-only pack), experience RAG, deadline, profiling | `docs/SYSTEM_DESIGN.md`, `docs/LIVE_QUALIFICATION_FINAL.md` |

**What this changes in the table above.**
- **M8-B (reuse)** is restored in a stricter form: admission only by an offline authority after independent verification, and reuse only on literal wording.
- **M9-P3 (retrieval)** is restored as plain BM25 with BM25F selectable. The 5,000-table catalogue results are not restated for this database.
- **The "Not kept" reasoning above belongs to v1.x.** The original database's catalogue does not fit the model's window.

### The independent evaluation and the release correction (2026-12-26 and 27)
The frozen candidate `7249200` was evaluated independently (297 live requests on 56 new sealed cases, plus offline suites and scale measurements). The result was mixed and is reported as such: fewer wrong publications and no forced SQL on non-SQL requests, equal cold accuracy, no benefit of experience references, a regression from the deterministic clause loop, and a metadata defect that made 15 of 66 verified templates unusable. A bounded correction pass followed (no new architecture): scope-aware source-column resolution and a rebuilt pack, opt-in references with a recalibrated selection policy, the clause loop off by default, an output contract for agreed specifications, required tables pinned in place, and a bare client timeout handled as a provider timeout. The corrected build is `release/correction` (`8c01879`, pack `15a41e58…`). It was then independently confirmed in a separate campaign (134 live requests on 36 new cases): 66 of 66 templates usable, a tie on strict match with fewer wrong publications, references still without a demonstrated benefit (so opt-in), and one minor contract bug, `CORR-01`, left unfixed because fixing it would change the confirmed build. It was released as v2.0.0 on 2026-12-27. See [evidence/RELEASE_CORRECTION.md](evidence/RELEASE_CORRECTION.md).

