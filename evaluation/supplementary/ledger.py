"""All-attempt accounting for the model: a hard request cap, a resumable receipt log, separate timing, and failure classification.

Rules the independent campaign depends on:
  * every model request is recorded, including those that fail, time out, are abandoned at the turn deadline, or return unusable output;
  * the cap counts *attempts at the wire*, not logical requests. The runtime's own client retries transient errors; the evaluator sets `transport_retries` (default 0) and the metered client
    lowers the client's retry allowance so that one request can never spend more than the cap has left. There is no hidden retry path: a retry is a recorded attempt, or it does not happen;
  * the log is append-only JSON lines, fsynced per record, so a crash loses nothing and `completed()` lets a rerun skip finished (case, arm, attempt) triples;
  * timing is split into model inference, database work, retrieval and other processing, so a cheaper-looking arm cannot hide its cost in an unmeasured category.
"""
from __future__ import annotations

import json
import os
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from nl2sql.qa.engine import Engine


class BudgetExhausted(Exception):
    """The evaluator's model-request cap is spent. Not a model failure: the attempt is recorded as `budget_stopped` and nothing further is sent."""


FAILURES = ("ok", "clarification", "abstained", "unsupported", "deadline", "model_unavailable", "model_output", "context_budget", "turn_budget", "retrieval_budget",
            "rejected", "checks_failed", "budget_stopped", "harness_error")


def classify_stop(stop_reason: str, failure: str = "") -> str:
    """Map the runtime's TurnResult (stop_reason, failure) to one failure class. A timeout is never reported as a clarification."""
    if failure in ("deadline", "model_unavailable", "retrieval_budget"):
        return failure
    return {"done": "ok", "": "ok", "clarification": "clarification", "decide_budget": "turn_budget", "turn_budget": "turn_budget", "context_budget": "context_budget",
            "model_output": "model_output", "deadline": "deadline", "model_unavailable": "model_unavailable", "retrieval_budget": "retrieval_budget", "refused": "abstained",
            "checks_failed": "checks_failed", "rejected": "rejected", "unsupported": "unsupported", "no_more_retrieval": "abstained"}.get(stop_reason, "ok")


# ------------------------------------------------------------------------------------------------ the log
class RequestLedger:
    """Append-only, fsynced JSON-lines log of requests and attempts, with a cap on model requests (attempts at the wire)."""

    def __init__(self, path: str | Path, cap_requests: int | None = None, cap_by_arm: dict | None = None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.cap, self.cap_by_arm = cap_requests, dict(cap_by_arm or {})
        self._lock = threading.Lock()
        self.used, self.used_by_arm, self._done = 0, {}, set()
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                if not line.strip():
                    continue
                r = json.loads(line)
                if r.get("kind") == "request":
                    n = int(r.get("attempts", 1))
                    self.used += n
                    self.used_by_arm[r.get("arm", "")] = self.used_by_arm.get(r.get("arm", ""), 0) + n
                elif r.get("kind") == "attempt":
                    self._done.add((r["case_id"], r["arm"], r["attempt_idx"]))

    def remaining(self, arm: str = "") -> int | None:
        left = [x for x in (None if self.cap is None else self.cap - self.used,
                            None if arm not in self.cap_by_arm else self.cap_by_arm[arm] - self.used_by_arm.get(arm, 0)) if x is not None]
        return min(left) if left else None

    def reserve(self, arm: str) -> None:
        """Raise BudgetExhausted when no request is left; otherwise nothing is spent yet (the attempts are added when the request ends)."""
        with self._lock:
            left = self.remaining(arm)
            if left is not None and left <= 0:
                raise BudgetExhausted(f"the model-request cap is spent (used {self.used}" + (f" of {self.cap}" if self.cap is not None else "") + f"; arm {arm or '-'}: {self.used_by_arm.get(arm, 0)})")

    def _append(self, rec: dict) -> None:
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, sort_keys=True, default=str) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def record_request(self, rec: dict) -> None:
        with self._lock:
            n = int(rec.get("attempts", 1))
            self.used += n
            self.used_by_arm[rec.get("arm", "")] = self.used_by_arm.get(rec.get("arm", ""), 0) + n
            self._append({"kind": "request", **rec})

    def record_attempt(self, receipt: dict) -> None:
        with self._lock:
            self._done.add((receipt["case_id"], receipt["arm"], receipt["attempt_idx"]))
            self._append({"kind": "attempt", **receipt})

    def completed(self, case_id: str, arm: str, attempt_idx: int = 0) -> bool:
        return (case_id, arm, attempt_idx) in self._done

    def attempts(self) -> list[dict]:
        return [json.loads(x) for x in self.path.read_text().splitlines() if x.strip() and json.loads(x).get("kind") == "attempt"] if self.path.exists() else []

    def requests(self) -> list[dict]:
        return [json.loads(x) for x in self.path.read_text().splitlines() if x.strip() and json.loads(x).get("kind") == "request"] if self.path.exists() else []


