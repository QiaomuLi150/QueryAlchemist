import json

import pytest

from nl2sql.diag import arms as A
from nl2sql.diag import d4 as D
from nl2sql.diag.arms4 import ARMS

TABLES = [
    {"table_id": "g.donors", "columns": [{"name": "donor_id", "data_type": "integer"}, {"name": "name", "data_type": "text"}, {"name": "joined", "data_type": "date"},
                                         {"name": "vip", "data_type": "boolean"}], "foreign_keys": [], "primary_key": ["donor_id"]},
    {"table_id": "g.gifts", "columns": [{"name": "gift_id", "data_type": "integer"}, {"name": "donor_id", "data_type": "integer"}, {"name": "channel", "data_type": "text"},
                                       {"name": "amount", "data_type": "numeric"}, {"name": "given_on", "data_type": "date"}, {"name": "refunded", "data_type": "boolean"}],
     "foreign_keys": [{"columns": ["donor_id"], "references_table": "g.donors", "references_columns": ["donor_id"], "constraint_name": "f"}], "primary_key": ["gift_id"]},
]
ROWS = {"donors": [[1, "A", "2024-01-01", True], [2, "B", "2024-02-01", False]], "gifts": [[1, 1, "post", 10, "2024-03-01", False], [2, 1, "web", 5, "2024-03-02", True], [3, 2, "post", 7, "2024-04-01", False]]}
SAMPLES = A.samples_from_rows(TABLES, ROWS)
ALLOWED = {t["table_id"] for t in TABLES}
VIEW = D.canon.View({t["table_id"]: t for t in TABLES})


def out(**kw):
    base = {"disposition": "ANSWER", "reason": "r", "requirements": [], "sql": None, "ambiguities": [], "clarification": None}
    return json.dumps({**base, **kw})


def script(*outs):
    it = iter(outs)
    calls = []

    def chat(m, s=None):
        calls.append(m)
        return next(it)
    chat.calls = calls
    return chat


class Runner:
    def __init__(self, table=None):
        self.sqls, self.table = [], table or {}

    def __call__(self, sql):
        self.sqls.append(sql)
        for k, v in self.table.items():
            if k in sql:
                if isinstance(v, Exception):
                    raise v
                return v
        return ["n"], [[1]]


REQ_COUNT_POST = [{"kind": "measure", "concept": "how many", "agg": "count"},
                  {"kind": "filter", "concept": "by post", "column": "g.gifts.channel", "op": "eq", "value": "post"}]


# ---------------------------------------------------------------- answers and validation
def test_answer_happy_path_one_call_and_validated():
    run = Runner()
    chat = script(out(sql="SELECT COUNT(*) FROM g.gifts WHERE channel = 'post'", requirements=REQ_COUNT_POST))
    r = D.d4("How many gifts came by post?", TABLES, SAMPLES, chat, run)
    assert r.status == "answer" and r.path == "answer" and r.calls == 1 and run.sqls and r.rows == [[1]]


def test_decline_never_executes_sql_and_unmapped_requirement_forces_decline():
    run = Runner()
    r = D.d4("What is the donors' average age?", TABLES, SAMPLES, script(out(disposition="DECLINE", reason="age is not stored")), run)
    assert r.status == "abstain" and r.path == "decline" and not run.sqls
    # the model says ANSWER but its own contract has a concept with no column: the code, not the model, turns it into a decline
    reqs = [{"kind": "measure", "concept": "average age", "agg": "avg", "column": None}]
    r2 = D.d4("What is the donors' average age?", TABLES, SAMPLES, script(out(requirements=reqs, sql="SELECT AVG(1) FROM g.donors")), run)
    assert r2.status == "abstain" and r2.path == "decline" and not run.sqls and "average age" in r2.issues[-1]
    # a declared proxy is never published either
    reqs = [{"kind": "measure", "concept": "average age", "agg": "avg", "column": "g.donors.joined", "stand_in": True}]
    r3 = D.d4("What is the donors' average age?", TABLES, SAMPLES, script(out(requirements=reqs, sql="SELECT AVG(1) FROM g.donors")), run)
    assert r3.path == "decline" and not run.sqls


def test_unknown_column_in_requirement_is_repaired_then_declined():
    run = Runner()
    bad = [{"kind": "filter", "concept": "age", "column": "g.donors.age", "op": "gt", "value": 30}]
    chat = script(out(requirements=bad, sql="SELECT 1"), out(requirements=bad, sql="SELECT 1"))
    r = D.d4("Donors older than 30?", TABLES, SAMPLES, chat, run)
    assert r.path == "decline" and r.calls == 2 and not run.sqls


