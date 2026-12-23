"""The two analysis helpers on synthetic inputs (no model, no database)."""
import json

from scripts.defect_class import classify
from scripts import profile_report


def test_defect_class_on_synthetic_pair():
    primary, features = classify("SELECT name FROM s.t WHERE kind = 'a'", "SELECT name FROM s.t WHERE kind = 'b'")
    assert primary == "filter_value" and primary in features


def test_profile_report_on_synthetic_audit(tmp_path):
    (tmp_path / "a.jsonl").write_text(json.dumps({"event": "profile", "session": "s1", "run": "r1", "timings": {"inference": {"n": 1, "ms": 12.0}}}) + "\n")
    summary = profile_report.summarize(profile_report.load([str(tmp_path)]))
    assert summary["runs"] == 1 and summary["stages"]["inference"]["calls"] == 1
