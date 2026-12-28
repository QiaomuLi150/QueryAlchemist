"""A scripted OpenAI-compatible endpoint (chat completions) for T2: the real model client talks to it over HTTP, and it answers from a queue per path (decide / sql / guidance).

It also checks the shape of every request (strict json_schema response format, temperature 0, thinking off, a credential when one is required), injects faults on demand, and keeps a wire ledger:
one entry per request that reached it (a client retry is a request and is counted), with a hash of the payload and the path, never the credential or any prompt text.

    ep = ScriptedEndpoint(api_key="k"); url = ep.start(); ep.push("decide", {...}); ...; ep.stop()

Faults (`push_fault`), each applied to the next request: ("http_500",), ("http_429",), ("invalid_json",), ("close",), ("delay", seconds)."""
from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def path_of(messages) -> str:
    s = messages[0]["content"]
    return "decide" if s.startswith("You are a professional data consultant") else "sql" if s.startswith("You write ONE") else "guidance" if s.startswith("You advise") else "other"


class ScriptedEndpoint:
    def __init__(self, api_key: str | None = None, capture_prompts: bool = False):
        self.api_key = api_key
        self.prompts: list = []                          # (path, text) of every request, kept in memory only and only when asked (the denied-name scan reads them; they are never written to a receipt)
        self.capture_prompts = capture_prompts
        self.queues: dict = defaultdict(deque)
        self.faults: deque = deque()
        self.ledger: list = []
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self.url = ""

    # ---- script
    def push(self, path: str, obj) -> None:
        self.queues[path].append(obj)

    def push_fault(self, kind: str, *args) -> None:
        self.faults.append((kind, *args))

    def pending(self) -> dict:
        return {p: len(q) for p, q in self.queues.items() if q}

    # ---- life cycle
    def start(self) -> str:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):                                                            # noqa: N802
                outer._handle(self)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}/v1"
        return self.url

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()

    # ---- request handling
    def _handle(self, h: BaseHTTPRequestHandler) -> None:
        n = int(h.headers.get("Content-Length") or 0)
        raw = h.rfile.read(n)
        t0 = time.monotonic()
        entry = {"n": 0, "path": "?", "payload_sha256": hashlib.sha256(raw).hexdigest()[:16], "bytes": len(raw), "fault": None, "status": None, "credential_ok": None, "shape_ok": None, "unexpected": False}
        try:
            body = json.loads(raw)
            msgs = body["messages"]
            entry["path"] = path_of(msgs)
            if self.capture_prompts:
                self.prompts.append((entry["path"], "\n".join(str(m.get("content")) for m in msgs)))
            rf = body.get("response_format") or {}
            entry["shape_ok"] = bool(body.get("temperature") == 0 and rf.get("type") == "json_schema" and (rf.get("json_schema") or {}).get("strict") is True
                                     and (body.get("chat_template_kwargs") or {}).get("enable_thinking") is False)
        except (ValueError, KeyError):
            body, msgs = {}, []
        if self.api_key is not None:
            entry["credential_ok"] = h.headers.get("Authorization") == f"Bearer {self.api_key}"
        with self._lock:
            entry["n"] = len(self.ledger) + 1
            fault = self.faults.popleft() if self.faults else None
            self.ledger.append(entry)
        entry["fault"] = fault[0] if fault else None
        if self.api_key is not None and not entry["credential_ok"]:
            return self._send(h, entry, 401, {"error": {"message": "unauthorized"}}, t0)
        if fault:
            kind = fault[0]
            if kind == "close":
                entry["status"] = "closed"
                h.close_connection = True
                return
            if kind in ("http_500", "http_429"):
                return self._send(h, entry, int(kind[5:]), {"error": {"message": "injected fault"}}, t0)
            if kind == "delay":
                time.sleep(float(fault[1]))
            if kind == "invalid_json":
                return self._complete(h, entry, "this is not json", t0)
        q = self.queues[entry["path"]]
        if not q:
            entry["unexpected"] = True
            return self._send(h, entry, 500, {"error": {"message": f"no scripted answer for path {entry['path']!r}"}}, t0)
        obj = q.popleft()
        self._complete(h, entry, obj if isinstance(obj, str) else json.dumps(obj), t0)

    def _complete(self, h, entry, content: str, t0: float) -> None:
        body = {"id": f"scripted-{entry['n']}", "object": "chat.completion", "model": "scripted/qualification",
                "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
                "usage": {"prompt_tokens": max(1, entry["bytes"] // 4), "completion_tokens": max(1, len(content) // 4), "total_tokens": 0}}
        self._send(h, entry, 200, body, t0)

    @staticmethod
    def _send(h, entry, status: int, body: dict, t0: float) -> None:
        data = json.dumps(body).encode()
        entry["status"] = status
        entry["ms"] = round((time.monotonic() - t0) * 1000, 1)
        try:
            h.send_response(status)
            h.send_header("Content-Type", "application/json")
            h.send_header("Content-Length", str(len(data)))
            h.end_headers()
            h.wfile.write(data)
        except OSError:
            entry["status"] = f"{status} (client gone)"


def wire_attempts(ledger: list) -> int:
    """The number the live ceiling counts: every request that reached the endpoint, whatever happened to it."""
    return len(ledger)


def ceiling_ok(ledger: list, ceiling: int = 150) -> bool:
    return wire_attempts(ledger) <= ceiling
