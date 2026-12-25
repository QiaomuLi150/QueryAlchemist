"""M22.3-R6: verification reads stay inside the approved population; an unknown aggregate is not zero; a delivery says what was and was not verified."""
import copy
import io
import json
import zipfile

import psycopg
import pytest

from nl2sql.consultant import dataset as D
from nl2sql.consultant import scope as S
from nl2sql.qa import authorization as AUTH
from nl2sql.consultant.data import LendingDB
from nl2sql.consultant.discovery import Discovery
from nl2sql.consultant.service import default_engine
from nl2sql.qa.engine import ProbeExecutor, ProbeRefused
from tests.pg_monitor import Monitor
from tests.test_m22 import GOOD_SQL, Script, col, make, plan
from tests.test_m22_measures import CASH, GROUP, TYPE, grouped, per_applicant, run
from tests.test_m22_restore import analytical

FILTER = "name_contract_type = 'Cash loans'"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("closeout"), applicants=300, unlabeled=30) as d:
        with psycopg.connect(d.admin_dsn, autocommit=True) as a:
            ids = [r[0] for r in a.execute(f"SELECT sk_id_curr FROM hc.application a WHERE {CASH} AND EXISTS (SELECT 1 FROM hc.bureau b WHERE b.sk_id_curr = a.sk_id_curr "
                                           "GROUP BY b.sk_id_curr HAVING count(*) >= 2) ORDER BY 1 LIMIT 3")]
            a.execute("UPDATE hc.bureau SET cnt_credit_prolong = sk_id_bureau % 2")
            a.execute("UPDATE hc.bureau SET amt_credit_sum = NULL, cnt_credit_prolong = NULL WHERE sk_id_curr = %s", (ids[0],))            # records, every value unknown
            a.execute("UPDATE hc.bureau SET amt_credit_sum = NULL WHERE sk_id_bureau = (SELECT min(sk_id_bureau) FROM hc.bureau WHERE sk_id_curr = %s)", (ids[1],))   # partly unknown
            a.execute("UPDATE hc.bureau SET amt_credit_sum = 0, cnt_credit_prolong = 0 WHERE sk_id_curr = %s", (ids[2],))                  # observed zeros
        yield d


# ------------------------------------------------------------------ scope
def disc(db):
    return Discovery(default_engine(db.reader_dsn, Script()))


def test_every_table_of_a_verification_query_is_narrowed_to_the_approved_population(db):
    monthly = col("months", "monthly balances on file", "hc.bureau_balance.months_balance", aggregation="count", when_no_rows="zero")
    rewrite = S.of_plan(plan(columns=[*plan()["columns"], monthly]), disc(db))
    out = rewrite("SELECT count(*) FROM hc.bureau_balance AS x JOIN hc.bureau AS p ON p.sk_id_bureau = x.sk_id_bureau")
    assert out.count("Cash loans") >= 2 and "EXISTS" in out and "sk_id_curr IN (SELECT sk_id_curr FROM hc.application WHERE" in out
    with pytest.raises(S.OutOfScope):                                   # M22.4: a relation the plan does not read is not in its scope at all
        S.of_plan(plan(), disc(db))("SELECT count(*) FROM hc.previous_application")
    everyone = S.of_plan(plan(population_filter=""), disc(db))            # an unrestricted population is still a scope (history stays inside the plan's relations)
    assert everyone is not None and "FROM hc.application" in everyone("SELECT count(*) FROM hc.application")
    for bad in ("SELECT count(* FROM", ):
        with pytest.raises(S.OutOfScope):
            rewrite(bad)
    record = plan(grain="history_record", unit_table="hc.bureau", population_filter="credit_active = 'Active'")
    narrowed = S.of_plan(record, disc(db))("SELECT count(*) FROM hc.application")
    assert "FROM hc.bureau WHERE credit_active = 'Active'" in narrowed


def test_a_condition_inside_the_population_is_not_narrowed_by_itself(db):
    rewrite = S.of_plan(plan(population_filter="sk_id_curr IN (SELECT sk_id_curr FROM hc.bureau)"), disc(db))
    out = rewrite("SELECT count(*) FROM hc.application WHERE sk_id_curr IN (SELECT sk_id_curr FROM hc.bureau)")
    with psycopg.connect(db.reader_dsn) as c:
        assert c.execute(out).fetchone() == c.execute("SELECT count(*) FROM hc.application WHERE sk_id_curr IN (SELECT sk_id_curr FROM hc.bureau)").fetchone()


