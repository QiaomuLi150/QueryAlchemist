"""AST comparison of the runtime paths between two git revisions: which files changed, and which top-level definitions changed inside them.

    python -m evaluation.qualification.ast_diff BASE HEAD [--paths nl2sql app scripts] [--expect-file FILE ...] [--out report.json]

A file is `identical` when its AST (docstrings and comments included in the comparison of the module text only through the AST, so comment and whitespace changes do not count) is unchanged. A changed file is
reported with the names of the top-level functions, classes and assignments whose AST differs, were added or were removed. `--expect-file` names the files a phase may change; any other changed or added file is a
violation (exit code 1). It proves what changed; it does not judge whether the change is right."""
from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
from pathlib import Path


def git(*args, cwd=None) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True, cwd=cwd).stdout


def files_at(rev: str, paths) -> dict:
    out = {}
    for p in git("ls-tree", "-r", "--name-only", rev, "--", *paths).splitlines():
        if p.endswith(".py"):
            out[p] = None
    return out


def source(rev: str, path: str) -> str:
    return git("show", f"{rev}:{path}")


def top_level(tree: ast.Module) -> dict:
    out = {}
    for i, n in enumerate(tree.body):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            key = n.name
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            key = "import:" + ast.dump(n)
        elif isinstance(n, ast.Assign):
            key = "assign:" + ",".join(ast.unparse(t) for t in n.targets)
        elif isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
            key = "docstring"
        else:
            key = f"stmt{i}:{type(n).__name__}"
        out.setdefault(key, ast.dump(n))
    return out


def compare(base: str, head: str, paths) -> dict:
    a, b = files_at(base, paths), files_at(head, paths)
    rep = {"base": base, "head": head, "paths": list(paths), "identical": [], "changed": {}, "added": sorted(set(b) - set(a)), "removed": sorted(set(a) - set(b))}
    for f in sorted(set(a) & set(b)):
        ta, tb = ast.parse(source(base, f)), ast.parse(source(head, f))
        if ast.dump(ta) == ast.dump(tb):
            rep["identical"].append(f)
            continue
        da, db = top_level(ta), top_level(tb)
        rep["changed"][f] = {"changed_definitions": sorted(k for k in set(da) & set(db) if da[k] != db[k]), "added_definitions": sorted(set(db) - set(da)), "removed_definitions": sorted(set(da) - set(db))}
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("base")
    ap.add_argument("head")
    ap.add_argument("--paths", nargs="+", default=["nl2sql", "app", "scripts"])
    ap.add_argument("--expect-file", nargs="*", default=[])
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    rep = compare(a.base, a.head, a.paths)
    touched = set(rep["changed"]) | set(rep["added"]) | set(rep["removed"])
    rep["violations"] = sorted(touched - set(a.expect_file)) if a.expect_file else []
    rep["summary"] = {"identical_files": len(rep["identical"]), "changed_files": len(rep["changed"]), "added_files": len(rep["added"]), "removed_files": len(rep["removed"])}
    if a.out:
        Path(a.out).write_text(json.dumps(rep, indent=1) + "\n")
    print(json.dumps(rep["summary"]), "violations:", rep["violations"])
    return 1 if rep["violations"] else 0


if __name__ == "__main__":
    sys.exit(main())
