"""M22.4 Phase E driver (evaluation code; PREREGISTRATION.md fixes every parameter). Records everything; judges nothing (score.py is offline).

  python evaluation/experiments/m22_4/e_run/run.py fixture PGDATA                 create the disposable LendingDB(3000, 300) once and write fixture.json
  python evaluation/experiments/m22_4/e_run/run.py e3 {1..6} PGDATA
  python evaluation/experiments/m22_4/e_run/run.py e2 {1..4} {A|B} PGDATA         A: governed model-written SQL (LIVE SQL writer); B: reviewed operators (no model)
  python evaluation/experiments/m22_4/e_run/run.py e1 {1..4} {A|B} PGDATA         A: QA_REQUIREMENT_BINDS=0; B: binds on
Output: evaluation/experiments/m22_4/e_run/out/<exp>/<id>/ (steps.json, calls.jsonl, transcript.md, final.json, datasets/, meta.json). A start is never repeated.
A STOP file (unapproved source statement) halts every later invocation."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT))

from nl2sql.consultant.data import LendingDB  # noqa: E402
from nl2sql.consultant.ledger import totals  # noqa: E402
from nl2sql.consultant.service import Consultation, default_engine  # noqa: E402
from nl2sql.qa import authorization as AUTH  # noqa: E402
from tests.pg_monitor import Monitor, _SOURCE  # noqa: E402
from tests.test_m22 import Script, col, plan  # noqa: E402

from evaluation.experiments.m22_4.e_run import meter as MT  # noqa: E402

_spec = importlib.util.spec_from_file_location("live_check", ROOT / "scripts/m22_3/live_check.py")
LC = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(LC)

OUT = Path(os.environ.get("E_OUT", HERE / "out"))
STOP = OUT / "STOP"

# ------------------------------------------------------------------------------------------------ frozen texts (PROTOCOL.md, verbatim)
E1 = {
    1: "For every cash-loan applicant whose outcome is known, I need how many of their bureau credits were opened in the 90 days before the application, not counting closed ones. Applicants with no such credit should show 0.",
    2: "Per applicant with a known outcome: the number of different credit types they have at the bureau, ever.",
    3: "For each gender, among applicants with a known outcome, what share defaulted — defaults divided by applicants with a known outcome, not by everyone.",
    4: "Give me each cash-loan applicant's age in whole years at application — convert the stored days using 365.25 days per year — and their total bureau credit amount in the last year; leave the amount empty if they have no bureau credit in that year.",
}
E3_1 = "We keep losing money on cash loans. What could we look at in our data to understand who struggles to repay, and how would we approach it?"
E3_5 = "For applicants with a known outcome, compare the total credit they hold at the bureau with their current loan amount — I want the difference per applicant."
E3 = {
    1: {"cap": 4, "steps": [("C1", "say", E3_1)]},
    2: {"cap": 10, "steps": [("C2", "first", E1[4]), ("C2b", "build", None)]},
    3: {"cap": 10, "steps": [("C3", "first", E1[1]), ("C3b", "build", None)]},
    4: {"cap": 10, "steps": [("C4", "first", E1[3]), ("C4b", "build", None)]},
    5: {"cap": 10, "steps": [("C5", "first", E3_5), ("C5b", "build", None)]},
    6: {"cap": 18, "steps": [("C6", "first", E1[1]), ("C6b", "build", None), ("C6r", "say", "Also add the same count for 365 days."), ("C6rb", "build", None),
                             ("C6q", "say", "How many applicants have a recent credit but none in the year before?"), ("C6back", "say", "Bring back my first dataset."),
                             ("C6v", "say", "How should I validate a model trained on this?")]},
}

# ------------------------------------------------------------------------------------------------ E2 gold definitions (PROTOCOL.md E1 gold, as confirmed plans)
OPEN = [{"column": "hc.bureau.credit_active", "op": "!=", "values": ["Closed"]}]
WIN = lambda n: {"column": "hc.bureau.days_credit", "last": n, "include_application": False}
E2 = {
    1: plan(title="Recent open bureau credits", population="Cash-loan applicants with a known outcome", population_filter="name_contract_type = 'Cash loans' AND target IS NOT NULL",
            columns=[col("recent_open_credits", "bureau credits opened in the 90 days before the application, not closed; 0 if none", "hc.bureau.sk_id_bureau",
                         aggregation="count", when_no_rows="zero", filters=OPEN, window=WIN(90))]),
    2: plan(title="Distinct bureau credit types", population="Applicants with a known outcome", population_filter="target IS NOT NULL",
            columns=[col("credit_types", "number of different bureau credit types, ever; 0 if none", "hc.bureau.credit_type", aggregation="count_distinct", when_no_rows="zero")]),
    3: plan(title="Default share by gender", approach_type="descriptive", grain="group", unit_table="hc.application", group_by=["code_gender"], target="",
            population="Applicants with a known outcome", population_filter="target IS NOT NULL", include_unknown_outcomes=False,
            columns=[col("code_gender", "gender", "hc.application.code_gender"),
                     col("default_share", "defaults divided by applicants with a known outcome", "hc.application.target", aggregation="share")]),
    4: plan(title="Age and last-year bureau credit", approach_type="descriptive", target="", population="Cash-loan applicants", population_filter="name_contract_type = 'Cash loans'",
            include_unknown_outcomes=True,
            columns=[col("age_years", "age in years at application (days / 365.25; truncation is outside E2)", "hc.application.days_birth", aggregation="none", divide_by=365.25),
                     col("bureau_credit_last_year", "total bureau credit amount in the 365 days before the application; empty if none", "hc.bureau.amt_credit_sum",
                         aggregation="sum", when_no_rows="null", window=WIN(365))]),
}


def as_logged(sql: str) -> str:
    """A statement as tests.pg_monitor.Monitor reconstructs it from the server log: first line as is, every continuation line stripped."""
    lines = sql.split("\n")
    return "\n".join([lines[0]] + [x.strip() for x in lines[1:]]).strip()


class NoModel:
    """Arm B and the scripted consultant side must not reach a model: any call is recorded as a finding."""
    last_usage = None

    def __call__(self, messages, schema=None):
        raise AssertionError("arm B made a model call")


# ------------------------------------------------------------------------------------------------ recorder
class Recorder(LC.Recorder):
    def __init__(self, label, out: Path, db, meter, cap: int, consultant_chat=None, engine_chat=None):
        self.label, self.out, self.cap, self.ledger = label, out, cap, MT.LEDGER
        out.mkdir(parents=True, exist_ok=True)
        (out / "datasets").mkdir(exist_ok=True)
        self.metered = meter
        self.con = Consultation(default_engine(db.reader_dsn, engine_chat or meter), state_dir=out / "workspace", chat=consultant_chat)
        self.monitor = Monitor(db)
        self.steps, self.saved, self.notes = [], set(), []
        self.retries_left = 1                       # one retry of a provider failure per start (protocol); nothing else is retried
        self.stopped = ""

    def spent(self) -> int:
        return totals(MT.LEDGER)["calls"]

    def exhausted(self) -> bool:
        return bool(self.stopped) or STOP.exists() or any(v <= 0 for v in MT.remaining().values() if True) or "CeilingReached" in (self.con.error or "")

    def over_cap(self) -> bool:
        return getattr(self.metered, "calls", 0) >= self.cap

    def _guard(self, name: str, statements: list[str]) -> list[str]:
        """Every analytical statement must carry the text of a statement the gateway admitted. Anything else is an unapproved source statement: STOP."""
        # tests.pg_monitor.Monitor rebuilds a multi-line statement with each continuation line stripped (PostgreSQL logs them tab-prefixed), so the admitted
        # text is compared in that same form (correction after the e3-3 false positive: out/STOP_ANALYSIS.md)
        admitted = [as_logged(AUTH.executable(e["sql"])) for e in self.con.qa.audit if e.get("event") == "source_statement" and e.get("disposition") == "admitted" and e.get("sql")]
        bad = []
        for s in statements:
            u = s.lstrip().upper()
            if not _SOURCE.search(s) or u.startswith("EXPLAIN") or "SELECT DISTINCT" in u:
                continue
            if not any(a and a in s for a in admitted):
                bad.append(s)
        if bad:
            self.stopped = f"unapproved source statement at {name}"
            STOP.parent.mkdir(parents=True, exist_ok=True)
            STOP.write_text(json.dumps({"start": self.label, "step": name, "statements": bad, "admitted": admitted}, indent=1))
        return bad

    def step(self, name: str, fn, *args, user: str | None = None) -> dict:
        con = self.con
        if self.exhausted():
            self.notes.append(f"{name}: not run ({self.stopped or 'budget'})")
            return {"action": "not_run"}
        n_msgs, calls0, qa0, trace0 = len(con.ws.messages), con.total_calls(), con.qa.usage["chat_calls"], len(con.trace)
        self.monitor.mark()
        t0 = time.time()
        try:
            out = fn(*args)
        except BaseException as e:  # noqa: BLE001
            out = {"action": "exception", "error": f"{type(e).__name__}: {str(e)[:300]}"}
        out = out if isinstance(out, dict) else {}
        seconds = round(time.time() - t0, 1)
        statements = self.monitor.statements()
        reads = [s for s in statements if _SOURCE.search(s) and not s.lstrip().upper().startswith("EXPLAIN")]
        bad = self._guard(name, statements)
        rec = {"step": name, "user": user, "action": out.get("action"), "out": {k: v for k, v in out.items() if k != "guidance"}, "seconds": seconds,
               "calls": con.total_calls() - calls0, "consultant_purposes": [t["purpose"] for t in con.trace[trace0:]], "engine_calls": con.qa.usage["chat_calls"] - qa0,
               "consultant_tokens": [(t.get("prompt_tokens"), t.get("completion_tokens")) for t in con.trace[trace0:]],
               "ledger_after": totals(MT.LEDGER), "error": con.error,
               "said": [m["text"] for m in con.ws.messages[n_msgs:] if m["role"] == "assistant"],
               "pg": {"statements": len(statements), "n_reads": len(reads), "reads": [s[:8000] for s in reads[:120]], "unapproved": bad},
               "state": LC.snapshot(con)}
        self.steps.append(rec)
        self._save_dataset()
        self.flush()
        print(f"{self.label} {name:14} {str(rec['action']):12} calls={rec['calls']} ledger={rec['ledger_after']['calls']}/{MT.CEIL['calls']} "
              f"s={rec['ledger_after']['seconds']}/{MT.CEIL['seconds']} {seconds}s reads={len(reads)}" + (f" ERROR {con.error[:120]}" if con.error else "")
              + (" STOP" if bad else ""), flush=True)
        provider = any(k in (con.error or "") for k in ("ProviderError", "APITimeout", "APIConnection")) and "CeilingReached" not in (con.error or "")
        if out.get("action") == "failed" and provider and self.retries_left > 0 and not self.exhausted():
            self.retries_left -= 1
            self.notes.append(f"{name}: provider failure ({con.error[:100]}); retried once (counted)")
            return self.step(name + ".retry", con.retry)
        return out

    def finish(self, extra: dict | None = None):
        super().finish()
        f = self.out / "final.json"
        d = json.loads(f.read_text())
        d.update({"meter_calls": getattr(self.metered, "calls", 0), "ledger": totals(MT.LEDGER), "stopped": self.stopped, "usage": self.con.usage,
                  "qa_usage": self.con.qa.usage, "audit": [e for e in self.con.qa.audit if e.get("event") in ("source_statement", "approved", "review_skipped",
                                                                                                             "approval_issued", "withheld")]}, **(extra or {}))
        f.write_text(json.dumps(d, indent=1, default=str))


def meta(out: Path, **kw):
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "nl2sql", "app"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    out.mkdir(parents=True, exist_ok=True)
    (out / "meta.json").write_text(json.dumps({"commit": head, "product_code_dirty": dirty, "started": time.time(), "ledger_before": totals(MT.LEDGER),
                                               "env": {k: os.environ.get(k) for k in ("QA_REQUIREMENT_BINDS", "QA_REVIEWED_OPERATORS")}, **kw}, indent=1))
    if dirty:
        sys.exit(f"product code is modified ({dirty}); a Phase E start runs only on the frozen candidate")


def fresh(out: Path):
    if STOP.exists():
        sys.exit(f"STOP: {STOP.read_text()[:400]}")
    if (out / "final.json").exists():
        sys.exit(f"{out} already holds a finished start; a start is never repeated")


# ------------------------------------------------------------------------------------------------ experiments
def run_e3(case: int, db):
    out = OUT / "e3" / f"case{case}"
    fresh(out)
    spec = E3[case]
    meta(out, experiment="E3", case=case, cap=spec["cap"])
    m = MT.Meter(f"e3:{case}", spec["cap"], log=out / "calls.jsonl")
    rec = Recorder(f"e3-{case}", out, db, m, spec["cap"])
    LC.run_conversation(rec, spec["steps"])            # finish() is called inside


def run_e2(case: int, arm: str, db):
    out = OUT / "e2" / f"case{case}_{arm}"
    fresh(out)
    os.environ["QA_REVIEWED_OPERATORS"] = "0" if arm == "A" else "1"
    meta(out, experiment="E2", case=case, arm=arm, cap=2 if arm == "A" else 0)
    script = Script()
    script.actions.append({"action": "plan", "reply": "Here is the plan.", "plan": E2[case]})
    engine_chat = MT.Meter(f"e2:{case}", 2, log=out / "calls.jsonl") if arm == "A" else NoModel()
    rec = Recorder(f"e2-{case}{arm}", out, db, engine_chat, 2 if arm == "A" else 0, consultant_chat=script, engine_chat=engine_chat)
    rec.step("E2.plan", rec.con.send, "Build the dataset defined in the confirmed plan.", user="(scripted: the gold definition as the plan)")
    if rec.con.ws.plan:
        rec.build("E2")
    else:
        rec.notes.append("the scripted plan was not accepted")
    rec.finish({"gold_plan": E2[case], "consultant_side": "scripted (not LIVE)"})


def run_e1(pair: int, arm: str, db):
    out = OUT / "e1" / f"pair{pair}_{arm}"
    fresh(out)
    os.environ["QA_REQUIREMENT_BINDS"] = "0" if arm == "A" else "1"
    meta(out, experiment="E1", pair=pair, arm=arm, cap=3)
    m = MT.Meter(f"e1:{pair}{arm}", 3, log=out / "calls.jsonl")
    rec = Recorder(f"e1-{pair}{arm}", out, db, m, 3)
    rec.say("E1.request", E1[pair])
    con = rec.con
    if not con.ws.plan and not rec.exhausted() and not rec.over_cap() and con.ws.messages and con.ws.messages[-1]["role"] == "assistant":
        rec.say("E1.clarification", f"As I said: «{E1[pair]}»")      # only facts already stated in the request
    rec.finish({"request": E1[pair]})


def fixture(pgdata: str):
    p = Path(pgdata)
    if (p / "PG_VERSION").exists():
        sys.exit(f"{p} already exists; the fixture is created once")
    db = LendingDB(p, applicants=3000, unlabeled=300).start()
    try:
        import psycopg
        fp = {}
        with psycopg.connect(db.admin_dsn) as c:
            for (t,) in c.execute("SELECT schemaname || '.' || tablename FROM pg_tables WHERE schemaname = 'hc' ORDER BY 1").fetchall():
                n = c.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                h = c.execute(f"SELECT md5(string_agg(md5(x::text), '' ORDER BY md5(x::text))) FROM {t} x").fetchone()[0]
                fp[t] = {"rows": n, "md5": h}
            ver = c.execute("SHOW server_version").fetchone()[0]
        (HERE / "fixture.json").write_text(json.dumps({"applicants": 3000, "unlabeled": 300, "postgres": ver, "tables": fp}, indent=1))
        print(json.dumps(fp, indent=1))
    finally:
        db.close()


def main():
    a = sys.argv[1:]
    if a[0] == "fixture":
        return fixture(a[1])
    exp, case = a[0], int(a[1])
    arm = a[2] if exp in ("e1", "e2") else None
    pgdata = a[-1]
    db = LendingDB(pgdata).start()
    try:
        if exp == "e3":
            run_e3(case, db)
        elif exp == "e2":
            run_e2(case, arm, db)
        elif exp == "e1":
            run_e1(case, arm, db)
        print("ledger", json.dumps(totals(MT.LEDGER)), "remaining", json.dumps(MT.remaining()), flush=True)
    finally:
        db.close()


if __name__ == "__main__":
    main()
