"""Summarise a pytest JUnit XML: totals, skip reasons, xfails, failures, per-file counts, and the aggregate for the named consultation-specific files.
usage: analyze_junit.py JUNIT.xml OUT.json"""
import collections, json, sys
import xml.etree.ElementTree as ET

V2 = ["test_consultation_app", "test_consultation_a", "test_consultation_b", "test_consultation_c", "test_consultation_audit", "test_knowledge_controller", "test_knowledge_pack",
      "test_knowledge_reuse", "test_knowledge_sql_lineage", "test_knowledge_template_eligibility", "test_knowledge_verification", "test_release_correction_context",
      "test_release_correction_projection", "test_release_correction_references", "test_release_correction_retrieval", "test_release_correction_timeout", "test_retrieval_stage1"]
root = ET.parse(sys.argv[1]).getroot()
cases = list(root.iter("testcase"))
per, status = collections.defaultdict(collections.Counter), collections.Counter()
skip_reasons, xfails, bad = collections.defaultdict(list), [], []
time_total = 0.0
for c in cases:
    f = c.get("classname", "").split(".")
    fname = next((x for x in f if x.startswith("test_")), f[-1] if f else "")
    tid = f"{c.get('classname')}::{c.get('name')}"
    time_total += float(c.get("time") or 0)
    st = "passed"
    for ch in c:
        if ch.tag == "skipped":
            st = "xfailed" if "xfail" in (ch.get("type") or "") else "skipped"
            (xfails.append({"id": tid, "reason": (ch.get("message") or "")[:300]}) if st == "xfailed" else skip_reasons[(ch.get("message") or "")[:300]].append(tid))
        elif ch.tag in ("failure", "error"):
            st = "failed" if ch.tag == "failure" else "error"
            bad.append({"id": tid, "kind": ch.tag, "message": (ch.get("message") or "")[:400]})
    status[st] += 1
    per[fname][st] += 1
v2 = collections.Counter()
for n in V2:
    v2.update(per.get(n, {}))
out = {"collected_testcases": len(cases), "totals": dict(status), "test_time_s_sum": round(time_total, 1),
       "skip_reasons": [{"reason": r, "count": len(v), "tests": v} for r, v in sorted(skip_reasons.items(), key=lambda kv: -len(kv[1]))],
       "xfailed": xfails, "failures_and_errors": bad,
       "consultation_specific_files": {"files": len(V2), "present_in_run": [n for n in V2 if n in per], "totals": dict(v2), "per_file": {n: dict(per.get(n, {})) for n in V2}},
       "per_file_all": {k: dict(v) for k, v in sorted(per.items())}}
json.dump(out, open(sys.argv[2], "w"), indent=1)
print(json.dumps({k: out[k] for k in ("collected_testcases", "totals", "test_time_s_sum")}))
print("skip reasons:", [(r["reason"][:90], r["count"]) for r in out["skip_reasons"]])
print("xfailed:", [x["id"] for x in xfails])
print("consultation-specific:", out["consultation_specific_files"]["totals"], "files present", len(out["consultation_specific_files"]["present_in_run"]), "of", len(V2))
print("failures/errors:", len(bad))
