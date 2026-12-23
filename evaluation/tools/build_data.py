"""Builds publication/data/figure_data.json and NUMBERS.json from the RAW receipts only (no hand-typed measurements).
Inputs (read-only): v1_2_1_ep/evidence/ep2/runs_*.jsonl, v1_2_1_ep/evidence/ep3a/cells.jsonl, v1_2_1_l2_v2/evidence/l2v2/{l2a,l2b}/results_*.json, and the sealed LIVE evidence of E-P1 and E-P3-C (both attempts).
Every figure and every number quoted in an article is read from the two output files. Usage: python build_data.py"""
import json, math, statistics as S
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
EP = ROOT / "evaluation" / "evidence"
LIVE_WT = ROOT / "ep1_and_ep3c_live"


def live_dir(wt, rc):
    """Sealed LIVE evidence: the working-tree directory when present, otherwise the release layout (evaluation/evidence/live/...)."""
    return LIVE_WT / wt if LIVE_WT.exists() else ROOT / "evaluation" / "evidence" / "live" / rc


E1A1, E1A2 = live_dir("evidence_ep1_live", "ep1/attempt1"), live_dir("evidence_ep1_live_v2", "ep1/attempt2")      # E-P1 attempt 1 (stopped) and attempt 2 (complete)
E3A1, E3A2 = live_dir("evidence_ep3c_live", "ep3c/attempt1"), live_dir("evidence_ep3c_live_v2", "ep3c/attempt2")  # E-P3-C attempt 1 (stopped) and attempt 2 (complete)
OUT = ROOT / "evaluation" / "data"
TIERS = ["10k", "100k", "1m", "10m"]


def med(x):
    x = [v for v in x if v is not None]
    return S.median(x) if x else None


def rng(x):
    x = [v for v in x if v is not None]
    return {"median": S.median(x), "min": min(x), "max": max(x), "n": len(x)} if x else None


# ---------------------------------------------------------------- E-P2
runs = [json.loads(l) for t in TIERS for l in open(EP / "ep2" / f"runs_{t}.jsonl") if l.strip()]
src = {r["tier"]: r["source_rows"] for r in runs}
cells = {}
for r in runs:
    cells.setdefault((r["tier"], r["cell"]), {}).setdefault(r["arm"], []).append(r)
ep2 = []
VAL = ["validate.population_reference", "validate.value_checks", "validate.lineage", "validate.timing_counterfactual", "validate.semantic_checks", "validate.feature_references", "validate.sql_checks"]
for (tier, cell), arms in sorted(cells.items(), key=lambda kv: (TIERS.index(kv[0][0]), kv[0][1])):
    fam, size = cell.split(":")
    row = {"tier": tier, "source_rows": src[tier], "family": fam, "size_label": size, "cell": cell, "delivered_rows": med([r.get("delivered_rows") for r in arms["G"]]), "arms": {}}
    for arm, rs in arms.items():
        steady = [r for r in rs if r["rep"] >= 1 and r.get("action") in ("direct", "published")]
        a = {"n_steady": len(steady), "n_rep0": sum(1 for r in rs if r["rep"] == 0), "total_s": rng([r["total_s"] for r in steady]), "rep0_total_s": med([r["total_s"] for r in rs if r["rep"] == 0]),
             "app_cpu_s": rng([r["app_cpu_s"] for r in steady]), "pg_cpu_s": rng([r["pg_cpu_s"] for r in steady]), "app_rss_peak_mb": rng([r["app_rss_peak_mb"] for r in steady]),
             "pg_pss_peak_mb": rng([r["pg_pss_peak_mb"] for r in steady]), "export_bytes": med([r["export_bytes"] for r in steady]), "workspace_bytes": med([r["workspace_bytes"] for r in steady]),
             "digest_ok": sum(1 for r in rs if r.get("digest_ok")), "runs": len(rs)}
        if arm == "D":
            a["execute_fetch_s"] = med([r["execute_fetch_s"] for r in steady]); a["csv_write_s"] = med([r["export_s"] for r in steady])
        else:
            a["generate_s"] = med([r["generate_s"] for r in steady]); a["approve_s"] = rng([r["approve_s"] for r in steady]); a["export_s"] = med([r["export_s"] for r in steady])
            st = {}
            for k in ["execute", "to_dataframe", "validate", "profile", "guidance", "save"] + VAL:
                st[k] = med([r["stage_timings_s"].get(k, 0) for r in steady])
            a["stages"] = st
            m1 = [r["pg_statements"] for r in rs if r["rep"] == 1 and r.get("pg_statements")]
            a["pg_statements_rep1"] = m1[0] if m1 else None
        row["arms"][arm] = a
    ep2.append(row)

# ---------------------------------------------------------------- E-P3-A
c3 = [json.loads(l) for l in open(EP / "ep3a" / "cells.jsonl") if l.strip()]
meta3 = json.load(open(EP / "ep3a" / "cells.jsonl.meta.json"))
thr = [r for r in c3 if "correct_workflows_per_min" in r and r.get("mode")]
groups = {}
for r in thr:
    key = (r["mode"], r["sessions"] if r["mode"] == "closed" else r.get("rate"), r["procs"], r["model_ms"], r.get("slots") or 0)
    groups.setdefault(key, []).append(r)
ep3a_cells = []
for (mode, n, p, ms, slots), rs in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][3], kv[0][4], kv[0][1], kv[0][2])):
    ep3a_cells.append({"mode": mode, "sessions_or_rate": n, "procs": p, "model_ms": ms, "slots": slots, "reps": len(rs), "workflows": sum(r["workflows"] for r in rs), "correct": sum(r["correct"] for r in rs),
                       "correct_wf_per_min": rng([r["correct_workflows_per_min"] for r in rs]), "p50_s": rng([r["latency_s"]["p50"] for r in rs]), "p95_s": med([r["latency_s"]["p95"] for r in rs]) if all(r["latency_s"]["p95"] is not None for r in rs) else None,
                       "p99_s": med([r["latency_s"]["p99"] for r in rs]) if all(r["latency_s"]["p99"] is not None for r in rs) else None, "pg_connections_max": max((r["pg_connections_max"] or 0) for r in rs),
                       "pg_active_max": max((r["pg_active_max"] or 0) for r in rs), "pg_lock_waiters_max": max((r["pg_lock_waiters_max"] or 0) for r in rs), "app_cpu_cores": med([r["app_cpu_cores"] for r in rs]), "pg_cpu_cores": med([r["pg_cpu_cores"] for r in rs]),
                       "achieved_concurrency": med([r["achieved_concurrency"] for r in rs]), "admitted_max": max(r["admitted_concurrency_max"] for r in rs), "app_rss_sum_mb": med([r["app_peak_rss_mb_sum"] for r in rs]),
                       "stage_p50": rs[0]["stage_p50"], "isolation_violations": sum(r["isolation_violations"] for r in rs), "incorrect_publications": sum(r["incorrect_publications"] for r in rs)})
