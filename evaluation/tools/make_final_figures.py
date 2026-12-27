"""Figures of the final system-design package, drawn ONLY from shipped files: the knowledge pack and its corpus report, the aggregate live receipt, the retrieval diagnostics,
the transcribed recovery-stage summaries, and (when supplied) the independent evaluation's aggregate receipts. A figure whose evidence is not available is drawn as an explicit
PENDING placeholder; nothing is estimated or simulated.

    python evaluation/tools/make_final_figures.py [--out figures/final]          (matplotlib >= 3.5; Python >= 3.9; no repository imports)

Style (one style for every figure, so they read as one set in a paper, the README and the blog):
  - vector output: each figure is written as .pdf (fonts embedded as TrueType) and .svg (text as paths, so it renders the same everywhere), plus a 300 dpi .png for the web;
  - sized for a two-column paper: full width 7.0 in or about a column wide, 6 to 7.5 pt text, so the text stays legible when the figure is placed at its printed width;
  - one font (Inter, falling back to Helvetica, Arial, DejaVu Sans), thin axes, a light grid on the value axis only, no top or right spines, and no chart titles or source notes
    inside the image: the title, the takeaway and the source are in the caption next to each figure in the markdown; multi-panel figures are lettered (a), (b);
  - colours from the Okabe-Ito colour-blind-safe palette, one colour per concept in every figure (analyst grey, model orange, deterministic code blue, offline authority green,
    state reddish purple; arms: comparator grey, system blue, reuse green; outcomes: correct green, wrong published vermillion, not delivered light grey); series are also told
    apart by marker shape, hatching or a direct label, so nothing relies on colour alone;
  - counts out of a known number of requests are drawn with Wilson 95% intervals (the interval the evaluation report uses).

Independent-evaluation receipts, when available, go to evaluation/receipts/independent/<figure>.json with the generic schema
    {"title": str, "xlabel": str, "ylabel": str, "kind": "bar" | "line", "series": [{"label": str, "x": [...], "y": [...]}], "source": str, "yscale": "log" (optional)}
and replace the corresponding placeholder. Receipts named in INDEPENDENT get a figure-specific layout; any other receipt is drawn with the generic bar or line layout."""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import defaultdict
from pathlib import Path

import matplotlib
import matplotlib.ticker

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Patch, Rectangle  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "nl2sql/knowledge/data"
REC = ROOT / "evaluation/receipts/final_milestone"
IND = ROOT / "evaluation/receipts/independent"

# Okabe-Ito (Okabe and Ito, 2008): distinguishable under the common colour-vision deficiencies.
OI = {"orange": "#E69F00", "sky": "#56B4E9", "green": "#009E73", "yellow": "#F0E442", "blue": "#0072B2", "vermillion": "#D55E00", "purple": "#CC79A7"}
INK, INK2, GRID, AXIS, FAINT = "#1a1a1a", "#555555", "#e3e3e3", "#4d4d4d", "#cccccc"
COL = {"analyst": "#6e6e6e", "model": OI["orange"], "code": OI["blue"], "offline": OI["green"], "store": OI["purple"], "pending": "#9a9a9a",
       "D0": "#8c8c8c", "D1": OI["blue"], "D2": OI["green"], "base": "#8c8c8c", "system": OI["blue"],
       "correct": OI["green"], "wrong": OI["vermillion"], "stopped": "#d4d4d4"}
FULL, HALF = 7.0, 3.4   # inches: two-column paper text width and column width

plt.rcParams.update({
    "font.family": "sans-serif", "font.sans-serif": ["Inter", "Helvetica", "Arial", "DejaVu Sans"], "font.size": 7.5,
    "axes.titlesize": 7.3, "axes.titleweight": "semibold", "axes.titlelocation": "left", "axes.titlepad": 5,
    "axes.labelsize": 7.2, "axes.labelcolor": INK, "axes.edgecolor": AXIS, "axes.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False,
    "xtick.labelsize": 6.6, "ytick.labelsize": 6.6, "xtick.color": AXIS, "ytick.color": AXIS, "xtick.labelcolor": INK, "ytick.labelcolor": INK,
    "xtick.major.width": 0.6, "ytick.major.width": 0.6, "xtick.major.size": 2.5, "ytick.major.size": 2.5,
    "grid.color": GRID, "grid.linewidth": 0.5, "legend.fontsize": 6.5, "legend.frameon": False, "legend.handlelength": 1.4,
    "lines.linewidth": 1.3, "lines.markersize": 4, "patch.linewidth": 0, "text.color": INK,
    "figure.dpi": 150, "savefig.dpi": 300, "savefig.facecolor": "white", "savefig.bbox": "tight", "savefig.pad_inches": 0.04,
    "pdf.fonttype": 42, "svg.fonttype": "path", "svg.hashsalt": "queryalchemist", "path.simplify": True,
})
META = {"pdf": {"Creator": "evaluation/tools/make_final_figures.py", "CreationDate": None}, "svg": {"Creator": "evaluation/tools/make_final_figures.py", "Date": None},
        "png": {"Software": None}}


def save(fig, out, name):
    for ext in ("pdf", "svg", "png"):
        fig.savefig(out / f"{name}.{ext}", metadata=META[ext])
    plt.close(fig)
    return name


def wilson(k, n, z=1.959964):
    """Wilson score interval for k successes of n (the interval docs/evaluation/FINAL_EVALUATION_REPORT.md reports)."""
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, min(p, c - h)), min(1.0, max(p, c + h))


def grid(ax, axis="y"):
    ax.grid(True, axis=axis, zorder=0)
    ax.set_axisbelow(True)


def panel(ax, letter, text=""):
    ax.set_title(f"({letter})  {text}" if text else f"({letter})", loc="left")


def human(s):
    return s.replace("_", " ")


def thousands(ax, axis="y"):
    f = matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}")
    (ax.yaxis if axis == "y" else ax.xaxis).set_major_formatter(f)


def pct(ax, axis="x"):
    (ax.xaxis if axis == "x" else ax.yaxis).set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))


# ---------------------------------------------------------------------------------------------------------------------------- diagrams

