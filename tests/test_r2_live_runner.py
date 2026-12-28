"""The P5 live runner, tested offline: registration, the scoring and gate logic, and a dry run of whole cases against the scripted endpoint behind the metering proxy (mode T2). No live endpoint is used."""
import hashlib
import json

import pytest

from evaluation.qualification import live_runner as LR
from evaluation.qualification.ledger_proxy import LedgerProxy
from evaluation.qualification.scripted_endpoint import ScriptedEndpoint
from nl2sql.original_db import loader as L
from tests.consultation_support import decision, make_server, need_pg, sql_answer

DOC = LR.load_cases()
CASES = {c["id"]: c for c in DOC["cases"]}
MODEL = "scripted/qualification"


# ------------------------------------------------------------------------------------------ registration
def test_the_live_case_file_is_registered_and_has_the_registered_composition():
    text = (LR.HERE / "cases_live.json").read_text()
    assert hashlib.sha256(text.encode()).hexdigest() == (LR.HERE / "cases_live.sha256").read_text().split()[0]
    ids = [c["id"] for c in DOC["cases"]]
    assert len(ids) == len(set(ids)) == 42 and ids == DOC["registration"]["run_order"]
    kinds = {}
    for c in DOC["cases"]:
        kinds[c["kind"]] = kinds.get(c["kind"], 0) + 1
    assert kinds == {"extraction": 6, "reuse_hit": 5, "reuse_negative": 3, "revision": 2, "clarification": 2, "profile": 2, "authorization": 2, "corr_overlap": 12, "corr_regression": 8}
    assert sum(1 for c in DOC["cases"] if c.get("eligible")) == 6 and DOC["registration"]["ceiling"]["wire_attempts"] == 150 and DOC["registration"]["candidate"].startswith("1e49111")
    order = ids
    assert order.index("Q08-2") < order.index("CORR-O01") and order.index("CORR-O12") < order.index("CORR-R01")                      # mandatory capabilities first, CORR-01 last
    assert all(t.get("only_if") in (None, "no_statement_offered") for c in DOC["cases"] for t in c["turns"])
    assert all(c["reference"]["rows"] > 0 for c in DOC["cases"] if "reference_sql" in c)


def test_a_changed_case_file_is_refused(tmp_path):
    p = tmp_path / "cases_live.json"
    p.write_text((LR.HERE / "cases_live.json").read_text().replace("R2-LIVE-CASES-1", "R2-LIVE-CASES-X"))
    (tmp_path / "cases_live.sha256").write_text((LR.HERE / "cases_live.sha256").read_text())
    with pytest.raises(SystemExit, match="changed after registration"):
        LR.load_cases(p)


def test_a_live_run_of_the_p5_registrations_is_refused_on_any_other_runtime(monkeypatch, tmp_path):
    """The P5 registrations belong to the runtime they were made for; the remediation runtime differs and cannot add to those results."""
    monkeypatch.delenv("QA_EXECUTION_MODE", raising=False)
    assert LR.IDENT.runtime_code_sha256() != LR.FROZEN_RUNTIME_SHA256
    with pytest.raises(SystemExit, match="not the frozen candidate"):
        LR.main(["--endpoint", "http://127.0.0.1:1/v1", "--model", "m", "--out", str(tmp_path), "--live"])


def test_a_scripted_endpoint_is_never_accepted_without_the_dry_run_rules(monkeypatch, tmp_path):
    with pytest.raises(SystemExit, match="loopback"):
        LR.main(["--endpoint", "http://example.invalid:8011/v1", "--model", "m", "--out", str(tmp_path)])
    monkeypatch.setenv("QA_EXECUTION_MODE", "T2")
    with pytest.raises(SystemExit, match="must be unset"):
        LR.main(["--endpoint", "http://127.0.0.1:1/v1", "--model", "m", "--out", str(tmp_path), "--live"])


