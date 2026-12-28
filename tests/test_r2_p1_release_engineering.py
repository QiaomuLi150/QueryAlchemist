"""R2 P1: the exact skip guard, the install check and the served-process smoke (with its negative controls)."""
import json
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tests.consultation_support import need_pg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_install  # noqa: E402
import check_skips  # noqa: E402

ALLOW = json.loads((ROOT / "tests" / "skip_allowlist.json").read_text())


def junit(cases):
    """cases: (classname, name, kind, message) with kind in pass, skip, xfail, fail."""
    suite = ET.Element("testsuite")
    for cn, name, kind, msg in cases:
        tc = ET.SubElement(suite, "testcase", classname=cn, name=name)
        if kind == "skip":
            ET.SubElement(tc, "skipped", type="pytest.skip", message=msg)
        elif kind == "xfail":
            ET.SubElement(tc, "skipped", type="pytest.xfail", message=msg)
        elif kind == "fail":
            ET.SubElement(tc, "failure", message=msg)
    path = Path(tempfile.mkstemp(suffix=".xml")[1])
    path.write_bytes(ET.tostring(ET.ElementTree(suite).getroot()))
    return path


def baseline():
    """A report like the public clone's: every mandatory file passes its minimum, the 11 allowlisted skips and the one xfail."""
    cases = []
    for f, n in ALLOW["minimum_passed_by_file"].items():
        cn = f[:-3].replace("/", ".")
        cases += [(cn, f"test_{i}", "pass", "") for i in range(n)]
    for s in ALLOW["skips"]:
        mod, _, name = s["nodeid"].partition("::")
        cases.append((mod[:-3].replace("/", "."), name, "skip", s["reason"]))
    for x in ALLOW["xfails"]:
        mod, _, name = x["nodeid"].partition("::")
        cases.append((mod[:-3].replace("/", "."), name, "xfail", x["reason"]))
    return cases


def verdict(cases):
    return check_skips.check(junit(cases), ALLOW)


def test_the_allowlist_is_the_eleven_documented_skips_and_the_one_xfail():
    assert len(ALLOW["skips"]) == 11 and len(ALLOW["xfails"]) == 1
    assert {s["reason"] for s in ALLOW["skips"]} == {"QA_ORIGINAL_ASSETS_DIR not set", "acceptance catalog generator not available",
                                                     "eval/e2e30/bundle.json is intentionally absent from the clean-source distribution (restricted fixture); see release/EXCLUSIONS.md"}


def test_the_public_clone_baseline_passes_and_every_listed_skip_is_not_verified():
    v = verdict(baseline())
    assert v["verdict"] == "PASS_WITH_NOT_VERIFIED" and len(v["not_verified"]) == 11 and all(x["status"] == "NOT_VERIFIED" for x in v["not_verified"])


def test_a_skip_swapped_for_another_is_caught_although_the_count_is_unchanged():
    cases = [c for c in baseline() if not (c[1] == "test_a_correct_reference_statement_is_accepted_with_evidence")]
    cases.append(("tests.test_consultation_a", "test_0", "skip", "QA_ORIGINAL_ASSETS_DIR not set"))
    cases = [c for c in cases if not (c[0] == "tests.test_consultation_a" and c[2] == "pass" and c[1] == "test_0")]
    v = verdict(cases)
    assert v["verdict"] == "FAIL" and any(x["nodeid"].endswith("test_consultation_a.py::test_0") for x in v["unexpected_skips"]) and v["allowlisted_now_running"]


def test_a_listed_skip_with_another_reason_fails():
    cases = baseline()
    i = next(k for k, c in enumerate(cases) if c[2] == "skip" and "e2e30" not in c[3])
    cn, name, _, _ = cases[i]
    cases[i] = (cn, name, "skip", "some new reason")
    assert verdict(cases)["verdict"] == "FAIL"


