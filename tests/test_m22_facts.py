"""M22.3-R3, invariant B: every authoritative fact is built from the observations that actually contributed to it, from a checked and eligible dataset, and keeps an immutable identity.

Independent references: each value, numerator, denominator, group size and missing count is recomputed with pandas (and, for the delivered extract, directly in PostgreSQL) and compared with the
fact. The independent review's control (330 rows, 300 known outcomes, 24 positive: a rate of 24/300 = 8.0%, never 24/330) is reproduced. Real PostgreSQL (disposable), scripted model, no live calls."""
import copy

import numpy as np
import pandas as pd
import psycopg
import pytest

from nl2sql.consultant import dataset as D
from nl2sql.consultant import facts as F
from nl2sql.consultant import service as S
from nl2sql.consultant.data import READER, LendingDB
from tests.test_m22 import GOOD_SQL, ask, col, make, plan
from tests.test_m22_restore import deliver, revise


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("facts"), applicants=300, unlabeled=30) as d:
        yield d


def by(facts, column, group, metric):
    return next(f for f in facts if (f.column, f.group, f.metric) == (column, group, metric))


# ------------------------------------------------------------------ the denominator is the observations that contributed
def test_the_outcome_rate_is_over_the_known_outcomes_not_over_all_rows(db, tmp_path):
    """The review's control: all current applicants, unknown outcomes included. The rate is positives over known outcomes (24/300 on this fixture), the unknowns are counted apart."""
    c, s = make(db, tmp_path)
    every = plan(grain="applicant", approach_type="descriptive", population="all current applicants", population_filter="", include_unknown_outcomes=True,
                 columns=[col("amt_income_total", "reported income", "hc.application.amt_income_total")])
    s.actions.append({"action": "plan", "reply": "all applicants", "plan": every})
    c.send("Keep every current applicant including unknown outcomes. Include reported income and the observed target.")
    deliver(c, s, "SELECT sk_id_curr, target, amt_income_total FROM hc.application")
    with psycopg.connect(db.admin_dsn) as a:
        total, known, positive = a.execute("SELECT count(*), count(target), count(*) FILTER (WHERE target = 1) FROM hc.application").fetchone()
    assert (total, known) == (330, 300) and 0 < positive < known
    f = by(c._facts(), "", "", "outcome_rate")
    assert (f.numerator, f.denominator, f.missing, f.group_size, f.population_size) == (positive, 300, 30, 330, 330)
    assert f.value == pytest.approx(positive / 300, abs=1e-4) and abs(f.value - positive / 330) > 1e-3
    assert f"{positive} of 300 with a known outcome; 30 unknown" in F.text(f) and "330" not in F.basis(f)


def test_every_fact_equals_an_independent_recomputation_over_its_own_observations(db, tmp_path):
    rng = np.random.default_rng(7)
    n = 400
    df = pd.DataFrame({"sk_id_curr": range(n), "target": rng.choice([0, 1, np.nan], n, p=[.55, .25, .2]),
                       "income": np.where(rng.random(n) < .15, np.nan, rng.normal(100, 30, n).round(2)),
                       "visits": rng.integers(0, 6, n), "kind": rng.choice(["a", "b", "c"], n)})
    c, _ = make(db, tmp_path)
    p = plan(columns=[col("income", "income", "hc.application.amt_income_total"), col("visits", "visits", "hc.application.cnt_children"), col("kind", "kind", "hc.application.code_gender")])
    prof = D.profile(p, df, c.disc)
    ds = {"profile": prof, "n_rows": n, "complete": True}
    facts = F.from_dataset(ds, {"population": "everyone"}, "D1", True, {"ok": True, "unplanned": []})
    y = df["target"]
    # overall: positives / known, unknowns counted apart
    o = by(facts, "", "", "outcome_rate")
    assert (o.numerator, o.denominator, o.missing, o.population_size) == (y.sum(), y.notna().sum(), y.isna().sum(), n) and o.value == pytest.approx(y.sum() / y.notna().sum(), abs=1e-4)
    # a column with missing values: mean over the observed, missing counted, correlation over the complete pairs
    m = by(facts, "income", "", "mean")
    assert m.value == pytest.approx(df["income"].mean(), abs=1e-2) and (m.denominator, m.missing) == (df["income"].notna().sum(), df["income"].isna().sum())
    pairs = (df["income"].notna() & y.notna()).sum()
    corr = by(facts, "income", "", "corr_with_outcome")
    assert corr.denominator == pairs and corr.value == pytest.approx(df["income"].corr(y), abs=1e-4)
    w1, w0 = by(facts, "income", "", "mean_when_outcome_1"), by(facts, "income", "", "mean_when_outcome_0")
    assert w1.denominator == ((y == 1) & df["income"].notna()).sum() and w0.denominator == ((y == 0) & df["income"].notna()).sum()
    assert w1.value == pytest.approx(df.loc[y == 1, "income"].mean(), abs=1e-2)
    # a group: rows in the group, known outcomes in it, positives among them
    for g in df["kind"].unique():
        mine = df[df["kind"] == g]
        f = by(facts, "kind", g, "outcome_rate")
        assert (f.group_size, f.denominator, f.numerator, f.missing) == (len(mine), mine["target"].notna().sum(), mine["target"].sum(), mine["target"].isna().sum())
        assert f.value == pytest.approx(mine["target"].sum() / mine["target"].notna().sum(), abs=1e-4)
    for f in [x for x in facts if x.metric == "outcome_rate" and x.group and x.column == "visits"]:
        assert f.denominator is not None and f.numerator is not None and f.numerator <= f.denominator <= f.group_size
        assert f.value == pytest.approx(f.numerator / f.denominator, abs=1e-4)
    assert all(f.numerator is None or f.denominator is None or f.value == pytest.approx(f.numerator / f.denominator, abs=1e-3) for f in facts if f.metric == "outcome_rate")
    assert by(facts, "income", "", "missing_pct").numerator == df["income"].isna().sum()


