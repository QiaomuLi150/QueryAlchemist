"""Stage 3A phase C: drive the real Streamlit page (`app/consultation_app.py`, Streamlit's AppTest runner) with the deployed model. Every model attempt is recorded and counted against the
phase-C cap by the same recording client; the page's own `LLMChat` is replaced by that client only so that requests are counted, with identical request shape.

    python evaluation/live/run_streamlit.py --out DIR [--url ...] [--model ...]"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from streamlit.testing.v1 import AppTest  # noqa: E402

from evaluation.live import harness as H  # noqa: E402
from evaluation.live import workflows as WF  # noqa: E402

APP = str(Path(__file__).resolve().parents[2] / "app" / "consultation_app.py")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--url", default="http://127.0.0.1:8011/v1")
    ap.add_argument("--model", default="edumas-qwen38-bf16")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rec = H.Recorder(out / "model_requests.json")
    rec.phase, rec.workflow = "C", "STREAMLIT"
    import os
    os.environ["NL2SQL_LLM_URL"], os.environ["NL2SQL_LLM_MODEL"] = a.url, a.model

    import nl2sql.qa.engine as E

    def recording_chat(*args, **kw):                       # the page calls LLMChat(max_tokens=3000): same arguments, recorded and counted
        return H.make_chat(a.url, a.model, rec, max_tokens=kw.get("max_tokens", 3000))
    E.LLMChat = recording_chat

    log: list = []

    def step(at, label, fn):
        rec.turn = len(log) + 1
        t0 = time.perf_counter()
        fn()
        md = [m.value for m in at.markdown]
        log.append({"step": label, "wall_s": round(time.perf_counter() - t0, 1), "exception": [str(e.value)[:300] for e in at.exception], "buttons": [b.label for b in at.button],
                    "last_message": (at.session_state["consultation"].ws.messages[-1]["text"][:600] if "consultation" in at.session_state and at.session_state["consultation"].ws.messages else None), "markdown_tail": md[-4:]})
        print(f"[{time.strftime('%H:%M:%S')}] {label}: exceptions={len(at.exception)} buttons={[b.label[:28] for b in at.button]}", flush=True)

    at = AppTest.from_file(APP, default_timeout=900)
    step(at, "load", lambda: at.run())

    def say(text):
        at.chat_input[0].set_value(text).run()

    def approve():
        b = [x for x in at.button if x.label.startswith("Approve and run exactly this statement")]
        if b:
            b[0].click().run()

    step(at, "W01 direct question", lambda: say(WF.W["W01"]["text"]))
    if not [b for b in at.button if b.label.startswith("Approve")]:
        step(at, "W01 nudge", lambda: say(WF.NUDGE_RUN))
    step(at, "W01 approve", approve)
    step(at, "dataset request", lambda: say(WF.W["W09"]["text"]))
    if not at.session_state["consultation"].ws.plan:
        step(at, "dataset nudge", lambda: say(WF.NUDGE_SPEC))
    step(at, "build", lambda: say(WF.BUILD))
    step(at, "dataset approve", approve)
    step(at, "guidance", lambda: say(WF.W["W05_GUIDE"]["text"]))
    c = at.session_state["consultation"]
    result = {"phase": "C", "steps": log, "delivered": {k: {"rows": len(v["rows"]), "columns": v["columns"], "report": {p["name"]: p["status"] for p in v["report"]["properties"]}} for k, v in c.delivered.items()},
              "gateway": [r.as_dict() for r in c.gateway.log], "events": c.events[-10:], "has_export_button": any("Export dataset" in str(getattr(d, "label", "")) for d in at.get("download_button")),
              "confirm_button_label": next((b.label for b in at.button if b.label.startswith("This is the definition I meant")), None), "messages": [m["text"][:600] for m in c.ws.messages]}
    (out / "streamlit_live.json").write_text(json.dumps(result, indent=1, default=str))
    print("totals:", rec.totals())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
