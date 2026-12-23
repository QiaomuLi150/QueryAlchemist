"""M20 verifier 2.0 (Track C2): counterfactual fixture pairs per new class on a real (embedded, throwaway) PostgreSQL. No model, no network.
Each pair runs the SAME SQL on a database where the defect can change the result and on one where it cannot: C4 must confirm only on the first."""
import shutil
import tempfile

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from nl2sql.m20 import verify as V

DDL = """CREATE SCHEMA cf;
CREATE TABLE cf.parents(pid integer PRIMARY KEY, full_name text NOT NULL, region_id integer, area text NOT NULL, score integer, amt numeric NOT NULL);
CREATE TABLE cf.kids(kid integer PRIMARY KEY, pid integer NOT NULL REFERENCES cf.parents(pid), kind text NOT NULL, note text);"""


def T(tid, pk, cols, fks=()):
    return {"table_id": tid, "primary_key": pk, "foreign_keys": list(fks), "columns": [{"name": n, "data_type": t} for n, t in cols]}


TABLES = [T("cf.parents", ["pid"], [("pid", "integer"), ("full_name", "text"), ("region_id", "integer"), ("area", "text"), ("score", "integer"), ("amt", "numeric")]),
          T("cf.kids", ["kid"], [("kid", "integer"), ("pid", "integer"), ("kind", "text"), ("note", "text")], [{"columns": ["pid"], "references_table": "cf.parents", "references_columns": ["pid"]}])]


class PG:
    srv = None
    dir = None
    n = 0

    @classmethod
    def db(cls, rows):
        if cls.srv is None:
            import pgserver
            cls.dir = tempfile.mkdtemp(prefix="m20v2-")
            cls.srv = pgserver.get_server(cls.dir, cleanup_mode="stop")
        base = cls.srv.get_uri()
        cls.n += 1
        name, role = f"t{cls.n}", f"r{cls.n}"
        with psycopg.connect(base, autocommit=True) as c:
            c.execute(f"CREATE DATABASE {name}"); c.execute(f"CREATE ROLE {role} LOGIN")
        with psycopg.connect(make_conninfo(base, dbname=name), autocommit=True) as c:
            c.execute(DDL)
            for t in TABLES:
                nm, cols = t["table_id"].split(".")[1], [x["name"] for x in t["columns"]]
                for r in rows.get(nm) or []:
                    c.execute(f"INSERT INTO {t['table_id']} ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))})", r)
            c.execute(f"GRANT USAGE ON SCHEMA cf TO {role}")
            for t in TABLES:
                c.execute(f"GRANT SELECT ON {t['table_id']} TO {role}")
        reader = make_conninfo(base, dbname=name, user=role)

        def run(sql):
            with psycopg.connect(reader, options="-c default_transaction_read_only=on") as con:
                cur = con.execute(sql)
                return [d.name for d in cur.description], [list(r) for r in cur.fetchall()]
        return run


def teardown_module(_):
    if PG.srv is not None:
        PG.srv.cleanup()
        shutil.rmtree(PG.dir, ignore_errors=True)


def pa(*sc):
    return [[i + 1, n, None, "n", s, 10] for i, (n, s) in enumerate(sc)]


