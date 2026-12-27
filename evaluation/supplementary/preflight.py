"""Model, embedding, database and resource preflight. Read-only throughout: it lists what an endpoint serves (a GET), samples GPU state and checks the database's identity and read-only role. It sends
no prompt, no embedding request and no query that changes anything, and it never starts, stops or reconfigures a shared service."""
from __future__ import annotations

import os
import shutil

from .configs import validate_all
from .identity import runtime_identity, verify_runtime
from .retrieval import gpu_snapshot, list_models


def preflight(*, model_url: str | None = None, embed_url: str | None = None, dsn: str | None = None, work: str = ".") -> dict:
    out: dict = {"warnings": [], "problems": []}
    out["identity"] = runtime_identity()
    out["problems"] += verify_runtime()
    try:
        out["configs"] = validate_all()
    except Exception as e:  # noqa: BLE001
        out["problems"].append(f"configuration validation failed: {e}")
    if model_url:
        out["model_endpoint"] = {"url": model_url, **list_models(model_url)}
        if not out["model_endpoint"]["ok"]:
            out["problems"].append(f"model endpoint {model_url} did not answer a model listing")
    if embed_url:
        out["embedding_endpoint"] = {"url": embed_url, **list_models(embed_url)}
        if not out["embedding_endpoint"]["ok"]:
            out["warnings"].append(f"embedding endpoint {embed_url} did not answer a model listing")
    gpus = gpu_snapshot()
    out["gpu"] = gpus
    busy = [g["gpu"] for g in gpus if g["util_pct"] >= 90]
    if gpus and len(busy) == len(gpus):
        out["warnings"].append("every GPU is at 90 percent utilisation or more: the shared services may be saturated; do not assume capacity for embedding or inference")
    if dsn:
        out["database"] = _database(dsn)
        out["problems"] += out["database"].get("problems", [])
    du = shutil.disk_usage(work)
    out["resources"] = {"cpus": os.cpu_count(), "mem_available_mib": _mem_available_mib(), "disk_free_gib": round(du.free / 2**30, 1)}
    out["ok"] = not out["problems"]
    return out


def _mem_available_mib() -> int | None:
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except OSError:
        return None
    return None


def _database(dsn: str) -> dict:
    import psycopg
    from nl2sql.original_db import identity as ID
    out: dict = {"problems": []}
    try:
        with psycopg.connect(dsn, connect_timeout=5) as con:
            ro = con.execute("SHOW default_transaction_read_only").fetchone()[0]
            out["default_transaction_read_only"] = ro
            if ro != "on":
                out["problems"].append("the evaluation role is not read-only (default_transaction_read_only is not on)")
            out["statement_timeout"] = con.execute("SHOW statement_timeout").fetchone()[0]
        rep = ID.verify_database(dsn)
        out["identity_ok"] = bool(rep.ok)
        if not rep.ok:
            out["problems"].append("the database is not the verified original database: " + "; ".join(f"{n}: expected {e!r}, got {a!r}" for n, _, e, a in rep.failed())[:300])
    except Exception as e:  # noqa: BLE001
        out["problems"].append(f"database check failed: {type(e).__name__}: {str(e)[:160]}")
    return out
