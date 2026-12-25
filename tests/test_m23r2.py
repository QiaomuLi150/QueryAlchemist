"""M23-R2: the three corrections after the independent M23-R1 qualification (m23r1_q_independent/REPORT.md, findings R1-Q1, R1-Q2, R1-Q4).

  R1-Q1  no measured operand is chosen: a multi-source aggregate is kept and the user asked, except a plain count whose every source provably has a value;
         canonical rewrites are kept only where the SQL is the same predicate for every value the column type admits.
  R1-Q2  no implication from two literals being spelled differently; numeric bounds compared exactly, from unquoted literals only.
  R1-Q4  truncation toward zero is its own (unsupported) mode, never floor.

References are independent: plain PostgreSQL statements written here, and exact decimal arithmetic (Python `decimal`)."""
import copy
import math
from decimal import ROUND_DOWN, ROUND_FLOOR, Decimal

import psycopg
import pytest

from nl2sql.consultant import canonical as N
from nl2sql.consultant import compile as K
from nl2sql.consultant import consultant as C
from nl2sql.consultant import requirements as R
from nl2sql.consultant.data import LendingDB
from tests.test_m22 import col, make, plan
from tests.test_m23 import REPLY, item

CASH = "name_contract_type = 'Cash loans' AND target IS NOT NULL"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("m23r2"), applicants=300, unlabeled=30) as d:
        with psycopg.connect(d.admin_dsn, autocommit=True) as a:
            key = a.execute(f"SELECT min(sk_id_curr) FROM hc.application WHERE {CASH}").fetchone()[0]
            top = a.execute("SELECT max(sk_id_bureau) FROM hc.bureau").fetchone()[0]
            # a record with an empty amount, and one dated half a day before the application (days_credit is double precision)
            a.execute("INSERT INTO hc.bureau (sk_id_curr, sk_id_bureau, days_credit, credit_type, credit_active, amt_credit_sum) VALUES "
                      "(%s, %s, -30, 'Credit card', 'Active', 42), (%s, %s, -40, 'Credit card', 'Active', NULL), (%s, %s, -0.5, 'Consumer credit', 'Active', 7)",
                      (key, top + 1, key, top + 2, key, top + 3))
            a.execute("ALTER TABLE hc.application ADD COLUMN signed_fixture double precision")
            a.execute("UPDATE hc.application SET signed_fixture = -1.25, amt_income_total = 54321 WHERE sk_id_curr = %s", (key,))
            d.key = key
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


def per_applicant(db, expr, where="TRUE"):
    """The independent reference: one value per population member, from a correlated PostgreSQL subquery over hc.bureau."""
    return dict(q(db, f"SELECT a.sk_id_curr, (SELECT {expr} FROM hc.bureau b WHERE b.sk_id_curr = a.sk_id_curr AND ({where})) FROM hc.application a WHERE {CASH}"))


def same(got, want, zero_when_empty=False):
    assert got.keys() == want.keys()
    for k, w in want.items():
        g = got[k]
        if w is None and zero_when_empty:
            w = 0
        assert (g is None and w is None) or (g is not None and w is not None and math.isclose(float(g), float(w))), (k, g, w)


# ------------------------------------------------------------------ R1-Q1: explicit measured operands only
MEASURES = {                       # aggregation, the measured source, its PostgreSQL reference
    "sum": ("hc.bureau.sk_id_bureau", "sum(b.sk_id_bureau)"),
    "count_distinct": ("hc.bureau.sk_id_bureau", "count(DISTINCT b.sk_id_bureau)"),
    "mean": ("hc.bureau.amt_credit_sum", "avg(b.amt_credit_sum)"),
    "max": ("hc.bureau.days_credit", "max(b.days_credit)"),
    "count": ("hc.bureau.amt_credit_sum", "count(b.amt_credit_sum)"),              # non-empty values: a nullable field
}


@pytest.mark.parametrize("agg", list(MEASURES))
def test_q1_a_single_explicit_operand_is_measured_exactly(db, tmp_path, agg):
    """Measured identifiers (sum, distinct count of the key), a nullable field (count of non-empty amounts), aggregate operands: equal to PostgreSQL."""
    source, ref = MEASURES[agg]
    zero = agg.startswith("count")
    p = plan(population_filter=CASH, columns=[col("m", f"{agg} of {source}", source, aggregation=agg, when_no_rows="zero" if zero else "null")])
    c, _ = submitted(db, tmp_path, p, f"the {agg} of {source} per applicant")
    assert c.generate_sql()["action"] == "extract" and c.approve(c.run().run_id)["action"] == "published"
    same(published(c), per_applicant(db, ref), zero_when_empty=zero)
    if agg == "count":
        assert published(c)[db.key] != per_applicant(db, "count(*)")[db.key]      # the empty amount is not counted: count of values, not of records


