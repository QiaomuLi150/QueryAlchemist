"""M23-R1: the four corrections after the independent M23 qualification (m23_q_independent/REPORT.md, findings M23-Q1..Q4).

References are independent: plain PostgreSQL statements written here, and exact decimal arithmetic (Python `decimal`) for rounding."""
import copy
import math
from decimal import ROUND_FLOOR, Decimal
from unittest.mock import patch

import psycopg
import pytest
import sqlglot

from nl2sql.consultant import canonical as N
from nl2sql.consultant import compile as K
from nl2sql.consultant import requirements as R
from nl2sql.consultant.data import LendingDB
from tests.test_m22 import col, make, plan
from tests.test_m23 import REPLY, item

CASH = "name_contract_type = 'Cash loans' AND target IS NOT NULL"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("m23r1"), applicants=300, unlabeled=30) as d:
        with psycopg.connect(d.admin_dsn, autocommit=True) as a:
            key = a.execute(f"SELECT min(sk_id_curr) FROM hc.application WHERE {CASH}").fetchone()[0]
            top = a.execute("SELECT max(sk_id_bureau) FROM hc.bureau").fetchone()[0]
            a.execute("INSERT INTO hc.bureau (sk_id_curr, sk_id_bureau, days_credit, amt_credit_sum, amt_credit_sum_debt, credit_active) VALUES "
                      "(%s, %s, -30, 42000, 13, 'Active'), (%s, %s, -30, 12000, NULL, 'Active')", (key, top + 1, key, top + 2))
            a.execute("ALTER TABLE hc.application ADD COLUMN signed_fixture double precision")
            d.key = key
        yield d


def q(db, sql, args=()):
    with psycopg.connect(db.reader_dsn) as pg:
        return pg.execute(sql, args).fetchall()


def submitted(db, path, p, prompt, checks=(), operators=True):
    c, s = make(db, path, operators=operators)
    s.actions.append({"action": "plan", "plan": copy.deepcopy(p)})
    s.checks.append(list(checks))
    s.actions.extend(copy.deepcopy([REPLY] * 4))
    c.send(prompt)
    return c, s


def published(c):
    ds = c.ws.get("dataset")
    return {r[0]: r[-1] for r in ds["rows"]} if ds else {}


def built(c):
    out = c.generate_sql()
    if out["action"] == "extract":
        return c.approve(c.run().run_id)["action"]
    return out["action"]


# ------------------------------------------------------------------ P0-A: conservative canonical form
def test_q1_a_measured_column_that_is_also_filtered_is_never_replaced(db, tmp_path):
    """M23-Q1: sum of amt_credit_sum over 1000, sources [amt_credit_sum, amt_credit_sum_debt]: M23 published the DEBT (79,529 instead of 337,600)."""
    flt = [{"column": "hc.bureau.amt_credit_sum", "op": ">", "values": ["1000"]}]
    dual = col("credit_total", "sum of the credit amount over 1000", "hc.bureau.amt_credit_sum", "hc.bureau.amt_credit_sum_debt", aggregation="sum",
               filters=flt, when_no_rows="null")
    c, s = submitted(db, tmp_path, plan(population_filter=CASH, columns=[dual]), "sum the credit amount itself over 1000")
    assert c.ws.plan["columns"][0]["sources"] == ["hc.bureau.amt_credit_sum", "hc.bureau.amt_credit_sum_debt"]       # kept as written
    assert "which ONE column is measured" in c.ws.messages[-1]["text"]
    calls = len(s.seen)
    assert c.generate_sql()["action"] == "unsupported_definition" and len(s.seen) == calls and c.run() is None


def test_q1_the_single_source_filtered_aggregate_equals_postgres(db, tmp_path):
    flt = [{"column": "hc.bureau.amt_credit_sum", "op": ">", "values": ["1000"]}]
    one = col("credit_total", "sum of the credit amount over 1000", "hc.bureau.amt_credit_sum", aggregation="sum", filters=flt, when_no_rows="null")
    c, _ = submitted(db, tmp_path, plan(population_filter=CASH, columns=[one]), "sum the credit amount itself over 1000")
    assert built(c) == "published"
    want = dict(q(db, f"SELECT a.sk_id_curr, (SELECT sum(b.amt_credit_sum) FROM hc.bureau b WHERE b.sk_id_curr = a.sk_id_curr AND b.amt_credit_sum > 1000) "
                      f"FROM hc.application a WHERE {CASH}"))
    got = published(c)
    assert got.keys() == want.keys() and all((got[k] is None and want[k] is None) or math.isclose(float(got[k]), float(want[k])) for k in want)
    assert float(got[db.key]) == 337600.0 or float(got[db.key]) == float(want[db.key])


