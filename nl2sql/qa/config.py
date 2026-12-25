"""Portable configuration of the native QA layer: every setting comes from an environment variable with a documented default (no absolute paths).

Variable            Default                     Meaning
QA_ARM              D6                          arm name (QA_ARM_REGISTRY=m20 adds the M20 arms)
QA_ARM_REGISTRY     (empty)                     'm20' selects nl2sql.m20.registry
QA_DB_URL           (empty = embedded demo DB)  DSN of a READ-ONLY role; authorized tables = relations it can SELECT
QA_PRINCIPAL        demo_user                   principal bound into every approval
QA_APPROVAL_TTL     600                         approval lifetime, seconds
QA_ROW_CAP          1000                        rows published at most (+1 fetched to flag truncation)
QA_STATEMENT_TIMEOUT_MS 15000                   statement timeout of the approved run
QA_EXPORT_ROW_LIMIT 500000                      most rows a COMPLETE dataset export may hold (a dataset run; see Engine.execute(limit=)); more is reported as incomplete, never cut silently
QA_EXPORT_MAX_CELLS 10000000                    most cells (rows x columns) a complete export may hold in memory; more is reported as incomplete
QA_EXPORT_BATCH_ROWS 10000                      rows fetched from the database at a time while exporting (bounds the working memory of the read)
QA_EXPORT_TIMEOUT_MS 600000                     time allowed for the whole export read (the statement timeout applies to each fetch, this to the whole)
QA_PROBE_BUDGET     40                          proposal-phase read-only queries allowed per run (verifier evidence, intent probes, arm dry runs)
QA_PROBE_TIMEOUT_MS 5000                        statement timeout of one proposal-phase query
QA_MAX_CONCURRENT_RUNS 4                        bounded concurrency: simultaneous proposal/execution slots (excess requests queue)
QA_QUEUE_TIMEOUT_S  30                          how long a request waits for a slot before a clear 'busy' failure
QA_AUDIT_DIR        <tempdir>/qa_audit          JSONL audit files, one per session
QA_LOG_LEVEL        WARNING                     python logging level of the 'nl2sql.qa' logger
QA_LOCK_TIMEOUT_MS  5000                        V1.1: how long any read-only connection waits for a lock (PostgreSQL lock_timeout); 0 = no limit (V1 behaviour)
QA_PREFLIGHT_TIMEOUT_MS 15000                   V1.1: statement timeout of the catalog/authorization preflight read of every step; 0 = no limit
QA_CONNECT_TIMEOUT_S 10                         V1.1: connection timeout of the read-only connections; 0 = driver default
NL2SQL_LLM_URL / NL2SQL_LLM_MODEL / NL2SQL_LLM_TIMEOUT   OpenAI-compatible endpoint (see engine.LLMChat)
NL2SQL_LLM_RETRIES  2                           retries of a model request after a transient failure (connection error, 429, 5xx; never after a timeout); 0 = one attempt
"""
from __future__ import annotations

import logging
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path


def _i(env, key, default):
    try:
        return int(env.get(key, default))
    except (TypeError, ValueError):
        return int(default)


def _f(env, key, default):
    try:
        return float(env.get(key, default))
    except (TypeError, ValueError):
        return float(default)


def _deadline(key: str, default: int) -> int:
    """V1.1: a deadline setting read at call time (so a change of the environment takes effect without a restart); invalid or negative -> the default."""
    try:
        v = int(os.environ.get(key, default))
    except (TypeError, ValueError):
        return default
    return v if v >= 0 else default


def lock_timeout_ms() -> int:
    return _deadline("QA_LOCK_TIMEOUT_MS", 5000)


def preflight_timeout_ms() -> int:
    return _deadline("QA_PREFLIGHT_TIMEOUT_MS", 15000)


def connect_timeout_s() -> int:
    return _deadline("QA_CONNECT_TIMEOUT_S", 10)


def reader_options(statement_ms: int | None = None) -> str:
    """The session options of a read-only connection: read-only, plus the V1.1 lock deadline and, when given, a statement timeout (0 / None = none)."""
    o = "-c default_transaction_read_only=on"
    if lock_timeout_ms():
        o += f" -c lock_timeout={lock_timeout_ms()}"
    if statement_ms:
        o += f" -c statement_timeout={int(statement_ms)}"
    return o


def reader_kwargs(statement_ms: int | None = None, **extra) -> dict:
    """Keyword arguments of psycopg.connect for a read-only connection: `options` and the connection timeout."""
    kw = {"options": reader_options(statement_ms), **extra}
    if connect_timeout_s():
        kw["connect_timeout"] = connect_timeout_s()
    return kw


@dataclass(frozen=True)
class QAConfig:
    arm: str = "D6"
    arm_registry: str = ""
    db_url: str = ""
    principal: str = "demo_user"
    approval_ttl: float = 600.0
    row_cap: int = 1000
    export_row_limit: int = 500000
    export_max_cells: int = 10000000
    export_batch_rows: int = 10000
    export_timeout_ms: int = 600000
    statement_timeout_ms: int = 15000
    probe_budget: int = 40
    probe_timeout_ms: int = 5000
    max_concurrent_runs: int = 4
    queue_timeout_s: float = 30.0
    audit_dir: str = ""
    log_level: str = "WARNING"

    @classmethod
    def from_env(cls, env=None) -> "QAConfig":
        e = os.environ if env is None else env
        return cls(arm=e.get("QA_ARM", "D6"), arm_registry=e.get("QA_ARM_REGISTRY", ""), db_url=e.get("QA_DB_URL", ""),
                   principal=e.get("QA_PRINCIPAL", "demo_user"), approval_ttl=_f(e, "QA_APPROVAL_TTL", 600),
                   row_cap=_i(e, "QA_ROW_CAP", 1000), export_row_limit=max(1, _i(e, "QA_EXPORT_ROW_LIMIT", 500000)),
                   export_max_cells=max(1, _i(e, "QA_EXPORT_MAX_CELLS", 10000000)), export_batch_rows=max(1, _i(e, "QA_EXPORT_BATCH_ROWS", 10000)),
                   export_timeout_ms=_i(e, "QA_EXPORT_TIMEOUT_MS", 600000), statement_timeout_ms=_i(e, "QA_STATEMENT_TIMEOUT_MS", 15000),
                   probe_budget=_i(e, "QA_PROBE_BUDGET", 40), probe_timeout_ms=_i(e, "QA_PROBE_TIMEOUT_MS", 5000),
                   max_concurrent_runs=max(1, _i(e, "QA_MAX_CONCURRENT_RUNS", 4)), queue_timeout_s=_f(e, "QA_QUEUE_TIMEOUT_S", 30),
                   audit_dir=e.get("QA_AUDIT_DIR", ""), log_level=e.get("QA_LOG_LEVEL", "WARNING").upper())

    @property
    def audit_path(self) -> Path:
        return Path(self.audit_dir) if self.audit_dir else Path(tempfile.gettempdir()) / "qa_audit"


def configure_logging(level: str = "WARNING") -> logging.Logger:
    """Idempotent: one stream handler on the 'nl2sql.qa' logger (never touches the root logger)."""
    log = logging.getLogger("nl2sql.qa")
    log.setLevel(getattr(logging, level.upper(), logging.WARNING))
    if not any(getattr(h, "_qa", False) for h in log.handlers):
        h = logging.StreamHandler()
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        h._qa = True  # type: ignore[attr-defined]
        log.addHandler(h)
    return log
