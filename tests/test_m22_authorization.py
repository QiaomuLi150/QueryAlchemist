"""G3: no analytical read of source data before a matching approval. Judged by PostgreSQL's statement log, not by application counters.
Real PostgreSQL (disposable, synthetic data), scripted model."""
import threading

import psycopg
import pytest

from nl2sql.consultant.data import READER, LendingDB
from nl2sql.qa import authorization as AUTH
from nl2sql.qa.engine import ProbeExecutor, ProbeRefused, RefusedSQL
from nl2sql.qa.session import AWAITING, FAILED, PUBLISHED, REVISED, ApprovalError, ProviderError
from tests.pg_monitor import Monitor
from tests.test_m22 import GOOD_SQL, Script, ask, changes, make, plan

COUNT = "SELECT count(*) AS n FROM hc.application"
DEFECT = ("SELECT a.sk_id_curr, count(*) AS credits FROM hc.application a LEFT JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr "
          "GROUP BY a.sk_id_curr")                                  # applicants with no credit are counted as 1: confirmed only by data
REPAIRED = DEFECT.replace("count(*)", "count(b.sk_id_bureau)")


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("authz"), applicants=300, unlabeled=30) as d:
        yield d


@pytest.fixture()
def world(db, tmp_path):
    c, s = make(db, tmp_path)
    return c, s, Monitor(db)                 # the mark is set after startup (catalog and stored-value discovery)


def source_question(c, s, sql=COUNT, text="how many applicants are there?"):
    s.actions.append(ask(text, "all_data"))
    s.sql.append(sql)
    c.send(text)
    run = c.lookup_run()
    assert run is not None and run.state == AWAITING, c.ws.messages[-1]
    return run


def executed(monitor, sql):
    """Times the statement ran, as the engine sends it."""
    want = " ".join(sql.split())
    shaped = lambda x: x.startswith("SELECT * FROM (") or (x.upper().startswith("DECLARE") and "FOR SELECT * FROM (" in x)           # a dataset is read through a cursor
    return sum(want in " ".join(x.split()) and shaped(x) for x in monitor.reads())


def pending_dataset(c, s):
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    assert c.run().state == AWAITING, c.ws.messages[-1]
    return c.run()


# ------------------------------------------------------------------ the monitor itself
def test_the_monitor_sees_a_real_read_and_not_a_plan(db, world):
    _, _, monitor = world
    with psycopg.connect(db.reader_dsn) as con:
        con.execute("EXPLAIN SELECT count(*) FROM hc.application")
    assert monitor.reads() == [] and len(monitor.plans()) == 1
    with psycopg.connect(db.reader_dsn) as con:
        con.execute("SELECT count(*) FROM hc.application")
    assert len(monitor.reads()) == 1


# ------------------------------------------------------------------ before approval
def test_a_source_question_reads_nothing_until_approved(world):
    """The independent review's reproduction: an ordinary whole-source count."""
    c, s, monitor = world
    run = source_question(c, s)
    assert monitor.reads() == [], monitor.reads()
    assert monitor.plans(), "the query should have been planned (static check)"
    assert run.executions == 0
    monitor.mark()
    assert c.approve(run.run_id)["action"] == "answered"
    assert executed(monitor, COUNT) == 1


def test_planning_and_writing_a_dataset_query_reads_nothing(world):
    c, s, monitor = world
    s.actions += [{"action": "recommend", "objective": "repayment", "objective_changed": False, "reply": "Options.", "recommended": 0, "question": "",
                   "options": [{"title": "Risk", "approach_type": "classification", "feasibility": "feasible", "what_you_get": "x",
                                "columns": ["hc.application.amt_income_total", "hc.bureau.sk_id_bureau"], "needs_outcome": True, "limitations": []}]},
                  {"action": "profile", "columns": ["hc.application.amt_income_total", "hc.application.name_contract_type"]},
                  {"action": "reply", "reply": "Here is what I know."}]
    c.send("who struggles to repay?")
    c.send("tell me about income")
    run = pending_dataset(c, s)
    assert monitor.reads() == [], monitor.reads()
    assert c.ws.plan.get("population_count") is None
    monitor.mark()
    assert c.approve(run.run_id)["action"] == "published"
    assert executed(monitor, GOOD_SQL) >= 1 and c.ws.plan["population_count"] > 0
    assert c.ws.get("validation")["ok"], c.ws.get("validation")["checks"]


