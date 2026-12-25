"""P3: the three verified views. Hand-made records for each trap, independent reference computations, authorization and lineage."""
import psycopg
import pytest

from nl2sql.consultant import consultant as C
from nl2sql.consultant import dataset as D
from nl2sql.consultant import views
from nl2sql.consultant.data import READER, LendingDB
from nl2sql.consultant.service import Consultation, default_engine
from nl2sql.qa.engine import introspect
from tests.test_m22 import Script, col, plan

A, B = 100001, 100002          # two synthetic applicants given hand-made histories
LOAN = 9_000_001


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("views"), applicants=300, unlabeled=30) as d:
        with psycopg.connect(d.admin_dsn) as c:
            c.execute("DELETE FROM hc.installments_payments WHERE sk_id_curr IN (%s, %s)", (A, B))
            payments = [  # (applicant, loan, version, number, due day, paid day, amount due, amount paid)
                (A, LOAN, 1, 1, -100, -105, 1000, 400), (A, LOAN, 1, 1, -100, -90, 1000, 600),       # two part payments, the second late
                (A, LOAN, 1, 2, -70, -75, 300, 1000), (A, LOAN, 2, 2, -70, -75, 700, 1000),          # one payment recorded on two versions
                (A, LOAN, 1, 3, -40, None, 500, None),                                               # nothing recorded
                (A, LOAN, 1, 4, -20, -25, 800, 400), (A, LOAN, 1, 4, -20, -25, 800, 400),            # two identical payments, one version
                (B, LOAN + 1, 1, 1, -60, -61, 250, 250),                                             # a history with nothing late
            ]
            c.cursor().executemany("INSERT INTO hc.installments_payments (sk_id_curr, sk_id_prev, num_instalment_version, num_instalment_number, "
                                   "days_instalment, days_entry_payment, amt_instalment, amt_payment) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", payments)
            for bid, update in ((9_900_001, -50), (9_900_002, -50), (9_900_003, 5)):
                c.execute("INSERT INTO hc.bureau (sk_id_curr, sk_id_bureau, credit_active, credit_type, days_credit, days_credit_update) "
                          "VALUES (%s, %s, 'Active', 'Consumer credit', -400, %s)", (A, bid, update))
            months = [(9_900_002, -1, "C"), (9_900_002, -2, "X"), (9_900_003, 0, "2"), (9_900_003, -1, "0"), (9_900_003, -2, "C")]
            c.cursor().executemany("INSERT INTO hc.bureau_balance (sk_id_bureau, months_balance, status) VALUES (%s,%s,%s)", months)
        yield d


def q(dsn, sql, *args):
    with psycopg.connect(dsn) as c:
        cur = c.execute(sql, args or None)
        names = [d.name for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]


def instalment(db, number, version=1):
    r, = q(db.reader_dsn, "SELECT * FROM hc.instalment WHERE sk_id_prev = %s AND num_instalment_number = %s AND num_instalment_version = %s", LOAN, number, version)
    return r


# ------------------------------------------------------------------ definitions
def test_the_logical_keys_hold(db):
    for name, (rows, distinct) in views.check_keys(db.reader_dsn).items():
        assert rows == distinct and rows > 0, name


def test_part_payments_are_combined_and_the_amount_due_is_not_repeated(db):
    r = instalment(db, 1)
    assert (r["amt_due"], r["amt_paid"], r["amt_outstanding"], r["n_payments"], r["is_late"], r["days_late"]) == (1000, 1000, 0, 2, 1, 10)


def test_a_payment_recorded_on_two_versions_counts_once(db):
    one, two = instalment(db, 2, 1), instalment(db, 2, 2)
    assert (one["amt_paid"], two["amt_paid"]) == (pytest.approx(300), pytest.approx(700))
    assert one["amt_paid"] + two["amt_paid"] == pytest.approx(1000) and one["is_late"] == two["is_late"] == 0


def test_two_identical_payments_within_one_version_both_count(db):
    r = instalment(db, 4)
    assert r["amt_paid"] == pytest.approx(800) and r["n_payments"] == 2 and r["amt_outstanding"] == 0


def test_no_recorded_payment_is_unknown_not_on_time(db):
    r = instalment(db, 3)
    assert r["is_late"] is None and r["days_late"] is None and r["has_payment_record"] == 0 and r["amt_paid"] == 0 and r["amt_outstanding"] == 500


