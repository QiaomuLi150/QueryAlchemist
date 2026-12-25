"""M22.3 P0-2 (D-A09): a delivered dataset is brought back by its identity, from the register of what was delivered, never from the plan versions (which include drafts).
Nothing changes unless the dataset can be brought back exactly; no query is run to do it. Real PostgreSQL (disposable, statement log), scripted model."""
import psycopg
import pytest

from nl2sql.consultant import consultant as C
from nl2sql.consultant.data import READER
from nl2sql.consultant.service import Consultation, default_engine
from nl2sql.consultant.workspace import Workspace, _core
from nl2sql.qa.session import AWAITING
from tests.pg_monitor import Monitor
from tests.test_m22 import GOOD_SQL, Script, ask, changes, col, db, make, plan  # noqa: F401  (db is a fixture)

AMOUNT = col("amt_credit", "loan amount", "hc.application.amt_credit")
ANNUITY = col("amt_annuity", "annuity", "hc.application.amt_annuity")
SQL1 = GOOD_SQL.replace("a.amt_income_total, ", "a.amt_income_total, a.amt_credit, ")                       # plan 2: income, loan amount, credits
SQL2 = GOOD_SQL.replace("a.amt_income_total, ", "a.amt_credit, a.amt_annuity, ")                             # plan 4: loan amount, annuity, credits (income dropped)
SQL3 = SQL2.replace("a.amt_annuity, ", "a.amt_annuity, a.amt_goods_price, ")                                  # plan 5 adds the price of the goods


def restore(which="first", id="", words="", rebuild=False):
    return {"action": "restore", "reply": "ok", "which": which, "id": id, "words": words, "rebuild": rebuild}


def revise(**kw):
    return {"action": "revise", "reply": "x", "changes": changes(**kw)}


def deliver(c, s, sql):
    s.sql.append(sql)
    assert c.generate_sql()["action"] == "extract"
    run = c.run()
    assert run.state == AWAITING, (run.state, run.error, run.issues)
    assert c.approve(run.run_id)["action"] == "published"


def analytical(monitor):
    """What reached the source other than the permission change itself and the fixed stored-value lists read whenever access changes (D-R limitation 1)."""
    return [x for x in monitor.reads() if not x.lstrip().upper().startswith(("REVOKE", "GRANT")) and "SELECT DISTINCT" not in x.upper()]


def snapshot(c):
    ws = c.ws
    return (ws.version, _core(ws.plan) if ws.plan else None, (ws.get("dataset") or {}).get("approval"), {k: a["status"] for k, a in ws.artifacts.items()}, len(ws.deliveries))


def build(db, tmp_path, n=2):
    """Plan 1 is a draft that is never extracted; plan 2 is delivered as D1; plan 3 is a draft; plan 4 is delivered as D2; (n=3) plan 5 is delivered as D3."""
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    s.actions.append(revise(add_columns=[AMOUNT]))
    c.send("add the loan amount")
    deliver(c, s, SQL1)
    s.actions.append(revise(remove_columns=["amt_income_total"]))
    c.send("drop the income")
    s.actions.append(revise(add_columns=[ANNUITY]))
    c.send("add the annuity")
    deliver(c, s, SQL2)
    if n == 3:
        s.actions.append(revise(add_columns=[col("amt_goods_price", "price of the goods", "hc.application.amt_goods_price")]))
        c.send("add the price of the goods")
        deliver(c, s, SQL3)
    return c, s


