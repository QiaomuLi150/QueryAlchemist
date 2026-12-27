"""The independent verification of executable templates admits a correct statement and rejects wrong ones, including ones that agree with the question on the original data by accident.
Real PostgreSQL (the original database and three perturbed copies); the oracle needs the exposed Dataset A (QA_ORIGINAL_ASSETS_DIR)."""
import json
import os

import pytest

from nl2sql.knowledge.construct import corpus as C
from nl2sql.knowledge.construct import oracle as O
from nl2sql.knowledge.construct import verify as V
from nl2sql.original_db import identity as ID
from nl2sql.original_db import loader as L
from tests.consultation_support import make_server, need_pg

pytestmark = need_pg


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def lab(server, tmp_path_factory):
    if not os.environ.get("QA_ORIGINAL_ASSETS_DIR"):
        pytest.skip("QA_ORIGINAL_ASSETS_DIR not set")
    db = L.load_original(server, "original_credit")
    doc = json.loads(ID.SNAPSHOT.read_text())
    lb = V.Lab(db, doc, tmp_path_factory.mktemp("variants"))
    yield lb
    lb.close()


@pytest.fixture(scope="module")
def items():
    a = C.load_assets()["A"]
    pick = lambda intent: next(e for e in a if e["intent"] == intent and len(e["gold_table_candidates"]) == 1)           # noqa: E731
    return {i: pick(i) for i in ("numeric_threshold", "record_count", "category_coverage")}


def rec(e, sql=None):
    return {"id": e["question_id"], "intent": e["intent"], "question": e["question"], "sql": sql or e["sql"], "tables": e["gold_table_candidates"]}


def test_a_correct_reference_statement_is_accepted_with_evidence(lab, items):
    r = V.verify_template(lab, rec(items["record_count"]))
    assert r["accepted"], r["reasons"]
    ev = r["evidence"]
    assert set(ev["conditions"]) == {"original", "nulls", "duplicates", "shuffled"} and all(c["agree"] for c in ev["conditions"].values())
    assert ev["controls"]["detected"] >= 1


def test_a_wrong_operator_is_rejected_at_a_stored_value_even_if_the_original_threshold_hides_it(lab, items):
    e = items["numeric_threshold"]
    assert V.verify_template(lab, rec(e))["accepted"]
    wrong = e["sql"].replace(">", ">=", 1)
    r = V.verify_template(lab, rec(e, wrong))
    assert not r["accepted"] and r["reasons"]                                              # the parameter variants include a stored value: `>=` and `>` part there


def test_a_statement_that_counts_the_wrong_thing_is_rejected_on_every_condition(lab, items):
    e = items["category_coverage"]
    wrong = e["sql"].replace("COUNT(DISTINCT ", "COUNT(")
    r = V.verify_template(lab, rec(e, wrong))
    assert not r["accepted"] and any("original" in x for x in r["reasons"])


def test_a_statement_equal_on_the_original_data_but_not_on_a_perturbed_copy_is_rejected(lab, items):
    e = items["record_count"]
    r = V.verify_template(lab, rec(e, e["sql"].replace("COUNT(*)", "LEAST(COUNT(*), 100)")))                     # a cap that never bites on the 100-row fixture
    assert not r["accepted"] and any(x.startswith("duplicates") for x in r["reasons"])
    assert r["evidence"]["conditions"]["original"]["agree"]                                  # equal on the original fixture, exposed by the duplicated copy


def test_a_question_no_oracle_parses_is_not_verified(lab, items):
    e = dict(items["record_count"], question="Count everything we hold on consumers please")
    r = V.verify_template(lab, rec(e))
    assert not r["accepted"] and "no independent oracle" in r["reasons"][0]
    assert O.supported_intents()
