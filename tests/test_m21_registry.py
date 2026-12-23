import json

from nl2sql.m21.registry import ARMS


def _tables():
    return [{"table_id": "s.t0", "columns": [{"name": "id", "data_type": "int"}], "primary_key": ["id"], "foreign_keys": []}]


def _d5(sql="SELECT id FROM s.t0", disposition="ANSWER"):
    return json.dumps({"analysis": "", "disposition": disposition, "reason": "", "sql": sql, "requirements": [], "ambiguities": [], "ambiguous": False, "clarification": None})


def test_registry_has_all_final_arms():
    assert {"D0", "D1", "D7", "D5", "A1B4", "A9C5X", "A9QA"} <= set(ARMS)


def test_decline_is_final_no_repair_call():
    calls = []

    def chat(m, s=None, **kw):
        calls.append(1)
        return _d5(sql="", disposition="DECLINE")
    for a in ("A1B4", "A9QA"):
        calls.clear()
        r = ARMS[a]("q", _tables(), {}, chat, lambda sql: (["id"], [[1]]))
        assert r.status == "abstain" and len(calls) == 1 and r.interpretation["stages"][0]["ran"] is False


def test_qa_arm_publishes_unflagged_sql_without_extra_call():
    calls = []

    def chat(m, s=None, **kw):
        calls.append(1)
        return _d5()
    r = ARMS["A9QA"]("list ids", _tables(), {}, chat, lambda sql: (["id"], [[1]]))
    assert r.status == "answer" and r.sql == "SELECT id FROM s.t0" and len(calls) == 1


def test_engine_selects_m21_registry(monkeypatch):
    from nl2sql.qa import engine
    monkeypatch.setenv("QA_ARM_REGISTRY", "m21")
    assert "A9QA" in engine._default_registry()
