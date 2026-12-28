"""Q10 for the live tier: one browser session, four flows, screenshots, a transcript and a manifest labelled with the execution mode.

    python scripts/capture_live.py OUTDIR --app-python VENV_PYTHON --proxy-url http://127.0.0.1:PORT/v1 --model NAME [--mode T3|T2] [--chromium PATH]

Run by the live runner at its registered point (after the Q08 cases, before the CORR-01 probes) with the metering proxy in front of the endpoint, so every model call it makes is counted against the ceiling.
It starts the application (with NL2SQL_LLM_URL pointing at the proxy), then drives, with fixed analyst turns: a reuse hit, a profiling request, an extraction with an export download, and a revision. Each flow waits up to
240 s for what it expects; a flow that does not get it is recorded as failed and the session moves on (no retry). The exported zip is saved for the runner to verify. It needs `playwright` in the interpreter that runs it."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from capture_demo import UNSAFE, App                                  # noqa: E402
from evaluation.qualification import manifest as MF                     # noqa: E402

WAIT_MS = 240_000
APPROVE = re.compile(r"Approve and run exactly this statement")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("outdir")
    ap.add_argument("--app-python", required=True)
    ap.add_argument("--proxy-url", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--mode", default="T3", choices=("T2", "T3"))
    ap.add_argument("--chromium", default=os.environ.get("PW_CHROMIUM_EXE", ""))
    a = ap.parse_args(argv)
    from playwright.sync_api import sync_playwright

    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    doc = json.loads((ROOT / "evaluation/qualification/cases_live.json").read_text())
    cases = {c["id"]: c for c in doc["cases"]}
    label = "live" if a.mode == "T3" else "scripted endpoint"
    env = {"NL2SQL_LLM_URL": a.proxy_url, "NL2SQL_LLM_MODEL": a.model, "NL2SQL_LLM_RETRIES": "0"}
    if a.mode == "T2":
        env["QA_EXECUTION_MODE"] = "T2"
    tmp = Path(tempfile.mkdtemp(prefix="ql-", dir="/tmp"))
    entries, flows, transcript = [], {}, []
    app = App(a.app_python, env, tmp)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(**({"executable_path": a.chromium} if a.chromium else {}))
            ctx = browser.new_context(viewport={"width": 1280, "height": 800}, accept_downloads=True)
            page = ctx.new_page()
            page.goto(f"http://127.0.0.1:{app.port}/")
            page.get_by_text(re.compile(rf"{label} \({a.mode}\)")).first.wait_for(timeout=120_000)

            def shot(name):
                page.wait_for_timeout(2000)
                f = out / f"{name}.png"
                page.screenshot(path=str(f), full_page=True)
                entries.append(MF.entry(f, mode=a.mode, label=label, model=a.model, scenario="Q10"))

            def say(text):
                box = page.locator('textarea[data-testid="stChatInputTextArea"]')
                box.fill(text)
                box.press("Enter")

            def wait_for(pattern, timeout=WAIT_MS):
                page.get_by_text(re.compile(pattern)).first.wait_for(timeout=timeout)

            def approve_if_offered(timeout=WAIT_MS):
                btn = page.get_by_role("button", name=APPROVE).first
                btn.wait_for(timeout=timeout)
                btn.click()

            def flow(name, fn):
                t0 = time.time()
                try:
                    fn()
                    flows[name] = {"ok": True, "seconds": round(time.time() - t0, 1)}
                except Exception as e:                                         # noqa: BLE001 (a failed flow is a result, not an error to retry)
                    flows[name] = {"ok": False, "seconds": round(time.time() - t0, 1), "error": type(e).__name__}
                    shot(f"{name}_failed_state")

            def reuse():
                say(cases["Q06-hit-1"]["turns"][0]["say"])
                approve_if_offered()
                wait_for(r"Delivered \d+ row")
                shot("q06_reuse_hit_delivered")

            def profile():
                say(cases["Q05-1"]["turns"][1]["say"])
                approve_if_offered()
                wait_for(r"Profile of ")
                shot("q05_profile")

            def extraction():
                say(cases["Q02-2"]["turns"][0]["say"])
                try:
                    approve_if_offered(timeout=90_000)
                except Exception:                                              # noqa: BLE001
                    say("extract")
                    approve_if_offered()
                wait_for(r"Delivered \d+ row")
                page.locator('[data-testid="stDataFrame"]').last.wait_for(timeout=60_000)
                shot("q02_delivered_dataset_and_verification")
                with page.expect_download(timeout=60_000) as d:
                    page.get_by_role("button", name=re.compile(r"Export dataset")).last.click()
                d.value.save_as(str(out / "q09_export.zip"))
                shot("q09_after_export")

            def revision():
                say(cases["Q07-1"]["turns"][4]["say"])
                try:
                    approve_if_offered(timeout=90_000)
                except Exception:                                              # noqa: BLE001
                    say("extract")
                    approve_if_offered()
                page.get_by_text(re.compile(r"Delivered \d+ row")).nth(1).wait_for(timeout=WAIT_MS)
                shot("q07_revised_dataset")

            shot("q10_start")
            flow("reuse_hit", reuse)
            flow("profile", profile)
            flow("extraction_and_export", extraction)
            flow("revision", revision)
            transcript.append(page.inner_text("body"))
            browser.close()
    finally:
        app.stop()
        shutil.rmtree(tmp, ignore_errors=True)
    text = "\n".join(transcript)
    problems = [f"the page text matches a publication-safety pattern: {UNSAFE.search(text).group(0)}"] if UNSAFE.search(text) else []
    (out / "transcript.txt").write_text(text + "\n")
    entries.append(MF.entry(out / "transcript.txt", mode=a.mode, label=label, model=a.model, scenario="Q10", note="page text at the end of the session"))
    if (out / "q09_export.zip").exists():
        entries.append(MF.entry(out / "q09_export.zip", mode=a.mode, label=label, model=a.model, scenario="Q09"))
    (out / "manifest.json").write_text(json.dumps({"purpose": "live capture; the label says what produced it", "mode": a.mode, "viewport": "1280x800", "entries": entries}, indent=1) + "\n")
    (out / "q10_result.json").write_text(json.dumps({"flows": flows, "manifest_problems": MF.check(out) + problems, "screenshots": sum(1 for e in entries if e["file"].endswith(".png"))}, indent=1) + "\n")
    print(json.dumps({"flows": {k: v["ok"] for k, v in flows.items()}, "problems": MF.check(out) + problems}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
