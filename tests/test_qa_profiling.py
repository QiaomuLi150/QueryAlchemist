"""M21 stage profiling: StageTimer, per-run timings in provenance and the audit log, UI expander."""
import json
import time

from nl2sql.diag import arms as A
from nl2sql.m21.profiling import StageTimer, format_timings
from nl2sql.qa.config import QAConfig
from nl2sql.qa.engine import Engine
from nl2sql.qa.session import PUBLISHED, QASession
from tests.qa_support import SQL_BIKES, Scripted, demo_rules, shared_db


def test_stage_timer_accumulates_and_is_thread_safe():
    t = StageTimer()
    with t.stage("a"):
        time.sleep(0.01)
    t.add("a", 5, n=2, prompt_tokens=3)
    t.add("a", 1, prompt_tokens=4)
    s = t.snapshot()
    assert s["a"]["n"] == 4 and s["a"]["ms"] >= 16 and s["a"]["prompt_tokens"] == 7
    assert "a" not in format_timings({}) and "inference 5 ms" in format_timings({"inference": {"n": 1, "ms": 5.0}})


def test_run_timings_in_provenance_and_audit(tmp_path):
    class Arm:
        def __call__(self, q, tables, samples, chat, run):
            chat([{"role": "system", "content": "s"}, {"role": "user", "content": "u" * 80}], None)
            chat([{"role": "system", "content": "s"}, {"role": "user", "content": "u" * 80}, {"role": "assistant", "content": "{}"}, {"role": "user", "content": "fix"}], None)
            run("SELECT count(*) FROM ebikeshop.bikes")
            run("SELECT count(*) FROM ebikeshop.jobs")
            time.sleep(0.02)
            return A.Result(arm="PX", status="answer", sql=SQL_BIKES, calls=2)

    class Chat(Scripted):
        def __call__(self, m, schema=None):
            time.sleep(0.03)
            return "{}"
    eng = Engine(shared_db().reader_dsn, Chat(demo_rules), "PX", registry={"PX": Arm()}, config=QAConfig())
    s = QASession(eng, "alice", "s1", audit_path=tmp_path / "a.jsonl")
    r = s.ask("q")
    t = r.timings
    assert t["inference"]["n"] == 1 and t["repair"]["n"] == 1 and t["inference"]["ms"] >= 25 and t["probes"]["n"] == 2
    assert t["inference"]["prompt_tokens"] > 0 and t["retrieval"]["ms"] > 0 and t["verification"]["ms"] >= 15
    s.approve(r.run_id)
    assert r.state == PUBLISHED
    prov = r.publication.provenance
    assert set(prov["timings"]) >= {"inference", "repair", "retrieval", "verification", "probes", "execution_approved", "publication"} and prov["probes"] == 2
    ev = [json.loads(x) for x in (tmp_path / "a.jsonl").read_text().splitlines()]
    prof = [e for e in ev if e["event"] == "profile"]
    assert [e["phase"] for e in prof] == ["proposal", "approved"] and prof[0]["timings"]["probes"]["n"] == 2 and "execution_approved" in prof[1]["timings"]


def test_edit_sql_records_dry_run_stage():
    eng = Engine(shared_db().reader_dsn, Scripted(demo_rules), config=QAConfig())
    s = QASession(eng, "alice", "s1")
    r = s.ask("bikes by type")
    s.edit_sql(r.run_id, "SELECT bike_type FROM ebikeshop.bikes")
    assert r.timings["execution_dry_run"]["n"] == 1


def test_app_provenance_shows_timings():
    from tests.test_qa_app import start
    at, eng = start()
    at.chat_input[0].set_value("How many bikes by type?").run()
    [b for b in at.button if b.label == "Approve & run"][0].click().run()
    assert not at.exception
    assert any("Stage timings:" in c.value and "execution_approved" in c.value for c in at.caption)
