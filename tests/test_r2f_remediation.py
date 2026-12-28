"""R2-F remediation: what the analyst receives (an answer or a dataset) is a typed part of the decision, a stated absence of a target is no target, and a specified dataset has a stable row order.

No language model: decisions and statements are scripted, so these tests show what the CODE does with a decision. They cannot show that a model decides better; that needs the paired live evaluation
(docs/r2/R2_F_TARGETED_LIVE_PROTOCOL.md). Tables and wordings here are not those of the live registrations' missed requests.
Tests marked CONTROL pass before and after the correction; the others fail on the baseline (1e49111)."""
import csv
import io
import json
import zipfile

import pytest

from nl2sql.consultation import contract as CT
from nl2sql.consultation import prompts as P
from nl2sql.consultation import spec as SP
from nl2sql.consultation.controller import Consultation
from nl2sql.knowledge.repository import KnowledgeRepository
from nl2sql.knowledge.service import KnowledgeConfig, KnowledgeService
from nl2sql.original_db import loader as L
from tests.consultation_support import SPEC_DELINQ, Script, engine_for, make_server, need_pg, role_dsn, sql_answer
from tests.consultation_support import decision as _decision

NONE = {"description": "", "source": ""}
KEY = "lender_id"
LENDERS = {"title": "Lenders", "objective": "the lenders and their charter category", "population": "all lenders", "grain": "one row per lender", "grain_key": ["credit.lenders.lender_id"], "target": NONE,
           "features": [{"name": "charter_category", "definition": "charter category of the lender", "sources": ["credit.lenders.charter_category"]}], "filters": [], "time_constraints": [], "tables": []}
SQL_LENDERS = "SELECT l.lender_id, l.charter_category FROM credit.lenders l"


def decision(action, delivery=None, proceed=False, **kw):
    d = {**_decision(action, **kw), "proceed": proceed}
    return d if delivery is None else {"delivery": delivery, **d}


# ------------------------------------------------------------------------------------------------------ 1. the decision contract
def test_the_decision_states_what_the_analyst_receives_before_it_states_the_action():
    props = list(P.DECIDE_SCHEMA["properties"])
    assert props.index("delivery") < props.index("action")                                 # generated first, in the same call: the action follows from it
    assert P.DECIDE_SCHEMA["properties"]["delivery"]["enum"] == ["none", "answer", "dataset"] and "delivery" in P.DECIDE_SCHEMA["required"]


def test_the_instructions_do_not_reserve_datasets_for_modelling_or_send_record_tables_to_lookup():
    s = P.DECIDE_SYSTEM
    assert "use specify only for a dataset to be built for modelling" not in s and "a query result (rows," not in s
    for word in ("List the", "at least"):                                                  # the observed phrasing is not memorised
        assert word not in s


# ------------------------------------------------------------------------------------------------------ 2. a stated absence of a target
ABSENT = ["None (descriptive dataset, not a modelling target).", "none", "None; descriptive dataset.", "No target; this is a feature dataset.", "No target defined; this is a feature/exposure dataset.", "N/A (extraction)",
          "n/a", "Not applicable (feature engineering task).", "Not applicable", "Not a modelling target; this is a descriptive dataset.", "No modelling target", "No prediction target is requested."]
PRESENT = ["the account has a delinquency event", "None of the payments was late within 12 months", "No payment received in 90 days", "Not paid in full by the due date", "no target payment made in the window",
           "NA region default flag", "nonexistent collateral flag", "Not a targeted customer"]


@pytest.mark.parametrize("text", ABSENT)
def test_a_target_described_as_absent_is_no_target(text):
    spec = {**LENDERS, "target": {"description": text, "source": ""}}
    c = CT.from_spec(spec)
    assert c.target is False and c.as_payload()["target_column"] == "none" and SP.declares_target(spec) is False
    codes = [f.code for f in CT.projection_findings("SELECT lender_id, charter_category, lender_name FROM credit.lenders", spec)]
    assert codes == ["projection_extra"]                                                   # the unrequested column is no longer let through as "the target"
    assert CT.result_property([KEY, "charter_category", "lender_name"], spec)[0] == "defect"