def test_no_history_is_not_the_same_as_never_late(db):
    never, = q(db.reader_dsn, "SELECT * FROM hc.applicant_history WHERE sk_id_curr = %s", B)
    assert (never["has_instalment_history"], never["n_instalments"], never["n_instalments_late"]) == (1, 1, 0)
    none = q(db.reader_dsn, "SELECT * FROM hc.applicant_history WHERE has_instalment_history = 0")
    assert none and all(r["n_instalments_late"] is None and r["n_instalments"] is None for r in none)


def test_bureau_history_keeps_unknown_empty(db):
    r = {x["sk_id_bureau"]: x for x in q(db.reader_dsn, "SELECT * FROM hc.bureau_credit_history WHERE sk_id_bureau BETWEEN 9900001 AND 9900003")}
    no_history, closed_only, late = r[9_900_001], r[9_900_002], r[9_900_003]
    assert no_history["has_monthly_history"] == 0 and no_history["n_months"] == 0 and no_history["ever_past_due"] is None and no_history["worst_status"] is None
    assert closed_only["has_monthly_history"] == 1 and closed_only["ever_past_due"] is None and closed_only["worst_status"] is None
    assert (late["ever_past_due"], late["worst_status"], late["n_months_past_due"], late["includes_application_month"],
            late["updated_on_or_after_application"]) == (1, 2, 1, 1, 1)


# ------------------------------------------------------------------ independent reference computations
@pytest.mark.parametrize("view_sql,base_sql", [
    ("SELECT sum(amt_due) FROM hc.instalment",
     "SELECT sum(d) FROM (SELECT max(amt_instalment) AS d FROM hc.installments_payments WHERE days_instalment < 0 GROUP BY sk_id_prev, num_instalment_version, num_instalment_number) x"),
    ("SELECT count(*) FROM hc.instalment",
     "SELECT count(*) FROM (SELECT DISTINCT sk_id_prev, num_instalment_version, num_instalment_number FROM hc.installments_payments WHERE days_instalment < 0) x"),
    ("SELECT sum(is_late) FROM hc.instalment",       # M22.3: only what was known before the application (a payment on or after it had not been made yet)
     "SELECT count(DISTINCT (sk_id_prev, num_instalment_version, num_instalment_number)) FROM hc.installments_payments WHERE days_instalment < 0 AND days_entry_payment < 0 AND days_entry_payment > days_instalment"),
    ("SELECT sum(n_months_past_due) FROM hc.bureau_credit_history", "SELECT count(*) FROM hc.bureau_balance WHERE status IN ('1','2','3','4','5')"),
    ("SELECT sum(n_bureau_credits) FROM hc.applicant_history", "SELECT count(*) FROM hc.bureau"),
    ("SELECT sum(has_card_history) FROM hc.applicant_history", "SELECT count(DISTINCT sk_id_curr) FROM hc.credit_card_balance"),
])
def test_views_agree_with_the_base_tables(db, view_sql, base_sql):
    a, b = list(q(db.reader_dsn, view_sql)[0].values())[0], list(q(db.reader_dsn, base_sql)[0].values())[0]
    assert float(a) == pytest.approx(float(b))


