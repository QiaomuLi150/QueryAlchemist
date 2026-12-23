"""Phase D lifecycle tests: real embedded Postgres (pgserver) + scripted chat; no LLM, no network."""
import datetime as dt
import json
import threading

import psycopg
import pytest

from nl2sql.diag import arms as A
from nl2sql.qa import charts
from nl2sql.qa import authorization as AUTH
from nl2sql.qa.engine import Engine, introspect
from nl2sql.qa.session import (AWAITING, CLARIFY, DECLINED, EXPIRED, FAILED, INVALIDATED, PUBLISHED, REJECTED, ApprovalError, ExecutionFailed,
                               ProviderError, QASession)
from tests.qa_support import slow_sql_allowed, SQL_BIKES, SQL_LABOUR, Scripted, demo_rules, screen, shared_db


@pytest.fixture(scope="module")
def db():
    return shared_db()


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(db, rules=demo_rules, tmp=None, clock=None, **kw):
    eng = Engine(db.reader_dsn, Scripted(rules), **kw)
    n = {"execute": 0}
    real = eng.execute

    def counted(sql):
        n["execute"] += 1
        return real(sql)
    eng.execute = counted
    sess = QASession(eng, principal="alice", session_id="s1", clock=clock or Clock(), audit_path=(tmp / "audit.jsonl") if tmp else None, ttl_seconds=60)
    return eng, sess, n


def sql_rules(sql):
    return lambda text, kind: screen() if kind == "screen" else {"sql": sql}


# ---------------------------------------------------------------- engine / catalog
def test_authorized_tables_come_from_role_privileges_and_exclude_restricted(db):
    eng = Engine(db.reader_dsn, Scripted(demo_rules))
    assert "ebikeshop.mechanic_pay" in db.restricted
    assert "ebikeshop.mechanic_pay" not in eng.allowed and len(eng.allowed) == 6
    assert all(t["table_id"] != "ebikeshop.mechanic_pay" for t in introspect(db.reader_dsn))
    jobs = next(t for t in eng.tables if t["table_id"] == "ebikeshop.jobs")
    assert jobs["primary_key"] == ["job_id"] and {f["references_table"] for f in jobs["foreign_keys"]} == {"ebikeshop.bikes", "ebikeshop.mechanics"}
    assert eng.samples["ebikeshop.bikes"]["bike_type"] == ["cargo", "city", "fold", "mtb", "trek"]
    assert "full_name" not in eng.samples.get("ebikeshop.customers", {})            # high-cardinality text is not sampled


def test_arm_is_pluggable(db):
    assert Engine(db.reader_dsn, Scripted(demo_rules), "D6A").arm_name == "D6A"
    with pytest.raises(KeyError):
        Engine(db.reader_dsn, Scripted(demo_rules), "NOPE")


# ---------------------------------------------------------------- happy path
def test_answer_propose_approve_execute_publish_with_audit_and_usage(db, tmp_path):
    eng, s, n = make(db, tmp=tmp_path)
    run = s.ask("How many bikes of each type?")
    assert (run.disposition, run.state, run.sql) == ("ANSWER", AWAITING, SQL_BIKES)
    assert n["execute"] == 0 and run.publication is None                 # nothing published before approval
    s.approve(run.run_id, "alice", run.sql)
    assert run.state == PUBLISHED and n["execute"] == 1
    pub = run.publication
    assert pub.columns == ["bike_type", "bikes"] and sum(r[1] for r in pub.rows) == 50
    assert pub.chart and pub.chart.kind == "bar"
    p = pub.provenance
    assert p["arm"] == "D6" and p["approved_by"] == "alice" and p["chat_calls"] == 2 and p["row_count"] == 5
    assert "ebikeshop.mechanic_pay" not in p["authorized_tables"]
    assert s.usage["chat_calls"] == 2 and s.usage["executions"] == 1 and s.usage["prompt_tokens"] > 0
    events = [json.loads(x)["event"] for x in (tmp_path / "audit.jsonl").read_text().splitlines()]
    core = [e for e in events if e not in ("probe", "profile", "source_statement")]       # M21 instrumentation events are additive; M22.4: every gateway decision is audited
    assert core == ["question", "screened", "approval_issued", "approved", "published"]
    gate = [e for e in s.audit if e["event"] == "source_statement"]
    assert [(e["operation"], e["disposition"]) for e in gate] == [("approved", "admitted")] and gate[0]["statement_sha256"] == AUTH.statement_id(SQL_BIKES)
    assert [e["event"] for e in s.audit] == events