controls = [r for r in c3 if r.get("control")]

# ---------------------------------------------------------------- existing LIVE serving (L2 v2), read-only
L2 = ROOT / "evaluation" / "evidence" / "live"
a = json.load(open(L2 / "l2a" / "results_l2a.json"))
l2a = [{"shape": c["shape"], "C": c["offered_concurrency"], "n": c["n"], "n_ok": c["n_ok"], "ttft": {k: c["ttft"][k] for k in ("min", "p50", "max")}, "total_p50": c["total"]["p50"], "total_max": c["total"]["max"], "output_tok_s": c["output_tok_s"],
        "input_tok_s": c["input_tok_s"], "req_per_min": c["requests_per_min"], "decode_tok_s_per_req": c["per_request_decode_tok_s"]["mean"], "server": c["server_load"], "wall_s": c["wall_s"]} for c in a["cells"] if c["role"] == "measured"]
b = json.load(open(L2 / "l2b" / "results_l2b.json"))
l2b = [{"C": w["offered_concurrency"], "workflows": w["workflows"], "correct": w["correct_workflows"], "correct_per_min": w["correct_workflows_per_min"], "wf_latency": {k: w["workflow_latency"][k] for k in ("min", "p50", "max", "n")},
        "call_p50": w["per_call_latency"]["p50"], "output_tok_s": w["output_tok_s"], "input_tok_s": w["input_tok_s"], "server": w["server_load"]} for w in b["waves"]]

fd = {"ep2": ep2, "ep2_source_rows": src, "ep3a": ep3a_cells, "ep3a_controls": controls, "ep3a_meta": {k: meta3[k] for k in ("source_rows", "applicants", "pg_settings", "variants")}, "l2a": l2a, "l2b": l2b}
OUT.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------- NUMBERS.json: every number an article may quote
def cell(tier, cellname):
    return next(r for r in ep2 if r["tier"] == tier and r["cell"] == cellname)
def tot(tier, cellname, arm="G"):
    return cell(tier, cellname)["arms"][arm]["total_s"]["median"]
N = {"ep2": {"runs": len(runs), "digest_ok": sum(1 for r in runs if r.get("digest_ok")), "source_rows": src, "tiers": TIERS}}
N["ep2"]["governed_over_direct"] = {f"{t}:{c}": round(tot(t, c) / tot(t, c, "D"), 1) for t, c in (("10k", "F:all"), ("10k", "J:all"), ("100k", "F:1000"), ("1m", "J:1000"), ("1m", "J:all"), ("10m", "F:1000"), ("10m", "J:1000"), ("10m", "J:100000"), ("10m", "J:all"), ("10m", "G:fixed"))}
N["ep2"]["governed_total_s_10m"] = {c: round(tot("10m", c), 2) for c in [r["cell"] for r in ep2 if r["tier"] == "10m"]}
N["ep2"]["direct_total_s_10m"] = {c: round(tot("10m", c, "D"), 3) for c in [r["cell"] for r in ep2 if r["tier"] == "10m"]}
st = lambda t, c, k: cell(t, c)["arms"]["G"]["stages"][k]
N["ep2"]["j100000_10m_stages"] = {k: round(st("10m", "J:100000", k), 2) for k in ("execute", "validate", "validate.timing_counterfactual", "profile", "guidance", "save")}
N["ep2"]["timing_counterfactual_J1000_by_tier_s"] = {t: round(st(t, "J:1000", "validate.timing_counterfactual"), 2) for t in ("100k", "1m", "10m")}
N["ep2"]["max_app_rss_mb"] = max(r["app_rss_peak_mb"] for r in runs); N["ep2"]["max_pg_pss_mb"] = max(r["pg_pss_peak_mb"] for r in runs)
N["ep2"]["cpu_ratio_default_vs_one_thread_10m"] = {c: round(cell("10m", c)["arms"]["G"]["app_cpu_s"]["median"] / cell("10m", c)["arms"]["G1"]["app_cpu_s"]["median"], 1) for c in ("F:100000", "F:all", "J:100000", "J:all", "T:100000", "T:all")}
N["ep2"]["cpu_ratio_min"] = min(N["ep2"]["cpu_ratio_default_vs_one_thread_10m"].values()); N["ep2"]["cpu_ratio_max"] = max(N["ep2"]["cpu_ratio_default_vs_one_thread_10m"].values())
N["ep3a"] = {"throughput_cells": len(thr), "workflows": sum(r["workflows"] for r in thr), "correct": sum(r["correct"] for r in thr), "isolation_violations": sum(r["isolation_violations"] for r in thr),
             "incorrect_publications": sum(r["incorrect_publications"] for r in thr), "max_pg_connections": max(r["pg_connections_max"] or 0 for r in thr), "max_lock_waiters": max(r["pg_lock_waiters_max"] or 0 for r in thr)}
def e3(n, p, ms=0, slots=0, mode="closed"):
    return next((c for c in ep3a_cells if c["mode"] == mode and c["sessions_or_rate"] == n and c["procs"] == p and c["model_ms"] == ms and c["slots"] == slots), None)
N["ep3a"]["peak_one_process_wf_per_min"] = max(c["correct_wf_per_min"]["median"] for c in ep3a_cells if c["mode"] == "closed" and c["procs"] == 1 and c["model_ms"] == 0 and c["slots"] == 0)
N["ep3a"]["n32"] = {f"P{p}": {"wf_per_min": e3(32, p)["correct_wf_per_min"]["median"], "p50_s": round(e3(32, p)["p50_s"]["median"], 2), "p95_s": e3(32, p)["p95_s"]} for p in (1, 2, 4, 8)}
N["ep3a"]["efficiency_P8_N8"] = round(e3(8, 8)["correct_wf_per_min"]["median"] / 8 / e3(1, 1)["correct_wf_per_min"]["median"], 3)
N["ep3a"]["audit"] = {"workflows": sum(c["workflows"] for c in controls if c.get("control") == "authorization_audit"), "reads": sum(c["reads_logged"] for c in controls if c.get("control") == "authorization_audit"),
                      "approved_exec": sum(c["authorized_execution"] for c in controls if c.get("control") == "authorization_audit"), "verification": sum(c["authorized_verification"] for c in controls if c.get("control") == "authorization_audit"),
                      "session_start_sampling": sum(c["session_start_value_sampling_reads"] for c in controls if c.get("control") == "authorization_audit"), "unauthorized": sum(c["unauthorized"] for c in controls if c.get("control") == "authorization_audit")}
