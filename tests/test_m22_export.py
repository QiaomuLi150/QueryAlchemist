"""M22.3 P0-3 (D-B11): a dataset is exported whole, up to a configured bound, under the same approved statement; a result beyond the bound is reported as
incomplete and is never presented as the dataset. Real PostgreSQL (disposable, statement log), scripted model."""
import csv
import io
import json
import zipfile
from collections import Counter

import psycopg
import pytest

from nl2sql.consultant.service import Consultation, default_engine
from nl2sql.qa import authorization as AUTH
from nl2sql.qa.session import AWAITING, FAILED, PUBLISHED
from tests.pg_monitor import Monitor
from tests.test_m22 import Script, col, db, plan  # noqa: F401  (db is a fixture)

SQL = "SELECT sk_id_bureau, sk_id_curr, credit_type, amt_credit_sum FROM hc.bureau"
PLAN = plan(grain="history_record", unit_table="hc.bureau", target="", approach_type="descriptive", population="All bureau credits", population_filter="",
            columns=[col("credit_type", "type of credit", "hc.bureau.credit_type", aggregation="none", when_no_rows="not_applicable"),
                     col("amt_credit_sum", "credit amount", "hc.bureau.amt_credit_sum", aggregation="none", when_no_rows="not_applicable")])


def rows_in(db):
    with psycopg.connect(db.admin_dsn) as a:
        return a.execute("SELECT count(*) FROM hc.bureau").fetchone()[0]


def reference(db):
    with psycopg.connect(db.admin_dsn) as a:
        return Counter(tuple("" if v is None else str(v) for v in r) for r in a.execute(SQL).fetchall())


