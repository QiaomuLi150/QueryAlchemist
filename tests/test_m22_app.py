"""The consultant page renders, empty and with a delivered dataset (new guidance sections, plan versions, checks, evidence), without a model."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

from nl2sql.consultant.data import LendingDB
from nl2sql.consultant.service import Consultation, default_engine
from tests.test_m22 import GOOD_SQL, Script, changes, need, plan

APP = str(Path(__file__).resolve().parents[1] / "app" / "consultant_app.py")


def test_consultant_page_renders(tmp_path):
    with LendingDB(tmp_path / "pg", applicants=200, unlabeled=20) as db:
        engine = default_engine(db.reader_dsn, lambda messages, schema=None: "{}")
        engine.data_source = db.source
        at = AppTest.from_file(APP, default_timeout=60)
        at.session_state["m22_engine"] = engine
        at.run()
        assert not at.exception, at.exception
        assert "AI Data Consultant" in at.title[0].value
        assert len(at.chat_input) == 1
        assert any("How a consultation works" in m.value for m in at.markdown)                  # the first screen explains the four steps


def test_page_with_a_delivered_dataset_renders_every_section(tmp_path):
    with LendingDB(tmp_path / "pg", applicants=300, unlabeled=30) as db:
        s = Script()
        engine = default_engine(db.reader_dsn, s)
        engine.data_source = db.source
        con = Consultation(engine, state_dir=tmp_path / "state")
        s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
        con.send("predict repayment trouble for cash loans")
        s.actions.append({"action": "revise", "reply": "x", "changes": changes(remove_columns=["bureau_credits"])})
        con.send("drop the bureau count")
        s.sql.append(GOOD_SQL.replace(", COALESCE(b.n, 0) AS bureau_credits", "").replace(
            " LEFT JOIN (SELECT sk_id_curr, count(sk_id_bureau) AS n FROM hc.bureau GROUP BY sk_id_curr) b ON b.sk_id_curr = a.sk_id_curr", ""))
        con.generate_sql()
        assert con.approve()["action"] == "published"
        at = AppTest.from_file(APP, default_timeout=60)
        at.session_state["m22_engine"] = engine
        at.session_state["m22"] = con
        at.run()
        assert not at.exception, at.exception
        text = " ".join(m.value for m in at.markdown)
        for part in ("What the data shows", "Recommended approach", "What this dataset rests on", "Version"):
            assert part in text, part
        assert "How a consultation works" not in text                                         # the first-screen guide goes once the conversation starts
        assert any("Go back to version" in b.label for b in at.button)


def test_page_shows_requests_and_offers_partial_acceptance_when_one_is_open(tmp_path):
    with LendingDB(tmp_path / "pg", applicants=300, unlabeled=30) as db:
        s = Script()
        engine = default_engine(db.reader_dsn, s)
        engine.data_source = db.source
        con = Consultation(engine, state_dir=tmp_path / "state")
        s.actions += [{"action": "plan", "reply": "here", "plan": plan()}, {"action": "reply", "reply": "That is not available."}]
        # M24: the open item is established by code (rounding up is not computed); a checker's verdict alone no longer blocks
        s.checks.append([need("predict repayment trouble", ["outcome"], kind="outcome"), need("their income rounded up", ["column:amt_income_total"])])
        con.send("predict repayment trouble for cash loans, with their income rounded up")
        at = AppTest.from_file(APP, default_timeout=60)
        at.session_state["m22_engine"] = engine
        at.session_state["m22"] = con
        at.run()
        assert not at.exception, at.exception
        text = " ".join(m.value for m in at.markdown)
        assert "You requested" in text and "not possible with this data" in text
        assert any("incomplete" in w.value.lower() for w in at.warning)
        assert any(b.label == "Accept partial plan and write the SQL" for b in at.button)
        assert not any(b.label == "Confirm plan and write the SQL" for b in at.button)

        s.sql.append(GOOD_SQL)
        next(b for b in at.button if b.label == "Accept partial plan and write the SQL").click()
        at.run()
        assert not at.exception, at.exception
        assert any(b.label == "Approve and run" for b in at.button)
        assert any("does not include" in w.value.lower() for w in at.warning)