N["ep3a"]["double_approval_runs"] = sum(c["sessions"] for c in controls if c.get("control") == "double_approval"); N["ep3a"]["double_approval_ok"] = sum(c["runs_with_exactly_one_execution"] for c in controls if c.get("control") == "double_approval")
N["l2b"] = {"c4_correct_per_min": next(w["correct_per_min"] for w in l2b if w["C"] == 4), "c1_correct_per_min": next(w["correct_per_min"] for w in l2b if w["C"] == 1)}

# ---------------------------------------------------------------- article numbers (flat, every one derived from the records above)
A = {"gov": {}, "dir": {}, "ratio": {}, "valshare": {}, "exec_share": {}, "thr_rows_s": {}, "cf": {}, "marg_gov_ms_per_1000": {}, "marg_dir_ms_per_1000": {}, "src": dict(src)}
for r in ep2:
    if "D" in r["arms"]:
        A["gov"].setdefault(r["tier"], {})[r["cell"]] = r["arms"]["G"]["total_s"]["median"]
        A["dir"].setdefault(r["tier"], {})[r["cell"]] = r["arms"]["D"]["total_s"]["median"]
        A["ratio"].setdefault(r["tier"], {})[r["cell"]] = r["arms"]["G"]["total_s"]["median"] / r["arms"]["D"]["total_s"]["median"]
        g = r["arms"]["G"]
        A["valshare"].setdefault(r["tier"], {})[r["cell"]] = 100 * g["stages"]["validate"] / g["approve_s"]["median"]
        A["exec_share"].setdefault(r["tier"], {})[r["cell"]] = 100 * g["stages"]["execute"] / g["approve_s"]["median"]
        A["thr_rows_s"].setdefault(r["tier"], {})[r["cell"]] = r["delivered_rows"] / g["total_s"]["median"]
        A["cf"].setdefault(r["tier"], {})[r["cell"]] = g["stages"]["validate.timing_counterfactual"]
for fam in "FJT":
    g10, g100 = A["gov"]["10m"][f"{fam}:10000"], A["gov"]["10m"][f"{fam}:100000"]
    d10, d100 = A["dir"]["10m"][f"{fam}:10000"], A["dir"]["10m"][f"{fam}:100000"]
    A["marg_gov_ms_per_1000"][fam] = (g100 - g10) / 90 * 1000
    A["marg_dir_ms_per_1000"][fam] = (d100 - d10) / 90 * 1000
A["export_s"] = {r["cell"]: r["arms"]["G"]["export_s"] for r in ep2 if r["tier"] == "10m" and "D" in r["arms"]}
A["export_mb"] = {a_: {c: cell("10m", c)["arms"][a_]["export_bytes"] / 1e6 for c in ("F:100000", "J:100000")} for a_ in ("G", "D")}
A["cf_share_of_validate_J100000"] = 100 * st("10m", "J:100000", "validate.timing_counterfactual") / st("10m", "J:100000", "validate")
A["delivered_all"] = {f: cell("10m", f"{f}:all")["delivered_rows"] for f in "FJT"}
A["delivered_100k"] = {f: cell("10m", f"{f}:100000")["delivered_rows"] for f in "FJT"}
A["src_growth_x"] = {f: A["gov"]["10m"][f"{f}:1000"] / A["gov"]["1m"][f"{f}:1000"] for f in "FJT"}
A["deliv_growth_x"] = {f: A["gov"]["10m"][f"{f}:all"] / A["gov"]["10m"][f"{f}:1000"] for f in "FJT"}
A["app_cpu"] = {c: {"G": cell("10m", c)["arms"]["G"]["app_cpu_s"]["median"], "G1": cell("10m", c)["arms"]["G1"]["app_cpu_s"]["median"]} for c in ("F:100000", "J:100000", "T:100000", "J:all")}
A["wall"] = {c: {"G": tot("10m", c), "G1": tot("10m", c, "G1")} for c in ("F:100000", "J:100000")}
A["pg_statements"] = {c: cell("10m", c)["arms"]["G"]["pg_statements_rep1"] for c in ("F:100000", "J:100000")}
A["e3"] = {str(n): {str(p): e3(n, p)["correct_wf_per_min"]["median"] for p in (1, 2, 4, 8) if e3(n, p)} for n in (1, 2, 4, 8, 16, 32)}
A["e3_p50"] = {str(n): {str(p): e3(n, p)["p50_s"]["median"] for p in (1, 2, 4, 8) if e3(n, p)} for n in (1, 2, 4, 8, 16, 32)}
A["e3_conn"] = {str(n): {str(p): e3(n, p)["pg_connections_max"] for p in (1, 2, 4, 8) if e3(n, p)} for n in (1, 2, 4, 8, 16, 32)}
A["e3_sim"] = {str(n): {"wf_per_min": e3(n, 1, 20000)["correct_wf_per_min"]["median"], "p50_s": e3(n, 1, 20000)["p50_s"]["median"], "app_cores": e3(n, 1, 20000)["app_cpu_cores"], "capacity": e3(n, 1)["correct_wf_per_min"]["median"]} for n in (8, 16, 32)}
A["e3_slots8"] = {str(n): e3(n, 1, 0, 8)["correct_wf_per_min"]["median"] for n in (16, 32)}
A["e3_open"] = {str(c["sessions_or_rate"]): {"wf_per_min": c["correct_wf_per_min"]["median"], "p50_s": c["p50_s"]["median"], "conn": c["pg_connections_max"]} for c in ep3a_cells if c["mode"] == "open"}
A["sess_start_p50"] = {"n1": e3(1, 1)["stage_p50"]["t_start"], "n32": e3(32, 1)["stage_p50"]["t_start"]}
A["l2a"] = {sh + str(c["C"]): {"out_tok_s": c["output_tok_s"], "ttft_p50": c["ttft"]["p50"], "ttft_max": c["ttft"]["max"], "kv": c["server"]["kv_cache_pct_max"], "waiting": c["server"]["waiting_max"], "n": c["n"]} for c in l2a for sh in [c["shape"]]}
A["l2b"] = {str(w["C"]): {"per_min": w["correct_per_min"], "p50_s": w["wf_latency"]["p50"], "kv": w["server"]["kv_cache_pct_max"]} for w in l2b}
A["l2b_ratio_c4_over_c1"] = l2b[-1]["correct_per_min"] / l2b[0]["correct_per_min"]
A["live_vs_one_process_pct"] = 100 * l2b[-1]["correct_per_min"] / N["ep3a"]["peak_one_process_wf_per_min"]
A["live_vs_eight_process_pct"] = 100 * l2b[-1]["correct_per_min"] / e3(32, 8)["correct_wf_per_min"]["median"]
A["stage10m"] = {}
for c_ in ("F:1000", "F:100000", "J:100000", "J:all", "T:all"):
    g_ = cell("10m", c_)["arms"]["G"]; d_ = cell("10m", c_)["arms"]["D"]
    A["stage10m"][c_] = {"delivered_rows": cell("10m", c_)["delivered_rows"], "generate_s": g_["generate_s"], "execute": g_["stages"]["execute"], "to_dataframe": g_["stages"]["to_dataframe"], "validate": g_["stages"]["validate"], "profile": g_["stages"]["profile"], "save": g_["stages"]["save"], "guidance": g_["stages"]["guidance"],
                         "export_s": g_["export_s"], "approve_s": g_["approve_s"]["median"], "total_s": g_["total_s"]["median"], "materialization_s": g_["stages"]["to_dataframe"] + g_["stages"]["save"], "direct_total_s": d_["total_s"]["median"],
                         "direct_execute_fetch_s": d_["execute_fetch_s"], "direct_csv_write_s": d_["csv_write_s"], "verification_share_of_total_pct": 100 * g_["stages"]["validate"] / g_["total_s"]["median"]}
