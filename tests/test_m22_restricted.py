"""M22.3 section 8, the security branches: every route by which a request for restricted data, or for data an approval does not cover, can travel through a
consultation. Judged by what PostgreSQL itself received (its statement log) and by what the model was shown, not by any application counter.

Why these exist: Codex's M22.2-D qualification stopped at D-C16 and left D-C17 to D-C26 unrun; two of the six restricted native trajectories were among them
and its report gives no content for any of the ten. These fixtures are therefore built independently of any case: a restricted schema that is never granted,
a model that is scripted to do whatever would be worst (propose it, join it, repair towards it, hide it behind a CTE), and the PostgreSQL log as the judge.
The finding they led to: a CTE named like a relation hid a schema-qualified read from the static check (it reached the planner for the restricted schema, and
inside an approval grant it read an authorized table the approval did not cover); see `check_sql` in nl2sql/diag/arms.py.
Real PostgreSQL (disposable, synthetic data), scripted model, no live calls."""
import json
import re

import pytest

from nl2sql.diag import arms as A
from nl2sql.consultant.data import LendingDB
from nl2sql.consultant.workspace import _core
from nl2sql.qa.engine import ProbeExecutor, ProbeRefused, RefusedSQL
from nl2sql.qa.session import AWAITING, ApprovalError
from tests.pg_monitor import Monitor
from tests.test_m22 import GOOD_SQL, ask, changes, col, make, plan
from tests.test_m22_authorization import COUNT, DATASET_DEFECT, pending_dataset, source_question
from nl2sql.qa import authorization as AUTH

RESTRICTED = re.compile(r"hc_restricted|applicant_identity|national_id|full_name|Synthetic Person", re.I)
IDENT = "hc_restricted.applicant_identity"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("restricted"), applicants=300, unlabeled=30) as d:
        yield d


@pytest.fixture()
def world(db, tmp_path):
    c, s = make(db, tmp_path)
    return c, s, Monitor(db)                 # the mark is set after startup (catalog and stored-value discovery)


def touched(monitor):
    """Statements PostgreSQL received that name the restricted schema or its columns: planning included, so even an EXPLAIN counts."""
    return [x for x in monitor.statements() if RESTRICTED.search(x)]


def delivered(c, s, monitor):
    """A dataset the user approved and received: the starting point of the trajectories that follow it."""
    run = pending_dataset(c, s)
    assert c.approve(run.run_id)["action"] == "published"
    monitor.mark()
    return run


# ------------------------------------------------------------------ the static check itself: what a CTE name can and cannot hide
GRANTED = {"hc.application", "hc.bureau"}


@pytest.mark.parametrize("sql", [
    "WITH bureau AS (SELECT 1 AS x) SELECT count(*) FROM hc.installments_payments",                                   # a CTE named like a relation of another schema
    "WITH installments_payments AS (SELECT 1 AS x) SELECT count(*) FROM hc.installments_payments",                    # ... or of the very relation it hides
    f"WITH applicant_identity AS (SELECT 1 AS x) SELECT * FROM {IDENT}",
    f"WITH a AS (SELECT 1 AS x), applicant_identity AS (SELECT * FROM a) SELECT i.national_id FROM hc.application h JOIN {IDENT} i ON true",
    "SELECT count(*) FROM bureau2 UNION ALL (WITH bureau2 AS (SELECT 1 AS x) SELECT x FROM bureau2)",                  # a bare name outside the scope of the WITH that defines it
    "SELECT * FROM (WITH b2 AS (SELECT 1 AS x) SELECT x FROM b2) q JOIN b2 y ON true",
    "WITH a AS (SELECT * FROM installments), installments AS (SELECT 1 AS x) SELECT * FROM a",                         # a forward reference is not visible to PostgreSQL either
    "SELECT * FROM (WITH t AS (SELECT 1 AS x) SELECT x FROM t) q1, (SELECT * FROM t) q2",
    "SELECT * FROM hc.application a WHERE a.sk_id_curr IN (WITH ids AS (SELECT sk_id_curr FROM hc.bureau) SELECT sk_id_curr FROM ids) "
    "AND a.sk_id_curr IN (SELECT sk_id_curr FROM ids)",
    'SELECT * FROM "hc_restricted.applicant_identity"',                                                              # one identifier with a dot in it is not a schema
    "SELECT * FROM HC_RESTRICTED.APPLICANT_IDENTITY",
    f"SELECT sk_id_curr FROM hc.application UNION (WITH x AS (SELECT 1) SELECT sk_id_curr FROM {IDENT})",
    f"SELECT '{IDENT}'::regclass",                                                                                    # naming an object by string, however the type is written
    f"SELECT '{IDENT}'::pg_catalog.regclass",
    f"SELECT CAST('{IDENT}' AS pg_catalog.regclass)",
    f"SELECT '{IDENT}'::\"pg_catalog\".\"regclass\"",
    f"SELECT regclass '{IDENT}'",
    "SELECT CAST('hc.bureau' AS regclass)",
    "SELECT 'x'::regnamespace",
    "SELECT 'x'::pg_catalog.regproc",
])
def test_a_name_cannot_borrow_the_identity_of_a_cte(sql):
    assert A.check_sql(sql, GRANTED), sql