@pytest.mark.parametrize("agg,sources", [
    ("sum", ["hc.bureau.sk_id_bureau", "hc.bureau.amt_credit_sum"]),               # R1-Q1: published the credit amount (283,642) for the key sum
    ("count_distinct", ["hc.bureau.sk_id_bureau", "hc.bureau.credit_type"]),       # R1-Q1: published 2 distinct types for 4 distinct records
    ("mean", ["hc.bureau.amt_credit_sum", "hc.bureau.sk_id_curr"]),                # the applicant key is a possible operand as well
    ("sum", ["hc.bureau.amt_credit_sum", "hc.bureau.days_credit"]),                # dual role: days_credit is filtered AND may be measured
    ("count", ["hc.bureau.amt_credit_sum", "hc.bureau.sk_id_bureau"]),             # count of values or of records? amt_credit_sum may be empty
])
def test_q1_an_ambiguous_operand_is_asked_for_before_building(db, tmp_path, agg, sources):
    flt = [{"column": "hc.bureau.days_credit", "op": ">=", "values": ["-400"]}]
    p = plan(population_filter=CASH, columns=[col("m", f"{agg} per applicant", *sources, aggregation=agg, filters=flt,
                                                  when_no_rows="zero" if agg.startswith("count") else "null")])
    c, s = submitted(db, tmp_path, p, f"the {agg} per applicant")
    assert c.ws.plan["columns"][0]["sources"] == sources                           # kept exactly as written
    assert "which ONE column is measured" in c.ws.messages[-1]["text"]
    calls = len(s.seen)
    assert c.generate_sql()["action"] == "unsupported_definition" and len(s.seen) == calls and c.run() is None


def test_q1_a_record_count_whose_sources_all_have_values_is_the_count_of_records(db, tmp_path):
    flt = [{"column": "hc.bureau.credit_active", "op": "=", "values": ["Active"]}]
    p = plan(population_filter=CASH, columns=[col("n", "active credits", "hc.bureau.sk_id_curr", "hc.bureau.credit_active", "hc.bureau.sk_id_bureau",
                                                  aggregation="count", filters=flt, when_no_rows="zero")])
    c, _ = submitted(db, tmp_path, p, "the number of active credits per applicant")
    assert c.ws.plan["columns"][0]["sources"] == ["hc.bureau.sk_id_bureau"]
    assert c.generate_sql()["action"] == "extract" and c.approve(c.run().run_id)["action"] == "published"
    same(published(c), per_applicant(db, "count(*)", "b.credit_active = 'Active'"), zero_when_empty=True)


def test_q1_the_record_count_rule_needs_every_source_to_be_provably_non_empty(db):
    c, _ = make(db, db.pgdata.parent / "w-r2-roles")
    base = {"name": "n", "aggregation": "count", "combine": "none", "window": None, "filters": []}
    applicant = {**base, "sources": ["hc.bureau.sk_id_curr", "hc.bureau.sk_id_bureau"]}
    assert N.sources_reduced(applicant, c.disc, "hc.application")[0]["sources"] == ["hc.bureau.sk_id_bureau"]   # catalog key; joined on the applicant key
    assert N.sources_reduced(applicant, c.disc, "hc.bureau") is None               # counted over bureau itself: sk_id_curr is not a constraint
    assert N.sources_reduced(applicant, c.disc, None) is None
    windowed = {**base, "sources": ["hc.bureau.days_credit", "hc.bureau.sk_id_bureau"],
                "window": {"column": "hc.bureau.days_credit", "last": 90, "include_application": False}}
    assert N.sources_reduced(windowed, c.disc, "hc.application")[0]["sources"] == ["hc.bureau.sk_id_bureau"]
    for agg in ("sum", "mean", "min", "max", "share", "count_distinct"):
        assert N.sources_reduced({**applicant, "aggregation": agg}, c.disc, "hc.application") is None


