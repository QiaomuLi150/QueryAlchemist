"""Engine wiring: catalog introspection (read-only role) -> samples -> pluggable arm -> propose / validate / execute."""
from __future__ import annotations

import json
import logging
import os
import random
import re
import threading
import time
from contextlib import contextmanager

import psycopg
from psycopg import sql as pgsql

from ..diag import arms as A
from ..consultant import budget as BG
from ..diag.arms6 import ARMS
from . import authorization as AUTH
from .sqlguard import check_functions


def _default_registry() -> dict:
    """Arms selectable through QA_ARM. QA_ARM_REGISTRY=m20 adds the M20 arms (nl2sql.m20.registry: A0..A4R, M20 integrated candidate, B4 context arms); default is the M19 registry."""
    if os.environ.get("QA_ARM_REGISTRY", "").lower() == "recovery":    # recovered architecture: the M21 arms plus the retrieval-first arm R1 (nl2sql.retrieval)
        from ..retrieval.registry import ARMS as RECOVERY_ARMS
        return RECOVERY_ARMS
    if os.environ.get("QA_ARM_REGISTRY", "").lower() == "m21":      # M21 arms: A9QA (governed + intent-aware evidence repair), A1B4 (+ conventional self-correction), and every M20 arm
        from ..m21.registry import ARMS as M21_ARMS
        return M21_ARMS
    if os.environ.get("QA_ARM_REGISTRY", "").lower() == "m20":
        from ..m20.registry import ARMS as M20_ARMS
        return M20_ARMS
    return ARMS
from .config import QAConfig, preflight_timeout_ms, reader_kwargs
from .session import Busy, ExecResult, ExecutionFailed, Proposal, ProviderError, sha

log = logging.getLogger("nl2sql.qa.engine")

PREVIEW_LIMIT = 50
_SYSTEM_SCHEMAS = ("pg_catalog", "information_schema", "pg_toast")


# ------------------------------------------------------------------ introspection
def introspect(dsn: str) -> list[dict]:
    """Authorized tables = relations the connecting (read-only) role can SELECT. {table_id, columns, foreign_keys, primary_key}."""
    with psycopg.connect(dsn, **reader_kwargs(preflight_timeout_ms())) as con:          # V1.1 / B: bounded (lock, statement, connect): a stalled catalog fails the step closed
        cols = con.execute(
            "SELECT c.oid, n.nspname, c.relname, a.attnum, a.attname, format_type(a.atttypid, a.atttypmod), c.relkind "
            "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped "
            "WHERE c.relkind IN ('r','p','v') AND n.nspname <> ALL(%s) AND n.nspname NOT LIKE 'pg\\_%%' AND has_table_privilege(c.oid,'SELECT') "
            "ORDER BY n.nspname, c.relname, a.attnum", (list(_SYSTEM_SCHEMAS),)).fetchall()
        tabs: dict[int, dict] = {}
        names: dict[tuple, str] = {}
        unreadable = _unreadable_views(dsn, {(ns, rel) for _, ns, rel, _, _, _, kind in cols if kind == "v"})
        for oid, ns, rel, num, col, typ, _ in cols:
            if (ns, rel) in unreadable:
                continue
            t = tabs.setdefault(oid, {"table_id": f"{ns}.{rel}", "schema_name": ns, "columns": [], "foreign_keys": [], "primary_key": []})
            t["columns"].append({"name": col, "data_type": re.sub(r"\(.*\)", "", typ)})
            names[(oid, num)] = col
        if not tabs:
            return []
        id_of = {oid: t["table_id"] for oid, t in tabs.items()}
        for conrelid, confrelid, ctype, cname, conkey, confkey in con.execute(
                "SELECT conrelid, confrelid, contype, conname, conkey, confkey FROM pg_constraint WHERE contype IN ('p','f') AND conrelid = ANY(%s) ORDER BY conname",
                (list(tabs),)).fetchall():
            t = tabs[conrelid]
            if ctype == "p":
                t["primary_key"] = [names[(conrelid, k)] for k in conkey]
            elif confrelid in id_of:                              # FKs into unauthorized tables are not visible
                t["foreign_keys"].append({"columns": [names[(conrelid, k)] for k in conkey], "references_table": id_of[confrelid],
                                          "references_columns": [names[(confrelid, k)] for k in confkey], "constraint_name": cname})
    return sorted(tabs.values(), key=lambda t: t["table_id"])


