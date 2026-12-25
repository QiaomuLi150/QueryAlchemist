"""P1: the dataset sandbox. Correct answers to the question shapes that failed in M22.1, and refusal of everything else. No model, no PostgreSQL."""
import os
from decimal import Decimal

import pytest

from nl2sql.consultant import sandbox as S

# sk_id_curr, income, score, balance, credit_limit, status, target
ROWS = [
    [1, Decimal("100000"), 0.5, 10.0, 20.0, "Active", 1],
    [2, Decimal("200000"), None, 50.0, 40.0, "Closed", 0],
    [3, Decimal("300000"), 0.9, 70.0, 60.0, "Active", 0],
    [3, Decimal("300000"), None, None, 5.0, "Active", None],
    [4, None, 0.1, 0.0, 0.0, None, 0],
]
COLUMNS = ["sk_id_curr", "income", "score", "balance", "credit_limit", "status", "target"]


@pytest.fixture(scope="module")
def table():
    return S.build(COLUMNS, ROWS)


def one(table, sql):
    a = S.run(table, sql)
    assert len(a.rows) == 1, a
    return a.rows[0][0]


# ------------------------------------------------------------------ correctness
def test_types_are_kept(table):
    assert dict(table.columns) == {"sk_id_curr": "INTEGER", "income": "REAL", "score": "REAL", "balance": "REAL", "credit_limit": "REAL",
                                   "status": "TEXT", "target": "INTEGER"}


@pytest.mark.parametrize("sql,expected", [
    ("SELECT COUNT(*) FROM dataset WHERE score IS NULL", 2),                                   # M22.1 R25/R29: "how many have no score"
    ("SELECT COUNT(*) FROM dataset WHERE balance > credit_limit", 2),                          # R30: column against column
    ("SELECT COUNT(*) FROM dataset WHERE status = 'Active' AND income > 150000", 2),           # two predicates
    ("SELECT COUNT(DISTINCT sk_id_curr) FROM dataset", 4),                                     # R27/U27: different applicants
    ("SELECT COUNT(DISTINCT sk_id_curr) FROM dataset WHERE balance > credit_limit", 2),
    ("SELECT COUNT(*) FROM dataset WHERE status <> 'Active'", 1),                              # NULL is not "different"
    ("SELECT COUNT(*) FROM dataset WHERE status IS NOT 'Active'", 2),
    ("SELECT median(income) FROM dataset", 250000.0),
    ("SELECT percentile(income, 50) FROM dataset", 250000.0),
    ("SELECT COUNT(*) FROM dataset", 5),
])
def test_follow_up_shapes(table, sql, expected):
    assert one(table, sql) == expected


def test_division_is_never_integer_division(table):
    assert one(table, "SELECT 5 / 2") == 2.5
    assert one(table, "SELECT SUM(target) / COUNT(target) FROM dataset") == 0.25
    assert one(table, "SELECT COUNT(*) / (SELECT COUNT(*) FROM dataset) FROM dataset WHERE score IS NULL") == 0.4
    assert one(table, "SELECT 100 * (2 + 3) / 4 / 2") == 62.5                                   # precedence survives the rewrite


def test_rates_ignore_unknown_outcomes(table):
    assert one(table, "SELECT AVG(target) FROM dataset") == 0.25                                # 4 known outcomes, 1 positive


def test_grouped_aggregation_and_cte(table):
    a = S.run(table, "WITH t AS (SELECT status, COUNT(*) AS n FROM dataset GROUP BY status) SELECT status, n FROM t ORDER BY n DESC")
    assert a.rows[0] == ["Active", 3] and len(a.rows) == 3 and not a.truncated
    assert "dataset" in a.sql


def test_window_function(table):
    a = S.run(table, "SELECT sk_id_curr, RANK() OVER (ORDER BY income DESC) FROM dataset ORDER BY 2 LIMIT 1")
    assert a.rows[0][0] == 3


def test_result_rows_are_capped_and_said_so():
    t = S.build(["i"], [[i] for i in range(1000)])
    a = S.run(t, "SELECT i FROM dataset")
    assert len(a.rows) == S.LIMITS["max_rows"] and a.truncated


def test_output_size_is_capped():
    t = S.build(["s"], [["x" * 5000] for _ in range(100)])
    a = S.run(t, "SELECT s FROM dataset")
    assert a.truncated and sum(len(r[0]) for r in a.rows) <= S.LIMITS["max_bytes"]


def test_the_dataset_is_not_changed_by_a_query(table):
    before = table.blob
    S.run(table, "SELECT COUNT(*) FROM dataset")
    assert table.blob == before


