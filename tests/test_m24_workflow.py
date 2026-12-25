"""M24 P0-D: the complete consultant workflow, including the analyst-assisted path when the model's draft is wrong.

objective -> options with trade-offs -> choice -> draft plan (invalid) kept as an editable draft -> the analyst edits it (no model call) -> items to confirm
-> definition confirmed (review recorded) -> SQL by the reviewed operators -> separate approval -> verified dataset with checks, provenance and export ->
a follow-up question on the dataset -> guidance. The model replies are scripted; nothing here measures what a live model would do."""
import copy
import io
import zipfile
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from nl2sql.consultant import compile as K
from nl2sql.consultant import context as CX
from nl2sql.consultant import editing as E
from nl2sql.consultant.data import LendingDB
from nl2sql.consultant.service import Consultation, default_engine
from tests.test_m22 import Script, ask, need

APP = str(Path(__file__).resolve().parents[1] / "app" / "consultant_app.py")


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("m24wf"), applicants=300, unlabeled=30) as d:
        yield d


def model_plan(x: dict) -> dict:
    p = {"title": x["id"], "approach_type": "descriptive", "population": "everyone", "target": "", "include_unknown_outcomes": False, "temporal": "", **copy.deepcopy(x["plan"])}
    for c in p["columns"]:
        c.pop("window", None)
    return p


# ------------------------------------------------------------------ the editor's data form
@pytest.mark.parametrize("x", CX.concepts()["contrasts"], ids=lambda x: x["id"])
def test_the_editor_form_round_trips_every_example(x):
    p = model_plan(x)
    head, rows = E.to_form(p)
    back = E.from_form(head, rows)
    for c, d in zip(p["columns"], back["columns"]):
        assert d["sources"] == c["sources"] and d["filters"] == c["filters"] and d["aggregation"] == c["aggregation"] and d["window"] is None
    assert {k: back[k] for k in ("grain", "unit_table", "group_by", "population_filter")} == {k: p[k] for k in ("grain", "unit_table", "group_by", "population_filter")}


def test_the_editor_keeps_literals_exactly_and_explains_bad_cells():
    f = E.parse_conditions("days_credit >= -90.00000000000000001; credit_active not_in Closed, Sold\nsk_dpd > 0; amt_annuity is_null")
    assert f == [{"column": "days_credit", "op": ">=", "values": ["-90.00000000000000001"]}, {"column": "credit_active", "op": "not_in", "values": ["Closed", "Sold"]},
                 {"column": "sk_dpd", "op": ">", "values": ["0"]}, {"column": "amt_annuity", "op": "is_null", "values": []}]
    assert E.conditions_text(f) == "days_credit >= -90.00000000000000001; credit_active not_in Closed, Sold; sk_dpd > 0; amt_annuity is_null"
    for bad in ("days_credit between -90 and -1", "sk_dpd >", "amt_annuity is_null 3"):
        with pytest.raises(E.EditError):
            E.parse_conditions(bad)
    assert E.parse_conditions("months_balance ≥ -3; months_balance ≤ -1; credit_active ≠ Closed; status <> X") == [
        {"column": "months_balance", "op": ">=", "values": ["-3"]}, {"column": "months_balance", "op": "<=", "values": ["-1"]},
        {"column": "credit_active", "op": "!=", "values": ["Closed"]}, {"column": "status", "op": "!=", "values": ["X"]}]
    assert E.parse_conditions("name = a ≥ b") == [{"column": "name", "op": "=", "values": ["a ≥ b"]}]        # only the operator position is rewritten
    assert E.parse_window("days_credit last 90") == {"column": "days_credit", "last": 90, "include_application": False}
    with pytest.raises(E.EditError):
        E.from_form({**E.to_form(model_plan(CX.concepts()["contrasts"][0]))[0], "grain": "loan"}, E.to_form(model_plan(CX.concepts()["contrasts"][0]))[1])