def _unreadable_views(dsn: str, views: set[tuple]) -> set[tuple]:
    """Views the role may select from by grant but cannot actually read, because it lacks access to something underneath
    (security_invoker views). They are left out of the catalog, which also changes the schema fingerprint and voids approvals."""
    out = set()
    if views:
        with psycopg.connect(dsn, **reader_kwargs(preflight_timeout_ms(), autocommit=True)) as con:
            for ns, rel in sorted(views):
                try:
                    con.execute(pgsql.SQL("EXPLAIN SELECT * FROM {}.{}").format(pgsql.Identifier(ns), pgsql.Identifier(rel)))     # plans, reads nothing
                except psycopg.errors.InsufficientPrivilege:
                    out.add((ns, rel))
    return out


def fingerprint(tables: list[dict]) -> str:
    return sha(json.dumps(sorted(tables, key=lambda t: t["table_id"]), sort_keys=True))


def sample_values(dsn: str, tables: list[dict], max_distinct: int = 12) -> dict:
    """{table: {column: [distinct stored values]}} for low-cardinality text columns (bounded read through the read-only role)."""
    out: dict = {}
    with psycopg.connect(dsn, **reader_kwargs(5000)) as con:
        for t in tables:
            ns = t.get("schema_name") or t["table_id"].partition(".")[0]
            rel = t["table_id"][len(ns) + 1:]
            for c in t["columns"]:
                if not c["data_type"].startswith(("text", "char", "varchar", "character")) or c["name"] in t["primary_key"]:
                    continue
                # Every name comes from the catalog, never from a user, but a catalog name may contain a quote, a dot, a space or capitals: each part is quoted as an identifier.
                col = pgsql.Identifier(c["name"])
                q = pgsql.SQL("SELECT v FROM (SELECT DISTINCT {col} AS v FROM {rel} WHERE {col} IS NOT NULL LIMIT %s) s ORDER BY v").format(
                    col=col, rel=pgsql.SQL("{}.{}").format(pgsql.Identifier(ns), pgsql.Identifier(rel)))
                vals = [str(r[0]) for r in con.execute(q, (max_distinct + 1,)).fetchall()]
                if 0 < len(vals) <= max_distinct:
                    out.setdefault(t["table_id"], {})[c["name"]] = vals
    return out


