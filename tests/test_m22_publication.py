"""M22.3-R3, invariant A: only a successfully checked delivery enters the ordinary active-dataset lifecycle.

The approved statement's rows are STAGED (a local object, not the workspace's dataset) while the checks run. Only if they all succeed is the extraction published, in one step, as the
workspace's dataset and as a registered delivery; if anything fails, is interrupted or is cancelled, the rows are discarded entirely and the delivery that was valid for the plan on screen
is on screen again. A result that was checked but fails the completeness or population check is not "complete": completeness is the validation and execution status, not the fetch flag.

Reproduces the independent review's failure (a validated delivery, then a narrower extraction whose validation was interrupted: the narrow rows became the active dataset, exported as complete
and answered follow-ups as "the dataset is complete") at every boundary. Real PostgreSQL (disposable, statement log), scripted model, no live calls."""
import copy
import io
import json
import zipfile

import pytest

from nl2sql.consultant import dataset as D
from nl2sql.consultant import registry as R
from nl2sql.consultant import service as S
from nl2sql.consultant.data import LendingDB
from nl2sql.consultant.service import Consultation, default_engine
from nl2sql.qa.session import AWAITING
from tests.pg_monitor import Monitor
from tests.test_m22 import GOOD_SQL, Script, ask, col, make, plan
from tests.test_m22_restore import analytical, deliver, revise

NARROW = GOOD_SQL + " AND a.amt_income_total > 200000"          # a query that narrowed the population the plan asked for
BOOM = RuntimeError("interrupted")


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("publication"), applicants=400, unlabeled=40) as d:
        yield d


