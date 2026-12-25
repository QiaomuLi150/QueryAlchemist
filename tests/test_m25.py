"""M25: the exact analytical output contract (P0), typed interval and strictness semantics with clarification handling (P1), and authorization recovery after a failed
refresh (P2). The controls live in evaluation/experiments/m25/ (one implementation, also run against the frozen candidate for the before receipts); these tests assert on them.

P0: when the user LISTS the fields they want, the dataset has those fields, the row key and the target, and nothing else: in the plan before anything is built, in the
published dataset, its export and its follow-up surface, and verification refuses a result that has another column. Open or unestablished requests keep the plan as shown.
P1: two period values are the two ends of ONE interval, compared exactly; strict versus inclusive follows the user's words; a clarification replaces the words it clarifies.
P2: a refresh that fails halfway leaves nothing cached and nothing current: the next step re-reads everything, and no stored value of a revoked relation is ever sent."""
import json
from decimal import Decimal

import psycopg
import pytest

from evaluation.experiments.m25 import clarification as CL
from evaluation.experiments.m25 import intervals as IV
from evaluation.experiments.m25 import projection as PJ
from evaluation.experiments.m25 import recovery as RC
from nl2sql.consultant import consultant as C
from nl2sql.consultant import requirements as R
from nl2sql.consultant.data import LendingDB
from nl2sql.consultant.service import Consultation, default_engine
from tests.test_m22 import Script, changes, col, make, need


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("m25"), applicants=300, unlabeled=30) as d:
        RC.plant(d)
        yield d


# ---------------------------------------------------------------------------------------------------------------- P0: the output contract
LISTED = [k for k, v in PJ.CASES.items() if v["left_out"] and v["expect"] and v.get("exact", True)]
OPEN = ["open_ended_request", "ambiguous_unmapped_request", "no_listed_fields", "requested_field_missing_from_plan", "model_sql_extra_column_when_open"]


@pytest.mark.parametrize("name", list(PJ.CASES))
def test_every_projection_control_is_scored_correct(db, tmp_path, name):
    r = PJ.run_case(db, tmp_path / name, name, PJ.CASES[name])
    assert r["verdict"] in ("correct", "correctly withheld"), r


@pytest.mark.parametrize("name", LISTED)
def test_listed_fields_are_the_dataset_everywhere(db, tmp_path, name):
    """The plan before the build, the delivered dataset, the export header, the specification and the follow-up sandbox all hold the same columns."""
    case = PJ.CASES[name]
    r = PJ.run_case(db, tmp_path / name, name, case)
    assert r["plan_output"]["mode"] == "exact" and sorted(r["plan_output"]["dropped"]) == sorted(case["left_out"])
    assert not set(case["left_out"]) & set(r["plan_columns"]), r
    assert r["dataset"] == r["export"] == r["specification"] == case["expect"]
    assert r["note_shown"] and r["projection_check"] == "pass"
    assert r["contract"]["mode"] == "exact" and r["contract"]["columns"] == case["expect"]
    assert all(left in r["contract"]["left_out"] for left in case["left_out"])


@pytest.mark.parametrize("name", [n for n in OPEN if "model_sql" not in n])
def test_an_open_or_unestablished_request_removes_nothing(db, tmp_path, name):
    case = PJ.CASES[name]
    r = PJ.run_case(db, tmp_path / name, name, case)
    assert r["plan_output"] is None and not r["note_shown"], r
    assert r["dataset"] == case["expect"]


def test_the_checkers_silence_never_removes_a_column_the_users_words_may_name(db, tmp_path):
    case = PJ.CASES["checker_lists_only_one_of_two_named_fields"]
    r = PJ.run_case(db, tmp_path, "held", case)
    assert r["dataset"] == case["expect"] and r["plan_output"] is None                         # income kept (named), n_bureau removed (not named), projection not declared exact
    c, s = make(db, tmp_path / "again", operators=True)
    s.actions.append({"action": "plan", "plan": case["plan"]})
    s.checks.append(case["items"])
    c.send(case["words"])
    said = c.ws.messages[-1]["text"]
    assert "`n_bureau` (not asked for)" in said and "Please check these columns" in said and "`income`" in said.split("Please check these columns")[1]


