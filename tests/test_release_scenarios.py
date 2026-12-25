"""The release demonstration scenarios, replayed without a browser: scripted model, real embedded PostgreSQL (synthetic lending data), plain-SQL oracle.

What these pin (and the browser journeys in scripts/release/journeys.py show):
  A  a supported definition goes plan -> exact statement -> approval -> reviewed operators -> verified dataset whose values equal the oracle; no model wrote the SQL.
  B  (the M26-F recovery journey is pinned by tests/test_m26f.py; here: the held plan becomes buildable through two typed decisions that ask no model)
  C  an unsupported objective cannot be chosen; a plan that attaches the user's real words to the WRONG source column passes every native check and publishes a dataset that is
     right for the confirmed definition and wrong for the request; a revision (one model call, new approval) fixes it.
"""
import csv
import io
import json
import zipfile
from pathlib import Path
import sys

import psycopg
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "release"))
import scenarios as S                                   # noqa: E402
from nl2sql.consultant.data import LendingDB                  # noqa: E402
from nl2sql.consultant.service import Consultation, default_engine   # noqa: E402


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("release"), applicants=400, unlabeled=40) as d:
        yield d


def consultation(db, tmp_path, script):
    return Consultation(default_engine(db.reader_dsn, script), state_dir=tmp_path, operators=True)


def publish(c):
    c.generate_sql()
    run = c.run()
    assert run.state == "awaiting_approval", (run.state, run.error)
    assert c.approve(run.run_id)["action"] == "published"


def exported(c):
    z = zipfile.ZipFile(io.BytesIO(c.export()))
    rows = list(csv.reader(io.StringIO(z.read("dataset.csv").decode())))
    return rows, json.loads(z.read("specification.json")), z.read("query.sql").decode()


def rows_of(rows):
    return sorted((int(r[0]), round(float(r[1]), 4), int(float(r[2]))) for r in rows[1:])


def oracle(db, sql):
    with psycopg.connect(db.admin_dsn) as c:
        return sorted((int(a), round(float(b), 4), int(n)) for a, b, n in c.execute(sql).fetchall())


def test_a_supported_calculation_equals_the_oracle_and_no_model_wrote_the_sql(db, tmp_path):
    script, _ = S.preload("A")
    c = consultation(db, tmp_path, script)
    c.send(S.PROMPT_A)
    assert [o["feasibility"] for o in c.ws.options] == ["feasible", "unsupported"]            # code overrides the model: no calendar dates in this data
    c.select(0)
    assert c.ws.plan["output"]["mode"] == "exact" and [x["name"] for x in c.ws.plan["columns"]] == ["income", "n_credits"]
    assert c.ws.plan["columns"][0]["basis"]["quote"] == "the income"                          # the user's own words
    publish(c)
    rows, spec, sql = exported(c)
    assert rows[0] == ["sk_id_curr", "income", "n_credits"]
    assert rows_of(rows) == oracle(db, S.ORACLE_365)
    assert "days_credit < -365" in sql.replace("  ", " ")
    assert spec["output_contract"]["grounding"]["income"]["quote"] == "the income"
    assert not script.actions and not script.checks                                          # every scripted reply was used, nothing else asked


def test_c_an_unsupported_objective_cannot_be_chosen(db, tmp_path):
    script, _ = S.preload("C")
    c = consultation(db, tmp_path, script)
    out = c.send(S.PROMPT_C1)
    # V1.2 (policy change, disclosed): an unsupported objective is no longer an option the model must label "unsupported"; a typed capability decision answers it, quotes the words
    # the user wrote, states the catalog fact, and asks the model nothing (before V1.2 the same request produced one model-labelled unsupported option)
    assert out["action"] == "capability_gap" and c.ws.plan is None and not c.ws.options and len(script.seen) == 0
    assert "forecast next quarter" in out["gaps"][0]["quote"].lower() and "Not supported by this data" in c.ws.messages[-1]["text"]


def test_c_real_words_on_the_wrong_column_pass_every_check_and_are_wrong_for_the_request(db, tmp_path):
    script, _ = S.preload("C")
    script.actions.pop(0)                                                                      # V1.2: the first scripted reply was for PROMPT_C1, which the capability gate now answers without a model
    c2 = consultation(db, tmp_path / "2", script)                                              # "New consultation": same engine and model, a fresh workspace
    c2.send(S.PROMPT_C2)
    assert c2.ws.plan and [x["sources"][0] for x in c2.ws.plan["columns"]][0] == "hc.application.amt_credit"
    publish(c2)
    validation = c2.ws.get("validation")
    assert not [x["id"] for x in validation["checks"] if x["status"] == "fail"]               # native verification raises no objection
    rows, _, _ = exported(c2)
    want, got = oracle(db, S.ORACLE_365), rows_of(rows)
    assert len(got) == len(want) and sum(a != b for a, b in zip(got, want)) > 0.9 * len(want)        # computed as confirmed, wrong for the request
    n = len(script.seen)
    c2.send(S.REVISION_C2)
    assert len(script.seen) > n                                                                # a source-column fix needs the model
    publish(c2)
    assert rows_of(exported(c2)[0]) == oracle(db, S.ORACLE_365)


def test_b_the_held_plan_is_resolved_by_typed_decisions_that_ask_no_model(db, tmp_path):
    script, _ = S.preload("B")
    c = consultation(db, tmp_path, script)
    c.send(S.PROMPT_B)
    assert c.ws.plan                                                                           # the plan exists (the build is held: nothing below has run yet)
    n = len(script.seen)
    c.resolve_output(deliver={"credit": False})
    c.set_period(column="n_credits", field="hc.bureau.days_credit", relation="older", a="914", a_incl=False)
    assert len(script.seen) == n                                                               # two typed decisions, zero model requests
    publish(c)
    assert rows_of(exported(c)[0]) == oracle(db, S.ORACLE_914)
