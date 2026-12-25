"""M22.3 P0-4: temporal windows, snapshots, delinquency and applicants without history, from the semantic layer's documented anchors (disposable PostgreSQL with hand-made rows).
No window parser: nothing here reads the plan's wording for numbers. The checks read the SQL, the notes tell the engine, the verified views count what was known."""
import psycopg
import pytest

from nl2sql.consultant import consultant as C
from nl2sql.consultant import sqlchecks as S
from nl2sql.consultant import windows as W
from nl2sql.consultant.data import LendingDB, semantics
from nl2sql.consultant.service import Consultation, default_engine
from tests.test_m22 import Script, col, make, plan

SEM = semantics()
A, B, C_ = 100001, 100002, 100003
LOAN = 9_100_000


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("windows"), applicants=300, unlabeled=30) as d:
        with psycopg.connect(d.admin_dsn) as c:
            c.execute("DELETE FROM hc.installments_payments WHERE sk_id_curr IN (%s, %s, %s)", (A, B, C_))
            rows = [  # (applicant, loan, version, number, due day, paid day, amount due, amount paid)
                (A, LOAN, 1, 1, -10, -12, 100, 40), (A, LOAN, 1, 1, -10, 5, 100, 60),      # a split payment crossing the application date: 40 before, 60 after
                (A, LOAN, 1, 2, -3, 2, 200, 200),                                           # every payment came after the application
                (A, LOAN, 1, 3, 0, None, 300, None),                                        # due on the application day itself
                (A, LOAN, 1, 4, 4, None, 400, None),                                        # due after the application
                (B, LOAN + 1, 1, 1, -30, -31, 50, 50),                                      # an ordinary history
            ]
            c.cursor().executemany("INSERT INTO hc.installments_payments (sk_id_curr, sk_id_prev, num_instalment_version, num_instalment_number, days_instalment, days_entry_payment, "
                                   "amt_instalment, amt_payment) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", rows)
            c.execute("DELETE FROM hc.credit_card_balance WHERE sk_id_curr IN (%s, %s)", (A, B))
            cards = [(A, 7_000_001, m, bal, st) for m, bal, st in ((-1, 500, "Active"), (-2, 400, "Active"), (-3, 300, "Active"), (-6, 100, "Active"))]       # card 1: months 1, 2, 3 and 6 (gaps)
            cards += [(A, 7_000_002, m, bal, st) for m, bal, st in ((-1, 0, "Completed"), (-2, 50, "Active"))]                                         # card 2: closed in the latest month
            c.cursor().executemany("INSERT INTO hc.credit_card_balance (sk_id_curr, sk_id_prev, months_balance, amt_balance, name_contract_status) VALUES (%s,%s,%s,%s,%s)", cards)
        yield d


def q(dsn, sql, *args):
    with psycopg.connect(dsn) as c:
        cur = c.execute(sql, args or None)
        names = [d.name for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]


@pytest.fixture(scope="module")
def tables(db):
    return Consultation(default_engine(db.reader_dsn, Script())).engine.tables


# ------------------------------------------------------------------ anchors resolve to bounds
@pytest.mark.parametrize("table,column,n,include,low,high", [
    ("hc.credit_card_balance", "months_balance", 12, False, -12, -1),                  # there is no month 0
    ("hc.credit_card_balance", "months_balance", 1, False, -1, -1),
    ("hc.pos_cash_balance", "months_balance", 6, False, -6, -1),
    ("hc.bureau_balance", "months_balance", 12, False, -12, -1),                       # month 0 is the application month: left out
    ("hc.bureau_balance", "months_balance", 12, True, -11, 0),                         # ... unless it is asked for
    ("hc.bureau", "days_credit", 365, False, -365, -1),                                # day 0 is the application day itself
    ("hc.previous_application", "days_decision", 30, False, -30, -1),
    ("hc.installments_payments", "days_entry_payment", 90, False, -90, -1)])
