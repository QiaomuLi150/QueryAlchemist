"""M23-R3: the three corrections after the independent M23-R2 qualification (m23r2_q_independent/REPORT.md, findings R2-Q1, R2-Q2, R2-Q3).

  R2-Q1  the filter-to-window rewrite is removed; numeric filter literals reach SQL exactly as written (no binary float anywhere on the path).
  R2-Q2  population restrictions are matched structurally (column, operator, literal text, top-level AND); no numeric implication.
  R2-Q3  "whole / completed units" no longer means floor; signed completed-magnitude is truncation (unsupported); floor and nearest only when named.

References are independent and exact: Python `decimal` with explicit arithmetic on the inserted points (no context rounding: only comparisons and
constructors, which are exact), and PostgreSQL evaluating the literal predicate itself on an exact NUMERIC column."""
import copy
from decimal import ROUND_FLOOR, Decimal

import psycopg
import pytest

from nl2sql.consultant import canonical as N
from nl2sql.consultant import requirements as R
from nl2sql.consultant import verify as V
from nl2sql.consultant.data import LendingDB
from tests.test_m22 import col, make, plan
from tests.test_m23 import REPLY, item

CASH = "name_contract_type = 'Cash loans' AND target IS NOT NULL"
POINTS = ["-91", "-90.5", "-90.00000000000000002", "-90", "-89.99999999999999999999999999999999999", "-1.00000000000000002", "-1.00000000000000001",
          "-1", "-0.99999999999999999999999999999999999", "-0.5", "0", "1", None]
EXACT = ["-0.10000000000000000000000000000000001", "-0.1", "-0.09999999999999999999999999999999999", None]


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("m23r3"), applicants=300, unlabeled=30) as d:
        with psycopg.connect(d.admin_dsn, autocommit=True) as a:
            keys = [r[0] for r in a.execute(f"SELECT sk_id_curr FROM hc.application WHERE {CASH} ORDER BY 1 LIMIT 4")]
            top = a.execute("SELECT max(sk_id_bureau) FROM hc.bureau").fetchone()[0]
            a.execute("DROP VIEW IF EXISTS hc.bureau_credit_history")
            a.execute("DROP VIEW IF EXISTS hc.applicant_history")
            a.execute("ALTER TABLE hc.bureau ALTER COLUMN days_credit TYPE numeric USING days_credit::numeric")       # an exact time column
            for i, p in enumerate(POINTS, 1):
                a.execute("INSERT INTO hc.bureau (sk_id_curr, sk_id_bureau, days_credit, credit_type) VALUES (%s, %s, %s::numeric, 'Exact time')",
                          (keys[0], top + i, p))
            a.execute("ALTER TABLE hc.application ADD COLUMN exact_fixture numeric, ADD COLUMN signed_fixture double precision")
            for k, v in zip(keys, EXACT):
                a.execute("UPDATE hc.application SET exact_fixture = %s::numeric WHERE sk_id_curr = %s", (v, k))
            for k, v in zip(keys, (-1.25, -1.5, -0.5, 1.25)):
                a.execute("UPDATE hc.application SET signed_fixture = %s WHERE sk_id_curr = %s", (v, k))
            d.keys = keys
        yield d


def q(db, sql, args=()):
    with psycopg.connect(db.reader_dsn) as pg:
        return pg.execute(sql, args).fetchall()


def submitted(db, path, p, prompt, checks=()):
    c, s = make(db, path, operators=True)
    s.actions.append({"action": "plan", "plan": copy.deepcopy(p)})
    s.checks.append(list(checks))
    s.actions.extend(copy.deepcopy([REPLY] * 4))
    c.send(prompt)
    return c, s


def published(c):
    ds = c.ws.get("dataset")
    return {r[0]: r[-1] for r in ds["rows"]} if ds else {}


def decimal_holds(value: str | None, op: str, literal: str) -> bool:
    """SQL three-valued comparison on exact decimals, evaluated in Python (NULL never qualifies)."""
    if value is None:
        return False
    a, b = Decimal(value), Decimal(literal)
    return {">": a > b, ">=": a >= b, "<": a < b, "<=": a <= b, "=": a == b, "!=": a != b}[op]


