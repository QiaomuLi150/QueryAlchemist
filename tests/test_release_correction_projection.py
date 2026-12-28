"""Specification-to-SQL projection consistency (E3-PROJ). When a specification has been agreed, its key columns, features (by name) and, if declared, one target column are the explicit output
contract; the candidate statement must keep it (checked before approval, repaired once, never trimmed after the fact), and the delivered result is checked against it. Requests with no
established projection (a question, an exploratory request, a specification without features) are not constrained. Contract-level controls are offline; the end-to-end controls run the whole
consultation on the original database with a scripted model."""
import pytest

from nl2sql.consultation import contract as CT
from nl2sql.consultation import sqlcheck as SC
from nl2sql.consultation.controller import Consultation
from nl2sql.original_db import loader as L
from tests.consultation_support import SPEC_DELINQ, SQL_GOOD, Script, decision, engine_for, make_server, need_pg, sql_answer

SPEC = {**SPEC_DELINQ}                                        # key tradeline_id; features credit_limit, max_days_past_due; target declared
NO_TARGET = {**SPEC, "target": {"description": "", "source": ""}}


# ------------------------------------------------------------------------------------------------------------- the contract
def test_the_contract_is_derived_from_the_specification_and_only_when_a_projection_is_established():
    c = CT.from_spec(SPEC)
    assert c.keys == ("tradeline_id",) and c.features == ("credit_limit", "max_days_past_due") and c.target and c.established
    assert CT.from_spec({**SPEC, "features": []}).established is False                       # a key and a target but no features: nothing fixes the projection
    assert CT.from_spec({**SPEC, "grain_key": []}).established is False
    assert CT.from_spec(None) is None and CT.from_spec({"grain_key": [], "features": []}) is None
    assert CT.from_spec(NO_TARGET).target is False
    assert c.as_payload()["columns_in_order"] == ["tradeline_id", "credit_limit", "max_days_past_due"] and c.as_payload()["other_columns"] == "not allowed"


def codes(sql, spec):
    return sorted(f.code for f in CT.projection_findings(sql, spec))


def test_a_statement_that_keeps_the_contract_has_no_finding():
    assert codes(SQL_GOOD, SPEC) == []                                                          # key, two features and one target column
    assert codes("SELECT t.tradeline_id, t.credit_limit, 1 AS max_days_past_due FROM credit.credit_tradelines t", NO_TARGET) == []


def test_an_omitted_feature_or_key_is_a_defect():
    assert codes("SELECT t.tradeline_id, t.credit_limit FROM credit.credit_tradelines t", SPEC) == ["projection_missing"]
    assert codes("SELECT t.credit_limit, 1 AS max_days_past_due FROM credit.credit_tradelines t", SPEC) == ["projection_missing"]
    f = CT.projection_findings("SELECT t.tradeline_id, t.credit_limit FROM credit.credit_tradelines t", SPEC)[0]
    assert f.severity == "defect" and "max_days_past_due" in f.detail and "return exactly" in f.detail


def test_an_unrequested_column_is_a_defect_but_one_target_column_is_allowed():
    extra2 = "SELECT t.tradeline_id, t.credit_limit, 1 AS max_days_past_due, t.interest_rate, t.account_status FROM credit.credit_tradelines t"
    assert codes(extra2, SPEC) == ["projection_extra"]
    assert codes(extra2.replace(", t.account_status", ""), SPEC) == []                         # exactly one more: the target
    assert codes(extra2.replace(", t.account_status", ""), NO_TARGET) == ["projection_extra"]   # no target declared: nothing extra is allowed
    f = CT.projection_findings(extra2, SPEC)[0]
    assert "interest_rate" in f.detail and "account_status" in f.detail and f.severity == "defect"


def test_a_key_may_be_returned_under_an_alias_of_its_column_and_order_is_advisory():
    assert codes("SELECT t.tradeline_id AS account, t.credit_limit, 1 AS max_days_past_due FROM credit.credit_tradelines t", NO_TARGET) == []
    out = CT.projection_findings("SELECT t.credit_limit, t.tradeline_id, 1 AS max_days_past_due FROM credit.credit_tradelines t", NO_TARGET)
    assert [f.code for f in out] == ["projection_order"] and out[0].severity == "advisory"


