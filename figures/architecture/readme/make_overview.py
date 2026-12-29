"""Draws the README's system overview as SVG (the vector source) and PNG, in light and dark.

    PYTHONPATH=<dir with cairosvg> python figures/architecture/readme/make_overview.py

A simplified view of arch_01 for the README: the same components and defaults (runtime 2.0.1), fewer words. Three panels read
top-down: (a) offline knowledge construction, (b) one online consultation turn, (c) governed execution. Node colour says who acts:
orange a model reasons, blue deterministic code, green offline knowledge, grey the analyst, purple the database. Solid edges carry
data or artifacts; dashed edges carry control (one component invoking another). The PNG is rendered from the SVG with cairosvg and
the Inter typeface; without cairosvg only the SVG is written."""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

W, H, SCALE = 1200, 716, 3
FONT = "Inter, 'Helvetica Neue', Arial, sans-serif"
KIND = {  # light fill, light stroke, dark fill, dark stroke
    "model": ("#fdf4e3", "#d98e00", "#2b2111", "#e6a23c"),
    "code": ("#eaf2f9", "#2f74b5", "#11243a", "#5aa8e0"),
    "knowledge": ("#e8f5f0", "#16936b", "#0f2a22", "#3cb58a"),
    "analyst": ("#f0f1f3", "#6e7781", "#22272e", "#8b949e"),
    "db": ("#f8edf4", "#b3608f", "#2a1a24", "#cf7fae"),
}
THEMES = {
    "light": {"i": 0, "panel": "#f6f8fa", "panel_line": "#e1e4e8", "ink": "#1f2328", "sub": "#57606a", "muted": "#6e7781",
              "edge": "#57606a", "chip": "#ffffff", "badge": "#1f2328", "badge_ink": "#ffffff", "label_bg": "#ffffff"},
    "dark": {"i": 2, "panel": "#161b22", "panel_line": "#30363d", "ink": "#e6edf3", "sub": "#9da7b3", "muted": "#8b949e",
             "edge": "#9da7b3", "chip": "#0d1117", "badge": "#e6edf3", "badge_ink": "#0d1117", "label_bg": "#0d1117"},
}


