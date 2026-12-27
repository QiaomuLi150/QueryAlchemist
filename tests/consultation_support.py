"""Shared offline support for the consultation tests: the original database in a disposable PostgreSQL, a scripted model, and ready-made decisions, specifications and statements."""
import json
from collections import defaultdict, deque

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from nl2sql.pgtemp import default_pg_bin, disposable_postgres
from nl2sql.qa.engine import Engine

PG_BIN = default_pg_bin()
need_pg = pytest.mark.skipif(not PG_BIN, reason="no PostgreSQL binaries")


def make_server(tmp_path_factory):
    with disposable_postgres(tmp_path_factory.mktemp("pg"), PG_BIN, max_connections=40) as admin:
        yield admin


class Script:
    """A scripted model. Responses are queued per path (decide / sql / guidance); every request is kept so tests can inspect exactly what the model was given."""

    def __init__(self):
        self.q = defaultdict(deque)
        self.seen = []

    def push(self, path, obj):
        self.q[path].append(obj)

    def path_of(self, messages):
        s = messages[0]["content"]
        return "decide" if s.startswith("You are a professional data consultant") else "sql" if s.startswith("You write ONE") else "guidance" if s.startswith("You advise") else "other"

    def __call__(self, messages, schema=None):
        path = self.path_of(messages)
        self.seen.append((path, messages))
        if not self.q[path]:
            raise AssertionError(f"unexpected model call on path {path!r}")
        obj = self.q[path].popleft()
        return obj if isinstance(obj, str) else json.dumps(obj)

    def calls(self, path):
        return [m for p, m in self.seen if p == path]


def decision(action, message="", retrieve=None, approaches=None, spec=None, lookup=""):
    return {"action": action, "message": message, "retrieve": retrieve or {"queries": [], "tables": []}, "approaches": approaches or [], "spec": spec, "lookup_question": lookup}


SPEC_DELINQ = {
    "title": "Delinquency flag per credit account", "objective": "early delinquency risk on credit accounts", "population": "all credit accounts",
    "grain": "one row per credit account", "grain_key": ["credit.credit_tradelines.tradeline_id"],
    "target": {"description": "the account has a delinquency event", "source": "collections.delinquency_events.delinquency_id"},
    "features": [{"name": "credit_limit", "definition": "the account's credit limit", "sources": ["credit.credit_tradelines.credit_limit"]},
                 {"name": "max_days_past_due", "definition": "the most days past due on any delinquency event of the account", "sources": ["collections.delinquency_events.days_past_due"]}],
    "filters": [], "time_constraints": [], "tables": []}

SQL_GOOD = ("SELECT t.tradeline_id, t.credit_limit, COALESCE(d.max_days_past_due, 0) AS max_days_past_due, (d.tradeline_id IS NOT NULL) AS has_delinquency "
            "FROM credit.credit_tradelines t LEFT JOIN (SELECT tradeline_id, MAX(days_past_due) AS max_days_past_due FROM collections.delinquency_events GROUP BY tradeline_id) d "
            "ON d.tradeline_id = t.tradeline_id")
SQL_UNDECLARED = ("SELECT t.tradeline_id, t.credit_limit, d.days_past_due AS max_days_past_due FROM credit.credit_tradelines t "
                  "JOIN collections.delinquency_events d ON d.delinquency_id = t.tradeline_id")


def sql_answer(sql_text, notes=""):
    return {"sql": sql_text, "notes": notes}


def role_dsn(server, db, name, grants):
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute(sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(name)))
        a.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(sql.Identifier(name)))
        for s in {g.split(".")[0] for g in grants}:
            a.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(s), sql.Identifier(name)))
        for g in grants:
            s, t = g.split(".")
            a.execute(sql.SQL("GRANT SELECT ON {}.{} TO {}").format(sql.Identifier(s), sql.Identifier(t), sql.Identifier(name)))
    return make_conninfo(server, dbname="original_credit", user=name)


def engine_for(dsn, script):
    return Engine(dsn, script, "R1", registry={"R1": lambda *a, **k: (_ for _ in ()).throw(AssertionError("the consultation never calls the engine's arms"))})
