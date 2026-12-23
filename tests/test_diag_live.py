"""Offline test of the live driver against a local stub of an OpenAI-compatible endpoint (no model, loopback only)."""
import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from nl2sql.pgtemp import default_pg_bin

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "eval/e2e30/bundle.json"
# The clean-source distribution omits this fixture on purpose (its publication permission is unresolved: release/EXCLUSIONS.md). The two tests that read it are skipped ONLY when the file
# is absent; with the original fixture present they run unchanged. No other test uses it.
needs_e2e30_bundle = pytest.mark.skipif(not BUNDLE.exists(), reason="eval/e2e30/bundle.json is intentionally absent from the clean-source distribution (restricted fixture); see release/EXCLUSIONS.md")
spec = importlib.util.spec_from_file_location("diag_live", ROOT / "scripts/diag_live.py")
DL = importlib.util.module_from_spec(spec)
spec.loader.exec_module(DL)


@needs_e2e30_bundle
def test_packet_is_deterministic_and_bounded(tmp_path):
    b = json.loads(BUNDLE.read_text())["bundles"][0]["cases"]
    ids = [c["id"] for c in b[:4]]
    p1 = DL.build_packet(BUNDLE, ids, "m", "http://x/v1", ("D0", "D5"))
    p2 = DL.build_packet(BUNDLE, ids, "m", "http://x/v1", ("D0", "D5"))
    assert DL.packet_sha(p1) == DL.packet_sha(p2)
    assert [s[1] for s in p1["starts"]] == ["D0", "D5", "D5", "D0", "D0", "D5", "D5", "D0"]      # alternating arm order
    assert p1["limits"]["starts"] == 8 and p1["limits"]["chat_requests"] == 3 + 3 + 3 + 3 + 3 + 3 + 3 + 3
    assert DL.per_start("A4R")["chat_requests"] == 8 and DL.per_start("M20")["chat_requests"] == 8 and DL.per_start("D6S")["chat_requests"] == 4
    with pytest.raises(ValueError):
        DL.build_packet(BUNDLE, ["nope"], "m", "http://x/v1")


def test_live_flag_required(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.argv", ["diag_live", "run", "--bundle", str(BUNDLE), "--packet", "x", "--out", str(tmp_path)])
    with pytest.raises(SystemExit, match="--live"):
        DL.main()


def test_compare_rows_numeric_tolerance():
    assert DL.compare_rows([[1, "a"], [2.0000001, "b"]], [[2, "b"], [1, "a"]])
    assert not DL.compare_rows([[1, "a"]], [[1, "b"]])


@needs_e2e30_bundle
@pytest.mark.skipif(default_pg_bin() is None, reason="no PostgreSQL binaries")
def test_run_against_stub_endpoint(tmp_path):
    cases = json.loads(BUNDLE.read_text())["bundles"][0]["cases"]
    oracle = {c["id"]: c["oracle"] for c in cases}
    seen = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            user = body["messages"][-1]["content"]
            sql = next((o for cid, o in oracle.items() if (c := next(x for x in cases if x["id"] == cid))["draft"]["objective"] in user), "SELECT 1")
            seen.append(body.get("max_tokens"))
            out = json.dumps({"id": "x", "object": "chat.completion", "created": 0, "model": "stub",
                              "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps({"sql": sql})}}],
                              "usage": {"prompt_tokens": 1000, "completion_tokens": 50, "total_tokens": 1050}}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}/v1"
        ids = [c["id"] for c in cases[:2]]
        packet = DL.build_packet(BUNDLE, ids, "stub", url, ("D0",))
        packet["limits"]["prompt_tokens"] = 10_000_000
        summary = DL.execute(packet, BUNDLE, tmp_path / "run", default_pg_bin(), url, "stub", trace=False)
    finally:
        srv.shutdown()
    assert summary["summary"]["per_arm"]["D0"] == {"correct": 2}
    assert summary["usage"]["chat_requests"] == 2 and summary["usage"]["prompt_tokens"] == 2000
    assert set(seen) == {600}
    # resume: consumed starts are skipped
    assert DL.consumed(tmp_path / "run" / "ledger.jsonl") == {(i, "D0") for i in ids}
