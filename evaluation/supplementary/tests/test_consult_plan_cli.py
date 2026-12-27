import json

import pytest

from evaluation.supplementary import consult as K
from evaluation.supplementary import plan as PL
from evaluation.supplementary.doubles import REQUEST_DELINQ, SPEC_DELINQ, SQL_COUNT, SQL_GOOD, SQL_UNDECLARED, decision, sql_answer
from evaluation.supplementary.protocols import CATEGORIES, CaseInput, FixedTurns
from evaluation.supplementary.systems import run_attempt

from .conftest import need_pg

# ------------------------------------------------------------------------------------------------ prompts (no database)


def test_the_conversational_prompts_keep_the_runtimes_consulting_guidance_and_drop_the_typed_actions():
    for text in (K.CONVERSE_C0, K.CONVERSE_C1):
        assert "FULLY SPECIFIED" in text and "PARTIALLY SPECIFIED" in text and "EXPLORATORY" in text and "never invent a table" in text
        assert "Choose exactly one action" not in text and "- specify:" not in text and text.startswith("You are a data consultant in a plain conversation")
    assert "sql" in K.CONVERSE_C1 and "profile" in K.CONVERSE_C1 and "profile" not in K.SCHEMA_C0["properties"]
    assert set(K.SCHEMA_C1["required"]) == set(K.SCHEMA_C1["properties"])           # strict JSON schema: every property required


def test_c3_and_c4_are_the_e11_systems_not_separate_modes():
    with pytest.raises(ValueError, match="A3"):
        K.consult_mode("C3")
    assert PL.MATRIX["C3"]["partial"] == "alias" and PL.MATRIX["C4"]["exploratory"] == "alias"


# ------------------------------------------------------------------------------------------------ plan and applicability
def test_the_matrix_covers_every_category_for_every_configuration():
    for k, v in PL.MATRIX.items():
        assert set(v) == set(CATEGORIES), k
        assert set(v.values()) <= {"live", "derived", "offline", "probe", "alias", "n/a"}


def _population():
    n = {"extraction": 40, "partial": 20, "exploratory": 10, "relationship": 20, "recurring": 10}
    return [CaseInput(f"{c[:3]}{i}", c, []) for c, k in n.items() for i in range(k)]


def test_the_plan_runs_a1_a3_and_c_arms_live_and_derives_a0_and_a2():
    items = PL.plan_runs(_population())
    live = lambda arm: sum(1 for i in items if i.arm == arm and i.status == "live")      # noqa: E731
    assert live("A1") == 70 and live("A3") == 100 and live("C0") == live("C1") == live("C2") == 30
    assert sum(1 for i in items if i.arm == "A0" and i.status == "derived") == 70 and live("A0") == 0 and live("A2") == 0


def test_a4_is_scheduled_only_where_a_template_could_apply():
    pop = _population()
    base = {i.case_id for i in PL.plan_runs(pop) if i.arm == "A4" and i.status == "live"}
    assert base == {c.case_id for c in pop if c.category == "recurring"}
    extra = PL.plan_runs(pop, reuse_applicable={"ext3": True, "par1": True})
    assert {i.case_id for i in extra if i.arm == "A4" and i.status == "live"} == base | {"ext3", "par1"}


def test_derived_checks_and_repeats_add_live_attempts():
    pop = _population()
    assert sum(1 for i in PL.plan_runs(pop, include_derived_checks=True) if i.arm == "A0" and i.status == "live") == 70
    assert sum(1 for i in PL.plan_runs(pop, repeats=2) if i.arm == "A1" and i.status == "live") == 140


def test_the_request_bound_follows_the_published_limits():
    pop = _population()
    b = PL.requests_upper_bound(PL.plan_runs(pop), pop)
    assert b["by_arm"]["A1"] == 70 * 2 and b["by_arm"]["A3"] == 40 * 4 + 20 * 16 + 10 * 12 + 20 * 4 + 10 * 4 and b["suggested_cap"] > b["total"]


# ------------------------------------------------------------------------------------------------ consultation comparators (database)
@need_pg
def test_c0_replies_without_running_anything(fresh):
    env, s = fresh()
    s.push("converse", {"message": "Two directions are feasible."})
    r = run_attempt(env, K.consult_mode("C0"), CaseInput("k", "exploratory", ["What could I model?"]), FixedTurns())
    assert r.outcome == "completed_no_dataset" and r.totals()["requests"] == 1 and not r.publications and not r.statements


@need_pg
def test_c1_runs_an_approved_statement_and_refuses_a_defective_one_without_a_repair_loop(fresh):
    env, s = fresh()
    s.push("converse", {"message": "counting", "sql": SQL_COUNT, "profile": {"table": "", "date_column": "", "columns": []}})
    s.push("converse", {"message": "joining", "sql": SQL_UNDECLARED, "profile": {"table": "", "date_column": "", "columns": []}})
    r = run_attempt(env, K.consult_mode("C1"), CaseInput("k1", "partial", ["How many accounts?", "Join delinquencies."]), FixedTurns())
    assert len(r.publications) == 1 and r.publications[0]["row_count"] == 1
    assert r.turns[1].get("approval") is None and any(f["code"] == "undeclared_join" for f in r.turns[1]["findings"]) and r.totals()["requests"] == 2


