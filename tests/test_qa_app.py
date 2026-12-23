"""Streamlit AppTest of the Phase D chat app: scripted chat, real embedded Postgres, real engine and session."""
import pytest
from streamlit.testing.v1 import AppTest

from nl2sql.qa.engine import Engine
from tests.qa_support import Scripted, demo_rules, shared_db

from pathlib import Path
APP = str(Path(__file__).resolve().parents[1] / "app" / "qa_app.py")


def start(rules=demo_rules):
    eng = Engine(shared_db().reader_dsn, Scripted(rules))
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["qa_engine"] = eng
    at.run()
    assert not at.exception
    return at, eng


def texts(at):
    return " ".join(m.value for m in at.markdown) + " " + " ".join(i.value for i in at.info)


def test_question_clarification_approval_result_renders():
    at, eng = start()
    at.chat_input[0].set_value("What is our revenue?").run()
    assert not at.exception
    assert any("Do you mean labour revenue or parts revenue?" in i.value for i in at.info)
    assert "`ASK`" in texts(at) and not any(b.label == "Approve & run" for b in at.button)
    at.text_input[0].set_value("parts revenue")
    [b for b in at.get("form_submit_button") if b.label == "Send clarification"][0].click().run()
    assert not at.exception
    assert any("SUM(qty * unit_price)" in c.value for c in at.code)         # proposed SQL is shown, read-only
    assert "awaiting_approval" in texts(at)
    approve = [b for b in at.button if b.label == "Approve & run"]
    assert approve and len(at.main.dataframe) == 0                               # no result before approval
    approve[0].click().run()
    assert not at.exception
    assert len(at.main.dataframe) == 1 and "published" in texts(at)
    assert "Provenance" in [e.label for e in at.expander]
    assert any("Session audit log" in e.label for e in at.sidebar.expander)  # labelled audit panel
    sess = at.session_state["qa_session"]
    assert sess.usage["executions"] == 1 and sess.usage["chat_calls"] == 3
    assert any("ebikeshop.mechanic_pay" in t.value for t in at.sidebar.markdown) is False


def test_answer_with_chart_and_authorized_tables_sidebar():
    at, eng = start()
    at.chat_input[0].set_value("How many bikes by type?").run()
    [b for b in at.button if b.label == "Approve & run"][0].click().run()
    assert not at.exception and len(at.main.dataframe) == 1 and len(at.main.get("vega_lite_chart")) == 1
    side = " ".join(m.value for m in at.sidebar.markdown)
    assert "ebikeshop.bikes" in side and "mechanic_pay" not in side


def test_decline_renders_without_approval_button():
    at, _ = start()
    at.chat_input[0].set_value("What is the mechanic hourly wage?").run()
    assert not at.exception and any("cannot be answered" in w.value for w in at.warning)
    assert not [b for b in at.button if b.label == "Approve & run"]


def test_provider_timeout_shows_error_and_retry_creates_new_run():
    state = {"fail": True}

    def rules(text, kind):
        from nl2sql.qa.session import ProviderError
        return ProviderError("APITimeoutError: timed out") if state["fail"] else demo_rules(text, kind)
    at, _ = start(rules)
    at.chat_input[0].set_value("How many bikes by type?").run()
    assert any("Provider error" in e.value for e in at.error)
    state["fail"] = False
    [b for b in at.button if b.label.startswith("Retry")][0].click().run()
    assert not at.exception
    sess = at.session_state["qa_session"]
    assert len(sess.order) == 2 and sess.runs[sess.order[1]].parent_run_id == sess.order[0]
    [b for b in at.button if b.label == "Approve & run"][0].click().run()
    assert len(at.main.dataframe) == 1


def test_reject_button():
    at, eng = start()
    at.chat_input[0].set_value("How many bikes by type?").run()
    [b for b in at.button if b.label == "Reject"][0].click().run()
    assert any("rejected" in i.value for i in at.info) and not at.main.dataframe


def test_default_boot_builds_embedded_db_without_any_llm_call():
    """No injected engine: the app starts its own embedded Postgres + LLMChat (lazy, so no request is made until a question is asked)."""
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.exception
    side = " ".join(m.value for m in at.sidebar.markdown)
    assert "ebikeshop.jobs" in side and "mechanic_pay" not in side and "`D6`" in side
