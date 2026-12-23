"""Comparison of analytical approaches, written by the system from a fixed catalogue. The model only chooses which approaches to set side by side. Nothing here says which is
better on the user's data: that has not been measured."""
from __future__ import annotations

# objective, outcome label needed, kind, how it is read, how it is checked, main limitation, when it suits
APPROACHES = {
    "descriptive": ("Summarise what the portfolio or a group looks like", "No", "Descriptive", "Directly: counts, shares and averages",
                    "Reconcile totals with the source; check group sizes", "Shows what is there; does not score individuals or show causes", "You need a factual picture for a decision made by people"),
    "segmentation": ("Group similar applicants or records", "No", "Descriptive", "Through the profile of each group, which needs interpretation",
                     "Check that groups are stable and large enough to act on", "Groups depend on the chosen columns and method; there is no single right answer", "You want to treat different kinds of customers differently and have no outcome to predict"),
    "utilization_analysis": ("Describe how much of the available credit is used", "No", "Descriptive", "Directly, as ratios and their distributions",
                             "Check denominators, zero limits and periods", "A ratio hides the amounts behind it", "The question is about use of credit limits"),
    "payment_behavior": ("Describe how past instalments and balances were paid", "No", "Descriptive", "Directly, as counts and amounts of late or short payments",
                         "Check the windows and what counts as late", "Covers only applicants with history", "The question is about past repayment conduct"),
    "factor_analysis": ("See which factors go together with an outcome", "Yes", "Explanatory association", "Coefficients or group differences, read as associations",
                        "Check stability across folds and confounding", "Association is not cause or effect", "You want to understand what accompanies the outcome, not to score"),
    "classification": ("Estimate for each applicant the chance of a yes/no outcome", "Yes, a yes/no label", "Predictive", "Simple models are readable; flexible ones need explanation tools",
                       "Stratified folds and an untouched hold-out; calibration", "Learns only from applicants with a known outcome; leakage can inflate results", "Each applicant needs a score to rank or screen"),
    "regression": ("Estimate a number for each applicant or record", "Yes, a numeric target", "Predictive", "Depends on the model", "Folds and a hold-out; errors by range",
                   "Sensitive to extreme values", "The quantity itself must be estimated"),
    "forecasting": ("Project a total or rate into future periods", "A dated series", "Predictive over time", "-", "Out-of-time testing",
                    "Not supported: these data have no calendar dates", "Not available on these data"),
    "survival": ("Estimate when an event happens", "Event times", "Predictive over time", "-", "Out-of-time testing",
                 "Not supported: these data have no event times", "Not available on these data"),
}
FIELDS = ("Objective", "Needs outcome labels", "Purpose", "Interpretability", "Validation", "Main limitation", "Suits when")


def render(names: list[str], outcome_available: bool) -> str:
    names = [n for n in dict.fromkeys(names) if n in APPROACHES][:4]
    head = "| | " + " | ".join(n.replace("_", " ").capitalize() for n in names) + " |"
    rows = [head, "|---" * (len(names) + 1) + "|"] + [f"| **{f}** | " + " | ".join(APPROACHES[n][i] for n in names) + " |" for i, f in enumerate(FIELDS)]
    note = "An outcome column is available to you in the catalog." if outcome_available else "No outcome column is available to you, so approaches that need one cannot be used."
    return ("**Comparison of approaches** (general guidance, not measured on your data):\n\n" + "\n".join(rows) +
            f"\n\n{note} Which would serve you better on your data has not been tested.")
