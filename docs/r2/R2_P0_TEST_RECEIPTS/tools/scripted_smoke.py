"""Deterministic scripted smoke of the v2 consultation page (no model endpoint, no network): drives the real Streamlit page through Streamlit's AppTest with the scripted
demo model, approves the statement, exports the dataset and records what the delivery contains. Run from the checkout under test with the application's interpreter.
Writes one JSON receipt. It changes nothing in the checkout."""
import io, json, os, sys, time, zipfile
from pathlib import Path

out = Path(sys.argv[1])
assert not os.environ.get("NL2SQL_LLM_URL"), "a model endpoint is configured; this smoke must be scripted"
from streamlit.testing.v1 import AppTest

t = {}
def mark(k, t0): t[k] = round(time.monotonic() - t0, 3)
def say(at, text):
    at.chat_input[0].set_value(text).run()
    assert not at.exception, at.exception
    return " ".join(m.value for m in at.markdown)

T0 = time.monotonic()
at = AppTest.from_file(os.path.join(os.getcwd(), "app/consultation_app.py"), default_timeout=300)
t0 = time.monotonic(); at.run(); mark("first_run_database_load_and_render_s", t0)
assert not at.exception, at.exception
caption = " ".join(c.value for c in at.caption)
steps = {}
for k, msg in (("recommend", "Recommend approaches for delinquency risk"), ("specify", "Write a specification for a delinquency dataset"), ("extract", "extract")):
    t0 = time.monotonic(); steps[k] = say(at, msg); mark(k + "_s", t0)
approve = [b for b in at.button if b.label.startswith("Approve and run exactly this statement")]
assert len(approve) == 1, "exactly one statement awaiting approval expected"
t0 = time.monotonic(); approve[0].click().run(); mark("approve_and_run_s", t0)
assert not at.exception, at.exception
c = at.session_state["consultation"]
run_id = next(iter(c.delivered))
d = c.delivered[run_id]
t0 = time.monotonic(); blob = c.export(run_id); mark("export_s", t0)
z = zipfile.ZipFile(io.BytesIO(blob))
names = z.namelist()
prov = json.loads(z.read("provenance.json"))
ver = json.loads(z.read("verification.json"))
spec = json.loads(z.read("specification.json"))
csv_rows = z.read("dataset.csv").decode().count("\n") - 1
t0 = time.monotonic(); guide = say(at, "guide me"); mark("guide_s", t0)
log = c.gateway.log
receipt = {
    "mode": "T1 scripted, in process (AppTest, scripted demo model)", "live_model_endpoint": False,
    "caption": caption, "model_label_in_caption": "scripted" in caption,
    "specification_version_line_present": "Specification v" in steps["specify"],
    "statement_has_not_run_notice": "has **not** run" in steps["extract"],
    "delivery": {"rows": len(d["rows"]), "columns": d["columns"], "truncated": d["truncated"], "published_row_text": "The statement ran: 100 row(s)" in " ".join(m.value for m in at.markdown)},
    "export": {"members": names, "bytes": len(blob), "dataset_csv_rows": csv_rows},
    "provenance_keys": sorted(prov.keys()),
    "provenance_has_software_version": any("version" in k and "specification" not in k for k in prov),
    "provenance_has_runtime_commit_or_pack_hash": any(("commit" in k) or ("pack" in k.replace("context_pack", "")) or ("sha256" in k) for k in prov),
    "verification_properties": {(p.get("property") or p.get("name") or str(i)): p.get("status") for i, p in enumerate(ver.get("properties", [])) if isinstance(p, dict)},
    "semantic_fidelity": next((p.get("status") for p in ver.get("properties", []) if isinstance(p, dict) and (p.get("property") or p.get("name")) == "semantic_fidelity"), None),
    "guidance_labelled_unverified": "not verified" in guide,
    "gateway": {"requests": len(log), "paths": sorted({r.path for r in log}), "max_tokens": max(r.tokens for r in log), "max_tables_named": max(len(r.tables_named) for r in log)},
    "model_object": type(getattr(c, "chat", None)).__name__,
    "timings_s": t, "total_s": round(time.monotonic() - T0, 3),
    "exceptions": [str(e.value) for e in at.exception],
    "verification_report": ver, "provenance": prov,
}
out.write_text(json.dumps(receipt, indent=1, default=str))
print(json.dumps({k: receipt[k] for k in ("mode", "delivery", "export", "provenance_keys", "semantic_fidelity", "total_s")}, indent=1, default=str))
