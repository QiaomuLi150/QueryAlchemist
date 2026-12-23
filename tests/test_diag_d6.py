import json
import pytest
from nl2sql.diag import arms as A
from nl2sql.diag import d6 as X
from nl2sql.diag.arms6 import ARMS
from tests.test_diag_d4 import TABLES, SAMPLES, Runner, script


def scr(**kw):
    return json.dumps({"analysis": "a", "disposition": "ANSWER", "reason": "r", "clarification": None, "readings": [], **kw})


def gen(sql):
    return json.dumps({"sql": sql})


def test_registry_has_d6_family_and_baselines_unchanged():
    assert {"D0", "D4", "D5", "D6", "D6A", "D6S"} <= set(ARMS)
    assert ARMS["D0"] is A.ARMS["D0"]


def test_answer_path_is_screen_then_the_d0_generation_prompt():
    chat = script(scr(), gen("SELECT COUNT(*) FROM g.gifts WHERE channel = 'post'"))
    r = ARMS["D6"]("How many gifts came by post?", TABLES, SAMPLES, chat, Runner())
    assert r.status == "answer" and r.calls == 2
    assert chat.calls[1][0]["content"] == A._SYS_SQL                       # generation = D0 mechanism, byte for byte
    assert chat.calls[0][0]["content"] == X.SYSTEM_SCREEN


def test_no_screen_variant_equals_d0_call_count():
    chat = script(gen("SELECT COUNT(*) FROM g.gifts"))
    r = ARMS["D6A"]("How many gifts?", TABLES, SAMPLES, chat, Runner())
    assert r.status == "answer" and r.calls == 1


def test_decline_never_reaches_generation_or_execution():
    run = Runner(); chat = script(scr(disposition="DECLINE", reason="no age column"))
    r = ARMS["D6"]("average donor age?", TABLES, SAMPLES, chat, run)
    assert r.status == "abstain" and r.path == "decline" and run.sqls == [] and r.calls == 1


def test_invalid_screen_fails_open_to_generation():
    chat = script("not json", gen("SELECT COUNT(*) FROM g.gifts"))
    r = ARMS["D6"]("How many gifts?", TABLES, SAMPLES, chat, Runner())
    assert r.status == "answer" and any("screen output invalid" in i for i in r.issues)


def test_ask_only_when_readings_differ_on_the_data():
    readings = [{"label": "gross", "sql": "SELECT SUM(amount) FROM g.gifts"}, {"label": "net", "sql": "SELECT SUM(amount) FROM g.gifts WHERE refunded = false"}]
    run = Runner({"WHERE refunded": (["n"], [[12]]), "SELECT SUM(amount) FROM g.gifts": (["n"], [[22]])})
    r = ARMS["D6"]("total giving?", TABLES, SAMPLES, script(scr(disposition="ASK", clarification="gross or net?", readings=readings)), run)
    assert r.status == "ask" and r.question == "gross or net?"
    same = Runner()                                                         # identical results: immaterial -> answered by generation
    r2 = ARMS["D6"]("total giving?", TABLES, SAMPLES, script(scr(disposition="ASK", clarification="x", readings=readings), gen("SELECT SUM(amount) FROM g.gifts")), same)
    assert r2.status == "answer" and any("immaterial" in i for i in r2.issues)


def test_unauthorized_relation_is_never_executed_even_in_a_reading():
    run = Runner()
    readings = [{"label": "a", "sql": "SELECT * FROM g.secret"}, {"label": "b", "sql": "SELECT 1 FROM g.gifts"}]
    ARMS["D6"]("q", TABLES, SAMPLES, script(scr(disposition="ASK", clarification="x", readings=readings), gen("SELECT COUNT(*) FROM g.gifts")), run)
    assert not any("secret" in s for s in run.sqls)


def test_ranking_measure_is_appended_deterministically():
    sql, done = X._complete_ranking("SELECT d.name FROM g.donors d JOIN g.gifts g ON g.donor_id = d.donor_id GROUP BY d.name ORDER BY SUM(g.amount) DESC LIMIT 3")
    assert done and "ranking_value" in sql
    sql2, done2 = X._complete_ranking("SELECT d.name, SUM(g.amount) AS total FROM g.donors d JOIN g.gifts g ON g.donor_id = d.donor_id GROUP BY d.name ORDER BY total DESC LIMIT 3")
    assert not done2 and sql2 == sql2


def test_empty_result_escalates_once_with_an_analysis_schema_then_publishes_correction():
    run = Runner({"channel = 'mail'": (["n"], []), "channel = 'post'": (["n"], [[2]])})
    chat = script(gen("SELECT COUNT(*) FROM g.gifts WHERE channel = 'mail'"), json.dumps({"analysis": "stored value is post", "sql": "SELECT COUNT(*) FROM g.gifts WHERE channel = 'post'"}))
    r = ARMS["D6A"]("gifts by mail?", TABLES, SAMPLES, chat, run)
    assert r.status == "answer" and r.rows == [[2]] and r.calls == 2


def test_provider_stops_propagate():
    class Stop(Exception): ...
    def chat(m, s=None): raise Stop()
    with pytest.raises(Stop):
        ARMS["D6"]("q", TABLES, SAMPLES, chat, Runner())


def test_unexecutable_reading_is_repaired_once_then_compared():
    bad = [{"label": "a", "sql": "SELECT nope FROM g.gifts"}, {"label": "b", "sql": "SELECT SUM(amount) FROM g.gifts"}]
    good = [{"label": "a", "sql": "SELECT COUNT(*) FROM g.gifts"}, {"label": "b", "sql": "SELECT SUM(amount) FROM g.gifts"}]
    run = Runner({"COUNT(*)": (["n"], [[3]]), "SUM(amount)": (["n"], [[22]])})
    chat = script(scr(disposition="ASK", clarification="count or total?", readings=bad), scr(disposition="ASK", clarification="count or total?", readings=good))
    r = ARMS["D6"]("how big is giving?", TABLES, SAMPLES, chat, run)
    assert r.status == "ask" and r.path == "ask:material" and r.calls == 2


def test_explicit_ask_stays_ask_when_unverifiable():
    r = ARMS["D6"]("q", TABLES, SAMPLES, script(scr(disposition="ASK", clarification="which one?")), Runner())
    assert r.status == "ask" and r.path == "ask:unverified"


def test_d6b_asks_when_enumerated_readings_differ_even_if_model_said_answer():
    rds = [{"label": "gross", "sql": "SELECT SUM(amount) FROM g.gifts"}, {"label": "net", "sql": "SELECT SUM(amount) FROM g.gifts WHERE refunded = false"}]
    run = Runner({"WHERE refunded": (["n"], [[12]]), "SELECT SUM(amount) FROM g.gifts": (["n"], [[22]])})
    r = ARMS["D6B"]("total giving?", TABLES, SAMPLES, script(scr(disposition="ANSWER", readings=rds)), run)
    assert r.status == "ask" and r.path == "ask:material"


def test_d6b_single_reading_goes_to_generation():
    chat = script(scr(readings=[{"label": "only", "sql": "SELECT COUNT(*) FROM g.gifts"}]), gen("SELECT COUNT(*) FROM g.gifts"))
    r = ARMS["D6B"]("How many gifts?", TABLES, SAMPLES, chat, Runner())
    assert r.status == "answer" and r.calls == 2