# ------------------------------------------------------------------ R2-Q1: exact temporal bounds
BOUNDS = [
    [(">=", "-90"), ("<=", "-1.00000000000000001")],                                 # R2-Q1: published 3 (BETWEEN -90 AND -1)
    [(">", "-90.00000000000000001"), ("<", "-1")],
    [(">=", "-89.99999999999999999999999999999999999"), ("<=", "-0.99999999999999999999999999999999999")],
    [(">=", "-90"), ("<=", "-1")],
    [(">", "-91"), ("<", "0")],
    [(">=", "-90")],
    [(">", "-90.5"), ("<=", "-1.00000000000000002")],
]


@pytest.mark.parametrize("bounds", BOUNDS)
def test_r2q1_a_period_is_computed_exactly_as_written(db, tmp_path, bounds):
    flt = [{"column": "hc.bureau.credit_type", "op": "=", "values": ["Exact time"]}] + \
          [{"column": "hc.bureau.days_credit", "op": o, "values": [v]} for o, v in bounds]
    p = plan(population_filter=CASH, columns=[col("n", "records in the stated period", "hc.bureau.sk_id_bureau", aggregation="count", filters=flt,
                                                  when_no_rows="zero")])
    c, _ = submitted(db, tmp_path, p, "count the records in the stated period")
    assert c.ws.plan["columns"][0]["window"] is None and c.ws.plan["columns"][0]["filters"] == flt       # kept exactly as written
    assert c.generate_sql()["action"] == "extract" and c.approve(c.run().run_id)["action"] == "published"
    for o, v in bounds:
        assert f"days_credit {o} {v}" in c.ws.get("sql")["sql"]                    # the literal reaches SQL as written
    want_decimal = sum(all(decimal_holds(p_, o, v) for o, v in bounds) for p_ in POINTS)
    where = " AND ".join(f"days_credit {o} {v}" for o, v in bounds)
    want_pg = q(db, f"SELECT count(*) FROM hc.bureau WHERE credit_type = 'Exact time' AND {where}")[0][0]
    assert int(published(c)[db.keys[0]]) == want_decimal == want_pg


def test_r2q1_numeric_literals_are_rendered_verbatim_and_validated(db):
    c, _ = make(db, db.pgdata.parent / "w-r3-render")
    base = {"name": "n", "sources": ["hc.bureau.sk_id_bureau"], "aggregation": "count", "window": None}
    for literal in ("-1.00000000000000001", "-0.10000000000000000000000000000000001", "90", "1e2", "-.5"):
        sql = V.conditions({**base, "filters": [{"column": "hc.bureau.days_credit", "op": "<=", "values": [literal]}]}, c.disc)
        assert sql == [f"x.days_credit <= {literal}"]
    for bad in ("nan", "inf", "-Infinity", "1; SELECT 1", "0x10", "1 OR TRUE", ""):
        assert "not a plain decimal number" in V.reason({**base, "filters": [{"column": "hc.bureau.days_credit", "op": "<=", "values": [bad]}]}, c.disc)


def test_r2q1_no_canonical_rewrite_touches_a_literal(db):
    c, _ = make(db, db.pgdata.parent / "w-r3-canon")
    for bounds in BOUNDS:
        flt = [{"column": "hc.bureau.days_credit", "op": o, "values": [v]} for o, v in bounds]
        out, notes = N.column({"name": "n", "sources": ["hc.bureau.sk_id_curr", "hc.bureau.days_credit"], "aggregation": "count", "combine": "none",
                               "window": None, "filters": copy.deepcopy(flt)}, c.disc, "hc.application")
        assert out["filters"] == flt and out["window"] is None


