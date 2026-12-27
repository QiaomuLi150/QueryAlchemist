import json
import threading

import pytest

from evaluation.supplementary.doubles import REQUEST_DELINQ, SQL_COUNT, SQL_GOOD, SQL_UNDECLARED, decision, sql_answer
from evaluation.supplementary.ledger import BudgetExhausted, MeteredChat, RequestLedger, RunContext, Timers, classify_stop
from evaluation.supplementary.protocols import CaseInput, FixedTurns
from evaluation.supplementary.systems import run_attempt

from .conftest import need_pg

pytestmark = need_pg
CASE = CaseInput("c1", "extraction", [REQUEST_DELINQ])


# ------------------------------------------------------------------------------------------------ ledger and metered client (no database)
class Inner:
    def __init__(self, fail=False, attempts=1):
        self.retries, self.attempts, self.last_usage, self.fail, self._a, self.retries_seen = 2, 1, None, fail, attempts, []

    def __call__(self, messages, schema=None, deadline=None):
        self.retries_seen.append(self.retries)
        self.attempts = self._a
        if self.fail:
            raise TimeoutError("slow")
        self.last_usage = {"prompt_tokens": 10, "completion_tokens": 3}
        return "{}"


def test_the_cap_counts_wire_attempts_and_stops_further_requests(tmp_path):
    led = RequestLedger(tmp_path / "l.jsonl", cap_requests=3)
    ctx = RunContext("c", "A1", 0)
    inner = Inner(attempts=2)                                   # one logical request that took two attempts at the wire
    chat = MeteredChat(inner, led, ctx, transport_retries=1)
    chat([{"role": "system", "content": "s"}], None)
    assert led.used == 2
    chat([{"role": "system", "content": "s"}], None)            # allowed: 1 left, and the inner retry allowance was lowered to 0
    assert inner.retries_seen[-1] == 0 and led.used == 4
    with pytest.raises(BudgetExhausted):
        chat([{"role": "system", "content": "s"}], None)
    assert led.used == 4                                         # the refused request cost nothing and sent nothing


def test_transport_retries_are_bounded_by_the_cap_and_default_to_none(tmp_path):
    led = RequestLedger(tmp_path / "l.jsonl", cap_requests=10)
    inner = Inner()
    MeteredChat(inner, led, RunContext("c", "A1", 0))([{"role": "system", "content": "s"}], None)
    assert inner.retries_seen == [0]                              # the evaluator's default: no hidden retry


def test_failures_are_recorded_and_reraised(tmp_path):
    led = RequestLedger(tmp_path / "l.jsonl", cap_requests=10)
    chat = MeteredChat(Inner(fail=True), led, RunContext("c", "A1", 0))
    with pytest.raises(TimeoutError):
        chat([{"role": "system", "content": "s"}], None)
    rec = led.requests()[0]
    assert rec["ok"] is False and "TimeoutError" in rec["error"] and rec["usage_known"] is False


def test_the_ledger_resumes_and_skips_completed_attempts(tmp_path):
    led = RequestLedger(tmp_path / "l.jsonl", cap_requests=5)
    MeteredChat(Inner(), led, RunContext("c", "A1", 0))([{"role": "system", "content": "s"}], None)
    led.record_attempt({"case_id": "c", "arm": "A1", "attempt_idx": 0})
    again = RequestLedger(tmp_path / "l.jsonl", cap_requests=5)
    assert again.used == 1 and again.completed("c", "A1", 0) and not again.completed("c", "A1", 1)


def test_per_arm_caps_are_independent(tmp_path):
    led = RequestLedger(tmp_path / "l.jsonl", cap_requests=10, cap_by_arm={"A1": 1})
    chat = MeteredChat(Inner(), led, RunContext("c", "A1", 0))
    chat([{"role": "system", "content": "s"}], None)
    with pytest.raises(BudgetExhausted):
        chat([{"role": "system", "content": "s"}], None)
    MeteredChat(Inner(), led, RunContext("c", "A3", 0))([{"role": "system", "content": "s"}], None)