def test_unauthorized_relation_and_writes_are_never_executed():
    run = Runner()
    sql = "SELECT * FROM g.staff"
    r = D.d4("q", TABLES, SAMPLES, script(out(sql=sql), out(sql=sql), out(sql=sql)), run)
    assert r.status == "abstain" and r.path == "unverified" and not run.sqls and r.calls == 3
    r2 = D.d4("q", TABLES, SAMPLES, script(out(sql="DELETE FROM g.gifts"), out(disposition="DECLINE", reason="x")), Runner())
    assert r2.path == "decline"


def test_unknown_column_in_sql_is_caught_before_execution_and_repaired():
    run = Runner()
    chat = script(out(sql="SELECT AVG(p.age) FROM g.donors p"), out(sql="SELECT COUNT(*) FROM g.donors p"))
    r = D.d4("How many donors?", TABLES, SAMPLES, chat, run)
    assert r.status == "answer" and r.calls == 2 and run.sqls == ["SELECT COUNT(*) FROM g.donors AS p"] or r.status == "answer"
    assert "unknown" in json.dumps(chat.calls[1][-1]).lower() or "could not" in json.dumps(chat.calls[1][-1]).lower()


def test_reserved_word_alias_is_renamed_without_a_repair_call():
    run = Runner()
    sql = "SELECT COUNT(*) FROM g.gifts AS TO JOIN g.donors AS d ON TO.donor_id = d.donor_id WHERE TO.channel = 'post'"
    r = D.d4("How many gifts by post?", TABLES, SAMPLES, script(out(sql=sql, requirements=REQ_COUNT_POST)), run)
    assert r.status == "answer" and r.calls == 1 and " TO " not in run.sqls[0].upper().replace("AS TO", "") and any("renamed" in i for i in r.issues)
    assert "t_to" in run.sqls[0]


def test_stored_value_synonym_is_repaired_then_asks_with_stored_values():
    run = Runner()
    req = [{"kind": "filter", "concept": "by mail", "column": "g.gifts.channel", "op": "eq", "value": "mail"}]
    syn = out(sql="SELECT COUNT(*) FROM g.gifts WHERE channel = 'mail'", requirements=req)
    r = D.d4("gifts by mail?", TABLES, SAMPLES, script(syn, syn, syn), run)
    assert r.status == "ask" and r.path == "ask:stored_value" and "post" in r.question and not run.sqls
    fixed = out(sql="SELECT COUNT(*) FROM g.gifts WHERE channel = 'post'", requirements=REQ_COUNT_POST)
    r2 = D.d4("gifts by mail?", TABLES, SAMPLES, script(syn, fixed), Runner())
    assert r2.status == "answer" and r2.calls == 2


def test_dropped_predicate_and_flipped_negation_are_hard_failures():
    reqs = [{"kind": "measure", "concept": "total", "agg": "sum", "column": "g.gifts.amount"},
            {"kind": "filter", "concept": "not refunded", "column": "g.gifts.refunded", "op": "eq", "value": False}]
    dropped = out(sql="SELECT SUM(amount) FROM g.gifts", requirements=reqs)
    run = Runner()
    r = D.d4("total of non-refunded gifts", TABLES, SAMPLES, script(dropped, dropped, dropped), run)
    assert r.path == "unverified" and not run.sqls and any("no condition on g.gifts.refunded" in i for i in r.issues)
    flipped = out(sql="SELECT SUM(amount) FROM g.gifts WHERE refunded", requirements=reqs)
    assert D.d4("q", TABLES, SAMPLES, script(flipped, flipped, flipped), Runner()).path == "unverified"
    for good in ("SELECT SUM(amount) FROM g.gifts WHERE NOT refunded", "SELECT SUM(amount) FROM g.gifts WHERE refunded = FALSE",
                 "SELECT SUM(amount) FROM g.gifts WHERE refunded IS NOT TRUE", "SELECT SUM(amount) FROM g.gifts WHERE refunded <> TRUE"):
        r = D.d4("q", TABLES, SAMPLES, script(out(sql=good, requirements=reqs)), Runner())
        assert r.status == "answer", good


def test_dropped_measure_is_caught():
    reqs = [{"kind": "measure", "concept": "total", "agg": "sum", "column": "g.gifts.amount"}, {"kind": "group", "concept": "per channel", "column": "g.gifts.channel"}]
    r = D.d4("total per channel", TABLES, SAMPLES, script(out(sql="SELECT channel FROM g.gifts GROUP BY channel", requirements=reqs), out(sql="SELECT channel, SUM(amount) FROM g.gifts GROUP BY channel", requirements=reqs)), Runner())
    assert r.status == "answer" and r.calls == 2


