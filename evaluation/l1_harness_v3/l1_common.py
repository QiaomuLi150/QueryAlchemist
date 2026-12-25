"""L1 harness, shared parts (NOT application code): runtime binding, the hard-ceiling resource ledger and per-call meter around the REAL model client, provider-request log, server-log reconciliation, synthetic database.
Import order matters: bind_arm() must run before any acceptance module is imported (they put their own worktree first on sys.path)."""
import fcntl, hashlib, json, os, random, re, subprocess, sys, time
from pathlib import Path

ACC = str(__import__("pathlib").Path(__file__).resolve().parents[2] / "evaluation" / "acceptance_not_included")
EXPECT = {"V1": "fed5583b93aca15b74c2bad5f0b949f2e6ea32e9", "V11": "5216da8a402e5154418743fea29fb93ac8f121f8", "V121": "fdd33505765ec67db6b374878a905a2c0ecc652a"}
EXPECT_TREE = {"V121": "0a085e218747e17550e14f427d3ad5328d79f666"}          # nl2sql runtime tree of the frozen V1.2.1 candidate (tree of the whole commit: 2c4ffc4ef22ca88314dc1454cf1036a87e164197)
ARM_PATHS = {"V121": str(__import__("pathlib").Path(__file__).resolve().parents[2])}
sha = lambda b: hashlib.sha256(b if isinstance(b, bytes) else b.encode()).hexdigest()

