"""M22.3-R4: a delivery is certified only when every applicable material check is positively established; a check that applies and could not be run is not a pass.
Also: windows are visible before approval, and supported approaches can be compared in words the system writes."""
import copy

import pandas as pd
import pytest

from nl2sql.consultant import compare
from nl2sql.consultant import consultant as C
from nl2sql.consultant import dataset as D
from nl2sql.consultant import wording as W
from nl2sql.consultant.data import LendingDB
from nl2sql.consultant.service import Consultation, default_engine
from tests.pg_monitor import Monitor
from tests.test_m22 import GOOD_SQL, Script, col, make, plan
from tests.test_m22_restore import analytical, deliver

NARROW = GOOD_SQL + " AND a.amt_income_total > 150000"                    # 127-of-273 in the reviewer's control: an extra predicate the plan does not have


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("cert"), applicants=300, unlabeled=30) as d:
        yield d


def start(db, tmp_path, bound=None, p=None):
    s = Script()
    env = {"QA_ROW_CAP": "5", "QA_EXPORT_ROW_LIMIT": str(bound)} if bound else {}
    c = Consultation(default_engine(db.reader_dsn, s, **env), state_dir=tmp_path)
    s.actions.append({"action": "plan", "plan": p or plan()})
    c.send("predict repayment trouble for cash loans")
    return c, s


def attempt(c, s, sql):
    s.sql.append(sql)
    assert c.generate_sql()["action"] == "extract"
    return c.approve(c.run().run_id)["action"]


def nothing_was_delivered(c):
    assert c.ws.deliveries == [] and c.ws.get("dataset") is None and c.ws.get("guidance") is None and c._facts() == [] and not c._kept
    with pytest.raises(ValueError):
        c.export()


def fail_reference(monkeypatch, error):
    read = D.read

    def faulty(engine, sql):
        if sql.startswith("SELECT sk_id_curr, amt_income_total, target FROM hc.application"):
            raise error
        return read(engine, sql)
    monkeypatch.setattr(D, "read", faulty)


@pytest.mark.parametrize("control", ["completed", "truncated", "timeout", "error"])
def test_a_narrowed_result_is_never_certified_however_the_population_check_ends(db, tmp_path, monkeypatch, control):
    c, s = start(db, tmp_path, bound=200 if control == "truncated" else None)
    if control == "timeout":
        fail_reference(monkeypatch, TimeoutError("statement timeout"))
    if control == "error":
        fail_reference(monkeypatch, RuntimeError("relation error"))
    m = Monitor(db)
    assert attempt(c, s, NARROW) == "unverified"
    nothing_was_delivered(c)
    w = c.last_withheld
    assert w["failed"] == ["population"] if control == "completed" else ("population" in w["unestablished"] and "source_values" in w["unestablished"] and not w["failed"])
    said = c.ws.messages[-1]["text"]
    assert "population" in said and ("could not be established" in said) == (control != "completed")
    assert sum("amt_income_total > 150000" in x for x in m.reads() if x.startswith(("SELECT * FROM (", "DECLARE"))) <= 1          # not silently re-run


def test_a_complete_correct_result_that_cannot_be_checked_is_withheld_too(db, tmp_path, monkeypatch):
    c, s = start(db, tmp_path)
    fail_reference(monkeypatch, TimeoutError("statement timeout"))
    assert attempt(c, s, GOOD_SQL) == "unverified"
    nothing_was_delivered(c)


def test_a_replacement_that_cannot_be_certified_leaves_the_valid_delivery(db, tmp_path, monkeypatch):
    c, s = start(db, tmp_path)
    deliver(c, s, GOOD_SQL)
    rows = copy.deepcopy(c.ws.get("dataset")["rows"])
    fail_reference(monkeypatch, TimeoutError("statement timeout"))
    assert attempt(c, s, NARROW) == "unverified"
    assert [d["id"] for d in c.ws.deliveries] == ["D1"] and c.ws.get("dataset")["rows"] == rows and c.ws.get("validation")["ok"] and {f.id.split(".")[0] for f in c._facts()} == {"D1"}


def test_a_complete_delivery_has_every_obligation_established_and_advisories_do_not_block(db, tmp_path):
    c, s = start(db, tmp_path)
    assert attempt(c, s, GOOD_SQL.replace("AS bureau_credits", "AS bureau_credits, a.amt_credit AS credit_copy")) == "published"
    v = c.ws.get("validation")
    st = {x["id"]: x["status"] for x in v["checks"]}
    assert v["ok"] and v["unestablished"] == [] and all(st[x] in ("pass", "warn") for x in D.obligations(c.ws.get("sql")["plan"], pd.DataFrame(c.ws.get("dataset")["rows"], columns=c.ws.get("dataset")["columns"])))
    assert "unplanned_columns" in v["warnings"] and c.ws.get("dataset")["validated"]


def test_a_check_that_does_not_apply_is_not_demanded():
    p = {"grain": "applicant", "target": "", "approach_type": "descriptive", "columns": [{"name": "x", "sources": ["hc.bureau.sk_id_bureau"], "aggregation": "sum"}]}
    needed = D.obligations(p, pd.DataFrame({"x": [1.0]}))
    assert not {"target", "target_derivation", "source_values", "value_ranges", "no_history_values"} & set(needed) and "population" in needed


