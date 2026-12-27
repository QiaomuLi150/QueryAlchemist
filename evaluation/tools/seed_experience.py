"""Offline authority: admit an analytical template to the experience repository only after its result has been compared with an independently prepared reference.

The evaluator supplies (a) the specification the template answers, (b) the candidate SQL, (c) its OWN reference SQL. This tool executes (b) and (c) read-only on the original database,
compares the results strictly (key set, no duplicate keys, every reference column matched by value), and only if they are identical attaches independent verification through
`ExperienceService.seed`. What the serving system's repository stores is the method name and two SHA-256 digests (of the reference rows and of the result rows): the reference answers
are never loaded into, or written to, the serving system. Without this authority (`QA_EVAL_HARNESS=1`, set here only for the duration of the call) nothing can reach the
independently verified level; analyst confirmation never can.

    python evaluation/tools/seed_experience.py --repo PATH.sqlite --spec spec.json --sql candidate.sql --reference reference.sql [--principal analyst] [--nkey 1]
Exit status 0: admitted. 2: refused (result differs, or a static check or admission gate refused it); the reasons are printed as JSON."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from evaluation.live import harness as H  # noqa: E402
from nl2sql.consultation.controller import Consultation  # noqa: E402
from nl2sql.experience.service import ExperienceService  # noqa: E402
from nl2sql.original_db.loader import original_database  # noqa: E402
from nl2sql.qa.engine import Engine  # noqa: E402

METHOD = "strict comparison with an independently written reference query on the same database"


def _run(dsn: str, sql: str):
    with psycopg.connect(dsn, options="-c default_transaction_read_only=on -c statement_timeout=60000") as con:
        cur = con.execute(sql)
        return [d.name for d in cur.description], [list(r) for r in cur.fetchall()]


def _digest(rows) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


def seed(dsn: str, repo: str | Path, spec: dict, sql: str, reference_sql: str, *, principal: str = "analyst", nkey: int = 1) -> dict:
    """Compare, then admit. Returns {"admitted": bool, "comparison": ..., "result": ...}."""
    rcols, rrows = _run(dsn, reference_sql)
    gcols, grows = _run(dsn, sql)
    cmp = H.compare(rcols, rrows, gcols, grows, nkey)
    if not cmp["correct_strict"]:
        return {"admitted": False, "why": "the result differs from the reference", "comparison": cmp}
    engine = Engine(dsn, lambda *a, **k: "", "R1", registry={"R1": lambda *a, **k: (_ for _ in ()).throw(RuntimeError("the consultation never uses the engine's arms"))})
    c = Consultation(engine, lambda *a, **k: "", principal=principal, experience=ExperienceService(repo))
    prev = os.environ.get("QA_EVAL_HARNESS")
    os.environ["QA_EVAL_HARNESS"] = "1"
    try:
        res = c.experience.seed(c, spec, sql, method=METHOD, reference_sha256=_digest(jd(rrows)), result_sha256=_digest(jd(grows)))
    finally:
        if prev is None:
            os.environ.pop("QA_EVAL_HARNESS", None)
        else:
            os.environ["QA_EVAL_HARNESS"] = prev
    return {"admitted": res.get("state") == "CACHE_ADMITTED", "result": res, "comparison": {k: cmp[k] for k in ("ref_rows", "got_rows", "correct_strict")}}


def jd(x):
    return json.loads(json.dumps(x, default=str))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--sql", required=True)
    ap.add_argument("--reference", required=True)
    ap.add_argument("--principal", default="analyst")
    ap.add_argument("--nkey", type=int, default=1)
    a = ap.parse_args()
    spec = json.loads(Path(a.spec).read_text())
    with original_database() as db:
        out = seed(db.reader_dsn, a.repo, spec, Path(a.sql).read_text().strip().rstrip(";"), Path(a.reference).read_text().strip().rstrip(";"), principal=a.principal, nkey=a.nkey)
    print(json.dumps(jd(out), indent=1))
    return 0 if out["admitted"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
