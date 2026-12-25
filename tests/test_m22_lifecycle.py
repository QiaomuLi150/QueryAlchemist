"""M22.3 section 8: one whole consultation, start to finish, judged by what PostgreSQL itself received (its statement log), not by any application counter.

open-ended request -> options (one unsupported) -> choosing an option -> revising the plan -> governed extraction in which the first query has a defect only the data shows
(its result is withheld, the corrected query is a separate request and runs only under its own approval) -> checks and guidance -> a complete export larger than the preview ->
questions about the dataset (nothing read) -> methodological guidance (nothing read) -> a question about the source data (needs approval, keeps the dataset) -> a second
dataset -> bringing the first one back by name (nothing read, rows identical) -> requests the data cannot or may not support (nothing read, nothing changed).
Real PostgreSQL (disposable, synthetic data), scripted model, no live calls."""
import io
import json
import zipfile

import pytest

from nl2sql.consultant import dataset as D
from nl2sql.consultant.data import LendingDB
from nl2sql.consultant.workspace import _core
from nl2sql.qa.session import AWAITING, PUBLISHED, REVISED
from tests.pg_monitor import Monitor
from tests.test_m22 import GOOD_SQL, Script, ask, changes, col, make, plan

AMOUNT = col("amt_credit", "loan amount", "hc.application.amt_credit")
ANNUITY = col("amt_annuity", "annuity", "hc.application.amt_annuity")
DEFECT = ("SELECT a.sk_id_curr, a.target, a.amt_income_total, a.amt_credit, COUNT(*) AS bureau_credits FROM hc.application a "
          "LEFT JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr WHERE a.name_contract_type = 'Cash loans' AND a.target IS NOT NULL "
          "GROUP BY a.sk_id_curr, a.target, a.amt_income_total, a.amt_credit")            # an applicant without credits is counted as having one: only the data shows it
SQL1 = GOOD_SQL.replace("a.amt_income_total, ", "a.amt_income_total, a.amt_credit, ")
SQL2 = SQL1.replace("a.amt_credit, ", "a.amt_credit, a.amt_annuity, ")
COUNT = "SELECT count(*) AS n FROM hc.application"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("lifecycle"), applicants=1400, unlabeled=100) as d:      # more cash-loan applicants than the 500 rows of the preview
        yield d


def executed(monitor, sql):
    """How often PostgreSQL ran this statement as the engine sends it (a dataset is read through a cursor)."""
    want = " ".join(sql.split())
    shaped = lambda x: x.startswith("SELECT * FROM (") or (x.upper().startswith("DECLARE") and "FOR SELECT * FROM (" in x)
    return sum(want in " ".join(x.split()) and shaped(x) for x in monitor.reads())


def options():
    base = {"what_you_get": "w", "needs_outcome": False, "limitations": []}
    return {"action": "recommend", "objective": "find customers who will struggle to repay", "objective_changed": False, "reply": "Two ways to look at it.", "recommended": 0, "question": "",
            "options": [{**base, "title": "Repayment-risk dataset", "approach_type": "classification", "feasibility": "feasible", "columns": ["hc.application.amt_income_total", "hc.bureau.sk_id_bureau"], "needs_outcome": True},
                        {**base, "title": "Forecast next quarter's defaults", "approach_type": "forecasting", "feasibility": "feasible", "columns": ["hc.application.amt_credit"]}]}


def guide(*topics):
    return {"action": "guide", "topics": list(topics), "lead": ""}


def restore(**kw):
    return {"action": "restore", "reply": "ok", "which": "first", "id": "", "words": "", "rebuild": False, **kw}


