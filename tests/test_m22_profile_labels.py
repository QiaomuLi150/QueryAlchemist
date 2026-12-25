"""M22.3 live finding (A09): asked "applicants with more bureau credits seem to default less - does that mean bureau credit protects against default?", the live model answered with free text and wrote
"zero records 9.8%, 1-4 records 7.6%". Both numbers were in the profile it was shown, but 9.8% is the rate of the bin "(-0.001, 1.0]" (0 or 1 records; the rate for zero is 10.5%) and 7.6% the rate of
"(1.0, 4.0]" (2 to 4 records; 1 to 4 is 7.95%). The claim screen checks that a number was shown, not what it belongs to. Two deterministic repairs: the profile names the bins of a column of whole numbers by the whole
numbers they hold and computes the rate for exactly zero; the prompt routes "does that mean ..." to the guide and tells the model to name groups as the profile names them."""
import numpy as np
import pandas as pd

from nl2sql.consultant import consultant as C
from nl2sql.consultant import dataset as D


class _Disc:                                                          # profile() only asks which columns are keys
    pass


def _profile(df, monkeypatch):
    monkeypatch.setattr(D, "keys_of", lambda plan, disc: ["sk_id_curr"])
    plan = {"grain": "applicant", "target": "hc.application.target"}
    return {c["column"]: c for c in D.profile(plan, df, _Disc())["columns"]}


def frame(counts_zero=400, seed=1):
    """A count that is 0 for 400 rows and 1..10 for the rest; the outcome rate falls as the count rises, so every group has its own rate."""
    rng = np.random.default_rng(seed)
    n = np.concatenate([np.zeros(counts_zero), rng.integers(1, 11, 2000)]).astype(int)
    rate = np.where(n == 0, 0.30, np.where(n == 1, 0.20, np.where(n <= 4, 0.10, 0.05)))
    return pd.DataFrame({"sk_id_curr": range(len(n)), "target": (rng.random(len(n)) < rate).astype(int), "n_records": n})


def test_bins_of_whole_numbers_are_named_by_the_whole_numbers_they_hold(monkeypatch):
    df = frame()
    col = _profile(df, monkeypatch)["n_records"]
    ranges = [b["range"] for b in col["outcome_rate_by_quartile"]]
    assert ranges[0].startswith("0 to ") and not any("(" in r or "]" in r or "." in r for r in ranges), ranges             # no "(1.0, 4.0]"
    # each bin is exactly the whole numbers it names, and its rows and rate are those of that group
    for b in col["outcome_rate_by_quartile"]:
        lo, _, hi = b["range"].partition(" to ")
        low, high = int(lo), int(hi or lo)
        group = df[(df["n_records"] >= low) & (df["n_records"] <= high)]
        assert b["rows"] == len(group) and abs(b["rate"] - round(group["target"].mean(), 4)) < 1e-9, (b, len(group))
    assert sum(b["rows"] for b in col["outcome_rate_by_quartile"]) == len(df)                                              # the bins neither overlap nor lose rows


def test_the_rate_for_exactly_zero_is_computed_not_approximated_from_a_bin(monkeypatch):
    df = frame()
    col = _profile(df, monkeypatch)["n_records"]
    zero, some = df[df["n_records"] == 0], df[df["n_records"] > 0]
    assert col["zero_rows"] == len(zero) == 400
    assert col["outcome_rate_when_zero"] == round(zero["target"].mean(), 4) and col["outcome_rate_when_nonzero"] == round(some["target"].mean(), 4)
    first = col["outcome_rate_by_quartile"][0]
    assert first["rate"] != col["outcome_rate_when_zero"] and first["range"] != "0"                                       # the first bin holds more than the zeros, and says so


def test_no_zero_group_when_there_are_too_few_zeros_or_only_zeros(monkeypatch):
    few = _profile(frame(counts_zero=5), monkeypatch)["n_records"]
    assert "outcome_rate_when_zero" not in few and "zero_rows" not in few
    only = pd.DataFrame({"sk_id_curr": range(100), "target": [0, 1] * 50, "n_records": [0] * 100, "other": list(range(100))})
    assert "outcome_rate_when_zero" not in _profile(only, monkeypatch).get("n_records", {})


def test_a_column_with_decimals_keeps_its_interval_labels_and_gains_the_row_counts(monkeypatch):
    rng = np.random.default_rng(3)
    df = pd.DataFrame({"sk_id_curr": range(1000), "target": (rng.random(1000) < 0.1).astype(int), "age_years": rng.uniform(20, 70, 1000)})
    bins = _profile(df, monkeypatch)["age_years"]["outcome_rate_by_quartile"]
    assert all(b["range"].startswith("(") and b["range"].endswith("]") for b in bins) and sum(b["rows"] for b in bins) == 1000
    assert "outcome_rate_when_zero" not in _profile(df, monkeypatch)["age_years"]


def test_a_missing_value_is_never_counted_as_some(monkeypatch):
    df = frame()
    df.loc[df.index[:100], "n_records"] = np.nan                                                                           # 100 unknowns, 300 real zeros among the first 400
    col = _profile(df, monkeypatch)["n_records"]
    known = df.dropna(subset=["n_records"])
    assert col["zero_rows"] == int((known["n_records"] == 0).sum())
    assert col["outcome_rate_when_nonzero"] == round(known[known["n_records"] > 0]["target"].mean(), 4)


def test_the_prompt_sends_does_that_mean_questions_to_the_guide_and_names_groups_as_the_profile_does():
    s = C.SYSTEM
    assert "does that mean" in s and "association_vs_cause" in s and "also when the user quotes a pattern first" in s
    assert "you write no prose" in s and "guide topics" in s
    assert "you write no sentence about the data" in s and "facts" in s                                                    # the model does not write group rates: it selects computed facts by id
    assert C.ACTION_SCHEMAS["guide"] and "association_vs_cause" in C.GUIDE_TOPICS