@pytest.mark.parametrize("bounds,stated,gap", [
    ([(">=", "-90"), ("<=", "-1")], "90", None),
    ([(">=", "-90"), ("<=", "-1.00000000000000001")], "90", "not a whole number"),             # R2-Q1: was read as -1 through a float
    ([(">=", "-90.00000000000000001"), ("<=", "-1")], "90", "not a whole number"),
    ([(">=", "-365"), ("<=", "-1")], "90", "last 90 days"),
    ([(">=", "-90"), ("<=", "-1")], "90.5", None),                                              # a fractional stated length is not compared
])
def test_r2q1_the_requirement_check_reads_period_bounds_exactly(bounds, stated, gap):
    c = {"name": "n", "sources": ["hc.bureau.sk_id_bureau"], "aggregation": "count", "window": None,
         "filters": [{"column": "hc.bureau.days_credit", "op": o, "values": [v]} for o, v in bounds]}
    out = R.contradictions([{"column": "n", "field": "window_days", "value": stated, "condition_column": "", "op": ""}], {"columns": [c]})
    assert (out == []) if gap is None else (len(out) == 1 and gap in out[0])


# ------------------------------------------------------------------ R2-Q2: structural population restrictions
def implied(flt, on, op, value):
    return R._in_population(on, op, value, {"population_filter": flt})


@pytest.mark.parametrize("flt,op,value,expect", [
    ("exact_fixture >= -0.10000000000000000000000000000000001", ">=", "-0.1", False),          # R2-Q2: resolved by rounded Decimal negation
    ("exact_fixture >= -0.1", ">=", "-0.1", True),
    ("-0.1 <= exact_fixture", ">=", "-0.1", True),                                              # the same predicate written the other way round
    ("exact_fixture > -0.1", ">=", "-0.1", False),                                              # stronger, but not the stated predicate: unresolved
    ("exact_fixture >= -0.10", ">=", "-0.1", False),                                            # equal number, different spelling: unresolved
    ("exact_fixture >= -0.1 AND target IS NOT NULL", ">=", "-0.1", True),
    ("exact_fixture >= -0.1 OR target IS NOT NULL", ">=", "-0.1", False),
    ("NOT (exact_fixture < -0.1)", ">=", "-0.1", False),
    ("\"EXACT_FIXTURE\" >= -0.1", ">=", "-0.1", False),                                         # a quoted identifier is another column
    ("exact_fixture = -0.1", "=", "-0.1", True),
    ("exact_fixture IN (-0.1)", "=", "-0.1", True),
    ("exact_fixture IN (-0.1, 0)", "=", "-0.1", False),
    ("exact_fixture NOT IN (-0.1, 0)", "!=", "-0.1", True),
    ("exact_fixture <> -0.1", "!=", "-0.1", True),
    ("exact_fixture = 0", "!=", "-0.1", False),
])
def test_r2q2_only_the_stated_predicate_establishes_a_restriction(flt, op, value, expect):
    assert implied(flt, "exact_fixture", op, value) is expect


def test_r2q2_rejected_cases_have_exact_counterexamples(db):
    """Each refused 'stronger implies weaker' step is exactly where rounding hid a difference: arbitrary-precision references agree with PostgreSQL."""
    w, v = Decimal("-0.10000000000000000000000000000000001"), Decimal("-0.1")
    assert w < v                                                                    # exact: the population bound is WEAKER than the requirement
    assert q(db, "SELECT count(*) FROM hc.application WHERE exact_fixture >= -0.10000000000000000000000000000000001 AND NOT exact_fixture >= -0.1")[0][0] == 1


def test_r2q2_a_column_filter_listing_several_values_does_not_state_one(db):
    c = {"name": "n", "sources": ["hc.bureau.sk_id_bureau"], "aggregation": "count", "window": None,
         "filters": [{"column": "hc.bureau.credit_active", "op": "in", "values": ["Active", "Closed"]}]}
    bind = {"column": "n", "field": "record_condition", "value": "Active", "condition_column": "hc.bureau.credit_active", "op": "="}
    assert R.contradictions([bind], {"columns": [c], "grain": "applicant"}) == ["you stated which records count; n does not apply that condition"]
    single = {**c, "filters": [{"column": "hc.bureau.credit_active", "op": "in", "values": ["Active"]}]}
    assert R.contradictions([bind], {"columns": [single], "grain": "applicant"}) == []
    excluded = {**c, "filters": [{"column": "hc.bureau.credit_active", "op": "not_in", "values": ["Closed", "Sold"]}]}
    assert R.contradictions([{**bind, "value": "Closed", "op": "!="}], {"columns": [excluded], "grain": "applicant"}) == []


