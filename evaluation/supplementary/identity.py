"""The exact identity of what a receipt was produced with: the frozen runtime, the institutional pack, and the evaluator itself.

The runtime is frozen at commit 8c01879 (released as v2.0.0 in commit ca4fb3b). A receipt carries `runtime_tree_sha256` (a content hash of every runtime file, independent of git) and the pack
digest, so a result can be tied to the build that produced it even outside a git checkout. `verify_runtime` fails loudly when the working tree is not the frozen runtime."""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

RUNTIME_COMMIT = "8c01879ce5311e6ede85e624da4b9d4c57e37b46"
RELEASE_COMMIT = "ca4fb3bac25c3001281a0290181ba8701949cebb"
AUDITED_TREE = "618882e80211516367692af5aaccd5b6fec9d1df"
PACK_SHA256 = "15a41e581e13bd4ea780c9236b5de4cd793cb103439e11a51949376ffae4e20d"
PACK_FILE = "nl2sql/knowledge/data/institutional_pack.json"
RUNTIME_PATHS = ("nl2sql", "app", "scripts", "requirements.txt", "requirements-dev.txt", "pyproject.toml")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tree_digest(paths=RUNTIME_PATHS, root: Path = ROOT) -> str:
    """A content hash of the files under `paths` (relative to `root`): sorted (relative path, sha256) pairs; caches and bytecode are ignored."""
    h = hashlib.sha256()
    files = []
    for p in paths:
        base = root / p
        if base.is_file():
            files.append(base)
        elif base.is_dir():
            files += [f for f in base.rglob("*") if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc"]
    for f in sorted(files, key=lambda f: f.relative_to(root).as_posix()):
        h.update(f.relative_to(root).as_posix().encode() + b"\0" + _sha(f).encode() + b"\n")
    return h.hexdigest()


def _git(*args: str, root: Path = ROOT) -> str | None:
    try:
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True, timeout=30).stdout.strip()
    except Exception:  # noqa: BLE001 - no git, or not a checkout: identity then rests on the content hashes
        return None


def runtime_identity(root: Path = ROOT) -> dict:
    pack = root / PACK_FILE
    identical = None
    if _git("cat-file", "-e", f"{RUNTIME_COMMIT}^{{commit}}", root=root) is not None:
        diff = subprocess.run(["git", "diff", "--quiet", RUNTIME_COMMIT, "--", *RUNTIME_PATHS], cwd=root, capture_output=True)
        identical = diff.returncode == 0
    return {"runtime_commit": RUNTIME_COMMIT, "release_commit": RELEASE_COMMIT, "audited_tree": AUDITED_TREE,
            "runtime_tree_sha256": tree_digest(RUNTIME_PATHS, root),
            "pack_sha256": _sha(pack) if pack.exists() else None, "pack_expected": PACK_SHA256,
            "runtime_identical_to_frozen_commit": identical,
            "checkout_head": _git("rev-parse", "HEAD", root=root), "checkout_tree": _git("rev-parse", "HEAD^{tree}", root=root)}


def verify_runtime(root: Path = ROOT) -> list[str]:
    """Problems that make a result unattributable to the frozen runtime (empty = the working tree is the frozen runtime)."""
    ident = runtime_identity(root)
    out = []
    if ident["pack_sha256"] != PACK_SHA256:
        out.append(f"institutional pack digest {ident['pack_sha256']} is not the frozen {PACK_SHA256}")
    if ident["runtime_identical_to_frozen_commit"] is False:
        out.append(f"runtime files differ from the frozen commit {RUNTIME_COMMIT[:7]}")
    return out


def evaluator_files(root: Path = ROOT) -> dict:
    """{relative path: sha256} of every evaluator file (the manifest records them; the commit that holds the manifest is recorded outside it)."""
    base = root / "evaluation" / "supplementary"
    return {f.relative_to(root).as_posix(): _sha(f) for f in sorted(base.rglob("*")) if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc"
            and f.name != "SUPPLEMENTARY_COMPARATOR_MANIFEST.json"}


def canonical_digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()[:16]