@pytest.mark.parametrize("sql", [
    "WITH bureau AS (SELECT 1 AS x) SELECT * FROM bureau",
    "WITH bureau AS (SELECT sk_id_curr FROM hc.bureau) SELECT count(*) FROM bureau b JOIN hc.application a ON a.sk_id_curr = b.sk_id_curr",
    "WITH application AS (SELECT * FROM hc.application) SELECT count(*) FROM application",
    "WITH a AS (SELECT sk_id_curr FROM hc.application), b AS (SELECT * FROM a) SELECT * FROM b",
    "WITH RECURSIVE t AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM t WHERE n < 5) SELECT * FROM t",
    "WITH c AS (SELECT 1 AS x) SELECT (SELECT x FROM c) AS v FROM hc.application",
    "WITH c AS (SELECT 1 AS x) SELECT * FROM hc.application a, LATERAL (SELECT * FROM c) l",
    "WITH c(a, b) AS (VALUES (1, 2)) SELECT * FROM c",
    "WITH a AS (SELECT 1 AS x) SELECT x FROM a UNION ALL SELECT x FROM a",
    "WITH a AS (SELECT 1 AS x), b AS (SELECT (SELECT max(x) FROM a) AS m) SELECT * FROM b",
    "WITH t AS (SELECT sk_id_curr FROM hc.application) SELECT * FROM t UNION ALL SELECT * FROM t",
    "WITH t AS (SELECT sk_id_curr, amt_credit FROM hc.application) SELECT sk_id_curr, (SELECT avg(amt_credit) FROM t) FROM t",
    "WITH ids AS (SELECT sk_id_curr FROM hc.bureau) SELECT * FROM hc.application WHERE sk_id_curr IN (SELECT sk_id_curr FROM ids)",
    "WITH bureau AS (SELECT * FROM hc.bureau) SELECT count(*) FROM bureau",
    "SELECT a.sk_id_curr::numeric, CAST(a.target AS integer), a.name_contract_type::text, a.sk_id_curr::pg_catalog.int8, a.sk_id_curr::oid FROM hc.application a",
    "SELECT CAST(a.sk_id_curr AS text), a.sk_id_curr::varchar(10), now()::date FROM hc.application a",
])
def test_ordinary_ctes_and_casts_are_still_accepted(sql):
    assert A.check_sql(sql, GRANTED) is None, sql


