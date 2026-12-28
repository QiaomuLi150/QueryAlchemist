"""Installation check: `pip check`, exact pins, and that the runtime needs nothing but requirements.txt.

    python scripts/check_install.py [--runtime-only]

  * `pip check` reports no broken requirements;
  * every `name==version` pin of requirements.txt (and, unless --runtime-only, of requirements-dev.txt) is the installed version;
  * the application's runtime modules import, and importing them does not import pytest or ruff (so a virtual environment made from requirements.txt alone is enough to run the application).
Run it in a virtual environment made from requirements.txt alone to prove the last point: `python scripts/check_install.py --runtime-only` there. Exit code 0 only when all hold."""
from __future__ import annotations

import argparse
import importlib
import importlib.metadata as md
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_MODULES = ["streamlit", "pandas", "psycopg", "pgserver", "openai", "pydantic", "sqlglot", "numpy", "requests", "nl2sql.consultation.controller", "nl2sql.consultation.demo_model",
                   "nl2sql.consultation.identity", "nl2sql.knowledge.service", "nl2sql.original_db.loader", "nl2sql.qa.engine"]


def pins(path: Path) -> dict:
    out = {}
    for line in path.read_text().splitlines():
        line = line.split("#")[0].strip()
        m = re.fullmatch(r"([A-Za-z0-9_.\-]+)(?:\[[^\]]*\])?==([^\s;]+)", line)
        if m:
            out[m.group(1).lower().replace("_", "-")] = m.group(2)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--runtime-only", action="store_true")
    a = ap.parse_args(argv)
    problems = []
    r = subprocess.run([sys.executable, "-m", "pip", "check"], capture_output=True, text=True)
    print("pip check:", (r.stdout or r.stderr).strip().splitlines()[0] if (r.stdout or r.stderr).strip() else f"exit {r.returncode}")
    if r.returncode:
        problems.append("pip check reported broken requirements: " + r.stdout.strip()[:300])
    want = pins(ROOT / "requirements.txt")
    if not a.runtime_only:
        want.update(pins(ROOT / "requirements-dev.txt"))
    for name, version in sorted(want.items()):
        try:
            have = md.version(name)
        except md.PackageNotFoundError:
            problems.append(f"{name} is not installed (pinned {version})")
            continue
        if have != version:
            problems.append(f"{name} is {have}, pinned {version}")
    print(f"pins checked: {len(want)}")
    sys.path.insert(0, str(ROOT))
    for mod in RUNTIME_MODULES:
        try:
            importlib.import_module(mod)
        except Exception as e:                                          # noqa: BLE001
            problems.append(f"import {mod} failed: {type(e).__name__}: {str(e)[:150]}")
    for dev in ("pytest", "ruff"):
        if dev in sys.modules:
            problems.append(f"importing the runtime imported {dev}: the runtime would need requirements-dev.txt")
    print(f"runtime modules imported: {len(RUNTIME_MODULES)}")
    for p in problems:
        print("  -", p)
    print("install check:", "PASS" if not problems else "FAIL")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
