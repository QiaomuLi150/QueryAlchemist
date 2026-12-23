"""Track C verifier: pure static tests + evidence queries against a real (embedded, throwaway) PostgreSQL. No model, no network."""
import json
import shutil
import tempfile

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from nl2sql.diag import arms as A
from nl2sql.m20 import verify as V

DDL = """CREATE SCHEMA cf;
CREATE TABLE cf.parents(pid integer PRIMARY KEY, full_name text NOT NULL, area text NOT NULL, born date NOT NULL, amt numeric NOT NULL);
CREATE TABLE cf.kids(kid integer PRIMARY KEY, pid integer NOT NULL REFERENCES cf.parents(pid), kind text NOT NULL, note text);
CREATE TABLE cf.events(eid integer PRIMARY KEY, happened timestamp NOT NULL, d date NOT NULL);
CREATE TABLE cf.refs(rid integer PRIMARY KEY, pid integer, label text);
CREATE TABLE cf.secret(sid integer PRIMARY KEY, v text);"""


def T(tid, pk, cols, fks=()):
    return {"table_id": tid, "primary_key": pk, "foreign_keys": list(fks), "columns": [{"name": n, "data_type": t} for n, t in cols]}


TABLES = [
    T("cf.parents", ["pid"], [("pid", "integer"), ("full_name", "text"), ("area", "text"), ("born", "date"), ("amt", "numeric")]),
    T("cf.kids", ["kid"], [("kid", "integer"), ("pid", "integer"), ("kind", "text"), ("note", "text")], [{"columns": ["pid"], "references_table": "cf.parents", "references_columns": ["pid"]}]),
    T("cf.events", ["eid"], [("eid", "integer"), ("happened", "timestamp"), ("d", "date")]),
    T("cf.refs", ["rid"], [("rid", "integer"), ("pid", "integer"), ("label", "text")]),
]
P = [[1, "Ann", "north", "2020-01-01", 10], [2, "Ann", "south", "2020-02-01", 20], [3, "Bob", "north", "2020-03-01", 30]]


class PG:
    """One embedded server for the module; one database + read-only role per fixture."""
    srv = None
    dir = None
    n = 0

    @classmethod
    def start(cls):
        if cls.srv is None:
            import pgserver
            cls.dir = tempfile.mkdtemp(prefix="m20v-")
            cls.srv = pgserver.get_server(cls.dir, cleanup_mode="stop")
        return cls.srv.get_uri()

    @classmethod
    def db(cls, rows: dict):
        base = cls.start()
        cls.n += 1
        name, role = f"t{cls.n}", f"r{cls.n}"
        with psycopg.connect(base, autocommit=True) as c:
            c.execute(f"CREATE DATABASE {name}"); c.execute(f"CREATE ROLE {role} LOGIN")
        data = make_conninfo(base, dbname=name)
        with psycopg.connect(data, autocommit=True) as c:
            c.execute(DDL)
            for t in TABLES:
                nm, cols = t["table_id"].split(".")[1], [x["name"] for x in t["columns"]]
                for r in rows.get(nm) or []:
                    c.execute(f"INSERT INTO {t['table_id']} ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))})", r)
            c.execute("INSERT INTO cf.secret VALUES (1, 'x')")
            c.execute(f"GRANT USAGE ON SCHEMA cf TO {role}")
            for t in TABLES:
                c.execute(f"GRANT SELECT ON {t['table_id']} TO {role}")
        reader = make_conninfo(base, dbname=name, user=role)
        calls = []

        def run(sql):
            calls.append(sql)
            with psycopg.connect(reader, options="-c default_transaction_read_only=on") as con:
                cur = con.execute(sql)
                return [d.name for d in cur.description], [list(r) for r in cur.fetchall()]
        run.calls = calls
        return run


def teardown_module(_):
    if PG.srv is not None:
        PG.srv.cleanup()
        shutil.rmtree(PG.dir, ignore_errors=True)


def ver(rows=None, samples=None):
    run = PG.db(rows) if rows is not None else None
    return V.Verifier(TABLES, samples=samples or {}, ddl=DDL, run_readonly=run), run


