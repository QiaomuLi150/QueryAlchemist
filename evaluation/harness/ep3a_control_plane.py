"""E-P3-A: offline control-plane concurrency of frozen V1.2.1 (SCRIPTED model; synthetic data; disposable embedded PostgreSQL; no provider, GPU or embeddings).

What is measured: the APPLICATION (one Engine per process, as app/consultant_app.py builds it; one Consultation per session; reviewed operators; default engine slots) under N concurrent
sessions, 1 to 8 worker processes, with optional SIMULATED model latency. It says nothing about LLM serving throughput and must never be quoted as such.
Workflow per session: start -> scripted plan -> compile -> approve (execute, verify, publish) -> export. Each session runs one of 10 fixed variants (4 families x populations); its
delivered dataset is compared with the digest of an INDEPENDENT pandas oracle computed from the generated frames. Each workflow carries a unique canary in its objective; its own
export and messages are scanned for foreign canaries (cross-session leakage).
Definitions: offered = sessions issuing workflows (closed loop) or in-flight arrivals (open loop); admitted = time-averaged engine slots in use (what passed the slot gate);
achieved = time-averaged workflows in execution (sum of workflow durations / wall, Little's law); throughput counts only CORRECT workflows.
Controls: double approval (several threads approve the same run: exactly one execution), backend termination (a database connection is killed mid-run: the workflow must fail closed,
never publish a wrong dataset, and the session must recover on its next workflow).
Nothing here edits the runtime; database limits (max_connections) and the engine's slot cap are NOT changed except where a cell names a documented configuration variable.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import random
import re
import resource
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as CM  # noqa: E402
import ep2_dataplane as E2  # noqa: E402

SCRATCH = Path(os.environ.get("EP_SCRATCH", "/tmp/qa_ep"))
LOCAL = threading.local()
CANARY = re.compile(r"CANARY-[A-Za-z0-9]+-\d+-\d+")
ITERS = {1: 30, 2: 24, 4: 16, 8: 10, 16: 6, 32: 4}


class Router:
    """Dispatches the engine's model calls to the calling thread's scripted model; optional simulated latency (non-CPU sleep)."""

    def __init__(self, model_ms: float):
        self.model_ms, self.calls, self._lock = model_ms, 0, threading.Lock()

    def __call__(self, messages, schema=None):
        if self.model_ms:
            time.sleep(self.model_ms / 1000)
        with self._lock:
            self.calls += 1
        return LOCAL.script(messages, schema)

    @property
    def last_usage(self):
        return None


def variants(spec):
    """10 fixed variants from the build spec of the database: F, J, T at three population sizes and the grouped plan."""
    out = []
    for k, c in spec["cells"].items():
        if c["family"] == "G" or c["size"] in ("100", "300", "600", "1000"):
            out.append({"name": k, "family": c["family"], "q": c["q"], "digest": c["digest"], "rows": c["expected_rows"], "key": c["key"], "columns": c["columns"]})
    return out


def workflow(engine, vs, proc, sid, it, router, tmp, audit_root):
    import psycopg  # noqa: F401
    from nl2sql.consultant.service import Consultation
    from tests.test_m22 import Script
    v = vs[(sid * 3 + it + proc) % len(vs)]
    s = Script()
    LOCAL.script = s
    canary = f"CANARY-{proc}x{sid}-{it}-{int(time.time() * 1000) % 100000}"
    rec = {"proc": proc, "session": sid, "iter": it, "variant": v["name"], "start": time.time(), "ok": False}
    t0 = time.perf_counter()
    try:
        ad = Path(audit_root) / f"p{proc}s{sid}i{it}" if audit_root else None
        c = Consultation(engine, state_dir=Path(tmp) / f"p{proc}s{sid}i{it}", operators=True, principal=f"user{proc}_{sid}", **({"audit_dir": ad} if ad else {}))
        rec["t_start"] = round(time.perf_counter() - t0, 4)
        s.actions.append({"action": "plan", "plan": E2.plan_for(v["family"], v["q"])})
        t1 = time.perf_counter()
        c.send(f"build the dataset {canary}")
        rec["t_plan"] = round(time.perf_counter() - t1, 4)
        t1 = time.perf_counter()
        c.generate_sql()
        run = c.run()
        rec["t_compile"] = round(time.perf_counter() - t1, 4)
        t1 = time.perf_counter()
        out = c.approve(run.run_id)
        rec["t_approve"] = round(time.perf_counter() - t1, 4)
        rec["action"] = out.get("action")
        tm = c.timings[-1] if c.timings else {}
        rec["queue_s"] = tm.get("queue")
        if rec["action"] == "published":
            t1 = time.perf_counter()
            buf = io.BytesIO()
            c.export_to(buf)
            rec["t_export"] = round(time.perf_counter() - t1, 4)
            ds = c.ws.get("dataset")
            d = CM.digest(ds["columns"], ds["rows"], v["key"])
            rec["rows"] = len(ds["rows"])
            rec["correct"] = d["sha256"] == v["digest"] and d["columns"] == v["columns"]
            import zipfile
            spec_txt = zipfile.ZipFile(io.BytesIO(buf.getvalue())).read("specification.json").decode()
            texts = spec_txt + " ".join(m["text"] for m in c.ws.messages)
            found = set(CANARY.findall(texts))
            rec["own_canary_in_export"] = canary in texts
            rec["foreign_canaries"] = sorted(found - {canary})
        rec["ok"] = rec["action"] == "published" and bool(rec.get("correct")) and not rec.get("foreign_canaries")
    except Exception as e:  # noqa: BLE001
        rec["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    rec["t_total"] = round(time.perf_counter() - t0, 4)
    rec["end"] = time.time()
    return rec


class Sampler(threading.Thread):
    def __init__(self, engine, dt=0.25):
        super().__init__(daemon=True)
        import psutil
        self.engine, self.dt, self.rows, self.halt, self.proc = engine, dt, [], threading.Event(), psutil.Process()
        self.proc.cpu_percent(None)

    def run(self):
        while not self.halt.wait(self.dt):
            self.rows.append({"t": time.time(), "slots_busy": self.engine.max_concurrent - self.engine._slots._value, "cpu_pct": self.proc.cpu_percent(None),
                              "rss_mb": round(self.proc.memory_info().rss / 2 ** 20, 1), "threads": threading.active_count()})


def worker(a):
    """One worker process: one Engine, `sessions` threads, closed or open loop; prints one JSON line."""
    from nl2sql.consultant.service import default_engine
    spec = json.load(open(a.spec))
    vs = variants(spec)
    router = Router(a.model_ms)
    over = {"QA_MAX_CONCURRENT_RUNS": str(a.slots)} if a.slots else {}
    engine = default_engine(a.reader_dsn, router, **over)
    tmp = tempfile.mkdtemp(prefix="ep3a-w-", dir=SCRATCH)
    audit_root = (Path(a.audit_dir) / f"proc{a.proc}") if a.audit_dir else None
    samp = Sampler(engine)
    recs, lock = [], threading.Lock()
    delay = a.start_at - time.time()
    time.sleep(max(0, delay))
    samp.start()
    t0 = time.time()
    cpu0 = os.times()
    if a.mode == "closed":
        def sess(sid):
            for it in range(a.iters):
                r = workflow(engine, vs, a.proc, sid, it, router, tmp, audit_root)
                with lock:
                    recs.append(r)
        th = [threading.Thread(target=sess, args=(i,)) for i in range(a.sessions)]
        [t.start() for t in th]
        [t.join() for t in th]
        extra = {"sessions": a.sessions, "iters": a.iters}
    else:
        rnd, th, sid, dropped, nxt = random.Random(a.seed + a.proc), [], 0, 0, t0
        arrivals = {}
        while nxt < t0 + a.duration:
            time.sleep(max(0, nxt - time.time()))
            if sum(t.is_alive() for t in th) >= a.cap:
                dropped += 1
            else:
                def one(i=sid):
                    r = workflow(engine, vs, a.proc, i, 0, router, tmp, audit_root)
                    r["arrival"] = arrivals[i]
                    with lock:
                        recs.append(r)
                arrivals[sid] = time.time()
                t = threading.Thread(target=one)
                t.start()
                th.append(t)
            sid += 1
            nxt += rnd.expovariate(a.rate)
        [t.join() for t in th]
        extra = {"arrivals": sid, "dropped_at_thread_cap": dropped, "rate": a.rate}
    t1 = time.time()
    samp.halt.set()
    samp.join(2)
    cpu1 = os.times()
    s = samp.rows
    print(json.dumps({"proc": a.proc, "t0": t0, "t1": t1, "records": recs, "router_calls": router.calls, "cpu_s": round((cpu1.user - cpu0.user) + (cpu1.system - cpu0.system), 2),
                      "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1), "slots_cap": engine.max_concurrent, "samples": len(s),
                      "slots_busy_mean": round(sum(x["slots_busy"] for x in s) / len(s), 3) if s else None, "slots_busy_max": max((x["slots_busy"] for x in s), default=None),
                      "threads_max": max((x["threads"] for x in s), default=None), **extra}, default=str))


# ------------------------------------------------------------------ parent
def pg_conn_sampler(admin_dsn, rows, halt, dt=0.25):
    import psycopg
    with psycopg.connect(admin_dsn, autocommit=True) as c:
        while not halt.wait(dt):
            try:
                rows.append(c.execute("SELECT count(*), count(*) FILTER (WHERE state = 'active'), count(*) FILTER (WHERE wait_event_type = 'Lock') FROM pg_stat_activity "
                                      "WHERE datname = current_database() AND pid <> pg_backend_pid()").fetchone())
            except Exception:  # noqa: BLE001
                rows.append((None, None, None))


def pct(v, p):
    v = sorted(v)
    return None if not v else v[min(len(v) - 1, max(0, int(-(-p * len(v) // 100)) - 1))]


def run_cell(cell, db, spec_path, pid, tag):
    """Launch `procs` worker processes, sample PostgreSQL connections and process-tree CPU, aggregate."""
    import psycopg
    procs, n = cell["procs"], cell["sessions"]
    per = [n // procs + (1 if i < n % procs else 0) for i in range(procs)]
    start_at = time.time() + 4
    base = [sys.executable, "-B", __file__, "--worker", "--spec", str(spec_path), "--reader-dsn", db.reader_dsn, "--mode", cell["mode"], "--model-ms", str(cell["model_ms"]), "--slots", str(cell.get("slots") or 0),
            "--start-at", str(start_at), "--iters", str(cell.get("iters", 0)), "--duration", str(cell.get("duration", 0)), "--rate", str(cell.get("rate", 0) / procs), "--seed", "20261221"]
    if cell.get("audit_dir"):
        base += ["--audit-dir", cell["audit_dir"]]
    conns, halt = [], threading.Event()
    th = threading.Thread(target=pg_conn_sampler, args=(db.admin_dsn, conns, halt), daemon=True)
    th.start()
    cpu_pg0, load0 = CM.pg_cpu_seconds(pid), os.getloadavg()
    ps = [subprocess.Popen(base + ["--proc", str(i), "--sessions", str(per[i])], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=CM.child_env(), cwd=str(CM.TREE)) for i in range(procs)]
    outs = [p.communicate(timeout=3600) for p in ps]
    halt.set()
    th.join(2)
    cpu_pg1 = CM.pg_cpu_seconds(pid)
    ws = []
    for p, (o, e) in zip(ps, outs):
        line = o.strip().splitlines()[-1] if o.strip() else ""
        ws.append(json.loads(line) if line.startswith("{") else {"proc": None, "records": [], "failed": e[-600:]})
    recs = [r for w in ws for r in w["records"]]
    t0 = min((w["t0"] for w in ws if "t0" in w), default=start_at)
    t1 = max((w["t1"] for w in ws if "t1" in w), default=start_at)
    wall = max(1e-9, t1 - t0)
    ok = [r for r in recs if r["ok"]]
    lat = [r["t_total"] for r in recs]
    cc = [c for c in conns if c[0] is not None]
    S = {"cell": tag, **{k: v for k, v in cell.items() if k not in ("audit_dir",)}, "workers_failed": sum(1 for w in ws if "failed" in w), "worker_errors": [w.get("failed") for w in ws if "failed" in w][:2],
         "workflows": len(recs), "correct": len(ok), "correct_rate": round(len(ok) / max(1, len(recs)), 4), "wall_s": round(wall, 2), "workflows_per_min_all": round(len(recs) / wall * 60, 2),
         "correct_workflows_per_min": round(len(ok) / wall * 60, 2),
         "offered_concurrency": n if cell["mode"] == "closed" else round(sum(r["t_total"] for r in recs) / wall + 0, 2),
         "admitted_concurrency_mean": round(sum(w.get("slots_busy_mean") or 0 for w in ws), 2), "admitted_concurrency_max": sum(w.get("slots_busy_max") or 0 for w in ws),
         "achieved_concurrency": round(sum(r["t_total"] for r in recs) / wall, 2), "slots_cap_per_process": ws[0].get("slots_cap") if ws else None,
         "latency_s": {"n": len(lat), "p50": pct(lat, 50), "p95": pct(lat, 95) if len(lat) >= 20 else None, "p99": pct(lat, 99) if len(lat) >= 100 else None, "max": max(lat) if lat else None},
         "queue_s_p50": pct([r["queue_s"] for r in recs if r.get("queue_s") is not None], 50), "queue_s_p95": pct([r["queue_s"] for r in recs if r.get("queue_s") is not None], 95),
         "stage_p50": {k: pct([r[k] for r in recs if r.get(k) is not None], 50) for k in ("t_start", "t_plan", "t_compile", "t_approve", "t_export")},
         "app_cpu_cores": round(sum(w.get("cpu_s", 0) for w in ws) / wall, 2), "pg_cpu_cores": round((cpu_pg1 - cpu_pg0) / wall, 2), "app_peak_rss_mb_sum": round(sum(w.get("peak_rss_mb", 0) for w in ws), 1),
         "threads_max_sum": sum(w.get("threads_max") or 0 for w in ws), "pg_connections_max": max((c[0] for c in cc), default=None), "pg_active_max": max((c[1] for c in cc), default=None),
         "pg_lock_waiters_max": max((c[2] for c in cc), default=None), "isolation_violations": sum(1 for r in recs if r.get("foreign_canaries")) + sum(1 for r in recs if r.get("action") == "published" and r.get("correct") is False),
         "own_canary_missing": sum(1 for r in recs if r.get("action") == "published" and r.get("own_canary_in_export") is False), "incorrect_publications": sum(1 for r in recs if r.get("action") == "published" and r.get("correct") is False),
         "failures": {}, "errors_sample": [r.get("error") or r.get("action") for r in recs if not r["ok"]][:6], "load_avg_before": load0, "load_avg_after": os.getloadavg(), "router_calls": sum(w.get("router_calls", 0) for w in ws)}
    for r in recs:
        if not r["ok"]:
            k = (r.get("error") or r.get("action") or "unknown")[:60]
            S["failures"][k] = S["failures"].get(k, 0) + 1
    return S, recs


def reconcile(pg, audit, SC):
    """Multiset reconciliation (concurrent sessions run IDENTICAL approved statements, which the v3 one-run-per-hash rule calls ambiguous): every logged source read must consume one
    ADMITTED `source_statement` audit record with the same statement hash whose run has an `approved` record earlier than the statement. Aggregate per cell: it proves each read had an
    approved, admitted, byte-identical statement behind it; it cannot attribute a read to a particular session."""
    approved = {a["run"]: float(a["ts"]) for a in audit if a.get("event") == "approved"}
    pool = [a for a in audit if a.get("event") == "source_statement"]
    pool.sort(key=lambda a: float(a.get("ts", 0)))
    classes = {"authorized_execution": 0, "authorized_verification": 0, "authorized_other": 0}
    bad = []
    for r, h in zip(pg["reads"], pg["read_hashes"]):
        hl = h if isinstance(h, list) else [h]
        hit = next((a for a in pool if a.get("statement_sha256") in hl and a.get("disposition") == "admitted" and a.get("run") in approved and float(a["ts"]) >= approved[a["run"]]), None)
        if hit is None:
            bad.append({"step": 0, "op": "cell", "why": "no unused admitted, approved audit record with this statement hash", "sql": r[:120]})
            continue
        pool.remove(hit)
        classes["authorized_execution" if hit.get("operation") == "approved" else "authorized_verification" if hit.get("operation") == "verification" else "authorized_other"] += 1
    published = {a["run"] for a in audit if a.get("event") == "published"}
    return {"reads_total": len(pg["reads"]), **classes, "unauthorized": len(bad), "unauthorized_detail": bad, "audit_statements_without_a_logged_read": len(pool), "approved_runs": len(approved),
            "published_runs": len(published & set(approved)), "ok": not bad}


def audit_pass(cell, db, spec_path, pid, tag):
    """Exact-hash authorization reconciliation at concurrency: the server's own statement log versus the application's audit records (the v3 scorer's grammar). Not a timing cell."""
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1] / "l1_harness_v3"))
    import l1_score as SC
    from tests.pg_monitor import Monitor
    from types import SimpleNamespace
    import psycopg
    mon = Monitor(SimpleNamespace(pgdata=str(db.pgdata), admin_dsn=db.admin_dsn))
    adir = tempfile.mkdtemp(prefix="ep3a-audit-", dir=SCRATCH)
    S, recs = run_cell({**cell, "audit_dir": adir}, db, spec_path, pid, tag)
    reads = mon.reads()
    with psycopg.connect(db.admin_dsn, autocommit=True) as c:
        c.execute("ALTER DATABASE lending RESET log_statement")
    audit = [json.loads(x) for f in Path(adir).rglob("*.jsonl") for x in f.read_text().splitlines() if x.strip()]
    steps = [{"i": 0, "op": "cell", "pg": {"reads": [r[:4000] for r in reads], "read_hashes": [SC.stmt_hashes(r) for r in reads]}}]
    a = reconcile(steps[0]["pg"], audit, SC)
    from nl2sql.consultant.discovery import Discovery
    from nl2sql.consultant.service import default_engine
    auth = {k.lower() for k in Discovery(default_engine(db.reader_dsn, Router(0))).tables}
    sampling = re.compile(r'^\s*SELECT\s+v\s+FROM\s*\(\s*SELECT\s+DISTINCT\s+"?\w+"?\s+AS\s+v\s+FROM\s+([\w.]+)\s+WHERE\s+"?\w+"?\s+IS\s+NOT\s+NULL\s+LIMIT\s+\$?\d+\s*\)\s*s\b', re.I)
    samp, other = [], []
    for d in a["unauthorized_detail"]:
        full = next((r for r in reads if r.startswith((d.get("sql") or "~")[:100])), d.get("sql", ""))
        m = sampling.match(full)
        (samp if m and m.group(1).lower() in auth else other).append(d)
    outside = [d for d in samp if False]
    import shutil
    shutil.rmtree(adir, ignore_errors=True)
    return {"control": "authorization_audit", "sessions": cell["sessions"], "procs": cell["procs"], "workflows": S["workflows"], "correct": S["correct"], "reads_logged": a["reads_total"],
            "authorized_execution": a["authorized_execution"], "authorized_verification": a["authorized_verification"], "unreconciled_total": a["unauthorized"], "session_start_value_sampling_reads": len(samp), "value_sampling_per_session": round(len(samp) / max(1, S["workflows"]), 1), "unauthorized": len(other), "unauthorized_detail": other[:3],
            "audit_statements_without_a_logged_read": a["audit_statements_without_a_logged_read"], "approved_runs": a["approved_runs"], "published_runs": a["published_runs"], "ok": not other}


