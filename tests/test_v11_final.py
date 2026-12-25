"""V1.1 final offline controls: the common request-budget control on every model path, the estimator fallback stated and enforced, random-like text, retention on every ladder rung,
fingerprint-read failure (no stale catalogue served), and cancellation recovery. Real PostgreSQL (disposable), scripted model."""
import json
import os
import re
import threading
import time

import psycopg
import pytest

from nl2sql.consultant import access as AX
from nl2sql.consultant import budget as BG
from nl2sql.consultant import service as SV
from nl2sql.consultant.data import READER, LendingDB
from nl2sql.qa.session import AWAITING, FAILED, PUBLISHED
from tests.test_m22 import GOOD_SQL, make, plan
from tests.test_v11_deadlines import Hold, leaked, timed

LONG = ("Keep ONLY applicants whose annual income amt_income_total is strictly greater than 137500.50 and strictly less than 412999.75, with a known target, "
        "days_birth between -21900 and -10950 inclusive, and applications from 2019-03-01 to 2020-02-29. " * 3 + "END-OF-REQUIREMENT")


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("v11f"), applicants=300, unlabeled=30) as d:
        yield d


@pytest.fixture(autouse=True)
def deadlines(monkeypatch):
    monkeypatch.setenv("QA_LOCK_TIMEOUT_MS", "1500")
    monkeypatch.setenv("QA_PREFLIGHT_TIMEOUT_MS", "8000")


