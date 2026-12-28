"""Measurement instrumentation, outside the repository under test: logs every network connection attempt and name lookup made by any Python process that inherits
PYTHONPATH (pytest, the servers the tests start, Streamlit). It records and passes the call through unchanged; it blocks nothing. One JSON line per event in
$NET_AUDIT_DIR/<pid>.jsonl. Purpose: evidence that no run contacted a model endpoint or any host outside the machine."""
import json, os, socket, sys, threading, time

_dir = os.environ.get("NET_AUDIT_DIR")
if _dir:
    os.makedirs(_dir, exist_ok=True)
    _lock = threading.Lock()

    def _log(kind, **kw):
        try:
            with _lock, open(os.path.join(_dir, f"{os.getpid()}.jsonl"), "a") as f:
                f.write(json.dumps({"t": round(time.time(), 3), "pid": os.getpid(), "argv0": os.path.basename(sys.argv[0]) if sys.argv else "", "kind": kind, **kw}) + "\n")
        except Exception:
            pass

    _connect, _connect_ex, _gai = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo

    def _addr(self, address):
        try:
            if self.family == socket.AF_UNIX:
                return {"family": "unix", "address": str(address)[:200]}
            return {"family": "inet6" if self.family == socket.AF_INET6 else "inet", "host": str(address[0]), "port": address[1]}
        except Exception:
            return {"family": "?", "address": repr(address)[:100]}

    def connect(self, address):
        _log("connect", **_addr(self, address))
        return _connect(self, address)

    def connect_ex(self, address):
        _log("connect", **_addr(self, address))
        return _connect_ex(self, address)

    def getaddrinfo(host, port, *a, **k):
        _log("lookup", host=str(host), port=port if isinstance(port, (int, str)) else None)
        return _gai(host, port, *a, **k)

    socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo = connect, connect_ex, getaddrinfo
