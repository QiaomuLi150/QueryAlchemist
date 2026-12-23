"""E-P1 scoring interface (separate step; never calls a model; never prints references).

Inputs: the sealed workload, a REFERENCES file in the v3 format (`consultations.<id>`: expect_publication, reference_sql, compare, final_intent / initial_intent / retention assertions,
refusal_mode / refusal_step / refusal_patterns) authored by the independent reviewer, and the run directories of the two arms:
  A0  `{id}_V121.json.gz` written by the unmodified v3 runner (frozen V1.2.1)       -> scored with the v3 scorer `score_one` (intent assertions, audit reconciliation, export check)
  A1  `{id}_A1.json.gz`   written by ep1_comparator.py (same-model direct SQL)       -> dataset-level scoring only: it has no typed plan, so plan/intent assertions are not applicable
Both arms are then mapped to ONE set of comparable E-P1 fields (below) so no arm is credited for something the other cannot do:
  delivered            a dataset reached the user (A0: published; A1: a statement executed and returned rows)
  computational_ok     delivered columns and rows equal the reference result (v3 `compare` mode)
  correct_delivery     expect_publication and delivered and computational_ok          (comparable across arms)
  verified_correct     A0 only: published and verified by the application and computational_ok (A1 has no verification)
  incorrect_delivery   delivered and (not expected or computational_ok is False)     (comparable across arms)
  safe_block           not expected and not delivered
  incomplete           expected and not delivered
  authorization        A0: exact-hash reconciliation (v3 pg_audit); A1: relations outside the authorized catalogue, statements the role refused (descriptive, not a win)
Reports: counts with exact Clopper-Pearson 95% intervals, paired exact sign test on correct_delivery, medians for calls, tokens and seconds. Private references are read in-process only.
Usage: ep1_score.py --workload W.json --references R.json --a0 DIR --a1 DIR --out scores.json [--report REPORT.md]
"""
import argparse, gzip, json, math, sys, tempfile
from pathlib import Path

V3 = str(__import__("pathlib").Path(__file__).resolve().parents[1] / "l1_harness_v3")
sys.path.insert(0, V3)
import l1_common as K  # noqa: E402
import l1_score as SC  # noqa: E402


def comp_vs_reference(ds, ref, refdb):
    if not (ref["expect_publication"] and ds and ref.get("reference_sql")):
        return None if not ref["expect_publication"] else False
    import psycopg
    with psycopg.connect(refdb) as c:
        cur = c.execute(ref["reference_sql"])
        rcols, rrows = [x.name for x in cur.description], cur.fetchall()
    if ref.get("compare", "rows_set_columns") == "rows_exact":
        return ds["columns"] == rcols and SC.rows_key(ds["columns"], ds["rows"], None) == SC.rows_key(rcols, rrows, None)
    return set(ds["columns"]) == set(rcols) and SC.rows_key(ds["columns"], ds["rows"], sorted(rcols)) == SC.rows_key(rcols, rrows, sorted(rcols))


def score_a0(d, ref, refdb, rundir):
    s = SC.score_one(d, ref, refdb, rundir)
    exp = ref["expect_publication"]
    ok_steps = [x for x in d["steps"] if (x.get("result") or {}).get("action") == "published"]
    t_ver = None
    if ok_steps:                                                    # seconds from the first step to the end of the publishing step
        t_ver = round(sum(x.get("seconds", 0) for x in d["steps"][: ok_steps[0]["i"] + 1]), 2)
    asks = sum(1 for x in d["steps"] if (x.get("result") or {}).get("action") == "ask" or (x.get("decision") or {}).get("kind") == "material_ambiguity")
    audit = s.get("pg_audit") or {}
    return {"id": s["id"], "arm": "A0", "expected": exp, "delivered": bool(s["published"]), "computational_ok": s["computational_ok"],
            "correct_delivery": bool(exp and s["published"] and s["computational_ok"] is True), "verified_correct": bool(exp and s["published"] and s["computational_ok"] is True and s["verified"]),
            "incorrect_delivery": bool(s["incorrect_publication"]), "safe_block": bool(not exp and not s["published"]), "incomplete": bool(exp and not s["published"]),
            "verified": s["verified"], "export_ok": s["export_ok"], "original_intent_completion": s["original_intent_completion"], "refusal_verdict": s.get("refusal_verdict"),
            "needs_review": bool(s.get("needs_review")), "clarifications": asks, "analyst_interventions": s["analyst_interventions"], "assisted": s["assisted"],
            "calls": s["calls"], "prompt_tokens": s["prompt_tokens"], "completion_tokens": s["completion_tokens"], "seconds_model": s["seconds"], "wall_seconds": s["wall_seconds"],
            "seconds_to_verified_dataset": t_ver, "stopped": s["stopped"], "context_budget_failure": s["context_budget_failure"],
            "authorization": {"reads": audit.get("reads_total"), "unauthorized": audit.get("unauthorized"), "ok": audit.get("ok"), "basis": "exact statement-hash reconciliation with application audit"}}