@pytest.mark.parametrize("check", ["complete_result", "required_columns", "entity_grain", "population", "sample_size", "missing_values", "sql_logic", "target", "target_derivation"])
def test_no_failure_is_not_certification(check):
    p = {"grain": "applicant", "target": "hc.application.target", "approach_type": "classification", "columns": []}
    df = pd.DataFrame({"target": [0]})
    everything = [{"id": x, "status": "pass", "detail": ""} for x in D.obligations(p, df)]
    assert D.certify(p, df, copy.deepcopy(everything))["ok"]
    for broken in ([x for x in copy.deepcopy(everything) if x["id"] != check],                                         # the check never ran
                   [x if x["id"] != check else {**x, "status": "not_verified"} for x in copy.deepcopy(everything)]):   # ... or could not be established
        out = D.certify(p, df, broken)
        assert not out["ok"] and out["failed"] == [] and check in out["unestablished"]


def test_a_bounded_preview_is_still_delivered_as_unvalidated(db, tmp_path):
    c, s = start(db, tmp_path, bound=100)
    assert attempt(c, s, GOOD_SQL) == "published"
    assert c.ws.get("dataset")["truncated"] and not c.ws.get("dataset")["validated"] and c.ws.deliveries[0]["preview"] and c._facts() == []


GROUP = dict(approach_type="descriptive", grain="group", unit_table="hc.application", group_by=["name_contract_type"], target="", population="All applicants", population_filter="")


def grouped(*extra):
    return plan(**GROUP, columns=[col("name_contract_type", "contract type", "hc.application.name_contract_type"),
                                  col("applicants", "applicants", "hc.application.sk_id_curr", aggregation="count"), *extra])


def test_a_grouped_summary_is_certified_only_when_its_figures_match_the_whole_population(db, tmp_path):
    sql = "SELECT name_contract_type, count(sk_id_curr) AS applicants FROM hc.application GROUP BY 1"
    c, s = start(db, tmp_path / "ok", p=grouped())
    assert attempt(c, s, sql) == "published" and c.ws.get("validation")["ok"]
    c, s = start(db, tmp_path / "narrow", p=grouped())
    assert attempt(c, s, sql.replace("FROM hc.application", "FROM hc.application WHERE amt_income_total > 150000")) == "unverified" and "population" in c.last_withheld["failed"]


def plan_card(c):
    return next(m["text"] for m in reversed(c.ws.messages) if "**Plan:**" in m["text"])


def test_ninety_and_three_hundred_sixty_five_day_plans_look_different_before_approval(db, tmp_path):
    cards = []
    for days in (90, 365):
        p = plan(columns=[col("bureau_credits", f"Count open bureau credits during the last {days} days.", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero",
                              filters=[{"column": "hc.bureau.credit_active", "op": "!=", "values": ["Closed"]}],
                              window={"column": "hc.bureau.days_credit", "last": days, "include_application": False})],
                 temporal=f"From -{days} through -1 days before application. Exclude closed credits.")
        m = Monitor(db)
        c, s = start(db, tmp_path / str(days), p=p)
        assert analytical(m) == []                                                                      # nothing but the fixed stored-value lists
        cards.append(plan_card(c))
        assert f"the last {days} days before the application (days_credit from -{days} to -1, both included)" in cards[-1] and "check it before you approve it" in cards[-1]
        assert "Exclude closed" not in cards[-1] and "Count open bureau" not in cards[-1]                               # figures only, never the model's sentence
        s.sql.append(GOOD_SQL.replace("a.amt_income_total, ", "").replace("FROM hc.bureau GROUP", f"FROM hc.bureau WHERE days_credit BETWEEN -{days} AND -1 GROUP"))
        c.generate_sql()
        assert any(f"days_credit BETWEEN -{days} AND -1" in m["text"] for m in c.ws.messages[-3:]) and c.ws.get("dataset") is None      # (M22.4: unstated choices are listed after it)
    assert cards[0] != cards[1]


def test_figures_are_numbers_with_units_and_nothing_else():
    assert W.figures("in the last 365-day period, most borrowers behave well") == ["365 days"]
    assert W.figures("From -90 through -1 days before application") == ["-90 to -1 days"]
    assert W.figures("twelve months of good people") == []


def test_supported_approaches_are_compared_by_the_system(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "reply", "compare": ["descriptive", "classification"], "reply": "Most borrowers behave well."})
    c.send("When is a factual portfolio summary a better decision aid than a classifier?")
    text = c.ws.messages[-1]["text"]
    for part in ("Descriptive", "Classification", "Needs outcome labels", "Interpretability", "Validation", "Main limitation", "Suits when", "not measured on your data"):
        assert part in text
    assert "Most borrowers" not in text and c.ws.messages[-1].get("kind") == "proposal"


def test_every_approach_has_a_comparison_entry():
    assert set(compare.APPROACHES) == set(C.APPROACHES) - {"other"} and all(len(v) == len(compare.FIELDS) for v in compare.APPROACHES.values())
