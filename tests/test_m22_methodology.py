"""M22.3 P0-5: methodologically correct consultation.

The five method topics (join fan-out, outcome maturation, labels versus features known at application, validating a classifier, association versus cause) are answered by
the system from the data and the catalog in three separate parts: what was OBSERVED (computed), what is RECOMMENDED (method) and what is NOT ESTABLISHED (assumed or
unverified). The model only chooses the topics. Columns the plan never had (extra outputs of the SQL) are disclosed and never appear in a recommendation.
Real PostgreSQL (disposable), scripted model, no live calls."""
import json
import re

import pandas as pd
import pytest

from nl2sql.consultant import claims, consultant as C, dataset as D, methodology as M
from nl2sql.consultant.service import GUIDANCE_SYSTEM, Consultation, default_engine
from tests.pg_monitor import Monitor
from tests.test_m22 import GOOD_SQL, Script, checks, col, db, extracted, fill, make, plan, planned  # noqa: F401  (db is a fixture)

FANOUT = ("SELECT a.sk_id_curr, a.target, a.amt_income_total, b.sk_id_bureau AS bureau_credits FROM hc.application a "
          "LEFT JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr WHERE a.name_contract_type = 'Cash loans' AND a.target IS NOT NULL")
# an extra output nobody planned: a copy of the loan amount, empty for one applicant in five
EXTRA = GOOD_SQL.replace("a.amt_income_total, ", "a.amt_income_total, CASE WHEN a.sk_id_curr % 5 = 0 THEN NULL ELSE a.amt_credit END AS credit_copy, ")
TITLES = M.TOPICS


def guide(*topics, lead=""):
    return {"action": "guide", "topics": list(topics), "lead": lead}


def last(c):
    return c.ws.messages[-1]["text"]


def sections(text):
    """{topic title: {"Observed": [...], "Recommended": [...], "Not established or assumed": [...]}} read back from the rendered answer."""
    out = {}
    for block in re.split(r"(?m)^### ", text)[1:]:
        title, _, rest = block.partition("\n")
        parts = {}
        for m in re.finditer(r"\*\*(.+?)\*\*\n((?:- .*(?:\n|$))+)", rest):
            parts[m.group(1).split(" (")[0]] = [x[2:] for x in m.group(2).strip().splitlines()]
        out[title.strip()] = parts
    return out


class Talk(Script):
    """A scripted model whose guidance reply is whatever the test sets."""

    def __init__(self):
        super().__init__()
        self.say: dict = {}

    def __call__(self, messages, schema=None):
        if "headline" in (schema or {}).get("properties", {}) and self.say:
            self.seen.append(messages)
            g = fill(schema)
            g.update(self.say)
            return json.dumps(g)
        return super().__call__(messages, schema)


