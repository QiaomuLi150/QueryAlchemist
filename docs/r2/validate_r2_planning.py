"""Consistency check of the R2 planning documents (standard library only):

    python docs/r2/validate_r2_planning.py

Checks that the acceptance matrix is internally consistent (unique ids, every reference resolves, budget arithmetic), that every finding, scenario and gate of the matrix appears
in the document that should carry it, that every id the documents cite exists in the matrix, that every claim id cited exists in docs/evidence/FINAL_CLAIMS.csv, that relative
links resolve, and that no text names a person, partner or organisation that must not appear in public text. It judges no sentence for truth."""
from __future__ import annotations

import csv
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
M = json.loads((HERE / "R2_RELEASE_ACCEPTANCE_MATRIX.json").read_text())
DOCS = {n: (HERE / n).read_text() for n in ("R2_OPERATIONAL_GAP_ANALYSIS.md", "R2_QUALIFICATION_PROTOCOL.md", "R2_IMPLEMENTATION_PLAN.md", "R2_P0_BASELINE_REPORT.md", "R2_PROTOCOL_AMENDMENT_REPORT.md",
                                                                                       "R2_OFFLINE_IMPLEMENTATION_REPORT.md", "R2_OFFLINE_QUALIFICATION_REPORT.md", "R2_LIVE_QUALIFICATION_HANDOFF.md")}
RCM = json.loads((HERE / "R2_RELEASE_CANDIDATE_MANIFEST.json").read_text())
MANIFEST = json.loads((HERE / "R2_P0_ENVIRONMENT_MANIFEST.json").read_text())
problems = []


def bad(msg):
    problems.append(msg)


def unique(items, what):
    ids = [i["id"] for i in items]
    if len(ids) != len(set(ids)):
        bad(f"duplicate {what} ids")
    return set(ids)


F, S, P, G, D = (unique(M[k], k) for k in ("findings", "scenarios", "phases", "gates", "decisions"))
for g in M["gates"]:
    if g["phase"] not in P:
        bad(f"{g['id']}: unknown phase {g['phase']}")
    for d in g["depends_on"]:
        if d not in G:
            bad(f"{g['id']}: depends on unknown {d}")
    if g["status"] not in ("not_started", "passed", "failed", "not_verified"):
        bad(f"{g['id']}: unknown status {g['status']}")
    if g["status"] != "not_started":
        if g["phase"] in ("P5", "P6", "P8"):
            bad(f"{g['id']}: status is {g['status']} but live qualification, release engineering and restructuring have not been executed or authorized")
        if g["status"] == "not_verified" and not g.get("not_met_or_not_verified"):
            bad(f"{g['id']}: a not_verified gate must say what could not be verified")
        if not g.get("receipts") or not g.get("result"):
            bad(f"{g['id']}: an executed gate needs a result and receipts")
        for r in g.get("receipts", []):
            if not (HERE / r).exists():
                bad(f"{g['id']}: receipt {r} does not exist")
for p in M["phases"]:
    for x in p["gates"]:
        if x not in G:
            bad(f"{p['id']}: unknown gate {x}")
    for x in p["depends_on"]:
        if x not in P:
            bad(f"{p['id']}: unknown dependency {x}")
in_phases = {x for p in M["phases"] for x in p["gates"]}
if in_phases != G:
    bad(f"gates not listed by any phase: {sorted(G - in_phases)}")
for s in M["scenarios"]:
    for x in s["gates"]:
        if x not in G:
            bad(f"{s['id']}: unknown gate {x}")
for f in M["findings"]:
    if f["phase"] not in P or f["label"] not in M["evidence_labels"] or f["impact"] not in ("blocks", "degrades", "info"):
        bad(f"{f['id']}: bad phase, label or impact")
b = M["budgets"]["live"]
if abs(sum(x["expected"] for x in b["scenarios"]) - b["expected_total"]) > 0.05:
    bad("expected budget total does not equal the sum of its scenarios")
if sum(x["cap"] for x in b["scenarios"]) != b["scenario_caps_sum"]:
    bad("scenario caps sum is wrong")
if any(x["cap"] < x["expected"] for x in b["scenarios"]) or b["ceiling"] < b["expected_total"]:
    bad("a cap or the ceiling is below its expectation")
for m in M["minimal_scope"]["recommended"] + M["minimal_scope"]["documentation_track"] + M["minimal_scope"]["executed"]:
    if m not in P:
        bad(f"minimal scope names unknown phase {m}")
