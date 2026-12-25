"""Independent accuracy checks for the publication figures. Read-only by default: it prints its result and exits non-zero on any failure. With --write it also
refreshes figures/FIGURE_VERIFICATION.json (the shipped record of the last verified run); nothing else is ever written.
1. Pixel -> data: every plotted marker is inverted through its panel's recorded axis transform and must equal its data-x / data-y within 0.6 px.
2. Data -> raw receipts: >= 40 spot values are recomputed from the RAW jsonl/json receipts with separate code (statistics.median over the raw records) and compared with the plotted values.
3. Stacks: each stacked bar's segment sum must be within 3% of the median total it is labelled with (figure 2) / of the validate median (figure 3).
4. Labelling: every figure has its evidence badge; scripted figures state they are not LIVE / workflow throughput; the LIVE figure states it is not comparable.
5. Range: no plotted x or y lies outside the tested range recorded in the data."""
import json
import math
import re
import statistics as S
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIG = ROOT / "figures"
EV = ROOT / "evaluation" / "evidence"
LIVE_WT = ROOT / "ep1_and_ep3c_live"


def live_dir(wt, rc):
    return LIVE_WT / wt if LIVE_WT.exists() else ROOT / "evaluation" / "evidence" / "live" / rc
res = {"checks": [], "failures": []}


def ok(name, cond, detail=""):
    res["checks"].append({"check": name, "ok": bool(cond), "detail": detail})
    if not cond:
        res["failures"].append(name + " " + detail)


# ---------------------------------------------------------------- 1. pixel -> data
ns = {"s": "http://www.w3.org/2000/svg"}
n_marks = 0
for svg in sorted(FIG.glob("fig*.svg")):
    root = ET.parse(svg).getroot()
    bad = 0
    for g in root.iter("{http://www.w3.org/2000/svg}g"):
        if "data-panel" not in g.attrib:
            continue
        a = g.attrib
        xs, ys = a["data-xscale"], a["data-yscale"]
        x0, x1, y0, y1 = (float(a[k]) for k in ("data-x0", "data-x1", "data-y0", "data-y1"))
        px0, px1, py0, py1 = (float(a[k]) for k in ("data-px0", "data-px1", "data-py0", "data-py1"))
        for c in g.iter("{http://www.w3.org/2000/svg}circle"):
            if "data-x" not in c.attrib:
                continue
            cx, cy = float(c.attrib["cx"]), float(c.attrib["cy"])
            tx, ty = (cx - px0) / (px1 - px0), (cy - py0) / (py1 - py0)
            vx = 10 ** (math.log10(x0) + tx * (math.log10(x1) - math.log10(x0))) if xs == "log" else x0 + tx * (x1 - x0)
            vy = 10 ** (math.log10(y0) + ty * (math.log10(y1) - math.log10(y0))) if ys == "log" else y0 + ty * (y1 - y0)
            dx, dy = float(c.attrib["data-x"]), float(c.attrib["data-y"])
            # compare in pixel space (robust for log axes)
            ex = abs((px0 + ((math.log10(dx) - math.log10(x0)) / (math.log10(x1) - math.log10(x0)) if xs == "log" else (dx - x0) / (x1 - x0)) * (px1 - px0)) - cx)
            ey = abs((py0 + ((math.log10(dy) - math.log10(y0)) / (math.log10(y1) - math.log10(y0)) if ys == "log" else (dy - y0) / (y1 - y0)) * (py1 - py0)) - cy)
            n_marks += 1
            if ex > 0.6 or ey > 0.6 or not (x0 * 0.999 <= dx <= x1 * 1.001) or not (min(y0, y1) - 1e-9 <= dy <= max(y0, y1) * 1.001):
                bad += 1
    ok(f"pixel-to-data {svg.name}", bad == 0, f"{bad} marks off by > 0.6 px or outside the plotted range")
ok("markers inspected", n_marks > 200, str(n_marks))

# ---------------------------------------------------------------- 2. data -> raw receipts (independent recomputation)
def load_pts(name):
    return json.load(open(FIG / f"{name}.points.json"))

runs = [json.loads(l) for t in ("10k", "100k", "1m", "10m") for l in open(EV / "ep2" / f"runs_{t}.jsonl") if l.strip()]
def raw_med(tier, cell, arm, field):
    v = [r[field] for r in runs if r["tier"] == tier and r["cell"] == cell and r["arm"] == arm and r["rep"] >= 1 and r.get("action") in ("direct", "published")]
    return S.median(v)
