"""A scripted stand-in for the language model, for the offline demonstration and the application tests. It is NOT a model: it recognises a few phrases and answers with fixed,
catalogue-valid decisions so that the whole workflow (retrieval, recommendation, specification, governed SQL, approval, verification, export, guidance, reuse) can be shown without an
inference server. Set NL2SQL_LLM_URL to use a real model instead (the same prompts and schemas apply)."""
from __future__ import annotations

import json
import re

SPEC = {
    "title": "Delinquency flag per credit account", "objective": "early delinquency risk on credit accounts", "population": "all credit accounts",
    "grain": "one row per credit account", "grain_key": ["credit.credit_tradelines.tradeline_id"],
    "target": {"description": "the account has a delinquency event", "source": "collections.delinquency_events.delinquency_id"},
    "features": [{"name": "credit_limit", "definition": "the account's credit limit", "sources": ["credit.credit_tradelines.credit_limit"]},
                 {"name": "max_days_past_due", "definition": "the most days past due on any delinquency event of the account", "sources": ["collections.delinquency_events.days_past_due"]}],
    "filters": [], "time_constraints": [], "tables": []}
SQL = ("SELECT t.tradeline_id, t.credit_limit, COALESCE(d.max_days_past_due, 0) AS max_days_past_due, (d.tradeline_id IS NOT NULL) AS has_delinquency "
       "FROM credit.credit_tradelines t LEFT JOIN (SELECT tradeline_id, MAX(days_past_due) AS max_days_past_due FROM collections.delinquency_events GROUP BY tradeline_id) d "
       "ON d.tradeline_id = t.tradeline_id")
_EMPTY = {"queries": [], "tables": []}


def _d(action, message="", **kw):
    return {"action": action, "message": message, "retrieve": kw.get("retrieve", _EMPTY), "approaches": kw.get("approaches", []), "spec": kw.get("spec"), "lookup_question": kw.get("lookup", "")}


class DemoModel:
    label = "scripted demo model (not a language model)"

    def __call__(self, messages, schema=None):
        system, user = messages[0]["content"], messages[-1]["content"]
        if system.startswith("You write ONE"):
            return json.dumps({"sql": SQL, "notes": "left join so every account is kept; delinquency events are aggregated per account first so the account grain is not multiplied"})
        if system.startswith("You advise"):
            return json.dumps({"guidance": [{"topic": "Target", "text": "Define delinquency on a window that ends before the features are observed; this dataset has no observation dates, so it cannot show that yet."},
                                            {"topic": "Missing values", "text": "Accounts with no delinquency event have max_days_past_due 0 by construction, not by observation."}],
                               "limitations": ["no outcome window", "one snapshot of the catalogue"]})
        said = user.rsplit("ANALYST:", 1)[-1].lower()
        tables = re.findall(r"^TABLE ([a-z_]+\.[a-z_]+)", user, re.M)
        if re.search(r"\b(recommend|approach|what can|options)\b", said):
            return json.dumps(_d("recommend", "Two directions the retrieved tables can support.", approaches=[
                {"name": "Account-level delinquency risk", "rationale": "past-due history and limits per credit account", "features": ["credit limit", "worst days past due"],
                 "tables": [t for t in ("credit.credit_tradelines", "collections.delinquency_events") if t in tables] or tables[:2]},
                {"name": "Utilisation behaviour", "rationale": "how much of the limit is used over time", "features": ["utilization ratio"],
                 "tables": [t for t in ("credit.credit_tradelines", "payments.utilization_snapshots") if t in tables] or tables[:2]}]))
        if re.search(r"\b(extract|build it|go ahead)\b", said):
            return json.dumps(_d("extract", "Building the dataset."))
        if re.search(r"\b(guide|guidance|advice|watch out)\b", said):
            return json.dumps(_d("guide"))
        if re.search(r"\b(spec|specification|dataset)\b", said):
            return json.dumps(_d("specify", "A first specification from what I found.", spec=SPEC))
        return json.dumps(_d("reply", "I can recommend approaches, write a specification, build the dataset, or advise on modelling it. Try: 'recommend approaches for delinquency risk'."))
