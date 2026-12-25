"""Draws figures/fig10_question_bank_outcomes.{svg,png,pdf} from evaluation/data/question_bank_v130.json.
Usage, from the repository root: python evaluation/tools/make_qb_figure.py

(a) the outcome of every case, by arm, as one stacked bar per arm (counts printed in each segment);
(b) the share of wrong datasets published, with a 95% Wilson interval computed from the same counts.
Arms keep the order of the data file: A0 as first scored, A0 after the harness correction, B, B+ctx.
Title and notes go to the caption (<desc>), not the image. PNG and PDF need cairosvg and Pillow (requirements-optional.txt)."""
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from figtools import Figure, TEXT, TEXT2, GRID, AXIS, save, esc  # noqa: E402
from diagram import text_width  # noqa: E402

D = json.loads((ROOT / "evaluation" / "data" / "question_bank_v130.json").read_text())
N = D["cases"]
# good outcomes in blues, the neutral stop in grey, the minor miss in amber, the harmful outcome in red: separable without relying on red versus green
SEG = [("correct_delivered", "correct dataset delivered", "#257de0", "#ffffff"), ("correct_stop", "correctly stopped", "#9cc3f0", TEXT),
       ("missed_stop", "stopped where a dataset was expected", "#c4c4c4", TEXT), ("clarify_miss", "right data, required question not asked", "#f2a600", TEXT),
       ("wrong", "wrong dataset published", "#ec4647", "#ffffff")]
SHORT = {"A0 consultant, first scored": ("A0 consultant", "first scored"), "A0 consultant, corrected": ("A0 consultant", "harness-corrected"),
         "B direct SQL": ("B  direct SQL", "schema only"), "B+ctx direct SQL + context": ("B+ctx  direct SQL", "with context text")}


def wilson(k, n, z=1.959964):
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


f = Figure(1240, 400, f"Outcome of each of the {N} cases, by arm (v1.3.0 question bank)",
           ["Same model (Qwen3.8-27B BF16, temperature 0), one run per case, synthetic credit-style data. A0 is shown as first scored (the pre-registered result) and after the harness "
            "correction that completed 33 unfinished flows. (a) Outcome counts per arm. (b) Wrong datasets published, share of all cases with a 95% Wilson interval from the same counts."])
LEFT, BW, BH, GAP, TOP = 178, 640, 30, 16, 48
BOT = TOP + 4 * (BH + GAP) - GAP
f.add(f'<text x="24" y="{TOP - 22}" font-size="13" font-weight="600" fill="{TEXT}">(a)  Outcome of each case</text>')
for g in range(0, N + 1, 50):                                       # light count grid
    x = LEFT + BW * g / N
    f.add(f'<line x1="{x:.1f}" y1="{TOP - 6}" x2="{x:.1f}" y2="{BOT + 6}" stroke="{GRID}" stroke-width="1"/>')
    f.add(f'<text x="{x:.1f}" y="{BOT + 22}" font-size="11" fill="{TEXT2}" text-anchor="middle">{g}</text>')
f.add(f'<text x="{LEFT + BW / 2:.1f}" y="{BOT + 42}" font-size="11.5" fill="{TEXT2}" text-anchor="middle">cases (of {N})</text>')
for i, arm in enumerate(D["arms"]):
    y = TOP + i * (BH + GAP)
    name, sub = SHORT.get(arm["label"], (arm["label"], ""))
    f.add(f'<text x="{LEFT - 12}" y="{y + 13}" font-size="12.5" font-weight="600" fill="{TEXT}" text-anchor="end">{esc(name)}</text>')
    f.add(f'<text x="{LEFT - 12}" y="{y + 27}" font-size="11" fill="{TEXT2}" text-anchor="end">{esc(sub)}</text>')
    x = LEFT
    for key, label, colour, ink in SEG:
        n = arm[key]
        w = BW * n / N
        f.add(f'<rect x="{x:.2f}" y="{y}" width="{max(0.0, w - 1.5):.2f}" height="{BH}" fill="{colour}" data-series="{esc(label)}" data-group="{esc(arm["label"])}" data-value="{n}">'
              f'<title>{esc(arm["label"])} / {esc(label)}: {n} of {N}</title></rect>')
        if w >= text_width(str(n), 11.5) + 8:
            f.add(f'<text x="{x + (w - 1.5) / 2:.1f}" y="{y + BH / 2 + 4:.1f}" font-size="11.5" font-weight="500" fill="{ink}" text-anchor="middle">{n}</text>')
        f.points.append({"panel": "fig10-a", "series": label, "group": arm["label"], "value": n})
        x += w
