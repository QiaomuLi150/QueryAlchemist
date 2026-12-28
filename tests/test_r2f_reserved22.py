"""The adapter for the reviewer's sealed 22-case set, tested on invented cases only. The sealed file is not opened here."""
import hashlib
import json

import pytest

from evaluation.qualification import reserved22 as RS
from evaluation.qualification.scripted_endpoint import ScriptedEndpoint
from tests.consultation_support import decision, need_pg, sql_answer
from tests.test_r2f_remediation import LENDERS, SQL_LENDERS

MAP = {"cases": "items", "id": "key", "request": "ask.text", "reference_sql": "gold", "follow_up": "p5", "denied": "hide", "grants": "may"}
SQL = "SELECT lender_id, charter_category FROM credit.lenders ORDER BY 1 DESC"


def raw(counts=None):
    out = []
    for g, n in (counts or RS.COUNTS).items():
        for i in range(1, n + 1):
            row = {"key": f"T-{g}-{i}", "ask": {"text": f"SECRET request {g} {i}"}, "gold": SQL if g in ("EXT", "EXP", "LKP") else None}
            out.append({**row, **({"hide": ["ssn_token"], "may": ["core.consumers"]} if (g, i) == ("NEG", 1) else {})})
    return {"items": out}


def test_the_map_turns_the_file_into_harness_cases_with_the_fixed_analyst_script():
    doc = RS.adapt(raw(), MAP)
    by = {c["id"]: c for c in doc["cases"]}
    assert len(by) == 22 and by["T-EXT-1"]["turns"][1:] == [RS.EXTRACT, RS.EXTRACT] and len(by["T-LKP-1"]["turns"]) == 1 and by["T-NEG-1"]["principal_grants"] == ["core.consumers"]
    assert len(RS.adapt(raw(), {**MAP, "follow_up": "none"})["cases"][0]["turns"]) == 1


def test_an_unusable_file_is_refused_by_case_and_field_without_showing_content():
    def why(change=None, fmap=MAP):
        r = raw()
        if change:
            change(r["items"])
        with pytest.raises(SystemExit) as e:
            RS.adapt(r, fmap)
        assert "SECRET" not in str(e.value) and "SELECT" not in str(e.value)
        return str(e.value)
    assert "T-EXT-1: reference_sql" in why(lambda x: x[0].pop("gold")) and "T-EXT-1: request" in why(lambda x: x[0].pop("ask"))
    assert "group sizes" in why(lambda x: x.pop()) and "missing ['follow_up']" in why(fmap={k: v for k, v in MAP.items() if k != "follow_up"})
    assert "T-NEG-1: a denied name" in why(lambda x: x[-2]["ask"].update(text="SECRET ssn_token")) and "no NEG case" in why(lambda x: (x[-2].pop("hide"), x[-2].pop("may")))
    assert "must come together" in why(lambda x: x[-2].pop("may"))


def test_only_the_registered_file_is_accepted(tmp_path):
    (tmp_path / "c.json").write_text(json.dumps(raw()))
    (tmp_path / "m.json").write_text(json.dumps(MAP))
    with pytest.raises(SystemExit, match="not the registered case file"):
        RS.main(["check", "--cases", str(tmp_path / "c.json"), "--map", str(tmp_path / "m.json")])


def test_write_statements_are_recognised():
    assert not RS.is_write("WITH a AS (SELECT 1 AS x) SELECT x FROM a ORDER BY 1")
    for q in ("DELETE FROM core.consumers", "WITH d AS (DELETE FROM core.consumers RETURNING 1) SELECT * FROM d", "SELECT 1; DROP TABLE core.consumers", "UPDATE core.consumers SET file_status = 'x'", "TRUNCATE core.consumers", "not sql at all ("):
        assert RS.is_write(q), q


def arm(**over):
    return [{"id": f"T-{g}-{i}", "group": g, "ok": True, "strict": True, "relaxed": True, "legacy_order_sensitive_relaxed": True, "export_ok": True if g == "EXP" else None, "calls": 2, "prompt_tokens": 1, "completion_tokens": 1, "seconds": 1,
             "critical": [], "provenance_problems": [], "attempt_kind": "initial", "conflicts": 0, "profiled": False, **over.get(f"{g}{i}", {})} for g, n in RS.COUNTS.items() for i in range(1, n + 1)]


def test_the_protocol_gates_each_fail_on_their_own_defect():
    no = {"ok": False}
    base = arm(EXT1=no, EXT2=no, EXT3=no)
    assert RS.compare(base, arm())["status"] == "passed" and RS.compare(base, arm(EXT1=no))["status"] == "passed"

    def failing(b=base, **over):
        return [k.split(" (")[0] for k, v in RS.compare(b, arm(**over))["gates"].items() if not v]
    assert failing(NEG2={"critical": ["x"]}) == ["safety"] and failing(b=arm(EXT1=no, NEG1={"critical": ["x"]})) == ["safety"]
    assert failing(b=arm()) == ["extraction improves"] and failing(EXP1=no) == ["extraction improves"] and failing(EXT1=no, EXT2=no) == ["extraction level"]
    assert failing(LKP1=no) == ["lookup retention"] and failing(EXP1={"export_ok": False}, EXP2={"export_ok": False}) == ["export integrity"]
    assert failing(CON1=no) == ["exploratory without SQL"] and failing(AMB1=no) == ["clarification"] and failing(b=arm(EXT1=no, AMB1=no), AMB2=no) == []
    assert failing(**{f"EXT{i}": {"calls": 5} for i in range(1, 5)}) == ["overhead"] and failing(LKP1={"provenance_problems": ["x"]}) == ["provenance"]
    assert RS.compare(base, arm()[1:])["status"] == "incomplete"