def box(ax, x, y, w, h, text, who, fs=6.2):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.012", fc=COL[who] + "1f", ec=COL[who], lw=0.9, zorder=3))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs, linespacing=1.2, zorder=4)


def connector(ax, pts, label="", lpos=None):
    """An orthogonal connector through the given points, arrowhead at the last one; the label sits on a white patch at lpos."""
    if len(pts) > 2:
        xs, ys = zip(*pts[:-1])
        ax.plot(xs, ys, color=AXIS, lw=0.8, solid_capstyle="butt", solid_joinstyle="miter", zorder=2)
    ax.annotate("", xy=pts[-1], xytext=pts[-2], arrowprops=dict(arrowstyle="-|>,head_length=0.35,head_width=0.18", color=AXIS, lw=0.8, shrinkA=0, shrinkB=0), zorder=2)
    if label:
        ax.text(*lpos, label, fontsize=5.9, ha="left", va="center", color=INK2, style="italic", zorder=4, bbox=dict(fc="white", ec="none", pad=0.8))


def lane(ax, y0, y1, label, color):
    ax.add_patch(Rectangle((0, y0), 1, y1 - y0, fc="#f5f5f5", ec="none", zorder=0))
    ax.add_patch(Rectangle((0, y0), 0.0035, y1 - y0, fc=color, ec="none", zorder=1))
    ax.text(0.012, y1 - 0.014, label, fontsize=6.6, weight="semibold", color=INK, va="top", ha="left", zorder=4)


def architecture(out):
    fig = plt.figure(figsize=(FULL, 4.1))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    n, gap = 6, 0.016
    w = (1 - 0.026 - gap * (n - 1)) / n
    xs = [0.013 + i * (w + gap) for i in range(n)]
    # offline lane
    lane(ax, 0.725, 0.995, "Offline construction (no model)", COL["offline"])
    oy, oh = 0.745, 0.185
    for i, t in enumerate(["Original 100-table DB\n+ Datasets A, B, C\n(construction splits)", "Structural analysis\nexact / concrete /\nabstract signatures", "Patterns and\nrepresentatives",
                           "Independent verification\noracle, 4 data\nconditions,\nparameters, mutants", "Recipes and playbooks\n(recurrence filter,\ncatalogue-checked)", "Hash-checked pack\n192 entries, read-only\n(no signature)"]):
        box(ax, xs[i], oy, w, oh, t, "offline")
        if i:
            connector(ax, [(xs[i - 1] + w, oy + oh / 2), (xs[i], oy + oh / 2)])
    # online lane
    lane(ax, 0.39, 0.695, "Online consultation", COL["code"])
    ax.text(0.988, 0.695 - 0.014, "one turn, 240 s deadline, 4 model calls, 6 retrieval operations, 1 repair", fontsize=6.3, color=INK2, va="top", ha="right", zorder=4)
    ny, nh = 0.41, 0.215
    box(ax, xs[0], ny, w, nh, "Analyst\nmessage", "analyst")
    box(ax, xs[1], ny, w, nh, "Catalogue and\nauthorisation refresh", "code")
    sh = (nh - 0.022) / 2
    box(ax, xs[2], ny + sh + 0.022, w, sh, "Experience RAG\n(<=1 recipe/playbook/\npattern)", "code", fs=5.7)
    box(ax, xs[2], ny, w, sh, "Schema RAG (BM25,\nprogressive)", "code", fs=5.9)
    box(ax, xs[3], ny, w, nh, "PK/FK graph:\nexpansion check,\njoin paths, feasibility", "code")
    box(ax, xs[4], ny, w, nh, "ONE typed decision\nreply ask retrieve\nrecommend specify\nextract lookup\nguide profile", "model", fs=5.8)
    box(ax, xs[5], ny, w, nh, "Versioned workspace\nobjective, spec,\nevidence, feasibility,\nassumptions", "store", fs=5.8)
    connector(ax, [(xs[0] + w, ny + nh / 2), (xs[1], ny + nh / 2)])
    connector(ax, [(xs[1] + w, ny + nh / 2), (xs[2], ny + nh / 2)])
    connector(ax, [(xs[2] + w, ny + nh / 2), (xs[3], ny + nh / 2)])
    for i in (3, 4):
        connector(ax, [(xs[i] + w, ny + nh / 2), (xs[i + 1], ny + nh / 2)])
    # pack -> experience RAG (read-only)
    cy = 0.71
    connector(ax, [(xs[5] + w / 2, oy), (xs[5] + w / 2, cy), (xs[2] + w / 2, cy), (xs[2] + w / 2, ny + nh)], "read-only", lpos=(xs[3] + 0.01, cy))
    # execution lane
    lane(ax, 0.075, 0.36, "Governed execution", COL["code"])
    ey, eh = 0.095, 0.19
    steps = [("Verified template?\nL1 exact / L2 typed\n(analyst's own words)", "code"), ("Model writes SQL\n(L0 / L3 with patterns)", "model"), ("Static checks +\ngateway dry run\n(1 repair)", "code"),
             ("NEW approval\nbound to SQL, schema,\nprincipal, session, spec", "analyst"), ("Read-only execution\nrow cap, statement\ntimeout", "code"), ("Per-property\nverification,\nexport, guidance", "code")]
    for i, (t, who) in enumerate(steps):
        box(ax, xs[i], ey, w, eh, t, who, fs=5.9 if i == 3 else 6.2)
        if i:
            connector(ax, [(xs[i - 1] + w, ey + eh / 2), (xs[i], ey + eh / 2)])
    # decision -> governed execution (lookup / extract)
    cy2 = 0.375
    connector(ax, [(xs[4] + w / 2, ny), (xs[4] + w / 2, cy2), (xs[0] + w - 0.014, cy2), (xs[0] + w - 0.014, ey + eh)], "lookup / extract", lpos=(xs[1] + 0.01, cy2))
    # legend
    lx = 0.013
    for k, lab in [("analyst", "analyst decides"), ("model", "language model proposes"), ("code", "deterministic code"), ("store", "state"), ("offline", "offline authority")]:
        ax.add_patch(FancyBboxPatch((lx, 0.02), 0.022, 0.03, boxstyle="round,pad=0,rounding_size=0.005", fc=COL[k] + "1f", ec=COL[k], lw=0.9))
        ax.text(lx + 0.029, 0.035, lab, fontsize=6.3, va="center")
        lx += 0.029 + len(lab) * 0.0071 + 0.035
    return save(fig, out, "fig_f1_architecture")


