"""Offline demonstration scenarios for frozen V1.2.1 (scripted model, synthetic fixture, embedded PostgreSQL; no provider, no GPU, no network).
Drives the PUBLIC Consultation API exactly as the Streamlit app's buttons do, and writes one markdown transcript per scenario to demo/transcripts/.
SCRIPTED: the 'model' replays a fixed proposal; these demonstrations show the application's mechanisms (plan, SQL, approval, verification, export, refusal, single-use approval, withholding of a wrong dataset), not model capability.
Usage (from the repository root): python demo/run_demos.py [d1 d2 d3 d4]"""
import io, json, sys, tempfile, threading, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evaluation" / "harness"))
OUT = Path(__file__).resolve().parent / "transcripts"
OUT.mkdir(exist_ok=True)
from nl2sql.consultant.data import LendingDB  # noqa: E402
from tests.test_m22 import Script, col, need  # noqa: E402
from nl2sql.consultant.service import Consultation, default_engine  # noqa: E402
import ep2_dataplane as E2  # noqa: E402  (plans reused from the E-P2 harness)


def mk(db, tmp, operators=True):
    s = Script()
    return Consultation(default_engine(db.reader_dsn, s), state_dir=Path(tmp), operators=operators), s


def asst(c, start=0):
    return [m["text"] for m in c.ws.messages[start:] if m["role"] == "assistant"]


