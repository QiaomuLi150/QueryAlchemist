"""Shared drawing kit for the architecture diagrams (fig0, fig0b): one font scale, one colour per concept, thin strokes, measured text.

Colour encodes who acts, consistently across both diagrams:
  HUMAN  the analyst's decisions          MODEL  model calls          CODE  deterministic application code
Supporting components (catalogue, model endpoint, audit records) are dashed grey. The three concept strokes pass the dataviz
validator as an all-pairs palette on white (worst CVD delta E 12.3, normal-vision 20.8).
Text is measured with the Inter font when it is installed, so labels are wrapped to fit their boxes rather than guessed."""
from __future__ import annotations

import html

INK, BODY, MUTED, LINE, BAND = "#1a1a1a", "#4a4a4a", "#6b6b6b", "#4d4d4d", "#f6f7f9"
KIND = {  # stroke, fill
    "human": ("#e0681f", "#fdf2eb"),
    "model": ("#257de0", "#eef4fd"),
    "code": ("#00a37f", "#eaf7f3"),
    "support": ("#8a8a8a", "#ffffff"),
}
TITLE, BODY_SIZE, SMALL = 14.5, 12.5, 11.5
TITLE_LH, BODY_LH = 19, 16.5
PAD_X, PAD_T, PAD_B = 12, 12, 11
BULLET, PARA_GAP = 11, 3
FONT_FILES = {"400": "/usr/share/fonts/opentype/inter/Inter-Regular.otf", "500": "/usr/share/fonts/opentype/inter/Inter-Medium.otf",
              "600": "/usr/share/fonts/opentype/inter/Inter-SemiBold.otf"}
_fonts = {}
esc = lambda s: html.escape(str(s), quote=True)  # noqa: E731


def text_width(s, size, weight="400"):
    try:
        from PIL import ImageFont
        key = (weight, size)
        if key not in _fonts:
            _fonts[key] = ImageFont.truetype(FONT_FILES[weight], int(round(size * 4)))
        return _fonts[key].getlength(str(s)) / 4
    except Exception:                                  # no Pillow or no Inter: a conservative estimate
        return len(str(s)) * size * (0.60 if weight == "600" else 0.56)


def wrap(s, size, width, weight="400"):
    out, cur = [], ""
    for word in str(s).split():
        t = (cur + " " + word).strip()
        if text_width(t, size, weight) <= width or not cur:
            cur = t
        else:
            out.append(cur)
            cur = word
    return out + ([cur] if cur else [])


