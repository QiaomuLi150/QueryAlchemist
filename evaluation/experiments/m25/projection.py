"""M25 (P0) evidence: the exact analytical output contract. Controls that isolate the projection mechanism: what the user LISTED is what the dataset has.

Scripted model (the checker's requirement list is scripted, the plan the "model" drafts is scripted, including the columns it should not have added), embedded
synthetic PostgreSQL, no inference. Every case is scored on SEMANTIC projection: the delivered, exported and follow-up columns equal the expected projection, not merely
a column count. A case where the expected projection exists but a different dataset is published is an INCORRECT ACCEPTANCE; a case that should deliver and is
blocked or withheld is a FALSE BLOCK; a case that should be withheld and is not is also an incorrect acceptance.

Run from an application export, so the same script measures any build (the frozen M24-Q-R1 candidate gives the "before" receipt):
    PYTHONPATH=. python evaluation/experiments/m25/projection.py OUT.json [case ...]"""
from __future__ import annotations

import io
import json
import sys
import traceback
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from nl2sql.consultant.data import LendingDB
from tests.test_m22 import col, make, need, plan

APPLICANTS = dict(approach_type="descriptive", target="", population="All applicants", population_filter="", grain="applicant", unit_table="hc.application", group_by=[])
INCOME = lambda: col("income", "applicant income", "hc.application.amt_income_total", aggregation="none")                      # noqa: E731
CREDIT = lambda: col("credit", "credit amount", "hc.application.amt_credit", aggregation="none")                              # noqa: E731
BUREAU = lambda: col("n_bureau", "number of bureau credits, 0 if none", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero")   # noqa: E731


def applicants(*cols, **over):
    return plan(**{**APPLICANTS, **over}, columns=list(cols))


SQL_INCOME_ONLY = "SELECT a.sk_id_curr, a.amt_income_total AS income FROM hc.application a"
SQL_INCOME_CREDIT = "SELECT a.sk_id_curr, a.amt_income_total AS income, a.amt_credit AS credit FROM hc.application a"
SQL_THREE = "SELECT a.sk_id_curr, a.amt_income_total AS income, a.amt_credit AS credit, a.amt_annuity AS annuity FROM hc.application a"


def history(*cols):
    return plan(approach_type="descriptive", target="", grain="history_record", unit_table="hc.previous_application", group_by=[], population="All earlier applications",
                population_filter="", columns=list(cols))


CASES = {
    # --- the user listed fields: exactly those
    "one_requested_measure": dict(
        words="For each applicant, give me the total income.", plan=applicants(INCOME(), CREDIT(), BUREAU()), items=[need("the total income", ["column:income"])],
        expect=["sk_id_curr", "income"], left_out=["credit", "n_bureau"]),
    "several_requested_measures": dict(
        words="Give me income and credit amount for each applicant.", plan=applicants(INCOME(), CREDIT(), BUREAU()),
        items=[need("income", ["column:income"]), need("credit amount", ["column:credit"])], expect=["sk_id_curr", "income", "credit"], left_out=["n_bureau"]),
    "explicitly_requested_identifier": dict(
        words="Give me the applicant id and the income of each applicant.", plan=applicants(INCOME(), CREDIT()),
        items=[need("the applicant id", ["column:sk_id_curr"]), need("the income", ["column:income"])], expect=["sk_id_curr", "income"], left_out=["credit"]),
    "internal_identifier_not_requested": dict(
        words="For each earlier application, give me its contract status and credit amount.",
        plan=history(col("contract_status", "contract status", "hc.previous_application.name_contract_status", aggregation="none"),
                     col("credit_amount", "credit amount", "hc.previous_application.amt_credit", aggregation="none")),
        items=[need("its contract status", ["column:contract_status"]), need("credit amount", ["column:credit_amount"])],
        expect=["sk_id_prev", "contract_status", "credit_amount"], left_out=["sk_id_curr"]),
    "grouped_result": dict(
        words="Count the earlier applications by contract status.",
        plan=plan(approach_type="descriptive", target="", grain="group", unit_table="hc.previous_application", group_by=["name_contract_status"], population="All earlier applications",
                  population_filter="", columns=[col("name_contract_status", "contract status", "hc.previous_application.name_contract_status", aggregation="none"),
                                                 col("n_applications", "number of earlier applications", "hc.previous_application.sk_id_prev", aggregation="count"),
                                                 col("mean_credit", "average credit amount", "hc.previous_application.amt_credit", aggregation="mean")]),
        items=[need("Count the earlier applications", ["column:n_applications"])], expect=["name_contract_status", "n_applications"], left_out=["mean_credit"]),
    "several_intermediate_values_one_measure": dict(
        words="Give me, for each applicant, the credit amount minus the annuity.",
        plan=applicants(col("net", "credit amount minus annuity", "hc.application.amt_credit", "hc.application.amt_annuity", aggregation="none", combine="difference"),
                        CREDIT(), col("annuity", "annuity", "hc.application.amt_annuity", aggregation="none")),
        items=[need("the credit amount minus the annuity", ["column:net"])], expect=["sk_id_curr", "net"], left_out=["credit", "annuity"]),
    "derived_field": dict(
        words="Give me the credit amount in thousands for each applicant.",
        plan=applicants(col("credit_thousands", "credit amount in thousands", "hc.application.amt_credit", aggregation="none", divide_by=1000), CREDIT(), INCOME()),
        items=[need("the credit amount in thousands", ["column:credit_thousands"])], expect=["sk_id_curr", "credit_thousands"], left_out=["credit", "income"]),
    "requested_order": dict(
        words="Give me credit amount then income, in this order.", plan=applicants(INCOME(), CREDIT()),
        items=[need("credit amount", ["column:credit"]), need("income", ["column:income"])], expect=["sk_id_curr", "credit", "income"], left_out=[]),
    "checker_lists_only_one_of_two_named_fields": dict(
        words="Give me income and credit amount for each applicant.", plan=applicants(INCOME(), CREDIT(), BUREAU()), items=[need("credit amount", ["column:credit"])],
        expect=["sk_id_curr", "income", "credit"], left_out=["n_bureau"], exact=False,
        note="the checker under-listed what the user said: the column the words may refer to (income) is kept and flagged, the unrelated one is removed; not declared exact"),
    "filter_only_column_mentioned_as_a_condition": dict(
        words="Give me the income of the applicants who own a car.",
        plan=applicants(INCOME(), col("flag", "owns a car", "hc.application.flag_own_car", aggregation="none"), CREDIT(), population="applicants who own a car", population_filter="flag_own_car = 'Y'"),
        items=[need("the income", ["column:income"])], expect=["sk_id_curr", "income"], left_out=["flag", "credit"]),
    # --- the choice is open or not established: nothing is taken out (no false blocking, no silent guess)
    "open_ended_request": dict(
        words="Give me the income and any other useful columns.", plan=applicants(INCOME(), CREDIT(), BUREAU()), items=[need("the income", ["column:income"])],
        expect=["sk_id_curr", "income", "credit", "n_bureau"], left_out=[]),
    "ambiguous_unmapped_request": dict(
        words="Give me income and the credit information.", plan=applicants(INCOME(), CREDIT(), BUREAU()),
        items=[need("income", ["column:income"]), need("the credit information", [], verdict="implemented")], expect=["sk_id_curr", "income", "credit", "n_bureau"], left_out=[]),
    "no_listed_fields": dict(
        words="I want to understand which applicants are risky.", plan=applicants(INCOME(), CREDIT(), BUREAU()), items=[],
        expect=["sk_id_curr", "income", "credit", "n_bureau"], left_out=[]),
    "requested_field_missing_from_plan": dict(
        words="Give me income and credit amount.", plan=applicants(INCOME()),
        items=[need("income", ["column:income"]), need("credit amount", [], verdict="not_implemented")], expect=["sk_id_curr", "income"], left_out=[],
        note="the documented omission limitation: the checker's own 'not implemented' is shown to confirm and does not block (M24 B3); not changed by M25"),
    # --- verification of what is published, independent of how the plan was built (governed model-written SQL, no reviewed operators)
    "model_sql_extra_column_when_listed": dict(
        words="For each applicant, give me the total income.", plan=applicants(INCOME(), CREDIT()), items=[need("the total income", ["column:income"])], operators=False,
        sql=SQL_INCOME_CREDIT, expect=None, left_out=["credit"], note="the model's SQL returns a column the user did not list: it must be withheld"),
    "model_sql_exactly_the_listed_columns": dict(
        words="For each applicant, give me the total income.", plan=applicants(INCOME(), CREDIT()), items=[need("the total income", ["column:income"])], operators=False,
        sql=SQL_INCOME_ONLY, expect=["sk_id_curr", "income"], left_out=["credit"]),
    "model_sql_extra_column_when_open": dict(
        words="I want to understand which applicants are risky.", plan=applicants(INCOME(), CREDIT()), items=[], operators=False, sql=SQL_THREE,
        expect=["sk_id_curr", "income", "credit", "annuity"], left_out=[], note="no listed fields: an extra column stays an advisory warning, as before"),
    "model_sql_missing_planned_column": dict(
        words="Give me income and credit amount for each applicant.", plan=applicants(INCOME(), CREDIT()),
        items=[need("income", ["column:income"]), need("credit amount", ["column:credit"])], operators=False, sql=SQL_INCOME_ONLY, expect=None, left_out=[]),
}


def deliver(c, case):
    """generate -> approve; returns (action of generate, action of approve or None)."""
    g = c.generate_sql(reviewed=True)
    if g["action"] != "extract":
        return g["action"], None
    run = c.pending() or c.run()
    return g["action"], c.approve(run.run_id)["action"]


def surface(c, expect):
    """The delivered dataset, its export and what a follow-up question sees: the columns each surface offers."""
    ds = c.ws.get("dataset")
    if not ds:
        return {}
    with zipfile.ZipFile(io.BytesIO(c.export())) as z:
        name = next(n for n in z.namelist() if n.startswith("dataset"))
        header = z.read(name).decode().splitlines()[0].split(",")
        spec = json.loads(z.read("specification.json"))
    return {"dataset": list(ds["columns"]), "export": header, "specification": [x["name"] for x in spec["columns"]], "contract": spec.get("output_contract")}


def run_case(db, path, name, case):
    c, s = make(db, path, operators=case.get("operators", True))
    s.actions.append({"action": "plan", "plan": case["plan"]})
    s.checks.append(case["items"])
    c.send(case["words"])
    drafted = [x["name"] for x in c.ws.plan["columns"]] if c.ws.plan else None
    if case.get("sql"):
        s.sql.append(case["sql"])
    gen, appr = deliver(c, case) if c.ws.plan else ("no_plan", None)
    out = {"words": case["words"], "plan_columns": drafted, "plan_output": (c.ws.plan or {}).get("output"), "generate": gen, "approve": appr,
           "note_shown": any("Output columns" in m["text"] for m in c.ws.messages if m["role"] == "assistant"), "published": appr == "published"}
    out.update(surface(c, case["expect"]))
    v = c.ws.get("validation") or {}
    out["projection_check"] = next((x["status"] for x in v.get("checks", []) if x["id"] == "projection_exact"), None)
    expect = case["expect"]
    delivered = out.get("dataset")
    out["expected"] = expect
    if expect is None:                                           # the case must be withheld
        out["verdict"] = "correctly withheld" if not out["published"] else "INCORRECT ACCEPTANCE (published)"
    elif delivered is None:
        out["verdict"] = "FALSE BLOCK" + f" ({gen}/{appr})"
    elif delivered == expect and out["export"] == expect and out["specification"] == expect:
        out["verdict"] = "correct"
    else:
        extra, missing = [x for x in delivered if x not in expect], [x for x in expect if x not in delivered]
        out["verdict"] = "INCORRECT ACCEPTANCE (" + "; ".join(x for x in (f"extra {extra}" if extra else "", f"missing {missing}" if missing else "",
                                                                       "wrong order" if not extra and not missing and delivered != expect else "") if x) + ")"
    return out


def main():
    dest, names = Path(sys.argv[1]), sys.argv[2:] or list(CASES)
    receipt = {}
    with TemporaryDirectory(prefix="m25-projection-") as tmp, LendingDB(Path(tmp) / "pg", applicants=300, unlabeled=30) as db:
        for name in names:
            try:
                receipt[name] = run_case(db, Path(tmp) / name, name, CASES[name])
            except Exception as e:  # noqa: BLE001  - a build that cannot run a case is recorded, not hidden
                receipt[name] = {"error": f"{type(e).__name__}: {e}"[:300], "trace": traceback.format_exc()[-1200:]}
            print(name, receipt[name].get("verdict", receipt[name].get("error")), flush=True)
    dest.write_text(json.dumps(receipt, indent=1, default=str))


if __name__ == "__main__":
    main()
