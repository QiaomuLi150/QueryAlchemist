"""Source-column resolution of reference statements (S-LIN): which identifiers are PHYSICAL columns, which are output aliases or columns of a CTE / subquery, and which cannot be resolved.
A recorded physical column feeds an executable template's authorisation check, so an output alias recorded as a column makes a valid template unusable (defect W0-02), and a physical
column that is not recorded would escape the check. Neither may happen, and nothing is dropped silently."""
import json

from nl2sql.knowledge.construct import sqlstruct as S
from nl2sql.knowledge.repository import KnowledgeRepository

META = {"tables": [
    {"table_id": "a.loans", "columns": [{"name": "id"}, {"name": "customer_id"}, {"name": "amount"}, {"name": "status"}, {"name": "opened_on"}], "foreign_keys": [], "primary_key": ["id"]},
    {"table_id": "a.customers", "columns": [{"name": "id"}, {"name": "region"}, {"name": "segment_code"}], "foreign_keys": [], "primary_key": ["id"]},
    {"table_id": "a.events", "columns": [{"name": "event_id"}, {"name": "loan_id"}, {"name": "score"}], "foreign_keys": [], "primary_key": ["event_id"]},
]}
FK = S.FkIndex(META)


def cols(sql):
    f = S.analyse(sql, FK)
    assert f.ok, f.error
    return f


# ------------------------------------------------------------------------------------------------------------------ the defect: output aliases are not physical columns
def test_group_by_and_order_by_alias_references_are_not_physical_columns():
    f = cols("SELECT status AS segment, COUNT(*) AS record_count FROM a.loans GROUP BY segment ORDER BY record_count DESC, segment")
    assert f.columns == {"a.loans": ["status"]}
    assert set(f.output_aliases) == {"segment", "record_count"} and f.unresolved == []


def test_a_bare_order_by_name_is_the_output_alias_even_when_an_input_column_has_the_same_name():
    f = cols("SELECT COUNT(*) AS amount FROM a.loans ORDER BY amount")
    assert f.columns == {} and f.unresolved == []


def test_an_input_column_wins_in_group_by_and_inside_order_by_expressions():
    f = cols("SELECT status AS amount, COUNT(*) AS n FROM a.loans GROUP BY amount ORDER BY n + amount")
    assert f.columns == {"a.loans": ["amount", "status"]}                         # PostgreSQL reads GROUP BY amount as the INPUT column, and an expression in ORDER BY as input columns


def test_a_window_order_by_reads_input_columns_not_aliases():
    f = cols("SELECT amount AS rank_value, ROW_NUMBER() OVER (ORDER BY amount) AS rn FROM a.loans")
    assert f.columns == {"a.loans": ["amount"]}


# ------------------------------------------------------------------------------------------------------------------ legitimate unqualified references
def test_an_unqualified_source_column_of_a_single_table_is_physical():
    assert cols("SELECT COUNT(*) FROM a.loans WHERE amount > 5 AND status = 'open'").columns == {"a.loans": ["amount", "status"]}


def test_an_unqualified_column_unique_to_one_joined_table_is_physical_and_recorded():
    f = cols("SELECT region, COUNT(*) FROM a.loans l JOIN a.customers c ON l.customer_id = c.id GROUP BY region")
    assert f.columns == {"a.customers": ["id", "region"], "a.loans": ["customer_id"]}      # `region` is not dropped just because two tables are read


def test_an_ambiguous_unqualified_column_is_reported_not_dropped():
    f = cols("SELECT id FROM a.loans l JOIN a.customers c ON l.customer_id = c.id")
    assert [u["name"] for u in f.unresolved] == ["id"] and "ambiguous" in f.unresolved[0]["reason"]


def test_an_unknown_name_and_a_star_are_reported_not_dropped():
    assert [u["name"] for u in cols("SELECT no_such_column FROM a.loans").unresolved] == ["no_such_column"]
    assert cols("SELECT l.* FROM a.loans l").unresolved and cols("SELECT l.* FROM a.loans l").unresolved[0]["name"] == "l.*"


def test_an_alias_is_not_visible_in_where_or_having():
    f = cols("SELECT amount * 2 AS twice FROM a.loans WHERE twice > 4")
    assert [u["name"] for u in f.unresolved] == ["twice"]                                          # PostgreSQL rejects this statement; it is never treated as a column


# ------------------------------------------------------------------------------------------------------------------ CTEs, subqueries, correlation
def test_cte_derived_columns_are_not_physical_and_the_lineage_is_resolved_inside_the_cte():
    f = cols("WITH m AS (SELECT status AS bucket, COUNT(*) AS n FROM a.loans GROUP BY status) SELECT bucket, n FROM m WHERE n > 3 ORDER BY n DESC")
    assert f.columns == {"a.loans": ["status"]} and f.unresolved == []
    assert f.tables == ["a.loans"]


def test_a_cte_over_two_tables_attributes_each_physical_column_to_its_own_table():
    f = cols("WITH j AS (SELECT l.id AS loan_id, region FROM a.loans l JOIN a.customers c ON c.id = l.customer_id) SELECT COUNT(DISTINCT loan_id) FROM j WHERE region = 'N'")
    assert f.columns == {"a.customers": ["id", "region"], "a.loans": ["customer_id", "id"]} and f.unresolved == []


def test_subquery_in_from_is_a_derived_source():
    f = cols("SELECT s.cnt FROM (SELECT customer_id, COUNT(*) AS cnt FROM a.loans GROUP BY customer_id) s WHERE s.cnt > 2")
    assert f.columns == {"a.loans": ["customer_id"]}


def test_a_correlated_reference_resolves_to_the_enclosing_select():
    f = cols("SELECT COUNT(*) FROM a.customers c WHERE EXISTS (SELECT 1 FROM a.loans l WHERE l.customer_id = c.id AND l.amount > 10)")
    assert f.columns == {"a.customers": ["id"], "a.loans": ["amount", "customer_id"]}
    g = cols("SELECT COUNT(*) FROM a.customers WHERE EXISTS (SELECT 1 FROM a.events e WHERE e.score > segment_code)")
    assert g.columns == {"a.customers": ["segment_code"], "a.events": ["score"]}                  # unqualified, found only in the enclosing select


def test_the_same_alias_name_in_two_scopes_does_not_leak_between_them():
    f = cols("WITH x AS (SELECT amount AS v FROM a.loans) SELECT COUNT(*) AS v FROM x ORDER BY v")
    assert f.columns == {"a.loans": ["amount"]} and f.unresolved == []


# ------------------------------------------------------------------------------------------------------------------ the shipped pack
def test_every_shipped_template_lists_only_catalogue_columns_and_none_is_an_output_alias():
    repo = KnowledgeRepository.load()
    cat = {t["table_id"]: {c["name"] for c in t["columns"]} for t in json.loads((S.__file__ and __import__("pathlib").Path(S.__file__).resolve().parents[2] / "original_db" / "data" / "catalog_metadata.json").read_text())["tables"]}
    fk = S.FkIndex(json.loads((__import__("pathlib").Path(S.__file__).resolve().parents[2] / "original_db" / "data" / "catalog_metadata.json").read_text()))
    n = 0
    for e in repo.templates():
        ex = e["executable"]
        f = S.analyse(ex["sql"], fk)
        assert f.unresolved == [], (e["id"], f.unresolved)
        for t, cs in ex["columns"].items():
            assert set(cs) <= cat[t], (e["id"], t, sorted(set(cs) - cat[t]))
            assert set(cs) == set(f.columns.get(t, [])), (e["id"], t)                              # the shipped metadata equals a fresh resolution of its own statement
        n += 1
    assert n == 66