def test_concurrent_requests_are_all_recorded(tmp_path):
    led = RequestLedger(tmp_path / "l.jsonl", cap_requests=100)
    chat = MeteredChat(Inner(), led, RunContext("c", "A1", 0))
    ts = [threading.Thread(target=lambda: chat([{"role": "system", "content": "s"}], None)) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert led.used == 8 and len(led.requests()) == 8 and len({r["seq"] for r in led.requests()}) == 8


def test_failure_classes_never_report_a_timeout_as_a_clarification():
    assert classify_stop("clarification") == "clarification"
    assert classify_stop("deadline", "deadline") == "deadline" and classify_stop("model_unavailable", "model_unavailable") == "model_unavailable"
    assert classify_stop("done") == "ok" and classify_stop("checks_failed") == "checks_failed"


def test_nested_database_spans_are_not_double_counted():
    t = Timers()
    import time
    with t.span("database"):
        with t.span("database"):
            time.sleep(0.02)
    assert 0.015 < t.t["database"] < 0.06


# ------------------------------------------------------------------------------------------------ the arms (database, scripted model)
def test_a0_makes_one_call_and_runs_no_semantic_check(fresh):
    env, s = fresh()
    s.push("sql", sql_answer(SQL_UNDECLARED))
    r = run_attempt(env, "A0", CASE, FixedTurns())
    assert r.totals()["requests"] == 1 and r.proposals[0].get("unchecked") and r.proposals[0]["findings"] == []
    assert r.outcome in ("published", "rejected")                  # the gateway's dry run is the only gate; the statement is not repaired


def test_a1_repairs_once_and_publishes_even_if_a_defect_remains(fresh):
    env, s = fresh()
    s.push("sql", sql_answer(SQL_UNDECLARED)); s.push("sql", sql_answer(SQL_UNDECLARED))
    r = run_attempt(env, "A1", CASE, FixedTurns())
    assert r.totals()["requests"] == 2 and [p["findings"][0]["code"] for p in r.proposals] == ["undeclared_join"] * 2
    assert r.outcome == "published"                                   # A1 has no abstention


def test_a2_abstains_when_a_defect_survives_the_repair(fresh):
    env, s = fresh()
    s.push("sql", sql_answer(SQL_UNDECLARED)); s.push("sql", sql_answer(SQL_UNDECLARED))
    r = run_attempt(env, "A2", CASE, FixedTurns())
    assert r.outcome == "checks_failed" and not r.publications and r.totals()["requests"] == 2


def test_a2_publishes_with_a_report_when_the_repair_succeeds(fresh):
    env, s = fresh()
    s.push("sql", sql_answer(SQL_UNDECLARED)); s.push("sql", sql_answer(SQL_GOOD))
    r = run_attempt(env, "A2", CASE, FixedTurns())
    assert r.outcome == "published" and r.publications[0]["report"]["relationship_validity"] == "no_defect"


def test_a0_and_a1_make_the_same_first_request(fresh):
    """The derivation of A0 and A2 from an A1 receipt rests on this: the first model call is identical."""
    (e0, s0), (e1, s1) = fresh(), fresh()
    s0.push("sql", sql_answer(SQL_GOOD)); s1.push("sql", sql_answer(SQL_GOOD))
    run_attempt(e0, "A0", CASE, FixedTurns()); run_attempt(e1, "A1", CASE, FixedTurns())
    assert json.dumps(s0.seen[0][1]) == json.dumps(s1.seen[0][1])


def test_a3_goes_through_the_typed_consultation_and_a4_reuses_where_a_template_applies(fresh):
    from nl2sql.knowledge.repository import KnowledgeRepository
    tpl = sorted(KnowledgeRepository.load().templates(), key=lambda t: t["id"])[0]["executable"]
    q, sql = tpl["orig_request"], tpl["sql"]
    env3, s3 = fresh(); env4, s4 = fresh()
    s3.push("decide", decision("lookup", lookup=q)); s3.push("sql", sql_answer(sql))
    s4.push("decide", decision("lookup", lookup=q))
    a3 = run_attempt(env3, "A3", CaseInput("t", "recurring", [q]), FixedTurns())
    a4 = run_attempt(env4, "A4", CaseInput("t", "recurring", [q]), FixedTurns())
    assert a3.totals()["requests"] == 2 and a4.totals()["requests"] == 1
    assert a4.publications[0]["rows_digest"] == a3.publications[0]["rows_digest"]


def test_a4_equals_a3_when_no_template_applies(fresh):
    """The basis for not scheduling A4 where the reuse probe says no: identical calls and identical result."""
    env3, s3 = fresh(); env4, s4 = fresh()
    for s in (s3, s4):
        s.push("decide", decision("lookup", lookup="How many credit tradelines are there?")); s.push("sql", sql_answer(SQL_COUNT))
    c = CaseInput("n", "extraction", ["How many credit tradelines are there?"])
    a3, a4 = run_attempt(env3, "A3", c, FixedTurns()), run_attempt(env4, "A4", c, FixedTurns())
    assert a3.totals()["requests"] == a4.totals()["requests"] == 2 and a3.publications[0]["rows_digest"] == a4.publications[0]["rows_digest"]
    assert (a4.turns[0]["knowledge"]["reuse"].get("level") or "") == ""


def test_the_typed_arms_use_the_runtime_limits(fresh):
    env, s = fresh()
    c = CaseInput("l", "partial", ["a", "b", "c", "d", "e"])
    for _ in range(5):
        s.push("decide", decision("reply", "ok"))
    r = run_attempt(env, "A3", c, FixedTurns())
    assert len(r.turns) == 5 and all(t["model_calls"] == 1 for t in r.turns)


def test_the_cap_stops_an_attempt_and_records_it(fresh):
    env, s = fresh(cap=1)
    s.push("sql", sql_answer(SQL_UNDECLARED)); s.push("sql", sql_answer(SQL_GOOD))
    r = run_attempt(env, "A1", CASE, FixedTurns())
    assert r.outcome == "budget_stopped" and env.ledger.used == 1 and len(s.seen) == 1


def test_a_finished_attempt_is_skipped_on_resume(fresh):
    env, s = fresh()
    s.push("sql", sql_answer(SQL_GOOD))
    assert run_attempt(env, "A1", CASE, FixedTurns()) is not None
    assert run_attempt(env, "A1", CASE, FixedTurns()) is None and len(s.seen) == 1


def test_rejecting_a_proposal_publishes_nothing(fresh):
    env, s = fresh()
    s.push("sql", sql_answer(SQL_GOOD))
    r = run_attempt(env, "A2", CASE, FixedTurns(approve=False))
    assert not r.publications and r.turns[0]["approval"] == "reject"


def test_a_receipt_carries_identity_timing_and_all_requests(fresh):
    env, s = fresh()
    s.push("sql", sql_answer(SQL_GOOD))
    r = run_attempt(env, "A1", CASE, FixedTurns()).as_dict()
    assert r["identity"]["pack_sha256"] == r["identity"]["pack_expected"] and r["identity"]["runtime_identical_to_frozen_commit"] in (True, None)
    assert {"model_s", "database_s", "retrieval_s", "other_s", "wall_s"} <= set(r["timing"]) and r["totals"]["requests"] == 1 and r["totals"]["unknown_usage_requests"] == 0


def test_a_case_with_an_unknown_category_is_refused():
    with pytest.raises(ValueError):
        CaseInput("x", "bogus", [])
