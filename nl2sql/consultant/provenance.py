"""What produced a delivered dataset, recorded in its specification.json so that a dataset can be traced back to the code, prompts, semantic layer and
model that made it.

The prompts are string constants in the runtime modules, so `runtime_code_sha256` (a hash over every .py file of the `nl2sql` package, in path order)
changes whenever a prompt, an operator or a check changes. The semantic layer files are hashed one by one, because they change on their own schedule.
Everything here is computed once per process, except the model name (read from the chat client in use) and the export time.
"""
from __future__ import annotations

import datetime
import functools
import hashlib
import subprocess
from pathlib import Path

from .. import __version__

PACKAGE = Path(__file__).resolve().parent.parent            # nl2sql/
CONSULTANT = Path(__file__).resolve().parent
SEMANTIC_LAYER = ("semantics.json", "concepts.json")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@functools.lru_cache(maxsize=1)
def runtime_code_sha256() -> str:
    """One hash over the runtime package: each file's relative path and contents, in sorted order."""
    h = hashlib.sha256()
    for f in sorted(PACKAGE.rglob("*.py")):
        if "__pycache__" in f.parts:
            continue
        h.update(f.relative_to(PACKAGE).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


@functools.lru_cache(maxsize=1)
def semantic_layer_sha256() -> dict[str, str]:
    return {name: _sha256(CONSULTANT / name) for name in SEMANTIC_LAYER if (CONSULTANT / name).exists()}


@functools.lru_cache(maxsize=1)
def git_commit() -> str | None:
    """The commit of a source checkout, when the package runs from one (None for an installed wheel or without git)."""
    try:
        out = subprocess.run(["git", "-C", str(PACKAGE), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    sha = out.stdout.strip()
    return sha if out.returncode == 0 and len(sha) == 40 else None


def model_name(chat) -> str | None:
    """The model the chat client sends requests to (LLMChat.model), looked up through wrappers that forward attributes."""
    seen = 0
    while chat is not None and seen < 5:
        name = getattr(chat, "model", None)
        if isinstance(name, str) and name:
            return name
        chat = getattr(chat, "chat", None) or getattr(chat, "_chat", None)
        seen += 1
    return None


def record(chat) -> dict:
    """The provenance block of an export."""
    return {"queryalchemist_version": __version__, "git_commit": git_commit(), "runtime_code_sha256": runtime_code_sha256(),
            "semantic_layer_sha256": semantic_layer_sha256(), "model": model_name(chat),
            "exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