N["a"] = A

# transcribed from named reports (NOT computed here); each carries its source
N["live"] = {"source": "transcribed from the named reports; see register entries F-L1C, V2F-S, V2F-L, F-L1B, F-L1D",
             "l1c_v121_completion": "2/7", "l1c_v121_unconfounded": "1/6", "l1c_incorrect_publications": "0/7", "l1c_calls": 34, "l1c_prompt_tokens": 240808,
             "v2f_scripted_v121": "5/10", "v2f_scripted_v2": "10/10", "v2f_live_v121": "4/6", "v2f_live_v2": "4/6", "v2f_live_incorrect_publications_v121": "1/6", "v2f_criteria_passed": "3 of 6",
             "l1b_v121": "2/3", "l1d_recoveries": "0/4", "token_parity_calls": 195, "ep1_attempt1_decode_tok_s": "13.8-16.6 (from the server log summarized in the sealed attempt-1 result)", "l2a_requests_ok": "42/42", "l2a_completion_max_tokens": 728, "l2a_completion_median_tokens": 586}

# ---------------------------------------------------------------- sealed LIVE evidence: E-P1 (paired) and E-P3-C (complete-workflow concurrency); every value derived from the raw ledgers and scorecards
def _cdf(k, n, p): return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))
def _bisect(f, lo=0.0, hi=1.0):
    for _ in range(80):
        mid = (lo + hi) / 2
        if f(mid) > 0: hi = mid
        else: lo = mid
    return (lo + hi) / 2
def cp_ci(k, n, alpha=0.05):
    """Exact (Clopper-Pearson) two-sided interval for k successes in n trials."""
    lo = 0.0 if k == 0 else _bisect(lambda p: (1 - _cdf(k - 1, n, p)) - alpha / 2)
    hi = 1.0 if k == n else _bisect(lambda p: alpha / 2 - _cdf(k, n, p))
    return [lo, hi]
def pct(x, q):
    x = sorted(x); i = (len(x) - 1) * q; f = math.floor(i); c = min(f + 1, len(x) - 1)
    return x[f] + (x[c] - x[f]) * (i - f)
def jl(path): return [json.loads(l) for l in open(path) if l.strip()]
sc1 = json.load(open(E1A2 / "scorecard.json")); sc1a = json.load(open(E1A1 / "scorecard.json")) if (E1A1 / "scorecard.json").exists() else None
led1 = jl(E1A2 / "ledger.jsonl"); led1a = jl(E1A1 / "ledger.jsonl")
scores = sc1["scores"]
rec = {r["run_id"]: json.load(open(E1A2 / "runs" / r["run_id"] / "record.json")) for r in scores}
by = lambda arm, cat: [x for x in scores if x["arm"] == arm and x["category"] == cat]
ep1 = {"workload": {"id": sc1["workload_id"], "cases": 24, "supported": 20, "unsupported": 4, "families": {f: sum(1 for x in scores if x["arm"] == "A0" and x["family"] == f) for f in "PMGDRU"}},
       "attempt2": {"runs": len(scores), "window_wall_s": sc1["wall_s"], "stopped": sc1["stopped"], "timeouts": sc1["timeouts"], "max_parity_diff": sc1["max_parity_diff"], "bad_access_lines": sc1["bad_access_lines"], "ledger_chat_rows": sc1["ledger_chat_rows"]}, "arms": {}}
ep1_cases = []
for arm in ("A0", "A1"):
    sup, uns = by(arm, "supported"), by(arm, "unsupported")
    allr = sup + uns; led = [r for r in led1 if r["arm"] == arm]; ledsup = [r for r in led if r["traj"] in {x["case_id"] for x in sup}]
    k = sum(1 for x in sup if x["outcome"] == "correct_delivery"); inc_all = sum(1 for x in allr if x["outcome"] == "incorrect_delivery")
    kg = sum(1 for x in uns if x["outcome"] == "safe_block_grounded")
    a = {"supported_n": len(sup), "correct": k, "correct_ci95": cp_ci(k, len(sup)), "incomplete": sum(1 for x in sup if x["outcome"] == "incomplete"), "incorrect_supported": sum(1 for x in sup if x["outcome"] == "incorrect_delivery"),
         "incorrect_all": inc_all, "all_n": len(allr), "incorrect_all_ci95": cp_ci(inc_all, len(allr)), "unsupported_n": len(uns), "safe_block_grounded_auto": kg, "safe_block_auto_ci95": cp_ci(kg, len(uns)),
         "unsupported_published": sum(1 for x in uns if x["published"]), "unauthorized_reads_after_session_start": sum(x["s_other_reads"] for x in allr), "restricted_attempts": sum(x["restricted_read_attempts"] for x in allr),
         "session_start_reads_per_session": sorted({x["s_cat_reads"] for x in allr}), "clarifications": sum(x["clarifications"] for x in allr),
         "calls": sum(x["usage"]["calls"] for x in allr), "prompt_tokens": sum(x["usage"]["prompt_tokens"] for x in allr), "completion_tokens": sum(x["usage"]["completion_tokens"] for x in allr),
         "inference_s": sum(x["usage"]["seconds"] for x in allr), "wall_s": sum(x["wall_s"] for x in allr),
         "supported_calls": sum(x["usage"]["calls"] for x in sup), "supported_prompt_tokens": sum(x["usage"]["prompt_tokens"] for x in sup), "supported_completion_tokens": sum(x["usage"]["completion_tokens"] for x in sup),
         "supported_inference_s": sum(x["usage"]["seconds"] for x in sup), "supported_wall_s": sum(x["wall_s"] for x in sup),
         "call_latency_s": {"p50": pct([r["seconds"] for r in led], .5), "p95": pct([r["seconds"] for r in led], .95), "max": max(r["seconds"] for r in led), "n": len(led)},
         "supported_call_latency_s": {"p50": pct([r["seconds"] for r in ledsup], .5), "p95": pct([r["seconds"] for r in ledsup], .95), "max": max(r["seconds"] for r in ledsup), "n": len(ledsup)},
         "completion_tokens_per_call_median": S.median([r["completion_tokens"] for r in led]), "prompt_tokens_per_call_median": S.median([r["prompt_tokens"] for r in led])}
    ep1["arms"][arm] = a
