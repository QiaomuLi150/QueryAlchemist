"""The live-qualification harness itself: recording of every attempt (including failures), hard caps, and the comparison against reference results. No inference server is used."""
import datetime as dt
import decimal
import json

import pytest

from evaluation.live import harness as H
from evaluation.live.fake_server import serve
from nl2sql.qa.session import ProviderError

MSG = [{"role": "system", "content": "You write ONE PostgreSQL SELECT ..."}, {"role": "user", "content": "x"}]


def test_every_attempt_is_recorded_including_failures(tmp_path):
    srv, url = serve(fail_every=2)
    try:
        rec = H.Recorder(tmp_path / "r.json")
        chat = H.make_chat(url, "fake", rec, retries=0)
        out = chat(MSG, {"type": "object"})
        assert json.loads(out)["sql"]
        with pytest.raises(ProviderError):
            chat(MSG, {"type": "object"})
        a = rec.attempts
        assert [x["outcome"] for x in a] == ["ok", "error:InternalServerError"] and a[0]["path"] == "sql" and a[0]["prompt_tokens"] > 0 and a[1]["prompt_tokens"] == 0
        saved = json.loads((tmp_path / "r.json").read_text())
        assert saved["totals"]["requests"] == 2 and saved["totals"]["failed"] == 1       # persisted after every attempt
    finally:
        srv.shutdown()


def test_a_retry_after_a_transient_failure_counts_as_a_second_attempt(tmp_path):
    srv, url = serve(fail_every=2)
    try:
        rec = H.Recorder(tmp_path / "r.json")
        chat = H.make_chat(url, "fake", rec, retries=1)
        chat(MSG, {})                      # ok
        chat(MSG, {})                      # attempt 2 fails (500), retry (attempt 3) succeeds
        assert [x["outcome"] for x in rec.attempts] == ["ok", "error:InternalServerError", "ok"]
    finally:
        srv.shutdown()


def test_caps_stop_a_request_before_it_is_sent(tmp_path):
    srv, url = serve()
    try:
        rec = H.Recorder(tmp_path / "r.json", H.Caps(phases={"A": 2}, total_requests=10))
        chat = H.make_chat(url, "fake", rec)
        chat(MSG, {}); chat(MSG, {})
        with pytest.raises(H.BudgetExhausted):
            chat(MSG, {})
        assert len(rec.attempts) == 2                                           # the third was never sent
        rec.phase = "B"
        with pytest.raises(H.BudgetExhausted):                                  # a phase with no allowance sends nothing
            chat(MSG, {})
    finally:
        srv.shutdown()


def test_compare_distinguishes_wrong_population_duplicates_and_wrong_measures():
    ref_cols, ref = ["k", "n", "s"], [[1, 2, decimal.Decimal("5.50")], [2, 0, None], [3, 1, decimal.Decimal("1")]]
    same = H.compare(ref_cols, ref, ["k", "cnt", "total"], [[1, 2, 5.5], [2, 0, None], [3, 1, 1]], 1)
    assert same["correct_strict"] and same["columns"]["n"]["got"] == "cnt"
    zero = H.compare(ref_cols, ref, ["k", "n", "s"], [[1, 2, 5.5], [2, 0, 0], [3, 1, 1]], 1)
    assert not zero["correct_strict"] and zero["correct_relaxed"] and zero["columns"]["s"]["match"] == "relaxed_null_as_zero"
    dup = H.compare(ref_cols, ref, ["k", "n", "s"], [[1, 2, 5.5], [1, 2, 5.5], [2, 0, None], [3, 1, 1]], 1)
    assert dup["duplicate_rows"] == 1 and not dup["correct_strict"]
    fewer = H.compare(ref_cols, ref, ["k", "n", "s"], [[1, 2, 5.5], [3, 1, 1]], 1)
    assert fewer["key_set_match"] is False and fewer["missing_keys"] == ["(2.0,)"]
    wrong = H.compare(ref_cols, ref, ["k", "n", "s"], [[1, 3, 5.5], [2, 0, None], [3, 1, 1]], 1)
    assert wrong["columns"]["n"]["match"] == "none" and not wrong["correct_relaxed"]


def test_values_are_normalised():
    assert H.nv(decimal.Decimal("1.23456")) == 1.2346 and H.nv(dt.date(2026, 10, 31)) == "2026-10-31" and H.nv(None) is None and H.nv(True) is True
