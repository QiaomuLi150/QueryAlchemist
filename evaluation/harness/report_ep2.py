"""E-P2 report: tables (markdown) and SVG figures from the raw per-run JSONL. Medians with min-max over repetitions 1..5 (repetition 0 is the first execution of each cell and is reported
separately as the warm-up / cold-start reading). Nothing is averaged across incomparable workloads: every row is one (tier, family, delivered size, arm) cell.
Usage: report_ep2.py EVIDENCE_DIR OUT_DIR"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import svg  # noqa: E402

EV, OUT = Path(sys.argv[1]), Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
TIERS = ["10k", "100k", "1m", "10m"]
FAM = {"F": "filter + projection", "J": "multi-table features", "T": "temporal features", "G": "grouped aggregation"}


def load():
    rs = []
    for t in TIERS:
        f = EV / f"runs_{t}.jsonl"
        if f.exists():
            rs += [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
    return rs


def med(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def stat(xs):
    xs = [x for x in xs if x is not None]
    return (med(xs), min(xs), max(xs)) if xs else (None, None, None)


def fmt(v, d=3):
    return "-" if v is None else (f"{v:.{d}f}" if isinstance(v, float) else str(v))


def cell_rows(rs):
    cells = {}
    for r in rs:
        cells.setdefault((r["tier"], r["cell"], r["arm"]), []).append(r)
    return cells


def main():
    rs = load()
    cells = cell_rows(rs)
    src = {r["tier"]: r["source_rows"] for r in rs if r.get("source_rows")}
    md = ["# E-P2 data-plane scalability: raw-derived tables", "", "Deterministic preapproved plans, scripted model, synthetic data, frozen V1.2.1. NOT workflow throughput. Medians over repetitions 1-5 with min-max; repetition 0 reported separately.", ""]
    md += ["## Runs and correctness", "", "| tier | source rows | runs | digest equals independent oracle | columns ok | rows ok | non-published governed runs |", "|---|---|---|---|---|---|---|"]
    for t in TIERS:
        x = [r for r in rs if r["tier"] == t]
        if x:
            md.append(f"| {t} | {src.get(t):,} | {len(x)} | {sum(1 for r in x if r.get('digest_ok'))}/{len(x)} | {sum(1 for r in x if r.get('columns_ok'))}/{len(x)} | {sum(1 for r in x if r.get('rows_ok'))}/{len(x)} | "
                      f"{sum(1 for r in x if r['arm'].startswith('G') and r.get('action') != 'published')} |")
    md += ["", "## Per-cell latency (seconds): direct PostgreSQL (D) versus governed default threads (G) and governed with numeric threads pinned to 1 (G1)", "",
           "| tier | family | delivered rows | D execute+fetch | D csv write | D total | G generate | G approve | G export | G total | G/D | G1 total | G rep0 total |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    keys = sorted({(t, c) for (t, c, a) in cells}, key=lambda k: (TIERS.index(k[0]), k[1].split(":")[0], k[1]))
    table = {}
    for t, c in keys:
        def pick(arm, f, reps=range(1, 6)):
            return stat([r.get(f) for r in cells.get((t, c, arm), []) if r["rep"] in reps and r.get("action") in ("direct", "published")])
        d_tot, g_tot = pick("D", "total_s"), pick("G", "total_s")
        g1 = pick("G1", "total_s")
        g0 = stat([r.get("total_s") for r in cells.get((t, c, "G"), []) if r["rep"] == 0])
        rows = med([r.get("delivered_rows") for r in cells.get((t, c, "G"), [])])
        table[(t, c)] = {"D": d_tot, "G": g_tot, "G1": g1, "rows": rows}
        ratio = (g_tot[0] / d_tot[0]) if g_tot[0] and d_tot[0] else None
        md.append(f"| {t} | {c.split(':')[0]} | {fmt(rows, 0) if rows is not None else '-'} | {fmt(pick('D', 'execute_fetch_s')[0], 3)} | {fmt(pick('D', 'export_s')[0], 3)} | {fmt(d_tot[0], 3)} ({fmt(d_tot[1], 3)}-{fmt(d_tot[2], 3)}) | "
                  f"{fmt(pick('G', 'generate_s')[0], 3)} | {fmt(pick('G', 'approve_s')[0], 3)} | {fmt(pick('G', 'export_s')[0], 3)} | {fmt(g_tot[0], 3)} ({fmt(g_tot[1], 3)}-{fmt(g_tot[2], 3)}) | {fmt(ratio, 1)}x | {fmt(g1[0], 3)} | {fmt(g0[0], 3)} |")
    md += ["", "## Resources per cell (medians): CPU-seconds of the application process and of the PostgreSQL process tree (including exited workers), peak memory, delivered size", "",
           "| tier | cell | arm | app CPU s | PG CPU s | app RSS peak MB | PG PSS peak MB | export bytes | workspace bytes | buffers hit | tuples returned |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for t, c in keys:
        for arm in ("D", "G", "G1"):
            x = [r for r in cells.get((t, c, arm), []) if r["rep"] >= 1 and r.get("action") in ("direct", "published")]
            if x:
                md.append(f"| {t} | {c} | {arm} | {fmt(med([r['app_cpu_s'] for r in x]), 2)} | {fmt(med([r['pg_cpu_s'] for r in x]), 2)} | {fmt(med([r['app_rss_peak_mb'] for r in x]), 0)} | {fmt(med([r['pg_pss_peak_mb'] for r in x]), 0)} | "
                          f"{fmt(med([r['export_bytes'] for r in x]), 0)} | {fmt(med([r['workspace_bytes'] for r in x]), 0)} | {fmt(med([r['pg_delta']['blks_hit'] for r in x]), 0)} | {fmt(med([r['pg_delta']['tup_returned'] for r in x]), 0)} |")
    md += ["", "## Governed stage breakdown (median seconds over repetitions 1-5; stage timers of the application)", "", "| tier | cell | execute | validate | of which lineage | of which timing counterfactual | profile | guidance | save | statements (rep 1) | source reads (rep 1) |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for t, c in keys:
        x = [r for r in cells.get((t, c, "G"), []) if r["rep"] >= 1 and r.get("action") == "published"]
        if x:
            g = lambda k: med([r["stage_timings_s"].get(k) for r in x])  # noqa: E731
            m1 = next((r.get("pg_statements") for r in x if r["rep"] == 1 and r.get("pg_statements")), None) or {}
            md.append(f"| {t} | {c} | {fmt(g('execute'))} | {fmt(g('validate'))} | {fmt(g('validate.lineage'))} | {fmt(g('validate.timing_counterfactual'))} | {fmt(g('profile'))} | {fmt(g('guidance'))} | {fmt(g('save'))} | {m1.get('total', '-')} | {m1.get('source_reads', '-')} |")
    (OUT / "EP2_TABLES.md").write_text("\n".join(md) + "\n")
    # ---------------- figures
    def series(arm, fam, size_pref):
        pts = []
        for t in TIERS:
            for sz in size_pref:
                k = (t, f"{fam}:{sz}")
                if k in table and table[k][arm][0]:
                    pts.append((src[t], table[k][arm][0], table[k][arm][1], table[k][arm][2]))
                    break
        return pts
    for name, prefs, title in (("fig1_latency_vs_source_rows_1000_delivered", ["1000", "all"], "Total data-path latency vs source rows (about 1,000 delivered rows; smallest tier: all rows)"),
                               ("fig1b_latency_vs_source_rows_10000_delivered", ["10000", "all"], "Total data-path latency vs source rows (about 10,000 delivered rows where feasible)")):
        s = {}
        for fam in "FJT":
            for arm, lab in (("G", "governed"), ("D", "direct")):
                p = series(arm, fam, prefs)
                if len(p) >= 2:
                    s[f"{fam} {lab}"] = p
        if s:
            (OUT / f"{name}.svg").write_text(svg.line_chart(s, title, "source rows (log)", "seconds (log)", logx=True, logy=True))
    big = [t for t in TIERS if any((t, f"F:{s}") in table for s in ("100000",))]
    for tier in ("10m", "1m"):
        for fam in "FJT":
            pts = {}
            for arm, lab in (("G", "governed"), ("D", "direct")):
                p = [(table[(tier, f"{fam}:{sz}")]["rows"], table[(tier, f"{fam}:{sz}")][arm][0], table[(tier, f"{fam}:{sz}")][arm][1], table[(tier, f"{fam}:{sz}")][arm][2])
                     for sz in ("1000", "10000", "100000", "all") if (tier, f"{fam}:{sz}") in table and table[(tier, f"{fam}:{sz}")][arm][0] and table[(tier, f"{fam}:{sz}")]["rows"]]
                p = sorted(set(p))
                if len(p) >= 2:
                    pts[lab] = p
            if pts:
                (OUT / f"fig2_latency_vs_delivered_rows_{tier}_{fam}.svg").write_text(svg.line_chart(pts, f"{FAM[fam].capitalize()}: latency vs delivered rows at {src.get(tier, 0):,} source rows", "delivered rows (log)", "seconds (log)", logx=True, logy=True))
    # stage bars at the largest tier for J with the largest delivered size
    for tier in ("10m", "1m"):
        groups = {}
        for c in (f"{f}:{sz}" for f in "FJT" for sz in ("10000", "all")):
            x = [r for r in cells.get((tier, c, "G"), []) if r["rep"] >= 1 and r.get("action") == "published"]
            if x:
                g = lambda k: med([r["stage_timings_s"].get(k) or 0 for r in x])  # noqa: E731
                groups[c] = {"execute": g("execute"), "validate": g("validate"), "profile": g("profile"), "guidance": g("guidance"), "export": med([r["export_s"] for r in x]), "generate": med([r["generate_s"] for r in x])}
        if groups:
            (OUT / f"fig3_governed_stages_{tier}.svg").write_text(svg.bar_chart(groups, f"Governed stages (median s) at {src.get(tier, 0):,} source rows", "seconds"))
            break
    for fam in "FJT":
        s = {}
        for arm, lab in (("G", "governed default threads"), ("G1", "governed 1 numeric thread"), ("D", "direct")):
            p = []
            for t in ("1m", "10m"):
                for sz in ("all", "10000", "1000"):
                    k = (t, f"{fam}:{sz}")
                    x = [r for r in cells.get((t, k[1], arm), []) if r["rep"] >= 1 and r.get("action") in ("direct", "published")]
                    if x:
                        p.append((src[t], med([r["app_cpu_s"] + r["pg_cpu_s"] for r in x])))
                        break
            if len(p) >= 2:
                s[lab] = p
        if s:
            (OUT / f"fig4_cpu_seconds_{fam}.svg").write_text(svg.line_chart(s, f"{FAM[fam].capitalize()}: CPU-seconds (application + PostgreSQL) vs source rows, largest delivered size per tier", "source rows (log)", "CPU seconds (log)", logx=True, logy=True))
    print("wrote", len(list(OUT.glob("*.svg"))), "figures and EP2_TABLES.md")


main()