def test_ask_reply_then_propose_uses_original_question_clarification_and_readings(db):
    eng, s, n = make(db)
    run = s.ask("What is our revenue?")
    assert (run.disposition, run.state) == ("ASK", CLARIFY) and "labour" in run.clarification
    assert [r["label"] for r in run.readings] == ["labour fees", "parts sales"]
    s.reply(run.run_id, "parts revenue")
    assert run.state == AWAITING and "job_parts" in run.sql
    last_prompt = eng.chat.prompts[-1]
    assert "What is our revenue?" in last_prompt and "Do you mean labour revenue or parts revenue?" in last_prompt and "labour fees; parts sales" in last_prompt and "parts revenue" in last_prompt
    s.approve(run.run_id, "alice")
    assert run.state == PUBLISHED and run.publication.rows[0][0] is not None and run.publication.provenance["clarification_rounds"] == 1
    assert run.publication.chart is None                                    # 1x1 result: no chart


def test_clarification_budget_forces_an_answer(db):
    asks = lambda text, kind: (screen("ASK", clarification="which?", readings=[{"label": "l", "sql": SQL_LABOUR}, {"label": "p", "sql": "SELECT SUM(qty * unit_price) AS revenue FROM ebikeshop.job_parts"}])
                               if kind == "screen" else {"sql": SQL_LABOUR})
    eng, s, _ = make(db, asks)
    run = s.ask("revenue?")
    s.reply(run.run_id, "dunno")
    s.reply(run.run_id, "still dunno")
    assert run.state == AWAITING and run.sql == SQL_LABOUR                  # third round: no-screen variant D6A answers


def test_decline(db):
    eng, s, n = make(db)
    run = s.ask("What is the mechanics' hourly wage?")
    assert (run.disposition, run.state) == ("DECLINE", DECLINED) and "authorized" in run.reason
    assert run.approval is None and n["execute"] == 0
    with pytest.raises(ApprovalError):
        s.approve(run.run_id)


def test_reject(db):
    eng, s, n = make(db)
    run = s.ask("bikes by type")
    s.reject(run.run_id)
    assert run.state == REJECTED and run.approval.invalidated == "rejected_by_user"
    with pytest.raises(ApprovalError):
        s.approve(run.run_id)
    assert n["execute"] == 0


# ---------------------------------------------------------------- approval binding
def test_approval_invalidated_when_sql_differs(db):
    eng, s, n = make(db)
    run = s.ask("bikes by type")
    with pytest.raises(ApprovalError) as e:
        s.approve(run.run_id, "alice", sql=run.sql + " ")
    assert e.value.reason == "sql_changed" and run.state == INVALIDATED and n["execute"] == 0
    with pytest.raises(ApprovalError):                                      # the invalidated approval stays dead
        s.approve(run.run_id, "alice", sql=SQL_BIKES)


def test_edit_invalidates_old_approval_and_issues_a_new_bound_one(db):
    eng, s, n = make(db)
    run = s.ask("bikes by type")
    old = run.approval
    edited = "SELECT brand, COUNT(*) AS n FROM ebikeshop.bikes GROUP BY brand ORDER BY brand"
    s.edit_sql(run.run_id, edited)
    assert old.invalidated == "sql_edited" and run.approval is not old and run.approval.digest != old.digest and run.state == AWAITING
    s.approve(run.run_id, "alice")
    assert run.publication.sql == edited and n["execute"] == 1


def test_edit_to_unsafe_sql_is_rejected_and_leaves_no_approval(db):
    eng, s, n = make(db)
    run = s.ask("bikes by type")
    for bad in ("SELECT * FROM ebikeshop.mechanic_pay", "DELETE FROM ebikeshop.bikes", "SELECT 1; DROP TABLE ebikeshop.bikes"):
        run = s.ask("bikes by type")
        with pytest.raises(ApprovalError) as e:
            s.edit_sql(run.run_id, bad)
        assert e.value.reason == "edit_rejected" and run.state == INVALIDATED
        with pytest.raises(ApprovalError):
            s.approve(run.run_id)
    assert n["execute"] == 0


def test_approval_invalidated_by_schema_change(db):
    eng, s, n = make(db)
    run = s.ask("bikes by type")
    admin = psycopg.connect(db.admin_dsn, autocommit=True)
    try:
        admin.execute("ALTER TABLE ebikeshop.bikes ADD COLUMN extra_note text")
        with pytest.raises(ApprovalError) as e:
            s.approve(run.run_id, "alice")
        assert e.value.reason == "schema_changed" and run.state == INVALIDATED and n["execute"] == 0
    finally:
        admin.execute("ALTER TABLE ebikeshop.bikes DROP COLUMN IF EXISTS extra_note")
        admin.close()
    retry = s.retry(run.run_id)                                             # a new run, bound to the (restored) schema, works
    s.approve(retry.run_id, "alice")
    assert retry.state == PUBLISHED and retry.run_id != run.run_id


