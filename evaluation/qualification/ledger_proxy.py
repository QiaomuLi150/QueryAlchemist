"""A metering reverse proxy for the live qualification (P5): every request the model client sends to the endpoint passes through it, is counted, and is refused once the ceiling is reached.

    python -m evaluation.qualification.ledger_proxy --upstream http://HOST:PORT/v1 --ceiling 150 --ledger ledger.jsonl [--port 0]

The application's client is pointed at the proxy (`NL2SQL_LLM_URL=http://127.0.0.1:PORT/v1`); its own retries therefore appear as separate requests, which is exactly what the ceiling counts (a WIRE attempt: anything that
left the client, including a client retry and the one authorized infrastructure re-run). The client or the harness may label a request with the header `X-QA-Attempt-Kind: infra_rerun`; the default is `initial`.
The ledger holds, per request: number, time, kind, status, milliseconds, payload hash, byte counts, the usage the endpoint reported, and whether the ceiling was hit. It never holds a prompt, a reply or a credential
(the Authorization header is forwarded and not read into the record). At the ceiling every further request gets HTTP 403 (not retryable by the client; a 503 would be retried and re-counted) with a JSON error and the proxy records `ceiling_reached`; nothing more reaches the endpoint.
A request without a valid positive Content-Length (including chunked transfer) is refused with 411 and a non-POST method with 405; neither is forwarded or counted. An existing ledger file is reloaded at start, so restarting the proxy cannot
reset the count. Ledger writes are flushed and fsynced. It is not used in the scripted tiers; it is tooling for P5, tested offline against the scripted endpoint, and has not touched a live endpoint."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

KINDS = ("initial", "infra_rerun")


class LedgerProxy:
    def __init__(self, upstream: str, ceiling: int = 150, ledger: Path | None = None, timeout: float = 300.0):
        self.upstream, self.ceiling, self.timeout = upstream.rstrip("/"), ceiling, timeout
        self.ledger_path = Path(ledger) if ledger else None
        self.entries: list = []
        self.default_kind = "initial"                                   # the harness sets infra_rerun here for the one authorized re-run (the client cannot add a header)
        self.ceiling_reached = False
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self.url = ""
        self._reload()

    def _reload(self) -> None:
        """Restore the count from an existing ledger file (a restart must not reset the ceiling)."""
        if not (self.ledger_path and self.ledger_path.exists()):
            return
        by_n: dict = {}
        for line in self.ledger_path.read_text().splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            if r.get("completed"):
                e = by_n.get(r["n"])
                if e is not None:
                    e.update(status=r["status"], ms=r["ms"], bytes_out=r["bytes_out"], usage=r["usage"])
            else:
                by_n[r["n"]] = r
                self.entries.append(r)
        self.ceiling_reached = any(e.get("refused") for e in self.entries) or self.wire_attempts >= self.ceiling

    @property
    def wire_attempts(self) -> int:
        return sum(1 for e in self.entries if not e.get("refused"))

    def start(self, port: int = 0) -> str:
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):                                                    # noqa: N802
                outer._handle(self)

            def _not_post(self):
                outer._reply(self, 405, {"error": {"message": "only POST is accepted; nothing was forwarded"}})

            do_GET = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _not_post

        self._server = ThreadingHTTPServer(("127.0.0.1", port), H)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}/v1"
        return self.url

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()

    def _append(self, rec: dict) -> None:                                         # caller holds the lock
        if self.ledger_path:
            with self.ledger_path.open("a") as f:
                f.write(json.dumps(rec) + "\n")
                f.flush()
                os.fsync(f.fileno())

    def _record(self, e: dict) -> None:                                           # caller holds the lock
        self.entries.append(e)
        self._append(e)

    def _handle(self, h) -> None:
        te = (h.headers.get("Transfer-Encoding") or "").strip().lower()
        cl = (h.headers.get("Content-Length") or "").strip()
        if te or not cl.isdigit() or int(cl) <= 0:
            h.close_connection = True
            return self._reply(h, 411, {"error": {"message": "a positive Content-Length is required (chunked transfer is not accepted); nothing was forwarded"}})
        body = h.rfile.read(int(cl))
        kind = h.headers.get("X-QA-Attempt-Kind", self.default_kind)
        entry = {"t": round(time.time(), 3), "kind": kind if kind in KINDS else "initial", "path": h.path, "payload_sha256": hashlib.sha256(body).hexdigest()[:16], "bytes_in": len(body)}
        with self._lock:
            if self.wire_attempts >= self.ceiling:
                self.ceiling_reached = True
                entry.update(n=len(self.entries) + 1, refused=True, status=403, ceiling_reached=True)
                self._record(entry)
                return self._reply(h, 403, {"error": {"message": f"the ledger ceiling of {self.ceiling} wire attempts was reached; nothing was sent to the endpoint"}})
            entry.update(n=len(self.entries) + 1, refused=False)
            self._record(entry)                                                   # counted before the request leaves: a request that hangs still counts
        t0 = time.monotonic()
        req = urllib.request.Request(self.upstream + h.path.removeprefix("/v1"), data=body, method="POST")
        for k in ("Content-Type", "Authorization"):
            if h.headers.get(k):
                req.add_header(k, h.headers[k])
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                data, status = r.read(), r.status
        except urllib.error.HTTPError as e:
            data, status = e.read(), e.code
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            data, status = json.dumps({"error": {"message": f"upstream unreachable: {type(e).__name__}"}}).encode(), 502
        ms = round((time.monotonic() - t0) * 1000, 1)
        try:
            u = json.loads(data).get("usage") or {}
            usage = {"prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens")}
        except (ValueError, AttributeError):
            usage = None
        with self._lock:
            entry["status"], entry["ms"], entry["bytes_out"], entry["usage"] = status, ms, len(data), usage
            self._append({"n": entry["n"], "completed": True, "status": status, "ms": ms, "bytes_out": len(data), "usage": usage})
        try:
            h.send_response(status)
            h.send_header("Content-Type", "application/json")
            h.send_header("Content-Length", str(len(data)))
            h.end_headers()
            h.wfile.write(data)
        except OSError:
            pass

    @staticmethod
    def _reply(h, status: int, obj: dict) -> None:
        data = json.dumps(obj).encode()
        h.send_response(status)
        h.send_header("Content-Type", "application/json")
        h.send_header("Content-Length", str(len(data)))
        h.end_headers()
        h.wfile.write(data)

    def summary(self) -> dict:
        kinds = {k: sum(1 for e in self.entries if e["kind"] == k and not e.get("refused")) for k in KINDS}
        incomplete = sum(1 for e in self.entries if not e.get("refused") and "status" not in e)
        return {"ceiling": self.ceiling, "wire_attempts": self.wire_attempts, "incomplete_or_uncertain": incomplete, "by_kind": kinds, "refused_after_ceiling": sum(1 for e in self.entries if e.get("refused")), "ceiling_reached": self.ceiling_reached}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--upstream", required=True)
    ap.add_argument("--ceiling", type=int, default=150)
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--port", type=int, default=0)
    a = ap.parse_args(argv)
    p = LedgerProxy(a.upstream, a.ceiling, Path(a.ledger))
    print("ledger proxy listening at", p.start(a.port), "ceiling", a.ceiling, flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        p.stop()
        print(json.dumps(p.summary()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
