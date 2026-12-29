"""Draws the README's results strip (light and dark) with Pillow and the Inter typeface.

    python figures/brand/make_highlights.py [--fonts DIR]      # DIR holds Inter-SemiBold.otf and Inter-Regular.otf

Four stat tiles from the v2.0.0 held-out evaluation, stated as percentages. Every value comes from docs/evidence/FINAL_CLAIMS.csv:
I-SUP-E12a (0.7614 to 0.9432 pipeline-complete; misses 23.9% to 5.7%, 76% fewer), I-SUP-E13a (0.7667 to 0.9667 complete required
tables, no model), I-SUP-E14b (calls -50.0%, prompt tokens -42.1%, time -32.6%), I-SUP-E15b (governed profiling 24/30 against 2/30,
80.0% against 6.7%). Sample sizes are in the README's Selected results table."""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

S = 3
W, H = 1100, 176
OKABE = {"orange": "#E69F00", "blue": "#0072B2", "green": "#009E73", "purple": "#CC79A7"}
THEMES = {
    "light": {"card": "#ffffff", "line": "#d0d7de", "ink": "#1f2328", "sub": "#59636e", "good": "#1a7f37", "accent": {"blue": OKABE["blue"]}},
    "dark": {"card": "#0d1117", "line": "#30363d", "ink": "#e6edf3", "sub": "#9198a1", "good": "#3fb950", "accent": {"blue": "#56B4E9"}},
}
TILES = [  # (accent, value, label lines, delta)
    ("blue", "94%", ["complete schema retrieval", "with the foreign-key graph"], "↑ from 76%  ·  76% fewer misses"),
    ("blue", "97%", ["required tables found", "with no model call"], "↑ from 77%"),
    ("green", "−50%", ["model calls when a request", "matches a verified query"], "−42% prompt tokens  ·  −33% time"),
    ("orange", "80%", ["consultations profiled by the", "lean governed path"], "vs 7% for the full pipeline"),
]


def draw(theme: dict, fonts: Path) -> Image.Image:
    f = lambda name, size: ImageFont.truetype(str(fonts / name), round(size * S))
    im = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    gap, n = 16, len(TILES)
    tw = (W - gap * (n - 1) - 2) / n
    for i, (acc, value, label, delta) in enumerate(TILES):
        x0 = 1 + i * (tw + gap)
        x1, y0, y1 = x0 + tw, 1, H - 1
        d.rounded_rectangle([x0 * S, y0 * S, x1 * S, y1 * S], radius=10 * S, fill=theme["card"], outline=theme["line"], width=S)
        colour = theme["accent"].get(acc, OKABE[acc])
        d.rounded_rectangle([(x0 + 18) * S, 20 * S, (x0 + 46) * S, 24 * S], radius=2 * S, fill=colour)
        d.text(((x0 + 18) * S, 34 * S), value, font=f("Inter-SemiBold.otf", 40), fill=theme["ink"])
        for j, line in enumerate(label):
            d.text(((x0 + 18) * S, (96 + 19 * j) * S), line, font=f("Inter-Regular.otf", 14), fill=theme["sub"])
        d.text(((x0 + 18) * S, 146 * S), delta, font=f("Inter-SemiBold.otf", 13), fill=theme["good"])
    return im


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fonts", default="/usr/share/fonts/opentype/inter")
    a = ap.parse_args()
    out = Path(__file__).resolve().parent
    for name, theme in THEMES.items():
        draw(theme, Path(a.fonts)).save(out / f"highlights-{name}.png", optimize=True)


if __name__ == "__main__":
    main()