def test_no_projection_claim_without_an_established_projection_or_when_columns_cannot_be_read():
    star = "SELECT * FROM credit.credit_tradelines"
    assert codes(star, SPEC) == []                                                              # a star cannot be read statically: the result check decides after execution
    assert codes("SELECT 1 AS tradeline_id, 2 AS whatever, 3 AS another", {**SPEC, "features": []}) == []        # not established: extras are not constrained
    assert codes("SELECT 1 AS anything, 2 AS whatever", None) == []
    assert codes("SELECT credit_limit FROM credit.credit_tradelines", {**SPEC, "features": []}) == ["projection_missing"]       # a declared key is still required
    assert codes("this is not sql", SPEC) == []


def test_the_statement_check_reports_the_projection_through_sqlcheck_only_with_a_specification():
    from nl2sql.original_db.loader import original_database  # noqa: F401  (documentation of the dependency only)
    import json
    from pathlib import Path
    from nl2sql.retrieval.relgraph import RelationalGraph
    cat = json.loads((Path(__file__).resolve().parents[1] / "nl2sql" / "original_db" / "data" / "catalog_metadata.json").read_text())
    tables = {t["table_id"]: {**t, "columns": [{"name": c["name"], "data_type": c["data_type"].lower()} for c in t["columns"]]} for t in cat["tables"]}
    graph = RelationalGraph(list(tables.values()))
    sql = "SELECT t.tradeline_id, t.credit_limit FROM credit.credit_tradelines t"
    assert any(f.code == "projection_missing" for f in SC.check(sql, tables, graph, "2026-10-31", SPEC))
    assert not any(f.code.startswith("projection") for f in SC.check(sql, tables, graph, "2026-10-31", None))        # a direct question has no contract


def test_the_result_property_reads_column_names_only():
    assert CT.result_property(["tradeline_id", "credit_limit", "max_days_past_due", "has_delinquency"], SPEC)[0] == "no_defect"
    assert CT.result_property(["tradeline_id", "credit_limit"], SPEC)[0] == "defect"
    st, detail = CT.result_property(["tradeline_id", "credit_limit", "max_days_past_due", "a", "b"], SPEC)
    assert st == "defect" and "a, b" in detail
    assert CT.result_property(["x"], None) is None
    st2, detail2 = CT.result_property(["tradeline_id", "anything", "else"], {**SPEC, "features": []})
    assert st2 == "no_defect" and "not constrained" in detail2


# ------------------------------------------------------------------------------------------------------------- end to end
@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    return L.load_original(server, "original_credit")


def new(db, **kw):
    s = Script()
    return Consultation(engine_for(db.reader_dsn, s), s, **kw), s


def start(c, s, spec=SPEC):
    s.push("decide", decision("specify", spec=spec))
    c.send("Build a dataset for my objective.")
    s.push("decide", decision("extract"))


OFF_CONTRACT = ("SELECT t.tradeline_id, t.credit_limit, t.account_status, t.interest_rate, COALESCE(d.max_days_past_due, 0) AS max_days_past_due FROM credit.credit_tradelines t LEFT JOIN "
                "(SELECT tradeline_id, MAX(days_past_due) AS max_days_past_due FROM collections.delinquency_events GROUP BY tradeline_id) d ON d.tradeline_id = t.tradeline_id")


@need_pg
def test_the_sql_step_is_told_the_agreed_columns(db):
    c, s = new(db)
    start(c, s)
    s.push("sql", sql_answer(SQL_GOOD))
    c.send("extract")
    ctx = s.calls("sql")[0][1]["content"]
    assert '"output_contract"' in ctx and '"columns_in_order":["tradeline_id","credit_limit","max_days_past_due"]' in ctx.replace(" ", "")
    assert "output_contract" in s.calls("sql")[0][0]["content"]                                   # and the instruction names it


