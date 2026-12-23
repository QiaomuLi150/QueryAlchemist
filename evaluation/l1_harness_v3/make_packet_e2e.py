"""Derives (does NOT modify) a scripted copy of the independent reviewer's frozen L1B_V121 workload and runs it offline through THIS runner and scorer: the model is scripted (including the disclosed J1 failure:
the planner labelling "leave out gender" as the outcome, and the requirement checker mapping it to sk_id_curr), everything else is the real application on the 20-table catalog.
Run with PYTHONPATH=<V121 runtime>. Usage: make_packet_e2e.py PACKET_DIR OUT_DIR"""
import copy, json, re, sys
from pathlib import Path
from tests.test_m22 import col, plan, need
PKT, OUT = Path(sys.argv[1]), Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
w = json.load(open(PKT / "L1B_V121_workload.json"))
def say0(cid): return next(s["text"] for c in w["consultations"] if c["id"] == cid for s in c["steps"] if s["op"] == "say")
def sentences(t): return [x.strip() for x in re.split(r"(?<=[.])\s+", t) if x.strip()]
def basis(c, quote): return {**c, "basis": {"kind": "requested", "quote": quote}}
# J1
t1 = say0("J1"); s1 = sentences(t1); q_gender = next(x for x in s1 if "gender" in x.lower()); q_age = next(x for x in s1 if x.startswith("age_years")); q_inc = next(x for x in s1 if x.startswith("income")); q_n = next(x for x in s1 if x.startswith("n_bureau_credits"))
j1 = plan(population="applicants with a known repayment outcome", population_filter="target IS NOT NULL", include_unknown_outcomes=False, columns=[
    basis(col("age_years", "age in whole years", "hc.application.days_birth", aggregation="none", divide_by=365.0, rounding="down"), q_age),
    basis(col("income", "total income", "hc.application.amt_income_total", aggregation="none"), q_inc),
    basis(col("n_bureau_credits", "number of bureau credits, 0 if none", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero"), q_n)])
j1.update(output_scope="listed", unmet=[], excluded=[{"what": "outcome", "quote": "leave out gender", "column": ""}])            # the disclosed failure: wrong label
items1 = [need(q_age, ["column:age_years"]), need(q_inc, ["column:income"]), need(q_n, ["column:n_bureau_credits"]), need(q_gender, ["column:sk_id_curr"], verdict="unsupported")]
FSQL = "SELECT count(*) AS total_rows, count(*) FILTER (WHERE n_bureau_credits = 0) AS no_bureau FROM dataset"
# J2
t2 = say0("J2"); s2 = sentences(t2); q_n2 = next(x for x in s2 if x.startswith("n_old_credits")); q_a2 = next(x for x in s2 if x.startswith("active_credit_total"))
f = lambda: {"column": "hc.bureau.days_credit", "op": "<", "values": ["-365"]}
j2 = plan(population="applicants with a known repayment outcome", population_filter="target IS NOT NULL", include_unknown_outcomes=False, columns=[
    basis(col("n_old_credits", "bureau credits opened more than 365 days before", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=[f()]), q_n2),
    basis(col("active_credit_total", "sum of amt_credit_sum of those still Active", "hc.bureau.amt_credit_sum", aggregation="sum", when_no_rows="zero", filters=[f(), {"column": "hc.bureau.credit_active", "op": "=", "values": ["Active"]}]), q_a2)])
j2.update(output_scope="listed", unmet=[], excluded=[])
items2 = [need(q_n2, ["column:n_old_credits"]), need(q_a2, ["column:active_credit_total"])]
d = copy.deepcopy(w)
for c in d["consultations"]:
    if c["id"] == "J1": c["fake_actions"] = [{"action": "plan", "reply": "x", "plan": j1}, {"action": "question", "scope": "dataset", "question": "How many rows are there and how many have no bureau records?"}]; c["fake_checks"] = [items1]; c["fake_dataset_sql"] = [FSQL]
    if c["id"] == "J2": c["fake_actions"] = [{"action": "plan", "reply": "x", "plan": j2}]; c["fake_checks"] = [items2]
json.dump(d, open(OUT / "L1B_V121_workload_SCRIPTED.json", "w"), indent=1); print("written", len(d["consultations"]))
