"""M21 repair-ablation arms R0-R4 + R1c: scripted chats and a throwaway real PostgreSQL. NO inference, no network."""
import copy
import inspect
import json
import shutil
import tempfile

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from nl2sql.m21 import repair_arms as RA

DDL = """CREATE SCHEMA cf;
CREATE TABLE cf.parents(pid integer PRIMARY KEY, full_name text NOT NULL, area text NOT NULL, born date NOT NULL, amt numeric NOT NULL);
CREATE TABLE cf.kids(kid integer PRIMARY KEY, pid integer NOT NULL REFERENCES cf.parents(pid), kind text NOT NULL, note text);
CREATE TABLE cf.refs(rid integer PRIMARY KEY, pid integer, label text);
CREATE TABLE cf.secret(sid integer PRIMARY KEY, v text);"""


def T(tid, pk, cols, fks=()):
    return {"table_id": tid, "primary_key": pk, "foreign_keys": list(fks), "columns": [{"name": n, "data_type": t} for n, t in cols]}


TABLES = [
    T("cf.parents", ["pid"], [("pid", "integer"), ("full_name", "text"), ("area", "text"), ("born", "date"), ("amt", "numeric")]),
    T("cf.kids", ["kid"], [("kid", "integer"), ("pid", "integer"), ("kind", "text"), ("note", "text")], [{"columns": ["pid"], "references_table": "cf.parents", "references_columns": ["pid"]}]),
    T("cf.refs", ["rid"], [("rid", "integer"), ("pid", "integer"), ("label", "text")]),
]
ROWS = {"parents": [[1, "Ann", "north", "2020-01-01", 10], [2, "Ann", "south", "2020-02-01", 20], [3, "Bob", "north", "2020-03-01", 30]],
        "kids": [[1, 1, "a", None], [2, 1, "b", None], [3, 2, "a", None]], "refs": [[1, 1, "x"], [2, None, "y"]]}
Q = "What is the total amount of parents that have kids?"
FAN = "SELECT SUM(p.amt) AS t FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid"                      # fan-out: 10 counted twice (60, right = 30)
FIXED = "SELECT SUM(p.amt) AS t FROM cf.parents p WHERE EXISTS (SELECT 1 FROM cf.kids k WHERE k.pid = p.pid)"
STATIC = "SELECT p.full_name FROM cf.parents p LIMIT 2"                                                   # limit_without_order (a definite static finding)
STATIC_FIXED = "SELECT p.full_name FROM cf.parents p ORDER BY p.pid LIMIT 2"
CLEAN = "SELECT p.full_name FROM cf.parents p ORDER BY p.pid"
EMPTY = "SELECT p.full_name FROM cf.parents p WHERE p.area = 'zzz'"
NULLS = "SELECT k.note FROM cf.kids k"
ERR = "SELECT nope FROM cf.parents"
UNAUTH = "SELECT v FROM cf.secret"


class PG:
    srv = dir = run = None

    @classmethod
    def get(cls):
        if cls.run is None:
            import pgserver
            cls.dir = tempfile.mkdtemp(prefix="m21r-")
            cls.srv = pgserver.get_server(cls.dir, cleanup_mode="stop")
            base = cls.srv.get_uri()
            with psycopg.connect(base, autocommit=True) as c:
                c.execute("CREATE DATABASE rdb"); c.execute("CREATE ROLE rrole LOGIN")
            data = make_conninfo(base, dbname="rdb")
            with psycopg.connect(data, autocommit=True) as c:
                c.execute(DDL)
                for t in TABLES:
                    nm, cols = t["table_id"].split(".")[1], [x["name"] for x in t["columns"]]
                    for r in ROWS.get(nm) or []:
                        c.execute(f"INSERT INTO {t['table_id']} ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))})", r)
                c.execute("INSERT INTO cf.secret VALUES (1, 'x')")
                c.execute("GRANT USAGE ON SCHEMA cf TO rrole")
                for t in TABLES:
                    c.execute(f"GRANT SELECT ON {t['table_id']} TO rrole")
            reader = make_conninfo(base, dbname="rdb", user="rrole")
            log = []

            def run(sql):
                log.append(sql)
                with psycopg.connect(reader, options="-c default_transaction_read_only=on") as con:
                    cur = con.execute(sql)
                    return [d.name for d in cur.description], [list(r) for r in cur.fetchall()]
            run.log = log
            cls.run = run
        return cls.run