def sequence(out):
    actors = [("Analyst", "analyst"), ("Controller", "code"), ("Schema RAG", "code"), ("Experience RAG", "code"), ("PK/FK graph", "code"), ("Model", "model"), ("Gateway / DB", "code")]
    msgs = [(0, 1, "objective (turn starts: deadline)"), (1, 2, "gather(objective, spec tables)"), (1, 3, "retrieve(objective + spec words)"), (3, 1, "grounded refs + expansion candidates"),
            (1, 4, "connect(candidates, anchors)?"), (4, 1, "accepted / rejected with reasons"), (1, 5, "decide(context pack, refs, state)"), (5, 1, "specify(spec, proceed=true)"),
            (1, 4, "assess feasibility (graph, scope)"), (1, 3, "verified template for the analyst's words?"), (3, 1, "miss -> generate"), (1, 5, "write SQL (pack + patterns)"),
            (1, 6, "static checks + dry run; submit"), (6, 0, "statement shown: approve exactly this?"), (0, 6, "approve (new, single use)"), (6, 1, "rows (read-only, timeout)"), (1, 0, "per-property report, export, guidance")]
    phases = [(0, 5, "Context"), (6, 7, "Decision"), (8, 12, "SQL"), (13, 16, "Approval and\nexecution")]
    fig = plt.figure(figsize=(FULL, 4.5))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    left = 0.11
    xs = [left + 0.05 + i * (1 - left - 0.13) / (len(actors) - 1) for i in range(len(actors))]
    top, step = 0.875, 0.0475
    ys = [top - k * step for k in range(len(msgs))]
    for i, (a, b, label) in enumerate(phases):
        y0, y1 = ys[b] - step / 2, ys[a] + step / 2
        ax.add_patch(Rectangle((0.004, y0), 0.992, y1 - y0, fc="#f5f5f5" if i % 2 == 0 else "white", ec="none", zorder=0))
        ax.text(0.012, (y0 + y1) / 2, label, fontsize=6.4, weight="semibold", va="center", ha="left", color=INK2, linespacing=1.15)
    for x, (a, who) in zip(xs, actors):
        ax.add_patch(FancyBboxPatch((x - 0.058, 0.925), 0.116, 0.05, boxstyle="round,pad=0,rounding_size=0.008", fc=COL[who] + "1f", ec=COL[who], lw=0.9, zorder=3))
        ax.text(x, 0.95, a, ha="center", va="center", fontsize=6.5, weight="semibold", zorder=4)
        ax.plot([x, x], [ys[-1] - step / 2, 0.925], color="#bdbdbd", lw=0.6, ls=(0, (3, 2)), zorder=1)
    for k, (a, b, t) in enumerate(msgs):
        y = ys[k]
        who = "model" if 5 in (a, b) else "analyst" if 0 in (a, b) else "code"
        reply = k in (3, 5, 7, 10, 15, 16)
        ax.annotate("", xy=(xs[b], y), xytext=(xs[a], y), arrowprops=dict(arrowstyle="-|>,head_length=0.4,head_width=0.18", lw=0.85, color=COL[who],
                                                                         ls=(0, (3, 1.5)) if reply else "-", shrinkA=1.5, shrinkB=1.5), zorder=3)
        ax.text((xs[a] + xs[b]) / 2, y + 0.0065, t, ha="center", va="bottom", fontsize=5.8, zorder=4, bbox=dict(fc="white", ec="none", pad=0.25, alpha=0.9))
        ax.text(min(xs[a], xs[b]) - 0.011, y, str(k + 1), ha="right", va="center", fontsize=5.2, color=INK2, zorder=4)
    hand = [Line2D([], [], color=COL["analyst"], lw=1), Line2D([], [], color=COL["code"], lw=1), Line2D([], [], color=COL["model"], lw=1),
            Line2D([], [], color=INK2, lw=1), Line2D([], [], color=INK2, lw=1, ls=(0, (3, 1.5)))]
    ax.legend(hand, ["with the analyst", "deterministic code", "with the model", "request", "reply"], loc="lower center", bbox_to_anchor=(0.5, -0.01), ncol=5, fontsize=6.3,
              handlelength=2.2)
    return save(fig, out, "fig_f2_consultation_sequence")


# ---------------------------------------------------------------------------------------------------------------------------- measured, shipped files

def compression(out):
    rep = json.loads((PACK / "CORPUS_REPORT.json").read_text())
    c = rep["corpus"]
    cases = c["dataset_a_cases"] + c["dataset_b_construction_scenarios"] + c["dataset_c_construction_scenarios"]
    st, ex, kinds = rep["structure"], rep["executable"], rep["retained"]["by_type_kind"]
    stages = [("construction cases", cases), ("distinct concrete signatures (A)", st["distinct_concrete_signatures"]), ("abstract signatures", st["distinct_abstract_signatures"]),
              ("representatives", rep["selection"]["representatives"]), ("patterns", st["distinct_patterns"]), ("templates verified", ex["attempted"]), ("templates accepted", ex["accepted"])]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(FULL, 2.2), gridspec_kw={"width_ratios": [2.3, 1], "wspace": 0.38})
    ypos = list(range(len(stages)))[::-1]
    a1.barh(ypos, [v for _, v in stages], height=0.62, color=COL["offline"], zorder=3)
    a1.set_yticks(ypos); a1.set_yticklabels([s for s, _ in stages])
    a1.set_xscale("log"); a1.set_xlim(30, 4e4)
    a1.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    for y, (_, v) in zip(ypos, stages):
        a1.text(v * 1.1, y, f"{v:,}", va="center", fontsize=6.4)
    a1.set_xlabel("count (log scale)"); grid(a1, "x"); a1.tick_params(axis="y", length=0)
    panel(a1, "a", "Knowledge construction")
    labels = ["patterns", "templates", "recipes", "playbooks"]
    vals = [kinds["A/pattern"], kinds["A/template"], kinds["B/recipe"], kinds["C/playbook"]]
    yp = list(range(4))[::-1]
    a2.barh(yp, vals, height=0.62, color=[COL["offline"], COL["code"], COL["store"], COL["model"]], zorder=3)
    a2.set_yticks(yp); a2.set_yticklabels(labels); a2.tick_params(axis="y", length=0)
    for y, v in zip(yp, vals):
        a2.text(v + 1.5, y, str(v), va="center", fontsize=6.4)
    a2.set_xlim(0, max(vals) * 1.2); a2.set_xlabel("entries"); grid(a2, "x")
    panel(a2, "b", f"{sum(vals)} retained entries, {rep['retained']['index_bytes'] // 1000} KB")
    return save(fig, out, "fig_f3_knowledge_compression")