ly = BOT + 70                                                        # legend under panel (a), two rows
lx = 24
for j, (_, label, colour, _) in enumerate(SEG):
    if j == 3:
        lx, ly = 24, ly + 20
    f.add(f'<rect x="{lx}" y="{ly - 10}" width="12" height="12" rx="1.5" fill="{colour}"/>')
    f.add(f'<text x="{lx + 18}" y="{ly}" font-size="11.5" fill="{TEXT2}">{esc(label)}</text>')
    lx += 18 + text_width(label, 11.5) + 26

PX, PW = 900, 300                                                    # (b) wrong publications, share with 95% Wilson interval
lo_v, hi_v = 0.0, 0.45
px = lambda v: PX + PW * (v - lo_v) / (hi_v - lo_v)  # noqa: E731
f.add(f'<text x="{PX - 6}" y="{TOP - 22}" font-size="13" font-weight="600" fill="{TEXT}">(b)  Wrong datasets published</text>')
for t in (0, 0.1, 0.2, 0.3, 0.4):
    x = px(t)
    f.add(f'<line x1="{x:.1f}" y1="{TOP - 6}" x2="{x:.1f}" y2="{BOT + 6}" stroke="{GRID}" stroke-width="1"/>')
    f.add(f'<text x="{x:.1f}" y="{BOT + 22}" font-size="11" fill="{TEXT2}" text-anchor="middle">{int(round(t * 100))}%</text>')
f.add(f'<line x1="{PX}" y1="{BOT + 6}" x2="{PX + PW}" y2="{BOT + 6}" stroke="{AXIS}" stroke-width="1"/>')
f.add(f'<text x="{PX + PW / 2:.1f}" y="{BOT + 42}" font-size="11.5" fill="{TEXT2}" text-anchor="middle">share of all {N} cases (95% Wilson interval)</text>')
for i, arm in enumerate(D["arms"]):
    y = TOP + i * (BH + GAP) + BH / 2
    k = arm["wrong"]
    a, b = wilson(k, N)
    f.add(f'<line x1="{px(a):.1f}" y1="{y:.1f}" x2="{px(b):.1f}" y2="{y:.1f}" stroke="{TEXT2}" stroke-width="1.5"/>')
    for e in (a, b):
        f.add(f'<line x1="{px(e):.1f}" y1="{y - 4:.1f}" x2="{px(e):.1f}" y2="{y + 4:.1f}" stroke="{TEXT2}" stroke-width="1.5"/>')
    f.add(f'<circle cx="{px(k / N):.2f}" cy="{y:.2f}" r="4.5" fill="#ec4647" stroke="#ffffff" stroke-width="1.5">'
          f'<title>{esc(arm["label"])}: {k}/{N} = {100 * k / N:.1f}% (95% Wilson {100 * a:.1f} to {100 * b:.1f}%)</title></circle>')
    f.add(f'<text x="{px(b) + 8:.1f}" y="{y + 4:.1f}" font-size="11.5" fill="{TEXT}">{k}</text>')
    f.points.append({"panel": "fig10-b", "series": "wrong share", "group": arm["label"], "value": k, "share": k / N, "wilson95": [a, b]})
f.footer_lines(["Counts from evaluation/data/question_bank_v130.json; the run and its limits are described in docs/evaluation/QUESTION_BANK_EVALUATION_V130.md. "
                "The Wilson intervals describe each arm on its own; the paired comparisons between arms are in the results page."], 0)
save(f, ROOT / "figures" / "fig10_question_bank_outcomes.svg", ROOT / "figures" / "fig10_question_bank_outcomes.points.json")
print("wrote figures/fig10_question_bank_outcomes.svg")
