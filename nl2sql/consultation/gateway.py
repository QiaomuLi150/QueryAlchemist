"""Every model request of the consultation passes here. Three guarantees, enforced and recorded for every path (decision, recommendation, specification, SQL generation,
SQL repair, guidance, follow-up):

  1. the request fits the model window (token estimate of everything sent, against `max_request_tokens`);
  2. the context part never names a table outside the context pack the request was built from (so the whole catalogue cannot reach a model silently), and never names more
     than `max_tables_in_request` tables;
  3. a turn makes at most `max_calls_per_turn` model calls.

The analyst's own words, and the model's own earlier output passed back to it (`free_text`), are exempt from (2): an analyst may name any table, and echoing the model's own text tells it
nothing new; the gateway checks everything else the application assembled (system, context and the application-built `user` part), and the whole request counts toward (1). A violation raises; it is never repaired quietly."""
from __future__ import annotations

import inspect
import json
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable

from ..qa.session import ProviderError
from ..retrieval.context import default_counter

WINDOW, RESERVE = 16384, 3000                         # the served model's window and the reply allowance (nl2sql.consultant.budget)
_ID = re.compile(r"[a-z_]+\.[a-z_]+")


class ContextBudgetExceeded(Exception):
    pass


class FullCataloguePrevented(Exception):
    pass


class TurnBudgetExceeded(Exception):
    pass


class ModelOutputError(Exception):
    pass


class DeadlineExceeded(Exception):
    """The processing deadline of the turn passed. Raised wherever the turn waits (a model request, a retrieval step); the turn ends and nothing half-done is published."""


class RetrievalBudgetExceeded(Exception):
    pass


class TurnClock:
    """The processing deadline of ONE user turn: model requests, retrieval, database checks and repair all draw on it, and a retry cannot reset it. Human approval waiting is not part of
    a turn, so it is not counted. `remaining()` is what any step may still spend."""

    def __init__(self, deadline_s: float | None, now: Callable[[], float] = time.monotonic):
        self.deadline_s, self._now = deadline_s, now
        self.start = now()

    def elapsed(self) -> float:
        return self._now() - self.start

    def remaining(self) -> float | None:
        return None if self.deadline_s is None else self.deadline_s - self.elapsed()

    def expired(self) -> bool:
        r = self.remaining()
        return r is not None and r <= 0

    def check(self, what: str = "") -> None:
        if self.expired():
            raise DeadlineExceeded(f"the {self.deadline_s:.0f} s processing deadline passed" + (f" before {what}" if what else ""))


@dataclass
class RequestRecord:
    path: str
    tokens: int
    context_tokens: int
    tables_named: list
    context_tables: list
    pack_fingerprint: str
    mode: str

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class ModelGateway:
    chat: Callable
    known_ids: frozenset
    counter: Callable[[str], int] = default_counter
    max_request_tokens: int = WINDOW - RESERVE
    max_tables_in_request: int = 30
    max_calls_per_turn: int = 6
    log: list = field(default_factory=list)
    calls_this_turn: int = 0
    clock: TurnClock | None = None
    abandoned: int = 0                                    # requests still outstanding when their turn's deadline passed (their late replies are discarded)

    def new_turn(self, deadline_s: float | None = None) -> None:
        self.calls_this_turn = 0
        self.clock = TurnClock(deadline_s) if deadline_s is not None else None

    def _invoke(self, messages, schema):
        """One model request. A client that gives up with a bare `TimeoutError` (socket.timeout and asyncio's are the same class) is reported exactly like the HTTP client's own timeout, as a
        ProviderError: the controller then ends the turn as `model_unavailable` with the session intact. A deadline of the turn is a different, earlier outcome (DeadlineExceeded)."""
        try:
            return self._invoke_once(messages, schema)
        except TimeoutError as e:
            raise ProviderError(f"the model client timed out ({type(e).__name__}: {(str(e) or 'no detail')[:120]})") from e

    def _invoke_once(self, messages, schema):
        """Call the model under the turn's remaining time. A model client that accepts a `deadline` (absolute monotonic time) bounds its own attempts and retries by it; any client is also
        abandoned when the deadline passes, and its late reply is never read, so a late answer cannot change a finished turn."""
        clock = self.clock
        if clock is None or clock.deadline_s is None:
            return self.chat(messages, schema)
        rem = clock.remaining()
        if rem <= 0:
            raise DeadlineExceeded(f"the {clock.deadline_s:.0f} s processing deadline passed before the model request")
        kw = {}
        try:
            if "deadline" in inspect.signature(self.chat).parameters:
                kw["deadline"] = time.monotonic() + rem
        except (TypeError, ValueError):
            pass
        box: dict = {}

        def run():
            try:
                box["out"] = self.chat(messages, schema, **kw)
            except BaseException as e:  # noqa: BLE001 - delivered to the waiting turn, or dropped if it gave up
                box["err"] = e
        th = threading.Thread(target=run, daemon=True)
        th.start()
        th.join(rem)
        if th.is_alive():
            self.abandoned += 1
            raise DeadlineExceeded(f"the model had not answered when the {clock.deadline_s:.0f} s processing deadline passed; a late reply is discarded")
        if "err" in box:
            raise box["err"]
        return box["out"]

    def call(self, path: str, system: str, context: str, user: str, schema: dict, allowed: Iterable[str], *, pack_fingerprint: str = "", mode: str = "retrieval", free_text: str = "") -> dict:
        allowed = set(allowed)
        if self.calls_this_turn >= self.max_calls_per_turn:
            raise TurnBudgetExceeded(f"{self.max_calls_per_turn} model calls already made in this turn")
        named = sorted(t for t in set(_ID.findall(system + "\n" + context + "\n" + user)) if t in self.known_ids)      # everything the APPLICATION assembled; `free_text` is not checked
        outside = [t for t in named if t not in allowed]
        if outside or len(named) > self.max_tables_in_request:
            raise FullCataloguePrevented(f"{path}: the context names {len(named)} tables, {len(outside)} outside the pack it was built from: {outside[:5]}")
        messages = [{"role": "system", "content": system}, {"role": "user", "content": f"{context}\n\n{user}\n\n{free_text}".strip()}]
        tokens = self.counter(system) + self.counter(messages[1]["content"]) + 16
        rec = RequestRecord(path, tokens, self.counter(context), named, sorted(allowed), pack_fingerprint, mode)
        self.log.append(rec)
        if tokens > self.max_request_tokens:
            raise ContextBudgetExceeded(f"{path}: {tokens} tokens exceeds the request budget {self.max_request_tokens}")
        self.calls_this_turn += 1
        raw = self._invoke(messages, schema)
        try:
            out = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError as e:
            raise ModelOutputError(f"{path}: not JSON ({e})") from e
        if not isinstance(out, dict):
            raise ModelOutputError(f"{path}: expected an object")
        return out

    def summary(self) -> dict:
        by: dict = {}
        for r in self.log:
            d = by.setdefault(r.path, {"calls": 0, "max_tokens": 0, "max_tables": 0})
            d["calls"] += 1
            d["max_tokens"] = max(d["max_tokens"], r.tokens)
            d["max_tables"] = max(d["max_tables"], len(r.tables_named))
        return by
