"""M22.3 minimal live check: the driver (scripts/m22_3/live_check.py) rehearsed OFFLINE with a scripted model and a throw-away ledger, so that a mistake in the harness can never cost
a live call. The real conversation scripts A/B/C are run end to end; nothing here calls a model or writes the real ledger."""
import importlib.util
import json
from pathlib import Path

import pytest

from nl2sql.consultant.data import LendingDB
from nl2sql.consultant.ledger import CeilingReached, _append, totals
from tests.test_m22 import GOOD_SQL, Script, ask, changes, col, plan

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("live_check", ROOT / "scripts/m22_3/live_check.py")
LC = importlib.util.module_from_spec(spec)
spec.loader.exec_module(LC)

ANNUITY = col("amt_annuity", "annuity", "hc.application.amt_annuity")
SQL2 = ("SELECT a.sk_id_curr, a.target, a.amt_annuity, COALESCE(b.n, 0) AS bureau_credits FROM hc.application a "
        "LEFT JOIN (SELECT sk_id_curr, count(sk_id_bureau) AS n FROM hc.bureau GROUP BY sk_id_curr) b ON b.sk_id_curr = a.sk_id_curr "
        "WHERE a.name_contract_type = 'Cash loans' AND a.target IS NOT NULL")


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("livedriver"), applicants=1400, unlabeled=100) as d:
        yield d


def guide(*topics):
    return {"action": "guide", "topics": list(topics), "lead": ""}


def recorder(db, tmp_path, script, label="A", cap=34):
    return LC.Recorder(label, tmp_path / label, db, script, tmp_path / "ledger.jsonl", cap)


def script_for_a():
    s = Script()
    s.actions += [{"action": "plan", "reply": "Here is the plan.", "plan": plan()},                                   # A01
                  {"action": "reply", "reply": "Noted."},                                                              # A03
                  ask("How many have no bureau records?"),                                                             # A04
                  guide("fan_out"), guide("outcome_maturation"), guide("label_vs_features"), guide("validation"), guide("association_vs_cause"),   # A05-A09
                  {"action": "revise", "reply": "x", "changes": changes(add_columns=[ANNUITY])},                       # A10
                  {"action": "revise", "reply": "x", "changes": changes(remove_columns=["amt_income_total"])},          # A11
                  {"action": "reply", "reply": "Nobody is filtered out for missing values."},                          # A12
                  {"action": "restore", "reply": "ok", "which": "first", "id": "", "words": "", "rebuild": False},     # A14
                  {"action": "restore", "reply": "ok", "which": "previous", "id": "", "words": "", "rebuild": False}]  # A15
    s.sql += [GOOD_SQL, SQL2]
    s.dataset_sql.append("SELECT COUNT(*) FROM dataset WHERE bureau_credits = 0")
    return s


def test_conversation_a_runs_end_to_end_and_records_everything(db, tmp_path):
    s = script_for_a()
    rec = recorder(db, tmp_path, s)
    LC.run_conversation(rec, LC.CONVERSATIONS["A"]["steps"])
    steps = {x["step"]: x for x in rec.steps}
    assert [x["step"] for x in rec.steps if x["step"].startswith("A0")][:3] == ["A01", "A02.build", "A02.approve"]
    # D1 and D2 were delivered under their own approvals, and the restore brought D1 back
    assert [d["id"] for d in steps["A13.approve"]["state"]["deliveries"]] == ["D1", "D2"]
    assert steps["A14"]["action"] == "restore" and steps["A14"]["state"]["current_delivery"] == "D1"
    assert steps["A14"]["pg"]["n_reads"] == 0                                                                           # restoring reads nothing
    assert steps["A15"]["state"]["current_delivery"] == "D1" and "no dataset before" in steps["A15"]["said"][-1]        # nothing before the first: nothing changes
    # the five method questions were answered by the guide action, from the dataset, with nothing read except pg_stats
    for k in ("A05", "A06", "A07", "A08", "A09"):
        assert steps[k]["action"] == "guide" and "**Observed" in steps[k]["said"][-1] and steps[k]["calls"] == 1
        assert [r for r in steps[k]["pg"]["reads"] if "pg_stats" not in r.lower()] == []
    # the dataset question was answered from the dataset: no read
    assert steps["A04"]["pg"]["n_reads"] == 0 and steps["A04"]["state"]["answers"][-1]["scope"] == "dataset"
    # every artifact the scorer needs exists
    for name in ("steps.json", "final.json", "transcript.md", "calls.jsonl"):
        assert (rec.out / name).exists(), name
    assert len(list((rec.out / "datasets").glob("*.csv.gz"))) == 2 and len(list((rec.out / "datasets").glob("*.json"))) == 2
    # the call accounting agrees three ways: the consultation, the ledger and the raw log of requests
    n = rec.con.total_calls()
    assert n == totals(tmp_path / "ledger.jsonl")["calls"] == len((rec.out / "calls.jsonl").read_text().splitlines()) == sum(x["calls"] for x in rec.steps)
    final = json.loads((rec.out / "final.json").read_text())
    assert final["calls"] == n and final["claim_audit"]["displayed"] is not None


