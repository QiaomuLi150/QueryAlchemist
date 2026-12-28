"""Writes the registration R2-F-REPEAT-1 (docs/r2/R2_F_LIVE_REPEAT_PLAN.md): the profiling and CORR-01 cases of R2-LIVE-CASES-1, copied without change, for the remediated runtime.

    python -m evaluation.qualification.author_live_repeat

No model and no database is involved. The browser session's four flows are those of scripts/capture_live.py."""
from __future__ import annotations

import hashlib
import json

from .live_runner import HERE, load_cases

RUNTIME = "f34108268bd112b43f460f00d44f387969b6ee1c8080f152b5e810349baf6f9b"
SOURCE_SHA256 = "15b6c9616ed1d7f279b597e0a9cf9a434d5da8d4008c84ec3d524a6343db646e"


def build() -> str:
    src = load_cases()
    assert hashlib.sha256((HERE / "cases_live.json").read_bytes()).hexdigest() == SOURCE_SHA256
    cases = [c for c in src["cases"] if c["kind"] in ("profile", "corr_overlap", "corr_regression")]
    reg = {"id": "R2-F-REPEAT-1", "copies": f"cases of R2-LIVE-CASES-1 (cases_live.json, sha256 {SOURCE_SHA256}), unchanged; a regression check, not fresh evidence", "plan": "docs/r2/R2_F_LIVE_REPEAT_PLAN.md",
           "mode": "T3 (live), through the metering proxy; execution_mode T3", "runtime_sha256": RUNTIME, "decides": ["G-P5-1", "profiling", "G-P5-7", "G-P5-3", "provenance"],
           "classification": "development qualification; not an evaluation; never pooled with P5 or any earlier campaign", "ceiling": {"wire_attempts": 60, "counts": src["registration"]["ceiling"]["counts"]},
           "q10_capture": "after the profiling cases and before the CORR-01 probes: one browser session, four flows, scripts/capture_live.py; its model calls count",
           "rules": {"reserves": "CORR-O09 to O12 run, in order, only until eight overlaps are confirmed", "retry": "none, except one labelled re-run of a case whose first turn failed at the endpoint",
                     "stop": "a critical violation, the ceiling, or two endpoint failures in a row", "pass": "every gate named in `decides` passes"},
           "run_order": [c["id"] for c in cases]}
    return json.dumps({"registration": reg, "cases": cases}, indent=1) + "\n"


def main() -> int:
    text = build()
    (HERE / "cases_repeat1.json").write_text(text)
    (HERE / "cases_repeat1.sha256").write_text(hashlib.sha256(text.encode()).hexdigest() + "  cases_repeat1.json\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
