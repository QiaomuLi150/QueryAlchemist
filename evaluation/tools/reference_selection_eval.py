"""Out-of-sample evaluation of experience-reference selection on EXPOSED development material (no model, no database, no sealed asset).

Labels come from the construction assets themselves, never from this code's own retrieval:
  recipes    a message's relevant recipe is the one of its topic. Recipes are rebuilt from HALF of each topic's construction scenarios (even positions) and tested on the other half, so the
             test message was not used to build its recipe ("covered topic"). The same test messages are then run with the topic's recipe REMOVED ("uncovered topic"): any recipe offered
             there is a neighbouring-topic misdirection.
  playbooks  a message's relevant playbook is the one of its primary scenario type. Playbooks are rebuilt from the topics of the other fold (two-fold by topic) and tested on the held-out
             topics' first messages.
  patterns   a Dataset A question's relevant pattern family is its intent; questions that were NOT chosen as representatives of their pattern are the test set (a sample per pattern).
  controls   twelve off-domain modelling requests written for this evaluation (not taken from any evaluation set): no recipe or pattern about consumer credit applies; any offer is
             reported with the terms that carried it.
Reported per policy: relevant precision, relevant coverage, abstention, uncovered-topic false-offer rate, neighbouring-topic misdirection (a recipe of ANOTHER topic offered although the
topic's own recipe exists), rendered reference tokens, retrieval latency.

    QA_ORIGINAL_ASSETS_DIR=... python evaluation/tools/reference_selection_eval.py --out FILE.json"""
from __future__ import annotations

import argparse
import collections
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from nl2sql.knowledge.construct import corpus as C                                  # noqa: E402
from nl2sql.knowledge.construct import recipes as R                                 # noqa: E402
from nl2sql.knowledge.construct import sqlstruct as S                               # noqa: E402
from nl2sql.knowledge.repository import KnowledgeRepository, grounded               # noqa: E402
from nl2sql.knowledge.service import FROZEN_7249200, FUNCTION_WORDS, GENERIC_TERMS, ReferencePolicy, choose, render, search_references  # noqa: E402
from nl2sql.retrieval.context import default_counter                                 # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]

CONTROLS = [
    "Analyze and predict customer churn for our streaming subscriptions across regions.",
    "Help me forecast weekly demand for each warehouse across all product categories.",
    "Build a dataset to predict equipment failure for each turbine in the wind farm.",
    "I want to analyze employee attrition across departments and predict who will leave.",
    "Create a model dataset for predicting patient readmission across hospitals.",
    "Analyze website conversion for each campaign and predict next month's sign-ups.",
    "We need to predict crop yield per field across seasons.",
    "Compare delivery times across carriers and predict late shipments.",
    "Analyze energy consumption per household and predict peak load.",
    "Build features for predicting student dropout across schools.",
    "Predict ticket resolution time for each support agent across queues.",
    "Analyze and compare sales across stores for each quarter.",
]


# Covered-topic requests in plain analyst wording, written for this evaluation (not taken from any evaluation set and not generated from the recipes): wording the construction scenarios did not use.
PARAPHRASES = [
    ("mortgage_ltv", "We want to find mortgage borrowers who owe more than their home is worth now, and build a dataset to track that."),
    ("delinquency_cure", "Which delinquent accounts eventually get back to current, and how quickly? I'd like to model who cures."),
    ("collections_triage", "Help me rank open collection cases so agents call the most recoverable people first."),
    ("fraud_screening", "I need a dataset to flag credit applications that look fraudulent at screening time."),
    ("identity_review", "We want to model which consumers fail identity verification and need a manual review."),
    ("dispute_resolution", "Look at consumer disputes: how they get resolved and how long the investigations take."),
    ("employment_stability", "Build a view of how stable people's jobs and earnings are over time."),
    ("cash_flow_liquidity", "I want features describing how much cash people keep in their bank accounts and how they spend it."),
    ("household_finances", "How are people in the same household financially connected? Can we group them for exposure?"),
    ("minimum_due", "Are customers paying at least the minimum due each cycle? Set up a dataset on that."),
    ("payment_reliability", "Create a dataset on whether borrowers pay on time, and how late they are when they don't."),
    ("application_funnel", "Where do applicants drop out between starting an application and getting a decision, by acquisition channel?"),
    ("underwriting_decisions", "Study how approval and decline decisions on applications vary by product."),
    ("telecom_arrears", "Look at phone customers who fall behind on their telecom bills."),
    ("utility_late_payments", "Look at utility customers with late bills or service disconnections."),
    ("auto_collateral", "How does the value of cars backing auto loans fall over time compared with what is still owed?"),
    ("shared_account_liability", "For joint accounts, who is liable and how is ownership split between the holders?"),
    ("tradeline_status", "I want to see how the status of credit accounts changes over time, such as open to closed or charged off."),
    ("exposure_at_default", "Estimate how much we would stand to lose if a borrower defaulted today: the exposure at default."),
    ("report_provenance", "Where does the reported tradeline data come from? I mean which batches and lineage events."),
]