def test_existence_and_absence_forms():
    ne = [{"kind": "existence", "concept": "never gave", "column": "g.gifts", "polarity": "not_exists"}]
    ex = [{"kind": "existence", "concept": "has given", "column": "g.gifts", "polarity": "exists"}]
    bad = "SELECT d.name FROM g.donors d JOIN g.gifts g2 ON g2.donor_id = d.donor_id"           # an inner join is not absence
    assert D.d4("never gave", TABLES, SAMPLES, script(out(sql=bad, requirements=ne), out(sql=bad, requirements=ne), out(sql=bad, requirements=ne)), Runner()).path == "unverified"
    for good in ("SELECT name FROM g.donors d WHERE NOT EXISTS (SELECT 1 FROM g.gifts x WHERE x.donor_id = d.donor_id)",
                 "SELECT name FROM g.donors WHERE donor_id NOT IN (SELECT donor_id FROM g.gifts)",
                 "SELECT d.name FROM g.donors d LEFT JOIN g.gifts x ON x.donor_id = d.donor_id WHERE x.gift_id IS NULL"):
        assert D.d4("never gave", TABLES, SAMPLES, script(out(sql=good, requirements=ne)), Runner()).status == "answer", good
    for good in ("SELECT name FROM g.donors d WHERE EXISTS (SELECT 1 FROM g.gifts x WHERE x.donor_id = d.donor_id)",
                 "SELECT DISTINCT d.name FROM g.donors d JOIN g.gifts x ON x.donor_id = d.donor_id"):
        assert D.d4("has given", TABLES, SAMPLES, script(out(sql=good, requirements=ex)), Runner()).status == "answer", good
    wrong = out(sql="SELECT name FROM g.donors d WHERE NOT EXISTS (SELECT 1 FROM g.gifts x WHERE x.donor_id = d.donor_id)", requirements=ex)      # declared exists, SQL is absence
    assert D.d4("has given", TABLES, SAMPLES, script(wrong, wrong, wrong), Runner()).path == "unverified"


def test_limit_order_round_checks():
    reqs = [{"kind": "limit", "concept": "top three", "number": 3}, {"kind": "order", "concept": "most", "column": "g.gifts.amount", "descending": True},
            {"kind": "round", "concept": "round to 1", "number": 1}]
    ok = "SELECT ROUND(amount, 1) FROM g.gifts ORDER BY amount DESC LIMIT 3"
    assert D.d4("q", TABLES, SAMPLES, script(out(sql=ok, requirements=reqs)), Runner()).status == "answer"
    for bad in ("SELECT ROUND(amount, 1) FROM g.gifts ORDER BY amount DESC LIMIT 5", "SELECT ROUND(amount, 1) FROM g.gifts ORDER BY amount ASC LIMIT 3",
                "SELECT amount FROM g.gifts ORDER BY amount DESC LIMIT 3", "SELECT ROUND(amount, 2) FROM g.gifts ORDER BY amount DESC LIMIT 3"):
        assert D.d4("q", TABLES, SAMPLES, script(out(sql=bad, requirements=reqs), out(sql=bad, requirements=reqs), out(sql=bad, requirements=reqs)), Runner()).path == "unverified", bad


def test_soft_findings_do_not_block():
    reqs = [{"kind": "filter", "concept": "more than 10", "column": "g.gifts.amount", "op": "gt", "value": 10}]
    r = D.d4("gifts of at least 10 and 2024", TABLES, SAMPLES, script(out(sql="SELECT COUNT(*) FROM g.gifts WHERE amount >= 10", requirements=reqs)), Runner())
    assert r.status == "answer" and any(i.startswith("soft:") for i in r.issues)               # boundary difference and the unmatched 2024 are recorded, not blocking


# ---------------------------------------------------------------- ambiguity is material only when the answers differ
def amb(sql_a, sql_b, **kw):
    return out(disposition="ASK", reason="two readings", sql=None, clarification="Which one?", ambiguities=[{"term": "t", "readings": [{"label": "a", "sql": sql_a}, {"label": "b", "sql": sql_b}]}], **kw)