def retrieval_context(out):
    s = json.loads((REC / "recovery_stage_summaries.json").read_text())
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(FULL, 2.4), gridspec_kw={"width_ratios": [2.1, 1], "wspace": 0.6})
    r = s["retrieval_recall"]
    ypos = list(range(len(r)))[::-1]
    for y, x in zip(ypos, r):
        live = x["stage"].startswith("Stage 3")
        a1.barh(y, x["value"], height=0.62, color="white" if live else COL["code"], ec=COL["code"], lw=0.9 if live else 0, hatch="//////" if live else None, zorder=3)
        a1.text(x["value"] + 1.2, y, f"{x['value']:g}%", va="center", fontsize=6.4)
    a1.set_yticks(ypos); a1.set_yticklabels([x["workload"].replace("\n", " ") for x in r]); a1.tick_params(axis="y", length=0)
    a1.set_xlim(0, 112); a1.set_xticks([0, 25, 50, 75, 100]); a1.set_xlabel("%  (metric named on each row)"); grid(a1, "x")
    off = sorted({x["stage"] for x in r if not x["stage"].startswith("Stage 3")})
    live = sorted({x["stage"] for x in r if x["stage"].startswith("Stage 3")})
    a1.legend([Patch(fc=COL["code"]), Patch(fc="white", ec=COL["code"], hatch="//////", lw=0.9)], [f"offline, {', '.join(off)}", f"live, {', '.join(live)}"],
              loc="lower center", bbox_to_anchor=(0.35, 1.0), ncol=2, fontsize=6.2)
    a1.set_title("(a)  Schema retrieval", loc="left", pad=16)
    cc = s["context_cost"]
    vals = [cc["budget_tokens"], cc["full_catalogue_tokens"]]
    a2.bar([0, 1], vals, width=0.6, color=[COL["code"], COL["pending"]], zorder=3)
    for i, v in enumerate(vals):
        a2.text(i, v + 500, f"{v:,}", ha="center", fontsize=6.4)
    a2.set_xticks([0, 1]); a2.set_xticklabels(["retrieval-first\nbudget", "whole catalogue\n(same format)"]); a2.tick_params(axis="x", length=0)
    a2.set_ylabel("tokens, catalogue part of one request"); thousands(a2); a2.set_ylim(0, max(vals) * 1.15); grid(a2)
    a2.set_title("(b)  Context cost", loc="left", pad=16)
    return save(fig, out, "fig_f4_retrieval_context_cost")


def experience_strata(out):
    live = json.loads((REC / "live_qualification.json").read_text())
    rows = [r for r in live["phase_q_rows"]]
    scen = sorted({r["scenario"] for r in rows})
    fig, ax = plt.subplots(figsize=(FULL, 2.15))
    get = lambda sc, arm: next(r for r in rows if r["scenario"] == sc and r["arm"] == arm)  # noqa: E731
    dx = 0.13
    for i, sc in enumerate(scen):
        c0, c1 = get(sc, "D0")["coverage_by_decision"], get(sc, "D1")["coverage_by_decision"]
        y0, y1 = c0["last_decision"]["found"] / c0["required"], c1["last_decision"]["found"] / c1["required"]
        ax.plot([i - dx, i + dx], [y0, y1], color=FAINT, lw=0.8, zorder=2)
        ax.scatter(i - dx, y0, s=24, marker="o", color=COL["D0"], zorder=4, lw=0)
        ax.scatter(i + dx, y1, s=24, marker="D", color=COL["D1"], zorder=4, lw=0)
        if c1["first_decision"]["found"] != c1["last_decision"]["found"]:
            fy = c1["first_decision"]["found"] / c1["required"]
            ax.scatter(i + dx, fy, s=24, marker="D", facecolor="white", edgecolor=COL["D1"], lw=0.9, zorder=4)
            ax.annotate("", xy=(i + dx, y1 - 0.04), xytext=(i + dx, fy + 0.04), arrowprops=dict(arrowstyle="-|>,head_length=0.3,head_width=0.15", color=COL["D1"], lw=0.7), zorder=3)
        if any(x.startswith("KE-B-") for x in get(sc, "D1")["references"]):
            ax.scatter(i + dx, 1.12, s=20, marker="v", color=COL["wrong"], zorder=4, lw=0)
    ax.set_xticks(range(len(scen)))
    ax.set_xticklabels([f"{sc}\n{get(sc, 'D0')['coverage_by_decision']['required']} required" for sc in scen]); ax.tick_params(axis="x", length=0)
    ax.set_ylim(0, 1.2); ax.set_yticks([0, 0.25, 0.5, 0.75, 1.0]); pct(ax, "y")
    ax.set_xlim(-0.5, len(scen) - 0.5); ax.set_ylabel("required tables in context"); grid(ax)
    hand = [Line2D([], [], marker="o", ls="", color=COL["D0"]), Line2D([], [], marker="D", ls="", color=COL["D1"]),
            Line2D([], [], marker="D", ls="", markerfacecolor="white", markeredgecolor=COL["D1"]), Line2D([], [], marker="v", ls="", color=COL["wrong"])]
    ax.legend(hand, ["D0 (schema RAG + graph), last decision", "D1 (+ experience references), last decision", "D1, first decision (where it differs)", "D1 received a neighbouring topic's recipe"],
              loc="upper center", bbox_to_anchor=(0.5, -0.24), ncol=2, fontsize=6.3, columnspacing=1.6)
    return save(fig, out, "fig_f6_experience_by_stratum")