def codes(v, sql, **kw):
    fs, why = v.static_findings(sql, **kw)
    assert why is None, why
    return {f.code for f in fs}


S = V.Verifier(TABLES, ddl=DDL)

# ---------------------------------------------------------------- static positives
def test_flag_default_off(monkeypatch):
    monkeypatch.delenv("QA_M20_VERIFY", raising=False); monkeypatch.delenv("QA_FLAGS", raising=False)
    assert not V.enabled()
    assert V.enabled({"QA_M20_VERIFY": "1"}) and V.enabled({"QA_FLAGS": "x,m20v"})


@pytest.mark.parametrize("sql,code", [
    ("SELECT SUM(p.amt) FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid", "fanout_measure"),
    ("SELECT AVG(p.amt) FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid WHERE k.kind = 'a'", "fanout_measure"),
    ("SELECT COUNT(*) FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid", "fanout_count_star"),
    ("SELECT COUNT(DISTINCT p.full_name) FROM cf.parents p", "count_distinct_nonkey"),
    ("SELECT p.full_name FROM cf.parents p LEFT JOIN cf.kids k ON k.pid = p.pid WHERE k.kind = 'a'", "left_join_where_inner"),
    ("SELECT p.full_name FROM cf.parents p LEFT JOIN cf.kids k ON k.pid = p.pid WHERE k.kid IS NULL AND k.kind = 'a'", "antijoin_contradiction"),
    ("SELECT p.full_name FROM cf.parents p LEFT JOIN cf.kids k ON k.pid = p.pid WHERE k.note IS NULL", "antijoin_nonkey_null"),
    ("SELECT p.full_name FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid WHERE k.kind <> 'a'", "negation_over_one_to_many"),
    ("SELECT p.full_name FROM cf.parents p WHERE p.pid NOT IN (SELECT r.pid FROM cf.refs r)", "not_in_nullable"),
    ("SELECT COUNT(*) FROM cf.events e WHERE e.happened BETWEEN '2024-03-01' AND '2024-03-31'", "timestamp_end_truncated"),
    ("SELECT COUNT(*) FROM cf.events e WHERE e.happened = '2024-03-31'", "timestamp_equals_date"),
    ("SELECT COUNT(*) FROM cf.events e WHERE e.d > '2024-03-10'", "exclusive_boundary"),
    ("SELECT COUNT(*) FROM cf.events e WHERE e.d >= CURRENT_DATE - INTERVAL '1 month'", "rolling_vs_calendar"),
    ("SELECT p.full_name FROM cf.parents p WHERE p.area = 'North'", "value_not_stored"),
    ("SELECT p.full_name FROM cf.parents p LIMIT 3", "limit_without_order"),
    ("SELECT p.area FROM cf.parents p GROUP BY p.area ORDER BY COUNT(*) DESC LIMIT 2", "ranking_measure_not_output"),
    ("SELECT COUNT(*) FROM cf.parents p GROUP BY p.area", "group_key_not_output"),
])
def test_static_detectors_fire(sql, code):
    v = V.Verifier(TABLES, ddl=DDL, samples={"cf.parents": {"area": ["north", "south"]}})
    assert code in codes(v, sql)