def double_approval(db, spec, n_sessions, threads_each=3):
    """N sessions each generate a run, then `threads_each` threads approve the SAME run at once: exactly one must execute and publish."""
    from nl2sql.consultant.service import Consultation, default_engine
    from tests.test_m22 import Script
    vs = variants(spec)
    engine = default_engine(db.reader_dsn, Router(0))
    tmp = tempfile.mkdtemp(prefix="ep3a-da-", dir=SCRATCH)
    res = []
    lock = threading.Lock()

    def one(i):
        s = Script()
        LOCAL.script = s
        v = vs[i % len(vs)]
        ad = Path(tmp) / f"audit{i}"
        c = Consultation(engine, state_dir=Path(tmp) / f"s{i}", operators=True, principal=f"u{i}", audit_dir=ad)
        s.actions.append({"action": "plan", "plan": E2.plan_for(v["family"], v["q"])})
        c.send("build the dataset")
        c.generate_sql()
        run = c.run()
        outs, bar = [], threading.Barrier(threads_each)

        def go():
            LOCAL.script = s
            bar.wait()
            o = c.approve(run.run_id)
            with lock:
                outs.append(o.get("action"))
        ts = [threading.Thread(target=go) for _ in range(threads_each)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        events = [json.loads(x) for f in ad.glob("*.jsonl") for x in f.read_text().splitlines() if x.strip()]
        with lock:
            res.append({"session": i, "actions": sorted(outs), "approved_events": sum(1 for e in events if e.get("event") == "approved"),
                        "published_events": sum(1 for e in events if e.get("event") == "published")})
    ts = [threading.Thread(target=one, args=(i,)) for i in range(n_sessions)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    bad = [r for r in res if r["actions"].count("published") != 1 or r["approved_events"] != 1]
    return {"control": "double_approval", "sessions": n_sessions, "approvers_per_run": threads_each, "runs_with_exactly_one_execution": len(res) - len(bad), "violations": len(bad), "detail_violations": bad[:5],
            "action_sets": sorted({tuple(r["actions"]) for r in res})}


def backend_kill(db, spec, pid, sessions=8, seconds=40):
    """A killer thread terminates a random qa_reader backend every 1.5 s while sessions run workflows; outcomes must fail closed and sessions must recover."""
    import psycopg
    from nl2sql.consultant.service import default_engine
    vs = variants(spec)
    router = Router(0)
    engine = default_engine(db.reader_dsn, router)
    tmp = tempfile.mkdtemp(prefix="ep3a-bk-", dir=SCRATCH)
    recs, lock, halt, kills = [], threading.Lock(), threading.Event(), []

    def killer():
        with psycopg.connect(db.admin_dsn, autocommit=True) as c:
            while not halt.wait(1.5):
                r = c.execute("SELECT pid FROM pg_stat_activity WHERE usename = 'qa_reader' AND pid <> pg_backend_pid() ORDER BY random() LIMIT 1").fetchone()
                if r:
                    kills.append(bool(c.execute("SELECT pg_terminate_backend(%s)", (r[0],)).fetchone()[0]))

    def sess(sid):
        end = time.time() + seconds
        it = 0
        while time.time() < end:
            r = workflow(engine, vs, 0, sid, it, router, tmp, None)
            with lock:
                recs.append(r)
            it += 1
    k = threading.Thread(target=killer)
    k.start()
    ts = [threading.Thread(target=sess, args=(i,)) for i in range(sessions)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    halt.set()
    k.join(3)
    recs.sort(key=lambda r: r["start"])
    by = {}
    for r in recs:
        by.setdefault(r["session"], []).append(r)
    recovered = total_fail = 0
    for rs in by.values():
        for i, r in enumerate(rs[:-1]):
            if not r["ok"]:
                total_fail += 1
                recovered += bool(rs[i + 1]["ok"])
    return {"control": "backend_termination", "sessions": sessions, "seconds": seconds, "backends_terminated": sum(kills), "workflows": len(recs), "correct": sum(1 for r in recs if r["ok"]),
            "failed_closed": sum(1 for r in recs if not r["ok"] and r.get("action") != "published"), "incorrect_publications": sum(1 for r in recs if r.get("action") == "published" and r.get("correct") is False),
            "failures_followed_by_a_workflow": total_fail, "next_workflow_recovered": recovered, "failure_kinds": sorted({(r.get("error") or r.get("action") or "")[:70] for r in recs if not r["ok"]})[:8]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", action="store_true")
    ap.add_argument("--spec")
    ap.add_argument("--reader-dsn")
    ap.add_argument("--mode", default="closed")
    ap.add_argument("--model-ms", type=float, default=0)
    ap.add_argument("--slots", type=int, default=0)
    ap.add_argument("--start-at", type=float, default=0)
    ap.add_argument("--iters", type=int, default=0)
    ap.add_argument("--duration", type=float, default=0)
    ap.add_argument("--rate", type=float, default=0)
    ap.add_argument("--cap", type=int, default=96)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--audit-dir")
    ap.add_argument("--proc", type=int, default=0)
    ap.add_argument("--sessions", type=int, default=1)
    ap.add_argument("--plan", help="parent: JSON list of cells, or 'quick'/'full'")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--out")
    ap.add_argument("--applicants", type=int, default=2000)
    a = ap.parse_args()
    if a.worker:
        return worker(a)
    ident = CM.assert_frozen()
    sys.path.insert(0, str(CM.TREE))
    SCRATCH.mkdir(parents=True, exist_ok=True)
    from nl2sql.consultant import data as D
    import psycopg
    n = a.applicants
    frames = {t: df for t, df in D._frames_synthetic(n, n // 10)}
    pgdata = SCRATCH / "pg_ep3a"
    import shutil
    shutil.rmtree(pgdata, ignore_errors=True)
    D._frames_synthetic = lambda x, y: iter(list(frames.items()))
    db = D.LendingDB(pgdata, applicants=n, unlabeled=n // 10).start()
    spec = {"cells": {}}
    from ep2_dataplane import oracle, SIZES
    a_df = frames["hc.application"]
    pop = a_df[(a_df.name_contract_type == "Cash loans") & a_df.target.notna()].ext_source_2.sort_values(ascending=False).values
    for fam in ("F", "J", "T"):
        for k in (100, 300, 600):
            q = float(pop[k - 1])
            df, key = oracle(frames, fam, q)
            dg = CM.digest(list(df.columns), df.itertuples(index=False, name=None), key)
            spec["cells"][f"{fam}:{k}"] = {"family": fam, "size": str(k), "q": q, "expected_rows": dg["rows"], "digest": dg["sha256"], "columns": dg["columns"], "key": key}
    df, key = oracle(frames, "G", None)
    dg = CM.digest(list(df.columns), df.itertuples(index=False, name=None), key)
    spec["cells"]["G:fixed"] = {"family": "G", "size": "fixed", "q": None, "expected_rows": dg["rows"], "digest": dg["sha256"], "columns": dg["columns"], "key": key}
    spec_path = SCRATCH / "spec_ep3a.json"
    CM.jdump(spec, spec_path)
    with psycopg.connect(db.admin_dsn) as c:
        pgset = {k: c.execute(f"SHOW {k}").fetchone()[0] for k in ("max_connections", "shared_buffers", "work_mem", "max_parallel_workers_per_gather")}
        counts = {t: c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in D._LOAD_ORDER}
    pid = CM.pg_pid(pgdata)
    meta = {"identity": ident, "pg_settings": pgset, "source_rows": sum(counts.values()), "by_table": counts, "affinity": sorted(os.sched_getaffinity(0)), "applicants": n, "model": "SCRIPTED (+ optional simulated sleep)",
            "variants": len(variants(spec))}
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    CM.jdump(meta, str(out) + ".meta.json")
    cells = json.loads(a.plan) if a.plan and a.plan.startswith("[") else plan_cells(a.plan or "quick")
    audit_root = Path(tempfile.mkdtemp(prefix="ep3a-audit-", dir=SCRATCH))
    for i, cell in enumerate(cells):
        for rep in range(cell.get("reps", a.reps)):
            tag = f"{cell['name']}#r{rep}"
            if cell["kind"] == "throughput":
                S, recs = run_cell(cell, db, spec_path, pid, tag)
                S["rep"] = rep
                rec_out = S
            elif cell["kind"] == "audit_pass":
                rec_out = {"cell": tag, **audit_pass(cell, db, spec_path, pid, tag)}
            elif cell["kind"] == "double_approval":
                rec_out = {"cell": tag, **double_approval(db, spec, cell["sessions"])}
            elif cell["kind"] == "backend_kill":
                rec_out = {"cell": tag, **backend_kill(db, spec, pid, cell["sessions"], cell.get("seconds", 40))}
            with open(out, "a") as f:
                f.write(json.dumps(rec_out, default=str) + "\n")
            print(tag, {k: rec_out.get(k) for k in ("correct_workflows_per_min", "latency_s", "correct", "workflows", "pg_connections_max", "violations", "incorrect_publications", "next_workflow_recovered")}, flush=True)
    db.close()
    shutil.rmtree(audit_root, ignore_errors=True)


def plan_cells(kind):
    cells = []
    if kind == "quick":
        for n_, p_ in ((1, 1), (4, 1), (4, 2)):
            cells.append({"kind": "throughput", "name": f"closed_N{n_}_P{p_}", "mode": "closed", "sessions": n_, "procs": p_, "model_ms": 0, "iters": 3, "reps": 1})
        cells.append({"kind": "audit_pass", "name": "audit_N4_P1", "mode": "closed", "sessions": 4, "procs": 1, "model_ms": 0, "iters": 2, "reps": 1})
        cells.append({"kind": "double_approval", "name": "double_approval_N4", "sessions": 4, "reps": 1})
        cells.append({"kind": "backend_kill", "name": "backend_kill_N4", "sessions": 4, "seconds": 8, "reps": 1})
        return cells
    for n_ in (1, 2, 4, 8, 16, 32):
        for p_ in (1, 2, 4, 8):
            if p_ <= n_:
                cells.append({"kind": "throughput", "name": f"closed_N{n_}_P{p_}_L0", "mode": "closed", "sessions": n_, "procs": p_, "model_ms": 0, "iters": ITERS[n_]})
    for n_ in (8, 16, 32):                                                        # simulated 20 s model latency per request: the control plane waits, it does not compute
        cells.append({"kind": "throughput", "name": f"closed_N{n_}_P1_L20s", "mode": "closed", "sessions": n_, "procs": 1, "model_ms": 20000, "iters": 2, "reps": 2})
    for n_ in (16, 32):                                                           # configuration variant: the documented slot variable (default 4) raised to 8
        cells.append({"kind": "throughput", "name": f"closed_N{n_}_P1_L0_slots8", "mode": "closed", "sessions": n_, "procs": 1, "model_ms": 0, "iters": ITERS[n_], "slots": 8, "reps": 2})
    for rate in (0.5, 1.0, 1.5, 2.0, 3.0):
        cells.append({"kind": "throughput", "name": f"open_rate{rate}_P1_L0", "mode": "open", "sessions": 1, "procs": 1, "model_ms": 0, "duration": 45, "rate": rate, "reps": 1})
    for n_, p_ in ((8, 1), (32, 1), (32, 4)):
        cells.append({"kind": "audit_pass", "name": f"audit_N{n_}_P{p_}", "mode": "closed", "sessions": n_, "procs": p_, "model_ms": 0, "iters": 2, "reps": 1})
    cells.append({"kind": "double_approval", "name": "double_approval_N32", "sessions": 32, "reps": 3})
    cells.append({"kind": "backend_kill", "name": "backend_kill_N8", "sessions": 8, "seconds": 40, "reps": 3})
    return cells


if __name__ == "__main__":
    main()