KIDS = [[1, 1, "a", None], [2, 1, "b", None], [3, 2, "b", None]]
PAIRS = [   # (code, sql, rows where the defect manifests, rows where it cannot)
    ("topn_tie_cut", "SELECT p.full_name, p.score FROM cf.parents p ORDER BY p.score DESC LIMIT 2", {"parents": pa(("A", 9), ("B", 7), ("C", 7))}, {"parents": pa(("A", 9), ("B", 7), ("C", 5))}),
    ("topn_tie_cut", "SELECT p.area, COUNT(*) AS n FROM cf.parents p GROUP BY p.area ORDER BY n DESC LIMIT 1",
     {"parents": [[1, "A", None, "x", 1, 1], [2, "B", None, "y", 1, 1]]}, {"parents": [[1, "A", None, "x", 1, 1], [2, "B", None, "x", 1, 1], [3, "C", None, "y", 1, 1]]}),
    ("window_tie_cut", "SELECT t.full_name FROM (SELECT p.full_name, ROW_NUMBER() OVER (ORDER BY p.score DESC) AS rn FROM cf.parents p) t WHERE t.rn <= 2",
     {"parents": pa(("A", 9), ("B", 7), ("C", 7))}, {"parents": pa(("A", 9), ("B", 7), ("C", 5))}),
    ("window_tie_cut", "SELECT t.area, t.full_name FROM (SELECT p.area, p.full_name, ROW_NUMBER() OVER (PARTITION BY p.area ORDER BY p.score DESC) AS rn FROM cf.parents p) t WHERE t.rn <= 1",
     {"parents": [[1, "A", None, "x", 5, 1], [2, "B", None, "x", 5, 1], [3, "C", None, "y", 1, 1]]}, {"parents": [[1, "A", None, "x", 6, 1], [2, "B", None, "x", 5, 1], [3, "C", None, "y", 1, 1]]}),
    ("group_key_nonunique", "SELECT p.full_name, SUM(p.amt) AS total FROM cf.parents p GROUP BY p.full_name", {"parents": pa(("Ann", 1), ("Ann", 2), ("Bob", 3))}, {"parents": pa(("Ann", 1), ("Cy", 2), ("Bob", 3))}),
    ("group_key_nonunique", "SELECT p.full_name, COUNT(k.kid) AS n FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid WHERE k.kind = 'b' GROUP BY p.full_name",
     {"parents": pa(("Ann", 1), ("Ann", 2)), "kids": KIDS}, {"parents": pa(("Ann", 1), ("Bob", 2)), "kids": KIDS}),
    ("distinct_nonkey", "SELECT DISTINCT p.full_name FROM cf.parents p", {"parents": pa(("Ann", 1), ("Ann", 2))}, {"parents": pa(("Ann", 1), ("Bob", 2))}),
    ("distinct_nonkey", "SELECT DISTINCT p.full_name FROM cf.parents p JOIN cf.kids k ON k.pid = p.pid WHERE k.kind = 'a'",
     {"parents": pa(("Ann", 1), ("Ann", 2)), "kids": [[1, 1, "a", None], [2, 2, "a", None]]}, {"parents": pa(("Ann", 1), ("Ann", 2)), "kids": [[1, 1, "a", None], [2, 1, "b", None], [3, 2, "b", None]]}),
    ("left_join_count_star", "SELECT p.full_name, COUNT(*) AS n FROM cf.parents p LEFT JOIN cf.kids k ON k.pid = p.pid GROUP BY p.pid, p.full_name",
     {"parents": pa(("A", 1), ("B", 2)), "kids": [[1, 1, "a", None]]}, {"parents": pa(("A", 1), ("B", 2)), "kids": [[1, 1, "a", None], [2, 2, "a", None]]}),
    ("left_join_count_star", "SELECT COUNT(*) AS n FROM cf.parents p LEFT JOIN cf.kids k ON k.pid = p.pid AND k.kind = 'a'",
     {"parents": pa(("A", 1), ("B", 2)), "kids": [[1, 1, "a", None]]}, {"parents": pa(("A", 1), ("B", 2)), "kids": [[1, 1, "a", None], [2, 2, "a", None]]}),
    ("left_join_count_nullable_col", "SELECT p.full_name, COUNT(k.note) AS n FROM cf.parents p LEFT JOIN cf.kids k ON k.pid = p.pid GROUP BY p.pid, p.full_name",
     {"parents": pa(("A", 1)), "kids": [[1, 1, "a", None], [2, 1, "a", "x"]]}, {"parents": pa(("A", 1)), "kids": [[1, 1, "a", "y"], [2, 1, "a", "x"]]}),
    ("left_join_count_nullable_col", "SELECT COUNT(k.note) AS n FROM cf.parents p LEFT JOIN cf.kids k ON k.pid = p.pid WHERE p.score > 0",
     {"parents": pa(("A", 1)), "kids": [[1, 1, "a", None]]}, {"parents": pa(("A", 1)), "kids": [[1, 1, "a", "x"]]}),
    ("left_join_on_left_filter", "SELECT p.full_name, COUNT(k.kid) AS n FROM cf.parents p LEFT JOIN cf.kids k ON k.pid = p.pid AND p.score > 5 GROUP BY p.pid, p.full_name",
     {"parents": pa(("A", 9), ("B", 2)), "kids": [[1, 1, "a", None]]}, {"parents": pa(("A", 9), ("B", 8)), "kids": [[1, 1, "a", None]]}),
    ("left_join_on_left_filter", "SELECT p.full_name, k.kind FROM cf.parents p LEFT JOIN cf.kids k ON k.pid = p.pid AND p.area = 'n'",
     {"parents": [[1, "A", None, "n", 1, 1], [2, "B", None, "s", 1, 1]], "kids": [[1, 1, "a", None]]}, {"parents": [[1, "A", None, "n", 1, 1], [2, "B", None, "n", 1, 1]], "kids": [[1, 1, "a", None]]}),
    ("negation_in_subquery", "SELECT p.full_name FROM cf.parents p WHERE p.pid IN (SELECT k.pid FROM cf.kids k WHERE k.kind <> 'a')",
     {"parents": pa(("A", 1), ("B", 2)), "kids": KIDS}, {"parents": pa(("A", 1), ("B", 2)), "kids": [[1, 1, "b", None], [2, 2, "b", None]]}),
    ("negation_in_subquery", "SELECT p.full_name FROM cf.parents p WHERE EXISTS (SELECT 1 FROM cf.kids k WHERE k.pid = p.pid AND k.kind <> 'a')",
     {"parents": pa(("A", 1), ("B", 2)), "kids": KIDS}, {"parents": pa(("A", 1), ("B", 2)), "kids": [[1, 1, "b", None], [2, 2, "b", None]]}),
    ("order_nulls_first", "SELECT p.full_name, p.score FROM cf.parents p ORDER BY p.score DESC LIMIT 2", {"parents": pa(("A", 9), ("B", None), ("C", 5))}, {"parents": pa(("A", 9), ("B", 6), ("C", 5))}),
    ("order_nulls_first", "SELECT p.area, SUM(p.score) AS s FROM cf.parents p GROUP BY p.area ORDER BY s DESC LIMIT 1",
     {"parents": [[1, "A", None, "x", None, 1], [2, "B", None, "y", 3, 1]]}, {"parents": [[1, "A", None, "x", 4, 1], [2, "B", None, "y", 3, 1]]}),
]