class _Scope:
    """Everything available: the evaluation measures selection, not authorisation (grounding is tested elsewhere)."""
    def __init__(self, meta):
        self.columns = {t["table_id"]: frozenset(c["name"] for c in t["columns"]) for t in meta["tables"]}
        self.known_ids = frozenset(self.columns)


def _g(entry, scope):
    return grounded(entry, scope, None)


def policies() -> dict:
    """The candidate policies. `frozen` is the independently evaluated 7249200 behaviour."""
    P = ReferencePolicy
    out = {"frozen_7249200": FROZEN_7249200}
    for ig_name, ig in (("fn", FUNCTION_WORDS), ("fn+filler", GENERIC_TERMS)):
        for pf in (4.0, 6.0, 8.0, 10.0, 12.0):
            for pt in (1, 2, 3):
                out[f"{ig_name}|pb{pf:g}/t{pt}"] = P(min_score=(("recipe", 18.0), ("playbook", pf), ("pattern", 12.0)), min_terms=(("recipe", 1), ("playbook", pt), ("pattern", 1)), ignore_terms=ig, ignore_kinds=("recipe", "playbook"), name=f"{ig_name}|pb{pf:g}/t{pt}")
    return out


def _recipe_policies(base: ReferencePolicy) -> dict:
    out = {}
    for floor in (14.0, 18.0, 22.0, 26.0):
        for margin in (1.2, 1.3, 1.4, 1.6):
            out[(floor, margin)] = ReferencePolicy(min_score=(("recipe", floor), ("playbook", base.floor("playbook")), ("pattern", base.floor("pattern"))), recipe_margin=margin, min_terms=base.min_terms,
                                                  ignore_terms=base.ignore_terms, ignore_kinds=base.ignore_kinds, name=f"recipe{floor:g}/{margin:g}")
    return out


def _search(repo, msg, pol, kinds):
    t0 = time.perf_counter()
    found = search_references(repo, msg, pol, kinds)
    chosen, trace = choose(found, pol)
    return chosen, (time.perf_counter() - t0) * 1000, found


def _pct(xs, q):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))], 2) if xs else 0.0


def build_material(assets_dir=None):
    a = C.load_assets(assets_dir)
    meta = json.loads((REPO_ROOT / "nl2sql" / "original_db" / "data" / "catalog_metadata.json").read_text())
    fk = S.FkIndex(meta)
    B, Cc = a["B"], a["C"]
    shipped = KnowledgeRepository.load()
    base = [e for e in shipped.entries() if e["kind"] in ("pattern", "template")]
    # recipes: even positions of each topic train, odd test
    by_topic = collections.defaultdict(list)
    for s in B + Cc:
        by_topic[s["topic_id"]].append(s)
    train, test = [], []
    for t, ss in by_topic.items():
        for i, s in enumerate(sorted(ss, key=lambda x: x["scenario_id"])):
            (train if i % 2 == 0 else test).append(s)
    trainB, trainC = [s for s in train if s["scenario_id"][0] == "B"], [s for s in train if s["scenario_id"][0] == "C"]
    recipes_half = R.build_recipes(trainB, trainC, fk, meta)
    # playbooks: two-fold by topic
    topics = sorted(by_topic)
    fold = {t: i % 2 for i, t in enumerate(topics)}
    pbooks = {}
    for f in (0, 1):
        tr = [s for s in B + Cc if fold[s["topic_id"]] != f]
        pbooks[f] = R.build_playbooks([s for s in tr if s["scenario_id"][0] == "B"], [s for s in tr if s["scenario_id"][0] == "C"])
    return {"meta": meta, "fk": fk, "assets": a, "base": base, "recipes_half": recipes_half, "test": test, "fold": fold, "playbooks": pbooks, "by_topic": by_topic, "shipped": shipped}