def test_mentioned_and_filter_only():
    cols = {"income": {"name": "income", "sources": ["hc.application.amt_income_total"], "aggregation": "none"},
            "n": {"name": "n_bureau", "sources": ["hc.bureau.sk_id_bureau"], "aggregation": "count"},
            "car": {"name": "flag", "sources": ["hc.application.flag_own_car"], "aggregation": "none"}}
    assert R.mentioned(cols["income"], {0: "Give me Income and credit."}) and R.mentioned(cols["n"], {0: "number of bureau credits"}) and R.mentioned(cols["n"], {0: "Bureaus"})
    assert not R.mentioned(cols["income"], {0: "Give me the credit amount."}) and not R.mentioned(cols["n"], {0: "Give me the applicant id."})
    plan = {"population_filter": "flag_own_car = 'Y'", "columns": list(cols.values())}
    assert R.filter_only(cols["car"], plan) and not R.filter_only(cols["income"], plan) and not R.filter_only({**cols["car"], "aggregation": "count"}, plan)
    assert not R.filter_only(cols["car"], {"population_filter": "", "columns": list(cols.values())})
    other = {"name": "x", "sources": ["hc.bureau.sk_id_bureau"], "aggregation": "count", "filters": [{"column": "hc.application.flag_own_car", "op": "=", "values": ["Y"]}]}
    assert R.filter_only(cols["car"], {"population_filter": "", "columns": [cols["car"], other]})


def test_the_unrequested_fields_are_taken_out_before_anything_is_built(db, tmp_path):
    case = PJ.CASES["one_requested_measure"]
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": case["plan"]})
    s.checks.append(case["items"])
    c.send(case["words"])
    assert [x["name"] for x in c.ws.plan["columns"]] == ["income"] and c.run() is None and not c.ws.get("dataset")
    said = c.ws.messages[-1]["text"]
    assert "Output columns" in said and "`credit`" in said and "`n_bureau`" in said
    assert any("left out credit, n_bureau" in d["what"] for d in c.ws.decisions)


def test_only_columns_that_filter_are_called_filters(db, tmp_path):
    """A column whose only job is a condition says so; a payload nobody asked for says that."""
    p = PJ.applicants(PJ.INCOME(), col("flag", "has a car", "hc.application.flag_own_car", aggregation="none"), PJ.CREDIT(), population_filter="flag_own_car = 'Y'",
                      population="applicants who own a car")
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": p})
    s.checks.append([need("the income", ["column:income"])])
    c.send("Give me the income of the applicants who own a car.")
    said = c.ws.messages[-1]["text"]
    assert "`flag` (only used to filter rows)" in said and "`credit` (not asked for)" in said
    assert [x["name"] for x in c.ws.plan["columns"]] == ["income"] and "flag_own_car = 'Y'" in c.ws.plan["population_filter"]


def test_the_system_added_applicant_key_follows_the_same_rule(db, tmp_path):
    """For one row per record, the applicant column is a convenience the system adds when the user listed nothing; when they listed fields it is not one of them."""
    case = PJ.CASES["internal_identifier_not_requested"]
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": case["plan"]})
    s.checks.append([need("its contract status", ["column:contract_status"]), need("credit amount", ["column:credit_amount"])])
    c.send(case["words"])
    assert "sk_id_curr" not in [x["name"] for x in c.ws.plan["columns"]]
    again, s2 = make(db, tmp_path / "open", operators=True)
    s2.actions.append({"action": "plan", "plan": case["plan"]})
    s2.checks.append([])
    again.send("I want to understand the earlier applications.")
    assert "sk_id_curr" in [x["name"] for x in again.ws.plan["columns"]]                       # unchanged for an open request


def test_verification_refuses_a_column_that_was_not_listed(db, tmp_path):
    r = PJ.run_case(db, tmp_path, "model_sql_extra_column_when_listed", PJ.CASES["model_sql_extra_column_when_listed"])
    assert not r["published"] and r["approve"] == "unverified"
    c, s = make(db, tmp_path / "again", operators=False)
    case = PJ.CASES["model_sql_extra_column_when_listed"]
    s.actions.append({"action": "plan", "plan": case["plan"]})
    s.checks.append(case["items"])
    c.send(case["words"])
    s.sql.append(case["sql"])
    c.generate_sql()
    c.approve(c.run().run_id)
    assert c.last_withheld and "projection_exact" in c.last_withheld.get("failed", []), c.last_withheld
    assert "not requested, but in the result: credit" in " ".join(x["detail"] for x in c.last_withheld["checks"] if x["id"] == "projection_exact")


def test_an_analyst_edit_is_exact_and_not_removed_by_a_later_model_revision(db, tmp_path):
    case = PJ.CASES["one_requested_measure"]
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": case["plan"]})
    s.checks.append(case["items"])
    c.send(case["words"])
    edited = json.loads(json.dumps(c.ws.plan))
    edited["columns"].append(PJ.CREDIT())                                                    # the analyst adds a column in the editor
    assert c.edit_plan(edited)["action"] == "edited"
    assert [x["name"] for x in c.ws.plan["columns"]] == ["income", "credit"] and c.ws.plan["output"]["by"] == "analyst"
    at = len(c.ws.messages)
    s.actions.append({"action": "revise", "changes": changes(add_columns=[PJ.BUREAU()])})
    s.checks.append([need("the total income", ["column:income"]), need("the number of bureau credits", ["column:n_bureau"], message=at)])
    c.send("Also add the number of bureau credits.")
    names = [x["name"] for x in c.ws.plan["columns"]]
    assert "credit" in names, names                                                          # the analyst's column was not vetted again


