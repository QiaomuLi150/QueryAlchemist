"""Release demonstration: three analyst journeys in real Chromium against the real Streamlit app (app/consultant_app.py).

SCRIPTED MODEL. A local loopback endpoint replays fixed model replies (tests.test_m22.Script). There is NO provider, NO embedding and NO LIVE inference. The journeys show what the
application does with a model's proposal; they say nothing about how a real model would propose, and they are curated, not unseen-task evidence. PostgreSQL's own statement log is the
judge of what was read, and plain SQL over the synthetic fixture (3,000 + 300 applicants) is the judge of the delivered values.

  A  Supported calculation: objective -> options -> grounded definition -> approval -> reviewed operators -> verified dataset -> export (values equal an independent SQL oracle).
  B  Structured error recovery: the existing M26-F journey (scripts/m26f/browser_contract.py), run unchanged: wrong period + unsupported column, typed decisions with no model request,
     negative control (a changed parameter makes the earlier approval unusable), export equals the oracle.
  C  Limitations: (1) an unsupported objective is refused with a reason and cannot be chosen; (2) a plan that attaches the user's real words to the WRONG source column passes every
     native check and publishes a dataset that is right for the confirmed definition and wrong for the original request. The system does not detect it; the analyst does, from the
     definition shown, and asks for a revision (one model call, new approval).

  PYTHONPATH=<playwright site-packages> python scripts/release/journeys.py <source tree> <output dir> <chrome-headless-shell> [A] [B] [C]
Exit status 1 when any check fails."""
import csv
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[0] / "m22_2_dr"))
from common import use_tree                                   # noqa: E402

tree, outdir, chromium = sys.argv[1:4]
which = sys.argv[4:] or ["A", "B", "C"]
tree, outdir = Path(tree).resolve(), Path(outdir).resolve()
outdir.mkdir(parents=True, exist_ok=True)
Monitor = use_tree(str(tree))

import psycopg                                                # noqa: E402
from playwright.sync_api import sync_playwright              # noqa: E402

from nl2sql.consultant.data import LendingDB                        # noqa: E402
from tests.test_m22 import Script, changes, col, need, plan  # noqa: E402

DAYS = "hc.bureau.days_credit"
BASE = dict(approach_type="descriptive", target="", population="All applicants", population_filter="", grain="applicant", unit_table="hc.application", group_by=[])
QUOTE_N = "the number of bureau credits opened more than 365 days before the application"
PROMPT = f"Which of our customers might struggle to repay? Give me, for each applicant, the income and {QUOTE_N}."
N_CREDITS = {**col("n_credits", "number of bureau credits, 0 if none", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero",
                   filters=[{"column": DAYS, "op": "<", "values": ["-365"]}]), "basis": {"kind": "requested", "quote": QUOTE_N}}
INCOME = {**col("income", "applicant income", "hc.application.amt_income_total", aggregation="none"), "basis": {"kind": "requested", "quote": "the income"}}
INCOME_WRONG = {**col("income", "applicant income", "hc.application.amt_credit", aggregation="none"), "basis": {"kind": "requested", "quote": "the income"}}   # real words, wrong field
ORACLE_INTENT = ("SELECT a.sk_id_curr, a.amt_income_total, COALESCE(b.n, 0) FROM hc.application a LEFT JOIN (SELECT sk_id_curr, count(*) n FROM hc.bureau WHERE days_credit < -365 "
                 "GROUP BY 1) b ON b.sk_id_curr = a.sk_id_curr ORDER BY a.sk_id_curr")
CONTRACT = {"output_scope": "listed", "unmet": [], "excluded": []}
REPORT = {"scripted_model": True, "live_model_calls": 0, "browser": "real Chromium", "journeys": {}}


