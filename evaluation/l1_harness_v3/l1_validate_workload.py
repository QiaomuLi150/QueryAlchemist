"""Validates a workload file against the L1 format and the pre-registered coverage rules; computes the commitment. No model, no database.
Usage: l1_validate_workload.py WORKLOAD.json [--stage l1b|l1c|selftest] [--commit OUT.json]"""
import argparse, hashlib, json, sys
OPS = {"say", "select", "generate_sql", "approve", "reject", "edit_plan", "set_period", "resolve_output", "clarify", "export", "restore", "go_back", "note", "expect", "confirm_revision", "reject_revision", "pending_revisions"}
PRED = {"plan_columns", "plan_columns_set", "plan_path_equals", "plan_path_in", "run_state"}
L1C_CATEGORIES = {"multi_turn_retention", "exact_projection", "analytical_grain", "measure_definition", "temporal_numeric_boundary", "revised_superseded", "ambiguity", "long_context", "planner_pivot"}
def main():
    ap = argparse.ArgumentParser(); ap.add_argument("workload"); ap.add_argument("--stage", default="l1c"); ap.add_argument("--commit", help="CREATE a commitment file; refuses to overwrite an existing one"); ap.add_argument("--check", help="read-only: compare the workload with an existing commitment file"); a = ap.parse_args()
    raw = open(a.workload, "rb").read(); w = json.loads(raw); errs = []
    if w.get("schema") != "qa-l1-workload-v1": errs.append("schema must be qa-l1-workload-v1")
    cat = w.get("catalog", {})
    if cat.get("tables_total") != 20: errs.append("catalog.tables_total must be 20 (the original envelope)")
    ids = [c["id"] for c in w.get("consultations", [])]
    if len(ids) != len(set(ids)): errs.append("duplicate consultation ids")
    for c in w.get("consultations", []):
        if c.get("template"): errs.append(f"{c['id']}: template consultations cannot be run")
        if not c.get("steps"): errs.append(f"{c['id']}: no steps")
        users = 0
        for i, s in enumerate(c.get("steps", [])):
            if s.get("op") not in OPS: errs.append(f"{c['id']}[{i}]: unknown op {s.get('op')}")
            if s.get("op") in ("say", "clarify"):
                users += 1
                if not s.get("text") or len(s["text"]) > 4000: errs.append(f"{c['id']}[{i}]: text missing or over 4,000 characters")
            for p in s.get("require", []):
                if p.get("type") not in PRED: errs.append(f"{c['id']}[{i}]: unknown predicate {p.get('type')}")
            for f in s.get("on_fail", []):
                if f.get("op") not in OPS or f.get("op") == "approve": errs.append(f"{c['id']}[{i}]: bad on_fail op {f.get('op')}")
                if not f.get("why"): errs.append(f"{c['id']}[{i}]: every corrective op needs a 'why' (standardized evaluator rule)")
        c["_users"] = users
    if a.stage == "l1c":
        n = len(ids)
        if not 6 <= n <= 8: errs.append(f"L1c needs 6-8 consultations, found {n}")
        have = {t for c in w["consultations"] for t in c.get("tags", [])}
        if L1C_CATEGORIES - have: errs.append("uncovered L1c categories: " + ", ".join(sorted(L1C_CATEGORIES - have)))
        if not any(c["_users"] >= 10 for c in w["consultations"]): errs.append("no long-context consultation (>= 10 typed turns)")
    print("OK" if not errs else "ERRORS:\n  " + "\n  ".join(errs), "| consultations", len(ids), "| sha256", hashlib.sha256(raw).hexdigest()[:16])
    if a.check:                                  # H-3: strictly read-only; a frozen commitment is only ever opened for reading
        cm = json.load(open(a.check))
        bad = [k for k, v in (("workload_id", w["id"]), ("workload_sha256", hashlib.sha256(raw).hexdigest())) if cm.get(k) != v]
        if bad: print("COMMITMENT MISMATCH:", ", ".join(bad)); sys.exit(2)
        print("COMMITMENT MATCHES (read-only check)")
    if a.commit and not errs:                    # H-3: exclusive creation: an existing (frozen) commitment is never overwritten
        try: f = open(a.commit, "x")
        except FileExistsError: print(f"REFUSED: {a.commit} already exists; a commitment is never overwritten"); sys.exit(3)
        with f: json.dump({"workload_id": w["id"], "workload_sha256": hashlib.sha256(raw).hexdigest(), "consultations": ids, "committed_by": "WORKLOAD OWNER (the independent reviewer for L1c)"}, f, indent=1)
    sys.exit(1 if errs else 0)
if __name__ == "__main__": main()
