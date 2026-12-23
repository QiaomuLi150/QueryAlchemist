"""All pairwise paired contrasts of the B0-B3 ablation, recomputed from the published per-task outcome table.

    python scripts/release/pairwise.py [--tables docs/evidence/paired_live/TABLES.md] [--out release/receipts/pairwise.json]

The paired LIVE report publishes the three SUCCESSIVE contrasts (B0->B1, B1->B2, B2->B3). The other three (B0->B2, B0->B3, B1->B3) follow from the same 'Every planned position' table:
a position is a success for an arm when its outcome is 'Correct dataset' (the report's original-intent endpoint); a 'win' for the later arm is later = success and earlier = not; a 'loss' is the
reverse; ties are dropped. The p-value is the exact two-sided binomial sign test on wins and losses (p = min(1, 2 * P(X <= min(w, l)))), p = 1.0 when there are no discordant pairs.
Nothing here changes any recorded outcome. It exists so that a statement about 'every contrast' is checkable rather than asserted."""
from __future__ import annotations

import argparse
import json
import re
import sys
from math import comb
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ARMS = ["B0", "B1", "B2", "B3"]


def sign_test(w: int, l: int) -> float:
    n = w + l
    if n == 0:
        return 1.0
    k = min(w, l)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tables", default="docs/evidence/paired_live/TABLES.md")
    ap.add_argument("--out", default="release/receipts/pairwise.json")
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()
    text = (ROOT / a.tables).read_text()
    part = text.split("## Every planned position", 1)[1].split("\n## ", 1)[0]
    outcome = {}
    for line in part.splitlines():
        m = re.match(r"\|\s*(A\d\d)\s*\|(.+)\|\s*$", line)
        if m:
            cells = [c.strip() for c in m.group(2).split("|")]
            if len(cells) == 4:
                outcome[m.group(1)] = dict(zip(ARMS, cells))
    assert len(outcome) == 12, f"expected 12 tasks, parsed {len(outcome)}"
    ok = {t: {x: o[x] == "Correct dataset" for x in ARMS} for t, o in outcome.items()}
    rows = []
    for i, e in enumerate(ARMS):
        for l_ in ARMS[i + 1:]:
            w = sum(1 for t in ok if ok[t][l_] and not ok[t][e])
            lo = sum(1 for t in ok if ok[t][e] and not ok[t][l_])
            rows.append({"earlier": e, "later": l_, "successive": ARMS.index(l_) - i == 1, "later_wins": w, "later_losses": lo, "exact_two_sided_p": round(sign_test(w, lo), 6)})
    res = {"source": a.tables, "successes_per_arm": {x: sum(ok[t][x] for t in ok) for x in ARMS}, "contrasts": rows,
           "all_successive_p_equal_1": all(r["exact_two_sided_p"] == 1.0 for r in rows if r["successive"]), "minimum_p_over_all_pairs": min(r["exact_two_sided_p"] for r in rows)}
    if not a.no_write:
        (ROOT / a.out).parent.mkdir(parents=True, exist_ok=True)
        (ROOT / a.out).write_text(json.dumps(res, indent=1))
    for r in rows:
        print(f"{r['earlier']}->{r['later']}{' (successive)' if r['successive'] else ''}: {r['later_wins']}:{r['later_losses']}  p = {r['exact_two_sided_p']:.3f}")
    print("successes", res["successes_per_arm"], "min p", res["minimum_p_over_all_pairs"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
