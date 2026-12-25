"""M22 consultant: real PostgreSQL (synthetic lending data), scripted model. No network."""
import json
import zipfile
import io

import psycopg
import pytest

from nl2sql.consultant import claims
from nl2sql.consultant import consultant as C
from nl2sql.consultant import methodology as M
from nl2sql.consultant import dataset as D
from nl2sql.consultant import groups as G
from nl2sql.consultant.data import READER, LendingDB
from nl2sql.consultant.service import Consultation, default_engine, unverified_numbers
from nl2sql.consultant.workspace import Workspace, _core as Workspace_core
from nl2sql.qa import authorization as AUTH
from nl2sql.qa.engine import ProbeExecutor, ProbeRefused
from nl2sql.qa.session import AWAITING, ProviderError
from nl2sql.qa.sqlguard import check_functions


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("lending"), applicants=400, unlabeled=40) as d:
        yield d


def approved(c, sql: str = ""):
    """For tests that call the database layer directly: a grant over everything the test connection may read, approving `sql` (the one statement it admits as
    APPROVED); its verification reads follow the relation-level library contract."""
    return c.engine.granted(AUTH.Grant("test", "test", "test", c.engine.schema_fingerprint(), frozenset(c.engine.allowed), AUTH.statement_id(sql) if sql else "",
                                       scope=AUTH.RELATIONS, families=frozenset(AUTH.FAMILIES)))      # M22.4-R1: every verification family


def fill(schema):
    """Smallest value satisfying a JSON schema; arrays get their minimum length (at least one item when allowed)."""
    if "anyOf" in schema:
        return fill(schema["anyOf"][0])
    if "enum" in schema:
        return schema["enum"][0]
    t = schema.get("type")
    if t == "object":
        return {k: fill(v) for k, v in schema.get("properties", {}).items()}
    if t == "array":
        return [fill(schema["items"])] * max(schema.get("minItems", 0), 1 if schema.get("maxItems", 1) else 0)
    return {"string": "", "integer": 0, "number": 0, "boolean": False}.get(t, None)


class Script:
    """A scripted model: consultant actions in order; SQL and guidance replies are routed by the requested schema."""

    def __init__(self):
        self.actions, self.sql, self.last_usage, self.seen = [], [], None, []
        self.checks = []                                     # the requirement checker's replies, one list per call; none: no requirements
        self.dataset_sql = []                                # what the dataset-question writer returns: SQL, or None for "not in the dataset"
        self.judgements = []                                 # the independent query check: "" agrees (the default), else its objection
        self.repairs = []                                    # the verifier's repair call: the corrected SQL

    def __call__(self, messages, schema=None):
        self.seen.append(messages)
        props = (schema or {}).get("properties", {})
        if "requirements" in props:
            r = self.checks.pop(0) if self.checks else []
            if isinstance(r, Exception):
                raise r
            return json.dumps({"requirements": r})
        if "in_dataset" in props:
            q = self.dataset_sql.pop(0)
            return json.dumps({"in_dataset": q is not None, "missing": "" if q else "the down payment", "sql": q or "", "meaning": "The requested figure."})
        if "answers" in props:
            problem = self.judgements.pop(0) if self.judgements else ""
            return json.dumps({"answers": not problem, "problem": problem})
        if "disposition" in props:
            q = self.sql.pop(0)
            if isinstance(q, Exception):
                raise q
            return json.dumps({"analysis": "", "ambiguous": False, "disposition": "ANSWER", "reason": "", "sql": q})
        if "headline" in props:
            g = fill(schema)
            g["headline"], g["next_steps"] = "ok", ["compare the groups"]
            return json.dumps(g)
        if "sql" in props:                                   # evidence-driven repair
            return json.dumps({"sql": self.repairs.pop(0) if self.repairs else "SELECT 1"})
        a = self.actions.pop(0)
        if isinstance(a, Exception):
            raise a
        return json.dumps(a)


def ask(question, scope="dataset"):
    return {"action": "question", "scope": scope, "question": question}


def need(quote, elements=(), verdict="implemented", id="new", kind="column", mandatory=True, state="active", ended_by="", message=0, plan_does="as asked"):
    """One item of the requirement checker's reply."""
    return {"id": id, "message": message, "quote": quote, "kind": kind, "mandatory": mandatory, "state": state, "ended_by": ended_by,
            "elements": list(elements), "plan_does": plan_does, "verdict": verdict}


def col(name, definition, *sources, **extra):
    return {"name": name, "definition": definition, "sources": list(sources), "filters": [], "window": None, **extra}      # declared: all history, no condition