@need_pg
def test_c1_profiles_through_the_governed_path_and_records_the_evidence(fresh):
    env, s = fresh()
    s.push("converse", {"message": "profiling", "sql": "", "profile": {"table": "credit.credit_tradelines", "date_column": "", "columns": ["credit_limit"]}})
    r = run_attempt(env, K.consult_mode("C1"), CaseInput("k2", "partial", ["Is there enough data on credit limits?"]), FixedTurns())
    assert r.notes["profiles"] and r.notes["profiles"][0]["rows"] == 100


@need_pg
def test_c2_uses_the_typed_controller_over_a_history_only_workspace(fresh):
    env, s = fresh()
    s.push("decide", decision("specify", "spec", spec=SPEC_DELINQ, proceed=True)); s.push("sql", sql_answer(SQL_GOOD))
    r = run_attempt(env, K.consult_mode("C2"), CaseInput("k3", "partial", [REQUEST_DELINQ]), FixedTurns())
    assert r.outcome == "published" and r.totals()["requests"] == 2


@need_pg
def test_history_only_state_leaves_stale_artifacts_current_and_the_outer_boundary_stops_a_stale_approval(fresh):
    out = K.stale_scenarios(fresh)
    v, h = out["versioned (A3)"], out["history-only behind outer boundary (C2)"]
    assert v["stale_statement_executed"] is False and h["stale_statement_executed"] is False          # nothing stale runs in either arm
    assert v["stopped_by"] == "inner version guard" and h["stopped_by"].startswith("outer boundary")
    assert v["stale_artifacts_presented_as_current"] == 0 and h["stale_artifacts_presented_as_current"] == 3
    assert v["versions"]["workspace"] == v["versions"]["truth"] and h["versions"]["workspace"] == 0 and h["versions"]["truth"] > 0


# ------------------------------------------------------------------------------------------------ command line and manifest
def test_the_live_run_command_refuses_without_authorisation(capsys, tmp_path):
    from evaluation.supplementary.__main__ import main
    cases = tmp_path / "c.json"
    cases.write_text(json.dumps([{"case_id": "x", "category": "extraction"}]))
    rc = main(["run", "--chat", "a:b", "--simulator", "a:b", "--dsn", "d", "--cases", str(cases), "--systems", "A1", "--ledger", str(tmp_path / "l.jsonl")])
    assert rc == 2 and "authorized-by" in capsys.readouterr().err


def test_validate_matrix_and_plan_commands(capsys, tmp_path):
    from evaluation.supplementary.__main__ import main
    assert main(["validate"]) == 0
    capsys.readouterr()
    assert main(["matrix"]) == 0 and "A4 | probe" in capsys.readouterr().out
    cases = tmp_path / "c.json"
    cases.write_text(json.dumps([{"case_id": f"e{i}", "category": "extraction"} for i in range(3)]))
    assert main(["plan", "--cases", str(cases)]) == 0 and '"A1:live": 3' in capsys.readouterr().out


def test_the_manifest_records_identity_hashes_and_every_limitation():
    from evaluation.supplementary.manifest import ISOLATION_LIMITATIONS, build_manifest
    m = build_manifest()
    assert m["base"]["runtime"]["pack_sha256"] == m["base"]["runtime"]["pack_expected"] and len(m["evaluator_files"]) >= 15
    assert all(len(h) == 64 for h in m["evaluator_files"].values()) and len(ISOLATION_LIMITATIONS) >= 10
    assert {"A0", "A4", "R4", "G3", "C4"} <= {k for k in m["applicability_matrix"]}


def test_the_evaluator_source_names_no_absolute_path_and_reaches_no_file_outside_the_repository():
    """The harness takes cases through interfaces. Nothing in its source hard-codes a host path, so it cannot open material it was not handed."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    path_literal = re.compile(r"""["'](/mnt/|/home/|/tmp/|/root/|/var/)""")
    offenders = [f.name for f in root.glob("*.py") if path_literal.search(f.read_text())]
    assert offenders == []


def test_verify_detects_a_changed_extra_or_missing_evaluator_file_and_accepts_the_frozen_set(tmp_path, capsys):
    from evaluation.supplementary.__main__ import main
    from evaluation.supplementary.manifest import build_manifest
    m = build_manifest()
    good = tmp_path / "m.json"
    good.write_text(json.dumps(m))
    assert main(["verify", "--manifest", str(good)]) == 0
    capsys.readouterr()
    bad = json.loads(good.read_text())
    first = sorted(bad["evaluator_files"])[0]
    bad["evaluator_files"][first] = "0" * 64
    bad["evaluator_files"]["evaluation/supplementary/gone.py"] = "1" * 64
    bad["evaluator_files"].pop(sorted(bad["evaluator_files"])[1])
    (tmp_path / "b.json").write_text(json.dumps(bad))
    assert main(["verify", "--manifest", str(tmp_path / "b.json")]) == 1
    out = json.loads(capsys.readouterr().out)
    assert first in out["changed"] and "evaluation/supplementary/gone.py" in out["missing"] and len(out["extra"]) == 1