def evaluate(mat: dict, pol_name: str, pol: ReferencePolicy, recipe_pol: ReferencePolicy | None = None, a_sample: list | None = None) -> dict:
    rp = recipe_pol or pol
    scope = _Scope(mat["meta"])
    # ---- recipes (covered / uncovered)
    repo_cov = KnowledgeRepository(mat["base"] + mat["recipes_half"], {})
    if "unc_repos" not in mat:
        mat["unc_repos"] = {t: KnowledgeRepository(mat["base"] + [e for e in mat["recipes_half"] if e["family"] != t], {}) for t in mat["by_topic"]}
        mat["shipped_unc"] = {t: KnowledgeRepository([e for e in mat["shipped"].entries() if not (e["kind"] == "recipe" and e["family"] == t)], {}) for t in mat["by_topic"]}
    cov = wrong = abst = 0
    lat, toks = [], []
    loto = 0
    unc_by_topic = collections.Counter()
    for s in mat["test"]:
        msg = s["initial_user_message"]
        ch, ms, _ = _search(repo_cov, msg, rp, ("recipe",))
        lat.append(ms)
        rec = [h for h in ch if h.entry["kind"] == "recipe"]
        if not rec:
            abst += 1
        elif rec[0].entry["family"] == s["topic_id"]:
            cov += 1
            toks.append(default_counter(render(rec[0].entry, _g(rec[0].entry, scope))))
        else:
            wrong += 1
        # the same message with its topic's recipe removed
        ch2, _, _ = _search(mat["unc_repos"][s["topic_id"]], msg, rp, ("recipe",))
        if any(h.entry["kind"] == "recipe" for h in ch2):
            loto += 1
            unc_by_topic[s["topic_id"]] += 1
    n = len(mat["test"])
    recipe = {"messages": n, "covered_offered_own": cov, "coverage": round(cov / n, 3), "abstained": abst, "abstention_rate": round(abst / n, 3), "misdirected_to_other_topic_when_own_exists": wrong,
              "misdirection_rate": round(wrong / n, 3), "precision_when_offered": round(cov / max(1, cov + wrong), 3), "uncovered_false_offer": loto, "uncovered_false_offer_rate": round(loto / n, 3),
              "tokens_mean": round(statistics.mean(toks), 1) if toks else 0, "latency_ms_p50": _pct(lat, .5), "latency_ms_p95": _pct(lat, .95)}
    # ---- covered-topic paraphrases (shipped recipes, wording not used at construction) and the same with the recipe removed
    pc = pw = pa = pu = 0
    for t, msg in PARAPHRASES:
        ch, _, _ = _search(mat["shipped"], msg, rp, ("recipe",))
        r = [h for h in ch if h.entry["kind"] == "recipe"]
        if not r:
            pa += 1
        elif r[0].entry["family"] == t:
            pc += 1
        else:
            pw += 1
        ch2, _, _ = _search(mat["shipped_unc"][t], msg, rp, ("recipe",))
        pu += any(h.entry["kind"] == "recipe" for h in ch2)
    paraphrase = {"requests": len(PARAPHRASES), "offered_own": pc, "coverage": round(pc / len(PARAPHRASES), 3), "withheld": pa, "offered_other_topic": pw, "uncovered_false_offer": pu}
    # ---- playbooks (held-out topics)
    pb = {"offered": 0, "correct": 0, "n": 0, "tokens": [], "lat": []}
    for f in (0, 1):
        repo = KnowledgeRepository(mat["base"] + mat["playbooks"][f], {})
        for s in [x for ss in mat["by_topic"].values() for x in ss if mat["fold"][x["topic_id"]] == f]:
            ch, ms, _ = _search(repo, s["initial_user_message"], pol, ("playbook",))
            pb["lat"].append(ms)
            pb["n"] += 1
            p = [h for h in ch if h.entry["kind"] == "playbook"]
            if p:
                pb["offered"] += 1
                if p[0].entry["family"] == s["primary_scenario_type"]:
                    pb["correct"] += 1
                    pb["tokens"].append(default_counter(render(p[0].entry, _g(p[0].entry, scope))))
    playbook = {"messages": pb["n"], "offered": pb["offered"], "correct": pb["correct"], "precision_when_offered": round(pb["correct"] / max(1, pb["offered"]), 3), "coverage": round(pb["correct"] / pb["n"], 3),
                "abstention_rate": round(1 - pb["offered"] / pb["n"], 3), "tokens_mean": round(statistics.mean(pb["tokens"]), 1) if pb["tokens"] else 0, "latency_ms_p50": _pct(pb["lat"], .5), "latency_ms_p95": _pct(pb["lat"], .95)}
    # ---- patterns (held-out Dataset A wordings)
    pat = {"n": 0, "offered": 0, "correct": 0, "tokens": [], "lat": []}
    repo_p = KnowledgeRepository(mat["base"], {})
    for q, intent in a_sample or []:
        ch, ms, _ = _search(repo_p, q, pol, ("pattern",))
        pat["lat"].append(ms)
        pat["n"] += 1
        p = [h for h in ch if h.entry["kind"] == "pattern"]
        if p:
            pat["offered"] += 1
            if p[0].entry["family"] == intent:
                pat["correct"] += 1
                pat["tokens"].append(default_counter(render(p[0].entry, _g(p[0].entry, scope))))
    pattern = {"questions": pat["n"], "offered": pat["offered"], "correct_family": pat["correct"], "precision_when_offered": round(pat["correct"] / max(1, pat["offered"]), 3), "coverage": round(pat["correct"] / max(1, pat["n"]), 3),
               "abstention_rate": round(1 - pat["offered"] / max(1, pat["n"]), 3), "tokens_mean": round(statistics.mean(pat["tokens"]), 1) if pat["tokens"] else 0, "latency_ms_p95": _pct(pat["lat"], .95)}
    # ---- off-domain controls (shipped pack: every entry present)
    ctrl = []
    for m in CONTROLS:
        ch, _, found = _search(mat["shipped"], m, pol, ("recipe", "playbook", "pattern"))
        ctrl.append({"message": m, "offered": [{"id": h.entry["id"], "kind": h.entry["kind"], "score": h.score, "terms": list(h.matched)} for h in ch]})
    controls = {"requests": len(CONTROLS), "with_any_offer": sum(1 for c in ctrl if c["offered"]), "with_playbook": sum(1 for c in ctrl if any(o["kind"] == "playbook" for o in c["offered"])),
                "with_recipe": sum(1 for c in ctrl if any(o["kind"] == "recipe" for o in c["offered"])), "with_pattern": sum(1 for c in ctrl if any(o["kind"] == "pattern" for o in c["offered"])), "detail": ctrl}
    return {"policy": pol_name, "recipe": recipe, "recipe_paraphrase": paraphrase, "playbook": playbook, "pattern": pattern, "off_domain_controls": controls}


