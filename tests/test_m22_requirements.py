"""P2: requirements in the user's words. Pure rules first, then through the consultation (real PostgreSQL, scripted model)."""
import pytest

from nl2sql.consultant import consultant as C
from nl2sql.consultant import requirements as R
from nl2sql.consultant.service import Consultation, default_engine
from nl2sql.consultant.workspace import Workspace, _core
from nl2sql.qa.session import AWAITING
from tests.test_m22 import GOOD_SQL, Script, changes, col, db, make, need, plan  # noqa: F401  (db is a fixture)

PLAN = {"grain": "applicant", "unit_table": "hc.application", "group_by": [], "population": "All applicants", "population_filter": "",
        "target": "hc.application.target", "columns": [col("ext_source_1", "score 1", "hc.application.ext_source_1"),
                                                       col("ext_source_2", "score 2", "hc.application.ext_source_2")]}
SAID = {0: "Give me score 1 and score 2 with the outcome, for everyone.", 2: "Actually drop score 2, I don't need it."}


def start(**over):
    items = [need("score 1", ["column:ext_source_1"]), need("score 2", ["column:ext_source_2"]), need("with the outcome", ["outcome"], kind="outcome")]
    return R.reconcile([], items, {0: SAID[0]}, {**PLAN, **over})


def by_quote(items):
    return {r["quote"]: r for r in items}


# ------------------------------------------------------------------ deterministic rules
def test_requirements_keep_the_users_words_and_where_they_came_from():
    items = start()
    assert [(r["quote"], r["message"], r["status"]) for r in items] == [("score 1", 0, "resolved"), ("score 2", 0, "resolved"), ("with the outcome", 0, "resolved")]


@pytest.mark.parametrize("invented", ["score 3", "only women please", "outcome for cash loans", "the"])
def test_a_quotation_the_user_never_wrote_is_discarded(invented):
    assert R.reconcile([], [need(invented, ["column:ext_source_1"])], {0: SAID[0]}, PLAN) == []


def test_a_wrong_message_number_is_corrected_not_trusted():
    items = R.reconcile([], [need("drop score 2", verdict="implemented", elements=["rows"], message=0)], SAID, PLAN)
    assert items[0]["message"] == 2


@pytest.mark.parametrize("named", [["column:ext_source_3"], [], ["column:ext_source_1", "column:ghost"], ["somewhere"]])
def test_implemented_needs_parts_the_plan_really_has(named):
    """M24: an "implemented" verdict naming no real part is not accepted, and not established either: it is shown to confirm."""
    items = R.reconcile([], [need("score 1", named)], {0: SAID[0]}, PLAN)
    assert items[0]["status"] == "to_confirm" and "named no part of the plan" in items[0]["plan_does"]


def test_an_outcome_cannot_be_implemented_without_an_outcome_column():
    items = R.reconcile([], [need("with the outcome", ["who"], kind="outcome")], {0: SAID[0]}, {**PLAN, "target": ""})
    assert items[0]["status"] == "unresolved"


def test_a_requirement_cannot_disappear_because_the_checker_leaves_it_out():
    items = start()
    gone = {**PLAN, "columns": PLAN["columns"][:1], "target": ""}                # score 2 and the outcome removed from the plan
    after = by_quote(R.reconcile(items, [need("score 1", ["column:ext_source_1"], id="r1")], {0: SAID[0]}, gone))
    assert len(after) == 3 and after["score 1"]["status"] == "resolved"
    assert after["score 2"]["status"] == after["with the outcome"]["status"] == "unresolved"
    assert [r["quote"] for r in R.open_mandatory(list(after.values()))] == ["score 2", "with the outcome"]


