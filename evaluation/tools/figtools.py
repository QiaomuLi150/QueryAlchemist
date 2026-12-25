"""Small dependency-free SVG chart toolkit for the publication figures (matplotlib is not installed; nothing is installed for this program).
Follows the dataviz method: categorical hues in fixed order (validated), text in text tokens never in series colour, 1px hairline recessive grid, 2px lines, r=4 markers with a 2px surface ring,
bars <= 24px with 4px rounded data end and 2px surface gaps in stacks, dashed 1.5px reference lines named at their end, legend for >= 2 series, one axis per panel (no dual axes).
Every mark carries data-* attributes (series, x, y) and a <title>, and every panel records its axis transform, so tools/verify_figures.py can invert pixels back to data."""
from __future__ import annotations

import html
import json
import math
import textwrap

SURFACE, TEXT, TEXT2, GRID, AXIS = "#ffffff", "#191919", "#666666", "#e6e6e6", "#b3b3b3"
SLOT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
FONT = "font-family=\"Inter,'Helvetica Neue',Helvetica,Arial,'DejaVu Sans',sans-serif\""
esc = lambda s: html.escape(str(s), quote=True)  # noqa: E731


def tw(s, size=12):
    """Estimated rendered width of text (average glyph 0.58 em; conservative for a wide fallback font)."""
    return len(str(s)) * size * 0.62


def fmt_num(v, compact=False):
    if v is None:
        return ""
    if compact and abs(v) >= 1000:
        for d, s in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
            if abs(v) >= d:
                x = v / d
                return (f"{x:.0f}" if abs(x - round(x)) < 1e-9 else f"{x:.1f}") + s
    if abs(v) >= 1000:
        return f"{v:,.0f}"
    if abs(v) >= 100:
        return f"{v:.0f}"
    if abs(v) >= 10:
        return f"{v:.0f}" if abs(v - round(v)) < 1e-9 else f"{v:.1f}"
    if abs(v) >= 1:
        return f"{v:.0f}" if abs(v - round(v)) < 1e-9 else f"{v:.1f}"
    return f"{v:g}"


def nice_linear(lo, hi, n=5):
    span = hi - lo or 1
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    step = min((m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw), default=10 * mag)
    a, b = math.floor(lo / step) * step, math.ceil(hi / step) * step
    ticks, v = [], a
    while v <= b + step * 1e-9:
        ticks.append(round(v, 10))
        v += step
    return ticks, a, b


def log_ticks(lo, hi):
    a, b = math.floor(math.log10(lo)), math.ceil(math.log10(hi))
    ticks = [10.0 ** e for e in range(a, b + 1)]
    labeled = list(ticks)
    if b - a <= 2:                                    # few decades: also label 2 and 5
        for e in range(a, b):
            for m in (2, 5):
                labeled.append(m * 10.0 ** e)
    return sorted(set(labeled)), ticks, 10.0 ** a, 10.0 ** b


