"""M22.3-R: the approval digest authorizes a plan and an SQL statement; it does not identify a delivered dataset. Two separately approved extractions of the same
SQL in one session share a digest and are two datasets (different run, possibly different rows). Everything that must name the dataset actually extracted (the current
delivery, restoration, the follow-up sandbox, answer provenance, the export) uses the delivery's run id; the digest stays for authorization only.

Reproduces the independent review's mechanism (Q-01, Q-02): deliver D1, change the authorized source data, approve the identical plan and SQL again, deliver D2, then restore
and question both. Real PostgreSQL (disposable, statement log), scripted model, no live calls."""
import io
import json
import zipfile

import psycopg
import pytest

from nl2sql.consultant import dataset as D
from nl2sql.consultant import service as S
from nl2sql.consultant.data import READER, LendingDB
from nl2sql.qa.session import AWAITING
from tests.pg_monitor import Monitor
from tests.test_m22 import GOOD_SQL, ask, make, plan
from tests.test_m22_restore import analytical, deliver


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("identity"), applicants=300, unlabeled=30) as d:
        yield d


@pytest.fixture()
def bumped(db):
    """Changes one authorized applicant's income by +100 (a legitimate change of the source between two extractions) and puts it back afterwards."""
    done = []

    def bump(key, delta=100):
        with psycopg.connect(db.admin_dsn, autocommit=True) as a:
            a.execute("UPDATE hc.application SET amt_income_total = amt_income_total + %s WHERE sk_id_curr = %s", (delta, key))
        done.append((key, delta))
    yield bump
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        for key, delta in done:
            a.execute("UPDATE hc.application SET amt_income_total = amt_income_total - %s WHERE sk_id_curr = %s", (delta, key))


def two_deliveries(db, tmp_path, bumped, between=None):
    """D1, a change to the source, the identical plan and SQL approved again as D2. Returns (consultation, script, key, income of key in D1, income in D2)."""
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    deliver(c, s, GOOD_SQL)
    first = c.ws.get("dataset")
    key = first["rows"][0][0]
    if between:
        between(c, s, key)
    bumped(key)
    deliver(c, s, GOOD_SQL)
    return c, s, key, income(first, key), income(c.ws.get("dataset"), key)


def income(ds, key):
    i = ds["columns"].index("amt_income_total")
    return next(r[i] for r in ds["rows"] if r[0] == key)


def answer(c, s, key, text="what is the reported income of this applicant?"):
    s.actions.append(ask(text, "dataset"))
    s.dataset_sql.append(f"SELECT amt_income_total FROM dataset WHERE sk_id_curr = {int(key)}")
    c.send(text)
    a = c.ws.answers[-1]
    return a["rows"][0][0], a


def test_two_approved_runs_of_the_same_sql_are_two_deliveries(db, tmp_path, bumped):
    c, s, key, i1, i2 = two_deliveries(db, tmp_path, bumped)
    d1, d2 = c.ws.deliveries
    assert d1["approval"] == d2["approval"]                                   # what the review saw: one authorization digest ...
    assert d1["run_id"] != d2["run_id"] and (d1["id"], d2["id"]) == ("D1", "D2")      # ... two executions
    assert i2 == i1 + 100
    cur = c._current_delivery()
    assert cur["id"] == "D2" and c.ws.get("dataset")["run_id"] == d2["run_id"]


def test_each_delivery_is_restored_with_its_own_rows_and_nothing_is_read(db, tmp_path, bumped):
    c, s, key, i1, i2 = two_deliveries(db, tmp_path, bumped)
    m = Monitor(db)
    c.restore_dataset("D1")
    assert c._current_delivery()["id"] == "D1" and income(c.ws.get("dataset"), key) == i1, c.ws.messages[-1]["text"]
    assert c.ws.get("dataset")["run_id"] == c.ws.deliveries[0]["run_id"]
    c.restore_dataset("D2")
    assert c._current_delivery()["id"] == "D2" and income(c.ws.get("dataset"), key) == i2
    c.restore_dataset("D1")                                                    # repeated restoration is the same dataset again
    c.restore_dataset("D1")
    assert "already the dataset" in c.ws.messages[-1]["text"] and income(c.ws.get("dataset"), key) == i1
    assert analytical(m) == [] and len(c.ws.deliveries) == 2


@pytest.mark.parametrize("warm_first", ["the first delivery", "nothing"])
def test_the_sandbox_answers_from_the_delivery_on_screen_in_both_warm_up_orders(db, tmp_path, bumped, warm_first):
    warm = (lambda c, s, key: answer(c, s, key)) if warm_first == "the first delivery" else None
    c, s, key, i1, i2 = two_deliveries(db, tmp_path, bumped, between=warm)
    m = Monitor(db)
    v, a = answer(c, s, key)
    assert v == i2 and a["dataset"] == c.ws.get("dataset")["run_id"] and a["delivery"] == "D2"            # the question about D2 is answered from D2
    c.restore_dataset("D1")
    v, a = answer(c, s, key)
    assert v == i1 and a["dataset"] == c.ws.deliveries[0]["run_id"] and a["delivery"] == "D1"
    c.restore_dataset("D2")
    v, a = answer(c, s, key)
    assert v == i2 and a["delivery"] == "D2"
    assert analytical(m) == []
    assert len(c._tables) == 2 and set(c._tables) == {d["run_id"] for d in c.ws.deliveries}            # one image per delivery, none shared