def test_a_window_resolves_from_the_relations_own_anchor(table, column, n, include, low, high):
    w = W.resolve(SEM, table, column, n, include_application=include)
    assert (w["low"], w["high"], w["periods"]) == (low, high, n)
    assert W.predicate(SEM, table, column, n, include_application=include) == f"{column} BETWEEN {low} AND {high}"


def test_a_relation_without_an_application_period_cannot_be_asked_for_one_and_an_unanchored_column_has_no_window():
    with pytest.raises(ValueError):
        W.resolve(SEM, "hc.credit_card_balance", "months_balance", 3, include_application=True)
    with pytest.raises(KeyError):
        W.resolve(SEM, "hc.bureau", "days_credit_enddate", 30)                          # a contract term, not an event: it may lie after the application
    with pytest.raises(ValueError):
        W.resolve(SEM, "hc.credit_card_balance", "months_balance", 0)


def test_a_list_of_months_is_kept_exactly_as_given():
    assert W.month_list([-1, -3, -6]) == "IN (-1, -3, -6)"


@pytest.mark.parametrize("words,hit", [("sales since March 2015", True), ("in the last 12 months", False), ("during 2014", True), ("this year", True), ("Q3 only", True),
                                       ("the 12 months before the application", False), ("may be late", False), ("calendar year", True)])
def test_words_that_name_a_calendar_period_are_recognised(words, hit):
    assert bool(W.calendar_words(words)) is hit


# ------------------------------------------------------------------ what the SQL engine is told
def test_the_engine_is_told_where_each_relation_places_its_windows(db):
    c, _ = make(db, db.pgdata)
    p, problems = C.check_plan(plan(columns=[col("n_months", "months of card history", "hc.credit_card_balance.months_balance", aggregation="count", when_no_rows="zero")]), c.disc)
    request = C.extraction_request(p, c.disc)
    assert "months_balance BETWEEN -N AND -1" in request and "month 0 does not exist" in request
    assert "used exactly as given (months_balance IN (-1, -3, -6)), never widened to a range" in request
    assert "choose that row FIRST, then judge it" in request and "never SUM them over months" in request
    assert "a count of records or months on file is not a count of delinquent ones" in request.replace("A count", "a count")


# ------------------------------------------------------------------ the SQL as written: windows (day zero, both boundaries, gapped lists)
CARD = "SELECT sk_id_curr, count(*) AS n FROM hc.credit_card_balance WHERE {} GROUP BY sk_id_curr"


@pytest.mark.parametrize("where,cautions", [
    ("months_balance BETWEEN -12 AND -1", 0), ("months_balance >= -12 AND months_balance <= -1", 0), ("months_balance < 0 AND months_balance >= -6", 0),
    ("months_balance BETWEEN -11 AND 0", 1),                                          # the upper boundary does not exist: 11 months, not 12
    ("months_balance <= 0", 1), ("months_balance < 1", 1), ("-3 <= months_balance AND 0 >= months_balance", 1),
    ("months_balance = 0", 1), ("months_balance IN (0, -1)", 1),
    ("months_balance IN (-1, -3, -6)", 0),                                            # a list of months with gaps is not touched
    ("months_balance >= -12", 0)])                                                     # no upper bound written: nothing to say
def test_a_monthly_window_that_reaches_a_month_the_relation_does_not_have_is_reported(tables, where, cautions):
    got = S.cautions(CARD.format(where), tables, SEM)
    assert len(got) == cautions, got
    if cautions:
        assert "no month" in got[0] and "BETWEEN -N AND -1" in got[0]


def test_the_report_says_how_many_months_the_window_really_covers(tables):
    got = S.cautions(CARD.format("months_balance BETWEEN -11 AND 0"), tables, SEM)
    assert "covers 11 months, not 12" in got[0]


@pytest.mark.parametrize("where,cautions", [
    ("days_credit BETWEEN -365 AND -1", 0), ("days_credit >= -365 AND days_credit < 0", 0), ("days_credit >= -365", 0),
    ("days_credit BETWEEN -365 AND 0", 1), ("days_credit <= 0", 1), ("days_credit < 1", 1),                       # day 0 is the application day, not before it
    ("days_credit_enddate <= 0", 0), ("days_credit_enddate BETWEEN 0 AND 400", 0)])                               # a contract term may lie after the application
