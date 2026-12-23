"""Start the demo app, or smoke-check it.

  python scripts/run_demo.py            interactive demo. If NL2SQL_LLM_URL is unset, the bundled fake LLM (no model, canned answers) is started.
  python scripts/run_demo.py --smoke    offline check, always against the fake LLM: (1) the Streamlit server answers its health endpoint,
                                        (2) one question goes question -> proposal -> approval -> read-only execution -> publication
                                        on the embedded PostgreSQL. Exit code 0 on success.

QA_ARM / QA_ARM_REGISTRY select the arm as usual.
"""
from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.qa_fake_llm import serve  # noqa: E402


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def app_command(*extra: str) -> list[str]:
    return [sys.executable, "-m", "streamlit", "run", str(ROOT / "app" / "qa_app.py"), "--browser.gatherUsageStats", "false", *extra]


def start_fake() -> str:
    port = free_port()
    serve(port)
    return f"http://127.0.0.1:{port}/v1"


def check_health(env: dict, timeout: float = 120) -> None:
    port = free_port()
    with tempfile.TemporaryFile("w+") as log:
        proc = subprocess.Popen(app_command("--server.port", str(port), "--server.address", "127.0.0.1", "--server.headless", "true"),
                                cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            end = time.time() + timeout
            while time.time() < end and proc.poll() is None:
                try:
                    if urllib.request.urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=2).read() == b"ok":
                        print("smoke: app health ok")
                        return
                except OSError:
                    time.sleep(0.5)
            log.seek(0)
            raise SystemExit("smoke: app did not become healthy\n" + log.read()[-4000:])
        finally:
            proc.terminate()
            try:
                proc.wait(20)
            except subprocess.TimeoutExpired:
                proc.kill()


def check_lifecycle(url: str) -> None:
    from nl2sql.qa.config import QAConfig
    from nl2sql.qa.db import DemoDB
    from nl2sql.qa.engine import Engine, LLMChat
    from nl2sql.qa.session import AWAITING, PUBLISHED, QASession

    cfg = QAConfig.from_env()
    db = DemoDB().start()
    try:
        engine = Engine(db.reader_dsn, LLMChat(url=url, model="fake-model"), cfg.arm, config=cfg)
        session = QASession(engine, principal=cfg.principal)
        run = session.ask("How many bikes of each type do we have?")
        if run.state != AWAITING:
            raise SystemExit(f"smoke: expected {AWAITING}, got {run.state} {run.error}")
        run = session.approve(run.run_id)
        if run.state != PUBLISHED:
            raise SystemExit(f"smoke: expected {PUBLISHED}, got {run.state} {run.error}")
        print(f"smoke: arm {cfg.arm}: question -> approval -> read-only execution -> published ok")
    finally:
        db.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    args = ap.parse_args()
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    if args.smoke or not env.get("NL2SQL_LLM_URL"):
        env["NL2SQL_LLM_URL"], env["NL2SQL_LLM_MODEL"] = start_fake(), "fake-model"
        print(f"using the fake LLM at {env['NL2SQL_LLM_URL']} (canned answers, no model)")
    if args.smoke:
        check_health(env)
        check_lifecycle(env["NL2SQL_LLM_URL"])
        return
    try:
        raise SystemExit(subprocess.call(app_command(), cwd=ROOT, env=env))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
