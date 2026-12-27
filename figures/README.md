# Figures

The measurement and architecture figures used by the README, the evaluation report and the articles. Each figure ships as `.svg`, `.pdf`, a high-resolution `.png` and `.points.json` (the plotted values). Captions, with each figure's evidence class, scope and notes, are in [CAPTIONS.md](CAPTIONS.md).

- **Generated:** `python evaluation/tools/make_figures.py` builds fig0 to fig9 from `evaluation/data/figure_data.json`, which `evaluation/tools/build_data.py` derives from the raw receipts; `python evaluation/tools/make_qb_figure.py` builds fig10 from `evaluation/data/question_bank_v130.json`; `python evaluation/tools/write_captions.py` writes the captions. PNG and PDF rendering needs `cairosvg` and `pillow` (`requirements-optional.txt`).
- **Style:** one font (Inter, with Helvetica and Arial as fallbacks), one colour per concept across the diagrams (analyst, model, deterministic code), the validated colour-blind-safe series palette in the charts, thin strokes, and no titles, badges or footnotes inside the images.
- **Checked:** `python evaluation/tools/verify_figures.py` checks every figure against the raw receipts and writes [FIGURE_VERIFICATION.json](FIGURE_VERIFICATION.json).
- **`final/`:** the figures of the final candidate used by the README, the four current articles, the system design and the final evaluation report. `python evaluation/tools/make_final_figures.py` (matplotlib) draws all sixteen from shipped receipts as `.pdf`, `.svg` and 300 dpi `.png`, in one paper style: two-column sizes (7.0 in or about a column wide), Inter, the Okabe-Ito colour-blind-safe palette with one colour per concept, no titles or source notes inside the images (they are in the captions), and Wilson 95% intervals on counts out of a known number of requests. The output is byte-for-byte reproducible.
- **`readme_excerpts/`:** two README-width excerpts of Figures 1 and 9 (clipped views of their panels), with their manifest; `evaluation/tools/make_article_excerpts.py` builds them and the article excerpts.
- **What each figure shows** (conditions, units, ranges, evidence class): [docs/articles/FIGURES.md](../docs/articles/FIGURES.md). The articles' own illustrations are in [docs/articles/figures/](../docs/articles/figures/).

The file paths here are recorded in the verification receipt and the evaluation register, so the figures stay in this folder.