@pytest.mark.parametrize("sources,agg,filters,kept", [
    (["hc.bureau.credit_type", "hc.bureau.credit_active"], "count_distinct", [("hc.bureau.credit_active", "!=", "Closed")], True),     # two candidate operands
    (["hc.bureau.amt_credit_sum", "hc.bureau.credit_active"], "count", [("hc.bureau.credit_active", "=", "Active")], True),            # records or non-empty values?
    (["hc.bureau.sk_id_curr", "hc.bureau.credit_active"], "count", [("hc.bureau.credit_active", "=", "Active")], False),                # every counted record has both
    (["hc.bureau.amt_credit_sum", "hc.bureau.sk_id_bureau"], "mean", [], True),                                                        # M23-R2: a key may be measured
    (["hc.bureau.amt_credit_sum", "hc.bureau.days_credit"], "mean", [("hc.bureau.days_credit", ">=", "-90")], True),                   # days may be measured
])
def test_q1_only_unambiguous_roles_are_reduced(db, sources, agg, filters, kept):
    c, _ = make(db, db.pgdata.parent / "w-roles")
    column = {"name": "m", "sources": sources, "aggregation": agg, "combine": "none", "window": None,
              "filters": [{"column": a, "op": o, "values": [v]} for a, o, v in filters]}
    r = N.sources_reduced(column, c.disc, "hc.application")
    assert (r is None) == kept


def test_q1_equivalent_period_shapes_give_the_postgres_count(db, tmp_path):
    window = col("n", "open credits in the 90 days before", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero",
                 filters=[{"column": "hc.bureau.credit_active", "op": "!=", "values": ["Closed"]}],
                 window={"column": "hc.bureau.days_credit", "last": 90, "include_application": False})
    bounds = {**copy.deepcopy(window), "window": None, "sources": ["hc.bureau.sk_id_curr", "hc.bureau.days_credit", "hc.bureau.credit_active"],
              "filters": window["filters"] + [{"column": "hc.bureau.days_credit", "op": ">", "values": ["-91"]}, {"column": "hc.bureau.days_credit", "op": "<=", "values": ["-1"]}]}
    want = dict(q(db, f"SELECT a.sk_id_curr, (SELECT count(*) FROM hc.bureau b WHERE b.sk_id_curr = a.sk_id_curr AND b.credit_active <> 'Closed' "
                      f"AND b.days_credit BETWEEN -90 AND -1) FROM hc.application a WHERE {CASH}"))
    for i, shape in enumerate((window, bounds)):
        c, _ = submitted(db, tmp_path / str(i), plan(population_filter=CASH, columns=[shape]), "open credits in the 90 days before the application")
        assert built(c) == "published"
        assert {k: int(v) for k, v in published(c).items()} == {k: int(v) for k, v in want.items()}


# ------------------------------------------------------------------ P0-B: population restrictions are proved, not matched
def implied(flt, on="name_contract_type", op="=", value="Cash loans"):
    return R._in_population(on, op, value, {"population_filter": flt})


@pytest.mark.parametrize("flt,expect", [
    ("name_contract_type = 'Cash loans'", True),
    ("target IS NOT NULL AND name_contract_type = 'Cash loans'", True),
    ("(target IS NOT NULL AND (name_contract_type = 'Cash loans'))", True),
    ("target IS NOT NULL AND (name_contract_type = 'Cash loans' OR code_gender = 'F')", False),        # M23-Q2
    ("name_contract_type = 'Cash loans' OR name_contract_type IS NULL", False),
    ("NOT (name_contract_type = 'Cash loans')", False),
    ("NOT (name_contract_type <> 'Cash loans')", False),                                              # not proved by the supported rules: open, never assumed
    ("name_contract_type IN ('Cash loans')", True),
    ("name_contract_type IN ('Cash loans', 'Revolving loans')", False),
    ("CASE WHEN target = 1 THEN name_contract_type = 'Cash loans' ELSE TRUE END", False),
    ("sk_id_curr IN (SELECT sk_id_curr FROM hc.application WHERE name_contract_type = 'Cash loans')", False),
    ("name_contract_type = 'Cash loans' AND (", False),                                               # unreadable
])
def test_q2_only_a_top_level_conjunct_proves_a_population_requirement(flt, expect):
    assert implied(flt) is expect


