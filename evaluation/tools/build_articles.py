"""Historical generator. Builds the first edition of the four articles (docs/articles/first_edition; superseded as reader-facing text since 2026-12-23 by the revised, hand-edited articles in docs/articles, see docs/articles/EDITORIAL_WORKFLOW.md) and the comprehensive evaluation report from their sources by substituting {{dotted.path|format}} placeholders with values from NUMBERS.json and {{table:name}} macros with tables
generated from the receipts-derived data. Fails (exit 1) on any unresolved placeholder or unknown table. The same script runs unchanged in the working tree (publication/...) and in the release layout (docs/...).
Usage: python build_articles.py            (regenerates the outputs; byte-identical to the shipped files when nothing changed)
       python build_articles.py --check    (writes nothing; exits 1 if any shipped output differs from what the sources generate)
The evaluation report's source (docs/evaluation/src/) also holds two literal passages that name the v1.3.0 run (the note at the top and the closing sentence of the E-P1 interpretation); they are text, not values derived from receipts."""
import json, re, sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
if (BASE / "publication").exists():                                   # working tree
    DATA = BASE / "publication" / "data"
    JOBS = [(BASE / "publication" / "articles" / "src", BASE / "publication" / "articles"), (BASE / "publication" / "evaluation_report" / "src", BASE / "publication" / "evaluation_report"), (BASE / "publication" / "repo" / "readme_src", BASE / "publication" / "repo")]
else:                                                                  # release layout
    DATA = BASE / "evaluation" / "data"
    JOBS = [(BASE / "docs" / "articles" / "first_edition" / "src", BASE / "docs" / "articles" / "first_edition"), (BASE / "docs" / "evaluation" / "src", BASE / "docs" / "evaluation")]
N = json.load(open(DATA / "NUMBERS.json"))
FD = json.load(open(DATA / "figure_data.json"))
WORDS = {"correct_delivery": "correct", "correct": "correct", "incomplete": "incomplete", "incorrect_delivery": "**incorrect, published**", "incorrect": "**incorrect, published**", "safe_block_grounded": "blocked, grounded reason", "ungrounded_or_error": "nothing published, scored ungrounded"}


def get(path):
    v = N
    for k in path.split("."):
        v = v[int(k)] if isinstance(v, list) else v[k]
    return v


def table(name):
    if name == "ep1_cases":
        rows = ["| case | A0 outcome | A0 calls | A0 wall s | A1 outcome | A1 calls | A1 wall s |", "|---|---|---:|---:|---|---:|---:|"]
        for c in FD["ep1_cases"]:
            a, b = c["A0"], c["A1"]
            why = {"invalid_plan": " (plan rejected)", "incomplete": " (compile stage)", "unverified": " (withheld by verification)"}.get(a["last_step"], "") if a["outcome"] == "incomplete" else ""
            rows.append(f"| {c['case']} | {WORDS[a['outcome']]}{why} | {a['calls']} | {a['wall_s']:.1f} | {WORDS[b['outcome']]} | {b['calls']} | {b['wall_s']:.1f} |")
        return "\n".join(rows)
    if name == "ep1_unsupported":
        rows = ["| case | A0 (automated scorer) | A1 (automated scorer) |", "|---|---|---|"]
        rows += [f"| {u['case']} | {WORDS[u['A0']]} | {'nothing published; scored ungrounded automatically (the scorer pattern missed \"contains no\"); adjudicated as grounded' if u['case'] == 'EP1-U01' else WORDS[u['A1']]} |" for u in FD["ep1_unsupported"]]
        return "\n".join(rows)
    if name == "ep3c_waves":
        rows = ["| level | wave | consultations | published | wall s |", "|---|---:|---:|---:|---:|"]
        for k in ("C4", "C8"):
            rows += [f"| C = {FD['ep3c_levels'][k]['C']} | {w['wave']} | {w['n']} | {w['published']} | {w['wall_s']:.2f} |" for w in FD["ep3c_levels"][k]["waves"]]
        return "\n".join(rows)
    if name == "crosscheck":
        rows = ["| quantity | independent reviewer | recomputed from the raw receipts | agree |", "|---|---:|---:|---|"]
        rows += [f"| {x['item']} | {x['reviewer']:,.4g} | {x['recomputed']:,.4g} | {'yes' if x['match'] else 'NO'} |" for x in N["audit_crosscheck"]["items"]]
        return "\n".join(rows)
    if name == "ep2_10m":
        rows = ["| plan | rows delivered | direct, s | governed, s | governed / direct |", "|---|---:|---:|---:|---:|"]
        for r in FD["ep2"]:
            if r["tier"] == "10m" and "D" in r["arms"]:
                g, d = r["arms"]["G"]["total_s"]["median"], r["arms"]["D"]["total_s"]["median"]
                rows.append(f"| {r['cell']} | {r['delivered_rows']:,.0f} | {d:.3f} | {g:.2f} | {g / d:.1f} |")
        return "\n".join(rows)
    if name == "ep3a_grid":
        rows = ["| sessions | 1 process | 2 processes | 4 processes | 8 processes |", "|---:|---:|---:|---:|---:|"]
        for n in ("1", "2", "4", "8", "16", "32"):
            g = N["a"]["e3"].get(n, {})
            rows.append(f"| {n} | " + " | ".join(f"{g[p]:.1f}" if p in g else "-" for p in ("1", "2", "4", "8")) + " |")
        return "\n".join(rows)
    raise KeyError(name)


bad = []
CHECK = "--check" in sys.argv
diffs = []
for src_dir, out_dir in JOBS:
    for src in sorted(src_dir.glob("*.md")):
        n = 0

        def sub(m):
            global n
            key, _, fmt = m.group(1).partition("|")
            try:
                v = get(key.strip())
            except (KeyError, TypeError, IndexError, ValueError):
                bad.append((src.name, key)); return "??"
            n += 1
            return format(v, fmt.strip()) if fmt else str(v)

        def tab(m):
            try:
                return table(m.group(1))
            except KeyError:
                bad.append((src.name, "table:" + m.group(1))); return "??"
        text = re.sub(r"\{\{table:(\w+)\}\}", tab, src.read_text())
        out = re.sub(r"\{\{([^}]+)\}\}", sub, text)
        if CHECK:
            if not (out_dir / src.name).exists() or (out_dir / src.name).read_text() != out:
                diffs.append(str((out_dir / src.name).relative_to(BASE)))
        else:
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / src.name).write_text(out)
        print(f"{src.name}: {n} numbers resolved from receipts")
if bad:
    print("UNRESOLVED:", bad); sys.exit(1)
if CHECK:
    print("differs from its source:", diffs) if diffs else print("all generated outputs are byte-identical to the shipped files")
    sys.exit(1 if diffs else 0)
