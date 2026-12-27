"""The offline authority tool: a template reaches the independently verified level only after its result equals a reference the evaluator wrote; the serving repository stores digests,
never the reference."""
import os

import pytest

from evaluation.tools.seed_experience import seed
from nl2sql.consultation.controller import Consultation
from nl2sql.experience.service import ExperienceService
from nl2sql.original_db import loader as L
from tests.consultation_support import SPEC_DELINQ, Script, decision, engine_for, make_server, need_pg

pytestmark = need_pg

SPEC = {**SPEC_DELINQ, "filters": ["only delinquency events with days past due > 30"]}
CANDIDATE = ("SELECT t.tradeline_id, t.credit_limit, COALESCE(d.max_days_past_due, 0) AS max_days_past_due FROM credit.credit_tradelines t LEFT JOIN "
             "(SELECT tradeline_id, MAX(days_past_due) AS max_days_past_due FROM collections.delinquency_events WHERE days_past_due > 30 GROUP BY tradeline_id) d ON d.tradeline_id = t.tradeline_id")
REFERENCE = ("SELECT x.tradeline_id, x.credit_limit, COALESCE((SELECT MAX(e.days_past_due) FROM collections.delinquency_events e WHERE e.tradeline_id = x.tradeline_id AND e.days_past_due > 30), 0) "
             "AS m FROM credit.credit_tradelines x")


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    return L.load_original(server, "original_credit")


def test_a_correct_template_is_admitted_and_reused_with_its_label(db, tmp_path):
    repo = tmp_path / "x.sqlite"
    out = seed(db.reader_dsn, repo, SPEC, CANDIDATE, REFERENCE)
    assert out["admitted"] and out["comparison"]["correct_strict"] and "QA_EVAL_HARNESS" not in os.environ        # the authority is not left switched on
    raw = repo.read_bytes() + (tmp_path / "x.sqlite-wal").read_bytes() if (tmp_path / "x.sqlite-wal").exists() else repo.read_bytes()
    assert b"SELECT MAX(e.days_past_due)" not in raw                                                              # the reference statement is not stored; only digests
    s = Script()
    c = Consultation(engine_for(db.reader_dsn, s), s, experience=ExperienceService(repo))
    s.push("decide", decision("specify", spec=SPEC)); c.send("spec"); s.push("decide", decision("extract"))
    r = c.send("extract")
    assert r.run_id and not s.calls("sql") and "independently verified" in r.text and r.run_id not in c.delivered


def test_a_template_whose_result_differs_from_the_reference_is_not_admitted(db, tmp_path):
    repo = tmp_path / "y.sqlite"
    wrong = CANDIDATE.replace("> 30", "> 60")
    out = seed(db.reader_dsn, repo, SPEC, wrong, REFERENCE)
    assert not out["admitted"] and out["why"] == "the result differs from the reference"
    s = Script()
    c = Consultation(engine_for(db.reader_dsn, s), s, experience=ExperienceService(repo))
    s.push("sql", {"sql": CANDIDATE, "notes": ""})
    s.push("decide", decision("specify", spec=SPEC)); c.send("spec"); s.push("decide", decision("extract"))
    c.send("extract")
    assert len(s.calls("sql")) == 1                                                                              # nothing was reusable: the model had to write it


def test_a_template_with_an_open_material_property_is_refused_even_if_its_result_matches(db, tmp_path):
    repo = tmp_path / "z.sqlite"
    sql = ("WITH j AS (SELECT t.tradeline_id AS id, t.credit_limit AS lim FROM credit.credit_tradelines t JOIN payments.payment_transactions p ON p.tradeline_id = t.tradeline_id) "
           "SELECT id AS tradeline_id, SUM(lim) AS credit_limit FROM j GROUP BY id")
    ref = "SELECT tradeline_id, SUM(credit_limit) FROM (SELECT t.tradeline_id, t.credit_limit, (SELECT COUNT(*) FROM payments.payment_transactions p WHERE p.tradeline_id = t.tradeline_id) n FROM credit.credit_tradelines t) q WHERE n > 0 GROUP BY tradeline_id"
    spec = {**SPEC_DELINQ, "features": [{"name": "credit_limit", "definition": "limit", "sources": ["credit.credit_tradelines.credit_limit"]}], "filters": []}
    out = seed(db.reader_dsn, repo, spec, sql, ref)
    assert not out["admitted"]