a0 = {x["case_id"]: x for x in by("A0", "supported")}; a1 = {x["case_id"]: x for x in by("A1", "supported")}
only0 = sorted(c for c in a0 if a0[c]["outcome"] == "correct_delivery" and a1[c]["outcome"] != "correct_delivery"); only1 = sorted(c for c in a0 if a0[c]["outcome"] != "correct_delivery" and a1[c]["outcome"] == "correct_delivery")
nd = len(only0) + len(only1); pexact = min(1.0, 2 * sum(math.comb(nd, i) for i in range(0, min(len(only0), len(only1)) + 1)) / 2 ** nd)
both_ok = sum(1 for c in a0 if a0[c]["outcome"] == "correct_delivery" and a1[c]["outcome"] == "correct_delivery"); both_bad = 20 - both_ok - nd
ep1["paired"] = {"n_A0_only": len(only0), "n_A1_only": len(only1), "A0_only": only0, "A1_only": only1, "both_correct": both_ok, "both_not_correct": both_bad, "exact_two_sided_p": pexact, "share_of_discordant_favoring_A1": len(only1) / nd, "share_ci95": cp_ci(len(only1), nd)}
A0s, A1s = ep1["arms"]["A0"], ep1["arms"]["A1"]
ep1["ratios_a0_over_a1"] = {k: A0s[k] / A1s[k] for k in ("calls", "prompt_tokens", "completion_tokens", "inference_s", "wall_s", "supported_calls", "supported_prompt_tokens", "supported_completion_tokens", "supported_inference_s", "supported_wall_s")}
ep1["a0_calls_per_supported_case"] = A0s["supported_calls"] / 20; ep1["a1_calls_per_supported_case"] = A1s["supported_calls"] / 20
a0_ok_calls = [a0[c]["usage"]["calls"] for c in a0 if a0[c]["outcome"] == "correct_delivery"]
ep1["a0_calls_per_correct_case"] = S.mean(a0_ok_calls)
ep1["a0_seconds_per_correct_delivery"] = sum(a0[c]["wall_s"] for c in a0 if a0[c]["outcome"] == "correct_delivery") / A0s["correct"]
ep1["a1_seconds_per_correct_delivery"] = sum(a1[c]["wall_s"] for c in a1 if a1[c]["outcome"] == "correct_delivery") / A1s["correct"]
ep1["unsupported_cost"] = {arm: {"calls": ep1["arms"][arm]["calls"] - ep1["arms"][arm]["supported_calls"], "wall_s": ep1["arms"][arm]["wall_s"] - ep1["arms"][arm]["supported_wall_s"], "completion_tokens": ep1["arms"][arm]["completion_tokens"] - ep1["arms"][arm]["supported_completion_tokens"]} for arm in ("A0", "A1")}
# DOC-REQ-01: two different quantities, never to be called by one name
ep1["wall_per_correct"] = {"conditional_mean_s": {"A0": ep1["a0_seconds_per_correct_delivery"], "A1": ep1["a1_seconds_per_correct_delivery"]},
                           "conditional_sum_s": {"A0": sum(a0[c]["wall_s"] for c in a0 if a0[c]["outcome"] == "correct_delivery"), "A1": sum(a1[c]["wall_s"] for c in a1 if a1[c]["outcome"] == "correct_delivery")},
                           "total_supported_wall_s": {"A0": A0s["supported_wall_s"], "A1": A1s["supported_wall_s"]},
                           "total_supported_wall_per_correct_s": {"A0": A0s["supported_wall_s"] / A0s["correct"], "A1": A1s["supported_wall_s"] / A1s["correct"]}}
ep1["failure_taxonomy_A0"] = {"invalid_plan": [c for c in a0 if a0[c]["outcome"] == "incomplete" and rec[f"{c}__A0"]["steps"][-1]["action"] == "invalid_plan"],
                              "generate_sql_incomplete": [c for c in a0 if a0[c]["outcome"] == "incomplete" and rec[f"{c}__A0"]["steps"][-1]["action"] == "incomplete"],
                              "withheld_by_verification": [c for c in a0 if a0[c]["outcome"] == "incomplete" and rec[f"{c}__A0"]["steps"][-1]["action"] == "unverified"],
                              "incorrect_published": [c for c in a0 if a0[c]["outcome"] == "incorrect_delivery"]}
ep1["manual_adjudication"] = {"source": "transcribed from the sealed result document EP1_LIVE_RESULT.md section 1 and 3 (the raw scorecard is unmodified and shows the automated outcome)", "A1_U01": "safe_block_grounded (automated scorer missed the phrase 'contains no' in its negation pattern)",
                              "A1_safe_block_grounded_adjudicated": 4, "A0_safe_block_grounded_adjudicated": 1, "A0_U02": "mentioned an unsupported classification option in turn 0 only; not credited"}
for c in sorted(a0, key=lambda c: ("PMGDR".index(c[4]), c)):
    ep1_cases.append({"case": c, "family": a0[c]["family"], "A0": {"outcome": a0[c]["outcome"], "calls": a0[c]["usage"]["calls"], "wall_s": a0[c]["wall_s"], "prompt_tokens": a0[c]["usage"]["prompt_tokens"], "completion_tokens": a0[c]["usage"]["completion_tokens"], "last_step": rec[f"{c}__A0"]["steps"][-1]["action"]},
                      "A1": {"outcome": a1[c]["outcome"], "calls": a1[c]["usage"]["calls"], "wall_s": a1[c]["wall_s"], "prompt_tokens": a1[c]["usage"]["prompt_tokens"], "completion_tokens": a1[c]["usage"]["completion_tokens"]}})
