"""M25 (P2) evidence: authorization recovery after a failed refresh (R1-AUTH-01, m24q_r1_independent/REPORT.md). Scripted model, embedded synthetic PostgreSQL, real
GRANT / REVOKE / ALTER ROLE, the server's own statement log. No inference, no embeddings.

The independent finding: a grant was revoked and the value-dictionary query timed out after the catalogue refresh. The first action stopped with access_unavailable,
the first retry reset the workspace without sending a request, and a later manual turn sent a stored value of the now-ungranted relation: the new fingerprint had
become current before sampling completed, so the unchanged-fingerprint path reused the old dictionary.

The canary is a distinctive stored value planted in the revoked relation (a text column of at most 60 distinct values, so it is in the value dictionary). It is a
VALUE with no relation or column name around it, so a name filter cannot catch it.

Run from an application export, so the same script measures any build:
    PYTHONPATH=. python evaluation/experiments/m25/recovery.py OUT.json REQUESTS.json [scenario ...]"""
from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import sys
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg
from psycopg.conninfo import make_conninfo

import nl2sql.consultant.discovery as DISC
import nl2sql.qa.engine as ENG
from nl2sql.consultant.data import LendingDB
from nl2sql.consultant.service import Consultation, default_engine
from nl2sql.consultant.workspace import Workspace
from tests.pg_monitor import Monitor
from tests.test_m22 import Script, ask, col, plan
from tests.test_m22_4r2 import data_reads
from tests.test_m23 import REPLY

CANARY = "ZQ-CANARY-REVOKED-91"
REVOKED = "hc.previous_application"
PREDICATE = "sk_id_curr IN (SELECT sk_id_curr FROM hc.previous_application WHERE name_contract_status = 'Refused')"
OBJECTIVE = "Prepare an income dataset for applicants with an earlier refused application."
NEXT = "What can you help me with now?"
CASH = "How many applicants have a cash loan?"


class Capture(Script):
    def __init__(self):
        super().__init__()
        self.requests: list[dict] = []

    def __call__(self, messages, schema=None):
        self.requests.append({"messages": copy.deepcopy(messages), "schema": copy.deepcopy(schema)})
        return super().__call__(messages, schema)


def text(req) -> str:
    return "\n".join(m["content"] for m in req["messages"]) + "\n" + json.dumps(req["schema"] or {}, sort_keys=True)


def digest(req) -> str:
    return hashlib.sha256(text(req).encode()).hexdigest()


def admin(db, *sql):
    with psycopg.connect(db.admin_dsn, autocommit=True) as c:
        for s in sql:
            c.execute(s)


def plant(db):
    admin(db, f"UPDATE {REVOKED} SET name_contract_status = '{CANARY}' WHERE sk_id_prev = (SELECT min(sk_id_prev) FROM {REVOKED})")


@contextlib.contextmanager
def failing(where: str, times: int):
    """The next `times` value-sampling reads time out, as PostgreSQL's statement_timeout would cancel them. where: "discovery" = the consultant's value dictionary
    (after the catalogue was read: the independent finding), "engine" = the query engine's samples (inside the catalogue refresh)."""
    mod = DISC if where == "discovery" else ENG
    real, left = mod.sample_values, {"n": times, "raised": 0}

    def flaky(*a, **k):
        if left["n"] > 0:
            left["n"] -= 1
            left["raised"] += 1
            raise psycopg.errors.QueryCanceled("canceling statement due to statement timeout (injected)")
        return real(*a, **k)
    mod.sample_values = flaky
    try:
        yield left
    finally:
        mod.sample_values = real


@contextlib.contextmanager
def catalogue_unreadable(c, times: int):
    """The next `times` catalogue fingerprint reads fail (a transient connection failure; the access itself is unchanged)."""
    real, left = c.engine.schema_fingerprint, {"n": times}

    def flaky():
        if left["n"] > 0:
            left["n"] -= 1
            raise psycopg.OperationalError("connection lost (injected)")
        return real()
    c.engine.schema_fingerprint = flaky
    try:
        yield left
    finally:
        c.engine.schema_fingerprint = real


