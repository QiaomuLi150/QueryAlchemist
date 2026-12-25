"""P1 through the consultation: scope, approval, what every answer says about itself, stale and truncated data, doubtful and hostile queries.
Real PostgreSQL (synthetic data), scripted model."""
from nl2sql.consultant import consultant as C
from nl2sql.consultant import dataset as D
from nl2sql.consultant import questions
from nl2sql.consultant.workspace import Workspace
from nl2sql.consultant.service import Consultation, default_engine
from nl2sql.qa.session import AWAITING
from tests.test_m22 import GOOD_SQL, Script, ask, changes, db, extracted, planned  # noqa: F401  (db is a fixture)


def rows(c):
    ds = c.ws.get("dataset")
    return D.frame(ds["columns"], ds["rows"])


def last(c):
    return c.ws.messages[-1]["text"]


def schemas_offered(c, s, text):
    """The scope values the model was allowed to choose for a question on this turn."""
    seen = []
    real = c._model

    def spy(messages, schema, purpose):
        if purpose == "consultant":
            seen.extend(x["properties"]["scope"]["enum"] for x in schema["anyOf"] if "scope" in x["properties"])
        return real(messages, schema, purpose)
    c._model = spy
    c.send(text)
    c._model = real
    return seen[0]


def test_a_dataset_question_runs_without_approval_and_says_what_it_used(db, tmp_path):
    c, s = extracted(db, tmp_path)
    df = rows(c)
    want = int((df["bureau_credits"] == 0).sum())
    before = c.ws.get("dataset")
    runs, executed = len(c.qa.runs), len([e for e in c.qa.audit if e["event"] == "approved"])
    s.actions.append(ask("How many applicants in the dataset have no bureau credits?"))
    s.dataset_sql.append("SELECT COUNT(*) AS applicants FROM dataset WHERE bureau_credits = 0")
    c.send("how many of them have no bureau credits?")
    text = last(c)
    version = c.ws.artifacts["dataset"]["version"]
    assert f"| {want:,} |" in text or f"| {want} |" in text, text
    for part in ("your extracted dataset", f"version {version}", f"{len(df):,} rows", "population: rows of hc.application where", "The dataset is complete",
                 "The source database was not queried", "```sql", "SELECT COUNT(*)"):
        assert part in text, part
    assert len(c.qa.runs) == runs and len([e for e in c.qa.audit if e["event"] == "approved"]) == executed
    assert c.ws.get("dataset") is before and len(before["rows"]) == len(df)                 # the primary dataset is untouched
    assert c.ws.answers[-1]["scope"] == "dataset" and c.ws.answers[-1]["rows"] == [[want]]


def test_a_source_question_needs_approval_and_says_it_is_not_the_dataset(db, tmp_path):
    c, s = extracted(db, tmp_path)
    before = c.ws.get("dataset")
    s.actions.append(ask("How many applicants are there in total?", "all_data"))
    s.sql.append("SELECT count(*) AS n FROM hc.application")
    c.send("overall, how many applicants are there?")
    assert c.lookup_run().state == AWAITING and c.lookup_run().executions == 0
    assert c.approve(c.lookup_run().run_id)["action"] == "answered"
    assert "source data" in last(c) and "hc.application (440 rows)" in last(c) and "not from your extracted dataset" in last(c) and "```sql" in last(c)
    assert c.ws.answers[-1]["scope"] == "all_data" and c.ws.get("dataset") is before


def test_a_question_the_dataset_cannot_answer_becomes_a_source_query_that_needs_approval(db, tmp_path):
    c, s = extracted(db, tmp_path)
    s.actions.append(ask("What is the average down payment among them?"))
    s.dataset_sql.append(None)                                                  # the writer says the column is not there
    s.sql.append("SELECT avg(amt_down_payment) AS a FROM hc.previous_application")
    c.send("what's their average down payment?")
    assert any("cannot answer that from your dataset" in m["text"] and "it needs your approval" in m["text"] for m in c.ws.messages)
    assert c.lookup_run().state == AWAITING and c.lookup_run().executions == 0


def test_a_doubtful_query_is_rewritten_once(db, tmp_path):
    c, s = extracted(db, tmp_path)
    s.actions.append(ask("How many have at least one bureau credit?"))
    s.dataset_sql += ["SELECT COUNT(*) FROM dataset", "SELECT COUNT(*) FROM dataset WHERE bureau_credits > 0"]
    s.judgements.append("It counts every row, not only those with a bureau credit.")
    c.send("how many have at least one bureau credit?")
    assert "bureau_credits > 0" in c.ws.answers[-1]["sql"] and "Check this" not in last(c)
    assert any("It counts every row" in m["content"] for msgs in s.seen for m in msgs)     # the writer was told what was wrong


def test_a_query_the_check_still_rejects_is_shown_with_the_objection(db, tmp_path):
    c, s = extracted(db, tmp_path)
    s.actions.append(ask("How many have at least one bureau credit?"))
    s.dataset_sql += ["SELECT COUNT(*) FROM dataset", "SELECT COUNT(*) FROM dataset"]
    s.judgements += ["It ignores the condition.", "It still ignores the condition."]
    c.send("how many have at least one bureau credit?")
    assert "Check this" in last(c) and "questioned whether this query answers your question" in last(c) and "still ignores the condition" not in last(c)    # the objection is model text: not shown


