"""Draws the two explanatory figures added with the production-readiness document (standard library only; run from the repository root):

    python evaluation/tools/make_editorial_figures.py

    figures/editorial/fig11_quality_coverage_cost.svg   from evaluation/data/question_bank_v130.json (the 308-case counts), via the
                                              rates defined in evaluation/tools/derive_qb_metrics.py
    figures/editorial/fig12_production_architecture.svg  a design diagram: implemented components against proposed infrastructure
                                              (no measurement; every box states its evidence status in words, not only in colour)

They live in figures/editorial/, apart from the measurement figures that evaluation/tools/verify_figures.py inverts pixel by pixel (that check applies to figures/fig*.svg). Neither figure replaces or alters a historical figure. Fig. 11 plots arithmetic on published counts; Fig. 12 plots nothing.
"""
import importlib.util
import json
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("derive_qb_metrics", ROOT / "evaluation" / "tools" / "derive_qb_metrics.py")
dq = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dq)

FONT = 'font-family="Helvetica, Arial, sans-serif"'
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"


def fig11():
    (ROOT / "figures" / "editorial").mkdir(exist_ok=True)
    d = json.load(open(dq.DATA))
    n = d["cases"]
    res = {r["label"]: r for r in (dq.derive(a, n) for a in d["arms"])}
    rows = [  # label, source label, colour, hollow
        ("Consultant (harness-corrected)", "A0 consultant, corrected", "#257de0", False),
        ("Consultant (as first scored)", "A0 consultant, first scored", "#257de0", True),
        ("Direct SQL, schema only", "B direct SQL", "#f47230", False),
        ("Direct SQL + consultant context", "B+ctx direct SQL + context", "#00b894", False),
    ]
    panels = [
        ("Published datasets", "share of the 308 cases", lambda r: r["publication_coverage"], lambda r: f"{r['counts']['published_datasets']}"),
        ("Correct datasets delivered", "share of the 308 cases", lambda r: r["rates"]["correct_delivery"], lambda r: f"{r['counts']['correct_delivery']}"),
        ("Wrong datasets", "share of published datasets", lambda r: r["wrong_share_of_published"], lambda r: f"{r['counts']['wrong_publication']}/{r['counts']['published_datasets']}"),
    ]
    W, H, LEFT, PW, GAP, TOP, BH, RG = 1100, 410, 250, 230, 34, 112, 24, 18
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" {FONT} role="img" aria-label="Publication coverage, correct deliveries and wrong share of published datasets for the consultant and two direct-SQL arms">',
         f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
         f'<text x="20" y="28" font-size="17" font-weight="bold" fill="{INK}">Quality, coverage and what was published: 308 cases, three architectures</text>',
         f'<text x="20" y="48" font-size="12" fill="{MUTED}">v1.3.0 live-model run: one model (Qwen3.8-27B BF16), one run per case, synthetic data, scripted analyst.</text>',
         f'<text x="20" y="66" font-size="12" fill="{MUTED}">Arithmetic on published counts (docs/evidence/DERIVED_METRICS_QB_V130.md). Hollow bar: consultant as first scored (pre-registered).</text>']
    for p, (title, sub, f, lab) in enumerate(panels):
        x0 = LEFT + p * (PW + GAP)
        o.append(f'<text x="{x0}" y="{TOP - 16}" font-size="13" font-weight="bold" fill="{INK}">{escape(title)}</text>')
        o.append(f'<text x="{x0}" y="{TOP - 2}" font-size="11" fill="{MUTED}">{escape(sub)}</text>')
        for t in (0, 25, 50, 75, 100):
            gx = x0 + PW * t / 100
            o.append(f'<line x1="{gx:.1f}" y1="{TOP + 6}" x2="{gx:.1f}" y2="{TOP + len(rows) * (BH + RG) - RG + 8}" stroke="{GRID}" stroke-width="1"/>')
            o.append(f'<text x="{gx:.1f}" y="{TOP + len(rows) * (BH + RG) + 12}" font-size="10" text-anchor="middle" fill="{MUTED}">{t}%</text>')
        for i, (name, key, colour, hollow) in enumerate(rows):
            r = res[key]
            y = TOP + 8 + i * (BH + RG)
            v = f(r)
            w = PW * v
            if p == 0:
                o.append(f'<text x="{LEFT - 12}" y="{y + BH / 2 + 4}" font-size="12" text-anchor="end" fill="{INK}">{escape(name)}</text>')
            if hollow:
                o.append(f'<rect x="{x0 + 1}" y="{y + 1}" width="{max(w - 2, 1):.1f}" height="{BH - 2}" fill="#ffffff" stroke="{colour}" stroke-width="2"/>')
            else:
                o.append(f'<rect x="{x0}" y="{y}" width="{w:.1f}" height="{BH}" fill="{colour}"/>')
            o.append(f'<text x="{x0 + w + 6:.1f}" y="{y + BH / 2 + 4}" font-size="11" fill="{INK}">{100 * v:.1f}% ({lab(r)})</text>')
    a, b, c = res["A0 consultant, corrected"], res["B direct SQL"], res["B+ctx direct SQL + context"]
    o.append(f'<text x="20" y="{H - 44}" font-size="11" fill="{MUTED}">Reading: after correction the consultant published the fewest datasets ({100 * a["publication_coverage"]:.1f}% of cases); {100 * a["wrong_share_of_published"]:.1f}% of what it published was wrong,</text>')
    o.append(f'<text x="20" y="{H - 30}" font-size="11" fill="{MUTED}">against {100 * b["wrong_share_of_published"]:.1f}% for schema-only SQL and {100 * c["wrong_share_of_published"]:.1f}% for SQL with context. The wrong share compares different published subsets: descriptive, not causal.</text>')
    o.append(f'<text x="20" y="{H - 12}" font-size="11" fill="{MUTED}">Cost per case, as first scored: 15.9k tokens and 108 s (consultant); 2.6k and 16 s (schema-only SQL); 7.9k and 15 s (SQL with context). Shared servers: seconds are indicative.</text>')
    o.append("</svg>")
    (ROOT / "figures" / "editorial" / "fig11_quality_coverage_cost.svg").write_text("\n".join(o) + "\n")


