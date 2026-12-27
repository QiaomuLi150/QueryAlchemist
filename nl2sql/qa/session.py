"""Governed QA lifecycle: question -> screen -> clarify -> propose SQL -> approval -> read-only execution -> publication.

The engine is injected (duck-typed, see nl2sql.qa.engine.Engine):
  engine.propose(question, chat, force=False) -> Proposal          (generate only; never publishes)
  engine.validate_sql(sql) -> str | None                           (check_sql + dry run; reason or None)
  engine.execute(sql) -> ExecResult                                (approved SQL only; read-only, row cap, timeout)
  engine.schema_fingerprint() -> str                               (fresh catalog fingerprint of the authorized schema)
  engine.chat, engine.arm_name, engine.authorized_tables
Approval binding: digest = sha256(json{sql, schema fingerprint, principal, session}). Any change to one of them
invalidates the approval; an approval is consumed by the first execution (second approve is a no-op replay).
"""
from __future__ import annotations

import contextlib
import hashlib
import inspect
import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..m21.profiling import StageTimer
from . import authorization as AUTH
from . import charts

log = logging.getLogger("nl2sql.qa.session")

# ---- states
CLARIFY, AWAITING, PUBLISHED, DECLINED, REJECTED, FAILED, INVALIDATED, EXPIRED = (
    "needs_clarification", "awaiting_approval", "published", "declined", "rejected", "failed", "approval_invalidated", "approval_expired")
REVISED = "revised_needs_new_approval"      # it ran as approved; verification found a defect; the corrected query is a new run


class ProviderError(Exception):
    """LLM provider failure or timeout (retryable)."""


class Busy(Exception):
    """No concurrency slot became free within the queue timeout (retryable)."""


class ApprovalError(Exception):
    def __init__(self, reason: str, message: str = ""):
        super().__init__(message or reason)
        self.reason = reason


class ExecutionFailed(Exception):
    def __init__(self, kind: str, message: str):          # kind: execution | timeout | rejected
        super().__init__(message)
        self.kind = kind


@dataclass
class Proposal:
    status: str                      # answer | ask | decline | error
    sql: str | None = None
    clarification: str | None = None
    readings: list = field(default_factory=list)       # [{label, sql}] seen by the screen when asking
    issues: list = field(default_factory=list)
    calls: int = 0
    path: str = ""
    arm: str = ""
    reason: str = ""


@dataclass
class ExecResult:
    columns: list
    rows: list
    truncated: bool = False
    elapsed_ms: int = 0
    limit: int = 0                   # the most rows this read was allowed to keep
    reason: str = ""                 # why it is incomplete ("row limit" or "size limit"); "" when truncated is False


@dataclass
class Approval:
    digest: str
    sql: str
    schema_fp: str
    principal: str
    session_id: str
    issued_at: float
    expires_at: float
    consumed: bool = False
    invalidated: str = ""
    context: str = ""                # what the query was written for (the consultant: a digest of the plan)
    origin: str = AUTH.MODEL_SQL     # how the statement was produced (authorization.MODEL_SQL / REVIEWED_OPERATORS / USER_EDITED); bound into the digest


@dataclass
class Publication:
    columns: list
    rows: list
    sql: str
    truncated: bool
    chart: charts.ChartSpec | None
    provenance: dict


@dataclass
class Run:
    run_id: str
    question: str
    parent_run_id: str | None = None
    history: list = field(default_factory=list)        # [{"asked": str, "answer": str}]
    state: str = ""
    disposition: str = ""                              # ANSWER | ASK | DECLINE
    sql: str | None = None
    clarification: str | None = None
    readings: list = field(default_factory=list)
    reason: str = ""
    issues: list = field(default_factory=list)
    path: str = ""
    arm: str = ""
    approval: Approval | None = None
    publication: Publication | None = None
    error: dict | None = None
    usage: dict = field(default_factory=lambda: {"chat_calls": 0, "prompt_tokens": 0, "completion_tokens": 0})
    retry_hint: str = ""
    executions: int = 0
    timings: dict = field(default_factory=dict)         # stage -> {n, ms[, prompt_tokens, completion_tokens]} (nl2sql.m21.profiling)
    probes: int = 0                                     # statements checked (before approval) or verification queries run (after)
    context: str = ""
    successor: str = ""                                 # run id of the revised query, when verification proposed one
    defects: list = field(default_factory=list)         # what verification found (on the revised run)
    scope: object = field(default=None, repr=False)     # what this run's approval lets verification read besides its statement (authorization.EXACT / RELATIONS / a rewriter)
    review: bool = True                                 # run the post-approval evidence review (False for statements no model wrote)
    origin: str = AUTH.MODEL_SQL                        # how this run's statement was produced: set when it is created, never inferred from the SQL


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def approval_digest(sql: str, schema_fp: str, principal: str, session_id: str, context: str = "", origin: str = AUTH.MODEL_SQL) -> str:
    bound = {"sql": sql, "schema": schema_fp, "principal": principal, "session": session_id}
    if context:
        bound["context"] = context
    if origin != AUTH.MODEL_SQL:                                  # (model-written statements keep their historical digest)
        bound["origin"] = origin
    return sha(json.dumps(bound, sort_keys=True))


