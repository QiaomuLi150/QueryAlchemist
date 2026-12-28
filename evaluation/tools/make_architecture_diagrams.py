"""The six architecture diagrams of the v2.0.0 system, in one visual language. Editable source: this file (every box, label and arrow below is data in a function; edit and rerun).

    python evaluation/tools/make_architecture_diagrams.py [--out figures/architecture]        (matplotlib >= 3.5; reads only nl2sql/consultant/workspace.py from the repository)
    python evaluation/tools/make_architecture_diagrams.py --check                              (render in memory; fail on text that leaves its box or the canvas, or on a changed table)

What the encoding means (the same in every diagram, and drawn in each legend):
  fill and stroke colour   who acts       orange  a language model reasons (model-dependent)       blue    deterministic code
                                          green   offline construction and verification            grey    the analyst decides or approves
                                          purple  authoritative database evidence
  solid border             enabled in the released configuration (the v2.0.0 defaults)
  dashed border + tag      optional or selectable and OFF by default (experience references, the deterministic clause loop)
The diagrams show design and defaults, not measurements. Numbers in them are constants of the implementation or counts of the shipped pack (docs/evidence/FINAL_CLAIMS.md).
Dense and hybrid retrieval are not drawn: they were evaluated offline only and are not runtime components.
The invalidation matrix of diagram 6 is read from nl2sql/consultant/workspace.py (ARTIFACTS, DEPENDS), so it cannot disagree with the code.
Output per diagram: .svg (text as paths, identical everywhere), .pdf, and a 300 dpi .png. Pixel-exact output depends on the installed sans-serif font (Inter, else Helvetica,
Nimbus Sans, Arial, DejaVu Sans); the font used is recorded in MANIFEST.json."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
import textwrap
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.font_manager as fm  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Ellipse, FancyBboxPatch, Rectangle  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OI = {"orange": "#E69F00", "blue": "#0072B2", "green": "#009E73", "purple": "#CC79A7"}
INK, BODY, MUTED, LINE = "#1a1a1a", "#3d3d3d", "#666666", "#4d4d4d"
KIND = {"model": OI["orange"], "code": OI["blue"], "offline": OI["green"], "analyst": "#6e6e6e", "db": OI["purple"]}
KIND_NAME = {"model": "model reasons", "code": "deterministic code", "offline": "offline construction", "analyst": "analyst decides", "db": "database evidence"}
W = 7.0
FONTS = ["Inter", "Helvetica", "Nimbus Sans", "Arial", "DejaVu Sans"]
plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": FONTS, "svg.fonttype": "path", "svg.hashsalt": "queryalchemist", "pdf.fonttype": 42,
                     "savefig.dpi": 300, "savefig.facecolor": "white", "savefig.bbox": "tight", "savefig.pad_inches": 0.04, "figure.dpi": 150, "text.color": INK})
META = {"pdf": {"Creator": "evaluation/tools/make_architecture_diagrams.py", "CreationDate": None}, "svg": {"Creator": "evaluation/tools/make_architecture_diagrams.py", "Date": None}, "png": {"Software": None}}
WARNINGS: list[str] = []
TS, BS = 7.1, 6.3                      # default title and body sizes (pt)
LH = 1.2                               # line height factor


def font_used() -> str:
    names = {x.name for x in fm.fontManager.ttflist}
    return next((f for f in FONTS if f in names), "unknown")


def wrap(s: str, width_in: float, size: float, bold=False) -> str:
    """Wrap each paragraph to the width (an average glyph is about 0.5 em wide, 0.55 bold); explicit newlines are kept."""
    n = max(8, int(width_in * 72 / (size * (0.55 if bold else 0.5))))
    return "\n".join("\n".join(textwrap.wrap(p, n, break_long_words=False) or [""]) for p in s.split("\n"))


def lines(s: str) -> int:
    return s.count("\n") + 1 if s else 0


class Canvas:
    def __init__(self, name: str, h: float):
        self.name, self.h = name, h
        self.fig = plt.figure(figsize=(W, h))
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.ax.set_xlim(0, W)
        self.ax.set_ylim(0, h)
        self.ax.axis("off")
        self.fit: list[tuple] = []

    def text(self, x, y, s, size=BS, weight="normal", color=BODY, ha="left", va="top", style="normal", z=6, track=None):
        t = self.ax.text(x, y, s, fontsize=size, fontweight=weight, color=color, ha=ha, va=va, style=style, zorder=z, linespacing=LH)
        self.fit.append((t, track or (0, 0, W, self.h), f"{self.name}: '{s[:40]}'"))
        return t

    def lane(self, y0, y1, label, color, lx=0.13):
        self.ax.add_patch(Rectangle((0, y0), W, y1 - y0, fc="#f4f4f4", ec="none", zorder=0))
        self.ax.add_patch(Rectangle((0, y0), 0.04, y1 - y0, fc=color, ec="none", zorder=1))
        self.text(lx, y1 - 0.06, label, 6.5, "bold", INK)

    def box_h(self, w, title, body, tsize=TS, bsize=BS):
        t, b = wrap(title, w - 0.14, tsize, True), wrap(body, w - 0.14, bsize)
        return 0.07 + lines(t) * tsize * LH / 72 + (0.05 + lines(b) * bsize * LH / 72 if b else 0) + 0.08, t, b

    def box(self, x, y, w, h, title, body="", kind="code", dashed=False, tag=None, tsize=TS, bsize=BS, shape="box", top=True):
        """(x, y) is the bottom-left; h=None sizes the box to its text. Returns the height."""
        need, t, b = self.box_h(w, title, body, tsize, bsize)
        h = h or need
        if need > h + 0.005:
            WARNINGS.append(f"{self.name}: box '{title}' needs {need:.2f} in, has {h:.2f}")
        c = KIND[kind]
        if shape == "can":
            self.ax.add_patch(Rectangle((x, y + 0.06), w, h - 0.12, fc=c + "24", ec="none", zorder=3))
            self.ax.add_patch(Ellipse((x + w / 2, y + 0.06), w, 0.12, fc=c + "24", ec=c, lw=0.9, zorder=3))
            self.ax.add_patch(Ellipse((x + w / 2, y + h - 0.06), w, 0.12, fc=c + "40", ec=c, lw=0.9, zorder=4))
            for xx in (x, x + w):
                self.ax.plot([xx, xx], [y + 0.06, y + h - 0.06], color=c, lw=0.9, zorder=4)
            ty = y + h - 0.15
        else:
            self.ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.05", fc=c + "1c", ec=c, lw=1.0 if dashed else 1.15,
                                             ls=(0, (3.2, 2.2)) if dashed else "solid", zorder=3))
            ty = y + h - 0.07
        self.text(x + 0.07, ty, t, tsize, "bold", INK, track=(x, y, x + w, y + h))
        if b:
            self.text(x + 0.07, ty - lines(t) * tsize * LH / 72 - 0.05, b, bsize, "normal", BODY, track=(x, y, x + w, y + h))
        if tag:
            self.text(x + w - 0.06, y + 0.05, tag, 5.4, "bold", c, ha="right", va="bottom", z=7, track=(x, y, x + w, y + h))
        return h

    def group(self, x, y, w, h, label):
        self.ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.05", fc="none", ec="#8c8c8c", lw=0.7, ls=(0, (2, 2)), zorder=2))
        self.text(x + 0.08, y + h - 0.03, label, 5.5, "normal", MUTED, ha="left", va="top", style="italic")

    def arrow(self, pts, dashed=False, color=LINE, lw=0.85, label=None, lx=None, ly=None, lha="center"):
        ls = (0, (3, 2)) if dashed else "solid"
        if len(pts) > 2:
            xs, ys = zip(*pts[:-1])
            self.ax.plot(xs, ys, color=color, lw=lw, solid_capstyle="butt", solid_joinstyle="miter", ls=ls, zorder=2)
        self.ax.annotate("", xy=pts[-1], xytext=pts[-2], arrowprops=dict(arrowstyle="-|>,head_length=0.32,head_width=0.16", color=color, lw=lw, shrinkA=0, shrinkB=0, ls=ls), zorder=2)
        if label:
            t = self.text(lx, ly, label, 5.6, "normal", MUTED, ha=lha, va="center", style="italic", z=7)
            t.set_bbox(dict(fc="#f4f4f4", ec="none", pad=0.8))

    def legend(self, y, optional=True):
        x = 0.1
        r = None
        for k in ("model", "code", "offline", "analyst", "db"):
            self.ax.add_patch(FancyBboxPatch((x, y - 0.06), 0.2, 0.13, boxstyle="round,pad=0,rounding_size=0.03", fc=KIND[k] + "1c", ec=KIND[k], lw=1.0, zorder=3))
            t = self.text(x + 0.26, y, KIND_NAME[k], 5.9, "normal", BODY, va="center")
            self.fig.canvas.draw()
            r = r or self.fig.canvas.get_renderer()
            x = t.get_window_extent(r).transformed(self.ax.transData.inverted()).x1 + 0.15
        if optional:
            self.ax.add_patch(FancyBboxPatch((x, y - 0.06), 0.2, 0.13, boxstyle="round,pad=0,rounding_size=0.03", fc="white", ec=LINE, lw=1.0, ls=(0, (3.2, 2.2)), zorder=3))
            self.text(x + 0.26, y, "dashed: off by default", 5.9, "normal", BODY, va="center")

    def check_fit(self):
        self.fig.canvas.draw()
        r = self.fig.canvas.get_renderer()
        inv = self.ax.transData.inverted()
        for art, (x0, y0, x1, y1), label in self.fit:
            bb = art.get_window_extent(r).transformed(inv)
            if bb.x1 > x1 - 0.01 or bb.x0 < x0 + 0.005 or bb.y0 < y0 + 0.005 or bb.y1 > y1 + 0.005:
                WARNINGS.append(f"overflow: {label} (text x {bb.x0:.2f}-{bb.x1:.2f}, y {bb.y0:.2f}-{bb.y1:.2f}; allowed x {x0:.2f}-{x1:.2f}, y {y0:.2f}-{y1:.2f})")

    def save(self, out: Path | None):
        self.check_fit()
        if out is not None:
            for ext in ("svg", "pdf", "png"):
                self.fig.savefig(out / f"{self.name}.{ext}", metadata=META[ext])
        plt.close(self.fig)


# ============================================================================================================== 1. system overview
def d1_system_overview() -> Canvas:
    c = Canvas("arch_01_system_overview", 6.35)
    c.lane(4.62, 6.33, "OFFLINE  ·  institutional knowledge construction  (two parallel tracks; no model call; rebuilt byte-identically)", OI["green"])
    # track 1: the questions with SQL become patterns and verified templates
    c.box(0.1, 5.4, 1.45, 0.72, "Dataset A", "10,000 questions with reference SQL (exposed)", "offline")
    c.box(1.72, 5.4, 1.7, 0.72, "AST analysis", "sqlglot parse; exact, concrete, abstract signatures; 86 patterns", "offline")
    c.box(3.59, 5.4, 1.85, 0.72, "Independent verification", "pandas oracle against PostgreSQL; 4 data conditions; mutants; 66 templates", "offline")
    c.arrow([(1.55, 5.76), (1.72, 5.76)])
    c.arrow([(3.42, 5.76), (3.59, 5.76)])
    # track 2: the consultation scenarios become recipes and playbooks (they never pass through the oracle)
    c.box(0.1, 4.7, 1.45, 0.64, "Datasets B and C", "490 development and validation scenarios", "offline")
    c.box(1.72, 4.7, 3.72, 0.64, "Distillation", "28 recipes and 12 playbooks; recurrence filter; checked against the catalogue; not verified by the oracle", "offline")
    c.arrow([(1.55, 5.02), (1.72, 5.02)])
    c.box(5.62, 4.7, 1.28, 1.42, "Institutional pack", "192 entries: 86 patterns, 66 templates, 28 recipes, 12 playbooks; digests and manifest hash", "offline", tag="READ-ONLY")
    c.arrow([(5.44, 5.76), (5.62, 5.76)])
    c.arrow([(5.44, 5.02), (5.62, 5.02)])
    packx, w = 5.62, 1.28
    # online lane
    c.lane(2.1, 4.5, "ONLINE  ·  one consultation turn: 240 s deadline, at most 4 model calls, 6 retrieval operations, 1 repair", OI["blue"])
    c.box(0.1, 3.25, 0.82, 0.9, "Analyst", "states an objective, reviews, decides", "analyst")
    c.box(1.04, 2.62, 1.3, 1.52, "Consultation controller", "consultation/controller.py: refresh, gather, one typed decision, act", "code")
    c.group(2.45, 2.26, 3.02, 2.04, "deterministic services")
    c.box(2.52, 3.36, 1.4, 0.78, "Catalogue and scope", "live catalogue plus documentation, per principal", "db")
    c.box(2.52, 2.8, 1.4, 0.52, "Schema RAG", "BM25, anchors, 4,000-token budget", "code", bsize=5.7)
    c.box(2.52, 2.32, 1.4, 0.44, "PK/FK graph", "declared keys only", "code", bsize=5.7)
    c.box(4.0, 3.62, 1.4, 0.52, "Executable reuse", "L1/L2 verified templates", "code", bsize=5.7)
    c.box(4.0, 3.04, 1.4, 0.52, "Experience references", "recipe, playbook, pattern", "code", dashed=True, tag="OFF", bsize=5.7)
    c.box(4.0, 2.32, 1.4, 0.6, "Versioned workspace", "changed requirement => stale", "code", bsize=5.7)
    c.box(5.58, 2.62, 1.32, 1.52, "Model decision", "ModelGateway: window, names only from the pack, call cap, deadline. One typed action, strict JSON", "model", bsize=5.8)
    c.arrow([(0.92, 3.7), (1.04, 3.7)])
    c.arrow([(2.34, 3.7), (2.45, 3.7)])
    c.arrow([(5.47, 3.38), (5.58, 3.38)])
    c.arrow([(6.24, 2.62), (6.24, 2.17), (1.9, 2.17), (1.9, 2.62)], label="decision returns to the controller", lx=4.1, ly=2.17)
    c.arrow([(packx + w / 2, 4.7), (packx + w / 2, 4.55), (4.7, 4.55), (4.7, 4.16)], label="read-only", lx=5.55, ly=4.55)
    # governed lane
    c.lane(0.95, 2.02, "GOVERNED EXECUTION  ·  nothing runs unseen; nothing is added to or removed from a result", OI["blue"], lx=1.1)
    gov = [("Static checks", "declared joins, names, time, output contract, dry run; one repair", "code"),
           ("Analyst approval", "exact statement; single use; bound to SQL, schema, principal, session, spec", "analyst"),
           ("Read-only execution", "qa_reader role; row cap; statement timeout", "code"),
           ("Verification", "per property; semantic fidelity always unestablished", "code"),
           ("Export", "dataset, SQL, specification, verification, provenance", "code")]
    gx = [0.1 + i * 1.38 for i in range(5)]
    for i, (t, b, k) in enumerate(gov):
        c.box(gx[i], 1.0, 1.28, 0.82, t, b, k, bsize=5.8)
        if i:
            c.arrow([(gx[i - 1] + 1.28, 1.41), (gx[i], 1.41)])
    c.arrow([(1.3, 2.62), (1.3, 2.42), (0.3, 2.42), (0.3, 1.84)])
    c.text(0.4, 2.37, "a statement to check: lookup, extract,\nprofile, or specify (only if proceed is\nset and the data is feasible)", 5.6, "normal", MUTED, style="italic", track=(0.35, 2.0, 1.88, 2.4))
    c.box(2.78, 0.28, 1.3, 0.64, "Original database", "100 tables, 140 declared FKs", "db", shape="can", bsize=5.6, tsize=6.6)
    c.arrow([(3.43, 0.92), (3.43, 1.0)])
    c.legend(0.12)
    return c


# ============================================================================================================== 2. online sequence
def d2_sequence() -> Canvas:
    parts = [("Analyst", "analyst", "the person"), ("Controller", "code", "consultation/\ncontroller.py"), ("Retrieval + graph", "code", "retrieval/\nconsultation/spec.py"),
             ("Knowledge", "code", "knowledge/"), ("Model", "model", "consultation/\ngateway.py"), ("Governed execution", "code", "qa/, consultation/\nsqlcheck, verify")]
    xs = [0.62 + i * 1.15 for i in range(6)]
    step, n_msgs = 0.36, 15
    top = 0.65 + step * n_msgs + 0.3
    c = Canvas("arch_02_online_sequence", top + 0.3)
    for (n, k, sub), x in zip(parts, xs):
        c.box(x - 0.54, top - 0.55, 1.08, 0.55, n, sub, k, tsize=6.3, bsize=5.2)
    X = dict(zip(("an", "co", "re", "kn", "mo", "ex"), xs))
    y = top - 0.8
    n = [0]
    rows: dict[str, tuple] = {}

    def msg(a, b, text, dashed=False, kind="code", key=None):
        nonlocal y
        n[0] += 1
        col = KIND[kind]
        x0, x1 = X[a], X[b]
        lo = min(x0, x1)
        c.arrow([(x0, y), (x1, y)], dashed=dashed, color=col, lw=1.0)
        c.ax.add_patch(Ellipse((lo + 0.12, y + 0.095), 0.15, 0.15, fc="white", ec=col, lw=0.9, zorder=8))
        c.text(lo + 0.12, y + 0.097, str(n[0]), 5.2, "bold", INK, ha="center", va="center", z=9, track=(0, 0, W, top))
        c.text(lo + 0.26, y + 0.04, text, 5.9, "normal", INK, va="bottom", z=7, track=(0, 0, W - 0.05, top))
        if key:
            rows[key] = y
        y -= step

    msg("an", "co", "message; the turn clock starts (240 s)")
    msg("co", "ex", "catalogue fingerprint unchanged? Otherwise rebuild scope; void artifacts and pending approvals")
    msg("co", "re", "gather(objective + message, specification tables)    [retrieval operation 1]")
    msg("co", "kn", "reference retrieval: at most 1 recipe, 1 playbook, 1 pattern    [op 2]    OFF by default", dashed=True)
    msg("co", "mo", "decide(context pack, state)    [model call 1]    returns one typed action", kind="model")
    y -= 0.18
    msg("co", "kn", "lookup: verified template for the analyst's own words?  L1, L2 or a recorded miss    ON", key="alt0")
    msg("co", "re", "specify: feasibility and join paths from the graph; a statement only if proceed is set and it is feasible.   profile: statement built by code", key="alt1")
    msg("co", "mo", "write SQL    [model call 2]    skipped on a reuse hit and for profiling", kind="model", key="alt2")
    y -= 0.12
    msg("co", "ex", "when a statement exists: static checks + output contract + dry run, then submit    (one repair: model call 3)")
    msg("co", "an", "the exact statement is shown: approve exactly this?    (it has not run)")
    msg("an", "co", "approve(run id)    (a separate call; not part of the turn clock)", kind="analyst")
    msg("co", "ex", "re-check catalogue, specification version and run id; QASession.approve(): bound approval, read-only execution")
    msg("ex", "co", "rows: read-only role, row cap, statement timeout")
    msg("co", "an", "per-property report and export    (guidance is a later, optional, model-written turn)")
    y_end = y + step * 0.5
    c.ax.add_patch(Rectangle((0.06, rows["alt2"] - 0.17), W - 0.12, rows["alt0"] - rows["alt2"] + 0.5, fc="none", ec="#9a9a9a", lw=0.7, ls=(0, (2, 2)), zorder=1))
    c.text(0.12, rows["alt0"] + 0.3, "after the decision, one of", 5.6, "bold", MUTED, va="top", track=(0, 0, W, top))
    for x in xs:
        c.ax.plot([x, x], [top - 0.55, y_end], color="#b8b8b8", lw=0.7, ls=(0, (2, 2)), zorder=0)
    c.legend(y_end - 0.2)
    c.h = c.fig.get_figheight()
    return c


# ============================================================================================================== 3. offline pipeline
def d3_knowledge_pipeline() -> Canvas:
    c = Canvas("arch_03_knowledge_construction", 4.75)
    c.lane(0.7, 4.72, "OFFLINE  ·  scripts/build_knowledge.py calls nl2sql/knowledge/construct/  (no model call; two builds are byte-identical)", OI["green"])
    # inputs
    c.box(0.12, 3.6, 1.45, 0.72, "Dataset A", "10,000 questions with reference SQL (exposed)", "offline")
    c.box(0.12, 2.5, 1.45, 0.88, "Datasets B and C", "280 + 210 development and validation scenarios; final-test ones dropped", "offline")
    c.box(0.12, 1.2, 1.45, 0.82, "Original database", "100 tables, declared PK/FK; read-only", "db", shape="can")
    # stages
    c.box(1.9, 3.5, 1.6, 0.92, "1  Structural analysis", "sqlglot AST; physical source columns; 10,000 / 9,699 / 197 exact / concrete / abstract signatures", "offline", bsize=5.9)
    c.box(1.9, 2.3, 1.6, 0.98, "2  Patterns", "63 intents give 86 patterns (intent + coarse shape); up to 3 representatives each (228)", "offline", bsize=5.9)
    c.box(1.9, 1.05, 1.6, 1.06, "4  Distillation", "28 recipes (one per topic) and 12 playbooks; recurrence filter; checked against the catalogue", "offline", bsize=5.9)
    c.box(3.8, 3.2, 1.65, 1.22, "3  Independent verification", "pandas oracle (22 question forms) equals PostgreSQL on 4 data conditions of the database; typed parameters; 283 mutants, 221 detected", "offline", bsize=5.8)
    c.box(3.8, 1.9, 1.65, 1.02, "Admission", "82 candidates verified; 66 templates accepted (19 parameterised, 47 exact-only); 16 rejected", "offline", bsize=5.8)
    c.box(5.72, 1.2, 1.18, 2.52, "Institutional pack", "192 entries: 86 patterns, 66 templates, 28 recipes, 12 playbooks", "offline", tag="READ-ONLY", bsize=5.8)
    c.arrow([(1.57, 3.91), (1.9, 3.91)])
    c.arrow([(2.7, 3.5), (2.7, 3.28)])
    c.arrow([(3.5, 2.8), (3.65, 2.8), (3.65, 3.8), (3.8, 3.8)])
    c.arrow([(4.62, 3.2), (4.62, 2.92)])
    c.arrow([(5.45, 2.6), (5.72, 2.6)])
    c.arrow([(1.57, 2.94), (1.74, 2.94), (1.74, 1.82), (1.9, 1.82)])
    c.arrow([(1.57, 1.45), (1.9, 1.45)])
    c.arrow([(3.5, 1.4), (5.72, 1.4)])
    c.text(0.12, 0.98, "Online, an analyst's confirmation records intent only. Nothing a user does admits knowledge; only this offline build admits entries.", 6.0, "bold", INK)
    c.text(0.12, 0.8, "The loader refuses a pack on a hash or entry-digest mismatch, an executable entry without verification evidence, or a non-computational entry that carries SQL.", 5.6, "normal", MUTED)
    c.legend(0.5, optional=False)
    return c


# ============================================================================================================== 4. retrieval and graph
def d4_retrieval_graph() -> Canvas:
    c = Canvas("arch_04_schema_retrieval_graph", 5.0)
    c.lane(2.85, 4.98, "SCHEMA RAG  ·  ContextService.retrieve (retrieval/context.py) over the index of m20/context.py", OI["blue"])
    st = [("Scoped catalogue", "live catalogue of the principal joined with documentation; denied tables and columns redacted", "db", "can"),
          ("BM25 ranking", "a document per table and per column; k1 1.2, b 0.75", "code", "box"),
          ("Anchors", "best table plus any at 30% of its score or more; 2 to 5 anchors", "code", "box"),
          ("Bridges", "tables on shortest declared paths between anchors; one-hop neighbour if a term names it", "code", "box"),
          ("Budget and pins", "select columns; render; drop in a fixed order to 4,000 tokens; pinned tables never dropped", "code", "box"),
          ("Context pack", "tables with roles, join paths, sufficient or not and why", "code", "box")]
    w, g = 1.04, 0.1
    for i, (t, b, k, sh) in enumerate(st):
        x = 0.1 + i * (w + g)
        c.box(x, 3.56, w, 1.1, t, b, k, shape=sh, bsize=5.8, tsize=6.6)
        if i:
            c.arrow([(x - g, 4.1), (x, 4.1)])
    c.box(0.1, 2.95, 3.6, 0.5, "ProgressiveRetriever  (consultation/progressive.py)", "the model's own queries, then declared-key expansion for the reported insufficiency; at most 6 provider calls; reports why it stopped", "code", bsize=5.7, tsize=6.3)
    c.box(4.1, 2.95, 1.4, 0.5, "Clause decomposition", "deterministic clause loop", "code", dashed=True, tag="OFF", bsize=5.7, tsize=6.2)
    c.box(5.6, 2.95, 1.3, 0.5, "BM25F ranker", "selectable", "code", dashed=True, tag="OFF", bsize=5.7, tsize=6.2)
    c.lane(0.5, 2.7, "PK/FK GRAPH  ·  RelationalGraph (retrieval/relgraph.py): declared constraints only; a similar column name never makes an edge", OI["blue"], lx=1.4)
    c.box(0.1, 1.15, 2.0, 1.2, "Graph services", "directed multigraph, one edge per declared foreign key; cardinality from constraints; scope-aware: a key into a table the principal cannot see does not exist. Paths: BFS, at most 5 hops, 4 paths. Bridges: greedy, nearest unconnected anchor first", "code", bsize=5.7, tsize=6.8)
    uses = [("Context building", "bridge tables and fan-out notes for the pack", False), ("Specification check", "feasible, conditional or unsupported: computed, not claimed", False),
            ("SQL static checks", "declared joins only; cartesian joins, fan-out and parallel keys flagged", False), ("Reference expansion", "a recipe table is accepted only if scoped, permitted and connected by declared keys", True)]
    ux, uw, ug = 2.35, 1.06, 0.08
    for i, (t, b, opt) in enumerate(uses):
        c.box(ux + i * (uw + ug), 1.15, uw, 1.2, t, b, "code", dashed=opt, tag="OFF" if opt else None, bsize=5.7, tsize=6.4)
    c.arrow([(2.1, 1.75), (2.35, 1.75)])
    c.arrow([(1.1, 2.35), (1.1, 2.76), (3.9, 2.76), (3.9, 3.56)], dashed=False, label="declared paths and bridge tables", lx=2.5, ly=2.76)
    c.text(2.35, 0.95, wrap("The model sees only a rendered summary (JOINS, PATHS, fan-out notes); code computes connectivity, paths, bridges, feasibility and the checks.", 4.5, 5.7), 5.7, "normal", BODY, track=(2.2, 0.5, W, 1.1))
    c.legend(0.22)
    return c

# ============================================================================================================== 5. verified reuse
def d5_reuse() -> Canvas:
    c = Canvas("arch_05_verified_reuse", 5.0)
    c.box(0.1, 4.08, 2.3, 0.78, "Offline admission  (diagram 3)", "66 templates, each independently verified, with schema and documentation digests", "offline", bsize=5.8, tsize=6.4)
    c.box(0.1, 3.0, 1.45, 0.72, "Analyst's own words", "never the model's rewording of them", "analyst", bsize=5.8)
    c.box(1.8, 2.78, 1.55, 0.9, "Match", "L1: the wording matches as a whole. L2: only typed slots differ (a number, a stored category)", "code", bsize=5.8)
    c.box(3.6, 2.45, 2.0, 1.95, "All six must hold", "1 the wording matches (L1 or L2)\n2 values lie in the verified domain; a category is a stored value\n3 every table is readable and every column permitted now\n4 schema and documentation digests equal the verified ones\n5 the AST differs only in slot literals\n6 no other template binds the same wording to a different statement", "code", bsize=5.7, tsize=6.6)
    c.arrow([(1.55, 3.36), (1.8, 3.36)])
    c.arrow([(3.35, 3.36), (3.6, 3.36)])
    c.arrow([(1.25, 4.08), (1.25, 3.72)], dashed=True)
    c.box(5.82, 3.46, 1.08, 0.94, "HIT", "the bound statement is a candidate only", "code", bsize=5.7, tsize=6.8)
    c.box(5.82, 2.3, 1.08, 1.08, "MISS", "reason recorded; the model writes the SQL (L0 cold, L3 with a pattern shape)", "model", bsize=5.6, tsize=6.8)
    c.arrow([(5.6, 3.93), (5.82, 3.93)], label="all hold", lx=5.71, ly=4.08)
    c.arrow([(5.6, 2.84), (5.82, 2.84)], label="any fails", lx=5.71, ly=2.68)
    c.lane(0.62, 2.0, "THE SAME GOVERNED PATH FOR BOTH  ·  a reused statement is trusted no more than a model-written one", OI["blue"], lx=1.1)
    gov = [("Static re-checks", "names, declared joins, output contract, dry run", "code"), ("NEW approval", "bound to this statement, schema, principal, session", "analyst"),
           ("Fresh execution", "read-only, row cap, statement timeout", "code"), ("Fresh verification", "per-property report", "code"), ("Delivery", "dataset, SQL, specification, provenance", "code")]
    gx = [0.1 + i * 1.38 for i in range(5)]
    for i, (t, b, k) in enumerate(gov):
        c.box(gx[i], 0.7, 1.28, 0.95, t, b, k, bsize=5.8, tsize=6.6)
        if i:
            c.arrow([(gx[i - 1] + 1.28, 1.17), (gx[i], 1.17)])
    c.arrow([(6.36, 2.3), (6.36, 2.1), (0.74, 2.1), (0.74, 1.67)], label="both continue here", lx=3.6, ly=2.1)
    c.arrow([(6.36, 3.46), (6.36, 3.3)]) if False else None
    c.text(0.1, 0.52, "Not a result cache: no rows, no approval and no earlier run is reused. Each reuse is a new statement, a new approval and a new execution.", 6.1, "bold", INK)
    c.legend(0.14, optional=False)
    return c


# ============================================================================================================== 6. versioned state
def _workspace_table():
    spec = importlib.util.spec_from_file_location("qa_workspace", ROOT / "nl2sql/consultant/workspace.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules["qa_workspace"] = m
    spec.loader.exec_module(m)
    return list(m.ARTIFACTS), {k: set(v) for k, v in m.DEPENDS.items()}


def d6_versioned_state() -> Canvas:
    arts, dep = _workspace_table()
    c = Canvas("arch_06_versioned_state", 4.62)
    c.lane(3.0, 4.6, "DEPENDENCY CHAIN  ·  consultant/workspace.py (Workspace)", OI["blue"])
    chain = [("Objective", "what the analyst wants to model", "code"), ("Specification", "plan, versioned; grounded; feasibility computed", "code"), ("SQL statement", "its approval is bound to the specification digest", "code"),
             ("Dataset", "rows delivered; registered by identity and size", "code"), ("Validation", "per-property report", "code"), ("Guidance", "model-written; labelled unverified", "model")]
    w, g = 1.0, 0.16
    for i, (t, b, k) in enumerate(chain):
        c.box(0.1 + i * (w + g), 3.52, w, 0.9, t, b, k, bsize=5.8, tsize=6.6)
        if i:
            c.arrow([(0.1 + i * (w + g) - g, 3.97), (0.1 + i * (w + g), 3.97)])
    c.text(0.12, 3.43, "Side artifacts: recommendations, feasibility, references, assumptions, evidence, lookup. Stale artifacts stay in history and can never be approved, exported or used.", 5.6, "normal", MUTED, style="italic")
    c.text(0.12, 3.27, "Approvals live only in memory: a restored workspace has no valid approval and no dataset.", 5.6, "normal", MUTED, style="italic")
    c.lane(0.1, 2.88, "WHAT BECOMES STALE WHEN SOMETHING CHANGES  ·  read from DEPENDS in workspace.py", OI["blue"])
    events = [("objective", "objective changed"), ("plan", "specification changed"), ("sql", "statement replaced"), ("access", "grant or schema changed"), ("restart", "process restarted")]
    cw, ch, x0, y0 = 0.52, 0.34, 1.6, 2.3
    names = {"recommendations": "recommen-\ndations", "assumptions": "assump-\ntions"}
    for j, a in enumerate(arts):
        c.text(x0 + j * cw + cw / 2, y0 + 0.07, names.get(a, a), 5.1, "bold", INK, ha="center", va="bottom")
    for i, (key, label) in enumerate(events):
        yy = y0 - (i + 1) * ch
        c.text(x0 - 0.08, yy + ch / 2, label, 6.1, "normal", INK, ha="right", va="center")
        for j, a in enumerate(arts):
            stale = a in dep[key]
            c.ax.add_patch(Rectangle((x0 + j * cw + 0.02, yy + 0.02), cw - 0.04, ch - 0.04, fc=OI["blue"] + ("70" if stale else "0c"), ec=OI["blue"] if stale else "#d0d0d0", lw=0.7, zorder=3))
            if stale:
                c.text(x0 + j * cw + cw / 2, yy + ch / 2, "stale", 5.0, "bold", INK, ha="center", va="center", z=7)
    c.text(0.12, 0.52, wrap("Profiling evidence survives an objective change: what the data contains does not depend on what the analyst wants. Every turn first re-reads the catalogue fingerprint, which is the 'grant or schema changed' row.", 6.7, 5.7), 5.7, "normal", BODY)
    return c


DIAGRAMS = [d1_system_overview, d2_sequence, d3_knowledge_pipeline, d4_retrieval_graph, d5_reuse, d6_versioned_state]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "figures/architecture"))
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    out = Path(a.out)
    if not a.check:
        out.mkdir(parents=True, exist_ok=True)
    names = []
    for f in DIAGRAMS:
        cv = f()
        names.append(cv.name)
        cv.save(None if a.check else out)
    for w in WARNINGS:
        print("WARNING", w)
    if a.check:
        print("architecture diagrams:", "PROBLEMS" if WARNINGS else f"ok ({len(names)} diagrams, no text outside its box, invalidation table read from workspace.py)")
        return 1 if WARNINGS else 0
    man = {"font": font_used(), "files": {}}
    for n in names:
        for ext in ("svg", "pdf", "png"):
            p = out / f"{n}.{ext}"
            man["files"][p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
    (out / "MANIFEST.json").write_text(json.dumps(man, indent=1, sort_keys=True) + "\n")
    print(f"wrote {len(names)} diagrams to {out}; font: {man['font']}; {len(WARNINGS)} warning(s)")
    return 1 if WARNINGS else 0


if __name__ == "__main__":
    sys.exit(main())
