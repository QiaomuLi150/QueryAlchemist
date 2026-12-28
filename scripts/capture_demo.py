"""Publication-safe capture of the scripted demonstration: screenshots, transcripts, timings and a manifest (execution mode on every entry).

    python scripts/capture_demo.py OUTDIR --app-python /path/to/venv/bin/python [--chromium /path/to/chrome]

Needs `playwright` (and a Chromium) in the interpreter that runs THIS script; the application itself is started with --app-python, which needs only requirements.txt. Two scripted runs are captured:
T1, the in-process scripted demo model (the default of the page), and T2, a scripted OpenAI-compatible endpoint reached through the real model client (the page then says `scripted endpoint (T2)`, never
`live`). Nothing here is a live model. Every screenshot is named, hashed and listed in manifest.json with its execution_mode, mode_label and model identity; the checker in
evaluation/qualification/manifest.py refuses a manifest that lets a scripted run look live. Page text is scanned for machine paths, account names and credentials before anything is kept."""
from __future__ import annotations

import argparse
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
sys.path.insert(0, str(ROOT))
from evaluation.qualification import manifest as MF                    # noqa: E402
from evaluation.qualification.scripted_endpoint import ScriptedEndpoint   # noqa: E402

UNSAFE = re.compile(r"/tmp/|/home/|/mnt/|[A-Za-z]:\\|sk-[A-Za-z0-9]{8,}|Traceback")
SECRET = "capture-demo-credential-NOT-A-REAL-KEY"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class App:
    def __init__(self, python: str, env_extra: dict, tmp: Path):
        self.port = free_port()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("NL2SQL_", "QA_", "PG"))}
        env.update(TMPDIR=str(tmp), PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(ROOT), **env_extra)
        self.log = tmp / f"server-{self.port}.log"
        self.proc = subprocess.Popen([python, "-m", "streamlit", "run", "app/consultation_app.py", "--server.headless", "true", "--server.port", str(self.port), "--browser.gatherUsageStats", "false"],
                                     cwd=ROOT, env=env, stdout=self.log.open("w"), stderr=subprocess.STDOUT)
        t0 = time.time()
        while time.time() - t0 < 120:
            try:
                if urllib.request.urlopen(f"http://127.0.0.1:{self.port}/_stcore/health", timeout=2).status == 200:
                    return
            except OSError:
                time.sleep(0.3)
        raise TimeoutError("the application did not start")

    def stop(self):
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)                  # only the process started here
            try:
                self.proc.wait(30)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def decision(action, message="", spec=None, lookup=""):
    return {"action": action, "message": message, "retrieve": {"queries": [], "tables": []}, "approaches": [], "spec": spec, "lookup_question": lookup}


