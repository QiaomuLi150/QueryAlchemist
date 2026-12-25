"""Operator guard: a column whose own quoted words ask to divide one column by another is stopped, not given another operator.

The plan vocabulary has no row-level quotient (combine: difference, sum, product; divide_by is a constant). In the paired evaluation a request "divided by"
was planned as `combine: product` and published after 13 of 13 checks (EP1-D02, Article 4). Offline: real PostgreSQL on synthetic data, no model."""
import json
from pathlib import Path

import pytest

from nl2sql.consultant import consultant as C
from nl2sql.consultant.data import LendingDB
from tests.test_m22 import col, make, plan

RECORD = Path(__file__).resolve().parents[1] / "evaluation/evidence/live/ep1/attempt2/runs/EP1-D02__A0/record.json"
MARKER = "divide one column by another"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("lending"), applicants=400, unlabeled=40) as d:
        yield d


def recorded(name: str) -> dict:
    """A column of the plan recorded in the sealed per-run record of EP1-D02, as the model wrote it (operator, quote and all)."""
    c = next(c for c in json.loads(RECORD.read_text())["plan"]["columns"] if c["name"] == name)
    keep = ("name", "definition", "sources", "aggregation", "when_no_rows", "combine", "divide_by", "basis")
    return {**{k: c[k] for k in keep if k in c}, "filters": [], "window": None}


def problems_of(db, tmp_path, *columns):
    c, _ = make(db, tmp_path)
    return C.check_plan(plan(columns=list(columns)), c.disc)[1]


def test_the_recorded_failure_is_what_the_article_says():
    """The fixture is the real record: 'divided by' in the analyst's words, `product` in the plan, a multiplication in the SQL."""
    r = json.loads(RECORD.read_text())
    ratio = recorded("annuity_to_income_ratio")
    assert "divided by" in ratio["basis"]["quote"] and ratio["combine"] == "product"
    assert "(a.amt_annuity * a.amt_income_total)" in r["sql"] and r["published"] and r["verified"]


def test_ep1_d02_ratio_planned_as_a_product_is_stopped(db, tmp_path):
    problems = problems_of(db, tmp_path, recorded("annuity_to_income_ratio"))
    assert any(MARKER in p and "annuity_to_income_ratio" in p and "Do not substitute" in p for p in problems), problems


def test_v2f_02_quotient_planned_as_a_difference_is_stopped_RECONSTRUCTION(db, tmp_path):
    """RECONSTRUCTION, not a replay. V2F-02 (a quotient published as a difference on the independent workload) is described in Article 4 and the register, but its
    request, plan and SQL are not among the shipped receipts. This column is built from that description (first edition of Article 4: the request was
    "credit_to_income_ratio as amt_credit divided by amt_income_total" and the plan's `combine` was `difference`)."""
    column = col("credit_to_income_ratio", "credit divided by total income", "hc.application.amt_credit", "hc.application.amt_income_total", aggregation="none",
                 combine="difference", basis={"kind": "requested", "quote": "credit_to_income_ratio as amt_credit divided by amt_income_total"})
    problems = problems_of(db, tmp_path, column)
    assert any(MARKER in p and "credit_to_income_ratio" in p for p in problems), problems


def test_the_recorded_difference_column_still_passes(db, tmp_path):
    """The other column of the same recorded plan ('minus', combine: difference) agrees with its words and is not touched."""
    problems = problems_of(db, tmp_path, recorded("credit_goods_gap"))
    assert not any(MARKER in p for p in problems), problems


def test_a_legitimate_product_request_still_passes(db, tmp_path):
    product = col("annuity_times_family", "annuity multiplied by the number of family members", "hc.application.amt_annuity", "hc.application.cnt_fam_members",
                  aggregation="none", combine="product", basis={"kind": "requested", "quote": "annuity_times_family as amt_annuity multiplied by cnt_fam_members (product)"})
    problems = problems_of(db, tmp_path, product)
    assert problems == [], problems


def test_ratio_of_totals_and_share_aggregations_are_not_blocked(db, tmp_path):
    """'ratio' and 'share' name supported aggregations over history tables; only a row-level combination of two columns is stopped."""
    ratio = col("debt_ratio", "debt over credit", "hc.bureau.amt_credit_sum_debt", "hc.bureau.amt_credit_sum", aggregation="ratio", when_no_rows="null",
                basis={"kind": "requested", "quote": "the ratio of total debt to total credit"})
    share = col("prolonged", "share prolonged", "hc.bureau.cnt_credit_prolong", aggregation="share", when_no_rows="null",
                basis={"kind": "requested", "quote": "the share of credits that were prolonged"})
    problems = problems_of(db, tmp_path, ratio, share)
    assert not any(MARKER in p for p in problems), problems


@pytest.mark.parametrize("quote, sources, aggregation, expected", [
    ("income divided by 12", ["a.x", "a.y"], "none", ""),                       # a constant divisor is supported (divide_by)
    ("monthly_income as amt_income_total divided by 12", ["a.x"], "none", ""),    # one source: nothing to divide by another column
    ("one row per applicant, annuity times income", ["a.x", "a.y"], "none", ""),  # 'per' and 'times' are not division words
    ("annuity_to_income_ratio as annuity minus income", ["a.x", "a.y"], "none", ""),   # the column NAME contains 'ratio'; the words do not
    ("A divided by B", ["a.x", "a.y"], "none", "divided by"),
    ("the quotient of A and B", ["a.x", "a.y"], "other", "quotient"),
    ("A / B", ["a.x", "a.y"], "none", "/"),
    ("A divided by B", ["a.x", "a.y"], "sum", ""),                              # an aggregated column is judged by its aggregation, not here
])
def test_division_request_detection(quote, sources, aggregation, expected):
    assert C.division_request({"aggregation": aggregation, "basis": {"quote": quote}}, sources) == expected