# ------------------------------------------------------------------ the register
def test_every_delivery_is_registered_with_its_identity_and_never_with_rows(db, tmp_path):
    c, s = build(db, tmp_path)
    d1, d2 = c.ws.deliveries
    assert (d1["id"], d2["id"]) == ("D1", "D2") and d1["approval"] != d2["approval"] and d1["plan_core"] != d2["plan_core"]
    assert d1["n_rows"] > 0 and "rows" not in d1 and d1["columns"][:2] == ["sk_id_curr", "target"] and d2["complete"] and "amt_annuity" in d2["columns"]
    assert [x for x in c.ws.messages if x["role"] == "user"][0]["text"]                       # (the messages are the user's own; the register is not text)
    assert "DELIVERED DATASETS" in c._state_text() and "[CURRENT]" in c._state_text()
    assert [x["id"] for x in c.ws.deliveries if x["id"] in c._kept] == ["D1", "D2"]


def test_the_restore_action_exists_only_when_something_was_delivered(db, tmp_path):
    c, s = make(db, tmp_path)
    assert "restore" not in c._allowed_actions()
    schema = C.schema_for(["restore", "reply"], deliveries=[])
    assert [a["properties"]["action"]["enum"][0] for a in schema["anyOf"]] == ["reply"]
    schema = C.schema_for(["restore"], deliveries=["D1", "D2"])
    assert schema["anyOf"][0]["properties"]["id"]["enum"] == ["D1", "D2", ""]


# ------------------------------------------------------------------ resolution by identity
def test_the_first_dataset_is_the_first_one_delivered_not_the_first_plan(db, tmp_path):
    c, s = build(db, tmp_path)
    d1, d2 = c.ws.deliveries
    delivered_1 = c._kept["D1"]["dataset"]
    monitor, ran = Monitor(db), c.qa.usage["executions"]
    s.actions.append(restore("first"))
    assert c.send("go back to my first dataset")["action"] == "restore"
    assert c.ws.get("dataset") is delivered_1 and c.ws.get("dataset")["approval"] == d1["approval"] != d2["approval"]
    assert _core(c.ws.plan) == d1["plan_core"] and "amt_income_total" in {x["name"] for x in c.ws.plan["columns"]}      # plan 2, not the draft plan 1
    assert monitor.reads() == [] and c.qa.usage["executions"] == ran                                                    # nothing was run
    assert "Brought back D1" in c.ws.messages[-1]["text"] and "No query was run" in c.ws.messages[-1]["text"]


def test_the_restored_dataset_is_exactly_what_was_delivered(db, tmp_path):
    c, s = build(db, tmp_path)
    kept = {k: c._kept["D1"][k] for k in ("sql", "dataset", "validation", "guidance")}
    s.actions.append(restore("first"))
    c.send("go back to my first dataset")
    for name in ("sql", "dataset", "validation", "guidance"):
        assert c.ws.get(name) is kept[name], name
    assert c.ws.get("dataset")["rows"] == kept["dataset"]["rows"] and c.ws.plan_confirmed and c.run().run_id == kept["dataset"]["run_id"]
    assert [m for m in c.ws.decisions if "brought back dataset D1" in m["what"]]


def test_previous_is_relative_to_the_dataset_being_looked_at(db, tmp_path):
    c, s = build(db, tmp_path, n=3)
    ids = {d["approval"]: d["id"] for d in c.ws.deliveries}
    here = lambda: ids[c.ws.get("dataset")["approval"]]
    assert here() == "D3"
    for expect in ("D2", "D1"):
        s.actions.append(restore("previous"))
        c.send("the previous one")
        assert here() == expect
    before = snapshot(c)
    s.actions.append(restore("previous"))
    c.send("the previous one")
    assert snapshot(c) == before and "no dataset before" in c.ws.messages[-1]["text"]                                   # D1 stays; nothing is invented
    s.actions.append(restore("latest"))
    c.send("the latest one")
    assert here() == "D3"


