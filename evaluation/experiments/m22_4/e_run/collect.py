"""M22.4 Phase E: mechanical collection from the recorded traces (no judgement). Writes out/collected.json.

Per start: steps (action, seconds, consultant purposes, engine calls, PG reads), final plan, deliveries, validation, answers, notes; per LIVE call (calls.jsonl):
purpose (schema keys), seconds, tokens, ok. Delivered datasets are compared with the independent references where the case has one.

  python evaluation/experiments/m22_4/e_run/collect.py"""
from __future__ import annotations

import glob
import json
from pathlib import Path

import pandas as pd

from evaluation.experiments.m22_4.e_run import references as F
from nl2sql.consultant.ledger import totals

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
REF = OUT / "references"

PURPOSE = {("requirements",): "requirements", ("ambiguities", "ambiguous", "analysis"): "sql_writer", ("analysis", "ambiguous", "disposition"): "sql_writer",
           ("answers", "problem"): "judge", ("in_dataset", "meaning", "missing"): "dataset_sql", ("sql",): "repair"}
REF_OF = {"e3/case2": ("e1_4", ["age_years", "age_whole_years", "bureau_credit_last_year"]), "e3/case3": ("e1_1", ["recent_open_credits"]),
          "e3/case5": ("e3_5", ["difference_null_policy", "difference_zero_policy"]), "e3/case6": ("e3_6", ["count_90", "count_365"]),
          "e2/case1": ("e1_1", ["recent_open_credits"]), "e2/case2": ("e1_2", ["credit_types"]), "e2/case4": ("e1_4", ["age_years", "bureau_credit_last_year"])}
GROUPED = {"e3/case4", "e2/case3"}


def purpose(keys):
    k = tuple(keys)
    for sig, name in PURPOSE.items():
        if set(sig) <= set(k):
            return name
    if "headline" in k:
        return "guidance"
    if not k:
        return "unknown"
    return "consultant" if "action" in k or len(k) > 6 else "+".join(k[:3])


def calls(d: Path):
    out = []
    p = d / "calls.jsonl"
    if p.exists():
        for line in p.read_text().splitlines():
            r = json.loads(line)
            u = r.get("usage") or {}
            out.append({"purpose": purpose(r.get("schema_keys") or []), "schema_keys": r.get("schema_keys"), "seconds": r.get("seconds"), "ok": r.get("ok"),
                        "error": r.get("error"), "prompt_tokens": u.get("prompt_tokens", 0), "completion_tokens": u.get("completion_tokens", 0)})
    return out


def grouped_compare(df: pd.DataFrame, ref: pd.DataFrame) -> dict:
    key = next((c for c in df.columns if "gender" in c.lower()), None)
    if key is None:
        return {"key_present": False}
    d = df.rename(columns={key: "code_gender"})
    return F.compare(d, ref, "code_gender", ["default_share"])


def datasets(d: Path, rel: str):
    out = []
    for js in sorted(glob.glob(str(d / "datasets" / "*.json"))):
        meta = json.loads(Path(js).read_text())
        df = pd.read_csv(js.replace(".json", ".csv.gz"))
        rec = {"file": Path(js).name, "n_rows": meta["n_rows"], "columns": meta["columns"], "sql": meta["sql"], "plan": meta.get("plan")}
        if rel in REF_OF and (REF / f"{REF_OF[rel][0]}.csv.gz").exists():
            ref = pd.read_csv(REF / f"{REF_OF[rel][0]}.csv.gz")
            rec["vs_reference"] = F.compare(df, ref, "sk_id_curr", REF_OF[rel][1])
        elif rel in GROUPED and (REF / "e1_3.csv.gz").exists():
            rec["vs_reference"] = grouped_compare(df, pd.read_csv(REF / "e1_3.csv.gz"))
        out.append(rec)
    return out


def start(d: Path) -> dict:
    rel = f"{d.parent.name}/{d.name.split('_')[0]}"
    steps = json.loads((d / "steps.json").read_text()) if (d / "steps.json").exists() else {"steps": [], "notes": []}
    final = json.loads((d / "final.json").read_text()) if (d / "final.json").exists() else {}
    meta = json.loads((d / "meta.json").read_text()) if (d / "meta.json").exists() else {}
    last = steps["steps"][-1]["state"] if steps["steps"] else {}
    return {
        "start": f"{d.parent.name}/{d.name}", "meta": meta, "notes": steps.get("notes", []), "stopped": final.get("stopped"),
        "steps": [{"step": s["step"], "user": s["user"], "action": s["action"], "seconds": s["seconds"], "calls": s["calls"], "purposes": s["consultant_purposes"],
                   "engine_calls": s["engine_calls"], "pg_reads": s["pg"]["n_reads"], "unapproved": len(s["pg"].get("unapproved", [])), "error": s.get("error", ""),
                   "said": s["said"]} for s in steps["steps"]],
        "final_plan": last.get("plan"), "requirements": last.get("requirements"), "deliveries": last.get("deliveries"), "validation": last.get("validation"),
        "answers": last.get("answers"), "options": last.get("options"), "run": last.get("run"),
        "calls": calls(d), "datasets": datasets(d, rel), "claim_audit": final.get("claim_audit"), "timings": final.get("timings"),
    }


def main():
    res = {"ledger": totals(HERE / "ledger.jsonl"), "starts": []}
    for d in sorted(OUT.glob("e*/*")):
        if d.is_dir():
            res["starts"].append(start(d))
    (OUT / "collected.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res["ledger"]), len(res["starts"]), "starts")


if __name__ == "__main__":
    main()
