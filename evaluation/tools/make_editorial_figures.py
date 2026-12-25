"""Draws the explanatory figures added with the production-oriented documentation (standard library only; run from the repository root):

    python evaluation/tools/make_editorial_figures.py

    figures/editorial/fig11_quality_coverage_cost.svg      from evaluation/data/question_bank_v130.json (the 308-case counts), via the rates
                                                           defined in evaluation/tools/derive_qb_metrics.py. Vertical, about 430 px wide, so it
                                                           stays legible on a phone
    figures/editorial/fig12_production_architecture.svg    a design diagram: implemented components against proposed infrastructure (no
                                                           measurement; every box states its evidence status in words, not only in colour)
    figures/editorial/fig13_architecture_overview.svg      a compact vertical overview of the architecture (design diagram, no measurement);
                                                           the detailed component figure stays in docs/articles/figures/article1/

They live in figures/editorial/, apart from the measurement figures that evaluation/tools/verify_figures.py inverts pixel by pixel (that check applies to
figures/fig*.svg). None replaces or alters a historical figure. Fig. 11 plots arithmetic on published counts; Figs. 12 and 13 plot nothing.
"""
import importlib.util
import json
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "figures" / "editorial"
spec = importlib.util.spec_from_file_location("derive_qb_metrics", ROOT / "evaluation" / "tools" / "derive_qb_metrics.py")
dq = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dq)

FONT = 'font-family="Helvetica, Arial, sans-serif"'
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"


def fig11():
    """Three small panels stacked vertically, same four rows in each, labels left, values at the bar ends."""
    OUT.mkdir(exist_ok=True)
    d = json.load(open(dq.DATA))
    n = d["cases"]
    res = {r["label"]: r for r in (dq.derive(a, n) for a in d["arms"])}
    rows = [  # label, source label, colour, hollow
        ("Consultant, corrected", "A0 consultant, corrected", "#257de0", False),
        ("Consultant, first scored", "A0 consultant, first scored", "#257de0", True),
        ("Direct SQL", "B direct SQL", "#f47230", False),
        ("Direct SQL + context", "B+ctx direct SQL + context", "#00b894", False),
    ]
    panels = [
        ("Datasets published", f"share of the {n} cases", lambda r: r["publication_coverage"], lambda r: f"{r['counts']['published_datasets']}"),
        ("Correct datasets delivered", f"share of the {n} cases", lambda r: r["rates"]["correct_delivery"], lambda r: f"{r['counts']['correct_delivery']}"),
        ("Wrong datasets", "share of the datasets published (descriptive)", lambda r: r["wrong_share_of_published"], lambda r: f"{r['counts']['wrong_publication']}/{r['counts']['published_datasets']}"),
    ]
    W, LEFT, BAR_W, BH, RG, PH = 430, 142, 190, 20, 8, 176
    TOP = 92
    H = TOP + len(panels) * PH + 112
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" {FONT} role="img" aria-label="Datasets published, correct datasets delivered and wrong share of published datasets, by architecture, 308 cases">',
         f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
         f'<text x="14" y="24" font-size="15" font-weight="bold" fill="{INK}">Published, correct and wrong datasets</text>',
         f'<text x="14" y="43" font-size="11" fill="{MUTED}">v1.3.0 live model (Qwen3.8-27B BF16), {n} cases per arm,</text>',
         f'<text x="14" y="57" font-size="11" fill="{MUTED}">one run per case, scripted analyst, synthetic data.</text>',
         f'<text x="14" y="75" font-size="11" fill="{MUTED}">Hollow bar: consultant as first scored (pre-registered).</text>']
    for p, (title, sub, f, lab) in enumerate(panels):
        y0 = TOP + p * PH
        o.append(f'<text x="14" y="{y0 + 14}" font-size="13" font-weight="bold" fill="{INK}">{escape(title)}</text>')
        o.append(f'<text x="14" y="{y0 + 28}" font-size="11" fill="{MUTED}">{escape(sub)}</text>')
        ry0 = y0 + 40
        bottom = ry0 + len(rows) * (BH + RG) - RG + 6
        for t in (0, 50, 100):
            gx = LEFT + BAR_W * t / 100
            o.append(f'<line x1="{gx:.1f}" y1="{ry0 - 4}" x2="{gx:.1f}" y2="{bottom}" stroke="{GRID}" stroke-width="1"/>')
            o.append(f'<text x="{gx:.1f}" y="{bottom + 12}" font-size="10" text-anchor="middle" fill="{MUTED}">{t}%</text>')
        for i, (name, key, colour, hollow) in enumerate(rows):
            r = res[key]
            y = ry0 + i * (BH + RG)
            v = f(r)
            w = BAR_W * v
            o.append(f'<text x="{LEFT - 8}" y="{y + BH / 2 + 4}" font-size="11.5" text-anchor="end" fill="{INK}">{escape(name)}</text>')
            if hollow:
                o.append(f'<rect x="{LEFT + 1}" y="{y + 1}" width="{max(w - 2, 1):.1f}" height="{BH - 2}" fill="#ffffff" stroke="{colour}" stroke-width="2"/>')
            else:
                o.append(f'<rect x="{LEFT}" y="{y}" width="{w:.1f}" height="{BH}" fill="{colour}"/>')
            o.append(f'<text x="{LEFT + w + 5:.1f}" y="{y + BH / 2 + 4}" font-size="11" fill="{INK}">{100 * v:.1f}% ({lab(r)})</text>')
    fy = TOP + len(panels) * PH + 6
    a, b, c = res["A0 consultant, corrected"], res["B direct SQL"], res["B+ctx direct SQL + context"]
    o += [f'<text x="14" y="{fy + 8}" font-size="10.5" fill="{MUTED}">Arms publish different subsets of the cases, so the wrong share</text>',
          f'<text x="14" y="{fy + 22}" font-size="10.5" fill="{MUTED}">compares different cases: it describes, it does not explain.</text>',
          f'<text x="14" y="{fy + 40}" font-size="10.5" fill="{MUTED}">After correction: coverage {100 * a["publication_coverage"]:.1f}%, wrong share {100 * a["wrong_share_of_published"]:.1f}%</text>',
          f'<text x="14" y="{fy + 54}" font-size="10.5" fill="{MUTED}">(direct SQL {100 * b["wrong_share_of_published"]:.1f}%, with context {100 * c["wrong_share_of_published"]:.1f}%).</text>',
          f'<text x="14" y="{fy + 68}" font-size="10.5" fill="{MUTED}">Formulas: DERIVED_METRICS_QB_V130.md</text>',
          "</svg>"]
    (OUT / "fig11_quality_coverage_cost.svg").write_text("\n".join(o) + "\n")