def mutants(out):
    pack = json.loads((PACK / "institutional_pack.json").read_text())["entries"]
    agg = defaultdict(lambda: [0, 0])
    for e in pack:
        if e["kind"] == "template":
            c = e["executable"]["verification"]["controls"]
            agg[e["family"]][0] += c["detected"]
            agg[e["family"]][1] += c["applicable"]
    fams = sorted(agg, key=lambda f: (agg[f][0] / max(1, agg[f][1]), agg[f][1]))
    fig, ax = plt.subplots(figsize=(HALF + 0.9, 3.6))
    ypos = list(range(len(fams)))
    ax.barh(ypos, [agg[f][1] for f in fams], height=0.66, color="#e6e6e6", zorder=2)
    ax.barh(ypos, [agg[f][0] for f in fams], height=0.66, color=COL["offline"], zorder=3)
    xmax = max(v[1] for v in agg.values())
    for y, f in zip(ypos, fams):
        d, a = agg[f]
        ax.text(xmax * 1.03, y, f"{d}/{a}", va="center", ha="left", fontsize=5.9, color=INK if d < a else INK2)
    ax.set_yticks(ypos); ax.set_yticklabels([human(f) for f in fams], fontsize=6.3); ax.tick_params(axis="y", length=0)
    ax.set_xlim(0, xmax * 1.15); ax.set_xlabel("mutants per family"); grid(ax, "x")
    ax.set_ylim(-0.6, len(fams) - 0.4)
    ax.legend([Patch(fc=COL["offline"]), Patch(fc="#e6e6e6")], ["detected", "applicable, not detected"], loc="lower left", bbox_to_anchor=(0.0, 1.0), ncol=2, fontsize=6.3)
    return save(fig, out, "fig_f7_mutant_detection")


def reuse(out):
    live = json.loads((REC / "live_qualification.json").read_text())
    rows = live["phase_r_rows"]
    kinds = ["exact", "parameterised_number", "parameterised_category", "near_miss", "exact_repeat"]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(FULL, 2.25), gridspec_kw={"wspace": 0.28})
    w = 0.36
    val = lambda k, arm, f: next(r[f] for r in rows if r["kind"] == k and r["arm"] == arm)  # noqa: E731
    for j, arm in enumerate(("D1", "D2")):
        pos = [i + (j - 0.5) * w for i in range(len(kinds))]
        a1.bar(pos, [val(k, arm, "model_calls") for k in kinds], w * 0.94, color=COL[arm], zorder=3, label=arm)
        a2.bar(pos, [val(k, arm, "tokens") for k in kinds], w * 0.94, color=COL[arm], zorder=3)
    for i, k in enumerate(kinds):
        r2 = next(r for r in rows if r["kind"] == k and r["arm"] == "D2")
        a1.text(i + 0.5 * w, val(k, "D2", "model_calls") + 0.06, r2["level"] or ("not delivered" if not r2["delivered"] else "miss"), ha="center", va="bottom", fontsize=5.8, color=INK2)
    for a in (a1, a2):
        a.set_xticks(range(len(kinds))); a.set_xticklabels([k.replace("parameterised_", "param.\n").replace("_", "\n", 1) for k in kinds]); a.tick_params(axis="x", length=0); grid(a)
    a1.set_ylim(0, 2.6); a1.set_yticks([0, 1, 2]); a1.set_ylabel("model calls per question")
    a2.set_ylabel("tokens per question"); thousands(a2)
    panel(a1, "a", "Model calls (label: D2 reuse level)"); panel(a2, "b", "Tokens")
    a2.legend(*a1.get_legend_handles_labels(), loc="lower right", bbox_to_anchor=(1.0, 1.0), ncol=2, fontsize=6.5)
    return save(fig, out, "fig_f8_verified_reuse")


def offer_rule(out):
    d = json.loads((REC / "experience_retrieval_diagnostics.json").read_text())
    sel = d.get("selected_rule", {})
    floors = sorted({g["floor"] for g in d["offer_rule_grid"]})
    margins = sorted({g["margin"] for g in d["offer_rule_grid"]})
    fcol = dict(zip(floors, [OI["sky"], OI["blue"], OI["orange"], OI["vermillion"], OI["green"], OI["purple"]]))
    mk = dict(zip(margins, ["o", "s", "^", "D", "v", "P"]))
    fig, ax = plt.subplots(figsize=(HALF + 0.4, 2.75))
    for floor in floors:
        g = sorted([x for x in d["offer_rule_grid"] if x["floor"] == floor], key=lambda x: x["margin"])
        px = [x["neighbour_offered_when_own_absent"] / x["calibration_messages"] for x in g]
        py = [x["own_topic_offered"] / x["messages"] for x in g]
        ax.plot(px, py, color=fcol[floor], lw=0.9, zorder=2)
        for x, xx, yy in zip(g, px, py):
            ax.scatter(xx, yy, marker=mk[x["margin"]], s=18, color=fcol[floor], zorder=3, lw=0)
    sf, sm = sel.get("floor"), sel.get("margin")
    s = next((x for x in d["offer_rule_grid"] if x["floor"] == sf and x["margin"] == sm), None)
    if s:
        sx, sy = s["neighbour_offered_when_own_absent"] / s["calibration_messages"], s["own_topic_offered"] / s["messages"]
        ax.scatter(sx, sy, s=80, facecolor="none", edgecolor=INK, lw=0.8, zorder=4)
        ax.annotate(f"selected: floor {sf}, margin {sm:g}", (sx, sy), xytext=(-14, 18), textcoords="offset points", fontsize=6.2, va="center", ha="right",
                    arrowprops=dict(arrowstyle="-", color=INK, lw=0.6, shrinkA=0, shrinkB=4))
    ax.set_xscale("symlog", linthresh=0.05, linscale=1.6)
    ax.set_xticks([0, 0.02, 0.05, 0.2, 0.5, 1.0]); ax.set_xlim(-0.004, 1.0)
    pct(ax, "x"); ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator()); pct(ax, "y")
    ax.set_xlabel("neighbouring recipe offered when the own recipe is absent\n(share of calibration messages; linear axis to 5%, log beyond)")
    ax.set_ylabel("own-topic recipe offered (share of messages)"); grid(ax, "both")
    h1 = [Line2D([], [], color=fcol[f], lw=1.2) for f in floors]
    h2 = [Line2D([], [], marker=mk[m], ls="", color=INK2, ms=3.6) for m in margins]
    l1 = ax.legend(h1, [str(f) for f in floors], loc="lower right", bbox_to_anchor=(1.0, 0.0), fontsize=6.1, title="score floor", title_fontsize=6.1, handlelength=1.2)
    ax.add_artist(l1)
    ax.legend(h2, [f"{m:g}" for m in margins], loc="lower right", bbox_to_anchor=(0.78, 0.0), fontsize=6.1, title="margin", title_fontsize=6.1, handletextpad=0.2)
    return save(fig, out, "fig_f5b_recipe_offer_rule")


