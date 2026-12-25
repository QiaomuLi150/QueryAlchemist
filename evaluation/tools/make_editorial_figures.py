"""Draws the explanatory figures added with the production-oriented documentation (run from the repository root):

    python evaluation/tools/make_editorial_figures.py             # draw the three figures
    python evaluation/tools/make_editorial_figures.py --check     # read-only (standard library only): every number drawn in fig11 against the derived-metrics source

    figures/editorial/fig11_quality_coverage_cost.{svg,png,pdf}     from evaluation/data/question_bank_v130.json (the 308-case counts), via the rates
                                                                    defined in evaluation/tools/derive_qb_metrics.py. Three stacked panels about 430 px
                                                                    wide, so that it stays legible on a phone
    figures/editorial/fig12_production_architecture.{svg,png,pdf}   a design diagram: implemented components against proposed infrastructure (no
                                                                    measurement). Status is carried by fill and outline, and every box also says it in words
    figures/editorial/fig13_architecture_overview.{svg,png,pdf}     a compact vertical overview of the architecture (design diagram, no measurement);
                                                                    the detailed component figures are fig0 and fig0b

Same conventions as the other figures (figures/README.md): one font stack, the concept colours of the architecture diagrams (analyst, model, deterministic
code) in fig13, the series palette in fig11, thin strokes, and no title, badge or footnote drawn in the image: the caption (evidence class, scope, notes) is
the SVG's <desc>, and figures/CAPTIONS.md is generated from it. fig12 uses no hue at all (the hues mean actors elsewhere), only fill and outline.

They live in figures/editorial/, apart from the measurement figures that verify_figures.py inverts pixel by pixel (that check applies to figures/fig*.svg).
None replaces or alters a historical figure. PNG and PDF need cairosvg (requirements-optional.txt); without it only the SVG is written. Two runs give byte-identical SVG, PNG and PDF
files (the PDF metadata dates are fixed); the PNG and PDF match the shipped ones only where the Inter font is installed, as for the other figures.

--check does not draw or write anything. For fig11 it verifies that (1) the text at the end of each of the 12 bars and each bar's hover title are the values the derived-metrics module
gives for that arm, and nothing else with a number is drawn except the axis ticks and the denominators; (2) the same value is the cell of docs/evidence/DERIVED_METRICS_QB_V130.md for that
arm and measure; (3) the figure's description equals the one the generator writes; and (4) the committed SVG equals a fresh render. It checks fig11 only: fig12 and fig13 carry no measurement.
"""
import importlib.util
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from diagram import BODY, INK, KIND, LINE, MUTED  # noqa: E402
from figtools import FONT, GRID, SLOT, SURFACE, TEXT, TEXT2, esc  # noqa: E402

OUT = ROOT / "figures" / "editorial"
spec = importlib.util.spec_from_file_location("derive_qb_metrics", ROOT / "evaluation" / "tools" / "derive_qb_metrics.py")
dq = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dq)


def svg_text(w, h, title, desc, body):
    """The SVG of one figure, with the caption in <title>/<desc>."""
    return "\n".join([f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" {FONT} role="img" aria-label="{esc(title)}">',
                      f'<title>{esc(title)}</title><desc>{esc(desc)}</desc>', f'<rect width="{w}" height="{h}" fill="{SURFACE}"/>'] + body + ["</svg>"]) + "\n"


def write(name, w, h, title, desc, body):
    """One figure: the SVG, then PNG (2.5x) and PDF when cairosvg is installed."""
    OUT.mkdir(exist_ok=True)
    svg = svg_text(w, h, title, desc, body)
    path = OUT / f"{name}.svg"
    path.write_text(svg)
    try:
        import cairosvg
    except ImportError:
        print(f"wrote {path.relative_to(ROOT)} (no cairosvg: PNG and PDF not written)")
        return
    cairosvg.svg2png(url=str(path), write_to=str(OUT / f"{name}.png"), scale=2.5)
    from figtools import _pdf
    _pdf(svg, str(OUT / f"{name}.pdf"))                 # fixed metadata dates, so a rebuild gives the same bytes
    print(f"wrote {path.relative_to(ROOT)}, .png and .pdf")


