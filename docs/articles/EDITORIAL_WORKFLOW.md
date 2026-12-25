# How the articles in this folder are maintained

Two kinds of text live here. They are produced differently and checked differently.

| | first edition | revised articles (current) |
|---|---|---|
| where | `first_edition/` (sources in `first_edition/src/`) | `01_inside_queryalchemist.md`, `02_scaling_the_data_plane.md`, `03_high_concurrency_llm_analytics.md`, `04_versioned_intent_contracts.md` |
| how produced | **generated**: macro sources, with every number substituted from `evaluation/data/NUMBERS.json` and receipt-derived tables by `evaluation/tools/build_articles.py` | **edited Markdown**: written and revised by hand; no generator |
| how numbers are tied to the evidence | by construction (a placeholder either resolves or the build fails) | by record: `EVIDENCE_TRACE.md` (claims, kinds, evidence classes) and `EVIDENCE_TRACE_VALUES.csv` (every number, with its source), and by `evaluation/tools/check_article_trace.py` |
| status | historical; kept so that the generator and its output remain reproducible | the text to read |

## The historical generator

`python evaluation/tools/build_articles.py` regenerates `first_edition/*.md` and `docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md` and changes nothing if they are current. It is part of the reproduction chain in `docs/REPRODUCE.md` (tier 3) and is not used for the revised articles. It does not touch the revised articles. `--check` compares the outputs with the shipped files without writing. The report's source also holds two literal passages that name the v1.3.0 run; they are text, not receipt-derived numbers.

## The current workflow for the revised articles

1. Edit the article. A number may change only if the receipts or `evaluation/data/NUMBERS.json` say so; no result is changed by editing text.
2. Keep every figure labelled with its evidence class (scripted model offline; live provider serving; live end-to-end workflows; staged illustration; observed real-model failure; design diagram) and keep the qualifications: research prototype, synthetic data, small samples on a shared device, no claim of superiority, "independent" meaning automated model-based review and not peer review or third-party replication.
3. Update the matching rows of `EVIDENCE_TRACE_VALUES.csv` (and the claims in `EVIDENCE_TRACE.md`) for any number you add or change, and `FIGURES.md` for any figure.
4. Run `python evaluation/tools/check_article_trace.py`. It checks that the relative links and images resolve, that every traced value occurs in its article, that every value traced to `NUMBERS.json` is still what that file holds, that every value traced to a file and a string still has that string in that file, and that the verbatim code excerpts still have their source. It also checks that `FIGURES.md` holds no unresolved `{{...}}` placeholder, and that `EVIDENCE_TRACE.md` states the number of claims and of traced values it holds and has as many value rows as the CSV (a number added to the CSV must also be added to that table). It exits non-zero on any failure.

**What this check does not do.** It is a consistency check between the articles, the trace and the shipped data. It does not recompute the values the trace marks as derived by formula (those were computed by editorial tooling that is not part of this repository), it does not re-measure anything, and it cannot tell whether the data are right; the evidence base is checked by `evaluation/tools/verify_figures.py` and by the tests. The revised articles are a record of numbers that were traced once, not a regeneration of them from receipts on every build.

The articles' figures are generated in this repository: `evaluation/tools/make_article_excerpts.py` builds the excerpts of the verified figures and `evaluation/tools/article_diagrams.py` the mechanism diagrams. The rest of the editorial tooling (number sourcing, lint) is not in this repository.