def test_approval_invalidated_by_privilege_change(db):
    eng, s, n = make(db)
    run = s.ask("bikes by type")
    admin = psycopg.connect(db.admin_dsn, autocommit=True)
    try:
        admin.execute("REVOKE SELECT ON ebikeshop.parts FROM qa_reader")
        with pytest.raises(ApprovalError) as e:
            s.approve(run.run_id, "alice")
        assert e.value.reason == "schema_changed"
    finally:
        admin.execute("GRANT SELECT ON ebikeshop.parts TO qa_reader")
        admin.close()


def test_approval_expires(db):
    clock = Clock()
    eng, s, n = make(db, clock=clock)
    run = s.ask("bikes by type")
    clock.t += 61
    with pytest.raises(ApprovalError) as e:
        s.approve(run.run_id, "alice")
    assert e.value.reason == "expired" and run.state == EXPIRED and n["execute"] == 0
    new = s.retry(run.run_id)
    assert new.state == AWAITING and new.approval is not run.approval and new.approval.expires_at > run.approval.expires_at


def test_wrong_principal_cannot_approve_or_burn_the_approval(db):
    eng, s, n = make(db)
    run = s.ask("bikes by type")
    with pytest.raises(ApprovalError) as e:
        s.approve(run.run_id, "mallory")
    assert e.value.reason == "wrong_principal" and run.state == AWAITING and n["execute"] == 0
    s.approve(run.run_id, "alice")
    assert run.state == PUBLISHED
    assert any(a["event"] == "approve_denied" for a in s.audit)


def test_approval_digest_binds_session(db):
    eng, s1, _ = make(db)
    run = s1.ask("bikes by type")
    other = QASession(eng, principal="alice", session_id="other", clock=s1.clock)
    other.runs[run.run_id] = run                                            # smuggle the run into another session
    with pytest.raises(ApprovalError) as e:
        other.approve(run.run_id, "alice")
    assert e.value.reason in ("sql_changed", "schema_changed")              # digest mismatch: bound to session s1


# ---------------------------------------------------------------- restricted table / writes
@pytest.mark.parametrize("sql", ["SELECT * FROM ebikeshop.mechanic_pay", "SELECT m.full_name, p.bank_iban FROM ebikeshop.mechanics m JOIN ebikeshop.mechanic_pay p USING (mechanic_id)",
                                 "WITH x AS (SELECT * FROM ebikeshop.mechanic_pay) SELECT * FROM x", "SELECT * FROM mechanic_pay"])
def test_restricted_table_rejected_by_check_sql_and_by_the_database_role(db, sql):
    eng = Engine(db.reader_dsn, Scripted(demo_rules))
    assert A.check_sql(sql, eng.allowed)                                    # layer 1: statement check
    with pytest.raises(psycopg.Error):                                      # layer 2: the DB role itself (every check bypassed)
        with psycopg.connect(db.reader_dsn) as con:
            con.execute(sql)
    with pytest.raises(ExecutionFailed) as e:
        eng.execute(sql)
    assert e.value.kind == "rejected"


def test_model_proposing_restricted_table_never_reaches_approval(db):
    eng, s, n = make(db, sql_rules("SELECT bank_iban FROM ebikeshop.mechanic_pay"))
    run = s.ask("show bank details")
    assert run.state == FAILED and run.approval is None and n["execute"] == 0
    assert any("unauthorized relation" in i for i in run.issues)


@pytest.mark.parametrize("sql", ["INSERT INTO ebikeshop.parts VALUES (999,'x','y',true,1)", "UPDATE ebikeshop.parts SET list_price = 0", "DROP TABLE ebikeshop.parts",
                                 "DELETE FROM ebikeshop.parts", "SELECT 1; DELETE FROM ebikeshop.parts", "CREATE TABLE ebikeshop.zz(a int)"])
def test_writes_rejected_by_check_sql_and_by_read_only_role(db, sql):
    eng = Engine(db.reader_dsn, Scripted(demo_rules))
    assert A.check_sql(sql, eng.allowed)
    with pytest.raises(psycopg.Error):
        with psycopg.connect(db.reader_dsn) as con:                         # role default is read-only + no privilege
            con.execute(sql)
    with pytest.raises(ExecutionFailed):
        eng.execute(sql)
    with psycopg.connect(db.admin_dsn) as c:
        assert c.execute("SELECT count(*) FROM ebikeshop.parts").fetchone()[0] == 24