def test_the_export_and_the_screen_name_the_delivery_not_only_the_authorization(db, tmp_path, bumped):
    c, s, key, i1, i2 = two_deliveries(db, tmp_path, bumped)
    c.restore_dataset("D1")
    spec = json.loads(zipfile.ZipFile(io.BytesIO(c.export())).read("specification.json"))
    csv_rows = zipfile.ZipFile(io.BytesIO(c.export())).read("dataset.csv").decode().splitlines()
    assert spec["delivery"] == "D1" and spec["run_id"] == c.ws.deliveries[0]["run_id"] and spec["approval_digest"] == c.ws.deliveries[1]["approval"]
    assert any(line.split(",")[0] == str(key) and str(i1) in line for line in csv_rows)


def test_a_delivery_that_is_no_longer_kept_cannot_be_confused_with_the_one_that_replaced_it(db, tmp_path, bumped, monkeypatch):
    monkeypatch.setattr(S, "KEPT", 1)
    c, s, key, i1, i2 = two_deliveries(db, tmp_path, bumped, between=lambda c, s, key: answer(c, s, key))      # D1's sandbox image exists when D2 arrives
    assert list(c._kept) == ["D2"] and set(c._tables) == {c.ws.deliveries[1]["run_id"]} or list(c._tables) == []
    assert c.ws.deliveries[0]["run_id"] not in c._tables                                                     # the image went with the delivery
    c.restore_dataset("D1")
    assert c._current_delivery()["id"] == "D2" and income(c.ws.get("dataset"), key) == i2          # D2 stays; D1 is refused, not replaced by D2's rows
    assert "cannot bring back D1" in c.ws.messages[-1]["text"]


def test_a_restore_after_the_access_changed_brings_nothing_back(db, tmp_path, bumped):
    """M24-Q-R1 (was: ..._leaves_the_workspace_as_it_was): after an access change the workspace is replaced before the restore is looked at."""
    c, s, key, i1, i2 = two_deliveries(db, tmp_path, bumped)
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute(f"REVOKE SELECT ON hc.bureau FROM {READER}")
    try:
        assert c.restore_dataset("D1")["action"] == "access_changed"
        assert c.ws.get("dataset") is None and c.ws.deliveries == [] and not c._kept
    finally:
        with psycopg.connect(db.admin_dsn, autocommit=True) as a:
            a.execute(f"GRANT SELECT ON hc.bureau TO {READER}")


def test_an_extraction_that_fails_after_the_approval_leaves_the_delivered_datasets_intact(db, tmp_path, bumped, monkeypatch):
    c, s, key, i1, i2 = two_deliveries(db, tmp_path, bumped)
    kept_before = {k: v["dataset"]["run_id"] for k, v in c._kept.items()}
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    run = c.run()
    assert run.state == AWAITING
    monkeypatch.setattr(D, "validate", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("interrupted")))
    assert c.approve(run.run_id)["action"] == "unverified"
    assert [d["id"] for d in c.ws.deliveries] == ["D1", "D2"] and {k: v["dataset"]["run_id"] for k, v in c._kept.items()} == kept_before
    assert c._current_delivery()["id"] == "D2" and income(c.ws.get("dataset"), key) == i2        # withheld entirely: the newest valid delivery of the plan is on screen again
    monkeypatch.undo()
    c.restore_dataset("D1")
    assert c._current_delivery()["id"] == "D1" and income(c.ws.get("dataset"), key) == i1


def test_an_approval_cannot_be_replayed_into_a_third_delivery(db, tmp_path, bumped):
    c, s, key, i1, i2 = two_deliveries(db, tmp_path, bumped)
    runs = [r for r in c.qa.runs.values() if r.publication]
    m = Monitor(db)
    before = (c.ws.version, c.ws.get("dataset")["run_id"], len(c.ws.messages) )
    for r in runs:
        out = c.approve(r.run_id)["action"]                                     # the old buttons again
        assert out in ("replayed", "stale") and (out == "replayed" or r.run_id != c.ws.get("dataset")["run_id"])
        c.qa.approve(r.run_id)
    assert c.ws.get("dataset")["run_id"] == before[1] and c.ws.version == before[0]
    assert m.reads() == [] and [d["id"] for d in c.ws.deliveries] == ["D1", "D2"] and c._current_delivery()["id"] == "D2"


def test_the_profile_and_guidance_of_a_delivery_do_not_leak_into_another(db, tmp_path, bumped):
    c, s, key, i1, i2 = two_deliveries(db, tmp_path, bumped)
    p1, p2 = c._kept["D1"]["dataset"]["profile"], c._kept["D2"]["dataset"]["profile"]
    assert p1 is not p2 and c._kept["D1"]["guidance"] is not c._kept["D2"]["guidance"]
    c.restore_dataset("D1")
    assert c.ws.get("dataset")["profile"] is p1 and c.ws.get("guidance") is c._kept["D1"]["guidance"]
    assert c._kept["D2"]["dataset"]["profile"] is p2


def test_two_sessions_over_the_same_source_do_not_share_deliveries(db, tmp_path, bumped):
    a, sa = make(db, tmp_path / "a")
    b, sb = make(db, tmp_path / "b")
    for c, s in ((a, sa), (b, sb)):
        s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
        c.send("predict repayment trouble for cash loans")
    deliver(a, sa, GOOD_SQL)
    key = a.ws.get("dataset")["rows"][0][0]
    bumped(key)
    deliver(b, sb, GOOD_SQL)
    va, _ = answer(a, sa, key)
    vb, _ = answer(b, sb, key)
    assert vb == va + 100 and a.ws.deliveries[0]["run_id"] != b.ws.deliveries[0]["run_id"] and not set(a._tables) & set(b._tables)