def test_a_failing_query_gets_one_repair(db, tmp_path):
    c, s = extracted(db, tmp_path)
    s.actions.append(ask("How many rows?"))
    s.dataset_sql += ["SELECT COUNT(nope) FROM dataset", "SELECT COUNT(*) FROM dataset"]
    c.send("how many rows?")
    assert c.ws.answers[-1]["rows"] == [[len(rows(c))]]


def test_hostile_sql_is_refused_and_changes_nothing(db, tmp_path):
    c, s = extracted(db, tmp_path)
    before = c.ws.get("dataset")
    s.actions.append(ask("How many rows?"))
    s.dataset_sql += ["DELETE FROM dataset", "SELECT * FROM hc.application"]
    c.send("how many rows?")
    assert "could not compute" in last(c) and not c.ws.answers and c.ws.get("dataset") is before


def test_a_truncated_dataset_is_never_presented_as_the_whole_population(db, tmp_path):
    c, s = extracted(db, tmp_path)
    c.ws.get("dataset")["truncated"] = True
    s.actions.append(ask("How many rows?"))
    s.dataset_sql.append("SELECT COUNT(*) FROM dataset")
    c.send("how many rows?")
    assert "cut off" in last(c) and "not the whole population" in last(c) and "The dataset is complete" not in last(c)


def test_after_the_plan_changes_the_old_dataset_cannot_be_queried(db, tmp_path):
    c, s = extracted(db, tmp_path)
    s.actions.append({"action": "revise", "reply": "x", "changes": changes(remove_columns=["bureau_credits"])})
    c.send("drop the bureau count")
    assert c.ws.get("dataset") is None
    s.actions.append(ask("How many rows in the dataset?"))                     # a model that asks for it anyway
    s.sql.append("SELECT count(*) AS n FROM hc.application")
    assert schemas_offered(c, s, "how many rows in the dataset?") == ["all_data"]
    assert any("no current dataset" in m["text"] for m in c.ws.messages) and c.lookup_run().state == AWAITING and not c.ws.answers


def test_after_a_restart_there_is_no_dataset_to_ask_about(db, tmp_path):
    c, s = extracted(db, tmp_path)
    path = c.ws.save(tmp_path / "state2")
    s2 = Script()
    again = Consultation(default_engine(db.reader_dsn, s2), workspace=Workspace.restore(path))
    s2.actions.append(ask("How many rows?", "all_data"))
    s2.sql.append("SELECT count(*) AS n FROM hc.application")
    assert schemas_offered(again, s2, "how many rows?") == ["all_data"]


def test_answer_rows_are_not_written_to_disk(db, tmp_path):
    c, s = extracted(db, tmp_path)
    s.actions.append(ask("Show the first rows"))
    s.dataset_sql.append("SELECT sk_id_curr, amt_income_total FROM dataset LIMIT 3")
    c.send("show me a few rows")
    saved = c.ws.save(tmp_path / "s").read_text()
    assert '"answers"' in saved and str(c.ws.answers[-1]["rows"][0][0]) not in saved.split('"answers"')[1][:2000]


def test_a_follow_up_sees_the_earlier_question(db, tmp_path):
    c, s = extracted(db, tmp_path)
    for q, sql in (("How many have no bureau credits?", "SELECT COUNT(*) FROM dataset WHERE bureau_credits = 0"),
                   ("Of those, what is the outcome rate?", "SELECT AVG(target) FROM dataset WHERE bureau_credits = 0")):
        s.actions.append(ask(q))
        s.dataset_sql.append(sql)
        c.send(q)
    sent = [m["content"] for msgs in s.seen for m in msgs if "EARLIER QUESTIONS" in m["content"]]
    assert sent and "WHERE bureau_credits = 0" in sent[-1]


def test_the_writer_sees_each_columns_meaning_and_range(db, tmp_path):
    c, _ = extracted(db, tmp_path)
    text = questions.describe(c.ws.plan, rows(c))
    assert "number of bureau credits, 0 if none" in text and "numbers from 0 to" in text and "the outcome: 1 = payment difficulties" in text


def test_a_source_query_the_check_rejects_is_rewritten_before_approval(db, tmp_path):
    c, s = extracted(db, tmp_path)
    s.actions.append(ask("How many applicants live in a rented apartment?", "all_data"))
    s.sql += ["SELECT count(*) AS n FROM hc.application", "SELECT count(*) AS n FROM hc.application WHERE name_housing_type = 'Rented apartment'"]
    s.judgements.append("The housing condition is missing.")
    c.send("how many rent their flat, overall?")
    assert "Rented apartment" in c.lookup_run().sql and c.lookup_run().state == AWAITING


def test_the_writer_is_told_every_row_already_meets_the_population(db, tmp_path):
    """Live replay U25: asked for "their" rate, the writer said the dataset had no marital-status column to filter on."""
    c, _ = extracted(db, tmp_path)
    assert "Every row already meets that population" in questions.describe(c.ws.plan, rows(c))