@need_pg
def test_an_off_contract_statement_is_repaired_once_with_the_exact_problem_and_nothing_is_trimmed_afterwards(db):
    c, s = new(db)
    start(c, s)
    s.push("sql", sql_answer(OFF_CONTRACT))                                  # two columns that were not agreed
    s.push("sql", sql_answer(SQL_GOOD))                                      # the repaired statement
    r = c.send("extract")
    assert len(s.calls("sql")) == 2 and r.run_id and r.run_id in c.pending
    repair = s.calls("sql")[1][1]["content"]
    assert "projection_extra" in repair and "account_status" in repair and "interest_rate" in repair and "tradeline_id, credit_limit, max_days_past_due" in repair
    assert c.pending[r.run_id]["sql"] == CT.in_key_order(SQL_GOOD, SPEC_DELINQ)
    c.approve(r.run_id)
    d = c.delivered[r.run_id]
    assert list(d["columns"]) == ["tradeline_id", "credit_limit", "max_days_past_due", "has_delinquency"]          # exactly what the statement returned: no column added or removed afterwards
    rep = {p["name"]: p["status"] for p in d["report"]["properties"]}
    assert rep["projection"] == "no_defect" and rep["features"] == "no_defect" and rep["semantic_fidelity"] == "unestablished"


@need_pg
def test_a_statement_that_stays_off_contract_after_the_one_repair_is_refused_not_offered(db):
    c, s = new(db)
    start(c, s)
    s.push("sql", sql_answer(OFF_CONTRACT))
    s.push("sql", sql_answer(OFF_CONTRACT))
    r = c.send("extract")
    assert len(s.calls("sql")) == 2 and r.stop_reason == "checks_failed" and not c.pending and not r.run_id            # the existing bounded repair policy is unchanged: one repair, then refuse
    assert "projection_extra" in r.text and "OFF" not in r.text


@need_pg
def test_an_omitted_column_after_a_revision_is_caught_before_approval(db):
    c, s = new(db)
    start(c, s)
    s.push("sql", sql_answer(SQL_GOOD))
    r1 = c.send("extract")
    revised = {**SPEC, "features": SPEC["features"] + [{"name": "interest", "definition": "the account's interest rate", "sources": ["credit.credit_tradelines.interest_rate"]}]}
    s.push("decide", decision("specify", "Added interest.", spec=revised))
    c.send("Also add the interest rate.")
    out = c.approve(r1.run_id)                                                 # an approval of the earlier specification does nothing after the revision
    assert r1.run_id not in c.delivered and "ran" not in out.text.split("\n")[0].lower()
    s.push("decide", decision("extract"))
    s.push("sql", sql_answer(SQL_GOOD))                                         # the model forgets the new column
    fixed = SQL_GOOD.replace("AS has_delinquency", "AS has_delinquency, t.interest_rate AS interest")
    s.push("sql", sql_answer(fixed))
    r2 = c.send("extract")
    assert len(s.calls("sql")) == 3 and r2.run_id and "projection_missing" in s.calls("sql")[2][1]["content"] and "interest" in c.pending[r2.run_id]["sql"]


@need_pg
def test_requests_without_an_established_projection_are_not_constrained(db):
    c, s = new(db)
    s.push("decide", decision("lookup", lookup="How many credit accounts are there?"))
    s.push("sql", sql_answer("SELECT COUNT(*) AS n, MAX(credit_limit) AS biggest, MIN(credit_limit) AS smallest FROM credit.credit_tradelines"))
    r = c.send("How many credit accounts are there?")
    assert len(s.calls("sql")) == 1 and r.run_id                                     # a direct question: any projection
    c2, s2 = new(db)
    spec = {**SPEC, "features": []}
    start(c2, s2, spec)
    s2.push("sql", sql_answer("SELECT t.tradeline_id, t.account_status, t.interest_rate, t.credit_limit FROM credit.credit_tradelines t"))
    r2 = c2.send("extract")
    assert len(s2.calls("sql")) == 1 and r2.run_id                                   # key and target only: extras not constrained
