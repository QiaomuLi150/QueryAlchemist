import json
from nl2sql.m20.registry import ARMS


def _tables():
    return [{"table_id": f"s.t{i}", "columns": [{"name": "id", "data_type": "int"}, {"name": f"c{i}", "data_type": "text"}], "primary_key": ["id"], "foreign_keys": []} for i in range(3)]


def test_b4_small_schema_equals_full_schema_prompt():
    seen = {}

    def chat(msgs, schema=None, **kw):
        seen["u"] = msgs[1]["content"]; return json.dumps({"sql": "SELECT id FROM s.t0"})
    r = ARMS["B4"]("count t0", _tables(), {}, chat, lambda sql: (["id"], [[1]]))
    assert r.status == "answer" and "TABLE s.t0" in seen["u"] and r.calls == 1


def test_registry_contains_all_arms():
    assert {"D0", "D5", "D7", "A2", "A4", "M20", "B4", "B4N"} <= set(ARMS)


def test_m20_small_schema_prompt_identical_to_d5():
    from nl2sql.diag import arms as A
    seen = []

    def chat(msgs, schema=None, **kw):
        seen.append(msgs[1]["content"] if len(msgs) > 1 else "")
        return json.dumps({"analysis": "", "disposition": "ANSWER", "reason": "", "sql": "SELECT id FROM s.t0", "requirements": [], "ambiguities": [], "ambiguous": False, "clarification": None})
    run = lambda sql: (["id"], [[1]])
    ARMS["D5"]("count t0", _tables(), {}, chat, run)
    ARMS["M20"]("count t0", _tables(), {}, chat, run)
    assert seen[0] == seen[1] and A.render_schema.__module__ == "nl2sql.diag.arms"


def test_a2d5_registered():
    assert "A2D5" in ARMS


def test_engine_registry_switch(monkeypatch):
    from nl2sql.qa import engine
    monkeypatch.setenv("QA_ARM_REGISTRY", "m20")
    assert "M20" in engine._default_registry()
    monkeypatch.delenv("QA_ARM_REGISTRY")
    assert "M20" not in engine._default_registry() and "D6B" in engine._default_registry()


def test_repair_arms_registered_and_no_repair_without_confirmation():
    assert {"A9C0", "A9C5"} <= set(ARMS)
    calls = []

    def chat(msgs, schema=None, **kw):
        calls.append(1); return json.dumps({"sql": "SELECT id FROM s.t0"})
    r = ARMS["A9C0"]("count t0", _tables(), {}, chat, lambda sql: (["id"], [[1]]))
    assert r.status == "answer" and len(calls) == 1


def test_repair_arm_verifier_versions():
    assert {"A9C0X", "A9C5X"} <= set(ARMS)
    import inspect
    from nl2sql.m20 import registry
    src = inspect.getsource(registry._repair_arm)
    assert "v2=v2" in src
