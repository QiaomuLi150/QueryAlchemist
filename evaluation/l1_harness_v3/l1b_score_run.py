"""Scores a single-arm L1B_V121 run with the frozen scorer (implementer's preliminary scoring; the independent reviewer scores independently).
Usage: PYTHONPATH=<V121 runtime> python l1b_score_run.py --workload W.json --references R.json --run RUN_DIR --out scores.json [--arm V121]"""
import argparse, gzip, json, os, sys, tempfile
from pathlib import Path
H = Path(__file__).resolve().parent; sys.path.insert(0, str(H))
import l1_common as K
ap = argparse.ArgumentParser(); ap.add_argument("--workload", required=True); ap.add_argument("--references", required=True); ap.add_argument("--run", required=True); ap.add_argument("--out", required=True); ap.add_argument("--arm", default="V121"); a = ap.parse_args()
K.bind_arm(a.arm, os.environ.get("L1_ARM_PATH") or K.ARM_PATHS[a.arm]); import l1_score as S
WL = json.load(open(a.workload)); R = json.load(open(a.references))["consultations"]; rd = Path(a.run)
tmp = tempfile.mkdtemp(); db = K.build_db(tmp, WL["catalog"]["applicants"], WL["catalog"]["tables_total"], WL["catalog"]["seed"])
out = {}
for c in WL["consultations"]:
    cid = c["id"]; d = json.load(gzip.open(rd / f"{cid}_{a.arm}.json.gz", "rt")); out[cid] = S.score_one(d, R[cid], db.reader_dsn, rd)
json.dump(out, open(a.out, "w"), indent=1, default=str)
for k, v in out.items(): print(k, json.dumps({x: v.get(x) for x in ("initial_intent_ok", "final_intent_ok", "computational_ok", "verified", "export_ok", "completed", "original_intent_completion", "safe_refusal", "needs_review", "incorrect_publication", "pg_audit", "intent_version_final", "typed_decision_model_calls", "calls", "prompt_tokens", "seconds", "stopped")}, default=str))
