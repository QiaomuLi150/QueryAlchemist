"""Summarize the M26-F matrix receipts of two builds (the frozen M25 candidate and the successor) into one comparison.

    python evaluation/experiments/m26f/summarize.py MATRIX_M25.json MATRIX_SUCCESSOR.json [OUT.json]

Counts are per case; the three measurements are never merged (see matrix.py). `proposal` = A (the model's first plan, before any assistance), `unattended` = what would have been
published had nobody assisted a plan that was not held, `assisted` = B (resolved after the case's assistance), `computed` = C (the plan as it then stands, built, approved,
published and compared with the oracle). Interactions are the decisions (structured build) or manual plan edits (frozen build) the case needed."""
import json
import sys
from collections import Counter


def load(path):
    return json.load(open(path))["cases"]


def summarize(cases):
    errors = [n for n, c in cases.items() if "error" in c]
    ok = {n: c for n, c in cases.items() if "error" not in c}
    a = Counter(c["A"] for c in ok.values())
    unattended = Counter(c.get("unassisted", "-") for c in ok.values() if c["A"].startswith("WRONG"))
    b = Counter(c["B"] for c in ok.values() if not c["B"].startswith("n/a"))
    c_ = Counter(c["C"] for c in ok.values())
    steps = sum(c.get("assist_steps", 0) for c in ok.values())
    resolved = [c for c in ok.values() if c["B"] == "resolved"]
    return {"cases": len(ok), "errors": errors,
            "proposal": dict(a), "unattended_publication_of_wrong_proposals": dict(unattended), "assisted": dict(b), "computed": dict(c_),
            "interactions_total": steps, "cases_needing_interaction": sum(1 for c in ok.values() if c.get("assist_steps", 0)),
            "max_interactions_in_a_case": max((c.get("assist_steps", 0) for c in ok.values()), default=0),
            "model_calls_total": sum(c.get("model_calls_total", 0) for c in ok.values()), "model_calls_proposal": sum(c.get("model_calls_proposal", 0) for c in ok.values()),
            "resolved_cases": len(resolved)}


def main():
    m25, new = load(sys.argv[1]), load(sys.argv[2])
    both = sorted(set(m25) & set(new))
    out = {"frozen_m25": summarize({n: m25[n] for n in both}), "successor": summarize({n: new[n] for n in both})}
    rows = []
    for n in both:
        x, y = m25[n], new[n]
        rows.append({"case": n, "category": y.get("category"), "m25": {k: x.get(k) for k in ("A", "unassisted", "B", "assist_steps", "C")},
                     "successor": {k: y.get(k) for k in ("A", "unassisted", "B", "assist_steps", "C")}})
    out["by_case"] = rows
    if len(sys.argv) > 3:
        open(sys.argv[3], "w").write(json.dumps(out, indent=1))
    for label in ("frozen_m25", "successor"):
        s = out[label]
        print(f"== {label}: {s['cases']} cases")
        print("   A proposal   ", s["proposal"])
        print("   unattended   ", s["unattended_publication_of_wrong_proposals"])
        print("   B assisted   ", s["assisted"], "| interactions", s["interactions_total"], "in", s["cases_needing_interaction"], "cases, max", s["max_interactions_in_a_case"])
        print("   C computed   ", s["computed"])
        print("   model calls  ", s["model_calls_total"], "(proposal+check:", s["model_calls_proposal"], ")")
    print()
    print(f"{'case':38s} {'M25 A / unattended / B steps / C':70s} successor")
    for r in rows:
        f = lambda d: f"{d['A'][:9]:9s} {str(d['unassisted'] or '-')[:9]:9s} {str(d['B'])[:10]:10s} {d['assist_steps'] or 0} {str(d['C'])[:12]}"      # noqa: E731
        print(f"{r['case']:38s} {f(r['m25']):70s} {f(r['successor'])}")


if __name__ == "__main__":
    main()
