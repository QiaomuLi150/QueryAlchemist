"""The artifact manifest of a demonstration capture and its checker.

Every entry names a file, its SHA-256, the execution_mode (exactly T0, T1, T2 or T3), the mode_label, the model identity and the scenario. A screenshot of a scripted run must carry a scripted
mode (T1 or T2) and a label that says so; the word `live` may appear in a label only with T3. The checker reads the manifest and the files and returns the problems."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

MODES = ("T0", "T1", "T2", "T3")
SCRIPTED_WORDS = ("scripted",)


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def entry(path: Path, *, mode: str, label: str, model: str, scenario: str, note: str = "") -> dict:
    return {"file": path.name, "sha256": sha256(path), "execution_mode": mode, "mode_label": label, "model_id": model, "scenario": scenario, "note": note}


def check(directory: Path, manifest: dict | None = None) -> list:
    m = manifest or json.loads((directory / "manifest.json").read_text())
    problems = []
    listed = set()
    for e in m["entries"]:
        listed.add(e["file"])
        f = directory / e["file"]
        if not f.exists():
            problems.append(f"{e['file']}: missing")
            continue
        if sha256(f) != e["sha256"]:
            problems.append(f"{e['file']}: SHA-256 does not match")
        if e.get("execution_mode") not in MODES:
            problems.append(f"{e['file']}: execution_mode {e.get('execution_mode')!r} is not one of T0, T1, T2, T3")
        label = (e.get("mode_label") or "").lower()
        if not label or not e.get("model_id"):
            problems.append(f"{e['file']}: no mode_label or model_id")
        if e.get("execution_mode") in ("T1", "T2") and not any(w in label for w in SCRIPTED_WORDS):
            problems.append(f"{e['file']}: a scripted run ({e['execution_mode']}) whose label does not say scripted")
        if "live" in label.replace("not live", "") and e.get("execution_mode") != "T3":
            problems.append(f"{e['file']}: the label says live but the mode is {e.get('execution_mode')}")
    for f in directory.iterdir():
        if f.suffix in (".png", ".txt", ".md") and f.name not in listed and f.name != "manifest.json":
            problems.append(f"{f.name}: present but not in the manifest")
    return problems