def run_flow(page, label: str, steps: list, out: Path, entries: list, mode: str, mode_label: str, model: str, scenario: str, timings: dict, transcript: list):
    """steps: (screenshot name, kind, argument, wait-for text). kind: 'shot' | 'say' | 'click'."""
    for name, kind, arg, wait in steps:
        t0 = time.time()
        if kind == "say":
            box = page.locator('textarea[data-testid="stChatInputTextArea"]')
            box.fill(arg)
            box.press("Enter")
        elif kind == "click":
            page.get_by_role("button", name=re.compile(arg)).first.click()
        if wait:
            page.get_by_text(re.compile(wait)).first.wait_for(timeout=120_000)
        if kind in ("say", "click"):
            timings[f"{label}:{name}"] = round(time.time() - t0, 2)
        if name:
            if "delivered" in name:
                page.locator('[data-testid="stDataFrame"]').first.wait_for(timeout=60_000)
                page.locator('[data-testid="stDataFrame"]').first.scroll_into_view_if_needed()
            page.wait_for_timeout(2000)                                  # let the canvas-drawn table finish rendering
            f = out / f"{name}.png"
            page.screenshot(path=str(f), full_page=True)
            entries.append(MF.entry(f, mode=mode, label=mode_label, model=model, scenario=scenario))
    text = page.inner_text("body")
    transcript.append((label, text))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("outdir")
    ap.add_argument("--app-python", required=True)
    ap.add_argument("--chromium", default=os.environ.get("PW_CHROMIUM_EXE", ""))
    a = ap.parse_args(argv)
    from playwright.sync_api import sync_playwright

    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="qc-", dir="/tmp"))
    entries, timings, transcript, problems = [], {}, [], []
    cases = {c["id"]: c for c in json.loads((ROOT / "evaluation/qualification/cases_t2.json").read_text())["cases"]}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(**({"executable_path": a.chromium} if a.chromium else {}))
            # ---------------------------------------------------------------- T1: the scripted demo model, in process
            app = App(a.app_python, {}, tmp)
            try:
                ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                page = ctx.new_page()
                t0 = time.time()
                page.goto(f"http://127.0.0.1:{app.port}/")
                page.get_by_text("AI Data Consultant").first.wait_for(timeout=120_000)
                page.get_by_text(re.compile(r"verified \(100 tables")).first.wait_for(timeout=120_000)
                timings["T1:first_load_to_verified_caption"] = round(time.time() - t0, 2)
                run_flow(page, "T1", [
                    ("01_start", "shot", None, None),
                    ("02_recommendations", "say", "Recommend approaches for delinquency risk", "Account-level delinquency risk"),
                    ("03_specification", "say", "Write a specification for a delinquency dataset", "Data feasibility"),
                    ("04_statement_awaiting_approval", "say", "extract", "has not run"),
                    ("05_delivered_dataset_and_verification", "click", r"Approve and run exactly this statement", "Delivered 100 row"),
                    ("06_modelling_guidance", "say", "guide me", "Modelling guidance"),
                ], out, entries, "T1", "scripted demo model", "scripted", "Q10", timings, transcript)
                page.locator("section[data-testid='stSidebar']").screenshot(path=str(out / "07_sidebar_pack_and_switches.png"))
                entries.append(MF.entry(out / "07_sidebar_pack_and_switches.png", mode="T1", label="scripted demo model", model="scripted", scenario="Q10"))
                ctx.close()
            finally:
                app.stop()
            # ---------------------------------------------------------------- T2: a scripted endpoint through the real client
            ep = ScriptedEndpoint(api_key=SECRET)
            url = ep.start()
            case = cases["Q02-2"]
            for d in (decision("specify", "A specification.", spec=case["spec"]), decision("extract")):
                ep.push("decide", d)
            ep.push("sql", {"sql": case["model_sql"], "notes": ""})
            app = App(a.app_python, {"NL2SQL_LLM_URL": url, "NL2SQL_LLM_MODEL": "scripted/qualification", "NL2SQL_LLM_API_KEY": SECRET, "QA_EXECUTION_MODE": "T2"}, tmp)
            try:
                ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                page = ctx.new_page()
                page.goto(f"http://127.0.0.1:{app.port}/")
                page.get_by_text(re.compile(r"scripted endpoint \(T2\)")).first.wait_for(timeout=120_000)
                run_flow(page, "T2", [
                    ("08_t2_start_scripted_endpoint", "shot", None, None),
                    ("09_t2_specification", "say", case["request"], "Specification v"),
                    ("10_t2_statement_awaiting_approval", "say", "extract", "has not run"),
                    ("11_t2_delivered_dataset", "click", r"Approve and run exactly this statement", "Delivered 100 row"),
                ], out, entries, "T2", "scripted endpoint", "scripted/qualification", "Q10", timings, transcript)
                ctx.close()
            finally:
                app.stop()
                ep.stop()
            browser.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for label, text in transcript:
        if UNSAFE.search(text) or SECRET in text:
            problems.append(f"the {label} page text matches a publication-safety pattern: {UNSAFE.search(text).group(0) if UNSAFE.search(text) else 'credential'}")
        (out / f"transcript_{label}.txt").write_text(text + "\n")
        entries.append(MF.entry(out / f"transcript_{label}.txt", mode=label, label="scripted demo model" if label == "T1" else "scripted endpoint", model="scripted" if label == "T1" else "scripted/qualification", scenario="Q10", note="page text at the end of the flow"))
    man = {"purpose": "scripted demonstration capture; nothing here is a live model", "viewport": "1280x800", "timings_seconds": timings, "entries": entries}
    (out / "manifest.json").write_text(json.dumps(man, indent=1) + "\n")
    problems += MF.check(out)
    n_shots = len([e for e in entries if e["file"].endswith(".png")])
    if n_shots < 8:
        problems.append(f"only {n_shots} screenshots captured (at least 8 required)")
    print(f"capture: {n_shots} screenshots, {len(transcript)} transcripts; problems: {problems or 'none'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
