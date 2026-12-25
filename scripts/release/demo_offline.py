"""Interactive OFFLINE demonstration of the AI Data Consultant: the real Streamlit app, an embedded synthetic PostgreSQL, and a SCRIPTED model on loopback.

No model endpoint, no network, no GPU, no data download. The scripted model replays fixed replies, so it only works if you follow the scenario: the messages to type are printed first.
It shows what the application does with a model's proposal (contract, approval, reviewed operators, verification, export). It says nothing about how a real model proposes.

    python scripts/release/demo_offline.py A          # supported calculation
    python scripts/release/demo_offline.py B          # structured error recovery (the plan is wrong in two visible ways)
    python scripts/release/demo_offline.py C          # limitations (an unsupported request; a wrong source column that nothing detects)
    options: --port 8501   --keep (keep the database directory)

Stop with Ctrl-C. The app listens on 127.0.0.1 only and has no authentication."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import scenarios                                    # noqa: E402
from nl2sql.consultant.data import LendingDB               # noqa: E402

NOTES = {
    "A": "Expect: options (the forecast is marked unsupported), a plan whose contract ties each column to your words, an exact statement waiting for approval, a verified 3,300 x 3 dataset.",
    "B": "Expect: the plan is HELD (period in the wrong direction; one column rests on words you never wrote). Fix both with typed decisions: no model request is made for either.\n"
         "Then change a confirmed period while the statement awaits approval: the statement is discarded and the old approval cannot be used.",
    "C": "Expect: (1) the forecast cannot be chosen; (2) after 'New consultation', a plan that attaches your real words to the WRONG source column is not held, is approved, verified "
         "('12 of 12 checks passed') and published; read the source of 'income' in the plan and the statement; then ask for the revision.",
}


def serve(script) -> ThreadingHTTPServer:
    class Model(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            schema = (body.get("response_format") or {}).get("json_schema", {}).get("schema")
            try:
                content = script(body["messages"], schema)
            except IndexError:
                msg = json.dumps({"error": {"message": "scripted demo: no reply left for this request. Restart the demo and follow the printed steps.", "type": "scripted"}}).encode()
                self.send_response(500)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(msg)))
                self.end_headers()
                self.wfile.write(msg)
                return
            data = json.dumps({"id": "x", "object": "chat.completion", "created": 0, "model": "scripted", "choices": [{"index": 0, "finish_reason": "stop",
                               "message": {"role": "assistant", "content": content}}], "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenario", choices=["A", "B", "C"])
    ap.add_argument("--port", type=int, default=8501)
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    script, steps = scenarios.preload(a.scenario)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))     # a TERM stops the app and the embedded PostgreSQL cleanly, like Ctrl-C
    tmp = Path(tempfile.mkdtemp(prefix="qa_offline_demo_"))
    print(f"[demo] starting an embedded synthetic PostgreSQL (3,000 + 300 applicants) in {tmp / 'pg'} ...", flush=True)
    with LendingDB(tmp / "pg", applicants=3000, unlabeled=300) as db:
        server = serve(script)
        env = {**os.environ, "QA_DB_URL": db.reader_dsn, "NL2SQL_LLM_URL": f"http://127.0.0.1:{server.server_port}/v1", "NL2SQL_LLM_MODEL": "scripted",
               "M22_STATE_DIR": str(tmp / "state"), "QA_AUDIT_DIR": str(tmp / "audit"), "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost", "PYTHONPATH": str(ROOT)}
        env.pop("QA_LEDGER", None)
        print("\n=== SCRIPTED-MODEL DEMONSTRATION (scenario %s): no real model is involved ===" % a.scenario)
        print(NOTES[a.scenario])
        print("\nSteps, in order:")
        for i, s in enumerate(steps, 1):
            print(f"  {i}. {s}")
        print(f"\nOpen http://127.0.0.1:{a.port}   (Ctrl-C to stop)\n", flush=True)
        try:
            subprocess.run([sys.executable, "-m", "streamlit", "run", str(ROOT / "app" / "consultant_app.py"), "--server.port", str(a.port), "--server.headless", "true",
                            "--browser.gatherUsageStats", "false", "--server.address", "127.0.0.1"], cwd=ROOT, env=env)
        except KeyboardInterrupt:
            pass
        finally:
            server.shutdown()
    if not a.keep:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
