"""Draws the README banner (light and dark) with Pillow and the Inter typeface.

    python figures/brand/make_banner.py [--fonts DIR]      # DIR holds Inter-Bold.otf and Inter-Regular.otf (default /usr/share/fonts/opentype/inter)

Colours are the Okabe-Ito set of the architecture diagrams: blue for deterministic code, purple for the database, orange for the model, green for a verified result; the dark banner's title uses the set's sky blue for contrast."""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OI = {"orange": "#E69F00", "blue": "#0072B2", "green": "#009E73", "purple": "#CC79A7"}
THEMES = {
    "light": {"bg": (255, 255, 255, 0), "ink": "#1a1a1a", "body": "#3d3d3d", "muted": "#666666", "line": "#a6a6a6", "card": "#ffffff", "accent": "#0072B2"},
    "dark": {"bg": (13, 17, 23, 0), "ink": "#e6edf3", "body": "#c9d1d9", "muted": "#8b949e", "line": "#6e7681", "card": "#161b22", "accent": "#56B4E9"},
}
S = 2                                                     # drawn at twice the display size (1280 x 240) for sharp text


def draw(theme: dict, fonts: Path) -> Image.Image:
    f = lambda name, size: ImageFont.truetype(str(fonts / name), size * S)
    im = Image.new("RGBA", (1280 * S, 240 * S), theme["bg"])
    d = ImageDraw.Draw(im)
    p = lambda *xy: [v * S for v in xy]
    title = f("Inter-Bold.otf", 66)
    d.text(p(40, 38), "Query", font=title, fill=theme["ink"])
    d.text((40 * S + d.textlength("Query", font=title), 38 * S), "Alchemist", font=title, fill=theme["accent"])
    d.text(p(42, 128), "An LLM agent that turns a credit-modelling goal into a verified dataset", font=f("Inter-Regular.otf", 25), fill=theme["body"])
    d.text(p(42, 178), "RAG over a relational schema  ·  foreign-key graph  ·  approval-bound read-only SQL  ·  verified reuse",
           font=f("Inter-Regular.otf", 18), fill=theme["muted"])
    nodes = [(930, 95, "blue"), (1005, 58, "purple"), (1005, 135, "purple"), (1080, 95, "blue"), (965, 195, "purple"), (1055, 195, "blue")]
    for a, b in [(0, 1), (0, 2), (1, 3), (2, 3), (2, 4), (4, 5), (3, 5)]:
        d.line(p(*nodes[a][:2], *nodes[b][:2]), fill=theme["line"], width=3 * S)
    for x, y, c in nodes:
        d.ellipse(p(x - 13, y - 13, x + 13, y + 13), fill=OI[c])
    d.line(p(1104, 130, 1132, 130), fill=OI["orange"], width=4 * S)
    d.polygon(p(1128, 120, 1144, 130, 1128, 140), fill=OI["orange"])
    x0, y0, w, h = 1156, 72, 92, 118
    d.rounded_rectangle(p(x0, y0, x0 + w, y0 + h), radius=8 * S, fill=theme["card"], outline=theme["line"], width=2 * S)
    d.rounded_rectangle(p(x0, y0, x0 + w, y0 + 24), radius=8 * S, fill=OI["blue"])
    d.rectangle(p(x0, y0 + 14, x0 + w, y0 + 24), fill=OI["blue"])
    for i in range(1, 4):
        yy = y0 + 24 + i * 23.5
        d.line(p(x0 + 2, yy, x0 + w - 2, yy), fill=theme["line"], width=S)
    d.line(p(x0 + w / 2, y0 + 24, x0 + w / 2, y0 + h - 2), fill=theme["line"], width=S)
    cx, cy = x0 + w, y0 + h
    d.ellipse(p(cx - 18, cy - 18, cx + 18, cy + 18), fill=OI["green"])
    d.line(p(cx - 8, cy, cx - 2, cy + 6, cx + 9, cy - 6), fill="#ffffff", width=4 * S, joint="curve")
    return im


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fonts", default="/usr/share/fonts/opentype/inter")
    a = ap.parse_args()
    out = Path(__file__).resolve().parent
    for name, theme in THEMES.items():
        draw(theme, Path(a.fonts)).save(out / f"banner-{name}.png", optimize=True)
    # GitHub's social preview (Settings > General): 1280 x 640, the light banner centred on white with a margin
    card = Image.new("RGB", (1280, 640), "#ffffff")
    b = draw(THEMES["light"], Path(a.fonts)).resize((1160, 218), Image.LANCZOS)
    card.paste(b, (60, 211), b)
    card.save(out / "social-preview.png", optimize=True)


if __name__ == "__main__":
    main()
