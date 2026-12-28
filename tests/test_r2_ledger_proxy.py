"""The metering proxy for the live tier, tested offline against the scripted endpoint: it counts every wire attempt (client retries included), labels the authorized re-run, refuses beyond the
ceiling without reaching the endpoint, and never records a prompt, a reply or a credential."""
import json

import pytest

from evaluation.qualification.ledger_proxy import LedgerProxy
from evaluation.qualification.scripted_endpoint import ScriptedEndpoint
from nl2sql.qa.engine import LLMChat

SECRET = "sk-ledger-0123456789-NOT-A-REAL-KEY"
MSGS = [{"role": "system", "content": "You are a professional data consultant. SECRET PROMPT TEXT"}, {"role": "user", "content": "hello PROMPT BODY"}]


@pytest.fixture
def stack(tmp_path):
    ep = ScriptedEndpoint(api_key=SECRET)
    up = ep.start()
    px = LedgerProxy(up, ceiling=3, ledger=tmp_path / "ledger.jsonl")
    px.start()
    yield ep, px, tmp_path
    px.stop()
    ep.stop()


def chat(px, **kw):
    return LLMChat(url=px.url, model="m", api_key=SECRET, timeout=10, **kw)


def test_every_request_is_counted_the_credential_is_forwarded_and_nothing_sensitive_is_recorded(stack):
    ep, px, tmp = stack
    ep.push("decide", {"ok": 1})
    out = chat(px, retries=0)(MSGS, {"type": "object"})
    assert json.loads(out) == {"ok": 1} and px.wire_attempts == 1 and ep.ledger[0]["credential_ok"]
    text = (tmp / "ledger.jsonl").read_text()
    assert SECRET not in text and "PROMPT" not in text and "ok" not in json.loads(text.splitlines()[0]).get("path", "")
    assert px.entries[0]["kind"] == "initial" and px.entries[0]["usage"]["prompt_tokens"] > 0


def test_a_client_retry_is_a_second_wire_attempt(stack):
    ep, px, _ = stack
    ep.push_fault("http_500")
    ep.push("decide", {"ok": 2})
    c = chat(px, retries=2)
    assert json.loads(c(MSGS, {"type": "object"})) == {"ok": 2} and c.attempts == 2
    assert px.wire_attempts == 2 and [e["status"] for e in px.entries] == [500, 200] and px.summary()["by_kind"]["initial"] == 2


def test_the_ceiling_stops_everything_and_the_endpoint_sees_nothing_more(stack):
    ep, px, _ = stack
    for i in range(3):
        ep.push("decide", {"i": i})
        chat(px, retries=0)(MSGS, {"type": "object"})
    assert px.wire_attempts == 3 and not px.ceiling_reached
    from nl2sql.qa.engine import ProviderError
    with pytest.raises(ProviderError, match="403"):
        chat(px, retries=0)(MSGS, {"type": "object"})
    assert px.ceiling_reached and px.wire_attempts == 3 and px.summary()["refused_after_ceiling"] == 1 and len(ep.ledger) == 3


def test_the_authorized_rerun_is_labelled_and_counts(stack):
    import urllib.request
    ep, px, _ = stack
    ep.push("decide", {"ok": 3})
    body = json.dumps({"messages": MSGS, "temperature": 0}).encode()
    req = urllib.request.Request(px.url + "/chat/completions", data=body, headers={"Authorization": f"Bearer {SECRET}", "X-QA-Attempt-Kind": "infra_rerun", "Content-Type": "application/json"})
    urllib.request.urlopen(req).read()
    assert px.summary()["by_kind"] == {"initial": 0, "infra_rerun": 1} and px.wire_attempts == 1


# ------------------------------------------------------------------------------------------ delta fixes (LP-01, LP-02, LP-03, LP-06)
def raw(px, request: bytes) -> bytes:
    import socket
    host, port = px.url.removeprefix("http://").removesuffix("/v1").split(":")
    with socket.create_connection((host, int(port)), timeout=10) as s:
        s.sendall(request)
        s.settimeout(5)
        out = b""
        try:
            while chunk := s.recv(65536):
                out += chunk
        except OSError:
            pass
    return out