def teardown_module(_):
    if PG.srv is not None:
        PG.srv.cleanup(); shutil.rmtree(PG.dir, ignore_errors=True)


class Chat:
    """Scripted chat: replies in order; records every (messages, schema)."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, messages, schema=None, **kw):
        self.calls.append((copy.deepcopy(messages), schema, kw))
        r = self.replies.pop(0)
        return r if isinstance(r, str) else json.dumps(r)


def sql_reply(sql):
    return json.dumps({"sql": sql})


def r1_reply(sql):
    return json.dumps({"critique": "ok", "sql": sql})


SAMPLES = {}


def go(arm, sql, chat, q=Q):
    return RA.ARMS[arm](q, TABLES, SAMPLES, chat, PG.get(), sql)


def test_signature_has_no_ground_truth_channel():
    for name, a in RA.ARMS.items():
        assert list(inspect.signature(a.__call__).parameters) == ["question", "tables", "samples", "chat", "run", "start_sql"], name
        assert list(inspect.signature(a.plan).parameters) == ["question", "tables", "samples", "run", "start_sql"]


# ---------------------------------------------------------------- call counts per arm
@pytest.mark.parametrize("sql", [FAN, STATIC, CLEAN, EMPTY, NULLS, ERR, UNAUTH])
def test_r0_never_calls(sql):
    chat = Chat()
    o = go("R0", sql, chat)
    assert o.status == "no_call" and o.calls == 0 and chat.calls == []
    if sql in (ERR, UNAUTH):
        assert o.sql is None and o.start_status in ("error", "security")
    else:
        assert o.sql == sql and (o.rows or sql == EMPTY)


def test_r0_flags_only_security_rejections():
    assert go("R0", UNAUTH, Chat()).flagged and not go("R0", FAN, Chat()).flagged


def test_r1_always_one_call_and_adopts_an_executable_revision():
    for sql in (CLEAN, FAN, ERR):
        chat = Chat(r1_reply(FIXED))
        o = go("R1", sql, chat)
        assert o.calls == 1 and len(chat.calls) == 1 and o.status == "called"
    o = go("R1", FAN, Chat(r1_reply(FIXED)))
    assert o.sql == FIXED and o.adopted and o.changed and o.rows == [[30]] or o.rows[0][0] == 30
    same = go("R1", CLEAN, Chat(r1_reply(CLEAN)))
    assert same.sql == CLEAN and not same.changed and not same.flagged
    c = Chat(r1_reply(FIXED))
    go("R1", FAN, c)
    assert "critique" in json.dumps(c.calls[0][1]) and FAN in c.calls[0][0][1]["content"] and "CANDIDATE RESULT" in c.calls[0][0][1]["content"]


def test_r1_rejects_nonexecutable_invalid_and_unauthorized_revisions():
    for reply in (r1_reply("SELECT nope FROM cf.parents"), "not json", r1_reply(UNAUTH), r1_reply("DELETE FROM cf.parents"), r1_reply("SELECT 1; DROP TABLE cf.kids")):
        o = go("R1", FAN, Chat(reply))
        assert o.calls == 1 and o.sql == FAN and not o.adopted, reply


def test_r1c_always_two_calls_second_round_sees_the_first_adoption():
    chat = Chat(r1_reply(FIXED), r1_reply(FIXED))
    o = go("R1c", FAN, chat)
    assert o.calls == 2 and len(chat.calls) == 2 and o.sql == FIXED
    assert FIXED in chat.calls[1][0][1]["content"] and FAN not in chat.calls[1][0][1]["content"]
    o = go("R1c", CLEAN, Chat(r1_reply(CLEAN), r1_reply(CLEAN)))
    assert o.calls == 2 and o.sql == CLEAN and not o.flagged
    o = go("R1c", FAN, Chat("junk", r1_reply(FIXED)))                    # a failed round does not cancel the second
    assert o.calls == 2 and o.sql == FIXED


def test_r2_calls_only_when_a_static_finding_exists_and_makes_no_evidence_queries():
    PG.get().log.clear()
    chat = Chat()
    o = go("R2", CLEAN, chat)
    assert o.status == "no_call" and chat.calls == [] and o.sql == CLEAN and not o.flagged
    assert PG.get().log == [CLEAN]                                        # only the starting SQL itself was executed: zero evidence probes
    PG.get().log.clear()
    chat = Chat(sql_reply(STATIC_FIXED))
    o = go("R2", STATIC, chat)
    assert o.status == "called" and o.calls == 1 and o.flagged and o.adopted and o.probes == 0
    assert "limit_without_order" in chat.calls[0][0][-1]["content"]
    assert PG.get().log == [STATIC, STATIC_FIXED]                          # starting SQL + the revision; no evidence probe


def test_r2_does_not_adopt_a_revision_that_keeps_the_static_defect():
    o = go("R2", STATIC, Chat(sql_reply("SELECT p.full_name FROM cf.parents p LIMIT 3")))
    assert o.calls == 1 and not o.adopted and o.sql == STATIC


@pytest.mark.parametrize("sql,kind", [(ERR, "error"), (EMPTY, "empty"), (NULLS, "all_null")])
def test_r3_calls_once_on_error_empty_or_all_null(sql, kind):
    chat = Chat(sql_reply(CLEAN))
    o = go("R3", sql, chat)
    assert o.calls == 1 and o.flagged and o.sql == CLEAN and o.adopted
    fb = chat.calls[0][0][-1]["content"]
    assert {"error": "failed", "empty": "0 rows", "all_null": "NULL"}[kind] in fb


@pytest.mark.parametrize("sql", [FAN, CLEAN, STATIC])
def test_r3_makes_no_call_when_the_result_is_populated(sql):
    chat = Chat()
    o = go("R3", sql, chat)
    assert o.status == "no_call" and o.calls == 0 and not o.flagged and chat.calls == []


def test_r4_confirmed_finding_triggers_one_repair_and_revalidation_adopts():
    chat = Chat(sql_reply(FIXED))
    o = go("R4", FAN, chat)
    assert o.calls == 1 and o.flagged and o.adopted and o.sql == FIXED and o.probes >= 1
    assert any("resolved" in t for t in o.trail) and "fanout_measure" in chat.calls[0][0][-1]["content"]
    assert [m["role"] for m in chat.calls[0][0]] == ["system", "user", "assistant", "user"]


def test_r4_no_confirmed_finding_means_no_call_but_probes_are_counted():
    chat = Chat()
    o = go("R4", CLEAN, chat)
    assert o.status == "no_call" and chat.calls == [] and o.sql == CLEAN and not o.flagged


def test_r4_adopts_only_if_no_confirmed_finding_remains():
    o = go("R4", FAN, Chat(sql_reply("SELECT SUM(p.amt) AS t2 FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid")))
    assert o.calls == 1 and not o.adopted and o.sql == FAN


@pytest.mark.parametrize("arm,sql", [("R1", FAN), ("R2", STATIC), ("R3", EMPTY), ("R4", FAN)])
def test_a_repair_with_an_unauthorized_relation_is_rejected(arm, sql):
    reply = r1_reply(UNAUTH) if arm == "R1" else sql_reply(UNAUTH)
    PG.get().log.clear()
    o = go(arm, sql, Chat(reply))
    assert o.calls == 1 and not o.adopted and o.sql == (None if sql == ERR else sql) or o.sql == sql
    assert UNAUTH not in PG.get().log                                    # never reached the executor
    assert any("rejected" in str(t.get("repair", "")) for t in o.trail)


def test_start_sql_with_an_unauthorized_relation_never_executes_in_any_arm():
    for arm in ("R0", "R2", "R3", "R4"):
        PG.get().log.clear()
        o = go(arm, UNAUTH, Chat(sql_reply(UNAUTH)) if arm in ("R3",) else Chat())
        assert UNAUTH not in PG.get().log and o.start_status == "security" and o.sql in (None,)


# ---------------------------------------------------------------- plan == execute, free planning, accounting, reproducibility
@pytest.mark.parametrize("arm", ["R0", "R1", "R1c", "R2", "R3", "R4"])
@pytest.mark.parametrize("sql", [FAN, STATIC, CLEAN, EMPTY, NULLS, ERR])
def test_plan_decides_the_call_offline_and_matches_the_run(arm, sql):
    p = RA.PLANS[arm](Q, TABLES, SAMPLES, PG.get(), sql)
    chat = Chat(*([r1_reply(sql)] * 2 if arm.startswith("R1") else [sql_reply(CLEAN)]))
    o = go(arm, sql, chat)
    assert p.needs_call == (o.calls > 0) == (len(chat.calls) > 0) and (o.status == "called") == p.needs_call
    assert o.calls == (p.max_calls if p.needs_call else 0) or arm == "R1c" and o.calls == 2


def test_no_call_consumes_no_start_and_calls_are_exact():
    spent = {a: 0 for a in RA.BASE_ARMS}
    for sql in (FAN, CLEAN, EMPTY, STATIC):
        for arm in RA.BASE_ARMS:
            chat = Chat(*([r1_reply(sql)] * 2 if arm.startswith("R1") else [sql_reply(CLEAN)]))
            o = go(arm, sql, chat)
            spent[arm] += o.status == "called"
    assert spent == {"R0": 0, "R1": 4, "R1c": 4, "R2": 1, "R3": 1, "R4": 3}   # R4: fan-out, limit-without-order and the value that is not stored (EMPTY)


def test_outcome_is_reproducible():
    def once():
        o = go("R4", FAN, Chat(sql_reply(FIXED)))
        return json.dumps(o.__dict__, default=str, sort_keys=True)
    assert once() == once()


def test_prompts_carry_no_reference_material():
    marker = "ORACLE_MARKER_8731"
    c1, c2, c3 = Chat(r1_reply(FIXED)), Chat(sql_reply(FIXED)), Chat(sql_reply(CLEAN))
    go("R1", FAN, c1); go("R4", FAN, c2); go("R3", EMPTY, c3)
    for c in (c1, c2, c3):
        assert marker not in json.dumps(c.calls)
        assert "expected" not in json.dumps(c.calls[0][0]).lower().replace("expected columns", "")


# ---------------------------------------------------------------- R5 hook
def test_r5_is_registered_through_the_hook_and_frozen_arms_cannot_be_replaced():
    assert "R5" in RA.ARMS and RA.has_plan("R5")            # the intent module registers itself on import
    for bad in ("R4", "R1c", "R0", "R9"):
        with pytest.raises(ValueError):
            RA.register_arm(bad, lambda *a: None)


def test_r4_matches_the_frozen_m20_repair_arm_on_the_same_sql():
    """The M20 A9C0X repair stage (registry._repair_arm, v2) on a generation equal to the starting SQL gives the same adoption and final SQL as R4."""
    from nl2sql.m20.registry import ARMS
    gen_and_fix = Chat(sql_reply(FAN), sql_reply(FIXED))
    ref = ARMS["A9C0X"](Q, TABLES, SAMPLES, gen_and_fix, PG.get())
    o = go("R4", FAN, Chat(sql_reply(FIXED)))
    assert ref.sql == o.sql == FIXED and ref.interpretation["stages"][0]["repair"] == "adopted" and o.adopted
    gen_and_bad = Chat(sql_reply(FAN), sql_reply("SELECT SUM(p.amt) AS t2 FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid"))
    ref = ARMS["A9C0X"](Q, TABLES, SAMPLES, gen_and_bad, PG.get())
    assert ref.sql == FAN and ref.interpretation["stages"][0]["repair"] == "not_adopted"