def fig11_model():
    """What fig11 shows, as data: the case count, the derived rates of each arm, the four rows and the three panels. The drawing and --check both start here."""
    d = json.load(open(dq.DATA))
    n = d["cases"]
    res = {r["label"]: r for r in (dq.derive(a, n) for a in d["arms"])}
    rows = [  # label, source label, colour, hollow
        ("Consultant, first scored", "A0 consultant, first scored", SLOT[0], True),
        ("Consultant, corrected", "A0 consultant, corrected", SLOT[0], False),
        ("Direct SQL", "B direct SQL", SLOT[1], False),
        ("Direct SQL + context", "B+ctx direct SQL + context", SLOT[2], False),
    ]
    panels = [  # title, subtitle, value, count shown beside it, the row of docs/evidence/DERIVED_METRICS_QB_V130.md the value is read from
        ("Datasets published", f"share of the {n} cases", lambda r: r["publication_coverage"], lambda r: f"{r['counts']['published_datasets']}", "Publication coverage"),
        ("Correct datasets delivered", f"share of the {n} cases", lambda r: r["rates"]["correct_delivery"], lambda r: f"{r['counts']['correct_delivery']}", "Correct dataset delivered"),
        ("Wrong datasets", "share of the datasets published", lambda r: r["wrong_share_of_published"], lambda r: f"{r['counts']['wrong_publication']}/{r['counts']['published_datasets']}", "Wrong share of published"),
    ]
    return n, res, rows, panels


def bar_label(v, count):
    """The text at the end of a bar and in its hover title: the share, then the count it is the share of."""
    return f"{100 * v:.1f}% ({count})"


def fig11_parts():
    """(width, height, title, description, body) of fig11."""
    n, res, rows, panels = fig11_model()
    W, LEFT, BAR_W, BH, RG, PH = 430, 154, 176, 20, 8, 176
    H = len(panels) * PH + 12
    o = []
    for p, (title, sub, f, lab, _note_row) in enumerate(panels):
        y0 = 6 + p * PH
        o.append(f'<text x="14" y="{y0 + 14}" font-size="13" font-weight="600" fill="{TEXT}">{esc(title)}</text>')
        o.append(f'<text x="14" y="{y0 + 28}" font-size="11" fill="{TEXT2}">{esc(sub)}</text>')
        ry0 = y0 + 40
        bottom = ry0 + len(rows) * (BH + RG) - RG + 6
        for t in (0, 50, 100):
            gx = LEFT + BAR_W * t / 100
            o.append(f'<line x1="{gx:.1f}" y1="{ry0 - 4}" x2="{gx:.1f}" y2="{bottom}" stroke="{GRID}" stroke-width="1"/>')
            o.append(f'<text x="{gx:.1f}" y="{bottom + 12}" font-size="10" text-anchor="middle" fill="{TEXT2}">{t}%</text>')
        for i, (name, key, colour, hollow) in enumerate(rows):
            r = res[key]
            y = ry0 + i * (BH + RG)
            v = f(r)
            w = BAR_W * v
            o.append(f'<text x="{LEFT - 8}" y="{y + BH / 2 + 4}" font-size="11.5" text-anchor="end" fill="{TEXT}">{esc(name)}</text>')
            if hollow:
                o.append(f'<rect x="{LEFT + 1}" y="{y + 1}" width="{max(w - 2, 1):.1f}" height="{BH - 2}" fill="{SURFACE}" stroke="{colour}" stroke-width="2"><title>{esc(name)}: {bar_label(v, lab(r))}</title></rect>')
            else:
                o.append(f'<rect x="{LEFT}" y="{y}" width="{w:.1f}" height="{BH}" fill="{colour}"><title>{esc(name)}: {bar_label(v, lab(r))}</title></rect>')
            o.append(f'<text x="{LEFT + w + 5:.1f}" y="{y + BH / 2 + 4}" font-size="11" fill="{TEXT}">{bar_label(v, lab(r))}</text>')
    a, b, c = res["A0 consultant, corrected"], res["B direct SQL"], res["B+ctx direct SQL + context"]
    desc = (f"Datasets published, correct datasets delivered and wrong share of published datasets, by architecture. v1.3.0, live model (Qwen3.8-27B BF16), {n} cases per arm, one run per "
            "case, scripted analyst, synthetic data. The consultant is shown as first scored (hollow bar, the pre-registered result) and after the harness correction. The wrong share "
            "compares different published subsets: it describes, it does not explain. After correction the consultant published "
            f"{100 * a['publication_coverage']:.1f}% of the cases and {100 * a['wrong_share_of_published']:.1f}% of what it published was wrong, against {100 * b['wrong_share_of_published']:.1f}% "
            f"for schema-only SQL and {100 * c['wrong_share_of_published']:.1f}% for SQL with context. Evidence class: LIVE REAL MODEL (v1.3.0); arithmetic on published counts, not a new measurement. "
            "Source: evaluation/data/question_bank_v130.json via evaluation/tools/derive_qb_metrics.py; formulas in docs/evidence/DERIVED_METRICS_QB_V130.md.")
    return W, H, "Datasets published, correct datasets delivered and wrong share of published datasets (308 cases)", desc, o