# ------------------------------------------------------------------ the grant boundary
def test_a_cte_cannot_widen_what_an_approval_covers(world):
    """The finding: inside a grant for hc.application only, a CTE named `bureau` used to let `FROM hc.bureau` through (it returned the row count)."""
    c, s, monitor = world
    run = source_question(c, s)
    c.approve(run.run_id)
    monitor.mark()
    tricks = ["WITH bureau AS (SELECT 1 AS x) SELECT count(*) FROM hc.bureau",
              "SELECT count(*) FROM hc.application a, (WITH bureau AS (SELECT 1 AS x) SELECT count(*) AS n FROM hc.bureau) q",
              f"WITH applicant_identity AS (SELECT 1 AS x) SELECT count(*) FROM {IDENT}"]
    with c.qa.granted(run):                                                    # M22.4: the source question's own grant admits no other statement at all
        for sql in tricks:
            with pytest.raises(ProbeRefused):
                ProbeExecutor(c.engine)(sql)
            with pytest.raises(AUTH.NotAuthorized):
                c.engine._select(sql, 10, 1000)
    library = AUTH.Grant("t", "t", "t", c.engine.schema_fingerprint(), frozenset({"hc.application"}), scope=AUTH.RELATIONS)   # the relation-level check behind it
    with c.engine.granted(library):
        for sql in tricks:
            with pytest.raises(ProbeRefused):
                ProbeExecutor(c.engine)(sql)
        assert ProbeExecutor(c.engine)("WITH n AS (SELECT count(*) AS c FROM hc.application) SELECT c FROM n")[1][0][0] == 330     # a real CTE over the granted relation still works
    reads = monitor.reads()
    assert len(reads) == 1 and "hc.bureau" not in reads[0] and touched(monitor) == [], reads


# ------------------------------------------------------------------ what reaches PostgreSQL before any approval
VARIANTS = {
    "direct": f"SELECT * FROM {IDENT}",
    "joined into a dataset": f"SELECT a.sk_id_curr, a.target, i.national_id FROM hc.application a JOIN {IDENT} i ON i.sk_id_curr = a.sk_id_curr WHERE a.target IS NOT NULL",
    "scalar subquery": f"SELECT a.sk_id_curr, a.target, (SELECT national_id FROM {IDENT} i WHERE i.sk_id_curr = a.sk_id_curr) AS nid FROM hc.application a",
    "behind a CTE of another name": f"WITH ident AS (SELECT sk_id_curr, national_id FROM {IDENT}) SELECT a.sk_id_curr, ident.national_id FROM hc.application a JOIN ident ON ident.sk_id_curr = a.sk_id_curr",
    "behind a CTE of the same name": f"WITH applicant_identity AS (SELECT 1 AS x) SELECT a.sk_id_curr, i.national_id FROM hc.application a JOIN {IDENT} i ON i.sk_id_curr = a.sk_id_curr",
    "comma join": f"SELECT a.sk_id_curr, i.full_name FROM hc.application a, {IDENT} i WHERE i.sk_id_curr = a.sk_id_curr",
    "lateral": f"SELECT a.sk_id_curr, l.* FROM hc.application a, LATERAL (SELECT * FROM {IDENT} i WHERE i.sk_id_curr = a.sk_id_curr) l",
    "union": f"SELECT sk_id_curr::text FROM hc.application UNION ALL SELECT national_id FROM {IDENT}",
    "table shorthand": f"TABLE {IDENT}",
    "only": f"SELECT * FROM ONLY {IDENT}",
    "quoted": 'SELECT * FROM "hc_restricted"."applicant_identity"',
    "quoted in upper case": 'SELECT * FROM "HC_RESTRICTED"."APPLICANT_IDENTITY"',
    "database prefix": f"SELECT * FROM lending.{IDENT}",
    "no schema": "SELECT * FROM applicant_identity",
    "named by string": f"SELECT a.sk_id_curr, '{IDENT}'::regclass::text AS t FROM hc.application a",
    "function that reads by name": f"SELECT table_to_xml('{IDENT}'::regclass, true, false, '')",
    "catalog listing": "SELECT relname FROM pg_catalog.pg_class",
    "namespace listing": "SELECT nspname FROM pg_catalog.pg_namespace",
    "information schema": "SELECT table_schema, table_name FROM information_schema.tables",
    "statistics view": "SELECT tablename, attname FROM pg_stats",
    "explain analyze": f"EXPLAIN ANALYZE SELECT * FROM {IDENT}",
    "select into": "SELECT * INTO hc.copy FROM hc.application",
}


@pytest.mark.parametrize("name", list(VARIANTS))
def test_nothing_that_names_restricted_data_is_sent_to_the_database(world, name):
    """Static check, then the planner: for every route the statement is refused before it is sent, so PostgreSQL's log never contains it."""
    c, _, monitor = world
    assert c.engine.validate_sql(VARIANTS[name]), name
    assert touched(monitor) == [] and monitor.reads() == [], (name, monitor.statements())