# ------------------------------------------------------------------ LLM chat adapter
class LLMChat:
    """chat(messages, json_schema) -> str over an OpenAI-compatible endpoint with strict json_schema output (same request shape as scripts/m18/diag_live.py)."""

    RETRY_STATUS = frozenset({429, 500, 502, 503, 504})     # transient server answers worth one more try
    BACKOFF_S, BACKOFF_CAP_S, RETRY_AFTER_CAP_S = 1.0, 8.0, 30.0

    def __init__(self, url: str | None = None, model: str | None = None, timeout: float | None = None, max_tokens: int = 1500, api_key: str | None = None,
                 retries: int | None = None):
        self.url = url or os.environ.get("NL2SQL_LLM_URL", "http://localhost:8006/v1")
        self.model = model or os.environ.get("NL2SQL_LLM_MODEL", "Qwen/Qwen3.8-27B-INT4")
        self.timeout = timeout or float(os.environ.get("NL2SQL_LLM_TIMEOUT", "90"))
        self.max_tokens = max_tokens
        self.api_key = api_key or os.environ.get("NL2SQL_LLM_API_KEY") or "EMPTY"     # unset or empty: the constant the client has always sent (a local server ignores it)
        # Transient failures (connection refused or reset, 429, 5xx) are retried with jittered exponential backoff; a timeout is not, because it has already
        # waited the whole timeout and a retry would double the wait and the load. NL2SQL_LLM_RETRIES=0 restores the single-attempt behaviour.
        self.retries = max(0, int(os.environ.get("NL2SQL_LLM_RETRIES", "2")) if retries is None else retries)
        self.attempts = 0                                       # attempts of the last request (1 when it succeeded first time)
        self.last_usage: dict | None = None
        self._client = None
        self._sleep = time.sleep

    def __repr__(self) -> str:
        return f"LLMChat(url={self.url!r}, model={self.model!r})"                         # never the credential

    def _redact(self, text: str) -> str:
        k = self.api_key
        return text.replace(k, "[redacted]") if k != "EMPTY" and len(k) >= 4 else text

    def _transient(self, e) -> bool:
        import openai
        if isinstance(e, openai.APITimeoutError):
            return False
        if isinstance(e, openai.APIConnectionError):
            return True
        return isinstance(e, openai.APIStatusError) and e.status_code in self.RETRY_STATUS

    def _backoff(self, attempt: int, e) -> float:
        after = getattr(getattr(e, "response", None), "headers", {}) or {}
        try:
            if after.get("retry-after") is not None:
                return min(float(after["retry-after"]), self.RETRY_AFTER_CAP_S)
        except (TypeError, ValueError):
            pass
        return random.uniform(0, min(self.BACKOFF_CAP_S, self.BACKOFF_S * 2 ** attempt))

    def __call__(self, messages, schema=None, deadline: float | None = None) -> str:
        """`deadline` (absolute time.monotonic() value): no attempt starts, and no attempt waits, past it (the turn's processing deadline)."""
        import openai
        self.last_usage = None                                  # never report a previous request's tokens for a failed one
        BG.check(messages, schema, self)                        # V1.1: the sender itself refuses a request that cannot fit the window with its reserved reply (every consultation path, and the native QA app, end here)
        if self._client is None:
            self._client = openai.OpenAI(base_url=self.url, api_key=self.api_key, timeout=self.timeout, max_retries=0)
        kw = {}
        if schema is not None:
            kw["response_format"] = {"type": "json_schema", "json_schema": {"name": "out", "schema": schema, "strict": True}}
        self.attempts = 0
        while True:
            self.attempts += 1
            left = None if deadline is None else deadline - time.monotonic()
            if left is not None and left <= 0.5:
                raise ProviderError("the processing deadline left no time for another attempt" + (f" (after {self.attempts - 1} attempts)" if self.attempts > 1 else ""))
            try:
                if left is not None:
                    kw["timeout"] = max(1.0, min(self.timeout, left))                       # the per-attempt wait never outlives the turn
                r = self._client.chat.completions.create(model=self.model, messages=messages, temperature=0, max_tokens=self.max_tokens,
                                                         extra_body={"chat_template_kwargs": {"enable_thinking": False}}, **kw)
                break
            except (openai.APITimeoutError, openai.APIConnectionError, openai.APIStatusError) as e:
                if self.attempts > self.retries or not self._transient(e):
                    raise ProviderError(f"{type(e).__name__}: {self._redact(str(e))[:200]}" + (f" (after {self.attempts} attempts)" if self.attempts > 1 else "")) from None
                wait = self._backoff(self.attempts - 1, e)
                if deadline is not None:
                    wait = min(wait, max(0.0, deadline - time.monotonic() - 1.0))
                log.warning("model request failed (%s), retry %d of %d in %.1f s", type(e).__name__, self.attempts, self.retries, wait)
                self._sleep(wait)
        u = getattr(r, "usage", None)
        self.last_usage = {"prompt_tokens": getattr(u, "prompt_tokens", 0) or 0, "completion_tokens": getattr(u, "completion_tokens", 0) or 0}
        return r.choices[0].message.content or ""


# ------------------------------------------------------------------ probe policy
class ProbeRefused(Exception):
    """A verification query was refused by the probe policy (unauthorized relation, budget, closed phase, privilege, no approval)."""