# ------------------------------------------------------------------------------------------------ the metered client
@dataclass
class RunContext:
    """Which attempt the model requests belong to (set by the driver; the driver is single-threaded per attempt)."""
    case_id: str = ""
    arm: str = ""
    attempt_idx: int = 0
    turn: int = 0


class MeteredChat:
    """Wraps the model client. Records every request and every wire attempt, enforces the cap, and exposes the clock of model inference to the timers.

    `transport_retries` is the evaluator's retry setting for clients that retry internally (the runtime's `LLMChat` does, twice by default): the metered client sets the inner client's retry
    allowance to min(transport_retries, requests left - 1) before each request, so attempts are bounded by the cap, and it reads the inner client's `attempts` afterwards."""

    def __init__(self, chat, ledger: RequestLedger, ctx: RunContext | None = None, *, transport_retries: int = 0, timers: "Timers | None" = None, counter=None):
        self.inner, self.ledger, self.ctx = chat, ledger, ctx or RunContext()
        self.transport_retries, self.timers, self.counter = transport_retries, timers, counter
        self.records: list[dict] = []
        self._lock = threading.Lock()
        self.seq = 0

    def __call__(self, messages, schema=None, deadline: float | None = None):
        self.ledger.reserve(self.ctx.arm)
        inner = self.inner
        if hasattr(inner, "retries"):
            left = self.ledger.remaining(self.ctx.arm)
            inner.retries = max(0, min(self.transport_retries, (left - 1) if left is not None else self.transport_retries))
        with self._lock:
            self.seq += 1
            seq = self.seq
        rec = {"seq": seq, "case_id": self.ctx.case_id, "arm": self.ctx.arm, "attempt_idx": self.ctx.attempt_idx, "turn": self.ctx.turn, "t_start": round(time.time(), 3),
               "system_prefix": (messages[0]["content"] if messages else "")[:40]}
        t0 = time.perf_counter()
        err = None
        out = None
        try:
            kw = {"deadline": deadline} if deadline is not None and _accepts_deadline(inner) else {}
            out = inner(messages, schema, **kw)
        except BaseException as e:  # noqa: BLE001 - recorded, then re-raised unchanged
            err = e
        wall = time.perf_counter() - t0
        usage = getattr(inner, "last_usage", None)
        attempts = max(1, int(getattr(inner, "attempts", 1) or 1))
        est = None
        if usage is None and self.counter is not None:
            est = {"prompt_tokens": sum(self.counter(m["content"]) for m in messages), "completion_tokens": self.counter(out) if isinstance(out, str) else 0}
        rec.update(wall_s=round(wall, 4), ok=err is None, error=None if err is None else f"{type(err).__name__}: {str(err)[:200]}", attempts=attempts,
                   usage_known=usage is not None, prompt_tokens=(usage or est or {}).get("prompt_tokens"), completion_tokens=(usage or est or {}).get("completion_tokens"),
                   usage_estimated=usage is None and est is not None)
        if self.timers is not None:
            self.timers.add("model", wall)
        self.records.append(rec)
        self.ledger.record_request(rec)
        if err is not None:
            raise err
        return out