def fig11():
    write("fig11_quality_coverage_cost", *fig11_parts())


def check_fig11(path=None):
    """Read-only. Every number drawn in the committed fig11 against the derived-metrics source; returns 0 when all agree, 1 otherwise."""
    path = Path(path) if path else OUT / "fig11_quality_coverage_cost.svg"
    n, res, rows, panels = fig11_model()
    problems, checked = [], 0

    def ok(cond, msg):
        nonlocal checked
        checked += 1
        if not cond:
            problems.append(msg)

    svg = path.read_text()
    ns = "{http://www.w3.org/2000/svg}"
    root = ET.fromstring(svg)
    texts = [(t.text or "").strip() for t in root.iter(ns + "text")]
    hovers = [t.text or "" for r in root.iter(ns + "rect") for t in r.findall(ns + "title")]
    expected = [(title, name, key, bar_label(f(res[key]), lab(res[key])), note_row)
                for (title, _sub, f, lab, note_row) in panels for (name, key, _colour, _hollow) in rows]

    # 1. the 12 labels at the ends of the bars and the 12 hover titles are the values the module gives; no other number is drawn but the axis and the denominators
    for title, name, key, label, _note_row in expected:
        ok(label in texts, f"{title} / {name}: the bar is not labelled '{label}'")
        ok(f"{name}: {label}" in hovers, f"{title} / {name}: the hover title is not '{name}: {label}'")
    drawn = sorted(t for t in texts if re.match(r"^\d+\.\d% \(", t))
    ok(drawn == sorted(e[3] for e in expected), f"the bar labels drawn ({len(drawn)}) are not exactly the {len(expected)} the module gives")
    ticks = sorted(t for t in texts if re.fullmatch(r"\d+%", t))
    ok(ticks == ["0%"] * 3 + ["100%"] * 3 + ["50%"] * 3, f"axis ticks drawn: {ticks}")
    denominators = {sub for (_t, sub, *_rest) in panels}
    others = [t for t in texts if re.search(r"\d", t) and t not in {e[3] for e in expected} and not re.fullmatch(r"\d+%", t) and t not in denominators]
    ok(not others, f"numbers drawn that are neither a bar label, an axis tick nor a denominator: {others}")

    # 2. the same value is the cell of the derived-metrics note for that arm and measure
    note = [ln for ln in dq.DOC.read_text().splitlines() if ln.startswith("|")]
    header = next(ln for ln in note if ln.startswith("| Measure (formula)"))
    arms = [c.strip() for c in header.strip("|").split("|")][1:]
    for title, name, key, label, note_row in expected:
        m = re.fullmatch(r"(\d+\.\d%) \((.+)\)", label)
        cell = f"{m.group(2)} = {m.group(1)}"
        line = next((ln for ln in note if ln.startswith("| " + note_row)), None)
        cells = [c.strip() for c in line.strip("|").split("|")][1:] if line else []
        ok(key in arms and len(cells) == len(arms) and cells[arms.index(key)] == cell, f"{title} / {name}: the note's '{note_row}' row has no cell '{cell}' for '{key}'")

    # 3. the description's numbers and 4. the whole file
    desc_el = root.find(ns + "desc")
    W, H, ttl, desc, body = fig11_parts()
    ok(desc_el is not None and desc_el.text == desc, "the description in the SVG is not the one the generator writes from the module's values")
    ok(svg == svg_text(W, H, ttl, desc, body), "the committed SVG is not what the generator draws now (run make_editorial_figures.py and review the change)")

    if problems:
        print(f"FAIL: fig11 ({checked} checks, {len(problems)} failed):")
        for p in problems:
            print("  -", p)
        return 1
    print(f"OK: fig11, {checked} checks: {len(expected)} bar labels and hover titles equal the module's values; each is the cell of "
          f"{dq.DOC.relative_to(ROOT)} for its arm and measure; no other number is drawn except {len(ticks)} axis ticks and the denominators; the description and the whole SVG equal a fresh render")
    return 0