def test_select_that_writes_through_a_function_still_cannot_write(db):
    eng = Engine(db.reader_dsn, Scripted(demo_rules))
    sql = "SELECT * FROM ebikeshop.parts FOR UPDATE"
    grant = AUTH.Grant("test", "test", "test", eng.schema_fingerprint(), frozenset(eng.allowed), AUTH.statement_id(sql))     # even as the approved statement itself
    with eng.granted(grant), pytest.raises(psycopg.Error):
        eng._select(sql, 5, 3000)


# ---------------------------------------------------------------- error recovery / idempotency
@pytest.mark.usefixtures("slow_sql_allowed")
def test_execution_timeout_then_retry_creates_a_new_run(db):
    slow = sql_rules("SELECT pg_sleep(0.6) AS s FROM ebikeshop.bikes LIMIT 1")
    eng, s, n = make(db, slow)
    run = s.ask("slow thing")
    assert run.state == AWAITING
    eng.timeout_ms = 100
    s.approve(run.run_id, "alice")
    assert run.state == FAILED and run.error["kind"] == "timeout" and run.error["retryable"] and run.approval.consumed
    eng.chat.rules = sql_rules(SQL_BIKES)
    eng.timeout_ms = 5000
    new = s.retry(run.run_id)
    assert new.run_id != run.run_id and new.parent_run_id == run.run_id and new.state == AWAITING and new.approval is not run.approval
    s.approve(new.run_id, "alice")
    assert new.state == PUBLISHED and run.state == FAILED and run.executions == 1 and new.executions == 1
    s.approve(run.run_id, "alice")                                          # the consumed approval of the failed run is never re-used
    assert run.state == FAILED and run.executions == 1 and n["execute"] == 2


def test_execution_error_is_reported_and_retry_gets_the_error_as_hint(db):
    eng, s, n = make(db)
    run = s.ask("bikes by type")
    real = eng.execute
    eng.execute = lambda sql: (_ for _ in ()).throw(ExecutionFailed("execution", 'relation "x" does not exist'))
    s.approve(run.run_id, "alice")
    assert run.state == FAILED and run.error["kind"] == "execution" and "does not exist" in run.error["message"]
    eng.execute = real
    new = s.retry(run.run_id)
    assert "does not exist" in eng.chat.prompts[-1]
    s.approve(new.run_id, "alice")
    assert new.state == PUBLISHED


def test_provider_timeout_is_shown_and_retry_works(db):
    state = {"fail": True}

    def rules(text, kind):
        if state["fail"]:
            return ProviderError("APITimeoutError: Request timed out.")
        return demo_rules(text, kind)
    eng, s, n = make(db, rules)
    run = s.ask("bikes by type")
    assert run.state == FAILED and run.error["kind"] == "provider" and run.error["retryable"]
    assert s.usage["chat_calls"] == 1                                       # the attempt is counted
    state["fail"] = False
    new = s.retry(run.run_id)
    assert new.run_id != run.run_id and new.state == AWAITING
    with pytest.raises(ApprovalError):
        s.retry(new.run_id)                                                 # only failed/invalid runs are retryable


def test_approving_twice_executes_once(db):
    eng, s, n = make(db)
    run = s.ask("bikes by type")
    s.approve(run.run_id, "alice")
    first = run.publication
    s.approve(run.run_id, "alice")
    assert n["execute"] == 1 and run.publication is first and any(a["event"] == "approve_replayed" for a in s.audit)


def test_concurrent_double_click_executes_once(db):
    eng, s, n = make(db)
    run = s.ask("bikes by type")
    ts = [threading.Thread(target=lambda: s.approve(run.run_id, "alice")) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert n["execute"] == 1 and run.state == PUBLISHED


def test_row_cap_truncates_the_published_result(db):
    eng, s, n = make(db, sql_rules("SELECT job_id, labour_fee FROM ebikeshop.jobs ORDER BY job_id"), row_cap=10)
    run = s.ask("all jobs")
    s.approve(run.run_id, "alice")
    assert len(run.publication.rows) == 10 and run.publication.truncated and run.publication.provenance["truncated"]


# ---------------------------------------------------------------- charts
def test_chart_choice():
    assert charts.choose_chart(["k", "n"], [["a", 1], ["b", 2]]).kind == "bar"
    assert charts.choose_chart(["d", "n"], [[dt.date(2024, 1, 1), 1], [dt.date(2024, 2, 1), 2]]).kind == "line"
    assert charts.choose_chart(["d", "n"], [["2024-01-01", 1], ["2024-02-01", 2]]).kind == "line"
    assert charts.choose_chart(["a", "b", "c"], [[1, 2, 3], [4, 5, 6]]) is None
    assert charts.choose_chart(["n"], [[1], [2]]) is None
    assert charts.choose_chart(["a", "b"], [["x", "y"], ["z", "w"]]) is None
    assert charts.choose_chart(["a", "b"], [["x", 1]]) is None