# ---------------------------------------------------------------------------------------------------------------------------- independent-evaluation receipts

def _series(d):
    return {s["label"]: dict(zip(s["x"], s["y"])) for s in d["series"]}


def _of(label):
    m = re.search(r"of (\d+)", label)
    return int(m.group(1)) if m else None


def outcome_bars(ax, arms, n):
    """One stacked bar per arm: correct / wrong dataset published / not delivered, out of n requests, with the Wilson 95% interval of the correct share above the bar."""
    for y, (name, ok, wrong) in enumerate(arms):
        stop = n - ok - wrong
        assert stop >= 0, (name, ok, wrong, n)
        left = 0
        for v, key in ((ok, "correct"), (wrong, "wrong"), (stop, "stopped")):
            if v:
                ax.barh(y, v / n, left=left / n, height=0.5, color=COL[key], zorder=3, ec="white", lw=0.8)
                ax.text((left + v / 2) / n, y, str(v), ha="center", va="center", fontsize=6.5, color="white" if key != "stopped" else INK, weight="semibold", zorder=4)
            left += v
        lo, hi = wilson(ok, n)
        ax.errorbar(ok / n, y - 0.38, xerr=[[ok / n - lo], [hi - ok / n]], fmt="|", ms=4, color=INK, lw=0.7, capsize=1.8, capthick=0.7, zorder=5)
    ax.set_yticks(range(len(arms))); ax.set_yticklabels([a[0] for a in arms]); ax.tick_params(axis="y", length=0)
    ax.set_ylim(len(arms) - 0.6, -0.65)
    ax.set_xlim(0, 1); pct(ax, "x"); ax.set_xlabel(f"share of the {n} requests"); grid(ax, "x")


def outcome_legend(fig, y):
    hand = [Patch(fc=COL["correct"]), Patch(fc=COL["wrong"]), Patch(fc=COL["stopped"]), Line2D([], [], marker="|", ls="-", color=INK, lw=0.7, ms=5)]
    fig.legend(hand, ["correct", "wrong dataset published", "not delivered (stopped)", "Wilson 95% interval of the correct share"], loc="lower center",
               bbox_to_anchor=(0.5, y), ncol=4, fontsize=6.3, columnspacing=1.3)


def fig_f12(d):
    s = _series(d)
    base, sysm = [k for k in s if "baseline" in k][0], [k for k in s if "full system" in k][0]
    keys = list(s[base])
    ck = [k for k in keys if k.startswith("correct")][0]
    wk = [k for k in keys if k.startswith("wrong")][0]
    n = _of(ck)
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(FULL, 1.9), gridspec_kw={"width_ratios": [1.5, 1], "wspace": 0.5})
    outcome_bars(a1, [("direct SQL", s[base][ck], s[base][wk]), ("full system", s[sysm][ck], s[sysm][wk])], n)
    a1.set_title(f"(a)  SQL extraction, {n} unseen requests", loc="left", pad=8)
    disc = [k for k in keys if _of(k) and k != ck]
    for j, (lab, arm, mark) in enumerate((("chat baseline", base, "o"), ("full system", sysm, "D"))):
        for i, k in enumerate(disc):
            nn, v = _of(k), s[arm][k]
            lo, hi = wilson(v, nn)
            y = i + (j - 0.5) * 0.34
            a2.errorbar(v / nn, y, xerr=[[v / nn - lo], [hi - v / nn]], fmt=mark, ms=4, color=COL["base"] if j == 0 else COL["system"], lw=0.8, capsize=1.8, capthick=0.7,
                        zorder=3, label=lab if i == 0 else None)
            a2.text(hi + 0.03, y, f"{v}/{nn}", va="center", fontsize=6.1)
    nn = sorted({_of(k) for k in disc})
    a2.set_yticks(range(len(disc))); a2.set_yticklabels([re.sub(r"\s*\(of \d+\)", "", k) for k in disc]); a2.tick_params(axis="y", length=0)
    a2.set_ylim(len(disc) - 0.45, -0.55); a2.set_xlim(0, 1.2); a2.set_xticks([0, 0.5, 1.0]); a2.spines["bottom"].set_bounds(0, 1)
    pct(a2, "x"); a2.set_xlabel(f"share of {nn[0]} requests" if len(nn) == 1 else "share of requests"); grid(a2, "x")
    a2.legend(loc="lower left", bbox_to_anchor=(-0.02, 0.97), ncol=2, fontsize=6.2, handletextpad=0.2, columnspacing=1.0)
    a2.set_title("(b)", loc="left", pad=8, x=-0.62)
    outcome_legend(fig, -0.25)
    return fig