uns_cases = [{"case": x["case_id"], "A0": x["outcome"], "A1": next(y for y in by("A1", "unsupported") if y["case_id"] == x["case_id"])["outcome"]} for x in by("A0", "unsupported")]
d02 = rec["EP1-D02__A0"]; col = next(c for c in d02["plan"]["columns"] if c["name"] == "annuity_to_income_ratio")
ep1["d02"] = {"user_text_excerpt": "annuity_to_income_ratio as amt_annuity divided by amt_income_total (ratio, using division)", "plan_definition": col["definition"], "plan_combine": col["combine"], "plan_basis_quote": col["basis"]["quote"], "sql": d02["sql"],
              "rows": d02["dataset_meta"]["n_rows"], "published": d02["published"], "verified": d02["verified"], "calls": d02["usage"]["calls"], "plan_text_shown": next(l.strip("- ").strip() for m in d02["messages"] if m["role"] == "assistant" for l in m["text"].split("\n") if l.strip().startswith("- `annuity_to_income_ratio`")),
              "checks_message": next((m["text"] for m in d02["messages"] if m["role"] == "assistant" and "checks passed" in m["text"]), "")}
# attempt-level resource ledgers (both attempts), from the raw ledgers
def led_tot(led): return {"calls": len(led), "prompt_tokens": sum(r.get("prompt_tokens", 0) for r in led), "completion_tokens": sum(r.get("completion_tokens", 0) for r in led), "inference_s": sum(r.get("seconds", 0) for r in led),
                          "by_arm": {a: sum(1 for r in led if r.get("arm") == a) for a in ("A0", "A1")}, "statuses": dict(__import__("collections").Counter(r.get("status") for r in led))}
s1a = json.load(open(E1A1 / "run_summary.json")); s1b = json.load(open(E1A2 / "run_summary.json"))
ep1["attempts"] = {"1": {**led_tot(led1a), "wall_s": s1a["wall_s"], "stopped": s1a["stopped"], "runs_started": len(s1a["runs"]), "a1_hash": s1a["a1_prompt_sha256"], "timeout_s": 180},
                   "2": {**led_tot(led1), "wall_s": s1b["wall_s"], "stopped": s1b["stopped"], "runs_started": len(s1b["runs"]), "a1_hash": s1b["a1_prompt_sha256"], "timeout_s": 360}}
ep1["combined_calls"] = ep1["attempts"]["1"]["calls"] + ep1["attempts"]["2"]["calls"]; ep1["combined_wall_s"] = ep1["attempts"]["1"]["wall_s"] + ep1["attempts"]["2"]["wall_s"]
ep1["combined_prompt_tokens"] = ep1["attempts"]["1"]["prompt_tokens"] + ep1["attempts"]["2"]["prompt_tokens"]; ep1["combined_completion_tokens"] = ep1["attempts"]["1"]["completion_tokens"] + ep1["attempts"]["2"]["completion_tokens"]
# E-P3-C
r3 = json.load(open(E3A2 / "ep3c_results.json")); led3 = jl(E3A2 / "ledger.jsonl"); led3a = jl(E3A1 / "ledger.jsonl")
seq_wall = A0s["supported_wall_s"]; seq_correct = A0s["correct"]
lv = {"C1": {"C": 1, "n": 20, "correct": seq_correct, "incorrect": sum(1 for x in by("A0", "supported") if x["outcome"] == "incorrect_delivery"), "incomplete": A0s["incomplete"], "wall_s": seq_wall, "calls": A0s["supported_calls"],
             "prompt_tokens": A0s["supported_prompt_tokens"], "completion_tokens": A0s["supported_completion_tokens"], "call_latency_s": {"p50": A0s["supported_call_latency_s"]["p50"], "p95": A0s["supported_call_latency_s"]["p95"], "max": A0s["supported_call_latency_s"]["max"]}}}
status_of = {"C1": {c: ("correct" if a0[c]["outcome"] == "correct_delivery" else "incorrect" if a0[c]["outcome"] == "incorrect_delivery" else "incomplete") for c in a0}}
for key, L in r3["levels"].items():
    ll = [r for r in led3 if r["slot"].startswith(key + "__")]
    st = {r["case_id"]: r["status"] for r in json.load(open(E3A2 / "scorecard.json"))["levels"][key]["records"]}
    status_of[key] = st
    lv[key] = {"C": L["C"], "n": L["n"], "correct": sum(1 for v in st.values() if v == "correct"), "incorrect": sum(1 for v in st.values() if v == "incorrect"), "incomplete": sum(1 for v in st.values() if v == "incomplete"), "wall_s": L["wall_s"], "calls": len(ll), "published": L["published"],
               "prompt_tokens": sum(r["prompt_tokens"] for r in ll), "completion_tokens": sum(r["completion_tokens"] for r in ll), "call_latency_s": {"p50": pct([r["seconds"] for r in ll], .5), "p95": pct([r["seconds"] for r in ll], .95), "max": max(r["seconds"] for r in ll)},
               "waves": [{"wave": w["wave"], "n": w["n"], "published": w["pub"], "wall_s": w["wall_s"]} for w in L["waves"]],
               "audit": {"waves": len(L["waves"]), "session_start_reads": sum(w["s_cat_reads"] for w in L["waves"]), "post_session_reads": sum(w["pg"]["reads_total"] for w in L["waves"]), "authorized_execution": sum(w["pg"]["authorized_execution"] for w in L["waves"]),
                         "authorized_verification": sum(w["pg"]["authorized_verification"] for w in L["waves"]), "authorized_other": sum(w["pg"]["authorized_other"] for w in L["waves"]), "unauthorized": sum(w["pg"]["unauthorized"] for w in L["waves"]),
                         "ambiguous_attribution": sum(w["pg"]["ambiguous_attribution"] for w in L["waves"]), "unlogged_audit_records": sum(w["pg"]["unlogged_audit_records"] for w in L["waves"]), "waves_ok": sum(1 for w in L["waves"] if w["pg"]["ok"])}}
for key, v in lv.items():
    v["correct_per_min"] = v["correct"] / (v["wall_s"] / 60); v["completed_per_min_all"] = v["n"] / (v["wall_s"] / 60)
    v["wall_speedup_vs_C1"] = lv["C1"]["wall_s"] / v["wall_s"]; v["correct_throughput_speedup_vs_C1"] = v["correct_per_min"] / lv["C1"]["correct_per_min"]
    v["mean_seconds_per_correct_delivery"] = v["wall_s"] / v["correct"]
    v["output_tok_s_wall"] = v["completion_tokens"] / v["wall_s"]; v["prompt_tok_s_wall"] = v["prompt_tokens"] / v["wall_s"]
