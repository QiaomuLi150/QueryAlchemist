"""Recovery branch: catalog sampling quotes every identifier it builds (reviewer finding: unsafe identifier construction during catalog sampling)."""
from pathlib import Path

import pytest

from nl2sql.pgtemp import default_pg_bin

PG_BIN = default_pg_bin()


@pytest.fixture(scope="module")
def reader_dsn(tmp_path_factory):
    psycopg = pytest.importorskip("psycopg")
    if not PG_BIN or not Path(PG_BIN).exists():
        pytest.skip("no PostgreSQL binaries")
    from psycopg.conninfo import make_conninfo
    from nl2sql.pgtemp import disposable_postgres
    root = tmp_path_factory.mktemp("pg")
    with disposable_postgres(root, PG_BIN) as admin:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute("CREATE DATABASE idents"); c.execute("CREATE ROLE ident_reader LOGIN")
        data = make_conninfo(admin, dbname="idents")
        with psycopg.connect(data, autocommit=True) as c:
            # names a catalog may legitimately hold: capitals, a space, a quote, a dot, a keyword, and a would-be injection
            c.execute('CREATE SCHEMA "Mixed Case"')
            c.execute('CREATE TABLE "Mixed Case"."Tab.le ""q"""(id int PRIMARY KEY, "Status" text, "select" text, "x"" FROM pg_class; --" text, "a.b" text)')
            c.execute('INSERT INTO "Mixed Case"."Tab.le ""q"""(id, "Status", "select", "x"" FROM pg_class; --", "a.b") VALUES (1,\'open\',\'s1\',\'inj\',\'d\'),(2,\'closed\',\'s2\',\'inj\',\'d\')')
            c.execute('GRANT USAGE ON SCHEMA "Mixed Case" TO ident_reader; GRANT SELECT ON ALL TABLES IN SCHEMA "Mixed Case" TO ident_reader')
        yield make_conninfo(admin, dbname="idents", user="ident_reader")


def test_sampling_survives_names_that_need_quoting(reader_dsn):
    from nl2sql.qa.engine import introspect, sample_values
    tables = introspect(reader_dsn)
    assert [t["schema_name"] for t in tables] == ["Mixed Case"]
    out = sample_values(reader_dsn, tables)
    [(table_id, cols)] = out.items()
    assert table_id == 'Mixed Case.Tab.le "q"'
    assert cols["Status"] == ["closed", "open"]
    assert cols["select"] == ["s1", "s2"]
    assert cols['x" FROM pg_class; --'] == ["inj"]          # the quote closes nothing: it is part of the identifier
    assert cols["a.b"] == ["d"]


def test_no_f_string_sql_remains_in_the_sampler():
    import inspect
    from nl2sql.qa import engine
    src = inspect.getsource(engine.sample_values)
    assert "f'SELECT" not in src and 'f"SELECT' not in src
