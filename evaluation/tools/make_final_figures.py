"""Figures of the final system-design package, drawn ONLY from shipped files: the knowledge pack and its corpus report, the aggregate live receipt, the retrieval diagnostics,
the transcribed recovery-stage summaries, and (when supplied) the independent evaluation's aggregate receipts. A figure whose evidence is not available is drawn as an explicit
PENDING placeholder; nothing is estimated or simulated.

    python evaluation/tools/make_final_figures.py [--out figures/final]          (matplotlib >= 3.5; Python >= 3.9; no repository imports)

Independent-evaluation receipts, when available, go to evaluation/receipts/independent/<figure>.json with the generic schema
    {"title": str, "xlabel": str, "ylabel": str, "kind": "bar" | "line", "series": [{"label": str, "x": [...], "y": [...]}], "source": str, "yscale": "log" (optional)}
and replace the corresponding placeholder."""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import matplotlib
import matplotlib.ticker

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "nl2sql/knowledge/data"
REC = ROOT / "evaluation/receipts/final_milestone"
IND = ROOT / "evaluation/receipts/independent"
COL = {"analyst": "#6b7280", "model": "#d27b00", "code": "#257de0", "offline": "#00a37f", "store": "#7c3aed", "pending": "#9ca3af", "D0": "#9ca3af", "D1": "#257de0", "D2": "#00a37f"}
plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False, "figure.dpi": 150})


def save(fig, out, name, tight=True):
    if tight:
        fig.tight_layout()
    for ext in ("png", "svg"):
        fig.savefig(out / f"{name}.{ext}", bbox_inches="tight")
    plt.close(fig)
    return name


def placeholder(out, name, title, needs):
    rec = IND / f"{name}.json"
    if rec.exists():
        import textwrap
        d = json.loads(rec.read_text())
        pal = ["#9ca3af", "#257de0", "#00a37f", "#d27b00"]
        fig, ax = plt.subplots(figsize=(7.2, 4.0))
        ser = d["series"]
        if d.get("kind") == "line":
            allx = sorted({x for s_ in ser for x in s_["x"]})
            for i, s_ in enumerate(ser):
                ax.plot(s_["x"], s_["y"], marker="o", ms=4, lw=1.6, color=pal[(i + 1) % len(pal)], label=s_["label"])
                if len(s_["x"]) <= 4:
                    for x, y in zip(s_["x"], s_["y"]):
                        ax.annotate(f"{y:g}", (x, y), textcoords="offset points", xytext=(0, 6), ha="center", fontsize=7)
            if len(allx) <= 6:
                ax.set_xticks(allx)
                ax.set_xticklabels([f"{x:,}" if isinstance(x, int) and x >= 1000 else f"{x:g}" for x in allx])
            if len(allx) > 2 and max(allx) / max(min(allx), 1e-9) >= 20:
                ax.set_xscale("log")
                ax.set_xticks(allx)
                ax.set_xticklabels([f"{x:,}" for x in allx])
                ax.minorticks_off()
        else:
            xs = ser[0]["x"]
            w = 0.8 / len(ser)
            for i, s_ in enumerate(ser):
                pos = [j + (i - (len(ser) - 1) / 2) * w for j in range(len(xs))]
                bars = ax.bar(pos, s_["y"], width=w * 0.92, color=pal[(i + (1 if len(ser) == 1 else 0)) % len(pal)], label=s_["label"])
                for b, y in zip(bars, s_["y"]):
                    ax.annotate(f"{y:g}", (b.get_x() + b.get_width() / 2, y), textcoords="offset points", xytext=(0, 2), ha="center", fontsize=7)
            ax.set_xticks(range(len(xs)))
            ax.set_xticklabels(xs, fontsize=7.5, rotation=0 if len(xs) <= 4 else 12, ha="center" if len(xs) <= 4 else "right")
            if all(float(y).is_integer() for s_ in ser for y in s_["y"]):
                ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True))
        ax.set_title("\n".join(textwrap.wrap(d["title"], 70)), fontsize=9)
        ax.set_xlabel(d["xlabel"]); ax.set_ylabel(d["ylabel"])
        if len(ser) > 1 or d.get("kind") == "line":
            ax.legend(frameon=False, fontsize=8)
        if d.get("yscale") == "log":
            ax.set_yscale("log")
        fig.text(0.01, 0.005, "\n".join(textwrap.wrap("Source: " + d.get("source", "independent evaluation"), 130)), fontsize=6.5, color="#555")
        fig.subplots_adjust(bottom=0.27, top=0.88, left=0.10, right=0.97)
        return save(fig, out, name, tight=False)
    fig, ax = plt.subplots(figsize=(6.4, 2.6))
    ax.axis("off")
    ax.add_patch(FancyBboxPatch((0.02, 0.08), 0.96, 0.84, boxstyle="round,pad=0.02", fc="#f3f4f6", ec=COL["pending"], ls="--", transform=ax.transAxes))
    ax.text(0.5, 0.66, f"PENDING: {title}", ha="center", va="center", fontsize=11, weight="bold", color="#374151", transform=ax.transAxes)
    ax.text(0.5, 0.36, "No value is shown until the independent evaluation supplies aggregate evidence.\nNeeds: " + needs, ha="center", va="center", fontsize=8, color="#4b5563", transform=ax.transAxes)
    return save(fig, out, name)