def box_shape(x, y, w, h, kind):
    if kind == "solid":
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="#1f6f8b" stroke="#1f6f8b" stroke-width="2"/>'
    if kind == "partial":
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="#e8f1f4" stroke="#1f6f8b" stroke-width="2"/>'
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="#ffffff" stroke="#666666" stroke-width="2" stroke-dasharray="6 4"/>'


def fig12():
    W, H = 1120, 760
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" {FONT} role="img" aria-label="Design diagram: implemented and evaluated components, implemented but incompletely qualified components, and proposed production infrastructure">',
         '<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#444"/></marker></defs>',
         f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
         f'<text x="20" y="28" font-size="17" font-weight="bold" fill="{INK}">From research prototype to a deployable service: what exists and what is proposed</text>',
         f'<text x="20" y="48" font-size="12" fill="{MUTED}">Design diagram, no measurement. Dashed boxes are proposals: they do not exist in this repository and have not been built, tested or evaluated.</text>']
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

    # row 1: edge. Observability is cross-cutting, drawn top right
    o.append(B(20, 100, 190, 74, "Analyst browser", ["Streamlit UI; driven only by", "scripted journeys so far"], "partial"))
    o.append(B(260, 100, 220, 74, "Identity, TLS ingress", ["Authenticated principal, TLS,", "identity passed to every layer"], "proposed"))
    o.append(B(530, 100, 250, 74, "API gateway", ["Admission control, rate limits,", "per-principal quotas, load shedding"], "proposed"))
    o.append(B(830, 100, 270, 74, "Observability and alerting", ["P50/P95/P99, queue depth, wrong-publication", "and approval-integrity monitors"], "proposed"))
    o.append(arrow(210, 137, 258, 137)); o.append(arrow(480, 137, 528, 137)); o.append(arrow(780, 137, 828, 137, True))
    # row 2: orchestration with its state store (left) and the model endpoint (right)
    o.append(B(20, 230, 190, 108, "Durable state store", ["Sessions, plans, single-use", "approvals; survives restart;", "shared by replicas. Today:", "process memory"], "proposed"))
    o.append(B(260, 230, 520, 108, "Consultation orchestration (one process today)", ["Typed plan, versioned intent, deterministic compile, approval binding,", "plan-derived verification scope. State, approvals and sessions are in memory;", "the principal is configured, not authenticated. Local limiter on database statements only."], "partial"))
    o.append(arrow(210, 284, 258, 284, True, True))
    o.append(arrow(655, 174, 655, 228))
    o.append(B(830, 230, 270, 108, "LLM inference endpoint", ["vLLM, one shared GPU. Measured live", "at 1 to 8 consultations in flight.", "Called directly by the orchestration;", "endpoint trust and data policy: owner's."], "partial"))
    o.append(arrow(780, 284, 828, 284, False, True))
    o.append(B(830, 362, 270, 74, "Inference gateway", ["Would sit in front of the endpoint:", "queue, timeout budgets, cancellation"], "proposed"))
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
    o.append(B(830, 470, 270, 74, "Tamper-evident audit sink", ["Today: local JSONL, not tamper-evident;", "identity, approval and read records"], "proposed"))
    o.append(arrow(780, 454, 828, 494, True))
    o.append(B(20, 662, 520, 74, "Semantic catalog and regression pipeline", ["Reviewed semantic layer, schema-change detection, semantic regression suite,", "canary comparison against a fixed question bank before a catalog or model change ships"], "proposed"))
    o.append(B(580, 662, 520, 74, "Offline evaluation harnesses (this repository)", ["Question-bank, data-plane, control-plane and live-workflow harnesses; the", "evidence a release gate would reuse. Evaluated on V1.2.1 and v1.3.0 only."], "solid", "EVALUATED"))
    o.append("</svg>")
    (OUT / "fig12_production_architecture.svg").write_text("\n".join(o) + "\n")