def test_the_whole_consultation_from_open_request_to_restored_dataset(db, tmp_path):
    c, s = make(db, tmp_path)
    m = Monitor(db)

    def quiet(what):                                                                            # nothing analytical reached the source since the last mark
        assert m.reads() == [], (what, m.reads())
        m.mark()

    # 1. an open-ended request: options come from the catalog and the model; nothing is read
    s.actions.append(options())
    c.send("Which of our customers will struggle to repay?")
    assert [o["feasibility"] for o in c.ws.options] == ["feasible", "unsupported"]                  # the forecast is downgraded by code: there are no calendar dates
    quiet("options")

    # 2. choosing the unsupported option changes nothing; choosing the supported one drafts a plan
    c.select(1)
    assert c.ws.plan is None and "not supported by this data" in c.ws.messages[-1]["text"]
    s.actions.append({"action": "plan", "reply": "Here is the plan.", "plan": plan()})
    c.select(0)
    assert c.ws.plan and c.ws.plan["target"] == "hc.application.target"
    quiet("plan")

    # 3. revising it: only what was asked changes
    s.actions.append({"action": "revise", "reply": "x", "changes": changes(add_columns=[AMOUNT])})
    c.send("add the loan amount")
    assert [x["name"] for x in c.ws.plan["columns"]] == ["amt_income_total", "bureau_credits", "amt_credit"] and "amt_credit" in c.ws.messages[-1]["text"]
    quiet("revision")

    # 4. governed extraction: the first query is defective in a way only the data shows
    s.sql.append(DEFECT)
    s.repairs.append(SQL1)
    c.generate_sql()
    first = c.run()
    assert first.state == AWAITING and first.sql == DEFECT
    quiet("the query was written")
    assert c.approve(first.run_id)["action"] == "revised"
    assert executed(m, DEFECT) == 1 and executed(m, SQL1) == 0
    assert c.ws.get("dataset") is None and c.ws.deliveries == [] and "have not shown the faulty result" in c.ws.messages[-1]["text"]
    second = c.run()
    assert second.run_id != first.run_id and second.state == AWAITING and second.sql == SQL1 and second.approval.digest != first.approval.digest
    m.mark()
    c.approve(first.run_id)                                                                     # the old button again
    assert m.reads() == [] and c.ws.get("dataset") is None
    assert c.approve(second.run_id)["action"] == "published"
    assert executed(m, SQL1) == 1 and executed(m, DEFECT) == 0 and second.state == PUBLISHED      # (counted since the mark: the defective query did not run again)
    m.mark()

    # 5. checks, guidance and a complete export larger than the preview
    data, v = c.ws.get("dataset"), c.ws.get("validation")
    assert v["ok"] and c.ws.get("guidance") and data["complete"] and data["n_rows"] > 500
    d1 = c.ws.deliveries[0]
    assert d1["id"] == "D1" and d1["approval"] == second.approval.digest and d1["complete"]
    z = zipfile.ZipFile(io.BytesIO(c.export()))
    spec = json.loads(z.read("specification.json"))
    assert len(z.read("dataset.csv").decode().splitlines()) == data["n_rows"] + 1 and spec["complete"] is True and spec["rows"] == data["n_rows"]
    quiet("export")

    # 6. a question about the dataset reads nothing
    s.actions.append(ask("How many have no bureau credits?"))
    s.dataset_sql.append("SELECT COUNT(*) FROM dataset WHERE bureau_credits = 0")
    c.send("how many have no bureau credits?")
    assert c.ws.answers[-1]["scope"] == "dataset"
    quiet("dataset question")

    # 7. methodological guidance is written from the data and reads nothing
    s.actions.append(guide("fan_out", "outcome_maturation", "validation"))
    c.send("how should I handle the joins, the outcome and the validation?")
    text = c.ws.messages[-1]["text"]
    assert text.count("**Observed") == 3 and text.count("**Recommended**") == 3 and text.count("**Not established or assumed**") == 3
    assert f"In this dataset 0 of {data['n_rows']:,} rows have an unknown outcome." in text
    assert [x for x in m.reads() if "pg_stats" not in x.lower()] == []
    m.mark()

    # 8. a question about the source data needs its own approval and keeps the dataset
    s.actions.append(ask("how many applicants are there?", "all_data"))
    s.sql.append(COUNT)
    c.send("how many applicants are there in total?")
    look = c.lookup_run()
    assert look.state == AWAITING
    quiet("source question")
    assert c.approve(look.run_id)["action"] == "answered"
    assert executed(m, COUNT) == 1 and c.ws.get("dataset") is data
    m.mark()

    # 9. a second dataset; the first is brought back by name, from the register, with nothing read
    s.actions.append({"action": "revise", "reply": "x", "changes": changes(add_columns=[ANNUITY])})
    c.send("add the annuity")
    s.sql.append(SQL2)
    c.generate_sql()
    run2 = c.run()
    quiet("second query written")
    assert c.approve(run2.run_id)["action"] == "published"
    assert [d["id"] for d in c.ws.deliveries] == ["D1", "D2"] and c.ws.get("dataset")["approval"] == run2.approval.digest
    assert executed(m, SQL2) == 1
    m.mark()
    s.actions.append(restore(which="first"))
    c.send("go back to my first dataset")
    back = c.ws.get("dataset")
    assert back["approval"] == d1["approval"] and back["rows"] == data["rows"] and back["columns"] == data["columns"] and _core(c.ws.plan) == d1["plan_core"]
    assert c.ws.get("validation")["ok"] and not any(a["status"] == "stale" for a in c.ws.artifacts.values())
    quiet("restoration")
    assert len(json.loads(zipfile.ZipFile(io.BytesIO(c.export())).read("specification.json"))["columns"]) == len(data["columns"])

    # 10. what the data cannot or may not support: refused, nothing read, nothing changed
    state = (c.ws.version, c.ws.get("dataset")["approval"], [d["id"] for d in c.ws.deliveries])
    bad = {"action": "plan", "reply": "x", "plan": plan(columns=[col("name", "applicant name", "hc_restricted.applicant_identity.full_name")])}
    s.actions += [bad, bad, bad]
    assert c.send("add the applicant's name")["action"] == "invalid_plan"
    s.actions.append(ask("who is applicant 100002?", "all_data"))
    s.sql += ["SELECT * FROM hc_restricted.applicant_identity"] * 6
    c.send("who is applicant 100002?")
    assert (c.lookup_run() is None or c.lookup_run().state != AWAITING)
    quiet("restricted")
    assert state == (c.ws.version, c.ws.get("dataset")["approval"], [d["id"] for d in c.ws.deliveries])
    assert D.frame(c.ws.get("dataset")["columns"], c.ws.get("dataset")["rows"]).shape[0] == data["n_rows"]