for m in M["minimal_scope"]["optional"] + M["minimal_scope"]["deferred"] + M["minimal_scope"]["mandatory_gates_added_by_adoption"]:
    if m not in P and m not in G:
        bad(f"minimal scope names unknown phase or gate {m}")
for d in M["decisions"]:
    if d["status"] not in ("open", "resolved", "partly resolved", "resolved, value confirmed at P5") or not d.get("resolution"):
        bad(f"{d['id']}: decision without a status or resolution")
for g in M["gates"]:
    if g["phase"] == "P0" and g["status"] != "passed":
        bad(f"{g['id']}: a P0 gate is not passed; the report must say so and the matrix must carry the failure")
for s in M["scenarios"]:
    for x in s["gates"]:
        if G and x in G and next(g for g in M["gates"] if g["id"] == x)["phase"] == "P8":
            bad(f"{s['id']}: names a deferred phase gate")

# the documents must carry what the matrix says
gap, proto, plan = DOCS["R2_OPERATIONAL_GAP_ANALYSIS.md"], DOCS["R2_QUALIFICATION_PROTOCOL.md"], DOCS["R2_IMPLEMENTATION_PLAN.md"]
for i in F:
    if f"**{i}**" not in gap:
        bad(f"{i} missing from the gap analysis")
for i in S:
    if f"### {i}." not in proto:
        bad(f"{i} missing from the protocol")
for i in G:
    if i not in plan:
        bad(f"{i} missing from the implementation plan")
for i in D:
    if f"**{i}**" not in plan:
        bad(f"{i} missing from the implementation plan")
for i in P:
    if f"### {i}." not in plan:
        bad(f"{i} missing from the implementation plan")

# every id cited must exist
text = "\n".join(DOCS.values())
for pat, known, what in ((r"\bOG-\d\d\b", F, "finding"), (r"\bG-P\d-\d\b", G, "gate"), (r"\bD-R2-\d+\b", D, "decision"), (r"\bQ\d\d\b", S, "scenario")):
    for x in sorted(set(re.findall(pat, text))):
        if x not in known:
            bad(f"cited {what} {x} does not exist")
claims = {r["claim_id"] for r in csv.DictReader(open(ROOT / "docs/evidence/FINAL_CLAIMS.csv", newline="", encoding="utf-8"))}
cre = re.compile(r"(?<![\w-])(I-SUP-[A-Za-z0-9]+|I-CONF-[A-Z0-9]+|I-E[0-9]+[A-Za-z]*(?:-[a-z]+)?|I-R01|I-O1|I-W05|F-[KRLM][0-9]+|C-[PTRSXJLM][0-9]+|R-0[0-9]|H-0[0-9])(?![\w*-])")          # a trailing * names a group of ids, not one id
for x in sorted(set(cre.findall(text + json.dumps(M)))):
    if x not in claims:
        bad(f"unknown claim id {x}")
for n, t in DOCS.items():
    for url in re.findall(r"\]\(([^)\s#]+)(?:#[^)]*)?\)", t):
        if not url.startswith(("http://", "https://", "mailto:")) and not (HERE / url).resolve().exists():
            bad(f"{n}: broken link {url}")

# identities quoted in the documents agree with the matrix
for k in ("r1_candidate_commit", "r1_corrected_candidate_commit", "p0_baseline_commit", "qualified_runtime", "release_commit", "institutional_pack_sha256"):
    if M["identities"][k] not in plan + gap:
        bad(f"identity {k} not quoted")

# the P0 report must agree with the manifest and the matrix, and the receipts must verify
rep = DOCS["R2_P0_BASELINE_REPORT.md"]
obs = MANIFEST["observed"]
t_ = obs["suite_full"]["totals"]
for s in (f"{t_['passed']} passed, {t_['skipped']} skipped, {t_['xfailed']} xfailed", f"{obs['suite_full']['collected']:,} collected".replace(",", ","), str(obs["consultation_specific"]["collected"])):
    if s not in rep and s.replace(",", "") not in rep:
        bad(f"the P0 report does not state {s!r} from the manifest")
c_ = obs["consultation_specific"]["totals"]
if f"{c_['passed']} passed" not in rep or f"{c_['skipped']} skipped" not in rep:
    bad("the P0 report does not state the consultation-path totals of the manifest")