def conf(sql, rows, **kw):
    v = V.Verifier(TABLES, ddl=DDL, run_readonly=PG.db(rows), **kw).verify(sql, "C4")
    return {f.code for f in v.confirmed}, v


@pytest.mark.parametrize("code,sql,manifest,absent", PAIRS, ids=[f"{p[0]}-{i}" for i, p in enumerate(PAIRS)])
def test_counterfactual_pair(code, sql, manifest, absent):
    assert code in V.NEW_CODES
    fs, why = V.Verifier(TABLES, ddl=DDL).static_findings(sql, probes=True)
    assert why is None and code in {f.code for f in fs}, "the static pattern fires on both databases (C1 cannot tell them apart)"
    got, v = conf(sql, manifest)
    assert code in got and v.repair and V._ADVICE[code] in v.repair
    assert code not in conf(sql, absent)[0]


def test_version_and_v1_reproduction():
    assert V.VERSION == "2.0" and not V.enabled({})
    sql = "SELECT p.full_name, p.score FROM cf.parents p ORDER BY p.score DESC LIMIT 2"
    fs, _ = V.Verifier(TABLES, ddl=DDL, v2=False).static_findings(sql, probes=True)
    assert not ({f.code for f in fs} & V.NEW_CODES)
    fs, _ = V.Verifier(TABLES, ddl=DDL).static_findings(sql)
    assert not ({f.code for f in fs} & V.NEW_CODES), "default static call and the C1/C3 arms see 1.0 findings only"
    for arm in ("C1", "C3"):
        assert not ({f.code for f in V.Verifier(TABLES, ddl=DDL).verify(sql, arm).findings} & V.NEW_CODES)