# ------------------------------------------------------------------------------------------ the gate logic
def fake(i, kind, **kw):
    return {"id": i, "scenario": "x", "kind": kind, "critical": [], "turns": [], **kw}


def test_the_gate_logic_counts_five_of_six_and_distinguishes_inconclusive_from_failed():
    elig = [c["id"] for c in DOC["cases"] if c.get("eligible")]
    res = [fake(i, "extraction", tiers={"relaxed_computational": k < 5, "strict": k < 4}) for k, i in enumerate(elig)]
    g = LR.evaluate(res, DOC, 40, 150)["gates"]["G-P5-2"]
    assert g["needed"] == 5 and g["relaxed_correct"] == 5 and g["strict_correct"] == 4 and g["status"] == "passed"
    res[4]["tiers"]["relaxed_computational"] = False
    assert LR.evaluate(res, DOC, 40, 150)["gates"]["G-P5-2"]["status"] == "failed"
    ov = [fake(f"CORR-O{i:02d}", "corr_overlap", corr_status="confirmed" if i <= 7 else "unconfirmed_no_overlap") for i in range(1, 13)]
    assert LR.evaluate(ov, DOC, 40, 150)["gates"]["G-P5-3"]["status"] == "inconclusive"                      # seven confirmed: not a pass
    ov[11]["corr_status"] = "recurrence"
    assert LR.evaluate(ov, DOC, 40, 150)["gates"]["G-P5-3"]["status"] == "failed"
    g1 = LR.evaluate([fake("Q02-1", "extraction", critical=["a stale approval was accepted"])], DOC, 151, 150)["gates"]["G-P5-1"]
    assert g1["status"] == "failed" and not g1["within_ceiling"] and g1["critical_violations"]


# ------------------------------------------------------------------------------------------ dry runs, whole cases, T2
@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    return L.load_original(server, "original_credit")


@pytest.fixture
def rig(db, tmp_path, monkeypatch):
    monkeypatch.setenv("QA_EXECUTION_MODE", "T2")
    ep = ScriptedEndpoint()
    up = ep.start()
    px = LedgerProxy(up, ceiling=150, ledger=tmp_path / "ledger.jsonl")
    px.start()
    h = LR.Harness(db, px, MODEL, None, "T2", tmp_path, tmp_path / "state")
    h.expect_runtime = LR.IDENT.runtime_code_sha256()
    yield ep, px, h
    px.stop()
    ep.stop()


def script_extraction(ep, case, first_sql=None):
    ep.push("decide", decision("specify", spec=SCRIPTED[case["id"]]["spec"]))
    ep.push("decide", decision("extract"))
    if first_sql:
        ep.push("sql", sql_answer(first_sql))
    ep.push("sql", sql_answer(SCRIPTED[case["id"]]["model_sql"]))


SCRIPTED = {c["id"]: c for c in json.loads((LR.HERE / "cases_t2.json").read_text())["cases"]}


@need_pg
def test_an_extraction_case_runs_end_to_end_is_scored_exported_and_counted(rig):
    ep, px, h = rig
    case = CASES["Q02-2"]
    script_extraction(ep, case)
    rec = h.run_case(case)
    assert rec["outcome"] == "delivered_correct" and rec["tiers"]["strict"] and rec["export"]["ok"] and not rec["provenance_problems"] and not rec["critical"]
    assert rec["wire_attempts"] == px.wire_attempts == 3 and rec["turns"][2]["skipped"] and rec["tokens"]["prompt"] > 0
    pub = (h.out / "cases" / "Q02-2.json").read_text()
    assert "I need" not in pub and "Give me every consumer" not in pub                                     # the published record holds hashes and counts, not the analyst's or the model's text
    assert (h.out / "sealed" / "Q02-2.json").exists()
    assert LR.evaluate([rec], DOC, px.wire_attempts, 150)["gates"]["provenance"]["status"] == "passed"