class Figure:
    def __init__(self, w, h, title, subtitle="", badge=None, footer=None):
        self.w, self.h, self.parts, self.points = w, h, [], []
        self.title, self.subtitle, self.badge, self.footer = title, subtitle, badge, footer
        self.legend_items = []

    def add(self, s):
        self.parts.append(s)

    def text(self, x, y, s, size=12, color=TEXT, anchor="start", weight="normal", rotate=None, style=""):
        rot = f' transform="rotate({rotate} {x:.1f} {y:.1f})"' if rotate else ""
        self.add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" text-anchor="{anchor}" font-weight="{weight}"{rot} {style}>{esc(s)}</text>')

    def legend(self, items, x, y, size=12):
        """items: [(label, color, kind)] kind in {'line','dot','box','dash','hollow'}"""
        self.legend_items.append(list(items))
        cx = x
        for label, color, kind in items:
            if kind == "box":
                self.add(f'<rect x="{cx:.1f}" y="{y - 9:.1f}" width="12" height="12" rx="2" fill="{color}"/>')
                off = 18
            elif kind == "hollow":
                self.add(f'<circle cx="{cx + 6:.1f}" cy="{y - 3:.1f}" r="4" fill="{SURFACE}" stroke="{color}" stroke-width="2"/>')
                off = 18
            elif kind == "dash":
                self.add(f'<line x1="{cx:.1f}" y1="{y - 3:.1f}" x2="{cx + 18:.1f}" y2="{y - 3:.1f}" stroke="{color}" stroke-width="1.5" stroke-dasharray="6 4"/>')
                off = 24
            else:
                self.add(f'<line x1="{cx:.1f}" y1="{y - 3:.1f}" x2="{cx + 18:.1f}" y2="{y - 3:.1f}" stroke="{color}" stroke-width="2" stroke-linecap="round"/><circle cx="{cx + 9:.1f}" cy="{y - 3:.1f}" r="4" fill="{color}" stroke="{SURFACE}" stroke-width="2"/>')
                off = 24
            self.text(cx + off, y + 1, label, size, TEXT2)
            cx += off + tw(label, size) + 20
        return cx

    def caption(self):
        """The text that belongs in the figure's caption, not in the image: subtitle, evidence-class badge and footnotes. Kept in <desc> so the labels stay machine-checkable."""
        sub = self.subtitle if isinstance(self.subtitle, list) else [self.subtitle]
        bits = [s for s in sub if s] + ([f"Evidence class: {self.badge[0]}."] if self.badge else []) + list(getattr(self, "notes", []))
        return " ".join(bits)

    def svg(self, view=None):
        x0, y0, w, h = view or (0, 0, self.w, self.h)
        head = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" viewBox="{x0:.0f} {y0:.0f} {w:.0f} {h:.0f}" {FONT} role="img" aria-label="{esc(self.title)}">',
                f'<title>{esc(self.title)}</title><desc>{esc(self.caption())}</desc>', f'<rect x="{x0:.0f}" y="{y0:.0f}" width="{w:.0f}" height="{h:.0f}" fill="{SURFACE}"/>']
        out = head + self.parts
        return "\n".join(out + ["</svg>"])

    def wrap(self, line, size, width):
        return textwrap.wrap(line, max(20, int(width / (size * 0.60)))) or [""]

    def header(self, y_after=0):
        """Title, subtitle and badge go to the caption (<desc>), not the image; the returned y keeps each layout's original coordinates, and save() trims the empty margin."""
        y = 52
        for line in (self.subtitle if isinstance(self.subtitle, list) else [self.subtitle]):
            y += 16 * len(self.wrap(line, 12, self.w - 48 - (230 if y < 70 else 0)))
        return y

    def footer_lines(self, lines, y):
        """Footnotes belong in the caption: recorded in <desc>, not drawn."""
        self.notes = list(getattr(self, "notes", [])) + list(lines)
        return y


