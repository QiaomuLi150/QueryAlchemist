"""M22.4 Phase E resource meter (evaluation code; see PREREGISTRATION.md). Same ledger record format as nl2sql/consultant/ledger.py, counted with its totals().

Refuses a call BEFORE it is made when: a ceiling is reached; it would open a 19th start; the start's call cap is reached; the estimated prompt would cross the
prompt ceiling. Bounds the call itself: client timeout = min(240 s, remaining model-seconds), max_tokens = min(3000, remaining completion tokens)."""
from __future__ import annotations

import fcntl
import json
import os
import time
import uuid
from pathlib import Path

from nl2sql.consultant.ledger import CeilingReached, _starts, totals
from nl2sql.qa.engine import ProviderError

HERE = Path(__file__).resolve().parent
LEDGER = Path(os.environ.get("E_LEDGER", HERE / "ledger.jsonl"))      # E_LEDGER: a scratch ledger for offline dry runs only
PHASE = "m22.4-phase-e"
CEIL = {"starts": 18, "calls": 120, "prompt_tokens": 400_000, "completion_tokens": 50_000, "seconds": 2_400}
URL, MODEL, MAX_TOKENS, TIMEOUT = "http://127.0.0.1:8006/v1", "Qwen/Qwen3.8-27B-INT4", 3000, 240.0


def _append(record: dict) -> None:
    with LEDGER.open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(record) + "\n")


def remaining() -> dict:
    t = totals(LEDGER)
    return {k: CEIL[k] - t[k] for k in CEIL}


class BoundedChat:
    """The LLMChat request (same model, temperature 0, strict json_schema, thinking off), with per-call timeout and max_tokens set by the meter."""

    def __init__(self):
        self.last_usage = None

    def __call__(self, messages, schema=None, timeout=TIMEOUT, max_tokens=MAX_TOKENS):
        import openai
        self.last_usage = None
        client = openai.OpenAI(base_url=URL, api_key="EMPTY", timeout=timeout, max_retries=0)
        kw = {}
        if schema is not None:
            kw["response_format"] = {"type": "json_schema", "json_schema": {"name": "out", "schema": schema, "strict": True}}
        try:
            r = client.chat.completions.create(model=MODEL, messages=messages, temperature=0, max_tokens=max_tokens,
                                               extra_body={"chat_template_kwargs": {"enable_thinking": False}}, **kw)
        except (openai.APITimeoutError, openai.APIConnectionError, openai.APIStatusError) as e:
            raise ProviderError(f"{type(e).__name__}: {str(e)[:200]}") from e
        u = getattr(r, "usage", None)
        self.last_usage = {"prompt_tokens": getattr(u, "prompt_tokens", 0) or 0, "completion_tokens": getattr(u, "completion_tokens", 0) or 0}
        return r.choices[0].message.content or ""


class Meter:
    """One start. Every model request of the start goes through here (consultant and engine share it)."""

    def __init__(self, start: str, cap: int, chat=None, log: Path | None = None):
        self.start, self.cap, self.chat = start, cap, chat or BoundedChat()
        self.calls, self.last_usage, self.log = 0, None, log
        LEDGER.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, messages, schema=None):
        t = totals(LEDGER)
        new = (self.start, PHASE) not in _starts(LEDGER)
        if new and self.calls == 0 and t["starts"] >= CEIL["starts"]:
            raise CeilingReached(f"starts ceiling reached ({t['starts']} >= {CEIL['starts']})")
        for k in ("calls", "prompt_tokens", "completion_tokens", "seconds"):
            if t[k] >= CEIL[k]:
                raise CeilingReached(f"{k} ceiling reached ({t[k]} >= {CEIL[k]})")
        if self.calls >= self.cap:
            raise CeilingReached(f"start cap reached ({self.calls} >= {self.cap} calls for {self.start})")
        est = sum(len(m.get("content") or "") for m in messages) // 3 + len(json.dumps(schema or {})) // 3
        if t["prompt_tokens"] + est > CEIL["prompt_tokens"]:
            raise CeilingReached(f"prompt ceiling: estimated {est} tokens do not fit ({CEIL['prompt_tokens'] - t['prompt_tokens']} left)")
        timeout = min(TIMEOUT, CEIL["seconds"] - t["seconds"])
        max_tokens = min(MAX_TOKENS, CEIL["completion_tokens"] - t["completion_tokens"])
        if timeout < 10 or max_tokens < 200:
            raise CeilingReached(f"too little left for one call (seconds {timeout:.0f}, completion {max_tokens})")
        self.calls += 1
        call, began, ok, err = uuid.uuid4().hex[:12], time.time(), False, ""
        _append({"id": call, "attempt": True, "ts": round(began, 2), "start": self.start, "phase": PHASE, "ok": False, "seconds": 0,
                 "prompt_tokens": 0, "completion_tokens": 0})
        out = None
        try:
            out = self.chat(messages, schema, timeout=timeout, max_tokens=max_tokens) if isinstance(self.chat, BoundedChat) else self.chat(messages, schema)
            ok = True
            return out
        except BaseException as e:
            err = f"{type(e).__name__}: {str(e)[:300]}"
            raise
        finally:
            u = getattr(self.chat, "last_usage", None) or {}
            self.last_usage = u
            secs = round(time.time() - began, 2)
            _append({"id": call, "ts": round(time.time(), 2), "start": self.start, "phase": PHASE, "ok": ok, "seconds": secs,
                     "prompt_tokens": u.get("prompt_tokens", 0), "completion_tokens": u.get("completion_tokens", 0)})
            if self.log:
                with Path(self.log).open("a") as f:
                    f.write(json.dumps({"ts": round(began, 2), "seconds": secs, "ok": ok, "error": err, "timeout": timeout, "max_tokens": max_tokens,
                                        "schema_keys": sorted(((schema or {}).get("properties") or {}).keys()), "messages": messages, "response": out,
                                        "usage": u}, default=str) + "\n")