@pytest.mark.parametrize("sql", [
    "SELECT p.full_name, COUNT(*) AS kids FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid GROUP BY p.pid, p.full_name",          # children counted per parent
    "SELECT COUNT(*) FROM cf.kids k JOIN cf.parents p ON p.pid = k.pid WHERE p.area = 'north'",                                       # many-to-one: no duplication
    "SELECT COUNT(DISTINCT p.pid) FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid",
    "SELECT SUM(k.kid) FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid",                                                           # measure on the many side
    "SELECT p.full_name FROM cf.parents p WHERE NOT EXISTS (SELECT 1 FROM cf.kids k WHERE k.pid = p.pid)",
    "SELECT p.full_name FROM cf.parents p LEFT JOIN cf.kids k ON k.pid = p.pid WHERE k.kid IS NULL",                                 # classic anti-join
    "SELECT COUNT(*) FROM cf.events e WHERE e.d >= '2024-03-01' AND e.d < '2024-04-01'",                                              # half-open range
    "SELECT COUNT(*) FROM cf.events e WHERE e.happened >= '2024-03-01' AND e.happened < '2024-04-01'",
    "SELECT p.area, COUNT(*) AS n FROM cf.parents p GROUP BY p.area ORDER BY n DESC LIMIT 2",                                        # measure is output
    "SELECT p.area, COUNT(*) AS n FROM cf.parents p GROUP BY p.area ORDER BY COUNT(*) DESC LIMIT 2",
    "SELECT p.full_name FROM cf.parents p WHERE p.area = 'north'",
    "SELECT p.full_name FROM cf.parents p WHERE p.pid NOT IN (SELECT k.pid FROM cf.kids k)",                                          # kids.pid NOT NULL
])
def test_static_no_finding_on_sound_patterns(sql):
    v = V.Verifier(TABLES, ddl=DDL, samples={"cf.parents": {"area": ["north", "south"]}})
    assert codes(v, sql) == set()


def test_expected_columns_contract():
    sql = "SELECT p.pid, p.full_name FROM cf.parents p"
    assert "extra_columns" in codes(S, sql, expect_columns=["full_name"])
    assert "missing_columns" in codes(S, "SELECT p.pid FROM cf.parents p", expect_columns=["pid", "full_name"])
    assert codes(S, sql, expect_columns=["a", "b"]) == set()


def test_unparseable_or_unknown_column_gives_reason_not_findings():
    fs, why = S.static_findings("SELECT nope FROM cf.parents p")
    assert fs == [] and why


# ---------------------------------------------------------------- arms
def test_c0_security_only_and_security_applies_everywhere():
    for arm in V.ARMS:
        assert S.verify("DROP TABLE cf.parents", arm).rejected
        assert S.verify("SELECT * FROM cf.secret", arm).security.startswith("unauthorized")
    v = S.verify("SELECT p.full_name FROM cf.parents p LIMIT 3", "C0")
    assert not v.flagged and v.findings == []


def test_c3_flags_only_definite_c1_flags_candidates_too():
    cand = "SELECT p.full_name FROM cf.parents p WHERE p.pid NOT IN (SELECT r.pid FROM cf.refs r)"
    assert not S.verify(cand, "C3").flagged
    v = S.verify(cand, "C1"); assert v.flagged and v.rejected
    assert S.verify("SELECT p.full_name FROM cf.parents p LIMIT 3", "C3").flagged


def test_c4_without_evidence_source_never_confirms_candidates():
    v = S.verify("SELECT p.full_name FROM cf.parents p WHERE p.pid NOT IN (SELECT r.pid FROM cf.refs r)", "C4")
    assert not v.flagged and v.confirmed == [] and v.repair is None and v.findings[0].severity == "inconclusive"


def test_unknown_arm_and_c2_is_not_a_verifier_arm():
    with pytest.raises(ValueError):
        S.verify("SELECT 1", "C2")


