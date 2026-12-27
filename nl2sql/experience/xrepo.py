"""Verified-experience repository (recovered from M8-B, `nl2sql/xrepo.py`, commit eba2f18 and its later revisions in the private development history).

Adapted, not rewritten: the repository logic, states, signing, admission policy, scopes, tombstones and audit are unchanged. Only the couplings to the old application were cut:
the control-plane `effects` hook (so the repository runs without the M9-I control plane), the old consultation state directory (the path now comes from `set_path()` or QA_XREPO),
and the old feedback-learning module. What an "experience" stores here is a confirmed analytical specification, its approved SQL, the evidence for it and the catalogue revision it
was admitted under; never result rows. See nl2sql/experience/service.py for how the consultation uses it.
"""
from __future__ import annotations

import hashlib
import hmac
import errno
import fcntl
import json
import math
import os
import re
import secrets
import sqlite3
import threading
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

POLICY_V = 1
STATES = ("REJECTED", "INSUFFICIENT", "CANDIDATE", "VERIFIED_CANDIDATE", "CACHE_ADMITTED", "STALE", "REVOKED")
_EXTERNAL = ("BENCHMARK_VERIFIED", "COUNTEREXAMPLE_CHECKED", "USER_CONFIRMED")
_VOLATILE_SQL = re.compile(r"\b(now|current_date|current_timestamp|current_time|localtimestamp|localtime|clock_timestamp|statement_timestamp|transaction_timestamp|random|setseed|current_setting|pg_)\w*\s*(\(|\b)", re.I)
MAX_ROWS = 200_000

_local = threading.local()
_wlock = threading.Lock()
_init_done: set[str] = set()



class _NoEffects:
    """Stand-in for the M9-I control-plane effects registry: no managed deployment, so no managed trust or cache scope."""

    @staticmethod
    def get():
        return None


ACTIVE = _NoEffects()
_PATH: list = [None]


def set_path(p) -> None:
    """Where the repository lives (a file; its directory also holds the signing key). Closes any open connection."""
    close()
    _PATH[0] = Path(p) if p else None


class XRepoError(Exception):
    pass


def _default_path() -> Path:
    if _PATH[0] is not None:
        return _PATH[0]
    env = os.environ.get("QA_XREPO")
    if env:
        return Path(env)
    return Path.home() / ".queryalchemist" / "experience" / "xrepo.sqlite"


def path() -> Path:
    return _default_path()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS experience(
  id TEXT PRIMARY KEY, version INTEGER NOT NULL, principal TEXT NOT NULL, scope TEXT NOT NULL, session_id TEXT, state TEXT NOT NULL,
  request TEXT, exact_key TEXT, family_key TEXT, schema_sha TEXT, policy_v INTEGER, sql_sha TEXT, sql_text TEXT, plan_json TEXT, fields_json TEXT, template_json TEXT,
  evidence_json TEXT, limitations_json TEXT, artifact_ref TEXT, record_ref TEXT, search_text TEXT, origin TEXT, turns INTEGER, volatile INTEGER DEFAULT 0,
  created REAL, updated REAL, last_used REAL, reuse_count INTEGER DEFAULT 0, collected_count INTEGER DEFAULT 1, sig TEXT);