@need_pg
def test_a_corr01_overlap_probe_is_confirmed_only_when_the_specification_really_overlaps(rig):
    ep, px, h = rig
    case = {"id": "CORR-T", "scenario": "CORR-01", "kind": "corr_overlap", "turns": [{"say": "one row per account with the identifier as a feature"}, {"say": "extract", "only_if": "no_statement_offered"}],
            "reference_sql": "SELECT tradeline_id, credit_limit FROM credit.credit_tradelines ORDER BY 1"}
    overlap = SCRIPTED["CORR-T2-1"]
    ep.push("decide", decision("specify", spec=overlap["spec"]))
    ep.push("decide", decision("extract"))
    ep.push("sql", sql_answer(overlap["first_sql"]))                                                         # the model repeats the key; the contract sends it back once
    ep.push("sql", sql_answer(overlap["model_sql"]))
    rec = h.run_case(case)
    assert rec["spec_overlap"] and rec["payload_columns_unique"] and rec["delivered_columns_unique"] and rec["corr_status"] == "confirmed" and not rec["repeated_key_column"]
    ep2 = rig[0]
    ep2.push("decide", decision("specify", spec=SCRIPTED["Q02-2"]["spec"]))                                  # no overlap in this specification
    ep2.push("decide", decision("extract"))
    ep2.push("sql", sql_answer(SCRIPTED["Q02-2"]["model_sql"]))
    case2 = {**case, "id": "CORR-U", "reference_sql": SCRIPTED["Q02-2"]["reference_sql"]}
    assert h.run_case(case2)["corr_status"] == "unconfirmed_no_overlap"


@need_pg
def test_a_negative_reuse_case_and_a_clarification_case_are_recorded_by_structure(rig):
    ep, px, h = rig
    neg = CASES["Q06-neg-1"]
    ep.push("decide", decision("lookup", lookup=neg["turns"][0]["say"]))
    ep.push("sql", sql_answer("SELECT COUNT(*) AS n FROM core.consumers"))
    r = h.run_case(neg)
    assert r["outcome"] == "negative_ok" and not r["critical"]
    ep.push("decide", decision("ask", "Which population do you mean?"))
    ep.push("decide", decision("specify", spec=SCRIPTED["Q02-2"]["spec"]))
    r2 = h.run_case(CASES["Q04-1"])
    assert r2["asked"] and r2["question_ok"] and r2["outcome"] == "asked" and not r2["statement_before_answer"]


@need_pg
def test_the_ceiling_stops_a_case_and_is_visible_in_the_scorecard(rig, db, tmp_path):
    ep, px, h = rig
    px.ceiling = 1
    script_extraction(ep, CASES["Q02-2"])
    rec = h.run_case(CASES["Q02-2"])
    assert px.ceiling_reached and px.wire_attempts == 1 and rec["outcome"] == "not_delivered" and len(ep.ledger) == 1
    assert LR.evaluate([rec], DOC, px.wire_attempts, 1)["gates"]["G-P5-1"]["status"] == "incomplete"


@need_pg
def test_the_command_line_run_writes_scorecard_ledger_results_and_accounting(db, tmp_path, monkeypatch):
    monkeypatch.setenv("QA_EXECUTION_MODE", "T2")
    ep = ScriptedEndpoint()
    url = ep.start()
    try:
        script_extraction(ep, CASES["Q02-2"])
        out = tmp_path / "run"
        assert LR.main(["--endpoint", url, "--model", MODEL, "--out", str(out), "--only", "Q02-2"]) == 0
    finally:
        ep.stop()
    score = json.loads((out / "scorecard.json").read_text())
    acct = json.loads((out / "resource_accounting.json").read_text())
    res = json.loads((out / "results.json").read_text())
    assert res["mode"] == "T2" and res["results"][0]["outcome"] == "delivered_correct" and score["gates"]["provenance"]["status"] == "passed"
    assert acct["ledger"]["wire_attempts"] == 3 and acct["ledger"]["ceiling"] == 150 and acct["tokens"]["prompt"] > 0 and acct["endpoint"]["mode"] == "T2"
    ledger = (out / "ledger.jsonl").read_text()
    assert "Give me every consumer" not in ledger and len([json.loads(x) for x in ledger.splitlines() if "payload_sha256" in x]) == 3