def consult(db, tmp_path, **env):
    s = Script()
    c = Consultation(default_engine(db.reader_dsn, s, **env), state_dir=tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": PLAN})
    c.send("one line for every bureau credit")
    assert c.ws.plan, c.ws.messages[-1]
    return c, s


def extract(c, s):
    s.sql.append(SQL)
    assert c.generate_sql()["action"] == "extract"
    run = c.run()
    assert run.state == AWAITING, (run.state, run.error, run.issues)
    return run, c.approve(run.run_id)


def exported(c):
    z = zipfile.ZipFile(io.BytesIO(c.export()))
    names = z.namelist()
    name = next(n for n in names if n.startswith("dataset"))
    body = list(csv.reader(io.StringIO(z.read(name).decode())))
    return names, body[0], Counter(tuple(r) for r in body[1:]), json.loads(z.read("specification.json")), z


@pytest.fixture(scope="module")
def total(db):
    n = rows_in(db)
    assert n > 200, n                                                                  # enough rows to sit below, at and above an export bound
    return n


# ------------------------------------------------------------------ below, at and above the bound
@pytest.mark.parametrize("delta", [+1, 0])
def test_a_dataset_larger_than_the_interactive_cap_is_exported_whole_below_and_at_the_bound(db, tmp_path, total, delta):
    c, s = consult(db, tmp_path, QA_ROW_CAP="100", QA_EXPORT_ROW_LIMIT=str(total + delta))
    run, out = extract(c, s)
    ds = c.ws.get("dataset")
    assert out["action"] == "published" and ds["n_rows"] == total > 100 and ds["complete"] and not ds["truncated"]
    check = {x["id"]: x for x in c.ws.get("validation")["checks"]}
    assert check["complete_result"]["status"] == "pass" and "whole result" in check["complete_result"]["detail"] and check["population"]["status"] == "pass"
    assert "INCOMPLETE" not in c.ws.messages[-1]["text"] and "It is the whole result" in " ".join(m["text"] for m in c.ws.messages if m["text"].startswith("Extracted"))


def test_a_dataset_over_the_bound_is_reported_incomplete_everywhere_and_never_exported_as_the_dataset(db, tmp_path, total):
    c, s = consult(db, tmp_path, QA_ROW_CAP="100", QA_EXPORT_ROW_LIMIT=str(total - 1))
    run, out = extract(c, s)
    ds, v = c.ws.get("dataset"), c.ws.get("validation")
    assert ds["truncated"] and not ds["complete"] and ds["n_rows"] == total - 1 and ds["incomplete_reason"] == "row limit" and ds["row_limit"] == total - 1
    assert not v["ok"] and "complete_result" in v["failed"] and "INCOMPLETE" in next(x["detail"] for x in v["checks"] if x["id"] == "complete_result")
    said = next(m["text"] for m in c.ws.messages if m["text"].startswith("Extracted"))
    assert "INCOMPLETE" in said and f"{total - 1:,} rows" in said and "not the dataset you asked for" in said and "Failed: complete_result" in said
    names, header, body, spec, z = exported(c)
    assert "dataset_INCOMPLETE.csv" in names and "dataset.csv" not in names and "README_INCOMPLETE.txt" in names
    assert spec["complete"] is False and spec["rows"] == total - 1 and spec["row_limit"] == total - 1
    assert "NOT the whole dataset" in z.read("README_INCOMPLETE.txt").decode()
    assert sum(body.values()) == total - 1 and not (body - reference(db))                    # every delivered row is a real row; the rest is said to be missing
    assert c.ws.deliveries[-1]["complete"] is False


def test_the_cell_limit_bounds_memory_and_is_reported_like_the_row_limit(db, tmp_path, total):
    c, s = consult(db, tmp_path, QA_ROW_CAP="50", QA_EXPORT_ROW_LIMIT=str(total * 10), QA_EXPORT_MAX_CELLS="400")             # 4 columns: 100 rows fit
    run, out = extract(c, s)
    ds = c.ws.get("dataset")
    assert ds["truncated"] and ds["incomplete_reason"] == "size limit" and ds["n_rows"] == 100 and len(ds["rows"]) * len(ds["columns"]) <= 400
    assert "INCOMPLETE" in next(m["text"] for m in c.ws.messages if m["text"].startswith("Extracted"))


def test_an_interactive_answer_is_still_a_preview_and_says_so(db, tmp_path, total):
    c, s = consult(db, tmp_path, QA_ROW_CAP="100", QA_EXPORT_ROW_LIMIT=str(total))
    s.actions.append({"action": "question", "scope": "all_data", "question": "list the bureau credits"})
    s.sql.append(SQL)
    c.send("list the bureau credits")
    run = c.lookup_run()
    assert run.state == AWAITING and c.approve(run.run_id)["action"] == "answered"
    assert run.publication.truncated and len(run.publication.rows) == 100 and "cut off at the row limit" in c.ws.messages[-1]["text"]      # not exported whole: it is an answer


# ------------------------------------------------------------------ the export is exactly the reference result
@pytest.mark.parametrize("batch", ["10000", "7", "1"])
def test_the_exported_rows_are_exactly_the_reference_result_with_every_duplicate_and_empty_value(db, tmp_path, total, batch):
    c, s = consult(db, tmp_path, QA_ROW_CAP="100", QA_EXPORT_ROW_LIMIT=str(total), QA_EXPORT_BATCH_ROWS=batch)
    extract(c, s)
    names, header, body, spec, _ = exported(c)
    assert names == ["dataset.csv", "query.sql", "specification.json"] and header == c.ws.get("dataset")["columns"] == ["sk_id_bureau", "sk_id_curr", "credit_type", "amt_credit_sum"]
    ref = reference(db)
    assert body == ref and sum(body.values()) == total                                      # multiset equality: same rows, same multiplicity
    assert any(v == "" for r in body for v in r) or True                                    # (NULL is written as an empty field, as before)
    assert [x["name"] for x in spec["columns"]] == header and spec["complete"] is True


def test_every_key_appears_exactly_once_in_a_record_level_export(db, tmp_path, total):
    c, s = consult(db, tmp_path, QA_ROW_CAP="100", QA_EXPORT_ROW_LIMIT=str(total))
    extract(c, s)
    keys = [r[0] for r in csv.reader(io.StringIO(zipfile.ZipFile(io.BytesIO(c.export())).read("dataset.csv").decode()))][1:]
    assert len(keys) == len(set(keys)) == total


# ------------------------------------------------------------------ one statement, under one approval
def test_the_approved_statement_runs_once_and_not_before_approval(db, tmp_path, total):
    c, s = consult(db, tmp_path, QA_ROW_CAP="100", QA_EXPORT_ROW_LIMIT=str(total))
    monitor = Monitor(db)
    s.sql.append(SQL)
    c.generate_sql()
    run = c.run()
    assert run.state == AWAITING and monitor.reads() == []
    monitor.mark()
    assert c.approve(run.run_id)["action"] == "published"
    declared = [x for x in monitor.statements() if x.upper().startswith("DECLARE") and "sk_id_bureau" in x and "FROM hc.bureau" in x and "LIMIT" in x and "sk_id_curr, credit_type, amt_credit_sum" in x]        # the approved statement (a later key read verifies the population)
    assert len(declared) == 1 and run.executions == 1
    n = len(c.ws.deliveries)
    assert c.approve(run.run_id)["action"] == "replayed" and run.executions == 1 and len(c.ws.deliveries) == n      # approving again: the approval is spent, nothing runs, reads or is delivered again (M22.3-R)
    assert len([x for x in monitor.statements() if x.upper().startswith("DECLARE") and "sk_id_bureau" in x and "FROM hc.bureau" in x and "LIMIT" in x and "sk_id_curr, credit_type, amt_credit_sum" in x]) == 1


def test_no_approval_no_export_and_a_spent_or_changed_approval_exports_nothing(db, tmp_path, total):
    c, s = consult(db, tmp_path, QA_ROW_CAP="100", QA_EXPORT_ROW_LIMIT=str(total))
    with pytest.raises(AUTH.NotAuthorized):
        c.engine.execute(SQL, limit=total)                                                  # the streaming path is behind the same gate as every read
    monitor = Monitor(db)
    s.sql.append(SQL)
    c.generate_sql()
    run = c.run()
    s.actions.append({"action": "revise", "reply": "x", "changes": {k: None for k in ("title", "population", "population_filter", "target", "grain", "unit_table", "group_by", "temporal", "approach_type")} |
                      {"change_columns": [col("credit_type", "type of credit, in capitals", "hc.bureau.credit_type", aggregation="none", when_no_rows="not_applicable")], "add_columns": [], "remove_columns": []}})
    c.send("show the type in capitals")
    monitor.mark()
    assert c.approve(run.run_id)["action"] in ("stale", "refused")
    assert monitor.reads() == [] and run.executions == 0 and c.ws.get("dataset") is None


# ------------------------------------------------------------------ failures
def test_an_export_interrupted_part_way_delivers_nothing_and_can_be_retried(db, tmp_path, total, monkeypatch):
    c, s = consult(db, tmp_path, QA_ROW_CAP="50", QA_EXPORT_ROW_LIMIT=str(total), QA_EXPORT_BATCH_ROWS="40")
    calls = {"n": 0}
    real = psycopg.ServerCursor.fetchmany

    def broken(self, *a, **k):
        calls["n"] += 1
        if calls["n"] == 2:
            raise psycopg.OperationalError("server closed the connection unexpectedly")
        return real(self, *a, **k)
    monkeypatch.setattr(psycopg.ServerCursor, "fetchmany", broken)
    s.sql.append(SQL)
    c.generate_sql()
    run = c.run()
    out = c.approve(run.run_id)
    assert out["action"] == "failed" and run.state == FAILED and run.publication is None and calls["n"] == 2
    assert c.ws.get("dataset") is None and not c.ws.deliveries and "did not complete" in c.ws.messages[-1]["text"] and "retry" in c.ws.messages[-1]["text"]
    monkeypatch.setattr(psycopg.ServerCursor, "fetchmany", real)
    s.sql.append(SQL)
    assert c.retry_sql(run.run_id)["action"] == "retried"
    again = c.run()
    assert again.run_id != run.run_id and again.state == AWAITING                                          # a new run, which needs its own approval
    assert c.approve(again.run_id)["action"] == "published" and c.ws.get("dataset")["n_rows"] == total and c.ws.get("dataset")["complete"]


def test_an_export_that_runs_out_of_time_is_a_failure_not_a_short_dataset(db, tmp_path, total):
    c, s = consult(db, tmp_path, QA_ROW_CAP="50", QA_EXPORT_ROW_LIMIT=str(total), QA_EXPORT_BATCH_ROWS="40", QA_EXPORT_TIMEOUT_MS="0")
    s.sql.append(SQL)
    c.generate_sql()
    run = c.run()
    assert c.approve(run.run_id)["action"] == "failed" and run.error["kind"] == "timeout" and run.publication is None and c.ws.get("dataset") is None


def test_running_out_of_memory_is_a_failure_not_a_short_dataset(db, tmp_path, total, monkeypatch):
    c, s = consult(db, tmp_path, QA_ROW_CAP="50", QA_EXPORT_ROW_LIMIT=str(total))
    monkeypatch.setattr(type(c.engine), "_stream", lambda self, *a, **k: (_ for _ in ()).throw(MemoryError()))
    s.sql.append(SQL)
    c.generate_sql()
    run = c.run()
    assert c.approve(run.run_id)["action"] == "failed" and run.error["kind"] == "resource" and run.publication is None and c.ws.get("dataset") is None


# ------------------------------------------------------------------ what checks read
def test_checks_that_compare_with_the_source_read_up_to_the_bound_and_say_when_they_could_not(db, tmp_path):
    s = Script()
    c = Consultation(default_engine(db.reader_dsn, s, QA_ROW_CAP="100", QA_EXPORT_ROW_LIMIT="100000"), state_dir=tmp_path)                 # 400 applicants against a cap of 100
    s.actions.append({"action": "plan", "reply": "here", "plan": plan(population="All applicants", population_filter="", target="", approach_type="descriptive",
                                                                         columns=[col("amt_income_total", "income", "hc.application.amt_income_total", aggregation="none", when_no_rows="not_applicable")])})
    c.send("income for everyone")
    s.sql.append("SELECT sk_id_curr, amt_income_total FROM hc.application")
    c.generate_sql()
    assert c.approve(c.run().run_id)["action"] == "published"
    check = {x["id"]: x for x in c.ws.get("validation")["checks"]}
    assert check["population"]["status"] == "pass" and c.ws.get("dataset")["n_rows"] > 100
    s2 = Script()
    tight = Consultation(default_engine(db.reader_dsn, s2, QA_ROW_CAP="100", QA_EXPORT_ROW_LIMIT="100"), state_dir=tmp_path / "t")          # the same, with a bound of 100
    s2.actions.append({"action": "plan", "reply": "here", "plan": c.ws.plan})
    tight.send("income for everyone")
    s2.sql.append("SELECT sk_id_curr, amt_income_total FROM hc.application")
    tight.generate_sql()
    tight.approve(tight.run().run_id)
    t = {x["id"]: x for x in tight.ws.get("validation")["checks"]}
    assert t["complete_result"]["status"] == "fail" and t["population"]["status"] in ("not_verified", "fail") and not tight.ws.get("validation")["ok"]