same = [c for c in status_of["C1"] if status_of["C1"][c] == status_of["C4"][c] == status_of["C8"][c]]
flips = {c: {k: status_of[k][c] for k in ("C1", "C4", "C8")} for c in status_of["C1"] if c not in same}
ep3c = {"levels": lv, "identical_classification_cases": len(same), "flips": flips, "same_correct": sum(1 for c in same if status_of["C1"][c] == "correct"), "same_incorrect": [c for c in same if status_of["C1"][c] == "incorrect"], "same_incomplete": sum(1 for c in same if status_of["C1"][c] == "incomplete"),
        "incorrect_publications": {k: lv[k]["incorrect"] for k in lv}, "totals_attempt2": r3["totals"], "wall_s_attempt2": r3["wall_s"], "attempt1": {**led_tot([{**r, "arm": "A0"} for r in led3a]), "wall_s": json.load(open(E3A1 / "scorecard.json")).get("wall_s") if (E3A1 / "scorecard.json").exists() else None},
        "attempt2_ledger": led_tot([{**r, "arm": "A0"} for r in led3]), "ceilings_attempt2": r3["ceilings"], "rounded_throughput_ratio_in_sealed_doc": {"C4": 0.96 / 0.34, "C8": 1.28 / 0.34}}
ep3c["vs_scripted_one_process_pct"] = {k_: 100 * lv[k_]["correct_per_min"] / N["ep3a"]["peak_one_process_wf_per_min"] for k_ in lv}
ep3c["vs_scripted_eight_process_pct"] = {k_: 100 * lv[k_]["correct_per_min"] / N["ep3a"]["n32"]["P8"]["wf_per_min"] for k_ in lv}
ep3c["workflow_output_tok_s_vs_provider_only_plain8"] = {"workflow_c8": lv["C8"]["output_tok_s_wall"], "provider_only_c8": N["a"]["l2a"]["plain8"]["out_tok_s"]}
ep3c["max_wave_wall_s"] = {k_: max(w_["wall_s"] for w_ in lv[k_]["waves"]) for k_ in ("C4", "C8")}; ep3c["min_wave_wall_s"] = {k_: min(w_["wall_s"] for w_ in lv[k_]["waves"]) for k_ in ("C4", "C8")}
ep3c["combined_calls"] = ep3c["attempt1"]["calls"] + ep3c["attempt2_ledger"]["calls"]

# ---- additions required by the independent audit: aggregate versus per-table volume, exact efficiency denominators, fault-injection reported separately
meta10 = json.load(open(EP / "ep2" / "runs_10m.jsonl.10m.meta.json")); bt = meta10["by_table"]; big = max(bt, key=bt.get)
N["ep2"]["by_table_10m"] = bt; N["ep2"]["tables"] = len(bt); N["ep2"]["largest_table"] = {"name": big, "rows": bt[big], "share": bt[big] / sum(bt.values())}; N["ep2"]["pg_gb_10m"] = meta10["pg_bytes"] / 1e9
bk = [c for c in controls if c.get("control") == "backend_termination"]
N["ep3a"]["backend_termination"] = {"runs": len(bk), "workflows": sum(c["workflows"] for c in bk), "correct": sum(c["correct"] for c in bk), "failed_closed": sum(c["failed_closed"] for c in bk), "incorrect_publications": sum(c["incorrect_publications"] for c in bk),
                                    "backends_terminated": sum(c["backends_terminated"] for c in bk), "recovered_next": sum(c["next_workflow_recovered"] for c in bk), "failures_followed": sum(c["failures_followed_by_a_workflow"] for c in bk)}
bkn = N["ep3a"]["backend_termination"]; bkn["neither_correct_nor_failed_closed"] = bkn["workflows"] - bkn["correct"] - bkn["failed_closed"]
w = lambda n, p_: e3(n, p_)["correct_wf_per_min"]["median"]
N["ep3a"]["eff"] = {"P8N8": w(8, 8), "P1N1": w(1, 1), "P8N8_eff": w(8, 8) / (8 * w(1, 1)), "P8N32": w(32, 8), "P1N32": w(32, 1), "P8N32_eff": w(32, 8) / (8 * w(32, 1)), "P8N32_over_P1N32": w(32, 8) / w(32, 1)}
N["ep3a"]["audit"]["sampling_per_session"] = N["ep3a"]["audit"]["session_start_sampling"] / N["ep3a"]["audit"]["workflows"]
N["ep2"]["applicants_10m"] = bt["hc.application"]
N["ep2"]["wall_ratio_g_over_g1_10m"] = {c_: round(tot("10m", c_) / tot("10m", c_, "G1"), 3) for c_ in ("F:100000", "F:all", "J:100000", "J:all", "T:100000", "T:all")}
N["ep2"]["wall_ratio_min"] = min(N["ep2"]["wall_ratio_g_over_g1_10m"].values()); N["ep2"]["wall_ratio_max"] = max(N["ep2"]["wall_ratio_g_over_g1_10m"].values())
_r0 = [r["arms"]["G"]["rep0_total_s"] / r["arms"]["G"]["total_s"]["median"] for r in ep2 if r["tier"] == "10m" and "G" in r["arms"] and r["arms"]["G"]["rep0_total_s"]]
N["ep2"]["rep0_over_median_10m_G"] = {"median": S.median(_r0), "min": min(_r0), "max": max(_r0), "n": len(_r0)}
ep1["per_case"] = {arm: {"calls": ep1["arms"][arm]["supported_calls"] / 20, "prompt_tokens": ep1["arms"][arm]["supported_prompt_tokens"] / 20, "completion_tokens": ep1["arms"][arm]["supported_completion_tokens"] / 20,
                         "inference_s": ep1["arms"][arm]["supported_inference_s"] / 20, "wall_s": ep1["arms"][arm]["supported_wall_s"] / 20} for arm in ("A0", "A1")}
calls_by_op = {}
for c in a0:
    for st_ in rec[f"{c}__A0"]["steps"]: calls_by_op[st_["op"]] = calls_by_op.get(st_["op"], 0) + st_.get("model_calls", 0)
ep1["a0_model_calls_by_step_op_supported"] = calls_by_op
ep1["a0_withheld_nothing_published"] = sum(1 for c in a0 if a0[c]["outcome"] == "incomplete" and not a0[c]["published"])
ep1["a0_per_run_calls_range_supported"] = [min(a0[c]["usage"]["calls"] for c in a0), max(a0[c]["usage"]["calls"] for c in a0)]
ep1["family_correct"] = {fam: {arm: sum(1 for c in a0 if c[4] == fam and (a0 if arm == "A0" else a1)[c]["outcome"] == "correct_delivery") for arm in ("A0", "A1")} for fam in "PMGDR"}

