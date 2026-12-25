"""Offline probe: what the consultation does when the engine's concurrency limiter raises `Busy` at different stages (run from the repository root):

    python evaluation/tools/probe_busy_handling.py

It reproduces the statements of docs/PRODUCTION_READINESS.md section 2.1 about `Busy`. No model is called (the tests' scripted model replays fixed replies), the database is the
embedded PostgreSQL of the offline tests, and nothing in the application is changed: `Busy` is injected by wrapping `Engine.execute` of one consultation, which is what the
limiter does when no slot frees up within QA_QUEUE_TIMEOUT_S. It needs what the offline tests need (PostgreSQL binaries); it is not part of the test suite.

Expected, and asserted:
  control                                   the dataset is published
  Busy on the approved statement            the run fails with kind "busy"
  Busy on every verification read           the rows are withheld ("unverified"); nothing is delivered
  Busy on reference-family reads only       the same: a required certification check cannot be established
Reported but not asserted: Busy on timing-family reads only. The probe's plan does not reach that diagnostic check, so the code's behaviour for it (a warning, not a
withhold) is read from nl2sql/consultant/dataset.py and is not confirmed here.
"""
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from nl2sql.consultant.data import LendingDB  # noqa: E402
from nl2sql.qa import authorization as AUTH  # noqa: E402
from nl2sql.qa.session import AWAITING, Busy  # noqa: E402
from tests.test_m22 import GOOD_SQL, make, plan  # noqa: E402

BUSY = "the system is busy (4 runs in progress); no slot became free within 30 s - please retry"


def fresh(db, tmp):
    c, s = make(db, tmp)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    run = c.run()
    assert run.state == AWAITING, (run.state, run.error)
    return c, run


def busy_when(c, predicate):
    real, raised = c.engine.execute, []

    def wrapped(sql, *a, **kw):
        op, family = kw.get("operation"), kw.get("family")
        if predicate(op, family):
            raised.append((op, family))
            raise Busy(BUSY)
        return real(sql, *a, **kw)
    c.engine.execute = wrapped
    return raised


def main() -> int:
    failures = []

    def expect(name, got, want):
        ok = got == want
        print(f"{'ok  ' if ok else 'FAIL'} {name}: {got}" + ("" if ok else f" (expected {want})"))
        if not ok:
            failures.append(name)

    with tempfile.TemporaryDirectory() as t:
        t = pathlib.Path(t)
        with LendingDB(t / "db", applicants=400, unlabeled=40) as db:
            c, run = fresh(db, t / "control")
            expect("control", c.approve(run.run_id)["action"], "published")

            c, run = fresh(db, t / "approved")
            raised = busy_when(c, lambda op, fam: op in (None, AUTH.APPROVED))
            out = c.approve(run.run_id)
            expect("Busy on the approved statement: action", out.get("action"), "failed")
            expect("Busy on the approved statement: run state", c.run().state, "failed")
            expect("Busy on the approved statement: raised", len(raised) >= 1, True)

            c, run = fresh(db, t / "verify")
            raised = busy_when(c, lambda op, fam: op == AUTH.VERIFICATION)
            out = c.approve(run.run_id)
            expect("Busy on every verification read: action", out.get("action"), "unverified")
            expect("Busy on every verification read: delivered", bool(c.registry.deliveries), False)
            expect("Busy on every verification read: raised", len(raised) >= 1, True)

            c, run = fresh(db, t / "reference")
            raised = busy_when(c, lambda op, fam: op == AUTH.VERIFICATION and fam == AUTH.REFERENCE)
            out = c.approve(run.run_id)
            expect("Busy on reference-family reads only: action", out.get("action"), "unverified")
            expect("Busy on reference-family reads only: delivered", bool(c.registry.deliveries), False)

            c, run = fresh(db, t / "timing")
            raised = busy_when(c, lambda op, fam: op == AUTH.VERIFICATION and fam == AUTH.TIMING)
            out = c.approve(run.run_id)
            print(f"info timing-family reads only: action {out.get('action')}, Busy raised {len(raised)} time(s)"
                  + ("" if raised else " (this plan does not reach the timing check; not confirmed)"))
    print("all expectations met" if not failures else f"{len(failures)} expectation(s) failed: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