# ------------------------------------------------------------------ R1-Q1: canonical periods only where the predicate is the same
def test_q1_a_strict_bound_on_a_fractional_time_column_stays_as_written_and_equals_postgres(db, tmp_path):
    """days_credit < 0 keeps the record dated -0.5; the R1 window (BETWEEN -90 AND -1) would have dropped it."""
    flt = [{"column": "hc.bureau.days_credit", "op": ">=", "values": ["-90"]}, {"column": "hc.bureau.days_credit", "op": "<", "values": ["0"]}]
    p = plan(population_filter=CASH, columns=[col("n", "credits opened in the 90 days before the application", "hc.bureau.sk_id_bureau",
                                                  aggregation="count", filters=flt, when_no_rows="zero")])
    c, _ = submitted(db, tmp_path, p, "credits opened in the 90 days before the application")
    assert c.ws.plan["columns"][0]["window"] is None and c.ws.plan["columns"][0]["filters"] == flt
    assert c.generate_sql()["action"] == "extract" and c.approve(c.run().run_id)["action"] == "published"
    want = per_applicant(db, "count(*)", "b.days_credit >= -90 AND b.days_credit < 0")
    same(published(c), want, zero_when_empty=True)
    assert want[db.key] != per_applicant(db, "count(*)", "b.days_credit BETWEEN -90 AND -1")[db.key]    # the fixture distinguishes the two readings


def test_q1_no_period_becomes_a_window(db):
    """M23-R3 (correcting R2-Q1): the filter-to-window rewrite is removed; every period is kept as written (see test_m23r3 for exact boundaries)."""
    c, _ = make(db, db.pgdata.parent / "w-r2-win")
    for table, column, filters in [("hc.bureau", "days_credit", [(">=", "-90"), ("<=", "-1")]), ("hc.bureau_balance", "months_balance", [(">", "-7"), ("<", "0")])]:
        flt = [{"column": f"{table}.{column}", "op": o, "values": [v]} for o, v in filters]
        out, _ = N.column({"name": "w", "sources": [f"{table}.{column}"], "aggregation": "count", "window": None, "filters": copy.deepcopy(flt)}, c.disc,
                          "hc.application")
        assert out["window"] is None and out["filters"] == flt


# ------------------------------------------------------------------ R1-Q2: population implications
def implied(flt, on, op, value):
    return R._in_population(on, op, value, {"population_filter": flt})


@pytest.mark.parametrize("flt,on,op,value,expect", [
    ("amt_income_total = 54321.0", "amt_income_total", "!=", "54321", False),        # R1-Q2: the same number
    ("amt_income_total = 54321.0", "amt_income_total", "=", "54321", False),         # equal, but not spelled the same: unresolved, never assumed either way
    ("amt_income_total = 54321", "amt_income_total", "=", "54321", True),
    ("amt_income_total <> 54321", "amt_income_total", "!=", "54321", True),          # the explicit exclusion
    ("amt_income_total NOT IN (54321, 1)", "amt_income_total", "!=", "54321", True),
    ("amt_income_total IN (1, 2)", "amt_income_total", "!=", "54321", False),        # IN of other spellings proves nothing
    ("name_contract_type = 'Revolving loans'", "name_contract_type", "!=", "Cash loans", False),
    ("days_birth = '-12000'", "days_birth", "!=", "-12000.0", False),
    ("amt_income_total > 50000", "amt_income_total", ">", "40000", False),          # M23-R3: no bound arithmetic
    ("amt_income_total > 40000", "amt_income_total", ">", "40000", True),            # the same predicate
    ("amt_income_total > 50000", "amt_income_total", ">=", "50000", False),
    ("amt_income_total >= 50000", "amt_income_total", ">", "50000", False),
    ("amt_income_total >= 50001", "amt_income_total", ">", "50000", False),
    ("amt_income_total > '50000'", "amt_income_total", ">", "40000", False),         # quoted: may be a text comparison ('9' > '50000')
    ("days_credit > -5", "days_credit", ">", "-6", False),
    ("days_credit > -5", "days_credit", ">", "-5", True),                            # a negative literal, matched as text
    ("days_credit < -5", "days_credit", ">", "-6", False),                           # opposite direction
    ("amt_income_total >= 0.1", "amt_income_total", ">", "0.09999999999999999999", False),   # distinct numbers, one stored double/real
    ("amt_income_total <= 10", "amt_income_total", "<", "10.5", False),
    ("amt_income_total > 50000 OR amt_income_total IS NULL", "amt_income_total", ">", "40000", False),
    ("NOT (amt_income_total <= 50000)", "amt_income_total", ">", "40000", False),
])
def test_q2_implications_are_proved_from_identical_predicates_only(flt, on, op, value, expect):
    assert implied(flt, on, op, value) is expect


def test_q2_the_rejected_implications_have_postgres_counterexamples(db):
    """Each implication refused above for type reasons is false in PostgreSQL itself."""
    with psycopg.connect(db.reader_dsn) as pg:
        assert pg.execute("SELECT 54321::double precision = 54321.0 AND 54321::numeric = 54321.0").fetchone()[0]
        assert pg.execute("SELECT '-12000'::double precision = -12000.0").fetchone()[0]
        assert pg.execute("SELECT x >= 0.1 AND NOT x > 0.09999999999999999999 FROM (SELECT 0.1::double precision AS x) t").fetchone()[0]
        assert pg.execute("SELECT '9'::text > '50000'::text").fetchone()[0]