def test_q2_supported_implications_for_negation_and_bounds():
    assert implied("name_contract_type = 'Revolving loans'", op="!=") is False        # M23-R2: no rule infers that two literals differ
    assert implied("name_contract_type NOT IN ('Cash loans', 'x')", op="!=") is True
    assert implied("name_contract_type = 'Cash loans' OR code_gender = 'F'", op="!=", value="Revolving loans") is False
    assert implied("amt_income_total > 50000", on="amt_income_total", op=">", value="40000") is False        # M23-R3: no bound arithmetic
    assert implied("amt_income_total > 40000", on="amt_income_total", op=">", value="40000") is True
    assert implied("amt_income_total > 30000", on="amt_income_total", op=">", value="40000") is False
    assert implied("amt_income_total >= 40000", on="amt_income_total", op=">", value="40000") is False


REQUIRE_CASH = item("Cash loans only", ["column:income"], binds=[{"column": "income", "field": "record_condition", "value": "Cash loans",
                                                                    "condition_column": "hc.application.name_contract_type", "op": "="}])
INCOME = col("income", "recorded income", "hc.application.amt_income_total", aggregation="none")


@pytest.mark.parametrize("flt,blocked", [("target IS NOT NULL AND name_contract_type = 'Cash loans'", False),
                                         ("target IS NOT NULL AND (name_contract_type = 'Cash loans' OR code_gender = 'F')", True),
                                         ("target IS NOT NULL", True)])
def test_q2_end_to_end_a_disjunctive_population_is_blocked(db, tmp_path, flt, blocked):
    c, _ = submitted(db, tmp_path, plan(population_filter=flt, columns=[INCOME]), "Build an income dataset for applicants with Cash loans only.", [REQUIRE_CASH])
    out = built(c)
    assert (out == "incomplete") is blocked
    if not blocked:
        bad = {r[0] for r in q(db, "SELECT sk_id_curr FROM hc.application WHERE name_contract_type <> 'Cash loans'")}
        assert out == "published" and not (published(c).keys() & bad)


def test_q2_the_conjunctive_delivery_is_invariant_to_excluded_rows(db, tmp_path):
    flt = "target IS NOT NULL AND name_contract_type = 'Cash loans'"
    outsider = q(db, "SELECT min(sk_id_curr) FROM hc.application WHERE name_contract_type <> 'Cash loans'")[0][0]
    results = []
    for i, gender in enumerate(("F", "M")):
        with psycopg.connect(db.admin_dsn, autocommit=True) as a:
            a.execute("UPDATE hc.application SET code_gender = %s, amt_income_total = amt_income_total + 1 WHERE sk_id_curr = %s", (gender, outsider))
        c, _ = submitted(db, tmp_path / str(i), plan(population_filter=flt, columns=[INCOME]), "Build an income dataset for applicants with Cash loans only.",
                         [REQUIRE_CASH])
        assert built(c) == "published"
        results.append(published(c))
    assert results[0] == results[1] and outsider not in results[0]


# ------------------------------------------------------------------ P0-C: model-written dataset SQL only with explicit opt-in
def _compile_fault(c):
    return patch.object(K, "compile_plan", side_effect=ValueError("offline compiler fault"))


def _refuse_compiled(c):
    original, sql = c.engine.validate_sql, K.compile_plan(c.ws.plan, c.disc)
    return patch.object(c.engine, "validate_sql", side_effect=lambda x: "offline refusal" if x == sql else original(x))


@pytest.mark.parametrize("fault", [_compile_fault, _refuse_compiled])
def test_q3_a_compiler_failure_fails_closed_without_a_model_call(db, tmp_path, fault):
    c, s = submitted(db, tmp_path, plan(population_filter=CASH, columns=[INCOME]), "income for cash-loan applicants with a known outcome")
    s.sql.append("SELECT sk_id_curr, target, amt_income_total AS income FROM hc.application WHERE " + CASH)
    calls = len(s.seen)
    with fault(c):
        out = c.generate_sql()
    assert out["action"] == "operators_failed" and len(s.seen) == calls and c.run() is None             # M23-Q3: one model call and an approval
    text = c.ws.messages[-1]["text"]
    assert "no model wrote SQL" in text and "experimental" in text and "What you can do" in text
    with fault(c):
        assert c.use_model_sql()["action"] == "extract"                                                  # the explicit opt-in still works
    assert len(s.seen) == calls + 1 and c.ws.get("sql")["experimental"] is True


def test_q3_the_model_boundary_refuses_without_opt_in(db, tmp_path):
    c, s = make(db, tmp_path, operators=True)
    from nl2sql.consultant.service import OperatorsUnavailable
    with pytest.raises(OperatorsUnavailable):
        c._model_dataset_sql("any request", "", experimental=False)
    assert s.seen == []


