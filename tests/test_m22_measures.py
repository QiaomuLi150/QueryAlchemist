"""M22.3-R5: a measure is certified only when it equals its recomputation from the CONFIRMED definition (never from the SQL being checked). Each supported family has a correct
query (in more than one SQL form) and deliberately wrong ones."""
import copy

import psycopg
import pytest

from nl2sql.consultant import consultant as C
from nl2sql.consultant import dataset as D
from nl2sql.consultant import wording as W
from nl2sql.consultant.data import LendingDB
from tests.test_m22 import col, make, plan

CASH = "a.name_contract_type = 'Cash loans' AND a.target IS NOT NULL"
OPEN = [{"column": "hc.bureau.credit_active", "op": "!=", "values": ["Closed"]}]
LAST = lambda n: {"column": "hc.bureau.days_credit", "last": n, "include_application": False}


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("measures"), applicants=300, unlabeled=30) as d:
        with psycopg.connect(d.admin_dsn, autocommit=True) as a:          # rows exactly on the boundaries: day 0 (not before the application), -1, -90, -91
            ids = [r[0] for r in a.execute(f"SELECT sk_id_curr FROM hc.application a WHERE {CASH} ORDER BY 1 LIMIT 4")]
            top = a.execute("SELECT max(sk_id_bureau) FROM hc.bureau").fetchone()[0]
            for i, (who, day) in enumerate(zip(ids, (0, -1, -90, -91))):
                a.execute("INSERT INTO hc.bureau (sk_id_curr, sk_id_bureau, credit_active, days_credit, amt_credit_sum, credit_type) VALUES (%s,%s,'Active',%s,1000,'Consumer credit')",
                          (who, top + 1 + i, day))
        yield d


def run(db, tmp_path, columns, sql, **over):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "plan": plan(columns=columns, **over)})
    c.send("build the dataset")
    assert c.ws.plan, c.ws.messages[-1]["text"]
    s.sql.append(sql)
    assert c.generate_sql()["action"] == "extract", c.ws.messages[-1]["text"]
    return c, c.approve(c.run().run_id)["action"]


def checked(c):
    v = c.ws.get("validation") if c.ws.get("dataset") else c.last_withheld
    return {x["id"]: x["status"] for x in v["checks"]}.get("feature_values")


def one(agg, source="hc.bureau.amt_credit_sum", filters=(), window=None, rule="null", name="measure", **extra):
    return col(name, "the measure", source, *extra.pop("more", ()), aggregation=agg, when_no_rows=rule, filters=list(filters), window=window, **extra)


def per_applicant(inner, where="", outer="b.v", having=""):
    w = f" WHERE {where}" if where else ""
    return (f"SELECT a.sk_id_curr, a.target, {outer} AS measure FROM hc.application a LEFT JOIN (SELECT sk_id_curr, {inner} AS v FROM hc.bureau{w} GROUP BY sk_id_curr{having}) b "
            f"ON b.sk_id_curr = a.sk_id_curr WHERE {CASH}")