CREATE INDEX IF NOT EXISTS ix_exact ON experience(exact_key);
CREATE INDEX IF NOT EXISTS ix_pstate ON experience(principal, state);
CREATE INDEX IF NOT EXISTS ix_family ON experience(family_key);
CREATE INDEX IF NOT EXISTS ix_artifact ON experience(artifact_ref);
CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY AUTOINCREMENT, exp_id TEXT, ts REAL, event TEXT, from_state TEXT, to_state TEXT, actor TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS artifact_tombstone(artifact_id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS collection_receipt(operation_id TEXT PRIMARY KEY, exp_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tombstone(exp_id TEXT PRIMARY KEY, ts REAL, reason TEXT);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
INSERT OR IGNORE INTO meta VALUES('epoch','0');
"""


BOOTSTRAP_SECONDS = 3
BUSY_MS = 3000
_STORAGE_REVISION = 2


@contextmanager
def _bootstrap_lock(path):
    deadline = time.monotonic() + BOOTSTRAP_SECONDS
    with open(path + ".init.lock", "ab") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                if time.monotonic() >= deadline:
                    raise sqlite3.OperationalError("experience repository startup lock timed out") from exc
                time.sleep(0.025)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _conn() -> sqlite3.Connection:

    p = str(path())
    c = getattr(_local, "conn", None)
    if c is not None and getattr(_local, "path", None) == p:
        return c
    if c is not None:
        c.close()
        _local.conn = None
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(p, timeout=BUSY_MS / 1000, isolation_level=None, check_same_thread=False)
    try:
        c.row_factory = sqlite3.Row
        c.execute(f"PRAGMA busy_timeout={BUSY_MS}")
        if c.execute("PRAGMA user_version").fetchone()[0] < _STORAGE_REVISION:
            with _bootstrap_lock(p):
                if c.execute("PRAGMA user_version").fetchone()[0] < _STORAGE_REVISION:
                    if c.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                        if c.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                            raise sqlite3.OperationalError("experience repository requires SQLite WAL")
                    c.executescript(_SCHEMA)
                    c.execute(f"PRAGMA user_version={_STORAGE_REVISION}")
        managed = ACTIVE.get()
        c.execute("PRAGMA synchronous=FULL" if managed is not None and managed.trust is not None
                  else "PRAGMA synchronous=NORMAL")
    except Exception:
        c.close()
        raise
    _local.conn, _local.path = c, p
    return c


@contextmanager
def publication_fence():
    """Serialize a short control-plane publication check with SQLite revocations."""
    c = _conn()
    with _wlock:
        c.execute("BEGIN IMMEDIATE")
        try:
            yield
        finally:
            c.execute("ROLLBACK")


def close() -> None:
    c = getattr(_local, "conn", None)
    if c is not None:
        c.close()
    _local.conn = None; _local.path = None


def _key() -> bytes:
    env = os.environ.get("QA_XREPO_KEY")
    if env:
        return env.encode()
    kp = path().parent / ".xrepo.key"
    if not kp.exists():
        kp.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=kp.parent, prefix=".xrepo-key-") as tmp:
            tmp.write(secrets.token_hex(32).encode())
            tmp.flush()
            os.fsync(tmp.fileno())
            try:
                os.link(tmp.name, kp)
            except FileExistsError:
                pass
    value = kp.read_bytes().strip()
    if not value:
        raise XRepoError("experience signing key is empty")
    return value


_KEYCACHE: dict[str, bytes] = {}


def _hkey() -> bytes:
    if (effects := ACTIVE.get()) is not None and effects.trust is not None:
        return effects.trust.key
    p = str(path())
    if p not in _KEYCACHE or os.environ.get("QA_XREPO_KEY"):
        _KEYCACHE[p] = _key()
    return _KEYCACHE[p]


_SIGNED = ("id", "principal", "scope", "exact_key", "family_key", "schema_sha", "policy_v", "sql_sha", "sql_text", "plan_json", "fields_json", "template_json", "evidence_json", "request", "volatile", "turns")


def _sign(d: dict) -> str:
    blob = json.dumps({k: d.get(k) for k in _SIGNED}, sort_keys=True, default=str)
    return hmac.new(_hkey(), blob.encode(), hashlib.sha256).hexdigest()


def _bump(c) -> None:
    c.execute("UPDATE meta SET v=CAST(v AS INTEGER)+1 WHERE k='epoch'")


def epoch() -> int:
    return int(_conn().execute("SELECT v FROM meta WHERE k='epoch'").fetchone()[0])


def _audit(c, exp_id, event, frm, to, actor, detail=None) -> None:
    c.execute("INSERT INTO audit(exp_id,ts,event,from_state,to_state,actor,detail) VALUES(?,?,?,?,?,?,?)", (exp_id, time.time(), event, frm, to, actor, json.dumps(detail, default=str)[:800] if detail is not None else None))


# ---------------------------------------------------------------------------------------------- policy
def sql_ok(sql: str) -> tuple[bool, str]:
    """Deterministic structural eligibility of the SQL itself: parses, a single read-only SELECT, no volatile functions."""
    import sqlglot
    from sqlglot import exp
    try:
        t = sqlglot.parse(sql.rstrip(";"), read="postgres")
    except Exception as e:
        return False, f"unparsable ({type(e).__name__})"
    if len(t) != 1 or t[0] is None:
        return False, "not a single statement"
    if not isinstance(t[0], (exp.Select, exp.Union, exp.With)) and not t[0].find(exp.Select):
        return False, "not a SELECT"
    if t[0].find(exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Command):
        return False, "contains a write/DDL construct"
    if t[0].find(exp.CurrentDate, exp.CurrentTimestamp, exp.CurrentTime, exp.Rand) or _VOLATILE_SQL.search(sql):
        return False, "time- or session-dependent function"
    return True, ""


def evidence_levels(ev: list[dict]) -> set[str]:
    return {e.get("level") for e in ev}


def tier(row: dict, ev: list[dict], plan: dict | None) -> tuple[str, list[str]]:
    """Admission-independent tier from the signed evidence (never from the stored state)."""
    lv = evidence_levels(ev)
    if "REJECTED" in lv:
        return "REJECTED", [x.get("source", "") for x in ev if x.get("level") == "REJECTED"][:3]
    if "EXECUTED" not in lv or "STRUCTURALLY_CHECKED" not in lv:
        return "INSUFFICIENT", ["not executed successfully" if "EXECUTED" not in lv else "structural checks not satisfied"]
    sem = (plan or {}).get("semantics") or {}
    if sem.get("status", "COMPLETE") != "COMPLETE":
        return "INSUFFICIENT", ["semantic snapshot INCOMPLETE: " + ",".join(sem.get("missing") or [])[:80]]
    if lv & set(_EXTERNAL):
        return "VERIFIED_CANDIDATE", []
    return "CANDIDATE", ["no independent verification"]


def admission_checks(row: dict, current_schema_sha: str | None, *, for_shared: bool = False) -> list[str]:
    """Return the list of FAILED admission conditions (empty = may be CACHE_ADMITTED / is still eligible). Pure function of the signed row + the current metadata revision."""
    bad: list[str] = []
    try:
        plan = json.loads(row["plan_json"] or "null") or {}
        ev = json.loads(row["evidence_json"] or "[]")
    except Exception:
        return ["unreadable record"]
    t, why = tier(row, ev, plan)
    if t not in ("VERIFIED_CANDIDATE",):
        bad.append(f"tier {t}" + (f" ({'; '.join(why)})" if why else ""))
    ext = [e for e in ev if e.get("level") in _EXTERNAL]
    own = [e for e in ext if e["level"] != "USER_CONFIRMED" or (e.get("detail") or {}).get("principal") == row["principal"]]
    if not own:
        bad.append("no independent evidence attributable to the owner")
    if for_shared and not [e for e in ext if e["level"] in ("BENCHMARK_VERIFIED", "COUNTEREXAMPLE_CHECKED")]:
        bad.append("shared scope needs benchmark/counterexample evidence")
    if plan.get("unverified_essential"):
        bad.append("unverified essential information")
    if row.get("volatile"):
        bad.append("relative-time or volatile request")
    ok, why2 = sql_ok(row["sql_text"] or "")
    if not ok:
        bad.append("sql: " + why2)
    if hashlib.sha1((row["sql_text"] or "").encode()).hexdigest()[:12] != row["sql_sha"]:
        bad.append("sql hash mismatch")
    if not current_schema_sha or row["schema_sha"] != current_schema_sha:
        bad.append("metadata revision differs or is unknown")
    if row["policy_v"] != POLICY_V:
        bad.append("cache-policy version differs")
    return bad


def _row(r) -> dict:
    return dict(r) if r is not None else {}


def integrity_ok(row: dict) -> bool:
    return bool(row) and hmac.compare_digest(row.get("sig") or "", _sign(row))


# ---------------------------------------------------------------------------------------------- writes
def _eid(principal: str, canon: str, sql_sha: str, schema_sha: str | None) -> str:
    return "X" + hashlib.sha1(json.dumps([principal, canon, sql_sha, schema_sha, POLICY_V]).encode()).hexdigest()[:14]


def collect(*, principal: str, session_id: str, request: str, canon: str, plan: dict, sql: str, evidence: list[dict], fields: dict, exact_key: str | None, family_key: str,
            template: dict | None, artifact_ref: str | None, record_ref: str | None, turns: int, schema_sha: str | None, origin: str = "application", volatile: bool = False,
            search_text: str = "", scope: str = "private", operation_id: str | None = None) -> dict:
    """COLLECT: idempotent by content (the same principal, request, SQL and metadata revision is ONE experience; repeats only add to the counters and merge evidence).
    A deleted experience can never be re-introduced by a stale writer (tombstone). Returns {"id","state","created"}."""
    if scope not in ("session", "private"):
        raise XRepoError("only session/private scopes can be collected; shared needs publish()")
    sql_sha = hashlib.sha1((sql or "").encode()).hexdigest()[:12]
    eid = _eid(principal, canon, sql_sha, schema_sha)
    now = time.time()
    c = _conn()
    with _wlock:
        c.execute("BEGIN IMMEDIATE")
        try:
            if (c.execute("SELECT 1 FROM tombstone WHERE exp_id=?", (eid,)).fetchone()
                    or (artifact_ref and c.execute("SELECT 1 FROM artifact_tombstone WHERE artifact_id=?",
                                                  (artifact_ref,)).fetchone())):
                c.execute("ROLLBACK"); return {"id": eid, "state": "DELETED", "created": False}
            cur = c.execute("SELECT * FROM experience WHERE id=?", (eid,)).fetchone()
            if operation_id:
                receipt = c.execute("SELECT exp_id FROM collection_receipt WHERE operation_id=?",
                                    (operation_id,)).fetchone()
                if receipt:
                    c.execute("ROLLBACK")
                    if receipt["exp_id"] != eid:
                        raise XRepoError("outbox operation has different experience content")
                    return {"id": eid, "state": cur["state"] if cur else "DELETED", "created": False}
                c.execute("INSERT INTO collection_receipt VALUES (?, ?)", (operation_id, eid))
            if cur is not None:
                d = _row(cur)
                effects = ACTIVE.get()
                if effects is not None and effects.trust is not None and not integrity_ok(d):
                    raise XRepoError("invalid existing experience integrity")
                ev = json.loads(d["evidence_json"] or "[]")
                have = {(e["level"], e.get("source")) for e in ev}
                for e in evidence:
                    if (e["level"], e.get("source")) not in have:
                        ev.append(e); have.add((e["level"], e.get("source")))
                d["evidence_json"] = json.dumps(ev, sort_keys=True, default=str)
                d["version"] += 1; d["updated"] = now; d["collected_count"] += 1
                d["sig"] = _sign(d)
                c.execute("UPDATE experience SET version=?, evidence_json=?, updated=?, collected_count=?, sig=? WHERE id=?", (d["version"], d["evidence_json"], now, d["collected_count"], d["sig"], eid))
                _audit(c, eid, "recollected", d["state"], d["state"], "runtime", {"version": d["version"]}); _bump(c); c.execute("COMMIT")
                return {"id": eid, "state": d["state"], "created": False}
            d = {"id": eid, "version": 1, "principal": principal, "scope": scope, "session_id": session_id, "request": request, "exact_key": exact_key, "family_key": family_key, "schema_sha": schema_sha,
                 "policy_v": POLICY_V, "sql_sha": sql_sha, "sql_text": sql, "plan_json": json.dumps(plan, sort_keys=True, default=str), "fields_json": json.dumps(fields, sort_keys=True, default=str),
                 "template_json": json.dumps(template, sort_keys=True, default=str) if template else None, "evidence_json": json.dumps(evidence, sort_keys=True, default=str),
                 "limitations_json": json.dumps((plan.get("limitations") or [])[:5], default=str), "artifact_ref": artifact_ref, "record_ref": record_ref, "search_text": search_text, "origin": origin,
                 "turns": turns, "volatile": int(volatile), "created": now, "updated": now, "last_used": None, "reuse_count": 0, "collected_count": 1}
            t, why = tier(d, evidence, plan)
            d["state"] = t
            d["sig"] = _sign(d)
            cols = list(d)
            c.execute(f"INSERT INTO experience({','.join(cols)}) VALUES({','.join('?' * len(cols))})", [d[k] for k in cols])
            _audit(c, eid, "collected", None, t, "runtime", {"why": why, "origin": origin}); _bump(c); c.execute("COMMIT")
            return {"id": eid, "state": t, "created": True}
        except Exception:
            try: c.execute("ROLLBACK")
            except Exception: pass
            raise


def attach_evidence(eid: str, level: str, source: str, detail: dict | None, *, actor: str, current_schema_sha: str | None, auto_admit: bool = True, _trusted_context=None) -> dict:
    """Add one evidence item (re-signs the record). BENCHMARK_VERIFIED / COUNTEREXAMPLE_CHECKED may be attached ONLY by an evaluation harness (QA_EVAL_HARNESS=1); the runtime attaches USER_CONFIRMED
    (scoped to the confirming principal). Auto-admission applies the admission policy immediately after a successful attach."""
    effects = ACTIVE.get()
    if level in ("BENCHMARK_VERIFIED", "COUNTEREXAMPLE_CHECKED"):
        managed = effects is not None and effects.trust is not None
        authorized = (_trusted_context is effects.trust and source == "independent_required_output") if managed else os.environ.get("QA_EVAL_HARNESS") == "1"
        if not authorized:
            raise XRepoError("verification evidence requires an offline authority")
    if level not in ("BENCHMARK_VERIFIED", "COUNTEREXAMPLE_CHECKED", "USER_CONFIRMED", "REJECTED"):
        raise XRepoError(f"evidence level {level} cannot be attached")
    c = _conn()
    with _wlock:
        c.execute("BEGIN IMMEDIATE")
        try:
            r = c.execute("SELECT * FROM experience WHERE id=?", (eid,)).fetchone()
            if r is None:
                c.execute("ROLLBACK"); raise XRepoError("unknown experience")
            d = _row(r)
            if not integrity_ok(d):
                c.execute("ROLLBACK"); raise XRepoError("integrity check failed")
            if level == "USER_CONFIRMED" and (detail or {}).get("principal") != d["principal"]:
                c.execute("ROLLBACK"); raise XRepoError("a confirmation counts only for the principal who made it")
            ev = json.loads(d["evidence_json"] or "[]")
            ev.append({"level": level, "source": source, "detail": detail or {}, "actor": actor, "ts": round(time.time(), 1)})
            d["evidence_json"] = json.dumps(ev, sort_keys=True, default=str); d["version"] += 1; d["updated"] = time.time()
            plan = json.loads(d["plan_json"] or "{}")
            t, why = tier(d, ev, plan)
            frm = d["state"]
            new = t if d["state"] not in ("CACHE_ADMITTED", "STALE", "REVOKED") or t == "REJECTED" else d["state"]
            d["sig"] = _sign(d)
            c.execute("UPDATE experience SET version=?, evidence_json=?, updated=?, state=?, sig=? WHERE id=?", (d["version"], d["evidence_json"], d["updated"], new, d["sig"], eid))
            _audit(c, eid, "evidence", frm, new, actor, {"level": level, "source": source}); _bump(c); c.execute("COMMIT")
        except XRepoError:
            raise
        except Exception:
            try: c.execute("ROLLBACK")
            except Exception: pass
            raise
    return admit(eid, actor="policy", current_schema_sha=current_schema_sha) if auto_admit and new == "VERIFIED_CANDIDATE" else {"id": eid, "state": new, "failed": []}


def admit(eid: str, *, actor: str, current_schema_sha: str | None) -> dict:
    c = _conn()
    with _wlock:
        c.execute("BEGIN IMMEDIATE")
        try:
            r = c.execute("SELECT * FROM experience WHERE id=?", (eid,)).fetchone()
            if r is None:
                c.execute("ROLLBACK"); return {"id": eid, "state": "MISSING", "failed": ["unknown experience"]}
            d = _row(r)
            if not integrity_ok(d):
                c.execute("ROLLBACK"); return {"id": eid, "state": d["state"], "failed": ["integrity check failed"]}
            bad = admission_checks(d, current_schema_sha, for_shared=(d["scope"] == "shared"))
            if d["state"] in ("REVOKED", "REJECTED"):
                bad.append(f"state {d['state']}")
            if bad:
                _audit(c, eid, "admission_denied", d["state"], d["state"], actor, bad); c.execute("COMMIT")
                return {"id": eid, "state": d["state"], "failed": bad}
            if d["state"] != "CACHE_ADMITTED":
                c.execute("UPDATE experience SET state='CACHE_ADMITTED', updated=? WHERE id=?", (time.time(), eid))
                _audit(c, eid, "admitted", d["state"], "CACHE_ADMITTED", actor, {"evidence": sorted(evidence_levels(json.loads(d["evidence_json"])))}); _bump(c)
            c.execute("COMMIT")
            return {"id": eid, "state": "CACHE_ADMITTED", "failed": []}
        except Exception:
            try: c.execute("ROLLBACK")
            except Exception: pass
            raise


def set_state(eid: str, new: str, *, actor: str, reason: str) -> bool:
    if new not in ("STALE", "REVOKED", "REJECTED"):
        raise XRepoError("only STALE / REVOKED / REJECTED can be set directly")
    c = _conn()
    with _wlock, c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT state FROM experience WHERE id=?", (eid,)).fetchone()
        if row is None:
            return False
        c.execute("UPDATE experience SET state=?, updated=? WHERE id=?", (new, time.time(), eid))
        _audit(c, eid, new.lower(), row["state"], new, actor, reason)
        _bump(c)
    return True


def revoke(eid: str, *, actor: str, reason: str) -> bool:
    return set_state(eid, "REVOKED", actor=actor, reason=reason)


def revoke_by_artifact(artifact_id: str, *, actor: str = "artifact_delete") -> int:
    """Deleting an artifact removes the experiences that REFERENCE it (deletion propagation: no orphaned retrieval entry)."""
    c = _conn()
    with _wlock, c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("INSERT OR IGNORE INTO artifact_tombstone VALUES (?)", (artifact_id,))
        ids = c.execute("SELECT id FROM experience WHERE artifact_ref=?", (artifact_id,)).fetchall()
        return sum(_delete(c, eid, actor, f"source artifact {artifact_id} deleted") for (eid,) in ids)


def revoke_stale_schema(current_schema_sha: str) -> int:
    """Eager sweep (lookups never rely on it): every non-current CACHE_ADMITTED / VERIFIED_CANDIDATE experience becomes STALE."""
    c = _conn(); n = 0
    for (eid,) in c.execute("SELECT id FROM experience WHERE state IN ('CACHE_ADMITTED','VERIFIED_CANDIDATE') AND schema_sha IS NOT ?", (current_schema_sha,)).fetchall():
        n += int(set_state(eid, "STALE", actor="schema_sweep", reason="metadata revision changed"))
    return n


def delete(eid: str, *, actor: str, reason: str = "") -> bool:
    """Hard delete (row, template, index entry) + tombstone so a stale concurrent writer cannot reintroduce it."""
    c = _conn()
    with _wlock, c:
        c.execute("BEGIN IMMEDIATE")
        return _delete(c, eid, actor, reason)


def _delete(conn, eid, actor, reason):
    row = conn.execute("SELECT state FROM experience WHERE id=?", (eid,)).fetchone()
    conn.execute("INSERT OR IGNORE INTO tombstone VALUES(?,?,?)", (eid, time.time(), reason[:200]))
    if row is None:
        return False
    conn.execute("DELETE FROM experience WHERE id=?", (eid,))
    _audit(conn, eid, "deleted", row["state"], None, actor, reason)
    _bump(conn)
    return True


def delete_principal(principal: str, *, actor: str) -> int:
    c = _conn()
    return sum(int(delete(eid, actor=actor, reason="principal data deletion")) for (eid,) in c.execute("SELECT id FROM experience WHERE principal=?", (principal,)).fetchall())


def publish(eid: str, *, principal: str, authorised_by: str) -> dict:
    """Governed shared publication. Disabled unless QA_XREPO_SHARED=1; requires an explicit authoriser and benchmark/counterexample evidence."""
    if (effects := ACTIVE.get()) is not None and effects.trust is not None:
        raise XRepoError("shared publication is disabled in strict deployment")
    if os.environ.get("QA_XREPO_SHARED") != "1":
        return {"id": eid, "published": False, "failed": ["shared publication is disabled"]}
    if not authorised_by:
        return {"id": eid, "published": False, "failed": ["no authoriser"]}
    c = _conn()
    with _wlock:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT * FROM experience WHERE id=?", (eid,)).fetchone()
        if r is None or r["principal"] != principal:
            c.execute("ROLLBACK"); return {"id": eid, "published": False, "failed": ["not the owner"]}
        d = _row(r); d["scope"] = "shared"
        bad = admission_checks(d, d["schema_sha"], for_shared=True)
        if bad:
            c.execute("ROLLBACK"); return {"id": eid, "published": False, "failed": bad}
        d["sig"] = _sign(d)
        c.execute("UPDATE experience SET scope='shared', sig=?, updated=? WHERE id=?", (d["sig"], time.time(), eid)); _audit(c, eid, "published", d["state"], d["state"], authorised_by); _bump(c); c.execute("COMMIT")
    return {"id": eid, "published": True, "failed": []}


def mark_used(eid: str) -> None:
    c = _conn()
    with _wlock:
        c.execute("UPDATE experience SET reuse_count=reuse_count+1, last_used=? WHERE id=?", (time.time(), eid))


# ---------------------------------------------------------------------------------------------- reads
def get(eid: str) -> dict | None:
    r = _conn().execute("SELECT * FROM experience WHERE id=?", (eid,)).fetchone()
    return _row(r) if r is not None else None


def _visible(row: dict, principal: str, session_id: str | None) -> bool:
    effects = ACTIVE.get()
    if effects is not None:
        if row["scope"] == "shared" or row["principal"] != principal:
            return False
        try:
            if effects.cache_scope and json.loads(row["fields_json"] or "{}").get("_control_cache_scope") != effects.cache_scope:
                return False
        except (ValueError, AttributeError):
            return False
        if effects.trust is not None and (not integrity_ok(row) or not effects.trust.proof(row)):
            return False
        if row.get("artifact_ref") and effects.source_available is not None:
            if not effects.source_available(row["artifact_ref"]):
                return False
    if row["scope"] == "shared":
        return os.environ.get("QA_XREPO_SHARED") == "1"
    if row["principal"] != principal:
        return False
    return row["scope"] != "session" or row["session_id"] == session_id


def lookup_exact(principal: str, session_id: str | None, exact_key: str, current_schema_sha: str | None) -> tuple[dict | None, list[str]]:
    """Indexed exact lookup + full eligibility. Returns (row, []) for an eligible hit or (None|row, reasons) for a miss; the reasons are recorded (never shown as a result)."""
    rows = _conn().execute("SELECT * FROM experience WHERE exact_key=? ORDER BY updated DESC LIMIT 8", (exact_key,)).fetchall()
    why: list[str] = []
    for r in rows:
        d = _row(r)
        if not _visible(d, principal, session_id):
            why.append("not visible to this principal/session"); continue
        if d["state"] != "CACHE_ADMITTED":
            why.append(f"state {d['state']}"); continue
        if not integrity_ok(d):
            why.append("integrity check failed"); continue
        bad = admission_checks(d, current_schema_sha, for_shared=(d["scope"] == "shared"))
        if bad:
            why.append("; ".join(bad)); continue
        return d, []
    return None, why or ["no entry"]


def revalidate(eid: str, principal: str, session_id: str | None, current_schema_sha: str | None) -> list[str]:
    """Run immediately BEFORE execution: reasons the reuse is no longer eligible (empty = still eligible)."""
    d = get(eid)
    if d is None:
        return ["experience deleted"]
    if not _visible(d, principal, session_id):
        return ["no longer visible to this principal"]
    if d["state"] != "CACHE_ADMITTED":
        return [f"state {d['state']}"]
    if not integrity_ok(d):
        return ["integrity check failed"]
    return admission_checks(d, current_schema_sha, for_shared=(d["scope"] == "shared"))


def stats() -> dict:
    c = _conn()
    by = {r[0]: r[1] for r in c.execute("SELECT state, COUNT(*) FROM experience GROUP BY state")}
    return {"total": sum(by.values()), "by_state": by, "reuse_total": c.execute("SELECT COALESCE(SUM(reuse_count),0) FROM experience").fetchone()[0],
            "bytes": path().stat().st_size if path().exists() else 0, "audit": c.execute("SELECT COUNT(*) FROM audit").fetchone()[0]}


# ---------------------------------------------------------------------------------------------- L3: lexical experience index (BM25; no new infrastructure)
_WORD = re.compile(r"[a-z0-9_]{3,}")
_STOP = set("the and for with that this from have what which would could should about into your you are was were not but can will how many each per all any".split())


def toks(t: str) -> list[str]:
    return [w for w in _WORD.findall((t or "").lower()) if w not in _STOP]


class _Index:
    def __init__(self, rows: list[tuple[str, list[str]]]):
        self.ids = [r[0] for r in rows]; self.docs = [Counter(r[1]) for r in rows]; self.len = [max(sum(d.values()), 1) for d in self.docs]
        self.avg = (sum(self.len) / len(self.len)) if self.len else 1.0
        self.df: Counter = Counter()
        self.post: dict[str, list[int]] = {}
        for i, d in enumerate(self.docs):
            for w in d:
                self.df[w] += 1; self.post.setdefault(w, []).append(i)

    def top(self, q: list[str], k: int, min_overlap: int = 2) -> list[tuple[str, float]]:
        N = len(self.ids)
        sc: dict[int, float] = {}
        ov: dict[int, int] = {}
        for w in set(q):
            if w not in self.post:
                continue
            idf = math.log(1 + (N - self.df[w] + 0.5) / (self.df[w] + 0.5))
            for i in self.post[w]:
                tf = self.docs[i][w]
                sc[i] = sc.get(i, 0.0) + idf * (tf * 2.2) / (tf + 1.2 * (0.25 + 0.75 * self.len[i] / self.avg)); ov[i] = ov.get(i, 0) + 1
        return [(self.ids[i], s) for i, s in sorted(sc.items(), key=lambda x: -x[1]) if ov[i] >= min_overlap][:k]


_IDX: dict[tuple, tuple[int, _Index]] = {}
_IDX_LOCK = threading.Lock()


def index_for(principal: str) -> _Index:
    """Per-principal index over experiences eligible for retrieval (CACHE_ADMITTED / VERIFIED_CANDIDATE), rebuilt lazily when the repository epoch changes."""
    ep = epoch(); key = (str(path()), principal)
    with _IDX_LOCK:
        hit = _IDX.get(key)
        if hit and hit[0] == ep:
            return hit[1]
    rows = _conn().execute("SELECT id, search_text FROM experience WHERE state IN ('CACHE_ADMITTED','VERIFIED_CANDIDATE') AND (principal=? OR scope='shared')", (principal,)).fetchall()
    ix = _Index([(r["id"], toks(r["search_text"])) for r in rows])
    with _IDX_LOCK:
        _IDX[key] = (ep, ix)
    return ix


def template_candidates(principal: str, query: str, k: int) -> list[str]:
    """Cheap candidate ids for L2 (index only; no signature/eligibility work). Every candidate is fully re-verified by the caller only AFTER its template matches the request."""
    return [eid for eid, _ in index_for(principal).top(toks(query), k, min_overlap=2)]


def get_template(eid: str) -> tuple[str | None, str | None]:
    r = _conn().execute("SELECT state, template_json FROM experience WHERE id=?", (eid,)).fetchone()
    return (r[0], r[1]) if r is not None else (None, None)


def retrieve(principal: str, session_id: str | None, query: str, k: int, current_schema_sha: str | None, exclude_request: str | None = None) -> list[dict]:
    """Top-k relevant experiences (RELEVANCE, never equivalence). Each hit is re-checked against the current metadata and the signed record before it is returned."""
    if k <= 0:
        return []
    ix = index_for(principal)
    out = []
    for eid, sc in ix.top(toks(query), k * 3):
        d = get(eid)
        if d is None or not _visible(d, principal, session_id) or not integrity_ok(d) or d["schema_sha"] != current_schema_sha:
            continue
        if exclude_request and d["request"] == exclude_request:
            continue
        out.append({"id": eid, "score": round(sc, 3), "request": d["request"], "sql": d["sql_text"], "state": d["state"], "plan": json.loads(d["plan_json"] or "{}")})
        if len(out) >= k:
            break
    return out


# ---------------------------------------------------------------------------------------------- synthetic load-test records (clearly labelled; never verified experiences)
def bulk_synthetic(n: int, principal: str = "load_test", schema_sha: str = "synthetic") -> float:
    import random
    rnd = random.Random(7); c = _conn(); t0 = time.perf_counter()
    nouns = ["consumer", "account", "tradeline", "payment", "balance", "delinquency", "exposure", "collateral", "inquiry", "statement", "limit", "score"]
    with _wlock:
        c.execute("BEGIN IMMEDIATE")
        for i in range(n):
            req = f"How many {rnd.choice(nouns)} records with {rnd.choice(nouns)} above {rnd.randint(1, 99999)} per {rnd.choice(nouns)} segment {i}?"
            sql = f"SELECT COUNT(*) FROM core.t{i % 500} WHERE c > {rnd.randint(1, 99999)}"
            d = {"id": f"S{i:08d}", "version": 1, "principal": principal, "scope": "private", "session_id": None, "state": "CACHE_ADMITTED", "request": req, "exact_key": hashlib.sha256(f"{i}{req}".encode()).hexdigest(),
                 "family_key": f"f{i % 700}", "schema_sha": schema_sha, "policy_v": POLICY_V, "sql_sha": hashlib.sha1(sql.encode()).hexdigest()[:12], "sql_text": sql,
                 "plan_json": json.dumps({"selected_tables": [f"core.t{i % 500}"], "semantics": {"status": "COMPLETE"}, "contract": {"x": "y" * 600}}), "fields_json": "{}", "template_json": None,
                 "evidence_json": json.dumps([{"level": "EXECUTED"}, {"level": "STRUCTURALLY_CHECKED"}, {"level": "BENCHMARK_VERIFIED", "source": "synthetic"}]), "limitations_json": "[]", "artifact_ref": None, "record_ref": None,
                 "search_text": req + " core.t%d" % (i % 500), "origin": "synthetic_load_test", "turns": 1, "volatile": 0, "created": time.time(), "updated": time.time(), "last_used": None, "reuse_count": 0, "collected_count": 1}
            d["sig"] = _sign(d)
            cols = list(d); c.execute(f"INSERT INTO experience({','.join(cols)}) VALUES({','.join('?' * len(cols))})", [d[k] for k in cols])
        _bump(c); c.execute("COMMIT")
    return time.perf_counter() - t0