@pytest.mark.parametrize("bad", ["SELECT count(*) FROM hc.application WHERE nope = 1", "SELECT * FROM hc_restricted.applicant_identity",
                                 "DELETE FROM hc.application", "SELECT pg_sleep(1) FROM hc.application"])
def test_invalid_or_unauthorized_proposals_are_refused_without_reading(world, bad):
    c, s, monitor = world
    s.actions.append(ask("q", "all_data"))
    s.sql += [bad] * 6
    c.send("q")
    run = c.lookup_run()
    assert monitor.reads() == [], monitor.reads()
    assert run is None or run.state != AWAITING or run.sql != bad


def test_user_edited_sql_is_checked_without_running_it(world):
    c, s, monitor = world
    run = source_question(c, s)
    c.qa.edit_sql(run.run_id, "SELECT count(*) AS n FROM hc.bureau")
    assert monitor.reads() == []


def test_model_and_database_failures_open_no_way_around_approval(world):
    c, s, monitor = world
    s.actions.append(ProviderError("model down"))
    assert c.send("how many applicants?")["action"] == "failed"
    s.actions.append(ask("how many applicants?", "all_data"))
    s.sql.append(ProviderError("model down"))
    c.send("how many applicants?")
    assert monitor.reads() == []
    run = c.lookup_run()
    if run is not None and run.state == FAILED:
        s.sql.append(COUNT)
        c.retry_sql(run.run_id)
    assert monitor.reads() == []


def test_a_database_failure_during_execution_does_not_re_run_anything(world):
    c, s, monitor = world
    run = source_question(c, s)
    real, calls = c.engine.execute, []

    def broken(sql):
        calls.append(sql)
        raise RuntimeError("connection reset")
    c.engine.execute = broken
    assert c.approve(run.run_id)["action"] == "failed" and calls == [COUNT]
    assert c.approve(run.run_id)["action"] != "answered" and calls == [COUNT]          # the consumed approval does not execute again
    c.engine.execute = real
    s.sql.append(COUNT)
    c.retry_sql(run.run_id)
    assert monitor.reads() == [] and c.lookup_run().state == AWAITING and c.lookup_run().run_id != run.run_id


# ------------------------------------------------------------------ approvals that must not execute
def test_a_rejected_approval_executes_nothing(world):
    c, s, monitor = world
    run = source_question(c, s)
    c.qa.reject(run.run_id)
    with pytest.raises(ApprovalError):
        c.qa.approve(run.run_id)
    assert monitor.reads() == []


def test_an_expired_approval_executes_nothing(world):
    c, s, monitor = world
    run = source_question(c, s)
    c.qa.clock = lambda: run.approval.expires_at + 1
    assert c.approve(run.run_id)["action"] == "refused" and monitor.reads() == []


def test_a_stale_approval_after_a_plan_change_executes_nothing(world):
    c, s, monitor = world
    run = pending_dataset(c, s)
    s.actions.append({"action": "revise", "reply": "x", "changes": changes(remove_columns=["bureau_credits"])})
    c.send("drop the bureau count")
    assert c.approve(run.run_id)["action"] == "stale" and monitor.reads() == []


def test_an_approval_is_bound_to_the_plan_it_was_written_for(world):
    c, s, monitor = world
    run = pending_dataset(c, s)
    c.ws.plan["population"] = "someone else"                       # a plan change that bypassed the normal invalidation
    assert c.approve(run.run_id)["action"] == "refused" and monitor.reads() == []


def test_changed_sql_needs_a_new_approval(world):
    c, s, monitor = world
    run = source_question(c, s)
    with pytest.raises(ApprovalError) as e:
        c.qa.approve(run.run_id, sql="SELECT count(*) AS n FROM hc.bureau")
    assert e.value.reason == "sql_changed" and monitor.reads() == []