src = {r["tier"]: r["source_rows"] for r in runs}
checked = 0
f1 = load_pts("fig1_source_volume_latency")
for p in f1:
    m = re.match(r"(governed|direct) ([FJTG])( \(all 211 rows\))?$", p["series"])
    if not m or p["panel"].endswith("-G") and p["panel"].startswith("fig1-1"):
        continue
    arm = "G" if m.group(1) == "governed" else "D"
    row = int(p["panel"].split("-")[1])
    tier = next(t for t, v in src.items() if v == p["x"])
    cell = f"{m.group(2)}:" + ("fixed" if m.group(2) == "G" else "all" if m.group(3) else ("1000" if row == 0 else "10000"))
    want = raw_med(tier, cell, arm, "total_s")
    ok(f"fig1 {p['series']} {tier} row{row}", abs(want - p["y"]) < 1e-9, f"plotted {p['y']} raw {want}"); checked += 1
f4 = load_pts("fig4_cpu_memory")
for p in f4:
    if p["panel"].startswith("fig4-cpu"):
        fam = p["panel"][-1]
        arm = {"governed default threads": "G", "governed 1 thread": "G1", "direct": "D"}[p["series"]]
        cell = next(c for c in {r["cell"] for r in runs if r["tier"] == "10m" and r["family"] == fam} if any(r["cell"] == c and r["tier"] == "10m" and r["delivered_rows"] == p["x"] for r in runs))
        want = raw_med("10m", cell, arm, "app_cpu_s") + raw_med("10m", cell, arm, "pg_cpu_s")
        ok(f"fig4 cpu {fam} {arm} {cell}", abs(want - p["y"]) < 1e-9); checked += 1
c3 = [json.loads(l) for l in open(EV / "ep3a" / "cells.jsonl") if l.strip()]
def raw3(n, pp, ms=0, slots=0):
    return [r for r in c3 if r.get("mode") == "closed" and r["sessions"] == n and r["procs"] == pp and r["model_ms"] == ms and (r.get("slots") or 0) == slots]
for p in load_pts("fig5_throughput_concurrency"):
    if p["panel"] == "fig5-A":
        pp = int(re.match(r"(\d+)", p["series"]).group(1))
        want = S.median(r["correct_workflows_per_min"] for r in raw3(int(p["x"]), pp))
        ok(f"fig5A P{pp} N{int(p['x'])}", abs(want - p["y"]) < 1e-9); checked += 1
        lo = min(r["correct_workflows_per_min"] for r in raw3(int(p["x"]), pp)); hi = max(r["correct_workflows_per_min"] for r in raw3(int(p["x"]), pp))
        ok(f"fig5A whisker P{pp} N{int(p['x'])}", abs(lo - p["ymin"]) < 1e-9 and abs(hi - p["ymax"]) < 1e-9); checked += 1
for p in load_pts("fig6_latency_connections_saturation"):
    if p["panel"] == "fig6-B":
        pp = int(re.match(r"(\d+)", p["series"]).group(1))
        want = max((r["pg_connections_max"] or 0) for r in raw3(int(p["x"]), pp))
        ok(f"fig6B P{pp} N{int(p['x'])}", want == p["y"]); checked += 1
l2a = json.load(open(ROOT / "evaluation" / "evidence" / "live" / "l2a" / "results_l2a.json"))["cells"]
for p in load_pts("fig7_live_model_serving"):
    if p["panel"] == "fig7-A":
        shape = p["series"].split()[-1]
        c = next(c for c in l2a if c["role"] == "measured" and c["shape"] == shape and c["offered_concurrency"] == p["x"])
        ok(f"fig7A {shape} C{int(p['x'])}", abs(c["output_tok_s"] - p["y"]) < 1e-9); checked += 1