def test_a_changed_definition_must_be_checked_again():
    items = start()
    changed = {**PLAN, "columns": [PLAN["columns"][0], col("ext_source_2", "score 2 rescaled to 0-100", "hc.application.ext_source_2")]}
    after = by_quote(R.reconcile(items, [], {0: SAID[0]}, changed))
    assert after["score 2"]["status"] == "to_confirm" and after["score 1"]["status"] == "resolved"     # M24: changed (not removed): to confirm
    removed = by_quote(R.reconcile(items, [], {0: SAID[0]}, {**PLAN, "columns": PLAN["columns"][:1]}))
    assert removed["score 2"]["status"] == "unresolved" and "removed" in removed["score 2"]["plan_does"]   # removed: established


def test_the_user_can_withdraw_a_requirement_in_their_own_later_words():
    items = start()
    gone = {**PLAN, "columns": PLAN["columns"][:1]}
    after = by_quote(R.reconcile(items, [need("score 2", id="r2", state="withdrawn", ended_by="drop score 2", verdict="not_implemented")], SAID, gone))
    assert after["score 2"]["status"] == "withdrawn" and R.open_mandatory(list(after.values())) == []


@pytest.mark.parametrize("ended_by", ["", "forget the second one", "score 2"])     # nothing, invented, or the original request itself
def test_a_requirement_is_not_withdrawn_without_the_users_later_words(ended_by):
    items = start()
    said = {0: SAID[0], 2: "Looks fine."}
    after = by_quote(R.reconcile(items, [need("score 2", id="r2", state="withdrawn", ended_by=ended_by)], said, {**PLAN, "columns": PLAN["columns"][:1]}))
    assert after["score 2"]["state"] == "active" and after["score 2"]["status"] == "unresolved"


def test_restating_adds_nothing_new():
    items = start()
    again = R.reconcile(items, [need("score 1", ["column:ext_source_1"])], {0: SAID[0], 4: "remember, score 1"}, PLAN)
    assert len(again) == 3


def test_only_mandatory_requirements_keep_a_plan_incomplete():
    gone = {**PLAN, "columns": PLAN["columns"][:1], "target": ""}
    first = R.reconcile([], [need("score 1", ["column:ext_source_1"], mandatory=False), need("score 2", ["column:ext_source_2"])], {0: SAID[0]}, PLAN)
    items = R.reconcile(first, [], {0: SAID[0]}, {**gone, "columns": []})         # both parts removed: established for both
    assert [r["quote"] for r in R.open_mandatory(items)] == ["score 2"]
    judged = R.reconcile([], [need("score 1", verdict="unsupported", mandatory=False), need("score 2", verdict="conflicting")], {0: SAID[0]}, PLAN)
    assert R.open_mandatory(judged) == [] and [r["quote"] for r in R.to_confirm(judged)] == ["score 1", "score 2"]      # M24: the checker's judgement


def test_the_summary_and_the_words_for_the_sql_engine():
    items = R.reconcile([], [need("score 1", ["column:ext_source_1"]), need("score 2", verdict="unsupported")], {0: SAID[0]}, PLAN)
    shown = R.summary(items)
    assert '"score 1" → implemented' in shown and '"score 2" → **please confirm**: the automatic check thinks this data cannot do this' in shown   # M24
    met, _, left_out = R.for_sql(items).partition("NOT part of this dataset")
    assert '"score 1"' in met and "score 2" not in met and '"score 2"' in left_out
    traced = R.with_sql_evidence(items, {"ext_source_1": ["hc.application.ext_source_1"]})
    assert traced[0]["sql_evidence"] == "ext_source_1 is computed from hc.application.ext_source_1"


# ------------------------------------------------------------------ through the consultation
ASK = "predict repayment trouble for cash loans, with their income and the loan amount"
INCOME = need("with their income", ["column:amt_income_total"])
AMOUNT_MISSING = need("the loan amount", verdict="not_implemented", plan_does="there is no loan amount column")
WITH_AMOUNT = {"action": "revise", "reply": "x", "changes": changes(add_columns=[col("amt_credit", "loan amount", "hc.application.amt_credit")])}
SQL_WITH_AMOUNT = GOOD_SQL.replace("a.amt_income_total, ", "a.amt_income_total, a.amt_credit, ")