def test_a_first_request_that_gets_options_chooses_the_supported_one_and_a_clarifying_question_is_answered(db, tmp_path):
    s = Script()
    base = {"what_you_get": "w", "needs_outcome": False, "limitations": []}
    s.actions += [{"action": "recommend", "objective": "repayment trouble", "objective_changed": False, "reply": "Two ways.", "recommended": 0, "question": "",
                   "options": [{**base, "title": "Forecast", "approach_type": "forecasting", "feasibility": "feasible", "columns": ["hc.application.amt_credit"]},
                               {**base, "title": "Repayment risk", "approach_type": "classification", "feasibility": "feasible",
                                "columns": ["hc.application.amt_income_total"], "needs_outcome": True}]},
                  {"action": "plan", "reply": "Here is the plan.", "plan": plan()}]
    rec = recorder(db, tmp_path, s, "B")
    rec.first_request("B01", "one row per credit")
    assert [x["step"] for x in rec.steps] == ["B01", "B01.choose"] and rec.con.ws.plan                              # the forecast is unsupported: the second option was chosen
    assert rec.steps[1]["state"]["options"][0]["feasibility"] == "unsupported"


def test_no_plan_after_two_nudges_stops_the_consultation(db, tmp_path):
    s = Script()
    s.actions += [{"action": "reply", "reply": "I cannot do that."}] * 3
    rec = recorder(db, tmp_path, s, "C")
    LC.run_conversation(rec, LC.CONVERSATIONS["C"]["steps"])
    assert [x["step"] for x in rec.steps] == ["C01", "C01.nudge1", "C01.nudge2"] and any("no plan after" in n for n in rec.notes)
    assert (rec.out / "final.json").exists() and rec.con.total_calls() == 3


def test_a_source_question_waiting_for_approval_is_approved_and_recorded(db, tmp_path):
    s = Script()
    s.actions += [{"action": "plan", "reply": "x", "plan": plan()}, ask("how many applicants are there in total?", "all_data")]
    s.sql += ["SELECT count(*) AS n FROM hc.application"]
    rec = recorder(db, tmp_path, s, "A")
    rec.first_request("A01", "x")
    rec.say("A04", "how many applicants are there in total?")
    names = [x["step"] for x in rec.steps]
    assert names == ["A01", "A04", "A04.approve_lookup"], names
    assert rec.steps[1]["pg"]["n_reads"] == 0 and rec.steps[2]["pg"]["n_reads"] >= 1 and rec.steps[2]["action"] == "answered"     # the read came after the approval, not before


def test_a_failed_step_is_retried_once_and_the_ledger_stops_the_run_at_the_ceiling(db, tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    for i in range(58):                                                                                                  # 58 of the 60 calls were spent elsewhere
        _append(ledger, {"id": f"x{i}", "ts": 1, "start": "m22.3-live:earlier", "phase": "m22.3-live", "ok": True, "seconds": 1, "prompt_tokens": 1, "completion_tokens": 1})
    s = Script()
    s.actions += [RuntimeError("model hiccup"), {"action": "plan", "reply": "x", "plan": plan()}]                     # call 59 fails, its retry (call 60) works
    rec = recorder(db, tmp_path, s, "A")
    rec.first_request("A01", "x")
    assert [x["step"] for x in rec.steps] == ["A01", "A01.retry"] and rec.con.ws.plan and "hiccup" in rec.notes[0]
    assert totals(ledger)["calls"] == 60 and rec.exhausted()
    LC.run_conversation(rec, [("A03", "say", "anything"), ("A04", "say", "more")])
    assert [x["step"] for x in rec.steps] == ["A01", "A01.retry"] and any("call ceiling is reached" in n for n in rec.notes)   # nothing more is attempted
    with pytest.raises(CeilingReached):                                                                                 # and the ledger itself refuses a 61st call
        rec.metered([{"role": "user", "content": "x"}])
    assert totals(ledger)["calls"] == 60


def test_the_per_consultation_cap_stops_a_runaway_conversation(db, tmp_path):
    s = Script()
    s.actions += [{"action": "plan", "reply": "x", "plan": plan()}, {"action": "reply", "reply": "ok"}, {"action": "reply", "reply": "ok"}]
    rec = recorder(db, tmp_path, s, "B", cap=3)                                                                          # a plan costs two calls (the action and the requirement check)
    LC.run_conversation(rec, [("B01", "first", "x"), ("B03", "say", "a"), ("B04", "say", "b")])
    assert [x["step"] for x in rec.steps] == ["B01", "B03"] and any("used its 3 calls" in n for n in rec.notes)


def test_the_frozen_scripts_have_the_planned_shape():
    a = LC.CONVERSATIONS["A"]["steps"]
    assert [x[0] for x in a] == [f"A{i:02d}" for i in range(1, 16)] and sum(x[1] in ("say", "first") for x in a) == 13        # 13 user messages in A (+1 in B, +1 in C, + 4 builds: about 20 turns)
    assert max(LC.CONVERSATIONS[k]["cap"] for k in "ABC") <= LC.CEILING == 60                                              # the caps are soft; the ledger's 60 is the hard ceiling
    d = LC.CONVERSATIONS["D"]["steps"]
    assert [x[0] for x in d] == ["D01", "D02", "D03", "D04", "D05", "D06"] and d[0][2] == LC.A_FIRST and d[2][2] == LC.A09_TEXT and LC.CONVERSATIONS["D"]["cap"] == 12
    assert "gender" in LC.A_FIRST and "6 months" in LC.C_FIRST and "months 1, 3 and 6" in LC.C_FIRST and "credit bureau record" in LC.B_FIRST