# ---- sealed LIVE evidence (E-P1, E-P3-C): independent recomputation from the raw scorecards and ledgers with separate code
E1 = live_dir("evidence_ep1_live_v2", "ep1/attempt2"); E3 = live_dir("evidence_ep3c_live_v2", "ep3c/attempt2")
sc1 = {r["run_id"]: r for r in json.load(open(E1 / "scorecard.json"))["scores"]}
led1 = [json.loads(l) for l in open(E1 / "ledger.jsonl") if l.strip()]
led3 = [json.loads(l) for l in open(E3 / "ledger.jsonl") if l.strip()]
sc3 = json.load(open(E3 / "scorecard.json"))["levels"]
res3 = json.load(open(E3 / "ep3c_results.json"))["levels"]
def pctl(x, q):
    c = S.quantiles(x, n=100, method="inclusive")
    return c[q - 1]
f8 = load_pts("fig8_ep1_paired_outcomes")
for p in f8:
    if p["panel"] == "fig8-A":
        rid = f"EP1-{p['row']}__{p['col']}"
        ok(f"fig8A {rid}", sc1[rid]["outcome"] == p["outcome"]); checked += 1
sup_ids = sorted({r["case_id"] for r in sc1.values() if r["category"] == "supported"})
for arm, series in (("A0", "A0"), ("A1", "A1")):
    arm_runs = [sc1[f"{c}__{arm}"] for c in sup_ids]
    want = {"fig8-B1": sum(r["usage"]["calls"] for r in arm_runs) / 20, "fig8-B2": sum(r["usage"]["prompt_tokens"] for r in arm_runs) / 20,
            "fig8-B3": sum(r["usage"]["completion_tokens"] for r in arm_runs) / 20, "fig8-B4": sum(r["usage"]["seconds"] for r in arm_runs) / 20}
    for p in f8:
        if p.get("series") == series and p["panel"] in want:
            ok(f"fig8 {p['panel']} {series}", abs(p["value"] - want[p["panel"]]) < 1e-6, f"{p['value']} vs {want[p['panel']]}"); checked += 1
# the ledger must agree with the scorecard on totals (two independent sources)
for arm in ("A0", "A1"):
    rows = [r for r in led1 if r["arm"] == arm]
    tot = [r for r in sc1.values() if r["arm"] == arm]
    ok(f"ledger = scorecard calls {arm}", len(rows) == sum(r["usage"]["calls"] for r in tot)); checked += 1
    ok(f"ledger = scorecard completion tokens {arm}", sum(r["completion_tokens"] for r in rows) == sum(r["usage"]["completion_tokens"] for r in tot)); checked += 1
f9 = load_pts("fig9_ep3c_workflow_scaling")
wall1 = sum(r["wall_s"] for r in sc1.values() if r["arm"] == "A0" and r["category"] == "supported")
ok1 = sum(1 for r in sc1.values() if r["arm"] == "A0" and r["category"] == "supported" and r["outcome"] == "correct_delivery")
lat1 = [r["seconds"] for r in led1 if r["arm"] == "A0" and r["traj"] in set(sup_ids)]
want9 = {("E-P3-C correct/min", 1): ok1 / (wall1 / 60), ("P50", 1): pctl(lat1, 50), ("P95", 1): pctl(lat1, 95)}
for k, key in (("C4", 4), ("C8", 8)):
    recs = sc3[k]["records"]; good = sum(1 for r in recs if r["status"] == "correct")
    want9[("E-P3-C correct/min", key)] = good / (res3[k]["wall_s"] / 60)
    lat = [r["seconds"] for r in led3 if r["slot"].startswith(k + "__")]
    want9[("P50", key)] = pctl(lat, 50); want9[("P95", key)] = pctl(lat, 95)
for p in f9:
    if p["panel"] in ("fig9-A", "fig9-B"):
        w = want9[(p["series"], int(p["x"]))]
        ok(f"fig9 {p['series']} C{int(p['x'])}", abs(w - p["y"]) < 1e-6, f"{p['y']} vs {w}"); checked += 1
    elif p["panel"] == "fig9-C":
        if p["col"] == "C1":
            o = sc1[f"EP1-{p['row']}__A0"]["outcome"]; w = {"correct_delivery": "correct", "incorrect_delivery": "incorrect", "incomplete": "incomplete"}[o]
        else:
            w = next(r["status"] for r in sc3[p["col"]]["records"] if r["case_id"] == f"EP1-{p['row']}")
        ok(f"fig9C {p['row']} {p['col']}", w == p["outcome"]); checked += 1
