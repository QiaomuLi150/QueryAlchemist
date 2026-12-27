"""Exact-eligibility check of every shipped executable template, through the real consultation path, on the original database (no model call is made: the scripted model fails the test if asked
to write SQL). For each template:
  eligible      the analyst's verified wording is matched as L1, the statement handed on is the verified one, no model SQL call happens, the static checks and dry run pass, and a NEW approval is requested
  result        after approval the statement runs read-only under the principal's grant and its rows equal the independent pandas reference (the oracle used at admission)
  reason        when a template is not eligible, the controller's recorded reason

    QA_ORIGINAL_ASSETS_DIR is NOT needed. python evaluation/tools/check_template_eligibility.py [--pack DIR] [--out FILE]"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from nl2sql.consultation.controller import Consultation                      # noqa: E402
from nl2sql.knowledge.construct import oracle as O                            # noqa: E402
from nl2sql.knowledge.construct import verify as V                            # noqa: E402
from nl2sql.knowledge.repository import KnowledgeRepository                   # noqa: E402
from nl2sql.knowledge.service import KnowledgeConfig, KnowledgeService        # noqa: E402
from nl2sql.original_db import identity as ID                                 # noqa: E402
from nl2sql.original_db import loader as L                                    # noqa: E402
from nl2sql.pgtemp import default_pg_bin, disposable_postgres                 # noqa: E402
from tests.consultation_support import Script, decision, engine_for, sql_answer  # noqa: E402


def check(pack_dir: str | None = None) -> dict:
    repo = KnowledgeRepository.load(pack_dir)
    doc = json.loads(ID.SNAPSHOT.read_text())
    data = O.Data.from_snapshot(doc)
    out = []
    with tempfile.TemporaryDirectory() as wd, disposable_postgres(Path(wd), default_pg_bin(), max_connections=40) as server:
        db = L.load_original(server, "original_credit")
        import psycopg
        con = psycopg.connect(db.reader_dsn, options="-c default_transaction_read_only=on -c statement_timeout=20000 -c timezone=UTC", autocommit=True)
        for e in sorted(repo.templates(), key=lambda x: x["id"]):
            ex = e["executable"]
            q = ex["orig_request"]
            rec = {"id": e["id"], "family": e["family"], "parameterised": bool(ex.get("template")), "eligible": False, "level": "", "reason": "", "result_matches_reference": None, "model_sql_calls": 0}
            s = Script()
            c = Consultation(engine_for(db.reader_dsn, s), s, knowledge=KnowledgeService(repo, KnowledgeConfig(references=False, executable=True)))
            s.push("decide", decision("lookup", lookup=q))
            s.push("sql", sql_answer("SELECT 1 AS probe"))                      # only used if reuse does NOT happen: the model is then asked to write SQL, which makes the template ineligible
            r = c.send(q)
            reuse = (r.knowledge or {}).get("reuse", {})
            rec["level"] = reuse.get("level", "")
            rec["model_sql_calls"] = len(s.calls("sql"))
            pending = c.pending.get(r.run_id) if r.run_id else None
            if rec["level"] == "L1" and pending and pending["sql"] == ex["sql"] and not rec["model_sql_calls"]:
                rec["eligible"] = True
            else:
                rec["reason"] = "; ".join(reuse.get("reasons", [])[:2]) or "not reused"
            # the statement itself against the independent reference (original condition), eligible or not
            desc = O.describe(e["family"], q, data, ex["tables"])
            want, got = O.evaluate(desc, data), [tuple(x) for x in con.execute(ex["sql"]).fetchall()]
            ok, why = O.same(want, got, **V._cmp_opts(desc))
            rec["result_matches_reference"] = bool(ok)
            ver = ex["verification"]["conditions"]["original"]
            rec["result_digest_equals_admission"] = V._digest(got) == ver["result_sha256"] and V._digest(want) == ver["reference_sha256"]
            if rec["eligible"]:
                c.approve(r.run_id)
                rec["delivered"] = r.run_id in c.delivered
            out.append(rec)
        con.close()
    fam = Counter(r["family"] for r in out)
    ok = Counter(r["family"] for r in out if r["eligible"])
    return {"pack_sha256": repo.manifest.get("pack_sha256"), "templates": len(out), "eligible": sum(r["eligible"] for r in out),
            "result_matches_reference": sum(bool(r["result_matches_reference"]) for r in out), "delivered_after_approval": sum(bool(r.get("delivered")) for r in out),
            "by_family": {k: f"{ok[k]}/{fam[k]}" for k in sorted(fam)}, "ineligible": [{k: r[k] for k in ("id", "family", "reason")} for r in out if not r["eligible"]], "records": out}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--pack", default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    res = check(a.pack)
    summary = {k: v for k, v in res.items() if k != "records"}
    print(json.dumps(summary, indent=1))
    if a.out:
        Path(a.out).write_text(json.dumps(res, indent=1, default=str))
