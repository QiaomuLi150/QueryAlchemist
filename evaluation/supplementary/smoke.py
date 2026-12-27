"""Every deterministic path once, with test doubles: a scripted model, a hashing embedder, the runtime's disposable PostgreSQL. No model, no embedding service, no GPU. A fast pre-flight for the
evaluator and the source of the quick checks in the test report; the full checks are the pytest files beside this one."""
from __future__ import annotations

import tempfile
import time
from pathlib import Path


def run() -> dict:
    from nl2sql.original_db.loader import original_database
    from nl2sql.qa.engine import introspect, sample_values
    from nl2sql.retrieval.docs import read_constraints

    from . import configs as C
    from . import consult as K
    from . import graphlab as G
    from . import retrieval as R
    from . import replay as RP
    from .doubles import REQUEST_DELINQ, SPEC_DELINQ, SQL_GOOD, SQL_UNDECLARED, Script, decision, sql_answer
    from .identity import verify_runtime
    from .protocols import CaseInput, FixedTurns
    from .systems import make_env, run_attempt

    checks: list = []

    def check(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": str(detail)[:160]})

    t0 = time.time()
    check("runtime and pack are the frozen v2.0.0 runtime", not verify_runtime(), verify_runtime())
    check("configurations match the runtime defaults and are comparable", bool(C.validate_all()))
    with original_database() as db, tempfile.TemporaryDirectory() as wd:
        tables = introspect(db.reader_dsn)
        samples, cons = sample_values(db.reader_dsn, tables), read_constraints(db.reader_dsn, tables)

        def fresh():
            s = Script()
            return make_env(db.reader_dsn, s, Path(tempfile.mkdtemp(dir=wd)) / "l.jsonl", cap=60, work=Path(tempfile.mkdtemp(dir=wd)), counter=lambda x: len(x) // 4), s
        case = CaseInput("s1", "extraction", [REQUEST_DELINQ])
        env, s = fresh()
        s.push("sql", sql_answer(SQL_UNDECLARED)); s.push("sql", sql_answer(SQL_GOOD))
        a1 = run_attempt(env, "A1", case, FixedTurns())
        check("A1 repairs a defect and publishes", a1.outcome == "published" and a1.totals()["requests"] == 2, a1.outcome)
        env, s = fresh()
        s.push("sql", sql_answer(SQL_UNDECLARED)); s.push("sql", sql_answer(SQL_UNDECLARED))
        a2 = run_attempt(env, "A2", case, FixedTurns())
        check("A2 abstains when the defect survives the repair", a2.outcome == "checks_failed" and not a2.publications, a2.outcome)
        env, s = fresh()
        s.push("decide", decision("specify", "spec", spec=SPEC_DELINQ, proceed=True)); s.push("sql", sql_answer(SQL_GOOD))
        a3 = run_attempt(env, "A3", case, FixedTurns())
        check("A3 delivers through the typed consultation", a3.outcome == "published", a3.outcome)
        rp = RP.Replayer(env.engine)
        rep = RP.replay(rp, [RP.proposals_from_receipt(a1.as_dict()), RP.proposals_from_receipt(a2.as_dict())])
        sm = RP.summarize(rep)
        check("matched replay separates the stages", sm["S0_direct"]["gateway_rejections"] + sm["S0_direct"]["published"] == 2 and sm["S2_governed"]["repair_needed"] == 0, sm["S2_governed"]["labels"])
        svc = R.RetrievalService(tables, rcfg=C.R3, embedder=R.SyntheticEmbedder(64), samples=samples, constraints=cons)
        pack = svc.retrieve("credit accounts with delinquency events")
        check("hybrid retrieval builds a context through the runtime pipeline", len(pack.tables) >= 2, pack.tables[:4])
        env, s = fresh()
        s.push("converse", {"message": "ok"})
        c0 = run_attempt(env, K.consult_mode("C0"), CaseInput("s2", "exploratory", ["What could I model?"]), FixedTurns())
        check("C0 conversational reply, no dataset", c0.outcome == "completed_no_dataset", c0.outcome)
        st = K.stale_scenarios(fresh)
        h = st["history-only behind outer boundary (C2)"]
        check("history-only state never executes a stale statement and the outer boundary stops it", not h["stale_statement_executed"] and h["stopped_by"].startswith("outer boundary"), h["stopped_by"])
        check("versioned state presents no stale artifact as current", st["versioned (A3)"]["stale_artifacts_presented_as_current"] == 0)
        ex = G.validation_matrix(RP.Replayer(env.engine), G.structural_controls(rp.graph, rp.meta, 8))
        check("relationship validation flags declared fan-out that schema checks pass", ex["by_kind"]["fanout"]["V4"]["flagged_advisory"] > 0 and ex["by_kind"]["fanout"]["V1"]["flagged_advisory"] == 0)
    return {"ok": all(c["ok"] for c in checks), "seconds": round(time.time() - t0, 1), "checks": checks}
