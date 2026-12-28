"""Exact skip guard for a pytest JUnit report.

    python scripts/check_skips.py junit.xml [--allowlist tests/skip_allowlist.json] [--report out.json]

The only skips a public clone may show are the (nodeid, reason) pairs in the allowlist: checks that need a restricted asset (the original evaluation files, the end-to-end bundle, the acceptance
catalogue generator) which a clean distribution does not contain. Each of them is reported NOT_VERIFIED, never as passed. Anything else fails the run:
  * a skip that is not on the list, or is listed with another reason (including one test skipping while another starts running: a count would not see that);
  * a skip whose reason names missing mandatory infrastructure (PostgreSQL binaries, an import), however it is worded;
  * a failure or an error, a listed xfail that changed, or a mandatory test file with fewer passes than the allowlist demands (so a run that skipped the database tests cannot look green).
Exit code 0 only when none of those happened. Standard library only."""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent


def nodeid(tc) -> str:
    parts = (tc.get("classname") or "").split(".")
    return f"{'/'.join(parts[:2])}.py::{tc.get('name')}"


def check(junit: Path, allow: dict) -> dict:
    root = ET.parse(junit).getroot()
    allowed = {s["nodeid"]: s["reason"] for s in allow["skips"]}
    xf_allowed = {s["nodeid"]: s["reason"] for s in allow["xfails"]}
    infra = re.compile("|".join(re.escape(p) for p in allow["infrastructure_reason_patterns"]), re.I)
    seen_skips, not_verified, unexpected, infrastructure, xfails, bad_xfail, failures = [], [], [], [], [], [], []
    passed: dict = {}
    total = 0
    for tc in root.iter("testcase"):
        total += 1
        nid = nodeid(tc)
        sk = tc.find("skipped")
        if tc.find("failure") is not None or tc.find("error") is not None:
            failures.append(nid)
        elif sk is None:
            passed[nid.split("::")[0]] = passed.get(nid.split("::")[0], 0) + 1
        elif sk.get("type") == "pytest.xfail":
            xfails.append(nid)
            if xf_allowed.get(nid) != sk.get("message"):
                bad_xfail.append({"nodeid": nid, "reason": sk.get("message")})
        else:
            reason = sk.get("message") or ""
            seen_skips.append(nid)
            if allowed.get(nid) == reason:
                not_verified.append({"nodeid": nid, "reason": reason, "status": "NOT_VERIFIED"})
            elif infra.search(reason) and nid not in allowed:
                infrastructure.append({"nodeid": nid, "reason": reason})
            else:
                unexpected.append({"nodeid": nid, "reason": reason, "listed_with": allowed.get(nid)})
    short = {f: {"needed": n, "passed": passed.get(f, 0)} for f, n in allow["minimum_passed_by_file"].items() if passed.get(f, 0) < n}
    ran_now = sorted(set(allowed) - set(seen_skips))
    problems = bool(failures or unexpected or infrastructure or bad_xfail or short)
    return {"verdict": "FAIL" if problems else "PASS_WITH_NOT_VERIFIED" if not_verified else "PASS", "tests_in_report": total, "failures_or_errors": failures,
            "unexpected_skips": unexpected, "infrastructure_skips": infrastructure, "xfail_changed": bad_xfail, "files_below_minimum_passes": short,
            "not_verified": not_verified, "allowlisted_now_running": ran_now, "xfails_seen": xfails}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("junit")
    ap.add_argument("--allowlist", default=str(HERE.parent / "tests" / "skip_allowlist.json"))
    ap.add_argument("--report", default="")
    a = ap.parse_args(argv)
    rep = check(Path(a.junit), json.loads(Path(a.allowlist).read_text()))
    if a.report:
        Path(a.report).write_text(json.dumps(rep, indent=1) + "\n")
    print(f"skip guard: {rep['verdict']}; {len(rep['not_verified'])} NOT_VERIFIED (restricted assets), {len(rep['unexpected_skips'])} unexpected, {len(rep['infrastructure_skips'])} infrastructure, "
          f"{len(rep['failures_or_errors'])} failed, {len(rep['files_below_minimum_passes'])} mandatory file(s) below their minimum")
    for k in ("unexpected_skips", "infrastructure_skips", "xfail_changed", "failures_or_errors", "files_below_minimum_passes"):
        for x in rep[k]:
            print(f"  {k}: {x}")
    return 1 if rep["verdict"] == "FAIL" else 0


if __name__ == "__main__":
    sys.exit(main())
