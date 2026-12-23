"""M21 R5 intent verifier on a throwaway PostgreSQL with a scripted ``ask``. No model, no network."""
import json
import shutil
import tempfile

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from nl2sql.m21 import intent as I

DDL = """CREATE SCHEMA cf;
CREATE TABLE cf.persons(pid integer PRIMARY KEY, full_name text NOT NULL, status text NOT NULL);
CREATE TABLE cf.orders(oid integer PRIMARY KEY, pid integer NOT NULL REFERENCES cf.persons(pid), placed date NOT NULL, amount numeric NOT NULL);"""


def T(tid, pk, cols, fks=()):
    return {"table_id": tid, "primary_key": pk, "foreign_keys": list(fks), "columns": [{"name": n, "data_type": t} for n, t in cols]}


TABLES = [T("cf.persons", ["pid"], [("pid", "integer"), ("full_name", "text"), ("status", "text")]),
          T("cf.orders", ["oid"], [("oid", "integer"), ("pid", "integer"), ("placed", "date"), ("amount", "numeric")], [{"columns": ["pid"], "references_table": "cf.persons", "references_columns": ["pid"]}])]


@pytest.fixture(scope="module")
def run():
    pgserver = pytest.importorskip("pgserver")
    d = tempfile.mkdtemp(prefix="m21i-")
    srv = pgserver.get_server(d, cleanup_mode="stop")
    base = srv.get_uri()
    with psycopg.connect(base, autocommit=True) as c:
        c.execute("CREATE DATABASE m21i"); c.execute("CREATE ROLE m21r LOGIN")
    with psycopg.connect(make_conninfo(base, dbname="m21i"), autocommit=True) as c:
        c.execute(DDL)
        c.execute("INSERT INTO cf.persons VALUES (1,'Ann','active'),(2,'Bob','closed'),(3,'Cy','active')")
        c.execute("INSERT INTO cf.orders VALUES (1,1,'2025-03-01',10),(2,2,'2026-02-01',20),(3,2,'2026-02-02',5)")
        c.execute("GRANT USAGE ON SCHEMA cf TO m21r; GRANT SELECT ON cf.persons, cf.orders TO m21r")
    reader = make_conninfo(base, dbname="m21i", user="m21r")

    def _run(sql):
        with psycopg.connect(reader, options="-c default_transaction_read_only=on") as con:
            cur = con.execute(sql)
            return [x.name for x in cur.description], [list(r) for r in cur.fetchall()]
    yield _run
    srv.cleanup()
    shutil.rmtree(d, ignore_errors=True)


def iv(run, **kw):
    return I.IntentVerifier(TABLES, {}, run, **kw)


def test_flag_off_by_default():
    assert not I.enabled({})
    assert I.enabled({"QA_M21_INTENT": "1"}) and I.enabled({"QA_FLAGS": "x,m21i"})


GROUPED = "SELECT o.pid, SUM(o.amount) AS total FROM cf.orders o GROUP BY o.pid"       # group key shown: no M20 shape finding


def test_evidence_decisive_needs_no_ask(run):
    calls = []
    v = iv(run, ask=lambda *a: calls.append(a) or "satisfied").verify("What is the total amount of all orders?", GROUPED)
    assert [f.code for f in v.confirmed] == ["grain_scalar_grouped"] and v.confirmed[0].basis == "evidence" and not calls and v.calls_to_ask == 0
    assert "single value" in v.repair


def test_evidence_refutes(run):
    v = iv(run).verify("What is the total amount of orders of person 1?", "SELECT SUM(o.amount) AS total FROM cf.orders o WHERE o.pid = 1 GROUP BY o.pid")
    assert not v.confirmed_intent and v.intent[0].severity == "refuted"


NEG = ("Which persons have never placed an order?", "SELECT p.pid, p.full_name FROM cf.persons p JOIN cf.orders o ON o.pid = p.pid")


@pytest.mark.parametrize("answer,severity", [("violated", "confirmed"), ("satisfied", "refuted"), ("unsure", "uncertain"), (None, "uncertain")])
def test_ask_stage(run, answer, severity):
    ask = None if answer is None else (lambda q, o, s, e: answer)
    v = iv(run, ask=ask).verify(*NEG)
    f = next(f for f in v.intent if f.code == "negation_missing")
    assert f.severity == severity and v.calls_to_ask == (0 if answer is None else 1)
    assert (v.repair is not None) == (severity == "confirmed")          # uncertain interpretations are never repaired
    if severity == "uncertain":
        assert v.clarifications


def test_missing_word_alone_never_flags(run):
    v = iv(run).verify("Which esteemed persons placed delightful orders?", "SELECT p.pid FROM cf.persons p JOIN cf.orders o ON o.pid = p.pid")
    assert not v.confirmed and not v.uncertain


def test_revalidate(run):
    x = iv(run)
    q = "What is the total amount of all orders?"
    prior = x.verify(q, GROUPED)
    assert not x.revalidate(q, GROUPED, prior).accepted
    good = x.revalidate(q, "SELECT SUM(o.amount) AS total FROM cf.orders o", prior)
    assert good.accepted and good.resolved == ["grain:scalar"]
    assert x.revalidate(q, "DELETE FROM cf.orders", prior).security


def test_security_stops_before_probes(run):
    v = iv(run).verify("How many?", "DELETE FROM cf.orders")
    assert v.security and v.evidence_queries == 0 and v.repair is None


def test_make_ask_degrades_to_unsure():
    def boom(m, s):
        raise RuntimeError
    for chat in (boom, lambda m, s: "not json", lambda m, s: json.dumps({"verdict": "maybe"})):
        assert I.make_ask(chat)("q", "o", "SELECT 1", "e") == "unsure"
    assert I.make_ask(lambda m, s: json.dumps({"verdict": "violated", "reason": "r"}))("q", "o", "SELECT 1", "e") == "violated"
    assert len(I.ask_messages("q", "o", "SELECT 1", "e")) == 2


def test_r5_arm(run):
    pytest.importorskip("nl2sql.m21.repair_arms")
    from nl2sql.m21 import intent_arm
    arm = intent_arm.build()                                            # not registered: the harness's own tests expect an empty R5 slot
    p = arm.plan(NEG[0], TABLES, {}, run, NEG[1])
    assert p.needs_call and p.max_calls == 2 and p.schema == I.ASK_SCHEMA
    fixed = "SELECT p.pid, p.full_name FROM cf.persons p WHERE NOT EXISTS (SELECT 1 FROM cf.orders o WHERE o.pid = p.pid)"

    def chat(messages, schema):
        return json.dumps({"verdict": "violated", "reason": "x"} if schema == I.ASK_SCHEMA else {"sql": fixed})
    o = arm(NEG[0], TABLES, {}, chat, run, NEG[1])
    assert o.adopted and o.calls == 2 and o.sql == fixed
    o2 = arm(NEG[0], TABLES, {}, lambda m, s: json.dumps({"verdict": "satisfied", "reason": "x"}), run, NEG[1])
    assert o2.calls == 1 and not o2.changed
