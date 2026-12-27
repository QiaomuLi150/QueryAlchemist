import re
from dataclasses import replace
from pathlib import Path

import pytest

from evaluation.supplementary import configs as C
from evaluation.supplementary import identity as ID

ROOT = Path(__file__).resolve().parents[3]


def test_a4_is_the_published_runtime_by_introspection():
    d = C.validate_published_defaults()
    assert d["deadline_s"] == 240.0 and d["max_calls"] == 4 and d["max_retrievals"] == 6
    assert d["references"] is False and d["executable_reuse"] is True and d["clause_decomposition"] is False
    assert d["ranker"] == "bm25" and d["reference_policy"] == "release_correction_v1"


@pytest.mark.parametrize("field,value", [("deadline_s", 120.0), ("max_calls", 6), ("max_retrievals", 9), ("references", True), ("executable_reuse", False), ("clause_decomposition", True), ("ranker", "bm25f")])
def test_a_drifting_a4_is_refused(field, value):
    with pytest.raises(C.ConfigError, match=field):
        C.validate_published_defaults(replace(C.A4, **{field: value}))


def test_arms_differ_only_by_the_declared_increments():
    assert C.validate_comparability() == []
    bad = dict(C.SYSTEMS)
    bad["A3"] = replace(C.A3, max_calls=6)
    assert any("max_calls" in p for p in C.validate_comparability(bad))
    bad = dict(C.SYSTEMS)
    bad["A2"] = replace(C.A2, typed=True)
    assert any("A1->A2" in p for p in C.validate_comparability(bad))


def test_experience_mechanisms_are_off_in_a0_to_a3_and_only_reuse_is_on_in_a4():
    for n in ("A0", "A1", "A2", "A3"):
        assert not C.SYSTEMS[n].references and not C.SYSTEMS[n].executable_reuse
    assert C.A4.executable_reuse and not C.A4.references


def test_digests_are_stable_and_distinguish_configurations():
    ds = {c.digest() for c in C.SYSTEMS.values()}
    assert len(ds) == 5 and C.A1.digest() == replace(C.A1).digest()


def test_every_finding_code_of_the_runtime_checker_belongs_to_a_family():
    """If the runtime ever gains a finding code, a validation variant would silently ignore it: this test fails first."""
    src = "".join((ROOT / "nl2sql/consultation" / f).read_text() for f in ("sqlcheck.py", "contract.py"))
    codes = set(re.findall(r'Finding\("([a-z_]+)"', src))
    mapped = {c for cs in C.FAMILIES.values() for c in cs}
    assert codes <= mapped, codes - mapped


def test_validation_variants_are_nested_as_declared():
    assert set(C.VALIDATION["V1"]) <= set(C.VALIDATION["V4"]) and "relationship" not in C.VALIDATION["V2"] and "relationship" in C.VALIDATION["V4"]


def test_the_working_tree_is_the_frozen_runtime():
    assert ID.verify_runtime() == []
    ident = ID.runtime_identity()
    assert ident["pack_sha256"] == ID.PACK_SHA256


def test_a_changed_pack_is_detected(tmp_path):
    pack = tmp_path / "nl2sql/knowledge/data"
    pack.mkdir(parents=True)
    (pack / "institutional_pack.json").write_text("{}")
    assert ID.runtime_identity(tmp_path)["pack_sha256"] != ID.PACK_SHA256


def test_tree_digest_changes_with_content(tmp_path):
    (tmp_path / "a.py").write_text("x = 1")
    d1 = ID.tree_digest(("a.py",), tmp_path)
    (tmp_path / "a.py").write_text("x = 2")
    assert d1 != ID.tree_digest(("a.py",), tmp_path)


def test_the_runtime_never_imports_the_evaluator():
    offenders = [p for d in ("nl2sql", "app", "scripts") for p in (ROOT / d).rglob("*.py") if "evaluation.supplementary" in p.read_text()]
    assert offenders == []
