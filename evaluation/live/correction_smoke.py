"""Bounded live smoke of the release correction (at most 20 model requests in all, failures and timeouts included; every attempt is recorded). No sealed asset is read.

    python evaluation/live/correction_smoke.py --out FILE.json [--url http://127.0.0.1:8011/v1] [--model edumas-qwen38-bf16]

What it checks against the deployed model, with the RELEASE DEFAULT configuration (executable reuse on, experience references off):
  P  projection   fully specified requests: the delivered columns equal the agreed output contract (key, features by name, at most one target column); a revision that adds a feature is honoured
  T  templates    one verified template of each family that was blocked by the alias defect (segment_metric, top_segment, monthly_volume) is reused exactly (L1), with no model-written SQL, and
                  its rows equal the independent reference
It is a smoke of the changed paths, not an evaluation: no comparison between configurations is made and nothing here tunes any threshold."""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from evaluation.live import harness as H                                       # noqa: E402
from nl2sql.consultation import contract as CT                                  # noqa: E402
from nl2sql.consultation.controller import Consultation                         # noqa: E402
from nl2sql.knowledge.construct import oracle as O                              # noqa: E402
from nl2sql.knowledge.construct import verify as V                              # noqa: E402
from nl2sql.knowledge.repository import KnowledgeRepository                     # noqa: E402
from nl2sql.knowledge.service import KnowledgeConfig, KnowledgeService          # noqa: E402
from nl2sql.original_db import identity as ID                                   # noqa: E402
from nl2sql.original_db.loader import original_database                         # noqa: E402
from nl2sql.qa.engine import Engine                                             # noqa: E402

CAP = 20
REQ1 = ("Build a modelling dataset with one row per credit account (all accounts) containing the account's credit limit and the highest days past due on any of its delinquency events "
        "(zero when it has none). Use the as-of date 2026-10-31 where a date is needed. Please go ahead and prepare the statement.")
REQ2 = ("Build a dataset with one row per consumer containing the number of credit accounts the consumer has, the total credit limit across those accounts and the consumer's customer tier. "
        "Use the as-of date 2026-10-31 where a date is needed. Please go ahead and prepare the statement.")
FAMILIES = ("segment_metric", "top_segment", "monthly_volume")


def jd(x):
    return json.loads(json.dumps(x, default=str))


class Sess:
    def __init__(self, db, rec, url, model, repo):
        self.rec = rec
        self.chat = H.make_chat(url, model, rec, timeout=230.0)
        eng = Engine(db.reader_dsn, self.chat, "R1", registry={"R1": lambda *a, **k: (_ for _ in ()).throw(RuntimeError("never"))})
        self.c = Consultation(eng, self.chat, knowledge=KnowledgeService(repo, KnowledgeConfig()), deadline_s=240.0)       # the release defaults
        self.turns = []

    def say(self, text: str, label: str = "") -> dict:
        a0 = len(self.rec.attempts)
        t0 = time.perf_counter()
        try:
            res, err = self.c.send(text), None
        except H.BudgetExhausted:
            raise
        except Exception as e:  # noqa: BLE001
            res, err = None, f"{type(e).__name__}: {str(e)[:200]}"
        t = {"label": label, "analyst": text, "error": err, "wall_s": round(time.perf_counter() - t0, 1), "stop_reason": getattr(res, "stop_reason", None), "model_calls": getattr(res, "model_calls", None),
             "run_id": getattr(res, "run_id", ""), "knowledge": jd(getattr(res, "knowledge", {}).get("reuse", {})), "api": [{k: a[k] for k in ("path", "outcome", "latency_s") if k in a} for a in self.rec.attempts[a0:]],
             "text": [m["text"][:400] for m in res.messages] if res else []}
        self.turns.append(t)
        return t


