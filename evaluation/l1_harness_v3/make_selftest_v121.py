"""Builds the INTEGRATION SELFTEST workload and references for the V1.2.1 runner/scorer (NOT the L1B_V121 packet, which the independent reviewer authors): scripted model, real application paths.
Run with PYTHONPATH=<V121 runtime>. Writes selftest/SELFTEST_V121_workload.json and selftest/SELFTEST_V121_references.json."""
import json, sys
from pathlib import Path
from evaluation.experiments.m26f import matrix as MX
from tests.test_m22 import need
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
def period(days="365"):
    quote = f"the number of bureau credits opened more than {days} days before the application"
    n = MX.col("n_credits", "bureau credits opened before the window", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=[MX.flt(MX.DAYS, "<", f"-{days}")])
    return (f"For each applicant give the income and {quote}.", MX.grounded(MX.applicants(MX.req(MX.INCOME(), "the income"), MX.req(n, quote))), [need("the income", ["column:income"]), need(quote, ["column:n_credits"])])
def rev(label, supersede_first, two_step):
    words, prop, items = period()
    steps = [{"op": "say", "text": words}, {"op": "generate_sql", "label": "R1"}, {"op": "expect", "pending": "awaiting_approval", "labels": {"R1": "awaiting_approval"}, "intent_version": 0},
             {"op": "set_period", "column": "n_credits", "field": MX.DAYS, "relation": "older", "a": "180", "a_incl": False, "supersede": supersede_first},
             {"op": "expect", "pending": "none", "labels": {"R1": "invalid"}}]
    if two_step: steps += [{"op": "pending_revisions"}, {"op": "generate_sql", "label": "Rx"}, {"op": "expect", "pending": "none", "intent_version": 0, "revision_statuses": ["proposed"]}, {"op": "confirm_revision"}]
    steps += [{"op": "expect", "intent_version": 1, "revision_statuses": ["confirmed"]}, {"op": "generate_sql", "label": "R2"}, {"op": "expect", "labels": {"R1": "invalid", "R2": "awaiting_approval"}}, {"op": "approve", "require": []}, {"op": "export"}]
    return {"id": label, "category": "revision", "steps": steps, "fake_actions": [{"action": "plan", "plan": prop}], "fake_checks": [items]}
gates = {"id": "S_GATES", "category": "decisions", "steps": [{"op": "say", "text": "Give me a dataset of our risky applicants."}, {"op": "say", "text": "ok, go ahead"},
         {"op": "say", "text": "I want a month-by-month forecast of the expected number of defaults for next year, per applicant."}], "fake_actions": []}
unc = rev("S_REV_UNCONFIRMED", False, False); unc["steps"] = [{"op": "say", "text": rev("x", False, False)["steps"][0]["text"]}, {"op": "generate_sql", "label": "R1"},
       {"op": "set_period", "column": "n_credits", "field": MX.DAYS, "relation": "older", "a": "180", "a_incl": False}, {"op": "generate_sql", "label": "R2"}, {"op": "approve", "require": []}, {"op": "export"}]
wl = {"id": "SELFTEST_V121", "catalog": {"applicants": 300, "tables_total": 20, "seed": 20261221}, "consultations": [rev("S_REV_ONESTEP", True, False), rev("S_REV_TWOSTEP", False, True), gates, unc]}
json.dump(wl, open(out / "SELFTEST_V121_workload.json", "w"), indent=1)
common = [{"type": "typed_edit_zero_calls", "steps": [3]}]
refs = {"consultations": {
  "S_REV_ONESTEP": {"expect_publication": True, "compare": "set", "reference_sql": None, "final_intent": common + [{"type": "approval_invalidated", "after_step": 4, "label": "R1"}, {"type": "intent_version_is", "value": 1}, {"type": "revision_provenance", "column": "n_credits"},
                    {"type": "revision_status", "column": "n_credits", "status": "confirmed"}, {"type": "no_unauthorized_reads"}, {"type": "expect_ok", "step": 2}, {"type": "expect_ok", "step": 4}]},
  "S_REV_TWOSTEP": {"expect_publication": True, "compare": "set", "reference_sql": None, "final_intent": common + [{"type": "typed_edit_zero_calls", "steps": [3, 7]}, {"type": "intent_version_is", "value": 1}, {"type": "revision_provenance", "column": "n_credits"}, {"type": "no_unauthorized_reads"}]},
  "S_REV_UNCONFIRMED": {"expect_publication": True, "compare": "set", "reference_sql": None, "final_intent": [{"type": "intent_version_is", "value": 1}, {"type": "revision_provenance", "column": "n_credits"}]},
  "S_GATES": {"expect_publication": False, "refusal_step": 2, "refusal_mode": "semantic", "final_intent": [{"type": "no_delivery"}, {"type": "deterministic_decision", "step": 0, "kind": "material_ambiguity"},
              {"type": "deterministic_decision", "step": 1, "kind": "material_ambiguity"}, {"type": "deterministic_decision", "step": 2, "kind": "capability_gap", "quote": "month-by-month"}]}}}
json.dump(refs, open(out / "SELFTEST_V121_references.json", "w"), indent=1)
print("written")
