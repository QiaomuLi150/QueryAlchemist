"""L2 shared parts (harness, not application code): exact in-process budget reservation, statistics with sample-size labels, concurrency accounting, server-log load parsing, resource samplers.
Reuses the v3 harness (`v1_2_1_l1b_v3/harness`) for runtime binding, the ledger file format and the PostgreSQL audit; adds only what concurrency needs."""
import json, math, os, re, subprocess, sys, threading, time
from pathlib import Path
NS = Path(__file__).resolve().parents[2]
V3 = NS / "v1_2_1_l1b_v3" / "harness"
sys.path.insert(0, str(V3))
import l1_common as K                                       # noqa: E402  (v3: bind_arm, Ledger, LedgerStop)

ARTIFACT = "v1_2_1_l2_v2/OWNER_AUTHORIZATION_REQUEST_L2V2.md"
STATEMENT_A = f"Authorize L2 v2 provider-only serving replay (L2-A <= 42 chat calls, max_tokens 3000) exactly as written in {ARTIFACT}, against :8006 on GPU 5 (exclusive)."
STATEMENT_B = f"Authorize L2 v2 application-workflow scalability (L2-B <= 32 chat calls) exactly as written in {ARTIFACT}, against :8006 on GPU 5 (exclusive)."
STATEMENT_AB = f"Authorize L2 v2 provider-only replay and application-workflow scalability (L2-A <= 42 + L2-B <= 32, <= 74 chat calls total) exactly as written in {ARTIFACT}, against :8006 on GPU 5 (exclusive)."
MODEL_MAX_TOKENS = 3000                       # the application's own generation ceiling (LLMChat max_tokens): the provider benchmark now uses it too
WINDOW = 16_384
CEILINGS = {"l2a": {"calls": 42, "prompt_tokens": 420_000, "completion_tokens": 126_000, "wall_s": 45 * 60, "non_chat": 4},       # 42 x 3,000 worst case
            "l2b": {"calls": 32, "prompt_tokens": 320_000, "completion_tokens": 45_000, "wall_s": 45 * 60, "non_chat": 2}}
COMBINED = {"calls": 74, "prompt_tokens": 740_000, "completion_tokens": 171_000, "wall_s": 90 * 60, "non_chat": 6}
RSS_STOP_MB = 100_000; TIMEOUT_S = 180; TTFT_STOP_S = 120.0; ERROR_STOP = 0.10; PARITY_REL = 0.02; PARITY_ABS = 8
# request classes. `ok` = a successfully completed provider response: HTTP 200, finish `stop`, exact-token parity and (structured shape) a parsable JSON action. Nothing else is ok; a truncated
# response is never a completed response. Critical classes stop the run at once; the others count in the cell's error rate.
CRITICAL_CLASSES = {"http_5xx", "context_budget", "parity"}
HEALTH_STOPS = ("5xx", "server process gone", "parity", "access log", "RSS", "context")           # a stop reason containing one of these is a provider-health / accounting stop: L2-B stays blocked until it is resolved


def classify_error(status, text):
    """HTTP/transport error taxonomy shared by L2-A and L2-B: context_budget (a context-window refusal), http_5xx, http_4xx, transport (connection, timeout, malformed stream)."""
    t = (text or "").lower()
    if (status == 400 or status is None) and re.search(r"context length|maximum context|max_model_len|too many tokens|context window|input.*too long", t): return "context_budget"
    if status and status >= 500: return "http_5xx"
    if status and status >= 400: return "http_4xx"
    return "transport"


class Stop(BaseException):
    """A critical stop: no retry, nothing absorbs it."""


