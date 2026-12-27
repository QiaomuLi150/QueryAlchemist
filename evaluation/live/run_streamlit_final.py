"""Final milestone, phase S (Streamlit): drive the real Streamlit page (`app/consultation_app.py`, Streamlit's AppTest runner) with the deployed model. Every model attempt is recorded and counted against the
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
from nl2sql.knowledge.repository import KnowledgeRepository  # noqa: E402

APP = str(Path(__file__).resolve().parents[2] / "app" / "consultation_app.py")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--url", default="http://127.0.0.1:8011/v1")
    ap.add_argument("--model", default="edumas-qwen38-bf16")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rec = H.Recorder(out / "model_requests.json", H.Caps(phases={"S": 8}, total_requests=8, prompt_tokens=120_000, completion_tokens=40_000))
    rec.phase, rec.workflow = "S", "STREAMLIT"
    import os
    os.environ["NL2SQL_LLM_URL"], os.environ["NL2SQL_LLM_MODEL"] = a.url, a.model

    import nl2sql.qa.engine as E

    def recording_chat(*args, **kw):                       # the page calls LLMChat(max_tokens=3000): same arguments, recorded and counted
        return H.make_chat(a.url, a.model, rec, max_tokens=kw.get("max_tokens", 3000))
    E.LLMChat = recording_chat

    tpl = next(t for t in KnowledgeRepository.load().templates() if not t["executable"]["template"] and t["family"] == "record_count")
    QUESTION = tpl["executable"]["orig_request"]
    REQUEST = ("Build a modelling dataset with one row per credit account (all accounts) containing the account's credit limit and the highest days past due on any of its delinquency events "
               "(zero when it has none). Use the as-of date 2026-10-31 where a date is needed. Please go ahead and prepare the statement.")
    log: list = []

    def step(at, label, fn):
        rec.turn = len(log) + 1
        t0 = time.perf_counter()
        fn()
        c = at.session_state["consultation"] if "consultation" in at.session_state else None
        log.append({"step": label, "wall_s": round(time.perf_counter() - t0, 1), "exception": [str(e.value)[:300] for e in at.exception], "buttons": [b.label for b in at.button],
                    "last_message": (c.ws.messages[-1]["text"][:600] if c and c.ws.messages else None), "sidebar": [m.value[:200] for m in at.sidebar.markdown][:8], "captions": [x.value[:200] for x in at.sidebar.caption][:4]})
        print(f"[{time.strftime('%H:%M:%S')}] {label}: exceptions={len(at.exception)} buttons={[b.label[:28] for b in at.button]}", flush=True)

    at = AppTest.from_file(APP, default_timeout=900)
    step(at, "load", lambda: at.run())

    def say(text):
        at.chat_input[0].set_value(text).run()

    def approve():
        b = [x for x in at.button if x.label.startswith("Approve and run exactly this statement")]
        if b:
            b[0].click().run()

    step(at, "verified-template question", lambda: say(QUESTION))
    step(at, "approve it", approve)
    step(at, "fully specified dataset request", lambda: say(REQUEST))
    step(at, "approve the dataset statement", approve)
    c = at.session_state["consultation"]
    result = {"phase": "S", "steps": log, "delivered": {k: {"rows": len(v["rows"]), "columns": v["columns"], "report": {p["name"]: p["status"] for p in v["report"]["properties"]}} for k, v in c.delivered.items()},
              "gateway": [r.as_dict() for r in c.gateway.log], "events": c.events[-10:], "has_export_button": any("Export dataset" in str(getattr(d, "label", "")) for d in at.get("download_button")),
              "confirm_button_label": next((b.label for b in at.button if b.label.startswith("This is the definition I meant")), None),
              "switches": [(cb.label, cb.value) for cb in at.sidebar.checkbox], "messages": [m["text"][:600] for m in c.ws.messages], "turn_knowledge": [e for e in c.events if e["kind"].startswith("reuse")]}
    (out / "streamlit_live.json").write_text(json.dumps(result, indent=1, default=str))
    print("totals:", rec.totals())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