def test_a_day_window_that_includes_the_application_day_is_reported_and_a_term_is_not(tables, where, cautions):
    assert len(S.cautions(f"SELECT sk_id_curr FROM hc.bureau WHERE {where}", tables, SEM)) == cautions


def test_the_application_month_of_bureau_balance_is_flagged_only_when_the_window_reaches_it(tables):
    base = "SELECT sk_id_bureau FROM hc.bureau_balance WHERE {}"
    assert S.cautions(base.format("months_balance BETWEEN -12 AND -1"), tables, SEM) == []
    got = S.cautions(base.format("months_balance BETWEEN -11 AND 0"), tables, SEM)
    assert len(got) == 1 and "application month" in got[0] and "<= -1" in got[0]


def test_a_window_inside_a_subquery_or_with_an_alias_is_still_read(tables):
    sql = ("SELECT a.sk_id_curr, x.n FROM hc.application a LEFT JOIN (SELECT sk_id_curr, count(*) AS n FROM hc.credit_card_balance c "
           "WHERE c.months_balance BETWEEN -11 AND 0 GROUP BY sk_id_curr) x ON x.sk_id_curr = a.sk_id_curr")
    assert len(S.cautions(sql, tables, SEM)) == 1


# ------------------------------------------------------------------ snapshots: stocks, the latest row, and judging it afterwards
def test_a_balance_summed_over_months_is_a_mistake_and_the_latest_month_or_an_average_is_not(tables):
    bad = "SELECT sk_id_curr, SUM(amt_balance) AS debt FROM hc.credit_card_balance GROUP BY sk_id_curr"
    assert "adds the same amount up once per month" in " ".join(S.problems(bad, tables, SEM))
    for good in ("SELECT sk_id_curr, AVG(amt_balance) FROM hc.credit_card_balance GROUP BY sk_id_curr",
                 "SELECT sk_id_curr, MAX(amt_balance) FROM hc.credit_card_balance GROUP BY sk_id_curr",
                 "SELECT sk_id_curr, SUM(amt_balance) FROM hc.credit_card_balance WHERE months_balance = -1 GROUP BY sk_id_curr",           # a single month
                 "SELECT sk_id_curr, SUM(amt_drawings_current) FROM hc.credit_card_balance GROUP BY sk_id_curr",                             # a flow
                 "SELECT sk_id_curr, SUM(b) FROM (SELECT DISTINCT ON (sk_prev_x) sk_id_curr, amt_balance AS b, sk_id_prev AS sk_prev_x FROM hc.credit_card_balance "
                 "ORDER BY sk_prev_x, months_balance DESC) l GROUP BY sk_id_curr"):                                                            # latest row of each card first, then added up
        assert S.problems(good, tables, SEM) == [], good


LATEST_FIRST = ("SELECT sk_id_curr, SUM(b) AS debt FROM (SELECT sk_id_curr, amt_balance AS b, name_contract_status AS st, ROW_NUMBER() OVER (PARTITION BY sk_id_prev ORDER BY months_balance DESC) AS rn "
                "FROM hc.credit_card_balance) t WHERE rn = 1 AND st = 'Active' GROUP BY sk_id_curr")
FILTER_FIRST = ("SELECT sk_id_curr, SUM(b) AS debt FROM (SELECT sk_id_curr, amt_balance AS b, ROW_NUMBER() OVER (PARTITION BY sk_id_prev ORDER BY months_balance DESC) AS rn "
                "FROM hc.credit_card_balance WHERE name_contract_status = 'Active') t WHERE rn = 1 GROUP BY sk_id_curr")


