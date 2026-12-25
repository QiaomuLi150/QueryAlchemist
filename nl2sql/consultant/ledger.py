"""Append-only resource meter for M22 live runs. One JSONL line per model call; a "start" is one consultation trajectory.
Ceilings are checked BEFORE each call and a reservation for final qualification cannot be spent by development phases."""
from __future__ import annotations

import fcntl
import json
import time
import uuid
from pathlib import Path

# starts: 400, plus 17 approved by the owner on 2026-12-10 for the second M22.1 qualification (44 conversations + 2 browser walks).
# plus 1 approved on 2026-12-11 to measure the plan-against-request check (about 60 calls).
# plus 1 approved on 2026-12-11 to measure the revised, requirement-by-requirement check.
# plus 76 approved on 2026-12-11 for a development round and a third qualification. The other ceilings are unchanged.
# plus 30 starts, 400 calls and 3,600 s approved on 2026-12-11 for a fourth qualification.
# plus 5 starts approved on 2026-12-11 to rerun the five failed conversations after their fixes.
CEILINGS = {"starts": 530, "calls": 2800, "prompt_tokens": 12_000_000, "completion_tokens": 2_400_000, "seconds": 32_400}
RESERVED_FOR_QUALIFICATION = {"starts": 140, "calls": 1300, "prompt_tokens": 7_000_000, "completion_tokens": 900_000, "seconds": 15_000}
PER_TRAJECTORY = {"calls": 16, "seconds": 600}

# M22.1 spends what M22 left inside the same aggregate ceilings, on the same ledger. The M22 phases are closed.
M22_CLOSE = {"starts": 276, "calls": 1100, "prompt_tokens": 3_364_953, "completion_tokens": 586_930, "seconds": 12_361}
M221_DEVELOPMENT = {"starts": 40, "calls": 450, "prompt_tokens": 2_400_000, "completion_tokens": 400_000, "seconds": 4_500}
M221_QUALIFICATION_RESERVE = {"starts": 46, "calls": 450, "prompt_tokens": 2_400_000, "completion_tokens": 400_000, "seconds": 8_000}
_KEYS = ("starts", "calls", "prompt_tokens", "completion_tokens", "seconds")

# M22.2-B development has its own ledger file (eval/m22_2/ledger.jsonl) and its own ceilings, authorized by the owner with the brief.
M222B_DEVELOPMENT = {"starts": 50, "calls": 400, "prompt_tokens": 2_000_000, "completion_tokens": 500_000, "seconds": 7_200}
M222B_PER_TRAJECTORY = {"calls": 24, "seconds": 900}          # one consultation now also checks requirements and each follow-up query


# M22.3 minimal live check: owner approved on 2026-12-13 ("approve the minimal live test, go ahead") the smallest budget the offline report asked for:
# about 20 consultant turns plus one pass of the five correction scenarios, at most 60 consultant (chat) calls, no embeddings. It has its own ledger file
# (eval/m22_3/live/ledger.jsonl); the other ledgers are untouched. Three consultations are started (one per part) and one is spare. The token and time ceilings
# are only a safety net around the call ceiling (60 calls of the largest prompt the model accepts, 16,384 tokens, would be 983,040).
M223_LIVE = {"starts": 4, "calls": 60, "prompt_tokens": 1_000_000, "completion_tokens": 250_000, "seconds": 4_000}


def phase_limit(phase: str) -> dict:
    """Cumulative totals a phase may reach. Development can never spend the qualification reserve or the unallocated contingency;
    qualification may use the contingency (whatever is left of the aggregate ceiling)."""
    if phase == "m22.3-live":
        return dict(M223_LIVE)
    if phase == "m22.2b-development":
        return dict(M222B_DEVELOPMENT)
    if phase == "m22.1-development":
        return {k: M22_CLOSE[k] + M221_DEVELOPMENT[k] for k in _KEYS}
    if phase in ("m22.1-qualification", "m22.1-contingency"):
        return dict(CEILINGS)
    raise CeilingReached(f"phase {phase!r} is closed or unknown; M22.1 phases are m22.1-development, m22.1-qualification, m22.1-contingency")


class CeilingReached(Exception):
    pass


def _records(path: str | Path) -> list[dict]:
    """One record per call. A call is noted before it is made; if no result follows (the process was killed), the note counts as the call."""
    p = Path(path)
    if not p.exists():
        return []
    rows = [json.loads(line) for line in p.read_text().splitlines()]
    finished = {r["id"] for r in rows if r.get("id") and not r.get("attempt")}
    return [r for r in rows if not (r.get("attempt") and r["id"] in finished)]


def totals(path: str | Path) -> dict:
    t = {"starts": 0, "calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "seconds": 0.0, "failed_calls": 0}
    seen = set()
    for r in _records(path):
        seen.add((r["start"], r["phase"]))                     # labels can repeat across phases (two suites both named qual_v1)
        t["calls"] += 1
        t["failed_calls"] += 0 if r["ok"] else 1
        t["prompt_tokens"] += r["prompt_tokens"]
        t["completion_tokens"] += r["completion_tokens"]
        t["seconds"] += r["seconds"]
    t["starts"] = len(seen)
    t["seconds"] = round(t["seconds"], 1)
    return t


def _starts(path: str | Path) -> set:
    return {(r["start"], r["phase"]) for r in _records(path)}


def _append(path: Path, record: dict) -> None:
    with path.open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(record) + "\n")


class MeteredChat:
    """Wraps a chat callable for ONE trajectory (`start`)."""

    def __init__(self, chat, path: str | Path, start: str, phase: str, per_trajectory: bool = True):
        self.chat, self.path, self.start, self.phase = chat, Path(path), start, phase
        self.per_trajectory = per_trajectory
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.calls, self.t0 = 0, None
        self.last_usage = None

    def __call__(self, messages, schema=None):
        t = totals(self.path)
        limit = phase_limit(self.phase)
        if self.calls == 0 and (self.start, self.phase) not in _starts(self.path) and t["starts"] >= limit["starts"]:
            raise CeilingReached(f"starts ceiling for phase {self.phase} reached ({t['starts']} >= {limit['starts']})")
        for k in ("calls", "prompt_tokens", "completion_tokens", "seconds"):
            if t[k] >= limit[k]:
                raise CeilingReached(f"{k} ceiling for phase {self.phase} reached ({t[k]} >= {limit[k]})")
        self.t0 = self.t0 or time.time()
        each = M222B_PER_TRAJECTORY if self.phase.startswith("m22.2b") else PER_TRAJECTORY
        if self.per_trajectory and (self.calls >= each["calls"] or time.time() - self.t0 > each["seconds"]):
            raise CeilingReached(f"trajectory limit reached ({self.calls} calls)")
        self.calls += 1
        began, ok = time.time(), False
        call = uuid.uuid4().hex[:12]
        _append(self.path, {"id": call, "attempt": True, "ts": round(began, 2), "start": self.start, "phase": self.phase, "ok": False, "seconds": 0,
                            "prompt_tokens": 0, "completion_tokens": 0})
        try:
            out = self.chat(messages, schema)
            ok = True
            return out
        finally:
            u = getattr(self.chat, "last_usage", None) or {}
            self.last_usage = u
            _append(self.path, {"id": call, "ts": round(time.time(), 2), "start": self.start, "phase": self.phase, "ok": ok,
                                "seconds": round(time.time() - began, 2), "prompt_tokens": u.get("prompt_tokens", 0),
                                "completion_tokens": u.get("completion_tokens", 0)})