# ---- legitimate constructs that must NOT be flagged even when the data would trigger a naive rule
def test_antijoin_count_star_not_flagged():
    sql = "SELECT COUNT(*) FROM cf.parents p LEFT JOIN cf.kids k ON k.pid = p.pid WHERE k.kid IS NULL"
    fs, _ = V.Verifier(TABLES, ddl=DDL).static_findings(sql, probes=True)
    assert "left_join_count_star" not in {f.code for f in fs}
    assert "left_join_count_star" not in conf(sql, {"parents": pa(("A", 1), ("B", 2)), "kids": [[1, 1, "a", None]]})[0]


def test_rank_keeps_ties_and_unique_order_not_flagged():
    got, _ = conf("SELECT t.full_name FROM (SELECT p.full_name, RANK() OVER (ORDER BY p.score DESC) AS rk FROM cf.parents p) t WHERE t.rk <= 2", {"parents": pa(("A", 9), ("B", 7), ("C", 7))})
    assert not (got & V.NEW_CODES)
    got, _ = conf("SELECT p.full_name FROM cf.parents p ORDER BY p.score DESC, p.pid LIMIT 2", {"parents": pa(("A", 9), ("B", 7), ("C", 7))})
    assert "topn_tie_cut" not in got, "explicit key tie-break: deterministic (policy 'arbitrary')"
    got, _ = conf("SELECT p.full_name FROM cf.parents p ORDER BY p.score DESC, p.pid LIMIT 2", {"parents": pa(("A", 9), ("B", 7), ("C", 7))}, tie_policy="any")
    assert "topn_tie_cut" in got, "policy 'any': the tie is resolved by an id tie-break the question may not have asked for"


def test_scalar_subquery_tie_with_identical_outputs_not_flagged():
    sql = "SELECT COUNT(*) FROM cf.parents p WHERE p.area = (SELECT q.area FROM cf.parents q ORDER BY q.score DESC LIMIT 1)"
    assert "topn_tie_cut" not in conf(sql, {"parents": pa(("A", 9), ("B", 9), ("C", 1))})[0]


def test_category_column_group_not_flagged():
    rows = {"parents": [[i, "Foundation" if i % 2 else "Roof", None, "n", 1, 1] for i in range(1, 9)]}
    assert "group_key_nonunique" not in conf("SELECT p.full_name, COUNT(*) AS n FROM cf.parents p GROUP BY p.full_name", rows)[0]


def test_foreign_entity_name_prefix_not_descriptive():
    # region_name on a table that has a region_id foreign key names ANOTHER entity
    T2 = [dict(TABLES[0], columns=TABLES[0]["columns"] + [{"name": "region_name", "data_type": "text"}], foreign_keys=[{"columns": ["region_id"], "references_table": "cf.regions", "references_columns": ["region_id"]}]), TABLES[1]]
    st = V._Static.__new__(V._Static); st.meta = V.Meta(T2)
    assert not st._descriptive("cf.parents", "region_name") and st._descriptive("cf.parents", "full_name")


def test_order_keys_resolve_aliases_and_budget_counts_queries():
    got, v = conf("SELECT p.area, COUNT(*) AS n FROM cf.parents p GROUP BY p.area ORDER BY n DESC LIMIT 1", {"parents": [[1, "A", None, "x", 1, 1], [2, "B", None, "y", 1, 1]]})
    assert "topn_tie_cut" in got and v.evidence_queries >= 1