def box(ax, x, y, w, h, text, who, fs=7.5):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.01,rounding_size=0.015", fc=COL[who] + "22", ec=COL[who], lw=1.2))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs, wrap=True)


def arrow(ax, x1, y1, x2, y2, label=""):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1), arrowprops=dict(arrowstyle="->", color="#374151", lw=0.9))
    if label:
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + 0.012, label, fontsize=6.5, ha="center", color="#374151")


def architecture(out):
    fig, ax = plt.subplots(figsize=(11, 6.4))
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    ax.text(0.01, 0.97, "QueryAlchemist: offline knowledge construction and online consultation (design diagram, no measurement)", fontsize=10, weight="bold")
    # offline lane
    ax.text(0.01, 0.90, "OFFLINE (no model)", fontsize=8, weight="bold", color=COL["offline"])
    for i, (t) in enumerate(["Original 100-table DB\n+ Datasets A, B, C\n(construction splits)", "Structural analysis\nexact / concrete /\nabstract signatures", "Patterns and\nrepresentatives",
                             "Independent verification\noracle, 4 data conditions,\nparameters, mutants", "Recipes and playbooks\n(recurrence filter,\ncatalogue-checked)", "Hash-checked pack\n192 entries, read-only\n(no signature)"]):
        box(ax, 0.01 + i * 0.165, 0.76, 0.15, 0.11, t, "offline")
        if i:
            arrow(ax, 0.01 + i * 0.165 - 0.015, 0.815, 0.01 + i * 0.165, 0.815)
    # online lane
    ax.text(0.01, 0.68, "ONLINE (one turn, 240 s deadline, 4 model calls, 6 retrieval operations, 1 repair)", fontsize=8, weight="bold", color=COL["code"])
    box(ax, 0.01, 0.52, 0.11, 0.12, "Analyst\nmessage", "analyst")
    box(ax, 0.15, 0.52, 0.14, 0.12, "Catalogue and\nauthorisation refresh", "code")
    box(ax, 0.32, 0.57, 0.15, 0.08, "Schema RAG (BM25,\nprogressive)", "code")
    box(ax, 0.32, 0.47, 0.15, 0.08, "Experience RAG\n(<=1 recipe/playbook/pattern)", "code")
    box(ax, 0.50, 0.52, 0.14, 0.12, "PK/FK graph:\nexpansion check,\njoin paths, feasibility", "code")
    box(ax, 0.67, 0.52, 0.14, 0.12, "ONE typed decision\nreply ask retrieve\nrecommend specify extract\nlookup guide profile", "model", 6.8)
    box(ax, 0.84, 0.52, 0.15, 0.12, "Versioned workspace\nobjective, spec, evidence,\nfeasibility, assumptions", "store", 6.8)
    for a, b in [(0.12, 0.15), (0.29, 0.32), (0.47, 0.50), (0.64, 0.67), (0.81, 0.84)]:
        arrow(ax, a, 0.58, b, 0.58)
    arrow(ax, 0.86, 0.76, 0.40, 0.55, "read-only")
    # execution lane
    ax.text(0.01, 0.40, "GOVERNED EXECUTION", fontsize=8, weight="bold", color=COL["code"])
    steps = [("Verified template?\nL1 exact / L2 typed\n(analyst's own words)", "code"), ("Model writes SQL\n(L0 / L3 with patterns)", "model"), ("Static checks +\ngateway dry run\n(1 repair)", "code"),
             ("NEW approval\nbound to SQL, schema,\nprincipal, session, spec", "analyst"), ("Read-only execution\nrow cap, statement\ntimeout", "code"), ("Per-property\nverification,\nexport, guidance", "code")]
    for i, (t, who) in enumerate(steps):
        box(ax, 0.01 + i * 0.165, 0.22, 0.15, 0.13, t, who, 6.8)
        if i:
            arrow(ax, 0.01 + i * 0.165 - 0.015, 0.285, 0.01 + i * 0.165, 0.285)
    arrow(ax, 0.74, 0.52, 0.08, 0.35, "lookup / extract")
    # legend
    for i, (k, lab) in enumerate([("analyst", "analyst decides"), ("model", "language model proposes"), ("code", "deterministic code"), ("store", "state"), ("offline", "offline authority")]):
        box(ax, 0.01 + i * 0.2, 0.04, 0.17, 0.06, lab, k)
    return save(fig, out, "fig_f1_architecture")


