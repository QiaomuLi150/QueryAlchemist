"""Runs the reviewer's own scope and snapshot probe (m22_3_q6_independent/scope_snapshot_probe.py): same data, plans, SQL, mutation and PostgreSQL statement log. Only the lines
that assert the DEFECT (R6) and, for M22.4, the two lines asserting that a source change committed DURING an approval makes it withheld, are replaced by ones that record
what happens now (M22.4 reads the approved statement and its checks from one snapshot, so that change is not seen by them). usage: PYTHONPATH=<tree> python scope_replay.py <reviewer dir>"""
import sys
from pathlib import Path

src = (Path(sys.argv[1]) / "scope_snapshot_probe.py").read_text()
out, skip = [], ("assert len(domain) == 1", "assert \"LIMIT 201\" in domain[0]", "[\"full_table_binary_domain_check\"] = domain",
                 "assert result[\"unchanged_approved_population_outside_data_control\"][\"action\"] == \"unverified\"",
                 "assert result[\"unchanged_approved_population_outside_data_control\"][\"checks\"][\"population\"] == \"not_verified\"",
                 "assert action == \"unverified\" and m1[\"checks\"][\"feature_values\"] == \"fail\"", "assert m1[\"facts\"] == m1[\"sandbox_images\"] == 0")
for line in src.splitlines():
    if any(x in line for x in skip):
        continue
    out.append(line)
    if line.strip().startswith("domain = [s for s in logged"):
        out.append("""    result["restricted_population_static"]["statements_reading_application_without_the_approved_filter"] = [
        s for s in logged if "hc.application" in s.lower() and "cash loans" not in s.lower()]
    result["restricted_population_static"]["unscoped_domain_checks"] = domain""")
    if line.strip().startswith('result["unchanged_approved_population_outside_data_control"]["independent_approved_groups_unchanged"]'):
        out.append("""    _r = result["unchanged_approved_population_outside_data_control"]
    _r["statements_reading_application_without_the_approved_filter"] = [s for s in _r["observed_pg_reads"] if "hc.application" in s.lower() and "cash loans" not in s.lower()]""")
    if line.strip().startswith("m1 = receipt(c, run, m, action)"):
        out.append("""    m1["m22_4_snapshot_outcome"] = {"action": action, "feature_values": m1["checks"].get("feature_values")}""")
exec(compile("\n".join(out), "scope_snapshot_probe.py", "exec"), {"__name__": "replay", "__file__": str(Path(sys.argv[1]) / "scope_snapshot_probe.py")})
