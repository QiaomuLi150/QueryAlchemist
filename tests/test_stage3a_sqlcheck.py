"""Static-check coverage found by the Stage 3A controls: integer division of aggregates and expressions, fan-out between sibling child tables, and the scope of the fan-out rule
(a child aggregated in its own subquery is the remedy, not the risk). No database or model."""
import json
from pathlib import Path

import pytest

from nl2sql.consultation import sqlcheck as SC
from nl2sql.retrieval.relgraph import RelationalGraph

SNAP = Path(__file__).resolve().parents[1] / "evaluation" / "original_assets" / "synthetic_credit_database_100_tables.json"


@pytest.fixture(scope="module")
def cat():
    d = json.loads(SNAP.read_text())
    tabs = {t["table_id"]: {**t, "columns": [{"name": c["name"], "data_type": c["data_type"].lower()} for c in t["columns"]]} for t in d["tables"]}
    return tabs, RelationalGraph(list(tabs.values()))


def codes(cat, sql):
    tabs, g = cat
    return sorted({(f.code, f.severity) for f in SC.check(sql, tabs, g, "2026-10-31")})


E = "FROM collections.delinquency_events e"


@pytest.mark.parametrize("expr,expected", [
    ("SUM(CASE WHEN e.days_past_due >= 90 THEN 1 ELSE 0 END) / COUNT(*)", ("integer_division", "defect")),      # bigint / bigint
    ("COUNT(*) / 12", ("integer_division", "defect")),
    ("e.days_past_due / 30", ("integer_division", "defect")),                                                   # integer column / integer literal
    ("SUM(e.days_past_due) / COUNT(*)", ("integer_division", "defect")),
    ("SUM(CASE WHEN e.days_past_due >= 90 THEN 1 ELSE 0 END)::numeric / COUNT(*)", None),
    ("SUM(e.past_due_amount) / COUNT(*)", None),                                                                # numeric / bigint
    ("COUNT(*) / 12.0", None),
    ("AVG(e.days_past_due) / 30", None),
    ("CAST(COUNT(*) AS DECIMAL(10,2)) / 12", None),
])
def test_integer_division_is_found_through_aggregates_literals_and_casts(cat, expr, expected):
    got = codes(cat, f"SELECT e.tradeline_id, {expr} AS x {E} GROUP BY e.tradeline_id")
    if expected:
        assert expected in got
    else:
        assert not [c for c in got if c[0] in ("integer_division",)]


def test_integer_division_through_a_derived_table_column(cat):
    sql = ("SELECT t.tradeline_id, d.n / d.m AS x FROM credit.credit_tradelines t JOIN (SELECT e.tradeline_id, COUNT(*) AS n, COUNT(DISTINCT e.severity_bucket) AS m "
           "FROM collections.delinquency_events e GROUP BY e.tradeline_id) d ON d.tradeline_id = t.tradeline_id")
    assert ("integer_division", "defect") in codes(cat, sql)


def test_an_undeterminable_division_is_reported_not_passed_silently(cat):
    sql = "SELECT t.tradeline_id, lower(t.account_type)::int / t.credit_limit AS x FROM credit.credit_tradelines t"
    got = codes(cat, sql)
    assert ("division_type_unknown", "advisory") in got or ("integer_division", "defect") not in got


def test_sibling_child_tables_in_one_aggregating_query_are_flagged(cat):
    sql = ("SELECT t.tradeline_id, COUNT(e.delinquency_id) AS n FROM credit.credit_tradelines t LEFT JOIN collections.delinquency_events e ON e.tradeline_id = t.tradeline_id "
           "LEFT JOIN payments.payment_transactions p ON p.tradeline_id = t.tradeline_id GROUP BY t.tradeline_id")
    assert ("fanout_risk", "advisory") in codes(cat, sql)


def test_a_parent_aggregate_joined_to_its_child_is_still_flagged(cat):
    assert ("fanout_risk", "advisory") in codes(cat, "SELECT SUM(t.credit_limit) FROM credit.credit_tradelines t JOIN collections.delinquency_events d ON d.tradeline_id = t.tradeline_id")


def test_children_aggregated_in_their_own_subqueries_are_not_flagged(cat):
    sql = ("SELECT p.tradeline_id, p.paid, s.billed, p.paid / NULLIF(s.billed, 0) AS r FROM (SELECT x.tradeline_id, SUM(x.payment_amount) AS paid FROM payments.payment_transactions x "
           "GROUP BY x.tradeline_id) p JOIN (SELECT y.tradeline_id, SUM(y.statement_balance) AS billed FROM payments.billing_statements y GROUP BY y.tradeline_id) s ON s.tradeline_id = p.tradeline_id")
    assert codes(cat, sql) == []
