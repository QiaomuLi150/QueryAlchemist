"""V1.1 / B: bounded database execution. A lock held on a table the catalog preflight touches (EXPLAIN of a view over hc.bureau) must make a step, an approval and a
session construction return in seconds, fail closed, keep the approval usable, release every connection, and recover when the lock clears. Real PostgreSQL."""
import time

import psycopg
import pytest

from nl2sql.consultant import access as AX
from nl2sql.consultant.data import READER, LendingDB
from nl2sql.consultant.service import Consultation, default_engine
from nl2sql.qa import config as CF
from nl2sql.qa.session import AWAITING, PUBLISHED
from tests.test_m22 import GOOD_SQL, Script, make, plan

LIMIT = 6.0                                  # seconds: lock_timeout is set to 1.5 s below


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("v11dl"), applicants=300, unlabeled=30) as d:
        yield d


@pytest.fixture(autouse=True)
def short_deadlines(monkeypatch):
    monkeypatch.setenv("QA_LOCK_TIMEOUT_MS", "1500")
    monkeypatch.setenv("QA_PREFLIGHT_TIMEOUT_MS", "8000")
    monkeypatch.setenv("QA_CONNECT_TIMEOUT_S", "5")


class Hold:
    """An ACCESS EXCLUSIVE lock on hc.bureau held by an admin transaction (the stall of Stage 1 finding F-R1)."""

    def __init__(self, db):
        self.con = psycopg.connect(db.admin_dsn)
        self.con.execute("LOCK TABLE hc.bureau IN ACCESS EXCLUSIVE MODE")

    def release(self):
        self.con.rollback()
        self.con.close()


def timed(fn):
    t = time.perf_counter()
    try:
        return fn(), time.perf_counter() - t
    except Exception as e:  # noqa: BLE001
        return e, time.perf_counter() - t


def leaked(db):
    with psycopg.connect(db.admin_dsn, autocommit=True) as c:
        return c.execute("SELECT count(*) FILTER (WHERE state = 'idle in transaction'), count(*) FROM pg_stat_activity WHERE usename = %s AND pid <> pg_backend_pid()", (READER,)).fetchone()


def test_settings_reach_every_reader_connection(db):
    o = CF.reader_options(5000)
    assert "lock_timeout=1500" in o and "statement_timeout=5000" in o and "default_transaction_read_only=on" in o
    assert CF.reader_kwargs()["connect_timeout"] == 5
    with psycopg.connect(db.reader_dsn, **CF.reader_kwargs(preflight_ms := CF.preflight_timeout_ms())) as c:
        assert c.execute("SHOW lock_timeout").fetchone()[0] == "1500ms" and c.execute("SHOW statement_timeout").fetchone()[0] == "8s"


def test_zero_disables_each_deadline_as_in_v1(db, monkeypatch):
    monkeypatch.setenv("QA_LOCK_TIMEOUT_MS", "0")
    monkeypatch.setenv("QA_CONNECT_TIMEOUT_S", "0")
    assert "lock_timeout" not in CF.reader_options() and "connect_timeout" not in CF.reader_kwargs()


def test_a_blocked_step_returns_fails_closed_and_recovers(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "reply", "reply": "hello", "topics": [], "facts": []})
    h = Hold(db)
    try:
        out, dt = timed(lambda: c.send("hello"))
    finally:
        h.release()
    assert out["action"] == "access_unavailable" and dt < LIMIT
    assert s.seen == [] and leaked(db)[0] == 0                         # nothing reached the model; no transaction left open
    s.actions.append({"action": "reply", "reply": "hello", "topics": [], "facts": []})
    assert c.send("hello")["action"] != "access_unavailable"           # the lock cleared: the next step works with no restart


def test_a_blocked_approval_keeps_the_approval_and_publishes_once_after_release(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    run = c.run()
    assert run.state == AWAITING
    h = Hold(db)
    try:
        out, dt = timed(lambda: c.approve(run.run_id))
    finally:
        h.release()
    assert out["action"] == "access_unavailable" and dt < LIMIT
    assert run.state == AWAITING and c.ws.get("dataset") is None and c.ws.deliveries == []       # nothing executed, nothing published
    assert c.approve(run.run_id)["action"] == "published" and run.state == PUBLISHED               # the same approval, once the lock cleared
    assert leaked(db)[0] == 0


def test_a_blocked_session_construction_is_a_refusal_not_a_driver_error(db, tmp_path):
    h = Hold(db)
    try:
        out, dt = timed(lambda: Consultation(default_engine(db.reader_dsn, Script()), state_dir=tmp_path))
    finally:
        h.release()
    assert isinstance(out, Exception) and dt < LIMIT


def test_a_consultation_over_an_existing_engine_is_refused_when_its_context_cannot_be_read(db, tmp_path):
    engine = default_engine(db.reader_dsn, Script())                   # engine built while the catalog is readable
    h = Hold(db)
    try:
        out, dt = timed(lambda: Consultation(engine, state_dir=tmp_path))
    finally:
        h.release()
    assert isinstance(out, AX.AccessUnavailable) and dt < LIMIT       # the typed refusal the application shows (no psycopg error escapes)


def test_a_timeout_during_mandatory_verification_withholds_the_result(db, tmp_path):
    """The approved statement runs; the next read of the same approval (a verification check) times out: nothing is delivered, nothing stays open."""
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    run = c.run()
    real, n = c.engine.execute, [0]

    def flaky(sql, *a, **k):
        n[0] += 1
        if n[0] > 1:
            raise psycopg.errors.LockNotAvailable("canceling statement due to lock timeout")
        return real(sql, *a, **k)
    c.engine.execute = flaky
    try:
        out = c.approve(run.run_id)
    finally:
        c.engine.execute = real
    assert out["action"] == "unverified"                              # the check could not be completed: the result is not certified (the run itself ran under its approval, as in V1)
    assert c.ws.get("dataset") is None and c.ws.deliveries == []
    assert getattr(c.engine._tl, "snapshot", None) is None and leaked(db)[0] == 0


def test_a_real_lock_timeout_inside_the_snapshot_withholds_the_result_and_leaves_nothing_open(db, tmp_path):
    """The same as the injected failure above, but the timeout is PostgreSQL's own and arises INSIDE the REPEATABLE READ snapshot, in a savepoint: the second read of the approval is
    redirected to hc.previous_application (not touched by the snapshot so far, so an admin session CAN take ACCESS EXCLUSIVE on it) and waits for that lock until lock_timeout cancels it."""
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    run = c.run()
    real, n, holder = c.engine.execute, [0], []

    def second_read_meets_a_lock(sql, *a, **k):
        n[0] += 1
        if n[0] == 2:
            h = psycopg.connect(db.admin_dsn)
            h.execute("LOCK TABLE hc.previous_application IN ACCESS EXCLUSIVE MODE")
            holder.append(h)
            sql = "SELECT count(*) AS n FROM hc.previous_application"
        return real(sql, *a, **k)
    c.engine.execute = second_read_meets_a_lock
    try:
        out, dt = timed(lambda: c.approve(run.run_id))
    finally:
        c.engine.execute = real
        for h in holder:
            h.rollback()
            h.close()
    assert holder, "the lock was never taken: the approval made fewer than two reads"
    assert out["action"] == "unverified" and dt < LIMIT + 10
    assert c.ws.get("dataset") is None and c.ws.deliveries == []
    assert getattr(c.engine._tl, "snapshot", None) is None and leaked(db)[0] == 0
    s.actions.append({"action": "reply", "reply": "hello", "topics": [], "facts": []})
    assert c.send("hello")["action"] != "access_unavailable"               # the session still works once the lock is gone