def sequence(out):
    actors = ["Analyst", "Controller", "Schema RAG", "Experience RAG", "PK/FK graph", "Model", "Gateway / DB"]
    msgs = [(0, 1, "objective (turn starts: deadline)"), (1, 2, "gather(objective, spec tables)"), (1, 3, "retrieve(objective + spec words)"), (3, 1, "grounded refs + expansion candidates"),
            (1, 4, "connect(candidates, anchors)?"), (4, 1, "accepted / rejected with reasons"), (1, 5, "decide(context pack, refs, state)"), (5, 1, "specify(spec, proceed=true)"),
            (1, 4, "assess feasibility (graph, scope)"), (1, 3, "verified template for the analyst's words?"), (3, 1, "miss -> generate"), (1, 5, "write SQL (pack + patterns)"),
            (1, 6, "static checks + dry run; submit"), (6, 0, "statement shown: approve exactly this?"), (0, 6, "approve (new, single use)"), (6, 1, "rows (read-only, timeout)"), (1, 0, "per-property report, export, guidance")]
    fig, ax = plt.subplots(figsize=(10, 6.6))
    ax.axis("off")
    xs = [0.06 + i * 0.145 for i in range(len(actors))]
    for x, a in zip(xs, actors):
        ax.text(x, 0.98, a, ha="center", fontsize=8, weight="bold")
        ax.plot([x, x], [0.02, 0.95], color="#d1d5db", lw=0.8)
    for k, (a, b, t) in enumerate(msgs):
        y = 0.92 - k * 0.053
        ax.annotate("", xy=(xs[b], y), xytext=(xs[a], y), arrowprops=dict(arrowstyle="->", lw=0.8, color=COL["model"] if 5 in (a, b) else COL["analyst"] if 0 in (a, b) else COL["code"]))
        ax.text((xs[a] + xs[b]) / 2, y + 0.008, t, ha="center", fontsize=6.4)
    ax.set_title("A fully specified dataset request (sequence; no measurement). Orange: model; grey: analyst; blue: deterministic code", fontsize=8.5)
    return save(fig, out, "fig_f2_consultation_sequence")