def test_the_latest_row_chosen_after_filtering_is_reported_and_judging_it_afterwards_is_not(tables):
    assert S.cautions(LATEST_FIRST, tables, SEM) == []
    got = S.cautions(FILTER_FIRST, tables, SEM)
    assert len(got) == 1 and "after filtering on name_contract_status" in got[0] and "latest row first" in got[0]
    maxed = ("SELECT x.sk_id_curr FROM hc.credit_card_balance x JOIN (SELECT sk_id_prev, MAX(months_balance) AS m FROM hc.credit_card_balance WHERE amt_balance > 0 GROUP BY sk_id_prev) l "
             "ON l.sk_id_prev = x.sk_id_prev AND l.m = x.months_balance")
    assert len(S.cautions(maxed, tables, SEM)) == 1
    assert S.cautions("SELECT sk_id_prev, MAX(months_balance) FROM hc.credit_card_balance GROUP BY sk_id_prev", tables, SEM) == []      # no filter: nothing to say


def test_the_two_orders_really_give_different_answers_on_a_card_closed_in_its_latest_month(db):
    """Card 2 is closed in month -1 and active in month -2: filtering first reports its older balance as the current one."""
    now = lambda sql: {r["sk_id_curr"]: float(r["debt"]) for r in q(db.reader_dsn, sql) if r["sk_id_curr"] == A}
    assert now(LATEST_FIRST) == {A: 500.0} and now(FILTER_FIRST) == {A: 550.0}


# ------------------------------------------------------------------ applicants without history
def plan_for(**over):
    base = dict(population="All applicants", population_filter="", target="", approach_type="descriptive",
                columns=[col("n_cards", "number of card records", "hc.credit_card_balance.sk_id_curr", aggregation="count", when_no_rows="zero")])
    return plan(**{**base, **over})


KEEP = ("SELECT a.sk_id_curr, COALESCE(c.n, 0) AS n_cards FROM hc.application a LEFT JOIN (SELECT sk_id_curr, count(*) AS n FROM hc.credit_card_balance GROUP BY sk_id_curr) c "
        "ON c.sk_id_curr = a.sk_id_curr")


@pytest.mark.parametrize("sql,bad", [
    (KEEP, False),
    (KEEP.replace("LEFT JOIN", "JOIN"), True),                                         # an inner join loses the applicants with no card
    (KEEP + " WHERE c.n > 0", True),                                                    # so does a condition on the right side of a left join
    (KEEP + " WHERE c.n IS NULL OR c.n > 0", False),
    (KEEP + " WHERE COALESCE(c.n, 0) >= 0", False),
    ("SELECT a.sk_id_curr, h.n_instalments FROM hc.application a JOIN hc.applicant_history h ON h.sk_id_curr = a.sk_id_curr", False)])      # one row per applicant: nobody is lost
def test_a_plan_that_keeps_every_applicant_is_not_given_a_query_that_drops_some(tables, sql, bad):
    got = S.problems(sql, tables, SEM, plan_for())
    assert bool(got) is bad, got


def test_when_the_plan_itself_restricts_the_population_a_join_that_does_the_same_is_fine(tables):
    restricted = plan_for(population_filter="sk_id_curr IN (SELECT sk_id_curr FROM hc.credit_card_balance)")
    assert S.problems(KEEP.replace("LEFT JOIN", "JOIN"), tables, SEM, restricted) == []
    assert S.problems(KEEP.replace("LEFT JOIN", "JOIN"), tables, SEM) == []                                       # without a plan nothing is known to be promised


# ------------------------------------------------------------------ observed months are not delinquent months
def delinquent_plan():
    return plan(population="All applicants", population_filter="", target="", approach_type="descriptive",
                columns=[col("n_months_past_due", "number of months a card was past due", "hc.credit_card_balance.sk_dpd", aggregation="count", when_no_rows="zero")])