@pytest.mark.parametrize("text", PRESENT)
def test_control_a_real_target_stays_a_target(text):
    """CONTROL (contract behaviour is that of the baseline)."""
    assert CT.from_spec({**LENDERS, "target": {"description": text, "source": ""}}).target is True


def test_control_a_target_with_a_source_column_is_always_a_target():
    """CONTROL: the source is the stronger statement; words alone do not remove it."""
    assert CT.from_spec({**LENDERS, "target": {"description": "None", "source": "credit.lenders.lender_name"}}).target is True
    assert CT.from_spec(LENDERS).target is False


# ------------------------------------------------------------------------------------------------------ 3. row order of a specified dataset
def test_a_specified_dataset_is_ordered_by_its_grain_key():
    assert CT.in_key_order(SQL_LENDERS, LENDERS) == SQL_LENDERS + "\nORDER BY 1"
    assert CT.in_key_order("SELECT charter_category, lender_id FROM credit.lenders -- note", LENDERS).endswith("-- note\nORDER BY 2")
    two = {**LENDERS, "grain_key": ["credit.lenders.lender_id", "credit.lenders.charter_category"], "features": [{"name": "n", "definition": "rows", "sources": []}]}
    assert CT.in_key_order("SELECT lender_id, charter_category, COUNT(*) AS n FROM credit.lenders GROUP BY 1, 2", two).endswith("ORDER BY 1, 2")


@pytest.mark.parametrize("sql,spec", [
    (SQL_LENDERS + " ORDER BY charter_category", LENDERS), (SQL_LENDERS + " LIMIT 5", LENDERS), (SQL_LENDERS + " OFFSET 5", LENDERS), (SQL_LENDERS + " FETCH FIRST 5 ROWS ONLY", LENDERS), ("SELECT * FROM credit.lenders", LENDERS),
    ("SELECT charter_category FROM credit.lenders", LENDERS), (SQL_LENDERS, {**LENDERS, "grain_key": []}), (SQL_LENDERS, None), ("SELECT FROM WHERE", LENDERS)])
def test_a_statement_that_orders_limits_or_has_no_readable_key_is_left_alone(sql, spec):
    assert CT.in_key_order(sql, spec) == sql


# ------------------------------------------------------------------------------------------------------ 4. the consultation, on the original database
@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    return L.load_original(server, "original_credit")


def consult(db, s, dsn=None, reuse=False, **kw):
    kn = KnowledgeService(KnowledgeRepository.load(), KnowledgeConfig(references=False, executable=True)) if reuse else None
    return Consultation(engine_for(dsn or db.reader_dsn, s), s, knowledge=kn, **kw)


def export(c, rid):
    z = zipfile.ZipFile(io.BytesIO(c.export(rid)))
    return list(csv.reader(io.StringIO(z.read("dataset.csv").decode()))), json.loads(z.read("specification.json")), z.read("query.sql").decode()


ROWS_REQUESTS = ["Export the lenders with their charter category as a dataset.",           # explicit dataset / export
                 "Which lenders do we have, and what is the charter category of each?",    # implicit table of records
                 "Show all lenders together with their charter category."]                 # paraphrased listing


@need_pg
@pytest.mark.parametrize("say", ROWS_REQUESTS)
def test_a_dataset_answered_as_a_lookup_is_sent_back_once_and_delivered_through_a_specification(db, say):
    s = Script()
    c = consult(db, s)
    s.push("decide", decision("lookup", "dataset", lookup=say))
    s.push("decide", decision("specify", "dataset", proceed=True, spec=LENDERS))
    s.push("sql", sql_answer(SQL_LENDERS))
    r = c.send(say)
    assert r.action == "specify" and c.pending[r.run_id]["kind"] == "dataset" and r.model_calls == 3 and len(s.calls("decide")) == 2
    assert [e["outcome"] for e in c.events if e["kind"] == "delivery_conflict"] == ["specify"]
    c.approve(r.run_id)
    rows, spec, sql = export(c, r.run_id)
    assert rows[0] == [KEY, "charter_category"] and spec["grain_key"] == LENDERS["grain_key"] and sql.endswith("ORDER BY 1;\n") and len(c.ws.deliveries) == 1
    assert [int(x[0]) for x in rows[1:]] == sorted(int(x[0]) for x in rows[1:])