def a_sample(mat, per_pattern=12):
    recs = C.analyse_corpus(mat["assets"]["A"], mat["fk"])
    reps = C.select_representatives(recs)
    repids = {r["id"] for v in reps.values() for r in v}
    by = collections.defaultdict(list)
    for r in recs:
        if r["f"].ok and r["id"] not in repids:
            by[C.pattern_id(r["pattern"])].append(r)
    out = []
    for pid in sorted(by):
        for r in sorted(by[pid], key=lambda x: C.spread(x["id"]))[:per_pattern]:
            out.append((r["question"], r["intent"]))
    return out


def sweeps(mat: dict, sample: list) -> dict:
    """The three calibration sweeps behind the selected policy, compact (no per-request detail)."""
    P = ReferencePolicy
    out = {"playbook": [], "recipe": [], "pattern": []}
    for ig_name, ig in (("none", frozenset()), ("function_words", FUNCTION_WORDS), ("function_words+request_filler", GENERIC_TERMS)):
        for floor in (4.0, 6.0, 8.0, 10.0, 12.0):
            for mt in (1, 2, 3):
                pol = P(min_score=(("recipe", 18.0), ("playbook", floor), ("pattern", 18.0)), min_terms=(("recipe", 1), ("playbook", mt), ("pattern", 1)), ignore_terms=ig, ignore_kinds=("playbook",))
                r = evaluate(mat, "x", pol, a_sample=[])
                out["playbook"].append({"ignored": ig_name, "floor": floor, "min_terms": mt, **{k: r["playbook"][k] for k in ("precision_when_offered", "coverage", "abstention_rate")}, "off_domain_requests_with_a_playbook": r["off_domain_controls"]["with_playbook"]})
    for ig_name, ig in (("none", frozenset()), ("function_words", FUNCTION_WORDS)):
        for floor in (12.0, 14.0, 16.0, 18.0, 22.0):
            for margin in (1.0, 1.15, 1.25, 1.4, 1.6):
                pol = P(min_score=(("recipe", floor), ("playbook", 10.0), ("pattern", 18.0)), recipe_margin=margin, ignore_terms=ig, ignore_kinds=("recipe",))
                r = evaluate(mat, "x", pol, a_sample=[])
                rc, pa = r["recipe"], r["recipe_paraphrase"]
                out["recipe"].append({"ignored": ig_name, "floor": floor, "margin": margin, "half_split_coverage": rc["coverage"], "half_split_abstention": rc["abstention_rate"], "half_split_misdirection": rc["misdirection_rate"],
                                      "uncovered_false_offer_rate": rc["uncovered_false_offer_rate"], "paraphrase_offered_own": f"{pa['offered_own']}/{pa['requests']}", "paraphrase_offered_other_topic": pa["offered_other_topic"],
                                      "paraphrase_uncovered_false_offers": pa["uncovered_false_offer"]})
    for ig_name, ig in (("none", frozenset()), ("function_words", FUNCTION_WORDS)):
        for floor in (6.0, 8.0, 10.0, 12.0, 14.0, 16.0, 18.0, 20.0, 24.0):
            pol = P(min_score=(("recipe", 18.0), ("playbook", 10.0), ("pattern", floor)), ignore_terms=ig, ignore_kinds=("pattern",))
            r = evaluate(mat, "x", pol, a_sample=sample)
            out["pattern"].append({"ignored": ig_name, "floor": floor, **{k: r["pattern"][k] for k in ("precision_when_offered", "coverage", "abstention_rate", "tokens_mean")}, "off_domain_requests_with_a_pattern": r["off_domain_controls"]["with_pattern"]})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--grid", action="store_true", help="evaluate every candidate policy (slow); default evaluates the named policies")
    ap.add_argument("--policies", default="frozen_7249200,selected")
    ap.add_argument("--sweeps", default="", help="also write the compact calibration sweeps to this file")
    a = ap.parse_args(argv)
    mat = build_material()
    sample = a_sample(mat)
    pols = policies()
    from nl2sql.knowledge import service as SV
    pols["selected"] = SV.POLICY
    names = list(pols) if a.grid else a.policies.split(",")
    res = {"material": {"recipe_test_messages": len(mat["test"]), "recipes_built_from_half_of_each_topic": len(mat["recipes_half"]), "playbook_types": 12, "pattern_questions": len(sample),
                        "controls": len(CONTROLS), "note": "all material is exposed construction material (development and validation splits); nothing reserved is read"}, "results": []}
    for n in names:
        res["results"].append(evaluate(mat, n, pols[n], a_sample=sample))
        r = res["results"][-1]
        print(n, "| recipe cov", r["recipe"]["coverage"], "mis", r["recipe"]["misdirection_rate"], "unc", r["recipe"]["uncovered_false_offer_rate"], "| para", r["recipe_paraphrase"]["offered_own"], "/", r["recipe_paraphrase"]["requests"], "wrong", r["recipe_paraphrase"]["offered_other_topic"], "unc", r["recipe_paraphrase"]["uncovered_false_offer"], "| pb prec", r["playbook"]["precision_when_offered"], "cov", r["playbook"]["coverage"], "abst", r["playbook"]["abstention_rate"],
              "| pat prec", r["pattern"]["precision_when_offered"], "cov", r["pattern"]["coverage"], "| ctrl", r["off_domain_controls"]["with_playbook"], r["off_domain_controls"]["with_recipe"], r["off_domain_controls"]["with_pattern"], flush=True)
    Path(a.out).write_text(json.dumps(res, indent=1))
    if a.sweeps:
        Path(a.sweeps).write_text(json.dumps({"material": res["material"], **sweeps(mat, sample)}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