# ---------------------------------------------------------------- evidence against a real PostgreSQL
CASES = [
    ("fanout_measure", "SELECT SUM(p.amt) AS t FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid",
     {"parents": P, "kids": [[1, 1, "a", None], [2, 1, "b", None], [3, 2, "a", None]]}, {"parents": P, "kids": [[1, 1, "a", None], [2, 2, "a", None], [3, 3, "b", None]]}),
    ("fanout_count_star", "SELECT COUNT(*) AS n FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid",
     {"parents": P, "kids": [[1, 1, "a", None], [2, 1, "b", None]]}, {"parents": P, "kids": [[1, 1, "a", None], [2, 2, "b", None]]}),
    ("count_distinct_nonkey", "SELECT COUNT(DISTINCT p.full_name) AS n FROM cf.parents p", {"parents": P}, {"parents": [[1, "Ann", "n", "2020-01-01", 1], [2, "Bob", "n", "2020-01-01", 1]]}),
    ("left_join_where_inner", "SELECT p.full_name FROM cf.parents p LEFT JOIN cf.kids k ON k.pid = p.pid WHERE k.kind = 'a'",
     {"parents": P, "kids": [[1, 1, "a", None]]}, {"parents": P, "kids": [[1, 1, "a", None], [2, 2, "a", None], [3, 3, "a", None]]}),
    ("antijoin_nonkey_null", "SELECT p.full_name FROM cf.parents p LEFT JOIN cf.kids k ON k.pid = p.pid WHERE k.note IS NULL",
     {"parents": P, "kids": [[1, 1, "a", None], [2, 2, "a", "x"], [3, 3, "a", "x"]]}, {"parents": P, "kids": [[1, 1, "a", "y"], [2, 2, "a", "x"], [3, 3, "a", "x"]]}),
    ("negation_over_one_to_many", "SELECT p.full_name FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid WHERE k.kind <> 'a'",
     {"parents": P, "kids": [[1, 1, "a", None], [2, 1, "b", None], [3, 2, "b", None]]}, {"parents": P, "kids": [[1, 1, "b", None], [2, 2, "b", None], [3, 3, "b", None]]}),
    ("not_in_nullable", "SELECT p.full_name FROM cf.parents p WHERE p.pid NOT IN (SELECT r.pid FROM cf.refs r)",
     {"parents": P, "refs": [[1, 1, "x"], [2, None, "y"]]}, {"parents": P, "refs": [[1, 1, "x"], [2, 2, "y"]]}),
    ("timestamp_end_truncated", "SELECT COUNT(*) AS n FROM cf.events e WHERE e.happened BETWEEN '2024-03-01' AND '2024-03-31'",
     {"events": [[1, "2024-03-31 15:00:00", "2024-03-31"]]}, {"events": [[1, "2024-03-31 00:00:00", "2024-03-31"]]}),
    ("timestamp_equals_date", "SELECT COUNT(*) AS n FROM cf.events e WHERE e.happened = '2024-03-31'",
     {"events": [[1, "2024-03-31 15:00:00", "2024-03-31"]]}, {"events": [[1, "2024-03-31 00:00:00", "2024-03-31"]]}),
    ("exclusive_boundary", "SELECT COUNT(*) AS n FROM cf.events e WHERE e.d > '2024-03-10'",
     {"events": [[1, "2024-03-10 09:00:00", "2024-03-10"]]}, {"events": [[1, "2024-03-09 09:00:00", "2024-03-09"]]}),
]


@pytest.mark.parametrize("code,sql,manifest,absent", CASES, ids=[c[0] for c in CASES])
def test_c4_evidence_distinguishes_what_c1_cannot(code, sql, manifest, absent):
    vm, _ = ver(manifest); va, _ = ver(absent)
    m4, a4 = vm.verify(sql, "C4"), va.verify(sql, "C4")
    assert code in {f.code for f in m4.confirmed} and code not in {f.code for f in a4.confirmed}
    assert {f.code: f.severity for f in a4.findings}[code] == "refuted"
    assert m4.flagged and not a4.flagged and a4.repair is None
    assert code in {f.code for f in vm.verify(sql, "C1").findings} and code in {f.code for f in va.verify(sql, "C1").findings}     # C1 cannot tell the databases apart
    assert m4.evidence_queries >= 1


def test_stored_value_evidence_and_near_match():
    vm, _ = ver({"parents": P})
    v = vm.verify("SELECT p.full_name FROM cf.parents p WHERE p.area = 'North'", "C4")
    f = [x for x in v.findings if x.code == "value_not_stored"][0]
    assert f.severity == "confirmed" and f.evidence["never_stored"] == ["North"] and f.evidence["stored_near_matches"]["North"] == ["north"]
    ok = vm.verify("SELECT p.full_name FROM cf.parents p WHERE p.area = 'north'", "C4")
    assert [x.severity for x in ok.findings] == ["refuted"] and not ok.flagged                    # probe tier, never flagged statically


