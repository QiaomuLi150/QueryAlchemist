"""LLMChat retries transient model-server failures (connection errors, 429, 5xx) with backoff, never a timeout, and never more than its budget."""
import httpx2 as httpx           # the HTTP client the pinned openai SDK builds its errors from
import openai
import pytest

from nl2sql.qa.engine import LLMChat
from nl2sql.qa.session import ProviderError

REQ = httpx.Request("POST", "http://model.invalid/v1/chat/completions")


def status(code, headers=None):
    return openai.APIStatusError(f"status {code}", response=httpx.Response(code, request=REQ, headers=headers or {}), body=None)


class Reply:
    class _U:
        prompt_tokens, completion_tokens = 11, 3

    class _C:
        class message:
            content = '{"ok": true}'

    usage, choices = _U(), [_C()]


class Client:
    """Stands in for openai.OpenAI: raises the queued errors in order, then answers."""

    def __init__(self, errors):
        self.errors, self.calls = list(errors), 0
        self.chat = self
        self.completions = self

    def create(self, **kw):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return Reply()


def chat(errors, retries=2):
    c = LLMChat(url="http://model.invalid/v1", model="m", retries=retries)
    c._client, c.slept = Client(errors), []
    c._sleep = c.slept.append
    return c


MSG = [{"role": "user", "content": "hi"}]


@pytest.mark.parametrize("error", [openai.APIConnectionError(request=REQ), status(503), status(429), status(502)])
def test_a_transient_failure_is_retried_and_the_answer_returned(error):
    c = chat([error])
    assert c(MSG) == '{"ok": true}' and c.attempts == 2 and c._client.calls == 2 and len(c.slept) == 1
    assert c.last_usage == {"prompt_tokens": 11, "completion_tokens": 3}


def test_a_timeout_is_not_retried():
    c = chat([openai.APITimeoutError(request=REQ)])
    with pytest.raises(ProviderError, match="APITimeoutError"):
        c(MSG)
    assert c._client.calls == 1 and c.slept == []


@pytest.mark.parametrize("code", [400, 401, 404, 422])
def test_a_client_error_is_not_retried(code):
    c = chat([status(code)])
    with pytest.raises(ProviderError):
        c(MSG)
    assert c._client.calls == 1 and c.slept == []


def test_the_retry_budget_is_respected_and_reported():
    c = chat([status(503)] * 5, retries=2)
    with pytest.raises(ProviderError, match=r"after 3 attempts"):
        c(MSG)
    assert c._client.calls == 3 and len(c.slept) == 2 and c.last_usage is None


def test_zero_retries_is_one_attempt():
    c = chat([status(503)], retries=0)
    with pytest.raises(ProviderError):
        c(MSG)
    assert c._client.calls == 1


def test_backoff_is_bounded_and_honours_retry_after():
    c = chat([status(429, {"retry-after": "3"}), status(503), status(503), status(503)], retries=3)
    with pytest.raises(ProviderError):
        c(MSG)
    assert c.slept[0] == 3.0 and all(0 <= w <= LLMChat.BACKOFF_CAP_S for w in c.slept[1:])
    assert LLMChat(retries=None).retries == 2


def test_the_environment_sets_the_budget(monkeypatch):
    monkeypatch.setenv("NL2SQL_LLM_RETRIES", "0")
    assert LLMChat().retries == 0
