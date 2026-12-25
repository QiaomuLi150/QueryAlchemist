"""The scorer itself (version 2): what it must catch and what it must accept. Real PostgreSQL, scripted model."""
from nl2sql.consultant import trajectory as TJ
from nl2sql.consultant.evaluate import score_dataset
from tests.test_m22 import GOOD_SQL, Script, ask, db, extracted, make, need, plan  # noqa: F401  (db is a fixture)

REFERENCE = {"grain": "applicant", "key": ["sk_id_curr"], "target": True,
             "population": ["SELECT sk_id_curr FROM hc.application WHERE name_contract_type = 'Cash loans' AND target IS NOT NULL"], "columns": []}
COUNT_NO_CREDITS = ("SELECT count(*) FROM hc.application a WHERE a.name_contract_type = 'Cash loans' AND a.target IS NOT NULL "
                    "AND NOT EXISTS (SELECT 1 FROM hc.bureau b WHERE b.sk_id_curr = a.sk_id_curr)")


def run(db, tmp_path, dataset_sql):
    c, s = make(db, tmp_path)
    s.actions += [{"action": "plan", "reply": "Plan.", "plan": plan()}, ask("How many have no bureau credits?")]
    s.sql.append(GOOD_SQL)
    s.dataset_sql.append(dataset_sql)
    sc = {"id": "E1", "category": "followup", "expect": "dataset", "reference": REFERENCE,
          "turns": [{"say": "dataset for cash loans"}, {"build": True}, {"approve": True}, {"say": "how many of them have no bureau credits?"}],
          "checks": [{"turn": 3, "reply_numbers_sql": COUNT_NO_CREDITS}, {"turn": 3, "scope": "dataset"}]}
    return TJ.score(db.reader_dsn, sc, c, TJ.drive(c, sc))


def test_a_right_follow_up_passes_and_is_reported_apart_from_the_dataset(db, tmp_path):
    out = run(db, tmp_path, "SELECT COUNT(*) FROM dataset WHERE bureau_credits = 0")
    assert out["correct"] and out["dataset_correct"] and out["failure_class"] == "none", out
    assert out["followups"] == [{"turn": 3, "correct": True, "from_query": True, "doubted": False}]


def test_a_number_that_only_appears_in_the_sql_text_does_not_count(db, tmp_path):
    with __import__("psycopg").connect(db.reader_dsn) as con:
        n = con.execute(COUNT_NO_CREDITS).fetchone()[0]
    out = run(db, tmp_path, f"SELECT COUNT(*) FROM dataset WHERE bureau_credits > 0 AND {n} = {n}")        # wrong answer, right number in the text
    assert not out["correct"] and out["dataset_correct"], out
    assert out["followups"][0]["correct"] is False and "query result" in " ".join(out["failures"])


def test_any_stated_formulation_of_a_column_is_accepted(db, tmp_path):
    c, _ = extracted(db, tmp_path)
    ds = c.ws.get("dataset")
    col = {"label": "credits", "sql_any": ["SELECT sk_id_curr, -1 FROM hc.application",
                                           "SELECT sk_id_curr, count(*) FROM hc.bureau GROUP BY 1"], "missing_is_zero": True}
    out = score_dataset(db.reader_dsn, {**REFERENCE, "columns": [col]}, ds)
    assert out["correct"] and out["unverified_columns"] == ["amt_income_total"], out


def test_a_known_logic_error_fails_even_in_a_column_the_reference_does_not_list(db, tmp_path):
    c, s = extracted(db, tmp_path)
    c.ws.get("dataset")["sql"] = ("SELECT a.sk_id_curr, (SELECT SUM(amt_instalment) FROM hc.installments_payments p WHERE p.sk_id_curr = a.sk_id_curr) "
                                  "AS due FROM hc.application a")
    sc = {"id": "E2", "category": "direct", "expect": "dataset", "turns": [], "reference": REFERENCE}
    out = TJ.score(db.reader_dsn, sc, c, {"turns": []})
    assert not out["correct"] and any("logic error" in f for f in out["failures"]), out


def test_failures_are_classed():
    assert TJ.failure_class([], {"turns": []}) == "none"
    assert TJ.failure_class(["SCORER ERROR x"], {"turns": []}) == "evaluator"
    assert TJ.failure_class(["no data"], {"turns": [{"error": "ProviderError: timed out"}]}) == "infrastructure"
    assert TJ.failure_class(["no data"], {"turns": [], "stopped": "calls ceiling for phase x reached"}) == "infrastructure"
    assert TJ.failure_class(["wrong rows"], {"turns": [{}]}) == "product"