def test_a_months_past_due_column_that_counts_every_month_on_file_is_reported(tables):
    bad = "SELECT sk_id_curr, count(*) AS n_months_past_due FROM hc.credit_card_balance GROUP BY sk_id_curr"
    good = "SELECT sk_id_curr, count(*) FILTER (WHERE sk_dpd > 0) AS n_months_past_due FROM hc.credit_card_balance GROUP BY sk_id_curr"
    good_where = "SELECT sk_id_curr, count(*) AS n_months_past_due FROM hc.credit_card_balance WHERE sk_dpd > 0 GROUP BY sk_id_curr"
    got = S.problems(bad, tables, SEM, delinquent_plan())
    assert len(got) == 1 and "never uses sk_dpd or sk_dpd_def" in got[0] and "sk_dpd > 0" in got[0]
    assert S.problems(good, tables, SEM, delinquent_plan()) == [] and S.problems(good_where, tables, SEM, delinquent_plan()) == []


def test_a_count_of_months_on_file_is_not_called_delinquent_and_is_not_reported(tables):
    p = plan(population="All applicants", population_filter="", target="", approach_type="descriptive",
             columns=[col("n_months_observed", "number of months with a card record", "hc.credit_card_balance.months_balance", aggregation="count", when_no_rows="zero")])
    assert S.problems("SELECT sk_id_curr, count(*) AS n_months_observed FROM hc.credit_card_balance GROUP BY sk_id_curr", tables, SEM, p) == []


def test_the_bureau_months_have_their_own_delinquency_rule(tables):
    p = plan(population="All applicants", population_filter="", target="", approach_type="descriptive",
             columns=[col("n_late_months", "number of months past due", "hc.bureau_balance.status", aggregation="count", when_no_rows="zero")])
    assert S.problems("SELECT count(*) AS n_late_months FROM hc.bureau_balance", tables, SEM, p)
    assert S.problems("SELECT count(*) FILTER (WHERE status IN ('1','2','3','4','5')) AS n_late_months FROM hc.bureau_balance", tables, SEM, p) == []


# ------------------------------------------------------------------ payments and late flags: only what was known before the application
def inst(db, number, version=1, loan=LOAN):
    return q(db.reader_dsn, "SELECT * FROM hc.instalment WHERE sk_id_prev = %s AND num_instalment_number = %s AND num_instalment_version = %s", loan, number, version)


def test_a_split_payment_that_crosses_the_application_date_counts_only_up_to_it(db):
    r, = inst(db, 1)
    assert (r["amt_due"], r["amt_paid"], r["n_payments"], r["last_payment_day"], r["is_late"]) == (100, 40, 1, -12, 0)           # the 60 paid after the application is not known
    assert r["amt_outstanding"] == 60


def test_an_instalment_whose_payments_all_came_after_the_application_has_no_payment_recorded(db):
    r, = inst(db, 2)
    assert (r["amt_paid"], r["has_payment_record"], r["is_late"], r["days_late"], r["last_payment_day"]) == (0, 0, None, None, None)


def test_an_instalment_due_on_or_after_the_application_day_is_not_history(db):
    assert inst(db, 3) == [] and inst(db, 4) == []


def test_the_applicant_overview_counts_instalments_and_late_ones_the_same_way(db):
    h = q(db.reader_dsn, "SELECT n_instalments, n_instalments_late FROM hc.applicant_history WHERE sk_id_curr = %s", A)[0]
    assert h["n_instalments"] == 2 and h["n_instalments_late"] == 0                                                              # instalments 1 and 2; neither is late as of the application
    assert q(db.reader_dsn, "SELECT n_instalments_late FROM hc.applicant_history WHERE sk_id_curr = %s", B)[0]["n_instalments_late"] == 0


def test_a_window_on_payments_and_a_window_on_instalments_use_different_days(db):
    """An instalment is in a window by its due day, a payment by the day it was made: one due in the window can be paid outside it, and the reverse."""
    sem = SEM["tables"]["hc.installments_payments"]["anchors"]
    assert "DUE day" in sem["days_instalment"]["belongs"] and "MADE" in sem["days_entry_payment"]["belongs"]
    assert "MADE" in SEM["views"]["hc.instalment"]["anchors"]["last_payment_day"]["belongs"]