WIN = "days_credit BETWEEN -90 AND -1"
BOTH = WIN + " AND credit_active <> 'Closed'"
FAMILIES = {
    # family: (column, correct SQL forms, wrong SQL)
    "count": (one("count", "hc.bureau.sk_id_bureau", OPEN, LAST(90), "zero"),
              [per_applicant("count(sk_id_bureau)", BOTH, "COALESCE(b.v, 0)"),
               per_applicant("count(*) FILTER (WHERE days_credit >= -90 AND days_credit < 0 AND credit_active != 'Closed')", outer="COALESCE(b.v, 0)"),
               per_applicant("sum(CASE WHEN days_credit > -91 AND days_credit <= -1 AND credit_active NOT IN ('Closed') THEN 1 ELSE 0 END)", outer="COALESCE(b.v, 0)")],
              {"window": per_applicant("count(sk_id_bureau)", BOTH.replace("-90", "-365"), "COALESCE(b.v, 0)"),
               "filter": per_applicant("count(sk_id_bureau)", WIN, "COALESCE(b.v, 0)"),
               "day zero": per_applicant("count(sk_id_bureau)", BOTH.replace("AND -1", "AND 0"), "COALESCE(b.v, 0)"),
               "boundary": per_applicant("count(sk_id_bureau)", BOTH.replace("-90", "-89"), "COALESCE(b.v, 0)"),
               "no history": per_applicant("count(sk_id_bureau)", BOTH),
               "fan out": (f"SELECT a.sk_id_curr, a.target, count(b.sk_id_bureau) AS measure FROM hc.application a LEFT JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr AND b.{WIN} "
                           f"AND b.credit_active <> 'Closed' LEFT JOIN hc.previous_application p ON p.sk_id_curr = a.sk_id_curr WHERE {CASH} GROUP BY a.sk_id_curr, a.target")}),
    "count_distinct": (one("count_distinct", "hc.bureau.credit_type", rule="zero"), [per_applicant("count(DISTINCT credit_type)", outer="COALESCE(b.v, 0)")],
                       {"not distinct": per_applicant("count(credit_type)", outer="COALESCE(b.v, 0)")}),
    "sum": (one("sum"), [per_applicant("sum(amt_credit_sum)")], {"aggregation": per_applicant("max(amt_credit_sum)"), "zero instead of empty": per_applicant("sum(amt_credit_sum)", outer="COALESCE(b.v, 0)")}),
    "mean": (one("mean"), [per_applicant("avg(amt_credit_sum)"), per_applicant("sum(amt_credit_sum) / NULLIF(count(amt_credit_sum), 0)")], {"aggregation": per_applicant("sum(amt_credit_sum)")}),
    "min": (one("min"), [per_applicant("min(amt_credit_sum)")], {"aggregation": per_applicant("max(amt_credit_sum)")}),
    "max": (one("max", window=LAST(365)), [per_applicant("max(amt_credit_sum)", "days_credit BETWEEN -365 AND -1")], {"all history": per_applicant("max(amt_credit_sum)")}),
    "ratio": (one("ratio", more=("hc.bureau.amt_credit_sum",), source="hc.bureau.amt_credit_sum_debt"), [], {}),
    "difference": (one("sum", combine="difference", more=("hc.bureau.amt_credit_sum_debt",)), [per_applicant("sum(amt_credit_sum - amt_credit_sum_debt)")],
                   {"other difference": per_applicant("sum(amt_credit_sum) - sum(amt_credit_sum_debt)", having=" HAVING count(amt_credit_sum) > 0"),
                    "no difference": per_applicant("sum(amt_credit_sum)")}),
}
FAMILIES["ratio"] = (col("measure", "debt over credit", "hc.bureau.amt_credit_sum_debt", "hc.bureau.amt_credit_sum", aggregation="ratio", when_no_rows="null"),
                     [per_applicant("sum(amt_credit_sum_debt) / NULLIF(sum(amt_credit_sum), 0)")], {"mean of ratios": per_applicant("avg(amt_credit_sum_debt / NULLIF(amt_credit_sum, 0))")})


@pytest.mark.parametrize("family", list(FAMILIES))
def test_a_correct_feature_is_certified_in_any_sql_form(db, tmp_path, family):
    column, good, _ = FAMILIES[family]
    for i, sql in enumerate(good):
        c, action = run(db, tmp_path / str(i), [copy.deepcopy(column)], sql)
        assert action == "published" and checked(c) == "pass" and c.ws.get("validation")["ok"], (sql, c.ws.messages[-1]["text"])


@pytest.mark.parametrize("family,mistake", [(f, m) for f, v in FAMILIES.items() for m in v[2]])
def test_a_wrong_feature_is_never_certified(db, tmp_path, family, mistake):
    column, _, bad = FAMILIES[family]
    c, action = run(db, tmp_path, [copy.deepcopy(column)], bad[mistake])
    assert action in ("unverified", "revised") and c.ws.get("dataset") is None and c._facts() == [] and c.ws.deliveries == []
    if action == "unverified":                              # a join that repeats rows is stopped earlier, by the SQL check, which offers a corrected query for its own approval
        assert checked(c) == "fail" and "feature_values" in c.last_withheld["failed"], c.ws.messages[-1]["text"]


def test_each_feature_is_verified_with_its_own_window_and_an_all_history_one_inherits_none(db, tmp_path):
    cols = [one("count", "hc.bureau.sk_id_bureau", window=LAST(90), rule="zero", name="recent"), one("count", "hc.bureau.sk_id_bureau", rule="zero", name="ever")]
    sql = (f"SELECT a.sk_id_curr, a.target, COALESCE(b.r, 0) AS recent, COALESCE(b.e, 0) AS ever FROM hc.application a LEFT JOIN (SELECT sk_id_curr, "
           f"count(sk_id_bureau) FILTER (WHERE {{}}) AS r, count(sk_id_bureau) AS e FROM hc.bureau GROUP BY 1) b ON b.sk_id_curr = a.sk_id_curr WHERE {CASH}")
    c, action = run(db, tmp_path / "good", copy.deepcopy(cols), sql.format(WIN), temporal="last 90 days")
    assert action == "published"
    card = next(m["text"] for m in c.ws.messages if "**Plan:**" in m["text"])
    recent, ever = (next(x for x in card.splitlines() if x.startswith(f"- `{n}`")) for n in ("recent", "ever"))
    assert "last 90 days" in recent and "-90 to -1" in recent and "all history on file" in ever and "90" not in ever
    c, action = run(db, tmp_path / "swapped", copy.deepcopy(cols), sql.format("days_credit BETWEEN -365 AND -1"))
    assert action == "unverified" and "recent" in c.ws.messages[-1]["text"] and "ever:" not in c.ws.messages[-1]["text"]