class Svg:
    def __init__(self, t: dict):
        self.t, self.out = t, []

    def fill(self, kind):
        return KIND[kind][self.t["i"]]

    def stroke(self, kind):
        return KIND[kind][self.t["i"] + 1]

    def add(self, s):
        self.out.append(s)

    def text(self, x, y, s, size=11, weight=400, color=None, anchor="start"):
        self.add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" fill="{color or self.t["ink"]}" '
                 f'text-anchor="{anchor}">{escape(s)}</text>')

    # ------------------------------------------------------------------ shapes
    def panel(self, y0, y1, letter, title, notes):
        self.add(f'<rect x="156" y="{y0}" width="{W - 172}" height="{y1 - y0}" rx="12" fill="{self.t["panel"]}" stroke="{self.t["panel_line"]}"/>')
        self.text(172, y0 + 24, f"({letter})", 12, 600, self.t["muted"])
        for i, line in enumerate(title):
            self.text(172, y0 + 44 + 16 * i, line, 12.5, 600)
        y = y0 + 44 + 16 * len(title) + 8
        for line in notes:
            self.text(172, y, line, 10.2, 400, self.t["sub"])
            y += 14

    def box(self, x0, y0, x1, y1, kind, title, lines=(), step=None, icon=True):
        self.add(f'<rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" rx="8" fill="{self.fill(kind)}" stroke="{self.stroke(kind)}" stroke-width="1.3"/>')
        block = 16 + 14.5 * len(lines)
        y = (y0 + y1) / 2 - block / 2 + 12
        cx = (x0 + x1) / 2
        self.text(cx, y, title, 13.5, 600, anchor="middle")
        for i, s in enumerate(lines):
            self.text(cx, y + 19 + 14.5 * i, s, 10.8, 400, self.t["sub"], "middle")
        if icon:
            self.icon(x1 - 14, y0 + 14, kind)
        if step is not None:
            self.badge(x0, y0, step)

    def badge(self, cx, cy, n):
        self.add(f'<circle cx="{cx}" cy="{cy}" r="9" fill="{self.t["badge"]}"/>')
        self.text(cx, cy + 3.8, str(n), 10.5, 700, self.t["badge_ink"], "middle")

    def icon(self, cx, cy, kind):
        c = self.stroke(kind)
        if kind == "model":    # a four-point spark
            self.add(f'<path d="M{cx},{cy - 6} Q{cx + 1},{cy - 1} {cx + 6},{cy} Q{cx + 1},{cy + 1} {cx},{cy + 6} Q{cx - 1},{cy + 1} {cx - 6},{cy} '
                     f'Q{cx - 1},{cy - 1} {cx},{cy - 6}Z" fill="{c}"/>')
        elif kind == "code":   # angle brackets
            self.add(f'<path d="M{cx - 2},{cy - 5} L{cx - 6},{cy} L{cx - 2},{cy + 5} M{cx + 2},{cy - 5} L{cx + 6},{cy} L{cx + 2},{cy + 5}" '
                     f'fill="none" stroke="{c}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>')
        elif kind == "knowledge":  # stacked layers
            for dy in (-3.5, 0.5, 4.5):
                self.add(f'<path d="M{cx - 6},{cy + dy} L{cx},{cy + dy - 3} L{cx + 6},{cy + dy} L{cx},{cy + dy + 3}Z" fill="{self.fill(kind)}" '
                         f'stroke="{c}" stroke-width="1.2" stroke-linejoin="round"/>')
        elif kind == "analyst":
            self.person(cx, cy, c, 0.45)

    def person(self, cx, cy, color, s=1.0):
        self.add(f'<circle cx="{cx}" cy="{cy - 7 * s}" r="{6.5 * s}" fill="{color}"/>')
        self.add(f'<path d="M{cx - 13 * s},{cy + 14 * s} Q{cx - 13 * s},{cy + 1 * s} {cx},{cy + 1 * s} Q{cx + 13 * s},{cy + 1 * s} {cx + 13 * s},{cy + 14 * s}Z" fill="{color}"/>')

    def cylinder(self, x0, y0, x1, y1, lines):
        f, c = self.fill("db"), self.stroke("db")
        e, cx = 8, (x0 + x1) / 2
        rx = (x1 - x0) / 2
        self.add(f'<path d="M{x0},{y0 + e} L{x0},{y1 - e} A{rx},{e} 0 0 0 {x1},{y1 - e} L{x1},{y0 + e}" fill="{f}" stroke="{c}" stroke-width="1.3"/>')
        self.add(f'<ellipse cx="{cx}" cy="{y0 + e}" rx="{rx}" ry="{e}" fill="{f}" stroke="{c}" stroke-width="1.3"/>')
        self.text(cx, y0 + 40, lines[0], 13.5, 600, anchor="middle")
        for i, s in enumerate(lines[1:]):
            self.text(cx, y0 + 59 + 14.5 * i, s, 10.8, 400, self.t["sub"], "middle")

    # ------------------------------------------------------------------ edges
    def edge(self, pts, dashed=False, both=False, label=None, at=None, anchor="middle", on_line=False):
        d = "M" + " L".join(f"{x},{y}" for x, y in pts)
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        start = ' marker-start="url(#head)"' if both else ""
        self.add(f'<path d="{d}" fill="none" stroke="{self.t["edge"]}" stroke-width="1.4" stroke-linejoin="round"{dash}{start} marker-end="url(#head)"/>')
        if label:
            x, y = at
            if on_line:
                w = len(label) * 5.9 + 14
                self.add(f'<rect x="{x - w / 2:.1f}" y="{y - 9}" width="{w:.1f}" height="16" rx="8" fill="{self.t["label_bg"]}" stroke="{self.t["panel_line"]}"/>')
                self.text(x, y + 3, label, 10.2, 500, self.t["sub"], "middle")
            else:
                self.text(x, y, label, 10.2, 500, self.t["sub"], anchor)

    def svg(self):
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">'
                f'<defs><marker id="head" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
                f'<path d="M0,0.8 L10,5 L0,9.2 Z" fill="{self.t["edge"]}"/></marker></defs>')
        return head + "".join(self.out) + "</svg>"


