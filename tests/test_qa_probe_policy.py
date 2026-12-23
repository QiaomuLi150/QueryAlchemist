"""Probe policy (real embedded PostgreSQL, scripted arms, no LLM). Before approval an arm gets a static check that plans SQL and reads
nothing. Data probes exist only after approval, under its grant, through ProbeExecutor.

Until M22.2-D-R the proposal phase EXECUTED probes before approval, and these tests asserted that it did; they checked that nothing was
published, not that nothing was read."""
import json

import psycopg
import pytest

from nl2sql.diag import arms as A
from nl2sql.qa import authorization as AUTH
from nl2sql.qa.config import QAConfig
from nl2sql.qa.engine import Engine, ProbeExecutor, ProbeRefused
from nl2sql.qa.session import AWAITING, PUBLISHED, QASession
from tests.qa_support import slow_sql_allowed, SQL_BIKES, Scripted, demo_rules, shared_db

db = shared_db
BIKES_PROBE = "SELECT bike_type, COUNT(*) AS n FROM ebikeshop.bikes GROUP BY bike_type"


def probing_arm(sqls, final=SQL_BIKES, keep=None):
    """A stand-in for a verifier arm (A9C5X): issues the given evidence queries through the injected executor, swallowing refusals like the verifier does."""
    def arm(question, tables, samples, chat, run):
        if keep is not None:
            keep.append(run)
        outcomes = []
        for q in sqls:
            try:
                outcomes.append(("ok", run(q)))
            except Exception as e:  # noqa: BLE001
                outcomes.append((type(e).__name__, str(e)))
        arm.outcomes = outcomes
        return A.Result(arm="PX", status="answer", sql=final, calls=0, path="probe-test")
    return arm


def mk(sqls, tmp_path, cfg=None, **kw):
    eng = Engine(db().reader_dsn, Scripted(demo_rules), "PX", registry={"PX": probing_arm(sqls, **kw)}, config=cfg or QAConfig())
    n = {"execute": 0}
    real = eng.execute
    eng.execute = lambda sql: (n.__setitem__("execute", n["execute"] + 1), real(sql))[1]
    return eng, QASession(eng, principal="alice", session_id="p1", audit_path=tmp_path / "a.jsonl"), n


def probes(sess):
    return [e for e in sess.audit if e["event"] == "probe"]


def granted(eng):
    return eng.granted(AUTH.Grant("test", "alice", "p1", eng.schema_fingerprint(), frozenset(eng.allowed), scope=AUTH.RELATIONS))      # the M21 library contract


def engine(cfg=None):
    return Engine(db().reader_dsn, Scripted(demo_rules), config=cfg or QAConfig())


def test_before_approval_statements_are_planned_never_run_and_audited(tmp_path):
    eng, s, n = mk([BIKES_PROBE, "SELECT 1"], tmp_path)
    run = s.ask("q")
    assert run.state == AWAITING and n["execute"] == 0 and run.publication is None
    pr = probes(s)
    assert [p["ok"] for p in pr] == [True, True] and [p["row_count"] for p in pr] == [0, 0] and all(p["reason"] == "planned, not executed" for p in pr)
    assert [o[1][0] for o in eng.registry["PX"].outcomes] == [["not_executed"]] * 2
    blob = (tmp_path / "a.jsonl").read_text()
    assert "mountain" not in blob and "'cargo'" not in blob
    s.approve(run.run_id)
    assert run.state == PUBLISHED and n["execute"] == 1


def test_restricted_relation_probe_is_refused_and_logged(tmp_path):
    eng, s, n = mk(["SELECT * FROM ebikeshop.mechanic_pay", "SELECT * FROM ebikeshop.bikes; DROP TABLE ebikeshop.bikes", "DELETE FROM ebikeshop.bikes"], tmp_path)
    s.ask("q")
    assert [o[0] for o in eng.registry["PX"].outcomes] == ["ValueError"] * 3
    pr = probes(s)
    assert [p["ok"] for p in pr] == [False] * 3 and "unauthorized relation ebikeshop.mechanic_pay" in pr[0]["reason"]
    with granted(eng):                                              # after approval too
        with pytest.raises(ProbeRefused, match="unauthorized"):
            ProbeExecutor(eng)("SELECT * FROM ebikeshop.mechanic_pay")
    assert "XX00DEMO" not in (tmp_path / "a.jsonl").read_text()
    with psycopg.connect(db().admin_dsn) as c:
        assert c.execute("SELECT count(*) FROM ebikeshop.bikes").fetchone()[0] == 50