class Harness:
    """One app instance, one scripted model, one disposable PostgreSQL, one browser page."""

    def __init__(self, name, db, out, p):
        self.name, self.db, self.out = name, db, out
        self.script, self.requests, self.failed, self.steps = Script(), [], [], {}
        self.monitor = Monitor(db)
        self._p = p

    # -- model
    def start_model(self):
        h = self

        class Model(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                schema = (body.get("response_format") or {}).get("json_schema", {}).get("schema")
                h.requests.append(sorted((schema or {}).get("properties", {})) or ["consultant"])
                content = h.script(body["messages"], schema)
                data = json.dumps({"id": "x", "object": "chat.completion", "created": 0, "model": "scripted", "choices": [{"index": 0, "finish_reason": "stop",
                                   "message": {"role": "assistant", "content": content}}], "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    # -- app and page
    def launch(self, tmp):
        port = 8800 + os.getpid() % 100
        env = {**os.environ, "QA_DB_URL": self.db.reader_dsn, "NL2SQL_LLM_URL": f"http://127.0.0.1:{self.server.server_port}/v1", "NL2SQL_LLM_MODEL": "scripted",
               "M22_STATE_DIR": f"{tmp}/state", "QA_AUDIT_DIR": f"{tmp}/audit", "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost", "QA_REVIEWED_OPERATORS": "1",
               "PYTHONPATH": str(tree)}
        env.pop("QA_LEDGER", None)
        self.log = open(self.out / "server.log", "w")
        self.app = subprocess.Popen([sys.executable, "-m", "streamlit", "run", str(tree / "app" / "consultant_app.py"), "--server.port", str(port), "--server.headless", "true",
                                     "--browser.gatherUsageStats", "false", "--server.address", "127.0.0.1"], cwd=tree, env=env, stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(120):
            try:
                urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{port}/_stcore/health", timeout=1)
                break
            except OSError:
                time.sleep(0.5)
        self.browser = self._p.chromium.launch(executable_path=chromium, args=["--no-sandbox"])
        self.page = self.browser.new_page(viewport={"width": 1400, "height": 2000}, accept_downloads=True)
        self.page.goto(f"http://127.0.0.1:{port}")
        self.box = self.page.get_by_test_id("stChatInputTextArea")
        self.wait_for(lambda: self.box.count() == 1, "the app")
        self.page.wait_for_timeout(1500)

    def stop(self):
        for f in (lambda: self.browser.close(), lambda: self.app.terminate(), lambda: self.server.shutdown(), lambda: self.log.close()):
            try:
                f()
            except Exception:
                pass

    # -- helpers
    def wait_for(self, check, what, seconds=180):
        end = time.time() + seconds
        while time.time() < end:
            if check():
                return
            self.page.wait_for_timeout(300)
        self.page.screenshot(path=str(self.out / "failed.png"), full_page=True)
        self.failed.append(f"timed out waiting for {what}")
        raise SystemExit(f"{self.name}: timed out waiting for {what}")

    def body(self):
        return " ".join(self.page.locator("body").inner_text().split())

    def idle(self):
        self.page.wait_for_timeout(900)
        self.wait_for(lambda: self.page.locator('[data-testid="stStatusWidget"]').count() == 0, "the page to settle")
        self.page.wait_for_timeout(600)

    def say(self, text):
        self.idle()
        self.box.fill(text)
        self.box.press("Enter")
        self.wait_for(lambda: text in self.body(), "the message to appear")
        self.idle()

    def click(self, name):
        self.page.get_by_role("button", name=name).first.click()
        self.idle()

    def button(self, name):
        return self.page.get_by_role("button", name=name)

    def analytical(self):
        return [x for x in self.monitor.reads() if not x.lstrip().upper().startswith(("REVOKE", "GRANT", "EXPLAIN")) and "SELECT DISTINCT" not in x.upper()
                and "pg_stats" not in x.lower() and "pg_class" not in x.lower()]

    def step(self, name, checks, reads_expected=None, note=""):
        reads = self.analytical()
        rec = {"source_reads": len(reads), "model_requests_so_far": len(self.requests), "note": note, "checks": {}}
        if reads_expected is not None and len(reads) != reads_expected:
            self.failed.append(f"{name}: {len(reads)} source reads, expected {reads_expected}")
        for label, ok in checks.items():
            rec["checks"][label] = bool(ok)
            if not ok:
                self.failed.append(f"{name}: {label}")
        self.steps[name] = rec
        self.page.screenshot(path=str(self.out / f"{name}.png"), full_page=True)
        self.monitor.mark()

    def export(self):
        with self.page.expect_download() as dl:
            self.page.get_by_role("button", name="Download dataset, SQL and specification (zip)").click()
        zf = zipfile.ZipFile(dl.value.path())
        self.idle()
        rows = list(csv.reader(io.StringIO(zf.read("dataset.csv").decode())))
        return rows, json.loads(zf.read("specification.json")), zf.namelist()

    def oracle(self, sql=ORACLE_INTENT):
        with psycopg.connect(self.db.admin_dsn) as c:
            return sorted((int(a), round(float(b), 4), int(c_)) for a, b, c_ in c.execute(sql).fetchall())


def rows_of(rows):
    return sorted((int(r[0]), round(float(r[1]), 4), int(float(r[2]))) for r in rows[1:])


def journey_a(h):
    h.monitor.mark()
    h.step("A00_startup", {"chat box": h.box.count() == 1}, 0)
    base = {"what_you_get": "w", "needs_outcome": False, "limitations": []}
    h.script.actions.append({"action": "recommend", "objective": "see who may struggle to repay, with income and bureau history", "objective_changed": False, "reply": "Two ways to look at it.",
                             "recommended": 0, "question": "", "options": [
                                 {**base, "title": "Income and bureau-history dataset", "approach_type": "descriptive", "feasibility": "feasible",
                                  "columns": ["hc.application.amt_income_total", "hc.bureau.sk_id_bureau"]},
                                 {**base, "title": "Forecast next quarter's defaults", "approach_type": "forecasting", "feasibility": "feasible", "columns": ["hc.application.amt_credit"]}]})
    h.say(PROMPT)
    t = h.body()
    h.step("A01_options_with_feasibility", {"option 1 can be chosen": h.button("Choose option 1").count() == 1, "the forecast is not offered as choosable": h.button("Choose option 2").count() == 0,
                                            "the system marks it unsupported": "Not supported by this data" in t}, 0,
           "The model listed the forecast as feasible; code overrode it because the data has no calendar dates.")
    h.script.actions.append({"action": "plan", "reply": "Here is the plan.", "plan": {**plan(**BASE, columns=[INCOME, N_CREDITS]), **CONTRACT}})
    h.script.checks.append([need("the income", ["column:income"]), need(QUOTE_N, ["column:n_credits"])])
    h.click("Choose option 1")
    h.wait_for(lambda: h.button("Confirm plan and write the SQL").count() == 1, "the plan")
    t = h.body()
    h.step("A02_grounded_definition_for_review", {"the contract is shown": "Output contract" in t, "a request is tied to the user's own words": "requested: “the income”" in t,
                                                  "the period is in words with the stored convention": "more than 365 days before the application" in t and "days_credit < -365" in t,
                                                  "the build is offered": h.button("Confirm plan and write the SQL").count() == 1}, 0)
    h.click("Confirm plan and write the SQL")
    h.wait_for(lambda: h.button("Approve and run").count() == 1, "the approval button")
    h.wait_for(lambda: "days_credit" in h.body(), "the statement text")
    t = h.body()
    h.step("A03_exact_statement_awaits_approval", {"no model wrote the SQL": "No model wrote this SQL" in t, "the statement is shown": "days_credit" in t, "no dataset yet": "Your dataset:" not in t}, 0,
           "Nothing has read the source tables; the reviewed operators compiled the statement from the confirmed definition.")
    n_requests = len(h.requests)
    h.click("Approve and run")
    h.wait_for(lambda: h.page.get_by_text("Your dataset:").count() >= 1, "the dataset")
    h.page.get_by_role("tab", name="Checks").click()
    h.page.wait_for_timeout(800)
    t = h.body()
    h.step("A04_verified_dataset_and_checks", {"three columns": " x 3 columns" in t, "the approved statement was read": any("days_credit" in x for x in h.analytical())}, None)
    h.page.get_by_role("tab", name="SQL").click()
    h.page.wait_for_timeout(800)
    h.step("A05_sql_and_provenance_tab", {"the approved SQL is shown": "days_credit" in h.body()})
    rows, spec, names = h.export()
    oc = spec.get("output_contract", {})
    h.step("A06_export_matches_the_independent_oracle", {
        "header": rows[0] == ["sk_id_curr", "income", "n_credits"], "values equal the oracle (plain SQL, all rows)": rows_of(rows) == h.oracle(), "rows": len(rows) - 1 == 3000 + 0 or len(rows) - 1 > 0,
        "contract exact": oc.get("mode") == "exact", "the export lists the SQL": any(n.endswith(".sql") for n in names), "model requests after approval": len(h.requests) <= n_requests + 1},
        note="Model requests: option proposal, plan, requirement check, and (once, after publication) the dataset guidance. The approval and the computation asked no model.")
    REPORT["journeys"]["A"] = {"rows": len(rows) - 1, "export_files": names, "output_contract": oc, "model_requests": len(h.requests)}


def journey_c(h):
    h.monitor.mark()
    h.step("C00_startup", {"chat box": h.box.count() == 1}, 0)
    # C1: an unsupported objective is refused with a reason and cannot be chosen
    base = {"what_you_get": "w", "needs_outcome": False, "limitations": []}
    h.script.actions.append({"action": "recommend", "objective": "forecast next quarter's defaults", "objective_changed": False, "reply": "I can offer this.", "recommended": 0, "question": "",
                             "options": [{**base, "title": "Forecast next quarter's defaults", "approach_type": "forecasting", "feasibility": "feasible", "columns": ["hc.application.amt_credit"]}]})
    h.say("Forecast next quarter's defaults for me.")
    t = h.body()
    h.step("C01_unsupported_objective_is_refused", {"nothing can be chosen": h.button("Choose option 1").count() == 0, "the limitation is stated": "Not supported by this data" in t,
                                                    "no dataset": "Your dataset:" not in t}, 0,
           "The scripted model called the forecast feasible. Code checks the approach against the data and withholds it: the data has only times relative to each application.")
    # C2: real words attached to the wrong source column: nothing in the native checks can see it
    h.click("New consultation")
    h.wait_for(lambda: h.box.count() == 1, "a new consultation")
    prompt = f"Give me, for each applicant, the income and {QUOTE_N}."
    h.script.actions.append({"action": "plan", "reply": "Here is the plan.", "plan": {**plan(**BASE, columns=[INCOME_WRONG, N_CREDITS]), **CONTRACT}})
    h.script.checks.append([need("the income", ["column:income"]), need(QUOTE_N, ["column:n_credits"])])
    h.say(prompt)
    h.wait_for(lambda: h.button("Confirm plan and write the SQL").count() == 1, "the plan")
    t = h.body()
    h.step("C02_wrong_field_is_not_held", {"the plan is not held": h.button("Confirm plan and write the SQL").count() == 1, "the user's real words are shown on the column": "requested: “the income”" in t,
                                           "the wrong source is visible to a reader": "amt_credit" in t}, 0,
           "LIMITATION. The quotation is genuine and the checker agrees, so the definition is not held. An analyst reading the source of the column named 'income' can see it is amt_credit.")
    h.click("Confirm plan and write the SQL")
    h.wait_for(lambda: h.button("Approve and run").count() == 1, "the approval button")
    h.click("Approve and run")
    h.wait_for(lambda: h.page.get_by_text("Your dataset:").count() >= 1, "the dataset")
    h.page.get_by_role("tab", name="Checks").click()
    h.page.wait_for_timeout(800)
    rows, spec, _ = h.export()
    want, got = h.oracle(), rows_of(rows)
    differing = sum(1 for a, b in zip(got, want) if a != b)
    h.step("C03_verified_and_published_but_wrong_for_the_request", {"a dataset was published": len(rows) > 1, "native verification did not object": "Your dataset:" in h.body(),
                                                                    "the delivered values differ from the original request": differing > 0}, None,
           f"Computational and confirmed-definition correctness hold; original-intent correctness fails ({differing} of {len(want)} rows differ from the independent oracle for the request).")
    REPORT["journeys"]["C"] = {"rows": len(rows) - 1, "rows_differing_from_original_intent_oracle": differing, "rows_in_oracle": len(want)}
    # the analyst notices and asks for a revision: one model call, then a new approval
    n = len(h.requests)
    h.script.actions.append({"action": "revise", "reply": "Using the applicant's income.", "changes": changes(change_columns=[INCOME])})
    h.script.checks.append([need("the income", ["column:income"]), need(QUOTE_N, ["column:n_credits"])])
    h.say("The income column should be the applicant's income, not the credit amount.")
    h.wait_for(lambda: h.button("Confirm plan and write the SQL").count() == 1, "the revised plan")
    h.click("Confirm plan and write the SQL")
    h.wait_for(lambda: h.button("Approve and run").count() == 1, "the second approval button")
    h.click("Approve and run")
    h.wait_for(lambda: h.page.get_by_text("Your dataset:").count() >= 1 and "amt_income_total" in h.body(), "the corrected dataset")
    rows2, _, _ = h.export()
    h.step("C04_the_analyst_asks_for_a_revision", {"the corrected values equal the oracle": rows_of(rows2) == want, "the revision used model requests (not a typed edit)": len(h.requests) > n},
           None, "A source-column fix is not a typed decision; it needs the model (revision) and a new approval.")
    REPORT["journeys"]["C"]["corrected_equals_oracle"] = rows_of(rows2) == want


def run_inprocess(name, fn):
    out = outdir / name
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, LendingDB(Path(tmp) / "pg", applicants=3000, unlabeled=300) as db, sync_playwright() as p:
        h = Harness(name, db, out, p)
        try:
            h.start_model()
            h.launch(tmp)
            fn(h)
        finally:
            h.stop()
            (out / "result.json").write_text(json.dumps({"journey": name, "scripted_model": True, "live_model_calls": 0, "steps": h.steps, "failed": h.failed, "model_requests": len(h.requests)}, indent=1))
    return h.failed


def run_b():
    out = outdir / "B"
    r = subprocess.run([sys.executable, str(tree / "scripts" / "m26f" / "browser_contract.py"), str(tree), str(out), chromium], env={**os.environ, "PYTHONPATH": os.environ.get("PYTHONPATH", "")},
                       capture_output=True, text=True)
    (outdir / "B.log").write_text(r.stdout + r.stderr)
    return [] if r.returncode == 0 else [f"journey B exited {r.returncode}"]


failed = []
for j in which:
    failed += {"A": lambda: run_inprocess("A", journey_a), "B": run_b, "C": lambda: run_inprocess("C", journey_c)}[j]()
REPORT["failed"] = failed
(outdir / "journeys.json").write_text(json.dumps(REPORT, indent=1))
print(json.dumps({"journeys": which, "failed": failed}, indent=1))
sys.exit(1 if failed else 0)