def draw(t: dict) -> str:
    g = Svg(t)
    # (a) offline ------------------------------------------------------------------------------------------------------
    g.panel(12, 132, "a", ["Offline knowledge", "construction"], ["no model call;", "rebuilt byte for byte"])
    xs = [300, 526, 752, 978]
    ob = [("Exposed cases", ["curated questions", "and scenarios"]), ("Parse and verify", ["sqlglot ASTs,", "pandas oracle"]),
          ("Distil", ["patterns, recipes,", "playbooks"]), ("Knowledge pack", ["patterns and verified", "templates; read-only"])]
    for x, (title, lines) in zip(xs, ob):
        g.box(x, 34, x + 190, 110, "knowledge", title, lines)
    for a, b in zip(xs, xs[1:]):
        g.edge([(a + 190, 72), (b - 2, 72)])
    # (b) online -------------------------------------------------------------------------------------------------------
    g.panel(156, 456, "b", ["One consultation", "turn"], ["≤ 240 s · ≤ 4 model calls", "≤ 6 retrievals · ≤ 1 repair"])
    # 1 gather: a panel of three services
    g.add(f'<rect x="300" y="172" width="170" height="268" rx="8" fill="{g.fill("code")}" stroke="{g.stroke("code")}" stroke-width="1.3"/>')
    g.badge(300, 172, 1)
    g.icon(456, 186, "code")
    g.text(385, 198, "Gather context", 13.5, 600, anchor="middle")
    g.text(385, 216, "progressive, budgeted", 10.8, 400, t["sub"], "middle")
    chips = [("Catalogue and scope", "per principal"), ("Schema RAG", "BM25 over tables, columns"), ("PK/FK graph", "declared keys only")]
    for i, (title, sub) in enumerate(chips):
        y = 232 + 66 * i
        g.add(f'<rect x="312" y="{y}" width="146" height="54" rx="6" fill="{t["chip"]}" stroke="{g.stroke("code")}" stroke-opacity="0.55"/>')
        g.text(385, y + 22, title, 12, 600, anchor="middle")
        g.text(385, y + 39, sub, 10.3, 400, t["sub"], "middle")
    # 2 decide (model)
    g.box(518, 246, 668, 366, "model", "Decide", ["LLM picks one typed", "action (9 kinds),", "strict JSON schema"], step=2)
    g.edge([(470, 280), (516, 280)], label="context", at=(494, 272))
    g.edge([(518, 334), (472, 334)], dashed=True, label="retrieve", at=(494, 352))
    # 3 act (code) and the versioned workspace
    g.box(704, 172, 884, 276, "code", "Act", ["code carries it out:", "recommend, specify,", "profile, extract, lookup"], step=3)
    g.edge([(668, 280), (686, 280), (686, 224), (702, 224)], dashed=True)
    g.box(704, 330, 884, 440, "code", "Versioned workspace", ["specification and", "artifacts; a revision", "marks them stale"])
    g.edge([(794, 278), (794, 328)], both=True)
    # where the SQL comes from
    g.box(926, 172, 1168, 270, "knowledge", "Verified template", ["the analyst's words match:", "reuse it, no SQL written"])
    g.box(926, 330, 1168, 440, "model", "LLM writes SQL", ["from the retrieved context;", "profiling SQL is built by code"])
    g.edge([(884, 210), (924, 210)], dashed=True, label="lookup", at=(904, 202))
    g.edge([(884, 250), (904, 250), (904, 385), (924, 385)], dashed=True, label="extract", at=(898, 300), anchor="end")
    g.edge([(1073, 110), (1073, 170)], label="templates", at=(1081, 150), anchor="start")
    # the analyst
    g.add(f'<rect x="16" y="226" width="120" height="132" rx="8" fill="{g.fill("analyst")}" stroke="{g.stroke("analyst")}" stroke-width="1.3"/>')
    g.person(76, 262, g.stroke("analyst"))
    g.text(76, 306, "Analyst", 13.5, 600, anchor="middle")
    g.text(76, 324, "states the goal,", 10.8, 400, t["sub"], "middle")
    g.text(76, 338, "decides, approves", 10.8, 400, t["sub"], "middle")
    g.edge([(136, 270), (298, 270)], label="goal", at=(150, 262), anchor="start")
    g.edge([(300, 320), (138, 320)], label="replies", at=(150, 336), anchor="start")
    # (c) governed execution -------------------------------------------------------------------------------------------
    g.panel(480, 608, "c", ["Governed", "execution"], ["nothing runs unseen"])
    ex = [("code", "Static checks", ["names, joins, output", "contract; ≤ 1 repair"]), ("analyst", "Approval", ["bound to the exact SQL,", "schema and principal"]),
          ("code", "Read-only run", ["read-only role,", "timeout, row cap"]), ("code", "Verify", ["per property; meaning", "stays unestablished"]),
          ("code", "Export", ["dataset, SQL, spec,", "provenance"])]
    xe = [300 + 179 * i for i in range(5)]
    for i, (kind, title, lines) in enumerate(ex):
        g.box(xe[i], 504, xe[i] + 152, 588, kind, title, lines, step=i + 4)
    for i in range(4):
        g.edge([(xe[i] + 152, 546), (xe[i + 1] - 2, 546)])
    # the one SQL statement, from either source, into the checks
    g.add(f'<path d="M1168,221 L1176,221 M1168,385 L1176,385" stroke="{t["edge"]}" stroke-width="1.4" fill="none"/>')
    g.edge([(1176, 221), (1176, 468), (376, 468), (376, 502)], label="one SQL statement", at=(760, 468), on_line=True)
    # the database
    g.cylinder(26, 492, 126, 600, ["PostgreSQL", "credit schema", "foreign keys"])
    g.edge([(76, 492), (76, 424), (298, 424)], label="catalogue", at=(150, 416), anchor="start")
    g.edge([(76, 600), (76, 632), (734, 632), (734, 590)], label="executes approved SQL only", at=(405, 626))
    # legend -----------------------------------------------------------------------------------------------------------
    y, x = 678, 300
    for kind, label in [("model", "a model reasons"), ("code", "deterministic code"), ("knowledge", "offline knowledge"), ("analyst", "the analyst"), ("db", "database")]:
        g.add(f'<rect x="{x}" y="{y - 9}" width="20" height="14" rx="3.5" fill="{g.fill(kind)}" stroke="{g.stroke(kind)}" stroke-width="1.2"/>')
        g.text(x + 27, y + 2, label, 10.8, 400, t["sub"])
        x += 27 + len(label) * 5.8 + 22
    y2 = 700
    g.edge([(300, y2 - 3), (330, y2 - 3)])
    g.text(338, y2 + 1, "data or artifact", 10.8, 400, t["sub"])
    g.edge([(450, y2 - 3), (480, y2 - 3)], dashed=True)
    g.text(488, y2 + 1, "control: one component invokes another", 10.8, 400, t["sub"])
    g.badge(732, y2 - 3, 1)
    g.text(746, y2 + 1, "steps of a turn, in order", 10.8, 400, t["sub"])
    return g.svg()


def main() -> None:
    out = Path(__file__).resolve().parent
    try:
        import cairosvg
    except ImportError:
        cairosvg = None
    for name, theme in THEMES.items():
        svg = draw(theme)
        (out / f"overview-{name}.svg").write_text(svg)
        if cairosvg:
            cairosvg.svg2png(bytestring=svg.encode(), write_to=str(out / f"overview-{name}.png"), output_width=W * SCALE, output_height=H * SCALE)


if __name__ == "__main__":
    main()