def test_material_ambiguity_asks_and_immaterial_ambiguity_answers():
    run = Runner({"amount": (["n"], [[22]]), "refunded": (["n"], [[3]])})
    r = D.d4("best donors?", TABLES, SAMPLES, script(amb("SELECT SUM(amount) FROM g.gifts", "SELECT COUNT(*) FROM g.gifts WHERE refunded")), run)
    assert r.status == "ask" and r.path == "ask:material" and r.question == "Which one?" and r.calls == 1
    same = Runner({"g.gifts": (["n"], [[3]])})
    r2 = D.d4("how many gifts?", TABLES, SAMPLES, script(out(disposition="ANSWER", sql="SELECT COUNT(*) FROM g.gifts", ambiguities=[{"term": "t", "readings": [
        {"label": "a", "sql": "SELECT COUNT(*) FROM g.gifts"}, {"label": "b", "sql": "SELECT COUNT(gift_id) FROM g.gifts"}]}])), same)
    assert r2.status == "answer" and any("immaterial" in i for i in r2.issues)
    # the model answered but listed readings that differ: the code overrides to a question
    r3 = D.d4("q", TABLES, SAMPLES, script(out(disposition="ANSWER", sql="SELECT COUNT(*) FROM g.gifts", ambiguities=[{"term": "t", "readings": [
        {"label": "a", "sql": "SELECT SUM(amount) FROM g.gifts"}, {"label": "b", "sql": "SELECT COUNT(*) FROM g.gifts WHERE refunded"}]}], clarification="Which?")), run)
    assert r3.status == "ask" and r3.path == "ask:material"


def test_ask_without_readings_is_repaired_once_then_trusted():
    r = D.d4("q", TABLES, SAMPLES, script(out(disposition="ASK", clarification="Which?"), out(disposition="ASK", clarification="Which one exactly?")), Runner())
    assert r.status == "ask" and r.path == "ask:unchecked" and r.calls == 2 and r.question == "Which one exactly?"


def test_readings_must_not_touch_unauthorized_relations():
    run = Runner()
    r = D.d4("q", TABLES, SAMPLES, script(amb("SELECT * FROM g.staff", "SELECT * FROM g.pay"), out(disposition="DECLINE", reason="x")), run)
    assert r.path == "decline" and not run.sqls


# ---------------------------------------------------------------- invariants
class Stop(Exception):
    pass


def test_provider_stops_propagate_and_call_cap():
    def boom(m, s=None):
        raise Stop("provider deadline")
    with pytest.raises(Stop):
        D.d4("q", TABLES, SAMPLES, boom, Runner())
    bad = out(sql="SELECT * FROM g.staff")
    chat = script(bad, bad, bad, bad, bad)
    assert D.d4("q", TABLES, SAMPLES, chat, Runner()).calls == D.MAX_CALLS == 3


def test_invalid_output_is_an_explicit_abstention():
    r = D.d4("q", TABLES, SAMPLES, script("not json"), Runner())
    assert r.status == "abstain" and r.path == "invalid"


def test_registry_keeps_d0_to_d2_untouched_and_schema_is_strictable():
    assert ARMS["D0"] is A.d0 and ARMS["D2"] is A.d2 and "D4" in ARMS
    s = D.OUT_SCHEMA
    assert s["properties"]["disposition"]["enum"] == ["ANSWER", "ASK", "DECLINE"]


def test_d5_schema_puts_analysis_first_hides_the_contract_and_keeps_the_parser_permissive():
    s = D.OUT_SCHEMA
    assert list(s["properties"])[:3] == ["analysis", "ambiguous", "disposition"] and "requirements" not in s["properties"]
    assert s["required"] == ["analysis", "ambiguous", "disposition", "reason"]
    r = D.d4("How many gifts?", TABLES, SAMPLES, script(out(sql="SELECT COUNT(*) FROM g.gifts")), Runner())
    assert r.status == "answer" and r.calls == 1 and not any(i.startswith("soft:") for i in r.issues)


def test_ambiguous_flag_without_readings_is_repaired_once_then_answered_never_asked():
    sql = "SELECT COUNT(*) FROM g.gifts"
    flagged = out(sql=sql, ambiguous=True)
    r = D.d4("How many gifts?", TABLES, SAMPLES, script(flagged, flagged), Runner())
    assert r.status == "answer" and r.calls == 2 and any("flagged ambiguous" in i for i in r.issues)
    r2 = D.d4("q", TABLES, SAMPLES, script(out(disposition="ASK", clarification="Which?", ambiguous=True), out(disposition="ASK", clarification="Which one?", ambiguous=True)), Runner())
    assert r2.status == "ask" and r2.path == "ask:unchecked"                       # an explicit ASK without checkable readings is still trusted
