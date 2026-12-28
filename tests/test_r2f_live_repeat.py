"""The live repeat R2-F-REPEAT-1, tested offline: its registration, its gates, the refusals before a live run, and whole runs on the scripted endpoint. No live endpoint is used."""
import copy
import json

import pytest

from evaluation.qualification import author_live_repeat as AU
from evaluation.qualification import live_runner as LR
from evaluation.qualification.scripted_endpoint import ScriptedEndpoint
from tests.consultation_support import decision, need_pg, sql_answer

P = LR.HERE / "cases_repeat1.json"
DOC = LR.load_cases(P)
FIRST = {c["id"]: c for c in LR.load_cases()["cases"]}
MODEL = "scripted/qualification"
GOOD_Q10 = {"flows": {f: {"ok": True} for f in ("reuse_hit", "profile", "extraction_and_export", "revision")}, "manifest_problems": [], "export_verified": True, "export_provenance_problems": []}


# ------------------------------------------------------------------------------------------ registration
def test_the_registration_copies_the_first_ones_cases_unchanged():
    assert P.read_text() == AU.build()
    reg = DOC["registration"]
    assert all(c == FIRST[c["id"]] for c in DOC["cases"]) and [c["id"] for c in DOC["cases"]] == reg["run_order"]
    assert reg["run_order"] == ["Q05-1", "Q05-2"] + [f"CORR-O{i:02d}" for i in range(1, 13)] + [f"CORR-R{i:02d}" for i in range(1, 9)]
    assert reg["runtime_sha256"] == AU.RUNTIME != LR.FROZEN_RUNTIME_SHA256 and reg["ceiling"]["wire_attempts"] == 60


# ------------------------------------------------------------------------------------------ refusals before the first request
def live(tmp_path, *more):
    return LR.main(["--endpoint", "http://127.0.0.1:1/v1", "--model", "m", "--out", str(tmp_path / "o"), "--cases", str(P), "--live", *more])


def test_a_live_run_needs_the_registered_runtime_ceiling_and_browser(monkeypatch, tmp_path):
    monkeypatch.delenv("QA_EXECUTION_MODE", raising=False)
    with pytest.raises(SystemExit, match="registered ceiling is 60"):
        live(tmp_path, "--capture-python", "x")
    with pytest.raises(SystemExit, match="--capture-python is required"):
        live(tmp_path, "--ceiling", "60")
    asked = []
    monkeypatch.setattr(LR, "endpoint_identity", lambda url: asked.append(url) or {"id": "another"})
    for other in (LR.FROZEN_RUNTIME_SHA256, "0" * 64):
        monkeypatch.setattr(LR.IDENT, "runtime_code_sha256", lambda other=other: other)
        with pytest.raises(SystemExit, match="is not the frozen candidate"):
            live(tmp_path, "--ceiling", "60", "--capture-python", "x")
    assert not asked
    monkeypatch.setattr(LR.IDENT, "runtime_code_sha256", lambda: AU.RUNTIME)
    with pytest.raises(SystemExit, match="does not match the model"):                    # the right runtime passes that check and reaches the next one
        live(tmp_path, "--ceiling", "60", "--capture-python", "x")


# ------------------------------------------------------------------------------------------ the gates
def results(**over):
    out = []
    for c in DOC["cases"]:
        i = c["id"]
        if i in ("CORR-O09", "CORR-O10", "CORR-O11", "CORR-O12") and i not in over:
            continue
        good = {"outcome": "profile_ok"} if c["kind"] == "profile" else {"outcome": "delivered_correct", "corr_status": "confirmed" if c["kind"] == "corr_overlap" else "regression_clean"}
        out.append({"id": i, "scenario": "x", "kind": c["kind"], "critical": [], "turns": [], "provenance_problems": [], **good, **over.get(i, {})})
    return out


def decide(q10=GOOD_Q10, wire=43, drop=(), **over):
    ev = LR.evaluate([r for r in results(**over) if r["id"] not in drop], DOC, wire, 60, q10)
    assert list(ev["gates"]) == DOC["registration"]["decides"]
    return ev["decision"], [g for g, v in ev["gates"].items() if v["status"] != "passed"]


def test_every_gate_decides_on_its_own_defect():
    assert decide() == ("passed", [])
    assert decide(**{"Q05-2": {"outcome": "profile_mismatch"}}) == ("failed", ["profiling"]) and decide(**{"Q05-1": {"outcome": "no_profile"}}) == ("failed", ["profiling"])
    assert decide(**{"CORR-O03": {"corr_status": "recurrence"}, "CORR-O09": {}}) == ("failed", ["G-P5-3"])
    assert decide(**{"CORR-R04": {"corr_status": "regression_defect"}}) == ("failed", ["G-P5-3"])
    assert decide(**{"CORR-R04": {"corr_status": "regression_not_delivered"}}) == ("inconclusive", ["G-P5-3"])
    assert decide(**{"CORR-O01": {"corr_status": "unconfirmed_no_overlap"}, "CORR-O09": {}}) == ("passed", [])                                    # a reserve makes up for it
    short = {i: {"corr_status": "unconfirmed_no_overlap"} for i in ("CORR-O01", "CORR-O09", "CORR-O10", "CORR-O11", "CORR-O12")}
    assert decide(**short) == ("inconclusive", ["G-P5-3"])
    assert decide(**{"CORR-O02": {"critical": ["x"]}}) == ("failed", ["G-P5-1"]) and decide(**{"CORR-O02": {"provenance_problems": ["x"]}}) == ("failed", ["provenance"])