def bind_arm(arm, arm_path):
    sys.path.insert(0, arm_path)
    import nl2sql, nl2sql.consultant.service, nl2sql.qa.engine, tests.test_m22  # noqa: F401
    sys.path.append(ACC)
    real = os.path.realpath(os.path.dirname(os.path.dirname(nl2sql.__file__)))
    assert real == os.path.realpath(arm_path), f"runtime bound to {real}, expected {arm_path}"
    commit = subprocess.run(["git", "-C", arm_path, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", arm_path, "status", "--short", "--", "nl2sql", "app"], capture_output=True, text=True).stdout.strip()
    assert commit == EXPECT[arm], f"{arm} must be {EXPECT[arm]}, found {commit}"
    assert not dirty, f"runtime tree dirty: {dirty}"
    tree = subprocess.run(["git", "-C", arm_path, "rev-parse", "HEAD:nl2sql"], capture_output=True, text=True).stdout.strip()
    if arm in EXPECT_TREE: assert tree == EXPECT_TREE[arm], f"{arm} runtime tree must be {EXPECT_TREE[arm]}, found {tree}"
    return {"arm": arm, "path": real, "commit": commit, "runtime_tree_nl2sql": tree, "app_tree": subprocess.run(["git", "-C", arm_path, "rev-parse", "HEAD:app"], capture_output=True, text=True).stdout.strip()}

class Ledger:
    """Append-only, locked, with HARD ceilings checked before every call: stops the run (LedgerStop) instead of exceeding."""
    def __init__(self, path, ceilings, phase):
        self.path, self.c, self.phase = Path(path), ceilings, phase
        self.cons = None                        # per-consultation (per evaluated arm) limits: {"calls", "seconds", "base": totals at its start}
        self.path.parent.mkdir(parents=True, exist_ok=True); self.path.touch()
    def totals(self):
        t = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "seconds": 0.0, "failed_calls": 0}
        for l in open(self.path):
            r = json.loads(l)
            if r.get("kind") == "chat" and r.get("phase") == self.phase:
                t["calls"] += 1; t["prompt_tokens"] += r.get("prompt_tokens", 0); t["completion_tokens"] += r.get("completion_tokens", 0); t["seconds"] += r.get("seconds", 0); t["failed_calls"] += (r.get("status") != "ok")
        return t
    def guard(self, local_prompt_tokens):
        t = self.totals()
        if self.cons and (t["calls"] - self.cons["base"]["calls"] + 1 > self.cons["calls"] or t["seconds"] - self.cons["base"]["seconds"] > self.cons["seconds"]):
            raise LedgerStop(f"per-consultation ceiling reached: {t} vs {self.cons}")
        if t["calls"] + 1 > self.c["calls"] or t["prompt_tokens"] + local_prompt_tokens > self.c["prompt_tokens"] or t["completion_tokens"] + 1 > self.c["completion_tokens"] or t["seconds"] > self.c["seconds"]:
            raise LedgerStop(f"ceiling reached: {t} vs {self.c}")
    def write(self, **row):
        with open(self.path, "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX); f.write(json.dumps({"t": time.strftime("%F %T", time.gmtime()), "phase": self.phase, **row}) + "\n"); f.flush(); os.fsync(f.fileno()); fcntl.flock(f, fcntl.LOCK_UN)

class LedgerStop(BaseException):
    """Not an Exception: no application layer may absorb it."""

class CriticalStop(BaseException):
    pass

class Provider:
    """Everything that touches the model server goes through here: one record per request, reconciled with the server's own access log; critical stops."""
    def __init__(self, ledger, server_pid=None, server_log=None):
        self.led, self.pid, self.log = ledger, server_pid, Path(server_log) if server_log else None
        self.traj = "-"; self.arm = "-"
    def alive(self): return self.pid is None or os.path.exists(f"/proc/{self.pid}")
    def rss_mb(self):
        try:
            return round(int(next(l for l in open(f"/proc/{self.pid}/status") if l.startswith("VmRSS:")).split()[1]) / 1024) if self.pid else None
        except (OSError, StopIteration): return None
    RSS_STOP_MB = 100_000                      # critical stop: the server's own resident memory (compiled grammars are cached in RAM; offline estimate 783 MB per distinct 26.7 KB schema)
    def log_size(self): return self.log.stat().st_size if self.log else None
    def new_access_lines(self, off):
        if not self.log: return None
        time.sleep(1.0); txt = self.log.read_bytes()[off:].decode("utf-8", "replace")
        return [l for l in txt.splitlines() if re.search(r'"(GET|POST) /', l)], txt
    def install(self, LLMChat, local_count=None):
        orig, me = LLMChat.__call__, self
        def metered(chat, messages, schema=None):
            lp = local_count(messages, schema) if local_count else 0
            me.led.guard(lp)
            if not me.alive(): raise CriticalStop("server process is gone before the call")
            off = me.log_size(); t0 = time.time(); err = None; out = None
            try: out = orig(chat, messages, schema)
            except BaseException as e: err = e
            dt = time.time() - t0; u = getattr(chat, "last_usage", None) or {}
            lines = me.new_access_lines(off) if off is not None else None
            row = dict(kind="chat", arm=me.arm, traj=me.traj, status="ok" if err is None else type(err).__name__, error=None if err is None else str(err)[:300], seconds=round(dt, 3), prompt_tokens=u.get("prompt_tokens", 0),
                       completion_tokens=u.get("completion_tokens", 0), local_prompt_tokens=lp, has_schema=schema is not None, messages_sha256=sha(json.dumps(messages, sort_keys=True)), server_access_lines=None if lines is None else len(lines[0]), server_alive=me.alive(), server_rss_mb=me.rss_mb())
            me.led.write(**row)
            if lp and os.environ.get("L1_PARITY", "on") != "off" and abs(row["prompt_tokens"] - lp) > max(8, 0.02 * lp):      # critical stop of the packet: exact local count and provider usage must agree within 2%
                raise CriticalStop(f"provider prompt tokens {row['prompt_tokens']} differ from the exact local count {lp} by more than 2%")
            if (row["server_rss_mb"] or 0) > me.RSS_STOP_MB: raise CriticalStop(f"server resident memory {row['server_rss_mb']} MB above {me.RSS_STOP_MB}")
            if lines is not None and len(lines[0]) != 1: raise CriticalStop(f"{len(lines[0])} server access-log lines for one chat call (foreign workload or accounting inconsistency)")
            if lines is not None and re.search(r"Traceback|EngineCore.*(died|dead)|CUDA out of memory", lines[1]): raise CriticalStop("server error text appeared in its log")
            if not me.alive(): raise CriticalStop("server process died during the call")
            if err is not None: raise err
            return out
        LLMChat.__call__ = metered

def build_db(tmp, applicants, total_tables, seed=20261221):
    from acceptance.e1_catalog import generate_catalog, public
    from acceptance.e1_default_path import create_tables
    from nl2sql.consultant.data import LendingDB
    db = LendingDB(Path(tmp) / "pg", applicants=applicants, unlabeled=applicants // 10).start()
    extra = max(0, total_tables - 10)
    if extra:
        cat = public(generate_catalog(extra, seed)); random.Random(seed).shuffle(cat); create_tables(db.admin_dsn, cat[:extra], None)
    return db
