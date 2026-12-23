"""Lightweight per-run stage timer for the native QA layer (no dependencies, thread-safe, never raises into the caller).

Stages recorded by nl2sql.qa (documented in docs/ARCHITECTURE.md):
  queue               time waiting for a concurrency slot (QA_MAX_CONCURRENT_RUNS)
  inference           model calls (n, tokens, ms) other than repair calls
  repair              model calls issued as a targeted repair turn (assistant SQL followed by a user fix instruction)
  retrieval           catalog / fingerprint lookups (schema context)
  verification        arm residual: proposal wall time minus inference, repair and probes (prompt/context assembly + static verification + arm logic)
  probes              proposal-phase read-only queries issued by the arm through the governed probe executor (n, ms)
  execution_dry_run   engine.validate_sql on user-edited SQL
  execution_approved  the approved read-only run
  publication         building the publication (chart choice, provenance)
"""
from __future__ import annotations

import threading
import time
from contextlib import contextmanager

STAGES = ("queue", "inference", "repair", "retrieval", "verification", "probes", "execution_dry_run", "execution_approved", "publication")


class StageTimer:
    def __init__(self, clock=time.perf_counter):
        self._clock = clock
        self._lock = threading.Lock()
        self._st: dict[str, dict] = {}

    def add(self, stage: str, ms: float, n: int = 1, **extra) -> None:
        with self._lock:
            d = self._st.setdefault(stage, {"n": 0, "ms": 0.0})
            d["n"] += n
            d["ms"] += float(ms)
            for k, v in extra.items():
                d[k] = d.get(k, 0) + v

    @contextmanager
    def stage(self, name: str, **extra):
        t0 = self._clock()
        try:
            yield
        finally:
            self.add(name, (self._clock() - t0) * 1000.0, **extra)

    def get(self, stage: str) -> dict:
        with self._lock:
            return dict(self._st.get(stage, {"n": 0, "ms": 0.0}))

    def snapshot(self) -> dict:
        with self._lock:
            return {k: {**v, "ms": round(v["ms"], 1)} for k, v in self._st.items()}

    def total_ms(self) -> float:
        with self._lock:
            return sum(v["ms"] for v in self._st.values())

    def reset(self) -> None:
        with self._lock:
            self._st.clear()


def format_timings(timings: dict) -> str:
    """One-line human summary for the Provenance expander."""
    parts = []
    for k in STAGES:
        if k in timings:
            v = timings[k]
            parts.append(f"{k} {v['ms']:.0f} ms" + (f" (n={v['n']})" if v.get("n", 1) != 1 else ""))
    return " - ".join(parts) or "no timings"