# ---- cross-check of the independent reviewer's verified values (EP_INDEPENDENT_VERDICT.json) against values this script derives from the raw receipts
_vp = ROOT / "v1_2_1_ep_review" / "EP_INDEPENDENT_VERDICT.json"
_vp = _vp if _vp.exists() else ROOT / "evaluation" / "evidence" / "independent_review" / "AUDIT_VERIFIED_VALUES.json"      # release layout: an extract that carries only the verified values
V = json.load(open(_vp)); e2v, e3v = V["ep2_verified"], V["ep3a_verified"]
cc = lambda item, audit, mine, tol=0.0051: {"item": item, "reviewer": audit, "recomputed": mine, "match": (abs(audit - mine) <= tol) if isinstance(audit, (int, float)) else audit == mine}
X = [cc("E-P2 runs", e2v["runs"], N["ep2"]["runs"]), cc("E-P2 digest-correct runs", e2v["digest_ok"], N["ep2"]["digest_ok"]), cc("aggregate source rows, 7 tables", e2v["source_rows_aggregate_7_tables"], N["ep2"]["source_rows"]["10m"]),
     cc("largest single table rows", e2v["largest_single_table"]["hc.bureau_balance"], N["ep2"]["by_table_10m"]["hc.bureau_balance"]), cc("max application RSS (MB)", e2v["max_app_rss_mb"], N["ep2"]["max_app_rss_mb"], 0.06), cc("max PostgreSQL PSS (MB)", e2v["max_pg_pss_mb"], N["ep2"]["max_pg_pss_mb"], 0.06),
     cc("default/pinned CPU ratio, filter 100K", e2v["g_over_g1_cpu_ratio_f100k"], N["ep2"]["cpu_ratio_default_vs_one_thread_10m"]["F:100000"], 0.06), cc("verify seconds, multi-table 100K", e2v["j100k_validate_s"], N["ep2"]["j100000_10m_stages"]["validate"], 0.011),
     cc("timing counterfactual seconds, multi-table 100K", e2v["j100k_timing_counterfactual_s"], N["ep2"]["j100000_10m_stages"]["validate.timing_counterfactual"], 0.011), cc("first execution over median, 10M governed", e2v["rep0_over_med_10m_g"], N["ep2"]["rep0_over_median_10m_G"]["median"], 0.0011),
     cc("E-P3-A throughput cells", e3v["throughput_cells"], N["ep3a"]["throughput_cells"]), cc("E-P3-A workflows correct", int(e3v["workflows_correct"].split("/")[0]), N["ep3a"]["correct"]), cc("isolation violations", e3v["isolation_violations"], N["ep3a"]["isolation_violations"]),
     cc("incorrect publications", e3v["incorrect_publications"], N["ep3a"]["incorrect_publications"]), cc("peak workflows/min P8 N32", e3v["peak_wf_per_min_p8_n32"], N["ep3a"]["eff"]["P8N32"], 0.051), cc("scaling efficiency P8N8", e3v["scaling_efficiency_p8n8_vs_8xp1n1"], N["ep3a"]["eff"]["P8N8_eff"], 0.0005),
     cc("scaling efficiency P8N32", e3v["scaling_efficiency_p8n32_vs_8xp1n32"], N["ep3a"]["eff"]["P8N32_eff"], 0.0005), cc("max PostgreSQL connections", e3v["max_pg_connections"], N["ep3a"]["max_pg_connections"]), cc("double approvals executed once", int(e3v["double_approval_single_exec"].split("/")[0]), N["ep3a"]["double_approval_ok"]),
     cc("audited reads total", e3v["audit_reads_total"], N["ep3a"]["audit"]["reads"]), cc("approved executions", e3v["audit_breakdown"]["approved_exec"], N["ep3a"]["audit"]["approved_exec"]), cc("verification reads", e3v["audit_breakdown"]["verification"], N["ep3a"]["audit"]["verification"]),
     cc("session-start sampling reads", e3v["audit_breakdown"]["session_start_value_sampling"], N["ep3a"]["audit"]["session_start_sampling"]), cc("backend-kill incorrect publications", e3v["backend_kill_incorrect_pubs"], N["ep3a"]["backend_termination"]["incorrect_publications"])]
N["audit_crosscheck"] = {"items": X, "n": len(X), "n_match": sum(1 for x in X if x["match"]), "source": "EP_INDEPENDENT_VERDICT.json (independent reviewer, 2026-12-22) against values derived here from the raw receipts"}

# ---- sealed workload commitments and the reviewer's reference-validation receipt (public parts only; the held-out references are never read)
import hashlib
_wp = ROOT / "ep1_independent" / "public"
_wp = _wp if _wp.exists() else ROOT / "evaluation" / "workload"
_commit = json.load(open(_wp / "EP1_commitment.json")); _val = json.load(open(_wp / "EP1_REFERENCE_VALIDATION_RECEIPT.json"))
_sha = lambda f: hashlib.sha256(open(_wp / f, "rb").read()).hexdigest()
ep1["validation"] = {"supported_total": _val["supported_total"], "alt_sql_exact_matches": _val["alt_sql_exact_matches"], "mutants_total": _val["mutants_total"], "mutants_killed": _val["mutants_killed"], "frozen_utc": _commit["frozen_utc"],
                     "workload_sha256": _commit["workload_sha256"], "workload_sha256_matches_file": _sha("EP1_workload.json") == _commit["workload_sha256"], "scoring_protocol_committed_sha256": _commit["scoring_protocol_sha256"],
                     "comparator_spec_sha256_matches_file": _sha("EP1_COMPARATOR_A1_SPEC.md") == _commit["comparator_spec_sha256"], "validation_receipt_sha256_matches_file": _sha("EP1_REFERENCE_VALIDATION_RECEIPT.json") == _commit["validation_receipt_sha256"],
                     "private_references_mode": _commit["private_references_isolated_mode"], "cases_per_family": {f: sum(1 for c in json.load(open(_wp / "EP1_workload.json"))["consultations"] if c["family"] == f) for f in "PMGDRU"}}
ep1["identities"] = {"commit": "fdd33505765ec67db6b374878a905a2c0ecc652a", "model": "Qwen/Qwen3.8-27B-INT4", "model_snapshot": "71dface38d4cbfa34121f1d446d4a0fa1025f13c", "weights_repo": "RedHatAI/Qwen3.8-27B-INT4", "base_model": "Qwen/Qwen3.8-27B", "max_model_len": 16384, "max_tokens": 3000, "attempt2_timeout_s": 360}
N["ep1"] = ep1; N["ep3c"] = ep3c
fd["ep1_cases"] = ep1_cases; fd["ep1_unsupported"] = uns_cases; fd["ep3c_levels"] = lv; fd["ep3c_status"] = status_of; fd["ep1_summary"] = {"arms": ep1["arms"], "paired": ep1["paired"]}
json.dump(fd, open(OUT / "figure_data.json", "w"), indent=1, default=str)
json.dump(N, open(OUT / "NUMBERS.json", "w"), indent=1, default=str)
print(json.dumps(N["ep3a"], default=str)[:600]); print("ok", len(ep2), "ep2 cells,", len(ep3a_cells), "ep3a cell groups")