def compression(out):
    rep = json.loads((PACK / "CORPUS_REPORT.json").read_text())
    c = rep["corpus"]
    cases = c["dataset_a_cases"] + c["dataset_b_construction_scenarios"] + c["dataset_c_construction_scenarios"]
    st, ex, kinds = rep["structure"], rep["executable"], rep["retained"]["by_type_kind"]
    stages = [("construction cases", cases), ("distinct concrete\nsignatures (A)", st["distinct_concrete_signatures"]), ("abstract signatures", st["distinct_abstract_signatures"]),
              ("representatives", rep["selection"]["representatives"]), ("patterns", st["distinct_patterns"]), ("templates verified", ex["attempted"]), ("templates accepted", ex["accepted"])]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.6), gridspec_kw={"width_ratios": [2.2, 1]})
    a1.barh([s for s, _ in stages][::-1], [v for _, v in stages][::-1], color=COL["offline"])
    a1.set_xscale("log")
    for i, (_, v) in enumerate(stages[::-1]):
        a1.text(v * 1.08, i, f"{v:,}", va="center", fontsize=7)
    a1.set_title("Knowledge construction (log scale; counts, not quality)")
    labels = ["patterns", "templates", "recipes", "playbooks"]
    vals = [kinds["A/pattern"], kinds["A/template"], kinds["B/recipe"], kinds["C/playbook"]]
    a2.bar(labels, vals, color=[COL["offline"], COL["code"], COL["store"], COL["model"]])
    for i, v in enumerate(vals):
        a2.text(i, v + 1, str(v), ha="center", fontsize=8)
    a2.set_title(f"{sum(vals)} retained entries, {rep['retained']['index_bytes'] // 1000} KB")
    fig.text(0.01, 0.0, f"Source: nl2sql/knowledge/data/CORPUS_REPORT.json. {rep['coverage']['cases_equal_to_an_accepted_template_by_concrete_signature']}/10,000 statements equal a template up to literals: corpus membership, not a workload hit rate.", fontsize=6.5, color="#555")
    return save(fig, out, "fig_f3_knowledge_compression")


def retrieval_context(out):
    s = json.loads((REC / "recovery_stage_summaries.json").read_text())
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.4))
    r = s["retrieval_recall"]
    a1.barh([x["workload"] for x in r][::-1], [x["value"] for x in r][::-1], color=COL["code"])
    for i, x in enumerate(r[::-1]):
        a1.text(x["value"] + 1, i, f"{x['value']}%", va="center", fontsize=7)
    a1.set_xlim(0, 115); a1.set_title("Schema retrieval (offline, Stage 1-2 measurements)")
    cc = s["context_cost"]
    a2.bar(["retrieval-first\nbudget", "whole catalogue\n(same format)"], [cc["budget_tokens"], cc["full_catalogue_tokens"]], color=[COL["code"], COL["pending"]])
    a2.set_ylabel("tokens (catalogue part of one request)"); a2.set_title("Context cost")
    fig.text(0.01, 0.0, "Source: evaluation/receipts/final_milestone/recovery_stage_summaries.json (transcribed from docs/RETRIEVAL_FIRST_CONTEXT.md, docs/CONSULTATION.md, docs/LIVE_QUALIFICATION_STAGE3A.md).", fontsize=6.5, color="#555")
    return save(fig, out, "fig_f4_retrieval_context_cost")


