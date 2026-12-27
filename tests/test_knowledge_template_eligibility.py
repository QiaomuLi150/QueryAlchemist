"""Every shipped executable template is eligible for exact reuse under the authorised fixture, and its statement equals the independent reference on the original database (W0-02 regression:
15 of 66 templates were refused because SQL output aliases had been recorded as physical columns). No authorisation is weakened: eligibility runs through the real consultation path with a
scripted model that fails the test if it is asked for SQL."""
import importlib.util
from pathlib import Path

import pytest

from tests.consultation_support import need_pg

AFFECTED = {"categorical_distribution", "cohort_size_filter", "monthly_volume", "segment_metric", "top_segment"}


@pytest.fixture(scope="module")
def result():
    p = Path(__file__).resolve().parents[1] / "evaluation" / "tools" / "check_template_eligibility.py"
    spec = importlib.util.spec_from_file_location("check_template_eligibility", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.check()


@need_pg
def test_all_66_original_templates_are_eligible_and_correct(result):
    assert result["templates"] == 66
    assert result["ineligible"] == [], result["ineligible"]
    assert result["eligible"] == 66 and result["delivered_after_approval"] == 66
    assert result["result_matches_reference"] == 66
    recs = result["records"]
    assert all(r["level"] == "L1" and r["model_sql_calls"] == 0 and r["result_digest_equals_admission"] for r in recs)


@need_pg
def test_the_five_previously_blocked_families_are_restored(result):
    fam = {r["family"] for r in result["records"] if r["family"] in AFFECTED}
    assert fam == AFFECTED
    assert all(r["eligible"] and r["result_matches_reference"] for r in result["records"] if r["family"] in AFFECTED)
    assert sum(1 for r in result["records"] if r["family"] in AFFECTED) == 15