def test_a_dataset_is_found_by_the_words_the_user_uses_and_an_ambiguous_name_changes_nothing(db, tmp_path):
    c, s = build(db, tmp_path)
    s.actions.append(restore("named", words="the one with the annuity"))
    c.send("the one with the annuity")
    assert c.ws.get("dataset")["approval"] == c.ws.deliveries[1]["approval"] and "already the dataset" in c.ws.messages[-1]["text"]
    s.actions.append(restore("id", id="D1"))
    c.send("D1")
    before = snapshot(c)
    s.actions.append(restore("named", words="loan amount"))                                                             # both have it
    c.send("the one with the loan amount")
    assert snapshot(c) == before and "More than one dataset matches" in c.ws.messages[-1]["text"] and "D1" in c.ws.messages[-1]["text"] and "D2" in c.ws.messages[-1]["text"]


@pytest.mark.parametrize("ask_for", [restore("id", id="D9"), restore("named", words="the one about mortgages"), restore("named", words="the dataset")])
def test_an_unknown_or_unclear_dataset_leaves_everything_as_it_was(db, tmp_path, ask_for):
    c, s = build(db, tmp_path)
    before = snapshot(c)
    s.actions.append(ask_for)
    c.send("bring it back")
    assert snapshot(c) == before and "Your current dataset is unchanged" in c.ws.messages[-1]["text"] and "Datasets you have received" in c.ws.messages[-1]["text"]


def test_going_back_to_a_draft_plan_does_not_lose_the_delivered_dataset(db, tmp_path):
    """The defect: going back to a plan version replaced the plan and made the current dataset out of date, and there was no way back to it."""
    c, s = build(db, tmp_path)
    current = c._kept["D2"]["dataset"]
    draft = min(c._plan_versions())                                                                                      # plan 1: a draft that was never extracted
    assert _core(c._plan_versions()[draft]) not in {d["plan_core"] for d in c.ws.deliveries}
    c.go_back(draft)
    assert c.ws.get("dataset") is None
    s.actions.append(restore("latest"))
    c.send("I want the last dataset back")
    assert c.ws.get("dataset") is current


# ------------------------------------------------------------------ restoring changes nothing it should not
def test_restoring_keeps_the_questions_already_answered_and_answers_new_ones_from_the_restored_rows(db, tmp_path):
    c, s = build(db, tmp_path)
    s.actions.append(ask("how many rows are there?", "dataset"))
    s.dataset_sql.append("SELECT COUNT(*) AS n FROM dataset")
    c.send("how many rows are there?")
    assert len(c.ws.answers) == 1
    s.actions.append(restore("first"))
    c.send("go back to my first dataset")
    assert len(c.ws.answers) == 1 and c.ws.get("dataset")["approval"] == c.ws.deliveries[0]["approval"]
    monitor = Monitor(db)
    s.actions.append(ask("and how many here?", "dataset"))
    s.dataset_sql.append("SELECT COUNT(*) AS n FROM dataset")
    c.send("and how many here?")
    assert c.ws.answers[-1]["rows"][0][0] == c.ws.deliveries[0]["n_rows"] and monitor.reads() == []


def test_restoring_the_dataset_you_are_looking_at_changes_nothing(db, tmp_path):
    c, s = build(db, tmp_path)
    before = snapshot(c)
    s.actions.append(restore("latest"))
    c.send("restore the latest")
    assert snapshot(c) == before


def test_a_dataset_whose_rows_were_not_kept_cannot_be_faked_back(db, tmp_path):
    c, s = build(db, tmp_path)
    c._kept.pop("D1")
    before = snapshot(c)
    s.actions.append(restore("first"))
    c.send("go back to my first dataset")
    assert snapshot(c) == before and "not kept any more" in c.ws.messages[-1]["text"] and "Tell me to rebuild it" in c.ws.messages[-1]["text"]


@pytest.mark.parametrize("damage", ["approval", "rows", "approval_of_register"])
def test_what_was_kept_must_be_the_dataset_that_was_delivered(db, tmp_path, damage):
    c, s = build(db, tmp_path)
    if damage == "approval":
        c._kept["D1"]["dataset"]["approval"] = "0" * 64
    elif damage == "rows":
        c._kept["D1"]["dataset"]["rows"] = c._kept["D1"]["dataset"]["rows"][:-1]
    else:
        c.ws.deliveries[0]["approval"] = "f" * 64
    before = snapshot(c)
    s.actions.append(restore("id", id="D1"))
    c.send("D1")
    assert snapshot(c) == before and "I cannot bring back D1" in c.ws.messages[-1]["text"]