class Reserver:
    """Exact budget enforcement under concurrency inside ONE process: a call is admitted only if calls, prompt tokens (exact local count) and the WORST-CASE completion tokens of every
    admitted-but-unsettled call plus the settled ones fit the ceilings, and the deadline has not passed. Settling replaces a reservation by the real usage. Every settled call is one
    row of the v3 ledger file. Nothing can exceed a ceiling, because the check and the reservation are one critical section (the v3 file ledger alone is checked-then-written)."""
    def __init__(self, ledger_path, ceilings, phase, deadline=None, per_slot=None):
        self.led = K.Ledger(ledger_path, {"calls": ceilings["calls"], "prompt_tokens": ceilings["prompt_tokens"], "completion_tokens": ceilings["completion_tokens"], "seconds": ceilings["wall_s"]}, phase)
        self.c, self.phase, self.lock = ceilings, phase, threading.Lock()
        self.calls = self.prompt = self.completion = 0; self.inflight = {}; self.deadline = deadline; self.per_slot = dict(per_slot or {}); self.slot_calls = {}; self.refusals = []
        self.max_inflight = 0

    def reserve(self, slot, local_prompt, max_tokens):
        with self.lock:
            why = None
            if self.deadline and time.time() > self.deadline: why = "wall-clock ceiling"
            elif self.calls + 1 > self.c["calls"]: why = "call ceiling"
            elif self.prompt + local_prompt > self.c["prompt_tokens"]: why = "prompt-token ceiling"
            elif self.completion + sum(self.inflight.values()) + max_tokens > self.c["completion_tokens"]: why = "completion-token ceiling (settled + worst case of calls in flight)"
            elif slot in self.per_slot and self.slot_calls.get(slot, 0) + 1 > self.per_slot[slot]: why = f"slot grant ({self.per_slot[slot]} calls)"
            if why:
                self.refusals.append({"slot": slot, "why": why, "calls_before": self.calls}); raise Stop(f"budget refusal: {why}")
            self.calls += 1; self.prompt += local_prompt; self.slot_calls[slot] = self.slot_calls.get(slot, 0) + 1
            tok = object(); self.inflight[tok] = max_tokens; self.max_inflight = max(self.max_inflight, len(self.inflight)); return tok

    def settle(self, tok, slot, row):
        with self.lock:
            self.inflight.pop(tok, None); self.completion += row.get("completion_tokens") or 0
        self.led.write(kind="chat", slot=slot, **row)

    def totals(self):
        with self.lock: return {"calls": self.calls, "prompt_tokens": self.prompt, "completion_tokens": self.completion, "inflight": len(self.inflight), "refusals": list(self.refusals), "max_inflight": self.max_inflight}


def percentile(xs, p):
    xs = sorted(xs)
    if not xs: return None
    k = (len(xs) - 1) * p; f, c = math.floor(k), math.ceil(k)
    return xs[f] if f == c else xs[f] + (xs[c] - xs[f]) * (k - f)


def summarize(xs, label):
    """Raw-observation summary with an explicit statement of what the percentiles can mean for this sample size."""
    n = len(xs)
    note = ("n >= 20: percentiles are descriptive of this sample" if n >= 20 else "n < 20: P95 is the maximum or near it; descriptive only, no percentile claim" if n >= 2 else "n < 2: no distribution")
    return {"label": label, "n": n, "min": min(xs) if xs else None, "p50": percentile(xs, .5), "p95": percentile(xs, .95), "max": max(xs) if xs else None, "mean": (sum(xs) / n) if n else None, "reliability": note, "raw": [round(x, 4) for x in xs]}


def concurrency_profile(intervals, window=None):
    """(offered is the caller's parameter) admitted = the maximum number of requests simultaneously in flight, achieved = the time-weighted mean number in flight over the window.
    intervals = [(start, end)] in the same clock."""
    if not intervals: return {"admitted_max": 0, "achieved_mean": 0.0}
    ev = sorted([(a, 1) for a, _ in intervals] + [(b, -1) for _, b in intervals], key=lambda e: (e[0], e[1])); cur = mx = 0
    for _, d in ev: cur += d; mx = max(mx, cur)
    t0, t1 = window or (min(a for a, _ in intervals), max(b for _, b in intervals)); span = max(t1 - t0, 1e-9)
    return {"admitted_max": mx, "achieved_mean": round(sum(min(b, t1) - max(a, t0) for a, b in intervals) / span, 3)}


_LOAD = re.compile(r"Avg prompt throughput: ([\d.]+) tokens/s, Avg generation throughput: ([\d.]+) tokens/s, Running: (\d+) reqs, Waiting: (\d+) reqs, GPU KV cache usage: ([\d.]+)%(?:, Prefix cache hit rate: ([\d.]+)%)?")


def parse_load(text):
    rows = [dict(prompt_tps=float(m[0]), gen_tps=float(m[1]), running=int(m[2]), waiting=int(m[3]), kv_pct=float(m[4]), prefix_hit_pct=None if m[5] == "" else float(m[5])) for m in _LOAD.findall(text)]
    return {"samples": len(rows), "running_max": max((r["running"] for r in rows), default=None), "waiting_max": max((r["waiting"] for r in rows), default=None), "kv_cache_pct_max": max((r["kv_pct"] for r in rows), default=None),
            "prefix_cache_hit_pct_last": next((r["prefix_hit_pct"] for r in reversed(rows) if r["prefix_hit_pct"] is not None), None), "gen_tps_max": max((r["gen_tps"] for r in rows), default=None)}


