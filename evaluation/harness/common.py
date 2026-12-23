"""Shared pieces of the offline program (E-P2, E-P3-A): frozen-identity guard, process-tree resource sampling, canonical digests.
Offline only: no provider, no GPU, no embeddings, no network. Never edits the frozen tree (children run with -B and PYTHONDONTWRITEBYTECODE)."""
from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]                      # NL2SQL_system
TREE = ROOT                                                   # release layout: the application is at the repository root
COMMIT = "fdd33505765ec67db6b374878a905a2c0ecc652a"
RUNTIME_TREE = "0a085e21"                                       # prefix of the nl2sql runtime tree hash recorded at the freeze


def git(*a):
    return subprocess.run(["git", "-C", str(TREE), *a], capture_output=True, text=True, check=True).stdout.strip()


def assert_frozen_git():
    """Working-tree form: refuse unless the git subject is exactly V1.2.1 and clean."""
    head, dirty = git("rev-parse", "HEAD"), git("status", "--short")
    rt = git("rev-parse", "HEAD:nl2sql")
    if head != COMMIT or dirty or not rt.startswith(RUNTIME_TREE):
        raise SystemExit(f"subject is not the frozen V1.2.1 (head={head}, dirty={bool(dirty)}, nl2sql tree={rt})")
    return {"commit": head, "tree": git("rev-parse", "HEAD^{tree}"), "nl2sql_tree": rt, "clean": True}


def child_env(threads_one: bool = False, extra: dict | None = None) -> dict:
    env = {**os.environ, "PYTHONPATH": str(TREE), "PYTHONDONTWRITEBYTECODE": "1"}
    if threads_one:
        env.update({k: "1" for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS")})
    env.update(extra or {})
    return env


# ------------------------------------------------------------------ PostgreSQL process tree
def pg_pid(pgdata) -> int:
    return int(Path(pgdata, "postmaster.pid").read_text().splitlines()[0])


def pg_tree(pid):
    import psutil
    p = psutil.Process(pid)
    return p, [p] + p.children(recursive=True)


def pg_cpu_seconds(pid: int) -> float:
    """CPU seconds consumed by the PostgreSQL process tree, INCLUDING exited backends and parallel workers: live processes' own time plus the postmaster's reaped-children time."""
    import psutil
    try:
        master, procs = pg_tree(pid)
        live = 0.0
        for p in procs:
            try:
                t = p.cpu_times()
                live += t.user + t.system
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        t = master.cpu_times()
        return live + t.children_user + t.children_system
    except psutil.Error:
        return float("nan")


def pg_pss_mb(pid: int) -> float:
    import psutil
    total = 0
    try:
        for p in pg_tree(pid)[1]:
            try:
                total += p.memory_full_info().pss
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    except psutil.Error:
        return float("nan")
    return total / 2 ** 20


class Sampler(threading.Thread):
    """Peak proportional memory of the PostgreSQL tree and peak resident memory of this process, sampled every `interval` seconds."""

    def __init__(self, pid: int | None, interval: float = 0.1):
        super().__init__(daemon=True)
        import psutil
        self.pid, self.interval, self.me = pid, interval, psutil.Process()
        self.peak_pg_pss_mb = 0.0
        self.peak_rss_mb = 0.0
        self.samples = 0
        self._halt = threading.Event()

    def run(self):
        while not self._halt.is_set():
            if self.pid:
                v = pg_pss_mb(self.pid)
                if v == v:
                    self.peak_pg_pss_mb = max(self.peak_pg_pss_mb, v)
            self.peak_rss_mb = max(self.peak_rss_mb, self.me.memory_info().rss / 2 ** 20)
            self.samples += 1
            self._halt.wait(self.interval)

    def finish(self):
        self._halt.set()
        self.join(2)


# ------------------------------------------------------------------ canonical digests (independent of the application's own code)
def _cell(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "NULL"
    try:
        import pandas as pd
        if v is pd.NA or v is pd.NaT:
            return "NULL"
    except Exception:  # noqa: BLE001
        pass
    if isinstance(v, bool):
        return str(int(v))
    if isinstance(v, (int, float)) or type(v).__name__ in ("Decimal", "int64", "float64", "int32", "Int64"):
        return f"{float(v):.6f}"
    return str(v)


def digest(columns, rows, key) -> dict:
    """Order-independent digest: columns sorted by name, rows sorted by the key columns, numbers at 6 decimals, NULL explicit."""
    cols = [c.lower() for c in columns]
    order = sorted(range(len(cols)), key=lambda i: cols[i])
    names = [cols[i] for i in order]
    kidx = [names.index(k) for k in key]
    body = sorted(tuple(_cell(r[i]) for i in order) for r in rows)
    body.sort(key=lambda t: tuple(t[i] for i in kidx))
    h = hashlib.sha256()
    h.update(("|".join(names) + "\n").encode())
    for t in body:
        h.update(("\x1f".join(t) + "\n").encode())
    return {"columns": names, "rows": len(body), "sha256": h.hexdigest()}


def dir_bytes(path) -> int:
    total = 0
    for dp, _, fs in os.walk(path):
        for f in fs:
            try:
                total += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    return total


def pick_cores(n: int, window_s: float = 3.0) -> list[int]:
    """The n least busy cores over a short window (own sampling of /proc/stat; no per-job inspection)."""
    def snap():
        out = {}
        for line in open("/proc/stat"):
            if line.startswith("cpu") and line[3].isdigit():
                f = line.split()
                vals = list(map(int, f[1:9]))
                out[int(f[0][3:])] = (vals[3] + vals[4], sum(vals))
        return out
    a = snap()
    time.sleep(window_s)
    b = snap()
    idle = {c: (b[c][0] - a[c][0]) / max(1, b[c][1] - a[c][1]) for c in a}
    return sorted(sorted(idle, key=lambda c: -idle[c])[:n])


def sha(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def jdump(obj, path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, indent=1, default=str))


def assert_frozen():
    """Release form: this repository has no git history. The identity is the SHA-256 of every runtime file listed in RELEASE_IDENTITY.json (the runtime was verified byte-identical to commit fdd33505765e when the release candidate was built)."""
    if (TREE / ".git").exists():
        return assert_frozen_git()
    ident = json.load(open(TREE / "RELEASE_IDENTITY.json"))
    bad = [p for p, h in ident["files"].items() if hashlib.sha256((TREE / p).read_bytes()).hexdigest() != h]
    if bad:
        raise SystemExit(f"runtime differs from the recorded release identity: {bad[:5]}")
    return {"commit": ident["source_commit"], "tree": ident["source_tree"], "nl2sql_tree": ident["source_nl2sql_tree"], "clean": True, "mode": "release snapshot"}