def extract_with(db, tmp_path, sql, script=None):
    s = script or Script()
    c = Consultation(default_engine(db.reader_dsn, s), state_dir=tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    s.sql.append(sql)
    c.generate_sql()
    run = c.run()
    assert c.approve(run.run_id)["action"] == "published"
    return c, s


def make_unverified(db, tmp_path, sql):
    s = Script()
    c = Consultation(default_engine(db.reader_dsn, s), state_dir=tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    s.sql.append(sql)
    c.generate_sql()
    assert c.approve(c.run().run_id)["action"] == "unverified"
    return c, s


def guidance_prompt(s):
    return next(m[1]["content"] for m in s.seen if m[0]["content"] == GUIDANCE_SYSTEM)


# ------------------------------------------------------------------ the action and its topics
def test_the_guide_action_is_always_offered_and_lists_exactly_the_topics(db, tmp_path):
    c, s = make(db, tmp_path)
    assert "guide" in c._allowed_actions()
    schema = C.schema_for(c._allowed_actions(), [], False, [])
    g = next(x for x in schema["anyOf"] if x["properties"]["action"]["enum"] == ["guide"])
    assert g["properties"]["topics"]["items"]["enum"] == C.GUIDE_TOPICS and set(C.GUIDE_TOPICS) == set(M.TOPICS)
    assert "- guide:" in C.SYSTEM and "UNPLANNED COLUMNS" in C.SYSTEM and "UNPLANNED COLUMNS" in GUIDANCE_SYSTEM


@pytest.mark.parametrize("topic", list(M.TOPICS))
def test_every_topic_answers_in_three_separate_parts_even_before_any_plan(db, tmp_path, topic):
    c, s = make(db, tmp_path)
    s.actions.append(guide(topic, lead="Here is how to think about it."))      # a model lead is never shown: the answer is code-written
    c.send("how should I handle this?")
    text = last(c)
    got = sections(text)
    assert list(got) == [TITLES[topic]]
    parts = got[TITLES[topic]]
    assert list(parts) == ["Observed", "Recommended", "Not established or assumed"]
    assert parts["Recommended"] and not parts["Recommended"][0].startswith("(")
    assert any("no plan or dataset yet" in x for x in parts["Not established or assumed"]) or topic == "label_vs_features" and parts["Not established or assumed"]
    assert text.startswith("### ") and "Here is how to think about it" not in text and len(s.seen) == 1                    # one call: choosing the topic. The answer is not written by a model


def test_fan_out_states_the_documented_row_grain_of_every_history_table(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append(guide("fan_out"))
    c.send("can I just join the tables?")
    observed = " ".join(sections(last(c))[TITLES["fan_out"]]["Observed"])
    for t, m in c.disc.sem["tables"].items():
        if m.get("history"):
            assert f"{t}: {m['grain']}" in observed


def test_an_answer_is_exactly_what_the_code_computes_from_the_data(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append(guide("validation", "association_vs_cause"))
    c.send("how do I validate and what do the relationships mean?")
    assert last(c) == M.render_guide(M.topic_answers(["validation", "association_vs_cause"], None, None, None, None, None, c.disc))


# ------------------------------------------------------------------ with a delivered dataset the observations are computed numbers
def test_outcome_maturation_reports_the_dataset_and_keeps_the_assumptions_apart(db, tmp_path):
    c, s = extracted(db, tmp_path)
    s.actions.append(guide("outcome_maturation"))
    c.send("could the outcome still be maturing?")
    n = c.ws.get("dataset")["n_rows"]
    parts = sections(last(c))[TITLES["outcome_maturation"]]
    assert f"In this dataset 0 of {n:,} rows have an unknown outcome." in parts["Observed"]
    assert "The plan keeps only applicants whose outcome is known." in parts["Observed"]
    assert any("not yet known" in x for x in parts["Observed"])                                    # the catalog's own statement about the label
    assert any("never as 'did not default'" in x for x in parts["Recommended"])
    unresolved = " ".join(parts["Not established or assumed"])
    assert "maturation window" in unresolved and "no reject inference" in unresolved
    assert "No dataset has been built" not in unresolved


def test_validation_uses_the_outcome_rate_of_the_delivered_dataset(db, tmp_path):
    c, s = extracted(db, tmp_path)
    ds = c.ws.get("dataset")
    df = D.frame(ds["columns"], ds["rows"])
    pos, n = int((df["target"] == 1).sum()), int(df["target"].notna().sum())
    s.actions.append(guide("validation"))
    c.send("how should I validate a model on this?")
    parts = sections(last(c))[TITLES["validation"]]
    assert f"{pos:,} positive outcomes among {n:,} rows with a known outcome ({100 * pos / n:.1f}%)." in parts["Observed"]
    assert any("Stratified k-fold" in x for x in parts["Recommended"])
    assert any("inside each training fold" in x for x in parts["Recommended"])
    assert any("out-of-time" in x for x in parts["Observed"]) and any("random folds are optimistic" in x for x in parts["Not established or assumed"])
    assert (pos / n < 0.1) == any("precision-recall AUC next to ROC AUC" in x for x in parts["Recommended"])


def test_a_class_imbalance_advice_follows_the_computed_rate(db, tmp_path):
    c, _ = make(db, tmp_path)
    p, _ = C.check_plan(plan(), c.disc)
    def answer(rate):
        n = 1000
        df = pd.DataFrame({"sk_id_curr": range(n), "target": [1] * int(n * rate) + [0] * (n - int(n * rate))})
        v = {"checks": [{"id": "entity_grain", "status": "pass", "detail": "one row per (sk_id_curr): no duplicates"}], "failed": [], "ok": True}
        return M.topic_answers(["validation"], p, df, v, {"verified": [], "assumed": [], "unresolved": []},
                               {"validation": M.VALIDATION["binary"], "metrics": M.METRICS["binary"]}, c.disc)["validation"]
    rare, common = answer(0.03), answer(0.30)
    assert any("precision-recall AUC next to ROC AUC" in x and "3.0%" in x for x in rare["recommended"])
    assert not any("precision-recall AUC next to ROC AUC" in x for x in common["recommended"])
    assert "30 positive" not in " ".join(common["observed"]) and any("300 positive outcomes among 1,000 rows" in x for x in common["observed"])


def test_label_versus_features_cites_the_timing_of_each_table_read(db, tmp_path):
    c, s = extracted(db, tmp_path)
    s.actions.append(guide("label_vs_features"))
    c.send("can I use these columns to train?")
    parts = sections(last(c))[TITLES["label_vs_features"]]
    v = c.ws.get("validation")
    outcome = next(x for x in v["checks"] if x["id"] == "target_derivation")
    assert any(x.startswith("Outcome column: ") and outcome["detail"] in x for x in parts["Observed"])
    assert any("known when the application was made" in x for x in parts["Recommended"])
    assert any("ext_source" in x and "leak" in x for x in parts["Not established or assumed"])      # the documented external-score assumption stays an assumption


def test_association_is_never_presented_as_cause(db, tmp_path):
    c, s = extracted(db, tmp_path)
    s.actions.append(guide("association_vs_cause"))
    c.send("which column drives default?")
    parts = sections(last(c))[TITLES["association_vs_cause"]]
    assert any(x.startswith("Largest single-column associations with the outcome") and "not evidence of predictive value in a model or of cause" in x for x in parts["Observed"])
    assert any("Do not describe any column as a driver" in x for x in parts["Recommended"])
    assert any("Nothing here was randomised" in x for x in parts["Not established or assumed"])
    assert not any(re.search(r"\b(causes?|drives?)\b", x) and "not" not in x.lower() and "never" not in x.lower() for x in parts["Observed"])


def test_a_fan_out_dataset_is_withheld_and_a_clean_one_is_called_clean(db, tmp_path):
    bad, s = make_unverified(db, tmp_path / "bad", FANOUT)
    assert "entity_grain" in bad.last_withheld["failed"] and bad.ws.get("dataset") is None and not bad.registry.deliveries
    s.actions.append(guide("fan_out"))
    bad.send("is the join right?")
    parts = sections(last(bad))[TITLES["fan_out"]]
    assert not any("no duplicates" in x for x in parts["Observed"])                              # nothing delivered, so nothing is called clean
    good, s = extracted(db, tmp_path / "good")
    s.actions.append(guide("fan_out"))
    good.send("is the join right?")
    parts = sections(last(good))[TITLES["fan_out"]]
    assert any("no duplicates" in x for x in parts["Observed"]) and not any("Do not model" in x for x in parts["Recommended"])
    assert any("Columns that summarise a table with several rows per applicant: hc.bureau" in x for x in parts["Observed"])


def test_with_a_plan_but_no_dataset_the_answer_says_it_is_only_the_plans_intention(db, tmp_path):
    c, s = planned(db, tmp_path)
    s.actions.append(guide("outcome_maturation", "validation"))
    c.send("how should I handle the outcome and the validation?")
    got = sections(last(c))
    for t in ("outcome_maturation", "validation"):
        assert any("No dataset has been built for this plan yet" in x for x in got[TITLES[t]]["Not established or assumed"])
    assert not any("In this dataset" in x for x in got[TITLES["outcome_maturation"]]["Observed"])


def test_the_assumptions_never_appear_among_the_observations(db, tmp_path):
    c, s = extracted(db, tmp_path)
    s.actions.append(guide(*M.TOPICS))
    c.send("tell me everything about doing this soundly")
    got = sections(last(c))
    assert list(got) == list(TITLES.values())
    assumed = [a["text"] for a in c.disc.sem["methodology"]["assumptions"].values() if a.get("risk")]
    for title, parts in got.items():
        for line in parts["Observed"]:
            assert line not in assumed and "assum" not in line.lower() and "should" not in line.lower(), (title, line)
        for line in parts["Recommended"]:
            assert line not in assumed
    flat = [x for parts in got.values() for x in parts["Not established or assumed"]]
    assert any("no reject inference" in x for x in flat)


def test_a_guide_answer_reads_no_source_data(db, tmp_path):
    c, s = extracted(db, tmp_path)
    m = Monitor(db)
    s.actions.append(guide(*M.TOPICS))
    m.mark()
    c.send("how should I do this?")
    reads = [x for x in m.reads() if "pg_stats" not in x.lower()]
    assert reads == [], reads


# ------------------------------------------------------------------ other conversation is untouched
def test_other_method_questions_get_the_limitation_statement_not_free_prose(db, tmp_path):
    c, s = extracted(db, tmp_path)
    s.actions.append({"action": "reply", "kind": "method", "reply": "A ROC curve plots the true-positive rate against the false-positive rate for every threshold."})
    c.send("what is a ROC curve?")
    assert "A ROC curve plots" not in last(c) and claims.LIMITATION in last(c)                       # a method question outside the five guide topics is not answered in model prose
    s.actions.append({"action": "reply", "topics": ["validation"]})
    c.send("how do I validate a classifier?")
    assert "Validating a classifier" in last(c)                                                    # ... but the guide answers it from the system


def test_the_lead_sentence_is_never_shown(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append(guide("validation", lead="Income is the strongest predictor of default with an AUC of 0.93."))
    c.send("how do I validate?")
    text = last(c)
    assert "0.93" not in text and "strongest predictor" not in text and "### " + TITLES["validation"] in text      # the code-written guide stands alone


# ------------------------------------------------------------------ an output nobody planned
def test_an_extra_output_is_disclosed_and_kept_out_of_every_recommendation(db, tmp_path):
    c, s = extract_with(db, tmp_path, EXTRA)
    v = c.ws.get("validation")
    assert v["unplanned"] == ["credit_copy"] and v["ok"]
    assert checks(c)["unplanned_columns"] == "warn" and checks(c)["required_columns"] == "pass"
    g = c.ws.get("guidance")
    assert any(x.startswith(M.UNPLANNED_NOTE) and "credit_copy" in x for x in g["assessment"]["unresolved"])
    assert not any("credit_copy" in f["text"] for f in g["facts"])
    assert not any("credit_copy" in x for x in g["recommendations"]["preparation"]) and not any("credit_copy" in x for x in g["next_steps"])
    prompt = guidance_prompt(s)
    assert "UNPLANNED COLUMNS: credit_copy" in prompt
    facts_and_choices = prompt.partition("\nFACTS:\n")[2].partition("\nASSESSMENT")[0] + prompt.partition("\nCHOICES")[2]
    assert "credit_copy" not in facts_and_choices


def test_the_same_extra_output_would_have_been_recommended_if_it_were_planned(db, tmp_path):
    """The control for the test above: a planned column with the same values does show up in the facts and the preparation steps."""
    planned_copy = plan(columns=[*plan()["columns"], col("credit_copy", "an external score, empty for some applicants", "hc.application.ext_source_3", aggregation="none")])
    s = Script()
    c = Consultation(default_engine(db.reader_dsn, s), state_dir=tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": planned_copy})
    c.send("predict repayment trouble for cash loans")
    s.sql.append(GOOD_SQL.replace("a.amt_income_total, ", "a.amt_income_total, a.ext_source_3 AS credit_copy, "))      # an honest copy: it is compared row by row
    c.generate_sql()
    assert c.approve(c.run().run_id)["action"] == "published"
    g = c.ws.get("guidance")
    assert c.ws.get("validation")["unplanned"] == []
    assert any("credit_copy" in f["text"] for f in g["facts"]) or any("credit_copy" in x for x in g["recommendations"]["preparation"])


def test_the_conversation_is_told_about_the_extra_output_and_does_not_see_its_statistics(db, tmp_path):
    c, s = extract_with(db, tmp_path, EXTRA)
    state = c._state_text()
    assert "UNPLANNED COLUMNS" in state and "credit_copy" in state.partition("UNPLANNED COLUMNS")[2].partition("\n")[0]
    assert "credit_copy" not in state.partition("EXTRACTED DATASET")[2].partition("\n")[0]
    assert "credit_copy" not in state.partition("PROFILE: ")[2].partition("\n")[0]                    # (the register of deliveries still names every column delivered)


def test_model_advice_is_not_shown_and_nothing_builds_on_an_extra_output(db, tmp_path):
    s = Talk()
    s.say = {"headline": "Check the groups first.", "next_steps": ["Use credit_copy as a feature in the model.", "Compare the groups."]}
    c, s = extract_with(db, tmp_path, EXTRA, s)
    g = c.ws.get("guidance")
    assert "Use credit_copy as a feature in the model." not in g["next_steps"] and "Compare the groups." not in g["next_steps"]       # next steps are code-written
    assert not any("credit_copy" in x and "feature" in x.lower() and "not" not in x.lower() for x in g["next_steps"])


def test_the_narrow_screen_matches_whole_names_only():
    kw = dict(columns=set())
    assert "unplanned_column" in claims.categories("Use credit_copy as a feature.", unplanned={"credit_copy"}, **kw)
    assert "unplanned_column" in claims.categories("Use CREDIT_COPY as a feature.", unplanned={"credit_copy"}, **kw)
    assert "unplanned_column" not in claims.categories("Use credit_copy_total as a feature.", unplanned={"credit_copy"}, **kw)
    assert "unplanned_column" not in claims.categories("Use credit_copy as a feature.", **kw)


def test_the_export_labels_the_extra_output_as_unplanned(db, tmp_path):
    import io
    import zipfile
    c, _ = extract_with(db, tmp_path, EXTRA)
    spec = json.loads(zipfile.ZipFile(io.BytesIO(c.export())).read("specification.json"))
    roles = {x["name"]: x["role"] for x in spec["columns"]}
    assert roles["credit_copy"] == "unplanned" and roles["amt_income_total"] != "unplanned"