def fig_f13(d):
    s = _series(d)
    names = list(s)
    sk = [k for k in s[names[0]] if k.startswith("strict")][0]
    dk = [k for k in s[names[0]] if k.startswith("delivered")][0]
    n = _of(sk)
    for nm in names:   # the three outcomes partition the requests: drawn only if the receipt says so
        assert s[nm][sk] + s[nm]["wrong published"] == s[nm][dk] and n - s[nm][dk] == s[nm]["not delivered"], nm
    fig, ax = plt.subplots(figsize=(FULL * 0.8, 1.3))
    outcome_bars(ax, [(nm, s[nm][sk], s[nm]["wrong published"]) for nm in names], n)
    outcome_legend(fig, -0.42)
    return fig


def fig_paired_fraction(d, styles, xlabel):
    """Per-category share for one or two arms: dots with Wilson 95% intervals; each category carries its denominator in parentheses."""
    s = _series(d)
    names = list(s)
    cats = list(s[names[0]])
    fig, ax = plt.subplots(figsize=(HALF + 1.2, 0.33 * len(cats) + 0.7))
    for j, nm in enumerate(names):
        col, mark = styles[j]
        for i, c in enumerate(cats):
            nn, v = int(re.search(r"\((\d+)\)", c).group(1)), s[nm][c]
            lo, hi = wilson(v, nn)
            y = i + ((j - (len(names) - 1) / 2) * 0.3 if len(names) > 1 else 0)
            ax.errorbar(v / nn, y, xerr=[[v / nn - lo], [hi - v / nn]], fmt=mark, ms=4, color=col, lw=0.8, capsize=1.8, capthick=0.7, zorder=3, label=nm if i == 0 else None)
    for i, c in enumerate(cats):
        nn = int(re.search(r"\((\d+)\)", c).group(1))
        ax.text(1.04, i, "  vs  ".join(f"{s[x][c]}/{nn}" for x in names), va="center", fontsize=6.1, transform=ax.get_yaxis_transform())
    ax.set_yticks(range(len(cats))); ax.set_yticklabels([re.sub(r"\s*\(\d+\)", "", c) for c in cats]); ax.tick_params(axis="y", length=0)
    ax.set_ylim(len(cats) - 0.5, -0.5); ax.set_xlim(-0.03, 1.03)
    pct(ax, "x"); ax.set_xlabel(xlabel + " (Wilson 95%)"); grid(ax, "x")
    if len(names) > 1:
        ax.legend(loc="lower left", bbox_to_anchor=(0.0, 1.0), ncol=len(names), fontsize=6.3)
    return fig


def fig_f5(d):
    return fig_paired_fraction(d, [(COL["base"], "o"), (COL["system"], "D")], "correct, share of the pairs in the family")


def fig_f6b(d):
    return fig_paired_fraction(d, [(COL["system"], "D")], "requests that received the entry")


def fig_f9(d):
    s = _series(d)
    xs = list(s["median"])
    fig, ax = plt.subplots(figsize=(HALF, 2.25))
    ax.fill_between(xs, [s["median"][x] for x in xs], [s["P95"][x] for x in xs], color=COL["code"], alpha=0.12, lw=0, zorder=2)
    ax.plot(xs, [s["median"][x] for x in xs], marker="o", color=COL["code"], zorder=3, label="median")
    ax.plot(xs, [s["P95"][x] for x in xs], marker="s", ms=3.4, color=COL["code"], ls=(0, (3, 1.5)), zorder=3, label="P95")
    for x in xs:
        ax.text(x, s["median"][x] / 1.5, f"{s['median'][x]:g}", ha="center", va="top", fontsize=5.9)
        ax.text(x, s["P95"][x] * 1.4, f"{s['P95'][x]:g}", ha="center", va="bottom", fontsize=5.9, color=INK2)
    ax.set_xscale("log"); ax.set_yscale("log")
    ax.set_xticks(xs); ax.set_xticklabels([f"{x:,}" for x in xs]); ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator()); ax.set_xlim(xs[0] / 1.5, xs[-1] * 1.5)
    ax.set_yticks([1, 10, 100, 1000]); ax.set_yticklabels(["1", "10", "100", "1,000"]); ax.set_ylim(1.5, 1500)
    ax.set_xlabel("tables in the catalogue (log scale)"); ax.set_ylabel("retrieval latency, ms (log scale)"); grid(ax, "y")
    ax.legend(loc="upper left", fontsize=6.3)
    return fig


def fig_f10(d):
    s = _series(d)
    sty = {"direct execution": (COL["base"], "o", "-"), "governed execution": (COL["system"], "D", "-"), "verification": (COL["offline"], "s", (0, (3, 1.5)))}
    fig, ax = plt.subplots(figsize=(HALF + 0.3, 2.25))
    for lab, pts in s.items():
        col, mk, ls = sty.get(lab, (INK2, "o", "-"))
        xs = list(pts)
        ax.plot(xs, [pts[x] for x in xs], marker=mk, ms=3.6, color=col, ls=ls, zorder=3)
        ax.text(xs[-1] * 1.35, pts[xs[-1]], lab, va="center", fontsize=6.2)
        below = lab == "verification"
        for x in xs:
            ax.text(x, pts[x] / 1.6 if below else pts[x] * 1.5, f"{pts[x]:g}", ha="center", va="top" if below else "bottom", fontsize=5.7, color=INK2)
    xs = list(next(iter(s.values())))
    ax.set_xscale("log"); ax.set_yscale("log")
    ax.set_xticks(xs); ax.set_xticklabels([f"{x:,}" for x in xs]); ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator()); ax.set_xlim(xs[0] / 1.6, xs[-1] * 12)
    ax.spines["bottom"].set_bounds(xs[0] / 1.6, xs[-1] * 1.6)
    ax.set_yticks([0.01, 0.1, 1, 10, 100]); ax.set_yticklabels(["0.01", "0.1", "1", "10", "100"]); ax.set_ylim(0.03, 400)
    ax.set_xlabel("rows in the database (log scale)"); ax.set_ylabel("median milliseconds (log scale)"); grid(ax, "y")
    return fig


