import json


from evaluation.supplementary import configs as C
from evaluation.supplementary import retrieval as R
from evaluation.supplementary.doubles import REQUEST_DELINQ, SQL_GOOD, sql_answer
from evaluation.supplementary.protocols import CaseInput, FixedTurns
from evaluation.supplementary.systems import run_attempt

from .conftest import need_pg

pytestmark = need_pg


def test_an_arm_runs_end_to_end_through_a_substituted_retrieval_service(db, tmp_path):
    """A whole-pipeline alternative: the same arm over another ranker. With the shipped configuration the result equals the default."""
    from evaluation.supplementary.doubles import Script
    from evaluation.supplementary.systems import make_env
    out = {}
    for label, factory in (("default", None), ("R0+G", R.service_factory(C.PUBLISHED_RETRIEVAL)), ("R3", R.service_factory(C.R3, embedder=R.SyntheticEmbedder(64)))):
        s = Script(); s.push("sql", sql_answer(SQL_GOOD))
        env = make_env(db.reader_dsn, s, tmp_path / label / "l.jsonl", cap=10, work=tmp_path / label / "w", counter=lambda x: len(x) // 4, service_factory=factory)
        r = run_attempt(env, "A1", CaseInput("f", "extraction", [REQUEST_DELINQ]), FixedTurns())
        out[label] = (r.outcome, r.publications[0]["rows_digest"] if r.publications else None)
    assert out["default"][0] == out["R0+G"][0] == out["R3"][0] == "published" and out["default"] == out["R0+G"]


def test_the_run_and_replay_commands_work_end_to_end_with_a_fake_model(db, tmp_path, capsys):
    from evaluation.supplementary.__main__ import main
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps([{"case_id": f"c{i}", "category": "extraction", "turns": [REQUEST_DELINQ]} for i in range(3)]))
    led = tmp_path / "l.jsonl"
    rc = main(["run", "--authorized-by", "test", "--chat", "evaluation.supplementary.tests.fakes:chat_factory", "--simulator", "evaluation.supplementary.protocols:FixedTurns",
               "--scorer", "evaluation.supplementary.tests.fakes:Scorer", "--dsn", db.reader_dsn, "--cases", str(cases), "--systems", "A1", "--ledger", str(led), "--cap", "10",
               "--work", str(tmp_path / "w")])
    assert rc == 0 and json.loads(capsys.readouterr().out.strip().splitlines()[-1])["attempts_run"] == 3
    # resumable: a second run finds every attempt done
    s = capsys.readouterr()
    rc = main(["run", "--authorized-by", "test", "--chat", "evaluation.supplementary.tests.fakes:chat_factory", "--simulator", "evaluation.supplementary.protocols:FixedTurns",
               "--dsn", db.reader_dsn, "--cases", str(cases), "--systems", "A1", "--ledger", str(led), "--cap", "10", "--work", str(tmp_path / "w")])
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["attempts_run"] == 0
    out = tmp_path / "replay.json"
    assert main(["replay", "--ledger", str(led), "--dsn", db.reader_dsn, "--arm", "A1", "--scorer", "evaluation.supplementary.tests.fakes:Scorer", "--out", str(out)]) == 0
    r = json.loads(out.read_text())
    assert r["proposals"] == 3 and r["summary"]["S2_governed"]["published_correct"] == 3 and s is not None


def test_the_cap_stops_a_run_cleanly(db, tmp_path, capsys):
    from evaluation.supplementary.__main__ import main
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps([{"case_id": f"c{i}", "category": "extraction", "turns": [REQUEST_DELINQ]} for i in range(5)]))
    main(["run", "--authorized-by", "t", "--chat", "evaluation.supplementary.tests.fakes:chat_factory", "--simulator", "evaluation.supplementary.protocols:FixedTurns", "--dsn", db.reader_dsn,
          "--cases", str(cases), "--systems", "A1", "--ledger", str(tmp_path / "l.jsonl"), "--cap", "2", "--work", str(tmp_path / "w")])
    res = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert res["requests_used"] == 2 and res["attempts_run"] >= 2
    from evaluation.supplementary.ledger import RequestLedger
    assert sum(1 for a in RequestLedger(tmp_path / "l.jsonl").attempts() if a["outcome"] == "budget_stopped") >= 1


def test_c3_and_c4_are_refused_as_separate_runs(db, tmp_path, capsys):
    from evaluation.supplementary.__main__ import main
    cases = tmp_path / "c.json"
    cases.write_text("[]")
    assert main(["run", "--authorized-by", "t", "--chat", "evaluation.supplementary.tests.fakes:chat_factory", "--simulator", "evaluation.supplementary.protocols:FixedTurns", "--dsn", db.reader_dsn,
                 "--cases", str(cases), "--systems", "C3", "--ledger", str(tmp_path / "l.jsonl")]) == 2
    assert "A3" in capsys.readouterr().err