def test_an_exact_plan_keeps_the_projection_through_restoration(db, tmp_path):
    case = PJ.CASES["several_requested_measures"]
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": case["plan"]})
    s.checks.append(case["items"])
    c.send(case["words"])
    c.generate_sql(reviewed=True)
    assert c.approve(c.pending().run_id)["action"] == "published"
    first = list(c.ws.get("dataset")["columns"])
    s.actions.append({"action": "restore", "which": "first", "id": "", "words": "", "rebuild": False})
    c.send("bring back my first dataset")
    assert c.ws.get("dataset")["columns"] == first == case["expect"]


def test_the_projection_helpers():
    items = [{"state": "active", "kind": "column", "quote": "income", "message": 0, "status": "resolved", "elements": ["column:income"]},
             {"state": "active", "kind": "column", "quote": "leave out the credit", "message": 0, "status": "resolved", "elements": ["column:credit"]}]
    p = {"columns": [{"name": "income"}, {"name": "credit"}, {"name": "extra"}], "group_by": [], "target": ""}
    got = R.requested_outputs(items, {0: "Give me income, but leave out the credit."}, p)
    assert got["mode"] == "exact" and got["requested"] == ["income"] and got["unrequested"] == ["credit", "extra"]     # leaving something out asks for nothing
    assert R.requested_outputs(items, {0: "Give me income and any other useful columns."}, p)["mode"] == "open"
    assert R.requested_outputs([{**items[0], "status": "unresolved"}], {0: "income"}, p)["undecided"]
    assert R.requested_outputs([], {0: "x"}, p)["mode"] == "open"
    assert C.introduced({"columns": [{"name": "a", "definition": "d", "sources": ["s"]}]}, {"columns": [{"name": "a", "definition": "d", "sources": ["s"]},
                                                                                                         {"name": "b", "definition": "d"}]}) == {"b"}


# ---------------------------------------------------------------------------------------------------------------- P1: intervals, strictness, clarification
@pytest.mark.parametrize("name", list(IV.CASES))
def test_interval_and_strictness_controls(name):
    fn, expect = IV.CASES[name]
    got, why = fn()
    assert got and all(g == expect for g in got), (name, got, why)                        # every requirement item of the case, not only the first


@pytest.mark.parametrize("name", list(CL.CASES))
def test_a_clarified_interval_is_built_when_the_plan_states_it_and_refused_when_it_does_not(db, tmp_path, name):
    filters, expect = CL.CASES[name]
    r = CL.flow(db, tmp_path / name, CL.REPLY, filters, CL.BOTH)
    got = r["generate"] + ("/" + r["approve"] if "approve" in r else "")
    assert r["asked_for_the_interval"] and got == expect, r


def test_interval_arithmetic_is_exact():
    c = IV.column(filters=[IV.flt(IV.DAYS, ">=", "-365"), IV.flt(IV.DAYS, "<=", "-180.5")])
    iv = R.interval_of(c)
    assert (iv.low, iv.high, iv.low_incl, iv.high_incl, iv.unit) == (Decimal(-365), Decimal("-180.5"), True, True, "days") and iv.two_sided() and iv.ends() == {Decimal(365), Decimal("180.5")}
    assert R.interval_of(IV.column(filters=[IV.flt(IV.DAYS, ">=", "abc")])) is None
    assert R.interval_of(IV.column(filters=[IV.flt(IV.DAYS, ">=", "-1"), IV.flt(IV.UPDATE, "<=", "-1")])) is None
    w = R.interval_of(IV.column(window={"column": IV.DAYS, "last": 90, "include_application": False}))
    assert (w.low, w.high) == (Decimal(-90), Decimal(-1))
    assert R.interval_of(IV.column()) is None
    assert Decimal("180.50000000000000001") != Decimal("180.5")


@pytest.mark.parametrize("quote,value,expect", [
    ("Only credits above 1000.", "1000", True), ("more than 30 days", "30", True), ("after 2020-01-01", "2020-01-01", True), ("under 5", "5", True),
    ("at least 3", "3", False), ("up to 10", "10", False), ("from 12", "12", False), ("1000 or more", "1000", False), ("no more than 7", "7", False),
    ("exactly 5", "5", None), ("between 4 and 9", "4", None), ("at least 3 and more than 3", "3", None), ("", "3", None)])
def test_strictness_is_read_from_the_users_words(quote, value, expect):
    assert R.strictness_of(quote, value) is expect


def test_a_number_that_ends_a_sentence_is_still_the_users_number():
    assert R.stated_in("1000", "Only credits above 1000.")
    assert R.stated_in("1000", "Only credits above 1000, please.") and not R.stated_in("1000", "Only credits above 10000.")
    assert not R.stated_in("1000", "Only credits above 1000.5.")


