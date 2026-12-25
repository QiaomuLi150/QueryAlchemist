"""Generates the seven publication figures (SVG + 2x PNG + a points JSON each) from publication/data/figure_data.json (which build_data.py derives from the raw receipts).
Each figure carries an evidence-class badge (SCRIPTED / LIVE), the tested ranges only, and a footer with identity, mode, n and caveats. Usage: python make_figures.py [fig1 fig2 ...]"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from figtools import Axes, Figure, GRID, SLOT, SURFACE, TEXT, TEXT2, save, fmt_num, tw  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FD = json.load(open(ROOT / "data" / "figure_data.json"))
OUT = ROOT.parent / "figures"
OUT.mkdir(exist_ok=True)
BLUE, ORANGE, AQUA, YELLOW, MAGENTA, GREEN, VIOLET, RED = SLOT
SCRIPT_BADGE = ("SCRIPTED MODEL / OFFLINE", "#4a4a4a")
LIVE_BADGE = ("LIVE REAL MODEL / SHARED GPU", "#8a3b00")
ID = "frozen V1.2.1 fdd33505765e"
EP2 = {(r["tier"], r["cell"]): r for r in FD["ep2"]}
SRC = FD["ep2_source_rows"]
TIERS = ["10k", "100k", "1m", "10m"]
FAM = {"F": "Filter and projection (5 columns)", "J": "Multi-table features (6 columns, 3 relations)", "T": "Temporal features (5 columns)", "G": "Grouped aggregation (2 rows delivered)"}


def tot(tier, cell, arm):
    r = EP2.get((tier, cell))
    return None if r is None or arm not in r["arms"] else r["arms"][arm]["total_s"]


def finish(fig, name, axes):
    for a in axes:
        a.render()
    if getattr(fig, "pending_footer", None):
        fig.footer_lines(fig.pending_footer, max(a.y + a.h for a in axes) + getattr(fig, 'foot_gap', 70))
    save(fig, OUT / f"{name}.svg", OUT / f"{name}.points.json")
    print("wrote", name, len(fig.points), "points")


# ============================================================================== Fig 1: source volume vs latency
def fig1():
    f = Figure(1260, 760, "Source data volume versus governed and direct data-path latency",
               ["Medians of 5 repetitions per cell (whiskers min-max, drawn when larger than the marker); each panel fixes what is delivered, so only source volume changes along a line.",
                "Governed = generate + approve + export through V1.2.1; direct = execute + fetch + write CSV with the same statement as the same read-only role."], SCRIPT_BADGE)
    y0 = f.header()
    f.legend([("governed (V1.2.1 default path)", BLUE, "line"), ("direct PostgreSQL (overhead reference)", ORANGE, "line"), ("smallest tier delivers all 211 rows: a different delivered size, not connected", TEXT2, "hollow")], 24, y0 + 14)
    axes = []
    pw, ph, gx, left = 232, 190, 66, 62
    rows = [("A.  About 1,000 delivered rows (grouped plan: 2 rows)", "1000", 192), ("B.  About 10,000 delivered rows (tiers with at least that many applicants)", "10000", 466)]
    for ri, (rt, size, ytop) in enumerate(rows):
        f.text(24, ytop - 34, rt, 13.5, TEXT, weight="600")
        for ci, fam in enumerate("FJTG"):
            x = left + 24 + ci * (pw + gx - 4) - 24 + 24
            ax = Axes(f, x, ytop + 4, pw, ph, (7000, 1.5e7), (0.003, 20) if ri == 0 else (0.03, 20), "log", "log", title=FAM[fam].split(" (")[0] if ri == 0 or fam != "G" else "", xlabel="source rows (all tables)" if ri == 1 else "",
                      ylabel="seconds" if ci == 0 else "", panel_id=f"fig1-{ri}-{fam}", exact="xy", xticks=[1e4, 1e5, 1e6, 1e7])
            axes.append(ax)
            if ri == 1 and fam == "G":
                ratio_panel(f, ax)
                continue
            for arm, color, lab in (("G", BLUE, "governed"), ("D", ORANGE, "direct")):
                pts, wh, hol = [], [], []
                for t in TIERS:
                    cell = ("fixed" if fam == "G" else size)
                    key = (t, f"{fam}:{cell}")
                    if key not in EP2:
                        if fam != "G" and t == "10k" and size == "1000":
                            key = (t, f"{fam}:all")
                            if key in EP2:
                                hol.append((SRC[t], EP2[key]["arms"][arm]["total_s"]["median"], (EP2[key]["arms"][arm]["total_s"]["min"], EP2[key]["arms"][arm]["total_s"]["max"])))
                        continue
                    s = EP2[key]["arms"][arm]["total_s"]
                    pts.append((SRC[t], s["median"]))
                    wh.append((s["min"], s["max"]))
                if fam == "G":
                    pts_all = pts
                ax.line(pts, color)
                ax.dots(pts, color, f"{lab} {fam}", whiskers=wh, unit=" s")
                if hol:
                    ax.dots([(h[0], h[1]) for h in hol], color, f"{lab} {fam} (all 211 rows)", hollow=True, whiskers=[h[2] for h in hol], unit=" s")
            if ri == 0 and fam == "J":
                g10 = EP2[("10m", "J:1000")]["arms"]["G"]["total_s"]["median"]
                ax.note(ax.x + ax.w - 4, ax.y + 16, f"governed {g10:.1f} s at 10.0 M rows", "end", 11, TEXT2)
    foot = ["Source: v1_2_1_ep/evidence/ep2/runs_{10k,100k,1m,10m}.jsonl (546 runs, 546/546 digests equal an independent pandas oracle). Tested range: 9,761 to 10,027,398 source rows; nothing is extrapolated beyond it.",
            "Deterministic preapproved plans, scripted model, synthetic data, PostgreSQL 16.2 default configuration, 30 pinned cores on a shared host (load 27-34). This is data-plane latency, not workflow throughput.",
            "Panel B has no points for the grouped plan (it always delivers 2 rows); its panel shows the governed-to-direct ratio of panel A instead."]
    f.pending_footer = foot
    finish(f, "fig1_source_volume_latency", axes)


def ratio_panel(f, ax):
    ax.title = "Governed / direct ratio"
    ax.ylim = (3, 120)
    ax.yt_lab = [3, 5, 10, 20, 50, 100]
    cols = {"F": AQUA, "J": YELLOW, "T": VIOLET, "G": GREEN}
    for fam in "FJTG":
        pts, hol = [], []
        for t in TIERS:
            key = (t, f"{fam}:fixed" if fam == "G" else f"{fam}:1000")
            if key not in EP2 and fam != "G" and t == "10k":
                key = (t, f"{fam}:all")
                if key in EP2:
                    hol.append((SRC[t], EP2[key]["arms"]["G"]["total_s"]["median"] / EP2[key]["arms"]["D"]["total_s"]["median"]))
                continue
            if key in EP2:
                pts.append((SRC[t], EP2[key]["arms"]["G"]["total_s"]["median"] / EP2[key]["arms"]["D"]["total_s"]["median"]))
        ax.line(pts, cols[fam])
        ax.dots(pts, cols[fam], f"ratio {fam}", fmt=lambda v: f"{v:.1f}", unit="x")
        if hol:
            ax.dots(hol, cols[fam], f"ratio {fam} (all 211 rows)", hollow=True, fmt=lambda v: f"{v:.1f}", unit="x")
    for i, fam in enumerate("FJTG"):
        lx = ax.x + 8 + i * 40
        f.add(f'<circle cx="{lx + 4:.1f}" cy="{ax.y + ax.h - 40:.1f}" r="4" fill="{cols[fam]}"/>')
        f.text(lx + 12, ax.y + ax.h - 36, fam, 11, TEXT2)
    ax.note(ax.x + 8, ax.y + ax.h - 14, "panel A cells; hollow = all 211 rows", "start", 10, TEXT2)


# ============================================================================== Fig 2: delivered volume vs stage costs (10 M source rows)
STAGE = [("compile (generate SQL)", BLUE), ("execute approved statement", ORANGE), ("verification", AQUA), ("profile, guidance, save, gateway", YELLOW), ("export", MAGENTA)]


def fig2():
    f = Figure(1260, 520, "Delivered dataset volume versus execution, verification and export cost (10.0 M source rows)",
               ["Left bar of each pair: direct PostgreSQL (execute+fetch, write CSV). Right bar: governed V1.2.1 stages. Seconds, median of 5 repetitions; the number above a bar is the median total."], SCRIPT_BADGE)
    y0 = f.header()
    f.legend([(n, c, "box") for n, c in STAGE], 24, y0 + 14)
    axes, pw, ph = [], 330, 270
    for i, fam in enumerate("FJT"):
        x = 84 + i * (pw + 72)
        cells = [f"{fam}:{s}" for s in ("1000", "10000", "100000", "all")]
        ymax = max(EP2[("10m", c)]["arms"]["G"]["total_s"]["median"] for c in cells) * 1.12
        ax = Axes(f, x, 165, pw, ph, (-0.6, 3.6), (0, ymax), "linear", "linear", title=FAM[fam].split(" (")[0], xlabel="delivered rows (D = direct, G = governed)", ylabel="seconds" if i == 0 else "", panel_id=f"fig2-{fam}",
                  xticks=[0, 1, 2, 3], exact="x", xticklabels=[fmt_num(EP2[("10m", c)]["delivered_rows"]) for c in cells])
        axes.append(ax)
        for k, c in enumerate(cells):
            r = EP2[("10m", c)]
            d, g = r["arms"]["D"], r["arms"]["G"]
            dctr, gctr = ax.px(k - 0.19), ax.px(k + 0.19)
            tops = ax.stacked(dctr, [d["execute_fetch_s"], d["csv_write_s"]], 22, [ORANGE, MAGENTA], ["execute approved statement", "export"], group=f"{c} direct")
            ax.note(dctr, tops - 6, f"{d['total_s']['median']:.2f}", "middle", 10.5, TEXT)
            st = g["stages"]
            appr = g["approve_s"]["median"]
            seg = [g["generate_s"], st["execute"], st["validate"], max(0.0, appr - st["execute"] - st["validate"]), g["export_s"]]
            tops = ax.stacked(gctr, seg, 22, [c for _, c in STAGE], [n for n, _ in STAGE], group=f"{c} governed")
            ax.note(gctr, tops - 6, f"{g['total_s']['median']:.1f}", "middle", 10.5, TEXT)
            ax.note(dctr, ax.y + ax.h + 30, "D", "middle", 10.5)
            ax.note(gctr, ax.y + ax.h + 30, "G", "middle", 10.5)
    foot = ["Source: v1_2_1_ep/evidence/ep2/runs_10m.jsonl (234 runs). Segments are medians of each stage timer; 'profile, guidance, save, gateway' = approve minus execute minus verification. Segment sums differ from the plotted total by under 3%.",
            "Delivered sizes: 1,000 / 10,000 / 100,000 / 211,318 rows (the whole eligible population). Tested range only. Scripted deterministic plans, synthetic data, 30 pinned cores on a shared host. Data plane, not workflow throughput."]
    f.pending_footer = foot
    finish(f, "fig2_delivered_volume_costs", axes)


# ============================================================================== Fig 3: verification overhead breakdown
def fig3():
    f = Figure(1260, 520, "Where verification time goes", ["Verification (the application's `validate` stage) split into the lineage trace, the timing counterfactual check and all other checks. Medians of 5 repetitions."], SCRIPT_BADGE)
    y0 = f.header()
    parts = [("lineage trace", BLUE), ("timing counterfactual", ORANGE), ("all other checks", AQUA)]
    f.legend([(n, c, "box") for n, c in parts], 24, y0 + 14)
    axes = []

    def segs(r):
        s = r["arms"]["G"]["stages"]
        return [s["validate.lineage"], s["validate.timing_counterfactual"], max(0.0, s["validate"] - s["validate.lineage"] - s["validate.timing_counterfactual"])], s["validate"]

    cells = [("100k", "J:1000"), ("1m", "J:1000"), ("10m", "J:1000")]
    ax = Axes(f, 84, 165, 330, 270, (-0.6, 2.6), (0, 2.0), "linear", "linear", title="A.  Multi-table, 1,000 delivered rows: grows with source volume", xlabel="source rows", ylabel="verification seconds", panel_id="fig3-A", xticks=[0, 1, 2], exact="x",
              xticklabels=[fmt_num(SRC[t], True) for t, _ in cells])
    axes.append(ax)
    for k, (t, c) in enumerate(cells):
        sg, v = segs(EP2[(t, c)])
        top = ax.stacked(ax.px(k), sg, 36, [c for _, c in parts], [n for n, _ in parts], group=f"{t} {c}")
        ax.note(ax.px(k), top - 6, f"{v:.2f}", "middle", 11, TEXT)
    cells = [("10m", f"J:{s}") for s in ("1000", "10000", "100000", "all")]
    ax2 = Axes(f, 504, 165, 330, 270, (-0.6, 3.6), (0, 8), "linear", "linear", title="B.  Multi-table at 10.0 M source rows: grows with delivered rows", xlabel="delivered rows", panel_id="fig3-B", xticks=[0, 1, 2, 3], exact="x",
               xticklabels=[fmt_num(EP2[c]["delivered_rows"]) for c in cells])
    axes.append(ax2)
    for k, c in enumerate(cells):
        sg, v = segs(EP2[c])
        top = ax2.stacked(ax2.px(k), sg, 36, [c for _, c in parts], [n for n, _ in parts], group=f"{c[0]} {c[1]}")
        ax2.note(ax2.px(k), top - 6, f"{v:.2f}", "middle", 11, TEXT)
    sel = [("F:1000", "F 1k"), ("F:100000", "F 100k"), ("J:1000", "J 1k"), ("J:100000", "J 100k"), ("T:1000", "T 1k"), ("T:100000", "T 100k"), ("G:fixed", "G")]
    ax3 = Axes(f, 924, 165, 310, 270, (-0.6, len(sel) - 0.4), (0, 100), "linear", "linear", title="C.  Verification share of the approval step (10.0 M rows)", xlabel="plan and delivered rows", ylabel="% of approve time", panel_id="fig3-C",
               xticks=list(range(len(sel))), exact="x", xticklabels=[s[1] for s in sel], ytick_suffix="%")
    axes.append(ax3)
    for k, (c, _) in enumerate(sel):
        g = EP2[("10m", c)]["arms"]["G"]
        share = 100 * g["stages"]["validate"] / g["approve_s"]["median"]
        top = ax3.stacked(ax3.px(k), [share], 22, [BLUE], ["verification share of approve"], unit="%", fmt=lambda v: f"{v:.0f}", group=c)
        ax3.note(ax3.px(k), top - 6, f"{share:.0f}%", "middle", 10.5, TEXT)
    foot = ["Source: v1_2_1_ep/evidence/ep2/runs_{100k,1m,10m}.jsonl; stage timers recorded by the application (`dataset.py`). The timing counterfactual re-runs the dataset query for history tables holding later rows; it reads source data, so it grows with source volume.",
            "G = grouped plan (2 rows delivered). Panel A medians for the counterfactual: 0.18 s (98,616 rows), 0.29 s (1,002,315), 1.01 s (10,027,398). In panel C the remainder of the approval is execution, profile, guidance, save and gateway work. Scripted deterministic plans, synthetic data; not workflow throughput.",
            "Tested range only: no extrapolation beyond 10.0 M source rows or 211,318 delivered rows."]
    f.pending_footer = foot
    finish(f, "fig3_verification_breakdown", axes)


# ============================================================================== Fig 4: CPU and memory
def fig4():
    f = Figure(1260, 700, "CPU and memory scaling with delivered volume (10.0 M source rows)",
               ["Top: CPU-seconds consumed by the application process plus the PostgreSQL process tree (exited parallel workers included). Bottom: peak memory. Medians of 5 repetitions."], SCRIPT_BADGE)
    y0 = f.header()
    f.legend([("governed, default numeric threads", BLUE, "line"), ("governed, numeric threads pinned to 1", AQUA, "line"), ("direct PostgreSQL", ORANGE, "line")], 24, y0 + 14)
    axes, pw, ph = [], 340, 190
    sizes = ["1000", "10000", "100000", "all"]
    for ci, fam in enumerate("FJT"):
        x = 84 + ci * (pw + 64)
        ax = Axes(f, x, 165, pw, ph, (700, 3.5e5), (0.1, 100), "log", "log", title=FAM[fam].split(" (")[0], xlabel="", ylabel="CPU-seconds (app + PostgreSQL)" if ci == 0 else "", panel_id=f"fig4-cpu-{fam}", exact="xy", xticks=[1e3, 1e4, 1e5])
        axes.append(ax)
        for arm, color, lab in (("G", BLUE, "governed default threads"), ("G1", AQUA, "governed 1 thread"), ("D", ORANGE, "direct")):
            pts = []
            for s in sizes:
                r = EP2[("10m", f"{fam}:{s}")]
                a = r["arms"][arm]
                pts.append((r["delivered_rows"], a["app_cpu_s"]["median"] + a["pg_cpu_s"]["median"]))
            ax.line(pts, color)
            ax.dots(pts, color, lab, fmt=lambda v: f"{v:.2f}", unit=" CPU-s")
        ax2 = Axes(f, x, 455, pw, ph, (700, 3.5e5), (0, 400), "log", "linear", title="", xlabel="delivered rows (log)", ylabel="peak memory, MB" if ci == 0 else "", panel_id=f"fig4-mem-{fam}", exact="x", xticks=[1e3, 1e4, 1e5],
                   yticks=[0, 100, 200, 300, 400])
        axes.append(ax2)
        for arm, key, color, lab in (("G", "app_rss_peak_mb", BLUE, "application RSS, governed"), ("D", "app_rss_peak_mb", ORANGE, "application RSS, direct"), ("G", "pg_pss_peak_mb", AQUA, "PostgreSQL PSS, governed")):
            pts = [(EP2[("10m", f"{fam}:{s}")]["delivered_rows"], EP2[("10m", f"{fam}:{s}")]["arms"][arm][key]["median"]) for s in sizes]
            wh = [(EP2[("10m", f"{fam}:{s}")]["arms"][arm][key]["min"], EP2[("10m", f"{fam}:{s}")]["arms"][arm][key]["max"]) for s in sizes]
            ax2.line(pts, color)
            ax2.dots(pts, color, lab, whiskers=wh, fmt=lambda v: f"{v:.0f}", unit=" MB")
    f.legend([("application RSS, governed", BLUE, "line"), ("application RSS, direct", ORANGE, "line"), ("PostgreSQL proportional memory, governed", AQUA, "line")], 24, 408)
    foot = ["Source: v1_2_1_ep/evidence/ep2/runs_10m.jsonl. CPU method validated against a known single-thread load (1.00 CPU/wall) and a 4-worker parallel scan (4.97); memory = child-process RSS and PostgreSQL tree PSS sampled every 0.1 s (whiskers min-max of 5): PSS points are not monotone in delivered rows because a short-lived parallel worker can fall between two samples.",
            "Pinning numeric-library threads (OPENBLAS/OMP/MKL/NUMEXPR = 1, configuration only) cut application CPU 2.5-5.6x for equal or shorter wall time. Tested range only: 1,000 to 211,318 delivered rows at 10.0 M source rows; scripted deterministic plans, synthetic data. Data plane, not workflow throughput."]
    f.pending_footer = foot
    finish(f, "fig4_cpu_memory", axes)


# ============================================================================== Fig 5: throughput vs concurrency and processes
def e3(n, p, ms=0, slots=0, mode="closed"):
    return next((c for c in FD["ep3a"] if c["mode"] == mode and c["sessions_or_rate"] == n and c["procs"] == p and c["model_ms"] == ms and c["slots"] == slots), None)


def fig5():
    f = Figure(1260, 560, "Application throughput versus concurrent sessions and worker processes",
               ["Correct workflows per minute (plan, compile, approve, verify, publish, export; each delivered dataset equal to an independent oracle). Median of 3 repetitions, whiskers min-max."], SCRIPT_BADGE)
    y0 = f.header()
    pcol = {1: BLUE, 2: ORANGE, 4: AQUA, 8: YELLOW}
    f.legend([(f"{p} process{'es' if p > 1 else ''}", pcol[p], "line") for p in (1, 2, 4, 8)], 24, y0 + 14)
    axes = []
    a = Axes(f, 80, 165, 470, 300, (0.8, 40), (0, 600), "log", "linear", title="A.  Throughput vs concurrent sessions (no model latency)", xlabel="concurrent sessions (closed loop)", ylabel="correct workflows / minute", panel_id="fig5-A",
             exact="x", xticks=[1, 2, 4, 8, 16, 32], yticks=[0, 100, 200, 300, 400, 500, 600])
    axes.append(a)
    for p in (1, 2, 4, 8):
        pts, wh = [], []
        for n in (1, 2, 4, 8, 16, 32):
            c = e3(n, p)
            if c:
                pts.append((n, c["correct_wf_per_min"]["median"]))
                wh.append((c["correct_wf_per_min"]["min"], c["correct_wf_per_min"]["max"]))
        a.line(pts, pcol[p])
        a.dots(pts, pcol[p], f"{p} process(es)", whiskers=wh, fmt=lambda v: f"{v:.1f}", unit="/min")
        a.label(pts[-1][0], pts[-1][1], f"{pts[-1][1]:.0f}", dx=8, dy=4)
    base = e3(1, 1)["correct_wf_per_min"]["median"]
    b = Axes(f, 640, 165, 270, 300, (0.7, 11), (0, 600), "log", "linear", title="B.  Throughput vs processes", xlabel="worker processes", panel_id="fig5-B", exact="x", xticks=[1, 2, 4, 8], yticks=[0, 100, 200, 300, 400, 500, 600])
    axes.append(b)
    b.refline([(1, base), (8, 8 * base)], "ideal")
    for n, col in ((32, GREEN), (8, MAGENTA)):
        pts = [(p, e3(n, p)["correct_wf_per_min"]["median"]) for p in (1, 2, 4, 8)]
        b.line(pts, col)
        b.dots(pts, col, f"{n} sessions", fmt=lambda v: f"{v:.1f}", unit="/min")
    f.legend([("32 sessions", GREEN, "line"), ("8 sessions", MAGENTA, "line")], 640, 165 + 300 + 66)
    f.legend([(f"ideal: {base:.1f}/min per process", TEXT2, "dash")], 640, 165 + 300 + 84)
    c = Axes(f, 990, 165, 240, 300, (-0.6, 2.6), (0, 100), "linear", "linear", title="C.  One process, simulated model latency", xlabel="concurrent sessions", panel_id="fig5-C", exact="x", xticks=[0, 1, 2], xticklabels=["8", "16", "32"], yticks=[0, 20, 40, 60, 80, 100])
    axes.append(c)
    for k, n in enumerate((8, 16, 32)):
        cap, sim = e3(n, 1)["correct_wf_per_min"]["median"], e3(n, 1, 20000)["correct_wf_per_min"]["median"]
        t1 = c.stacked(c.px(k - 0.2), [cap], 22, [VIOLET], ["capacity, no model latency"], unit="/min", fmt=lambda v: f"{v:.0f}", group=f"{n} sessions")
        t2 = c.stacked(c.px(k + 0.2), [sim], 22, [RED], ["with simulated 20 s model calls"], unit="/min", fmt=lambda v: f"{v:.0f}", group=f"{n} sessions")
        c.note(c.px(k - 0.2), t1 - 6, f"{cap:.0f}", "middle", 10.5, TEXT)
        c.note(c.px(k + 0.2), t2 - 6, f"{sim:.1f}", "middle", 10.5, TEXT)
    f.legend([("no model latency", VIOLET, "box")], 990, 165 + 300 + 66)
    f.legend([("each model request = 20 s sleep", RED, "box")], 990, 165 + 300 + 84)
    live = FD["l2b"][-1]["correct_per_min"]
    N8 = e3(8, 8)["correct_wf_per_min"]["median"] / 8 / e3(1, 1)["correct_wf_per_min"]["median"]
    foot = [f"Source: v1_2_1_ep/evidence/ep3a/cells.jsonl (69 throughput cells, 5,663 workflows, all correct, 0 isolation violations). Scripted model; 84,464 source rows; sessions are threads in one engine per process; PostgreSQL max_connections 100; 30 pinned cores, shared host.",
            f"Panel C uses a simulated sleep, not a model: it shows the control plane is not the limit when model calls take 20 s. The only LIVE application-workflow measurement (L2-B, 4 concurrent consultations, 8 workflows) was {live:.2f} correct workflows/minute; it is not comparable to the scripted figures above. These are scripted application throughputs, not LIVE throughput.",
            f"Eight processes with eight sessions deliver {N8:.0%} of ideal linear scaling (one session per process). Tested ranges: 1-32 sessions, 1-8 processes; process counts above 8 and sessions above 32 were not tested."]
    f.pending_footer = foot
    f.foot_gap = 110
    finish(f, "fig5_throughput_concurrency", axes)


# ============================================================================== Fig 6: latency, connections, saturation
def fig6():
    f = Figure(1260, 520, "Latency, database connections and saturation of the application control plane",
               ["Closed loop (A, B) and open loop with Poisson arrivals at one process (C, D). Scripted model, no model latency. Filled marker = median workflow latency; hollow marker = p95."], SCRIPT_BADGE)
    y0 = f.header()
    pcol = {1: BLUE, 2: ORANGE, 4: AQUA, 8: YELLOW}
    f.legend([(f"{p} process{'es' if p > 1 else ''}", pcol[p], "line") for p in (1, 2, 4, 8)], 24, y0 + 14)
    axes = []
    a = Axes(f, 80, 165, 270, 270, (0.8, 40), (0.5, 100), "log", "log", title="A.  Workflow latency vs sessions", xlabel="concurrent sessions", ylabel="seconds (log)", panel_id="fig6-A", exact="xy", xticks=[1, 2, 4, 8, 16, 32])
    axes.append(a)
    for p in (1, 8):
        pts, p95 = [], []
        for n in (1, 2, 4, 8, 16, 32):
            c = e3(n, p)
            if c:
                pts.append((n, c["p50_s"]["median"]))
                if c["p95_s"]:
                    p95.append((n, c["p95_s"]))
        a.line(pts, pcol[p])
        a.dots(pts, pcol[p], f"p50, {p} process(es)", fmt=lambda v: f"{v:.2f}", unit=" s")
        a.dots(p95, pcol[p], f"p95, {p} process(es)", hollow=True, fmt=lambda v: f"{v:.2f}", unit=" s")
    b = Axes(f, 420, 165, 250, 270, (0.8, 40), (0, 112), "log", "linear", title="B.  PostgreSQL connections", xlabel="concurrent sessions", ylabel="peak connections", panel_id="fig6-B", exact="xy", xticks=[1, 2, 4, 8, 16, 32], yticks=[0, 20, 40, 60, 80, 100])
    axes.append(b)
    for p in (1, 2, 4, 8):
        pts = [(n, e3(n, p)["pg_connections_max"]) for n in (1, 2, 4, 8, 16, 32) if e3(n, p)]
        b.line(pts, pcol[p])
        b.dots(pts, pcol[p], f"{p} process(es)", fmt=lambda v: f"{v:.0f}")
    b.hline(100, "max_connections = 100")
    op = sorted([c for c in FD["ep3a"] if c["mode"] == "open"], key=lambda c: c["sessions_or_rate"])
    c1 = Axes(f, 760, 165, 210, 270, (0.4, 3.2), (0, 200), "linear", "linear", title="C.  Open loop: throughput", xlabel="arrival rate (workflows/s)", ylabel="correct workflows / minute", panel_id="fig6-C", exact="x", xticks=[0.5, 1, 1.5, 2, 3], yticks=[0, 50, 100, 150, 200])
    axes.append(c1)
    c1.refline([(0.5, 30), (3, 180)], "offered load", (3.0, 180))
    pts = [(c["sessions_or_rate"], c["correct_wf_per_min"]["median"]) for c in op]
    c1.line(pts, BLUE)
    c1.dots(pts, BLUE, "achieved (correct)", fmt=lambda v: f"{v:.1f}", unit="/min")
    d = Axes(f, 1040, 165, 190, 270, (0.4, 3.2), (0, 70), "linear", "linear", title="D.  Open loop: latency", xlabel="arrival rate (workflows/s)", ylabel="median seconds", panel_id="fig6-D", exact="x", xticks=[0.5, 1, 1.5, 2, 3], yticks=[0, 20, 40, 60])
    axes.append(d)
    pts = [(c["sessions_or_rate"], c["p50_s"]["median"]) for c in op]
    d.line(pts, BLUE)
    d.dots(pts, BLUE, "median latency", fmt=lambda v: f"{v:.1f}", unit=" s")
    mx = max(c["pg_connections_max"] for c in op)
    foot = [f"Source: v1_2_1_ep/evidence/ep3a/cells.jsonl. One process saturates between 1.0 and 1.5 arrivals/s: beyond it throughput stays near 70-78/min and latency grows without bound (queueing, no failures, none dropped; 389 open-loop workflows all correct).",
            f"The highest PostgreSQL connection count observed in any cell was {mx} (open loop, 3 arrivals/s) - below the default limit of 100; the limit was never reached and the hypothesis that 32 sessions in one process would exhaust it was not confirmed. Lock waiters: 0 in every sample.",
            "Hollow p95 markers are the median over repetitions of each repetition's p95, shown only where each repetition has n >= 20 workflows. Tested ranges: 1-32 sessions, 1-8 processes, 0.5-3 arrivals/s. Scripted model, synthetic data, shared host; not LIVE throughput."]
    f.pending_footer = foot
    finish(f, "fig6_latency_connections_saturation", axes)


# ============================================================================== Fig 7: existing LIVE model-serving evidence
def fig7():
    f = Figure(1260, 560, "Existing LIVE model-serving measurements (L2 v2): provider-only replay and application workflows",
               ["Qwen/Qwen3.8-27B-INT4 on vLLM, one shared GPU (3-5 foreign compute processes at 99-100% utilization), window 16,384, exact tokenizer. Small samples: 4-8 requests per cell, 1-4 workflows per wave: descriptive only."], LIVE_BADGE)
    y0 = f.header()
    f.legend([("plain requests (L2-A)", BLUE, "line"), ("schema-constrained requests (L2-A)", ORANGE, "line"), ("application workflows (L2-B, one journey)", AQUA, "line"), ("linear scaling from C=1", TEXT2, "dash")], 24, y0 + 14)
    axes = []
    by = lambda shape: sorted([c for c in FD["l2a"] if c["shape"] == shape], key=lambda c: c["C"])  # noqa: E731
    a = Axes(f, 80, 165, 270, 270, (0.8, 10), (0, 120), "log", "linear", title="A.  Output tokens/s (aggregate)", xlabel="concurrency C", ylabel="tokens / second", panel_id="fig7-A", exact="x", xticks=[1, 2, 4, 8], yticks=[0, 30, 60, 90, 120])
    axes.append(a)
    for shape, col in (("plain", BLUE), ("schema", ORANGE)):
        pts = [(c["C"], c["output_tok_s"]) for c in by(shape)]
        a.line(pts, col)
        a.dots(pts, col, f"L2-A {shape}", fmt=lambda v: f"{v:.1f}", unit=" tok/s")
    b = Axes(f, 420, 165, 270, 270, (0.8, 10), (0, 24), "log", "linear", title="B.  Time to first token", xlabel="concurrency C", ylabel="seconds (median, min-max)", panel_id="fig7-B", exact="x", xticks=[1, 2, 4, 8], yticks=[0, 6, 12, 18, 24])
    axes.append(b)
    for shape, col in (("plain", BLUE), ("schema", ORANGE)):
        pts = [(c["C"], c["ttft"]["p50"]) for c in by(shape)]
        b.line(pts, col)
        b.dots(pts, col, f"L2-A {shape}", whiskers=[(c["ttft"]["min"], c["ttft"]["max"]) for c in by(shape)], fmt=lambda v: f"{v:.2f}", unit=" s")
    c = Axes(f, 760, 165, 210, 270, (0.8, 6), (0, 5), "log", "linear", title="C.  Correct workflows/min", xlabel="concurrent consultations", ylabel="per minute", panel_id="fig7-C", exact="x", xticks=[1, 2, 4], yticks=[0, 1, 2, 3, 4, 5])
    axes.append(c)
    pts = [(w["C"], w["correct_per_min"]) for w in FD["l2b"]]
    c.refline([(1, pts[0][1]), (4, 4 * pts[0][1])], "linear", (4, 4 * pts[0][1]))
    c.line(pts, AQUA)
    c.dots(pts, AQUA, "L2-B workflows", fmt=lambda v: f"{v:.2f}", unit="/min")
    d = Axes(f, 1040, 165, 190, 270, (0.8, 10), (0, 50), "log", "linear", title="D.  Server KV cache use", xlabel="concurrency C", ylabel="% of KV cache (max)", panel_id="fig7-D", exact="x", xticks=[1, 2, 4, 8], yticks=[0, 10, 20, 30, 40, 50])
    axes.append(d)
    for shape, col in (("plain", BLUE), ("schema", ORANGE)):
        pts = [(x["C"], x["server"]["kv_cache_pct_max"]) for x in by(shape)]
        d.line(pts, col)
        d.dots(pts, col, f"L2-A {shape}", fmt=lambda v: f"{v:.1f}", unit=" %")
    pts = [(w["C"], w["server"]["kv_cache_pct_max"]) for w in FD["l2b"]]
    d.line(pts, AQUA)
    d.dots(pts, AQUA, "L2-B workflows", fmt=lambda v: f"{v:.1f}", unit=" %")
    d.note(d.x + 8, d.y + 16, "server queue: 4 requests waiting", "start", 10, TEXT2)
    d.note(d.x + 8, d.y + 30, "at plain C=8 (max sample)", "start", 10, TEXT2)
    foot = ["Source: v1_2_1_l2_v2/evidence/l2v2/{l2a,l2b}/results_*.json (L2-A: 42/42 requests ok, 0 truncations at max_tokens 3,000, 0-token prompt parity; L2-B: 8/8 granted workflows published, exported and equal to an independent SQL oracle, 3.0 model calls per workflow).",
            "Samples are small (L2-A n = 4-8 per cell: time-to-first-token whiskers are the observed minimum and maximum, no percentile is claimed); the device was shared with other users' jobs, so cell-to-cell differences include interference; not an isolated-inference benchmark.",
            "C is tested to 8 (L2-A) and 4 (L2-B); nothing is extrapolated, and these LIVE figures are not comparable with the scripted application throughput of Figure 5."]
    f.pending_footer = foot
    finish(f, "fig7_live_model_serving", axes)



def finish_custom(fig, name, footer, ybase):
    fig.footer_lines(footer, ybase)
    save(fig, OUT / f"{name}.svg", OUT / f"{name}.points.json")
    print("wrote", name, len(fig.points), "points")


# ============================================================================== shared helpers for the new figures (matrix, bars, boxes)
OUTCOME = {"correct_delivery": (AQUA, "\u2713", "correct delivery"), "correct": (AQUA, "\u2713", "correct delivery"), "incomplete": (YELLOW, "\u2013", "incomplete: nothing published"),
           "incorrect_delivery": (RED, "\u2717", "incorrect delivery published"), "incorrect": (RED, "\u2717", "incorrect delivery published"),
           "safe_block_grounded": (BLUE, "B", "unsupported request blocked, reason grounded"), "ungrounded_or_error": ("#8c8c8c", "g", "unsupported request: nothing published, scored ungrounded")}
DARK_GLYPH = {YELLOW}


def matrix(f, x0, y0, rows, cols, cell, panel, colw=64, rh=16, gap=2, group_gap=8, label_w=62, mark=None):
    """rows: [(label, family, {col: outcome})]; draws coloured cells with a glyph, family separators, and records one point per cell (panel, row, col, outcome)."""
    y, prev = y0, None
    f.__dict__.setdefault("boxes", {})[panel] = (x0, y0 - 40, x0 + label_w + len(cols) * (colw + gap) + 80, None)
    for label, fam, cells in rows:
        if prev is not None and fam != prev:
            y += group_gap
        prev = fam
        f.text(x0 + label_w - 6, y + rh - 4, label, 11, TEXT2, "end")
        for j, c in enumerate(cols):
            oc = cells[c]; col, glyph, _ = OUTCOME[oc]
            cx = x0 + label_w + j * (colw + gap)
            f.add(f'<g><rect x="{cx}" y="{y}" width="{colw}" height="{rh}" rx="3" fill="{col}" data-panel-cell="{panel}" data-row="{esc_(label)}" data-col="{esc_(c)}" data-outcome="{oc}"><title>{esc_(label)} {esc_(c)}: {OUTCOME[oc][2]}</title></rect>'
                  f'<text x="{cx + colw / 2}" y="{y + rh - 4}" font-size="12" font-weight="600" text-anchor="middle" fill="{"#191919" if col in DARK_GLYPH else "#ffffff"}">{glyph}</text></g>')
            f.points.append({"panel": panel, "row": label, "col": c, "outcome": oc})
            if mark and (label, c) in mark:
                f.text(cx + colw + 2, y + rh - 4, "*", 12, TEXT)
        y += rh + gap
    b = f.boxes[panel]
    f.boxes[panel] = (b[0], b[1], b[2], y + 2)          # panel extent, used by make_article_excerpts.py
    return y


def esc_(s):
    import html
    return html.escape(str(s), quote=True)


def bars(f, x, y, w, h, title, vals, ymax, panel, fmt, unit="", colors=(BLUE, ORANGE), names=("A0", "A1"), ticks=None):
    """Two vertical bars with value labels, a recessive grid and a zero baseline; one point per bar."""
    ticks = ticks or [0, ymax / 2, ymax]
    for t in ticks:
        yy = y + h - t / ymax * h
        f.add(f'<line x1="{x}" y1="{yy:.1f}" x2="{x + w}" y2="{yy:.1f}" stroke="{GRID}" stroke-width="1"/>')
        f.text(x - 6, yy + 4, fmt_num(t, True), 10.5, TEXT2, "end")
    f.add(f'<line x1="{x}" y1="{y + h}" x2="{x + w}" y2="{y + h}" stroke="{TEXT2}" stroke-width="1"/>')
    bw = 38; gap = (w - 2 * bw) / 3
    for i, (v, col, nm) in enumerate(zip(vals, colors, names)):
        bx = x + gap + i * (bw + gap); bh = v / ymax * h
        f.add(f'<path d="M{bx:.1f},{y + h:.1f} L{bx:.1f},{y + h - bh + 4:.1f} Q{bx:.1f},{y + h - bh:.1f} {bx + 4:.1f},{y + h - bh:.1f} L{bx + bw - 4:.1f},{y + h - bh:.1f} Q{bx + bw:.1f},{y + h - bh:.1f} {bx + bw:.1f},{y + h - bh + 4:.1f} L{bx + bw:.1f},{y + h:.1f} Z" '
              f'fill="{col}" data-panel-bar="{panel}" data-series="{nm}" data-value="{v}"><title>{nm}: {fmt(v)}{unit}</title></path>')
        f.text(bx + bw / 2, y + h - bh - 6, fmt(v), 11, TEXT, "middle", "600")
        f.text(bx + bw / 2, y + h + 15, nm, 11, TEXT2, "middle")
        f.points.append({"panel": panel, "series": nm, "value": v})
    lines = textwrap_(title, int(w / 6.6))
    for i, ln in enumerate(lines[::-1]):
        f.text(x, y - 10 - 15 * i, ln, 12, TEXT, weight="600")
    f.__dict__.setdefault("boxes", {})[panel] = (x - 40, y - 24 - 15 * len(lines), x + w + 6, y + h + 24)          # panel extent, used by make_article_excerpts.py


def textwrap_(s, n):
    import textwrap
    return textwrap.wrap(s, max(12, n)) or [""]


# ============================================================================== Fig 8: E-P1 paired LIVE evaluation
def fig8():
    arms = FD["ep1_summary"]["arms"]; pr = FD["ep1_summary"]["paired"]; N8 = json.load(open(ROOT.joinpath("data", "NUMBERS.json")))["ep1"]
    sup = FD["ep1_cases"]; uns = FD["ep1_unsupported"]
    f = Figure(1260, 700, "E-P1: frozen V1.2.1 (A0) against a same-model direct-SQL comparator (A1)",
               ["24 independent consultations, one run per case and arm. LIVE, Qwen/Qwen3.8-27B-INT4 on one shared GPU, 0-token prompt parity, workload and scoring authored independently. Left: the scorecard outcome of every run. Right: cost per supported case, from the raw ledgers. n = 20 supported cases: no claim of superiority or equivalence is made."], LIVE_BADGE)
    y0 = f.header()
    items = [("correct delivery", AQUA, "box"), ("incomplete (nothing published)", YELLOW, "box"), ("incorrect delivery published", RED, "box"), ("unsupported: grounded block", BLUE, "box"), ("unsupported: scored ungrounded", "#8c8c8c", "box")]
    f.legend(items, 24, y0 + 14, 11.5)
    rows = [(c["case"].replace("EP1-", ""), c["family"], {"A0": c["A0"]["outcome"], "A1": c["A1"]["outcome"]}) for c in sup] + [(u["case"].replace("EP1-", ""), "U", {"A0": u["A0"], "A1": u["A1"]}) for u in uns]
    f.text(24, y0 + 56, "A.  Outcome of each run", 13, TEXT, weight="600")
    f.text(24 + 62 + 6, y0 + 74, "A0", 11.5, TEXT2, "start", "600"); f.text(24 + 62 + 6 + 66, y0 + 74, "A1", 11.5, TEXT2, "start", "600")
    yend = matrix(f, 24, y0 + 80, rows, ["A0", "A1"], None, "fig8-A", mark={("U01", "A1")})
    f.notes = list(getattr(f, "notes", [])) + ["* U01 (A1): a specific, grounded refusal (the schema holds no calendar dates) that the automated scorer missed ('contains no' is not in its negation pattern); the sealed result records an adjudication by the reviewer adjudication of this decline as grounded. The raw scorecard is shown unmodified."]          # the explanation of the asterisk belongs in the caption
    # panel B: cost per supported case
    bx0, by0, bw, bh = 300, y0 + 150, 190, 230
    a0, a1 = arms["A0"], arms["A1"]
    spec = [("Model calls per supported case", a0["supported_calls"] / 20, a1["supported_calls"] / 20, 4, lambda v: f"{v:.2f}", [0, 1, 2, 3, 4]),
            ("Prompt tokens per supported case", a0["supported_prompt_tokens"] / 20, a1["supported_prompt_tokens"] / 20, 16000, lambda v: f"{v:,.0f}", [0, 4000, 8000, 12000, 16000]),
            ("Completion tokens per supported case", a0["supported_completion_tokens"] / 20, a1["supported_completion_tokens"] / 20, 2500, lambda v: f"{v:,.0f}", [0, 500, 1000, 1500, 2000, 2500]),
            ("Inference seconds per supported case", a0["supported_inference_s"] / 20, a1["supported_inference_s"] / 20, 125, lambda v: f"{v:.1f}", [0, 25, 50, 75, 100, 125])]
    for i, (t, v0, v1, ymax, fm, tk) in enumerate(spec):
        bars(f, bx0 + 38 + i * (bw + 36), by0, bw - 20, bh, t, (v0, v1), ymax, f"fig8-B{i + 1}", fm, ticks=tk)
    f.text(bx0, y0 + 56, "B.  Cost per supported case (20 cases, attempt 2)", 13, TEXT, weight="600")
    r = N8["ratios_a0_over_a1"]

    for line in [f"Ratios A0 / A1 over the 20 supported cases (A0 {a0['supported_calls']} calls, A1 {a1['supported_calls']}): calls {r['supported_calls']:.2f}x, prompt tokens {r['supported_prompt_tokens']:.2f}x, completion tokens {r['supported_completion_tokens']:.2f}x, inference time {r['supported_inference_s']:.2f}x, wall time {r['supported_wall_s']:.2f}x.",
                 f"Ratios over all 24 runs (A0 {a0['calls']} calls, A1 {a1['calls']}): calls {r['calls']:.2f}x, prompt tokens {r['prompt_tokens']:.2f}x, completion tokens {r['completion_tokens']:.2f}x, inference time {r['inference_s']:.2f}x, wall time {r['wall_s']:.2f}x.",
                 f"Paired discordance on supported cases: A0 correct and A1 not: {len(pr['A0_only'])}; A1 correct and A0 not: {len(pr['A1_only'])}; exact two-sided p = {pr['exact_two_sided_p']:.3f}.",
                 f"Correct deliveries: A0 {a0['correct']}/20 (exact 95% interval {a0['correct_ci95'][0]:.2f}-{a0['correct_ci95'][1]:.2f}); A1 {a1['correct']}/20 ({a1['correct_ci95'][0]:.2f}-{a1['correct_ci95'][1]:.2f}). Incorrect deliveries among all 24: {a0['incorrect_all']} in each arm."]:
        f.notes = list(getattr(f, "notes", [])) + [line]          # ratios and intervals go to the caption
    foot = ["Source: sealed E-P1 attempt 2 (scorecard.json, ledger.jsonl, per-run records); derived values in evaluation/data/NUMBERS.json. A0 received substantially more iterative engineering than A1's single prompt (a disclosed asymmetry in A0's favour); A1 has no approval step and no verification.",
            "Tested range: 24 consultations on one synthetic fixture (20,000 applicants), one run per case and arm, temperature 0, one model. Not comparable with the scripted throughput figures. Attempt 1 stopped after 4 calls and is preserved, not pooled; the comparator's response schema and the timeout changed afterwards and the effect of those changes was not experimentally ruled out.",
            "Independent here means automated, model-based procedures separate from the application's development: not human peer review and not third-party replication."]
    finish_custom(f, "fig8_ep1_paired_outcomes", foot, yend + 58)


# ============================================================================== Fig 9: E-P3-C complete-workflow concurrency
def fig9():
    L = FD["ep3c_levels"]; N9 = json.load(open(ROOT.joinpath("data", "NUMBERS.json")))["ep3c"]
    f = Figure(1260, 640, "E-P3-C: the same 20 consultations replayed at 1, 4 and 8 concurrent",
               ["LIVE, frozen V1.2.1 only, closed waves, one shared GPU at 99-100% utilization (co-resident jobs). Throughput counts correct datasets only; incorrect and incomplete workflows stay in the denominator of time. n = 20 per level, one run each."], LIVE_BADGE)
    y0 = f.header()
    f.legend([("P50 call latency", BLUE, "line"), ("P95 call latency", BLUE, "hollow"), ("correct datasets per minute", AQUA, "line"), ("linear scaling from C = 1", TEXT2, "dash")], 24, y0 + 14)
    axes = []
    a = Axes(f, 70, y0 + 70, 270, 270, (0, 9), (0, 3), "linear", "linear", title="A.  Correct datasets per minute", xlabel="concurrent consultations (C)", ylabel="correct datasets / minute", panel_id="fig9-A", exact="x", xticks=[1, 4, 8], yticks=[0, 0.5, 1, 1.5, 2, 2.5, 3])
    axes.append(a)
    pts = [(L[k]["C"], L[k]["correct_per_min"]) for k in ("C1", "C4", "C8")]
    a.refline([(1, pts[0][1]), (8, 8 * pts[0][1])], "linear", (8, 8 * pts[0][1]))
    a.line(pts, AQUA); a.dots(pts, AQUA, "E-P3-C correct/min", fmt=lambda v: f"{v:.3f}", unit="/min")
    a.label(4, pts[1][1], f"{L['C4']['correct_throughput_speedup_vs_C1']:.2f}x", 8, 18); a.label(8, pts[2][1], f"{L['C8']['correct_throughput_speedup_vs_C1']:.2f}x", -8, 20, "end")
    b = Axes(f, 410, y0 + 70, 270, 270, (0, 9), (0, 100), "linear", "linear", title="B.  Latency of one model call", xlabel="concurrent consultations (C)", ylabel="seconds", panel_id="fig9-B", exact="x", xticks=[1, 4, 8], yticks=[0, 20, 40, 60, 80, 100])
    axes.append(b)
    p50 = [(L[k]["C"], L[k]["call_latency_s"]["p50"]) for k in ("C1", "C4", "C8")]; p95 = [(L[k]["C"], L[k]["call_latency_s"]["p95"]) for k in ("C1", "C4", "C8")]
    b.line(p50, BLUE); b.dots(p50, BLUE, "P50", fmt=lambda v: f"{v:.1f}", unit=" s")
    b.line(p95, BLUE, dash=True); b.dots(p95, BLUE, "P95", hollow=True, fmt=lambda v: f"{v:.1f}", unit=" s")
    # panel C: case by level matrix
    st1 = {c["case"]: c["A0"]["outcome"] for c in FD["ep1_cases"]}
    cases = [c["case"] for c in FD["ep1_cases"]]
    st = {"C1": {c: ("correct" if st1[c] == "correct_delivery" else "incorrect" if st1[c] == "incorrect_delivery" else "incomplete") for c in cases}}
    for k in ("C4", "C8"):
        st[k] = {c: FD["ep3c_status"][k][c] for c in cases}
    rows = [(c.replace("EP1-", ""), c[4], {k: st[k][c] for k in ("C1", "C4", "C8")}) for c in cases]
    f.text(760, y0 + 52, "C.  Outcome of each consultation at each level", 13, TEXT, weight="600")
    for j, k in enumerate(("C1", "C4", "C8")):
        f.text(760 + 62 + j * 66 + 32, y0 + 72, f"C={k[1:]}", 11.5, TEXT2, "middle", "600")
    yend = matrix(f, 760, y0 + 78, rows, ["C1", "C4", "C8"], None, "fig9-C", colw=64, mark=None)
    f.legend([("correct", AQUA, "box"), ("incomplete", YELLOW, "box"), ("incorrect, published", RED, "box")], 760 + 8, yend + 22, 11)
    yend += 24
    ny = yend + 16
    for note in (f"{N9['identical_classification_cases']} of 20 consultations have the same outcome class at all three levels; the one that differs is G04 (incomplete at C=4 only).", "D02 is an incorrect publication at every level (same operator defect)."):
        f.notes = list(getattr(f, "notes", [])) + [note]          # caption, not image
    yend = ny
    foot = ["Source: sealed E-P3-C attempt 2 (scorecard.json, ep3c_results.json, ledger.jsonl) and the sequential supported A0 runs of E-P1 attempt 2 as the C = 1 baseline (run about an hour earlier, interleaved with A1: the baseline is descriptive, not a randomized control).",
            f"Throughput and speedups are recomputed from unrounded elapsed times and correct counts: C=1 {L['C1']['correct']} correct in {L['C1']['wall_s']:.2f} s; C=4 {L['C4']['correct']} in {L['C4']['wall_s']:.2f} s; C=8 {L['C8']['correct']} in {L['C8']['wall_s']:.2f} s. Wall-time ratios are {L['C4']['wall_speedup_vs_C1']:.2f}x and {L['C8']['wall_speedup_vs_C1']:.2f}x; C=4 completed one fewer correct dataset.",
            "Tested range: C = 1, 4, 8 only; closed waves (C=8: 8, 8, 4 consultations, so the last wave under-fills the server); nothing is extrapolated beyond C = 8. Not comparable with the scripted application throughput of Figure 5."]
    for a_ in axes: a_.render()
    finish_custom(f, "fig9_ep3c_workflow_scaling", foot, max(yend + 40, max(a_.y + a_.h for a_ in axes) + 70))


# ============================================================================== Fig 0: D1 architecture (design diagram; no measurement)
def fig0():
    """Component-level architecture of the governed consultation path (design diagram; no measurement). Title, badge and notes go to the caption."""
    from diagram import Diagram
    W = 1240
    f = Figure(W, 900, "D1. Architecture of the governed consultation path (frozen V1.2.1)",
               ["The model proposes typed plans; code compiles the SQL from the confirmed plan, binds the user's approval to that exact statement, runs it read-only, and publishes only what its checks accept. Solid arrows are the delivery path; dashed arrows are information flows."], ("DESIGN DIAGRAM: NO MEASUREMENT", "#4a4a4a"))
    D = Diagram(f, "fig0")
    CW, GAP, X0 = 270, 34, 44
    col = [X0 + i * (CW + GAP) for i in range(4)]
    cx = [c + CW / 2 for c in col]
    R1 = [("Analyst", ["describes a modeling objective, iterates and decides", "confirms or edits the plan; approves the exact SQL"], "human"),
          ("Consultation", ["one model call returns one typed action: profile, recommend, plan, revise or question", "output constrained to a JSON schema over the readable catalogue"], "model"),
          ("Versioned workspace", ["requirement ledger in the user's words; plan versions", "a changed requirement withdraws what was built on it", "confirmation blocked while a required item is unmet"], "code")]
    EP = ("Model endpoint", ["Qwen3.8-27B-INT4 behind an OpenAI-compatible server (vLLM)", "proposes plans and judgements; writes no SQL on this path"])
    R2 = [("Governed SQL engine", ["reviewed operators compile SQL from the confirmed plan", "static checks, function allowlist, readable relations only", "no quotient of two columns"], "code"),
          ("Approval gate", ["bound to a digest of the exact SQL, schema, principal and session", "consumed by its first execution; a changed plan needs a new approval"], "human"),
          ("Read-only execution", ["read-only role and transaction, statement timeout, row limit", "every read recorded in the audit log"], "code"),
          ("Verification, then publish or withhold", ["recomputes measures from the confirmed plan fields", "a failed check withholds the whole result"], "code")]
    R3 = [("Catalogue discovery", ["authorized relations only; bounded reads when a session starts"]),
          ("Audit log", ["one record per statement; reads reconciled to admitted statements"]),
          ("Export", ["dataset.csv, query.sql, specification.json"])]
    top = 64
    h1 = max([D.box_height(CW, t_, b_)[0] for t_, b_, _ in R1] + [D.box_height(CW, *EP)[0]])
    for i, (t_, b_, k_) in enumerate(R1):
        D.box(col[i], top, CW, t_, b_, k_, h=h1)
    D.box(col[3], top, CW, EP[0], EP[1], "support", dashed=True, h=h1)
    m1 = top + 30
    D.arrow([(col[0] + CW, m1), (col[1], m1)]); D.arrow([(col[1] + CW, m1), (col[2], m1)])
    D.arrow([(cx[3], top), (cx[3], top - 24), (cx[1], top - 24), (cx[1], top)], dashed=True, both=True)
    D.label((cx[1] + cx[3]) / 2, top - 31, "typed proposals")
    r2 = top + h1 + 72
    h2 = max(D.box_height(CW, t_, b_)[0] for t_, b_, _ in R2)
    for i, (t_, b_, k_) in enumerate(R2):
        D.box(col[i], r2, CW, t_, b_, k_, h=h2)
    m2 = r2 + 30
    for i in range(3):
        D.arrow([(col[i] + CW, m2), (col[i + 1], m2)])
    mid = top + h1 + 36
    D.arrow([(cx[2], top + h1), (cx[2], mid), (cx[0], mid), (cx[0], r2)])
    D.label((cx[0] + cx[2]) / 2, mid - 7, "confirmed plan and the user's words", weight="600", color="#1a1a1a")
    r3 = r2 + h2 + 56
    h3 = max(D.box_height(CW, t_, b_)[0] for t_, b_ in R3)
    D.box(col[0], r3, CW, R3[0][0], R3[0][1], "support", dashed=True, h=h3)
    D.box(col[2], r3, CW, R3[1][0], R3[1][1], "support", dashed=True, h=h3)
    D.box(col[3], r3, CW, R3[2][0], R3[2][1], "code", h=h3)
    D.arrow([(cx[0], r3), (cx[0], r2 + h2)], dashed=True)
    D.arrow([(cx[2], r2 + h2), (cx[2], r3)], dashed=True)
    D.arrow([(cx[3], r2 + h2), (cx[3], r3)])
    D.legend(44, r3 + h3 + 40)
    f.h = r3 + h3 + 60
    f.footer_lines(["Source: nl2sql/m22 (frozen V1.2.1, commit fdd33505765e), docs/CONSULTANT.md, docs/authorization/BOUNDARY.md; plan schema and reviewed-operator table (nl2sql/m22/consultant.py, verify.py). The diagram states design intent as implemented; the measured behaviour of each part is in the evaluation report.",
                    "The operator limit shown (no per-row quotient) is read from the plan schema and the reviewed-operator table and explains the defect analysed in Article 4."], 0)
    save(f, OUT / "fig0_architecture.svg", OUT / "fig0_architecture.points.json")
    print("wrote fig0_architecture", len(f.points), "boxes")


# ============================================================================== Fig 0b: simplified architecture overview for the README (design diagram; no measurement)
def fig0b():
    """README overview: model-assisted interpretation above, deterministic execution below, joined only by the confirmed contract. Every component is a component of the frozen runtime;
    the evidence list of each box (file, pattern) is checked by tools/verify_figures.py against the runtime source. Title, badge and notes go to the caption."""
    from diagram import Diagram
    W, H = 1240, 900
    f = Figure(W, H, "QueryAlchemist system architecture", ["A model proposes; reviewed code compiles, runs and checks; the analyst decides."], ("DESIGN DIAGRAM: NO MEASUREMENT", "#4a4a4a"))
    D = Diagram(f, "fig0b")
    CW, GAP, X0 = 206, 30, 44
    col = [X0 + i * (CW + GAP) for i in range(5)]
    cx = [c + CW / 2 for c in col]
    ev = {"Data scientist": [("app/consultant_app.py", r"Approve and run")],
          "Conversational consultation": [("nl2sql/consultant/service.py", r"class Consultation"), ("nl2sql/consultant/consultant.py", r"def system_prompt")],
          "Versioned intent contract": [("nl2sql/consultant/workspace.py", r"class Workspace"), ("nl2sql/consultant/requirements.py", r"def find_quote")],
          "Plan version": [("nl2sql/consultant/workspace.py", r"self\.version \+= 1"), ("nl2sql/consultant/workspace.py", r"self\.history\.append")],
          "Confirmed intent": [("nl2sql/consultant/service.py", r'gov\["intent_version"\] \+= 1'), ("nl2sql/consultant/service.py", r"a model turn can propose, never confirm"),
                               ("nl2sql/consultant/service.py", r"written for an earlier intent version")],
          "Authorized catalog discovery": [("nl2sql/consultant/discovery.py", r"class Discovery")],
          "Model endpoint": [("nl2sql/qa/engine.py", r"openai\.OpenAI\(base_url")],
          "Governed SQL compilation": [("nl2sql/consultant/compile.py", r"def compile_plan")],
          "Human approval": [("nl2sql/qa/session.py", r"def approval_digest"), ("nl2sql/qa/session.py", r"def approve")],
          "Read-only execution": [("nl2sql/qa/db.py", r"default_transaction_read_only = on"), ("nl2sql/qa/engine.py", r"read_only = True")],
          "Dataset verification": [("nl2sql/consultant/dataset.py", r"def validate"), ("nl2sql/consultant/verify.py", r"def features")],
          "Dataset delivery": [("nl2sql/consultant/service.py", r"specification\.json")],
          "Audit records": [("nl2sql/qa/session.py", r"def audit")],
          "Revision loop": [("nl2sql/consultant/workspace.py", r"def set_plan"), ("nl2sql/consultant/service.py", r"def _record_revisions")]}

    # ---- band 1: interpretation
    b1 = 24
    r1 = b1 + 64
    chips = [("Plan version", "new on every plan change", "code"), ("Confirmed intent", "changes only when the analyst confirms", "human")]
    chip_total = sum(D.chip_height(CW - 20, b) + 8 for _, b, _ in chips)
    h_contract = D.box_height(CW, "Versioned intent contract", (), extra=chip_total + 4)[0]
    h_top = max(D.box_height(CW, "Conversational consultation", ["one typed action per model call"])[0],
                D.box_height(CW, "Data scientist", ["sets the objective; revises and confirms"])[0])
    ep_y = r1 + h_top + 44
    h_ep = D.box_height(CW, "Model endpoint", ["proposes plans and judgements"])[0]
    b1_bot = max(r1 + h_contract, ep_y + h_ep) + 24
    D.band(24, b1, W - 48, b1_bot - b1, "INTERPRETATION")
    D.box(col[0], r1, CW, "Data scientist", ["sets the objective; revises and confirms"], "human", h=h_top, evidence=ev["Data scientist"])
    D.box(col[1], r1, CW, "Conversational consultation", ["one typed action per model call"], "model", h=h_top, evidence=ev["Conversational consultation"])
    _, ty = D.box(col[2], r1, CW, "Versioned intent contract", (), "code", h=h_contract, evidence=ev["Versioned intent contract"], extra=chip_total + 4)
    cy = ty + 2
    for name, body, kind in chips:
        cy += D.chip(col[2] + 10, cy, CW - 20, name, body, kind, evidence=ev[name]) + 8
    h_cat, _ = D.box(col[3], r1, CW, "Authorized catalog discovery", ["authorized relations only"], "support", dashed=True, evidence=ev["Authorized catalog discovery"])
    D.box(col[1], ep_y, CW, "Model endpoint", ["proposes plans and judgements"], "support", dashed=True, h=h_ep, evidence=ev["Model endpoint"])
    m1 = r1 + 30
    D.arrow([(col[0] + CW, m1), (col[1], m1)])
    D.arrow([(col[1] + CW, m1), (col[2], m1)])
    D.arrow([(col[3], m1), (col[2] + CW, m1)], dashed=True)
    D.arrow([(cx[1], ep_y), (cx[1], r1 + h_top)], dashed=True, both=True)
    loop_y = r1 - 22
    D.arrow([(cx[2], r1), (cx[2], loop_y), (cx[0], loop_y), (cx[0], r1)])
    D.label((cx[0] + cx[2]) / 2, loop_y - 7, "review, revise, confirm")
    f.points.append({"panel": "fig0b", "box": "Revision loop", "evidence": ev["Revision loop"]})

    # ---- band 2: execution
    b2 = b1_bot + 56
    r2 = b2 + 40
    row2 = [("Governed SQL compilation", "reviewed operators write the SQL", "code"), ("Human approval", "bound to the exact SQL; single use", "human"),
            ("Read-only execution", "read-only role, timeout, row limit", "code"), ("Dataset verification", "checked against the contract", "code"),
            ("Dataset delivery", "dataset.csv, query.sql, specification.json", "code")]
    h2 = max(D.box_height(CW, t_, [b_])[0] for t_, b_, _ in row2)
    au_y = r2 + h2 + 40
    h_au = D.box_height(2 * CW + GAP, "Audit records", ["one record per statement"])[0]
    b2_bot = au_y + h_au + 24
    D.band(24, b2, W - 48, b2_bot - b2, "EXECUTION")
    for i, (t_, b_, k_) in enumerate(row2):
        D.box(col[i], r2, CW, t_, [b_], k_, h=h2, evidence=ev[t_])
    D.box(col[1], au_y, 2 * CW + GAP, "Audit records", ["one record per statement"], "support", dashed=True, h=h_au, evidence=ev["Audit records"])
    m2 = r2 + 30
    for i in range(4):
        D.arrow([(col[i] + CW, m2), (col[i + 1], m2)])
    D.arrow([(cx[1], r2 + h2), (cx[1], au_y)], dashed=True)
    D.arrow([(cx[2], r2 + h2), (cx[2], au_y)], dashed=True)
    mid = (b1_bot + b2) / 2
    D.arrow([(cx[2], r1 + h_contract), (cx[2], mid), (cx[0], mid), (cx[0], r2)])
    D.label((cx[0] + cx[2]) / 2, mid - 7, "confirmed contract", weight="600", color="#1a1a1a")
    D.legend(44, b2_bot + 34)
    f.h = b2_bot + 56
    f.footer_lines(["Design intent as implemented in the frozen V1.2.1 runtime (commit fdd33505765e); the diagram reports no measurement. Verification checks a dataset against the confirmed contract; it does not show that the contract matches what the analyst meant.",
                    "A model turn can propose a revision of the analyst's stated requirement but never confirm it. The model also writes explanatory guidance after publication; that call is outside the data path. Detail: figures/fig0_architecture."], 0)
    save(f, OUT / "fig0b_architecture_overview.svg", OUT / "fig0b_architecture_overview.points.json")
    print("wrote fig0b_architecture_overview", len(f.points), "components")


def ax_x(ax, v):
    return ax.px(v)


if __name__ == "__main__":
    which = sys.argv[1:] or ["fig0", "fig0b", "fig1", "fig2", "fig3", "fig4", "fig5", "fig6", "fig7", "fig8", "fig9"]
    for w in which:
        globals()[w]()
