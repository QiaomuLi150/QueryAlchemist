<sub>QUERYALCHEMIST ENGINEERING SERIES · PART 3 OF 5</sub>

# Institutional Experience and Trusted Reuse: Distilling, Verifying and Reusing Analytical Knowledge

*How 10,490 construction cases became 192 auditable entries, why only 66 of them may ever execute, and what reuse did and did not buy in a live run.*

<sub>About 9 min read · [All articles](README.md) · [Evidence matrix](../evidence/FINAL_CLAIMS.md) · [Knowledge design](../KNOWLEDGE.md)</sub>

<table><tr><td>

**In short**

- **Compact, not a cache.** A deterministic build with no model call distils the corpus into 86 computation patterns, 66 verified templates, 28 analytical recipes and 12 consultation playbooks (676 KB, about 45 s, byte-identical on rebuild). [More](#offline-construction)
- **Execution needs independent verification.** A template is admitted only when a second implementation of the question's meaning agrees with the SQL on four data conditions, across parameter variants, while SQL mutants are told apart (221 of 283). [More](#independent-verification)
- **What it bought.** In a five-question live run, verified reuse saved one model call per hit with no false reuse. On four held-out topics, experience references improved nothing measurable. [More](#online-use-and-results)

</td></tr></table>

> [!NOTE]
> **Evidence note.** Pack figures are recomputed from the shipped pack (`F-K*`), unchanged in v2.0.1. Early live figures are descriptive development qualification (`F-L*`); later held-out reuse and reference comparisons are identified separately. Natural-workload reuse rates and positive transfer at scale remain unestablished.

## The problem

An institution knows things a model does not:
- that escrow reserves do not prove missed payments;
- that a share needs a protected denominator;
- that "how many records in X have Y above N" has one correct shape.

Feeding all of it as past question-answer pairs bloats the context, repeats one shape hundreds of times, and carries scenario-specific answers. Letting users add to it lets a confirmed wrong answer spread. The design question is what to keep, in what form, with what authority.

## Requirements

- **Reuse what an institution knows about approaching problems** without making the prompt a store of past answers [ADR-05].
- **Construction must not invent** tables, relationships or claims, and must be reproducible [ADR-06].
- **"It ran" is not "it computes what the question asks."** Knowledge that can execute needs an independent check of meaning, not a successful run [ADR-18, ADR-19].
- **Similarity may retrieve a reference; it must not authorise execution** [ADR-16].
- **No user action may change shared knowledge.** An ordinary user must not be able to poison shared experience by confirming a wrong statement [ADR-17].
- **A reused statement is trusted no more than a model-written one:** the same checks, a new approval, a fresh execution [ADR-15].

## Alternatives we considered

| Alternative | What it would give | Why it was not selected | Evidence |
| --- | --- | --- | --- |
| Index all 10,490 construction cases as question-answer examples | nothing to build | one shape repeats hundreds of times (a pattern holds up to 654 statements) and the answers are scenario-specific. The compact pack has 192 entries against 10,490 and was about twice as fast to search; that is a cost and diversity comparison, **not** a measure of usefulness | [F-K06], [I-E6A] |
| Let a model summarise clusters into recipes and templates | smoother prose | a generated claim cannot be audited against the catalogue the way an assembled one can, and the build stops being reproducible. The deterministic build is byte-identical on rebuild | [F-K11], [C-P02] |
| Admit a statement when the analyst confirms its definition | the system learns from use | a wrong-population statement passes every structural check, so confirmation spread a wrong answer; that route is closed and a regression test pins it | [F-M02] |
| Admit any template whose SQL executes | wider coverage | all 10,000 reference statements execute, so execution says nothing about meaning; the oracle rejected 16 of 82 candidates | [F-K02], [F-K07] |
| Match templates by similarity (embedding or paraphrase) | higher recall | a paraphrase can change the grain, the population or the operator, and verification covers only the verified wording. Literal matching costs recall: 0 of 19 paraphrases reused offline, and 4 of 4 eligible requests reused live with 0 of 6 false reuse | [I-E6C-safety], [I-SUP-E14b] |
| Cache rows or approvals | no recomputation | a stale result or approval would outlive its schema and specification. The design reuses a *statement*, never rows or an approval; this is a design decision, not a measured comparison | [ADR-15](../ARCHITECTURE_DECISIONS.md) |

## Offline construction

![Compression](../../figures/final/fig_f3_knowledge_compression.png)

**Figure 1. From construction cases to entries.** *Measured counts; not quality.* (a) Each construction stage, log scale. (b) The 192 retained entries by kind. 75/10,000 statements equal a template up to literals: corpus membership, not a workload hit rate. Source: `nl2sql/knowledge/data/CORPUS_REPORT.json`.

**Corpus and isolation.**
- Dataset A: 10,000 questions with reference SQL, all exposed and construction-covered.
- The development and validation splits of Datasets B and C: 280 partial and 210 exploratory scenarios.
- The 210 reserved scenarios are dropped before they are read [F-K01].
- All 10,000 reference statements execute; 30 return no rows [F-K02].

**Structure.** sqlglot parses each statement into tables, alias-resolved columns, joins classified against the declared keys, aggregates, windows, filters with literal kinds, temporal operations and shape markers. Three signatures are derived:

| Signature | Distinct | Meaning |
| --- | --- | --- |
| exact (literals kept) | 10,000 | no duplicates |
| concrete (literals masked) | 9,699 | 284 parameter-only groups, 585 cases |
| abstract (roles T0, C0) | 197 | computational shapes |

[F-K03, F-K04]. A shared signature is structural likeness, never treated as equal meaning.

**Patterns.** Intent plus coarse shape gives 86 patterns over 63 intents, with 228 representatives chosen for domain and anchor diversity [F-K05]. Each pattern becomes a reference entry: an abstract skeleton plus invariants such as "the population is the anchor table's rows; related conditions use EXISTS, so related rows never multiply them".

**Recipes and playbooks.**
- Recipes are assembled from structured scenario fields per topic: tables needed by at least 30% of its scenarios, declared relationships recomputed from the catalogue, approaches, feature families the schema can express, risks, and claims not to make.
- Playbooks hold strategy per scenario type, plus cue words from first messages.
- A statement is kept only if it recurs; evaluation-harness vocabulary is dropped.
- No language model generates new claims during construction. The assembled fields can still inherit errors or gaps from the input scenarios; they are references, not proof. The price is plain prose, and some playbook fields read as raw field names.

## Independent verification

Execution success says nothing about meaning. A template is admitted only when all of these hold [F-K07, F-K08, F-M03]:

1. **A second implementation agrees.** The question's wording (22 parseable intents) is evaluated with pandas on the rows, without the SQL, and equals the PostgreSQL result cell by cell.
2. **On four data conditions**: original, NULLs injected, rows duplicated with fresh keys, values shuffled. A count capped at the fixture size agrees on the original data and fails on the duplicated copy.
3. **Across parameter variants.** Each typed slot gets low, high, stored and out-of-range values. Numeric slots keep their verified sign unless the column holds negatives; category slots take stored values only. Repeated literals bind together only as one established parameter.
4. **While mutants are told apart**: flipped operator, shifted literal, dropped filter, COUNT(*) for COUNT(DISTINCT), swapped aggregate, wrong column, negated EXISTS, truncated input.
5. **Not on timestamp columns**, where a date boundary depends on the session's time zone.

![Mutants](../../figures/final/fig_f7_mutant_detection.png)

**Figure 2. Mutant detection by family.** *Measured; 221 of 283 applicable mutants detected over the 66 templates.* An undetected mutant returned the reference's result on all four data conditions. The tests could not tell it apart, which is a limit of the data conditions, not proof of equivalence. Families are sorted by detection rate. Source: `institutional_pack.json` (executable.verification.controls).

Outcome: 82 candidates verified, 66 accepted (19 parameterised, 47 exact-only, all ten domains), 16 rejected, all on timestamp columns. 22 of 86 patterns have a template [F-K10].

**Correction.** An earlier summary quoted 221 of 279. That was the pack before the template-selection change spread templates over all domains; the shipped pack's figure is 221 of 283.

## Admission: who may add knowledge

Only the offline build admits. The application's repository object has no write path, and the pack is refused at load if:
- its hash or any entry digest differs;
- an executable entry lacks verification evidence or per-table schema and documentation digests;
- a reference entry carries SQL.

The analyst's "this is the definition I meant" records intent. A regression test shows that a wrong-population statement, confirmed by the analyst, is generated afresh in a later session rather than reused [F-M02]. Under the earlier policy it became reusable experience; that route is closed.

## Online use and results

**References (L3, opt-in and off by default).** At most one recipe, one playbook and one pattern per turn, within 900 tokens. They are grounded in the principal's scope and labelled "not authority for the database". Recipe tables enter the schema context only through graph-validated expansion ([Article 2](02_enterprise_scale_knowledge_discovery.md)).

![Experience by stratum](../../figures/final/fig_f6_experience_by_stratum.png)

**Figure 3. Out-of-coverage stratum.** *Measured; eight held-out scenarios, one run each.* All required tables were found in 4/8 runs in both arms. Required tables found were 24/30 for D0 and 25/30 for D1 at each turn's last decision (23/30 for D1 at the first) [F-L01, F-L02]. Two D1 runs received a neighbouring topic's recipe; in one, the accepted expansion displaced a required table until the model retrieved again [F-L03]. **This measured robustness when the relevant recipe is absent, not positive transfer.** No improvement is claimed. In the held-out evaluation, 3 of 8 covered-topic recipes were injected, 5 of 6 off-domain requests received an irrelevant playbook, and downstream improvement was not established [I-E6B]; the corrected selection removes the off-domain offers on development material (0 of 12) [C-S02], and references are now opt-in. Source: `evaluation/receipts/final_milestone/live_qualification.json`.

**Executable reuse (L1, L2).** The analyst's own words must match a verified template's wording as a whole, with typed values in their domain, current authorisation, and unchanged schema and documentation digests. The statement then goes through static checks, a dry run, a **new** approval, a fresh execution and a fresh verification.

![Reuse](../../figures/final/fig_f8_verified_reuse.png)

**Figure 4. Verified reuse, five questions.** *Measured; one run per cell.* (a) Model calls per question; the label over each D2 bar is the reuse level (L1, L2) or what happened instead. (b) Tokens per question. 0 false reuse observed; latency not compared (shared-server contention). Source: `evaluation/receipts/final_milestone/live_qualification.json`.

| | D1 (no reuse) | D2 (reuse) |
| --- | --- | --- |
| Delivered correct vs independent oracle | 4 of 5 | 4 of 5 |
| Reuse hits | – | 3 (L1, L2 number, L2 category) |
| False reuse | – | 0 (near miss not reused) |
| Model calls | 9 | 6 |
| Tokens | 31,763 | 24,566 |

[F-L04 to F-L06]. The fifth question, the same question again in the same session, was answered without a lookup in both arms, so neither delivered it. A confirmation on the shipped pack reused it at L1 [F-L07]. Latency is not compared, because the server was shared and contended. One earlier live run is instructive: before a fix, templates were matched against the model's rewording of the question, so nothing was reused, and the model-written statement for a verified question counted 51 rows where 100 was right.

**Later held-out reuse study (v2.0.0).** The four eligible requests all reused verified statements and matched the reference; none of six negative controls reused a statement. Per eligible hit, model calls fell from two to one, prompt tokens by 42.1%, and processing time by 32.6% on the shared endpoint [I-SUP-E14b]. These are four eligible cases, not an estimate of the fraction of recurring requests in a real institution. The v2.0.1 maintenance release kept the pack unchanged; the later repeat exercised a correct browser reuse, but the final routing-fix runtime's distinct-question refusal was checked offline, not live ([release notes](../release/RELEASE_NOTES_v2.0.1.md)).

## Trade-offs

- **Literal matching** never authorises execution by similarity. The cost is recall: a paraphrase gets references only. The 75 of 10,000 construction statements that equal a template up to literals [F-K09] is corpus membership, not a natural-workload hit rate.
- **Deterministic construction** is reproducible and avoids model-generated assertions; its output is only as reliable as the inputs and assembly rules, and reads plainly.
- **Narrow executable coverage**: 22 of 86 patterns. Window, ranking, multi-hop and hand-written credit-modelling shapes stay reference-only, because the oracle cannot yet parse them.
- **A metadata defect disabled 15 of 66 templates in the evaluated build**: the held-out run found 51 of 66 eligible [I-E6C-off], because SELECT output aliases had been recorded as physical columns and the (correct) authorisation check refused them. The resolver now classifies each name in its own SELECT scope; the pack was rebuilt (15 entries changed, 177 identical) and all 66 are eligible and equal to the independent reference [C-T01], [C-T02].

## Reproduce

```
export QA_ORIGINAL_ASSETS_DIR=/path/to/evaluation/assets
python scripts/build_knowledge.py --out /tmp/pack          # about 47 s, no model; pack SHA-256 15a41e58... (the evaluated pack was 3ca039c9...)
python -m pytest tests/test_knowledge_pack.py tests/test_knowledge_verification.py tests/test_knowledge_reuse.py
python evaluation/tools/final_claims.py --check             # every pack claim recomputed
```

The shipped pack is usable without the restricted original assets; rebuilding the entire historical pack and running the asset-dependent checks require those assets, which are not redistributed. The public clone reports such checks as not verified. See the [reproduction guide](../REPRODUCE.md).

## Limitations

- **Integrity, not authenticity.** The pack is protected by a hash chain with no signature; authenticity rests on file permissions.
- **Bounded verification.** It covers four data conditions and the tested values; 62 applicable mutants were not detected.
- **References can displace context**, and have not been shown to help.
- **One model, small samples**: the held-out evaluation of the evaluated build had 6 matched reuse pairs and 24 reference pairs [I-E6B], [I-E6C-live]; the corrected build was confirmed on new held-out cases: 66 of 66 templates usable, five restored families reused live, and on 12 new cases references removed the off-domain leaks but still gave no downstream benefit (0/2 each) at +17% prompt tokens [I-CONF-A1], [I-CONF-A3], [I-CONF-B1].

## References

- [KNOWLEDGE.md](../KNOWLEDGE.md) · [Decision register ADR-05 to ADR-10, ADR-15 to ADR-19](../ARCHITECTURE_DECISIONS.md) · [Live development qualification](../LIVE_QUALIFICATION_FINAL.md) · [Evidence matrix](../evidence/FINAL_CLAIMS.md)

---

**Series:** [Part 1, Inside QueryAlchemist](01_inside_queryalchemist.md) · [Part 2, Enterprise-scale knowledge discovery](02_enterprise_scale_knowledge_discovery.md) · [Part 4, Governed analytical execution](04_governed_analytical_execution.md) · [Part 5, Evaluating architectural complexity](05_evaluating_architectural_complexity.md)
