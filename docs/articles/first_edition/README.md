# First edition of the four articles (historical)

These four files are the first edition of the engineering articles, as released with `v1.2.1-research-prototype`. They are **generated**, not edited: `src/` holds the macro sources, and `python evaluation/tools/build_articles.py` substitutes every `{{...}}` placeholder from `evaluation/data/NUMBERS.json` and the tables derived from the shipped receipts, and fails on any unresolved placeholder. Regenerating them leaves these files byte-identical.

They are kept, with their generator, as reproducibility tooling: the generator is the same one that rebuilds `docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md` from its source. As reader-facing text they are **superseded** by the revised articles one level up (`docs/articles/01_...md` to `04_...md`), which keep the same file names so that existing links stay valid. The only change to the sources since the release is one level of `../` in their ten image links, because they now sit one folder deeper.

See [`../EDITORIAL_WORKFLOW.md`](../EDITORIAL_WORKFLOW.md) for how the two kinds of text are maintained.

The macro sources in `src/` name figures as `../../../figures/...`. That path resolves from the generated files one level up, not from `src/` itself, so those image links look broken when `src/` is browsed on GitHub.