def tbl(rows, cols):
    return "\n".join(["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)] + ["| " + " | ".join(str(x) for x in r) + " |" for r in rows])


def d1(db, tmp):
    c, s = mk(db, tmp / "d1")
    pl = E2.plan_for("J", None)
    s.actions.append({"action": "plan", "reply": "Here is the plan.", "plan": pl})
    req = "Build me a modeling dataset for cash-loan applicants with a known outcome: income plus how many bureau credits and previous applications each has, how many were approved, and how many instalments are on file."
    c.send(req)
    gen = c.generate_sql()
    run = c.run()
    pre_state = run.state
    out = c.approve(run.run_id)
    ds = c.ws.get("dataset"); v = c.ws.get("validation") or {}
    buf = io.BytesIO(); c.export_to(buf); z = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    md = ["# D1: one consultation to a verified, exported modeling dataset", "", "SCRIPTED model; synthetic 3,300-applicant fixture; frozen V1.2.1. The proposal below is fixed; what is shown is the application's own plan check, SQL compilation, approval gate, verification and export.", "",
          f"**User request:** {req}", "", "## 1. Typed plan accepted by the application", "", tbl([[x["name"], x.get("aggregation", "none"), ", ".join(x["sources"])] for x in c.ws.plan["columns"]], ["column", "aggregation", "sources"]), "",
          f"Population: `{c.ws.plan['population_filter']}`; grain: {c.ws.plan['grain']}; target: `{c.ws.plan['target']}`", "", f"## 2. SQL the user is asked to approve (state before approval: `{pre_state}`; no rows of the dataset have been read yet; only catalogue introspection, plan-only checks and the documented session-start value sampling have run)", "", "```sql", run.sql, "```", "",
          f"## 3. After approval (result: `{out['action']}`)", "", f"Verification: ok = {v.get('ok')}, computation = {v.get('computation')}", "", tbl([[x["id"], x["status"]] for x in v.get("checks", [])], ["check", "status"]), "",
          f"## 4. Delivered dataset: {len(ds['rows'])} rows x {len(ds['columns'])} columns", "", tbl([[str(x)[:14] for x in r] for r in ds["rows"][:5]], ds["columns"]), "", f"## 5. Export contents", "", "\n".join(f"- `{i.filename}` ({i.file_size:,} bytes)" if i.filename != "specification.json" else f"- `{i.filename}` (about {round(i.file_size, -3):,} bytes; the exact size varies by a few bytes between runs because the file records timestamps and stage timings)" for i in z.infolist()), "",
          "Model calls in this scripted run: %d (all scripted)." % len(s.seen)]
    return "d1_verified_dataset.md", md


def d2(db, tmp):
    c, s = mk(db, tmp / "d2")
    req = "I want a month-by-month forecast of the expected number of defaults for next year, per applicant."
    out = c.send(req)
    md = ["# D2: an unsupported objective is refused by a deterministic gate, before any model call", "", "SCRIPTED fixture; the model was **not called** (scripted model requests: %d)." % len(s.seen), "", f"**User request:** {req}", "", f"**Application action:** `{out.get('action')}`", "",
          "**What the user sees:**", "", *[f"> {m}" for m in asst(c)], "", f"Gaps recorded: `{json.dumps(out.get('gaps'), default=str)[:600]}`", "", f"Datasets published: {len(c.ws.deliveries)}"]
    return "d2_unsupported_refused.md", md


def d3(db, tmp):
    c, s = mk(db, tmp / "d3")
    s.actions.append({"action": "plan", "plan": E2.plan_for("F", None)})
    c.send("Give me income, credit amount, age in days, external score and education for cash-loan applicants with a known outcome.")
    c.generate_sql()
    run = c.run()
    res, lock, bar = [], threading.Lock(), threading.Barrier(3)

    def go():
        bar.wait()
        r = c.approve(run.run_id)
        with lock:
            res.append(r.get("action"))
    ts = [threading.Thread(target=go) for _ in range(3)]
    [t.start() for t in ts]; [t.join() for t in ts]
    md = ["# D3: an approval is single-use, even with three simultaneous clicks", "", "SCRIPTED fixture.", "", f"Three threads approved the same run at the same instant. Outcomes: `{sorted(res)}`.", "",
          f"Published deliveries: {len(c.ws.deliveries)} (expected 1). The other two approvers were told the approval was already used and nothing was re-run:", "", *[f"> {m[:240]}" for m in asst(c)[-2:]]]
    return "d3_single_use_approval.md", md


def d4(db, tmp):
    c, s = mk(db, tmp / "d4", operators=False)                          # governed model-written SQL path: the model's SQL is checked against the plan after execution
    pl = E2.plan_for("F", None)
    s.actions.append({"action": "plan", "plan": pl})
    c.send("Give me income, credit amount, age in days, external score and education for cash-loan applicants with a known outcome.")
    wrong = ("SELECT a.sk_id_curr, a.target, a.amt_income_total, a.amt_credit, a.days_birth, a.ext_source_2, a.name_education_type FROM hc.application a "
             "WHERE a.name_contract_type = 'Cash loans'")                    # forgets the 'known outcome' population rule
    s.sql.append(wrong)
    c.generate_sql()
    run = c.run()
    out = c.approve(run.run_id)
    v = c.ws.get("validation") or {}
    md = ["# D4: a wrong dataset is withheld, not published", "", "SCRIPTED model-written SQL (the governed model-SQL path, not the reviewed operators). The scripted SQL **omits the population rule** the plan promised (`target IS NOT NULL`).", "",
          "```sql", wrong, "```", "", f"**Application action after approval:** `{out['action']}`; datasets published: {len(c.ws.deliveries)}", "", "**What the user sees:**", "", *[f"> {m[:600]}" for m in asst(c)[-2:]], "",
          tbl([[x["id"], x["status"], str(x.get("detail", ""))[:110]] for x in v.get("checks", []) if x["status"] != "pass"], ["check", "status", "detail"]) if v.get("checks") else ""]
    return "d4_wrong_population_withheld.md", md


if __name__ == "__main__":
    which = sys.argv[1:] or ["d1", "d2", "d3", "d4"]
    with tempfile.TemporaryDirectory(prefix="demo-") as t, LendingDB(Path(t) / "pg", applicants=3000, unlabeled=300) as db:
        tmp = Path(t)
        for w in which:
            name, md = globals()[w](db, tmp)
            (OUT / name).write_text("\n".join(md) + "\n")
            print("wrote", name)