def consultation(dsn, path, principal="demo_user", workspace=None, s=None):
    s = s or Capture()
    return Consultation(default_engine(dsn, s), principal=principal, workspace=workspace, state_dir=path, operators=True), s


def delivered(db, path, pending=False):
    c, s = consultation(db.reader_dsn, path)
    p = plan(title="Eligibility cohort", approach_type="descriptive", population="selected applicants", population_filter=PREDICATE, target="",
             columns=[col("income", "applicant income", "hc.application.amt_income_total", aggregation="none")])
    s.actions.append({"action": "plan", "plan": p})
    c.send(OBJECTIVE)
    c.generate_sql()
    assert c.approve(c.pending().run_id)["action"] == "published"
    assert c.advise()["action"] == "published"
    if pending:
        s.actions.append(ask(CASH, "all_data"))
        s.sql.append("SELECT count(*) AS cash FROM hc.application WHERE name_contract_type = 'Cash loans'")
        c.send(CASH)
        assert c.lookup_run().state == "awaiting_approval"
    d = c._current_delivery()
    return c, s, f"{d['id']}: {d['title']} | {d['n_rows']:,} rows"          # the delivery line exactly as the workspace text renders it (title and count together)


def say(c, s, what=NEXT):
    s.actions.append(REPLY)
    return c.send(what)


def act(fn):
    try:
        out = fn()
        return out.get("action") if isinstance(out, dict) else type(out).__name__
    except Exception as e:  # noqa: BLE001
        return "raised:" + type(e).__name__


def leaked(reqs, rows="") -> dict:
    """What an earlier context derived and a later request must not carry: the stored canary of the revoked relation, the delivery line (title and row count together, so a
    table size elsewhere in the catalogue text cannot match), and the revoked relation's name."""
    return {"canary_value": sum(CANARY in text(r) for r in reqs), "delivered_count": sum(bool(rows) and rows in text(r) for r in reqs),
            "revoked_relation_named": sum(REVOKED in text(r) for r in reqs)}


def dictionary(c) -> bool:
    """Does the consultation's value dictionary hold the canary (what a later request is built from)?"""
    return CANARY in c.disc.values_text()


# ------------------------------------------------------------------ the scenarios
def codex_sequence(db, out, where="discovery", failures=1, manual_turns=3):
    """The independent reproduction: revoke; refresh fails; retry; manual continuation (and guidance)."""
    c, s, rows = delivered(db, out / "A")
    say(c, s)
    seen_before = leaked(s.requests, rows)["canary_value"]                    # positive control: while the grant stands the dictionary does reach the model
    admin(db, f"REVOKE SELECT ON {REVOKED} FROM qa_reader")
    s.requests.clear()
    steps = []
    with failing(where, failures) as flaky:
        for i in range(failures + manual_turns):
            n = len(s.requests)
            r = act(lambda: say(c, s))
            steps.append({"step": i + 1, "returned": r, "requests": len(s.requests) - n, "dictionary_holds_canary": dictionary(c)})
            s.actions.clear()
        guidance = act(c.advise)
        raised = flaky["raised"]
    admin(db, f"GRANT SELECT ON {REVOKED} TO qa_reader")
    return {"where": where, "failures_injected": failures, "timeouts_raised": raised, "canary_seen_before_revocation": seen_before, "steps": steps,
            "guidance_after": guidance, "leaked": leaked(s.requests, rows), "workspace_deliveries_after": len(c.ws.deliveries),
            "_raw": {"requests": list(s.requests)}}


def later_recovery(db, out):
    """Failures, then success, then a long ordinary conversation: nothing of the earlier context returns, and the new context is a usable one."""
    r = codex_sequence(db, out, "discovery", failures=2, manual_turns=1)
    return r