# ------------------------------------------------------------------ authorization
def test_views_are_barrier_invoker_views_the_reader_does_not_own(db):
    for r in q(db.admin_dsn, "SELECT c.relname, c.reloptions, pg_get_userbyid(c.relowner) AS owner FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                             "WHERE n.nspname = 'hc' AND c.relkind = 'v'"):
        assert {"security_barrier=true", "security_invoker=true"} <= set(r["reloptions"]) and r["owner"] != READER, r


@pytest.mark.parametrize("name", list(views.VIEWS))
def test_the_reader_can_only_read(db, name):
    for privilege in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
        assert not q(db.admin_dsn, "SELECT has_table_privilege(%s, %s, %s) AS p", READER, name, privilege)[0]["p"], privilege


def test_restricted_data_stays_unreachable(db):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        q(db.reader_dsn, "SELECT * FROM hc_restricted.applicant_identity LIMIT 1")
    assert not any("restricted" in str(t) or "identity" in t["table_id"] for t in introspect(db.reader_dsn))
    assert not any("hc_restricted" in body for body in views.VIEWS.values())


def test_a_view_gives_no_access_the_caller_does_not_have(db):
    """security_invoker: revoking a base table also closes the views over it, and the catalog fingerprint changes (voiding approvals)."""
    engine = default_engine(db.reader_dsn, Script())
    before = engine.schema_fingerprint()
    with psycopg.connect(db.admin_dsn) as c:
        c.execute(f"REVOKE SELECT ON hc.installments_payments FROM {READER}")
    try:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            q(db.reader_dsn, "SELECT * FROM hc.instalment LIMIT 1")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            q(db.reader_dsn, "SELECT * FROM hc.applicant_history LIMIT 1")
        assert engine.schema_fingerprint() != before
    finally:
        with psycopg.connect(db.admin_dsn) as c:
            c.execute(f"GRANT SELECT ON hc.installments_payments TO {READER}")


def test_a_database_loaded_before_the_views_gets_them(db):
    with psycopg.connect(db.admin_dsn) as c:
        c.execute("DROP VIEW hc.instalment")
    assert views.outdated(db.admin_dsn) == ["hc.instalment"]
    views.create(db.admin_dsn, READER)
    assert views.outdated(db.admin_dsn) == []


# ------------------------------------------------------------------ catalog, lineage, timing
def test_the_engine_sees_the_views_without_pretending_they_have_primary_keys(db):
    tables = {t["table_id"]: t for t in introspect(db.reader_dsn)}
    c = Consultation(default_engine(db.reader_dsn, Script()))
    for name, key in views.KEYS.items():
        assert tables[name]["primary_key"] == [] and tables[name]["foreign_keys"] == []
        assert c.disc.meta(name)["key"] == key and c.disc.meta(name)["logical_key"]
        assert set(c.disc.meta(name)["columns"]) == {x["name"] for x in tables[name]["columns"]}, name   # documentation matches the view
    text = c.disc.catalog_text("late instalments")
    assert "## hc.instalment" in text and "hc.instalment.sk_id_curr -> hc.application.sk_id_curr" in text


@pytest.mark.parametrize("name", list(views.VIEWS))
def test_expanding_a_view_gives_the_same_result(db, name):
    key = ", ".join(views.KEYS[name])
    sql = f"SELECT * FROM {name} v ORDER BY {key} LIMIT 300"
    expanded = views.expand(sql)
    assert name not in expanded.replace("hc.installments_payments", "")
    assert q(db.reader_dsn, expanded) == q(db.reader_dsn, sql)


def test_lineage_reaches_the_base_columns_through_a_view(db):
    tables = introspect(db.reader_dsn)
    lin = D.lineage("SELECT sk_id_curr, sum(amt_due) AS due FROM hc.instalment GROUP BY sk_id_curr", tables)
    assert "hc.installments_payments.amt_instalment" in lin["due"], lin
    lin = D.lineage("SELECT sk_id_bureau, worst_status FROM hc.bureau_credit_history", tables)
    assert "hc.bureau_balance.status" in lin["worst_status"], lin


def run_dataset(db, tmp_path, p, sql):
    s = Script()
    c = Consultation(default_engine(db.reader_dsn, s), state_dir=tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": p})
    c.send("build it")
    assert c.ws.plan, c.ws.messages[-1]
    s.sql.append(sql)
    c.generate_sql()
    assert c.approve(c.run().run_id)["action"] == "published", c.ws.messages[-1]
    return c, {x["id"]: x for x in c.ws.get("validation")["checks"]}


def test_a_dataset_built_on_a_view_is_validated_like_any_other(db, tmp_path):
    p = plan(approach_type="descriptive", target="", population="All applicants", population_filter="",
             columns=[col("instalments_late", "instalments paid late; empty without history", "hc.applicant_history.n_instalments_late", aggregation="none", when_no_rows="null")])
    c, checks = run_dataset(db, tmp_path, p, "SELECT a.sk_id_curr, h.n_instalments_late AS instalments_late FROM hc.application a "
                                             "JOIN hc.applicant_history h ON h.sk_id_curr = a.sk_id_curr")
    assert c.ws.get("validation")["ok"], checks
    assert checks["feature_lineage"]["status"] == "pass" and checks["entity_grain"]["status"] == "pass" and checks["population"]["status"] == "pass"


def test_the_timing_warning_still_applies_through_a_view(db, tmp_path):
    p = plan(approach_type="descriptive", grain="history_record", unit_table="hc.bureau_credit_history", target="", population="All records", population_filter="",
             columns=[col("credit_active", "status", "hc.bureau_credit_history.credit_active", aggregation="none")])
    c, checks = run_dataset(db, tmp_path, p, "SELECT sk_id_bureau, credit_active, sk_id_curr FROM hc.bureau_credit_history")
    assert checks["timing"]["status"] == "warn" and "hc.bureau" in checks["timing"]["detail"], checks["timing"]


def test_one_row_per_instalment_can_be_planned_on_the_view(db, tmp_path):
    c = Consultation(default_engine(db.reader_dsn, Script()))
    p = plan(approach_type="descriptive", grain="history_record", unit_table="hc.instalment", target="", population="All records", population_filter="",
             columns=[col("amt_due", "amount due", "hc.instalment.amt_due", aggregation="none")])
    checked, problems = C.check_plan(p, c.disc)
    assert not problems and C.keys_of(checked, c.disc) == views.KEYS["hc.instalment"], problems
    assert "sk_id_curr" in [x["name"] for x in checked["columns"]]


@pytest.mark.parametrize("definition,asked,expected", [
    ("instalments paid late in the past", "zero", "null"),               # the model's default for counts would erase "no history"
    ("instalments paid late, 0 if there is no history", "zero", "zero"),  # unless the definition says 0
    ("instalments paid late", "null", "null"),
])
def test_empty_for_no_history_is_not_turned_into_zero_by_default(db, definition, asked, expected):
    c = Consultation(default_engine(db.reader_dsn, Script()))
    p = plan(columns=[col("late", definition, "hc.applicant_history.n_instalments_late", aggregation="none", when_no_rows=asked)])
    checked, problems = C.check_plan(p, c.disc)
    assert not problems and checked["columns"][0]["when_no_rows"] == expected, (checked, problems)


@pytest.mark.parametrize("sql,tables", [
    ("SELECT sk_id_curr, n_instalments_late FROM hc.applicant_history", {"hc.application", "hc.installments_payments"}),
    ("SELECT a.sk_id_curr, h.has_card_history FROM hc.application a JOIN hc.applicant_history h USING (sk_id_curr)", {"hc.application", "hc.credit_card_balance"}),
    ("SELECT h.has_bureau_monthly_history FROM hc.applicant_history h", {"hc.application", "hc.bureau", "hc.bureau_balance"}),
    ("SELECT * FROM hc.applicant_history", set(views.BASES["hc.applicant_history"])),
    ("SELECT sk_id_prev FROM hc.instalment", {"hc.installments_payments"}),
])
def test_only_the_tables_behind_the_columns_used_are_judged(sql, tables):
    assert views.bases_needed(sql) == tables


def test_the_timing_check_does_not_rerun_for_tables_the_query_does_not_use(db, tmp_path):
    """Live browser run: one instalment column from applicant_history made the checks re-run the view for bureau data (132 s)."""
    p = plan(approach_type="descriptive", target="", population="All applicants", population_filter="",
             columns=[col("late", "instalments paid late", "hc.applicant_history.n_instalments_late", aggregation="none", when_no_rows="null")])
    c, checks = run_dataset(db, tmp_path, p, "SELECT a.sk_id_curr, h.n_instalments_late AS late FROM hc.application a JOIN hc.applicant_history h ON h.sk_id_curr = a.sk_id_curr")
    # the instalment table is judged (this synthetic data has a payment dated after the application); the bureau tables are not involved
    assert "hc.installments_payments" in checks["timing"]["detail"] and "hc.bureau" not in checks["timing"]["detail"], checks["timing"]


def test_a_follow_up_over_a_no_history_column_says_so(db, tmp_path):
    p = plan(approach_type="descriptive", target="", population="All applicants", population_filter="",
             columns=[col("late", "instalments paid late", "hc.applicant_history.n_instalments_late", aggregation="none", when_no_rows="null")])
    c, _ = run_dataset(db, tmp_path, p, "SELECT a.sk_id_curr, h.n_instalments_late AS late FROM hc.application a JOIN hc.applicant_history h ON h.sk_id_curr = a.sk_id_curr")
    s = c.chat.chat if hasattr(c.chat, "chat") else c.chat
    s.actions.append({"action": "question", "scope": "dataset", "question": "How many were never late?"})
    s.dataset_sql.append("SELECT COUNT(*) FROM dataset WHERE late = 0")
    c.send("how many were never late?")
    assert "nothing on record" in c.ws.messages[-1]["text"] and "not the same as 0" in c.ws.messages[-1]["text"]
