"""Fault injection for browser tests of failure recovery. Off unless M22_FAULTS is set, e.g. M22_FAULTS="model:2,execute:1":
the 2nd model call raises a provider error and the 1st approved query execution raises a database error. Each listed call fails once."""
from __future__ import annotations

import os

from ..qa.session import ExecutionFailed, ProviderError


def _spec() -> dict[str, set[int]]:
    out: dict[str, set[int]] = {}
    for part in filter(None, os.environ.get("M22_FAULTS", "").split(",")):
        kind, _, n = part.partition(":")
        out.setdefault(kind.strip(), set()).add(int(n))
    return out


class FaultyChat:
    def __init__(self, chat, fail_on: set[int]):
        self.chat, self.fail_on, self.n = chat, set(fail_on), 0

    @property
    def last_usage(self):
        return getattr(self.chat, "last_usage", None)

    def __call__(self, messages, schema=None):
        self.n += 1
        if self.n in self.fail_on:
            raise ProviderError(f"injected model failure (call {self.n}, M22_FAULTS)")
        return self.chat(messages, schema)


def wrap_chat(chat):
    spec = _spec()
    return FaultyChat(chat, spec["model"]) if spec.get("model") else chat


def wrap_engine(engine):
    spec = _spec().get("execute")
    if spec:
        orig, count = engine.execute, {"n": 0}

        def execute(sql):
            count["n"] += 1
            if count["n"] in spec:
                raise ExecutionFailed("execution", f"injected database failure (execution {count['n']}, M22_FAULTS)")
            return orig(sql)
        engine.execute = execute
    return engine
