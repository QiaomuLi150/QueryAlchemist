"""Builds the chart excerpts that the four articles use (docs/articles/figures/articleN/aN_*.png) from the repository figures, in a column layout.
Each excerpt re-uses the drawing of its source figure unchanged: a cell is a clipped view of one panel of that figure (same vector marks, same numbers),
and the cells are re-arranged to fit an article column with the source figure's own legend re-flowed above them. Nothing is redrawn or re-computed here.
Usage: python evaluation/tools/make_article_excerpts.py [name ...]   (run make_figures.py first only if the data changed; this script re-runs the figure code in memory)"""
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from figtools import Figure, TEXT, save, tw  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
ART = ROOT / "docs" / "articles" / "figures"
COL_W = 600          # target width of an article column, in figure units


def capture(fig_name):
    """Run one figure function of make_figures.py and return its Figure object instead of writing it."""
    import make_figures as m
    got = {}
    real = m.save
    m.save = lambda fig, *a, **k: got.setdefault("fig", fig)
    try:
        getattr(m, fig_name)()
    finally:
        m.save = real
    return got["fig"]


def raster(fig):
    import cairosvg
    from PIL import Image
    png = cairosvg.svg2png(bytestring=fig.svg().encode(), scale=2)
    return Image.open(io.BytesIO(png)).convert("L")


def trim(img, box):
    """Shrink a source-coordinate box to the drawn content inside it (2px raster at scale 2)."""
    x0, y0, x1, y1 = box
    crop = img.crop((int(x0 * 2), int(y0 * 2), int(x1 * 2), int(y1 * 2)))
    bb = crop.point(lambda v: 255 if v < 245 else 0).getbbox()
    if not bb:
        return box
    return (x0 + bb[0] / 2 - 4, y0 + bb[1] / 2 - 4, x0 + bb[2] / 2 + 4, y0 + bb[3] / 2 + 4)


def panel_box(fig, pid, pad=None):
    """The panel's plot area plus its own tick labels, axis titles and panel title, and nothing of its neighbours."""
    import textwrap
    if pid in getattr(fig, "boxes", {}):
        return fig.boxes[pid]
    ax = next(a for a in fig.axes_list if a.id == pid)
    n_title = len(textwrap.wrap(ax.title, max(12, int(ax.w / (13 * 0.66))))) if ax.title else 0
    l, t, r, b = pad or (60 if ax.ylabel else 40, 12 + 17 * n_title, 16, 56 if ax.xlabel else 28)
    for o in fig.axes_list:                       # never reach into a neighbour's tick labels or axis title
        if o is ax or o.y > ax.y + ax.h or o.y + o.h < ax.y:
            continue
        if o.x > ax.x:
            r = min(r, o.x - (60 if o.ylabel else 40) - (ax.x + ax.w) - 2)
        elif o.x < ax.x:
            l = min(l, ax.x - (o.x + o.w + 16) - 2)
    return (ax.x - l, ax.y - t, ax.x + ax.w + r, ax.y + ax.h + b)


def legend_rows(items, width, size=11.5):
    rows, cur, w = [], [], 0
    for it in items:
        iw = (24 if it[2] in ("line", "dash") else 18) + tw(it[0], size) * 0.86 + 20
        if cur and w + iw > width:
            rows.append(cur); cur, w = [], 0
        cur.append(it); w += iw
    return rows + ([cur] if cur else [])


def compose(out, src, rows, legends=(0,), pads=None, titles=None, note=""):
    fig = capture(src)
    img = raster(fig)
    titles = titles or {}
    cells = []
    for row in rows:
        r = []
        for c in row:
            box = c if isinstance(c, tuple) else panel_box(fig, c, (pads or {}).get(c))
            r.append((c, trim(img, box)))
        cells.append(r)
    gap_x, gap_y = 30, 30
    widths = [sum(b[2] - b[0] for _, b in r) + gap_x * (len(r) - 1) for r in cells]
    width = max(max(widths), COL_W)
    items = [it for i in legends for it in fig.legend_items[i]]
    out_fig = Figure(width + 40, 4000, f"{fig.title} (article excerpt)", [fig.caption(), note] if note else fig.caption())
    y = 30
    for lr in legend_rows(items, width):
        out_fig.legend(lr, 20, y, 11.5)
        y += 22
    y += 10
    defs = "<defs><g id=\"src\">" + "\n".join(fig.parts) + "</g>"
    clips, uses = [], []
    k = 0
    for r in cells:
        x = 20
        h = max(b[3] - b[1] for _, b in r) + (20 if any(titles.get(c) for c, _ in r if not isinstance(c, tuple)) else 0)
        for c, (x0, y0, x1, y1) in r:
            ty = y
            if not isinstance(c, tuple) and titles.get(c):
                out_fig.text(x + 2, y + 12, titles[c], 13, TEXT, weight="600")
                ty = y + 20
            clips.append(f'<clipPath id="c{k}" clipPathUnits="userSpaceOnUse"><rect x="{x0:.1f}" y="{y0:.1f}" width="{x1 - x0:.1f}" height="{y1 - y0:.1f}"/></clipPath>')
            uses.append(f'<g transform="translate({x - x0:.1f},{ty - y0:.1f})" clip-path="url(#c{k})"><use href="#src"/></g>')
            x += (x1 - x0) + gap_x
            k += 1
        y += h + gap_y
    out_fig.h = y
    out_fig.add(defs + "".join(clips) + "</defs>")
    for u in uses:
        out_fig.add(u)
    path = (ART / f"{out}.svg").resolve()
    save(out_fig, path, None)
    MANIFEST[path] = {"source_figure": f"figures/{SRC_FILE[src]}.svg", "panels": [c if not isinstance(c, tuple) else list(c) for r in rows for c in r],
                      "legend_from_source": [list(i[:1])[0] for i in items]}
    print("wrote", out)


