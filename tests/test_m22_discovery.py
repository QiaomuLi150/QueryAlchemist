"""M22.3 P0-3 (stored-value discovery): the lists of stored values the consultant writes filters from are complete or absent, never silently partial.
Deterministic completeness-state tests around the vocabulary bound, missing values and authorized columns (disposable PostgreSQL). No change to discovery was needed."""
import psycopg
import pytest

from nl2sql.consultant.data import READER, LendingDB
from nl2sql.consultant.discovery import Discovery
from nl2sql.qa.engine import Engine, introspect, sample_values
from tests.test_m22 import Script
from nl2sql.consultant.service import default_engine

N = 5                                                                                  # the vocabulary bound used here


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("vocab"), applicants=60, unlabeled=0) as d:
        with psycopg.connect(d.admin_dsn, autocommit=True) as a:
            a.execute("CREATE TABLE hc.vocab_probe (id integer PRIMARY KEY, c_exact text, c_over text, c_nulls text, c_allnull text, c_empty text, c_case text, c_key text, c_num integer)")
            a.execute(f"INSERT INTO hc.vocab_probe SELECT i, 'value' || (i % {N}), 'value' || (i % {N + 1}), CASE WHEN i % 3 = 0 THEN NULL ELSE 'kind' || (i % 2) END, NULL, "
                      "CASE WHEN i % 2 = 0 THEN '' ELSE 'x' END, CASE WHEN i % 2 = 0 THEN 'Yes' ELSE 'yes ' END, 'key' || i, i FROM generate_series(1, 60) i")
            a.execute(f"GRANT SELECT ON hc.vocab_probe TO {READER}")
            a.execute("CREATE TABLE hc.vocab_partial (id integer PRIMARY KEY, c_open text, c_secret text)")
            a.execute("INSERT INTO hc.vocab_partial SELECT i, 'open' || (i % 2), 'secret' || (i % 2) FROM generate_series(1, 10) i")
            a.execute(f"GRANT SELECT (id, c_open) ON hc.vocab_partial TO {READER}")                      # some columns only: the table as a whole is not readable
        yield d


def listed(world, bound=N):
    t = introspect(world.reader_dsn)
    return sample_values(world.reader_dsn, t, max_distinct=bound).get("hc.vocab_probe", {}), t


def test_a_vocabulary_exactly_at_the_bound_is_listed_whole_and_one_over_is_not_listed_at_all(world):
    vals, _ = listed(world)
    assert vals["c_exact"] == sorted(f"value{i}" for i in range(N))                          # N distinct values: all of them
    assert "c_over" not in vals                                                          # N+1 distinct: a partial list would look complete, so there is none


def test_the_bound_is_applied_to_the_distinct_values_not_to_the_rows(world):
    vals, _ = listed(world, bound=N + 1)
    assert vals["c_over"] == sorted(f"value{i}" for i in range(N + 1)) and "c_exact" in vals
    vals, _ = listed(world, bound=N - 1)
    assert "c_exact" not in vals and "c_over" not in vals


def test_missing_values_are_not_values_and_an_all_empty_column_has_no_list(world):
    vals, _ = listed(world)
    assert vals["c_nulls"] == ["kind0", "kind1"] and "c_allnull" not in vals                   # NULL is never listed as if it were a stored value; nothing is listed for no values
    assert "" in vals["c_empty"] and vals["c_empty"] == ["", "x"]                        # an empty string IS a stored value


def test_spellings_that_differ_are_different_stored_values(world):
    vals, _ = listed(world)
    assert set(vals["c_case"]) == {"Yes", "yes "} and len(vals["c_case"]) == 2                                             # exact: case and trailing space are kept, so a filter can use the real literal


def test_a_table_the_user_may_read_only_in_part_is_not_exposed_in_part(world):
    vals, tables = listed(world)
    assert "hc.vocab_partial" not in {t["table_id"] for t in tables}                      # a column-level grant does not make the table authorized: neither its open nor its secret column is catalogued
    all_values = sample_values(world.reader_dsn, tables, max_distinct=N)
    assert "hc.vocab_partial" not in all_values and "secret" not in str(all_values)


def test_keys_and_numbers_are_not_vocabularies(world):
    vals, _ = listed(world, bound=100)
    assert "c_key" in vals and len(vals["c_key"]) == 60                                  # a text column that is not the declared key: listed when it fits the bound
    assert "id" not in vals and "c_num" not in vals                                      # the key and a numeric column never are


def test_the_consultants_lists_use_the_same_rule_and_show_nothing_partial(world):
    engine = default_engine(world.reader_dsn, Script())
    disc = Discovery(engine)
    text = disc.values_text()
    assert "hc.vocab_probe.c_exact:" in text and "hc.vocab_probe.c_over:" in text        # the consultant's bound is 60: both fit
    assert "secret" not in text and "vocab_partial" not in text
    disc._values = sample_values(world.reader_dsn, engine.tables, max_distinct=N)
    assert "hc.vocab_probe.c_over:" not in disc.values_text()                              # over the bound: no partial list is shown
    assert disc.value_matches("only value1 please") == ["hc.vocab_probe.c_exact = 'value1'"]   # a word is matched only against a vocabulary that is complete


def test_a_value_that_appears_after_the_lists_were_read_is_not_in_them_until_access_is_checked_again(world):
    """The documented boundary (D-R limitation 1): the lists are read at start and when access changes, not on every request."""
    engine = default_engine(world.reader_dsn, Script())
    disc = Discovery(engine)
    before = disc._values["hc.vocab_probe"]["c_exact"]
    with psycopg.connect(world.admin_dsn, autocommit=True) as a:
        a.execute("INSERT INTO hc.vocab_probe (id, c_exact) VALUES (1000, 'brand_new')")
    try:
        assert disc._values["hc.vocab_probe"]["c_exact"] == before and not disc.sync()
    finally:
        with psycopg.connect(world.admin_dsn, autocommit=True) as a:
            a.execute("DELETE FROM hc.vocab_probe WHERE id = 1000")