def test_another_principal_cannot_execute(world):
    c, s, monitor = world
    run = source_question(c, s)
    with pytest.raises(ApprovalError):
        c.qa.approve(run.run_id, principal="someone_else")
    assert monitor.reads() == []


def test_a_permission_change_voids_the_approval(db, world):
    c, s, monitor = world
    run = pending_dataset(c, s)
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute(f"REVOKE SELECT ON hc.bureau FROM {READER}")
    try:
        assert c.approve(run.run_id)["action"] in ("stale", "refused", "access_changed") and run.executions == 0      # M24-Q-R1: the preflight reports the change first
        assert executed(monitor, GOOD_SQL) == 0
    finally:
        with psycopg.connect(db.admin_dsn, autocommit=True) as a:
            a.execute(f"GRANT SELECT ON hc.bureau TO {READER}")


# ------------------------------------------------------------------ once only
def test_repeated_approval_executes_once(world):
    c, s, monitor = world
    run = source_question(c, s)
    for _ in range(3):
        c.qa.approve(run.run_id)
    assert executed(monitor, COUNT) == 1


def test_concurrent_approval_executes_once(world):
    c, s, monitor = world
    run = source_question(c, s)
    errors = []

    def click():
        try:
            c.qa.approve(run.run_id)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=click) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and executed(monitor, COUNT) == 1 and run.executions == 1


# ------------------------------------------------------------------ the boundary itself
def test_no_query_can_be_sent_without_a_grant(world):
    c, _, monitor = world
    for attempt in (lambda: c.engine._select(COUNT, 10, 1000), lambda: c.engine.execute(COUNT), lambda: c.disc.count_population("")):
        with pytest.raises(Exception) as e:
            attempt()
        assert "approval" in str(e.value).lower(), e.value
    with pytest.raises(ProbeRefused):
        ProbeExecutor(c.engine)(COUNT)
    assert monitor.reads() == []


def test_a_grant_covers_only_its_relations_and_ends_with_the_block(world):
    c, s, monitor = world
    run = source_question(c, s)
    c.approve(run.run_id)
    monitor.mark()
    with c.qa.granted(run):                                                     # M22.4-R2: a direct source question's grant is EXACT: its statement and nothing else
        assert c.engine._select(run.approval.sql, 10, 1000)[1][0][0] == 330
        with pytest.raises(ProbeRefused):
            ProbeExecutor(c.engine)(COUNT)                                      # no verification read, even on the statement's own relation
        with pytest.raises(ProbeRefused):
            ProbeExecutor(c.engine)("SELECT count(*) FROM hc.bureau")           # not in the approved query
        with pytest.raises(AUTH.NotAuthorized):
            c.engine._select("SELECT count(*) FROM hc.bureau", 10, 1000)         # not the approved statement
    with pytest.raises(AUTH.NotAuthorized):
        c.engine._select(COUNT, 10, 1000)
    assert len(monitor.reads()) == 1


def test_a_grant_cannot_be_made_from_an_unapproved_request(world):
    c, s, _ = world
    run = source_question(c, s)
    with pytest.raises(AUTH.NotAuthorized):
        c.qa.granted(run)


# ------------------------------------------------------------------ verification after approval
def test_a_joined_source_question_runs_alone_and_says_it_was_not_checked(world):
    """M22.4-R1 containment (was: a repair found after approval is not run without a new approval). Which applicants reach this joined statement's result depends
    on bureau rows, so no per-relation scope is sound: the approval is EXACT, the evidence review that used to find this fan-out defect is skipped (audited) and
    the answer says it was not checked. The revision lifecycle itself is pinned by the dataset test below, under the plan's scope."""
    c, s, monitor = world
    run = source_question(c, s, DEFECT, "how many bureau credits does each applicant have?")
    assert "Approving runs **this query alone**" in c.ws.messages[-1]["text"]
    assert monitor.reads() == []
    s.repairs.append(REPAIRED)
    monitor.mark()
    assert c.approve(run.run_id)["action"] == "answered"
    assert executed(monitor, DEFECT) == 1 and len(monitor.reads()) == 1, monitor.reads()
    assert [e["reason"] for e in c.qa.audit if e["event"] == "review_skipped" and e["run"] == run.run_id]
    assert [e["operation"] for e in c.qa.audit if e["event"] == "source_statement" and e["run"] == run.run_id] == ["approved"]
    assert "Executed, not verified" in c.ws.messages[-1]["text"] and s.repairs == [REPAIRED]       # no model call for a repair either