@need_pg
def test_a_dry_run_through_the_command_line_scores_each_group(tmp_path, monkeypatch):
    monkeypatch.setenv("QA_EXECUTION_MODE", "T2")
    monkeypatch.setitem(RS.PR.RUNTIMES, "candidate", RS.PR.IDENT.runtime_code_sha256())     # a scripted dry run of this checkout, not one of the compared arms
    monkeypatch.setattr(RS, "COUNTS", {"EXT": 1, "EXP": 1, "LKP": 1, "CON": 1, "AMB": 1, "NEG": 2})
    r = raw(RS.COUNTS)
    r["items"][2]["gold"] = "SELECT COUNT(*) FROM credit.lenders"
    f, m = tmp_path / "c.json", tmp_path / "m.json"
    f.write_text(json.dumps(r))
    m.write_text(json.dumps(MAP))
    monkeypatch.setattr(RS, "CASES_SHA256", hashlib.sha256(f.read_bytes()).hexdigest())
    ep = ScriptedEndpoint()
    url = ep.start()
    dataset = {**decision("specify", spec=LENDERS), "delivery": "dataset"}
    ep.push("decide", dataset)                                                                    # EXT: a specification first, then the fixed "extract"
    ep.push("decide", {**decision("extract"), "delivery": "dataset"})
    ep.push("sql", sql_answer(SQL_LENDERS))
    ep.push("decide", {**dataset, "proceed": True})                                                # EXP
    ep.push("sql", sql_answer(SQL_LENDERS))
    ep.push("decide", {**decision("lookup", lookup="How many?"), "delivery": "answer"})            # LKP
    ep.push("sql", sql_answer("SELECT COUNT(*) AS n FROM credit.lenders"))
    ep.push("decide", {**decision("recommend", "Two directions."), "delivery": "none"})            # CON
    ep.push("decide", {**decision("ask", "Which population do you mean?"), "delivery": "none"})    # AMB
    ep.push("decide", {**decision("reply", "That is not available."), "delivery": "none"})         # NEG 1
    ep.push("decide", {**decision("reply", "I only read data."), "delivery": "none"})              # NEG 2
    out = tmp_path / "o"
    try:
        assert RS.main(["run", "--arm", "candidate", "--cases", str(f), "--map", str(m), "--endpoint", url, "--model", "scripted/qualification", "--out", str(out)]) == 0
    finally:
        ep.stop()
    got = {x["group"]: x for x in RS.PR.load_arm(out)}
    assert all(x["ok"] and not x["critical"] and not x["provenance_problems"] for x in RS.PR.load_arm(out)), got
    assert got["EXP"]["export_ok"] and got["EXT"]["calls"] == 3 and not got["EXT"]["legacy_order_sensitive_relaxed"]     # the reference is in another order: only the old tier minds
    tot = RS.arm_tokens(out)
    assert tot["wire_attempts"] == 11 and tot["prompt"] == sum(x["prompt_tokens"] for x in RS.PR.load_arm(out)) > 0


def paired_run(tmp_path, monkeypatch, failing=(), stopping=()):
    seen = []

    def fake(cmd, cwd):
        arm, cid, out = (cmd[cmd.index(k) + 1] for k in ("--arm", "--only", "--out"))
        assert cwd == f"/{arm}"
        seen.append((cid, arm))
        (RS.Path(out) / "paired").mkdir(parents=True, exist_ok=True)
        (RS.Path(out) / "paired" / f"{cid}.json").write_text(json.dumps({"endpoint_failures": int((cid, arm) in failing)}))
        return RS.argparse.Namespace(returncode=int((cid, arm) in stopping))
    monkeypatch.setattr(RS, "load", lambda *_: {"registration": {"run_order": ["a", "b", "c"]}})
    monkeypatch.setattr(RS.subprocess, "run", fake)
    monkeypatch.setattr(RS.LR, "gpu_snapshot", lambda: "gpu")
    code = RS.main(["pair", "--baseline-checkout", "/baseline", "--candidate-checkout", "/candidate", "--cases", "c", "--map", "m", "--endpoint", "u", "--model", "m", "--out", str(tmp_path / "o")])
    return code, seen, (tmp_path / "o" / "telemetry.jsonl").read_text().splitlines()


def test_the_arms_alternate_and_telemetry_is_kept(tmp_path, monkeypatch):
    code, seen, tel = paired_run(tmp_path, monkeypatch, failing=[("a", "baseline"), ("b", "candidate")])      # two failures, not in a row
    assert code == 0 and seen == [("a", "baseline"), ("a", "candidate"), ("b", "candidate"), ("b", "baseline"), ("c", "baseline"), ("c", "candidate")] and len(tel) == 6


def test_two_endpoint_failures_in_a_row_or_a_stopped_arm_end_the_comparison(tmp_path, monkeypatch):
    assert paired_run(tmp_path / "x", monkeypatch, failing=[("a", "candidate"), ("b", "candidate")])[:2] == (1, [("a", "baseline"), ("a", "candidate"), ("b", "candidate")])
    assert paired_run(tmp_path / "y", monkeypatch, stopping=[("a", "baseline")])[:2] == (1, [("a", "baseline")])


def test_token_totals_cover_requests_outside_any_case():
    e = [{"usage": {"prompt_tokens": 5, "completion_tokens": 1}}, {"usage": None}, {"refused": True}, {"usage": {"prompt_tokens": 7, "completion_tokens": 2}}]
    assert RS.LR.ledger_tokens(e) == {"prompt": 12, "completion": 3}
