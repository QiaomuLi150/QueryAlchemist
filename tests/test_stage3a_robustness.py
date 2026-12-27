"""Stage 3A: a model that does not answer (timeout, connection failure, server error, oversize request refused by the sender) must never crash the consultation or corrupt its state."""
import pytest

from nl2sql.consultation.controller import Consultation
from nl2sql.consultant import budget as BG
from nl2sql.original_db import loader as L
from nl2sql.qa.session import ProviderError
from tests.consultation_support import Script, decision, engine_for, make_server, need_pg

pytestmark = need_pg


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    return L.load_original(server, "original_credit")


class Failing:
    def __init__(self, exc):
        self.exc, self.n = exc, 0

    def __call__(self, messages, schema=None):
        self.n += 1
        raise self.exc


@pytest.mark.parametrize("exc", [ProviderError("APITimeoutError: Request timed out."), ProviderError("APIConnectionError: refused (after 3 attempts)"), BG.ContextBudgetExceeded("too long")])
def test_a_model_failure_ends_the_turn_cleanly(db, exc):
    chat = Failing(exc)
    c = Consultation(engine_for(db.reader_dsn, Script()), chat)
    r = c.send("Which accounts are heading for delinquency?")
    assert r.stop_reason == "model_unavailable" and "did not answer" in r.text and chat.n == 1
    assert c.ws.messages[-1]["role"] == "assistant" and not c.ws.plan and not c.ws.deliveries and not c.pending and not c.delivered     # nothing was built, nothing half-built
    assert any(e["kind"] == "model_unavailable" for e in c.events)


def test_the_session_continues_after_a_failure(db):
    s = Script()
    calls = {"n": 0}

    def flaky(messages, schema=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ProviderError("APITimeoutError: Request timed out.")
        return s(messages, schema)
    c = Consultation(engine_for(db.reader_dsn, s), flaky)
    assert c.send("What can I model about credit accounts?").stop_reason == "model_unavailable"
    s.push("decide", decision("reply", "Credit accounts have limits, balances and statuses."))
    r = c.send("What can I model about credit accounts?")
    assert r.stop_reason == "done" and "limits" in r.text