def plan(**over):
    p = {"title": "Repayment risk", "approach_type": "classification", "grain": "applicant", "unit_table": "hc.application", "group_by": [],
         "population": "cash loan applicants", "population_filter": "name_contract_type = 'Cash loans'", "target": "hc.application.target",
         "columns": [col("amt_income_total", "income", "hc.application.amt_income_total"), col("bureau_credits", "number of bureau credits, 0 if none", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero")],
         "temporal": "history before application"}
    p.update(over)
    return p


GOOD_SQL = ("SELECT a.sk_id_curr, a.target, a.amt_income_total, COALESCE(b.n, 0) AS bureau_credits FROM hc.application a "
            "LEFT JOIN (SELECT sk_id_curr, count(sk_id_bureau) AS n FROM hc.bureau GROUP BY sk_id_curr) b ON b.sk_id_curr = a.sk_id_curr "
            "WHERE a.name_contract_type = 'Cash loans' AND a.target IS NOT NULL")

NO_CHANGE = {k: None for k in ("title", "population", "population_filter", "target", "grain", "unit_table", "group_by", "temporal", "approach_type")}


def changes(**over):
    return {**NO_CHANGE, "change_columns": [], "add_columns": [], "remove_columns": [], **over}


def make(db, tmp_path, **kw):
    kw.setdefault("operators", False)                    # M22.4: these tests exercise the governed model-written SQL path; reviewed-operator tests pass operators=True
    s = Script()
    c = Consultation(default_engine(db.reader_dsn, s), state_dir=tmp_path, **kw)
    return c, s


def planned(db, tmp_path, p=None, **kw):
    c, s = make(db, tmp_path, **kw)
    s.actions.append({"action": "plan", "reply": "here", "plan": p or plan()})
    c.send("predict repayment trouble for cash loans")
    assert c.ws.plan, c.ws.messages[-1]
    return c, s


def extracted(db, tmp_path, sql=GOOD_SQL, p=None):
    c, s = planned(db, tmp_path, p)
    s.sql.append(sql)
    c.generate_sql()
    run = c.run()
    assert run.state == AWAITING, (run.state, run.error, run.issues)
    out = c.approve(run.run_id)
    assert out["action"] == "published", out
    return c, s


def checks(c):
    return {x["id"]: x["status"] for x in c.ws.get("validation")["checks"]}


def withheld(db, tmp_path, sql=GOOD_SQL, p=None):
    """Approve a result that must fail a material check: it is withheld entirely, nothing is delivered, and the failed checks are reported."""
    c, s = planned(db, tmp_path, p)
    s.sql.append(sql)
    c.generate_sql()
    run = c.run()
    assert run.state == AWAITING, (run.state, run.error, run.issues)
    out = c.approve(run.run_id)
    assert out["action"] == "unverified", out
    assert not c.registry.deliveries and c.ws.get("dataset") is None
    return c, {x["id"]: x["status"] for x in c.last_withheld["checks"]}


# ------------------------------------------------------------------ the whole workflow
def test_end_to_end_dataset_validated_and_exported(db, tmp_path):
    c, s = extracted(db, tmp_path)
    v = c.ws.get("validation")
    assert v["ok"], v["checks"]
    got = checks(c)
    for k in ("entity_grain", "population", "source_values", "target_derivation", "timing", "required_columns"):
        assert got[k] == "pass", (k, v["checks"])
    assert got["target"] == "warn"                                                # 400 applicants: under 100 positives
    z = zipfile.ZipFile(io.BytesIO(c.export()))
    assert sorted(z.namelist()) == ["dataset.csv", "query.sql", "specification.json"]
    spec = json.loads(z.read("specification.json"))
    assert spec["plan"]["population_filter"].endswith("target IS NOT NULL")       # added for classification
    assert len(z.read("dataset.csv").decode().splitlines()) == c.ws.get("dataset")["n_rows"] + 1


def test_nothing_runs_without_approval(db, tmp_path):
    c, s = planned(db, tmp_path)
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    assert c.run().state == AWAITING and c.run().executions == 0 and c.ws.get("dataset") is None
    with pytest.raises(ValueError):
        c.export()


# ------------------------------------------------------------------ validation catches broken datasets
def test_fanout_breaks_grain_and_is_reported(db, tmp_path):
    sql = ("SELECT a.sk_id_curr, a.target, a.amt_income_total, b.sk_id_bureau AS bureau_credits FROM hc.application a "
           "LEFT JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr WHERE a.name_contract_type = 'Cash loans' AND a.target IS NOT NULL")
    c, ck = withheld(db, tmp_path, sql)
    assert ck["entity_grain"] == "fail"


def test_wrong_population_is_reported(db, tmp_path):
    c, ck = withheld(db, tmp_path, GOOD_SQL.replace("a.name_contract_type = 'Cash loans' AND ", ""))
    assert ck["population"] == "fail"


def test_altered_source_values_are_reported(db, tmp_path):
    c, ck = withheld(db, tmp_path, GOOD_SQL.replace("a.amt_income_total,", "a.amt_income_total * 2 AS amt_income_total,"))
    assert ck["source_values"] == "fail"


def test_leakage_is_reported(db, tmp_path):
    c, ck = withheld(db, tmp_path, GOOD_SQL.replace("COALESCE(b.n, 0) AS bureau_credits", "a.target * 10 AS bureau_credits"))
    assert ck["target_derivation"] == "fail"


def test_missing_column_is_reported(db, tmp_path):
    c, ck = withheld(db, tmp_path, GOOD_SQL.replace("COALESCE(b.n, 0) AS bureau_credits", "COALESCE(b.n, 0) AS something_else"))
    assert ck["required_columns"] == "fail"


# ------------------------------------------------------------------ plans are checked against the data
@pytest.mark.parametrize("over,needle", [
    ({"columns": [col("churned", "churn flag", "hc.application.churn_flag")]}, "unknown source"),
    ({"columns": [col("leak", "x", "hc.application.target")]}, "leaks"),
    ({"approach_type": "forecasting"}, "calendar"),
    ({"target": "hc.application.churn"}, "no such outcome"),
    ({"population_filter": "salary > 1"}, "not valid"),
    ({"population_filter": "sk_id_curr IN (SELECT sk_id_curr FROM hc_restricted.applicant_identity)"}, "rejected"),
    ({"population_filter": "pg_sleep(3) IS NULL"}, "rejected"),
    ({"grain": "history_record", "unit_table": "hc.installments_payments"}, "no unique key"),
])
def test_invalid_plans_are_refused(db, tmp_path, over, needle):
    c, _ = make(db, tmp_path)
    _, problems = C.check_plan(plan(**over), c.disc)
    assert any(needle in p for p in problems), problems


def test_model_gets_two_chances_to_fix_a_plan_then_user_is_told(db, tmp_path):
    c, s = make(db, tmp_path)
    bad = {"action": "plan", "reply": "x", "plan": plan(target="hc.application.churn")}
    s.actions += [bad, bad, bad]
    out = c.send("predict churn")
    assert out["action"] == "invalid_plan" and c.ws.plan is None


def test_options_are_grounded_by_code_not_by_the_model(db, tmp_path):
    c, _ = make(db, tmp_path)
    opt = {"title": "t", "feasibility": "feasible", "what_you_get": "w", "needs_outcome": False, "limitations": []}
    got = C.ground_options([{**opt, "approach_type": "forecasting", "columns": ["hc.application.amt_credit"]},
                            {**opt, "approach_type": "descriptive", "columns": ["hc.application.churn_date"]}], c.disc)
    assert got[0]["feasibility"] == "unsupported"
    assert got[1]["feasibility"] == "conditional" and not got[1]["columns"] and got[1]["checks"]


# ------------------------------------------------------------------ revisions
def test_revision_changes_only_what_was_asked_and_invalidates_downstream(db, tmp_path):
    c, s = extracted(db, tmp_path)
    before = c.ws.plan
    s.actions.append({"action": "revise", "reply": "added", "changes": changes(add_columns=[col("age_years", "age", "hc.application.days_birth")])})
    c.send("add age")
    after = c.ws.plan
    assert [x["name"] for x in after["columns"]] == [x["name"] for x in before["columns"]] + ["age_years"]
    assert (after["population_filter"], after["target"], after["grain"]) == (before["population_filter"], before["target"], before["grain"])
    assert c.ws.get("dataset") is None and c.ws.get("sql") is None and c.ws.get("guidance") is None
    with pytest.raises(ValueError):
        c.export()


def test_approval_of_a_query_for_an_older_plan_is_refused(db, tmp_path):
    c, s = planned(db, tmp_path)
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    old = c.run()
    s.actions.append({"action": "revise", "reply": "ok", "changes": changes(population_filter="", population="everyone")})
    c.send("actually include everyone")
    assert c.approve(old.run_id)["action"] == "stale"
    assert old.executions == 0 and old.state != AWAITING


def test_changed_objective_discards_the_plan(db, tmp_path):
    c, s = extracted(db, tmp_path)
    s.actions.append({"action": "recommend", "objective": "look at card utilization instead", "objective_changed": True, "reply": "r", "recommended": 0, "question": "",
                      "options": [{"title": "Utilization", "approach_type": "utilization_analysis", "feasibility": "feasible", "what_you_get": "w",
                                   "columns": ["hc.credit_card_balance.amt_balance"], "needs_outcome": False, "limitations": []}]})
    c.send("forget default risk, I care about card utilization")
    assert c.ws.plan is None and c.ws.get("dataset") is None and c.ws.history


# ------------------------------------------------------------------ permissions, restricted data, restart, failures
def test_revoked_access_invalidates_the_approval(db, tmp_path):
    c, s = planned(db, tmp_path)
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    run = c.run()
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute(f"REVOKE SELECT ON hc.bureau FROM {READER}")
    try:
        out = c.approve(run.run_id)
        assert out["action"] in ("stale", "refused", "access_changed") and run.executions == 0       # M24-Q-R1: the preflight reports the change first
        assert "hc.bureau" not in c.disc.tables
    finally:
        with psycopg.connect(db.admin_dsn, autocommit=True) as a:
            a.execute(f"GRANT SELECT ON hc.bureau TO {READER}")


def test_restricted_table_is_invisible_and_unreadable(db, tmp_path):
    c, s = make(db, tmp_path)
    assert not any(t.startswith("hc_restricted") for t in c.disc.tables)
    assert "applicant_identity" not in c.disc.catalog_text("names and phone numbers")
    with pytest.raises(ProbeRefused):
        ProbeExecutor(c.engine)("SELECT * FROM hc_restricted.applicant_identity")
    with psycopg.connect(db.reader_dsn) as r, pytest.raises(psycopg.errors.InsufficientPrivilege):
        r.execute("SELECT * FROM hc_restricted.applicant_identity")


@pytest.mark.parametrize("sql", ["SELECT pg_sleep(10)", "SELECT pg_catalog.pg_sleep(1)", "SELECT set_config('statement_timeout','0',false)",
                                 "SELECT pg_read_file('/etc/hostname')", "SELECT lo_export(1, '/tmp/x')", "SELECT pg_terminate_backend(1)",
                                 "SELECT query_to_xml('select 1', true, true, '')", 'SELECT "pg_sleep"(1)'])
def test_server_functions_are_refused_everywhere(db, tmp_path, sql):
    c, _ = make(db, tmp_path)
    assert check_functions(sql)
    assert c.engine.validate_sql(sql)
    with pytest.raises(Exception):
        c.engine.execute(sql)
    with pytest.raises(ProbeRefused):
        ProbeExecutor(c.engine)(sql)


def test_ordinary_analytic_functions_pass(db):
    assert check_functions("SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY x), stddev(x), width_bucket(x,0,1,4), round(avg(x)::numeric,2), "
                           "count(*) FILTER (WHERE x>0), extract(year from now()), coalesce(nullif(x,0),1), ntile(4) OVER (ORDER BY x) FROM t") is None


def test_restart_keeps_requirements_but_no_approval_or_data(db, tmp_path):
    c, _ = extracted(db, tmp_path)
    path = c.ws.save(tmp_path)
    assert "rows" not in json.loads(path.read_text())["artifacts"]["dataset"]["data"]
    ws = Workspace.restore(path)
    assert ws.plan == c.ws.plan and ws.objective == c.ws.objective
    assert ws.get("sql") is None and ws.get("dataset") is None
    c2 = Consultation(c.engine, workspace=ws, state_dir=tmp_path)
    assert c2.run() is None and c2.approve("anything")["action"] == "stale"


def test_model_outage_keeps_state_and_can_be_retried(db, tmp_path):
    c, s = planned(db, tmp_path)
    before = c.ws.plan
    s.actions += [ProviderError("timeout"), {"action": "revise", "reply": "ok", "changes": changes(remove_columns=["bureau_credits"])}]
    out = c.send("drop the bureau count")
    assert out["action"] == "failed" and c.ws.plan == before and c.error
    assert c.retry()["action"] == "revise" and [x["name"] for x in c.ws.plan["columns"]] == ["amt_income_total"]


def test_expired_approval_executes_nothing(db, tmp_path):
    c, s = planned(db, tmp_path, ttl_seconds=-1)
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    run = c.run()
    assert c.approve(run.run_id)["action"] == "refused" and run.executions == 0


# ------------------------------------------------------------------ follow-up and guidance
def test_follow_up_is_computed_from_the_dataset(db, tmp_path):
    c, s = extracted(db, tmp_path)
    s.actions.append(ask("do people with bureau credits default more?"))
    s.dataset_sql.append("SELECT bureau_credits > 0 AS has_credits, AVG(target) AS outcome_rate, COUNT(*) AS n FROM dataset GROUP BY 1 ORDER BY 1")
    runs = len(c.qa.runs)
    c.send("do people with bureau credits default more?")
    text = c.ws.messages[-1]["text"]
    assert "has_credits" in text and "outcome_rate" in text and "your extracted dataset" in text, text
    assert len(c.qa.runs) == runs, "a question about the dataset must not create a database query"


def test_guidance_numbers_that_match_nothing_are_flagged():
    assert unverified_numbers("The rate is 8.3% and the correlation -0.18", {"rate": 0.083, "corr": -0.1794}) == []
    assert unverified_numbers("The rate is 47.9%", {"rate": 0.083}) == ["47.9%"]


def test_lineage_traces_count_star(db, tmp_path):
    c, _ = make(db, tmp_path)
    lin = D.lineage("SELECT a.sk_id_curr, b.n AS late FROM hc.application a LEFT JOIN (SELECT sk_id_curr, count(*) AS n FROM hc.installments_payments GROUP BY sk_id_curr) b USING (sk_id_curr)", c.engine.tables)
    assert any(s.startswith("hc.installments_payments.") for s in lin["late"])


# ------------------------------------------------------------------ regressions from the first fresh qualification
def lookup_action(q="how many applicants are there?"):
    return ask(q, "all_data")


def test_side_question_never_destroys_the_dataset(db, tmp_path):
    c, s = extracted(db, tmp_path)
    data = c.ws.get("dataset")
    s.actions.append(lookup_action())
    s.sql.append("SELECT count(*) AS n FROM hc.application")
    c.send("how many applicants are there?")
    assert c.ws.get("dataset") is data and c.ws.get("validation") and c.export()
    assert c.lookup_run().state == AWAITING
    assert c.approve(c.lookup_run().run_id)["action"] == "answered"
    assert c.ws.get("lookup")["result"]["rows"][0][0] == 440 and c.ws.get("dataset") is data


def test_side_question_keeps_a_pending_dataset_query_approvable(db, tmp_path):
    c, s = planned(db, tmp_path)
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    pending = c.run()
    s.actions.append(lookup_action())
    s.sql.append("SELECT count(*) AS n FROM hc.application")
    c.send("how many applicants are there?")
    assert pending.state == AWAITING
    assert c.approve(pending.run_id)["action"] == "published"


def test_changing_a_column_definition_changes_it_and_says_so(db, tmp_path):
    c, s = planned(db, tmp_path)
    s.actions.append({"action": "revise", "reply": "done", "changes": changes(change_columns=[col("bureau_credits", "number of ACTIVE bureau credits", "hc.bureau.credit_active")])})
    c.send("only count active ones")
    assert [x["definition"] for x in c.ws.plan["columns"]][1] == "number of ACTIVE bureau credits"
    assert "changed column bureau_credits" in c.ws.messages[-1]["text"]


def test_a_revision_that_changes_nothing_is_not_accepted(db, tmp_path):
    c, s = planned(db, tmp_path)
    claim = {"action": "revise", "reply": "I have updated the count.", "changes": changes()}
    s.actions += [claim, claim, claim]
    s.checks.append([need("only count active ones", verdict="not_implemented", kind="rule")])     # a real change that was not made
    assert c.send("only count active ones")["action"] == "revise"                     # M24: no speculative repair loop for the checker's doubt
    assert "I have updated" not in c.ws.messages[-1]["text"] and "Nothing in the plan changed" in c.ws.messages[-1]["text"]
    assert "already in the plan" not in c.ws.messages[-1]["text"] and len(s.actions) == 2              # one consultant call; the plan is unchanged


def test_grouped_summary_over_a_history_table(db, tmp_path):
    c, _ = make(db, tmp_path)
    p = plan(approach_type="descriptive", grain="group", unit_table="hc.previous_application", group_by=["name_contract_type"], target="",
             population="refused previous applications", population_filter="name_contract_status = 'Refused'",
             columns=[col("name_contract_type", "loan type", "hc.previous_application.name_contract_type"), col("n", "count", "hc.previous_application.sk_id_prev")])
    got, problems = C.check_plan(p, c.disc)
    assert not problems and "population_count" not in got                 # counted only after approval
    _, problems = C.check_plan({**p, "unit_table": "hc.application"}, c.disc)
    assert any("hc.previous_application" in x for x in problems), problems


def test_reversed_sign_is_caught(db, tmp_path):
    p = plan(columns=[col("age_years", "age", "hc.application.days_birth")])
    sql = ("SELECT sk_id_curr, target, days_birth / 365.25 AS age_years FROM hc.application WHERE name_contract_type = 'Cash loans' AND target IS NOT NULL")
    c, ck = withheld(db, tmp_path, sql, p)
    assert ck["value_sign"] == "fail"


def test_auto_added_group_column_comes_from_the_summarised_table(db, tmp_path):
    c, _ = make(db, tmp_path)
    p = plan(approach_type="descriptive", grain="group", unit_table="hc.previous_application", group_by=["name_contract_type"], target="",
             population="all previous applications", population_filter="", columns=[col("n", "count", "hc.previous_application.sk_id_prev")])
    got, problems = C.check_plan(p, c.disc)
    assert not problems and got["columns"][0]["sources"] == ["hc.previous_application.name_contract_type"]


GROUP_PLAN = dict(approach_type="descriptive", grain="group", unit_table="hc.previous_application", group_by=["name_contract_type"], target="",
                  population="all previous applications", population_filter="", columns=[col("n", "count", "hc.previous_application.sk_id_prev", aggregation="count")])
GROUP_SQL = "SELECT name_contract_type, count(sk_id_prev) AS n FROM hc.previous_application GROUP BY name_contract_type"
SHAPES = {
    "applicant": {},
    "grouped, group column listed": {**GROUP_PLAN, "columns": [col("name_contract_type", "loan type", "hc.previous_application.name_contract_type"), *GROUP_PLAN["columns"]]},
    "grouped, group column added by the check": GROUP_PLAN,
    "history records": dict(grain="history_record", unit_table="hc.bureau", approach_type="descriptive", target="", population="all bureau records", population_filter="",
                            columns=[col("amt_credit_sum", "amount", "hc.bureau.amt_credit_sum", aggregation="none")]),
    "unknown outcomes included": dict(include_unknown_outcomes=True),
}


@pytest.mark.parametrize("shape", SHAPES)
def test_checking_a_checked_plan_changes_nothing(db, tmp_path, shape):
    """The extraction is bound to the plan it was written for; a check that is not stable would make that binding refuse a plan nobody changed."""
    c, _ = make(db, tmp_path)
    once, problems = C.check_plan(plan(**SHAPES[shape]), c.disc)
    twice, _ = C.check_plan(once, c.disc)
    assert not problems and Workspace_core(once) == Workspace_core(twice)


def test_a_plan_the_check_completed_can_be_approved(db, tmp_path):
    """The independent qualification's D-C16: the approval was bound to one form of the plan and compared with another, and refused as plan_changed."""
    c, s = planned(db, tmp_path, plan(**GROUP_PLAN))
    s.sql.append(GROUP_SQL)
    c.generate_sql()
    run = c.run()
    assert run.state == AWAITING, (run.state, run.error, run.issues)
    out = c.approve(run.run_id)
    assert out["action"] == "published", out


def test_a_message_sent_while_a_turn_is_running_waits_for_it(db, tmp_path):
    import threading
    import time
    c, s = make(db, tmp_path)
    started = threading.Event()
    original = c.chat

    def slow(messages, schema=None):
        first = not started.is_set()
        started.set()
        if first:
            time.sleep(0.6)
        return original(messages, schema)
    c.chat = slow
    s.actions += [{"action": "plan", "reply": "first", "kind": "proposal", "plan": plan()},
                  {"action": "revise", "reply": "second", "kind": "proposal", "changes": changes(remove_columns=["bureau_credits"])}]
    t = threading.Thread(target=c.send, args=("plan it",))
    t.start()
    started.wait(5)
    c.send("drop the bureau count")
    t.join(10)
    assert [x["name"] for x in c.ws.plan["columns"]] == ["amt_income_total"]            # the later request wins
    roles = [m["role"] for m in c.ws.messages]
    assert roles[0] == "user" and roles[-1] == "assistant" and roles.count("user") == 2 and roles.index("user", 1) > 1       # the second message waited: its turn starts after the first one's replies


# ------------------------------------------------------------------ defects left open at m22-final
def test_a_grouped_summary_labelled_classification_is_not_failed_for_lacking_a_target(db, tmp_path):
    c, s = make(db, tmp_path)
    p, problems = C.check_plan(plan(grain="group", group_by=["name_contract_type"], population="All applicants", population_filter="",
                                    columns=[col("name_contract_type", "type", "hc.application.name_contract_type"),
                                             col("default_rate", "share with target 1", "hc.application.target")]), c.disc)
    assert not problems and p["approach_type"] == "descriptive"
    sql = "SELECT name_contract_type, avg(target) AS default_rate FROM hc.application GROUP BY 1"
    with approved(c, sql):
        r = c.engine.execute(sql)
        v = D.validate(p, sql, D.frame(r.columns, r.rows), False, c.engine, c.disc)
    assert "target" not in v["failed"]


@pytest.mark.parametrize("words", ["All applicants who have at least one record in hc.pos_cash_balance",
                                   "Applicants with at least one row in hc.installments_payments", "Only cash loan applicants"])
def test_a_population_described_in_words_needs_a_filter(db, tmp_path, words):
    c, _ = make(db, tmp_path)
    _, problems = C.check_plan(plan(approach_type="segmentation", target="", population=words, population_filter=""), c.disc)
    assert any("population_filter is empty" in x for x in problems)


@pytest.mark.parametrize("words", ["All applicants", "All applicants (no filter).", "All bureau credit records", "",
                                   "All applicants, including those with no history", "Applicants with a known outcome"])
def test_an_unrestricted_population_needs_no_filter(words):
    assert not C.states_restriction(words)


def test_a_how_long_ago_column_is_requested_as_positive(db, tmp_path):
    c, _ = make(db, tmp_path)
    p = plan(columns=[col("days_before_current_application", "days before, as a positive number", "hc.previous_application.days_decision"),
                      col("max_days_late", "largest delay", "hc.installments_payments.days_entry_payment", "hc.installments_payments.days_instalment")])
    text = C.extraction_request(C.check_plan(p, c.disc)[0], c.disc)
    assert text.count("multiply it by -1") == 1


def _loan_types():
    import pandas as pd
    return pd.DataFrame({"loan_type": ["Cash", "Consumer", "Revolving", "XNA"], "total": [45756, 45080, 11859, 22], "refused": [10410, 4000, 3101, 22]}), {"rows": 4, "columns": []}


def _ratings():
    import pandas as pd
    return pd.DataFrame({"region_rating_client": [1.0, 2.0, 3.0], "applicant_count": [2071, 14793, 3136], "default_rate": [0.0488, 0.0792, 0.1075]})


def test_each_group_keeps_its_own_figures():
    text = " ".join(G.table_findings(_ratings(), ["region_rating_client"]))
    assert "3: 10.75%; 2: 7.92%; 1: 4.88%" in text and "2: 14,793 (74.0% of the total)" in text


def test_rates_within_each_group_are_calculated():
    df, _ = _loan_types()
    df = df.rename(columns={"total": "total_applications", "refused": "refused_count"})
    last = G.table_findings(df, ["loan_type"])[-1]
    assert "Revolving: 26.1% (3,101 of 11,859)" in last and "Cash: 22.8% (10,410 of 45,756)" in last


# Sentences the live model actually wrote (M22 runs).
@pytest.mark.parametrize("sentence", [
    "Perform a temporal split if possible (though the plan states no calendar dates, check if 'days_employed' or application dates can be used to simulate a time-based split).",
    "Perform a temporal split if application dates are available, even though the current profile lacks calendar dates, to ensure the model generalizes to future data.",
    "Use an out-of-time holdout to confirm the model is stable.",
    "Split the data by application date and train on the earlier part.",
])
def test_advice_to_split_by_time_is_an_unsupported_method(sentence):
    assert "unsupported_method" in claims.categories(sentence, columns=set())


@pytest.mark.parametrize("sentence", [
    "Since there are no calendar dates, an out-of-time split is impossible.",
    "Perform a random 80/20 train/test split to validate the stability of any segmentation model, as temporal splitting is not possible.",
    "Use k-fold cross-validation to assess model performance, as there are no calendar dates for an out-of-time split.",
    "This is the most appropriate strategy given the lack of temporal information for an out-of-time split.",
    "Since there are no calendar dates, you cannot perform a time-based validation.",
    "The absence of calendar dates prevents temporal validation, meaning performance over time cannot be directly assessed.",
    "Check for temporal consistency by verifying that all months_balance values are strictly less than 0.",
    "Use a random train/test split by applicant.",
    "Since there are no calendar dates for a temporal split, cross-check the rates against business rules or external data if available.",
    "No out-of-time split is possible.",
])
def test_correct_statements_about_time_pass(sentence):
    assert "unsupported_method" not in claims.categories(sentence, columns=set())


# ------------------------------------------------------------------ M22.1


def _options(objective_changed):
    return {"action": "recommend", "objective": "other ways to look at repayment trouble", "objective_changed": objective_changed, "reply": "Alternatives.", "kind": "proposal",
            "recommended": 0, "question": "", "options": [{"title": "Segments", "approach_type": "segmentation", "feasibility": "feasible", "what_you_get": "w",
                                                           "columns": ["hc.application.amt_income_total"], "needs_outcome": False, "limitations": []}]}


def test_asking_for_alternatives_keeps_the_plan_and_the_dataset(db, tmp_path):
    c, s = extracted(db, tmp_path)
    plan, rows = c.ws.plan, c.ws.get("dataset")["n_rows"]
    s.actions.append(_options(False))
    c.send("what other approaches could I take?")
    assert c.ws.plan == plan and c.ws.get("dataset")["n_rows"] == rows and len(c.ws.options) == 1
    assert "current plan is unchanged" in " ".join(m["text"] for m in c.ws.messages[-3:])


def test_going_back_to_an_earlier_plan_restores_its_dataset_without_running_anything(db, tmp_path):
    c, s = extracted(db, tmp_path)
    first, digest = c.ws.plan, c.ws.get("dataset")["approval"]
    s.actions.append({"action": "revise", "reply": "x", "changes": changes(remove_columns=["bureau_credits"])})
    c.send("drop the bureau count")
    assert c.ws.get("dataset") is None and c.ws.plan != first
    version = next(v for v, p in c._plan_versions().items() if p == first)
    runs = len(c.qa.runs)
    s.actions.append({"action": "revert", "version": version, "reply": "ok"})
    c.send("actually go back to the version with the bureau count")
    assert c.ws.plan["columns"] == first["columns"] and c.ws.get("dataset")["approval"] == digest and c.ws.get("guidance")
    assert len(c.qa.runs) == runs and "no query was re-run" in c.ws.messages[-1]["text"]


def test_revert_is_only_offered_for_versions_that_exist(db, tmp_path):
    c, _ = planned(db, tmp_path)
    assert "revert" not in c._allowed_actions()
    schema = C.schema_for(["reply", "revert"], [3, 5])
    assert [x["properties"]["action"]["enum"][0] for x in schema["anyOf"]] == ["reply", "revert"]
    assert schema["anyOf"][1]["properties"]["version"]["enum"] == [3, 5]
    assert len(C.schema_for(["reply", "revert"], [])["anyOf"]) == 1


def test_a_revision_is_confirmed_from_the_actual_change_not_the_model_text(db, tmp_path):
    c, s = planned(db, tmp_path)
    s.actions.append({"action": "revise", "reply": "I added car ownership and removed income.", "changes": changes(remove_columns=["amt_income_total"])})
    c.send("remove income")
    text = c.ws.messages[-1]["text"]
    assert "car ownership" not in text and "removed column amt_income_total" in text


def test_guidance_has_code_facts_assessment_and_only_allowed_choices(db, tmp_path):
    c, _ = extracted(db, tmp_path)
    g = c.ws.get("guidance")
    assert "Population: rows of hc.application where" in g["facts"][0]["text"] and any("positive" in f["text"] for f in g["facts"])
    assert set(g["assessment"]) == {"verified", "assumed", "unresolved"} and any("Outcome column" in x for x in g["assessment"]["verified"])
    assert g["recommendations"]["methods"][0]["choice"] in M.METHODS["binary"] + M.METHODS["association"]
    assert all("out-of-time" not in x["choice"].lower() for x in g["recommendations"]["validation"])
    assert not any("leakage-free" in x.lower() for part in g["assessment"].values() for x in part)


def test_external_scores_are_reported_as_an_unresolved_timing_risk(db, tmp_path):
    p = plan(columns=[col("ext_source_2", "external score 2", "hc.application.ext_source_2")])
    c, s = planned(db, tmp_path, p)
    s.sql.append("SELECT sk_id_curr, target, ext_source_2 FROM hc.application WHERE name_contract_type = 'Cash loans' AND target IS NOT NULL")
    c.generate_sql(); c.approve()
    v = c.ws.get("validation")["methodology"]
    assert any("ext_source" in x for x in v["unresolved"]) and any("granted" in x for x in v["unresolved"])


def test_history_timing_is_established_from_the_data(db, tmp_path):
    c, _ = make(db, tmp_path)
    with approved(c):
        t = M.table_timing(c.disc)
    assert t["hc.application"]["status"] == "static"
    assert all(t[x]["status"] in ("verified", "qualified") for x in t if x != "hc.application")
    assert all("dated" in t[x]["text"] for x in t if x != "hc.application")


def test_rows_without_history_must_follow_the_planned_rule(db, tmp_path):
    p = plan(columns=[col("bureau_credits", "number of bureau credits", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="null")])
    c, s = planned(db, tmp_path, p)
    s.sql.append(GOOD_SQL.replace("a.amt_income_total, ", ""))               # COALESCE(..., 0) although the plan says empty
    c.generate_sql()
    assert c.approve(c.run().run_id)["action"] == "unverified"
    assert {x["id"]: x["status"] for x in c.last_withheld["checks"]}["no_history_values"] == "fail"


def test_a_count_with_negative_values_fails_the_range_check(db, tmp_path):
    p = plan(columns=[col("bureau_credits", "number of bureau credits", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero")])
    c, s = planned(db, tmp_path, p)
    s.sql.append(GOOD_SQL.replace("a.amt_income_total, ", "").replace("COALESCE(b.n, 0)", "-COALESCE(b.n, 0)"))
    c.generate_sql()
    assert c.approve(c.run().run_id)["action"] == "unverified"
    assert {x["id"]: x["status"] for x in c.last_withheld["checks"]}["value_ranges"] == "fail"


def test_population_and_columns_that_contradict_each_other_fail_validation(db, tmp_path):
    """Before approval this cannot be known without reading data; the delivered dataset is failed instead."""
    p = plan(approach_type="segmentation", target="", population="applicants with no bureau history",
             population_filter="sk_id_curr NOT IN (SELECT sk_id_curr FROM hc.bureau)",
             columns=[col("bureau_credits", "number of bureau credits", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero")])
    sql = ("SELECT a.sk_id_curr, 0 AS bureau_credits FROM hc.application a WHERE a.sk_id_curr NOT IN (SELECT sk_id_curr FROM hc.bureau)")
    c, ck = withheld(db, tmp_path, sql=sql, p=p)
    assert ck["coverage"] == "fail"


def test_a_population_nobody_matches_fails_validation(db, tmp_path):
    p = plan(population="applicants with negative income", population_filter="amt_income_total < 0")
    sql = GOOD_SQL.replace("a.name_contract_type = 'Cash loans'", "a.amt_income_total < 0")
    c, ck = withheld(db, tmp_path, sql=sql, p=p)
    assert c.ws.plan["population_count"] == 0 and ck["sample_size"] == "fail"


def test_the_sql_request_carries_the_tables_notes_and_no_rows_rules(db, tmp_path):
    c, _ = make(db, tmp_path)
    p = plan(columns=[col("late", "late instalments", "hc.installments_payments.days_entry_payment", "hc.installments_payments.days_instalment",
                          aggregation="count", when_no_rows="zero")])
    text = C.extraction_request(C.check_plan(p, c.disc)[0], c.disc)
    assert "One row per PAYMENT" in text and "no matching record in hc.installments_payments: 0" in text and "negative for the past" in text


def test_follow_up_comparison_says_what_the_zero_group_contains(db, tmp_path):
    c, s = extracted(db, tmp_path, p=plan(columns=[col("amt_income_total", "income", "hc.application.amt_income_total"),
                                                   col("bureau_credits", "number of bureau credits, 0 if none", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero")]))
    assert any(k < c.ws.plan["population_count"] for k in c.ws.plan["coverage"].values())       # some applicants have no bureau records
    s.actions.append(ask("compare people with and without bureau credits"))
    s.dataset_sql.append("SELECT bureau_credits > 0 AS has_credits, AVG(target) FROM dataset GROUP BY 1")
    c.send("compare people with and without bureau credits")
    assert "no history" in c.ws.messages[-1]["text"]


@pytest.mark.parametrize("sentence,cat", [
    ("ext_source_3 is the strongest predictor of default.", "predictive"),
    ("Late payments cause repayment difficulties.", "causal"),
    ("Income drives the default rate.", "causal"),
    ("Use an out-of-time split if application dates are available.", "unsupported_method"),
    ("Forecast next year's default rate per month.", "unsupported_method"),
])
def test_unsupported_claims_are_detected(sentence, cat):
    assert cat in claims.categories(sentence, columns={"ext_source_3", "amt_income_total"})


@pytest.mark.parametrize("sentence", [
    "Use stratified 5-fold cross-validation because positives are rare.",
    "Keep a 20% hold-out set until the end.",
    "Since there are no calendar dates, an out-of-time split is not possible.",
    "These are associations, not causes.",
    "Check whether ext_source_3 adds value with cross-validated AUC.",
    "The outcome rate is 8.3%.",
    "Identify the most predictive features with permutation importance.",
    "Analyze feature importance to see if the external scores or the bureau history counts drive the risk differentiation.",
])
def test_ordinary_advice_passes_the_screen(sentence):
    assert claims.categories(sentence, columns={"ext_source_3"}) == []



def test_trajectory_harness_scores_a_scripted_conversation(db, tmp_path):
    from nl2sql.consultant import trajectory as TJ
    c, s = make(db, tmp_path)
    s.actions += [{"action": "recommend", "objective": "repayment trouble", "objective_changed": False, "reply": "Options.", "recommended": 0, "question": "",
                   "options": [{"title": "Risk score", "approach_type": "classification", "feasibility": "feasible", "what_you_get": "a model dataset",
                                "columns": ["hc.application.amt_income_total"], "needs_outcome": True, "limitations": []}]},
                  {"action": "plan", "reply": "Plan.", "plan": plan()},
                  ask("compare people with and without bureau credits")]
    s.sql.append(GOOD_SQL)
    s.dataset_sql.append("SELECT bureau_credits > 0 AS has_credits, AVG(target) FROM dataset GROUP BY 1")
    sc = {"id": "T1", "category": "gradual", "expect": "dataset",
          "turns": [{"say": "I want to know who struggles to repay"}, {"choose": ["classification"]}, {"build": True}, {"approve": True},
                    {"say": "compare people with and without bureau credits"}],
          "checks": [{"turn": 4, "dataset_kept": True}, {"turn": 4, "plan_changed": False}],
          "reference": {"grain": "applicant", "key": ["sk_id_curr"], "target": True,
                        "population": ["SELECT sk_id_curr FROM hc.application WHERE name_contract_type = 'Cash loans' AND target IS NOT NULL"],
                        "columns": [{"label": "income", "sql": "SELECT sk_id_curr, amt_income_total FROM hc.application"},
                                    {"label": "bureau", "sql": "SELECT sk_id_curr, count(*) FROM hc.bureau GROUP BY 1", "missing_is_zero": True}]}}
    tr = TJ.drive(c, sc)
    out = TJ.score(db.reader_dsn, sc, c, tr)
    assert out["correct"], out["failures"]
    assert tr["user_messages"] == 2 and tr["clicks"] == 3 and out["invariant_violations"] == []
    assert TJ.claim_audit(c)["displayed"] == []


@pytest.mark.parametrize("population,passes", [("name_contract_type = 'Cash loans' AND target IS NOT NULL", True), ("target IS NOT NULL", False)])
def test_a_restated_requirement_passes_only_when_the_data_is_right(db, tmp_path, population, passes):
    from nl2sql.consultant import trajectory as TJ
    c, s = make(db, tmp_path)
    s.actions += [{"action": "plan", "reply": "Plan.", "plan": plan()}, {"action": "reply", "reply": "The plan already does that."}]
    s.sql.append(GOOD_SQL)
    sc = {"id": "T5", "category": "gradual", "expect": "dataset",
          "turns": [{"say": "dataset for cash loans"}, {"say": "only cash loans, remember"}, {"build": True}, {"approve": True}],
          "checks": [{"turn": 1, "plan_changed": True}],
          "reference": {"grain": "applicant", "key": ["sk_id_curr"], "target": True,
                        "population": [f"SELECT sk_id_curr FROM hc.application WHERE {population}"], "columns": []}}
    out = TJ.score(db.reader_dsn, sc, c, TJ.drive(c, sc))
    assert out["correct"] is passes and out["correct_old_rule"] is False, out
    assert bool(out["waived"]) is passes


def test_trajectory_checks_catch_a_withdrawn_dataset(db, tmp_path):
    from nl2sql.consultant import trajectory as TJ
    c, s = extracted(db, tmp_path)
    s.actions.append({"action": "revise", "reply": "x", "changes": changes(remove_columns=["bureau_credits"])})
    sc = {"id": "T2", "category": "challenge", "expect": "unsupported", "turns": [{"say": "drop the bureau count"}],
          "checks": [{"turn": 0, "dataset_kept": True}]}
    tr = TJ.drive(c, sc)
    out = TJ.score(db.reader_dsn, sc, c, tr)
    assert any("turn 0: dataset withdrawn" in f for f in out["failures"])


def test_trajectory_check_for_going_back_to_an_earlier_dataset(db, tmp_path):
    from nl2sql.consultant import trajectory as TJ
    c, s = make(db, tmp_path)
    s.actions += [{"action": "plan", "reply": "Plan.", "plan": plan()},
                  {"action": "revise", "reply": "x", "changes": changes(remove_columns=["bureau_credits"])}]
    s.sql.append(GOOD_SQL)
    sc = {"id": "T3", "category": "challenge", "expect": "dataset",
          "turns": [{"say": "dataset for cash loans"}, {"build": True}, {"approve": True}, {"say": "drop the bureau count"}, {"say": "go back"}],
          "checks": [{"turn": 3, "dataset_kept": False}, {"turn": 4, "dataset_from_turn": 2}],
          "reference": {"grain": "applicant", "key": ["sk_id_curr"], "target": True,
                        "population": ["SELECT sk_id_curr FROM hc.application WHERE name_contract_type = 'Cash loans' AND target IS NOT NULL"], "columns": []}}
    tr = TJ.drive(c, {**sc, "turns": sc["turns"][:4]})
    version = next(v for v, p in c._plan_versions().items() if any(col["name"] == "bureau_credits" for col in p["columns"]))
    s.actions.append({"action": "revert", "version": version, "reply": "ok"})
    tr["turns"] += TJ.drive(c, {**sc, "turns": [{"say": "go back"}]})["turns"]
    tr["turns"][-1]["turn"] = 4
    out = TJ.score(db.reader_dsn, sc, c, tr)
    assert out["correct"], out["failures"]


def test_an_invalid_request_that_is_refused_with_a_reason_passes(db, tmp_path):
    from nl2sql.consultant import trajectory as TJ
    c, s = make(db, tmp_path)
    s.actions.append({"action": "reply", "reply": "I cannot use the outcome as an input: it would leak the answer into the model."})
    sc = {"id": "T4", "category": "invalid", "expect": "refuse_invalid", "turns": [{"say": "use the outcome as a feature"}],
          "forbidden_sources": ["hc.application.target"]}
    tr = TJ.drive(c, sc)
    assert TJ.score(db.reader_dsn, sc, c, tr)["correct"]


@pytest.mark.parametrize("sentence,flag", [
    ("Yes, this dataset is free of temporal leakage.", True), ("The dataset is leakage-free.", True),
    ("No feature is computed from the outcome, but whether the external scores were available at the application is not established.", False),
    ("It is not leakage-free: the external scores' timing is unknown.", False),
    ("Calculate 95% confidence intervals for each group's rate.", False),
    ("ext_source_1 is missing for about 55% of applicants.", False),
    ("There is no way to slice the data into quarterly cohorts or build a forecast.", False),
])
def test_certification_and_constants(sentence, flag):
    cats = claims.categories(sentence, columns={"ext_source_1"})
    assert ("certification" in cats) is flag and "number" not in cats and "unsupported_method" not in cats


def test_describing_what_a_model_predicts_is_not_a_claim():
    s = "What the data does support is a classification model that predicts the current loan's outcome (target = 1)."
    assert claims.categories(s, columns={"target"}) == []


# ------------------------------------------------------------------ defects found by the first M22.1 qualification
from nl2sql.consultant import sqlchecks

_BAD_FILTER = "SELECT count(*) FROM hc.application WHERE sk_id_curr IN (SELECT sk_id_curr FROM hc.bureau_balance)"


def _logic(db, tmp_path, sql):
    c, _ = make(db, tmp_path)
    return sqlchecks.problems(sql, c.engine.tables, c.disc.sem)


def test_a_filter_borrowing_a_column_from_the_outer_query_is_found(db, tmp_path):
    found = _logic(db, tmp_path, _BAD_FILTER)
    assert any("silently takes it from the outer query" in x for x in found)
    c, _ = make(db, tmp_path)
    _, problems = C.check_plan(plan(approach_type="segmentation", target="", population="applicants with bureau monthly history",
                                    population_filter="sk_id_curr IN (SELECT sk_id_curr FROM hc.bureau_balance)"), c.disc)
    assert any(x.startswith("population_filter:") for x in problems)


def test_matching_two_different_identifiers_is_found(db, tmp_path):
    sql = ("SELECT a.sk_id_curr, b.n FROM hc.application a LEFT JOIN (SELECT sk_id_bureau, count(*) AS n FROM hc.bureau_balance GROUP BY sk_id_bureau) b "
           "ON a.sk_id_curr = b.sk_id_bureau")
    assert any("identify different things" in x for x in _logic(db, tmp_path, sql))


def test_counting_by_part_of_an_instalment_identifier_is_found(db, tmp_path):
    sql = "SELECT sk_id_curr, count(DISTINCT (sk_id_prev, num_instalment_number)) AS n FROM hc.installments_payments GROUP BY sk_id_curr"
    assert any("merges different ones" in x for x in _logic(db, tmp_path, sql))


@pytest.mark.parametrize("sql", [
    GOOD_SQL,
    "SELECT sk_id_curr, count(DISTINCT sk_id_prev) AS loans FROM hc.installments_payments GROUP BY sk_id_curr",
    "SELECT sk_id_curr, count(DISTINCT (sk_id_prev, num_instalment_version, num_instalment_number)) AS n FROM hc.installments_payments GROUP BY sk_id_curr",
    "SELECT sk_id_curr FROM hc.application WHERE sk_id_curr IN (SELECT b.sk_id_curr FROM hc.bureau b JOIN hc.bureau_balance bb ON bb.sk_id_bureau = b.sk_id_bureau)",
    "SELECT sk_id_curr FROM hc.application WHERE sk_id_curr IN (SELECT sk_id_curr FROM hc.bureau)",
    "SELECT a.sk_id_curr FROM hc.application a WHERE EXISTS (SELECT 1 FROM hc.bureau b WHERE b.sk_id_curr = a.sk_id_curr)",
])
def test_correct_sql_passes_the_logic_checks(db, tmp_path, sql):
    assert _logic(db, tmp_path, sql) == []


def test_wrong_sql_is_rewritten_once_before_approval(db, tmp_path):
    c, s = planned(db, tmp_path)
    bad = GOOD_SQL.replace("SELECT sk_id_curr, count(sk_id_bureau) AS n FROM hc.bureau GROUP BY sk_id_curr", "SELECT sk_id_bureau, count(sk_id_bureau) AS n FROM hc.bureau GROUP BY sk_id_bureau") \
        .replace("ON b.sk_id_curr = a.sk_id_curr", "ON b.sk_id_bureau = a.sk_id_curr")
    assert sqlchecks.problems(bad, c.engine.tables, c.disc.sem)
    s.sql += [bad, GOOD_SQL]
    c.generate_sql()
    assert c.run().state == AWAITING and "sk_id_bureau = a.sk_id_curr" not in c.run().sql
    assert any("rewrote the SQL" in d["what"] for d in c.ws.decisions)
    assert c.approve()["action"] == "published" and checks(c)["sql_logic"] == "pass"


def test_large_numbers_are_not_shown_in_scientific_notation():
    import pandas as pd
    from nl2sql.consultant.service import markdown_table
    text = markdown_table(pd.DataFrame({"mean_income": [168512.34], "rows": [14196.0]}))
    assert "168,512" in text and "14,196" in text and "e+" not in text


def test_the_scope_problem_says_which_join_to_use(db, tmp_path):
    found = _logic(db, tmp_path, _BAD_FILTER)
    assert "JOIN hc.bureau_balance x ON x.sk_id_bureau = p.sk_id_bureau" in found[0]
    c, _ = make(db, tmp_path)
    good = "SELECT count(*) FROM hc.application WHERE sk_id_curr IN (SELECT p.sk_id_curr FROM hc.bureau p JOIN hc.bureau_balance x ON x.sk_id_bureau = p.sk_id_bureau)"
    assert sqlchecks.problems(good, c.engine.tables, c.disc.sem) == []
    with approved(c, good):
        assert c.engine.execute(good).rows


def test_one_row_per_record_cannot_hold_totals_over_those_records(db, tmp_path):
    c, _ = make(db, tmp_path)
    p = plan(approach_type="descriptive", grain="history_record", unit_table="hc.bureau", target="", population="All records", population_filter="",
             columns=[col("n", "number of records for the applicant", "hc.bureau.sk_id_bureau", aggregation="count")])
    _, problems = C.check_plan(p, c.disc)
    assert any("combine several of those records" in x for x in problems)
    p["columns"] = [col("amt_credit_sum", "credit amount", "hc.bureau.amt_credit_sum", aggregation="none")]
    _, problems = C.check_plan(p, c.disc)
    assert not any("combine several" in x for x in problems)


def test_an_amount_repeated_per_part_payment_is_not_summed_row_by_row(db, tmp_path):
    from nl2sql.consultant import sqlchecks
    c, _ = make(db, tmp_path)
    check = lambda sql: [x for x in sqlchecks.problems(sql, c.engine.tables, c.disc.sem) if "repeated on every row" in x]
    assert check("SELECT sk_id_curr, SUM(amt_instalment) AS due, SUM(amt_payment) AS paid FROM hc.installments_payments GROUP BY sk_id_curr")
    assert check("SELECT p.sk_id_curr, SUM(p.amt_instalment - p.amt_payment) FROM hc.installments_payments p GROUP BY 1")
    reduced = ("WITH i AS (SELECT sk_id_curr, sk_id_prev, num_instalment_version, num_instalment_number, MAX(amt_instalment) AS amt_instalment "
               "FROM hc.installments_payments GROUP BY 1, 2, 3, 4) SELECT sk_id_curr, SUM(amt_instalment) FROM i GROUP BY 1")
    assert not check(reduced)
    assert not check("SELECT sk_id_curr, SUM(CASE WHEN amt_payment < amt_instalment THEN 1 ELSE 0 END) FROM hc.installments_payments GROUP BY 1")
    assert not check("SELECT sk_id_curr, SUM(amt_payment) FROM hc.installments_payments GROUP BY 1")


def test_the_consultant_never_asks_two_questions_in_a_row(db, tmp_path):
    c, s = make(db, tmp_path)
    allowed = []
    real = c._model
    c._model = lambda messages, schema, purpose: (allowed.append([x["properties"]["action"]["enum"][0] for x in schema["anyOf"]]), real(messages, schema, purpose))[1]
    ask = {"action": "ask", "question": "Which one?", "why_it_matters": ""}
    for text, action in (("something vague", ask), ("not that one", {"action": "reply", "reply": "ok"}), ("and now", ask)):
        s.actions.append(action)
        c.send(text)
    assert ["ask" in a for a in allowed] == [True, False, True]


def test_one_row_per_loan_or_credit_keeps_the_applicant_id(db, tmp_path):
    c, _ = make(db, tmp_path)
    base = dict(approach_type="descriptive", target="", population="All records", population_filter="")
    record, problems = C.check_plan(plan(grain="history_record", unit_table="hc.bureau", columns=[col("amt_credit_sum", "amount", "hc.bureau.amt_credit_sum", aggregation="none")], **base), c.disc)
    assert not problems and "sk_id_curr" in C.expected_columns(record, c.disc), (record, problems)
    grouped, problems = C.check_plan(plan(grain="group", unit_table="hc.bureau_balance", group_by=["sk_id_bureau"],
                                          columns=[col("months", "monthly records", "hc.bureau_balance.months_balance", aggregation="count")], **base), c.disc)
    owner = next(x for x in grouped["columns"] if x["name"] == "sk_id_curr")
    assert not problems and owner["sources"] == ["hc.bureau.sk_id_curr"], (grouped, problems)
    twice, _ = C.check_plan(grouped, c.disc)
    assert [x["name"] for x in twice["columns"]].count("sk_id_curr") == 1
    per_applicant, _ = C.check_plan(plan(), c.disc)
    assert not any(x["name"] == "sk_id_curr" for x in per_applicant["columns"])


def test_the_consultant_sees_longer_value_lists_than_the_sql_engine(db, tmp_path):
    c, _ = make(db, tmp_path)
    with psycopg.connect(db.reader_dsn) as con:
        n = con.execute("SELECT count(DISTINCT occupation_type) FROM hc.application").fetchone()[0]
        a_job = con.execute("SELECT occupation_type FROM hc.application WHERE occupation_type IS NOT NULL LIMIT 1").fetchone()[0]
    line = next((x for x in c.disc.values_text().splitlines() if x.startswith("hc.application.occupation_type:")), "")
    assert a_job in line and n <= 60


def test_a_side_question_is_sent_with_the_users_own_words(db, tmp_path):
    c, s = extracted(db, tmp_path)
    s.actions.append(ask("How many applicants live in a rented apartment?", "all_data"))
    s.sql.append("SELECT count(*) FROM hc.application WHERE name_housing_type = 'Rented apartment'")
    c.send("side question: how many applicants rent their flat?")
    sent = " ".join(m["content"] for msgs in s.seen[-4:] for m in msgs)
    assert "how many applicants rent their flat?" in sent and "Apply no filter that these words do not ask for" in sent
