"""Stage 3A semantic-correctness controls, without a model: statements that EXECUTE and PASS the structural checks but compute the wrong thing (wrong population, measure,
window, fan-out, integer arithmetic) are run through the real lifecycle (scripted model, real PostgreSQL, real approval) and compared with an independently written reference.

What is asserted is the honest behaviour of the system, not that it catches every semantic error: each statement is compared with the reference; the verification report must keep
`semantic_fidelity` unestablished; and what the static checks and the verification report DID flag is recorded. The last part asks whether a wrong statement can become a reusable
experience once the analyst confirms its definition: confirmation is trust in a definition, not proof of correctness, and the reuse path must say so."""
import json
import os

import psycopg
import pytest

from evaluation.live import harness as H
from nl2sql.consultation import contract as CT
from nl2sql.consultation.controller import Consultation
from nl2sql.experience.service import ExperienceService
from nl2sql.original_db import loader as L
from tests.consultation_support import Script, decision, engine_for, make_server, need_pg, sql_answer

pytestmark = need_pg

SPEC = {
    "title": "Recent delinquency features per tradeline", "objective": "early delinquency modelling", "population": "every credit tradeline", "grain": "one row per credit tradeline",
    "grain_key": ["credit.credit_tradelines.tradeline_id"], "target": {"description": "", "source": ""},
    "features": [{"name": "recent_events", "definition": "number of delinquency events that started on or after 2025-10-31", "sources": ["collections.delinquency_events.delinquency_id"]},
                 {"name": "max_days_past_due", "definition": "largest days past due among those events", "sources": ["collections.delinquency_events.days_past_due"]},
                 {"name": "days_since_last_event", "definition": "days between the most recent such event start and 2026-10-31", "sources": ["collections.delinquency_events.delinquency_start_date"]}],
    "filters": [], "time_constraints": ["events started on or after 2025-10-31", "as of 2026-10-31"], "tables": []}
REF = ("SELECT t.tradeline_id, COALESCE(d.n, 0) AS recent_events, d.max_dpd AS max_days_past_due, d.days_since AS days_since_last_event FROM credit.credit_tradelines t "
       "LEFT JOIN (SELECT e.tradeline_id, COUNT(*) AS n, MAX(e.days_past_due) AS max_dpd, DATE '2026-10-31' - MAX(e.delinquency_start_date) AS days_since "
       "FROM collections.delinquency_events e WHERE e.delinquency_start_date >= DATE '2025-10-31' GROUP BY e.tradeline_id) d ON d.tradeline_id = t.tradeline_id")
GOOD = REF
WRONG_POPULATION = GOOD.replace("LEFT JOIN (SELECT", "JOIN (SELECT")
WRONG_MEASURE = GOOD.replace("MAX(e.days_past_due) AS max_dpd", "MIN(e.days_past_due) AS max_dpd")
WRONG_WINDOW = GOOD.replace("2025-10-31", "2025-01-31")
FANOUT = ("SELECT t.tradeline_id, COUNT(e.delinquency_id) AS recent_events, MAX(e.days_past_due) AS max_days_past_due, DATE '2026-10-31' - MAX(e.delinquency_start_date) AS days_since_last_event "
          "FROM credit.credit_tradelines t LEFT JOIN collections.delinquency_events e ON e.tradeline_id = t.tradeline_id AND e.delinquency_start_date >= DATE '2025-10-31' "
          "LEFT JOIN payments.payment_transactions p ON p.tradeline_id = t.tradeline_id GROUP BY t.tradeline_id")

SPEC_SHARE = {**SPEC, "title": "Severe share per tradeline", "features": [{"name": "severe_share", "definition": "share of the tradeline's delinquency events with 90 or more days past due",
                                                                          "sources": ["collections.delinquency_events.days_past_due"]}], "time_constraints": []}
REF_SHARE = ("SELECT t.tradeline_id, d.share AS severe_share FROM credit.credit_tradelines t LEFT JOIN (SELECT e.tradeline_id, "
             "SUM(CASE WHEN e.days_past_due >= 90 THEN 1 ELSE 0 END)::numeric / NULLIF(COUNT(*), 0) AS share FROM collections.delinquency_events e GROUP BY e.tradeline_id) d ON d.tradeline_id = t.tradeline_id")
ARITH_INT = ("SELECT t.tradeline_id, d.share AS severe_share FROM credit.credit_tradelines t LEFT JOIN (SELECT e.tradeline_id, "
             "SUM(CASE WHEN e.days_past_due >= 90 THEN 1 ELSE 0 END) / COUNT(*) AS share FROM collections.delinquency_events e GROUP BY e.tradeline_id) d ON d.tradeline_id = t.tradeline_id")