# ---------------------------------------------------------------- fig12: status by fill and outline only
def box_shape(x, y, w, h, kind):
    if kind == "solid":
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="#3d3d3d" stroke="#3d3d3d" stroke-width="2"/>'
    if kind == "partial":
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="#e9ebee" stroke="#4d4d4d" stroke-width="2"/>'
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{SURFACE}" stroke="#6b6b6b" stroke-width="2" stroke-dasharray="6 4"/>'


def fig12():
    W, H = 1120, 700
    o = ['<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#444"/></marker></defs>']
    leg = [("Implemented and evaluated", "solid"), ("Implemented, not fully qualified", "partial"), ("Proposed, not built", "proposed")]
    for i, (text, kind) in enumerate(leg):
        lx = 20 + i * 300
        o.append(box_shape(lx, 14, 28, 16, kind))
        o.append(f'<text x="{lx + 38}" y="27" font-size="12" fill="{TEXT}">{esc(text)}</text>')

    def B(x, y, w, h, title, sub, kind, tag=None):
        s = [box_shape(x, y, w, h, kind)]
        col = "#ffffff" if kind == "solid" else INK
        s.append(f'<text x="{x + 10}" y="{y + 20}" font-size="12.5" font-weight="600" fill="{col}">{esc(title)}</text>')
        for j, line in enumerate(sub):
            s.append(f'<text x="{x + 10}" y="{y + 37 + j * 14}" font-size="11" fill="{col}">{esc(line)}</text>')
        label = {"solid": "EVALUATED", "partial": "PARTIAL", "proposed": "PROPOSED"}[kind] if tag is None else tag
        s.append(f'<text x="{x + w - 8}" y="{y + h - 8}" font-size="9.5" font-weight="600" text-anchor="end" fill="{col}" opacity="0.85">{label}</text>')
        return "\n".join(s)

    def arrow(x1, y1, x2, y2, dashed=False, both=False):
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        ms = ' marker-start="url(#a)"' if both else ""
        return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#444" stroke-width="1.5"{dash} marker-end="url(#a)"{ms}/>'

    dy = -48                                   # the title block of the earlier layout is gone: shift everything up
    def Y(v):
        return v + dy
    o.append(B(20, Y(100), 190, 74, "Analyst browser", ["Streamlit UI; driven only by", "scripted journeys so far"], "partial"))
    o.append(B(260, Y(100), 220, 74, "Identity, TLS ingress", ["Authenticated principal, TLS,", "identity passed to every layer"], "proposed"))
    o.append(B(530, Y(100), 250, 74, "API gateway", ["Admission control, rate limits,", "per-principal quotas, load shedding"], "proposed"))
    o.append(B(830, Y(100), 270, 74, "Observability and alerting", ["P50/P95/P99, queue depth, wrong-publication", "and approval-integrity monitors"], "proposed"))
    o.append(arrow(210, Y(137), 258, Y(137))); o.append(arrow(480, Y(137), 528, Y(137))); o.append(arrow(780, Y(137), 828, Y(137), True))
    o.append(B(20, Y(230), 190, 108, "Durable state store", ["Sessions, plans, single-use", "approvals; survives restart;", "shared by replicas. Today:", "process memory"], "proposed"))
    o.append(B(260, Y(230), 520, 108, "Consultation orchestration (one process today)", ["Typed plan, versioned intent, deterministic compile, approval binding,", "plan-derived verification scope. State, approvals and sessions are in memory;", "the principal is configured, not authenticated. Local limiter on database statements only."], "partial"))
    o.append(arrow(210, Y(284), 258, Y(284), True, True))
    o.append(arrow(655, Y(174), 655, Y(228)))
    o.append(B(830, Y(230), 270, 108, "LLM inference endpoint", ["vLLM, one shared GPU. Measured live", "at 1 to 8 consultations in flight.", "Called directly by the orchestration;", "endpoint trust and data policy: owner's."], "partial"))
    o.append(arrow(780, Y(284), 828, Y(284), False, True))
    o.append(B(830, Y(362), 270, 74, "Inference gateway", ["Would sit in front of the endpoint:", "queue, timeout budgets, cancellation"], "proposed"))
    o.append(arrow(965, Y(338), 965, Y(360), True))
    o.append(B(20, Y(400), 220, 108, "Approval-bound gateway", ["One door to source data;", "exact-statement approval,", "single use; refuses without a grant"], "solid"))
    o.append(B(280, Y(400), 220, 108, "Read-only execution", ["Dedicated read-only role,", "statement timeout, row cap,", "function allowlist"], "solid"))
    o.append(B(540, Y(400), 240, 108, "Verification", ["Plan-derived scope; checks the rows", "against the confirmed plan; withholds", "on failure. Not a semantic check."], "solid"))
    o.append(arrow(290, Y(338), 130, Y(398))); o.append(arrow(240, Y(454), 278, Y(454))); o.append(arrow(500, Y(454), 538, Y(454)))
    o.append(B(20, Y(548), 220, 74, "PostgreSQL (governed)", ["Synthetic data in every evaluation;", "10.0 M aggregate rows tested"], "solid"))
    o.append(arrow(390, Y(508), 150, Y(546), False, True))
    o.append(B(280, Y(548), 220, 74, "Query cost control", ["Plan cost limits, per-role", "resource groups, replica routing"], "proposed"))
    o.append(B(540, Y(548), 240, 74, "Secure artifact delivery", ["Signed, expiring downloads;", "dataset.csv, query.sql, specification.json"], "proposed"))
    o.append(arrow(660, Y(508), 660, Y(546), True))
    o.append(B(830, Y(470), 270, 74, "Tamper-evident audit sink", ["Today: local JSONL, not tamper-evident;", "identity, approval and read records"], "proposed"))
    o.append(arrow(780, Y(454), 828, Y(494), True))
    o.append(B(20, Y(662), 520, 74, "Semantic catalog and regression pipeline", ["Reviewed semantic layer, schema-change detection, semantic regression suite,", "canary comparison against a fixed question bank before a catalog or model change ships"], "proposed"))
    o.append(B(580, Y(662), 520, 74, "Offline evaluation harnesses (this repository)", ["Question-bank, data-plane, control-plane and live-workflow harnesses; the", "evidence a release gate would reuse. Evaluated on V1.2.1 and v1.3.0 only."], "solid", "EVALUATED"))
    desc = ("From research prototype to a deployable service: what exists and what is proposed. Dashed boxes are proposals: they do not exist in this repository and have not been built, "
            "tested or evaluated. Status is shown by fill and outline and stated in each box. Today the orchestration holds sessions, plans and approvals in process memory, the principal is "
            "configured, and the only limiter bounds database statements per process (docs/PRODUCTION_READINESS.md section 2.1). Evidence class: DESIGN DIAGRAM: NO MEASUREMENT. "
            "Source: docs/PRODUCTION_READINESS.md, docs/guide/SECURITY.md, nl2sql/qa/engine.py.")
    write("fig12_production_architecture", W, H, "Implemented and evaluated, implemented but not fully qualified, and proposed components of a deployable service", desc, o)


