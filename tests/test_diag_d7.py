import json
from nl2sql.diag import d7 as D

T = [{"table_id": "public.a", "columns": [{"name": "id", "data_type": "int"}, {"name": "x", "data_type": "int"}], "primary_key": ["id"]},
     {"table_id": "public.b", "columns": [{"name": "id", "data_type": "int"}], "primary_key": ["id"]}]


def scripted(steps):
    it = iter(steps)
    return lambda msgs, schema=None: json.dumps(next(it))


def run(sql):
    return ["x"], [[1]]


def test_describe_then_answer():
    r = D.d7("q", T, {}, scripted([{"thought": "", "action": "describe", "argument": "public.a"}, {"thought": "", "action": "answer", "argument": "SELECT x FROM public.a"}]), run)
    assert r.status == "answer" and r.calls == 2 and r.rows == [[1]]


def test_unauthorized_rejected_and_budget():
    steps = [{"thought": "", "action": "query", "argument": "SELECT * FROM public.secret"}] * 4
    r = D.d7("q", T, {}, scripted(steps), run)
    assert r.status == "abstain" and r.calls == 4 and r.sql is None


def test_decline_and_ask():
    assert D.d7("q", T, {}, scripted([{"thought": "", "action": "decline", "argument": "no data"}]), run).path == "decline"
    r = D.d7("q", T, {}, scripted([{"thought": "", "action": "ask", "argument": "which?"}]), run)
    assert r.status == "ask" and r.question == "which?"


def test_d1f_flat_top6_no_expansion():
    seen = {}
    def chat(msgs, schema=None):
        seen["ctx"] = msgs[1]["content"]; return json.dumps({"sql": "SELECT x FROM public.a"})
    r = D.d1f("x of a", T, {}, chat, run)
    assert r.status == "answer" and "public.a" in seen["ctx"]
