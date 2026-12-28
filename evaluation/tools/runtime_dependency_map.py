"""Static import map of the repository: which module the v2.0.0 application loads, which symbols of earlier-milestone packages it actually uses, and who else imports each package.

    python -I evaluation/tools/runtime_dependency_map.py            # write docs/repository/runtime_dependency_map.json and refresh the generated tables
    python -I evaluation/tools/runtime_dependency_map.py --check    # compare both with the checked-in copies (no writes); exit 1 on drift

Standard library only. The analysis parses the tracked Python files with `ast`; it imports and executes nothing, so it needs none of the runtime dependencies.
What it can and cannot establish:
  * "loaded": a module is reached from the application entry point through `import` statements, at module level ("T") or inside a function ("L"). A lazy edge is
    reported as lazy because whether it runs depends on a configuration or a call, which a static pass cannot decide.
  * "used symbols": the names a default-path module takes from an earlier-milestone package (`from x import a`, or `alias.attr` for `import x as alias`). Attribute access
    through a variable that is not a module alias is not followed; a dynamic `importlib.import_module` with a computed name is reported as `<computed>`.
  * It does not run the application, so it cannot say which functions execute in a given turn. The statements about the default path in the documents that cite it are
    this map plus a reading of the call sites.
The classification of each `nl2sql` module (CLASS below) is a judgement written in this file; the reachability and the symbol use are computed."""
from __future__ import annotations

import ast
import collections
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_JSON = ROOT / "docs/repository/runtime_dependency_map.json"
DOC = ROOT / "docs/repository/RUNTIME_DEPENDENCY_MAP.md"
BEGIN, END = "<!-- BEGIN GENERATED: module table -->", "<!-- END GENERATED: module table -->"
ENTRIES = {"consultation_app": "app.consultation_app", "consultant_app": "app.consultant_app", "qa_app": "app.qa_app"}

# Classification of every nl2sql module. Keys are path prefixes (longest match wins).
#   core        written for the v2.0.0 architecture and executed on its default path
#   shared      earlier-milestone code that the default path executes (a mechanism, not an alternative)
#   loaded      earlier-milestone code imported when the application starts but not called by the consultation
#   offline     offline knowledge construction (no model, not loaded by the application)
#   data        database identity, loading and catalogue metadata
#   historical  the v1.x consultant and the experimental arms; not loaded by the v2.0.0 application
#   test-infra  disposable PostgreSQL for tests, builds and the loader
CLASS = {
    "nl2sql/consultation/": ("core", "the consultation controller, model gateway, specification, static checks, output contract, verification, export"),
    "nl2sql/retrieval/": ("core", "schema RAG, catalogue documentation, PK/FK graph, BM25F, context rendering"),
    "nl2sql/retrieval/arms.py": ("historical", "engine arm R1 of the recovery stage (QA_ARM_REGISTRY=recovery); the consultation does not use engine arms"),
    "nl2sql/retrieval/registry.py": ("historical", "arm registry of the recovery stage"),
    "nl2sql/knowledge/": ("core", "institutional pack: repository, reference retrieval, executable reuse"),
    "nl2sql/knowledge/construct/": ("offline", "offline knowledge construction: AST analysis, patterns, oracle, verification, recipes"),
    "nl2sql/experience/xparam.py": ("core", "typed parameter derivation and binding for executable reuse"),
    "nl2sql/experience/__init__.py": ("core", "package marker"),
    "nl2sql/experience/service.py": ("historical", "the M8-B experience service; the controller takes one helper (_tables) from it"),
    "nl2sql/experience/xrepo.py": ("historical", "the writable M8-B experience repository (admission by user confirmation); read-only construction only offline"),
    "nl2sql/original_db/": ("data", "snapshot identity, loader into a disposable PostgreSQL, catalogue metadata"),
    "nl2sql/pgtemp.py": ("test-infra", "disposable PostgreSQL (pgserver) used by the application page, builds and tests"),
    "nl2sql/qa/": ("shared", "approval-bound execution: engine (catalogue, validate, execute), session (approval binding), authorization, config, charts, SQL guard"),
    "nl2sql/qa/db.py": ("historical", "demo database of the single-question application (qa_app)"),
    "nl2sql/consultant/workspace.py": ("shared", "the versioned workspace: artifacts, dependencies, invalidation"),
    "nl2sql/consultant/budget.py": ("shared", "token counting and the context budget check"),
    "nl2sql/consultant/": ("historical", "the v1.x seven-table consultant (typed plans, reviewed operators, export)"),
    "nl2sql/m20/context.py": ("shared", "the schema index: table and column BM25, anchors, bridge search, adaptive context (the engine under retrieval/)"),
    "nl2sql/m20/verify.py": ("loaded", "SQL verifier and repair of the engine arms; imported by qa.authorization, used by its arm helpers"),
    "nl2sql/m20/__init__.py": ("shared", "package marker (imports m20.context)"),
    "nl2sql/m20/": ("historical", "adaptive computation arms and their registry"),
    "nl2sql/diag/arms.py": ("shared", "contains check_sql, the single-SELECT, authorized-relations statement gate, and the arm helpers"),
    "nl2sql/diag/__init__.py": ("shared", "package marker"),
    "nl2sql/diag/": ("loaded", "SQL-writing arms D0 to D7 and arm registries; imported by qa.engine, not called by the consultation"),
    "nl2sql/m21/profiling.py": ("shared", "the stage timer used by qa.session"),
    "nl2sql/m21/__init__.py": ("shared", "package marker"),
    "nl2sql/m21/": ("historical", "intent-aware verification, repair arms and the M21 arm registry"),
    "nl2sql/canon.py": ("loaded", "canonical intent IR; imported at module level by diag.arms (a flag, off by default, enables its use)"),
    "nl2sql/m15ir.py": ("loaded", "typed IR helpers imported by canon"),
    "nl2sql/__init__.py": ("shared", "package marker"),
}


