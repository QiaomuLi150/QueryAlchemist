"""Usage ledger: sums the `usage` of every summary-*.json written by scripts/diag_live.py under a runs directory and compares it with ceilings.
Usage: python scripts/usage_ledger.py [--runs DIR] [--need starts,chats,prompt,completion,wall]  -> prints used/remaining; exit 1 if a requested need exceeds remaining.
Ceilings are an example budget: edit CEIL for your own."""
from __future__ import annotations
import glob, json, os, sys
from pathlib import Path
CEIL = {"starts": 400, "chats": 2400, "prompt": 10_000_000, "completion": 2_000_000, "wall": 28_800, "embed_requests": 200, "embed_texts": 5000}
ROOT = Path(os.environ.get("QA_RUNS_DIR", Path(__file__).resolve().parents[1] / "eval" / "out"))

def used() -> dict:
    u = {k: 0 for k in CEIL}
    for f in sorted(glob.glob(str(ROOT / "**" / "summary*.json"), recursive=True)):
        s = json.loads(Path(f).read_text())
        for r in s.get("results", []):
            if r.get("status") in ("completed", "started_lost", "failed"):
                u["starts"] += 1
            us = r.get("usage") or {}
            u["chats"] += us.get("chat_requests", 0); u["prompt"] += us.get("prompt_tokens", 0); u["completion"] += us.get("completion_tokens", 0)
            u["wall"] += r.get("seconds") or 0
            u["embed_requests"] += us.get("embedding_requests", 0); u["embed_texts"] += us.get("embedding_texts", 0)
    manual = ROOT / "manual_usage.json"          # optional consumption outside the driver: {"entries": [{"what":..., "starts":n, "chats":n, "prompt":n, "completion":n, "wall":s, "embed_requests":n, "embed_texts":n}]}
    if manual.exists():
        for e in json.loads(manual.read_text()).get("entries", []):
            for k in u:
                u[k] += e.get(k, 0)
    return u

def main(argv):
    if "--runs" in argv:
        global ROOT
        ROOT = Path(argv[argv.index("--runs") + 1])
    u = used(); rem = {k: CEIL[k] - u[k] for k in CEIL}
    print(json.dumps({"ceilings": CEIL, "used": u, "remaining": rem}, indent=1))
    if "--need" in argv:
        need = dict(zip(CEIL, map(float, argv[argv.index("--need") + 1].split(","))))
        bad = [k for k, v in need.items() if v > rem[k]]
        if bad: print("EXCEEDS:", bad); return 1
    return 0
if __name__ == "__main__": sys.exit(main(sys.argv))
