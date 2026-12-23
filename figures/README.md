# Figures

The measurement and architecture figures used by the README, the evaluation report and the articles. Each figure ships as `.svg`, `.png` and `.points.json` (the plotted values).

- **Generated:** `python evaluation/tools/make_figures.py` builds them from `evaluation/data/figure_data.json`, which `evaluation/tools/build_data.py` derives from the raw receipts.
- **Checked:** `python evaluation/tools/verify_figures.py` checks every figure against the raw receipts and writes [FIGURE_VERIFICATION.json](FIGURE_VERIFICATION.json).
- **`readme_excerpts/`:** the two cropped excerpts shown in the README, with their manifest.
- **What each figure shows** (conditions, units, ranges, evidence class): [docs/articles/FIGURES.md](../docs/articles/FIGURES.md). The articles' own illustrations are in [docs/articles/figures/](../docs/articles/figures/).

The file paths here are recorded in the verification receipt and the evaluation register, so the figures stay in this folder.