class QASession:
    def __init__(self, engine, principal: str = "demo_user", session_id: str | None = None, *, ttl_seconds: float = 600,
                 audit_path: str | Path | None = None, clock: Callable[[], float] = time.time, max_clarifications: int = 2,
                 review_reads: str = "relations"):
        """`review_reads`: what an approval lets post-approval verification read. "relations" (the M21 library contract, the default for this
        library): the tables the approved query names. "scoped" (the consultant): only what the caller passes to approve(scope=...), and nothing
        but the approved statement when it passes none."""
        if review_reads not in ("relations", "scoped"):
            raise ValueError(review_reads)
        self.review_reads = review_reads
        self.engine, self.principal = engine, principal
        self.session_id = session_id or uuid.uuid4().hex[:12]
        self.ttl, self.clock, self.max_clarifications = ttl_seconds, clock, max_clarifications
        self.audit_path = Path(audit_path) if audit_path else None
        if self.audit_path:
            self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        self.audit: list[dict] = []
        self.runs: dict[str, Run] = {}
        self.order: list[str] = []
        self.usage = {"runs": 0, "chat_calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "executions": 0}
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ audit / usage
    def _log(self, event: str, run: Run | None = None, **details):
        rec = {"ts": round(self.clock(), 3), "session": self.session_id, "principal": self.principal, "event": event,
               "run": run.run_id if run else None, **details}
        self.audit.append(rec)
        if self.audit_path:
            with self.audit_path.open("a") as f:
                f.write(json.dumps(rec, default=str) + "\n")

    def _metered(self, run: Run, chat, timer: StageTimer):
        def metered(messages, schema=None):
            self.usage["chat_calls"] += 1
            run.usage["chat_calls"] += 1
            t0 = time.perf_counter()
            stage = "repair" if len(messages) >= 4 and messages[-2].get("role") == "assistant" and messages[-1].get("role") == "user" else "inference"
            try:
                return chat(messages, schema)
            finally:
                ms = (time.perf_counter() - t0) * 1000
                u = getattr(chat, "last_usage", None)
                if u:
                    p, c = int(u.get("prompt_tokens", 0)), int(u.get("completion_tokens", 0))
                elif hasattr(chat, "last_usage"):              # real adapter, request failed: no tokens were reported
                    p = c = 0
                else:                                          # scripted/unknown chat: character estimate
                    p, c = sum(len(m["content"]) for m in messages) // 4, 0
                for k, v in (("prompt_tokens", p), ("completion_tokens", c)):
                    self.usage[k] += v
                    run.usage[k] += v
                timer.add(stage, ms, prompt_tokens=p, completion_tokens=c)
        return metered

    # ------------------------------------------------------------------ lifecycle
    def ask(self, question: str, *, parent: Run | None = None, retry_hint: str = "", context: str = "") -> Run:
        with self._lock:
            run = Run(run_id=uuid.uuid4().hex[:8], question=question.strip(), parent_run_id=parent.run_id if parent else None,
                      history=list(parent.history) if parent else [], retry_hint=retry_hint, context=context)
            self.runs[run.run_id] = run
            self.order.append(run.run_id)
            self.usage["runs"] += 1
            self._log("question", run, text=run.question, parent=run.parent_run_id)
            self._propose(run)
            return run

    def submit(self, question: str, sql: str, *, context: str = "", arm: str = "reviewed-operators", path: str = "compiled", origin: str = AUTH.REVIEWED_OPERATORS,
               review: bool | None = None) -> Run:
        """A statement produced outside the engine's arms: by the reviewed operators (the default), or by a caller's own governed generation (`origin=AUTH.MODEL_SQL`, which
        keeps the model-SQL admission rules and binds that origin into the approval). Checked statically and planned by PostgreSQL (nothing runs), then the SAME
        approval as any proposal: bound to this SQL, the schema, the principal, the session and `context`. `review=False` skips the engine's post-approval evidence
        review (a caller that does its own bounded verification)."""
        with self._lock:
            sql = sql.strip().rstrip(";")
            run = Run(run_id=uuid.uuid4().hex[:8], question=question.strip(), context=context, disposition="ANSWER", sql=sql, arm=arm, path=path,
                      origin=origin)
            if review is not None:
                run.review = review
            self.runs[run.run_id] = run
            self.order.append(run.run_id)
            self.usage["runs"] += 1
            self._log("question", run, text=run.question, parent=None, origin=path)
            why = self.engine.validate_sql(sql)
            if why:
                self._fail(run, "rejected", why)
                return run
            self._log("screened", run, disposition="ANSWER", arm=arm, path=path, sql=sql, calls=0)
            self._issue_approval(run)
            return run

    def reply(self, run_id: str, text: str) -> Run:
        with self._lock:
            run = self.runs[run_id]
            if run.state != CLARIFY:
                raise ApprovalError("not_waiting", f"run {run_id} is not waiting for a clarification (state {run.state})")
            run.history.append({"asked": run.clarification or "", "answer": text.strip(), "readings": [r.get("label", "") for r in run.readings]})
            self._log("clarification_reply", run, text=text.strip())
            self._propose(run)
            return run

    def _compose(self, run: Run) -> str:
        q = run.question
        for h in run.history:
            q += f"\n\nClarification asked: {h['asked']}"
            if h.get("readings"):
                q += "\nCompeting readings considered: " + "; ".join(h["readings"])
            q += f"\nUser's answer: {h['answer']}\n(The user's answer settles the ambiguity; answer the original question accordingly.)"
        if run.retry_hint:
            q += f"\n\nA previous attempt failed with: {run.retry_hint}. Avoid that failure."
        return q

    def _merge(self, run: Run, timer: StageTimer):
        for stage, v in timer.snapshot().items():
            d = run.timings.setdefault(stage, {"n": 0, "ms": 0.0})
            for k, x in v.items():
                d[k] = round(d.get(k, 0) + x, 1) if k == "ms" else d.get(k, 0) + x

    def _probe_logger(self, run: Run, timer: StageTimer):
        def cb(info: dict):
            run.probes += 1
            timer.add("probes", info["ms"])
            sql = info.get("sql") or ""
            self._log("probe", run, n=run.probes, ok=info["ok"], refused=info["refused"], reason=info["reason"], ms=info["ms"],
                      row_count=info["rows"], sql_sha=sha(sql)[:12], sql=sql[:300])          # counts and ms only: never result rows
        return cb

    def _propose(self, run: Run):
        force = len(run.history) >= self.max_clarifications
        run.approval, run.error, run.clarification, run.sql = None, None, None, None
        timer = StageTimer()
        accepts = "probe_cb" in inspect.signature(self.engine.propose).parameters
        kw = {"probe_cb": self._probe_logger(run, timer)} if accepts else {}
        t0 = time.perf_counter()
        try:
            prop = self.engine.propose(self._compose(run), self._metered(run, self.engine.chat, timer), force=force, **kw)
        except Busy as e:  # noqa: F841  (ruff misses the use of `e` inside the lambda)
            return self._finish_profile(run, timer, t0, "proposal", lambda: self._fail(run, "busy", str(e)))
        except Exception as e:  # noqa: BLE001
            kind = "provider" if isinstance(e, (ProviderError, TimeoutError, ConnectionError)) else "engine"
            return self._finish_profile(run, timer, t0, "proposal", lambda: self._fail(run, kind, f"{type(e).__name__}: {str(e)[:300]}"))
        run.arm, run.path, run.issues, run.reason = prop.arm, prop.path, list(prop.issues), prop.reason
        run.readings = list(prop.readings)

        def settle():
            if prop.status == "answer" and prop.sql:
                run.disposition, run.sql = "ANSWER", prop.sql
                self._log("screened", run, disposition="ANSWER", arm=prop.arm, path=prop.path, sql=prop.sql, calls=prop.calls)
                self._issue_approval(run, timer=timer)
            elif prop.status == "ask":
                run.disposition, run.clarification, run.state = "ASK", prop.clarification or "Could you clarify your question?", CLARIFY
                self._log("screened", run, disposition="ASK", arm=prop.arm, clarification=run.clarification, calls=prop.calls)
            elif prop.status == "decline":
                run.disposition, run.state = "DECLINE", DECLINED
                self._log("screened", run, disposition="DECLINE", arm=prop.arm, reason=prop.reason or "; ".join(prop.issues)[:300], calls=prop.calls)
            else:
                self._fail(run, "generation", "; ".join(prop.issues)[:400] or "no valid SQL could be produced")
        self._finish_profile(run, timer, t0, "proposal", settle)

    def _finish_profile(self, run: Run, timer: StageTimer, t0: float, phase: str, settle):
        """Run `settle` (disposition/approval bookkeeping), then derive the residual 'verification' stage and write the profile event."""
        w = self._wait_ms()
        if w:
            timer.add("queue", w)
        try:
            settle()
        finally:
            wall = (time.perf_counter() - t0) * 1000
            wait = timer.get("queue")["ms"]
            known = sum(timer.get(k)["ms"] for k in ("queue", "inference", "repair", "probes", "retrieval"))
            timer.add("verification", max(0.0, wall - known), n=1)
            self._merge(run, timer)
            self._log("profile", run, phase=phase, wall_ms=round(wall, 1), timings=timer.snapshot(), probes=run.probes, queue_ms=round(wait, 1))

    def _issue_approval(self, run: Run, edited: bool = False, timer: StageTimer | None = None):
        t0 = time.perf_counter()
        try:
            fp = self.engine.schema_fingerprint()
        except Exception as e:  # noqa: BLE001
            return self._fail(run, "engine", f"catalog unavailable: {type(e).__name__}: {str(e)[:200]}")
        if timer is not None:
            timer.add("retrieval", (time.perf_counter() - t0) * 1000)
        now = self.clock()
        run.approval = Approval(approval_digest(run.sql, fp, self.principal, self.session_id, run.context, run.origin), run.sql, fp, self.principal,
                                self.session_id, now, now + self.ttl, context=run.context, origin=run.origin)
        run.state = AWAITING
        self._log("approval_issued", run, digest=run.approval.digest, sql=run.sql, expires_at=run.approval.expires_at, edited=edited, origin=run.origin)

    def _fail(self, run: Run, kind: str, message: str):
        run.state, run.error = FAILED, {"kind": kind, "message": message, "retryable": True}
        log.warning("run %s failed (%s): %s", run.run_id, kind, message[:200])
        self._log("failed", run, kind=kind, message=message)

    def _invalidate(self, run: Run, reason: str, state: str = INVALIDATED):
        if run.approval:
            run.approval.invalidated = reason
        run.state = state
        self._log("approval_invalidated", run, reason=reason)

    def edit_sql(self, run_id: str, new_sql: str, principal: str | None = None) -> Run:
        """Editing invalidates the standing approval; the edited SQL is re-validated and gets a NEW approval to confirm."""
        with self._lock:
            run = self.runs[run_id]
            if run.state != AWAITING:
                raise ApprovalError("not_awaiting", f"run {run_id} is not awaiting approval (state {run.state})")
            self._invalidate(run, "sql_edited")
            new_sql = new_sql.strip().rstrip(";")
            timer = StageTimer()
            with timer.stage("execution_dry_run"):
                why = self.engine.validate_sql(new_sql)
            self._merge(run, timer)
            if why:
                run.error = {"kind": "rejected", "message": why, "retryable": False}
                self._log("edit_rejected", run, sql=new_sql, reason=why)
                raise ApprovalError("edit_rejected", why)
            run.sql, run.error = new_sql, None
            run.origin = AUTH.USER_EDITED                        # whatever produced the original, the user's text is not the reviewed operators' (nor the model's)
            run.issues = run.issues + ["SQL edited by the user and re-validated"]
            self._issue_approval(run, edited=True)
            return run

    def reject(self, run_id: str) -> Run:
        with self._lock:
            run = self.runs[run_id]
            if run.state == AWAITING:
                self._invalidate(run, "rejected_by_user", REJECTED)
            return run

    def approve(self, run_id: str, principal: str | None = None, sql: str | None = None, context: str | None = None,
                relations: set | None = None, scope=AUTH.EXACT, review: bool = True) -> Run:
        """Approve exactly the SQL shown (`sql`, default: the proposed one). Executes at most once per approval. `relations` widens
        what verification of this approval may read beyond the tables the SQL names (the consultant: the tables of the approved plan).
        If verification then proposes different SQL, this run ends as REVISED, publishes nothing, and `successor` is a new run that
        needs its own approval."""
        with self._lock:
            run = self.runs[run_id]
            ap = run.approval
            if ap and ap.consumed:                              # idempotent replay: no second execution
                self._log("approve_replayed", run, digest=ap.digest)
                return run
            if run.state != AWAITING or ap is None:
                raise ApprovalError("not_awaiting", f"run {run_id} is not awaiting approval (state {run.state})")
            principal = principal or self.principal
            sql = run.sql if sql is None else sql
            if self.clock() > ap.expires_at:
                self._invalidate(run, "expired", EXPIRED)
                raise ApprovalError("expired", "the approval expired; ask again or retry")
            if principal != ap.principal:                       # someone else's click must not consume or kill the approval
                self._log("approve_denied", run, reason="wrong_principal", by=principal)
                raise ApprovalError("wrong_principal", "approval is bound to a different principal")
            t_fp = time.perf_counter()
            try:
                fp = self.engine.schema_fingerprint()
            except Exception as e:  # noqa: BLE001  - database unreachable: the approval is NOT consumed, the click can be repeated
                self._log("approve_deferred", run, reason="catalog_unavailable", error=f"{type(e).__name__}: {str(e)[:200]}")
                raise ApprovalError("db_unavailable", "the database is unreachable right now; the approval is still valid, try again") from e
            self._add_ms(run, "retrieval", (time.perf_counter() - t_fp) * 1000)
            context = ap.context if context is None else context
            if approval_digest(sql, fp, principal, self.session_id, context, run.origin) != ap.digest:
                reason = ("sql_changed" if sql != ap.sql else "plan_changed" if context != ap.context else "origin_changed" if run.origin != ap.origin
                          else "schema_changed")
                self._invalidate(run, reason)
                raise ApprovalError(reason, f"the approval no longer matches ({reason}); the run must be retried")
            ap.consumed = True
            run.scope = AUTH.RELATIONS if self.review_reads == "relations" else scope
            run.review = review and run.review
            self._log("approved", run, digest=ap.digest, sql=ap.sql, origin=ap.origin,
                      auxiliary_reads="none" if run.scope is AUTH.EXACT else "granted relations" if run.scope == AUTH.RELATIONS else "approved analytical scope")
            self._execute(run, relations)
            return run

    def _wait_ms(self) -> float:
        f = getattr(self.engine, "last_wait_ms", None)
        return float(f()) if callable(f) else 0.0

    def _add_ms(self, run: Run, stage: str, ms: float, n: int = 1):
        d = run.timings.setdefault(stage, {"n": 0, "ms": 0.0})
        d["n"] += n
        d["ms"] = round(d["ms"] + ms, 1)

    def granted(self, run: Run, relations: set | None = None):
        """A context in which the engine may read what this run's consumed approval covers: its statement, and verification only within run.scope.
        Every admission decision is written to this session's audit. For engines without a grant, a no-op."""
        if not hasattr(self.engine, "granted"):
            return contextlib.nullcontext()
        named = AUTH.relations_of(run.approval.sql, self.engine.authorized_tables) | set(relations or ())

        def audit(rec: dict):
            self._log("source_statement", run, **rec)
        return self.engine.granted(AUTH.grant_for(run.approval, named, run.scope, audit))

    def _review(self, run: Run, relations) -> tuple[str, list] | None:
        review = getattr(self.engine, "review", None)
        if review is None or run.defects:                 # a revised query is not revised again
            return None
        if not getattr(run, "review", True):                # a statement no model wrote: there is no generation defect for the evidence review to repair
            self._log("review_skipped", run, reason="computed by reviewed operators from the confirmed definition; no model-written SQL to review")
            return None
        if run.scope is AUTH.EXACT:                       # the approval covers its own statement only: evidence reads were not authorized, so none are made
            self._log("review_skipped", run, reason="the approval admits its own statement only; post-approval evidence reads were not authorized")
            return None
        timer = StageTimer()
        try:
            with self.granted(run, relations):
                return review(self._compose(run), run.approval.sql, self._metered(run, self.engine.chat, timer), self._probe_logger(run, timer))
        except Exception as e:  # noqa: BLE001  - verification is extra assurance; its failure must not lose the approved result
            self._log("review_failed", run, error=f"{type(e).__name__}: {str(e)[:200]}")
            run.issues = run.issues + ["the result could not be verified after execution"]
            return None
        finally:
            self._merge(run, timer)

    def _revise(self, run: Run, sql: str, defects: list):
        new = Run(run_id=uuid.uuid4().hex[:8], question=run.question, parent_run_id=run.run_id, history=list(run.history), context=run.context,
                  disposition="ANSWER", sql=sql, arm=run.arm, path=run.path, defects=list(defects))
        self.runs[new.run_id] = new
        self.order.append(new.run_id)
        run.state, run.successor = REVISED, new.run_id
        self._log("revision_proposed", run, new_run=new.run_id, defects=defects, sql=sql)
        self._issue_approval(new)

    def _execute(self, run: Run, relations: set | None = None):
        ap = run.approval
        t0 = time.perf_counter()
        try:
            run.executions += 1
            self.usage["executions"] += 1
            with self.granted(run, relations):
                bound = getattr(self.engine, "export_row_limit", None) if run.context else None     # a dataset query may be exported whole, up to the export bound
                res = self.engine.execute(ap.sql, limit=bound) if bound else self.engine.execute(ap.sql)
        except Busy as e:
            self._add_ms(run, "execution_approved", (time.perf_counter() - t0) * 1000)
            return self._fail(run, "busy", str(e))
        except ExecutionFailed as e:
            self._add_ms(run, "execution_approved", (time.perf_counter() - t0) * 1000)
            return self._fail(run, e.kind, str(e)[:400])
        except Exception as e:  # noqa: BLE001
            self._add_ms(run, "execution_approved", (time.perf_counter() - t0) * 1000)
            return self._fail(run, "execution", f"{type(e).__name__}: {str(e)[:300]}")
        exec_ms = (time.perf_counter() - t0) * 1000
        w = self._wait_ms()
        if w:
            self._add_ms(run, "queue", w)
        self._add_ms(run, "execution_approved", max(0.0, exec_ms - w))
        revision = self._review(run, relations)
        if revision:
            return self._revise(run, *revision)           # the result of the defective query is not published
        t1 = time.perf_counter()
        prov = {"arm": run.arm, "path": run.path, "run_id": run.run_id, "chat_calls": run.usage["chat_calls"],
                "prompt_tokens": run.usage["prompt_tokens"], "completion_tokens": run.usage["completion_tokens"],
                "issues": run.issues, "approved_by": ap.principal, "approval_digest": ap.digest, "schema_fingerprint": ap.schema_fp, "origin": ap.origin,
                "executed_at": self.clock(), "row_count": len(res.rows), "truncated": res.truncated, "row_limit": res.limit, "incomplete_reason": res.reason, "elapsed_ms": res.elapsed_ms,
                "clarification_rounds": len(run.history), "authorized_tables": list(getattr(self.engine, "authorized_tables", []))}
        run.publication = Publication(res.columns, res.rows, ap.sql, res.truncated, charts.choose_chart(res.columns, res.rows), prov)
        self._add_ms(run, "publication", (time.perf_counter() - t1) * 1000)
        prov["timings"], prov["probes"] = {k: dict(v) for k, v in run.timings.items()}, run.probes
        run.state = PUBLISHED
        self._log("published", run, rows=len(res.rows), truncated=res.truncated, digest=ap.digest)
        self._log("profile", run, phase="approved", timings={k: run.timings[k] for k in ("execution_approved", "publication")}, wall_ms=round(exec_ms + (time.perf_counter() - t1) * 1000, 1))

    def retry(self, run_id: str) -> Run:
        """A NEW run for the same question and clarification history; the failed/consumed run is never re-used."""
        with self._lock:
            old = self.runs[run_id]
            if old.state not in (FAILED, INVALIDATED, EXPIRED):
                raise ApprovalError("not_retryable", f"run {run_id} is {old.state}; nothing to retry")
            hint = old.error["message"][:200] if old.error and old.error.get("kind") in ("execution", "generation") else ""
            self._log("retry", old, new_parent=old.run_id)
            new = Run(run_id=uuid.uuid4().hex[:8], question=old.question, parent_run_id=old.run_id, history=list(old.history), retry_hint=hint,
                      context=old.context)
            self.runs[new.run_id] = new
            self.order.append(new.run_id)
            self.usage["runs"] += 1
            self._log("question", new, text=new.question, parent=old.run_id)
            self._propose(new)
            return new
