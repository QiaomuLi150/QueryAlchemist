"""Starts the v2 consultation application as a SERVED process (python -m streamlit run app/consultation_app.py) with no model endpoint, waits for its health endpoint, drives it with a
headless browser (a cold session, then a warm one), records timings, memory, listening sockets and logs, then stops only the process it started and checks for leftovers.
usage (application interpreter): serve_probe.py LABEL RUN_TMP [--no-browser]     env: SUBJECT, R, PWPY (interpreter that has playwright), PROBE_TIMEOUT_MS"""
import json, os, signal, socket, subprocess, sys, time, urllib.request
from pathlib import Path
import psutil

label, run_tmp = sys.argv[1], sys.argv[2]
browser = "--no-browser" not in sys.argv
SUBJECT, R, PWPY = os.environ["SUBJECT"], os.environ["R"], os.environ["PWPY"]
OUT = Path(R) / "receipts/startup" / label
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "net").mkdir(exist_ok=True)
Path(run_tmp).mkdir(parents=True, exist_ok=True)

def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

def mine(tmp):
    """PostgreSQL server processes whose command line names this run's private temporary root (-D <tmp>/...): the ones this run started. Nothing else is matched."""
    out = []
    for p in psutil.process_iter(["pid", "ppid", "name", "cmdline", "memory_info", "create_time"]):
        try:
            cl = p.info["cmdline"] or []
            if (p.info["name"] or "").startswith("postgres") and any(a.startswith(tmp + "/") for a in cl):
                out.append(p)
        except psutil.Error:
            pass
    return out

def du_mb(path):
    tot = 0
    for dp, dn, fn in os.walk(path):
        for f in fn:
            try: tot += os.lstat(os.path.join(dp, f)).st_size
            except OSError: pass
    return round(tot / 2**20, 1)

