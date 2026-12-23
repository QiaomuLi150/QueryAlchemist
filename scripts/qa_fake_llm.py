"""Tiny OpenAI-compatible fake server (http.server) for OFFLINE harness checks: no model, no network beyond localhost.

POST /v1/chat/completions -> a schema-valid JSON answer chosen by the same deterministic rules as tests/qa_support.demo_rules (e-bike demo fixture).
Understands the response schemas of the D6 family (screen / sql / escalate) and of the D5/D4 typed output used by A9C5X.
Usage: python scripts/qa_fake_llm.py --port 18006 [--delay 0]      (--delay N makes every reply take N seconds: provider-timeout scenario)
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.qa_support import demo_rules  # noqa: E402


def answer(messages: list, schema: dict | None) -> dict:
    props = (schema or {}).get("properties", {})
    text = messages[1]["content"] if len(messages) > 1 else messages[-1]["content"]
    if "ambiguous" in props:                                        # D5/D4 typed output (A9C5X generator)
        scr = demo_rules(text, "screen")
        sql = demo_rules(text, "sql").get("sql")
        out = {"analysis": scr["analysis"], "ambiguous": scr["disposition"] == "ASK", "disposition": scr["disposition"], "reason": scr["reason"]}
        if scr["disposition"] == "ASK":
            out.update(clarification=scr["clarification"], sql=sql, ambiguities=[{"term": "revenue", "readings": scr["readings"]}])
        elif scr["disposition"] == "ANSWER":
            out["sql"] = sql
        return out
    kind = "screen" if "disposition" in props else ("escalate" if "analysis" in props else "sql")
    out = demo_rules(text, kind)
    if kind == "escalate":
        out = {"analysis": "a", "sql": out["sql"]}
    return out


def make_handler(delay: float):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):                                  # quiet
            pass

        def _send(self, code, obj):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            try:
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
            except (BrokenPipeError, ConnectionResetError):          # the client gave up (provider-timeout scenario)
                pass

        def do_GET(self):
            self._send(200, {"object": "list", "data": [{"id": "fake-model", "object": "model"}]})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if delay:
                time.sleep(delay)
            schema = ((body.get("response_format") or {}).get("json_schema") or {}).get("schema")
            content = json.dumps(answer(body.get("messages", []), schema))
            n_in = sum(len(m.get("content", "")) for m in body.get("messages", [])) // 4
            self._send(200, {"id": "fake", "object": "chat.completion", "created": int(time.time()), "model": body.get("model", "fake-model"),
                             "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
                             "usage": {"prompt_tokens": n_in, "completion_tokens": len(content) // 4, "total_tokens": n_in + len(content) // 4}})
    return H


def serve(port: int, delay: float = 0.0) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(delay))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18006)
    ap.add_argument("--delay", type=float, default=0.0)
    a = ap.parse_args()
    serve(a.port, a.delay)
    print(f"fake LLM on http://127.0.0.1:{a.port}/v1", flush=True)
    threading.Event().wait()