def consult(db, tmp_path, *actions, checks=()):
    c, s = make(db, tmp_path)
    s.actions += [{"action": "plan", "reply": "here", "plan": plan()}, *actions]
    s.checks += list(checks)
    c.send(ASK)
    return c, s


def amount(status="implemented", id="r2"):
    return need("the loan amount", ["column:amt_credit"] if status == "implemented" else [], verdict=status, id=id)


# M24 (B3): the open item of these tests is ESTABLISHED (the user stated 90 days; the plan states no period anywhere), and the correction is the user's request
# (fix(): one revise call, one check). Before M24 the open item came from the checker's verdict and the correction ran automatically.
PERIOD_ASK = "predict repayment trouble for cash loans, with their income and the bureau credits of the last 90 days"
PERIOD = "the bureau credits of the last 90 days"
DAYS_90 = [{"column": "hc.bureau.days_credit", "op": ">=", "values": ["-90"]}, {"column": "hc.bureau.days_credit", "op": "<=", "values": ["-1"]}]
PERIOD_BIND = [{"column": "bureau_credits", "field": "window_days", "value": "90", "condition_column": "", "op": ""}]


def period(status="implemented", id="new"):
    return need(PERIOD, ["column:bureau_credits"], verdict=status, id=id) | {"binds": PERIOD_BIND}