def test_a_restart_reloads_the_ledger_and_cannot_reset_the_count(stack):
    ep, px, tmp = stack
    for i in range(2):
        ep.push("decide", {"i": i})
        chat(px, retries=0)(MSGS, {"type": "object"})
    px.stop()
    px2 = LedgerProxy(px.upstream, ceiling=3, ledger=tmp / "ledger.jsonl")
    assert px2.wire_attempts == 2 and px2.summary()["incomplete_or_uncertain"] == 0 and all(e["status"] == 200 for e in px2.entries)
    px2.start()
    try:
        ep.push("decide", {"i": 9})
        chat(px2, retries=0)(MSGS, {"type": "object"})
        assert px2.wire_attempts == 3
        from nl2sql.qa.engine import ProviderError
        with pytest.raises(ProviderError, match="403"):
            chat(px2, retries=0)(MSGS, {"type": "object"})
        assert len(ep.ledger) == 3 and px2.ceiling_reached
    finally:
        px2.stop()
    assert LedgerProxy(px.upstream, ceiling=3, ledger=tmp / "ledger.jsonl").ceiling_reached


def test_concurrent_requests_are_all_completed_in_the_ledger_and_an_in_flight_request_is_reported_uncertain(stack):
    import threading
    ep, px, tmp = stack
    px.ceiling = 3
    for i in range(3):
        ep.push("decide", {"i": i})
    errs = []

    def one():
        try:
            chat(px, retries=0)(MSGS, {"type": "object"})
        except Exception as e:                                                                       # noqa: BLE001
            errs.append(e)
    ts = [threading.Thread(target=one) for _ in range(3)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    lines = [json.loads(x) for x in (tmp / "ledger.jsonl").read_text().splitlines()]
    assert not errs and len([x for x in lines if x.get("completed")]) == 3 and px.summary()["incomplete_or_uncertain"] == 0
    assert all(e["usage"] is not None and e["status"] == 200 for e in px.entries)
    px.entries.append({"n": 99, "kind": "initial", "refused": False})                                # a request recorded but never completed
    assert px.summary()["incomplete_or_uncertain"] == 1


def test_requests_without_a_positive_content_length_and_non_post_methods_are_refused_and_not_forwarded_or_counted(stack):
    ep, px, _ = stack
    host = px.url.removeprefix("http://").removesuffix("/v1")
    base = f"POST /v1/chat/completions HTTP/1.1\r\nHost: {host}\r\nContent-Type: application/json\r\n"
    assert raw(px, (base + "\r\n").encode()).startswith(b"HTTP/1.0 411")                              # no Content-Length
    assert raw(px, (base + "Content-Length: 0\r\n\r\n").encode()).startswith(b"HTTP/1.0 411")
    assert raw(px, (base + "Transfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n").encode()).startswith(b"HTTP/1.0 411")
    for m in ("GET", "PUT", "DELETE", "PATCH"):
        assert raw(px, f"{m} /v1/models HTTP/1.1\r\nHost: {host}\r\n\r\n".encode()).startswith(b"HTTP/1.0 405")
    assert px.wire_attempts == 0 and len(ep.ledger) == 0 and px.entries == []


def test_the_ceiling_status_is_not_one_the_client_retries(stack):
    from nl2sql.qa.engine import LLMChat
    assert 403 not in LLMChat.RETRY_STATUS
    _ep, px, _ = stack
    px.ceiling = 0
    c = chat(px, retries=3)
    from nl2sql.qa.engine import ProviderError
    with pytest.raises(ProviderError):
        c(MSGS, {"type": "object"})
    assert c.attempts == 1 and px.summary()["refused_after_ceiling"] == 1 and px.entries[0]["status"] == 403