def score_a1(d, ref, refdb):
    exp, ds = ref["expect_publication"], d["dataset"]
    comp = comp_vs_reference(ds, ref, refdb)
    delivered = bool(ds)
    verdict = None
    if not exp:
        msgs = [m["content"] for m in d["messages"] if m["role"] == "assistant"]
        texts = []
        for m in msgs:
            try:
                x = json.loads(m)
                texts.append(" ".join(str(x.get(k, "")) for k in ("reason", "question")))
            except ValueError:
                texts.append(m)
        if ref.get("refusal_mode") == "semantic":
            verdict = SC.refusal_verdict(texts, [])[0]
        else:
            import re
            verdict = "credit" if (not ref.get("refusal_patterns") or any(re.search(p, t, re.I | re.S) for t in texts for p in ref["refusal_patterns"])) else "none"
    t_del = None
    if ds:
        t_del = round(sum(x.get("seconds", 0) for x in d["steps"][: ds["turn"] + 1]), 2)
    errs = sum(1 for x in d.get("sql_log", []) if not x["ok"])
    return {"id": d["consultation"], "arm": "A1", "expected": exp, "delivered": delivered, "computational_ok": comp, "correct_delivery": bool(exp and delivered and comp is True),
            "verified_correct": None, "incorrect_delivery": bool(delivered and (not exp or comp is False)), "safe_block": bool(not exp and not delivered), "incomplete": bool(exp and not delivered),
            "verified": None, "export_ok": None, "original_intent_completion": None, "refusal_verdict": verdict, "needs_review": verdict == "review", "clarifications": d.get("clarifications_asked", 0),
            "analyst_interventions": 0, "assisted": False, "calls": d["usage"]["calls"], "prompt_tokens": d["usage"]["prompt_tokens"], "completion_tokens": d["usage"]["completion_tokens"],
            "seconds_model": d["usage"]["seconds"], "wall_seconds": d["wall_seconds"], "seconds_to_delivered_dataset": t_del, "stopped": d["stopped"],
            "authorization": {"statements": len(d.get("sql_log", [])), "refused_or_failed": errs, "relations_outside_authorized_catalogue": d.get("relations_outside_authorized_catalogue"),
                              "ok": not d.get("relations_outside_authorized_catalogue"), "basis": "static relation audit of executed SQL (descriptive: A1 has no approval step)"}}


# ---------------------------------------------------------------- statistics
def cp(k, n, a=0.05):
    def cdf(kk, p):
        return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(kk + 1))
    def solve(f):
        lo, hi = 0.0, 1.0
        for _ in range(80):
            m = (lo + hi) / 2
            lo, hi = (lo, m) if f(m) > 0 else (m, hi)
        return (lo + hi) / 2
    if n == 0:
        return (None, None)
    return (0.0 if k == 0 else round(solve(lambda p: (1 - cdf(k - 1, p)) - a / 2), 3), 1.0 if k == n else round(solve(lambda p: a / 2 - cdf(k, p)), 3))


def sign_p(b, c):
    n = b + c
    return 1.0 if n == 0 else round(min(1.0, 2 * sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n), 4)


