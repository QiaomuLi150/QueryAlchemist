# How the articles in this folder are maintained

Three editions live here. The current five engineering articles are edited Markdown backed by the final claims matrix and versioned qualification reports. The first and v1.3 editions are historical and retain their own reproduction chains.

| | first edition | v1.3 articles (historical) |
|---|---|---|
| where | `first_edition/` (sources in `first_edition/src/`) | `v1_3_edition/` |
| how produced | **generated**: macro sources, with every number substituted from `evaluation/data/NUMBERS.json` and receipt-derived tables by `evaluation/tools/build_articles.py` | **edited Markdown**: written and revised by hand; no generator |
| how numbers are tied to the evidence | by construction (a placeholder either resolves or the build fails) | by record: `EVIDENCE_TRACE.md` (claims, kinds, evidence classes) and `EVIDENCE_TRACE_VALUES.csv` (every number, with its source), and by `evaluation/tools/check_article_trace.py` |
| status | historical; kept so that the generator and its output remain reproducible | historical trace, not the current series |

## The historical generator

`python evaluation/tools/build_articles.py` regenerates `first_edition/*.md` and `docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md` and changes nothing if they are current. It is part of the reproduction chain in `docs/REPRODUCE.md` (tier 3) and is not used for the revised articles. It does not touch the revised articles. `--check` compares the outputs with the shipped files without writing. The report's source also holds two literal passages that name the v1.3.0 run; they are text, not receipt-derived numbers.

## Historical v1.3 trace workflow

The rules below document the former revision process; do not edit the archived articles or their trace when updating the current series.

1. Edit the article. A number may change only if the receipts or `evaluation/data/NUMBERS.json` say so; no result is changed by editing text.
2. Keep every figure labelled with its evidence class (scripted model offline; live provider serving; live end-to-end workflows; staged illustration; observed real-model failure; design diagram) and keep the qualifications: research prototype, synthetic data, small samples on a shared device, no claim of superiority, "independent" meaning automated model-based review and not peer review or third-party replication.
3. Update the matching rows of `EVIDENCE_TRACE_VALUES.csv` (and the claims in `EVIDENCE_TRACE.md`) for any number you add or change, and `FIGURES.md` for any figure.
4. Run `python evaluation/tools/check_article_trace.py`. It checks that the relative links and images resolve, that every traced value occurs in its article, that every value traced to `NUMBERS.json` is still what that file holds, that every value traced to a file and a string still has that string in that file, and that the verbatim code excerpts still have their source. It also checks that `FIGURES.md` holds no unresolved `{{...}}` placeholder, and that `EVIDENCE_TRACE.md` states the number of claims and of traced values it holds and has as many value rows as the CSV (a number added to the CSV must also be added to that table). It exits non-zero on any failure.

**What this check does not do.** It is a consistency check between the articles, the trace and the shipped data. It does not recompute the values the trace marks as derived by formula (those were computed by editorial tooling that is not part of this repository), it does not re-measure anything, and it cannot tell whether the data are right; the evidence base is checked by `evaluation/tools/verify_figures.py` and by the tests. The revised articles are a record of numbers that were traced once, not a regeneration of them from receipts on every build.

The historical articles' figures are generated in this repository: `evaluation/tools/make_article_excerpts.py` builds the excerpts of the verified figures and `evaluation/tools/article_diagrams.py` the mechanism diagrams. The rest of the editorial tooling (number sourcing, lint) is not in this repository.

## Current five-article workflow (v2.0.x)

- Check the current main branch and recent article PRs before editing. Keep frozen result counts and qualifiers with their evaluated runtime; label any maintenance-release evidence separately, with links to the release and its qualification records. Do not treat the legacy trace as coverage of today's articles.
- Use the [final claims matrix](../evidence/FINAL_CLAIMS.md) for the historical claims and the [qualification record](../r2/README.md) for v2.0.1. Distinguish scripted tests, development qualification, held-out model-based evaluation and human review. A failed gate stays failed as scored; a post-run ruling is disclosed, not substituted.
- Reuse version-labelled design diagrams where appropriate. Part 5's comparison figure is generated only from the shipped aggregate receipt with `python docs/articles/figures/article5/make_summary.py` (matplotlib required).
- Run `python evaluation/tools/check_docs.py`, `python evaluation/tools/final_claims.py --check` and `python site/build.py` (markdown-it-py required). Synchronize the Markdown reading-time bylines with the site builder's estimate; it now rejects drift. Review both the Markdown diff and the rendered articles, including diagrams, evidence labels, links and mobile layout. The legacy trace check still applies to the archive, not to new numerical assertions in the current articles.
- Release/version tags, frozen evaluation code, aggregate receipts and the pack are not edited to repair a blog. For changes to those artifacts, use the release process instead.
