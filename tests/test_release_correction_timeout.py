"""A model client that raises a bare TimeoutError (W0-01, the D-04-equivalent control): handled like the provider-timeout path. The turn ends as `model_unavailable`; nothing is lost
(workspace, agreed specification), nothing half-done is published, the deadline accounting and late-reply rejection are unchanged, and the next turn works."""
import socket
import time

import pytest

from nl2sql.consultation.controller import Consultation
from nl2sql.consultation.gateway import ModelGateway
from nl2sql.qa.session import ProviderError
from tests.consultation_support import SPEC_DELINQ, Script, decision, engine_for, make_server, need_pg


class Flaky:
    """A scripted model whose next call can be made to raise or stall first."""

    def __init__(self):
        self.inner = Script()
        self.plan = []                       # callables run before delegating: raise or sleep

    def __call__(self, messages, schema=None):
        if self.plan:
            act = self.plan.pop(0)
            if act:
                act()
        return self.inner(messages, schema)


def _raise(exc):
    def f():
        raise exc
    return f


def test_the_gateway_translates_a_bare_timeout_for_both_call_paths():
    for deadline in (None, 5.0):
        g = ModelGateway(_raise_chat(TimeoutError("read timed out")), frozenset({"a.b"}))
        g.new_turn(deadline)
        with pytest.raises(ProviderError, match="timed out"):
            g.call("decide", "sys", "ctx", "user", {}, {"a.b"})
    g = ModelGateway(_raise_chat(socket.timeout("slow")), frozenset())
    g.new_turn(5.0)
    with pytest.raises(ProviderError):
        g.call("decide", "s", "c", "u", {}, set())
    g = ModelGateway(_raise_chat(ValueError("not a timeout")), frozenset())
    g.new_turn(5.0)
    with pytest.raises(ValueError):                                                  # nothing else is swallowed or renamed
        g.call("decide", "s", "c", "u", {}, set())


def _raise_chat(exc):
    def chat(messages, schema, **kw):
        raise exc
    return chat


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    from nl2sql.original_db import loader as L
    return L.load_original(server, "original_credit")


@need_pg
def test_a_bare_timeout_mid_consultation_ends_the_turn_cleanly_and_keeps_what_was_agreed(db):
    f = Flaky()
    c = Consultation(engine_for(db.reader_dsn, f.inner), f)
    f.inner.push("decide", decision("specify", "First specification.", spec=SPEC_DELINQ))
    r1 = c.send("Build a dataset of credit accounts with their limit and worst delinquency.")
    agreed = dict(c.ws.plan)
    msgs, ver = len(c.ws.messages), c.ws.version
    assert agreed and r1.stop_reason != "model_unavailable"
    f.plan.append(_raise(TimeoutError("the client gave up")))                           # the NEXT model call raises a bare TimeoutError
    r2 = c.send("Also add the number of delinquency events.")
    assert r2.stop_reason == "model_unavailable" and r2.failure == "model_unavailable"
    assert "did not answer" in r2.text and "Nothing was changed" in r2.text
    assert c.ws.plan == agreed and c.ws.version == ver                                  # previously agreed requirements untouched, no new version
    assert not c.pending and not c.delivered
    assert any(m["role"] == "user" for m in c.ws.messages[msgs:])                       # the analyst's message is kept
    assert any(e["kind"] == "model_unavailable" for e in c.events)
    assert r2.elapsed_s < 20 and r2.model_calls == 1                                    # the failed call is counted, nothing is retried silently
    # the session works on the next turn
    f.inner.push("decide", decision("reply", "Understood; the delinquency count can be added."))
    r3 = c.send("Please retry.")
    assert r3.stop_reason == "done" and c.ws.plan == agreed


@need_pg
def test_a_slow_client_that_then_times_out_is_a_deadline_not_a_provider_error_and_its_late_reply_is_discarded(db):
    f = Flaky()
    c = Consultation(engine_for(db.reader_dsn, f.inner), f, deadline_s=1.5)

    def slow_then_raise():
        time.sleep(3.0)
        raise TimeoutError("late")
    f.plan.append(slow_then_raise)
    t0 = time.monotonic()
    r = c.send("Anything about delinquency?")
    assert r.stop_reason == "deadline" and r.failure == "deadline" and time.monotonic() - t0 < 2.8
    assert c.gateway.abandoned == 1 and not c.pending and c.ws.plan is None