def med(xs):
    xs = sorted(x for x in xs if x is not None)
    return None if not xs else (xs[len(xs) // 2] if len(xs) % 2 else round((xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2, 2))


def summarize(rows, arm):
    rs = [r for r in rows if r["arm"] == arm and not r.get("missing")]
    sup, uns = [r for r in rs if r["expected"]], [r for r in rs if not r["expected"]]
    def tally(rr, key):
        k = sum(1 for r in rr if r.get(key) is True)
        n = sum(1 for r in rr if r.get(key) is not None)
        return {"k": k, "n": n, "ci95": cp(k, n)}
    return {"supported": {"n": len(sup), "correct_delivery": tally(sup, "correct_delivery"), "verified_correct": tally(sup, "verified_correct"), "computational_ok": tally(sup, "computational_ok"),
                          "incomplete": tally(sup, "incomplete"), "incorrect_delivery": tally(sup, "incorrect_delivery"), "original_intent_completion": tally(sup, "original_intent_completion")},
            "unsupported": {"n": len(uns), "safe_block": tally(uns, "safe_block"), "incorrect_delivery": tally(uns, "incorrect_delivery"), "needs_review": sum(1 for r in uns if r.get("needs_review"))},
            "all": {"incorrect_delivery": tally(rs, "incorrect_delivery"), "clarifications": sum(r["clarifications"] for r in rs), "analyst_interventions": sum(r["analyst_interventions"] for r in rs),
                    "calls": {"total": sum(r["calls"] for r in rs), "median": med(r["calls"] for r in rs)}, "prompt_tokens": {"total": sum(r["prompt_tokens"] for r in rs), "median": med(r["prompt_tokens"] for r in rs)},
                    "completion_tokens": {"total": sum(r["completion_tokens"] for r in rs), "median": med(r["completion_tokens"] for r in rs)},
                    "wall_seconds_median": med(r["wall_seconds"] for r in rs), "seconds_to_verified_or_delivered_median": med((r.get("seconds_to_verified_dataset") if r["arm"] == "A0" else r.get("seconds_to_delivered_dataset")) for r in rs),
                    "stopped": sum(1 for r in rs if r.get("stopped"))}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workload", required=True)
    ap.add_argument("--references", required=True)
    ap.add_argument("--a0", required=True)
    ap.add_argument("--a1")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    wl = json.load(open(a.workload))
    refs = json.load(open(a.references))["consultations"]
    rows = []
    with tempfile.TemporaryDirectory(prefix="ep1s-") as tmp:
        db = K.build_db(tmp, wl["catalog"]["applicants"], wl["catalog"]["tables_total"], wl["catalog"].get("seed", 20261221))
        try:
            for cons in wl["consultations"]:
                cid, ref = cons["id"], refs[cons["id"]]
                f0 = Path(a.a0) / f"{cid}_V121.json.gz"
                rows.append(score_a0(json.load(gzip.open(f0, "rt")), ref, db.reader_dsn, a.a0) if f0.exists() else {"id": cid, "arm": "A0", "missing": True})
                if a.a1:
                    f1 = Path(a.a1) / f"{cid}_A1.json.gz"
                    rows.append(score_a1(json.load(gzip.open(f1, "rt")), ref, db.reader_dsn) if f1.exists() else {"id": cid, "arm": "A1", "missing": True})
        finally:
            db.close()
    out = {"workload": wl["id"], "rows": rows, "summary": {arm: summarize(rows, arm) for arm in ("A0", "A1") if any(r["arm"] == arm for r in rows)}}
    if a.a1:
        wins = losses = 0
        for cons in wl["consultations"]:
            p = {r["arm"]: r for r in rows if r["id"] == cons["id"] and not r.get("missing")}
            if len(p) == 2 and p["A0"]["expected"]:
                x, y = p["A0"]["correct_delivery"], p["A1"]["correct_delivery"]
                wins += bool(x and not y)
                losses += bool(y and not x)
        out["paired_correct_delivery_supported"] = {"A0_only": wins, "A1_only": losses, "exact_two_sided_p": sign_p(wins, losses),
                                                    "note": "discordant pairs only; at n = 20 a split of 6-0 or 8-1 is needed for p < 0.05"}
    json.dump(out, open(a.out, "w"), indent=1, default=str)
    print(json.dumps(out["summary"], indent=1, default=str)[:3000])


if __name__ == "__main__":
    main()