def _accepts_deadline(fn) -> bool:
    import inspect
    try:
        return "deadline" in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


# ------------------------------------------------------------------------------------------------ timing
class Timers:
    """Thread-safe accumulation of seconds per category: model, database, retrieval. `other` is the wall time not spent in those."""

    def __init__(self):
        self.t = {"model": 0.0, "database": 0.0, "retrieval": 0.0}
        self._lock = threading.Lock()
        self.t0 = time.perf_counter()
        self._depth = threading.local()

    def add(self, cat: str, s: float) -> None:
        with self._lock:
            self.t[cat] = self.t.get(cat, 0.0) + s

    @contextmanager
    def span(self, cat: str):
        """Time a block; a nested span of the same category inside this thread adds nothing (so nested database calls are not counted twice)."""
        d = getattr(self._depth, cat, 0)
        setattr(self._depth, cat, d + 1)
        t = time.perf_counter()
        try:
            yield
        finally:
            setattr(self._depth, cat, d)
            if d == 0:
                self.add(cat, time.perf_counter() - t)

    def summary(self) -> dict:
        wall = time.perf_counter() - self.t0
        used = sum(self.t.values())
        return {**{f"{k}_s": round(v, 4) for k, v in self.t.items()}, "other_s": round(max(0.0, wall - used), 4), "wall_s": round(wall, 4)}


class TimedEngine(Engine):
    """The runtime's Engine with its database entry points timed. Behaviour is unchanged."""
    timers: Timers | None = None

    def _timed(self, name, *a, **k):
        if self.timers is None:
            return getattr(super(), name)(*a, **k)
        with self.timers.span("database"):
            return getattr(super(), name)(*a, **k)

    def validate_sql(self, *a, **k):
        return self._timed("validate_sql", *a, **k)

    def execute(self, *a, **k):
        return self._timed("execute", *a, **k)

    def schema_fingerprint(self, *a, **k):
        return self._timed("schema_fingerprint", *a, **k)

    def refresh(self, *a, **k):
        return self._timed("refresh", *a, **k)


def timed_engine(dsn: str, chat, timers: Timers) -> TimedEngine:
    eng = TimedEngine(dsn, chat, "R1", registry={"R1": lambda *a, **k: (_ for _ in ()).throw(RuntimeError("the comparators never use the engine's arms"))})
    eng.timers = timers
    return eng


# ------------------------------------------------------------------------------------------------ the receipt
@dataclass
class Receipt:
    """One attempt of one arm on one case. Machine readable; nothing here is a score (scoring is the independent evaluator's)."""
    case_id: str
    arm: str
    attempt_idx: int
    config_digest: str
    identity: dict
    category: str = ""
    outcome: str = "ok"
    turns: list = field(default_factory=list)
    requests: list = field(default_factory=list)
    timing: dict = field(default_factory=dict)
    statements: list = field(default_factory=list)
    proposals: list = field(default_factory=list)          # every statement the model proposed (initial, repair), each with the runtime's findings
    publications: list = field(default_factory=list)
    events: list = field(default_factory=list)
    notes: dict = field(default_factory=dict)

    def totals(self) -> dict:
        r = self.requests
        return {"requests": len(r), "attempts_at_wire": sum(x.get("attempts", 1) for x in r), "failed_requests": sum(1 for x in r if not x.get("ok", True)),
                "prompt_tokens": sum(x.get("prompt_tokens") or 0 for x in r), "completion_tokens": sum(x.get("completion_tokens") or 0 for x in r),
                "unknown_usage_requests": sum(1 for x in r if not x.get("usage_known", False))}

    def as_dict(self) -> dict:
        return {"case_id": self.case_id, "arm": self.arm, "attempt_idx": self.attempt_idx, "config_digest": self.config_digest, "identity": self.identity, "category": self.category,
                "outcome": self.outcome, "turns": self.turns, "requests": self.requests, "totals": self.totals(), "timing": self.timing, "statements": self.statements, "proposals": self.proposals,
                "publications": self.publications, "events": self.events, "notes": self.notes}
