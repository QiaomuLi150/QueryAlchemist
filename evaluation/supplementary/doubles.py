"""Deterministic test doubles: a scripted model and canned decisions, statements and specifications. Used by the harness's own tests and by the smoke commands; never by a live run.

These mirror the runtime's offline-test support (tests/consultation_support.py) so that the harness's tests do not depend on the runtime's test tree."""
from __future__ import annotations

import json
from collections import defaultdict, deque


class Script:
    """A scripted model. Responses are queued per path (decide / sql / guidance / converse); every request is kept so a test can inspect exactly what the model was given."""

    def __init__(self):
        self.q = defaultdict(deque)
        self.seen = []
        self.last_usage = None
        self.attempts = 1
        self.retries = 0

    def push(self, path, obj):
        self.q[path].append(obj)
        return self

    @staticmethod
    def path_of(messages):
        s = messages[0]["content"]
        return ("decide" if s.startswith("You are a professional data consultant") else "sql" if s.startswith("You write ONE") else "guidance" if s.startswith("You advise")
                else "converse" if s.startswith("You are a data consultant in a plain conversation") else "other")

    def __call__(self, messages, schema=None, deadline=None):
        path = self.path_of(messages)
        self.seen.append((path, messages))
        if not self.q[path]:
            raise AssertionError(f"unexpected model call on path {path!r}")
        obj = self.q[path].popleft()
        out = obj if isinstance(obj, str) else json.dumps(obj)
        self.last_usage = {"prompt_tokens": sum(len(m["content"]) for m in messages) // 4, "completion_tokens": len(out) // 4}
        return out

    def calls(self, path):
        return [m for p, m in self.seen if p == path]

    def remaining(self):
        return {k: len(v) for k, v in self.q.items() if v}


def decision(action, message="", retrieve=None, approaches=None, spec=None, lookup="", proceed=False, profile=None):
    d = {"action": action, "message": message, "retrieve": retrieve or {"queries": [], "tables": []}, "approaches": approaches or [], "spec": spec, "lookup_question": lookup}
    if proceed:
        d["proceed"] = True
    if profile:
        d["profile"] = profile
    return d


def sql_answer(sql_text, notes=""):
    return {"sql": sql_text, "notes": notes}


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
SQL_COUNT = "SELECT COUNT(*) AS n FROM credit.credit_tradelines"
SQL_UNKNOWN_COLUMN = "SELECT t.tradeline_id, t.no_such_column FROM credit.credit_tradelines t"

REQUEST_DELINQ = "Build one row per credit account with its credit limit and the worst days past due on any delinquency event."