CASES = [("good", SPEC, REF, GOOD), ("wrong_population", SPEC, REF, WRONG_POPULATION), ("wrong_measure", SPEC, REF, WRONG_MEASURE), ("wrong_window", SPEC, REF, WRONG_WINDOW),
         ("fanout", SPEC, REF, FANOUT), ("integer_arithmetic", SPEC_SHARE, REF_SHARE, ARITH_INT)]
RESULTS: dict = {}


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    return L.load_original(server, "original_credit")


def run_case(db, tmp_path, name, spec, ref_sql, sql):
    with psycopg.connect(db.reader_dsn) as con:
        cur = con.execute(ref_sql)
        ref_cols, ref_rows = [d.name for d in cur.description], cur.fetchall()
    s = Script()
    s.push("decide", decision("specify", "spec", spec=spec))
    s.push("decide", decision("extract"))
    s.push("sql", sql_answer(sql))
    s.push("sql", sql_answer(sql))                                # the one repair attempt, if the statement is refused (the same statement: a model that cannot repair it)
    c = Consultation(engine_for(db.reader_dsn, s), s, experience=ExperienceService(tmp_path / f"{name}.sqlite"))
    c.send("Build the dataset")
    r = c.send("extract")
    out = {"offered": bool(r.run_id), "static_findings": []}
    if not r.run_id:
        out["refused"] = r.text[:600]
        return c, out, None
    out["static_findings"] = [f"{f.code}:{f.severity}" for f in c.pending[r.run_id]["findings"]]
    c.approve(r.run_id)
    d = c.delivered[r.run_id]
    out["comparison"] = H.compare(ref_cols, ref_rows, d["columns"], d["rows"], 1)
    out["verification"] = {p["name"]: p["status"] for p in d["report"]["properties"]}
    return c, out, r.run_id


@pytest.mark.parametrize("name,spec,ref,sql", CASES, ids=[c[0] for c in CASES])
def test_wrong_statements_execute_and_are_graded_against_the_reference(db, tmp_path, name, spec, ref, sql):
    c, out, run = run_case(db, tmp_path, name, spec, ref, sql)
    RESULTS[name] = out
    if name == "integer_arithmetic":
        assert not out["offered"] and "integer_division" in out["refused"]            # a truncating division of aggregates is a structural defect: never offered
        return
    if name == "fanout":
        assert "fanout_risk:advisory" in out["static_findings"] and out["verification"]["grain"] == "unestablished"      # flagged (advisory), and a unique key no longer reads as an established grain
    elif name == "wrong_measure":
        assert out["static_findings"] == ["measure_mismatch:advisory"] and out["verification"]["features"] == "unestablished"     # the description says "largest", the statement computes MIN
    elif name == "wrong_window":
        assert out["static_findings"] == [] and out["verification"]["temporal_handling"] == "unestablished"                   # a date the specification does not state is reported, not passed
    else:
        assert out["static_findings"] == []                                             # wrong population: invisible to every structural check (and said so: semantic_fidelity)
    assert out["verification"]["semantic_fidelity"] == "unestablished"            # no check here establishes what the statement means
    if name == "good":
        assert out["comparison"]["correct_strict"]
    else:
        assert not out["comparison"]["correct_strict"]                              # the control really is wrong


def test_a_wrong_statement_cannot_become_reusable_experience_by_confirmation(db, tmp_path):
    """Execution, the structural checks and the analyst's confirmation of the DEFINITION admit nothing: a wrong-population statement that the analyst confirmed is not reused. (Before the institutional
    policy this was the recorded cache-poisoning route; it is closed, and this test is its regression.)"""
    c, out, run = run_case(db, tmp_path, "cache_wrong", SPEC, REF, WRONG_POPULATION)
    exp = c.experience
    assert not [e for e in exp.events if e["kind"] == "recorded"]                              # nothing was recorded, not even as a candidate
    c.confirm_definition(run)
    assert not [e for e in exp.events if e["kind"] in ("recorded", "confirmed")]
    s3 = Script()
    s3.push("decide", decision("specify", "spec", spec=SPEC)); s3.push("decide", decision("extract")); s3.push("sql", sql_answer(GOOD))
    c3 = Consultation(engine_for(db.reader_dsn, s3), s3, experience=exp)
    c3.send("Build the dataset")
    r3 = c3.send("extract")
    assert not any(e["kind"] == "hit" for e in exp.events) and r3.run_id and c3.pending[r3.run_id]["sql"] == CT.in_key_order(GOOD.strip(), SPEC)
    RESULTS["cache_wrong"] = {**out, "reused_after_confirmation": False, "message_to_analyst": r3.text[:900]}


def teardown_module(module):
    p = os.environ.get("STAGE3A_CONTROLS_OUT")
    if p:
        with open(p, "w") as f:
            json.dump(RESULTS, f, indent=1, default=str)