def cls(path: str):
    best = None
    for k, v in CLASS.items():
        if path == k or (k.endswith("/") and path.startswith(k)):
            if best is None or len(k) > len(best[0]):
                best = (k, v)
    return best[1] if best else ("unclassified", "")


def tracked_py() -> list[str]:
    return subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "--cached", "--others", "--exclude-standard", "*.py"], text=True).split()


def modname(p: str) -> str:
    m = p[:-3].replace("/", ".")
    return m[: -len(".__init__")] if m.endswith(".__init__") else m


def build():
    files = tracked_py()
    mods = {modname(f): f for f in files}
    pkg = {modname(f): f.endswith("__init__.py") for f in files}
    graph, symbols, dyn = {}, collections.defaultdict(lambda: collections.defaultdict(set)), collections.defaultdict(set)

    def known(n):
        while n:
            if n in mods:
                return n
            n = n.rpartition(".")[0]
        return None

    for f in files:
        cur = modname(f)
        tree = ast.parse((ROOT / f).read_text(encoding="utf-8"))
        top, lazy = set(), set()
        alias: dict[str, str] = {}

        def absolute(node):
            if node.level == 0:
                return node.module or ""
            parts = cur.split(".")
            base = parts if pkg.get(cur) else parts[:-1]
            if node.level > 1:
                base = base[: len(base) - (node.level - 1)]
            return ".".join(base + ([node.module] if node.module else []))

        def walk(node, in_fn):
            for ch in ast.iter_child_nodes(node):
                tgt = lazy if in_fn else top
                if isinstance(ch, ast.Import):
                    for a in ch.names:
                        tgt.add(a.name)
                        if a.asname:
                            alias[a.asname] = a.name
                elif isinstance(ch, ast.ImportFrom):
                    base = absolute(ch)
                    tgt.add(base)
                    for a in ch.names:
                        full = base + "." + a.name
                        tgt.add(full)
                        if known(full) == full:                       # a submodule imported as a name
                            alias[a.asname or a.name] = full
                        elif known(base) == base:                      # a symbol taken from a module
                            symbols[cur][base].add(a.name)
                elif isinstance(ch, ast.Call):
                    fn = ch.func
                    nm = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
                    if nm in ("import_module", "__import__"):
                        a0 = ch.args[0] if ch.args else None
                        dyn[cur].add(a0.value if isinstance(a0, ast.Constant) and isinstance(a0.value, str) else "<computed>")
                walk(ch, in_fn or isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)))

        walk(tree, False)
        for n in ast.walk(tree):                                       # alias.attr -> a symbol of that module
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in alias:
                symbols[cur][alias[n.value.id]].add(n.attr)
        graph[cur] = {"top": sorted({known(t) for t in top if known(t) and known(t) != cur}), "lazy": sorted({known(t) for t in lazy if known(t) and known(t) != cur})}
    return files, mods, graph, symbols, dyn


def reach(graph, mods, starts, kinds):
    def parents(t):
        parts = t.split(".")
        return {".".join(parts[:i]) for i in range(1, len(parts) + 1) if ".".join(parts[:i]) in mods}
    seen, stack = {}, [(s, "T") for s in starts]
    while stack:
        m, how = stack.pop()
        if m in seen and (seen[m] == "T" or how == "L"):
            continue
        seen[m] = "T" if (how == "T" or seen.get(m) == "T") else "L"
        for kind in kinds:
            for t in graph.get(m, {}).get(kind, []):
                for p in parents(t):
                    stack.append((p, "T" if kind == "top" and how == "T" else "L"))
    return seen


def pkg_of(m):
    p = m.split(".")
    return (p[1] if len(p) > 1 else "(root)") if p[0] == "nl2sql" else None