# ---------------------------------------------------------------- fig13: concept colours of the architecture diagrams
def fig13():
    W, H = 430, 356
    o = ['<defs><marker id="ah" viewBox="0 0 8 8" markerWidth="7" markerHeight="7" refX="7.2" refY="4" orient="auto-start-reverse"><path d="M0,0.6 L7.6,4 L0,7.4 Z" fill="' + LINE + '"/></marker></defs>']

    def box(y, h, kind, head, lines):
        stroke, fill = KIND[kind]
        s = [f'<rect x="14" y="{y}" width="402" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>',
             f'<text x="26" y="{y + 22}" font-size="13" font-weight="600" fill="{INK}">{esc(head)}</text>']
        for i, ln in enumerate(lines):
            s.append(f'<text x="26" y="{y + 44 + i * 18}" font-size="12" fill="{BODY}">{esc(ln)}</text>')
        return "\n".join(s)

    def arrow(y1, y2, label=None):
        s = [f'<line x1="215" y1="{y1}" x2="215" y2="{y2}" stroke="{LINE}" stroke-width="1.5" marker-end="url(#ah)"/>']
        if label:
            s.append(f'<text x="223" y="{(y1 + y2) / 2 + 4}" font-size="11" fill="{MUTED}">{esc(label)}</text>')
        return "\n".join(s)

    o.append(box(8, 52, "human", "Analyst", ["states an objective, reviews the plan, confirms, approves"]))
    o.append(arrow(60, 76))
    o.append(box(76, 112, "model", "Interpretation: a model proposes", [
        "Conversation: questions, options, revisions",
        "Structured plan: population, grain, columns,",
        "   each tied to the analyst's own words",
        "Versioned intent: only the analyst confirms"]))
    o.append(arrow(188, 216, "confirmed contract"))
    o.append(box(216, 132, "code", "Execution: deterministic code", [
        "1  Compile the SQL with reviewed operators (no model SQL)",
        "2  Approve the exact statement (single use)",
        "3  Run read-only (timeout, row limit)",
        "4  Verify the rows against the confirmed plan",
        "5  Deliver dataset.csv, query.sql, specification.json"]))
    desc = ("Architecture overview: interpretation and execution are separate. A model proposes a structured plan from the conversation; the analyst confirms a versioned contract; deterministic "
            "code compiles the SQL with reviewed operators, the analyst approves the exact statement (single use), it runs read-only with a timeout and row limit, the delivered rows are verified "
            "against the confirmed plan, and the dataset, the SQL and the specification are delivered. One audit record per statement. Verification checks the plan, not whether the plan captures "
            "the analyst's intent. Model-written SQL exists only as an opt-in, approval-gated experimental route. Colour shows who acts (analyst, model, deterministic code), as in fig0 and fig0b. "
            "Evidence class: DESIGN DIAGRAM: NO MEASUREMENT. Design as in the frozen V1.2.1 runtime and v1.3.0; detailed component diagrams: fig0 and fig0b.")
    write("fig13_architecture_overview", W, H, "Interpretation and execution are separate", desc, o)


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(check_fig11())
    fig11()
    fig12()
    fig13()