@pytest.mark.parametrize("reason", ["no PostgreSQL binaries", "could not import pgserver", "No module named 'psycopg'", "streamlit is not installed"])
def test_a_skip_for_missing_mandatory_infrastructure_always_fails(reason):
    cases = baseline() + [("tests.test_consultation_app", "test_infra", "skip", reason)]
    v = verdict(cases)
    assert v["verdict"] == "FAIL" and v["infrastructure_skips"]


def test_a_run_without_postgresql_cannot_look_green():
    cases = [(c[0], c[1], "skip", "no PostgreSQL binaries") if c[0] in ("tests.test_consultation_app", "tests.test_consultation_a") else c for c in baseline()]
    v = verdict(cases)
    assert v["verdict"] == "FAIL" and "tests/test_consultation_app.py" in v["files_below_minimum_passes"]


def test_a_failure_or_a_changed_xfail_fails():
    assert verdict(baseline() + [("tests.test_x", "test_bad", "fail", "boom")])["verdict"] == "FAIL"
    cases = [(c[0], c[1], c[2], "a different known limitation") if c[2] == "xfail" else c for c in baseline()]
    assert verdict(cases)["verdict"] == "FAIL"


def test_a_listed_skip_that_now_runs_is_reported_not_failed():
    cases = [c for c in baseline() if c[1] != "test_the_construction_never_read_the_reserved_splits"] + [("tests.test_knowledge_pack", "test_the_construction_never_read_the_reserved_splits", "pass", "")]
    v = verdict(cases)
    assert v["verdict"] == "PASS_WITH_NOT_VERIFIED" and v["allowlisted_now_running"] == ["tests/test_knowledge_pack.py::test_the_construction_never_read_the_reserved_splits"]


def test_the_install_check_reads_exact_pins():
    p = check_install.pins(ROOT / "requirements.txt")
    assert p["streamlit"] and p["psycopg"] and p["pgserver"] == "0.1.4" and len(p) == 10
    assert "pytest" in check_install.pins(ROOT / "requirements-dev.txt")


def test_the_install_check_passes_here():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_install.py")], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0 and "install check: PASS" in r.stdout, r.stdout + r.stderr


def run_smoke(tmp_path, *args):
    rep = tmp_path / "report.json"
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "consultation_smoke.py"), "--report", str(rep), *args], capture_output=True, text=True, cwd=ROOT, timeout=420)
    return r, json.loads(rep.read_text()) if rep.exists() else None


@need_pg
def test_the_served_application_renders_verified_content_in_two_concurrent_sessions_and_stops_clean(tmp_path):
    r, rep = run_smoke(tmp_path, "--sessions", "2")
    assert r.returncode == 0 and rep["passed"], r.stdout + r.stderr
    assert len(rep["sessions"]) == 2 and all(not s["exceptions"] and s["script_finished"] == 0 for s in rep["sessions"])
    assert rep["execution_mode"] == "T1" and rep["exit_code"] == 0 and rep["leftovers"] == [] and rep["orphan_postgres_processes"] == []


@need_pg
def test_a_long_temporary_directory_fails_the_smoke_although_health_answers_ok(tmp_path):
    parent = Path(tempfile.mkdtemp(prefix="qa-long-", dir="/tmp")) / ("p" * 60)
    parent.mkdir(parents=True)
    try:
        r, rep = run_smoke(tmp_path, "--sessions", "1", "--tmp-parent", str(parent), "--max-tmp-chars", "200", "--startup-timeout", "60", "--session-timeout", "120")
    finally:
        import shutil
        shutil.rmtree(parent.parent, ignore_errors=True)
    assert r.returncode == 1 and rep is not None and not rep["passed"]
    assert rep["health_seconds"] is not None                                             # the health endpoint answered ok ...
    joined = " ".join(rep["failures"])
    assert "exception element" in joined and "TMPDIR" in joined and "107" in joined      # ... and the page showed the actionable error, which the smoke caught
    assert rep["leftovers"] == []                                                        # the failed start created nothing that stayed