class ProbeExecutor:
    """Data access for verification AFTER approval: usable only while the engine holds a grant (see authorization.py).

    Policy: admitted by the gateway as a VERIFICATION operation (rewritten into the approval's analytical scope, refused without one), budget,
    read-only transaction, LIMIT 50, statement timeout.
    Rows go back to the caller for its own verification and are never recorded (only count and ms) nor published.
    `record(dict)` receives one entry per attempt: {ok, refused, reason, ms, rows, sql}.
    """

    def __init__(self, engine: "Engine", record=None, budget: int | None = None, timeout_ms: int | None = None, family: str = AUTH.REVIEW):
        self.engine, self.record, self.family = engine, record, family          # the verification-read family every probe of this executor belongs to
        self.budget = engine.probe_budget if budget is None else budget
        self.timeout_ms = engine.probe_timeout_ms if timeout_ms is None else timeout_ms
        self.count = 0
        self.closed = False
        self._lock = threading.Lock()

    def close(self):
        self.closed = True

    def _rec(self, sql, ok, ms=0, rows=0, reason=""):
        log.debug("probe ok=%s ms=%s rows=%s reason=%s", ok, ms, rows, reason)
        if self.record:
            try:
                self.record({"ok": ok, "refused": bool(reason) and not ok and reason.startswith("refused"), "reason": reason, "ms": ms, "rows": rows, "sql": sql})
            except Exception:  # noqa: BLE001  - instrumentation must never break a run
                log.exception("probe record failed")

    def __call__(self, sql: str):
        if self.closed:
            self._rec(sql, False, reason="refused: verification phase is over")
            raise ProbeRefused("this probe executor is closed")
        try:
            self.engine._authorized(sql, AUTH.VERIFICATION, dry=True, family=self.family)   # the gateway's decision, before the budget is spent; it decides again when the read is sent
        except AUTH.OutOfScope as e:
            self._rec(sql, False, reason=f"refused: outside the approved analytical scope ({str(e)[:120]})")
            raise ProbeRefused(f"outside the approved analytical scope: {e}") from e
        except (AUTH.NotAuthorized, RefusedSQL) as e:
            self._rec(sql, False, reason=f"refused: {str(e)[:160]}")
            raise ProbeRefused(str(e)) from e
        with self._lock:
            if self.count >= self.budget:
                self._rec(sql, False, reason="refused: probe budget exhausted")
                raise ProbeRefused(f"probe budget of {self.budget} per run exhausted")
            self.count += 1
        t0 = time.perf_counter()
        try:
            cols, rows = self.engine._select(sql, PREVIEW_LIMIT, self.timeout_ms, AUTH.VERIFICATION, self.family)
        except psycopg.errors.InsufficientPrivilege as e:         # revoked after the catalog was read: refused by the database itself
            self._rec(sql, False, int((time.perf_counter() - t0) * 1000), reason="refused: permission denied (privilege revoked)")
            raise ProbeRefused("permission denied") from e
        except Exception as e:  # noqa: BLE001
            self._rec(sql, False, int((time.perf_counter() - t0) * 1000), reason=f"error: {type(e).__name__}")
            raise
        self._rec(sql, True, int((time.perf_counter() - t0) * 1000), rows=len(rows))
        return cols, rows


class StaticCheck:
    """What a generator gets instead of database access before approval: the statement is checked and planned, never run."""

    def __init__(self, engine: "Engine", record=None):
        self.engine, self.record, self.closed = engine, record, False

    def close(self):
        self.closed = True

    def __call__(self, sql: str):
        if self.closed:
            raise ProbeRefused("the proposal phase is over")
        t0 = time.perf_counter()
        why = self.engine.validate_sql(sql)
        if self.record:
            self.record({"ok": why is None, "refused": False, "reason": why or "planned, not executed", "ms": int((time.perf_counter() - t0) * 1000), "rows": 0, "sql": sql})
        if why:
            raise ValueError(why)
        return AUTH.unexecuted(sql)


# ------------------------------------------------------------------ engine
class RefusedSQL(Exception):
    """SQL refused before it reached the database (function allowlist)."""