# ---------------------------------------------------------------------------------------------------------------- P2: authorization recovery after a failed refresh
def run_scenario(db, tmp_path, name):
    return RC.strip(RC.SCENARIOS[name](db, tmp_path), {}, name)


@pytest.mark.parametrize("name,steps", [
    ("codex_sequence", ["access_unavailable", "access_changed", "reply", "reply"]),
    ("repeated_failure", ["access_unavailable"] * 3 + ["access_changed", "reply"]),
    ("engine_level_failure", ["access_unavailable", "access_changed", "reply"]),
    ("later_recovery", ["access_unavailable", "access_unavailable", "access_changed"])])
def test_a_failed_refresh_never_serves_the_revoked_dictionary(db, tmp_path, name, steps):
    r = run_scenario(db, tmp_path, name)
    assert r["canary_seen_before_revocation"] > 0                                           # the value does reach the model while the grant stands (positive control)
    assert [x["returned"] for x in r["steps"]] == steps, r["steps"]
    assert r["timeouts_raised"] == r["failures_injected"]
    assert all(not x["dictionary_holds_canary"] for x in r["steps"]), r["steps"]
    assert r["leaked"] == {"canary_value": 0, "delivered_count": 0, "revoked_relation_named": 0}, r["leaked"]
    assert r["workspace_deliveries_after"] == 0


def test_a_pending_approval_does_not_run_while_the_refresh_fails_and_is_invalidated_after(db, tmp_path):
    r = run_scenario(db, tmp_path, "pending_approval")
    assert r["approve_attempts"] == ["access_unavailable", "access_unavailable", "access_changed"]
    assert r["while_failing"] == {"state": "awaiting_approval", "consumed": False}            # nothing happened to it while the context could not be read
    assert r["state_after"] == "approval_invalidated" and not r["approval_consumed"] and not r["approved_statement_executed"]
    assert r["requests"] == 0 and r["deliveries_after"] == 0


def test_an_unchanged_access_transient_failure_keeps_the_workspace(db, tmp_path):
    r = run_scenario(db, tmp_path, "unchanged_access_transient")
    assert r["failed_steps"] == ["access_unavailable"] * 3 and r["requests_while_unreadable"] == 0
    assert r["resumed_approval"] == "answered" and r["approved_statement_executed"]
    assert r["workspace_resets"] == 0 and r["deliveries_after"] == 1 and r["delivered_count_still_sent"]


def test_another_principal_recovering_never_receives_the_first_ones_context(db, tmp_path):
    r = run_scenario(db, tmp_path, "other_principal_recovery")
    for how, x in r.items():
        assert not x["workspace_opened_at_start"], how
        assert x["steps"] == ["access_unavailable", "access_unavailable", "access_changed", "reply"], (how, x["steps"])
        assert x["leaked_after_revocation"] == {"canary_value": 0, "delivered_count": 0, "revoked_relation_named": 0}, (how, x)
        assert x["before_revocation"]["delivered_count"] == 0 and not x["dictionary_holds_canary_after"]


def test_a_second_consultation_on_the_same_engine_re_reads_after_the_first_ones_failed_refresh(db, tmp_path):
    r = run_scenario(db, tmp_path, "shared_engine")
    assert r["c1_first_while_failing"] == "access_unavailable" and r["c2_next"] == "access_changed" and r["c1_then"] == "access_changed"
    assert r["canary_in_c2_requests"] == 0 and r["engine_holds_catalogue"]


def test_the_engine_holds_no_catalogue_after_a_failed_refresh(db):
    e = default_engine(db.reader_dsn, Script())
    assert e.tables and e.allowed and e._fp
    with RC.failing("engine", 1):
        with pytest.raises(psycopg.errors.QueryCanceled):
            e.refresh()
    assert e.tables == [] and e.samples == {} and e.allowed == set() and e._fp is None        # nothing authorized, nothing sampled, no fingerprint
    e.refresh()
    assert e.tables and e._fp


def test_discovery_commits_its_fingerprint_only_after_the_dictionary_is_read(db):
    c = Consultation(default_engine(db.reader_dsn, Script()), operators=True)
    before, values = c.disc._fp, c.disc.values_text()
    assert before and RC.CANARY in values
    c.engine._fp = "stale"                                                                    # the engine holds another catalogue than the one just read: a re-read is due
    with RC.failing("discovery", 1):
        with pytest.raises(psycopg.errors.QueryCanceled):
            c.disc.sync()
    assert c.disc._fp is None and c.disc._values == {} and c.disc._profiles == {}              # nothing is current, nothing of the earlier catalogue is cached
    c.disc.sync()
    assert c.disc._fp == c.engine._fp and RC.CANARY in c.disc.values_text()
