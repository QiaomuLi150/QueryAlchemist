"""Dependency-free SVG charts for the acceptance reports (matplotlib is not installed; nothing is installed for this program).
Line charts (optionally log-x / log-y with error ranges) and grouped bars. Output is plain SVG text with the data in <title> elements, so a chart is also readable as data."""
from __future__ import annotations

import math

PALETTE = ["#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#ff7f0e", "#17becf"]


def _scale(lo, hi, a, b, log=False):
    if log:
        lo, hi = math.log10(max(lo, 1e-12)), math.log10(max(hi, 1e-12))
        return lambda v: a + (math.log10(max(v, 1e-12)) - lo) / ((hi - lo) or 1) * (b - a)
    return lambda v: a + (v - lo) / ((hi - lo) or 1) * (b - a)


def line_chart(series: dict, title: str, xlabel: str, ylabel: str, logx=False, logy=False, w=720, h=420) -> str:
    """series: {name: [(x, y) or (x, y, ylo, yhi)]}"""
    pts = [p for s in series.values() for p in s]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts] + [p[3] for p in pts if len(p) == 4]
    L, R, T, B = 70, 20, 40, 55
    sx = _scale(min(xs), max(xs), L, w - R, logx)
    ymin = min(ys) if not logy else min(v for v in ys if v > 0)
    sy = _scale(ymin if logy else min(0, ymin), max(ys), h - B, T, logy)
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" font-family="sans-serif" font-size="12">',
         f'<rect width="{w}" height="{h}" fill="white"/><text x="{w/2}" y="22" text-anchor="middle" font-size="14">{title}</text>',
         f'<line x1="{L}" y1="{h-B}" x2="{w-R}" y2="{h-B}" stroke="#444"/><line x1="{L}" y1="{T}" x2="{L}" y2="{h-B}" stroke="#444"/>',
         f'<text x="{w/2}" y="{h-12}" text-anchor="middle">{xlabel}</text><text x="16" y="{h/2}" transform="rotate(-90 16 {h/2})" text-anchor="middle">{ylabel}</text>']
    for x in sorted(set(xs)):
        o.append(f'<text x="{sx(x):.1f}" y="{h-B+16}" text-anchor="middle">{x:g}</text><line x1="{sx(x):.1f}" y1="{h-B}" x2="{sx(x):.1f}" y2="{h-B+4}" stroke="#444"/>')
    ticks = [ymin, max(ys)] if not logy else [10 ** e for e in range(math.floor(math.log10(ymin)), math.ceil(math.log10(max(ys))) + 1)]
    for t in ticks:
        o.append(f'<text x="{L-6}" y="{sy(t)+4:.1f}" text-anchor="end">{t:.3g}</text><line x1="{L-4}" y1="{sy(t):.1f}" x2="{L}" y2="{sy(t):.1f}" stroke="#444"/>')
    for i, (name, s) in enumerate(series.items()):
        c = PALETTE[i % len(PALETTE)]
        path = " ".join(f"{'M' if j == 0 else 'L'}{sx(p[0]):.1f},{sy(p[1]):.1f}" for j, p in enumerate(s))
        o.append(f'<path d="{path}" fill="none" stroke="{c}" stroke-width="2"/>')
        for p in s:
            if len(p) == 4:
                o.append(f'<line x1="{sx(p[0]):.1f}" y1="{sy(p[2]):.1f}" x2="{sx(p[0]):.1f}" y2="{sy(p[3]):.1f}" stroke="{c}"/>')
            o.append(f'<circle cx="{sx(p[0]):.1f}" cy="{sy(p[1]):.1f}" r="3" fill="{c}"><title>{name}: x={p[0]:g} y={p[1]:.4g}</title></circle>')
        o.append(f'<rect x="{w-R-150}" y="{T+4+i*16}" width="10" height="10" fill="{c}"/><text x="{w-R-136}" y="{T+13+i*16}">{name}</text>')
    return "\n".join(o + ["</svg>"])


def bar_chart(groups: dict, title: str, ylabel: str, w=720, h=420) -> str:
    """groups: {category: {series: value}}"""
    cats = list(groups)
    names = sorted({n for g in groups.values() for n in g})
    top = max(v for g in groups.values() for v in g.values()) or 1
    L, R, T, B = 70, 20, 40, 60
    sy = _scale(0, top, h - B, T)
    bw = (w - L - R) / (len(cats) * (len(names) + 1))
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" font-family="sans-serif" font-size="12"><rect width="{w}" height="{h}" fill="white"/>',
         f'<text x="{w/2}" y="22" text-anchor="middle" font-size="14">{title}</text><line x1="{L}" y1="{h-B}" x2="{w-R}" y2="{h-B}" stroke="#444"/>',
         f'<text x="16" y="{h/2}" transform="rotate(-90 16 {h/2})" text-anchor="middle">{ylabel}</text><text x="{L-6}" y="{sy(top)+4:.1f}" text-anchor="end">{top:.3g}</text>']
    for i, c in enumerate(cats):
        for j, n in enumerate(names):
            v = groups[c].get(n)
            if v is None:
                continue
            x = L + (i * (len(names) + 1) + j) * bw
            o.append(f'<rect x="{x:.1f}" y="{sy(v):.1f}" width="{bw*0.9:.1f}" height="{h-B-sy(v):.1f}" fill="{PALETTE[j % len(PALETTE)]}"><title>{c} / {n}: {v:.4g}</title></rect>')
        o.append(f'<text x="{L + (i*(len(names)+1) + len(names)/2) * bw:.1f}" y="{h-B+16}" text-anchor="middle">{c}</text>')
    for j, n in enumerate(names):
        o.append(f'<rect x="{w-R-150}" y="{T+4+j*16}" width="10" height="10" fill="{PALETTE[j % len(PALETTE)]}"/><text x="{w-R-136}" y="{T+13+j*16}">{n}</text>')
    return "\n".join(o + ["</svg>"])