class Axes:
    def __init__(self, fig, x, y, w, h, xlim, ylim, xscale="linear", yscale="linear", title="", xlabel="", ylabel="", xticks=None, yticks=None, xcompact=True, ycompact=False, panel_id="", xticklabels=None,
                 ytick_suffix="", exact=""):
        self.f, self.x, self.y, self.w, self.h = fig, x, y, w, h
        fig.__dict__.setdefault("axes_list", []).append(self)
        self.xs, self.ys, self.id = xscale, yscale, panel_id or title
        self.xticklabels, self.ytick_suffix = xticklabels, ytick_suffix
        def decades(lo, hi):
            import math as m
            ds = [10.0 ** e for e in range(m.ceil(m.log10(lo) - 1e-9), m.floor(m.log10(hi) + 1e-9) + 1)]
            if len(ds) <= 3:
                ds = sorted(set(ds + [k * d for d in [10.0 ** (m.floor(m.log10(lo))), *ds] for k in (2, 5) if lo <= k * d <= hi]))
            return ds
        if xscale == "log":
            if "x" in exact:
                self.xlim, self.xt_lab = tuple(xlim), (xticks or decades(*xlim))
            else:
                _, major, a, b = log_ticks(*xlim)
                self.xlim, self.xt_lab = (a, b), (xticks or major)
        else:
            if xticks is not None:
                self.xlim, self.xt_lab = (tuple(xlim) if "x" in exact else (min(xticks), max(xticks))), xticks
            else:
                t, a, b = nice_linear(*xlim)
                self.xlim, self.xt_lab = (tuple(xlim) if "x" in exact else (a, b)), t
        if yscale == "log":
            if "y" in exact:
                self.ylim, self.yt_lab = tuple(ylim), (yticks or decades(*ylim))
            else:
                labeled, major, a, b = log_ticks(*ylim)
                self.ylim, self.yt_lab = (a, b), (yticks or labeled)
        else:
            if yticks is not None:
                self.ylim, self.yt_lab = (tuple(ylim) if "y" in exact else (min(yticks), max(yticks))), yticks
            else:
                t, a, b = nice_linear(*ylim)
                self.ylim, self.yt_lab = (tuple(ylim) if "y" in exact else (a, b)), t
        self.xcompact, self.ycompact = xcompact, ycompact
        self.xlabel, self.ylabel, self.title = xlabel, ylabel, title
        self.layers = {"grid": [], "ref": [], "marks": [], "labels": []}

    # transforms ------------------------------------------------------------------------
    def px(self, v):
        a, b = self.xlim
        t = (math.log10(v) - math.log10(a)) / (math.log10(b) - math.log10(a)) if self.xs == "log" else (v - a) / (b - a)
        return self.x + t * self.w

    def py(self, v):
        a, b = self.ylim
        t = (math.log10(v) - math.log10(a)) / (math.log10(b) - math.log10(a)) if self.ys == "log" else (v - a) / (b - a)
        return self.y + self.h - t * self.h

    def meta(self):
        return (f'data-panel="{esc(self.id)}" data-xscale="{self.xs}" data-yscale="{self.ys}" data-x0="{self.xlim[0]}" data-x1="{self.xlim[1]}" data-y0="{self.ylim[0]}" data-y1="{self.ylim[1]}" '
                f'data-px0="{self.x:.2f}" data-px1="{self.x + self.w:.2f}" data-py0="{self.y + self.h:.2f}" data-py1="{self.y:.2f}"')

    # marks -----------------------------------------------------------------------------
    def line(self, pts, color, label=None, dash=False, width=2):
        pts = [p for p in pts if p[1] is not None]
        if len(pts) < 2:
            return
        d = " ".join(f"{'M' if i == 0 else 'L'}{self.px(x):.1f},{self.py(y):.1f}" for i, (x, y) in enumerate(pts))
        dash_attr = ' stroke-dasharray="6 4"' if dash else ""
        self.layers["marks"].append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linejoin="round" stroke-linecap="round"{dash_attr}/>')

    def dots(self, pts, color, series, hollow=False, whiskers=None, fmt=lambda v: f"{v:.4g}", unit=""):
        """pts: [(x, y)] ; whiskers: [(ymin, ymax)] aligned with pts"""
        for i, (x, y) in enumerate(pts):
            if y is None:
                continue
            if whiskers and whiskers[i] and whiskers[i][0] is not None and whiskers[i][1] is not None and whiskers[i][1] > whiskers[i][0]:
                lo, hi = whiskers[i]
                if abs(self.py(hi) - self.py(lo)) >= 1.0:
                    cx = self.px(x)
                    self.layers["marks"].append(f'<g stroke="{color}" stroke-width="1.5"><line x1="{cx:.1f}" y1="{self.py(lo):.1f}" x2="{cx:.1f}" y2="{self.py(hi):.1f}"/>'
                                                f'<line x1="{cx - 3:.1f}" y1="{self.py(lo):.1f}" x2="{cx + 3:.1f}" y2="{self.py(lo):.1f}"/><line x1="{cx - 3:.1f}" y1="{self.py(hi):.1f}" x2="{cx + 3:.1f}" y2="{self.py(hi):.1f}"/></g>')
            fill, stroke, sw = (SURFACE, color, 2) if hollow else (color, SURFACE, 2)
            rng_txt = f" (min-max {fmt(whiskers[i][0])} to {fmt(whiskers[i][1])})" if whiskers and whiskers[i] and whiskers[i][0] is not None else ""
            self.layers["marks"].append(f'<circle cx="{self.px(x):.2f}" cy="{self.py(y):.2f}" r="4" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" data-series="{esc(series)}" data-x="{x}" data-y="{y}">'
                                        f'<title>{esc(series)}: x={fmt_num(x)} y={fmt(y)}{unit}{rng_txt}</title></circle>')
            self.f.points.append({"panel": self.id, "series": series, "x": x, "y": y, "ymin": whiskers[i][0] if whiskers and whiskers[i] else None, "ymax": whiskers[i][1] if whiskers and whiskers[i] else None, "hollow": hollow})

    def hline(self, y, name, color=TEXT2):
        if self.ylim[0] <= y <= self.ylim[1]:
            self.layers["ref"].append(f'<line x1="{self.x:.1f}" y1="{self.py(y):.1f}" x2="{self.x + self.w:.1f}" y2="{self.py(y):.1f}" stroke="{color}" stroke-width="1.5" stroke-dasharray="6 4"/>')
            self.layers["labels"].append(f'<text x="{self.x + self.w - 2:.1f}" y="{self.py(y) - 5:.1f}" font-size="11" fill="{TEXT2}" text-anchor="end">{esc(name)}</text>')

    def refline(self, pts, name, label_xy=None):
        d = " ".join(f"{'M' if i == 0 else 'L'}{self.px(x):.1f},{self.py(y):.1f}" for i, (x, y) in enumerate(pts))
        self.layers["ref"].append(f'<path d="{d}" fill="none" stroke="{TEXT2}" stroke-width="1.5" stroke-dasharray="6 4"/>')
        if label_xy:
            self.layers["labels"].append(f'<text x="{self.px(label_xy[0]):.1f}" y="{self.py(label_xy[1]) - 6:.1f}" font-size="11" fill="{TEXT2}" text-anchor="end">{esc(name)}</text>')

    def label(self, x, y, s, dx=6, dy=4, anchor="start", size=11):
        self.layers["labels"].append(f'<text x="{self.px(x) + dx:.1f}" y="{self.py(y) + dy:.1f}" font-size="{size}" fill="{TEXT}" text-anchor="{anchor}">{esc(s)}</text>')

    def note(self, px, py, s, anchor="start", size=11, color=TEXT2):
        self.layers["labels"].append(f'<text x="{px:.1f}" y="{py:.1f}" font-size="{size}" fill="{color}" text-anchor="{anchor}">{esc(s)}</text>')

    # axis-category bars --------------------------------------------------------------------
    def stacked(self, xcenter_px, segments, bar_w, colors, series_names, unit="s", fmt=lambda v: f"{v:.3g}", group=""):
        """Vertical stacked bar growing from y=ylim[0]; segments: [value,...] bottom to top. 2px surface gaps; top segment rounded 4px."""
        base, total = self.ylim[0], 0.0
        x0 = xcenter_px - bar_w / 2
        vals = [(v or 0.0) for v in segments]
        cum = 0.0
        for i, v in enumerate(vals):
            if v <= 0:
                continue
            y_lo, y_hi = self.py(base + cum), self.py(base + cum + v)
            top = all(vv <= 0 for vv in vals[i + 1:])
            gap = 1.0
            y_hi_g, y_lo_g = y_hi + (0 if top else gap), y_lo - (0 if i == 0 else gap)
            hgt = max(0.8, y_lo_g - y_hi_g)
            if top and hgt > 6:
                r = 4
                path = f"M{x0:.1f},{y_hi_g + hgt:.1f} L{x0:.1f},{y_hi_g + r:.1f} Q{x0:.1f},{y_hi_g:.1f} {x0 + r:.1f},{y_hi_g:.1f} L{x0 + bar_w - r:.1f},{y_hi_g:.1f} Q{x0 + bar_w:.1f},{y_hi_g:.1f} {x0 + bar_w:.1f},{y_hi_g + r:.1f} L{x0 + bar_w:.1f},{y_hi_g + hgt:.1f} Z"
                shape = f'<path d="{path}" fill="{colors[i]}"'
            else:
                shape = f'<rect x="{x0:.1f}" y="{y_hi_g:.1f}" width="{bar_w:.1f}" height="{hgt:.1f}" fill="{colors[i]}"'
            self.layers["marks"].append(f'{shape} data-series="{esc(series_names[i])}" data-group="{esc(group)}" data-value="{v}"><title>{esc(group)} / {esc(series_names[i])}: {fmt(v)} {unit}</title>' + ("</path>" if shape.startswith("<path") else "</rect>"))
            self.f.points.append({"panel": self.id, "series": series_names[i], "group": group, "value": v})
            cum += v
        return self.py(base + cum)

    # render --------------------------------------------------------------------------------
    def render(self):
        f = self.f
        g = []
        g.append(f'<g {self.meta()}>')
        # grid and ticks
        for t in self.yt_lab:
            if self.ylim[0] - 1e-12 <= t <= self.ylim[1] + 1e-12:
                y = self.py(t)
                g.append(f'<line x1="{self.x:.1f}" y1="{y:.1f}" x2="{self.x + self.w:.1f}" y2="{y:.1f}" stroke="{GRID}" stroke-width="1"/>')
                g.append(f'<text x="{self.x - 8:.1f}" y="{y + 4:.1f}" font-size="11" fill="{TEXT2}" text-anchor="end">{fmt_num(t, self.ycompact)}{self.ytick_suffix}</text>')
        for i, t in enumerate(self.xt_lab):
            if self.xlim[0] - 1e-12 <= t <= self.xlim[1] + 1e-12:
                x = self.px(t)
                lab = self.xticklabels[i] if self.xticklabels else fmt_num(t, self.xcompact)
                g.append(f'<line x1="{x:.1f}" y1="{self.y + self.h:.1f}" x2="{x:.1f}" y2="{self.y + self.h + 4:.1f}" stroke="{AXIS}" stroke-width="1"/>')
                g.append(f'<text x="{x:.1f}" y="{self.y + self.h + 17:.1f}" font-size="11" fill="{TEXT2}" text-anchor="middle">{esc(lab)}</text>')
        g.append(f'<line x1="{self.x:.1f}" y1="{self.y + self.h:.1f}" x2="{self.x + self.w:.1f}" y2="{self.y + self.h:.1f}" stroke="{AXIS}" stroke-width="1"/>')
        g.append(f'<line x1="{self.x:.1f}" y1="{self.y:.1f}" x2="{self.x:.1f}" y2="{self.y + self.h:.1f}" stroke="{AXIS}" stroke-width="1"/>')
        for k in ("ref", "marks", "labels"):
            g += self.layers[k]
        if self.title:
            lines = textwrap.wrap(self.title, max(12, int(self.w / (13 * 0.66)))) or [""]
            for i, ln in enumerate(lines[::-1]):
                g.append(f'<text x="{self.x:.1f}" y="{self.y - 10 - 16 * i:.1f}" font-size="13" fill="{TEXT}" font-weight="600">{esc(ln)}</text>')
        if self.xlabel:
            g.append(f'<text x="{self.x + self.w / 2:.1f}" y="{self.y + self.h + 46:.1f}" font-size="11.5" fill="{TEXT2}" text-anchor="middle">{esc(self.xlabel)}</text>')
        if self.ylabel:
            g.append(f'<text x="{self.x - 46:.1f}" y="{self.y + self.h / 2:.1f}" font-size="11.5" fill="{TEXT2}" text-anchor="middle" transform="rotate(-90 {self.x - 46:.1f} {self.y + self.h / 2:.1f})">{esc(self.ylabel)}</text>')
        g.append("</g>")
        f.add("\n".join(g))


