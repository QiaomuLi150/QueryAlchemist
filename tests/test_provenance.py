"""The provenance block of specification.json: code version and hash, semantic-layer hashes, model and export time; and the per-call trace timing."""
import hashlib
import re
import tomllib
from pathlib import Path

from nl2sql import __version__
from nl2sql.consultant import provenance
from tests.test_m22 import db  # noqa: F401  (db is a fixture)
from tests.test_m22_export import consult, exported, extract

ROOT = Path(__file__).resolve().parent.parent


def test_the_package_version_matches_pyproject():
    assert __version__ == tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]


def test_the_semantic_layer_hashes_are_the_files_hashes():
    got = provenance.semantic_layer_sha256()
    assert set(got) == {"semantics.json", "concepts.json"}
    for name, digest in got.items():
        assert digest == hashlib.sha256((ROOT / "nl2sql" / "consultant" / name).read_bytes()).hexdigest()


def test_the_runtime_hash_is_stable_and_well_formed():
    assert re.fullmatch(r"[0-9a-f]{64}", provenance.runtime_code_sha256())
    provenance.runtime_code_sha256.cache_clear()
    assert provenance.runtime_code_sha256() == provenance.runtime_code_sha256()


def test_the_model_name_is_found_through_wrappers():
    class Client:
        model = "some/model"

    class Wrapper:
        def __init__(self, inner):
            self._chat = inner

    class Other:
        def __init__(self, inner):
            self.chat = inner

    assert provenance.model_name(Other(Wrapper(Client()))) == "some/model"
    assert provenance.model_name(object()) is None


def test_an_export_records_its_provenance_and_each_model_call_its_time(db, tmp_path):  # noqa: F811
    c, s = consult(db, tmp_path)
    extract(c, s)
    *_, spec, _ = exported(c)
    p = spec["provenance"]
    assert p["queryalchemist_version"] == __version__
    assert p["runtime_code_sha256"] == provenance.runtime_code_sha256()
    assert p["semantic_layer_sha256"] == provenance.semantic_layer_sha256()
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00", p["exported_at"])
    assert p["git_commit"] is None or re.fullmatch(r"[0-9a-f]{40}", p["git_commit"])
    assert c.trace and all(isinstance(t["ms"], int) and t["ok"] is True for t in c.trace)