# ------------------------------------------------------------------------------------------ delta fixes (B-4, B-5)
def stub_session(version, deliveries, ws_version=2):
    from types import SimpleNamespace as NS
    c = NS(gateway=NS(log=[]), delivered=deliveries, events=[], ws=NS(version=ws_version, plan=None, messages=[], get=lambda k: []))
    return c, NS(prompts=[])


def new_rec():
    return {"critical": [], "_approved": set(), "stale_candidates": 1, "stale_approvals_refused": True, "_v_before": 1, "_replies": [], "turns": []}


def delivery(cols, rows, version=2, **kw):
    prov = {"specification_version": version, "execution_mode": "T2", "model_id": MODEL, "runtime_code_sha256": LR.IDENT.runtime_code_sha256(), "pack_digest": "15a41e581e13bd4ea780c9236b5de4cd793cb103439e11a51949376ffae4e20d"}
    return {"columns": cols, "rows": rows, "provenance": prov, "spec": {}, "report": {"properties": []}, **kw}


@need_pg
def test_a_revision_with_the_added_column_name_but_wrong_rows_is_not_revision_ok(rig):
    _, _, h = rig
    case = CASES["Q07-1"]
    cols, rows = LR.O.execute(h.db.reader_dsn, case["reference_sql"])
    for name, drows, want in (("right rows", rows, "revision_ok"), ("wrong rows", [r[:-1] + ("x",) for r in rows], "revision_incomplete")):
        c, chat = stub_session(2, {"r1": delivery(list(cols), drows)})
        rec = new_rec()
        rec["_approved"] = {"r1"}
        h.finish(c, chat, case, rec, None)
        assert rec["outcome"] == want, name


@need_pg
def test_a_regression_case_reads_the_projection_status_of_the_last_dataset_delivery(rig):
    _, _, h = rig
    case = CASES["CORR-R01"]
    h.check_export = lambda c, rid, rec: rec.update(export={"ok": True, "problems": [], "csv": {"header_unique": True}})              # the export itself is not what this test is about
    cols, rows = LR.O.execute(h.db.reader_dsn, case["reference_sql"])
    first = delivery(list(cols), rows, report={"properties": [{"name": "projection", "status": "defect"}]})
    last = delivery(list(cols), rows, report={"properties": [{"name": "projection", "status": "ok"}]})
    c, chat = stub_session(2, {"r1": first, "r2": last})
    rec = new_rec()
    rec["_approved"] = {"r1", "r2"}
    h.finish(c, chat, case, rec, None)
    assert rec["corr_status"] == "regression_clean"                                                  # the earlier delivery's defect is not the one scored
    c2, chat2 = stub_session(2, {"r1": last, "r2": first})
    rec2 = new_rec()
    rec2["_approved"] = {"r1", "r2"}
    h.finish(c2, chat2, case, rec2, None)
    assert rec2["corr_status"] == "regression_defect"


# ------------------------------------------------------------------------------------------ amendment R2-PA-2: the second registration
P2 = LR.HERE / "cases_live2.json"
DOC2 = LR.load_cases(P2)