WITH_PERIOD = {"action": "revise", "reply": "x", "changes": changes(change_columns=[col("bureau_credits", "number of bureau credits of the last 90 days, 0 if none",
                                                                                      "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=DAYS_90)])}


def blocked(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    s.checks.append([INCOME, period()])
    c.send(PERIOD_ASK)
    return c, s


def test_an_open_requirement_is_fixed_once_on_request_and_the_user_is_told(db, tmp_path):
    c, s = blocked(db, tmp_path)
    assert c.incomplete() and not any(t["purpose"] in ("correct", "fix") for t in c.trace)          # no automatic correction
    s.actions.append(WITH_PERIOD)
    s.checks.append([need("with their income", ["column:amt_income_total"], id="r1"), period(id="r2")])
    assert c.fix()["action"] == "fixed"
    assert c.ws.plan["columns"][1]["filters"] == DAYS_90 and not c.incomplete()
    assert "I revised the plan for the open items" in c.ws.messages[-1]["text"] and f'"{PERIOD}" → implemented' in c.ws.messages[-1]["text"]


def test_a_correction_that_breaks_a_met_requirement_is_discarded(db, tmp_path):
    c, s = blocked(db, tmp_path)
    swap = {"action": "revise", "reply": "x", "changes": changes(change_columns=WITH_PERIOD["changes"]["change_columns"], remove_columns=["amt_income_total"])}
    s.actions.append(swap)
    s.checks.append([need("with their income", id="r1", verdict="not_implemented"), period(id="r2")])
    assert c.fix()["action"] == "not_fixed"
    names = [x["name"] for x in c.ws.plan["columns"]]
    assert "amt_income_total" in names and c.ws.plan["columns"][1].get("filters") == []
    assert c.incomplete()


def test_sql_is_withheld_while_a_mandatory_requirement_is_open(db, tmp_path):
    c, s = blocked(db, tmp_path)
    assert "**This plan is not complete yet.**" in c.ws.messages[-1]["text"] and "**not implemented**" in c.ws.messages[-1]["text"]
    calls = len(s.seen)
    assert c.generate_sql()["action"] == "incomplete" and len(s.seen) == calls                       # no correction at build time
    assert c.run() is None and len(c.blocks) == 1 and "I have not written the SQL" in c.ws.messages[-1]["text"]


def test_a_partial_plan_is_accepted_explicitly_and_only_for_that_version(db, tmp_path):
    c, s = blocked(db, tmp_path)
    s.sql.append(GOOD_SQL)
    assert c.accept_partial()["action"] == "extract"
    run = c.run()
    assert run.state == AWAITING and c.ws.get("sql")["left_out"] == [PERIOD]
    assert any("does **not** include" in m["text"] for m in c.ws.messages)
    version = c.ws.requirements["accepted"]["version"]
    # a later revision: the pending approval and the acceptance no longer apply
    s.actions += [{"action": "revise", "reply": "x", "changes": changes(population="Cash loan applicants who own a car",
                                                                        population_filter="name_contract_type = 'Cash loans' AND flag_own_car = 'Y'")}]
    s.checks.append([need("with their income", ["column:amt_income_total"], id="r1"), period(id="r2")])
    c.send("only car owners")
    assert run.state != AWAITING and c.ws.version > version
    assert c.generate_sql()["action"] == "incomplete"
    assert c.approve(run.run_id)["action"] == "stale"


def test_nothing_to_accept_when_the_plan_is_complete(db, tmp_path):
    c, s = consult(db, tmp_path, checks=[[INCOME]])
    assert c.accept_partial()["action"] == "nothing_to_accept"


def test_the_user_can_drop_the_open_requirement_and_build(db, tmp_path):
    c, s = blocked(db, tmp_path)
    s.actions.append({"action": "reply", "reply": "Fine, without it."})
    c.send("never mind the period")
    s.checks.append([need("with their income", ["column:amt_income_total"], id="r1"),
                     period(id="r2") | {"state": "withdrawn", "ended_by": "never mind the period"}])
    s.sql.append(GOOD_SQL)
    assert c.generate_sql()["action"] == "extract" and c.run().state == AWAITING and not c.blocks


def test_a_change_that_never_reached_the_plan_is_caught_at_build(db, tmp_path):
    """M22.1 T10: the user asked for something, it was treated as something else, and the plan stayed as it was. M24: caught at build when it is established
    (the stated period is nowhere in the plan); the user then asks for the fix."""
    c, s = make(db, tmp_path)
    s.actions += [{"action": "plan", "reply": "here", "plan": plan()}, {"action": "reply", "reply": "Sure."}]
    s.checks.append([INCOME])
    c.send(ASK + ", and any other useful columns")          # M25: an open request keeps the consultant's columns (a listed one would remove the unrequested bureau_credits first)
    c.send("and count only the bureau credits of the last 90 days")
    q = "count only the bureau credits of the last 90 days"
    s.checks += [[need("with their income", ["column:amt_income_total"], id="r1"), need(q, ["column:bureau_credits"]) | {"binds": PERIOD_BIND}],
                 [need("with their income", ["column:amt_income_total"], id="r1"), need(q, ["column:bureau_credits"], id="r2") | {"binds": PERIOD_BIND}]]
    assert c.generate_sql()["action"] == "incomplete"
    s.actions.append(WITH_PERIOD)
    assert c.fix()["action"] == "fixed"
    s.sql.append(GOOD_SQL)
    assert c.generate_sql()["action"] == "extract" and c.run().state == AWAITING


def test_restating_what_the_plan_does_is_acknowledged_and_changes_nothing(db, tmp_path):
    c, s = consult(db, tmp_path, checks=[[INCOME]])
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    c.approve(c.run().run_id)
    data, version = c.ws.get("dataset"), c.ws.version
    s.actions.append({"action": "revise", "reply": "Updated.", "changes": changes()})
    s.checks.append([need("with their income", ["column:amt_income_total"], id="r1"), need("keep the income in", ["column:amt_income_total"])])
    assert c.send("keep the income in")["action"] == "revise"
    assert "already in the plan" in c.ws.messages[-1]["text"] and c.ws.version == version and c.ws.get("dataset") is data


def test_an_explicit_request_beats_the_known_outcome_default(db, tmp_path):
    c, s = consult(db, tmp_path, checks=[[INCOME]])
    assert "target IS NOT NULL" in c.ws.plan["population_filter"]
    s.actions.append({"action": "revise", "reply": "x", "changes": changes(include_unknown_outcomes=True)})
    c.send("include everyone, outcome known or not")
    p = c.ws.plan
    assert "target" not in p["population_filter"].lower() and p["approach_type"] == "descriptive" and p["target"] == "hc.application.target"


def test_the_default_still_applies_without_that_request(db, tmp_path):
    c, _ = consult(db, tmp_path, checks=[[INCOME]])
    assert "target IS NOT NULL" in c.ws.plan["population_filter"] and c.ws.plan["include_unknown_outcomes"] is False


def test_the_sql_engine_receives_the_users_words(db, tmp_path):
    c, s = consult(db, tmp_path, checks=[[INCOME]])
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    sent = " ".join(m["content"] for msgs in s.seen for m in msgs if "THE USER'S OWN WORDS" in m["content"])
    assert '- "with their income"' in sent


def test_the_list_is_kept_across_a_restart_and_reset_for_a_new_objective(db, tmp_path):
    c, s = consult(db, tmp_path, checks=[[INCOME]])
    path = c.ws.save(tmp_path / "s")
    s2 = Script()
    again = Consultation(default_engine(db.reader_dsn, s2), workspace=Workspace.restore(path))
    assert [r["quote"] for r in again.ws.requirements["items"]] == ["with their income"]
    s.actions.append({"action": "recommend", "objective": "segment our customers", "objective_changed": True, "reply": "ok", "recommended": 0, "question": "",
                      "options": [{"title": "Segments", "approach_type": "segmentation", "feasibility": "feasible", "what_you_get": "x",
                                   "columns": ["hc.application.amt_income_total"], "needs_outcome": False, "limitations": []}]})
    c.send("forget that, I want to segment our customers")
    assert c.ws.requirements["items"] == []


def test_going_back_restores_the_requirements_of_that_version(db, tmp_path):
    c, s = consult(db, tmp_path, checks=[[INCOME]])
    first = c.ws.version
    s.actions.append(WITH_AMOUNT)
    s.checks.append([need("with their income", ["column:amt_income_total"], id="r1"), need("add the loan amount", ["column:amt_credit"])])
    c.send("add the loan amount")
    assert len(c.ws.requirements["items"]) == 2
    c.go_back(first)
    assert [r["quote"] for r in c.ws.requirements["items"]] == ["with their income"]


def test_a_failed_check_keeps_the_plan_and_is_repeated_before_sql(db, tmp_path):
    c, s = consult(db, tmp_path, checks=[RuntimeError("model down")])
    assert c.ws.plan and "could not check" in c.ws.messages[-1]["text"]
    s.checks.append([INCOME])
    s.sql.append(GOOD_SQL)
    assert c.generate_sql()["action"] == "extract" and [r["quote"] for r in c.ws.requirements["items"]] == ["with their income"]


def test_the_title_of_a_clicked_option_is_not_something_the_user_required(db, tmp_path):
    """Live browser run: "I choose option 1: <title>" became a mandatory requirement and withheld the SQL."""
    c, s = make(db, tmp_path)
    option = {"title": "Descriptive Risk Segmentation", "approach_type": "segmentation", "feasibility": "feasible", "what_you_get": "x",
              "columns": ["hc.application.amt_income_total"], "needs_outcome": False, "limitations": []}
    s.actions += [{"action": "recommend", "objective": "who struggles", "objective_changed": False, "reply": "ok", "recommended": 0, "question": "", "options": [option]},
                  {"action": "plan", "reply": "here", "plan": plan()}, {"action": "plan", "reply": "here", "plan": plan()}]
    c.send("who struggles to repay?")
    s.checks.append([need("Descriptive Risk Segmentation", verdict="not_implemented")])
    c.select(0)
    assert c.ws.requirements["items"] == [] and not c.incomplete()
    seen = [m["content"] for msgs in s.seen for m in msgs if m["content"].startswith("USER MESSAGES")]
    assert seen and "I choose option" not in seen[-1]


def test_what_the_user_types_with_a_click_still_counts(db, tmp_path):
    c, s = make(db, tmp_path)
    option = {"title": "Segments", "approach_type": "segmentation", "feasibility": "feasible", "what_you_get": "x",
              "columns": ["hc.application.amt_income_total"], "needs_outcome": False, "limitations": []}
    s.actions += [{"action": "recommend", "objective": "who struggles", "objective_changed": False, "reply": "ok", "recommended": 0, "question": "", "options": [option]},
                  {"action": "plan", "reply": "here", "plan": plan()}]
    c.send("who struggles to repay?")
    s.checks.append([need("with their income", ["column:amt_income_total"])])
    c.select(0, "but only with their income")
    assert [r["quote"] for r in c.ws.requirements["items"]] == ["with their income"]


def test_an_outcome_included_as_a_column_counts_as_the_outcome():
    as_column = {**PLAN, "target": "", "columns": PLAN["columns"] + [col("target", "the outcome", "hc.application.target", aggregation="none")]}
    items = R.reconcile([], [need("with the outcome", ["outcome"], kind="outcome")], {0: SAID[0]}, as_column)
    assert items[0]["status"] == "resolved", items


def test_the_checker_is_told_what_one_row_of_a_table_is(db, tmp_path):
    """Live slice S13: "one row per external credit" was judged unmet because "record of hc.bureau_credit_history" does not say so."""
    c, _ = make(db, tmp_path)
    p = plan(approach_type="descriptive", grain="history_record", unit_table="hc.bureau_credit_history", target="", population="All records", population_filter="",
             columns=[col("worst_status", "worst status", "hc.bureau_credit_history.worst_status", aggregation="none")])
    checked, problems = C.check_plan(p, c.disc)
    assert not problems and "one row per bureau credit" in R.elements(checked)["rows"], R.elements(checked)
    again, _ = C.check_plan(checked, c.disc)
    assert _core(again) == _core(checked)


def test_the_export_records_what_was_asked_and_what_the_sql_does_for_it(db, tmp_path):
    import io, json, zipfile
    c, s = consult(db, tmp_path, checks=[[INCOME]])
    s.sql.append(GOOD_SQL.replace(", COALESCE(b.n, 0) AS bureau_credits", "").replace("LEFT JOIN (SELECT sk_id_curr, count(sk_id_bureau) AS n FROM hc.bureau GROUP BY sk_id_curr) b ON b.sk_id_curr = a.sk_id_curr ", ""))
    c.generate_sql()                                         # M25: the user listed income; the unrequested bureau_credits is not in the plan, so the statement does not return it
    c.approve(c.run().run_id)
    spec = json.loads(zipfile.ZipFile(io.BytesIO(c.export())).read("specification.json"))
    r, = spec["requirements"]
    assert r["quote"] == "with their income" and "hc.application.amt_income_total" in r["sql_evidence"] and spec["left_out"] == []


def test_the_checker_sees_what_a_column_shows_without_records():
    p = {**PLAN, "columns": [col("n", "number of credits", "hc.bureau.sk_id_bureau", when_no_rows="zero"),
                             col("worst", "worst status", "hc.bureau.sk_id_bureau", when_no_rows="null")]}
    els = R.elements(p)
    assert "(0 when there are no records)" in els["column:n"] and "(empty when there are no records)" in els["column:worst"]


def test_a_correction_may_replace_columns_when_the_row_unit_changes(db, tmp_path):
    """M22.1 T10: one row per credit when per-applicant counts were asked; the right fix removes every old column."""
    per_record = plan(approach_type="descriptive", grain="history_record", unit_table="hc.bureau", target="", population="All records", population_filter="",
                      columns=[col("amt_credit_sum", "amount", "hc.bureau.amt_credit_sum", aggregation="none"), col("days_credit", "age", "hc.bureau.days_credit", aggregation="none")])
    regroup = {"action": "revise", "reply": "x", "changes": changes(grain="applicant", unit_table="hc.application", remove_columns=["amt_credit_sum", "days_credit", "sk_id_curr"],
                                                                    add_columns=[col("n", "number of bureau credits", "hc.bureau.sk_id_bureau", aggregation="count")])}
    c, s = make(db, tmp_path)
    s.actions += [{"action": "plan", "reply": "here", "plan": per_record}]
    s.checks += [[need("how many credits each applicant has", verdict="not_implemented", kind="column")],
                 [need("how many credits each applicant has", ["column:n"], id="r1")]]
    c.send("how many credits each applicant has")
    assert c.ws.plan["grain"] == "history_record" and R.to_confirm(c.ws.requirements["items"])          # M24: the checker's doubt is shown, nothing is changed
    s.actions.append(regroup)
    assert c.fix()["action"] == "fixed"                                                                # the user asks for the fix
    assert c.ws.plan["grain"] == "applicant" and [x["name"] for x in c.ws.plan["columns"]] == ["n"], c.ws.messages[-2:]


@pytest.mark.parametrize("message,quote,question", [
    ("Do people tend to finish off their other loans ahead of schedule?", "finish off their other loans ahead of schedule", True),
    ("So, what share of them pay late?", "what share of them pay late", True),
    ("Did people pay us back in full? For every applicant, the total amount due.", "the total amount due", False),
    ("Can you add the income?", "add the income", False),
    ("Everyone with at least one closed credit.", "Everyone with at least one closed credit", False),
])
def test_a_question_is_not_a_requirement(message, quote, question):
    """Live replay T10: the user's opening question became a mandatory requirement and withheld the SQL. M24: a non-question stays a mandatory requirement;
    the checker's "not implemented" makes it one to confirm (it no longer blocks by itself)."""
    assert R.asked_as_question(quote, message) is question
    items = R.reconcile([], [need(quote, verdict="not_implemented")], {0: message}, PLAN)
    assert R.open_mandatory(items) == []
    assert (not any(r["mandatory"] for r in items)) is question, items


def test_the_checker_is_told_what_the_tables_are(db, tmp_path):
    """Live replay T10: "credits at other institutions" was judged unmet because nothing said that is what hc.bureau holds."""
    c, s = consult(db, tmp_path, checks=[[INCOME]])
    sent = next(m[1]["content"] for m in s.seen if m[0]["content"].startswith("You keep the list"))
    assert "TABLES THE PLAN READS" in sent and "hc.bureau: Credits the applicant held at other institutions" in sent


def test_words_that_are_stored_values_are_pointed_out(db, tmp_path):
    """Live replay U19: the model said there is no "Drivers" value although it was in the list it had been given."""
    c, s = make(db, tmp_path)
    assert "hc.application.occupation_type = 'Drivers'" in c.disc.value_matches("a dataset for drivers with a known outcome")
    assert c.disc.value_matches("tell me about repayment") == []
    s.actions.append({"action": "reply", "reply": "ok"})
    c.send("a dataset for drivers please")
    assert "STORED VALUES" in s.seen[-1][1]["content"] and "occupation_type = 'Drivers'" in s.seen[-1][1]["content"]


def test_the_requested_list_words_conditions_and_periods_for_the_analyst():
    """What the "You requested" list shows is worded for a person: no raw filter or window structures, and the checker's own text is unchanged."""
    counted = {**col("n_open_90d", "open bureau credits in the last 90 days", "hc.bureau.days_credit"), "aggregation": "count", "when_no_rows": "zero",
               "filters": [{"column": "hc.bureau.credit_active", "op": "!=", "values": ["Closed"]}, {"column": "hc.bureau.credit_type", "op": "in", "values": ["Car loan", "Mortgage"]}],
               "window": {"column": "hc.bureau.days_credit", "last": 90, "include_application": False}}
    p = {**PLAN, "population_filter": "target IS NOT NULL", "columns": [counted]}
    shown, checked = R.worded(p), R.elements(p)
    words = shown["column:n_open_90d"]
    assert "only where credit_active is not Closed and credit_type is one of Car loan, Mortgage" in words and "period: the last 90 days by days_credit" in words
    assert not any(raw in words for raw in ("{", "'op'", "filters:", "window:", "hc.bureau."))
    assert shown["who"] == "Included: All applicants." and "target IS NOT NULL" in checked["who"]
    assert "filters: [" in checked["column:n_open_90d"] and set(shown) == set(checked)
