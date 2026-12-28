"""Served-process smoke check of the AI Data Consultant (no model, no browser, no extra packages).

    python scripts/consultation_smoke.py [--sessions 2] [--report out.json] [--keep-tmp]

It starts `streamlit run app/consultation_app.py` as a child process with the scripted demo model, on a free port and a SHORT temporary directory of its own, waits for the health endpoint, and then
loads real page sessions over the server's websocket exactly as a browser does. A session passes only on RENDERED, database-verified content: the title, the caption "verified (100 tables, 950
columns, 10,000 rows, 140 foreign keys)", the 192-entry institutional pack line, the execution-mode label (T1), and NO exception element and a successfully finished script run. A health answer of 200 is
never enough: Streamlit reports it before the application script has run (docs/r2, OG-30). The process is then stopped with SIGTERM, by its own process id only, and the check fails if it does not exit,
if a PostgreSQL process of its own outlives it, or if directories it created are left in its temporary directory (these are reported as `leftovers`; the application removes its own since 2.0.1.dev0).

Exit code 0 only when every check passed. The JSON report records the timings, the rendered text that was asserted, and the execution mode (T1)."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERIFIED = "verified (100 tables, 950 columns, 10,000 rows, 140 foreign keys)"
MAX_TMP_CHARS = 40                                  # the page needs at most about 69; the smoke keeps well inside it


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def health(port: int, timeout: float = 90.0) -> float:
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=2) as r:
                if r.status == 200 and r.read().decode().strip() == "ok":
                    return time.monotonic() - start
        except OSError:
            pass
        time.sleep(0.2)
    raise TimeoutError("the health endpoint did not answer ok")


async def _session(port: int, timeout: float) -> dict:
    """One page session over the websocket: rerun the script, collect the rendered text elements and the exceptions until the script run finishes."""
    import websockets
    from streamlit.proto.BackMsg_pb2 import BackMsg
    from streamlit.proto.ForwardMsg_pb2 import ForwardMsg

    texts, exceptions = [], []
    t0 = time.monotonic()
    async with websockets.connect(f"ws://127.0.0.1:{port}/_stcore/stream", origin=f"http://127.0.0.1:{port}", subprotocols=["streamlit"], max_size=None) as ws:
        m = BackMsg()
        m.rerun_script.query_string = ""
        m.rerun_script.page_script_hash = ""
        await ws.send(m.SerializeToString())
        status = None
        while True:
            raw = await asyncio.wait_for(ws.recv(), timeout)
            f = ForwardMsg()
            f.ParseFromString(raw)
            kind = f.WhichOneof("type")
            if kind == "delta" and f.delta.WhichOneof("type") == "new_element":
                e = f.delta.new_element
                et = e.WhichOneof("type")
                if et == "markdown":
                    texts.append(e.markdown.body)
                elif et == "heading":
                    texts.append(e.heading.body)
                elif et == "exception":
                    exceptions.append(f"{e.exception.type}: {e.exception.message}")
            elif kind == "script_finished":
                status = f.script_finished
                break
    return {"seconds": round(time.monotonic() - t0, 3), "texts": texts, "exceptions": exceptions, "script_finished": status}


def judge(s: dict) -> list:
    """The reasons a session does not pass (empty when it passes)."""
    why = []
    joined = "\n".join(s["texts"])
    if s["exceptions"]:
        why.append("an exception element was rendered: " + " | ".join(x[:200] for x in s["exceptions"]))
    if s["script_finished"] != 0:
        why.append(f"the script run did not finish successfully (status {s['script_finished']})")
    if "AI Data Consultant" not in joined:
        why.append("the title was not rendered")
    if VERIFIED not in joined:
        why.append("the database-verified caption was not rendered")
    if not re.search(r"192 entries \(", joined):
        why.append("the 192-entry institutional pack line was not rendered")
    if "scripted demo model" not in joined or "(T1)" not in joined:
        why.append("the execution-mode label (scripted demo model, T1) was not rendered")
    return why


def processes_under(root: Path) -> list:
    out = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace")
        except OSError:
            continue
        if "postgres" in cmd and str(root) in cmd:
            out.append(int(pid))
    return out


def run(sessions: int, tmp_root: Path, startup_timeout: float, session_timeout: float) -> dict:
    report: dict = {"execution_mode": "T1", "mode_label": "scripted demo model", "tmp_root": "<short temporary directory>", "tmp_root_chars": len(str(tmp_root)), "failures": []}
    env = {k: v for k, v in os.environ.items() if not k.startswith(("NL2SQL_", "QA_", "PG"))}
    env.update(TMPDIR=str(tmp_root), PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(ROOT))
    port = free_port()
    log = tmp_root / "server.log"
    cmd = [sys.executable, "-m", "streamlit", "run", "app/consultation_app.py", "--server.headless", "true", "--server.port", str(port), "--browser.gatherUsageStats", "false"]
    t0 = time.monotonic()
    with log.open("w") as out:
        proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT)
    report["command"] = "python -m streamlit run app/consultation_app.py --server.headless true --server.port <free> --browser.gatherUsageStats false"
    try:
        report["health_seconds"] = round(health(port, startup_timeout), 3)
        report["health_is_not_readiness"] = "the page sessions below decide readiness"

        async def all_sessions():
            return await asyncio.gather(*[_session(port, session_timeout) for _ in range(sessions)])

        results = asyncio.run(all_sessions())
        report["sessions"] = [{"seconds": r["seconds"], "exceptions": r["exceptions"], "script_finished": r["script_finished"], "asserted_text": [t for t in r["texts"] if "verified (" in t or "entries (" in t or t == "AI Data Consultant"]} for r in results]
        report["first_page_seconds_from_launch"] = round(time.monotonic() - t0, 3)
        for i, r in enumerate(results):
            for w in judge(r):
                report["failures"].append(f"session {i + 1}: {w}")
        report["during_run"] = sorted(p.name for p in tmp_root.iterdir() if re.match(r"(orig-db|consultation)-", p.name))
    except Exception as e:                                                                    # noqa: BLE001 (the report must say what went wrong)
        report["failures"].append(f"{type(e).__name__}: {str(e)[:300]}")
    finally:
        started = time.monotonic()
        if proc.poll() is None:
            proc.send_signal(signal.SIGTERM)                                                  # only the process this script started, by its id
        try:
            report["exit_code"] = proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            report["exit_code"] = proc.wait()
            report["failures"].append("the server did not stop within 30 s of SIGTERM and was killed")
        report["stop_seconds"] = round(time.monotonic() - started, 3)
    if report.get("exit_code") not in (0, None):
        report["failures"].append(f"the server exited with code {report['exit_code']} after SIGTERM")
    time.sleep(0.5)
    report["orphan_postgres_processes"] = processes_under(tmp_root)
    if report["orphan_postgres_processes"]:
        report["failures"].append("a PostgreSQL process of this run outlived the server")
    report["leftovers"] = sorted(p.name for p in tmp_root.iterdir() if re.match(r"(orig-db|consultation)-", p.name))
    if report["leftovers"]:
        report["failures"].append("directories created by the application were left in its temporary directory: " + ", ".join(report["leftovers"]))
    report["server_log_tail"] = log.read_text(errors="replace")[-600:].replace(str(tmp_root), "<tmp>")
    report["passed"] = not report["failures"]
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sessions", type=int, default=2, help="concurrent page sessions to load (default 2)")
    ap.add_argument("--report", default="")
    ap.add_argument("--tmp-parent", default="/tmp", help="where the short temporary directory is made")
    ap.add_argument("--startup-timeout", type=float, default=120.0)
    ap.add_argument("--session-timeout", type=float, default=180.0)
    ap.add_argument("--keep-tmp", action="store_true")
    ap.add_argument("--max-tmp-chars", type=int, default=MAX_TMP_CHARS, help="refuse a longer temporary directory (raise it only to demonstrate the long-path failure)")
    a = ap.parse_args(argv)
    tmp_root = Path(tempfile.mkdtemp(prefix="qs-", dir=a.tmp_parent)).resolve()
    if len(str(tmp_root)) > a.max_tmp_chars:
        shutil.rmtree(tmp_root, ignore_errors=True)
        print(f"the temporary directory path {tmp_root} is longer than {a.max_tmp_chars} characters; use --tmp-parent with a shorter directory", file=sys.stderr)
        return 2
    try:
        rep = run(a.sessions, tmp_root, a.startup_timeout, a.session_timeout)
    finally:
        if not a.keep_tmp:
            shutil.rmtree(tmp_root, ignore_errors=True)
    if a.report:
        Path(a.report).write_text(json.dumps(rep, indent=1) + "\n")
    print(f"consultation smoke: {'PASS' if rep['passed'] else 'FAIL'}; health {rep.get('health_seconds')} s, first page {rep.get('first_page_seconds_from_launch')} s, "
          f"{len(rep.get('sessions', []))} session(s), exit {rep.get('exit_code')}, leftovers {rep.get('leftovers')}, orphan postgres {rep.get('orphan_postgres_processes')}")
    for f in rep["failures"]:
        print("  -", f)
    return 0 if rep["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
