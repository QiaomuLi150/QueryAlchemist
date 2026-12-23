"""Summarize per-stage latency (p50 / p95 / max, n, share) from QA audit JSONL files written by nl2sql.qa (events `profile` and `probe`).

Usage: python scripts/profile_report.py PATH [PATH ...] [--json OUT.json]       (PATH = a .jsonl file or a directory scanned recursively)
Stage definitions: see docs/ARCHITECTURE.md (queue, inference, repair, retrieval, verification, probes, execution_dry_run, execution_approved, publication).
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

ORDER = ["queue", "inference", "repair", "retrieval", "verification", "probes", "execution_dry_run", "execution_approved", "publication"]


def pct(xs, q):
    xs = sorted(xs)
    if not xs:
        return 0.0
    k = (len(xs) - 1) * q
    f, c = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def load(paths):
    files = []
    for p in map(Path, paths):
        files += sorted(p.rglob("*.jsonl")) if p.is_dir() else [p]
    for f in files:
        for line in f.read_text().splitlines():
            if line.strip():
                try:
                    yield json.loads(line)
                except ValueError:
                    continue


def summarize(records):
    per_run = defaultdict(lambda: defaultdict(lambda: {"ms": 0.0, "n": 0, "tok": 0}))      # (session, run) -> stage -> totals
    probe_ms, probe_refused, probe_total, runs = [], 0, 0, set()
    for e in records:
        if e.get("event") == "profile":
            for st, v in (e.get("timings") or {}).items():
                d = per_run[(e["session"], e["run"])][st]
                d["ms"] += v.get("ms", 0.0); d["n"] += v.get("n", 0); d["tok"] += v.get("prompt_tokens", 0) + v.get("completion_tokens", 0)
            runs.add((e["session"], e["run"]))
        elif e.get("event") == "probe":
            probe_total += 1; probe_refused += 1 if (not e.get("ok")) else 0; probe_ms.append(e.get("ms", 0))
    stages = {}
    for st in ORDER:
        vals = [r[st]["ms"] for r in per_run.values() if st in r]
        if vals:
            stages[st] = {"runs": len(vals), "p50_ms": round(pct(vals, .5), 1), "p95_ms": round(pct(vals, .95), 1), "max_ms": round(max(vals), 1),
                          "total_ms": round(sum(vals), 1), "calls": sum(r[st]["n"] for r in per_run.values() if st in r), "tokens": sum(r[st]["tok"] for r in per_run.values() if st in r)}
    grand = sum(s["total_ms"] for s in stages.values()) or 1.0
    for s in stages.values():
        s["share"] = round(s["total_ms"] / grand, 3)
    return {"runs": len(runs), "stages": stages, "probe_events": probe_total, "probe_not_ok": probe_refused,
            "probe_ms_p50": round(pct(probe_ms, .5), 1), "probe_ms_p95": round(pct(probe_ms, .95), 1)}


def main(argv):
    out = None
    if "--json" in argv:
        i = argv.index("--json"); out = argv[i + 1]; argv = argv[:i] + argv[i + 2:]
    if not argv:
        raise SystemExit(__doc__)
    s = summarize(load(argv))
    print(f"runs with profile: {s['runs']}   probes: {s['probe_events']} (not ok: {s['probe_not_ok']}; p50 {s['probe_ms_p50']} ms, p95 {s['probe_ms_p95']} ms)")
    print(f"{'stage':<20}{'runs':>6}{'calls':>7}{'p50 ms':>10}{'p95 ms':>10}{'max ms':>10}{'share':>8}{'tokens':>9}")
    for st, v in s["stages"].items():
        print(f"{st:<20}{v['runs']:>6}{v['calls']:>7}{v['p50_ms']:>10}{v['p95_ms']:>10}{v['max_ms']:>10}{v['share']:>8.1%}{v['tokens']:>9}")
    if out:
        Path(out).write_text(json.dumps(s, indent=1))


if __name__ == "__main__":
    main(sys.argv[1:])