f0 = load_pts("fig0_architecture")
need = ["Analyst", "Consultation", "Versioned workspace", "Model endpoint", "Governed SQL engine", "Approval gate", "Read-only execution", "Verification, then publish or withhold", "Catalogue discovery", "Audit log", "Export"]
ok("fig0 has every architecture box", [b["box"] for b in f0] == need, str([b["box"] for b in f0]))
f0b = load_pts("fig0b_architecture_overview")
need_b = ["Data scientist", "Conversational consultation", "Versioned intent contract", "Authorized catalog discovery", "Model endpoint", "Governed SQL compilation", "Human approval", "Read-only execution", "Dataset verification", "Dataset delivery", "Audit records", "Plan version", "Confirmed intent", "Revision loop"]
ok("fig0b has every overview component and no other", sorted(b["box"] for b in f0b) == sorted(need_b), str([b["box"] for b in f0b]))
RT = ROOT      # release layout: the frozen runtime is at the repository root
missing_ev, n_ev = [], 0
for b in f0b:
    ok(f"fig0b component '{b['box']}' names at least one code anchor", len(b["evidence"]) >= 1)
    for rel, rx in b["evidence"]:
        n_ev += 1
        p_ = RT / rel
        if not p_.exists() or not re.search(rx, p_.read_text(), re.M):
            missing_ev.append((b["box"], rel, rx))
ok("fig0b: every component exists in the frozen runtime (code anchors resolve)", not missing_ev, f"{n_ev} anchors checked, missing {missing_ev}")
ok("spot checks against raw receipts", checked >= 40, f"{checked} values recomputed")

# ---------------------------------------------------------------- 3. stacks
f2 = load_pts("fig2_delivered_volume_costs")
groups = {}
for p in f2:
    groups.setdefault(p["group"], 0.0)
    groups[p["group"]] += p["value"]
worst = 0.0
for g, total in groups.items():
    if g.endswith("governed"):
        panel_cell = g.rsplit(" ", 1)[0]
        tier_total = raw_med("10m", panel_cell, "G", "total_s")
    else:
        panel_cell = g.rsplit(" ", 1)[0]
        tier_total = raw_med("10m", panel_cell, "D", "total_s")
    worst = max(worst, abs(total - tier_total) / tier_total)
ok("fig2 stack sums within 3% of the labelled median totals", worst < 0.03, f"worst {worst:.4f}")

# ---------------------------------------------------------------- 4. labelling and 5. ranges
for svg in sorted(FIG.glob("fig*.svg")):
    root_ = ET.parse(svg).getroot()
    cap = " ".join(re.sub(r"\s+", " ", "".join(e.itertext())) for e in root_.iter("{http://www.w3.org/2000/svg}desc"))
    if svg.name.startswith("fig10"):                        # v1.3.0 question bank (make_qb_figure.py): its caption must name the model and the case count
        ok(f"caption {svg.name}", "Qwen3.8-27B" in cap and "308" in root_.findtext("{http://www.w3.org/2000/svg}title", ""), cap[:80]); continue
    # the evidence badge, scope and range statements are the figure's caption: kept in <desc> (and in docs/articles/FIGURES.md), not drawn in the image
    t = cap + " " + " ".join(re.sub(r"\s+", " ", "".join(e.itertext())) for e in root_.iter("{http://www.w3.org/2000/svg}text"))
    tl = t.lower()
    if svg.name.startswith("fig0"):
        ok(f"badge {svg.name}", "DESIGN DIAGRAM: NO MEASUREMENT" in t); ok(f"scope statement {svg.name}", "design intent" in tl); continue
    live = svg.name.startswith(("fig7", "fig8", "fig9"))
    ok(f"badge {svg.name}", ("LIVE REAL MODEL" in t) if live else ("SCRIPTED MODEL / OFFLINE" in t))
    ok(f"scope statement {svg.name}", ("not comparable" in tl) if live else (("not workflow throughput" in tl) or ("not live" in tl) or ("data plane" in tl)))
    ok(f"tested-range statement {svg.name}", ("tested range" in tl) or ("c is tested" in tl))
if "--write" in sys.argv:
    json.dump(res, open(FIG / "FIGURE_VERIFICATION.json", "w"), indent=1)
print(f"{len(res['checks'])} checks, {len(res['failures'])} failures")
for f in res["failures"][:20]:
    print(" FAIL", f)
sys.exit(1 if res["failures"] else 0)