class Diagram:
    def __init__(self, fig, panel):
        self.f, self.panel = fig, panel
        fig.add('<defs><marker id="ah" viewBox="0 0 8 8" markerWidth="7" markerHeight="7" refX="7.2" refY="4" orient="auto-start-reverse">'
                f'<path d="M0,0.6 L7.6,4 L0,7.4 Z" fill="{LINE}"/></marker></defs>')

    def t(self, x, y, s, size=BODY_SIZE, color=BODY, weight="400", anchor="start", spacing=None):
        ls = f' letter-spacing="{spacing}"' if spacing else ""
        self.f.add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" font-weight="{weight}" text-anchor="{anchor}"{ls}>{esc(s)}</text>')

    # ---- boxes --------------------------------------------------------------------------------------------------
    def box_height(self, w, title, body=(), extra=0):
        tl = wrap(title, TITLE, w - 2 * PAD_X, "600")
        ind = BULLET if len(body) > 1 else 0                 # several points: one bullet each, continuation lines indented
        bl = []
        for para in body:
            for i, ln in enumerate(wrap(para, BODY_SIZE, w - 2 * PAD_X - ind)):
                bl.append((ln, ind > 0 and i == 0))
        gaps = (len(body) - 1) * PARA_GAP if ind else 0
        return PAD_T + 4 + len(tl) * TITLE_LH + (4 + len(bl) * BODY_LH + gaps if bl else 0) + extra + PAD_B, tl, bl

    def box(self, x, y, w, title, body=(), kind="code", dashed=False, h=None, evidence=None, extra=0):
        """A component: concept-coloured stroke, white face, short title, at most a few short body lines. Returns (h, y_after_text)."""
        need, tl, bl = self.box_height(w, title, body, extra)
        h = max(h or 0, need)
        stroke, _ = KIND[kind]
        dash = ' stroke-dasharray="4 3"' if dashed else ""
        self.f.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="4" fill="#ffffff" stroke="{stroke}" stroke-width="{1.2 if dashed else 1.5}"{dash}/>')
        yy = y + PAD_T + TITLE - 1
        for ln in tl:
            self.t(x + PAD_X, yy, ln, TITLE, INK, "600")
            yy += TITLE_LH
        yy += 2
        ind = BULLET if len(body) > 1 else 0
        for k, (ln, first) in enumerate(bl):
            if first and k:
                yy += PARA_GAP
            if first:
                self.f.add(f'<circle cx="{x + PAD_X + 3:.1f}" cy="{yy - 4:.1f}" r="1.8" fill="{MUTED}"/>')
            self.t(x + PAD_X + ind, yy, ln, BODY_SIZE, BODY)
            yy += BODY_LH
        if evidence is not None:
            self.f.points.append({"panel": self.panel, "box": title, "evidence": evidence})
        else:
            self.f.points.append({"panel": self.panel, "box": title})
        return h, yy

    def chip(self, x, y, w, title, body, kind, evidence=None):
        stroke, fill = KIND[kind]
        bl = wrap(body, SMALL, w - 2 * 10)
        h = 10 + 15 + len(bl) * 15 + 8
        self.f.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="3" fill="{fill}" stroke="{stroke}" stroke-width="1"/>')
        self.t(x + 10, y + 21, title, 12.5, INK, "600")
        for i, ln in enumerate(bl):
            self.t(x + 10, y + 37 + i * 15, ln, SMALL, BODY)
        if evidence is not None:
            self.f.points.append({"panel": self.panel, "box": title, "evidence": evidence})
        return h

    def chip_height(self, w, body):
        return 10 + 15 + len(wrap(body, SMALL, w - 20)) * 15 + 8

    # ---- connectors and labels ----------------------------------------------------------------------------------
    def arrow(self, pts, dashed=False, both=False):
        d = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(pts))
        dash = ' stroke-dasharray="4 3"' if dashed else ""
        start = ' marker-start="url(#ah)"' if both else ""
        self.f.add(f'<path d="{d}" fill="none" stroke="{LINE}" stroke-width="1.25" stroke-linejoin="round"{dash} marker-end="url(#ah)"{start}/>')

    def label(self, x, y, s, anchor="middle", color=BODY, size=12, weight="500", halo=True):
        if halo:                                        # a white halo so a label that sits on a line stays legible
            self.f.add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" fill="#ffffff" stroke="#ffffff" stroke-width="5" stroke-linejoin="round">{esc(s)}</text>')
        self.t(x, y, s, size, color, weight, anchor)

    def band(self, x, y, w, h, name):
        self.f.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="6" fill="{BAND}"/>')
        self.t(x + 14, y + 20, name, 11, MUTED, "600", spacing="0.9")

    def legend(self, x, y):
        """Colour = who acts; line style = path or support."""
        items = [("human", "analyst decision"), ("model", "model call"), ("code", "deterministic code"), ("support", "supporting component")]
        cx = x
        for kind, name in items:
            stroke, _ = KIND[kind]
            dash = ' stroke-dasharray="4 3"' if kind == "support" else ""
            self.f.add(f'<rect x="{cx:.1f}" y="{y - 10:.1f}" width="18" height="12" rx="2" fill="#ffffff" stroke="{stroke}" stroke-width="1.5"{dash}/>')
            self.t(cx + 25, y, name, SMALL, BODY)
            cx += 25 + text_width(name, SMALL) + 24
        self.arrow([(cx, y - 4), (cx + 30, y - 4)])
        self.t(cx + 37, y, "data path", SMALL, BODY)
        cx += 37 + text_width("data path", SMALL) + 24
        self.arrow([(cx, y - 4), (cx + 30, y - 4)], dashed=True)
        self.t(cx + 37, y, "supporting flow", SMALL, BODY)
        return cx + 37 + text_width("supporting flow", SMALL)
