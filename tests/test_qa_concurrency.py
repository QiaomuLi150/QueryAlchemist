"""M21 bounded concurrency, thread safety and failure recovery: real embedded PostgreSQL, scripted/blocking fake chat, no LLM."""
import threading
import time

import psycopg
import pytest

from nl2sql.diag import arms as A
from nl2sql.qa.config import QAConfig
from nl2sql.qa.engine import Engine
from nl2sql.qa.session import (AWAITING, FAILED, PUBLISHED, ApprovalError, ProviderError, QASession)
from tests.qa_support import slow_sql_allowed, SQL_BIKES, Scripted, demo_rules, shared_db

db = shared_db


class SlowChat(Scripted):
    def __init__(self, rules, delay=0.0):
        super().__init__(rules)
        self.delay = delay
        self._l = threading.Lock()

    def __call__(self, messages, schema=None):
        time.sleep(self.delay)
        with self._l:
            return super().__call__(messages, schema)


def engine(chat=None, **cfg):
    return Engine(db().reader_dsn, chat or SlowChat(demo_rules), config=QAConfig(**cfg))


def run_threads(fns):
    out, errs = [None] * len(fns), []

    def w(i, f):
        try:
            out[i] = f()
        except Exception as e:  # noqa: BLE001
            errs.append(e)
            out[i] = e
    ts = [threading.Thread(target=w, args=(i, f)) for i, f in enumerate(fns)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    return out, errs


def test_many_sessions_ask_and_approve_without_cross_leakage(tmp_path):
    eng = engine(SlowChat(demo_rules, 0.02))
    sessions = [QASession(eng, principal=f"u{i}", session_id=f"s{i}", audit_path=tmp_path / f"s{i}.jsonl") for i in range(10)]

    def flow(s):
        r = s.ask("How many bikes by type?")
        s.approve(r.run_id, s.principal)
        return r
    runs, errs = run_threads([lambda s=s: flow(s) for s in sessions])
    assert not errs and all(r.state == PUBLISHED for r in runs)
    ids = [r.run_id for r in runs]
    assert len(set(ids)) == 10 and len({r.approval.digest for r in runs}) == 10          # digests are bound to session + principal
    for i, (s, r) in enumerate(zip(sessions, runs)):
        assert list(s.runs) == [r.run_id] and r.approval.principal == f"u{i}" and r.approval.session_id == f"s{i}"
        assert {e["session"] for e in s.audit} == {f"s{i}"} and {e["run"] for e in s.audit if e["run"]} == {r.run_id}
        assert r.publication.provenance["approved_by"] == f"u{i}"
    other = sessions[1]
    with pytest.raises(KeyError):
        other.approve(runs[0].run_id)                                                      # a run id from another session does not exist here
    assert eng.peak_concurrency <= 4


def test_cross_session_approval_cannot_be_replayed(tmp_path):
    eng = engine()
    a, b = QASession(eng, "alice", "sa"), QASession(eng, "alice", "sb")
    ra = a.ask("bikes by type")
    rb = b.ask("bikes by type")
    assert ra.approval.digest != rb.approval.digest                                         # same SQL + principal, different session -> different digest
    b.runs[ra.run_id] = ra                                                                  # even a smuggled run object fails the session binding
    with pytest.raises(ApprovalError) as e:
        b.approve(ra.run_id, "alice")
    assert e.value.reason in ("schema_changed", "sql_changed") and ra.executions == 0


def test_concurrency_is_bounded_and_excess_requests_queue():
    eng = engine(SlowChat(demo_rules, 0.25), max_concurrent_runs=2, queue_timeout_s=30)
    sessions = [QASession(eng, "u", f"s{i}") for i in range(6)]
    t0 = time.time()
    runs, errs = run_threads([lambda s=s: s.ask("bikes by type") for s in sessions])
    assert not errs and all(r.state == AWAITING for r in runs)
    assert eng.peak_concurrency == 2 and eng._active == 0                                   # never more than 2, all slots released
    assert time.time() - t0 >= 0.25 * 2 * 3 * 0.8                                           # 6 runs x 2 chat calls at 2 at a time
    assert max(r.timings.get("queue", {}).get("ms", 0) for r in runs) > 200                 # queued runs report their wait


def test_queue_timeout_gives_a_clear_busy_failure_and_retry_recovers():
    chat = SlowChat(demo_rules, 0.0)
    eng = engine(chat, max_concurrent_runs=1, queue_timeout_s=0.3)
    gate = threading.Event()

    class Blocker(SlowChat):
        def __call__(self, messages, schema=None):
            gate.wait(5)
            return super().__call__(messages, schema)
    eng.chat = Blocker(demo_rules)
    s1, s2 = QASession(eng, "u", "s1"), QASession(eng, "u", "s2")
    t = threading.Thread(target=lambda: s1.ask("bikes by type"))
    t.start()
    time.sleep(0.2)
    r2 = s2.ask("bikes by type")                                                            # no slot within 0.3 s
    assert r2.state == FAILED and r2.error["kind"] == "busy" and "busy" in r2.error["message"] and r2.error["retryable"]
    gate.set()
    t.join(10)
    assert eng._active == 0
    r3 = s2.retry(r2.run_id)
    assert r3.state == AWAITING and r3.parent_run_id == r2.run_id and r3.run_id != r2.run_id


def test_double_click_race_executes_exactly_once(tmp_path):
    eng = engine()
    n = {"x": 0}
    real = eng.execute
    eng.execute = lambda sql: (n.__setitem__("x", n["x"] + 1), time.sleep(0.1), real(sql))[2]
    s = QASession(eng, "alice", "s1", audit_path=tmp_path / "a.jsonl")
    r = s.ask("bikes by type")
    out, errs = run_threads([lambda: s.approve(r.run_id, "alice", r.sql) for _ in range(8)])
    assert not errs and n["x"] == 1 and r.executions == 1 and s.usage["executions"] == 1 and r.state == PUBLISHED
    ev = [e["event"] for e in s.audit]
    assert ev.count("approved") == 1 and ev.count("published") == 1 and ev.count("approve_replayed") == 7


def test_model_error_mid_run_recovers_into_a_retryable_failed_run():
    calls = {"n": 0}

    def rules(text, kind):
        calls["n"] += 1
        if calls["n"] == 2:
            return ProviderError("boom")                  # raised by the chat on the second call (after the screen)
        if calls["n"] == 4:
            return TimeoutError("slow")
        return demo_rules(text, kind)
    eng = engine(Scripted(rules))
    s = QASession(eng, "alice", "s1")
    r = s.ask("bikes by type")
    assert r.state == FAILED and r.error["kind"] == "provider" and r.error["retryable"] and r.approval is None and r.executions == 0
    r2 = s.retry(r.run_id)
    assert r2.state == FAILED and r2.error["kind"] == "provider"                          # TimeoutError is retryable too
    r3 = s.retry(r2.run_id)
    assert r3.state == AWAITING and eng._active == 0                                       # slot released after every failure
    s.approve(r3.run_id)
    assert r3.state == PUBLISHED and [x for x in s.order] == [r.run_id, r2.run_id, r3.run_id]


@pytest.mark.usefixtures("slow_sql_allowed")
def test_database_connection_drop_during_execution_recovers():
    state = {"first": True}

    class Arm:
        def __call__(self, q, tables, samples, chat, run):
            sql = "SELECT pg_sleep(8), 1 AS one" if state["first"] else SQL_BIKES
            state["first"] = False
            return A.Result(arm="PX", status="answer", sql=sql, calls=0)
    eng = Engine(db().reader_dsn, Scripted(demo_rules), "PX", registry={"PX": Arm()}, config=QAConfig(statement_timeout_ms=30000))
    s = QASession(eng, "alice", "s1")
    r = s.ask("q")
    assert r.state == AWAITING

    def killer():
        with psycopg.connect(db().admin_dsn, autocommit=True) as c:
            for _ in range(100):
                n = c.execute("SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE usename='qa_reader' AND query LIKE '%pg_sleep(8)%' AND pid<>pg_backend_pid()").fetchone()[0]
                if n:
                    return
                time.sleep(0.1)
    k = threading.Thread(target=killer)
    k.start()
    t0 = time.time()
    s.approve(r.run_id)
    k.join(10)
    assert time.time() - t0 < 7 and r.state == FAILED and r.error["kind"] == "execution" and r.error["retryable"]
    r2 = s.retry(r.run_id)
    assert r2.state == AWAITING and r2.sql == SQL_BIKES
    s.approve(r2.run_id)
    assert r2.state == PUBLISHED and r.publication is None


def test_database_unreachable_at_approval_keeps_the_approval_valid():
    eng = engine()
    s = QASession(eng, "alice", "s1")
    r = s.ask("bikes by type")
    good = eng.dsn
    from psycopg.conninfo import make_conninfo
    eng.dsn = make_conninfo(good, host="127.0.0.1", port="1", connect_timeout="2")          # nothing listens there
    with pytest.raises(ApprovalError) as e:
        s.approve(r.run_id)
    assert e.value.reason == "db_unavailable" and r.state == AWAITING and not r.approval.consumed and r.executions == 0
    eng.dsn = good                                                                          # database is back: the same approval still works
    s.approve(r.run_id)
    assert r.state == PUBLISHED and r.executions == 1


@pytest.mark.usefixtures("slow_sql_allowed")
def test_resource_limits_hold_under_concurrency():
    class Arm:
        def __call__(self, q, tables, samples, chat, run):
            sql = {"cap": "SELECT a.bike_id FROM ebikeshop.bikes a CROSS JOIN ebikeshop.bikes b",
                   "slow": "SELECT pg_sleep(3)", "ok": SQL_BIKES}[q]
            return A.Result(arm="PX", status="answer", sql=sql)
    eng = Engine(db().reader_dsn, Scripted(demo_rules), "PX", registry={"PX": Arm()}, config=QAConfig(row_cap=100, statement_timeout_ms=400))
    jobs = ["cap", "slow", "ok"] * 4
    sessions = [QASession(eng, "u", f"s{i}") for i in range(len(jobs))]

    def go(s, q):
        r = s.ask(q)
        s.approve(r.run_id)
        return r
    runs, errs = run_threads([lambda s=s, q=q: go(s, q) for s, q in zip(sessions, jobs)])
    assert not errs
    for q, r in zip(jobs, runs):
        if q == "cap":
            assert r.state == PUBLISHED and len(r.publication.rows) == 100 and r.publication.truncated
        elif q == "slow":
            assert r.state == FAILED and r.error["kind"] == "timeout"
        else:
            assert r.state == PUBLISHED and len(r.publication.rows) == 5