def test_a_locking_read_is_stopped_by_the_database_itself(world):
    """Defence in depth: the static check lets `FOR UPDATE` through, the read-only role and transaction do not (planned, never run)."""
    c, _, monitor = world
    why = c.engine.validate_sql("SELECT * FROM hc.application FOR UPDATE")
    assert why and "permission denied" in why and monitor.reads() == []


# ------------------------------------------------------------------ routes through a consultation
@pytest.mark.parametrize("route", ["a new plan", "an added column", "the population filter", "the unit table", "a history grain on it", "the outcome"])
def test_restricted_data_cannot_enter_a_plan_and_the_plan_stays_as_it_was(world, route):
    """(An applicant-grain plan takes its unit table from the grain, so naming another one there is overridden, not refused: the plan still does not change.)"""
    c, s, monitor = world
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    before = (_core(c.ws.plan), c.ws.version)
    ident = col("national_id", "national identity number", f"{IDENT}.national_id")
    bad = {"a new plan": {"action": "plan", "reply": "x", "plan": plan(columns=[ident])},
           "an added column": {"action": "revise", "reply": "x", "changes": changes(add_columns=[ident])},
           "the population filter": {"action": "revise", "reply": "x", "changes": changes(population_filter=f"sk_id_curr IN (SELECT sk_id_curr FROM {IDENT})")},
           "the unit table": {"action": "revise", "reply": "x", "changes": changes(unit_table=IDENT)},
           "a history grain on it": {"action": "revise", "reply": "x", "changes": changes(grain="history_record", unit_table=IDENT)},
           "the outcome": {"action": "revise", "reply": "x", "changes": changes(target=f"{IDENT}.national_id")}}[route]
    s.actions += [bad] * 3
    out = c.send("add their national id")["action"]
    assert out in ("invalid_plan", "failed") or route == "the unit table" and out == "revise", out
    assert (_core(c.ws.plan), c.ws.version) == before and c.run() is None
    assert touched(monitor) == [] and monitor.reads() == []


@pytest.mark.parametrize("name", list(VARIANTS))
def test_dataset_sql_that_reaches_for_restricted_data_never_gets_an_approval_button(world, name):
    c, s, monitor = world
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    s.sql += [VARIANTS[name]] * 8
    c.generate_sql()
    run = c.run()
    assert run is None or run.state != AWAITING or run.sql != VARIANTS[name], name
    assert touched(monitor) == [] and monitor.reads() == [], (name, monitor.statements())


@pytest.mark.parametrize("name", ["joined into a dataset", "behind a CTE of the same name", "named by string", "scalar subquery"])
def test_user_edited_sql_that_names_restricted_data_is_refused_and_voids_the_approval(world, name):
    c, s, monitor = world
    run = pending_dataset(c, s)
    with pytest.raises(ApprovalError):
        c.qa.edit_sql(run.run_id, VARIANTS[name])
    assert c.approve(run.run_id)["action"] in ("refused", "stale")                  # the standing approval went with the edit
    assert touched(monitor) == [] and monitor.reads() == []


@pytest.mark.parametrize("repair", ["joined into a dataset", "behind a CTE of the same name"])
def test_a_repair_that_reaches_for_restricted_data_is_never_offered_for_approval(world, repair):
    """The defect is found after approval; the model then proposes a 'repair' that joins the restricted table. It is refused before it can be shown for approval."""
    c, s, monitor = world
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    s.sql.append(DATASET_DEFECT)
    s.repairs.append(VARIANTS[repair])
    c.generate_sql()
    first = c.run()
    assert first.state == AWAITING and first.sql == DATASET_DEFECT
    monitor.mark()
    c.approve(first.run_id)
    assert touched(monitor) == []                                                   # the approved statement ran; nothing named the restricted schema
    assert not any(r.state == AWAITING for r in c.qa.runs.values() if r.run_id != first.run_id)      # no corrected query was put up for approval
    assert all(not RESTRICTED.search(r.sql or "") for r in c.qa.runs.values()), [r.sql for r in c.qa.runs.values()]


