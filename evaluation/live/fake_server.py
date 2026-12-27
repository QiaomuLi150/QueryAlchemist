"""A local OpenAI-compatible endpoint backed by the scripted demo model, for testing the live harness (recorder, caps, failure recording, driver) without any inference server.
It is NOT a language model and is never used for a qualification result."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from nl2sql.consultation.demo_model import DemoModel


def serve(fail_every: int = 0, delay: float = 0.0):
    state = {"n": 0}
    model = DemoModel()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, obj):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            if self.path.endswith("/models"):
                self._send(200, {"data": [{"id": "fake-demo", "max_model_len": 16384, "root": ""}]})
            else:
                self._send(200, {"version": "fake"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode())
            state["n"] += 1
            if delay:
                time.sleep(delay)
            if fail_every and state["n"] % fail_every == 0:
                self._send(500, {"error": {"message": "injected failure"}})
                return
            msgs = body["messages"]
            text = model(msgs, None)
            self._send(200, {"choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                             "usage": {"prompt_tokens": sum(len(m["content"]) for m in msgs) // 4, "completion_tokens": len(text) // 4}})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/v1"