def fig12():
    W, H = 1120, 760
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" {FONT} role="img" aria-label="Design diagram: implemented and evaluated components, implemented but incompletely qualified components, and proposed production infrastructure">',
         '<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#444"/></marker></defs>',
         f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
         f'<text x="20" y="28" font-size="17" font-weight="bold" fill="{INK}">From research prototype to a deployable service: what exists and what is proposed</text>',
         f'<text x="20" y="48" font-size="12" fill="{MUTED}">Design diagram, no measurement. Dashed boxes are proposals: they do not exist in this repository and have not been built, tested or evaluated.</text>']
    # legend
    leg = [("EVALUATED", "Implemented and evaluated", "solid"), ("PARTIAL", "Implemented, not fully qualified", "partial"), ("PROPOSED", "Proposed, not built", "proposed")]
    for i, (tag, text, kind) in enumerate(leg):
        lx = 20 + i * 300
        o.append(box_shape(lx, 62, 28, 16, kind))
        o.append(f'<text x="{lx + 38}" y="75" font-size="12" fill="{INK}">{escape(text)}</text>')

    def B(x, y, w, h, title, sub, kind, tag=None):
        s = [box_shape(x, y, w, h, kind)]
        col = "#ffffff" if kind == "solid" else INK
        s.append(f'<text x="{x + 10}" y="{y + 20}" font-size="12.5" font-weight="bold" fill="{col}">{escape(title)}</text>')
        for j, line in enumerate(sub):
            s.append(f'<text x="{x + 10}" y="{y + 37 + j * 14}" font-size="11" fill="{col}">{escape(line)}</text>')
        label = {"solid": "EVALUATED", "partial": "PARTIAL", "proposed": "PROPOSED"}[kind] if tag is None else tag
        s.append(f'<text x="{x + w - 8}" y="{y + h - 8}" font-size="9.5" font-weight="bold" text-anchor="end" fill="{col}" opacity="0.85">{label}</text>')
        return "\n".join(s)

    def arrow(x1, y1, x2, y2, dashed=False, both=False):
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        ms = ' marker-start="url(#a)"' if both else ""
        return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#444" stroke-width="1.5"{dash} marker-end="url(#a)"{ms}/>'

    # row 1: edge
    o.append(B(20, 100, 190, 74, "Analyst browser", ["Streamlit UI; driven only by", "scripted journeys so far"], "partial"))
    o.append(B(260, 100, 220, 74, "Identity, TLS ingress", ["Authenticated principal, TLS,", "identity passed to every layer"], "proposed"))
    o.append(B(530, 100, 250, 74, "API gateway", ["Admission control, rate limits,", "per-principal quotas, load shedding"], "proposed"))
    o.append(B(830, 100, 270, 74, "Durable session and approval store", ["Survives restart; single-use approvals", "enforced across replicas"], "proposed"))
    o.append(arrow(210, 137, 258, 137)); o.append(arrow(480, 137, 528, 137)); o.append(arrow(780, 137, 828, 137, True, True))
    # row 2: orchestration
    o.append(B(260, 230, 520, 108, "Consultation orchestration (one process today)", ["Typed plan, versioned intent, deterministic compile, approval binding,", "plan-derived verification scope. State, approvals and sessions are in memory;", "the principal is configured, not authenticated; per-process slot cap only."], "partial"))
    o.append(arrow(655, 174, 655, 228))
    # inference
    o.append(B(830, 230, 270, 108, "LLM inference endpoint", ["vLLM, one shared GPU. Measured live", "at 1 to 8 consultations in flight.", "Endpoint trust and data policy: owner's."], "partial"))
    o.append(arrow(780, 284, 828, 284, False, True))
    o.append(B(830, 362, 270, 74, "Inference gateway", ["Queue, timeout budgets,", "cancellation, priority classes"], "proposed"))
    o.append(arrow(965, 338, 965, 360, True))
    # row 3: execution
    o.append(B(20, 400, 220, 108, "Approval-bound gateway", ["One door to source data;", "exact-statement approval,", "single use; refuses without a grant"], "solid"))
    o.append(B(280, 400, 220, 108, "Read-only execution", ["Dedicated read-only role,", "statement timeout, row cap,", "function allowlist"], "solid"))
    o.append(B(540, 400, 240, 108, "Verification", ["Plan-derived scope; checks the rows", "against the confirmed plan; withholds", "on failure. Not a semantic check."], "solid"))
    o.append(arrow(290, 338, 130, 398)); o.append(arrow(240, 454, 278, 454)); o.append(arrow(500, 454, 538, 454))
    o.append(B(20, 548, 220, 74, "PostgreSQL (governed)", ["Synthetic data in every evaluation;", "10.0 M aggregate rows tested"], "solid"))
    o.append(arrow(390, 508, 150, 546, False, True))
    o.append(B(280, 548, 220, 74, "Query cost control", ["Plan cost limits, per-role", "resource groups, replica routing"], "proposed"))
    o.append(B(540, 548, 240, 74, "Secure artifact delivery", ["Signed, expiring downloads;", "dataset.csv, query.sql, specification.json"], "proposed"))
    o.append(arrow(660, 508, 660, 546, True))
    # side column
    o.append(B(830, 470, 270, 74, "Tamper-evident audit sink", ["Today: local JSONL, not tamper-evident;", "identity, approval and read records"], "proposed"))
    o.append(B(830, 566, 270, 74, "Observability and alerting", ["P50/P95/P99, queue depth, wrong-publication", "and approval-integrity monitors"], "proposed"))
    o.append(B(20, 662, 520, 74, "Semantic catalog and regression pipeline", ["Reviewed semantic layer, schema-change detection, semantic regression suite,", "canary comparison against a fixed question bank before a catalog or model change ships"], "proposed"))
    o.append(B(580, 662, 520, 74, "Offline evaluation harnesses (this repository)", ["Question-bank, data-plane, control-plane and live-workflow harnesses; the", "evidence a release gate would reuse. Evaluated on V1.2.1 and v1.3.0 only."], "solid", "EVALUATED"))
    o.append(arrow(780, 454, 828, 494, True)); o.append(arrow(965, 544, 965, 564, True))
    o.append("</svg>")
    (ROOT / "figures" / "editorial" / "fig12_production_architecture.svg").write_text("\n".join(o) + "\n")


def box_shape(x, y, w, h, kind):
    if kind == "solid":
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="#1f6f8b" stroke="#1f6f8b" stroke-width="2"/>'
    if kind == "partial":
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="#e8f1f4" stroke="#1f6f8b" stroke-width="2"/>'
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="#ffffff" stroke="#666666" stroke-width="2" stroke-dasharray="6 4"/>'


if __name__ == "__main__":
    fig11()
    fig12()
    print("wrote figures/editorial/fig11_quality_coverage_cost.svg and figures/editorial/fig12_production_architecture.svg")