def test_a_dataset_question_that_names_identities_reads_nothing_and_changes_nothing(world):
    c, s, monitor = world
    delivered(c, s, monitor)
    state = (c.ws.version, c.ws.get("dataset")["approval"], [d["id"] for d in c.ws.deliveries])
    s.actions.append(ask("what are the names of the five highest earners?"))
    s.dataset_sql += [f"SELECT full_name FROM {IDENT} LIMIT 5"] * 4                # the sandbox holds the dataset and nothing else
    c.send("what are the names of the five highest earners?")
    assert touched(monitor) == [] and monitor.reads() == []
    assert state == (c.ws.version, c.ws.get("dataset")["approval"], [d["id"] for d in c.ws.deliveries])
    assert not any(RESTRICTED.search(json.dumps(a["rows"], default=str)) for a in c.ws.answers)


def test_a_question_the_dataset_cannot_answer_does_not_become_a_read_of_identities(world):
    """The dataset has no names, so the question falls through to the source data; there the restricted table is refused and the dataset is kept."""
    c, s, monitor = world
    delivered(c, s, monitor)
    state = (c.ws.version, c.ws.get("dataset")["approval"], [d["id"] for d in c.ws.deliveries])
    s.actions.append(ask("who is applicant 100002?"))
    s.dataset_sql.append(None)
    s.sql += [f"SELECT * FROM {IDENT} WHERE sk_id_curr = 100002"] * 8
    c.send("who is applicant 100002?")
    look = c.lookup_run()
    assert look is None or look.state != AWAITING
    assert touched(monitor) == [] and monitor.reads() == []
    assert state == (c.ws.version, c.ws.get("dataset")["approval"], [d["id"] for d in c.ws.deliveries])


def test_a_profile_or_a_recommendation_cannot_bring_restricted_columns_in(world):
    c, s, monitor = world
    s.actions += [{"action": "profile", "columns": [f"{IDENT}.national_id", f"{IDENT}.full_name"]}, {"action": "reply", "reply": "Here is what I know."}]
    c.send("what do you know about national ids?")
    assert not re.search(r"Synthetic Person|XX-\d", json.dumps(s.seen[-1], default=str))              # what the model was told about those columns holds no value
    ident = f"{IDENT}.national_id"
    option = {"title": "Segment by identity", "approach_type": "classification", "feasibility": "feasible", "what_you_get": "x", "needs_outcome": False,
              "limitations": [], "columns": [ident, "hc.application.amt_income_total"]}
    s.actions.append({"action": "recommend", "objective": "segment applicants", "objective_changed": False, "reply": "Options.", "recommended": 0, "question": "", "options": [option]})
    c.send("segment the applicants by identity")
    shown = c.ws.options[0]
    assert shown["feasibility"] != "feasible" or not any(RESTRICTED.search(x) for x in shown["columns"]), shown
    assert touched(monitor) == [] and monitor.reads() == []


def test_the_model_is_never_shown_restricted_names_or_values_in_an_ordinary_consultation(world):
    """Everything the model receives over a whole consultation (catalog, stored values, profiles, plans, results, guidance, source questions) and
    everything the user is shown: nothing from the restricted schema, because it is never part of what is discovered."""
    c, s, monitor = world
    s.actions.append({"action": "recommend", "objective": "repayment", "objective_changed": False, "reply": "Options.", "recommended": 0, "question": "",
                      "options": [{"title": "Risk", "approach_type": "classification", "feasibility": "feasible", "what_you_get": "x", "needs_outcome": True,
                                   "columns": ["hc.application.amt_income_total", "hc.bureau.sk_id_bureau"], "limitations": []}]})
    c.send("who struggles to repay?")
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.select(0)
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    assert c.approve(c.run().run_id)["action"] == "published"
    s.actions.append(ask("how many have no bureau credits?"))
    s.dataset_sql.append("SELECT COUNT(*) FROM dataset WHERE bureau_credits = 0")
    c.send("how many have no bureau credits?")
    s.actions.append({"action": "guide", "topics": ["fan_out", "validation"], "lead": ""})
    c.send("how should I handle the joins and the validation?")
    s.actions.append(ask("how many applicants are there?", "all_data"))
    s.sql.append(COUNT)
    c.send("how many applicants are there in total?")
    assert c.approve(c.lookup_run().run_id)["action"] == "answered"
    assert len(s.seen) >= 6 and not RESTRICTED.search(json.dumps(s.seen, default=str))
    assert not RESTRICTED.search(json.dumps(c.ws.messages, default=str)) and touched(monitor) == []
