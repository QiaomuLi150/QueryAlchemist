"""Generates the six explanatory drawings of the four articles (docs/articles/figures/articleN/aN_*.png, plus .svg and .pdf) in the style of the
repository figures: Inter, one colour per concept (analyst, model, deterministic code), thin rules instead of filled boxes, and no titles, badges
or footnotes inside the image. Every label in a drawing is the text of the drawing it replaces; titles, evidence classes and footnotes are kept in
the SVG's <desc> (and in each article's own caption). Usage: python evaluation/tools/article_diagrams.py [name ...]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from diagram import BAND, BODY, INK, KIND, MUTED, Diagram, esc, text_width, wrap  # noqa: E402
from figtools import Figure, save  # noqa: E402

ART = Path(__file__).resolve().parents[2] / "docs" / "articles" / "figures"
KIND.setdefault("fail", ("#c8312b", "#fdeceb"))          # a state, not an actor: where the failure shows
KIND.setdefault("neutral", ("#5f6670", "#ffffff"))   # rows that are not actors (the three measurement layers)
KINDS = KIND
NAMES = {"human": "analyst", "model": "model", "code": "deterministic code", "support": "reference path", "fail": "where it went wrong"}
W = 900
RULE, CODE_BG, HL_BG, HL_INK, WARN = "#e2e4e8", "#f5f6f8", "#fde8e6", "#b42318", "#b42318"
P_SIZE, P_LH, MONO, MONO_LH = 13, 18, 11.5, 16
MONO_FONT = "font-family=\"'DejaVu Sans Mono','Liberation Mono',Menlo,Consolas,monospace\""


# ------------------------------------------------------------------------------------------------ blocks inside a cell
class P:
    def __init__(self, s, size=P_SIZE, color=BODY, weight="400", lh=None):
        self.s, self.size, self.color, self.weight, self.lh = s, size, color, weight, lh or (P_LH if size >= 13 else size + 5)

    def lines(self, w):
        return wrap(self.s, self.size, w, self.weight)

    def height(self, w):
        return len(self.lines(w)) * self.lh

    def draw(self, f, x, y, w):
        for i, ln in enumerate(self.lines(w)):
            f.add(f'<text x="{x:.1f}" y="{y + self.size + i * self.lh:.1f}" font-size="{self.size}" fill="{self.color}" font-weight="{self.weight}">{esc(ln)}</text>')


def H(s):
    return P(s, 11.5, MUTED, "600")


def Warn(s):
    return P(s, P_SIZE, WARN, "600")


def Muted(s):
    return P(s, 12, MUTED)


class Bullets:
    def __init__(self, items):
        self.items = [P(s) for s in items]

    def height(self, w):
        return sum(p.height(w - 14) for p in self.items) + 4 * (len(self.items) - 1)

    def draw(self, f, x, y, w):
        for p in self.items:
            f.add(f'<circle cx="{x + 4:.1f}" cy="{y + 8.5:.1f}" r="1.8" fill="{MUTED}"/>')
            p.draw(f, x + 14, y, w - 14)
            y += p.height(w - 14) + 4


class Code:
    """Monospace block; lines in `hl` are highlighted. Long lines wrap with a hanging indent."""
    def __init__(self, lines, hl=()):
        self.src, self.hl = lines, set(hl)

    def rows(self, w):
        n = max(20, int((w - 20) / (MONO * 0.602)))
        out = []
        for i, ln in enumerate(self.src):
            lead = len(ln) - len(ln.lstrip(" "))
            first, rest = ln[:n], ln[n:]
            if len(ln) > n:                       # break at a space where possible
                cut = ln.rfind(" ", lead + 1, n)
                cut = cut if cut > lead + 8 else n
                first, rest = ln[:cut], ln[cut:].lstrip(" ")
            out.append((first, i))
            while rest:
                m = n - lead - 4
                piece = rest[:m]
                if len(rest) > m:
                    cut = rest.rfind(" ", 1, m)
                    piece = rest[:cut if cut > 8 else m]
                out.append((" " * (lead + 4) + piece, i))
                rest = rest[len(piece):].lstrip(" ")
        return out

    def height(self, w):
        return len(self.rows(w)) * MONO_LH + 18

    def draw(self, f, x, y, w):
        rows = self.rows(w)
        f.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{self.height(w):.1f}" rx="3" fill="{CODE_BG}"/>')
        for k, (ln, i) in enumerate(rows):
            yy = y + 9 + k * MONO_LH
            if i in self.hl:
                f.add(f'<rect x="{x:.1f}" y="{yy:.1f}" width="{w:.1f}" height="{MONO_LH:.1f}" fill="{HL_BG}"/>')
            col, wt = (HL_INK, "700") if i in self.hl else (INK, "400")
            f.add(f'<text x="{x + 10:.1f}" y="{yy + MONO_LH - 4:.1f}" font-size="{MONO}" fill="{col}" font-weight="{wt}" {MONO_FONT} xml:space="preserve">{esc(ln)}</text>')


def cell_height(blocks, w, gap=6):
    return sum(b.height(w) for b in blocks) + gap * max(0, len(blocks) - 1)


def draw_cell(f, blocks, x, y, w, gap=6):
    for b in blocks:
        b.draw(f, x, y, w)
        y += b.height(w) + gap


# ------------------------------------------------------------------------------------------------ page-level pieces
class Page:
    def __init__(self, title, subtitle, badge, notes):
        self.f = Figure(W + 40, 4000, title, subtitle, (badge, "#4a4a4a"))
        self.f.notes = list(notes)
        self.d = Diagram(self.f, "article")
        self.y = 20
        self.kinds = []

    def heading(self, s, gap_before=10):
        self.y += gap_before
        self.d.t(20, self.y + 15, s, 14.5, INK, "600")
        self.y += 28

    def table(self, rows, cols, header=None, left_w=230, bracket=None):
        """rows: (kind, mark, title, [sub blocks], [cell blocks per column]); cols: widths of the cells after the left column."""
        x0, f = 20, self.f
        if header:
            xs = [x0 + 14, x0 + left_w + 14] + [x0 + left_w + 14 + sum(cols[:i]) for i in range(1, len(cols))]
            for x, h in zip(xs, header):
                self.d.t(x, self.y + 12, h, 11.5, MUTED, "600")
            self.y += 22
        f.add(f'<line x1="{x0}" y1="{self.y:.1f}" x2="{x0 + W:.1f}" y2="{self.y:.1f}" stroke="{RULE}" stroke-width="1"/>')
        tops = []
        for kind, mark, title, sub, cells in rows:
            self.kinds.append(kind)
            stroke = KINDS[kind][0]
            tl = wrap(title, 14.5, left_w - 44, "600")
            lh = len(tl) * 19 + (6 + cell_height(sub, left_w - 44, 3) if sub else 0)
            ch = max([cell_height(c, cw - 28) for c, cw in zip(cells, cols)] + [0])
            h = max(lh, ch) + 26
            y = self.y
            tops.append((y, y + h))
            f.add(f'<rect x="{x0:.1f}" y="{y + 6:.1f}" width="3" height="{h - 12:.1f}" fill="{stroke}"/>')
            if mark:
                self.d.t(x0 + 16, y + 13 + 14.5, mark, 14.5, stroke, "700")
            for i, ln in enumerate(tl):
                self.d.t(x0 + 36, y + 13 + 14.5 + i * 19, ln, 14.5, INK, "600")
            if sub:
                draw_cell(f, sub, x0 + 36, y + 13 + len(tl) * 19 + 4, left_w - 44, 3)
            cx = x0 + left_w
            for c, cw in zip(cells, cols):
                draw_cell(f, c, cx + 14, y + 14, cw - 28)
                cx += cw
            self.y += h
            f.add(f'<line x1="{x0}" y1="{self.y:.1f}" x2="{x0 + W:.1f}" y2="{self.y:.1f}" stroke="{RULE}" stroke-width="1"/>')
        if bracket:                                   # (first row, last row, label, kind): a bracket in the left margin
            a, b, label, kind = bracket
            stroke = KINDS[kind][0]
            y1, y2, bx = tops[a][0] + 8, tops[b][1] - 8, x0 - 10
            f.add(f'<path d="M{bx + 5},{y1} L{bx},{y1} L{bx},{y2} L{bx + 5},{y2}" fill="none" stroke="{stroke}" stroke-width="1.5"/>')
            cy = (y1 + y2) / 2
            f.add(f'<text x="{bx - 6:.1f}" y="{cy:.1f}" font-size="11.5" fill="{BODY}" font-weight="500" text-anchor="middle" transform="rotate(-90 {bx - 6:.1f} {cy:.1f})">{esc(label)}</text>')
        self.y += 8

    def flow(self, boxes, gap=44, h=None, arrows=True):
        """boxes: (kind, title, [body paragraphs], dashed); equal widths, arrows between."""
        n = len(boxes)
        bw = (W - gap * (n - 1)) / n
        hh = max(self.d.box_height(bw, t, b)[0] for _, t, b, _ in boxes)
        x = 20
        for i, (kind, title, body, dashed) in enumerate(boxes):
            self.kinds.append(kind)
            self.d.box(x, self.y, bw, title, body, kind, dashed=dashed, h=h or hh)
            if arrows and i < n - 1:
                self.d.arrow([(x + bw + 4, self.y + (h or hh) / 2), (x + bw + gap - 4, self.y + (h or hh) / 2)])
            x += bw + gap
        self.y += (h or hh) + 8

    def text(self, s, size=12.5, color=BODY):
        p = P(s, size, color, lh=size + 5)
        p.draw(self.f, 20, self.y, W * 0.92)
        self.y += p.height(W * 0.92) + 8

    def note(self, blocks):
        h = cell_height(blocks, W - 40, 8) + 28
        self.f.add(f'<rect x="20" y="{self.y + 6:.1f}" width="{W}" height="{h:.1f}" rx="4" fill="{BAND}"/>')
        draw_cell(self.f, blocks, 40, self.y + 20, W - 40, 8)
        self.y += h + 14

    def legend(self, extra=()):
        x, y = 20, self.y + 18
        seen = []
        for k in self.kinds:
            if k not in seen:
                seen.append(k)
        for k in seen:
            stroke = KINDS[k][0]
            dash = ' stroke-dasharray="4 3"' if k == "support" else ""
            self.f.add(f'<rect x="{x}" y="{y - 10}" width="3" height="13" fill="{stroke}"/>' if k != "support" else
                       f'<rect x="{x}" y="{y - 10}" width="16" height="12" rx="2" fill="#ffffff" stroke="{stroke}" stroke-width="1.2"{dash}/>')
            off = 11 if k != "support" else 23
            self.d.t(x + off, y, NAMES[k], 11.5, BODY)
            x += off + text_width(NAMES[k], 11.5) + 24
        for kind, label in extra:
            if kind == "highlight":
                self.f.add(f'<rect x="{x}" y="{y - 11}" width="22" height="14" rx="2" fill="{HL_BG}"/>')
                self.d.t(x + 29, y, label, 11.5, BODY)
                x += 29 + text_width(label, 11.5) + 24
        self.y += 30

    def save(self, name):
        self.f.h = self.y + 10
        self.f.w += 30                                 # room for a bracket label in the left margin
        self.f.parts = ['<g transform="translate(30,0)">'] + self.f.parts + ["</g>"]
        save(self.f, ART / f"{name}.svg", None)
        print("wrote", name)


# ================================================================================================ the six drawings
def a1_consultation_trace():
    pg = Page("One consultation, end to end",
              "The shipped scripted walk-through of one consultation on the synthetic fixture (3,000 applicants, with 300 more held aside; a scripted model stands in for the real one). Every string below comes from the recorded run.",
              "SCRIPTED MODEL / SYNTHETIC DATA",
              ["Scripted model, synthetic data, no live inference: four scripted model requests for the whole consultation. The SQL shown is the exported query.sql of the recorded run; the approval digest, check list and counts are those of that run. This consultation illustrates the mechanism and measures nothing.",
               "The plan is abbreviated to the fields discussed in the text; the complete plan is in the exported specification.json."])
    C = [W - 230]
    plan = ["{'columns': [{'name': 'income', 'sources': ['hc.application.amt_income_total'],",
            "    'aggregation': 'none', 'when_no_rows': 'not_applicable', 'filters': [], 'basis':",
            "    {'quote': 'the income'}}, {'name': 'n_credits', 'sources':",
            "    ['hc.bureau.sk_id_bureau'], 'aggregation': 'count', 'when_no_rows': 'zero',",
            "    'filters': [{'column': 'hc.bureau.days_credit', 'op': '<', 'values': ['-365']}],",
            "    'basis': {'quote': 'the number of bureau credits opened more than 365 days before",
            "    the application'}}], 'grain': 'applicant', 'unit_table': 'hc.application',",
            "    'population': 'All applicants', 'output': {'mode': 'exact'}}"]
    sql = ["SELECT a.sk_id_curr, a.amt_income_total AS income, CASE WHEN f1.present IS NULL",
           "    THEN 0 ELSE f1.v END AS n_credits FROM (SELECT * FROM hc.application) AS a LEFT",
           "    JOIN (SELECT x.sk_id_curr AS k, 1 AS present, count(x.sk_id_bureau) AS v FROM",
           "    hc.bureau AS x WHERE x.sk_id_curr IN (SELECT a.sk_id_curr FROM hc.application AS",
           "    a WHERE TRUE) AND x.days_credit < -365 GROUP BY x.sk_id_curr) AS f1 ON f1.k =",
           "    a.sk_id_curr;"]
    rows = [
        ("human", "1", "Objective", [Muted("analyst")],
         [[P("\u201cWhich of our customers might struggle to repay? Give me, for each applicant, the income and the number of bureau credits opened more than 365 days before the application.\u201d")]]),
        ("model", "2", "Clarified requirements", [Muted("model proposes, analyst reviews")],
         [[P("Two options offered: a descriptive dataset (feasible) and a forecasting dataset. The scripted model called the forecasting option feasible; a check in code against the catalogue overrides it, because the data holds only times relative to each application. Each requested column is bound to the analyst's own words:"),
           Bullets(["\u201cthe income\u201d \u2192 hc.application.amt_income_total",
                    "\u201cthe number of bureau credits opened more than 365 days before the application\u201d \u2192 count of hc.bureau.sk_id_bureau where days_credit < \u2212365; 0 when there are none"])]]),
        ("model", "3", "Structured specification", [Muted("typed plan, version recorded")], [[Code(plan)]]),
        ("code", "4", "SQL compiled", [Muted("reviewed operators; no model wrote it")], [[Code(sql)]]),
        ("human", "5", "Approval", [Muted("analyst")],
         [[P("The exact statement is shown. The approval is bound to that SQL, the analyst's data access and the session; it expires and works once. Until the analyst approves, only the session-start catalogue samples have read the data.")]]),
        ("code", "6", "Read-only execution and verification", [Muted("code")],
         [[P("Executed once as a read-only role: 3,300 rows \u00d7 3 columns; 12 of 12 checks passed (complete result, required columns, exact projection, one row per applicant, population, timing of history, feature lineage, value ranges, ...). The system's own message adds that the checks do not show that the definitions match what the analyst meant.")]]),
        ("code", "7", "Delivery", [Muted("code")],
         [[P("dataset.csv, query.sql and specification.json (the plan, the requirement-to-column grounding, the checks, the schema fingerprint and the approval digest).")]]),
    ]
    pg.table(rows, C)
    pg.legend()
    pg.save("article1/a1_consultation_trace")


def a2_data_path():
    pg = Page("From compiled statement to delivered file, and what is timed",
              "The plan is compiled into one exact statement, the analyst approves that statement, and the approval then runs it. The direct reference starts from the same statement, runs it as the same read-only role and writes the CSV; the difference between the two is what governance costs.",
              "DESIGN DIAGRAM: NO MEASUREMENT",
              ["Amber bar: the three stages that run after approval sit inside one approval step (the application's \u201capprove\u201d timer). Compilation happens before it.",
               "In the multi-table plan delivering 100,000 rows, one governed approval issues 173 PostgreSQL statements, 10 of which read source data; the direct reference issues one by construction. Session-start catalogue and value sampling (a bounded, fixed set of SELECT DISTINCT ... LIMIT statements per session) is outside this path and reported separately.",
               "This diagram shows what the stages are and what each is compared with; the per-stage times are in the figures that follow."])
    pg.heading("Direct reference (the floor)", 0)
    pg.flow([("support", "Execute and fetch", ["the approved statement, one statement, same read-only role"], True),
             ("support", "Write CSV", ["dataset.csv only"], True)])
    pg.heading("Governed path (V1.2.1): the application's own stage timers", 14)
    C = [380, W - 200 - 380]
    rows = [
        ("code", "1", "compile", [], [[P("The typed plan becomes one SQL statement through reviewed operators; no model writes it. This is the statement the analyst is shown.")],
                                      [Muted("compile; no counterpart in the direct reference (the statement is given)")]]),
        ("human", "", "approval", [], [[P("The analyst approves this exact statement. The approval is bound to it, to the schema, the principal and the session, and works once. In the study it is scripted and preapproved.")],
                                       [Muted("not timed on its own: no waiting in the study; the approval step below starts here")]]),
        ("code", "2", "execute", [], [[P("The approved statement runs once, in one read-only transaction on a consistent snapshot, with a timeout and a row limit.")],
                                      [Muted("execute; the direct reference's execute and fetch")]]),
        ("code", "3", "verify", [], [[P("The delivered rows are checked against the plan: population, grain, columns, source values, feature lineage, timing, value ranges.")],
                                     [Muted("validate; no counterpart")]]),
        ("code", "4", "profile, guidance, save, gateway", [], [[P("Statistics, next-step text, the workspace record and the gateway's own checks.")],
                                                               [Muted("approve minus execute minus validate; no counterpart")]]),
        ("code", "5", "export", [], [[P("One zip: dataset.csv, query.sql, specification.json.")],
                                     [Muted("export; the direct reference's CSV write")]]),
    ]
    pg.table(rows, C, header=["Stage", "What happens", "Timer and counterpart"], left_w=200, bracket=(2, 4, "\u201capprove\u201d timer", "human"))
    pg.legend()
    pg.save("article2/a2_data_path")


def a3_three_layers():
    pg = Page("Three layers, three different denominators",
              "\u201cThroughput\u201d means something different at each layer: the unit counted, the evidence class and the largest tested range all differ, so the three numbers cannot be compared or multiplied.",
              "DESIGN DIAGRAM WITH MEASURED HEADLINES",
              ["Layer numbers are those of the sealed receipts: scripted application throughput (control-plane evaluation), live provider serving (L2-A v2 and L2-B) and the live replay at 1, 4 and 8 in flight. Shared GPU: other jobs ran at 99 to 100% utilization throughout, so every live number includes interference."])
    C = [330, W - 250 - 330]
    rows = [
        ("neutral", "A", "Control plane", [P("scripted model, real PostgreSQL, real application", 12.5), Muted("unit: correct workflow per minute")],
         [[P("5,663 of 5,663 workflows correct in 69 cells. Peak 552.6 per minute at 8 processes \u00d7 32 sessions; one process peaks near 87.6.")],
          [P("scripted model, offline"), Muted("Tested: 1 to 32 sessions, 1 to 8 processes."), Warn("Says nothing about how fast a real model answers.")]]),
        ("neutral", "B", "Model serving", [P("real model on vLLM, no application", 12.5), Muted("unit: model request; output tokens per second, time to first token")],
         [[P("42 of 42 requests completed, none truncated at 3,000 tokens. Output 27.6 \u2192 86.4 tokens/s (plain) and 25.7 \u2192 99.8 (schema-constrained) from 1 to 8 concurrent.")],
          [P("live provider serving, shared GPU"), Muted("Tested: concurrency 1 to 8, 4 to 8 requests per cell."), Warn("Says nothing about whether the datasets are right.")]]),
        ("neutral", "C", "Complete workflows", [P("real model + application + database", 12.5), Muted("unit: correct dataset per minute; incorrect and incomplete workflows stay in the time")],
         [[P("14, 13 and 14 of 20 correct at 1, 4 and 8 in flight: 0.3438 \u2192 0.9624 \u2192 1.2763 correct datasets per minute (1.00\u00d7 \u2192 2.80\u00d7 \u2192 3.71\u00d7).")],
          [P("live end to end, shared GPU, one run per level"), Muted("Tested: 1, 4 and 8 concurrent consultations."), Warn("Says nothing beyond 8 in flight, for another model or on an unshared GPU.")]]),
    ]
    pg.table(rows, C, header=["Layer", "Headline numbers", "Evidence class"], left_w=250)
    pg.note([P("One workflow is about three model calls (3.25 per supported case for the governed application in the paired evaluation; 3.0 in the compact live journey), so a request rate cannot be turned into a dataset rate without the workflow in between.")])
    pg.save("article3/a3_three_layers")


def a4_five_layers():
    pg = Page("Five questions that are not the same question",
              "A delivered dataset can be correct at every layer a program checks and still not be what the analyst meant. The right-hand column is the recorded failed consultation (EP1-D02, governed application).",
              "OBSERVED REAL-MODEL FAILURE: SEALED RECORD",
              ["Sealed record: EP1-D02, arm A0, attempt 2 of the paired evaluation (the plan, every message shown, the statement and the check results are preserved). The same defect recurred in the replays at 4 and 8 concurrent consultations."])
    C = [300, W - 270 - 300]
    rows = [
        ("human", "1", "User intent", [P("Is this what the analyst meant?", 12.5)],
         [[P("the analyst, by reading and confirming")], [P("Asked for a quotient: \u201camt_annuity divided by amt_income_total (ratio, using division)\u201d.")]]),
        ("fail", "2", "Structured plan", [P("Does the typed plan represent that intent?", 12.5)],
         [[P("a model proposes; a plan check and the analyst review it")], [Warn("combine: product, with the definition \u201cThe annuity of the current loan divided by the applicant's total income.\u201d")]]),
        ("code", "3", "SQL computation", [P("Does the SQL compute what the plan says?", 12.5)],
         [[P("reviewed operators, tested against an independent reference")], [P("(a.amt_annuity * a.amt_income_total): exactly what the plan says.")]]),
        ("code", "4", "Execution authorization", [P("May this exact statement run, once, for this person and session?", 12.5)],
         [[P("approval bound to the SQL, principal and session; single use; read-only role")], [P("Approved and run once.")]]),
        ("code", "5", "Dataset verification", [P("Does the delivered data match the plan?", 12.5)],
         [[P("recomputation from the plan's structured fields: 13 checks")], [P("\u201c13 of 13 checks passed.\u201d")]]),
    ]
    pg.table(rows, C, header=["Layer and its question", "Who or what answers it", "In the failed consultation"], left_w=270)
    pg.note([P("Layers 3, 4 and 5 are checked against layer 2: they are deterministic and each is tested. Between layers 1 and 2 the code checks structure (named columns, quoted words, exclusions, periods); nothing deterministic compares the operation the request names with the operator in the plan.", 13, INK, "600"),
             P("That comparison rests on a model's coverage judgement (here it marked the requirement \u201cimplemented\u201d) and on the analyst reading the plan that was shown. The evaluation's scripted analyst confirmed without reading, so the evaluation does not measure whether a person would have caught it.")])
    pg.legend()
    pg.save("article4/a4_five_layers")


def a4_failure_trace():
    pg = Page("A ratio that became a product: the recorded trace",
              "One consultation of the sealed paired evaluation, followed from the request to the published file. Highlighted text is where the representation changed.",
              "OBSERVED REAL-MODEL FAILURE: SEALED RECORD",
              ["Source: the preserved per-run record of EP1-D02 under arm A0 (attempt 2), unmodified. The plan vocabulary has no row-level quotient (combine is none, difference, sum or product), so the request had no exact representation; the model chose a representable operator that contradicts its own definition text. Not established: why it chose product, and whether a person reading the plan would have noticed \u201ctimes\u201d."])
    C = [W - 230]
    plan = ["name: annuity_to_income_ratio", "definition: The annuity of the current loan divided by the applicant's total income.",
            "sources: ['hc.application.amt_annuity', 'hc.application.amt_income_total']", "aggregation: none", "combine: product",
            "basis.quote: Compute annuity_to_income_ratio as amt_annuity divided by amt_income_total (ratio, using division)"]
    sql = ["SELECT a.sk_id_curr, a.target,", "       (a.amt_annuity * a.amt_income_total) AS annuity_to_income_ratio,", "       (a.amt_credit - a.amt_goods_price) AS credit_goods_gap",
           "FROM (SELECT * FROM hc.application WHERE name_family_status = 'Civil marriage'", "      AND target IS NOT NULL) AS a"]
    rows = [
        ("human", "1", "Request (verbatim)", [],
         [[P("\u201cCompute annuity_to_income_ratio as amt_annuity divided by amt_income_total (ratio, using division), and credit_goods_gap as amt_credit minus amt_goods_price (difference, using subtraction).\u201d")]]),
        ("model", "2", "Plan, as recorded (column 1 of 2)", [], [[Code(plan, hl={4})]]),
        ("human", "3", "Shown to the reviewer", [],
         [[P("Plan column: \u201cthe value of (hc.application.amt_annuity times hc.application.amt_income_total)\u201d."),
           P("Requirement list: \u201cCompute annuity_to_income_ratio as amt_annuity divided by amt_income_total ...\u201d \u2192 implemented: in the plan: the value of (... times ...) [... combine: product]")]]),
        ("code", "4", "SQL compiled by reviewed operators", [], [[Code(sql, hl={1})]]),
        ("code", "5", "Approval, execution, verification", [],
         [[P("The evaluation's scripted analyst confirmed the plan and approved the statement; it ran once. Three model calls in the whole consultation, 94.4 s to delivery. The system's message: \u201cExtracted 3,994 rows. It is the whole result. 13 of 13 checks passed. ... Those definitions are what you confirmed; the checks do not show that they match what you meant.\u201d")]]),
        ("fail", "6", "Published", [],
         [[P("3,994 rows exported as dataset.csv. Against the independent reference the delivered dataset is incorrect. For the same request the direct text-to-SQL comparator wrote a.amt_annuity / a.amt_income_total, and its dataset was correct.")]]),
    ]
    pg.table(rows, C)
    pg.legend(extra=[("highlight", "where the representation changed")])
    pg.save("article4/a4_failure_trace")


def a4_versions():
    pg = Page("Two version counters: only the analyst moves intent",
              "The plan version records every change to the plan; the confirmed intent version moves only when the analyst confirms a revision of what they wrote. An approval is valid for one intent version and one exact statement.",
              "DESIGN DIAGRAM: NO MEASUREMENT",
              ["Scope in V1.2.1: the revision mechanism covers typed period (window) edits on a history column, the one kind of edit that can contradict a stated requirement in a way the code can read. A quotient, a different operator or a different population has no such machinery: for those, the plan check and the analyst are the only control. Code: workspace.set_plan and invalidate; service._record_revisions, confirm_revision and _approve."])
    pg.heading("Plan version (workspace)", 0)
    pg.flow([("code", "v1 objective stated", [], False), ("code", "v2 plan proposed", [], False), ("code", "v3 plan edited: core changed", [], False)])
    pg.text("A change to the plan's core increments the version, keeps the earlier plan in history, marks the artifacts built from it stale and clears the plan confirmation. An edit that changes nothing in the core leaves the version alone.")
    pg.heading("Confirmed intent version (requirements)", 12)
    pg.flow([("human", "i1 the analyst's own words", ["Each requirement keeps the quote it came from."], False),
             ("fail", "A typed period edit disagrees with the words", ["Recorded as a proposed revision. The original requirement stays in force and the build is held."], False),
             ("human", "Analyst confirms \u2192 i2", ["An earlier confirmed revision of the same requirement and column becomes superseded, unconfirmed ones void; pending approvals are invalidated."], False)])
    pg.text("A model turn can propose a revision but never confirm one: confirming is refused while a model turn is running.")
    pg.heading("Approval", 12)
    pg.flow([("code", "Bound to", ["the exact SQL, the schema fingerprint, the principal and the session (and the context hash and, for statements not written by reviewed operators, the origin)."], False),
             ("code", "Refused when", ["its artifact belongs to an earlier intent version (\u201cthat query belongs to an earlier version of the plan and can no longer be approved\u201d), or the approval was already used (a replay changes nothing)."], False)], gap=30, arrows=False)
    NAMES_LOCAL = dict(NAMES)
    NAMES.update(fail="held: contradicts the stated words")
    pg.legend()
    NAMES.clear(); NAMES.update(NAMES_LOCAL)
    pg.save("article4/a4_versions")


DRAWINGS = {f.__name__: f for f in (a1_consultation_trace, a2_data_path, a3_three_layers, a4_five_layers, a4_failure_trace, a4_versions)}

if __name__ == "__main__":
    for name in (sys.argv[1:] or DRAWINGS):
        DRAWINGS[name]()