@need_pg
def test_the_correction_happens_once_and_a_repeated_conflict_is_answered_with_a_plain_label(db):
    s = Script()
    c = consult(db, s)
    for _ in range(2):
        s.push("decide", decision("lookup", "dataset", lookup="the lenders"))
    s.push("sql", sql_answer(SQL_LENDERS))
    r = c.send("Show all lenders together with their charter category.")
    assert r.model_calls == 3 and c.pending[r.run_id]["kind"] == "lookup" and "not a specified dataset" in r.text and "for specification v" not in r.text
    assert [e["outcome"] for e in c.events if e["kind"] == "delivery_conflict"] == ["lookup"]


@need_pg
def test_no_correction_is_started_that_the_turn_cannot_pay_for(db):
    s = Script()
    c = consult(db, s, max_calls_per_turn=2)
    s.push("decide", decision("lookup", "dataset", lookup="the lenders"))
    s.push("sql", sql_answer(SQL_LENDERS))
    r = c.send("Show all lenders together with their charter category.")
    assert r.model_calls == 2 and r.stop_reason == "done" and "not a specified dataset" in r.text
    assert [e["outcome"] for e in c.events if e["kind"] == "delivery_conflict"] == ["no_budget"]


@need_pg
@pytest.mark.parametrize("delivery", ["answer", None])
def test_a_genuine_lookup_costs_no_extra_call_and_is_labelled_as_one(db, delivery):
    """A decision without the field (a scripted model, an older client) behaves as before."""
    s = Script()
    c = consult(db, s)
    s.push("decide", decision("lookup", delivery, lookup="How many lenders are there?"))
    s.push("sql", sql_answer("SELECT COUNT(*) AS n FROM credit.lenders"))
    r = c.send("How many lenders are there?")
    assert r.model_calls == 2 and c.pending[r.run_id]["kind"] == "lookup" and "ORDER BY" not in c.pending[r.run_id]["sql"] and "for specification v" not in r.text
    c.approve(r.run_id)
    assert c.ws.get("dataset") is None and not c.ws.deliveries and not [e for e in c.events if e["kind"] == "delivery_conflict"]


@need_pg
@pytest.mark.parametrize("action,delivery", [("reply", "none"), ("ask", "none"), ("recommend", "none"), ("ask", "dataset")])
def test_control_consultation_and_clarification_are_not_pushed_toward_sql(db, action, delivery):
    """CONTROL: exploratory and ambiguous requests keep their one call and offer no statement, also when a dataset is what the analyst will want in the end."""
    s = Script()
    c = consult(db, s)
    s.push("decide", decision(action, delivery, message="Which population do you mean?"))
    r = c.send("Help me with my portfolio.")
    assert r.model_calls == 1 and not r.run_id and not c.pending and r.action == action


@need_pg
def test_a_verified_template_is_reused_even_when_the_decision_calls_it_a_dataset(db):
    """Reuse is decided on the analyst's own words before any correction: no second decision, no SQL call."""
    q = "How is the lenders record population distributed by charter category?"
    s = Script()
    c = consult(db, s, reuse=True)
    s.push("decide", decision("lookup", "dataset", lookup=q))
    r = c.send(q)
    assert r.model_calls == 1 and r.knowledge["reuse"]["level"] in ("L1", "L2") and r.run_id and not s.calls("sql")
    assert "ORDER BY 1" not in c.pending[r.run_id]["sql"].splitlines()[-1] or c.pending[r.run_id]["sql"].count("\n") == 0        # the verified statement is offered as verified


