"""OFFLINE mock of /v1/chat/completions (never a model): answers every consultant request with a 'reply' action and every requirement check with none; writes vLLM-style access-log lines. Used only to test the runner's real-mode path (metering, ledger ceilings, log reconciliation, commitment)."""
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
LOG = sys.argv[1]
import os
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        out = json.dumps({"data": [{"id": "Qwen/Qwen3.8-27B-INT4", "max_model_len": 16384}]}).encode(); open(LOG, "a").write('INFO:     127.0.0.1:1 - "GET /v1/models HTTP/1.1" 200 OK\n')
        self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
    def do_POST(self):
        p = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/tokenize":
            sys.path.insert(0, os.environ["MOCK_RUNTIME"]); from nl2sql.consultant import budget as BG
            out = json.dumps({"count": BG.count_messages(p["messages"])[0] + int(os.environ.get("MOCK_SKEW", "0")), "max_model_len": 16384, "tokens": []}).encode(); open(LOG, "a").write('INFO:     127.0.0.1:1 - "POST /tokenize HTTP/1.1" 200 OK\n')
            self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out); return
        props = ((p.get("response_format") or {}).get("json_schema", {}).get("schema", {}) or {}).get("properties", {})
        body = {"requirements": []} if "requirements" in props else {"action": "reply", "reply": "ok", "topics": [], "facts": []}
        n = sum(len(m["content"]) for m in p["messages"]) // 4
        if p.get("stream"):
            n = sum(len(m['content']) for m in p['messages']) // 4; open(LOG, 'a').write('INFO:     127.0.0.1:1 - "POST /v1/chat/completions HTTP/1.1" 200 OK\n'); self.send_response(200); self.send_header('Content-Type', 'text/event-stream'); self.end_headers(); import time as _t; _t.sleep(0.3)
            txt = json.dumps(body); self.wfile.write(('data: ' + json.dumps({'choices': [{'delta': {'content': txt[:10]}}]}) + '\n\n').encode()); self.wfile.write(('data: ' + json.dumps({'choices': [{'delta': {'content': txt[10:]}, 'finish_reason': 'stop'}]}) + '\n\n').encode()); self.wfile.write(('data: ' + json.dumps({'choices': [], 'usage': {'prompt_tokens': int(os.environ.get('MOCK_PT', n)), 'completion_tokens': 20}}) + '\n\ndata: [DONE]\n\n').encode()); return
        out = json.dumps({"id": "x", "object": "chat.completion", "model": p["model"], "choices": [{"index": 0, "message": {"role": "assistant", "content": json.dumps(body)}, "finish_reason": "stop"}], "usage": {"prompt_tokens": n, "completion_tokens": 20, "total_tokens": n + 20}}).encode()
        open(LOG, "a").write('INFO:     127.0.0.1:1 - "POST /v1/chat/completions HTTP/1.1" 200 OK\n')
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", int(sys.argv[2])), H).serve_forever()