def delivered(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    deliver(c, s, GOOD_SQL)
    return c, s, copy.deepcopy(c.ws.get("dataset")["rows"]), c.ws.deliveries[0]["run_id"]


def attempt(c, s, sql):
    s.sql.append(sql)
    assert c.generate_sql()["action"] == "extract"
    run = c.run()
    assert run.state == AWAITING, (run.state, run.error)
    return run


def export(c):
    z = zipfile.ZipFile(io.BytesIO(c.export()))
    name = next(n for n in z.namelist() if n.startswith("dataset"))
    return name, z.read(name).decode().strip().splitlines(), json.loads(z.read("specification.json")), z


def boom(*a, **k):
    raise BOOM


BOUNDARIES = {
    "before the checks": lambda mp: mp.setattr(S.Consultation, "_measure", boom),
    "validation": lambda mp: mp.setattr(D, "validate", boom),
    "profiling": lambda mp: mp.setattr(D, "profile", boom),
    "preparing the publication": lambda mp: mp.setattr(R.DeliveryRegistry, "register", boom),
    "registering the delivery": lambda mp: mp.setattr(S.Consultation, "_register_delivery", boom),
}


@pytest.mark.parametrize("boundary", list(BOUNDARIES))
def test_an_interrupted_replacement_leaves_the_prior_delivery_intact_and_the_narrow_rows_nowhere(db, tmp_path, boundary, monkeypatch):
    c, s, rows1, run1 = delivered(db, tmp_path)
    n1 = len(rows1)
    run = attempt(c, s, NARROW)
    BOUNDARIES[boundary](monkeypatch)
    assert c.approve(run.run_id)["action"] == "unverified"
    monkeypatch.undo()
    m = Monitor(db)
    # the prior delivery is what is on screen, registered and retained, exactly as delivered
    assert [d["id"] for d in c.ws.deliveries] == ["D1"] and c._current_delivery()["id"] == "D1" and c.ws.get("dataset")["rows"] == rows1
    assert c.ws.get("validation") and c.ws.get("validation")["ok"] and list(c._kept) == ["D1"]
    assert "withheld it entirely" in c.ws.messages[-1]["text"] and "D1" in c.ws.messages[-1]["text"]
    # the interrupted rows exist nowhere: not as dataset, delivery, retained artifact, sandbox image, fact or answer
    assert run.run_id not in {c.ws.get("dataset")["run_id"], *c._tables, *(d["run_id"] for d in c.ws.deliveries), *(k["dataset"]["run_id"] for k in c._kept.values())}
    assert run.publication is None
    # ... so they cannot be exported, queried, cited, restored or profiled as delivered data
    name, lines, spec, _ = export(c)
    assert name == "dataset.csv" and len(lines) == n1 + 1 and spec["complete"] is True and spec["delivery"] == "D1" and spec["run_id"] == run1
    s.actions.append(ask("how many applicants are there in this dataset?"))
    s.dataset_sql.append("SELECT COUNT(*) AS n FROM dataset")
    c.send("how many applicants are there in this dataset?")
    a = c.ws.answers[-1]
    assert a["dataset"] == run1 and a["delivery"] == "D1" and a["rows"][0][0] == n1 and "The dataset is complete." in c.ws.messages[-1]["text"]
    assert {f.delivery for f in c._facts()} == {"D1"} and c._resolve_fact("D2.F1") is None
    c.restore_dataset("D2")
    assert "no delivered dataset" in c.ws.messages[-1]["text"].lower() and c.ws.get("dataset")["rows"] == rows1
    assert analytical(m) == []


def test_a_failed_first_extraction_leaves_no_dataset_active(db, tmp_path, monkeypatch):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    run = attempt(c, s, GOOD_SQL)
    monkeypatch.setattr(D, "validate", boom)
    assert c.approve(run.run_id)["action"] == "unverified"
    monkeypatch.undo()
    m = Monitor(db)
    assert c.ws.get("dataset") is None and c.ws.get("validation") is None and c.ws.deliveries == [] and not c._kept and not c._tables
    assert "No dataset is active" in c.ws.messages[-1]["text"] and c._facts() == []
    with pytest.raises(ValueError):
        c.export()                                                                  # nothing to export
    s.actions.append(ask("how many applicants are there in this dataset?"))
    s.sql.append("SELECT count(*) AS n FROM hc.application")
    c.send("how many applicants are there in this dataset?")
    assert any("no current dataset" in m["text"].lower() for m in c.ws.messages[-3:])          # (M22.4: the source question's scope note follows it)      # the question goes to the source and needs approval
    assert analytical(m) == []


def test_a_query_that_does_not_complete_or_is_rejected_brings_the_prior_delivery_back(db, tmp_path):
    c, s, rows1, run1 = delivered(db, tmp_path)
    run = attempt(c, s, NARROW)
    assert c.ws.get("dataset") is None                                              # a new query for this plan is pending: the earlier rows are not shown as its result
    real = c.engine.execute
    c.engine.execute = boom                                                         # a timeout, a lost connection
    assert c.approve(run.run_id)["action"] == "failed"
    c.engine.execute = real
    assert c._current_delivery()["id"] == "D1" and c.ws.get("dataset")["rows"] == rows1 and len(c.ws.deliveries) == 1
    run = attempt(c, s, NARROW)
    c.reject(run.run_id)                                                            # cancellation by the user
    assert c._current_delivery()["id"] == "D1" and c.ws.get("dataset")["rows"] == rows1 and len(c.ws.deliveries) == 1


def test_a_new_plan_that_fails_does_not_present_the_old_rows_as_its_result(db, tmp_path, monkeypatch):
    c, s, rows1, run1 = delivered(db, tmp_path)
    s.actions.append(revise(add_columns=[col("amt_credit", "loan amount", "hc.application.amt_credit")]))
    c.send("add the loan amount")
    assert c.ws.get("dataset") is None and c._current_delivery() is None            # the old delivery belongs to the old plan
    assert "D1" in c._state_text() and "[CURRENT]" not in c._state_text()
    run = attempt(c, s, GOOD_SQL.replace("a.amt_income_total, ", "a.amt_income_total, a.amt_credit, "))
    monkeypatch.setattr(D, "validate", boom)
    assert c.approve(run.run_id)["action"] == "unverified"
    monkeypatch.undo()
    assert c.ws.get("dataset") is None and c.plan_delivery(c.ws.plan) is None and len(c.ws.deliveries) == 1
    assert "belong to earlier plans" in c.ws.messages[-1]["text"]
    c.restore_dataset("D1")                                                         # the earlier delivery is still there to bring back, as itself
    assert c._current_delivery()["id"] == "D1" and c.ws.get("dataset")["rows"] == rows1


FANOUT = ("SELECT a.sk_id_curr, a.target, a.amt_income_total, b.sk_id_bureau AS bureau_credits FROM hc.application a LEFT JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr "
          "WHERE a.name_contract_type = 'Cash loans' AND a.target IS NOT NULL")
FAILING = {                                                                          # a result that fails one material check, by what kind of failure it is
    "population": (NARROW, "population"),
    "grain": (FANOUT, "entity_grain"),
    "semantic": (GOOD_SQL.replace("COALESCE(b.n, 0) AS bureau_credits", "a.target * 10 AS bureau_credits"), "target_derivation"),
    "structural": (GOOD_SQL.replace("COALESCE(b.n, 0) AS bureau_credits", "COALESCE(b.n, 0) AS something_else"), "required_columns"),
    "values": (GOOD_SQL.replace("a.amt_income_total,", "a.amt_income_total * 2 AS amt_income_total,"), "source_values"),
}


@pytest.mark.parametrize("kind", list(FAILING))
def test_a_result_that_fails_a_material_check_is_withheld_and_the_prior_delivery_is_preserved(db, tmp_path, kind):
    sql, check = FAILING[kind]
    c, s, rows1, run1 = delivered(db, tmp_path)
    run = attempt(c, s, sql)
    assert c.approve(run.run_id)["action"] == "unverified"
    assert check in c.last_withheld["failed"] and set(c.last_withheld) == {"failed", "unestablished", "checks"} \
        and all(set(x) == {"id", "status", "detail"} for x in c.last_withheld["checks"])                 # diagnostics only: ids, statuses, details; never rows
    assert [d["id"] for d in c.ws.deliveries] == ["D1"] and list(c._kept) == ["D1"]                  # nothing registered
    assert c._current_delivery()["id"] == "D1" and c.ws.get("dataset")["rows"] == rows1 and c.ws.get("validation")["ok"]
    assert "withheld it entirely" in c.ws.messages[-1]["text"] and check in c.ws.messages[-1]["text"]
    # follow-ups, facts, profile and export are those of the earlier valid delivery, never the failed result
    assert {f.id.split(".")[0] for f in c._facts()} == {"D1"}
    name, lines, spec, z = export(c)
    assert name == "dataset.csv" and len(lines) == len(rows1) + 1 and spec["complete"] is True and spec["validated"] is True
    s.actions.append(ask("how many applicants are there in this dataset?"))
    s.dataset_sql.append("SELECT COUNT(*) AS n FROM dataset")
    c.send("how many applicants are there in this dataset?")
    assert c.ws.answers[-1]["rows"] == [[len(rows1)]]


@pytest.mark.parametrize("kind", list(FAILING))
def test_a_first_result_that_fails_a_material_check_leaves_nothing_to_follow_up_on_or_export(db, tmp_path, kind):
    sql, check = FAILING[kind]
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    assert c.approve(attempt(c, s, sql).run_id)["action"] == "unverified"
    assert check in c.last_withheld["failed"]
    assert c.ws.get("dataset") is None and c.ws.get("validation") is None and c.ws.get("guidance") is None and c.ws.deliveries == [] and not c._kept and not c._tables
    assert c._facts() == [] and "No dataset is active" in c.ws.messages[-1]["text"]
    with pytest.raises(ValueError):
        c.export()
    m = Monitor(db)
    s.actions.append(ask("how many applicants are there in this dataset?"))
    s.sql.append("SELECT count(*) AS n FROM hc.application")
    c.send("how many applicants are there in this dataset?")
    assert c.ws.get("dataset") is None and analytical(m) == []                                      # no failed rows to query, and nothing was run without approval


def test_a_non_blocking_warning_does_not_withhold_a_complete_result(db, tmp_path):
    """Methodological warnings (an unplanned extra output, a constant column) stay deliveries: only a `fail` is material."""
    sql = GOOD_SQL.replace("COALESCE(b.n, 0) AS bureau_credits", "COALESCE(b.n, 0) AS bureau_credits, a.amt_credit AS credit_copy")
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    assert c.approve(attempt(c, s, sql).run_id)["action"] == "published"
    v = c.ws.get("validation")
    assert v["ok"] and not v["failed"] and c.ws.deliveries[-1]["checks_ok"] is True


def test_the_registry_refuses_a_failed_result_that_is_not_a_bounded_preview(db, tmp_path):
    c, s, rows1, run1 = delivered(db, tmp_path)
    art, data, v = c.registry.kept["D1"]["sql"], dict(c.registry.kept["D1"]["dataset"]), dict(c.registry.kept["D1"]["validation"])
    v["failed"], v["ok"] = ["population"], False
    with pytest.raises(ValueError):
        c.registry.register(art, data, v, 5)
    assert [d["id"] for d in c.ws.deliveries] == ["D1"]
    data["preview"] = True
    assert c.registry.register(art, data, v, 5)["preview"] is True                                  # only an explicit bounded preview may be registered unchecked


def test_a_bounded_preview_is_identified_and_cannot_pass_as_complete_or_validated(db, tmp_path):
    s = Script()
    c = Consultation(default_engine(db.reader_dsn, s, QA_ROW_CAP="60", QA_EXPORT_ROW_LIMIT="100"), state_dir=tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    deliver(c, s, GOOD_SQL)
    ds, d = c.ws.get("dataset"), c.ws.deliveries[0]
    assert ds["truncated"] and not ds["complete"] and not ds["validated"] and d["complete"] is False and d["checks_ok"] is False and d["preview"] is True and len(ds["rows"]) == 100
    name, lines, spec, z = export(c)
    assert name == "dataset_INCOMPLETE.csv" and spec["complete"] is False and "README_INCOMPLETE.txt" in z.namelist() and c._facts() == []
    assert c.plan_delivery(c.ws.plan) is None                                                       # a preview is isolated: no plan history ever returns to it silently
    c.restore_dataset("D1")                                                                         # ... though the user can bring it back explicitly, still marked incomplete
    assert c.ws.get("dataset")["truncated"] and not c.ws.get("dataset")["validated"]


def test_a_complete_extraction_registers_exactly_one_new_delivery_and_reads_as_approved(db, tmp_path):
    c, s, rows1, run1 = delivered(db, tmp_path)
    run = attempt(c, s, GOOD_SQL)
    m = Monitor(db)
    assert c.approve(run.run_id)["action"] == "published"
    assert [d["id"] for d in c.ws.deliveries] == ["D1", "D2"] and list(c._kept) == ["D1", "D2"] and c._current_delivery()["id"] == "D2"
    d = c.ws.deliveries[-1]
    assert d["complete"] is True and d["checks_ok"] is True and c.ws.get("dataset")["validated"] is True and c.ws.get("dataset")["rows"] == rows1
    reads = m.reads()
    assert sum(" ".join(GOOD_SQL.split()) in " ".join(x.split()) and x.startswith(("SELECT * FROM (", "DECLARE")) for x in reads) == 1      # the approved statement ran once
    assert c.approve(run.run_id)["action"] == "replayed" and len(c.ws.deliveries) == 2


def test_the_publication_is_atomic_when_the_register_fails_after_the_dataset_was_put(db, tmp_path, monkeypatch):
    c, s, rows1, run1 = delivered(db, tmp_path)
    before = (copy.deepcopy({k: v["status"] for k, v in c.ws.artifacts.items()}), len(c.ws.deliveries))
    run = attempt(c, s, NARROW)
    monkeypatch.setattr(S.Consultation, "_register_delivery", boom)
    c.approve(run.run_id)
    monkeypatch.undo()
    assert len(c.ws.deliveries) == 1 and set(c._kept) == {"D1"} and c.ws.get("dataset")["run_id"] == run1


# ------------------------------------------------------------------ the invariant, over every entry point that can change the dataset on screen
def test_nothing_but_a_checked_extraction_and_the_registry_can_put_rows_on_screen():
    """Source-level: the fetched rows are only ever put in the workspace by _publish (after validation, atomically) or _install (the registry); `approve` never puts them itself."""
    import ast
    import inspect
    from pathlib import Path
    tree = ast.parse(Path(inspect.getsourcefile(S)).read_text())
    publish = next(f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and f.name == "_publish")
    assert any(isinstance(n, ast.Attribute) and n.attr == "deliveries" for n in ast.walk(publish))
    src = Path(inspect.getsourcefile(S)).read_text()
    body = src[src.index("    def approve(self"):src.index("    def _publish(")]
    assert body.index("D.validate(") < body.index("D.profile(") < body.index("self._publish(") and "_withhold(" in body and 'ws.put("dataset"' not in body