def access_lines(text): return [l for l in text.splitlines() if re.search(r'"(GET|POST) /', l)]


def _descendants(pid):
    """The server's own process tree (pid and descendants), from /proc: used only to tell our GPU memory from everyone else's by COUNT and SIZE."""
    kids = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            try: kids.setdefault(int(open(f"/proc/{d}/stat").read().rsplit(")", 1)[1].split()[1]), []).append(int(d))
            except (OSError, IndexError, ValueError): pass
    out, todo = {pid}, [pid]
    while todo:
        for k in kids.get(todo.pop(), []):
            if k not in out: out.add(k); todo.append(k)
    return out


def ambient(gpu=None, server_pid=None, run=subprocess.run):
    """Interference indicators, aggregates only: host load average; our GPU's memory, utilization and power; the NUMBER of other compute processes on that GPU and the memory they hold (all of it,
    not per process). No process identity, command or owner is read, stored or reported, and no other service is touched."""
    r = {"t": time.time()}
    try: r["loadavg"] = [float(x) for x in open("/proc/loadavg").read().split()[:3]]
    except OSError: r["loadavg"] = None
    if gpu is None: return r
    try:
        g = run(["nvidia-smi", f"--id={gpu}", "--query-gpu=memory.used,memory.total,utilization.gpu,power.draw", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10).stdout.strip().split(", ")
        r["gpu"] = {"mem_used_mb": float(g[0]), "mem_total_mb": float(g[1]), "util_pct": float(g[2]), "power_w": float(g[3])}
        apps = run(["nvidia-smi", f"--id={gpu}", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10).stdout.strip().splitlines()
        ours = _descendants(server_pid) if server_pid else set(); fm = om = fc = 0
        for line in apps:
            try: pid, mem = (int(x) for x in line.replace(" ", "").split(","))
            except ValueError: continue
            if pid in ours: om += mem
            else: fm += mem; fc += 1
        r["gpu"].update(foreign_process_count=fc, foreign_mem_mb=fm, ours_mem_mb=om)
    except Exception as e: r["gpu_error"] = f"{type(e).__name__}"   # noqa: BLE001
    return r


class Sampler(threading.Thread):
    """Read-only samples once a second: server resident memory (/proc) and, when asked, the ambient indicators of ONE GPU (ours) and the host."""
    def __init__(self, pid=None, gpu=None, dt=1.0, run=subprocess.run):
        super().__init__(daemon=True); self.pid, self.gpu, self.dt, self.cmd, self.stop_ev, self.rows = pid, gpu, dt, run, threading.Event(), []
    def run_once(self):
        r = {"t": time.time()}
        try: r["rss_mb"] = round(int(next(l for l in open(f"/proc/{self.pid}/status") if l.startswith("VmRSS:")).split()[1]) / 1024) if self.pid else None
        except (OSError, StopIteration): r["rss_mb"] = None
        r["amb"] = ambient(self.gpu, self.pid, self.cmd); self.rows.append(r)
    def run(self):
        while not self.stop_ev.wait(self.dt): self.run_once()
    def window(self, t0, t1):
        rs = [r for r in self.rows if t0 <= r["t"] <= t1]; rss = [r["rss_mb"] for r in rs if r.get("rss_mb")]; gs = [r["amb"]["gpu"] for r in rs if r.get("amb", {}).get("gpu")]; la = [r["amb"]["loadavg"][0] for r in rs if r.get("amb", {}).get("loadavg")]
        return {"samples": len(rs), "rss_mb_max": max(rss, default=None), "gpu_mem_mb_max": max((g["mem_used_mb"] for g in gs), default=None), "gpu_util_pct_mean": round(sum(g["util_pct"] for g in gs) / len(gs), 1) if gs else None,
                "gpu_util_pct_max": max((g["util_pct"] for g in gs), default=None), "gpu_power_w_max": max((g["power_w"] for g in gs), default=None), "foreign_gpu_process_count_min": min((g["foreign_process_count"] for g in gs), default=None),
                "foreign_gpu_process_count_max": max((g["foreign_process_count"] for g in gs), default=None), "foreign_gpu_mem_mb_max": max((g["foreign_mem_mb"] for g in gs), default=None), "ours_gpu_mem_mb_max": max((g["ours_mem_mb"] for g in gs), default=None),
                "host_load1_max": max(la, default=None), "note": "ambient = aggregates of other work on the shared host/GPU; descriptive context for the latencies, never subtracted or corrected for"}
