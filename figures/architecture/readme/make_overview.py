"""Draws the README's system overview (light and dark) with Pillow and the Inter typeface.

    python figures/architecture/readme/make_overview.py [--fonts DIR]     # DIR holds Inter-SemiBold.otf and Inter-Regular.otf

A simplified view of arch_01 for the README: the same components and defaults (runtime 2.0.1), fewer words. Colours keep the
visual language of figures/architecture/: orange a model reasons, blue deterministic code, green offline construction, grey the
analyst, purple the database. Coordinates are in display pixels; the image is drawn at three times that size."""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

S = 3
W, H = 1100, 690
OKABE = {"orange": "#E69F00", "blue": "#0072B2", "green": "#009E73", "purple": "#CC79A7"}
THEMES = {
    "light": {"band": "#f5f6f8", "band_title": "#57606a", "ink": "#1f2328", "sub": "#59636e", "arrow": "#57606a", "label": "#59636e", "badge": "#1f2328", "badge_ink": "#ffffff",
              "pill": "#ffffff", "pill_line": "#d0d7de",
              "kinds": {"code": ("#e8f1f8", OKABE["blue"]), "model": ("#fdf3e1", OKABE["orange"]), "offline": ("#e5f4ef", OKABE["green"]),
                        "analyst": ("#eeeff1", "#6e7781"), "db": ("#f8ecf3", OKABE["purple"])}},
    "dark": {"band": "#161b22", "band_title": "#8b949e", "ink": "#e6edf3", "sub": "#9198a1", "arrow": "#8b949e", "label": "#9198a1", "badge": "#e6edf3", "badge_ink": "#0d1117",
             "pill": "#0d1117", "pill_line": "#30363d",
             "kinds": {"code": ("#10263a", "#56B4E9"), "model": ("#2d2210", OKABE["orange"]), "offline": ("#0f2a22", OKABE["green"]),
                       "analyst": ("#22272e", "#8b949e"), "db": ("#2a1a24", OKABE["purple"])}},
}