DATASET_DEFECT = ("SELECT a.sk_id_curr, a.target, a.amt_income_total, COUNT(*) AS bureau_credits FROM hc.application a "
                  "LEFT JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr WHERE a.name_contract_type = 'Cash loans' AND a.target IS NOT NULL "
                  "GROUP BY a.sk_id_curr, a.target, a.amt_income_total")          # an applicant without credits is counted as having one: only the data shows it


def test_a_dataset_repair_found_after_approval_withholds_the_result_and_needs_its_own_approval(world):
    """The same guarantee for an extracted dataset: the defective result is never published or delivered, the corrected query is a separate request with its own
    approval, and PostgreSQL's own log shows each statement executed exactly when and as often as an approval allows."""
    c, s, monitor = world
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    s.sql.append(DATASET_DEFECT)
    s.repairs.append(GOOD_SQL)
    c.generate_sql()
    run = c.run()
    assert run.state == AWAITING and c.ws.get("dataset") is None
    assert monitor.reads() == []                                                  # nothing read before the first approval
    monitor.mark()
    assert c.approve(run.run_id)["action"] == "revised"
    assert executed(monitor, DATASET_DEFECT) == 1 and executed(monitor, GOOD_SQL) == 0, monitor.reads()
    assert run.state == REVISED and run.publication is None
    assert c.ws.get("dataset") is None and c.ws.deliveries == [] and c.ws.get("validation") is None          # the faulty result was not kept, shown or registered
    text = c.ws.messages[-1]["text"]
    assert "have not shown the faulty result" in text and "|---" not in text and "bureau_credits" not in text
    new = c.run()
    assert new.run_id != run.run_id and new.state == AWAITING and new.sql == GOOD_SQL and new.approval.digest != run.approval.digest
    n = len(monitor.reads())
    c.qa.approve(run.run_id)                                                      # pressing the old button again: nothing
    c.approve(run.run_id)
    assert len(monitor.reads()) == n and c.ws.get("dataset") is None and executed(monitor, GOOD_SQL) == 0
    assert c.approve(new.run_id)["action"] == "published"
    assert executed(monitor, GOOD_SQL) == 1 and executed(monitor, DATASET_DEFECT) == 1             # the defective query never ran a second time
    assert new.state == PUBLISHED and [d["sql"] for d in c.ws.deliveries] == [new.publication.sql] and c.ws.deliveries[0]["approval"] == new.approval.digest
    assert c.ws.get("dataset")["approval"] == new.approval.digest and c.ws.get("validation")["ok"]


# ------------------------------------------------------------------ follow-ups
def test_a_dataset_follow_up_reads_nothing_from_the_database(world):
    c, s, monitor = world
    run = pending_dataset(c, s)
    c.approve(run.run_id)
    data = c.ws.get("dataset")
    monitor.mark()
    s.actions.append(ask("How many have no bureau credits?"))
    s.dataset_sql.append("SELECT COUNT(*) FROM dataset WHERE bureau_credits = 0")
    c.send("how many have no bureau credits?")
    assert c.ws.answers[-1]["scope"] == "dataset" and monitor.reads() == [], monitor.reads()
    assert c.ws.get("dataset") is data


def test_a_source_follow_up_needs_approval_and_keeps_the_dataset(world):
    c, s, monitor = world
    run = pending_dataset(c, s)
    c.approve(run.run_id)
    data = c.ws.get("dataset")
    monitor.mark()
    look = source_question(c, s)
    assert monitor.reads() == [] and c.ws.get("dataset") is data
    c.approve(look.run_id)
    assert executed(monitor, COUNT) == 1 and c.ws.get("dataset") is data