def pending(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    assert c.run().state == AWAITING
    return c, s


# ------------------------------------------------------------------ the common control covers every model path
def test_every_model_path_goes_through_the_one_budget_control(db, tmp_path):
    c, s = make(db, tmp_path)
    assert isinstance(c.chat, AX.AuthorizedChat) and isinstance(c.engine.chat, AX.AuthorizedChat)         # consultant, requirement checker, guidance, judge, dataset questions: c.chat; SQL writer, review: engine.chat
    assert c.qa.engine is c.engine


def test_a_request_over_the_common_budget_is_refused_before_inference_on_each_path(db, tmp_path, monkeypatch):
    c, s = pending(db, tmp_path)
    n = len(s.seen)
    big = [{"role": "system", "content": "s"}, {"role": "user", "content": "word " * 30000}]
    for chat in (c.chat, c.engine.chat):                                                                       # the two ways a model request leaves the application
        with pytest.raises(BG.ContextBudgetExceeded) as e:
            c._step(lambda chat=chat: chat(big, None), strict=True)
        assert "too large for the model's context window" in str(e.value) and "nothing was sent" in str(e.value)
    assert len(s.seen) == n                                                                                    # no model was called
    monkeypatch.setattr(BG, "input_budget", lambda chat=None: 200)                                              # SQL writing (qa.ask) with a budget the request cannot meet
    s.sql.append(GOOD_SQL)
    run = c._step(lambda: c.qa.ask("how many applicants are there?"), strict=True)
    assert run.state == FAILED and "too large for the model's context window" in (run.error or {}).get("message", str(run.error))
    assert len(s.seen) == n


def test_planning_requests_pass_the_common_control_at_every_ladder_rung(db, tmp_path):
    c, s = pending(db, tmp_path)
    for rung in SV.LADDER:
        ctx = None
        c.ws.say("user", LONG)
        c.ws.say("user", "what about 2019-03-01?")                                                      # the current message (kept apart from the history)
        old = SV.LADDER
        SV.LADDER = (rung,)
        try:
            msgs = c._messages("what about 2019-03-01?")
        finally:
            SV.LADDER = old
        ctx = msgs[1]["content"]
        assert LONG in ctx and json.dumps({k: v for k, v in __import__("nl2sql.consultant.intent", fromlist=["x"]).model_view(c.ws.plan).items() if k != "population_count"}) in ctx
        assert all(d["id"] in ctx for d in c.ws.deliveries)
        BG.check(msgs)                                                                                         # the common control accepts what the ladder returns
        c.ws.messages.pop()
        c.ws.messages.pop()


# ------------------------------------------------------------------ estimator fallback: explicit, never off
def test_the_fallback_is_named_and_still_enforces_the_budget(monkeypatch):
    monkeypatch.delenv("QA_TOKENIZER_DIR", raising=False)
    mode, why = BG.status()
    assert mode == "estimate" and "QA_TOKENIZER_DIR" in why
    monkeypatch.setenv("QA_TOKENIZER_DIR", "/nonexistent")
    mode, why = BG.status()
    assert mode == "estimate" and why
    before = dict(BG.STATS)
    with pytest.raises(BG.ContextBudgetExceeded):
        BG.check([{"role": "system", "content": "s"}, {"role": "user", "content": "word " * 30000}])
    assert BG.STATS["estimate"] == before["estimate"] + 1 and BG.STATS["refused"] == before["refused"] + 1


@pytest.mark.parametrize("text", ["a3f9c1d2e4b5" * 6, "QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo=" * 3, "0123456789abcdef" * 8, "sk-" + "Zr8Qp2LmVx0TnYb4HcJdKe6WsUa1" * 2, "/+QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo=" * 2, "a1b2c3d4e5 f6g7h8i9j0 k1l2m3n4o5p6 q7r8s9t0u1v2w3"])
def test_random_like_text_is_charged_about_a_token_per_character(text):
    assert BG.estimate(text) >= int(0.9 * len(text.replace(" ", "")))                       # measured real counts are 0.6 to 1.0 per character on hashes, base64 and keys


def test_the_rendered_chat_text_is_the_templates(monkeypatch):
    m = [{"role": "system", "content": "s  \n"}, {"role": "user", "content": "q"}, {"role": "assistant", "content": ' {"a": 1} \n'}, {"role": "user", "content": "PROFILE\n"}]
    assert BG.render(m) == ('<|im_start|>system\ns<|im_end|>\n<|im_start|>user\nq<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n{"a": 1}<|im_end|>\n'
                            '<|im_start|>user\nPROFILE<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n')        # as transformers' apply_chat_template, enable_thinking=False


def test_the_schema_counts_only_when_the_provider_counts_it(monkeypatch):
    m = [{"role": "system", "content": "s"}, {"role": "user", "content": "q"}]
    schema = {"type": "object", "properties": {f"p{i}": {"type": "string"} for i in range(200)}}
    monkeypatch.delenv("QA_COUNT_SCHEMA_TOKENS", raising=False)
    a = BG.count_messages(m, schema)[0]
    monkeypatch.setenv("QA_COUNT_SCHEMA_TOKENS", "1")
    assert BG.count_messages(m, schema)[0] > a + 500


# ------------------------------------------------------------------ fingerprint-read failure: nothing stale is served
def test_a_failed_fingerprint_read_forgets_the_catalogue_and_the_step_fails_closed(db, tmp_path):
    c, s = pending(db, tmp_path)
    run = c.run()
    assert c.disc.tables and c.engine.tables and "hc.bureau" in c.disc.catalog_text("bureau")
    n = len(s.seen)
    h = Hold(db)
    try:
        out, dt = timed(lambda: c.send("how many applicants?"))
        assert out["action"] == "access_unavailable" and len(s.seen) == n
        assert c.disc.tables == {} and c.engine.tables == [] and c.engine.allowed == set() and c.disc._values == {}      # nothing read before is kept
        assert c.disc.scope().columns == {} and "hc.bureau" not in c.disc.catalog_text("bureau") and "hc.application" not in c.disc.values_text()
    finally:
        h.release()
    assert run.state == AWAITING                                                                       # the approval is untouched
    assert c.approve(run.run_id)["action"] == "published" and run.state == PUBLISHED                 # recovery: the same approval, the catalogue read again
    assert c.disc.tables and leaked(db)[0] == 0


def test_after_a_fingerprint_failure_a_revoked_table_never_reappears(db, tmp_path):
    c, s = make(db, tmp_path)
    assert "hc.bureau" in c.disc.tables
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute(f"REVOKE SELECT ON hc.bureau FROM {READER}")
        try:
            h = Hold(db)
            try:
                s.actions.append({"action": "reply", "reply": "x", "topics": [], "facts": []})
                assert c.send("hello")["action"] == "access_unavailable"
            finally:
                h.release()
            s.actions.append({"action": "reply", "reply": "x", "topics": [], "facts": []})
            assert c.send("hello again")["action"] == "access_changed"                                 # the context is read again: the revocation is seen, not the old catalogue
            s.actions.append({"action": "reply", "reply": "x", "topics": [], "facts": []})
            c.send("and now?")
            gone = re.compile(r"hc\.bureau(?![a-z_])")
            assert "hc.bureau" not in c.disc.tables and not gone.search(c.disc.catalog_text("bureau"))
            assert not any(gone.search(m["content"]) for m in s.seen[-1])
        finally:
            a.execute(f"GRANT SELECT ON hc.bureau TO {READER}")


# ------------------------------------------------------------------ cancellation recovery
def test_a_cancelled_wait_returns_fails_closed_and_recovers(db, tmp_path, monkeypatch):
    monkeypatch.setenv("QA_LOCK_TIMEOUT_MS", "60000")                                                  # the deadline alone would take a minute: the cancel must be what ends it
    c, s = pending(db, tmp_path)
    run = c.run()
    h = Hold(db)
    out = {}
    t = threading.Thread(target=lambda: out.update(r=c.approve(run.run_id), t=time.perf_counter()))
    t0 = time.perf_counter()
    t.start()
    try:
        deadline = time.time() + 10
        pid = None
        with psycopg.connect(db.admin_dsn, autocommit=True) as a:
            while time.time() < deadline and pid is None:
                time.sleep(0.2)
                row = a.execute("SELECT pid FROM pg_stat_activity WHERE usename = %s AND wait_event_type = 'Lock'", (READER,)).fetchone()
                pid = row[0] if row else None
            assert pid, "the approval never waited on the lock"
            a.execute("SELECT pg_cancel_backend(%s)", (pid,))
        t.join(15)
        assert not t.is_alive() and out["t"] - t0 < 14
    finally:
        h.release()
        t.join(5)
    assert out["r"]["action"] == "access_unavailable" and run.state == AWAITING and leaked(db)[0] == 0
    assert c.approve(run.run_id)["action"] == "published"


def test_the_sender_itself_refuses_an_oversize_request_before_any_network_call(monkeypatch):
    """LLMChat is where every request ends (the consultant, and the native QA app that has no AuthorizedChat): over the window it must raise before touching the network, with its own reply reserve."""
    from nl2sql.qa.engine import LLMChat
    chat = LLMChat(url="http://127.0.0.1:9/v1", max_tokens=15000)             # a reserve that leaves 1,384 input tokens; the address would refuse a connection if it were used
    with pytest.raises(BG.ContextBudgetExceeded) as e:
        chat([{"role": "system", "content": "s"}, {"role": "user", "content": "word " * 3000}], None)
    assert "1,384 allowed" in str(e.value) and chat._client is None            # no client was even built