SIGNED = col("signed_units", "recorded signed value", "hc.application.signed_fixture", aggregation="none")


def restriction(value):
    quote = f"Keep only values of exact_fixture greater than or equal to {value}"
    return quote, item(quote, ["column:signed_units"], binds=[{"column": "signed_units", "field": "record_condition", "value": value,
                                                                "condition_column": "hc.application.exact_fixture", "op": ">="}])


@pytest.mark.parametrize("population,blocked", [
    ("exact_fixture >= -0.10000000000000000000000000000000001", True),             # R2-Q2: published the row at -0.10000000000000000000000000000000001
    ("exact_fixture >= -0.1", False),
])
def test_r2q2_end_to_end_only_the_stated_restriction_publishes(db, tmp_path, population, blocked):
    quote, req = restriction("-0.1")
    p = plan(approach_type="descriptive", target="", include_unknown_outcomes=True, population_filter=population, columns=[SIGNED])
    c, _ = submitted(db, tmp_path, p, quote, [req])
    out = c.generate_sql()
    if blocked:
        assert out["action"] == "incomplete" and c.run() is None and not c.ws.get("dataset")
        return
    assert out["action"] == "extract" and c.approve(c.run().run_id)["action"] == "published"
    want = {k for k, v in q(db, "SELECT sk_id_curr, exact_fixture::text FROM hc.application") if v is not None and Decimal(v) >= Decimal("-0.1")}
    assert set(published(c)) == want and db.keys[0] not in want


# ------------------------------------------------------------------ R2-Q3: rounding words
@pytest.mark.parametrize("text,mode", [
    ("Return the signed number of completed whole years. Count completed years in the magnitude and reapply the original sign.", "toward_zero"),  # R2-Q3
    ("whole years of the absolute value, keeping the sign", "toward_zero"),
    ("Return the signed value in whole years", "unclear"),
    ("age in whole years", "unclear"),
    ("completed months", "unclear"),
    ("full years", "unclear"),
    ("round down to the nearest whole number", "unclear"),                           # two modes named
    ("Floor the signed years to the lower integer", "down"),
    ("round down", "down"),
    ("rounded to the nearest whole year", "nearest"),
    ("Truncate the signed years toward zero", "toward_zero"),
    ("keep the decimals", "none"),
])
def test_r2q3_rounding_words(text, mode):
    assert R.rounding_wanted(text)[0] == mode


FLOOR = col("signed_units", "recorded signed value in years", "hc.application.signed_fixture", aggregation="none", rounding="down")


@pytest.mark.parametrize("said,outcome", [
    ("Return the signed number of completed whole years. Count completed years in the magnitude and reapply the original sign.", "unsupported"),  # R2-Q3: -2
    ("Return the signed value in whole years", "unresolved"),                        # ambiguous: the user is asked
    ("Floor the signed years to the lower integer", "published"),
])
def test_r2q3_end_to_end_only_named_floor_publishes_floor(db, tmp_path, said, outcome):
    c, _ = submitted(db, tmp_path, plan(population_filter=CASH, columns=[FLOOR]), said, [item(said, ["column:signed_units"])])
    out = c.generate_sql()
    if outcome != "published":
        assert out["action"] == "incomplete" and c.run() is None and not c.ws.get("dataset")
        assert c.ws.requirements["items"][0]["status"] == outcome
        return
    assert out["action"] == "extract" and c.approve(c.run().run_id)["action"] == "published"
    want = {k: None if v is None else int(Decimal.from_float(v).to_integral_value(rounding=ROUND_FLOOR))
            for k, v in q(db, f"SELECT sk_id_curr, signed_fixture FROM hc.application WHERE {CASH}")}
    got = published(c)
    assert got == want and [got[k] for k in db.keys] == [-2, -2, -1, 1]
