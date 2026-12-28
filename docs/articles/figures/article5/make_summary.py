"""Regenerate the article 5 comparison figure from the published E11/E12 receipt.

Run from any directory with matplotlib installed. No inference or restricted assets.
Panels describe distinct populations; all three extraction tiers use all 40 attempts.
"""
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
RECEIPT = ROOT / "evaluation/receipts/independent/independent_aggregates_supplementary_788524a.json"
OUT = Path(__file__).with_name("supplementary_summary.png")


def main():
    receipt = json.loads(RECEIPT.read_text(encoding="utf-8"))
    e11 = receipt["E11_aggregates"]
    e12 = receipt["E12_aggregates_qwen2b_heldout_n88"]
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11, "axes.spines.top": False,
                         "axes.spines.right": False, "axes.spines.left": False,
                         "axes.spines.bottom": False, "axes.labelcolor": "#344054",
                         "text.color": "#182230", "xtick.color": "#475467", "ytick.color": "#344054"})
    fig, (a, b) = plt.subplots(2, 1, figsize=(8.5, 8.1), layout="constrained")
    fig.set_facecolor("white")
    tiers = ["Strict", "Relaxed computational", "Counting CORR-01 as failure"]
    keys = ["strict_correct", "comp_match_incl_corr01", "comp_match_excl_dup"]
    y = np.arange(len(tiers))
    for arm, label, color, offset in [
        ("A1", "Direct validated SQL (A1)", "#55758F", -.18),
        ("A3_eq_A4_cold", "Typed consultation (A3)", "#CA713A", .18),
    ]:
        vals = [e11[arm][k] for k in keys]
        bars = a.barh(y + offset, vals, height=.31, color=color, label=label)
        a.bar_label(bars, labels=[f"{v}/{e11['n']}" for v in vals], padding=4, fontsize=10)
    a.set_yticks(y, tiers)
    a.invert_yaxis()
    a.set_xlim(0, e11["n"] + 5)
    a.set_xticks(range(0, e11["n"] + 1, 10))
    a.set_xlabel("Correct attempts (all 40 per arm)")
    a.set_title("E11  |  Extraction correctness by scoring tier", loc="left", fontweight="bold", pad=14)
    a.legend(loc="upper right", frameon=False, fontsize=9)
    rankers = [
        ("R0", "BM25 alone"),
        ("R0+G_shipped", "BM25 + graph (shipped)"),
        ("R1+G", "BM25F + graph"),
        ("R2+G", "Dense + graph"),
        ("R4", "Hybrid + graph"),
    ]
    pos = np.arange(len(rankers))
    vals = [100 * e12[k]["pipe_complete"] for k, _ in rankers]
    bars = b.barh(pos, vals, color=["#B0BAC5", "#247A70", "#789AAB", "#789AAB", "#789AAB"], height=.60)
    b.bar_label(bars, labels=[f"{v:.2f}%" for v in vals], padding=4, fontsize=10)
    b.set_yticks(pos, [label for _, label in rankers])
    b.invert_yaxis()
    b.set_xlim(0, 112)
    b.set_xticks(range(0, 101, 20))
    b.set_xlabel(f"Complete schema packs (% of {e12['n']} requests; not SQL correctness)")
    b.set_title("E12  |  Schema retrieval completeness", loc="left", fontweight="bold", pad=14)
    for ax in (a, b):
        ax.grid(axis="x", color="#E4E7EC", linewidth=.8)
        ax.set_axisbelow(True)
        ax.tick_params(axis="both", length=0)
    fig.savefig(OUT, dpi=180, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    main()
