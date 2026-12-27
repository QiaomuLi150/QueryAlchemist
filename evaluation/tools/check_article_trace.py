"""Consistency check of the revised articles against their evidence trace (standard library only; run from the repository root):
    python evaluation/tools/check_article_trace.py

The four revised articles in docs/articles/ are edited Markdown (see docs/articles/EDITORIAL_WORKFLOW.md). Every number in them is traced in docs/articles/EVIDENCE_TRACE_VALUES.csv. This script checks that the articles and the trace still agree with each other and with the shipped data:
  1. every relative link and image of the four articles resolves;
  2. every traced value occurs in its article;
  3. every value traced to evaluation/data/NUMBERS.json is still what that file holds (the value must be a rendering of the file's value in one of the formats the first-edition generator used: raw, int, fN, ms0, pctN);
  4. every value traced to a file and a string (the sealed result documents, the raw cell records and ledgers) still has that string in that file;
  5. every verbatim code excerpt still has its source file;
  6. docs/articles/FIGURES.md contains no unresolved template placeholder ({{...}});
  7. docs/articles/EVIDENCE_TRACE.md states the number of claims and of traced values it holds, and its value table has as many rows as the CSV.
It does NOT recompute values derived by formula in the editorial tooling (kind 'd' rows are only checked for presence in the article), and it is not an independent re-measurement: it catches drift between the articles, the trace and the shipped data, not an error in the data. Exit status 1 on any failure."""
import csv, json, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]; ART = ROOT / "docs" / "articles" / "v1_3_edition"; DOC = ROOT / "docs" / "articles"     # the v1.3.0 edition this trace belongs to (historical); the trace files stay in docs/articles
FILES = {1: "01_inside_queryalchemist.md", 2: "02_scaling_the_data_plane.md", 3: "03_high_concurrency_llm_analytics.md", 4: "04_versioned_intent_contracts.md"}
N = json.load(open(ROOT / "evaluation" / "data" / "NUMBERS.json"))
res = {"pass": 0, "fail": []}


def ok(cond, what):
    if cond: res["pass"] += 1
    else: res["fail"].append(what)


def get(path):
    v = N
    for k in re.findall(r"\['[^']+'\]|\[\d+\]|[^.\[\]]+", path):
        v = v[k[2:-2]] if k.startswith("['") else (v[int(k[1:-1])] if k.startswith("[") else v[k])
    return v


def renderings(v):
    out = {str(v)}
    try:
        x = float(v)
        out |= {f"{int(round(x)):,}", f"{x * 1000:.0f}"} | {f"{x:.{d}f}" for d in range(0, 5)} | {f"{x * 100:.{d}f}%" for d in range(0, 3)}
    except (TypeError, ValueError):
        pass
    return out


texts = {n: (ART / f).read_text() for n, f in FILES.items()}
for n, f in FILES.items():                                                    # 1. links
    links = re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", texts[n]) + re.findall(r'(?:src|href)="([^"#]+)(?:#[^"]*)?"', texts[n])   # markdown and HTML (figures, series cards)
    for link in links:
        if link.startswith(("http://", "https://", "mailto:")): continue
        ok((ART / link).exists(), f"{f}: relative link does not resolve: {link}")
rows = list(csv.DictReader(open(DOC / "EVIDENCE_TRACE_VALUES.csv", newline="")))
for r in rows:
    n = int(r["article"]); kind = r["macro"].split(":")[0]; path = r["macro"].split(":", 1)[1]; val = r["value"]
    if kind != "code": ok(val in texts[n], f"article {n}: traced value {val!r} ({r['macro']}) does not occur in the article")                 # 2
    if kind == "n":                                                           # 3
        try: ok(val in renderings(get(path)), f"article {n}: {r['macro']} traced as {val!r}, NUMBERS.json holds {get(path)!r}")
        except (KeyError, IndexError, TypeError): ok(False, f"article {n}: {r['macro']} not found in NUMBERS.json")
    elif kind == "x":                                                         # 4
        m = re.match(r'(.+?) \(contains "(.*)"\)$', r["source"])
        if not m: ok(False, f"article {n}: {r['macro']}: source column not in the form file (contains \"string\")"); continue
        f = ROOT / m.group(1)
        if not f.exists() and m.group(1).startswith("docs/articles/0"):                        # the v1.3.0 articles moved to v1_3_edition/ unchanged
            f = ART / Path(m.group(1)).name
        ok(f.exists() and m.group(2) in f.read_text(errors="replace"), f"article {n}: {r['macro']}: {m.group(2)!r} not found in {m.group(1)}")
    elif kind == "code":                                                      # 5
        f = ROOT / re.sub(r" \(.*$", "", r["source"]); ok(f.exists(), f"article {n}: code excerpt source missing: {f}")
figs = (DOC / "FIGURES.md").read_text()                                       # 6. the figure notes carry resolved text, never template placeholders
ok("{{" not in figs, "FIGURES.md contains unresolved template placeholders: " + ", ".join(sorted(set(re.findall(r"\{\{[^}]*\}\}", figs)))[:5]))
trace = (DOC / "EVIDENCE_TRACE.md").read_text()                               # 7. the readable record states the counts of the tables it holds, and its value table is the CSV
part1, part2 = trace.split("## Part 2.", 1)
claims = [x for x in part1.split("## Part 1.", 1)[1].splitlines() if x.startswith("|")][2:]
values = [x for x in part2.splitlines() if x.startswith("|")][2:]
for label, stated, held in (("Part 1 (claims)", re.search(r"Claims \((\d+)\)", part1), len(claims)), ("Part 2 (values)", re.search(r"^\s*Every number in the articles \((\d+)\)", part2, re.M), len(values))):
    ok(stated is not None and int(stated.group(1)) == held, f"EVIDENCE_TRACE.md {label}: heading states {stated.group(1) if stated else 'no count'}, the table holds {held}")
ok(len(values) == len(rows), f"EVIDENCE_TRACE.md Part 2 holds {len(values)} rows, EVIDENCE_TRACE_VALUES.csv holds {len(rows)}")
print(f"{len(rows)} traced values, {res['pass']} checks passed, {len(res['fail'])} failed")
for x in res["fail"][:40]: print("FAIL", x)
sys.exit(1 if res["fail"] else 0)
