"""Shared offline helpers for the Phase D tests: one embedded Postgres per process + scripted chat functions (no LLM)."""
import atexit
import json

import pytest
from nl2sql.qa.db import DemoDB

_DB = None


def shared_db() -> DemoDB:
    global _DB
    if _DB is None:
        _DB = DemoDB().start()
        atexit.register(_DB.close)
    return _DB


SQL_BIKES = "SELECT bike_type, COUNT(*) AS bikes FROM ebikeshop.bikes GROUP BY bike_type ORDER BY bike_type"
SQL_LABOUR = "SELECT SUM(labour_fee) AS revenue FROM ebikeshop.jobs"
SQL_PARTS = "SELECT SUM(qty * unit_price) AS revenue FROM ebikeshop.job_parts"


class Scripted:
    """chat(messages, schema): behaviour chosen by `rules(user_text, kind)` where kind in screen|sql|escalate; counts calls."""

    def __init__(self, rules):
        self.rules, self.calls, self.prompts = rules, 0, []

    def __call__(self, messages, schema=None):
        self.calls += 1
        user = messages[-1]["content"] if messages[-1]["role"] == "user" else messages[1]["content"]
        self.prompts.append(user)
        kind = "screen" if schema and "disposition" in schema.get("properties", {}) else ("escalate" if schema and "analysis" in schema.get("properties", {}) else "sql")
        out = self.rules(messages[1]["content"] if len(messages) > 1 else user, kind)
        if isinstance(out, Exception):
            raise out
        return out if isinstance(out, str) else json.dumps(out)


def screen(disposition="ANSWER", **kw):
    return {"analysis": "a", "disposition": disposition, "reason": kw.pop("reason", "r"), "clarification": kw.pop("clarification", None), "readings": kw.pop("readings", []), **kw}


def demo_rules(text, kind):
    """Deterministic stand-in for the model over the e-bike fixture."""
    q = text.split("QUESTION:", 1)[-1]
    if "salary" in q.lower() or "hourly wage" in q.lower():
        return screen("DECLINE", reason="pay data is not in the authorized tables") if kind == "screen" else {"sql": "SELECT 1"}
    if "revenue" in q.lower() and "User's answer" not in q:
        if kind == "screen":
            return screen("ASK", clarification="Do you mean labour revenue or parts revenue?",
                          readings=[{"label": "labour fees", "sql": SQL_LABOUR}, {"label": "parts sales", "sql": SQL_PARTS}])
        return {"sql": SQL_LABOUR}
    if "revenue" in q.lower():
        return screen() if kind == "screen" else {"sql": SQL_PARTS if "parts" in q.split("User's answer:")[-1].lower().split("(the user")[0] else SQL_LABOUR}
    return screen() if kind == "screen" else {"sql": SQL_BIKES}


@pytest.fixture
def slow_sql_allowed(monkeypatch):
    """Timeout and concurrency tests simulate a slow query with pg_sleep, which the M22 function allowlist refuses in the application."""
    from nl2sql.qa import sqlguard
    monkeypatch.setattr(sqlguard, "SAFE", sqlguard.SAFE | {"pg_sleep"})
