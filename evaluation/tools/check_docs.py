"""Consistency check of the documentation (standard library only; run from anywhere):

    python evaluation/tools/check_docs.py                 # the R1 documents must be clean; the rest of the repository is reported
    python evaluation/tools/check_docs.py --root DIR      # check another checkout
    python evaluation/tools/check_docs.py --strict        # the whole repository must be clean

What is checked, for every Markdown file:
  1. every relative link and image resolves to a file or directory;
  2. every #anchor points at a heading (GitHub's slug rules) or an explicit <a id> of the target Markdown file.
For the R1 documents (the list R1_DOCS below), in addition:
  3. every claim id cited (I-*, C-*, F-*, R-*, H-*) is a row of docs/evidence/FINAL_CLAIMS.csv;
  4. every ADR-nn is one of the 23 decisions of docs/ARCHITECTURE_DECISIONS.md;
  5. every `file.py::test_name` names a test that exists under tests/ or evaluation/supplementary/tests/;
  6. every repository path written in backticks (app/, nl2sql/, evaluation/, scripts/, tests/, docs/, figures/, site/, demo/) exists (the restructuring plan is exempt:
     it names target paths that do not exist yet).
Also: every docs/articles/0N_*.md has requirements, alternatives and limitations headings, as the articles index claims.
It does not check external URLs and it does not judge whether a sentence is true: it catches drift (a moved file, a renamed claim, a typo in an id)."""
from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
R1_DOCS = ["README.md", "docs/README.md", "docs/design/DESIGN_STORY.md", "docs/design/TRACEABILITY_MAP.md", "docs/design/WEAKNESSES_AND_FUTURE_DESIGN.md",
           "docs/evaluation/EVALUATION_OVERVIEW.md", "docs/demo/DEMONSTRATION_GUIDE.md", "docs/repository/REPOSITORY_INVENTORY.md", "docs/repository/RUNTIME_DEPENDENCY_MAP.md",
           "docs/repository/REPOSITORY_RESTRUCTURING_PLAN.md", "docs/repository/R1_OVERHAUL_REPORT.md", "docs/articles/README.md",
           "docs/articles/05_evaluating_architectural_complexity.md", "figures/architecture/README.md"]
CLAIM_RE = re.compile(r"(?<![\w-])(I-SUP-[A-Za-z0-9]+|I-CONF-[A-Z0-9]+|I-E[0-9]+[A-Za-z]*(?:-[a-z]+)?|I-R01|I-O1|I-W05|F-[KRLM][0-9]+|C-[PTRSXJLM][0-9]+|R-0[0-9]|H-0[0-9])(?![\w-])")
PATH_RE = re.compile(r"`((?:app|nl2sql|evaluation|scripts|tests|docs|figures|site|demo)/[A-Za-z0-9_./-]+)`")
TEST_RE = re.compile(r"`?([A-Za-z0-9_]+\.py)::(test_[A-Za-z0-9_]+)`?")
LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)|(?:src|href)=\"([^\"]+)\"")
PROPOSAL_DOCS = {"docs/repository/REPOSITORY_RESTRUCTURING_PLAN.md"}      # names target paths that do not exist yet, by design
SKIP_DIRS = {".git", "_site", "node_modules", ".venv", "__pycache__"}


def slug(heading: str) -> str:
    s = re.sub(r"<[^>]+>", "", heading)
    s = re.sub(r"`", "", s)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = s.strip().lower()
    s = re.sub(r"[^\w\- ]", "", s).replace(" ", "-")
    return s


def anchors(path: Path, cache: dict) -> set:
    if path in cache:
        return cache[path]
    out, seen = set(), {}
    in_code = False
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = re.match(r"#{1,6}\s+(.*?)\s*#*\s*$", line)
        if m:
            s = slug(m.group(1))
            n = seen.get(s, 0)
            seen[s] = n + 1
            out.add(s if n == 0 else f"{s}-{n}")
        out |= set(re.findall(r'<a\s+(?:id|name)="([^"]+)"', line))
    cache[path] = out
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args()
    root = Path(a.root).resolve()
    claims = {r["claim_id"] for r in csv.DictReader(open(root / "docs/evidence/FINAL_CLAIMS.csv", newline="", encoding="utf-8"))}
    tests = set()
    for d in (root / "tests", root / "evaluation/supplementary/tests"):
        for f in d.glob("*.py"):
            for n in re.findall(r"^\s*def (test_\w+)", f.read_text(encoding="utf-8"), re.M):
                tests.add((f.name, n))
    cache: dict = {}
    r1 = {root / p for p in R1_DOCS}
    problems = {"r1": [], "other": []}
    n_files = 0
    for md in sorted(root.rglob("*.md")):
        if any(part in SKIP_DIRS for part in md.relative_to(root).parts):
            continue
        n_files += 1
        bucket = problems["r1"] if md in r1 else problems["other"]
        rel = md.relative_to(root)
        text = md.read_text(encoding="utf-8", errors="replace")
        body = re.sub(r"```.*?```", "", text, flags=re.S)                          # links inside code blocks are examples
        for m in LINK_RE.finditer(body):
            url = (m.group(1) or m.group(2) or "").strip()
            if not url or url.startswith(("http://", "https://", "mailto:", "data:")):
                continue
            path, _, frag = url.partition("#")
            target = (md.parent / path).resolve() if path else md
            if path and not target.exists():
                bucket.append(f"{rel}: broken link {url}")
            elif frag and target.suffix == ".md" and target.exists() and frag not in anchors(target, cache):
                bucket.append(f"{rel}: missing anchor {url}")
        if md in r1:
            for cid in sorted(set(CLAIM_RE.findall(body))):
                if cid not in claims:
                    bucket.append(f"{rel}: unknown claim id {cid}")
            for n in sorted(set(re.findall(r"ADR-(\d+)", body))):
                if not 1 <= int(n) <= 23:
                    bucket.append(f"{rel}: unknown ADR-{n}")
            for f, t in sorted(set(TEST_RE.findall(text))):
                if (f, t) not in tests:
                    bucket.append(f"{rel}: no such test {f}::{t}")
            for p in sorted(set(PATH_RE.findall(text))):
                if str(rel) in PROPOSAL_DOCS or any(c in p for c in "*<>{}") or "..." in p or p.endswith("/..."):
                    continue
                if not (root / p.rstrip("/")).exists():
                    bucket.append(f"{rel}: path does not exist `{p}`")
    # the structure the engineering-article index claims: every article states requirements, alternatives and limitations
    for art in sorted((root / "docs/articles").glob("0[0-9]_*.md")):
        heads = " | ".join(re.findall(r"^## (.+)$", art.read_text(encoding="utf-8"), re.M)).lower()
        for what, pat in (("requirements", "requirement"), ("alternatives", "alternativ|competing"), ("limitations", "limitation")):
            if not re.search(pat, heads):
                problems["r1"].append(f"{art.relative_to(root)}: no {what} heading (docs/articles/README.md says every article has one)")
    for b in problems.values():
        b[:] = sorted(set(b))
    print(f"documentation check: {n_files} Markdown files; R1 documents: {len(problems['r1'])} problem(s); rest of the repository: {len(problems['other'])} problem(s)")
    for x in problems["r1"]:
        print("  R1  ", x)
    if problems["other"]:
        shown = problems["other"][:15]
        for x in shown:
            print("  rest", x)
        if len(problems["other"]) > len(shown):
            print(f"  rest ... and {len(problems['other']) - len(shown)} more")
    bad = len(problems["r1"]) + (len(problems["other"]) if a.strict else 0)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