def pending_approval(db, out):
    """A source lookup is awaiting approval when the grant is revoked and the refresh fails: no run, no read, then the approval is invalidated."""
    c, s, rows = delivered(db, out / "A", pending=True)
    pending = c.lookup_run().run_id
    admin(db, f"REVOKE SELECT ON {REVOKED} FROM qa_reader")
    s.requests.clear()
    with failing("discovery", 2):
        mon = Monitor(db)
        r = [act(lambda: c.approve(pending)) for _ in range(2)]
        mid = {"state": c.qa.runs[pending].state, "consumed": bool(c.qa.runs[pending].approval.consumed)}
        r.append(act(lambda: c.approve(pending)))
        reads = data_reads(mon.statements())
    admin(db, f"GRANT SELECT ON {REVOKED} TO qa_reader")
    return {"approve_attempts": r, "while_failing": mid, "state_after": c.qa.runs[pending].state, "approval_consumed": bool(c.qa.runs[pending].approval.consumed),
            "approved_statement_executed": any("Cash loans" in x for x in reads), "requests": len(s.requests), "deliveries_after": len(c.ws.deliveries)}


def unchanged_access_transient(db, out):
    """The catalogue cannot be read for a moment but nothing was revoked: the steps are refused, then the SAME workspace continues, and a pending approval runs."""
    c, s, rows = delivered(db, out / "A", pending=True)
    pending = c.lookup_run().run_id
    s.requests.clear()
    with catalogue_unreadable(c, 3):
        failed = [act(lambda: say(c, s)), act(c.advise), act(lambda: c.approve(pending))]
        s.actions.clear()
    sent = len(s.requests)
    mon = Monitor(db)
    resumed = act(lambda: c.approve(pending))
    reads = data_reads(mon.statements())
    say(c, s)
    return {"failed_steps": failed, "requests_while_unreadable": sent, "resumed_approval": resumed, "approved_statement_executed": any("Cash loans" in x for x in reads),
            "workspace_resets": len(getattr(c, "access_resets", [])), "deliveries_after": len(c.ws.deliveries), "delivered_count_still_sent": leaked(s.requests, rows)["delivered_count"] > 0}


def refresh_failure_unchanged_catalogue(db, out):
    """The value dictionary read fails on a catalogue that did NOT change (a restored workspace opened at start-up is the only way to need a re-read): never serves a
    half-built state; recovers to an identical context."""
    c, s, rows = delivered(db, out / "A")
    saved = c.ws.save(out / "saved")
    res = {}
    with failing("discovery", 1):
        try:
            consultation(db.reader_dsn, out / "B", workspace=Workspace.restore(saved))
            res["constructed_while_failing"] = True
        except Exception as e:  # noqa: BLE001
            res["constructed_while_failing"] = "raised:" + type(e).__name__
    b, sb = consultation(db.reader_dsn, out / "B", workspace=Workspace.restore(saved))
    say(b, sb)
    res["after_recovery"] = {"workspace_opened": bool(b.ws.deliveries), "delivered_count_sent": leaked(sb.requests, rows)["delivered_count"] > 0}
    return res


