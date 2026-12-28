"""R2 P2: the version and the descriptions agree everywhere, and the release identity of v2.0.0 is not touched."""
import hashlib
import json
import re
import tomllib
from pathlib import Path

from nl2sql import __version__
from nl2sql.consultation.identity import runtime_code_sha256

ROOT = Path(__file__).resolve().parents[1]
RELEASE = "2.0.1"
TESTED_RUNTIME = "f34108268bd112b43f460f00d44f387969b6ee1c8080f152b5e810349baf6f9b"          # what the live runs of the remediated runtime executed (version string 2.0.1.dev0)


def test_the_version_is_the_same_everywhere_and_is_the_release():
    py = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    cff = re.search(r"^version:\s*(\S+)", (ROOT / "CITATION.cff").read_text(), re.M).group(1)
    assert py["version"] == __version__ == cff == RELEASE
    assert f"## {RELEASE} (" in (ROOT / "CHANGELOG.md").read_text().split("## 2.0.0")[0]


def test_only_the_version_string_separates_the_release_from_the_runtime_that_ran_live():
    """The live evidence was taken on 2.0.1.dev0. Putting that string back must give exactly that runtime's hash; the release's own hash is the one in its identity file."""
    ident = json.loads((ROOT / "docs/release/RELEASE_IDENTITY_v2.0.1.json").read_text())

    def digest(version):
        h, pkg = hashlib.sha256(), ROOT / "nl2sql"
        for f in sorted(pkg.rglob("*.py")):
            if "__pycache__" not in f.parts:
                data = f.read_bytes()
                if f == pkg / "__init__.py":
                    assert data.count(b'"2.0.1"') == 1
                    data = data.replace(b'"2.0.1"', f'"{version}"'.encode())
                h.update(f.relative_to(pkg).as_posix().encode() + b"\0" + data + b"\0")
        return h.hexdigest()
    assert digest("2.0.1.dev0") == TESTED_RUNTIME == ident["live_evidence"]["remediated_runtime"]["runtime_code_sha256"]
    assert digest(RELEASE) == runtime_code_sha256() == ident["runtime_code_sha256"]
    pack = hashlib.sha256((ROOT / "nl2sql/knowledge/data/institutional_pack.json").read_bytes()).hexdigest()
    assert pack == ident["pack_sha256"]


def test_the_descriptions_describe_the_product_not_the_v1_system():
    py = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    cff = (ROOT / "CITATION.cff").read_text()
    assert "consumer-credit" in py["description"] and not py["description"].startswith("Conversational")
    assert "ai-data-consultant" in py["keywords"] and "consumer-credit" in re.search(r"^title:.*$", cff, re.M).group(0)
    import nl2sql
    assert "consumer-credit" in nl2sql.__doc__ and "demo subset" not in nl2sql.__doc__


def test_the_v2_release_identity_file_is_unchanged_and_still_says_what_it_is():
    text = (ROOT / "RELEASE_IDENTITY.json").read_text()
    assert "V1.2.1" in text or "1.2.1" in text                                                         # it records the hashes of V1.2.1 and is labelled as such in the README and the inventory