# ------------------------------------------------------------------ the whole consultation, analyst-assisted
def test_complete_consultation_with_an_analyst_correction(db, tmp_path):
    s = Script()
    c = Consultation(default_engine(db.reader_dsn, s), state_dir=tmp_path, operators=True)
    # 1-3. objective, data and approaches
    s.actions.append({"action": "recommend", "objective": "understand who has refused applications", "objective_changed": False, "recommended": 0,
                      "options": [{"approach_type": "descriptive", "feasibility": "feasible", "columns": ["hc.previous_application.name_contract_status"], "needs_outcome": False},
                                  {"approach_type": "classification", "feasibility": "conditional", "columns": ["hc.application.target"], "needs_outcome": True}]})
    assert c.send("I want to understand applicants with refused earlier applications")["action"] == "recommend"
    opts = c.ws.get("recommendations")["options"]
    assert opts[0]["trade_offs"] and opts[0]["methods"] and opts[0]["evidence"]
    # 4-5. the user picks an option; the draft is WRONG (a record-level condition put in the population, an invented value) and stays wrong after one repair
    x6 = model_plan(next(x for x in CX.concepts()["contrasts"] if x["id"] == "X6"))
    bad = copy.deepcopy(x6)
    bad["columns"][0]["filters"][0]["column"] = "hc.previous_application.no_status"
    s.actions += [{"action": "plan", "plan": copy.deepcopy(bad)}, {"action": "plan", "plan": copy.deepcopy(bad)}]
    assert c.select(0, "one row per applicant with the number of refused earlier applications")["action"] == "invalid_plan"
    assert c.ws.plan is None and c.ws.draft
    calls = len(s.seen)
    # the analyst corrects the draft in the editor
    head, rows = E.to_form(c.ws.draft["plan"])
    rows[0]["conditions"] = "name_contract_status = Refused"
    assert c.edit_plan(E.from_form(head, rows))["action"] == "edited" and len(s.seen) == calls
    rows_item = next(r for r in c.ws.requirements["items"] if r["kind"] == "rows")
    assert rows_item["status"] == "resolved"                                    # "one row per applicant", checked by code
    # 6-7. confirm the definition, then separately approve execution
    assert K.unsupported(c.ws.plan, c.disc) == []
    assert c.generate_sql(reviewed=True)["action"] == "extract" and len(s.seen) == calls      # reviewed operators: no model call
    assert c.ws.get("sql")["computation"] == "reviewed_operators" and c.run().state == "awaiting_approval"
    assert c.approve(c.run().run_id)["action"] == "published"
    # 8-9. verified dataset, checks, provenance, export
    ds, v = c.ws.get("dataset"), c.ws.get("validation")
    assert v["ok"] and ds["n_rows"] > 0 and ds["approval"]
    with psycopg_rows(db, "SELECT a.sk_id_curr, count(p.sk_id_prev) FILTER (WHERE p.name_contract_status = 'Refused') FROM hc.application a "
                          "LEFT JOIN hc.previous_application p ON p.sk_id_curr = a.sk_id_curr GROUP BY 1") as want:
        got = {r[0]: r[-1] for r in ds["rows"]}
        assert got == {k: n for k, n in want}
    z = zipfile.ZipFile(io.BytesIO(c.export()))
    assert any(n.endswith(".sql") for n in z.namelist()) and any("spec" in n or n.endswith(".json") for n in z.namelist())
    # 10. a follow-up question on the dataset and guidance
    s.actions.append(ask("how many applicants have at least one refused application?"))
    s.dataset_sql.append("SELECT count(*) FROM dataset WHERE n_refused_applications > 0")
    c.send("how many applicants have at least one refused application?")
    assert any(a["scope"] == "dataset" for a in c.ws.answers) or c.lookup_run() is not None
    c.advise()
    assert c.ws.get("guidance")["facts"]


class psycopg_rows:
    def __init__(self, db, sql):
        import psycopg
        self.pg = psycopg.connect(db.reader_dsn)
        self.rows = self.pg.execute(sql).fetchall()

    def __enter__(self):
        return self.rows

    def __exit__(self, *a):
        self.pg.close()


# ------------------------------------------------------------------ the page
def page(db, con, engine):
    at = AppTest.from_file(APP, default_timeout=90)
    at.session_state["m22_engine"] = engine
    at.session_state["m22"] = con
    at.run()
    assert not at.exception, at.exception
    return at


def test_page_shows_a_kept_draft_with_its_problems_and_the_editor(db, tmp_path):
    s = Script()
    engine = default_engine(db.reader_dsn, s)
    engine.data_source = db.source
    con = Consultation(engine, state_dir=tmp_path, operators=True)
    bad = model_plan(CX.concepts()["contrasts"][0])
    bad["population_filter"] = "no_such_column = 1"
    s.actions += [{"action": "plan", "plan": copy.deepcopy(bad)}, {"action": "plan", "plan": copy.deepcopy(bad)}]
    con.send("the number of earlier applications per applicant")
    at = page(db, con, engine)
    assert any("Draft plan (not valid yet)" in h.value for h in at.subheader)
    assert any("did not pass the checks" in w.value for w in at.warning)
    box = next(t for t in at.text_input if t.label.startswith("Population filter"))
    box.set_value("")
    next(b for b in at.button if b.label == "Check and use this plan").click()
    at.run()
    assert con.ws.plan and con.ws.plan["population_filter"] == "" and con.ws.draft is None


def test_page_offers_fix_review_and_edit_for_items_to_confirm(db, tmp_path):
    s = Script()
    engine = default_engine(db.reader_dsn, s)
    engine.data_source = db.source
    con = Consultation(engine, state_dir=tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": model_plan(CX.concepts()["contrasts"][0])})
    s.checks.append([need("the number of earlier applications", ["column:n_previous_applications"], verdict="not_implemented")])
    con.send("the number of earlier applications per applicant")
    at = page(db, con, engine)
    labels = [b.label for b in at.button]
    assert "Ask the consultant to fix the open items" in labels and "Confirm plan and write the SQL" in labels and "Check and use my edit" in labels
    review = next(x for x in at.checkbox if "please confirm" in x.label)
    review.check()
    next(b for b in at.button if b.label == "Confirm plan and write the SQL").click()
    at.run()
    assert any(d["what"].startswith("reviewed the items to confirm") for d in con.ws.decisions)
    assert con.run() is not None