def test_a_probe_that_cannot_be_kept_in_scope_is_refused_and_nothing_is_read(db):
    d = disc(db)
    m = Monitor(db)

    def refuse(sql):
        raise S.OutOfScope("no")
    grant = AUTH.Grant("t", "t", "t", d.engine.schema_fingerprint(), frozenset(d.engine.allowed), scope=refuse)     # M22.4: the scope travels in the grant
    with d.engine.granted(grant), pytest.raises(ProbeRefused):
        ProbeExecutor(d.engine, budget=1)("SELECT count(*) FROM hc.application")
    with d.engine.granted(grant), pytest.raises(AUTH.NotAuthorized):
        D.read(d.engine, "SELECT count(*) FROM hc.application")
    assert analytical(m) == []


def test_every_read_after_approval_carries_the_population_and_changing_excluded_records_changes_nothing(db, tmp_path):
    columns = [col("amt_income_total", "income", "hc.application.amt_income_total"),
               col("bureau_credits", "bureau credits", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero"),
               col("prolonged", "share prolonged", "hc.bureau.cnt_credit_prolong", aggregation="share", when_no_rows="null")]
    sql = (f"SELECT a.sk_id_curr, a.target, a.amt_income_total, COALESCE(b.n, 0) AS bureau_credits, b.p AS prolonged FROM hc.application a LEFT JOIN (SELECT sk_id_curr, "
           f"count(sk_id_bureau) AS n, avg(cnt_credit_prolong) AS p FROM hc.bureau GROUP BY 1) b ON b.sk_id_curr = a.sk_id_curr WHERE {CASH}")

    def once(where):
        c, s = make(db, tmp_path / where)
        s.actions.append({"action": "plan", "plan": plan(columns=copy.deepcopy(columns))})
        c.send("build")
        s.sql.append(sql)
        c.generate_sql()
        m = Monitor(db)
        action = c.approve(c.run().run_id)["action"]
        return c, action, analytical(m)
    c, action, reads = once("before")
    assert action == "published", c.ws.messages[-1]["text"]
    others = [x for x in reads if "avg(cnt_credit_prolong) AS p" not in x]                            # everything but the approved statement itself
    assert others and all("Cash loans" in x for x in others), [x for x in others if "Cash loans" not in x]
    rows = c.ws.get("dataset")["rows"]
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        changed = a.execute("UPDATE hc.application SET target = 2 WHERE sk_id_curr = (SELECT min(sk_id_curr) FROM hc.application WHERE name_contract_type <> 'Cash loans')").rowcount
        a.execute("UPDATE hc.bureau SET cnt_credit_prolong = 7 WHERE sk_id_curr IN (SELECT sk_id_curr FROM hc.application WHERE name_contract_type <> 'Cash loans')")
        assert changed == 1
    try:
        again, action, _ = once("after")
        assert action == "published" and again.ws.get("dataset")["rows"] == rows, again.ws.messages[-1]["text"]
    finally:
        with psycopg.connect(db.admin_dsn, autocommit=True) as a:
            a.execute("UPDATE hc.application SET target = 0 WHERE target = 2")
            a.execute("UPDATE hc.bureau SET cnt_credit_prolong = sk_id_bureau % 2 WHERE cnt_credit_prolong = 7")


# ------------------------------------------------------------------ unknown is not zero
NAMES = {"sum": ("hc.bureau.amt_credit_sum", "sum(amt_credit_sum)"), "mean": ("hc.bureau.amt_credit_sum", "avg(amt_credit_sum)"),
         "count": ("hc.bureau.amt_credit_sum", "count(amt_credit_sum)"), "share": ("hc.bureau.cnt_credit_prolong", "avg(cnt_credit_prolong)"),
         "ratio": ("hc.bureau.amt_credit_sum_debt", "sum(amt_credit_sum_debt) / NULLIF(sum(amt_credit_sum), 0)")}


def feature(agg):
    sources = [NAMES[agg][0]] + (["hc.bureau.amt_credit_sum"] if agg == "ratio" else [])
    return col("measure", "the measure", *sources, aggregation=agg, when_no_rows="zero")


def honest(expr):
    """0 only for an applicant with no record at all; an unknown aggregate stays unknown."""
    return (f"SELECT a.sk_id_curr, a.target, CASE WHEN b.n IS NULL THEN 0 ELSE b.v END AS measure FROM hc.application a LEFT JOIN (SELECT sk_id_curr, count(*) AS n, "
            f"{expr} AS v FROM hc.bureau GROUP BY 1) b ON b.sk_id_curr = a.sk_id_curr WHERE {CASH}")


@pytest.mark.parametrize("agg", list(NAMES))
def test_unknown_values_stay_unknown_and_absent_records_take_the_approved_value(db, tmp_path, agg):
    c, action = run(db, tmp_path, [feature(agg)], honest(NAMES[agg][1]))
    assert action == "published", c.ws.messages[-1]["text"]
    st = {x["id"]: x["status"] for x in c.ws.get("validation")["checks"]}
    assert st["feature_values"] == "pass" and st["no_history_values"] == "pass"


@pytest.mark.parametrize("agg", [a for a in NAMES if a != "count"])                       # a count of unknown values is 0, so zero-filling a count changes nothing
def test_writing_zero_for_an_unknown_aggregate_is_not_certified(db, tmp_path, agg):
    c, action = run(db, tmp_path, [feature(agg)], per_applicant(NAMES[agg][1], outer="COALESCE(b.v, 0)"))
    assert action == "unverified" and "feature_values" in c.last_withheld["failed"], c.ws.messages[-1]["text"]


def test_a_grouped_unknown_is_not_zero(db, tmp_path):
    column = col("measure", "bureau credit", "hc.bureau.amt_credit_sum", aggregation="sum", when_no_rows="zero")
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        kind = a.execute("SELECT name_contract_type FROM hc.application WHERE name_contract_type <> 'Cash loans' LIMIT 1").fetchone()[0]
        kept = a.execute("SELECT b.sk_id_bureau, b.amt_credit_sum FROM hc.bureau b JOIN hc.application p USING (sk_id_curr) WHERE p.name_contract_type = %s", (kind,)).fetchall()
        a.execute("UPDATE hc.bureau SET amt_credit_sum = NULL WHERE sk_id_bureau = ANY(%s)", ([k for k, _ in kept],))
    try:
        join = " LEFT JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr"
        c, action = run(db, tmp_path / "ok", [copy.deepcopy(TYPE), copy.deepcopy(column)], grouped("sum(b.amt_credit_sum)", join), **GROUP)
        assert action == "published", c.ws.messages[-1]["text"]
        c, action = run(db, tmp_path / "zero", [copy.deepcopy(TYPE), copy.deepcopy(column)], grouped("COALESCE(sum(b.amt_credit_sum), 0)", join), **GROUP)
        assert action == "unverified" and "population" in c.last_withheld["failed"]
    finally:
        with psycopg.connect(db.admin_dsn, autocommit=True) as a:
            for k, v in kept:
                a.execute("UPDATE hc.bureau SET amt_credit_sum = %s WHERE sk_id_bureau = %s", (v, k))


# ------------------------------------------------------------------ coverage
def age(**extra):
    return col("age_years", "age in years", "hc.application.days_birth", aggregation="none", when_no_rows="not_applicable", **extra)


def age_sql(divisor):
    return f"SELECT a.sk_id_curr, a.target, -a.days_birth / {divisor} AS age_years FROM hc.application a WHERE {CASH}"


def test_a_value_computed_from_the_application_is_recomputed_or_not_certified(db, tmp_path):
    c, action = run(db, tmp_path / "right", [age(divide_by=365.25)], age_sql("365.25"))
    assert action == "published", c.ws.messages[-1]["text"]
    said = next(m["text"] for m in c.ws.messages if m["text"].startswith("Extracted"))
    assert "1 recomputed from the definitions in the plan" in said and "not show that they match what you meant" in said
    spec = json.loads(zipfile.ZipFile(io.BytesIO(c.export())).read("specification.json"))
    assert spec["verification"]["certified"] and spec["verification"]["columns"] == [{"column": "age_years", "how": "recomputed from its confirmed definition"}]
    assert spec["verification"]["match_with_the_requests_wording"] == "not independently verified"
    for name, column, divisor in (("wrong", age(divide_by=365.25), "360.0"), ("undeclared", age(), "365.25")):
        c, action = run(db, tmp_path / name, [column], age_sql(divisor))
        assert action == "unverified" and "feature_values" in c.last_withheld["failed"], name


def test_a_computation_that_cannot_be_reproduced_is_not_certified(db, tmp_path):
    column = col("age_band", "age band", "hc.application.days_birth", aggregation="other", when_no_rows="not_applicable")
    c, action = run(db, tmp_path, [column], f"SELECT a.sk_id_curr, a.target, CASE WHEN a.days_birth < -14600 THEN 'older' ELSE 'younger' END AS age_band FROM hc.application a WHERE {CASH}")
    assert action == "unverified" and "feature_values" in c.last_withheld["unestablished"]
    assert any("Cannot be verified" in m["text"] for m in c.ws.messages)
