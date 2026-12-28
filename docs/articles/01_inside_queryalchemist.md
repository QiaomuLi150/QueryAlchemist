<sub>QUERYALCHEMIST ENGINEERING SERIES · PART 1 OF 5</sub>

# Inside QueryAlchemist: An Experience-Augmented Consultant for Consumer-Credit Modelling

*How a consultation turns a modelling objective into a governed dataset, which parts are deterministic and which depend on a language model, and what has and has not been shown.*

<sub>About 8 min read · [All articles](README.md) · [Evidence matrix](../evidence/FINAL_CLAIMS.md) · [System design](../SYSTEM_DESIGN.md)</sub>

<table><tr><td>

**In short**

- **The product is a consultation, not a query.** It explores objectives, finds what the data offers, checks feasibility against real keys and real data, recommends approaches, refines a specification, and only then extracts a dataset under the analyst's approval. [More](#the-problem)
- **Three knowledge sources, one typed decision per step.** Schema retrieval says what exists, institutional experience says how such problems are approached, and the PK/FK graph says how the data connects. The model chooses one action and code carries it out. [More](#the-design)
- **What is shown.** The mechanisms are covered by tests, and a small live development run shows them working with a real model. A held-out evaluation of the evaluated build (cases written and scored by a separate automated, model-based process) found equal cold SQL accuracy with fewer wrong publications, and a metadata defect that has since been corrected; experience references were not shown to help; a separate held-out confirmation of the corrected build passed, with one minor finding. [More](#what-has-been-shown)

</td></tr></table>

> [!NOTE]
> **Evidence note.** The original development figures concern candidate `7249200` on a synthetic 100-table consumer-credit database. Later held-out results identify the corrected v2.0.0 build or its supplementary study; the release update below describes v2.0.1 separately. Live figures come from a small development qualification on exposed material: one model on a shared server, one run per cell, so they are descriptive. Claim ids such as [F-L08] point to [the evidence matrix](../evidence/FINAL_CLAIMS.md). Earlier versions of this series (v1.3.0) described a different, seven-table system; they are kept in [v1_3_edition/](v1_3_edition/) as history.

## The problem

A data scientist asked to model early delinquency does not need "a query". They need a population, a grain, a target and its window, features that do not leak the future, and an honest answer to whether the data supports any of it. These decisions are silent in SQL: a statement that runs can still count accounts instead of consumers, or read past the prediction date.

Analysts also arrive in different states. Some know exactly what they want ("one row per credit account with credit limit and the worst days past due"). Some have a partial objective ("compare verified earnings against declarations across the portfolio"). Some are exploring ("a predictive idea for mortgage escrow, but I'm not sure"). A useful consultant answers the first without questions, negotiates the second, and does not force the third into SQL.

## Requirements

- **Ground catalogue claims** about tables, columns and relationships in the principal's live, authorised catalogue.
- **Keep the model's context bounded.** The 100-table catalogue renders to 26,660 tokens, more than a 13,384-token request allows [R-05].
- **Distinguish four things that are easy to blur:** what the analyst still has to decide, what the database can answer, what institutional practice suggests, and what the data cannot support.
- **No dataset or profiling query runs to deliver data without the analyst's approval of the exact statement.** Nothing a user does changes shared institutional knowledge.
- **Report results honestly.** Execution success and passing checks are not correctness, and every delivered dataset says what is and is not established.
- **Bound every turn** in time and model calls on slow shared inference.

## Alternatives we considered

| Approach | Why not, here |
| --- | --- |
| Single-turn text-to-SQL with the full schema | the schema does not fit; it has no place for evolving requirements, feasibility or approval |
| Conversational RAG (chat over retrieved docs) | free text cannot be invalidated when a requirement changes, and it has no governed execution |
| An unrestricted tool-using agent (ReAct) | cost and side effects are unbounded on a shared server; code cannot check an action before it runs |
| A cache of past answers | similarity is not identity; a confirmed wrong answer would be reused |

The decisions behind each choice, with evidence labels, are in [the decision register](../ARCHITECTURE_DECISIONS.md).

## The design

![Architecture](../../figures/final/fig_f1_architecture.png)

**Figure 1. Offline construction, online consultation, governed execution.** *v2.0.0 design diagram, no measurement.* Colour shows who acts: the analyst (grey), the model (orange), deterministic code (blue), state (purple), the offline authority (green). The diagram draws the experience retrieval (step 3 below) as a box; in the released configuration it is off.

**Offline**, with no model, a build analyses the 10,000 reference statements of Dataset A and the construction scenarios of Datasets B and C. It verifies a small set of executable templates against an independent oracle and writes a 192-entry institutional pack that the application can only read ([Article 3](03_institutional_experience_and_trusted_reuse.md)).

**Online**, one turn runs under a 240-second deadline, at most four model calls and six retrieval operations:

1. Re-read the authorised catalogue. A changed grant voids everything built on the old one.
2. Gather schema context by bounded progressive retrieval, within a nominal 4,000-token catalogue budget (pinned specification tables can exceed it; see Part 2).
3. Only when experience references are switched on (they are **off by default** in the released configuration, because they did not show a benefit): retrieve at most one recipe, one playbook and one computation pattern. Ground them in the current scope. Accept a recipe's tables only if the PK/FK graph connects them ([Article 2](02_enterprise_scale_knowledge_discovery.md)).
4. Ask the model for **one typed decision**: reply, ask, retrieve, recommend, specify, extract, lookup, guide or profile.
5. Carry it out in code, and record what happened in a versioned workspace ([Article 4](04_governed_analytical_execution.md)).

### Deterministic versus model-dependent

| Deterministic (code decides; tested) | Model-dependent (model proposes; code checks) |
| --- | --- |
| scope and redaction, retrieval, graph, feasibility status | which action to take |
| expansion acceptance, reuse eligibility and binding | wording of answers, recommendations, questions |
| profiling statement, static checks, approval binding | the specification's content |
| deadline, caps, invalidation, per-property verification | SQL when no verified template matches |
| export | guidance (labelled unverified) |

## Three consultations

**Fully specified.**

> **Analyst:** Build a modelling dataset with one row per credit account (all accounts) containing the account's credit limit and the highest days past due on any of its delinquency events (zero when it has none). Use the as-of date 2026-10-31. Please go ahead and prepare the statement.

The model chose `specify` with `proceed=true`. Code grounded the specification, computed feasibility from the graph, and asked the model to write the statement; the analyst saw it, approved it, and the dataset was verified. Live, this took one turn, two model calls and no question. The 100 rows equalled an independently written reference [F-L08]. In a second run from the Streamlit page the same request produced a specification and stopped there; the analyst would say "extract" [F-L12].

**Partially specified.** The decision prompt asks the model to find what the data offers first, then ask one focused question only the analyst can settle (grain, population, target, window), keeping what is settled. Discoverable facts ("which table holds income verification?") are retrieved or profiled, never asked of the analyst. The early development live evidence was first-turn only: on four held-out partial scenarios the model recommended or replied and asked nothing [F-L01]. The later held-out confirmation measured multi-turn consultations: 3 of 4 SQL-eligible requests matched strictly, against 2 of 4 for a chat baseline [I-CONF-C2].

**Exploratory.** The model recommends two or three directions, each with tables. Code drops tables that do not exist (and says so) and computes connectivity per direction. On four held-out exploratory scenarios no statement was forced [F-L01]. When availability is the question, `profile` gives a governed count:

> Profile of collections.delinquency_events (read-only, approved, run once): 100 row(s). Dates run from 2024-01-01 to 2025-12-28 … NOT established: that the data suffice for a model (history length per entity, label completeness, population coverage across tables, point-in-time correctness). [F-L09]

## What has been shown

| Claim | Status | Evidence |
| --- | --- | --- |
| Admission is offline only; confirmation records intent; the tested wrong-population statement was not admitted for reuse | mechanism, tested | [F-M02] |
| Verified reuse is correct and saves a model call per hit | development: 3 hits, all correct, 0 false reuse, 6 vs 9 calls on five questions [F-L04]-[F-L06]; held-out: 4 of 4 eligible questions reused, 0 of 2 false, 50% fewer calls on those [I-E6C-live] | [F-L04]-[F-L06], [I-E6C-live] |
| Fully specified request in one turn | 1 run, strictly correct | [F-L08] |
| Experience references improve consultation | **not shown**: 4/8 vs 4/8 all-tables on held-out topics | [F-L01]-[F-L03] |
| Cold SQL correctness and wrong publications | held-out, 20 unseen requests (directional at this size): 13/20 against 13/20 for direct SQL; wrong datasets published 3 against 7, at 2.1 times the calls | [I-E2] |
| Discipline on partially specified requests | held-out: SQL forced on 0 of 5 non-SQL requests against 3 of 5; but strict SQL match 1 of 5 against 3 of 5 (extra or omitted columns, a parallel-key advisory) | [I-E3] |
| Exploratory consultation quality | held-out, blinded model grading: 24.4 against 23.3 of 32, interval includes zero: **uncertain** | [I-E4] |
| The corrected build | template metadata defect fixed (66 of 66 eligible), output contract, pinning, opt-in references; **confirmed on 36 new held-out cases** (134 requests): extraction tied direct SQL (11/16 each) with 3 against 5 wrong publications; multi-turn 3/4 against 2/4; references again without a benefit; one minor bug (`CORR-01`) remained in v2.0.0 (fixed in v2.0.1) | [C-T01], [I-CONF-A1], [I-CONF-C1], [I-CONF-C2], [I-CONF-B1], [I-CONF-C3] |
| Deadline ends turns with integrity | live 12 s turn ended at 12.0 s, session usable | [F-L11] |
| Which layers earn their cost (v2.0.0, a separate held-out study, [Article 5](05_evaluating_architectural_complexity.md)) | graph services raised complete schema coverage from 76.14% to 94.32% of 88 requests; the typed layer showed no accuracy gain on 40 extraction requests at 2.26 times the prompt tokens; a conversation with governed tools ran governed profiling on 24 of 30 consultation cases against 2 of 30 | [I-SUP-E12a], [I-SUP-E11a], [I-SUP-E15a], [I-SUP-E15b] |

## Release update: distinguish an answer from a dataset

The v2.0.0 path above had an ambiguity: the decision prompt assigned rows to `lookup` but reserved `specify` for modelling. A request for records could therefore have the right SQL and still arrive as a one-off answer without the agreed grain, output contract or versioned dataset. Analysis of the first v2.0.1 qualification traced the problem to that decision taxonomy, not just to SQL generation ([root cause analysis](../r2/R2_F_ROOT_CAUSE_ANALYSIS.md)).

The maintenance release adds a typed `delivery` field to the same model decision: `dataset` for records, `answer` for a scalar, summary or single-record detail, and `none` for consultation or a data check. The field is not a keyword classifier. If the model chooses a dataset but selects `lookup`, the controller offers eligible verified reuse first and allows one correction when the turn budget permits; a remaining lookup is explicitly labelled a one-off result. This does not give code the power to infer the analyst's true intent ([design decisions](../r2/R2_F_DESIGN_DECISIONS.md)).

On a sealed 22-case before/after development comparison, correct tabular dataset delivery rose from **5/10 to 10/10** (exact paired McNemar p = 0.0625), with exact lookups unchanged (4/4). The gain was mainly in delivery, not SQL. The candidate used 8.5% more prompt tokens and 17.8% more completion tokens; the comparison failed as scored (8 of 9 gates), with a later word-count ruling giving 9 of 9. This is narrow, promising evidence, not a proven general accuracy gain. See [Part 5](05_evaluating_architectural_complexity.md#maintenance-release-follow-up-v201) and the [release notes](../release/RELEASE_NOTES_v2.0.1.md) for the earlier failed gates and the exact release identity.

## Failure analysis

- **Retrieval misses a table.** The model may ask instead of retrieving. The insufficiency flag is weak (precision 55.6%, recall 52.9%) [R-04].
- **A neighbouring recipe displaces context.** In one held-out run, an accepted expansion pushed a required table out of the first decision's context [F-L03].
- **Long replies time out.** On a shared server at about 8 tokens per second, the first live run had two client timeouts. Concise structured replies are now requested by the prompt.
- **Reuse never fired at first.** The first live reuse run matched templates against the model's rewording of the question. It now matches the analyst's own words.
- **Wrong meaning passes every check.** A statement with the wrong population passes the static checks; `semantic_fidelity` is always `unestablished` and the analyst's approval is the control.

## Reproduce

```
python -m streamlit run app/consultation_app.py          # scripted demo model (not a language model)
NL2SQL_LLM_URL=http://host:port/v1 NL2SQL_LLM_MODEL=name python -m streamlit run app/consultation_app.py
make test                                                  # offline suite
```

Use the [getting-started guide](../guide/GETTING_STARTED.md) to install the current release; the [demonstration guide](../demo/DEMONSTRATION_GUIDE.md) distinguishes scripted from live workflows. See [REPRODUCE.md](../REPRODUCE.md) for historical evaluation requirements.

## Limitations

- Synthetic data with 100 rows per table; one model; a small live sample.
- No authenticated identity: the principal is configuration.
- No durable distributed jobs: state is process-local.
- Experience references are unproven; executable coverage is narrow (66 templates).
- Shared-server inference is slow; live latency measurements inherit that constraint.

## References

- [System design](../SYSTEM_DESIGN.md) · [Decision register](../ARCHITECTURE_DECISIONS.md) · [Evidence matrix](../evidence/FINAL_CLAIMS.md) · [Live development qualification](../LIVE_QUALIFICATION_FINAL.md) · [Final evaluation report (structure)](../evaluation/FINAL_EVALUATION_REPORT.md)

---

**Next in the series:** [Part 2, Enterprise-scale knowledge discovery](02_enterprise_scale_knowledge_discovery.md) · [Part 3, Institutional experience and trusted reuse](03_institutional_experience_and_trusted_reuse.md) · [Part 4, Governed analytical execution](04_governed_analytical_execution.md) · [Part 5, Evaluating architectural complexity](05_evaluating_architectural_complexity.md)
