"""Observability for retrieval-first context construction: process-wide counters and a per-request trace. Counts only; no question text or metadata is kept in the counters."""
from __future__ import annotations

import threading
from collections import Counter

_LOCK = threading.Lock()
STATS: Counter = Counter()


def bump(**kw: int) -> None:
    with _LOCK:
        for k, v in kw.items():
            STATS[k] += v


def snapshot() -> dict:
    with _LOCK:
        return dict(STATS)


def reset() -> None:
    with _LOCK:
        STATS.clear()