MANIFEST = {}
SRC_FILE = {"fig1": "fig1_source_volume_latency", "fig2": "fig2_delivered_volume_costs", "fig3": "fig3_verification_breakdown", "fig4": "fig4_cpu_memory",
            "fig5": "fig5_throughput_concurrency", "fig7": "fig7_live_model_serving", "fig8": "fig8_ep1_paired_outcomes", "fig9": "fig9_ep3c_workflow_scaling"}


def write_manifests():
    """One manifest per output folder: which panels of which source figure each excerpt shows, and the hashes of both."""
    import hashlib
    import json
    sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()  # noqa: E731
    groups = {}
    for path, entry in MANIFEST.items():
        groups.setdefault(path.parent.parent if path.parent.parent.name == "figures" and path.parent.name.startswith("article") else path.parent, {})[path] = entry
    for folder, entries in groups.items():
        mpath = folder / "EXCERPTS_MANIFEST.json"
        old = json.loads(mpath.read_text()) if mpath.exists() else {}
        ex = {k: v for k, v in old.get("excerpts", {}).items()}
        for path, e in entries.items():
            rel = str(path.relative_to(folder)).removesuffix(".svg")
            ex[rel] = dict(e, source_svg_sha256=sha(ROOT / e["source_figure"]), png_sha256=sha(path.with_suffix(".png")))
        mpath.write_text(json.dumps({"schema": "qa-figure-excerpts-v2", "generator": "evaluation/tools/make_article_excerpts.py",
                                     "rule": "each cell is a clipped vector view of one panel of the source figure; no mark is redrawn or recomputed; the source legend is re-flowed above the cells",
                                     "excerpts": dict(sorted(ex.items()))}, indent=1) + "\n")
        print("wrote", mpath.relative_to(ROOT))


FAMS = {"F": "Filter and projection", "J": "Multi-table features", "T": "Temporal features"}
EXCERPTS = {
    "article1/a1_fig8_outcomes": lambda: compose("article1/a1_fig8_outcomes", "fig8", [["fig8-A", "fig8-B1", "fig8-B2"], ["fig8-B3", "fig8-B4"]], note="Excerpt of fig8: panel A and the four cost panels of B."),
    "article2/a2_fig1_source_volume": lambda: compose("article2/a2_fig1_source_volume", "fig1", [["fig1-0-F", "fig1-0-J"], ["fig1-0-T", "fig1-0-G"]],
                                                       note="Excerpt of fig1: panel row A (about 1,000 delivered rows; the grouped plan delivers 2 rows)."),
    "article2/a2_fig2_delivered_volume": lambda: compose("article2/a2_fig2_delivered_volume", "fig2", [["fig2-F"], ["fig2-J"], ["fig2-T"]], note="Excerpt of fig2: all three panels."),
    "article2/a2_fig3_verification": lambda: compose("article2/a2_fig3_verification", "fig3", [["fig3-A"], ["fig3-B"], ["fig3-C"]], note="Excerpt of fig3: all three panels."),
    "article2/a2_fig4_cpu": lambda: compose("article2/a2_fig4_cpu", "fig4", [["fig4-cpu-F"], ["fig4-cpu-J"], ["fig4-cpu-T"]],
                                            note="Excerpt of fig4: the CPU panels."),
    "article2/a2_fig4_memory": lambda: compose("article2/a2_fig4_memory", "fig4", [["fig4-mem-F"], ["fig4-mem-J"], ["fig4-mem-T"]], legends=(1,),
                                               titles={"fig4-mem-F": FAMS["F"], "fig4-mem-J": FAMS["J"], "fig4-mem-T": FAMS["T"]}, note="Excerpt of fig4: the memory panels."),
    "article3/a3_fig5_control_plane": lambda: compose("article3/a3_fig5_control_plane", "fig5", [["fig5-A"], ["fig5-B", "fig5-C"]], note="Excerpt of fig5: all three panels."),
    "article3/a3_fig7_serving": lambda: compose("article3/a3_fig7_serving", "fig7", [["fig7-A", "fig7-B"], ["fig7-C", "fig7-D"]], note="Excerpt of fig7: all four panels."),
    "article3/a3_fig9_workflows": lambda: compose("article3/a3_fig9_workflows", "fig9", [["fig9-A", "fig9-B"]], legends=(0,), note="Excerpt of fig9: panels A and B."),
    "readme_fig1_data_plane": lambda: compose("../../../figures/readme_excerpts/readme_fig1_data_plane", "fig1", [["fig1-0-F", "fig1-0-J"], ["fig1-0-T", "fig1-0-G"]],
                                              note="Excerpt of fig1: panel row A (about 1,000 delivered rows; the grouped plan delivers 2 rows)."),
    "readme_fig9_concurrency": lambda: compose("../../../figures/readme_excerpts/readme_fig9_concurrency", "fig9", [["fig9-A", "fig9-B"]], note="Excerpt of fig9: panels A and B."),
    "article4/a4_fig9_outcomes": lambda: compose("article4/a4_fig9_outcomes", "fig9", [["fig9-C"]], legends=(1,), note="Excerpt of fig9: panel C."),
}

if __name__ == "__main__":
    for name in (sys.argv[1:] or EXCERPTS):
        EXCERPTS[name]()
    write_manifests()