def experience_strata(out):
    live = json.loads((REC / "live_qualification.json").read_text())
    rows = [r for r in live["phase_q_rows"]]
    scen = sorted({r["scenario"] for r in rows})
    fig, ax = plt.subplots(figsize=(9, 3.6))
    w = 0.38
    for j, arm in enumerate(("D0", "D1")):
        cov = [next(r["coverage_by_decision"] for r in rows if r["scenario"] == sc and r["arm"] == arm) for sc in scen]
        xs = [i + (j - 0.5) * w for i in range(len(scen))]
        ax.bar(xs, [c["last_decision"]["found"] / c["required"] for c in cov], w, color=COL[arm], label=arm + (" (schema RAG + graph)" if arm == "D0" else " (+ experience references)"))
        for x, c in zip(xs, cov):
            if c["first_decision"]["found"] != c["last_decision"]["found"]:
                ax.plot([x - w / 2, x + w / 2], [c["first_decision"]["found"] / c["required"]] * 2, color="#b91c1c", lw=1.5)
                ax.text(x, c["first_decision"]["found"] / c["required"] - 0.09, "first\ndecision", ha="center", fontsize=5.5, color="#b91c1c")
    for i, sc in enumerate(scen):
        r1 = next(r for r in rows if r["scenario"] == sc and r["arm"] == "D1")
        if any(x.startswith("KE-B-") for x in r1["references"]):
            ax.text(i + 0.19, 1.04, "neighbour\nrecipe", ha="center", fontsize=6, color="#b91c1c")
    ax.set_xticks(range(len(scen))); ax.set_xticklabels(scen, fontsize=7); ax.set_ylim(0, 1.2); ax.set_ylabel("share of required tables in context")
    ax.set_title("Out-of-coverage stratum (4 held-out topics, 8 scenarios, one run each): context of the last decision of each turn", fontsize=8.5)
    ax.legend(frameon=False, fontsize=7, loc="upper center", ncol=2, bbox_to_anchor=(0.5, -0.12))
    fig.text(0.01, 0.0, "Source: live_qualification.json. Red line: context of the first decision where it differs. Descriptive; no improvement demonstrated; in-coverage stratum PENDING.", fontsize=6.5, color="#555")
    return save(fig, out, "fig_f6_experience_by_stratum")


def mutants(out):
    pack = json.loads((PACK / "institutional_pack.json").read_text())["entries"]
    agg = defaultdict(lambda: [0, 0])
    for e in pack:
        if e["kind"] == "template":
            c = e["executable"]["verification"]["controls"]
            agg[e["family"]][0] += c["detected"]
            agg[e["family"]][1] += c["applicable"]
    fams = sorted(agg, key=lambda f: agg[f][0] / max(1, agg[f][1]))
    fig, ax = plt.subplots(figsize=(8, 5.2))
    ax.barh(fams, [agg[f][1] for f in fams], color="#e5e7eb", label="applicable mutants")
    ax.barh(fams, [agg[f][0] for f in fams], color=COL["offline"], label="detected")
    tot = (sum(v[0] for v in agg.values()), sum(v[1] for v in agg.values()))
    ax.set_title(f"Verification-stage mutant detection by family: {tot[0]} of {tot[1]} detected (66 templates)")
    ax.legend(frameon=False, fontsize=7); ax.tick_params(axis="y", labelsize=7)
    fig.text(0.01, 0.0, "Source: institutional_pack.json (executable.verification.controls). An undetected mutant returned the same result as the reference on all four data conditions.", fontsize=6.5, color="#555")
    return save(fig, out, "fig_f7_mutant_detection")


