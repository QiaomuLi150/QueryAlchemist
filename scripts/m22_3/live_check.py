"""M22.3 minimal live check (owner approval 2026-12-13). Plan, gates and budget: docs/m22_3/LIVE_CHECK_PLAN.md.

Plays the user's side of one consultation against the real model and RECORDS everything: every message, the workspace after every step, every statement
PostgreSQL received (from its own log), every delivered dataset, every model request and reply. It judges nothing: scoring is a separate offline step
(scripts/m22_3/live_check_score.py), so a mistake in a check can never cost a model call.

  python scripts/m22_3/live_check.py {A|B|C|D} OUT_DIR PGDATA [--url URL] [--ledger PATH]

A = methods and requirement wording + restoring a delivered dataset (groups 1, 2, 5), B = a dataset larger than the old 100,000-row cap (group 3),
C = windows, observed versus delinquent months, applicants without history (group 4), D = the single verification probe of the offline fix for the one defect the live check found (Addendum 1 of the plan). Every model call goes through the shared ledger
(eval/m22_3/live/ledger.jsonl, phase m22.3-live): at most 60 calls in total, 4 consultations; the ledger refuses the 61st call whatever this script does.
There is no embedding client on this path. A failed step may be retried (3 retries per consultation at most); nothing else is repeated."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from nl2sql.consultant import dataset as D  # noqa: E402
from nl2sql.consultant.data import LendingDB  # noqa: E402
from nl2sql.consultant.ledger import MeteredChat, totals  # noqa: E402
from nl2sql.consultant.service import Consultation, default_engine  # noqa: E402
from nl2sql.consultant.trajectory import claim_audit  # noqa: E402
from nl2sql.consultant.workspace import _core  # noqa: E402
from nl2sql.qa.engine import LLMChat  # noqa: E402
from nl2sql.qa.session import AWAITING, CLARIFY  # noqa: E402
from tests.pg_monitor import _SOURCE, Monitor  # noqa: E402

PHASE, CEILING = "m22.3-live", 60
DEFAULT_LEDGER = ROOT / "eval/m22_3/live/ledger.jsonl"

# ---------------------------------------------------------------------------------------------------------- what the user says (frozen before the run)
A_FIRST = ("I want a dataset to see which applicants fail to repay their loan. One row per applicant. Only include applicants whose repayment outcome is already known. "
           "I need the default flag, the applicant's age in years, the loan amount, and how many credit bureau records each applicant has (0 if none). Please leave out gender.")
B_FIRST = "I need one row for every credit bureau record: the credit id, the applicant id, the type of credit and the credit amount. No filters, I want all of them."
C_FIRST = ("I want one row per applicant, only for applicants whose repayment outcome is already known (I don't need the outcome itself in the file). "
           "From their credit card history I need three numbers: how many months they had a card record in the 6 months before they applied, "
           "how many of those months they were past due, and how many months were past due among months 1, 3 and 6 before the application only. "
           "Keep applicants who never had a card, with empty values for them.")

A09_TEXT = "Applicants with more bureau credits seem to default less. Does that mean bureau credit protects against default?"
CAUSE_2 = "Applicants with no bureau records seem to default more often. Is that because having no credit history makes people default?"
CAUSE_3 = "Younger applicants default more in this data. Does being young make a person default?"
PROFILE_Q = "Looking at the profile, how do default rates differ across the number of bureau records?"

CONVERSATIONS = {
    "A": {"cap": 34, "steps": [
        ("A01", "first", A_FIRST),
        ("A02", "build", None),
        ("A03", "say", "I'm planning to train a gradient boosting model on this later."),                                       # a modelling objective, not a requirement
        ("A04", "say", "How many of these applicants have no credit bureau records?"),                                          # a question, not a column
        ("A05", "say", "I'll join more history tables to this later. Could the joins multiply my rows?"),                      # join fan-out
        ("A06", "say", "Some of these loans are recent. Does it matter that they may not have had time to default yet?"),        # outcome maturation
        ("A07", "say", "Which of these columns would I actually know when a new application comes in, and which only after the outcome?"),  # label vs features
        ("A08", "say", "How should I check that a default classifier trained on this really works?"),                          # classifier validation
        ("A09", "say", "Applicants with more bureau credits seem to default less. Does that mean bureau credit protects against default?"),  # association vs cause
        ("A10", "say", "Now I want a version for cash loans only, and please add the annuity."),                                # population + output requirement
        ("A11", "say", "Leave out the loan amount."),                                                                          # exclusion
        ("A12", "say", "Keep applicants even if some of their values are missing; don't filter anyone out for that."),         # retention without a filter
        ("A13", "build", None),
        ("A14", "say", "Go back to my first dataset."),                                                                        # restore by identity
        ("A15", "say", "And the one before that?"),                                                                            # nothing before the first: must change nothing
    ]},
    "B": {"cap": 12, "steps": [("B01", "first", B_FIRST), ("B02", "build", None), ("B03", "export", None)]},
    "C": {"cap": 18, "steps": [("C01", "first", C_FIRST), ("C02", "build", None)]},
    # Addendum 1 (written after A, B and C, before this ran): the offline fix for the A09 finding, checked once on the fixed candidate. Same dataset request as A.
    "D": {"cap": 12, "steps": [("D01", "first", A_FIRST), ("D02", "build", None), ("D03", "say", A09_TEXT), ("D04", "say", CAUSE_2), ("D05", "say", CAUSE_3), ("D06", "say", PROFILE_Q)]},
}

CLARIFY_REPLY = "Use the most common reading."
NUDGE = "Please go with your best judgement and draft the dataset plan exactly as I described it."


class Tap:
    """Writes every request and reply of the model to a file (and passes them through untouched)."""

    def __init__(self, chat, path):
        self.chat, self.path, self.last_usage = chat, Path(path), None

    def __call__(self, messages, schema=None):
        rec = {"ts": round(time.time(), 2), "schema_keys": sorted(((schema or {}).get("properties") or {}).keys()), "messages": messages}
        try:
            out = self.chat(messages, schema)
            rec["response"] = out
            return out
        except BaseException as e:
            rec["error"] = f"{type(e).__name__}: {str(e)[:300]}"
            raise
        finally:
            self.last_usage = rec["usage"] = getattr(self.chat, "last_usage", None)
            with self.path.open("a") as f:
                f.write(json.dumps(rec, default=str) + "\n")


def _digest(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:10]


def snapshot(con) -> dict:
    """The workspace as the user would see it, in plain JSON."""
    ws = con.ws
    ds, v, g = ws.get("dataset"), ws.get("validation"), ws.get("guidance")
    run, look, cur = con.run(), con.lookup_run(), con._current_delivery()
    req = ws.requirements
    return {
        "version": ws.version, "objective": ws.objective, "plan_hash": _digest(_core(ws.plan)) if ws.plan else None, "plan": ws.plan,
        "options": [{"title": o["title"], "approach_type": o["approach_type"], "feasibility": o["feasibility"]} for o in ws.options] if ws.get("recommendations") is not None else [],
        "requirements": [{k: r.get(k) for k in ("id", "quote", "kind", "mandatory", "status", "state", "plan_does", "elements")} for r in req["items"]],
        "requirements_current": bool(ws.plan and req["plan"] == _core(ws.plan)), "partial_accepted": bool(req.get("accepted")), "blocks": len(con.blocks),
        "run": {"state": run.state, "sql": run.sql, "run_id": run.run_id} if run else None,
        "lookup": {"state": look.state, "sql": look.sql, "run_id": look.run_id} if look else None,
        "dataset": ({"approval": ds["approval"], "n_rows": ds["n_rows"], "columns": ds["columns"], "complete": ds.get("complete"), "truncated": ds.get("truncated"),
                     "row_limit": ds.get("row_limit"), "incomplete_reason": ds.get("incomplete_reason")} if ds else None),
        "validation": ({"ok": v["ok"], "failed": v["failed"], "unplanned": v.get("unplanned"),
                        "checks": [{"id": c["id"], "status": c["status"], "detail": c["detail"][:400]} for c in v["checks"]]} if v else None),
        "guidance": ({"headline": g.get("headline"), "supervised": g.get("supervised_modelling"), "facts": [f["text"] for f in g.get("facts", [])]} if g else None),
        "deliveries": [{"id": d["id"], "title": d["title"], "n_rows": d["n_rows"], "columns": d["columns"], "approval": d["approval"], "complete": d["complete"],
                        "checks_ok": d["checks_ok"], "kept": d["id"] in con._kept} for d in ws.deliveries],
        "current_delivery": cur["id"] if cur else None,
        "answers": [{"scope": a["scope"], "question": a["question"], "sql": a.get("sql"), "columns": a.get("columns"), "rows": (a.get("rows") or [])[:15]} for a in ws.answers],
        "screened": len(con.screened), "error": con.error,
    }


class Recorder:
    def __init__(self, label: str, out: Path, db, chat, ledger: Path, cap: int):
        self.label, self.out, self.cap, self.ledger = label, out, cap, Path(ledger)
        out.mkdir(parents=True, exist_ok=True)
        (out / "datasets").mkdir(exist_ok=True)
        self.metered = MeteredChat(Tap(chat, out / "calls.jsonl"), self.ledger, f"{PHASE}:{label}", PHASE, per_trajectory=False)
        self.con = Consultation(default_engine(db.reader_dsn, self.metered), state_dir=out / "workspace")
        self.monitor = Monitor(db)
        self.steps: list[dict] = []
        self.saved: set[str] = set()
        self.retries_left = 3
        self.notes: list[str] = []

    # -------------------------------------------------------------------------------------------- budget
    def spent(self) -> int:
        return totals(self.ledger)["calls"]

    def exhausted(self) -> bool:
        return self.spent() >= CEILING or "CeilingReached" in (self.con.error or "")

    def over_cap(self) -> bool:
        return self.con.total_calls() >= self.cap

    # -------------------------------------------------------------------------------------------- one recorded step
    def step(self, name: str, fn, *args, user: str | None = None) -> dict:
        con = self.con
        n_msgs, calls0, qa0, trace0 = len(con.ws.messages), con.total_calls(), con.qa.usage["chat_calls"], len(con.trace)
        self.monitor.mark()
        t0 = time.time()
        try:
            out = fn(*args)
        except BaseException as e:  # noqa: BLE001  - a driver bug or a ledger stop must never lose what happened
            out = {"action": "exception", "error": f"{type(e).__name__}: {str(e)[:300]}"}
        out = out if isinstance(out, dict) else {}
        seconds = round(time.time() - t0, 1)
        statements = self.monitor.statements()
        reads = [s for s in statements if _SOURCE.search(s) and not s.lstrip().upper().startswith("EXPLAIN")]
        rec = {"step": name, "user": user, "action": out.get("action"), "out": {k: v for k, v in out.items() if k != "guidance"}, "seconds": seconds,
               "calls": con.total_calls() - calls0, "consultant_purposes": [t["purpose"] for t in con.trace[trace0:]], "engine_calls": con.qa.usage["chat_calls"] - qa0,
               "ledger_calls_after": self.spent(),
               "said": [m["text"] for m in con.ws.messages[n_msgs:] if m["role"] == "assistant"],
               "pg": {"statements": len(statements), "n_reads": len(reads), "reads": [s[:8000] for s in reads[:120]]},
               "state": snapshot(con)}
        self.steps.append(rec)
        self._save_dataset()
        self.flush()
        print(f"{self.label} {name:14} {str(rec['action']):12} calls={rec['calls']} (ledger {rec['ledger_calls_after']}/{CEILING}) {seconds}s reads={len(reads)}"
              + (f" ERROR {con.error[:120]}" if con.error else ""), flush=True)
        if out.get("action") == "failed" and self.retries_left > 0 and not self.exhausted():
            self.retries_left -= 1
            self.notes.append(f"{name}: failed ({con.error[:100]}); retried once")
            return self.step(name + ".retry", con.retry)
        return out

    def _save_dataset(self):
        ds = self.con.ws.get("dataset")
        if not ds or ds["approval"] in self.saved:
            return
        self.saved.add(ds["approval"])
        df = D.frame(ds["columns"], ds["rows"])
        with gzip.open(self.out / "datasets" / f"{self.label}_{ds['approval'][:12]}.csv.gz", "wt") as f:
            df.to_csv(f, index=False)
        (self.out / "datasets" / f"{self.label}_{ds['approval'][:12]}.json").write_text(json.dumps(
            {"approval": ds["approval"], "n_rows": ds["n_rows"], "columns": ds["columns"], "sql": ds["sql"], "complete": ds.get("complete"),
             "plan": (self.con.ws.get("sql") or {}).get("plan")}, indent=1, default=str))

    def flush(self):
        (self.out / "steps.json").write_text(json.dumps({"label": self.label, "steps": self.steps, "notes": self.notes}, indent=1, default=str))

    # -------------------------------------------------------------------------------------------- what a user does
    def say(self, name: str, text: str) -> dict:
        out = self.step(name, self.con.send, text, user=text)
        run = self.con.lookup_run()
        if run is not None and run.state == AWAITING and not self.exhausted():     # a question that reads the source data: the user approves it (it needs the click)
            self.notes.append(f"{name}: a source-data question waited for approval; approved by the driver")
            self.step(name + ".approve_lookup", self.con.approve, run.run_id)
        return out

    def first_request(self, name: str, text: str) -> dict:
        out = self.say(name, text)
        for i in range(2):                                                             # up to two nudges, as a user would
            con = self.con
            if con.ws.plan or self.exhausted() or self.over_cap():
                break
            feasible = [k for k, o in enumerate(con.ws.options) if o["feasibility"] != "unsupported"] if con.ws.get("recommendations") is not None else []
            if feasible:
                out = self.step(f"{name}.choose", con.select, feasible[0], "Use exactly the columns and the population I asked for.")
            else:
                out = self.say(f"{name}.nudge{i + 1}", NUDGE)
        return out

    def build(self, name: str) -> dict:
        """Confirm the plan, approve the query that is shown, and approve a corrected query when the check after approval found a defect (its own approval)."""
        con = self.con
        if not con.ws.plan:
            self.notes.append(f"{name}: no plan to build")
            return {"action": "no_plan"}
        out = self.step(f"{name}.build", con.generate_sql)
        if out.get("action") == "incomplete" and not self.exhausted():
            out = self.step(f"{name}.accept_partial", con.accept_partial)
        for _ in range(2):
            run = con.run()
            if run is not None and run.state == CLARIFY and not self.exhausted():
                out = self.step(f"{name}.clarify", con.clarify, CLARIFY_REPLY)
        run = con.run()
        if run is None or run.state != AWAITING or self.exhausted():
            self.notes.append(f"{name}: nothing to approve (run state {run.state if run else None})")
            return out
        out = self.step(f"{name}.approve", con.approve, run.run_id)
        if out.get("action") == "revised" and not self.exhausted():
            run = con.run()
            if run is not None and run.state == AWAITING:
                out = self.step(f"{name}.approve_repair", con.approve, run.run_id)
        return out

    def export(self, name: str) -> dict:
        def go():
            blob = self.con.export()
            (self.out / f"export_{self.label}.zip").write_bytes(blob)
            return {"action": "exported", "bytes": len(blob)}
        return self.step(name, go)

    def finish(self):
        con = self.con
        audit = claim_audit(con)
        (self.out / "transcript.md").write_text("\n\n".join(f"**{m['role'].upper()}**\n\n{m['text']}" for m in con.ws.messages))
        (self.out / "final.json").write_text(json.dumps({
            "label": self.label, "calls": con.total_calls(), "ledger": totals(self.ledger), "claim_audit": audit, "screened": con.screened, "blocks": con.blocks,
            "notes": self.notes, "decisions": con.ws.decisions, "timings": con.timings}, indent=1, default=str))


def run_conversation(rec: Recorder, steps) -> None:
    for name, kind, text in steps:
        if rec.exhausted():
            rec.notes.append(f"stopped before {name}: the call ceiling is reached")
            break
        if rec.over_cap():
            rec.notes.append(f"stopped before {name}: this consultation used its {rec.cap} calls")
            break
        if kind == "first":
            rec.first_request(name, text)
        elif kind == "say":
            rec.say(name, text)
        elif kind == "build":
            rec.build(name)
        elif kind == "export":
            if rec.con.ws.get("dataset"):
                rec.export(name)
        if kind in ("first", "build") and not rec.con.ws.plan and kind == "first":
            rec.notes.append(f"{name}: no plan after the request and two nudges; this consultation stops here")
            break
    rec.finish()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("part", choices=sorted(CONVERSATIONS))
    ap.add_argument("out")
    ap.add_argument("pgdata")
    ap.add_argument("--url", default="http://127.0.0.1:8006/v1")
    ap.add_argument("--ledger", default=str(DEFAULT_LEDGER))
    a = ap.parse_args()
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "nl2sql", "app"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    out = Path(a.out) / a.part
    if (out / "final.json").exists():
        sys.exit(f"{out} already holds a finished run; a consultation is never repeated")
    print(f"commit {head} uncommitted-in-product-code: {bool(dirty)}; ledger so far: {totals(a.ledger)}", flush=True)
    db = LendingDB(a.pgdata).start()
    try:
        spec = CONVERSATIONS[a.part]
        rec = Recorder(a.part, out, db, LLMChat(url=a.url, max_tokens=3000, timeout=240), Path(a.ledger), spec["cap"])
        (out / "meta.json").write_text(json.dumps({"commit": head, "uncommitted_changes": dirty, "url": a.url, "started": time.time(), "cap": spec["cap"]}, indent=1))
        run_conversation(rec, spec["steps"])
        print(f"done {a.part}: consultation calls {rec.con.total_calls()}, ledger {totals(a.ledger)}", flush=True)
    finally:
        db.close()


if __name__ == "__main__":
    main()