# ------------------------------------------------------------------ a calendar period cannot be resolved: it is asked about
def test_a_plan_defined_by_calendar_dates_is_refused_with_a_question_and_a_relative_plan_is_not(db):
    c, _ = make(db, db.pgdata)
    cal = plan(columns=[col("n_cards_2015", "number of card records in March 2015", "hc.credit_card_balance.sk_id_curr", aggregation="count", when_no_rows="zero")])
    _, problems = C.check_plan(cal, c.disc)
    assert any("no calendar dates" in x and "BEFORE THE APPLICATION" in x for x in problems), problems
    rel = plan(columns=[col("n_cards_12m", "number of card records in the 12 months before the application", "hc.credit_card_balance.sk_id_curr", aggregation="count", when_no_rows="zero")])
    assert not [x for x in C.check_plan(rel, c.disc)[1] if "calendar" in x]


def test_the_consultant_is_told_to_ask_when_the_period_is_a_calendar_one(db):
    c, s = make(db, db.pgdata)
    cal = plan(columns=[col("n_cards_2015", "number of card records since January 2015", "hc.credit_card_balance.sk_id_curr", aggregation="count", when_no_rows="zero")])
    s.actions += [{"action": "plan", "reply": "x", "plan": cal}, {"action": "ask", "about": "period", "choices": []}]
    c.send("count their card records since January 2015")
    told = [m["content"] for msgs in s.seen for m in msgs if "That plan is not valid" in m["content"]]
    assert told and "use action ask" in told[-1].lower() and not c.ws.plan
    assert "Which period of history, relative to the application" in c.ws.messages[-1]["text"]


# ------------------------------------------------------------------ labels: a revised measure does not keep the old label
@pytest.mark.parametrize("name,definition,agg,bad", [
    ("n_late_payments", "number of late payments", "count", False),
    ("avg_days_late", "average days late", "mean", False),
    ("avg_days_late", "number of payments that were late", "count", True),             # a count that was an average: the label is obsolete
    ("max_balance", "the highest balance", "max", False),
    ("max_balance", "the average balance over months", "mean", True),
    ("total_paid", "the total amount paid", "sum", False),
    ("n_cards", "the average number of cards per year", "mean", True),
    ("bureau_credits", "number of bureau credits", "count", False),                    # no label to contradict
    ("share_late", "the share of instalments that were late", "share", False),
    ("income", "the applicant's income", "none", False),                              # a copied column has no aggregation to contradict
    ("n_children", "number of children", "none", False)])
def test_a_label_or_definition_that_contradicts_the_aggregation_is_refused(name, definition, agg, bad):
    got = C.label_problems({"name": name, "definition": definition, "aggregation": agg})
    assert bool(got) is bad, got
    if bad:
        assert "rename" in got[0] or "say the same thing" in got[0]


def test_a_revised_column_that_keeps_its_old_label_is_sent_back_to_the_consultant(db):
    c, s = make(db, db.pgdata)
    first = plan(columns=[col("avg_days_late", "average days late over their instalments", "hc.instalment.days_late", aggregation="mean", when_no_rows="null")])
    s.actions.append({"action": "plan", "reply": "x", "plan": first})
    c.send("average days late for each applicant")
    assert c.ws.plan
    revised = {"action": "revise", "reply": "x", "changes": {k: None for k in ("title", "population", "population_filter", "target", "grain", "unit_table", "group_by", "temporal", "approach_type")} | {
        "change_columns": [col("avg_days_late", "number of instalments that were paid late", "hc.instalment.is_late", aggregation="count", when_no_rows="zero")], "add_columns": [], "remove_columns": []}}
    renamed = {**revised, "changes": {**revised["changes"], "change_columns": [col("n_late_instalments", "number of instalments that were paid late", "hc.instalment.is_late", aggregation="count", when_no_rows="zero")],
                                      "remove_columns": ["avg_days_late"]}}
    s.actions += [revised, renamed]
    c.send("no, count the late ones instead")
    assert [x["name"] for x in c.ws.plan["columns"]] == ["n_late_instalments"]
    assert any("named like an average" in m["content"] for msgs in s.seen for m in msgs)
