"""Draws the title cards of the five engineering articles (docs/articles/figures/covers): a 1000x420 cover and a 1200x627 card each, in the
figure style (Inter, thin rules, one accent per article). They carry no data. Usage: python evaluation/tools/make_covers.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from diagram import esc, wrap  # noqa: E402
from figtools import FONT  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "docs" / "articles" / "figures" / "covers"
INK, BODY, MUTED, RULE, BG = "#1a1a1a", "#4a4a4a", "#6b6b6b", "#dfe2e6", "#f7f8fa"
ARTICLES = [
    ("#257de0", "Inside QueryAlchemist: An Experience-Augmented Consultant for Consumer-Credit Modelling",
     "How a consultation turns a modelling objective into a governed dataset, and which parts are deterministic"),
    ("#00a37f", "Enterprise-Scale Knowledge Discovery: Schema Retrieval, Relationship Grounding and Context Budgets",
     "Finding the right tables when the catalogue no longer fits the prompt, and knowing what was not found"),
    ("#d27b00", "Institutional Experience and Trusted Reuse",
     "Distilling 10,490 construction cases into 192 auditable entries, and why only 66 may ever execute"),
    ("#c8312b", "Governed Analytical Execution: Specifications, Approval, Verification and Deadlines",
     "What must hold before model-written SQL touches data, and what a delivered dataset can honestly claim"),
    ("#7b5ea7", "Evaluating Architectural Complexity: Learning from What Did Not Help",
     "Which layers earned their cost against simpler alternatives, and how the results were reported"),
]


def card(i, accent, title, sub, w, h):
    s = w / 1200                                     # one layout, scaled to the card's width
    x, y = 72 * s, 92 * s
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" {FONT}>',
           f'<title>Part {i} of {len(ARTICLES)}: {esc(title)}</title><desc>Title card; no data.</desc>',
           f'<rect width="{w}" height="{h}" fill="{BG}"/>', f'<rect width="{10 * s:.1f}" height="{h}" fill="{accent}"/>',
           f'<text x="{x:.1f}" y="{y:.1f}" font-size="{17 * s:.1f}" font-weight="600" fill="{accent}" letter-spacing="{1.6 * s:.1f}">QUERYALCHEMIST ENGINEERING SERIES · PART {i} OF {len(ARTICLES)}</text>']
    size = 54 * s if h / w > 0.45 else 46 * s
    lines = wrap(title, size, w - 2 * x - 40 * s, "600")
    if len(lines) > 3:
        size *= 0.88
        lines = wrap(title, size, w - 2 * x - 40 * s, "600")
    y += 34 * s + size
    for ln in lines:
        out.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size:.1f}" font-weight="600" fill="{INK}" letter-spacing="{-0.5 * s:.1f}">{esc(ln)}</text>')
        y += size * 1.17
    sub_size = 22 * s if h / w > 0.45 else 19 * s
    y += 16 * s
    for ln in wrap(sub, sub_size, w - 2 * x - 120 * s):
        out.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{sub_size:.1f}" fill="{BODY}">{esc(ln)}</text>')
        y += sub_size * 1.4
    fy = h - 48 * s
    out.append(f'<line x1="{x:.1f}" y1="{fy - 34 * s:.1f}" x2="{w - x:.1f}" y2="{fy - 34 * s:.1f}" stroke="{RULE}" stroke-width="{1.2 * s:.1f}"/>')
    out.append(f'<text x="{x:.1f}" y="{fy:.1f}" font-size="{16 * s:.1f}" fill="{MUTED}">Research prototype · synthetic data · numbers traced to recorded runs</text>')
    out.append(f'<text x="{w - x:.1f}" y="{fy:.1f}" font-size="{16 * s:.1f}" font-weight="600" fill="{INK}" text-anchor="end">QueryAlchemist</text>')
    return "\n".join(out + ["</svg>"])


def _matplotlib_card(i, accent, title, sub, w, h, path):
    """Fallback when cairosvg is not installed: the same layout drawn with matplotlib (system sans-serif instead of Inter). No data."""
    import textwrap
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(w / 100, h / 100), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, w); ax.set_ylim(h, 0); ax.axis("off")
    ax.add_patch(plt.Rectangle((0, 0), w, h, color=BG)); ax.add_patch(plt.Rectangle((0, 0), 10 * w / 1200, h, color=accent))
    s = w / 1200
    ax.text(72 * s, 92 * s, f"QUERYALCHEMIST ENGINEERING SERIES · PART {i} OF {len(ARTICLES)}", color=accent, fontsize=13 * s, weight="bold")
    y = 150 * s
    for ln in textwrap.wrap(title, 38):
        ax.text(72 * s, y, ln, color=INK, fontsize=34 * s, weight="bold", va="top"); y += 52 * s
    y += 14 * s
    for ln in textwrap.wrap(sub, 70):
        ax.text(72 * s, y, ln, color=BODY, fontsize=16 * s, va="top"); y += 28 * s
    ax.plot([72 * s, w - 72 * s], [h - 82 * s, h - 82 * s], color=RULE, lw=1)
    ax.text(72 * s, h - 48 * s, "Research prototype · synthetic data · numbers traced to recorded runs", color=MUTED, fontsize=12 * s)
    ax.text(w - 72 * s, h - 48 * s, "QueryAlchemist", color=INK, fontsize=12 * s, weight="bold", ha="right")
    fig.savefig(path, dpi=100)
    plt.close(fig)


def main():
    try:
        import cairosvg
    except ImportError:
        cairosvg = None
    for i, (accent, title, sub) in enumerate(ARTICLES, 1):
        if cairosvg is None:
            _matplotlib_card(i, accent, title, sub, 1200, 627, OUT / f"article{i}_card_1200x627.png")
            _matplotlib_card(i, accent, title, sub, 1000, 420, OUT / f"article{i}_cover_1000x420.png")
            print("wrote article", i, "(matplotlib fallback)")
            continue
        for kind, (w, h), scale in (("card_1200x627", (1200, 627), 1), ("cover_1000x420", (1000, 420), 2)):
            svg = card(i, accent, title, sub, w, h)
            cairosvg.svg2png(bytestring=svg.encode(), write_to=str(OUT / f"article{i}_{kind}.png"), scale=scale)
        print("wrote article", i)


if __name__ == "__main__":
    main()
