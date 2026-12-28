# The release architecture, and the alternatives behind it (2.0.1)

This is the architecture of the 2.0.1 maintenance release in one page, with the alternative considered for each part. The mechanisms are the v2.0.0 ones; 2.0.1 adds operational parts around them and two corrections. For the full argument see the [system design](../SYSTEM_DESIGN.md), the [decision register](../ARCHITECTURE_DECISIONS.md) and the [architecture diagrams](../../figures/architecture/README.md).

| Part | What it does | Alternative considered | Register |
|---|---|---|---|
| Retrieval-first context | BM25 schema retrieval within a token budget, a PK/FK graph from declared keys | the full schema in every prompt (does not fit); dense or hybrid retrieval | ADR-01 to ADR-04 |
| Institutional knowledge, read-only | 192 entries built offline without a model; verified templates reused only on the analyst's own words | raw historical Q&A as context; user-driven caching | ADR-05 to ADR-10, ADR-15 to ADR-19 |
| Typed consultation controller | one typed decision per step; a versioned workspace; bounded turns | conversational RAG; unrestricted ReAct | ADR-11 to ADR-13, ADR-21 |
| Governed execution | static checks, an exact-statement approval, read-only execution, a per-property verification report | execute and hope; trust the model's SQL | ADR-20 |
| Output contract | the agreed key, features and one target column are told to the SQL step and checked before approval and on the result; **a key that is also a feature is one column (CORR-01 corrected in 2.0.1)** | trim columns after execution; trust the model | ADR-22 |
| Typed delivery (new) | the decision states what the analyst receives (nothing, an answer or a dataset) before the action; a contradiction is corrected once per turn; a dataset without a stated order is ordered by its key | infer it from the action alone; keyword rules | [design decisions](../r2/R2_F_DESIGN_DECISIONS.md) |
| Provenance (new) | every export names the software version, the runtime commit, the pack digest, the model and the execution mode (T1 scripted demo model, T2 scripted endpoint, T3 live) | no build identity in the export | R2 gap OG-24 |
| Model credential (new) | `NL2SQL_LLM_API_KEY`, never shown or exported | a key in a configuration file; no key support | R2 gap OG-14 |
| Disposable database lifecycle (new) | the database and the application's temporary directories are removed on every exit path; one saved-state directory per session; a too-long temporary path is one actionable error | leave directories behind; a persistent database | R2 gaps OG-29, OG-31 |
| Operational checks (new) | an exact skip allowlist, a served-process smoke that loads real page sessions, an install check | a skip count; a health-endpoint poll | R2 gaps OG-04, OG-30, OG-33 |

2.0.1 changes how the system is installed, labelled, started, stopped and checked, corrects one contract defect, and changes how the model's decision is typed and instructed. What was checked with a model, and what was not, is in the [release notes](../release/RELEASE_NOTES_v2.0.1.md) and the [evidence gaps](EVIDENCE_GAPS.md).