INCOME = col("income", "recorded income", "hc.application.amt_income_total", aggregation="none")


def exclusion(value):
    return item(f"Exclude incomes equal to {value}", ["column:income"], binds=[{"column": "income", "field": "record_condition", "value": value,
                                                                                "condition_column": "hc.application.amt_income_total", "op": "!="}])


@pytest.mark.parametrize("flt,blocked", [
    (f"{CASH} AND amt_income_total = 54321.0", True),                                # R1-Q2: published the excluded applicant
    (f"{CASH} AND amt_income_total = 99999", True),                                  # different number: still not inferred, the user states it
    (f"{CASH} AND amt_income_total <> 54321", False),                                # explicit, semantically matching
    (f"{CASH} AND (amt_income_total <> 54321 OR amt_income_total IS NULL)", True),
])
def test_q2_end_to_end_only_an_explicit_exclusion_is_satisfied(db, tmp_path, flt, blocked):
    c, _ = submitted(db, tmp_path, plan(approach_type="descriptive", target="", include_unknown_outcomes=True, population_filter=flt, columns=[INCOME]),
                     "Exclude incomes equal to 54321", [exclusion("54321")])
    out = c.generate_sql()
    if blocked:
        assert out["action"] == "incomplete" and c.run() is None and not c.ws.get("dataset")
        return
    assert out["action"] == "extract" and c.approve(c.run().run_id)["action"] == "published"
    got = published(c)
    excluded = {r[0] for r in q(db, "SELECT sk_id_curr FROM hc.application WHERE amt_income_total = 54321")}
    assert db.key in excluded and not (got.keys() & excluded)
    assert set(got) == {r[0] for r in q(db, f"SELECT sk_id_curr FROM hc.application WHERE {flt}")}


# ------------------------------------------------------------------ R1-Q4: truncation toward zero is not floor
@pytest.mark.parametrize("text,mode", [
    ("Truncate the signed value toward zero", "toward_zero"),
    ("truncated", "toward_zero"),
    ("round down toward zero", "toward_zero"),
    ("drop the decimals", "toward_zero"),
    ("the integer part", "toward_zero"),
    ("not truncated", "none"),
    ("keep the decimals", "none"),
    ("round down", "down"),
    ("floor", "down"),
    ("round toward negative infinity", "down"),
    ("age in whole years", "unclear"),                                               # M23-R3
    ("to the nearest whole number", "nearest"),
    ("rounded", "unclear"),
])
def test_q4_floor_nearest_keep_and_truncation_are_distinct(text, mode):
    assert R.rounding_wanted(text)[0] == mode


@pytest.mark.parametrize("plan_mode", [None, "down", "nearest"])
def test_q4_a_truncation_request_asks_for_a_revision_whatever_the_plan(plan_mode):
    column = {"name": "v", "sources": ["hc.application.signed_fixture"], "aggregation": "none", **({"rounding": plan_mode} if plan_mode else {})}
    verdict, text = R.rounding_gap({"quote": "Truncate the signed value toward zero", "elements": ["column:v"]}, {"columns": [column]})
    assert verdict == "unsupported" and "revise" in text and "-1.25 becomes -1" in text and "-1.25 becomes -2" in text


def test_q4_end_to_end_truncation_is_declined_and_an_explicit_floor_revision_is_exact(db, tmp_path):
    floor = col("signed_units", "signed fixture value", "hc.application.signed_fixture", aggregation="none", rounding="down")
    p = plan(population_filter=CASH, columns=[floor])
    said = "Truncate the signed value toward zero"
    c, _ = submitted(db, tmp_path / "t", p, said, [item(said, ["column:signed_units"])])
    assert c.generate_sql()["action"] == "incomplete" and c.run() is None and not c.ws.get("dataset")   # R1-Q4: published -2 for -1.25
    assert int(Decimal("-1.25").to_integral_value(rounding=ROUND_DOWN)) == -1 != int(Decimal("-1.25").to_integral_value(rounding=ROUND_FLOOR))
    said = "Round the signed value down (floor)"
    c, _ = submitted(db, tmp_path / "f", p, said, [item(said, ["column:signed_units"])])
    assert c.generate_sql()["action"] == "extract" and c.approve(c.run().run_id)["action"] == "published"
    want = {k: None if v is None else int(Decimal.from_float(v).to_integral_value(rounding=ROUND_FLOOR))
            for k, v in q(db, f"SELECT sk_id_curr, signed_fixture FROM hc.application WHERE {CASH}")}
    assert published(c) == want and want[db.key] == -2