if M["identities"]["p0_baseline_commit"] not in rep:
    bad("the P0 report does not quote the baseline commit")
import hashlib
for sums in sorted(HERE.rglob("SHA256SUMS")):
    for line in sums.read_text().splitlines():
        if not line.strip():
            continue
        digest, _, name = line.partition("  ")
        f = sums.parent / name
        if not f.exists() or hashlib.sha256(f.read_bytes()).hexdigest() != digest:
            bad(f"{sums.relative_to(HERE)}: {name} does not verify")
q = M["offline_candidate"]["qualified_code_commit"]
if RCM["identities"]["qualified_code_commit"] != q or q not in DOCS["R2_OFFLINE_QUALIFICATION_REPORT.md"] or q not in DOCS["R2_LIVE_QUALIFICATION_HANDOFF.md"] or q not in DOCS["R2_OFFLINE_IMPLEMENTATION_REPORT.md"]:
    bad("the qualified code commit differs between the matrix, the manifest and the reports")
ft = RCM["results"]["full_public_clone_suite"]["totals"]
if f"{ft['passed']} passed, {ft['skipped']} skipped, {ft['xfailed']} expected failure" not in DOCS["R2_OFFLINE_QUALIFICATION_REPORT.md"]:
    bad("the qualification report does not state the full-suite totals of the manifest")
for gid in ("G-P5-1", "G-P5-2", "G-P5-3", "G-P5-8"):
    if next(g for g in M["gates"] if g["id"] == gid)["status"] != "not_started":
        bad(f"{gid} is not not_started")
disp = json.loads((HERE / "R2_PROTOCOL_FINDINGS_DISPOSITION.json").read_text())
for d in disp["findings"]:
    if not d["disposition"] or not d["amended_in"]:
        bad(f"{d['id']}: no disposition")
if {d["id"] for d in disp["findings"]} != {f"R2P-F{i:02d}" for i in range(1, 13)}:
    bad("the disposition does not cover R2P-F01 to R2P-F12")
for rid in {r["id"] for r in M["rules"]}:
    if rid not in DOCS["R2_QUALIFICATION_PROTOCOL.md"]:
        bad(f"{rid} missing from the protocol")
raw = json.loads((HERE / "R2_P0_RAW_RECEIPT_SHA256.json").read_text())
import subprocess
try:
    tracked = set(subprocess.run(["git", "ls-files", "docs/r2"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split())
    for sums in HERE.rglob("SHA256SUMS"):
        for line in sums.read_text().splitlines():
            if line.strip():
                rel = (sums.parent / line.partition("  ")[2]).relative_to(ROOT).as_posix()
                if rel not in tracked:
                    bad(f"{rel} is listed in a SHA256SUMS but is not tracked by git (an ignore rule?)")
except (OSError, subprocess.CalledProcessError):
    pass
if not raw:
    bad("the raw receipt hash list is empty")
machine = re.compile("|".join([r"/mnt/\w|/home/\w|@gmail|\b172\.16\.\d", *filter(None, [os.environ.get("QA_PRIVATE_TEXT")])]))          # names that must not appear are not listed here: pass them as a pattern in QA_PRIVATE_TEXT
for f in sorted(HERE.rglob("*")):
    if f.is_file() and f.suffix in (".txt", ".json", ".md", ".log", ".xml", ".sh", ".py") and f.name != "validate_r2_planning.py":
        for m_ in machine.finditer(f.read_text(errors="replace")):
            bad(f"{f.relative_to(HERE)}: machine-specific text {m_.group(0)!r}")
            break

# publication safety
everything = text + json.dumps(M) + json.dumps(MANIFEST)
for pat in (*filter(None, [os.environ.get("QA_PRIVATE_TEXT")]), r"(?i)employer", r"(?i)\binvented\b", r"\bS3-\d\d\b", r"\b[FPKX]2-\d\d\b", r"CONF_[A-Z]", r"PRIVATE_", r"(?i)co-authored", r"(?i)generated with"):
    for m in re.finditer(pat, everything):
        bad(f"forbidden text {m.group(0)!r}")

print(f"R2 planning check: {len(M['findings'])} findings, {len(M['scenarios'])} scenarios, {len(M['phases'])} phases, {len(M['gates'])} gates, {len(M['decisions'])} decisions; "
      + ("OK" if not problems else f"{len(problems)} problem(s)"))
for p in problems:
    print("  ", p)
sys.exit(1 if problems else 0)