def reuse(out):
    live = json.loads((REC / "live_qualification.json").read_text())
    rows = live["phase_r_rows"]
    kinds = ["exact", "parameterised_number", "parameterised_category", "near_miss", "exact_repeat"]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.4))
    w = 0.38
    for j, arm in enumerate(("D1", "D2")):
        a1.bar([i + (j - 0.5) * w for i in range(len(kinds))], [next(r["model_calls"] for r in rows if r["kind"] == k and r["arm"] == arm) for k in kinds], w, color=COL[arm], label=arm)
        a2.bar([i + (j - 0.5) * w for i in range(len(kinds))], [next(r["tokens"] for r in rows if r["kind"] == k and r["arm"] == arm) for k in kinds], w, color=COL[arm], label=arm)
    for i, k in enumerate(kinds):
        r2 = next(r for r in rows if r["kind"] == k and r["arm"] == "D2")
        a1.text(i + 0.19, 2.15, r2["level"] or ("not delivered" if not r2["delivered"] else "miss"), ha="center", fontsize=6.5)
    for a, t in ((a1, "model calls per question"), (a2, "tokens per question")):
        a.set_xticks(range(len(kinds))); a.set_xticklabels([k.replace("parameterised_", "param. ").replace("_", " ") for k in kinds], fontsize=7); a.set_title(t); a.legend(frameon=False, fontsize=7)
    a1.set_ylim(0, 2.6)
    fig.text(0.01, 0.0, "Source: live_qualification.json. One run per cell; 0 false reuse observed; latency not compared (shared-server contention).", fontsize=6.5, color="#555")
    return save(fig, out, "fig_f8_verified_reuse")


def offer_rule(out):
    d = json.loads((REC / "experience_retrieval_diagnostics.json").read_text())
    fig, ax = plt.subplots(figsize=(6.2, 3.8))
    for floor in sorted({g["floor"] for g in d["offer_rule_grid"]}):
        g = [x for x in d["offer_rule_grid"] if x["floor"] == floor]
        ax.plot([x["neighbour_offered_when_own_absent"] / x["calibration_messages"] for x in g], [x["own_topic_offered"] / x["messages"] for x in g], marker="o", label=f"floor {floor}")
        for x in g:
            ax.text(x["neighbour_offered_when_own_absent"] / x["calibration_messages"] + 0.01, x["own_topic_offered"] / x["messages"], f"{x['margin']}", fontsize=6)
    ax.set_xlabel("neighbouring recipe offered when the own recipe is absent"); ax.set_ylabel("own-topic recipe offered")
    ax.set_title("Recipe offer rule (labels: margin); selected floor 18, margin 1.4")
    ax.legend(frameon=False, fontsize=7)
    fig.text(0.01, 0.0, "Source: experience_retrieval_diagnostics.json (construction messages of non-hold-out topics).", fontsize=6.5, color="#555")
    return save(fig, out, "fig_f5b_recipe_offer_rule")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "figures/final"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    made = [architecture(out), sequence(out), compression(out), retrieval_context(out), offer_rule(out), experience_strata(out), mutants(out), reuse(out)]
    made += [placeholder(out, "fig_f5_kg_ablation", "PK/FK graph ablation", "E5 aggregates: required-table and join-path coverage with and without graph grounding"),
             placeholder(out, "fig_f9_metadata_scaling", "metadata scalability", "retrieval quality and latency against catalogue size for the final candidate"),
             placeholder(out, "fig_f10_database_scaling", "database scalability on the original schema", "execution and verification time against row volume (v1.x results do not transfer)"),
             placeholder(out, "fig_f11_concurrency", "concurrency and latency of the final candidate", "throughput and p50/p95 latency against concurrent sessions"),
             placeholder(out, "fig_f12_quality_cost_latency", "quality, cost and latency comparison", "E1-E3 quality with calls, tokens and wall time per arm"),
             placeholder(out, "fig_f6b_experience_in_coverage", "experience contribution, in-coverage stratum", "E8 aggregates with the relevant recipe available"),
             placeholder(out, "fig_f13_confirmation_extraction", "confirmation of the corrected candidate: extraction", "aggregates of the independent confirmation"),
             placeholder(out, "fig_f14_confirmation_strict_kg", "confirmation: strict relationship diagnostic", "aggregates of the independent confirmation")]
    (out / "MANIFEST.json").write_text(json.dumps({"figures": made, "pending_are_placeholders": True}, indent=1) + "\n")
    print("\n".join(made))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
