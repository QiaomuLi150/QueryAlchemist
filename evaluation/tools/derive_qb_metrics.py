"""Derived rates for the 308-case question-bank evaluation of v1.3.0 (standard library only; run from the repository root):

    python evaluation/tools/derive_qb_metrics.py          # print the table
    python evaluation/tools/derive_qb_metrics.py --check  # also check it against docs/evidence/DERIVED_METRICS_QB_V130.md

Input: the published counts in evaluation/data/question_bank_v130.json (nothing else). Every rate here is an
arithmetic transformation of those counts; no new measurement is made and no historical count is changed.

Each case in each arm has exactly one of five outcomes, so the five counts add up to the 308 cases:
    correct_delivered  a correct dataset was delivered
    correct_stop       nothing was published and nothing should have been
    missed_stop        nothing was published where a dataset was expected ("unsuccessful stop")
    clarify_miss       a dataset equal to the reference was published without the required question
    wrong              a wrong dataset was published (including any dataset on a stop-type case)

Derived quantities (n = 308 unless stated):
    correct outcome rate          (correct_delivered + correct_stop) / n
    correct delivery rate         correct_delivered / n
    correct stop rate             correct_stop / n
    unsuccessful stop rate        missed_stop / n
    wrong-publication rate        wrong / n
    clarification-miss rate       clarify_miss / n
    published datasets            correct_delivered + clarify_miss + wrong      (= n - correct_stop - missed_stop)
    publication coverage          published datasets / n
    wrong share of published      wrong / published datasets      (a conditional rate: arms publish different subsets)

The conditional rate compares different published subsets, so it is descriptive, not a causal comparison.
Intervals are Wilson 95% intervals for a single proportion; they ignore the pairing of cases across arms and
the dependence between the two wordings of an intent, so they are descriptive only. The paired,
intent-clustered intervals are in docs/evaluation/QUESTION_BANK_EVALUATION_V130.md and are not recomputed here.
"""
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "evaluation" / "data" / "question_bank_v130.json"
DOC = ROOT / "docs" / "evidence" / "DERIVED_METRICS_QB_V130.md"
KEYS = ("correct_delivered", "correct_stop", "missed_stop", "clarify_miss", "wrong")


def wilson(k, n, z=1.959964):
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


def derive(arm, n):
    assert sum(arm[k] for k in KEYS) == n, f"{arm['label']}: outcomes do not add up to {n}"
    published = arm["correct_delivered"] + arm["clarify_miss"] + arm["wrong"]
    assert published == n - arm["correct_stop"] - arm["missed_stop"]
    rows = {
        "correct_outcome": arm["correct_delivered"] + arm["correct_stop"],
        "correct_delivery": arm["correct_delivered"],
        "correct_stop": arm["correct_stop"],
        "unsuccessful_stop": arm["missed_stop"],
        "wrong_publication": arm["wrong"],
        "clarification_miss": arm["clarify_miss"],
        "published_datasets": published,
    }
    out = {"label": arm["label"], "counts": rows}
    out["rates"] = {k: v / n for k, v in rows.items() if k != "published_datasets"}
    out["publication_coverage"] = published / n
    out["wrong_share_of_published"] = arm["wrong"] / published
    out["wilson95"] = {
        "wrong_share_of_published": wilson(arm["wrong"], published),
        "publication_coverage": wilson(published, n),
        "correct_delivery": wilson(arm["correct_delivered"], n),
    }
    return out


def pct(x):
    return f"{100 * x:.1f}%"


def table(results, n):
    head = ["Measure (formula)"] + [r["label"] for r in results]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]

    def row(name, fn):
        lines.append("| " + name + " | " + " | ".join(fn(r) for r in results) + " |")

    row(f"Correct outcome: (delivered + correct stop) / {n}", lambda r: f"{r['counts']['correct_outcome']} = {pct(r['rates']['correct_outcome'])}")
    row(f"Correct dataset delivered: delivered / {n}", lambda r: f"{r['counts']['correct_delivery']} = {pct(r['rates']['correct_delivery'])}")
    row(f"Correct stop: correct stop / {n}", lambda r: f"{r['counts']['correct_stop']} = {pct(r['rates']['correct_stop'])}")
    row(f"Unsuccessful stop (stopped where a dataset was expected) / {n}", lambda r: f"{r['counts']['unsuccessful_stop']} = {pct(r['rates']['unsuccessful_stop'])}")
    row(f"Wrong publication / {n}", lambda r: f"{r['counts']['wrong_publication']} = {pct(r['rates']['wrong_publication'])}")
    row(f"Clarification miss / {n}", lambda r: f"{r['counts']['clarification_miss']} = {pct(r['rates']['clarification_miss'])}")
    row(f"Publication coverage: (delivered + clarify miss + wrong) / {n}", lambda r: f"{r['counts']['published_datasets']} = {pct(r['publication_coverage'])}")
    row("Wrong share of published: wrong / published", lambda r: f"{r['counts']['wrong_publication']}/{r['counts']['published_datasets']} = {pct(r['wrong_share_of_published'])}")
    row("  Wilson 95% interval of that share (descriptive)", lambda r: "{} to {}".format(*(pct(x) for x in r["wilson95"]["wrong_share_of_published"])))
    return "\n".join(lines)


def main():
    d = json.load(open(DATA))
    n = d["cases"]
    results = [derive(a, n) for a in d["arms"]]
    text = table(results, n)
    print(text)
    if "--check" in sys.argv:
        doc = DOC.read_text()
        if text not in doc:
            print("MISMATCH: docs/evidence/DERIVED_METRICS_QB_V130.md does not contain the table this script prints")
            sys.exit(1)
        print("OK: the table in docs/evidence/DERIVED_METRICS_QB_V130.md equals this script's output")


if __name__ == "__main__":
    main()
