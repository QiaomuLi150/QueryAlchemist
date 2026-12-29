<sub>QUERYALCHEMIST ENGINEERING SERIES · PART 2 OF 5</sub>

# Enterprise-Scale Knowledge Discovery: Schema Retrieval, Relationship Grounding and Context Budgets

*When the catalogue no longer fits the prompt, how does a consultant find the right tables, connect them correctly, and know what it has not found?*

<sub>About 7 min read · [All articles](README.md) · [Evidence matrix](../evidence/FINAL_CLAIMS.md) · [System design](../SYSTEM_DESIGN.md)</sub>

<table><tr><td>

**In short**

- **The catalogue does not fit.** 100 tables render to 26,660 tokens; a request may carry 13,384, so retrieval-first context is a necessity, not an optimisation. [More](#the-problem)
- **Plain BM25, declared keys only, bounded progressive retrieval.** BM25F was not better on this catalogue; the graph decides joins and feasibility; specification tables are pinned so they survive the budget. [More](#the-design)
- **Retrieval is the weak link.** A vague first message yields all required tables in about 41% of development scenarios offline and 27% live; the insufficiency flag is barely better than chance. [More](#results)

</td></tr></table>

> [!NOTE]
> **Evidence note.** Values come from earlier stages of this system on the same original database (Stages 1 to 3A; claim ids `R-*`) and from offline diagnostics of the final candidate (`F-R*`). Its metadata scaling and its held-out retrieval recall come from the held-out evaluation [I-E7], [I-E1] (see the limitations), and a later held-out study of v2.0.0 compared rankers and graph services directly (see the results). Private development work on catalogues of up to 5,000 invented tables is design history and is not restated as evidence.

## The problem

The original database has 100 tables in ten consumer-credit domains, with 950 columns and 140 declared foreign keys. Rendered with introductions, column descriptions and keys, the whole catalogue is 26,660 tokens [R-05]. The served model's window is 16,384 tokens, and after reserving 3,000 for the reply a request may carry 13,384. The earlier version of this project defaulted to the full schema because its target was seven tables; on this database that option does not exist.

## Requirements

Three requirements follow from those numbers:
- **Retrieval must find what a vague objective needs.** Analysts do not name tables.
- **Joins must be real.** Similar column names are not relationships.
- **The system must know when it has not found enough**, and do something bounded about it.

## Alternatives

| Question | Options | Chosen |
| --- | --- | --- |
| Ranking | dense + BM25 hybrid with reranker (earlier private default); field-aware BM25F with consumer-credit aliases; plain BM25 with aliases | plain BM25 (BM25F selectable) |
| Joins | model infers from names; declared PK/FK graph | declared keys only |
| Coverage | one retrieval; agent loop; bounded deterministic loop + model-directed `retrieve` | bounded loop + one action |
| Budget | whole catalogue; nominal budget with recorded fallback | 4,000 tokens, with specification pinning taking precedence; fallback only if the whole catalogue fits (it never does here) |
| Experience | none; recipes add tables freely; recipes add graph-validated tables | opt-in graph-validated expansion |

## The design

**Context pack.** `ContextService.retrieve` ranks tables by BM25 over introductions and column names, with consumer-credit aliases expanded at query time ("borrower" → consumer, "DTI" → debt, income, ratio). It then:
- adds bridge tables on declared paths between anchors;
- shows documented meanings only for matched columns;
- reports `sufficient` and the reasons it may not be: unmatched terms, disconnected anchors, budget.

The pack carries fingerprints of the catalogue, the principal's scope and the graph, so any reuse can tell whether it was built from the same thing.

**Scope first.** Everything is computed over the principal's authorised catalogue. A table outside the scope is not indexed, scored, rendered or named, and the bare names of denied columns are masked in state and guidance as well.

**Graph.** `RelationalGraph` holds only declared constraints. It gives join paths with key pairs, bridge tables, fan-out notes for parent-to-child joins, and ambiguity for parallel keys. Feasibility of a specification is computed from it:
- **unsupported** if a source column is missing or no declared path connects the tables;
- **conditional** if, for example, a time requirement has no date column;
- **feasible** otherwise.

**Progressive retrieval.** Within six provider calls, `ProgressiveRetriever.gather`:
- retrieves the sub-questions the model itself asked for (the deterministic split of the objective into clauses that earlier versions also ran is **off by default**: it lowered complete-context recall from 0.4257 to 0.3714 in the held-out run [I-E1]);
- adds tables the conversation already uses (pinned in place, so budget pressure drops weaker tables first, never these);
- expands along the graph for the reported insufficiency.

It always reports a stop reason. The model can also ask for more with a `retrieve` action, which code validates against the scope.

**Experience-guided expansion (off by default).** When experience references are enabled, a retrieved recipe lists tables its topic usually needs. A table is added only if:
- it is in the scope;
- a column the recipe relies on is permitted;
- the graph connects it to the selected anchors.

Every acceptance and rejection is recorded with its reason ([Article 3](03_institutional_experience_and_trusted_reuse.md)).

## Results

![Retrieval and context cost](../../figures/final/fig_f4_retrieval_context_cost.png)

**Figure 1. Schema retrieval (offline and live) and context cost.** *Measured; earlier stages of this system on the original database.* (a) Table retrieval by workload; solid bars are offline Stage 1 measurements, the hatched bar is the live Stage 3A run. (b) Tokens of the catalogue part of one request: the retrieval-first budget against the whole catalogue in the same format. Source: `evaluation/receipts/final_milestone/recovery_stage_summaries.json` (transcribed from docs/RETRIEVAL_FIRST_CONTEXT.md, docs/CONSULTATION.md, docs/LIVE_QUALIFICATION_STAGE3A.md).

| Workload | Measure | Value | Claim |
| --- | --- | --- | --- |
| Dataset A as written (questions name their tables) | table recall, BM25F / BM25 | 99.93% / 99.91% | R-01 |
| Dataset A single-table, names removed (4,911) | table recall, BM25F / BM25 | 90.1% / 93.8% | R-02 |
| 350 development first messages | all required tables / share of required | 41.4% / 74.7% | R-03 |
| same | insufficiency flag precision / recall | 55.6% / 52.9% | R-04 |
| same | all required tables, deterministic loop vs single | 40.0% vs 41.1% | R-04 |
| 22 live development scenarios | all required tables (single / loop / model-directed) | 27% / 27% / 27%; model retrieved in 1 of 22 | R-06 |

**How to read them.**
- The first row shows grounding, not discovery: those questions name their tables.
- The realistic case is a vague first message. One retrieval finds about three quarters of the required tables and all of them in about four scenarios in ten.
- The deterministic loop adds bookkeeping, not recall.
- The flag is the weak signal the controller acts on, and it is weak.

On the context-cost side, the nominal budget is 4,000 tokens for the catalogue part; the whole catalogue would be 26,660 [R-05]. The corrected build prioritizes required specification tables, so a pinned pack can exceed the nominal budget [C-X01]; the model request still has its own overall context limit.

**Experience retrieval, offline (final candidate).**
- The own-topic recipe is the top retrieval for 477 of 490 construction first messages [F-R01]. This is in-sample: those topics built the recipes.
- The offer rule (floor 18, margin 1.4) offers the own-topic recipe for 360 of 410 messages, and a neighbouring recipe for 2 of 80 messages whose own recipe was removed. The earlier rule (floor 12, no margin) gave 65 of 80 [F-R02].

![Offer rule](../../figures/final/fig_f5b_recipe_offer_rule.png)

**Figure 2. Recipe offer rule: own-topic offers against neighbouring offers.** *Measured offline, construction messages of non-hold-out topics.* Each line is one score floor; the marker shape gives the margin; the circled point is the selected rule (floor 18, margin 1.4). Source: `evaluation/receipts/final_milestone/experience_retrieval_diagnostics.json`.

**Held-out, v2.0.0 (a separate study, [Article 5](05_evaluating_architectural_complexity.md)).** On 88 held-out requests the retrieved pack was complete for 76.14% of requests with BM25 alone and 94.32% with the graph services of the shipped pipeline (16 discordant requests in favour, none against) [I-SUP-E12a], [I-SUP-E12b]. In a separate 60-case experiment with no model call, graph assistance raised complete required-table coverage from 46/60 to 58/60, at +952 mean context tokens [I-SUP-E13a]. These measure table discovery, not downstream SQL correctness.

**Live, out of coverage.** On eight held-out scenarios, references did not change coverage: all required tables 4/8 in both arms [F-L01]. In one run a neighbouring recipe's accepted expansion displaced a required table from the first decision's context. The model's own retrieve step restored it [F-L03].

## Trade-offs

- **BM25 against dense retrieval.** It is deterministic and offline, with no embedding service, and the cost is paraphrase recall. A later held-out study compared dense and hybrid retrieval on this database. With graph services on, neither was distinguishable from the shipped BM25 pipeline (dense 2:0, p = 0.50; hybrid 1:0, p = 1.0, at +15.7% tokens); without the graph, hybrid beat BM25 (9:0, p = 0.0039) [I-SUP-E12b]. The graph was the larger measured contribution to pack completeness; this does not prove ranker equivalence. Dense and hybrid were evaluator-only, not runtime options.
- **Declared keys only.** Relationships that exist in the data but not in the constraints are invisible. The gain is that undeclared and cartesian joins are defects the checks can stop.
- **Bounded loops.** A turn never spends more than six retrieval operations, so a hard objective can end with an honest "insufficient" rather than more searching.
- **Graph-validated expansion.** It checks existence and connectivity, not relevance.

## Failure analysis

- **Vocabulary gaps.** Analysts' words for a concept differ from the documentation, so the anchor is missed and the model may ask instead of retrieving.
- **Budget displacement.** Adding tables, whether a recipe's or a bridge, can push a relevant table out under the 4,000-token budget. In the evaluated build a table a specification needed, retrieved only as a neighbour, could be dropped when another needed table was included, and the turn refused (8 of 350 development scenarios); required tables are now pinned in place first (0 of 350), at the price of 7 packs exceeding the nominal budget [C-X01].
- **Parallel keys.** Two foreign keys between the same tables make a join ambiguous. The checks report an advisory and keep `relationship_validity` unestablished.

## Reproduce

```
export QA_ORIGINAL_ASSETS_DIR=/path/to/evaluation/assets
python evaluation/tools/retrieval_diagnostics.py                                  # schema retrieval diagnostics (offline)
python evaluation/tools/experience_retrieval_diagnostics.py --out out.json        # recipe offer rule and playbook cues (offline)
python -m pytest tests/test_retrieval_stage1.py tests/test_knowledge_controller.py
```

## Limitations and what is pending

- Held-out results for the evaluated build: complete-context recall 0.4257 single-shot (0.625 on name-masked questions) [I-E1], [I-E1M]; context stays near 2.5K tokens from 100 to 5,000 metadata-only tables with median retrieval 6.2 to 218.9 ms [I-E7]; the verbose relationship text block tied (11/18 against 11/18) at 37% more prompt tokens, which says nothing against the graph's other functions [I-E5]. The corrected build's specific default-selection diagnostics were on development material [C-R01]; the subsequent v2.0.0 study tested the shipped pipeline on held-out requests [I-SUP-E12a]. The 5,000-table measurement is metadata-only, not an end-to-end production workload.
- Offline recall figures come from generated questions and generated first messages; real analysts' wording may differ.
- The token estimator over-counts by about 20% against the server's tokenizer (Stage 3A), which makes budgets conservative.

## References

- [docs/RETRIEVAL_FIRST_CONTEXT.md](../RETRIEVAL_FIRST_CONTEXT.md) · [docs/CONSULTATION.md](../CONSULTATION.md) · [docs/LIVE_QUALIFICATION_STAGE3A.md](../LIVE_QUALIFICATION_STAGE3A.md) · [Decision register ADR-01 to ADR-04, ADR-08 to ADR-10](../ARCHITECTURE_DECISIONS.md)

---

**Series:** [Part 1, Inside QueryAlchemist](01_inside_queryalchemist.md) · [Part 3, Institutional experience and trusted reuse](03_institutional_experience_and_trusted_reuse.md) · [Part 4, Governed analytical execution](04_governed_analytical_execution.md) · [Part 5, Evaluating architectural complexity](05_evaluating_architectural_complexity.md)