def fig_f11(d):
    ser = d["series"][0]
    xs, ys = ser["x"], ser["y"]
    fig, ax = plt.subplots(figsize=(HALF, 2.15))
    ax.plot([0, xs[-1]], [0, ys[0] * xs[-1]], color=INK2, lw=0.7, ls=(0, (3, 2)), zorder=2)
    ax.text(2.55, ys[0] * 2.55 + 0.006, "linear scaling of the\n1-session rate (reference)", ha="right", va="bottom", fontsize=5.8, color=INK2)
    ax.plot(xs, ys, marker="o", color=COL["system"], zorder=3, label=ser["label"])
    for x, y in zip(xs, ys):
        ax.text(x + 0.12, y - 0.01, f"{y:g}", fontsize=6.0, va="top")
    ax.set_xticks(xs); ax.set_xlim(0, xs[-1] + 0.6); ax.set_ylim(0, ys[0] * xs[-1] * 1.08)
    ax.set_xlabel(d["xlabel"]); ax.set_ylabel(d["ylabel"]); grid(ax, "y")
    ax.legend(loc="lower right", fontsize=6.3)
    return fig


def fig_f14(d):
    ser = d["series"][0]
    fig, ax = plt.subplots(figsize=(HALF + 1.0, 1.35))
    ypos = list(range(len(ser["x"])))
    ax.barh(ypos, ser["y"], height=0.56, color=[COL["system"]] + [COL["pending"]] * (len(ypos) - 1), zorder=3)
    for y, v in zip(ypos, ser["y"]):
        ax.text(v + 150, y, f"{v:,}", va="center", fontsize=6.3)
    ax.set_yticks(ypos); ax.set_yticklabels(ser["x"]); ax.tick_params(axis="y", length=0); ax.invert_yaxis()
    ax.set_xlim(0, max(ser["y"]) * 1.15); thousands(ax, "x"); ax.set_xlabel(d["ylabel"]); grid(ax, "x")
    return fig


INDEPENDENT = {"fig_f5_kg_ablation": fig_f5, "fig_f6b_experience_in_coverage": fig_f6b, "fig_f9_metadata_scaling": fig_f9, "fig_f10_database_scaling": fig_f10,
               "fig_f11_concurrency": fig_f11, "fig_f12_quality_cost_latency": fig_f12, "fig_f13_confirmation_extraction": fig_f13, "fig_f14_confirmation_strict_kg": fig_f14}


def generic(d):
    pal = [COL["base"], COL["system"], COL["offline"], COL["model"]]
    fig, ax = plt.subplots(figsize=(HALF + 1.0, 2.3))
    ser = d["series"]
    if d.get("kind") == "line":
        for i, s_ in enumerate(ser):
            ax.plot(s_["x"], s_["y"], marker="osD^"[i % 4], color=pal[(i + 1) % len(pal)], label=s_["label"])
    else:
        xs = ser[0]["x"]
        w = 0.8 / len(ser)
        for i, s_ in enumerate(ser):
            ax.bar([j + (i - (len(ser) - 1) / 2) * w for j in range(len(xs))], s_["y"], width=w * 0.92, color=pal[(i + (1 if len(ser) == 1 else 0)) % len(pal)], label=s_["label"],
                   zorder=3)
        ax.set_xticks(range(len(xs))); ax.set_xticklabels(xs)
    ax.set_xlabel(d["xlabel"]); ax.set_ylabel(d["ylabel"]); grid(ax)
    if d.get("yscale") == "log":
        ax.set_yscale("log")
    if len(ser) > 1:
        ax.legend()
    return fig


def placeholder(out, name, title, needs):
    rec = IND / f"{name}.json"
    if rec.exists():
        return save(INDEPENDENT.get(name, generic)(json.loads(rec.read_text())), out, name)
    fig, ax = plt.subplots(figsize=(HALF + 1.0, 1.4))
    ax.axis("off")
    ax.add_patch(FancyBboxPatch((0.02, 0.08), 0.96, 0.84, boxstyle="round,pad=0.02", fc="#f3f3f3", ec=COL["pending"], ls="--", transform=ax.transAxes))
    ax.text(0.5, 0.66, f"PENDING: {title}", ha="center", va="center", fontsize=8, weight="bold", color="#333333", transform=ax.transAxes)
    ax.text(0.5, 0.36, "No value is shown until the independent evaluation supplies aggregate evidence.\nNeeds: " + needs, ha="center", va="center", fontsize=6.5, color="#4b4b4b",
            transform=ax.transAxes)
    return save(fig, out, name)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "figures/final"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    made = [architecture(out), sequence(out), compression(out), retrieval_context(out), offer_rule(out), experience_strata(out), mutants(out), reuse(out)]
    made += [placeholder(out, "fig_f5_kg_ablation", "PK/FK graph ablation", "E5 aggregates: required-table and join-path coverage with and without graph grounding"),
             placeholder(out, "fig_f9_metadata_scaling", "metadata scalability", "retrieval quality and latency against catalogue size for the final candidate"),
             placeholder(out, "fig_f10_database_scaling", "database scalability on the original schema", "execution and verification time against row volume (v1.x results do not transfer)"),
             placeholder(out, "fig_f11_concurrency", "concurrency and latency of the final candidate", "throughput and p50/p95 latency against concurrent sessions"),
             placeholder(out, "fig_f12_quality_cost_latency", "quality, cost and latency comparison", "E1-E3 quality with calls, tokens and wall time per arm"),
             placeholder(out, "fig_f6b_experience_in_coverage", "experience contribution, in-coverage stratum", "E8 aggregates with the relevant recipe available"),
             placeholder(out, "fig_f13_confirmation_extraction", "confirmation of the corrected candidate: extraction", "aggregates of the independent confirmation"),
             placeholder(out, "fig_f14_confirmation_strict_kg", "confirmation: strict relationship diagnostic", "aggregates of the independent confirmation")]
    (out / "MANIFEST.json").write_text(json.dumps({"figures": made, "pending_are_placeholders": True}, indent=1) + "\n")
    print("\n".join(made))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