def test_q3_retrying_a_model_statement_needs_its_opt_in(db, tmp_path):
    c, s = submitted(db, tmp_path, plan(population_filter=CASH, columns=[INCOME]), "income")
    s.sql.append("SELECT sk_id_curr, target, amt_income_total AS income FROM hc.application WHERE " + CASH)
    with _compile_fault(c):
        c.use_model_sql()
    run = c.run()
    c.ws.get("sql")["experimental"] = False                                                              # an artifact without the opt-in
    calls = len(s.seen)
    assert c.retry_sql(run.run_id)["action"] == "refused" and len(s.seen) == calls


def test_q3_a_failed_direct_lookup_can_still_be_retried(db, tmp_path):
    """A source lookup is model-written by design (not dataset SQL): its retry is not gated by the experimental opt-in (found by the R2 direct-execution replay)."""
    from nl2sql.qa.engine import ExecutionFailed
    from tests.test_m22 import ask
    c, s = make(db, tmp_path, operators=True)
    s.actions.append(ask("How many applicants are there?", "all_data"))
    s.sql.append("SELECT count(*) AS n FROM hc.application")
    c.send("How many applicants are there?")
    run = c.lookup_run()
    with patch.object(c.engine, "execute", side_effect=ExecutionFailed("timeout", "offline timeout")):
        assert c.approve(run.run_id)["action"] == "failed"
    s.sql.append("SELECT count(*) AS n FROM hc.application")
    assert c.retry_sql(run.run_id)["action"] == "retried" and c.lookup_run().run_id != run.run_id


def test_q3_the_governed_mode_is_unchanged(db, tmp_path):
    c, s = submitted(db, tmp_path, plan(population_filter=CASH, columns=[INCOME]), "income", operators=False)
    s.sql.append("SELECT sk_id_curr, target, amt_income_total AS income FROM hc.application WHERE " + CASH)
    assert c.generate_sql()["action"] == "extract" and c.ws.get("sql")["computation"] == "model_sql"


# ------------------------------------------------------------------ P0-D: rounding contract and exact computation
VALUES = [-2.5, -1.51, -1.5, -1.49, -0.5, math.nextafter(-0.5, 0), 0.0, math.nextafter(0.5, 0), 0.5, math.nextafter(0.5, 1), 1.5, 2.5,
          math.nextafter(2.5, 0), 1e15 + 0.5, None]


def exact(v, mode):
    if v is None:
        return None
    d = Decimal.from_float(v) + (Decimal("0.5") if mode == "nearest" else Decimal(0))
    return int(d.to_integral_value(rounding=ROUND_FLOOR))


@pytest.mark.parametrize("mode", ["down", "nearest"])
def test_q4_rounding_equals_the_exact_decimal_reference(db, tmp_path, mode):
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        ids = [r[0] for r in a.execute(f"SELECT sk_id_curr FROM hc.application WHERE {CASH} ORDER BY 1 LIMIT %s", (len(VALUES),))]
        for k, v in zip(ids, VALUES):
            a.execute("UPDATE hc.application SET signed_fixture = %s WHERE sk_id_curr = %s", (v, k))
    p = plan(population_filter=CASH, columns=[col("signed_units", "signed value", "hc.application.signed_fixture", aggregation="none", rounding=mode)])
    c, _ = submitted(db, tmp_path, p, "a signed value dataset")
    assert built(c) == "published"
    got = published(c)
    for k, v in zip(ids, VALUES):
        assert (got[k] is None and v is None) or got[k] == exact(v, mode), (v, got[k], exact(v, mode))


@pytest.mark.parametrize("said,plan_mode,verdict", [
    ("Keep the value as recorded, not rounded", None, None),                     # M23-Q4: was "you asked for rounded"
    ("Keep the value as recorded, not rounded", "down", "not_implemented"),
    ("keep the decimals", "nearest", "not_implemented"),
    ("Round to the nearest whole number", "down", "not_implemented"),           # M23-Q4: was accepted
    ("Round to the nearest whole number", "nearest", None),
    ("age rounded to the nearest whole year", "nearest", None),
    ("age in whole years", "down", "not_implemented"),                          # M23-R3: whole units do not say floor (signed values)
    ("age in whole years", "nearest", "not_implemented"),
    ("age in whole years", None, "not_implemented"),
    ("rounded", "down", "not_implemented"),                                     # mode not said: the user is asked
    ("as a whole number", None, "not_implemented"),
    ("round it up", "down", "unsupported"),
    ("the recorded income", None, None),
])
def test_q4_rounding_requests_are_read_by_mode_and_polarity(said, plan_mode, verdict):
    column = {"name": "v", "sources": ["hc.application.signed_fixture"], "aggregation": "none", **({"rounding": plan_mode} if plan_mode else {})}
    gap = R.rounding_gap({"quote": said, "elements": ["column:v"]}, {"columns": [column]})
    assert (gap[0] if gap else None) == verdict, gap