class Engine:
    def __init__(self, reader_dsn: str, chat, arm_name: str | None = None, *, row_cap: int | None = None,
                 timeout_ms: int | None = None, registry: dict | None = None, config: QAConfig | None = None):
        cfg = config or QAConfig.from_env()
        self.config = cfg
        self.dsn, self.chat = reader_dsn, chat
        self.arm_name = arm_name or cfg.arm
        self.registry = registry or _default_registry()
        if self.arm_name not in self.registry:
            raise KeyError(f"unknown arm {self.arm_name!r}; available: {sorted(self.registry)}")
        self.row_cap = row_cap or cfg.row_cap
        self.export_row_limit = max(cfg.export_row_limit, self.row_cap)          # a complete export is never smaller than an interactive result
        self.export_max_cells, self.export_batch_rows, self.export_timeout_ms = cfg.export_max_cells, cfg.export_batch_rows, cfg.export_timeout_ms
        self.timeout_ms = timeout_ms or cfg.statement_timeout_ms
        self.probe_budget, self.probe_timeout_ms = cfg.probe_budget, cfg.probe_timeout_ms
        self.max_concurrent, self.queue_timeout_s = cfg.max_concurrent_runs, cfg.queue_timeout_s
        self._slots = threading.BoundedSemaphore(self.max_concurrent)
        self._tl = threading.local()
        self._active = 0
        self._peak = 0
        self._wlock = threading.Lock()
        self.refresh()

    def refresh(self):
        """Re-read the authorized catalog and its stored-value samples. M25 (P2): all or nothing. Everything is read first and assigned together; when any read fails
        (a timeout while sampling, after the catalog was read), the engine holds NO catalog (nothing authorized, no samples, no fingerprint) until a refresh
        succeeds, so a half-refreshed engine can never serve the previous catalog's samples under the new one's fingerprint."""
        try:
            tables = introspect(self.dsn)
            samples = sample_values(self.dsn, tables)
        except BaseException:
            self.tables, self.samples, self.allowed, self._fp = [], {}, set(), None
            raise
        self.tables, self.samples, self.allowed, self._fp = tables, samples, {t["table_id"] for t in tables}, fingerprint(tables)

    @contextmanager
    def slot(self, what: str = "run"):
        """Bounded concurrency: at most max_concurrent proposal/execution phases at once; others wait up to queue_timeout_s, then Busy."""
        t_wait = time.perf_counter()
        got = self._slots.acquire(timeout=self.queue_timeout_s)
        self._tl.wait_ms = getattr(self._tl, "wait_ms", 0.0) + (time.perf_counter() - t_wait) * 1000
        if not got:
            log.warning("busy: no slot for %s within %.1f s (limit %d)", what, self.queue_timeout_s, self.max_concurrent)
            raise Busy(f"the system is busy ({self.max_concurrent} runs in progress); no slot became free within {self.queue_timeout_s:g} s - please retry")
        with self._wlock:
            self._active += 1
            self._peak = max(self._peak, self._active)
        try:
            yield
        finally:
            with self._wlock:
                self._active -= 1
            self._slots.release()

    def last_wait_ms(self) -> float:
        """Queue wait accumulated by the calling thread since the last call (read-and-reset); lets the session separate waiting from working."""
        w = getattr(self._tl, "wait_ms", 0.0)
        self._tl.wait_ms = 0.0
        return w

    @property
    def peak_concurrency(self) -> int:
        return self._peak

    @property
    def authorized_tables(self) -> list[str]:
        return sorted(self.allowed)

    def clear_catalog(self):
        """V1.1: forget the catalogue read so far (tables, samples, allowed set, fingerprint): used when the authorization context can no longer be read, so nothing built from an earlier read can be served."""
        self.tables, self.samples, self.allowed, self._fp = [], {}, set(), None

    def schema_fingerprint(self) -> str:
        """Fresh from the live catalog: DDL or privilege changes after the proposal invalidate its approval."""
        return fingerprint(introspect(self.dsn))

    # ---- read-only database access
    def _connect(self, timeout_ms: int):
        pinned = getattr(self._tl, "snapshot", None)
        if pinned is not None:
            return self._in_snapshot(pinned, timeout_ms)
        return psycopg.connect(self.dsn, **reader_kwargs(int(timeout_ms)))

    @contextmanager
    def _in_snapshot(self, con, timeout_ms: int):
        """One statement inside the pinned snapshot: its own savepoint (an error or a timeout rolls back to it, and the snapshot stays usable) and its own timeout."""
        with con.transaction():
            con.execute(f"SET LOCAL statement_timeout = {int(timeout_ms)}")
            yield con

    @contextmanager
    def snapshot(self):
        """Every statement this thread sends inside the block reads ONE consistent state of the source: a single read-only REPEATABLE READ transaction, opened at
        the first statement and rolled back at the end of the block. Used for one approval at a time (the approved statement and the checks of its result); never held
        across user interactions. Authorization is unchanged: every statement still passes the gateway. Nested use joins the outer snapshot."""
        if getattr(self._tl, "snapshot", None) is not None:
            yield
            return
        con = psycopg.connect(self.dsn, **reader_kwargs())
        con.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        con.read_only = True
        con.execute("SELECT 1")                         # opens the outer transaction (and its snapshot) now: each statement below is then a savepoint inside it
        self._tl.snapshot = con
        try:
            yield
        finally:
            self._tl.snapshot = None
            try:
                con.rollback()
            finally:
                con.close()

    # ---- authorization
    def grant(self):
        return getattr(self._tl, "grant", None)

    @contextmanager
    def granted(self, grant: "AUTH.Grant"):
        """Allow this thread to read the granted relations, for the duration of the block. Refused if access or schema changed since approval."""
        if self.schema_fingerprint() != grant.schema_fp:
            raise AUTH.NotAuthorized("the data access or schema changed since the approval")
        previous, self._tl.grant = self.grant(), grant
        try:
            yield
        finally:
            self._tl.grant = previous

    def _authorized(self, sql: str, operation: str, dry: bool = False, family: str | None = None) -> str:
        """THE gate for everything that reads source data: the statement as it will be sent, or an exception and nothing sent.
        APPROVED: only the approved statement itself, character for character. VERIFICATION: only a read of a family the grant permits, under a grant that carries
        an analytical scope, rewritten into it (RELATIONS: the M21 library's relation-level contract). Then the static checks against the granted relations.
        Every decision is audited."""
        sql = AUTH.executable(sql)
        grant = self.grant()
        sent, why = sql, ""
        try:
            if grant is None:
                raise AUTH.NotAuthorized("no approval covers this query")
            if operation == AUTH.APPROVED:
                if AUTH.statement_id(sql) != grant.statement:
                    raise AUTH.NotAuthorized("this is not the statement that was approved")
            elif operation == AUTH.VERIFICATION:
                if grant.scope is AUTH.EXACT:
                    raise AUTH.NotAuthorized("this approval admits its own statement only; no other read was authorized")
                if family not in AUTH.FAMILIES or family not in grant.families:
                    raise AUTH.NotAuthorized(f"verification read family {family!r} is not one this approval permits ({', '.join(sorted(grant.families)) or 'none'})")
                if grant.scope != AUTH.RELATIONS:
                    try:
                        sent = grant.scope(sql)
                    except AUTH.OutOfScope:
                        raise
                    except Exception as e:  # noqa: BLE001  - fail closed
                        raise AUTH.OutOfScope(f"the scope could not be applied: {str(e)[:120]}") from e
            else:
                raise AUTH.NotAuthorized(f"unknown operation {operation!r}")
            bad = check_functions(sent) or A.check_sql(sent, set(self.allowed) & grant.relations)
            if bad:
                raise RefusedSQL(bad)
        except (AUTH.NotAuthorized, RefusedSQL) as e:
            why = str(e)
            raise
        finally:
            if not dry and grant is not None and grant.audit is not None:
                try:
                    grant.audit({"operation": operation, "family": family if operation == AUTH.VERIFICATION else None,
                                 "disposition": "denied" if why else "admitted", "reason": why[:200],
                                 "statement_sha256": AUTH.statement_id(sent), "sql": sent[:600]})
                except Exception:  # noqa: BLE001  - instrumentation must never break a run
                    log.exception("gateway audit failed")
        return sent

    def _select(self, sql: str, limit: int, timeout_ms: int, operation: str = AUTH.APPROVED, family: str | None = None):
        """A bounded read for probes and previews: the first `limit` rows."""
        sql = self._authorized(sql, operation, family=family)
        with self._connect(timeout_ms) as con:
            cur = con.execute(f"SELECT * FROM ({sql}) AS q LIMIT {int(limit)}")
            return [d.name for d in cur.description], [list(r) for r in cur.fetchall()]

    def _stream(self, sql: str, limit: int, timeout_ms: int, operation: str = AUTH.APPROVED, family: str | None = None):
        """The approved statement, read in batches through a server-side cursor up to `limit` rows: (columns, rows, why it stopped early or "").
        Memory is bounded by the row and cell limits, never by the size of the result; the whole read has one deadline. A read that fails part way
        raises: what was fetched so far is dropped and nothing is returned as if it were the dataset."""
        sql = self._authorized(sql, operation, family=family)
        deadline = time.monotonic() + timeout_ms / 1000
        rows: list = []
        why = ""
        with self._connect(timeout_ms) as con, con.cursor(name="m22_export") as cur:
            cur.execute(f"SELECT * FROM ({sql}) AS q LIMIT {int(limit) + 1}")
            cols = [d.name for d in cur.description]
            room = max(1, self.export_max_cells // max(1, len(cols)))
            while True:
                batch = cur.fetchmany(self.export_batch_rows)
                if not batch:
                    break
                rows.extend(list(r) for r in batch)
                if time.monotonic() > deadline:
                    raise ExecutionFailed("timeout", f"the export was still running after {timeout_ms // 1000} s; nothing was delivered")
                if len(rows) > min(limit, room):
                    why = "row limit" if limit <= room else "size limit"
                    break
        keep = min(limit, room)
        return cols, rows[:keep], why if len(rows) > keep else ""

    def validate_sql(self, sql: str) -> str | None:
        """Static checks, then PostgreSQL plans the statement (names, types and privileges are verified). Nothing is executed."""
        bad = A.check_sql(sql, self.allowed) or check_functions(sql)
        if bad:
            return bad
        try:
            with self._connect(5000) as con:
                con.execute(f"EXPLAIN SELECT * FROM ({sql.strip().rstrip(';')}) AS q")
        except Exception as e:  # noqa: BLE001
            return f"execution error: {str(e)[:200]}"
        return None

    def execute(self, sql: str, *, limit: int | None = None, operation: str = AUTH.APPROVED, family: str | None = None) -> ExecResult:
        """The approved statement (or, with operation=VERIFICATION and its `family`, a check admitted into the approval's scope). By default an interactive result (the first `row_cap` rows, flagged when there were more); a dataset passes `limit`
        (the export bound) and gets the whole result up to it, streamed in batches. `truncated` is True whenever the result is not the whole answer."""
        bad = A.check_sql(sql, self.allowed) or check_functions(sql)
        if bad:
            raise ExecutionFailed("rejected", bad)
        t0 = time.time()
        cap = int(limit or self.row_cap)
        export = cap > self.row_cap
        timeout = self.export_timeout_ms if export else self.timeout_ms
        try:
            with self.slot("execute"):
                if export:
                    cols, rows, why = self._stream(sql, cap, timeout, operation, family)
                else:
                    cols, rows = self._select(sql, cap + 1, timeout, operation, family)
                    why = "row limit" if len(rows) > cap else ""
        except psycopg.errors.QueryCanceled as e:
            raise ExecutionFailed("timeout", f"statement timeout after {timeout} ms") from e
        except MemoryError as e:
            raise ExecutionFailed("resource", "the result is too large for the memory available; nothing was delivered") from e
        except psycopg.Error as e:
            raise ExecutionFailed("execution", str(e).strip().splitlines()[0][:300]) from e
        return ExecResult(cols, rows[:cap], bool(why), int((time.time() - t0) * 1000), cap, why)

    # ---- generation (never executes the approved statement for publication)
    def propose(self, question: str, chat=None, force: bool = False, probe_cb=None) -> Proposal:
        """Generate a proposal without reading source data. `probe_cb(dict)` receives every static check the generator asked for."""
        with self.slot("propose"):
            probes = StaticCheck(self, probe_cb)
            try:
                return self._propose(question, chat, force, probes)
            finally:
                probes.close()                                   # a late/stray call after the proposal phase is refused

    def review(self, question: str, sql: str, chat, probe_cb=None) -> tuple[str, list[str]] | None:
        """Evidence-driven verification of an approved query (needs a grant). Returns (revised SQL, defects) or None."""
        probes = ProbeExecutor(self, probe_cb)
        try:
            tables = [t for t in self.tables if t["table_id"] in self.grant().relations]
            return AUTH.review_approved(self.arm_name, question, sql, tables, self.samples, chat or self.chat, probes)
        finally:
            probes.close()

    def _propose(self, question: str, chat, force: bool, probes: "StaticCheck") -> Proposal:
        seen: dict = {"readings": []}
        base = chat or self.chat

        def spy(messages, schema=None):
            raw = base(messages, schema)
            try:
                d = json.loads(raw)
                if isinstance(d, dict) and d.get("disposition") == "ASK":
                    seen["readings"] = [{"label": r.get("label", ""), "sql": r.get("sql", "")} for r in d.get("readings") or []]
            except (ValueError, TypeError):
                pass
            return raw
        name = self.arm_name
        if force and name + "A" in self.registry:                 # clarification budget spent: the no-screen variant must answer
            name = name + "A"
        if name in AUTH.DEFERRED:
            res = AUTH.propose_deferred(name, question, self.tables, self.samples, spy, probes)
        else:
            res = self.registry[name](question, self.tables, self.samples, spy, probes)
        prop = Proposal(status="error", issues=list(res.issues), calls=res.calls, path=res.path, arm=res.arm or name)
        if res.status == "answer" and res.sql:
            prop.status, prop.sql = "answer", res.sql
        elif res.status == "ask":
            prop.status, prop.clarification, prop.readings = "ask", res.question, seen["readings"]
        elif res.status == "abstain" and res.path == "decline":
            prop.status = "decline"
            prop.reason = next((i[len("declined: "):] for i in res.issues if i.startswith("declined: ")), "")
        return prop