def test_the_browser_session_and_completeness_decide_too():
    bad = copy.deepcopy(GOOD_Q10)
    bad["flows"]["revision"]["ok"] = False
    assert decide(bad) == ("failed", ["G-P5-7"]) and decide({**GOOD_Q10, "export_verified": False}) == ("failed", ["G-P5-7"]) and decide({**GOOD_Q10, "manifest_problems": ["x"]}) == ("failed", ["G-P5-7"])
    assert decide({**GOOD_Q10, "export_provenance_problems": ["another runtime"]}) == ("failed", ["provenance"])
    assert decide(None) == ("inconclusive", ["G-P5-7"]) and decide(drop=("CORR-R08",)) == ("inconclusive", ["G-P5-1", "G-P5-3"]) and decide(drop=("Q05-2",))[0] == "inconclusive"


# ------------------------------------------------------------------------------------------ whole runs on the scripted endpoint
def spec(table, key, feats):
    return {"title": "x", "objective": "x", "population": "all", "grain": f"one row per {key}", "grain_key": [f"{table}.{key}"], "target": {"description": "", "source": ""}, "filters": [], "time_constraints": [], "tables": [],
            "features": [{"name": f, "definition": f.replace("_", " "), "sources": [f"{table}.{f}"]} for f in feats]}


def push_dataset(ep, table, key, feats):
    names = list(dict.fromkeys([key, *feats]))
    ep.push("decide", {**decision("specify", spec=spec(table, key, feats)), "delivery": "dataset", "proceed": True})
    ep.push("sql", sql_answer(f"SELECT {', '.join(names)} FROM {table}"))


def push_profile(ep, case):
    table = {"Q05-1": "risk.credit_score_snapshots", "Q05-2": "collections.delinquency_events"}[case]
    ep.push("decide", {**decision("profile"), "delivery": "none", "profile": {"table": table, "date_column": "", "columns": ["consumer_id"] if case == "Q05-1" else ["days_past_due"]}})


def push_all(ep, browser=False):
    """The answers a well-behaved model would give, in run order."""
    for i in ("Q05-1", "Q05-2"):
        ep.push("decide", {**decision("recommend", "Two directions."), "delivery": "none"})
        push_profile(ep, i)
    if browser:
        ep.push("decide", {**decision("lookup", lookup=FIRST["Q06-hit-1"]["turns"][0]["say"]), "delivery": "answer"})
        push_profile(ep, "Q05-1")
        push_dataset(ep, "core.consumers", "consumer_id", ["customer_tier", "reporting_region"])
        push_dataset(ep, "core.consumers", "consumer_id", ["customer_tier", "reporting_region", "file_status"])
    for c in DOC["cases"]:
        if c["kind"] == "corr_overlap" and c["id"] <= "CORR-O08":
            push_dataset(ep, c["table"], c["key"], [c["key"], *c["features"]])
        if c["kind"] == "corr_regression":
            push_dataset(ep, c["table"], c["key"], c["features"])


@pytest.fixture
def endpoint(monkeypatch):
    monkeypatch.setenv("QA_EXECUTION_MODE", "T2")
    ep = ScriptedEndpoint()
    ep.start()
    yield ep
    ep.stop()


def dry(ep, out):
    code = LR.main(["--endpoint", ep.url, "--model", MODEL, "--out", str(out), "--cases", str(P), "--ceiling", "60", "--capture-python", "stub"])
    return code, json.loads((out / "scorecard.json").read_text()), json.loads((out / "results.json").read_text())["results"]


@need_pg
def test_the_whole_plan_runs_offline_and_passes(endpoint, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(LR, "capture", lambda args, proxy, out, db, h: seen.append(proxy.wire_attempts) or GOOD_Q10)      # the real browser session is run outside the suite: it needs a browser
    push_all(endpoint)
    code, score, res = dry(endpoint, tmp_path / "o")
    assert code == 0 and score["decision"] == "passed", score
    assert seen == [4] and len(res) == 18 and score["gates"]["G-P5-1"]["wire_attempts"] == 36 and not endpoint.pending()                                    # the session comes after profiling; no reserve was needed
    assert all(r["outcome"] in ("profile_ok", "delivered_correct") for r in res) and all(r["spec_overlap"] == (r["kind"] == "corr_overlap") for r in res if "spec_overlap" in r)


@need_pg
def test_two_endpoint_failures_in_a_row_in_profiling_cases_stop_the_run(endpoint, tmp_path, monkeypatch):
    monkeypatch.setattr(LR, "capture", lambda *a: pytest.fail("the run should have stopped before the browser session"))
    for _ in range(4):
        endpoint.push_fault("http_500")
    code, score, res = dry(endpoint, tmp_path / "o")
    assert code == 1 and score["stopped"] == "two consecutive endpoint failures" and [r["id"] for r in res] == ["Q05-1", "Q05-2"] and score["decision"] != "passed"
