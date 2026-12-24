"""Draws figures/fig10_question_bank_outcomes.svg from evaluation/data/question_bank_v130.json (standard library only).
Usage, from the repository root: python evaluation/tools/make_qb_figure.py"""
import json
from pathlib import Path
from xml.sax.saxutils import escape
ROOT = Path(__file__).resolve().parents[2]
D = json.loads((ROOT / "evaluation" / "data" / "question_bank_v130.json").read_text())
N = D["cases"]
SEG = [("correct_delivered", "Correct dataset delivered", "#2e7d32"), ("correct_stop", "Correctly stopped", "#81c784"),
       ("missed_stop", "Stopped where a dataset was expected", "#9e9e9e"), ("clarify_miss", "Right data, required question not asked", "#f9a825"),
       ("wrong", "Wrong dataset published", "#c62828")]
W, LEFT, BAR_W, BAR_H, GAP, TOP = 860, 250, 560, 34, 18, 62
H = TOP + len(D["arms"]) * (BAR_H + GAP) + 84
out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Helvetica, Arial, sans-serif">',
       f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
       f'<text x="20" y="28" font-size="17" font-weight="bold" fill="#212121">Outcome of each of the {N} cases, by arm</text>',
       '<text x="20" y="48" font-size="12" fill="#616161">Same model (Qwen3.8-27B, temperature 0), one run per case, synthetic credit-style data'
       + (" (provisional counts)" if D.get("status") == "provisional" else "") + '</text>']
for i, arm in enumerate(D["arms"]):
    y = TOP + i * (BAR_H + GAP)
    out.append(f'<text x="{LEFT - 10}" y="{y + BAR_H / 2 + 5}" font-size="13" text-anchor="end" fill="#212121">{escape(arm["label"])}</text>')
    x = LEFT
    for key, _, colour in SEG:
        n = arm[key]; w = BAR_W * n / N
        out.append(f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="{BAR_H}" fill="{colour}"/>')
        if w >= 26:
            out.append(f'<text x="{x + w / 2:.1f}" y="{y + BAR_H / 2 + 5}" font-size="12" text-anchor="middle" fill="#ffffff">{n}</text>')
        x += w
ly = TOP + len(D["arms"]) * (BAR_H + GAP) + 14
for j, (_, name, colour) in enumerate(SEG):
    lx, yy = 20 + (j % 2) * 380, ly + (j // 2) * 20
    out.append(f'<rect x="{lx}" y="{yy}" width="12" height="12" fill="{colour}"/>')
    out.append(f'<text x="{lx + 17}" y="{yy + 11}" font-size="12" fill="#424242">{escape(name)}</text>')
out.append("</svg>")
(ROOT / "figures" / "fig10_question_bank_outcomes.svg").write_text("\n".join(out) + "\n")
print("wrote figures/fig10_question_bank_outcomes.svg")