def fig13():
    """A narrow, vertical architecture overview: readable at phone width. The detailed component figure remains available."""
    W, H = 430, 500
    IB, IS = "#2370cd", "#eaf1fb"
    EB, ES = "#1b7f4b", "#e8f4ee"
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" {FONT} role="img" aria-label="Architecture overview: a model interprets, a confirmed contract crosses, deterministic code executes and verifies">',
         '<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#444"/></marker></defs>',
         f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
         f'<text x="14" y="24" font-size="15" font-weight="bold" fill="{INK}">Interpretation and execution are separate</text>',
         f'<text x="14" y="42" font-size="11" fill="{MUTED}">Design diagram, no measurement.</text>']

    def box(y, h, fill, stroke, head, lines, head_fill):
        s = [f'<rect x="14" y="{y}" width="402" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="2"/>',
             f'<rect x="14" y="{y}" width="402" height="26" rx="8" fill="{head_fill}"/>',
             f'<text x="26" y="{y + 18}" font-size="12.5" font-weight="bold" fill="#ffffff">{escape(head)}</text>']
        for i, ln in enumerate(lines):
            s.append(f'<text x="26" y="{y + 46 + i * 18}" font-size="12" fill="{INK}">{escape(ln)}</text>')
        return "\n".join(s)

    def arrow(x, y1, y2, label=None):
        s = [f'<line x1="{x}" y1="{y1}" x2="{x}" y2="{y2}" stroke="#444" stroke-width="1.6" marker-end="url(#a)"/>']
        if label:
            s.append(f'<text x="{x + 8}" y="{(y1 + y2) / 2 + 4}" font-size="11" fill="{MUTED}">{escape(label)}</text>')
        return "\n".join(s)

    o.append(f'<rect x="14" y="56" width="402" height="40" rx="8" fill="#ffffff" stroke="#999" stroke-width="1.5"/>')
    o.append(f'<text x="26" y="73" font-size="12.5" font-weight="bold" fill="{INK}">Analyst</text>')
    o.append(f'<text x="26" y="89" font-size="11.5" fill="{INK}">states an objective, reviews the plan, confirms, approves</text>')
    o.append(arrow(215, 96, 112))
    o.append(box(112, 112, IS, IB, "INTERPRETATION: a model proposes", [
        "Conversation: questions, options, revisions",
        "Structured plan: population, grain, columns,",
        "   each tied to the analyst's own words",
        "Versioned intent: only the analyst confirms"], IB))
    o.append(arrow(215, 224, 252, "confirmed contract"))
    o.append(box(252, 170, ES, EB, "EXECUTION: deterministic code", [
        "1  Compile the SQL with reviewed operators (no model SQL)",
        "2  Approve the exact statement (single use)",
        "3  Run read-only (timeout, row limit)",
        "4  Verify the rows against the confirmed plan",
        "5  Deliver dataset.csv, query.sql, specification.json"], EB))
    o.append(f'<text x="14" y="{440}" font-size="11" fill="{MUTED}">One audit record per statement. Verification checks the plan, not</text>')
    o.append(f'<text x="14" y="{455}" font-size="11" fill="{MUTED}">whether the plan captures the analyst\'s intent. Model-written SQL</text>')
    o.append(f'<text x="14" y="{470}" font-size="11" fill="{MUTED}">exists only as an opt-in, approval-gated experimental route.</text>')
    o.append("</svg>")
    (OUT / "fig13_architecture_overview.svg").write_text("\n".join(o) + "\n")


if __name__ == "__main__":
    fig11()
    fig12()
    fig13()
    print("wrote figures/editorial/fig11_quality_coverage_cost.svg, fig12_production_architecture.svg and fig13_architecture_overview.svg")
