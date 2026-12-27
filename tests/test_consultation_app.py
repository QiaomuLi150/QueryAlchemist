"""The Streamlit demonstration: the whole workflow through the real page, the original database in a real PostgreSQL, the scripted demo model (no inference server)."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from tests.consultation_support import need_pg

pytestmark = need_pg
APP = str(Path(__file__).resolve().parents[1] / "app" / "consultation_app.py")


def say(at, text):
    at.chat_input[0].set_value(text).run()
    assert not at.exception, at.exception
    return " ".join(m.value for m in at.markdown)


def test_the_page_runs_the_whole_workflow_on_the_original_database():
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    assert not at.exception, at.exception
    assert at.title[0].value == "AI Data Consultant" and any("verified (100 tables, 950 columns, 10,000 rows, 140 foreign keys)" in c.value for c in at.caption)
    assert "Account-level delinquency risk" in say(at, "Recommend approaches for delinquency risk")
    spec = say(at, "Write a specification for a delinquency dataset")
    assert "Specification v" in spec and "Data feasibility (computed from the catalogue, not by the model)" in spec
    prop = say(at, "extract")
    assert "has **not** run" in prop
    approve = [b for b in at.button if b.label.startswith("Approve and run exactly this statement")]
    assert len(approve) == 1
    approve[0].click().run()
    assert not at.exception, at.exception
    assert "The statement ran: 100 row(s)" in " ".join(m.value for m in at.markdown)
    assert at.dataframe and any(t for t in at.table)                                           # the delivered rows and the per-property verification report
    assert any(b.label.startswith("This is the definition I meant") for b in at.button)
    assert "Modelling guidance (written by the model from the dataset profile; not verified)" in say(at, "guide me")
    side = " ".join(str(x) for x in at.sidebar.markdown)
    assert "Model requests" in side or at.sidebar.metric


def test_every_model_request_of_the_page_workflow_was_bounded():
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    say(at, "Recommend approaches for delinquency risk")
    say(at, "Write a specification for a delinquency dataset")
    say(at, "extract")
    c = at.session_state["consultation"]
    assert c.gateway.log and all(r.tokens <= c.gateway.max_request_tokens and len(r.tables_named) <= 30 for r in c.gateway.log)
    assert {"decide", "sql"} <= {r.path for r in c.gateway.log}