@need_pg
def test_the_corrected_route_keeps_authorization(db, server):
    """The specification is assessed against the principal's own catalogue: a table outside the grant is refused and no statement is written."""
    dsn = role_dsn(server, db, "r2f_narrow", ["core.consumers"])
    s = Script()
    c = consult(db, s, dsn=dsn)
    s.push("decide", decision("lookup", "dataset", lookup="lenders"))
    s.push("decide", decision("specify", "dataset", proceed=True, spec=LENDERS))
    r = c.send("Show all lenders together with their charter category.")
    assert not r.run_id and not c.pending and not s.calls("sql") and r.feasibility["status"] == "unsupported"
    assert not any("credit.lenders" in m["content"] for call in s.calls("decide") for m in call)


@need_pg
def test_the_corrected_route_keeps_revision_and_invalidation(db):
    s = Script()
    c = consult(db, s)
    s.push("decide", decision("lookup", "dataset", lookup="lenders"))
    s.push("decide", decision("specify", "dataset", proceed=True, spec=LENDERS))
    s.push("sql", sql_answer(SQL_LENDERS))
    first = c.send("Show all lenders together with their charter category.")
    more = {**LENDERS, "features": [*LENDERS["features"], {"name": "lender_name", "definition": "name of the lender", "sources": ["credit.lenders.lender_name"]}]}
    s.push("decide", decision("specify", "dataset", spec=more))
    c.send("Also add the lender name.")
    refused = c.approve(first.run_id)
    assert first.run_id not in c.delivered and ("no longer" in refused.text) and c.ws.get("sql") is None
    s.push("decide", decision("extract", "dataset"))
    s.push("sql", sql_answer("SELECT lender_id, charter_category, lender_name FROM credit.lenders"))
    r = c.send("extract")
    c.approve(r.run_id)
    assert export(c, r.run_id)[0][0] == [KEY, "charter_category", "lender_name"]


@need_pg
def test_an_unrequested_column_is_repaired_when_the_specification_says_there_is_no_target(db):
    s = Script()
    c = consult(db, s)
    s.push("decide", decision("specify", "dataset", proceed=True, spec={**LENDERS, "target": {"description": "None (descriptive dataset).", "source": ""}}))
    s.push("sql", sql_answer("SELECT lender_id, charter_category, lender_name FROM credit.lenders"))
    s.push("sql", sql_answer(SQL_LENDERS))
    r = c.send("Show all lenders together with their charter category.")
    assert "after one repair" in r.text and "the target is described but no source column" not in r.text
    c.approve(r.run_id)
    assert export(c, r.run_id)[0][0] == [KEY, "charter_category"]


@need_pg
def test_two_runs_of_a_joined_dataset_export_the_same_bytes_whatever_plan_the_database_picks(db):
    import psycopg
    joined = ("SELECT t.tradeline_id, t.credit_limit, MAX(d.days_past_due) AS max_days_past_due FROM credit.credit_tradelines t LEFT JOIN collections.delinquency_events d ON d.tradeline_id = t.tradeline_id "
              "GROUP BY t.tradeline_id, t.credit_limit")
    out = []
    for plan in ({"enable_hashagg": "off"}, {"enable_sort": "off", "enable_indexscan": "off", "enable_indexonlyscan": "off", "enable_bitmapscan": "off"}):          # a sorted and a hashed aggregate
        with psycopg.connect(db.admin_dsn, autocommit=True) as a:
            a.execute("ALTER ROLE CURRENT_USER RESET ALL")
            for k, v in plan.items():
                a.execute(f"ALTER ROLE CURRENT_USER SET {k} = {v}")
        s = Script()
        c = consult(db, s, dsn=db.admin_dsn)
        s.push("decide", decision("specify", "dataset", proceed=True, spec={**SPEC_DELINQ, "target": NONE}))
        s.push("sql", sql_answer(joined))
        r = c.send("One row per credit account with its limit and its largest days past due.")
        c.approve(r.run_id)
        out.append(export(c, r.run_id)[0])
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute("ALTER ROLE CURRENT_USER RESET ALL")
    assert out[0] == out[1] and len(out[0]) == 101
