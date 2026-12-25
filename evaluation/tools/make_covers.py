"""Draws the title cards of the four engineering articles (docs/articles/figures/covers): a 1000x420 cover and a 1200x627 card each, in the
figure style (Inter, thin rules, one accent per article). They carry no data. Usage: python evaluation/tools/make_covers.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from diagram import esc, wrap  # noqa: E402
from figtools import FONT  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "docs" / "articles" / "figures" / "covers"
INK, BODY, MUTED, RULE, BG = "#1a1a1a", "#4a4a4a", "#6b6b6b", "#dfe2e6", "#f7f8fa"
ARTICLES = [
    ("#257de0", "Beyond Text-to-SQL: Building a Conversational AI Data Consultant",
     "What a governed, analyst-in-the-loop pipeline adds to a language model that writes SQL, and what two evaluations say it did and did not deliver"),
    ("#00a37f", "Scaling Governed Analytics to Ten Million Records",
     "What the governed path from a compiled statement to a delivered file costs as source data and delivered data grow"),
    ("#d27b00", "Scaling an LLM Analytics System: From Serving Throughput to Correct Dataset Delivery",
     "Three layers of throughput, three different denominators, and the one number a data scientist cares about"),
    ("#c8312b", "When Verified SQL Is Still Wrong: Engineering Versioned Intent Contracts",
     "A recorded failure, five layers of correctness, and what a contract between interpretation and execution can and cannot check"),
]


def card(i, accent, title, sub, w, h):
    s = w / 1200                                     # one layout, scaled to the card's width
    x, y = 72 * s, 92 * s
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" {FONT}>',
           f'<title>Part {i} of 4: {esc(title)}</title><desc>Title card; no data.</desc>',
           f'<rect width="{w}" height="{h}" fill="{BG}"/>', f'<rect width="{10 * s:.1f}" height="{h}" fill="{accent}"/>',
           f'<text x="{x:.1f}" y="{y:.1f}" font-size="{17 * s:.1f}" font-weight="600" fill="{accent}" letter-spacing="{1.6 * s:.1f}">QUERYALCHEMIST ENGINEERING SERIES · PART {i} OF 4</text>']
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


def main():
    import cairosvg
    for i, (accent, title, sub) in enumerate(ARTICLES, 1):
        for kind, (w, h), scale in (("card_1200x627", (1200, 627), 1), ("cover_1000x420", (1000, 420), 2)):
            svg = card(i, accent, title, sub, w, h)
            cairosvg.svg2png(bytestring=svg.encode(), write_to=str(OUT / f"article{i}_{kind}.png"), scale=scale)
        print("wrote article", i)


if __name__ == "__main__":
    main()
