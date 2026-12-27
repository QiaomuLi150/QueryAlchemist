"""Final milestone, smoke S4: a revised specification must void the earlier statement and its approval, with the deployed model. Counted against phase S of the pre-registration
(this driver has its own cap of 6 requests; S used 5 before it, cap 22).

    python evaluation/live/final_s4.py --out DIR [--url ...]"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from evaluation.live import harness as H  # noqa: E402
from evaluation.live.final_campaign import SPEC_REQ, Run  # noqa: E402
from nl2sql.knowledge.repository import KnowledgeRepository  # noqa: E402
from nl2sql.original_db.loader import original_database  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--url", default="http://127.0.0.1:8011/v1")
    ap.add_argument("--model", default="edumas-qwen38-bf16")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rec = H.Recorder(out / "attempts.json", H.Caps(phases={"S": 6}, total_requests=6, prompt_tokens=100_000, completion_tokens=30_000))
    rec.phase, rec.workflow = "S", "S4_revision"
    repo = KnowledgeRepository.load()
    with original_database() as db:
        r = Run(db, rec, a.url, a.model, repo, "D2")
        t1 = r.say(SPEC_REQ)
        res = {"first": t1, "pending_after_first": sorted(r.c.pending)}
        if r.c.pending:
            old = sorted(r.c.pending)[-1]
            old_sql = r.c.pending[old]["sql"]
            t2 = r.say("Actually restrict it to open accounts only (account status is open) and also add the interest rate as a feature.", "revision")
            refused = r.c.approve(old)
            res.update(revision=t2, old_sql=old_sql, old_approval_refused=("no longer" in refused.text), old_still_pending=old in r.c.pending, old_delivered=old in r.c.delivered,
                       new_pending=sorted(r.c.pending), spec_version=r.c.ws.version, refusal_text=refused.text[:300])
    (out / "s4.json").write_text(json.dumps(json.loads(json.dumps(res, default=str)), indent=1))
    print(json.dumps({k: v for k, v in res.items() if k not in ("first", "revision")}, default=str)[:900])
    print(rec.totals())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