def test_probe_budget_per_verification():
    eng, log = engine(QAConfig(probe_budget=3)), []
    with granted(eng):
        ex = ProbeExecutor(eng, log.append)
        for _ in range(3):
            assert ex(BIKES_PROBE)[1]
        with pytest.raises(ProbeRefused, match="budget"):
            ex(BIKES_PROBE)
        assert ProbeExecutor(eng)(BIKES_PROBE)[1]                   # a new verification gets a fresh budget
    assert [p["ok"] for p in log] == [True, True, True, False]


@pytest.mark.usefixtures("slow_sql_allowed")
def test_probe_timeout_is_enforced():
    eng, log = engine(QAConfig(probe_timeout_ms=200)), []
    with granted(eng), pytest.raises(psycopg.errors.QueryCanceled):
        ProbeExecutor(eng, log.append)("SELECT pg_sleep(3)")
    assert log[0]["ok"] is False and log[0]["reason"] == "error: QueryCanceled" and log[0]["ms"] < 2000


def test_nothing_can_be_probed_after_the_phase_or_without_approval(tmp_path):
    keep = []
    eng, s, _ = mk([BIKES_PROBE], tmp_path, keep=keep)
    s.ask("q")
    with pytest.raises(ProbeRefused):
        keep[0](BIKES_PROBE)                                        # a stray call after the proposal phase
    with pytest.raises(ProbeRefused, match="no approval"):
        ProbeExecutor(eng)(BIKES_PROBE)
    with granted(eng):
        ex = ProbeExecutor(eng)
        ex.close()
        with pytest.raises(ProbeRefused):
            ex(BIKES_PROBE)


def test_probe_is_read_only_at_database_level():
    eng = Engine(db().reader_dsn, Scripted(demo_rules), config=QAConfig())
    ex = ProbeExecutor(eng)
    with pytest.raises(ProbeRefused):
        ex("UPDATE ebikeshop.bikes SET bike_type='x'")


def test_revoked_privilege_probe_is_refused():
    eng = engine()
    grant = AUTH.Grant("test", "alice", "p1", eng.schema_fingerprint(), frozenset(eng.allowed), scope=AUTH.RELATIONS)
    with psycopg.connect(db().admin_dsn, autocommit=True) as c:
        c.execute("REVOKE SELECT ON ebikeshop.job_parts FROM qa_reader")
    try:
        with pytest.raises(AUTH.NotAuthorized, match="changed"):    # a grant from before the change cannot be used at all
            with eng.granted(grant):
                pass
        with granted(eng), pytest.raises(ProbeRefused, match="permission denied"):
            ProbeExecutor(eng)("SELECT count(*) FROM ebikeshop.job_parts")      # engine catalog is stale: the database refuses
    finally:
        with psycopg.connect(db().admin_dsn, autocommit=True) as c:
            c.execute("GRANT SELECT ON ebikeshop.job_parts TO qa_reader")


def test_real_verifier_arm_reads_data_only_after_approval(tmp_path):
    from nl2sql.m20.registry import ARMS as M20
    sql = "SELECT m.grade, COUNT(*) AS jobs FROM ebikeshop.mechanics m LEFT JOIN ebikeshop.jobs j ON j.mechanic_id = m.mechanic_id WHERE j.status = 'done' GROUP BY m.grade"

    def rules(text, kind):
        return {"analysis": "a", "ambiguous": False, "disposition": "ANSWER", "reason": "r", "sql": sql}
    eng = Engine(db().reader_dsn, Scripted(rules), "A9C5X", registry=M20, config=QAConfig())
    s = QASession(eng, principal="alice", audit_path=tmp_path / "a.jsonl")
    run = s.ask("jobs per grade")
    assert run.state == AWAITING and all(p["row_count"] == 0 for p in probes(s))
    before = len(probes(s))
    s.approve(run.run_id)
    after = probes(s)[before:]
    assert after and any(p["row_count"] for p in after)             # evidence queries, now under the approval
    assert [e["event"] for e in s.audit].index("approved") < [e["event"] for e in s.audit].index("probe", [e["event"] for e in s.audit].index("approved"))