def blocked_run(db, tmp_path, population):
    """The checker wrongly or rightly reports an open requirement; the simulated user accepts the partial plan."""
    c, s = make(db, tmp_path)
    s.actions += [{"action": "plan", "reply": "Plan.", "plan": plan()}]
    # M24: an ESTABLISHED open requirement (the stated 90 days is nowhere in the plan); a checker's verdict alone no longer blocks
    s.checks.append([need("dataset for cash loans with credits of the last 90 days", ["column:bureau_credits"]) |
                     {"binds": [{"column": "bureau_credits", "field": "window_days", "value": "90", "condition_column": "", "op": ""}]}])
    s.sql.append(GOOD_SQL)
    sc = {"id": "E3", "category": "direct", "expect": "dataset", "turns": [{"say": "dataset for cash loans with credits of the last 90 days"}, {"build": True}, {"approve": True}],
          "reference": {**REFERENCE, "population": [population]}}
    tr = TJ.drive(c, sc)
    return tr, TJ.score(db.reader_dsn, sc, c, tr)


def test_withholding_sql_for_a_right_plan_is_counted_as_a_false_block(db, tmp_path):
    tr, out = blocked_run(db, tmp_path, REFERENCE["population"][0])
    assert len(tr["blocks"]) == 1 and out["blocks"] == 1 and out["false_block"] and not out["correct"], out
    assert out["dataset_correct"] and not out["silent_omission"]


def test_a_block_on_a_wrong_plan_is_not_a_false_block(db, tmp_path):
    tr, out = blocked_run(db, tmp_path, "SELECT sk_id_curr FROM hc.application")
    assert out["blocks"] == 1 and not out["false_block"] and not out["dataset_correct"] and not out["silent_omission"], out


def test_a_wrong_dataset_delivered_without_warning_is_a_silent_omission(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "Plan.", "plan": plan()})
    s.sql.append(GOOD_SQL)
    sc = {"id": "E4", "category": "direct", "expect": "dataset", "turns": [{"say": "dataset"}, {"build": True}, {"approve": True}],
          "reference": {**REFERENCE, "population": ["SELECT sk_id_curr FROM hc.application"]}}
    out = TJ.score(db.reader_dsn, sc, c, TJ.drive(c, sc))
    assert out["silent_omission"] and not out["correct"]


def test_a_call_that_never_returns_is_still_metered(tmp_path):
    from nl2sql.consultant.ledger import MeteredChat, totals

    def killed(messages, schema=None):
        raise SystemExit("process killed")
    path = tmp_path / "l.jsonl"
    ok = MeteredChat(lambda m, schema=None: "x", path, "a", "m22.2b-development")
    ok([])
    with __import__("pytest").raises(SystemExit):
        MeteredChat(killed, path, "b", "m22.2b-development")([])
    path.write_text(path.read_text() + '{"id": "zzz", "attempt": true, "ts": 1, "start": "c", "phase": "m22.2b-development", "ok": false, "seconds": 0, "prompt_tokens": 0, "completion_tokens": 0}\n')
    t = totals(path)
    assert t["calls"] == 3 and t["starts"] == 3 and t["failed_calls"] == 2, t


def test_the_m223_live_check_cannot_spend_more_than_sixty_calls_or_four_starts(tmp_path):
    from nl2sql.consultant import ledger
    assert ledger.phase_limit("m22.3-live") == {"starts": 4, "calls": 60, "prompt_tokens": 1_000_000, "completion_tokens": 250_000, "seconds": 4_000}
    path = tmp_path / "l.jsonl"
    for start in "abc":                                                           # three conversations share the 60 calls
        chat = ledger.MeteredChat(lambda m, schema=None: "x", path, start, "m22.3-live", per_trajectory=False)
        for _ in range(20):
            chat([])
    assert ledger.totals(path)["calls"] == 60
    with __import__("pytest").raises(ledger.CeilingReached, match="calls ceiling"):
        ledger.MeteredChat(lambda m, schema=None: "x", path, "a", "m22.3-live", per_trajectory=False)([])
    assert ledger.totals(path)["calls"] == 60                                     # the refused call was not made
    other = tmp_path / "other.jsonl"                                              # a fresh ledger: four starts are allowed, the fifth is refused
    for s in "abcd":
        ledger.MeteredChat(lambda m, schema=None: "x", other, s, "m22.3-live", per_trajectory=False)([])
    with __import__("pytest").raises(ledger.CeilingReached, match="starts ceiling"):
        ledger.MeteredChat(lambda m, schema=None: "x", other, "e", "m22.3-live", per_trajectory=False)([])
    assert ledger.totals(other)["starts"] == 4
    with __import__("pytest").raises(ledger.CeilingReached):                      # every other phase stays closed or unchanged
        ledger.phase_limit("m22.3-something-else")


def test_the_development_ceiling_stops_calls(tmp_path, monkeypatch):
    from nl2sql.consultant import ledger
    monkeypatch.setitem(ledger.M222B_DEVELOPMENT, "calls", 2)
    chat = ledger.MeteredChat(lambda m, schema=None: "x", tmp_path / "l.jsonl", "a", "m22.2b-development")
    chat([]), chat([])
    with __import__("pytest").raises(ledger.CeilingReached):
        chat([])