def test_without_a_confirmed_definition_a_history_feature_is_not_certified_and_the_card_says_so(db, tmp_path):
    column = {k: v for k, v in one("count", "hc.bureau.sk_id_bureau", rule="zero").items() if k not in ("filters", "window")}
    c, action = run(db, tmp_path, [column], per_applicant("count(sk_id_bureau)", outer="COALESCE(b.v, 0)"))
    assert action == "unverified" and "feature_values" in c.last_withheld["unestablished"]
    assert any("Cannot be verified" in m["text"] for m in c.ws.messages)


@pytest.mark.parametrize("agg", ["median", "other", "share"])
def test_an_unsupported_or_inapplicable_computation_is_not_certified(db, tmp_path, agg):
    c, action = run(db, tmp_path, [one(agg)], per_applicant("avg(amt_credit_sum)"))
    assert action == "unverified" and "feature_values" in c.last_withheld["unestablished"]


def test_a_plan_that_names_a_period_in_words_must_declare_it(db):
    from nl2sql.consultant.discovery import Discovery
    from nl2sql.consultant.service import default_engine
    from tests.test_m22 import Script
    disc = Discovery(default_engine(db.reader_dsn, Script()))
    p = plan(columns=[col("n", "bureau credits in the last 90 days", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero")])
    assert any("has no condition on its time column" in x for x in C.check_plan(p, disc)[1])        # M24: wording names filters (the model no longer writes windows)
    p["columns"][0]["window"] = LAST(365)
    assert any("must say the same period" in x for x in C.check_plan(p, disc)[1])
    p["columns"][0]["window"] = LAST(90)
    assert not [x for x in C.check_plan(p, disc)[1] if "period" in x]


def test_a_count_that_is_not_a_number_is_still_a_failed_count():
    import pandas as pd
    p = {"grain": "applicant", "target": "", "approach_type": "descriptive", "columns": [{"name": "n", "sources": ["hc.bureau.sk_id_bureau"], "aggregation": "count"}]}
    assert "value_ranges" in D.obligations(p, pd.DataFrame({"n": ["two"]}))


def test_reference_reads_happen_only_after_approval_and_are_in_the_runs_audit(db, tmp_path):
    from tests.pg_monitor import Monitor
    from tests.test_m22_restore import analytical
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "plan": plan(columns=[one("sum")])})
    m = Monitor(db)
    c.send("build the dataset")
    s.sql.append(per_applicant("sum(amt_credit_sum)"))
    c.generate_sql()
    assert analytical(m) == []
    run_ = c.run()
    assert c.approve(run_.run_id)["action"] == "published"
    logged = [e for e in c.qa.audit if e["event"] == "source_statement" and e["operation"] == "verification" and e["disposition"] == "admitted" and e["run"] == run_.run_id]
    assert any("hc.bureau" in e["sql"] and "Cash loans" in e["sql"] for e in logged)
    assert any("sum(x.amt_credit_sum)" in x.lower() for x in analytical(m))                                  # and PostgreSQL saw it, after the approval


# ------------------------------------------------------------------ grouped summaries
GROUP = dict(approach_type="descriptive", grain="group", unit_table="hc.application", group_by=["name_contract_type"], target="", population="All applicants",
             population_filter="", include_unknown_outcomes=True)
TYPE = col("name_contract_type", "contract type", "hc.application.name_contract_type")


def grouped(expr, join=""):
    return f"SELECT a.name_contract_type, {expr} AS measure FROM hc.application a{join} GROUP BY 1 ORDER BY 1"


JOIN = " LEFT JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr"
SUMMARIES = {
    "share": (col("measure", "share with a positive outcome", "hc.application.target", aggregation="share"),
              [grouped("avg(a.target)"), grouped("sum(a.target)::float / count(a.target)")],
              {"over all applicants": grouped("sum(a.target)::float / count(*)"), "a percentage": grouped("100 * avg(a.target)")}),
    "ratio": (col("measure", "credit to income ratio", "hc.application.amt_credit", "hc.application.amt_income_total", aggregation="ratio"),
              [grouped("sum(a.amt_credit) / NULLIF(sum(a.amt_income_total), 0)")],
              {"mean of ratios": grouped("avg(a.amt_credit / NULLIF(a.amt_income_total, 0))"), "inverted": grouped("sum(a.amt_income_total) / NULLIF(sum(a.amt_credit), 0)")}),
    "derived": (col("measure", "mean credit less income", "hc.application.amt_credit", "hc.application.amt_income_total", aggregation="mean", combine="difference"),
                [grouped("avg(a.amt_credit - a.amt_income_total)")],
                {"reversed": grouped("avg(a.amt_income_total - a.amt_credit)"), "a total": grouped("sum(a.amt_credit - a.amt_income_total)")}),
    "joined": (col("measure", "bureau credit", "hc.bureau.amt_credit_sum", aggregation="sum"),
               [grouped("sum(b.amt_credit_sum)", JOIN),
                "SELECT a.name_contract_type, sum(b.v) AS measure FROM hc.application a LEFT JOIN (SELECT sk_id_curr, sum(amt_credit_sum) AS v FROM hc.bureau GROUP BY 1) b "
                "ON b.sk_id_curr = a.sk_id_curr GROUP BY 1"],
               {"only active": grouped("sum(b.amt_credit_sum)", JOIN + " AND b.credit_active = 'Active'"),
                "fan out": grouped("sum(b.amt_credit_sum)", JOIN + " LEFT JOIN hc.previous_application p ON p.sk_id_curr = a.sk_id_curr")}),
}


@pytest.mark.parametrize("family", list(SUMMARIES))
def test_a_correct_grouped_summary_is_delivered(db, tmp_path, family):
    column, good, _ = SUMMARIES[family]
    for i, sql in enumerate(good):
        c, action = run(db, tmp_path / str(i), [copy.deepcopy(TYPE), copy.deepcopy(column)], sql, **GROUP)
        assert action == "published" and c.ws.get("validation")["ok"], (sql, c.ws.messages[-1]["text"])


@pytest.mark.parametrize("family,mistake", [(f, m) for f, v in SUMMARIES.items() for m in v[2]])
def test_a_wrong_grouped_summary_is_withheld(db, tmp_path, family, mistake):
    column, _, bad = SUMMARIES[family]
    c, action = run(db, tmp_path, [copy.deepcopy(TYPE), copy.deepcopy(column)], bad[mistake], **GROUP)
    assert action in ("unverified", "revised") and c.ws.deliveries == [] and c.ws.get("dataset") is None
    if action == "unverified":
        assert "population" in c.last_withheld["failed"], c.ws.messages[-1]["text"]


def test_the_definition_shown_and_given_to_the_writer_is_the_one_verified(db, tmp_path):
    c, action = run(db, tmp_path, [one("count", "hc.bureau.sk_id_bureau", OPEN, LAST(90), "zero")], FAMILIES["count"][1][0])
    request = c.run().question if hasattr(c.run(), "question") else C.extraction_request(c.ws.plan, c.disc)
    assert "BETWEEN -90 AND -1" in request and "credit_active <> 'Closed'" in request
    assert "`Closed`" in W.definition(c.ws.plan["columns"][0], c.disc.sem)


def test_a_preview_says_which_checks_were_not_established_and_takes_no_certified_status(db, tmp_path):
    from nl2sql.consultant.service import Consultation, default_engine
    from tests.test_m22 import Script
    s = Script()
    c = Consultation(default_engine(db.reader_dsn, s, QA_ROW_CAP="5", QA_EXPORT_ROW_LIMIT="100"), state_dir=tmp_path)
    s.actions.append({"action": "plan", "plan": plan(columns=[one("sum")])})
    c.send("build the dataset")
    s.sql.append(per_applicant("sum(amt_credit_sum)"))
    c.generate_sql()
    assert c.approve(c.run().run_id)["action"] == "published"
    ds = c.ws.get("dataset")
    assert ds["truncated"] and not ds["validated"] and not ds["complete"] and c.ws.deliveries[0]["preview"] and c._facts() == []
    said = next(m["text"] for m in c.ws.messages if m["text"].startswith("Extracted"))
    assert "Not established for this preview" in said and "feature_values" in said