env = {k: v for k, v in os.environ.items() if not k.startswith(("NL2SQL", "QA_", "STREAMLIT", "PG"))}
env.update(HOME=os.environ["P0"] + "/home", TMPDIR=run_tmp, PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1", PYTHONPATH=f"{SUBJECT}:{R}/receipts/tools", NET_AUDIT_DIR=str(OUT / "net"))
port = free_port()
cmd = [sys.executable, "-m", "streamlit", "run", "app/consultation_app.py", "--server.headless", "true", "--server.port", str(port), "--browser.gatherUsageStats", "false"]
rec = {"label": label, "command": f"cd {SUBJECT} && {' '.join(cmd)}", "env_overrides": {k: env[k] for k in ("HOME", "TMPDIR", "PYTHONPATH", "NET_AUDIT_DIR", "PYTHONDONTWRITEBYTECODE", "PYTHONNOUSERSITE")},
       "model_endpoint_env_present": any(k.startswith("NL2SQL") for k in env), "run_tmp": run_tmp, "run_tmp_length": len(run_tmp), "port": port,
       "commit": subprocess.run(["git", "-C", SUBJECT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
       "before": {"processes_mentioning_run_tmp": len(mine(run_tmp)), "entries_in_run_tmp": sorted(os.listdir(run_tmp))}}
log = open(OUT / "server.log", "w")
t_launch = time.monotonic(); rec["launched_at_utc"] = time.strftime("%FT%TZ", time.gmtime())
srv = subprocess.Popen(cmd, cwd=SUBJECT, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
rec["server_pid"] = srv.pid
health = None
while time.monotonic() - t_launch < 120:
    if srv.poll() is not None:
        break
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=2) as r:
            health = (r.status, r.read().decode().strip()); break
    except Exception:
        time.sleep(0.1)
rec["health"] = {"status_and_body": health, "seconds_from_launch": round(time.monotonic() - t_launch, 3) if health else None, "server_exited_early": srv.poll()}
url = f"http://127.0.0.1:{port}/"
def rss():
    tot, rows = 0, []
    try:
        sp = psutil.Process(srv.pid)
        procs = [sp] + sp.children(recursive=True) + [p for p in mine(run_tmp) if p.pid != srv.pid]
    except psutil.Error:
        procs = mine(run_tmp)
    seen = set()
    for p in procs:
        if p.pid in seen: continue
        seen.add(p.pid)
        try:
            m = p.memory_info().rss; tot += m; rows.append({"pid": p.pid, "name": p.name(), "rss_mb": round(m / 2**20, 1)})
        except psutil.Error:
            pass
    return {"total_rss_mb": round(tot / 2**20, 1), "processes": rows}
rec["rss_before_first_session"] = rss()
if health and browser:
    for lab in ("cold_session", "warm_session"):
        t0 = time.monotonic()
        r = subprocess.run([PWPY, f"{R}/receipts/tools/browser_probe.py", url, str(OUT), lab], capture_output=True, text=True, timeout=900,
                           env={**os.environ, "PLAYWRIGHT_BROWSERS_PATH": os.path.expanduser("~/.cache/ms-playwright"), "PW_CHROMIUM_EXE": os.environ.get("PW_CHROMIUM_EXE", "")})
        rec[lab] = {"wall_s": round(time.monotonic() - t0, 3), "returncode": r.returncode, "stderr_tail": r.stderr[-400:]}
        try:
            rec[lab]["probe"] = json.loads((OUT / f"{lab}_browser.json").read_text())
        except Exception as e:
            rec[lab]["probe_error"] = str(e)
        rec["rss_after_" + lab] = rss()
try:
    rec["listening"] = sorted({f"{c.laddr.ip}:{c.laddr.port}" for c in psutil.Process(srv.pid).net_connections(kind="inet") if c.status == "LISTEN"})
except psutil.Error as e:
    rec["listening"] = f"unavailable: {e}"
rec["postgres_processes_during_run"] = [{"pid": p.pid, "ppid": p.info["ppid"], "cmd": " ".join(p.info["cmdline"] or [])[:200]} for p in mine(run_tmp) if p.pid != srv.pid and "postgres" in (p.info["name"] or "")]
# stop only what this script started
t_stop = time.monotonic(); forced = False
if srv.poll() is None:
    srv.send_signal(signal.SIGTERM)
    try:
        srv.wait(timeout=30)
    except subprocess.TimeoutExpired:
        forced = True; srv.kill(); srv.wait(timeout=10)
rec["stop"] = {"signal": "SIGTERM", "exit_code": srv.returncode, "seconds": round(time.monotonic() - t_stop, 3), "had_to_kill": forced}
time.sleep(2)
left = [p for p in mine(run_tmp)]
new = sorted(set(os.listdir(run_tmp)) - set(rec["before"]["entries_in_run_tmp"]))
rec["after"] = {"postgres_processes_of_this_run_still_alive": [{"pid": p.pid, "name": p.info["name"], "cmd": " ".join(p.info["cmdline"] or [])[:160]} for p in left], "entries_in_run_tmp": sorted(os.listdir(run_tmp)),
                "entries_left_behind_by_this_run": {n: du_mb(os.path.join(run_tmp, n)) for n in new}}
orphans_killed = []
for p in left:                                  # only processes whose command line names this run's private temp root: postgres started by this run
    try:
        p.terminate(); p.wait(timeout=20); orphans_killed.append(p.pid)
    except psutil.Error:
        try: p.kill(); orphans_killed.append(p.pid)
        except psutil.Error: pass
rec["after"]["orphans_terminated_by_this_script"] = orphans_killed
rec["after"]["clean_shutdown_of_processes"] = not left
rec["after"]["temporary_directories_left_behind"] = bool(new)
log.close()
rec["server_log_tail"] = (OUT / "server.log").read_text()[-1500:]
(OUT / "serve_probe.json").write_text(json.dumps(rec, indent=1, default=str))
print(json.dumps({k: rec[k] for k in ("health", "stop", "after") if k in rec}, indent=1, default=str)[:3000])