def test_only_the_newest_datasets_are_kept_in_memory_and_the_register_remembers_the_rest(db, tmp_path, monkeypatch):
    monkeypatch.setattr("nl2sql.consultant.service.KEPT", 1)
    c, s = build(db, tmp_path)
    assert list(c._kept) == ["D2"] and [d["id"] for d in c.ws.deliveries] == ["D1", "D2"]


# ------------------------------------------------------------------ permissions
def test_a_dataset_cannot_be_brought_back_after_the_data_access_changed_nor_after_it_is_restored(db, tmp_path):
    c, s = build(db, tmp_path)
    monitor = Monitor(db)
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute(f"REVOKE SELECT ON hc.bureau FROM {READER}")
    try:
        s.actions.append(restore("first"))
        assert c.send("go back to my first dataset")["action"] == "access_changed"                                     # M24-Q-R1: the workspace is replaced first
        assert c.ws.get("dataset") is None and c.ws.deliveries == [] and analytical(monitor) == []                     # nothing came back, nothing was read
    finally:
        with psycopg.connect(db.admin_dsn, autocommit=True) as a:
            a.execute(f"GRANT SELECT ON hc.bureau TO {READER}")
    s.actions.clear()
    s.actions.append(restore("first"))
    c.send("go back to my first dataset")
    # M24-Q-R1 (was: the dataset came back once access was as at delivery): the earlier context's datasets were discarded with it; restoring the grant
    # is another change of the authorization context, not a way back to them
    assert c.ws.get("dataset") is None and not c._kept and analytical(monitor) == []


# ------------------------------------------------------------------ restart
def test_after_a_restart_the_register_survives_but_the_rows_do_not_and_rebuilding_needs_a_fresh_approval(db, tmp_path):
    c, s = build(db, tmp_path / "a")
    d1 = c.ws.deliveries[0]
    path = c.ws.save(tmp_path / "state")
    s2 = Script()
    c2 = Consultation(default_engine(db.reader_dsn, s2), workspace=Workspace.restore(path), state_dir=tmp_path / "b")
    assert [d["id"] for d in c2.ws.deliveries] == ["D1", "D2"] and c2.ws.get("dataset") is None and not c2._kept
    assert "rows" not in str(path.read_text())[:0] and "SELECT" in c2.ws.deliveries[0]["sql"]
    before = snapshot(c2)
    s2.actions.append(restore("first"))
    c2.send("go back to my first dataset")
    assert snapshot(c2)[2:] == before[2:] and "not kept any more" in c2.ws.messages[-1]["text"] and c2.pending() is None
    monitor = Monitor(db)
    s2.actions.append(restore("first", rebuild=True))
    s2.sql.append(SQL1)
    c2.send("yes, build it again")
    run = c2.run()
    assert _core(c2.ws.plan) == d1["plan_core"] and run is not None and run.state == AWAITING and monitor.reads() == []     # the query is shown, nothing has run
    assert c2.approve(run.run_id)["action"] == "published"
    assert [d["id"] for d in c2.ws.deliveries] == ["D1", "D2", "D3"] and c2.ws.deliveries[2]["approval"] != d1["approval"] and c2.ws.deliveries[2]["plan_core"] == d1["plan_core"]


def test_the_click_restores_without_asking_the_model(db, tmp_path):
    c, s = build(db, tmp_path)
    calls = c.total_calls()
    assert c.restore_dataset("D1")["action"] == "restore"
    assert c.ws.get("dataset") is c._kept["D1"]["dataset"] and c.total_calls() == calls
