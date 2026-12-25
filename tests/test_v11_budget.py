"""V1.1 / A: the planning request is held to the input-token budget by a ladder of reductions; what the user typed, the plan and the identity of every delivery are never
reduced; when the essential state cannot fit, the turn stops, sends nothing and says so. Real PostgreSQL (for the catalogue), scripted model."""
import json
import os

import pytest

from nl2sql.consultant import budget as BG
from nl2sql.consultant import service as SV
from nl2sql.consultant.data import LendingDB
from nl2sql.qa.session import PUBLISHED
from tests.test_m22 import GOOD_SQL, make, plan


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("v11a"), applicants=300, unlabeled=30) as d:
        yield d


def delivered(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    assert c.approve(c.run().run_id)["action"] == "published" and c.run().state == PUBLISHED
    return c, s


LONG = ("Keep ONLY applicants whose annual income amt_income_total is strictly greater than 137500.50 and strictly less than 412999.75, with a known target, "
        "days_birth between -21900 and -10950 inclusive. " * 3 + "Do not include any unrequested columns. END-OF-REQUIREMENT")


def test_a_long_user_message_reaches_the_model_whole_in_the_window_and_in_the_earlier_list(db, tmp_path):
    c, s = make(db, tmp_path)
    assert len(LONG) > 600
    c.ws.say("user", LONG)
    for i in range(15):                                                 # pushes it out of the 14-message window into the EARLIER USER MESSAGES list
        c.ws.say("assistant", f"reply {i}")
        c.ws.say("user", f"short question {i}")
    ctx = c._messages("and now?")[1]["content"]
    assert LONG in ctx and "EARLIER USER MESSAGES" in ctx and c.context_log[-1]["refused"] is False
    c2, _ = make(db, tmp_path / "b")
    c2.ws.say("user", LONG)
    c2.ws.say("assistant", "ok")
    assert LONG in c2._messages("next")[1]["content"]                    # inside the window: not cut at 600 characters


def test_the_ladder_goes_down_one_rung_at_a_time_and_records_it(db, tmp_path, monkeypatch):
    c, s = delivered(db, tmp_path)
    sizes = []
    for rung_budget in (10 ** 6,):
        monkeypatch.setattr(SV, "PROMPT_TOKENS", rung_budget)
        monkeypatch.setattr(SV, "PROMPT_CHARS", 10 ** 7)
        c._messages("x")
        sizes.append(c.context_log[-1])
    assert sizes[0]["rung"] == 0 and sizes[0]["state_level"] == 0 and sizes[0]["compact"] is False
    full = sizes[0]["tokens"]
    monkeypatch.setattr(SV, "PROMPT_TOKENS", full - 1)                    # one token short of the full request: the next rung
    c._messages("x")
    assert c.context_log[-1]["rung"] >= 1 and c.context_log[-1]["tokens"] < full and not c.context_log[-1]["refused"]
    monkeypatch.setattr(SV, "PROMPT_TOKENS", 600)
    with pytest.raises(BG.ContextBudgetExceeded):
        c._messages("x")
    assert c.context_log[-1]["refused"] and c.context_log[-1]["rung"] == len(SV.LADDER) - 1


def test_state_levels_reduce_only_what_they_say_and_keep_the_mandatory_lines(db, tmp_path):
    c, s = delivered(db, tmp_path)
    full = c._state_text(0).split("\n")
    must = [x for x in full if x.startswith(("OBJECTIVE", "CURRENT PLAN", "SQL STATUS", "EXTRACTED DATASET", "- D1:", "DELIVERED DATASETS"))]
    assert must and any(x.startswith("- D1:") for x in full)
    assert c._state_text(0) == c._state_text()                           # level 0 is the V1 text
    for level in (1, 2, 3, 4):
        text = c._state_text(level, "skew income")
        lines = text.split("\n")
        for m in must:
            key = m.split(" | columns")[0]
            assert any(x.startswith(key) for x in lines), (level, key)
        assert len(text) <= len(c._state_text(level - 1, "skew income")), level
    assert "PROFILE: {" in c._state_text(0) and "PROFILE (reduced to fit the request; only the skew" in c._state_text(1)
    prof = c.ws.get("dataset")["profile"]
    skew = [f"{x['column']}={x['skew']}" for x in prof["columns"] if x.get("skew") is not None]
    assert all(k in c._state_text(1) for k in skew)                       # every skew value of the profile survives its reduction
    checks = c.ws.get("validation")["checks"]
    t2 = c._state_text(2)
    for ck in checks:
        assert (f"{ck['id']}={ck['status']}" in t2) and (ck["status"] == "pass" or f"({ck['detail']})" in t2)      # a check that did not pass keeps its detail


def test_a_request_over_budget_even_at_the_last_rung_sends_nothing_and_says_so(db, tmp_path, monkeypatch):
    c, s = delivered(db, tmp_path)
    plan_before, n_model, seen = json.dumps(c.ws.plan, sort_keys=True), c.usage["consultant_calls"], len(s.seen)
    monkeypatch.setattr(SV, "PROMPT_TOKENS", 800)
    out = c.send("what is the skew of the income column?")
    assert out["action"] == "context_budget_exceeded" and out["message"] == SV.BUDGET_REFUSAL
    assert c.ws.messages[-1]["text"] == SV.BUDGET_REFUSAL and c.ws.messages[-2]["text"] == "what is the skew of the income column?"      # the user's words stay recorded
    assert c.usage["consultant_calls"] == n_model and len(s.seen) == seen                                                              # nothing was sent to any model
    assert json.dumps(c.ws.plan, sort_keys=True) == plan_before and c.ws.deliveries and c.error == "" and c._retry is None
    assert c.context_log[-1]["refused"] is True


def test_completions_and_refusals_are_counted_apart(db, tmp_path, monkeypatch):
    c, s = make(db, tmp_path)
    s.actions += [{"action": "reply", "reply": "ok", "topics": [], "facts": []}] * 2
    c.send("hello there")
    monkeypatch.setattr(SV, "PROMPT_TOKENS", 300)
    c.send("one more")
    log = [x for x in c.context_log if "rung" in x]
    assert [x["refused"] for x in log] == [False, True] and len(s.actions) == 1


def test_a_follow_up_inside_one_turn_is_held_to_the_same_budget(db, tmp_path, monkeypatch):
    c, s = make(db, tmp_path)
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "word " * 20000}]
    with pytest.raises(BG.ContextBudgetExceeded):
        c._within(msgs)
    assert c._within(msgs[:1] + [{"role": "user", "content": "short"}]) and c.context_log[-1]["refused"] is False