# ------------------------------------------------------------------ eligibility
def test_an_unplanned_output_is_never_a_fact_even_though_it_is_in_the_rows(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    deliver(c, s, GOOD_SQL.replace("a.amt_income_total, ", "a.amt_income_total, a.amt_credit AS credit_copy, "))
    ds, v = c.ws.get("dataset"), c.ws.get("validation")
    assert "credit_copy" in ds["columns"] and v["unplanned"] == ["credit_copy"] and any(x["column"] == "credit_copy" for x in ds["profile"]["columns"])
    assert not any(f.column == "credit_copy" for f in c._facts()) and any(f.column == "amt_income_total" for f in c._facts())
    assert c._resolve_fact("D1.F9999") is None
    assert not any("credit_copy" in F.text(f) for f in F.catalog(c._facts()))


def test_a_dataset_that_failed_its_checks_or_was_never_checked_yields_no_facts(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    s.sql.append(GOOD_SQL + " AND a.amt_income_total > 200000")                                    # fails the population check: withheld, never delivered
    c.generate_sql()
    assert c.approve(c.run().run_id)["action"] == "unverified"
    assert c.ws.get("dataset") is None and c._facts() == [] and F.from_dataset({"profile": {}, "n_rows": 1}, c.ws.plan, "D1", True, None) == [] \
        and F.from_dataset({"profile": {}, "n_rows": 1}, c.ws.plan, "D1", True, {"ok": False}) == []


def test_an_incomplete_but_checked_delivery_labels_every_fact(db, tmp_path):
    cut = F.from_dataset({"profile": {"rows": 10, "outcome_rate": .1, "outcome_known": 10, "outcome_positive": 1, "outcome_unknown": 0, "columns": []}, "n_rows": 10, "complete": False},
                         {"population": "p"}, "D3", True, {"ok": True})
    assert all(not f.complete for f in cut) and "INCOMPLETE" in F.text(cut[1]) and "INCOMPLETE" in F.render(cut, [])


# ------------------------------------------------------------------ immutable identity
def two_deliveries(db, tmp_path):
    c, s = make(db, tmp_path)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
    c.send("predict repayment trouble for cash loans")
    deliver(c, s, GOOD_SQL)
    s.actions.append(revise(population_filter="name_contract_type = 'Cash loans' AND amt_income_total > 150000", population="cash loans with income above 150000"))
    c.send("only applicants with income above 150000")
    deliver(c, s, GOOD_SQL.replace("a.target IS NOT NULL", "a.target IS NOT NULL AND a.amt_income_total > 150000"))
    return c, s


def test_a_fact_id_always_means_the_fact_of_its_own_delivery(db, tmp_path):
    c, s = two_deliveries(db, tmp_path)
    d1, d2 = (by(c._delivery_facts(d, False), "", "", "rows") for d in c.ws.deliveries)
    assert (d1.id, d2.id) == ("D1.F1", "D2.F1") and d1.value != d2.value                           # the same display name in two deliveries: two facts, two ids
    assert c._resolve_fact("D1.F1").value == d1.value and c._resolve_fact("D2.F1").value == d2.value
    assert all(f.delivery == "D2" for f in c._facts()) and {f.id.split(".")[0] for f in F.catalog(c._facts())} == {"D2"}      # only the delivery on screen is offered
    assert [f.id for f in c._facts()] == [f"D2.F{i + 1}" for i in range(len(c._facts()))]            # numbered in a fixed order that belongs to the delivery


def test_an_old_citation_resolves_to_its_own_fact_or_is_rejected_never_to_a_current_one(db, tmp_path, monkeypatch):
    c, s = two_deliveries(db, tmp_path)
    old, new = c._resolve_fact("D1.F1"), c._resolve_fact("D2.F1")
    assert old.delivery == "D1" and old.value != new.value
    def cite():
        s.actions.append({"action": "reply", "facts": ["D1.F1"]})
        c.send("what was the earlier count?")
        return c.ws.messages[-1]["text"]
    kept = cite()
    assert "[D1.F1;" in kept and f"{int(old.value):,}" in kept and f"{int(new.value):,}" not in kept.split("[D1.F1;")[0]
    monkeypatch.setattr(S, "KEPT", 1)                                                               # D1 is no longer retained: the citation is rejected, never rebound
    c.registry.evict("D1")
    assert c._resolve_fact("D1.F1") is None
    kept = cite()
    assert "[D1.F1;" not in kept and "no longer be brought back" in kept


def test_a_citation_of_a_delivery_whose_access_changed_is_rejected(db, tmp_path):
    c, s = two_deliveries(db, tmp_path)
    assert c._resolve_fact("D1.F1") is not None
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute(f"REVOKE SELECT ON hc.bureau FROM {READER}")
    try:
        assert c._resolve_fact("D1.F1") is None and c._resolve_fact("D2.F1") is None
    finally:
        with psycopg.connect(db.admin_dsn, autocommit=True) as a:
            a.execute(f"GRANT SELECT ON hc.bureau TO {READER}")


@pytest.mark.parametrize("bad", ["D0.F1", "D9.F1", "D1.F0", "D1.F99999", "F1", "D1.F1x", "d1.f1", "D1.F-1"])
def test_ids_that_name_nothing_resolve_to_nothing(db, tmp_path, bad):
    c, s = two_deliveries(db, tmp_path)
    assert c._resolve_fact(bad) is None
