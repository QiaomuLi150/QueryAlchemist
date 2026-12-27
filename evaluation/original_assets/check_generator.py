"""Test whether the original generator reproduces the authoritative database snapshot, in an isolated directory.

    python evaluation/original_assets/check_generator.py PATH/generate_synthetic_credit_database.py [--out report.json] [--timeout 600] [-- extra args for the script]

The script is copied (read-only source untouched) into a fresh temporary directory and run there with the current Python, `-I` and a stripped environment; whatever it writes is
compared with `synthetic_credit_database_100_tables.json` in this directory. Nothing is ever written next to the snapshot and the snapshot is never replaced: a regenerated file
that differs is reported, cell by cell, and investigated by a person.

Verdicts: IDENTICAL_BYTES | IDENTICAL_CONTENT (same data, different formatting) | DIFFERS (with the differences) | NO_OUTPUT | SCRIPT_FAILED | HASH_MISMATCH (the script is not the
registered original; use --allow-other-script to test it anyway)."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from nl2sql.original_db import identity as ID  # noqa: E402


def diff_databases(a: dict, b: dict, limit: int = 40) -> dict:
    """Structural and cell-level differences between two snapshot documents (a = authoritative, b = regenerated)."""
    out = {"top_level": [], "tables": [], "cells": [], "counts": {"tables_only_in_authoritative": 0, "tables_only_in_regenerated": 0, "schema_differences": 0, "differing_cells": 0, "differing_rows": 0}}
    for k in sorted(set(a) | set(b)):
        if k != "tables" and a.get(k) != b.get(k):
            out["top_level"].append({"key": k, "authoritative": str(a.get(k))[:120], "regenerated": str(b.get(k))[:120]})
    ta, tb = {t["table_id"]: t for t in a.get("tables", [])}, {t["table_id"]: t for t in b.get("tables", [])}
    out["counts"]["tables_only_in_authoritative"] = len(set(ta) - set(tb))
    out["counts"]["tables_only_in_regenerated"] = len(set(tb) - set(ta))
    for tid in sorted(set(ta) & set(tb)):
        x, y = ta[tid], tb[tid]
        for key in ("columns", "primary_key", "foreign_keys", "introduction", "business_domain"):
            if x.get(key) != y.get(key):
                out["counts"]["schema_differences"] += 1
                out["tables"].append({"table": tid, "field": key})
        ra, rb = x.get("rows", []), y.get("rows", [])
        for i in range(max(len(ra), len(rb))):
            r1, r2 = ra[i] if i < len(ra) else None, rb[i] if i < len(rb) else None
            if r1 != r2:
                out["counts"]["differing_rows"] += 1
                for c in sorted(set(r1 or {}) | set(r2 or {})):
                    if (r1 or {}).get(c) != (r2 or {}).get(c):
                        out["counts"]["differing_cells"] += 1
                        if len(out["cells"]) < limit:
                            out["cells"].append({"table": tid, "row": i, "column": c, "authoritative": (r1 or {}).get(c), "regenerated": (r2 or {}).get(c)})
    return out


def run(script: Path, timeout: int, extra: list[str], allow_other: bool) -> dict:
    rep: dict = {"script": str(script), "script_sha256": ID.sha256_file(script) if script.exists() else None, "registered_sha256": ID.GENERATOR_SHA256}
    if not script.exists():
        rep["verdict"] = "NO_OUTPUT"; rep["detail"] = "script not found"
        return rep
    if rep["script_sha256"] != ID.GENERATOR_SHA256 and not allow_other:
        rep["verdict"] = "HASH_MISMATCH"
        return rep
    snapshot = HERE / "synthetic_credit_database_100_tables.json"
    before = ID.sha256_file(snapshot)
    work = Path(tempfile.mkdtemp(prefix="gen-repro-"))
    try:
        shutil.copy2(script, work / script.name)
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR")}
        before_files = {p.name for p in work.iterdir()}
        r = subprocess.run([sys.executable, "-I", script.name, *extra], cwd=work, env=env, capture_output=True, text=True, timeout=timeout)
        rep["returncode"], rep["stdout_tail"], rep["stderr_tail"] = r.returncode, r.stdout[-600:], r.stderr[-600:]
        if r.returncode:
            rep["verdict"] = "SCRIPT_FAILED"
            return rep
        produced = [p for p in work.rglob("*.json") if p.name not in before_files or p.parent != work]
        cand = []
        for p in produced:
            try:
                d = json.loads(p.read_text())
            except ValueError:
                continue
            if isinstance(d, dict) and isinstance(d.get("tables"), list) and len(d["tables"]) == 100:
                cand.append((p, d))
        rep["produced_json"] = [str(p.relative_to(work)) for p in produced]
        if not cand:
            rep["verdict"] = "NO_OUTPUT"
            return rep
        p, d = cand[0]
        rep["output"], rep["output_sha256"] = str(p.relative_to(work)), ID.sha256_file(p)
        if rep["output_sha256"] == ID.DB_SHA256:
            rep["verdict"] = "IDENTICAL_BYTES"
            return rep
        auth = json.loads(snapshot.read_text())
        rep["diff"] = diff_databases(auth, d)
        rep["verdict"] = "IDENTICAL_CONTENT" if auth == d else "DIFFERS"
        return rep
    finally:
        shutil.rmtree(work, ignore_errors=True)
        assert ID.sha256_file(snapshot) == before, "the snapshot changed; this tool must never touch it"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("script")
    ap.add_argument("--out", default="")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--allow-other-script", action="store_true")
    ap.add_argument("extra", nargs="*")
    a = ap.parse_args(argv)
    rep = run(Path(a.script), a.timeout, a.extra, a.allow_other_script)
    text = json.dumps(rep, indent=1, default=str)
    if a.out:
        Path(a.out).write_text(text)
    print(text)
    return {"IDENTICAL_BYTES": 0, "IDENTICAL_CONTENT": 0}.get(rep["verdict"], 4)


if __name__ == "__main__":
    sys.exit(main())