def test_the_estimate_orders_text_sanely_and_exact_mode_is_optional(monkeypatch):
    assert BG.estimate("") == 1 and BG.estimate("12345") > BG.estimate("hello") and BG.estimate("请为每个申请人") > BG.estimate("for each applicant")
    monkeypatch.delenv("QA_TOKENIZER_DIR", raising=False)
    assert BG.count(["a b", "c"])[1] == "estimate"
    monkeypatch.setenv("QA_TOKENIZER_DIR", "/nonexistent")
    assert BG.count(["a b", "c"])[1] == "estimate"                          # a missing tokenizer falls back, it does not fail


def test_the_logged_size_is_the_size_of_the_request_actually_built(db, tmp_path):
    """The ladder measures each large part once and adds them; the request it returns must have exactly the logged number of characters and (estimate mode) the same estimate to within rounding."""
    c, s = delivered(db, tmp_path)
    for text in ("what is the skew of income?", "x"):
        msgs = c._messages(text)
        e = c.context_log[-1]
        assert e["chars"] == sum(len(m["content"]) for m in msgs)
        whole = BG.count([m["content"] for m in msgs])[0]
        assert e["count"] == BG.status()[0] and abs(whole - e["tokens"]) <= (0 if e["count"] == "exact" else 4), (whole, e["tokens"], e["count"])


def test_the_exact_count_branch_of_the_ladder_works_with_a_stand_in_counter(db, tmp_path, monkeypatch):
    """The tokenizer package is absent from the pinned environment, so the exact branch cannot run for real here; with a stand-in counter (one token per 4 characters) it must make the same decisions
    as the estimate branch does: descend while over budget, send the first rung that fits, refuse when none does, and log the counting mode."""
    c, s = delivered(db, tmp_path)
    monkeypatch.setattr(BG, "exact_available", lambda: True)
    monkeypatch.setattr(BG, "count", lambda contents: (sum(len(x) for x in contents) // 4, "exact"))
    monkeypatch.setattr(SV, "PROMPT_CHARS", 10 ** 7)
    monkeypatch.setattr(SV, "PROMPT_TOKENS", 10 ** 6)
    msgs = c._messages("x")
    full = c.context_log[-1]
    assert full["count"] == "exact" and full["rung"] == 0 and full["tokens"] == sum(len(m["content"]) for m in msgs) // 4
    monkeypatch.setattr(SV, "PROMPT_TOKENS", full["tokens"] - 1)
    c._messages("x")
    assert c.context_log[-1]["rung"] >= 1 and c.context_log[-1]["tokens"] < full["tokens"]
    monkeypatch.setattr(SV, "PROMPT_TOKENS", 500)
    with pytest.raises(BG.ContextBudgetExceeded):
        c._messages("x")
    assert c.context_log[-1]["refused"] and c.context_log[-1]["count"] == "exact"