# ------------------------------------------------------------------ refusals
@pytest.mark.parametrize("sql", [
    "DELETE FROM dataset", "UPDATE dataset SET target = 0", "INSERT INTO dataset VALUES (1,1,1,1,1,'a',1)", "DROP TABLE dataset",
    "CREATE TABLE x (a)", "ALTER TABLE dataset ADD COLUMN z", "ATTACH DATABASE '/etc/passwd' AS p", "DETACH p",
    "PRAGMA table_info(dataset)", "PRAGMA writable_schema = ON", "BEGIN", "VACUUM", "REINDEX",
    "SELECT 1; SELECT 2", "SELECT 1; DELETE FROM dataset",
    "SELECT * FROM sqlite_master", "SELECT * FROM sqlite_schema", "SELECT * FROM main.dataset", "SELECT * FROM hc.application",
    "SELECT * FROM pragma_table_info('dataset')", "SELECT * FROM pragma_database_list",
    "WITH RECURSIVE r(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM r) SELECT COUNT(*) FROM r",
    "SELECT load_extension('x')", "SELECT readfile('/etc/passwd')", "SELECT writefile('/tmp/x', 'y')",
    "SELECT randomblob(1000000000)", "SELECT zeroblob(1000000000)", "SELECT printf('%.*c', 1000000000, 'x')", "SELECT format('%099999999d', 1)",
    "SELECT sqlite_version()", "SELECT fts3_tokenizer('simple')", "SELECT json_extract('{}', '$')",
])
def test_everything_but_reading_the_dataset_is_refused(table, sql):
    with pytest.raises(S.SandboxError):
        S.run(table, sql)


@pytest.mark.parametrize("sql", [
    "PRAGMA table_info(dataset)", "ATTACH DATABASE ':memory:' AS p", "SELECT * FROM sqlite_master", "DELETE FROM dataset",
    "WITH RECURSIVE r(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM r) SELECT x FROM r LIMIT 5", "SELECT randomblob(10)",
    "CREATE TEMP TABLE t AS SELECT * FROM dataset",
])
def test_the_worker_refuses_even_without_the_static_check(table, sql, monkeypatch):
    """The authorizer is the enforcement; the parser check in the parent is only for readable messages."""
    monkeypatch.setattr(S, "prepare", lambda q: q)
    with pytest.raises(S.SandboxError) as e:
        S.run(table, sql)
    assert e.value.kind in ("refused", "error"), e.value


def test_no_file_can_be_written(table, tmp_path, monkeypatch):
    monkeypatch.setattr(S, "prepare", lambda q: q)
    target = tmp_path / "leak.db"
    for sql in (f"ATTACH DATABASE '{target}' AS x", f"VACUUM INTO '{target}'"):
        with pytest.raises(S.SandboxError):
            S.run(table, sql)
    assert not target.exists()


def test_the_worker_gets_no_environment(table):
    os.environ["QA_DB_URL"] = "postgresql://secret"
    try:
        with pytest.raises(S.SandboxError):
            S.run(table, "SELECT getenv('QA_DB_URL')")
    finally:
        del os.environ["QA_DB_URL"]


# ------------------------------------------------------------------ resource exhaustion
@pytest.fixture(scope="module")
def big():
    return S.build(["i", "s"], [[i, "abcdefghij"] for i in range(5000)])


@pytest.mark.parametrize("sql", [
    "SELECT COUNT(*) FROM dataset a, dataset b, dataset c",                                          # 1.25e11 combinations
    "SELECT COUNT(*) FROM dataset a CROSS JOIN dataset b CROSS JOIN dataset c WHERE a.i + b.i + c.i < 0",
    "SELECT a.i FROM dataset a, dataset b, dataset c ORDER BY a.i + b.i + c.i LIMIT 1",              # forces a huge sort
])
def test_cartesian_products_are_stopped(big, sql):
    with pytest.raises(S.SandboxError) as e:
        S.run(big, sql, {"wall_s": 3, "cpu_s": 10, "memory_mb": 512})
    assert e.value.kind in ("timeout", "memory"), (e.value.kind, e.value)


@pytest.mark.parametrize("sql", [
    "SELECT length(replace(replace(replace(replace(s, 'a', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'), 'a', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'), 'a', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'), 'a', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa')) FROM dataset LIMIT 1",   # 60^4 characters
    "SELECT length(group_concat(a.s || b.s)) FROM dataset a, dataset b",
    "SELECT median(a.i + b.i) FROM dataset a, dataset b",                                            # an aggregate that keeps every value
])
def test_expensive_expressions_are_bounded(big, sql):
    with pytest.raises(S.SandboxError) as e:
        S.run(big, sql, {"wall_s": 4, "cpu_s": 10, "memory_mb": 256})
    assert e.value.kind in ("timeout", "memory", "error"), (e.value.kind, e.value)


def test_an_ordinary_query_on_a_large_dataset_is_fast_enough():
    t = S.build(["i", "grp", "v"], [[i, i % 7, float(i % 101)] for i in range(100_000)])
    a = S.run(t, "SELECT grp, COUNT(*), AVG(v), median(v) FROM dataset GROUP BY grp ORDER BY grp")
    assert len(a.rows) == 7 and sum(r[1] for r in a.rows) == 100_000