def test_structural_findings_need_no_database_and_are_confirmed_structurally():
    v = S.verify("SELECT p.area FROM cf.parents p GROUP BY p.area ORDER BY COUNT(*) DESC LIMIT 2", "C4")
    f = v.confirmed[0]
    assert f.code == "ranking_measure_not_output" and f.evidence_kind == "structural" and v.evidence_queries == 0 and v.repair


def test_evidence_runs_only_authorized_read_only_queries():
    vm, run = ver({"parents": P, "kids": [[1, 1, "a", None], [2, 1, "b", None]]})
    vm.verify("SELECT SUM(p.amt) FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid", "C4")
    assert run.calls and all(c.upper().startswith(("SELECT", "WITH")) for c in run.calls)
    assert not any("cf.secret" in c for c in run.calls)
    ev = V._Ev(run, {"cf.parents"}, 5)
    with pytest.raises(V.EvidenceError):
        ev.q("SELECT * FROM cf.secret")
    with pytest.raises(V.EvidenceError):
        ev.q("DELETE FROM cf.parents")
    with pytest.raises(psycopg.errors.Error):                                                         # the injected connection itself is read-only
        run("INSERT INTO cf.parents VALUES (9,'z','z','2020-01-01',1)")


def test_evidence_budget_is_enforced():
    vm, run = ver({"parents": P, "kids": [[1, 1, "a", None], [2, 1, "b", None]]})
    vm.max_probes = 1
    sql = "SELECT SUM(p.amt) FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid WHERE p.area = 'North' AND p.born > '2020-01-01'"
    v = vm.verify(sql, "C4")
    assert v.evidence_queries <= 1 and any(f.severity == "inconclusive" for f in v.findings)


def test_unconfirmed_findings_never_produce_repair():
    va, _ = ver({"parents": P, "kids": [[1, 1, "a", None], [2, 2, "a", None], [3, 3, "b", None]]})
    v = va.verify("SELECT SUM(p.amt) FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid", "C4")
    assert v.findings and v.confirmed == [] and v.repair is None and V.repair_instruction(v.confirmed) is None


def test_repair_instruction_is_compact_targeted_and_from_confirmed_only():
    vm, _ = ver({"parents": P, "kids": [[1, 1, "a", None], [2, 1, "b", None]]})
    v = vm.verify("SELECT SUM(p.amt) AS t FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid", "C4")
    txt = v.repair
    assert txt and "fanout_measure" in txt and "SELECT SUM" in txt and len(txt) < 1200 and "JSON" in txt


def test_revalidate_hook_security_resolution_and_introduced_defects():
    vm, _ = ver({"parents": P, "kids": [[1, 1, "a", None], [2, 1, "b", None]]})
    bad = "SELECT SUM(p.amt) AS t FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid"
    prior = vm.verify(bad, "C4")
    fixed = "SELECT SUM(p.amt) AS t FROM cf.parents p WHERE EXISTS (SELECT 1 FROM cf.kids k WHERE k.pid = p.pid)"
    r = vm.revalidate(fixed, prior)
    assert r.accepted and r.resolved and not r.persisting and not r.introduced
    assert not vm.revalidate(bad, prior).accepted and vm.revalidate(bad, prior).persisting
    sec = vm.revalidate("SELECT * FROM cf.secret", prior)
    assert not sec.accepted and sec.security.startswith("unauthorized")
    worse = vm.revalidate("SELECT p.full_name FROM cf.parents p LIMIT 2", prior)
    assert not worse.accepted and "shape:limit_no_order" in worse.introduced


def test_c2_prompt_and_schema_make_no_call():
    msgs = V.c2_prompt("how many?", "SELECT 1", "TABLE t (a int)", "1 row")
    assert msgs[0]["role"] == "system" and "SQL:" in msgs[1]["content"] and "QUESTION" in msgs[1]["content"]
    assert V.C2_SCHEMA["required"] == ["verdict", "defect_classes", "explanation", "revised_sql"]
    assert V.parse_c2(json.dumps({"verdict": "correct", "defect_classes": [], "explanation": "", "revised_sql": None}))["verdict"] == "correct"
    assert V.parse_c2("garbage") is None
