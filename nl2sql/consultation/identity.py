"""What produced an export: the software version, the runtime commit, the institutional pack digest, the model and the execution mode.

execution_mode is exactly one of T0, T1, T2, T3 (docs/r2/R2_QUALIFICATION_PROTOCOL.md): T1 is the in-process scripted demo model (or a test double); a chat client with an endpoint is T3 (live) unless the
qualification harness declares the endpoint a scripted one with QA_EXECUTION_MODE=T2. `mode_label` says the same in words. Nothing here holds an endpoint address or a credential."""
from __future__ import annotations

import functools
import hashlib
import os
import subprocess
from pathlib import Path

from .. import __version__

PACKAGE = Path(__file__).resolve().parent.parent            # nl2sql/ (the consultation never imports the v1.x consultant package except its workspace: tests/test_consultation_audit.py)

MODES = ("T0", "T1", "T2", "T3")
LABELS = {"T1": "scripted demo model", "T2": "scripted endpoint", "T3": "live"}


@functools.lru_cache(maxsize=1)
def runtime_code_sha256() -> str:
    """One hash over the runtime package: each .py file's relative path and contents in sorted order (the same definition the v1.x provenance block uses)."""
    h = hashlib.sha256()
    for f in sorted(PACKAGE.rglob("*.py")):
        if "__pycache__" in f.parts:
            continue
        h.update(f.relative_to(PACKAGE).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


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


def execution_mode(chat) -> tuple[str, str]:
    """(execution_mode, mode_label) of a chat client."""
    if getattr(chat, "url", None) is None:                                   # no endpoint: the in-process scripted demo model, or a test double
        return "T1", LABELS["T1"]
    declared = os.environ.get("QA_EXECUTION_MODE", "").strip().upper()
    if declared and declared not in ("T2", "T3"):
        raise ValueError(f"QA_EXECUTION_MODE must be T2 (a scripted endpoint) or T3 (live), not {declared!r}")
    mode = declared or "T3"
    return mode, LABELS[mode]


def build(chat, knowledge=None) -> dict:
    mode, label = execution_mode(chat)
    pack = ""
    try:
        pack = knowledge.repo.manifest.get("pack_sha256") or ""
    except AttributeError:
        pass
    return {"software_version": __version__, "runtime_commit": git_commit() or "unknown", "runtime_code_sha256": runtime_code_sha256(), "pack_digest": pack or "none",
            "model_id": model_name(chat) if mode != "T1" else "scripted", "execution_mode": mode, "mode_label": label}