class Canvas:
    def __init__(self, theme: dict, fonts: Path):
        self.t, self.fonts = theme, fonts
        self.im = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.im)

    def font(self, size, bold=False):
        return ImageFont.truetype(str(self.fonts / ("Inter-SemiBold.otf" if bold else "Inter-Regular.otf")), round(size * S))

    def text(self, x, y, s, size=12.5, bold=False, color=None, anchor="la"):
        self.d.text((x * S, y * S), s, font=self.font(size, bold), fill=color or self.t["ink"], anchor=anchor)

    def width(self, s, size=12.5, bold=False):
        return self.d.textlength(s, font=self.font(size, bold)) / S

    def band(self, x0, y0, x1, y1, title, note=None):
        self.d.rounded_rectangle([x0 * S, y0 * S, x1 * S, y1 * S], radius=10 * S, fill=self.t["band"])
        self.text(x0 + 14, y0 + 10, title, size=11.5, bold=True, color=self.t["band_title"])
        if note:
            self.text(x0 + 14 + self.width(title, 11.5, True) + 10, y0 + 10, note, size=11.5, color=self.t["band_title"])

    def box(self, x0, y0, x1, y1, kind, title, lines=(), step=None, dashed=False):
        fill, line = self.t["kinds"][kind]
        self.d.rounded_rectangle([x0 * S, y0 * S, x1 * S, y1 * S], radius=7 * S, fill=fill, outline=line, width=round(1.6 * S))
        block = 18 + 15 * len(lines)
        y = (y0 + y1) / 2 - block / 2
        cx = (x0 + x1) / 2
        self.text(cx, y, title, size=14, bold=True, anchor="ma")
        for i, s in enumerate(lines):
            self.text(cx, y + 20 + 15 * i, s, size=11.5, color=self.t["sub"], anchor="ma")
        if step is not None:
            self.badge(x0 + 2, y0 + 2, step)

    def badge(self, cx, cy, n):
        r = 9.5
        self.d.ellipse([(cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S], fill=self.t["badge"])
        self.text(cx, cy + 0.5, str(n), size=11, bold=True, color=self.t["badge_ink"], anchor="mm")

    def arrow(self, pts, label=None, at=None, both=False, dashed=False, color=None):
        c = color or self.t["arrow"]
        pts = [(x * S, y * S) for x, y in pts]
        w = round(1.5 * S)
        for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
            self.d.line([(xa, ya), (xb, yb)], fill=c, width=w)
        for (xa, ya), (xb, yb) in ([(pts[-2], pts[-1])] + ([(pts[1], pts[0])] if both else [])):
            self.head(xa, ya, xb, yb, c)
        if label:
            x, y, anchor = at
            self.text(x, y, label, size=11, color=self.t["label"], anchor=anchor)

    def head(self, xa, ya, xb, yb, c):
        import math
        a = math.atan2(yb - ya, xb - xa)
        L, Wd = 9 * S, 4.2 * S
        p1 = (xb - L * math.cos(a) + Wd * math.sin(a), yb - L * math.sin(a) - Wd * math.cos(a))
        p2 = (xb - L * math.cos(a) - Wd * math.sin(a), yb - L * math.sin(a) + Wd * math.cos(a))
        self.d.polygon([(xb, yb), p1, p2], fill=c)

    def person(self, cx, cy, color):
        self.d.ellipse([(cx - 7) * S, (cy - 16) * S, (cx + 7) * S, (cy - 2) * S], fill=color)
        self.d.pieslice([(cx - 14) * S, (cy + 1) * S, (cx + 14) * S, (cy + 27) * S], 180, 360, fill=color)

    def cylinder(self, x0, y0, x1, y1, lines):
        fill, line = self.t["kinds"]["db"]
        e = 9
        w = round(1.6 * S)
        self.d.rectangle([x0 * S, (y0 + e) * S, x1 * S, (y1 - e) * S], fill=fill)
        self.d.ellipse([x0 * S, (y1 - 2 * e) * S, x1 * S, y1 * S], fill=fill, outline=line, width=w)
        self.d.rectangle([x0 * S + w, (y0 + e) * S, x1 * S - w, (y1 - e) * S], fill=fill)
        self.d.line([x0 * S, (y0 + e) * S, x0 * S, (y1 - e) * S], fill=line, width=w)
        self.d.line([x1 * S, (y0 + e) * S, x1 * S, (y1 - e) * S], fill=line, width=w)
        self.d.ellipse([x0 * S, y0 * S, x1 * S, (y0 + 2 * e) * S], fill=fill, outline=line, width=w)
        cx = (x0 + x1) / 2
        self.text(cx, y0 + 30, lines[0], size=14, bold=True, anchor="ma")
        for i, s in enumerate(lines[1:]):
            self.text(cx, y0 + 50 + 15 * i, s, size=11.5, color=self.t["sub"], anchor="ma")


def draw(theme: dict, fonts: Path) -> Image.Image:
    c = Canvas(theme, fonts)
    # ---------------------------------------------------------------- offline
    c.band(20, 14, 1080, 138, "OFFLINE  ·  KNOWLEDGE CONSTRUCTION", "no model call; rebuilt byte for byte")
    ob = [(40, 240, "Exposed cases", ["10,490 questions and scenarios"]), (290, 490, "Parse and verify", ["sqlglot ASTs, pandas oracle"]),
          (540, 740, "Distil", ["patterns, recipes, playbooks"]), (860, 1060, "Knowledge pack", ["192 entries, 66 verified", "templates; read-only"])]
    for x0, x1, t, ls in ob:
        c.box(x0, 46, x1, 122, "offline", t, ls)
    for (a, b) in zip(ob, ob[1:]):
        c.arrow([(a[1], 84), (b[0], 84)])
    # ---------------------------------------------------------------- online
    c.band(170, 162, 1080, 440, "ONLINE  ·  ONE CONSULTATION TURN")
    pill = "≤ 240 s   ·   ≤ 4 model calls   ·   ≤ 6 retrievals   ·   ≤ 1 repair"
    pw = c.width(pill, 11) + 22
    px = 182 + c.width("ONLINE  ·  ONE CONSULTATION TURN", 11.5, True) + 14
    c.d.rounded_rectangle([px * S, 167 * S, (px + pw) * S, 187 * S], radius=10 * S, fill=theme["pill"], outline=theme["pill_line"], width=S)
    c.text(px + 11, 177, pill, size=11, color=theme["sub"], anchor="lm")
    # 1 gather: a panel with three services
    fill, line = theme["kinds"]["code"]
    c.d.rounded_rectangle([190 * S, 202 * S, 380 * S, 424 * S], radius=7 * S, fill=fill, outline=line, width=round(1.6 * S))
    c.badge(192, 204, 1)
    c.text(285, 212, "Gather context", size=14, bold=True, anchor="ma")
    c.text(285, 231, "progressive, under a budget", size=11.5, color=theme["sub"], anchor="ma")
    chips = [("Catalogue and scope", "per principal"), ("Schema RAG", "BM25 over tables, columns"), ("PK/FK graph", "declared keys only")]
    for i, (t, s) in enumerate(chips):
        y = 254 + 56 * i
        c.d.rounded_rectangle([204 * S, y * S, 366 * S, (y + 46) * S], radius=6 * S, fill=theme["pill"], outline=line, width=S)
        c.text(285, y + 8, t, size=12.5, bold=True, anchor="ma")
        c.text(285, y + 26, s, size=11, color=theme["sub"], anchor="ma")
    # 2 decide (model)
    c.box(436, 228, 596, 344, "model", "Decide", ["LLM picks one typed", "action (9 kinds)", "strict JSON schema"], step=2)
    c.arrow([(380, 262), (436, 262)])
    c.arrow([(436, 312), (380, 312)], "retrieve", (408, 318, "ma"))
    # 3 act (code) and the workspace
    c.box(630, 202, 820, 300, "code", "Act", ["code carries it out:", "recommend, specify, profile,", "extract, lookup"], step=3)
    c.arrow([(596, 262), (630, 262)])
    c.box(630, 344, 820, 424, "code", "Versioned workspace", ["specification and artifacts;", "a revision marks them stale"])
    c.arrow([(725, 300), (725, 344)], both=True)
    # SQL source
    c.box(860, 202, 1060, 290, "offline", "Verified template", ["analyst's words match:", "reuse, no SQL written"])
    c.box(860, 326, 1060, 424, "model", "LLM writes SQL", ["from the retrieved context;", "profiling SQL is built by code"])
    c.arrow([(820, 236), (860, 236)])
    c.arrow([(820, 280), (840, 280), (840, 378), (860, 378)])
    c.arrow([(960, 122), (960, 202)], "templates", (966, 150, "la"))
    # ---------------------------------------------------------------- analyst
    ga = theme["kinds"]["analyst"]
    c.d.rounded_rectangle([20 * S, 222 * S, 140 * S, 352 * S], radius=7 * S, fill=ga[0], outline=ga[1], width=round(1.6 * S))
    c.person(80, 256, ga[1])
    c.text(80, 296, "Analyst", size=14, bold=True, anchor="ma")
    c.text(80, 316, "states the goal,", size=11.5, color=theme["sub"], anchor="ma")
    c.text(80, 331, "decides, approves", size=11.5, color=theme["sub"], anchor="ma")
    c.arrow([(140, 262), (190, 262)], "goal", (165, 246, "ma"))
    c.arrow([(190, 312), (140, 312)], "replies", (165, 318, "ma"))
    # ---------------------------------------------------------------- governed execution
    c.band(170, 466, 1080, 600, "GOVERNED EXECUTION", "nothing runs unseen")
    ex = [("code", "Static checks", ["names, joins, output", "contract; ≤ 1 repair"]), ("analyst", "Approval", ["bound to the exact", "SQL, schema, principal"]),
          ("code", "Read-only run", ["read-only role,", "timeout, row cap"]), ("code", "Verify", ["per property; meaning", "stays unestablished"]),
          ("code", "Export", ["dataset, SQL, spec,", "provenance"])]
    xs = [190 + 179 * i for i in range(5)]
    for i, (k, t, ls) in enumerate(ex):
        c.box(xs[i], 500, xs[i] + 154, 584, k, t, ls, step=i + 4)
    for i in range(4):
        c.arrow([(xs[i] + 154, 542), (xs[i + 1], 542)])
    c.arrow([(1060, 246), (1070, 246), (1070, 452), (267, 452), (267, 500)], "one SQL statement", (660, 437, "ma"))
    c.d.line([(1060 * S, 378 * S), (1070 * S, 378 * S)], fill=theme["arrow"], width=round(1.5 * S))
    # ---------------------------------------------------------------- database
    c.cylinder(25, 470, 135, 586, ["PostgreSQL", "100 tables", "140 foreign keys"])
    c.arrow([(80, 470), (80, 404), (190, 404)], "catalogue", (88, 388, "la"))
    c.arrow([(80, 586), (80, 616), (625, 616), (625, 584)], "executes approved SQL only", (352, 622, "ma"))
    # ---------------------------------------------------------------- legend
    items = [("model", "a model reasons"), ("code", "deterministic code"), ("offline", "offline knowledge"), ("analyst", "the analyst"), ("db", "database")]
    x = 190
    for k, label in items:
        f, l = theme["kinds"][k]
        c.d.rounded_rectangle([x * S, 652 * S, (x + 22) * S, 668 * S], radius=4 * S, fill=f, outline=l, width=round(1.4 * S))
        c.text(x + 30, 660, label, size=11.5, color=theme["sub"], anchor="lm")
        x += 30 + c.width(label, 11.5) + 34
    c.badge(x + 6, 660, 1)
    c.text(x + 22, 660, "steps of a turn, in order", size=11.5, color=theme["sub"], anchor="lm")
    return c.im


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fonts", default="/usr/share/fonts/opentype/inter")
    a = ap.parse_args()
    out = Path(__file__).resolve().parent
    for name, theme in THEMES.items():
        draw(theme, Path(a.fonts)).save(out / f"overview-{name}.png", optimize=True)


if __name__ == "__main__":
    main()