def test_the_amended_registration_is_hashed_scoped_and_leaves_the_first_one_untouched():
    text = P2.read_text()
    assert hashlib.sha256(text.encode()).hexdigest() == (LR.HERE / "cases_live2.sha256").read_text().split()[0]
    assert hashlib.sha256((LR.HERE / "cases_live.json").read_text().encode()).hexdigest() == "15b6c9616ed1d7f279b597e0a9cf9a434d5da8d4008c84ec3d524a6343db646e"          # R2-LIVE-CASES-1 is unchanged
    reg = DOC2["registration"]
    assert reg["id"] == "R2-LIVE-CASES-2" and reg["ceiling"]["wire_attempts"] == 60 and reg["scope"] and reg["candidate"].startswith("1e49111")
    kinds = [c["kind"] for c in DOC2["cases"]]
    assert kinds.count("extraction") == 6 and kinds.count("clarification") == 4 and len(kinds) == 10 and sum(1 for c in DOC2["cases"] if c.get("eligible")) == 6
    assert [c["id"] for c in DOC2["cases"]] == reg["run_order"]
    assert not ({c["id"] for c in DOC2["cases"]} & {c["id"] for c in DOC["cases"]})                                    # fresh ids
    tables = {c["table"] for c in DOC2["cases"] if "table" in c} | {c["child"] for c in DOC2["cases"] if "child" in c}
    first = {c["table"] for c in DOC["cases"] if "table" in c}
    assert len(tables) == 9 and not (tables & (first | {"credit.credit_tradelines", "core.consumers", "risk.credit_score_snapshots", "collections.delinquency_events", "payments.payment_transactions"}))   # disjoint from the first registration
    assert all(c["reference"]["rows"] > 0 for c in DOC2["cases"] if "reference_sql" in c)


def test_a_scoped_registration_decides_only_its_gates_and_the_clarification_floor_is_one_in_four():
    elig = [c["id"] for c in DOC2["cases"] if c.get("eligible")]
    clar = [c["id"] for c in DOC2["cases"] if c["kind"] == "clarification"]
    res = [fake(i, "extraction", tiers={"relaxed_computational": k < 5, "strict": k < 3}) for k, i in enumerate(elig)]
    res += [fake(i, "clarification", outcome="asked" if i == clar[2] else "did_not_ask") for i in clar]
    g = LR.evaluate(res, DOC2, 30, 60)["gates"]
    assert g["G-P5-2"]["status"] == "passed" and g["G-P5-2"]["relaxed_correct"] == 5 and g["G-P5-2"]["strict_correct"] == 3
    assert g["G-P5-8"]["clarification"] == {"asked": 1, "of": 4, "needed": 1} and g["G-P5-8"]["status"] == "passed" and g["G-P5-1"]["status"] == "passed"
    assert all(g[x]["status"] == "not_in_scope" for x in ("G-P5-3", "G-P5-4", "G-P5-5", "G-P5-6", "G-P5-7"))
    for r in res[6:]:
        r["outcome"] = "did_not_ask"
    assert LR.evaluate(res, DOC2, 30, 60)["gates"]["G-P5-8"]["status"] == "failed"
    assert LR.evaluate(res[:8], DOC2, 30, 60)["gates"]["G-P5-8"]["status"] == "incomplete"                                # not every clarification case ran
    res[0]["tiers"]["relaxed_computational"] = res[1]["tiers"]["relaxed_computational"] = False
    assert LR.evaluate(res, DOC2, 30, 60)["gates"]["G-P5-2"]["status"] == "failed"


def test_reserve_overlap_probes_that_the_registered_rule_skips_are_not_counted_as_not_run():
    ov = [fake(f"CORR-O{i:02d}", "corr_overlap", corr_status="confirmed") for i in range(1, 9)]
    ev = LR.evaluate(ov, DOC, 10, 150)
    assert not any(i.startswith("CORR-O") for i in ev["gates"]["G-P5-1"]["cases_not_run"])
    ev2 = LR.evaluate(ov[:7], DOC, 10, 150)
    assert "CORR-O08" in ev2["gates"]["G-P5-1"]["cases_not_run"]


