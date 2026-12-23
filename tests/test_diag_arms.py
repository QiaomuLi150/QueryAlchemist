import json

import pytest

from nl2sql.diag import arms as A

TABLES = [
    {"table_id": "g.donors", "columns": [{"name": "donor_id", "data_type": "integer"}, {"name": "name", "data_type": "text"}, {"name": "joined", "data_type": "date"}],
     "foreign_keys": [], "primary_key": ["donor_id"]},
    {"table_id": "g.gifts", "columns": [{"name": "gift_id", "data_type": "integer"}, {"name": "donor_id", "data_type": "integer"}, {"name": "channel", "data_type": "text"},
                                       {"name": "amount", "data_type": "numeric"}, {"name": "given_on", "data_type": "date"}],
     "foreign_keys": [{"columns": ["donor_id"], "references_table": "g.donors", "references_columns": ["donor_id"], "constraint_name": "f"}], "primary_key": ["gift_id"]},
]
ROWS = {"donors": [[1, "A", "2024-01-01"], [2, "B", "2024-02-01"]], "gifts": [[1, 1, "post", 10], [2, 1, "web", 5], [3, 2, "post", 7]]}
SAMPLES = A.samples_from_rows(TABLES, ROWS)


def script(*outs):
    it = iter(outs)
    return lambda m, s=None: next(it)


def run_ok(sql):
    return ["n"], [[2]]


def test_context_has_values_and_no_reference():
    ctx = A.render_schema(TABLES, SAMPLES)
    assert "channel: post/web" in ctx and "g.gifts" in ctx


def test_sql_safety():
    allowed = {t["table_id"] for t in TABLES}
    assert A.check_sql("SELECT COUNT(*) FROM g.gifts", allowed) is None
    assert A.check_sql("DELETE FROM g.gifts", allowed)
    assert A.check_sql("SELECT * FROM g.secret", allowed)
    assert A.check_sql("SELECT 1; SELECT 2", allowed)


def test_d0_generates_and_repairs_once():
    seen = []
    def run(sql):
        seen.append(sql)
        if len(seen) == 1:
            raise RuntimeError("syntax")
        return ["n"], [[2]]
    r = A.d0("how many post gifts?", TABLES, SAMPLES, script(json.dumps({"sql": "SELECT COUNT(gift) FROM g.gifts"}), json.dumps({"sql": "SELECT COUNT(*) FROM g.gifts WHERE channel='post'"})), run)
    assert r.status == "answer" and r.calls == 2


def test_retrieval_covers_graph_neighbours():
    keep = A.retrieve("how many gifts were given by donors named A", TABLES, SAMPLES)
    assert keep == {"g.gifts", "g.donors"}


def test_d2_typed_path_compiles_without_a_word_gate():
    plan = {"entity": "g.gifts", "output": "scalar", "measures": [{"op": "count_rows"}], "filters": [{"column": "channel", "op": "eq", "value": "POST"}]}
    r = A.d2("How many gifts came in by post?", TABLES, SAMPLES, script(json.dumps(plan)), run_ok)
    assert r.status == "answer" and r.path == "typed" and "channel = 'post'" in r.sql and r.calls == 1       # value normalised to the stored one


def test_d2_unmatched_value_is_a_material_ask_with_stored_values():
    plan = {"entity": "g.gifts", "output": "scalar", "measures": [{"op": "count_rows"}], "filters": [{"column": "channel", "op": "eq", "value": "mail"}]}
    r = A.d2("How many gifts came in by mail?", TABLES, SAMPLES, script(json.dumps(plan)), run_ok)
    assert r.status == "ask" and "post" in r.question and "web" in r.question