def deliver(s: Sess, label: str) -> dict:
    out = {}
    if s.c.pending:
        run = sorted(s.c.pending)[-1]
        s.c.approve(run)
        d = s.c.delivered.get(run)
        if d:
            out = {"columns": list(d["columns"]), "rows": len(d["rows"]), "sql": d["sql"], "properties": {p["name"]: p["status"] for p in d["report"]["properties"]}, "spec": jd(d.get("spec"))}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--url", default="http://127.0.0.1:8011/v1")
    ap.add_argument("--model", default="edumas-qwen38-bf16")
    a = ap.parse_args()
    models = json.loads(urllib.request.urlopen(a.url.rstrip("/") + "/models", timeout=8).read().decode())            # availability check only: not an inference request
    assert any(m["id"] == a.model for m in models["data"]), "the model is not served"
    rec = H.Recorder(Path(a.out).with_suffix(".attempts.json"), H.Caps(phases={"X": CAP}, total_requests=CAP, prompt_tokens=400_000, completion_tokens=80_000))
    rec.phase = "X"
    repo = KnowledgeRepository.load()
    data = O.Data.from_snapshot(json.loads(ID.SNAPSHOT.read_text()))
    res = {"config": "release default: executable on, references off", "pack_sha256": repo.manifest["pack_sha256"], "cap": CAP, "P": [], "T": []}
    with original_database() as db:
        try:
            for name, req in (("P1", REQ1), ("P2", REQ2)):
                rec.workflow = name
                s = Sess(db, rec, a.url, a.model, repo)
                t = s.say(req)
                d = deliver(s, name)
                spec = s.c.ws.plan
                con = CT.from_spec(spec)
                row = {"name": name, "turn": t, "delivered": {k: d.get(k) for k in ("columns", "rows", "properties")}, "contract": (con.as_payload() if con else None), "expected": (con.expected() if con else None)}
                if d and con:
                    st, detail = CT.result_property(d["columns"], spec)
                    row["contract_status"], row["contract_detail"] = st, detail
                    row["exactly_the_contract_plus_target"] = [c for c in d["columns"] if c not in (*con.keys, *con.features)]
                res["P"].append(jd(row))
            rec.workflow = "P3_revision"
            s = Sess(db, rec, a.url, a.model, repo)
            t1 = s.say(REQ1.replace("Please go ahead and prepare the statement.", "Do not run it yet; show me the specification first."))
            t2 = s.say("Please add the interest rate of the account as a further feature, then go ahead and prepare the statement.", "revision")
            d = deliver(s, "P3")
            spec = s.c.ws.plan
            con = CT.from_spec(spec)
            row = {"name": "P3_revision", "turns": [t1, t2], "delivered": {k: d.get(k) for k in ("columns", "rows", "properties")}, "expected": con.expected() if con else None, "features_in_spec": [f["name"] for f in (spec or {}).get("features", [])]}
            if d and con:
                row["contract_status"], row["contract_detail"] = CT.result_property(d["columns"], spec)
            res["P"].append(jd(row))
            tpls = {t["family"]: t for t in sorted(repo.templates(), key=lambda e: e["id"])}
            for fam in FAMILIES:
                e = tpls[fam]
                q = e["executable"]["orig_request"]
                rec.workflow = f"T:{fam}"
                s = Sess(db, rec, a.url, a.model, repo)
                t = s.say(q)
                d = deliver(s, fam)
                desc = O.describe(fam, q, data, e["executable"]["tables"])
                ref = O.evaluate(desc, data) if desc else None
                row = {"family": fam, "entry": e["id"], "question": q, "turn": t, "reuse_level": (t["knowledge"] or {}).get("level"), "model_sql_calls": sum(1 for x in t["api"] if x["path"] == "sql"),
                       "delivered_rows": d.get("rows"), "agrees_with_independent_reference": bool(ref) and bool(d) and O.same(ref, [tuple(x) for x in s.c.delivered[sorted(s.c.delivered)[-1]]["rows"]], **V._cmp_opts(desc))[0]}
                res["T"].append(jd(row))
        except H.BudgetExhausted as e:
            res["stopped"] = str(e)
    res["requests_attempted"] = rec.totals()
    Path(a.out).write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: v for k, v in res.items() if k not in ("P", "T")}, indent=1))
    for r in res["P"]:
        print(r["name"], r.get("contract_status"), r.get("delivered", {}).get("columns"), "| expected", r.get("expected"), "| calls", [x["path"] for t in (r.get("turns") or [r.get("turn")]) for x in t["api"]])
    for r in res["T"]:
        print(r["family"], r["reuse_level"], "sql calls", r["model_sql_calls"], "rows", r["delivered_rows"], "agrees", r["agrees_with_independent_reference"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