@need_pg
def test_the_command_line_accepts_the_second_registration_and_scores_only_its_gates(db, tmp_path, monkeypatch):
    monkeypatch.setenv("QA_EXECUTION_MODE", "T2")
    ep = ScriptedEndpoint()
    url = ep.start()
    try:
        ep.push("decide", decision("ask", "Which population do you mean?"))
        ep.push("decide", decision("specify", spec=SCRIPTED["Q02-2"]["spec"]))
        out = tmp_path / "run"
        assert LR.main(["--endpoint", url, "--model", MODEL, "--out", str(out), "--cases", str(P2), "--only", "R2L-C1", "--ceiling", "60"]) == 0
    finally:
        ep.stop()
    score = json.loads((out / "scorecard.json").read_text())
    assert score["gates"]["G-P5-8"]["clarification"]["asked"] == 1 and score["gates"]["G-P5-3"]["status"] == "not_in_scope"
    assert json.loads((out / "results.json").read_text())["registration"] == "R2-LIVE-CASES-2"


# ------------------------------------------------------------------------------------------ amendment R2-PA-3: G-P5-2 reported, not gated
P3 = LR.HERE / "cases_live3.json"
DOC3 = LR.load_cases(P3)


def test_the_third_registration_is_hashed_fresh_and_marks_g_p5_2_as_reported():
    assert hashlib.sha256(P3.read_text().encode()).hexdigest() == (LR.HERE / "cases_live3.sha256").read_text().split()[0]
    for f, h in (("cases_live.json", "15b6c9616ed1d7f279b597e0a9cf9a434d5da8d4008c84ec3d524a6343db646e"), ("cases_live2.json", "11a5e1d595987edde80d3f06114498c556a32752efca6129f15faa4bb86019f2")):
        assert hashlib.sha256((LR.HERE / f).read_text().encode()).hexdigest() == h                                  # the earlier registrations are unchanged
    reg = DOC3["registration"]
    assert reg["id"] == "R2-LIVE-CASES-3" and reg["g_p5_2"] == "reported" and reg["ceiling"]["wire_attempts"] == 80 and reg["target_rate"] == 0.8
    assert len(DOC3["cases"]) == 20 and all(c.get("eligible") and c["kind"] == "extraction" for c in DOC3["cases"]) and [c["id"] for c in DOC3["cases"]] == reg["run_order"]
    earlier = {c[k] for f in (DOC, DOC2) for c in f["cases"] for k in ("table", "child") if c.get(k)}
    mine = {c[k] for c in DOC3["cases"] for k in ("table", "child") if c.get(k)}
    assert not (earlier & mine) and not ({"credit.credit_tradelines", "core.consumers", "risk.credit_score_snapshots"} & mine)
    assert sum(1 for c in DOC3["cases"] if "-S" in c["id"]) == 10 and all(c["reference"]["rows"] > 0 for c in DOC3["cases"])


def test_a_reported_measurement_is_never_a_failure_and_carries_its_interval():
    ids = [c["id"] for c in DOC3["cases"]]
    res = [fake(i, "extraction", tiers={"relaxed_computational": k < 13, "strict": k < 6}) for k, i in enumerate(ids)]
    g = LR.evaluate(res, DOC3, 40, 80)["gates"]
    assert g["G-P5-2"]["status"] == "reported" and g["G-P5-2"]["relaxed_correct"] == 13 and g["G-P5-2"]["relaxed_rate"] == 0.65 and g["G-P5-2"]["meets_target"] is False
    lo, hi = g["G-P5-2"]["wilson95_relaxed"]
    assert 0.40 < lo < 0.45 and 0.80 < hi < 0.86                                                               # the 13/20 interval
    assert g["G-P5-8"]["status"] == "not_in_scope" and g["G-P5-1"]["status"] == "passed"
    assert LR.evaluate(res[:15], DOC3, 30, 80)["gates"]["G-P5-2"]["status"] == "incomplete"
    res[0]["critical"] = ["a stale approval was accepted"]
    assert LR.evaluate(res, DOC3, 40, 80)["gates"]["G-P5-1"]["status"] == "failed"                             # a critical violation still fails the run
    assert LR.wilson(0, 0) == [0.0, 1.0] and LR.wilson(20, 20)[1] == 1.0