def analyse():
    files, mods, graph, symbols, dyn = build()
    reaches = {name: reach(graph, mods, [m], ("top", "lazy")) for name, m in ENTRIES.items()}
    default = reaches["consultation_app"]
    rows = []
    for m in sorted(m for m in mods if m.startswith("nl2sql")):
        path = mods[m]
        c, note = cls(path)
        rows.append({"module": m, "path": path, "lines": sum(1 for _ in (ROOT / path).open(encoding="utf-8")), "class": c, "note": note,
                     **{f"loaded_by_{k}": reaches[k].get(m, "-") for k in ENTRIES}})
    # symbols that default-path modules take from earlier-milestone packages
    used = collections.defaultdict(lambda: collections.defaultdict(set))
    EARLY = ("nl2sql.diag", "nl2sql.m20", "nl2sql.m21", "nl2sql.consultant", "nl2sql.canon", "nl2sql.m15ir", "nl2sql.experience")
    for m, per in symbols.items():
        if m not in default or not (m.startswith("nl2sql") or m.startswith("app")):
            continue
        if m.startswith("nl2sql") and cls(mods[m])[0] not in ("core", "shared", "data"):         # what the executed path takes, not what loaded arms take from each other
            continue
        for tgt, names in per.items():
            if tgt.startswith(EARLY) and not (m.startswith(tgt.rsplit(".", 1)[0] + ".") and pkg_of(m) == pkg_of(tgt)):
                used[tgt][m].update(names)
    # who imports each nl2sql package (directory of the importing file)
    consumers = collections.defaultdict(lambda: collections.defaultdict(set))
    for m, g in graph.items():
        path = mods[m]
        top = path.split("/")[0]
        kind = top if top != "evaluation" else "evaluation/" + (path.split("/")[1] if path.count("/") > 1 else "(root)")
        for t in set(g["top"]) | set(g["lazy"]):
            tp = pkg_of(t)
            if tp and not (top == "nl2sql" and pkg_of(m) == tp):
                consumers[tp][kind if kind != "nl2sql" else "nl2sql." + (pkg_of(m) or "?")].add(path)
    return {
        "entry_points": ENTRIES,
        "python_files": len(files),
        "modules": rows,
        "default_path_symbol_use": {t: {m: sorted(s) for m, s in sorted(d.items())} for t, d in sorted(used.items())},
        "consumers_by_package": {p: {k: len(v) for k, v in sorted(d.items())} for p, d in sorted(consumers.items())},
        "dynamic_imports": {m: sorted(x for x in v if x == "<computed>" or x.split(".")[0] in ("nl2sql", "evaluation", "app", "scripts", "tests")) for m, v in sorted(dyn.items()) if any(x == "<computed>" or x.split(".")[0] in ("nl2sql", "evaluation", "app", "scripts", "tests") for x in v)},
    }


def table(data) -> str:
    lines = ["| module | lines | class | consultation app | v1.x app | single-question app | role |", "|---|---:|---|:-:|:-:|:-:|---|"]
    for r in data["modules"]:
        lines.append(f"| `{r['path']}` | {r['lines']} | {r['class']} | {r['loaded_by_consultation_app']} | {r['loaded_by_consultant_app']} | {r['loaded_by_qa_app']} | {r['note']} |")
    return "\n".join(lines)


def summary(data) -> str:
    c = collections.Counter(r["class"] for r in data["modules"])
    lines = collections.Counter()
    for r in data["modules"]:
        lines[r["class"]] += r["lines"]
    out = ["| class | modules | lines |", "|---|---:|---:|"]
    for k in ("core", "shared", "loaded", "data", "offline", "test-infra", "historical", "unclassified"):
        if c[k]:
            out.append(f"| {k} | {c[k]} | {lines[k]:,} |")
    out.append(f"| **total** | **{sum(c.values())}** | **{sum(lines.values()):,}** |")
    return "\n".join(out)


def render_block(data) -> str:
    return f"{BEGIN}\n\n**Summary** (`T` = imported at module level, `L` = imported inside a function, `-` = not reached; computed from the import graph)\n\n{summary(data)}\n\n{table(data)}\n\n{END}"


def main() -> int:
    check = "--check" in sys.argv
    data = analyse()
    js = json.dumps(data, indent=1, sort_keys=True) + "\n"
    block = render_block(data)
    unclassified = [r["path"] for r in data["modules"] if r["class"] == "unclassified"]
    if unclassified:
        print("unclassified modules:", *unclassified, sep="\n  ")
        return 1
    doc = DOC.read_text(encoding="utf-8") if DOC.exists() else ""
    has = BEGIN in doc and END in doc
    new_doc = doc[: doc.index(BEGIN)] + block + doc[doc.index(END) + len(END):] if has else doc
    if check:
        bad = []
        if not OUT_JSON.exists() or OUT_JSON.read_text(encoding="utf-8") != js:
            bad.append(str(OUT_JSON.relative_to(ROOT)))
        if not has or new_doc != doc:
            bad.append(str(DOC.relative_to(ROOT)) + " (generated block)")
        print("runtime dependency map: " + ("DRIFT in " + ", ".join(bad) if bad else f"ok ({len(data['modules'])} nl2sql modules, {data['python_files']} Python files)"))
        return 1 if bad else 0
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(js, encoding="utf-8")
    if has:
        DOC.write_text(new_doc, encoding="utf-8")
    print(f"wrote {OUT_JSON.relative_to(ROOT)}; {len(data['modules'])} nl2sql modules; generated block {'refreshed' if has else 'not present in the document yet'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