def test_d2_dropped_year_triggers_one_repair_then_compiles():
    bad = {"entity": "g.gifts", "output": "scalar", "measures": [{"op": "count_rows"}]}
    good = {**bad, "filters": [{"column": "given_on", "op": "gte", "value": "2026-01-01"}, {"column": "given_on", "op": "lt", "value": "2027-01-01"}]}
    r = A.d2("How many gifts were given in 2026?", TABLES, SAMPLES, script(json.dumps(bad), json.dumps(good)), run_ok)
    assert r.status == "answer" and r.calls == 2 and "2026-01-01" in r.sql


def test_d2_unknown_column_falls_back_to_verified_generation():
    bad = {"entity": "g.gifts", "output": "scalar", "measures": [{"op": "sum", "column": "nonexistent"}]}
    r = A.d2("What is the total amount?", TABLES, SAMPLES, script(json.dumps(bad), json.dumps(bad), json.dumps({"sql": "SELECT SUM(amount) FROM g.gifts"})), run_ok)
    assert r.status == "answer" and r.path == "fallback" and r.calls == 3


def test_d2_two_value_aggregate_uses_a_filter_on_one_measure():
    plan = {"entity": "g.gifts", "output": "scalar", "measures": [{"op": "sum", "column": "amount", "name": "total"}, {"op": "sum", "column": "amount", "name": "post_total", "where": [{"column": "channel", "op": "eq", "value": "post"}]}]}
    r = A.d2("Total amount, and how much of it came by post?", TABLES, SAMPLES, script(json.dumps(plan)), run_ok)
    assert r.status == "answer" and "FILTER (WHERE" in r.sql


def test_attribution_ladder():
    assert A.attribute({"D0": "wrong"}) == "model capability"
    assert A.attribute({"D0": "correct", "D1": "wrong"}, retrieval_covers_oracle=False) == "retrieval"
    assert A.attribute({"D0": "correct", "D1": "correct", "D2": "ask"}) == "planning and binding"
    assert A.attribute({"D0": "correct", "D1": "correct", "D2": "correct", "D3": "ask"}) == "semantic gates and canonical pipeline"
    assert A.attribute({"D0": "correct", "D1": "correct", "D2": "correct", "D3": "correct"}) == "none"


def test_provider_stops_propagate_out_of_every_arm():
    class Stop(RuntimeError):
        pass
    def boom(m, s=None):
        raise Stop("provider deadline")
    for arm in (A.d0, A.d1, A.d2):
        with pytest.raises(Stop):
            arm("how many gifts?", TABLES, SAMPLES, boom, run_ok)


def test_d2_unsupported_part_is_never_dropped_it_routes_to_verified_generation():
    plan = {"entity": "g.gifts", "output": "scalar", "measures": [{"op": "count_rows"}], "unsupported": ["top 3 donors by total"]}
    r = A.d2("Which 3 donors gave most?", TABLES, SAMPLES, script(json.dumps(plan), json.dumps({"sql": "SELECT donor_id FROM g.gifts GROUP BY donor_id ORDER BY SUM(amount) DESC LIMIT 3"})), run_ok)
    assert r.path == "fallback" and r.status == "answer" and any("unsupported" in i for i in r.issues) and r.calls == 2


def test_d2_numeric_tokens_cover_rounding_and_dates_but_not_a_dropped_threshold():
    base = {"entity": "g.gifts", "output": "scalar", "measures": [{"op": "avg", "column": "amount", "round_to": 2}]}
    assert A._numbers_preserved("What is the average amount, rounded to 2 decimals?", A.Analysis.model_validate(base)) == []
    assert A._numbers_preserved("How many gifts over 500?", A.Analysis.model_validate({**base, "measures": [{"op": "count_rows"}]})) == ["500"]
    dated = {**base, "filters": [{"column": "given_on", "op": "gte", "value": "2026-01-01"}]}
    assert A._numbers_preserved("amount in 2026", A.Analysis.model_validate(dated)) == []
    r = A.d2("average amount rounded to 2 places", TABLES, SAMPLES, script(json.dumps(base)), run_ok)
    assert r.status == "answer" and "ROUND(" in r.sql and r.calls == 1