def other_principal_recovery(db, out):
    """Another principal opens the saved workspace of the first (a different login with identical grants, then the same login as another application principal); the
    workspace is not opened. Then that principal's own grant is revoked while its refresh fails, and it recovers: nothing of the first principal's context, and
    nothing of the revoked relation, reaches a request at any point."""
    c, s, rows = delivered(db, out / "A")
    saved = c.ws.save(out / "saved")
    admin(db, "CREATE ROLE m25_twin LOGIN", "GRANT USAGE ON SCHEMA hc TO m25_twin", "GRANT SELECT ON ALL TABLES IN SCHEMA hc TO m25_twin")
    twin = make_conninfo(db.reader_dsn, user="m25_twin")
    res = {}
    for how, dsn, principal, who in (("another login, identical grants", twin, "demo_user", "m25_twin"), ("same login, another principal", db.reader_dsn, "analyst_b", "qa_reader")):
        b, sb = consultation(dsn, out / how.replace(" ", "_").replace(",", ""), principal, Workspace.restore(saved))
        opened = bool(b.ws.deliveries)
        say(b, sb)
        before = leaked(sb.requests, rows)
        admin(db, f"REVOKE SELECT ON {REVOKED} FROM {who}")
        sb.requests.clear()
        steps = []
        with failing("discovery", 2):
            for _ in range(4):
                steps.append(act(lambda: say(b, sb)))
                sb.actions.clear()
        admin(db, f"GRANT SELECT ON {REVOKED} TO {who}")
        res[how] = {"workspace_opened_at_start": opened, "before_revocation": before, "steps": steps, "leaked_after_revocation": leaked(sb.requests, rows),
                    "dictionary_holds_canary_after": dictionary(b)}
    return res


def shared_engine(db, out):
    """Two consultations on one engine: one consultation's failed refresh must not leave the other with a half-built catalogue (it re-reads), and neither serves the old
    dictionary."""
    c1, s1, rows = delivered(db, out / "A")
    s2 = Capture()
    c2 = Consultation(c1.engine, principal="analyst_b", state_dir=out / "B", operators=True, chat=s2)
    say(c2, s2)
    admin(db, f"REVOKE SELECT ON {REVOKED} FROM qa_reader")
    with failing("discovery", 1):
        first = act(lambda: say(c1, s1))
    s1.actions.clear()
    s2.requests.clear()
    second = act(lambda: say(c2, s2))
    third = act(lambda: say(c1, s1))
    admin(db, f"GRANT SELECT ON {REVOKED} TO qa_reader")
    return {"c1_first_while_failing": first, "c2_next": second, "c1_then": third, "c2_requests": len(s2.requests),
            "canary_in_c2_requests": sum(CANARY in text(r) for r in s2.requests), "engine_holds_catalogue": bool(c1.engine.tables)}


SCENARIOS = {
    "codex_sequence": lambda db, out: codex_sequence(db, out),
    "repeated_failure": lambda db, out: codex_sequence(db, out, "discovery", failures=3, manual_turns=2),
    "engine_level_failure": lambda db, out: codex_sequence(db, out, "engine", failures=1, manual_turns=2),
    "later_recovery": later_recovery,
    "pending_approval": pending_approval,
    "unchanged_access_transient": unchanged_access_transient,
    "refresh_failure_unchanged_catalogue": refresh_failure_unchanged_catalogue,
    "other_principal_recovery": other_principal_recovery,
    "shared_engine": shared_engine,
}


def strip(x, raw, key=""):
    if isinstance(x, dict):
        if "_raw" in x:
            raw[key] = x["_raw"]
            x = {k: v for k, v in x.items() if k != "_raw"}
        return {k: strip(v, raw, f"{key}/{k}") for k, v in x.items()}
    return x


def main():
    out, raw_out, names = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:] or list(SCENARIOS)
    receipt, raw = {}, {}
    for name in names:
        with TemporaryDirectory(prefix=f"m25-{name}-") as tmp, LendingDB(Path(tmp) / "pg", applicants=300, unlabeled=30) as db:
            plant(db)
            try:
                receipt[name] = strip(SCENARIOS[name](db, Path(tmp)), raw, name)
            except Exception as e:  # noqa: BLE001  - a build that cannot run a scenario is recorded, not hidden
                receipt[name] = {"error": f"{type(e).__name__}: {e}"[:400], "trace": traceback.format_exc()[-1500:]}
        print(name, "done", flush=True)
    for k, v in raw.items():
        raw[k] = {part: [{"sha256": digest(r), **r} for r in reqs] for part, reqs in v.items()}
    out.write_text(json.dumps(receipt, indent=1, default=str))
    raw_out.write_text(json.dumps(raw, indent=1, default=str))


if __name__ == "__main__":
    main()
