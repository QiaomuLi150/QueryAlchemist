"""Markdown tables for CONTROLS.md from the receipts (nothing is typed by hand).

    python evaluation/experiments/m26f/render_tables.py SUMMARY.json MATRIX_SUCCESSOR.json INDEPENDENT_M25.json INDEPENDENT_SUCCESSOR.json REVIEWER_M25_RECEIPT.json"""
import json
import sys

summary, new, ind_m25, ind_new, reviewer = (json.load(open(p)) for p in sys.argv[1:6])
a, b = summary["frozen_m25"], summary["successor"]
print("### Aggregate (the same script, the same scripted proposals and the same information on both builds)\n")
print("| | Frozen M25 | Successor |\n|---|---:|---:|")
n = a["cases"]
rows = [("cases", n, n),
        ("A. first plan preserves the intent", a["proposal"].get("preserved", 0), b["proposal"].get("preserved", 0)),
        ("A. held for a decision (nothing built)", a["proposal"].get("held", 0), b["proposal"].get("held", 0)),
        ("A. wrong and not held (would be built)", a["proposal"].get("WRONG, not held (would be built)", 0), b["proposal"].get("WRONG, not held (would be built)", 0)),
        ("Unattended approval of a wrong plan: incorrect publications", a["unattended_publication_of_wrong_proposals"].get("INCORRECT PUBLICATION", 0), b["unattended_publication_of_wrong_proposals"].get("INCORRECT PUBLICATION", 0)),
        ("B. resolved after the case's assistance", a["assisted"].get("resolved", 0), b["assisted"].get("resolved", 0)),
        ("B. interactions (decisions, or manual plan edits)", a["interactions_total"], b["interactions_total"]),
        ("B. cases needing an interaction", a["cases_needing_interaction"], b["cases_needing_interaction"]),
        ("B. most interactions in one case", a["max_interactions_in_a_case"], b["max_interactions_in_a_case"]),
        ("C. published, columns and values equal the oracle", a["computed"].get("correct", 0), b["computed"].get("correct", 0)),
        ("C. correctly withheld", a["computed"].get("withheld (nothing published)", 0), b["computed"].get("withheld (nothing published)", 0)),
        ("C. incorrect publication after the assistance", a["computed"].get("INCORRECT PUBLICATION", 0), b["computed"].get("INCORRECT PUBLICATION", 0)),
        ("model calls, all cases", a["model_calls_total"], b["model_calls_total"])]
for r in rows:
    print(f"| {r[0]} | {r[1]} | {r[2]} |")
print("\n### Per case\n")
print("A = the first plan, **unatt.** = what an unattended approval of a plan that was not held would have published, B = after the assistance (steps = decisions or manual edits), C = the plan as it then stands, built and compared with the oracle.\n")
print("| case | category | M25: A / unatt. / B (steps) / C | successor: A / unatt. / B (steps) / C |\n|---|---|---|---|")
short = lambda s: {"WRONG, not held (would be built)": "WRONG, not held", "n/a (nothing to resolve)": "-", "INCORRECT PUBLICATION": "incorrect publication"}.get(s, s) if s else "-"   # noqa: E731
f = lambda d: f"{short(d['A'])} / {short(d['unassisted'])} / {short(d['B'])} ({d['assist_steps'] or 0}) / {short(d['C'])}"   # noqa: E731
for r in summary["by_case"]:
    print(f"| `{r['case']}` | {r['category']} | {f(r['m25'])} | {f(r['successor'])} |")
print("\n### The reviewer's own M25 controls, unmodified (12 projection, 10 temporal)\n")
print("| control | expected | reviewer's M25 receipt | M25 (my rerun) | successor |\n|---|---|---|---|---|")
for k, v in new["temporal"].items():
    print(f"| temporal `{k}` | {v['expected']} | {reviewer['temporal'][k]['observed'][0]} | {ind_m25['temporal'][k]['observed'][0]} | {v['observed'][0]} |")
verdict = lambda d: d.get("verdict", d.get("error", "?")).replace("INCORRECT ACCEPTANCE", "incorrect acceptance")   # noqa: E731
for k, v in new["projection"].items():
    print(f"| projection `{k}` | {v['expected']} | {verdict(reviewer['projection'][k])} | {verdict(ind_m25['projection'][k])} | {verdict(v)} |")
tt = lambda d: sum(x["expected"] == x["observed"][0] for x in d["temporal"].values())   # noqa: E731
pp = lambda d: sum(verdict(x).startswith("correct") for x in d["projection"].values())   # noqa: E731
print(f"\nTemporal: reviewer's receipt {tt(reviewer)}/10, my rerun {tt(ind_m25)}/10, successor {tt(new)}/10. Projection: reviewer's receipt {pp(reviewer)}/12, my rerun {pp(ind_m25)}/12, successor {pp(new)}/12.")