def _content_box(svg_text, w, h, margin=14):
    """Bounding box of everything drawn (rendered once with cairosvg), so the saved figure has an even margin and no empty header or footer band."""
    import io
    import cairosvg
    from PIL import Image, ImageChops
    png = cairosvg.svg2png(bytestring=svg_text.encode(), output_width=int(w), output_height=int(h))
    im = Image.open(io.BytesIO(png)).convert("RGB")
    box = ImageChops.difference(im, Image.new("RGB", im.size, SURFACE)).getbbox()
    if not box:
        return (0, 0, w, h)
    x0, y0, x1, y1 = box
    x0, y0 = max(0, x0 - margin), max(0, y0 - margin)
    x1, y1 = min(w, x1 + margin), min(h, y1 + margin)
    return (x0, y0, x1 - x0, y1 - y0)


def _pdf(svg_text, path):
    """Vector PDF with fixed metadata dates, so regenerating a figure gives the same bytes."""
    import cairocffi
    from cairosvg.parser import Tree
    from cairosvg.surface import PDFSurface

    class FixedDatePDF(PDFSurface):
        def _create_surface(self, width, height):
            surface, w, h = super()._create_surface(width, height)
            for key in (cairocffi.PDF_METADATA_CREATE_DATE, cairocffi.PDF_METADATA_MOD_DATE):
                surface.set_metadata(key, "2026-12-24T00:00:00Z")
            return surface, w, h

    with open(path, "wb") as out:
        FixedDatePDF(Tree(bytestring=svg_text.encode()), out, 96)


def save(fig, path_svg, points_path=None, trim=True):
    """Writes the SVG (trimmed to its content), a 300-dpi-class PNG and a vector PDF beside it. Coordinates are unchanged by the trim (only the viewBox moves), so verify_figures' pixel-to-data inversion still holds."""
    from pathlib import Path as _P
    view = _content_box(fig.svg(), fig.w, fig.h) if trim else None
    text = fig.svg(view)
    open(path_svg, "w").write(text)
    try:
        import cairosvg
        base = _P(path_svg).with_suffix("")
        cairosvg.svg2png(bytestring=text.encode(), write_to=str(base) + ".png", scale=2.5)
        _pdf(text, str(base) + ".pdf")
    except ImportError:
        pass
    if points_path:
        json.dump(fig.points, open(points_path, "w"), indent=0, default=str)
