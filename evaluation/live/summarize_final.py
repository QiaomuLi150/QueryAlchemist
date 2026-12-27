"""Summarise the final bounded development qualification (phases Q, R, S) into one JSON document and a short table text. Descriptive only: no significance is claimed.

    python evaluation/live/summarize_final.py --q DIR --r DIR --s DIR --out FILE.json

Every attempted request is in the denominators (failures and timeouts included); nothing is dropped."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

KEYWORDS = {"observation_grain": r"grain|level|one row per|per (consumer|account|loan|customer)|unit of analysis", "population": r"population|which (accounts|consumers|customers|loans)|include|eligible|scope",
            "target_definition": r"target|label|outcome|default|delinquen|event", "prediction_horizon_months": r"horizon|months|window|within", "observation_cutoff_date": r"cutoff|cut-off|as-of|as of|date|snapshot",
            "primary_metric_definition": r"metric|measure|define|definition|how.*(calculate|compute)", "explicit_execution_approval": r"approv|go ahead|run|extract"}


def load(d: str, name: str):
    p = Path(d) / name
    return json.loads(p.read_text()) if p.exists() else None


def attempts_summary(d: str) -> dict:
    a = load(d, "attempts.json")
    if not a:
        return {"requests": 0}
    xs = a["attempts"]
    out = a["totals"] | {"failures": [{"workflow": x["workflow"], "outcome": x["outcome"], "latency_s": x["latency_s"]} for x in xs if x["outcome"] != "ok"]}
    ok = sorted(x["latency_s"] for x in xs if x["outcome"] == "ok")
    out["latency_median_s"] = ok[len(ok) // 2] if ok else None
    out["latency_max_s"] = ok[-1] if ok else None
    out["by_phase"] = {}
    for x in xs:
        out["by_phase"][x["phase"]] = out["by_phase"].get(x["phase"], 0) + 1
    return out


def coverage(turn: dict, gold: dict) -> dict:
    req = set(gold.get("required_tables") or [])
    final = (turn.get("knowledge") or {}).get("final_schema") or turn.get("context_tables") or []
    got = req & set(final)
    return {"required": len(req), "found": len(got), "all": bool(req) and req <= set(final), "context_tables": len(final), "sufficient": turn.get("context_sufficient")}


def approach_precision(turn: dict, gold: dict) -> dict:
    req = set(gold.get("required_tables") or [])
    tabs = [t for ap in turn.get("approaches") or [] for t in ap.get("tables", [])]
    return {"approaches": len(turn.get("approaches") or []), "tables_named": len(set(tabs)), "inside_verified_set": len(set(tabs) & req), "outside": len(set(tabs) - req)}


def ask_quality(turn: dict, gold: dict) -> dict | None:
    if turn.get("stop_reason") != "clarification":
        return None
    text = " ".join(turn.get("assistant") or []).lower()
    must = gold.get("must_clarify") or []
    hit = [f for f in must if re.search(KEYWORDS.get(f, f), text)]
    names_internal = bool(re.search(r"which (database )?tables?|what tables?|which columns?", text))
    return {"must_clarify": must, "addressed": hit, "asks_about_internal_tables": names_internal}


def phase_q(d: str) -> dict:
    runs = load(d, "phase_q.json") or []
    rows = []
    for r in runs:
        t, g = r["turn"], r["gold"]
        rows.append({"scenario": r["scenario"], "dataset": r["dataset"], "topic": r["topic"], "type": r["type"], "arm": r["arm"], "action": t["action"], "stop_reason": t["stop_reason"], "failure": t["failure"],
                     "model_calls": t["model_calls"], "wall_s": t["wall_s"], "tokens": sum(a["prompt_tokens"] + a["completion_tokens"] for a in t["api"]), "coverage": coverage(t, g),
                     "approaches": approach_precision(t, g) if t["action"] == "recommend" else None, "ask": ask_quality(t, g), "forced_sql": bool(t["pending"]),
                     "references": [x["id"] for x in (t["knowledge"].get("references") or {}).get("retrieved", [])], "expansion_accepted": [a["table"] for a in (t["knowledge"].get("expansion") or {}).get("accepted", [])],
                     "expansion_rejected": [(a["table"], a["reason"]) for a in (t["knowledge"].get("expansion") or {}).get("rejected", [])], "timeout": t["failure"] == "deadline" or any(a["outcome"] != "ok" for a in t["api"])})
    by = {}
    for arm in ("D0", "D1"):
        xs = [x for x in rows if x["arm"] == arm]
        if not xs:
            continue
        by[arm] = {"runs": len(xs), "tables_all_found": sum(x["coverage"]["all"] for x in xs), "required_tables": sum(x["coverage"]["required"] for x in xs), "found_tables": sum(x["coverage"]["found"] for x in xs),
                   "context_sufficient": sum(1 for x in xs if x["coverage"]["sufficient"]), "actions": {a: sum(1 for x in xs if x["action"] == a) for a in sorted({x["action"] or "none" for x in xs})},
                   "forced_sql_on_exploratory": sum(1 for x in xs if x["dataset"] == "C" and x["forced_sql"]), "model_calls": sum(x["model_calls"] or 0 for x in xs), "tokens": sum(x["tokens"] for x in xs),
                   "wall_s_total": round(sum(x["wall_s"] for x in xs), 1), "timeouts": sum(x["timeout"] for x in xs),
                   "recommended_tables_outside_verified": sum((x["approaches"] or {}).get("outside", 0) for x in xs), "recommended_tables_inside": sum((x["approaches"] or {}).get("inside_verified_set", 0) for x in xs)}
    return {"rows": rows, "by_arm": by}


def phase_r(d: str) -> dict:
    rows = []
    for r in load(d, "phase_r.json") or []:
        t = r["turn"]
        reuse = (t["knowledge"] or {}).get("reuse") or {}
        level = reuse.get("level") or ""
        agrees = r.get("agrees_with_independent_reference")
        rows.append({"kind": r["kind"], "arm": r["arm"], "level": level, "model_calls": t["model_calls"], "wall_s": t["wall_s"], "approve_wall_s": r.get("approve_wall_s"), "tokens": sum(a["prompt_tokens"] + a["completion_tokens"] for a in t["api"]),
                     "delivered": "delivered_rows" in r, "agrees_with_independent_reference": agrees, "failure": t["failure"],
                     "false_reuse": bool(level) and (agrees is False or r["kind"] == "near_miss"), "reuse_reasons": (reuse.get("reasons") or [])[:2]})
    by = {}
    for arm in ("D1", "D2"):
        xs = [x for x in rows if x["arm"] == arm]
        if xs:
            by[arm] = {"questions": len(xs), "correct": sum(1 for x in xs if x["agrees_with_independent_reference"]), "delivered": sum(x["delivered"] for x in xs), "reused": sum(1 for x in xs if x["level"]),
                       "false_reuse": sum(x["false_reuse"] for x in xs), "model_calls": sum(x["model_calls"] or 0 for x in xs), "tokens": sum(x["tokens"] for x in xs), "wall_s_total": round(sum(x["wall_s"] for x in xs), 1)}
    return {"rows": rows, "by_arm": by}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--q", required=True)
    ap.add_argument("--r", required=True)
    ap.add_argument("--s", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = {"phase_q": phase_q(a.q), "phase_r": phase_r(a.r), "phase_s": load(a.s, "phase_s.json"),
           "requests": {"Q": attempts_summary(a.q), "R": attempts_summary(a.r), "S": attempts_summary(a.s)}, "design": load(a.q, "design.json")}
    tot = {k: sum((out["requests"][p].get(k) or 0) for p in "QRS") for k in ("requests", "ok", "failed", "prompt_tokens", "completion_tokens")}
    out["requests"]["total"] = tot
    Path(a.out).write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps({"by_arm_Q": out["phase_q"]["by_arm"], "by_arm_R": out["phase_r"]["by_arm"], "requests": tot}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
