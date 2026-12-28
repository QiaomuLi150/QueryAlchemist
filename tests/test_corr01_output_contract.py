"""CORR-01 maintenance correction: a grain key that is also a feature is ONE output column.

Before the correction `from_spec` removed repeats inside the keys and inside the features separately, so the contract listed such a column twice (keys, then features) and a statement
returning it twice satisfied it; an omitted target let `SELECT k, k` pass as the one allowed extra column. The tests below fail on the earlier code and pass on the correction.
Section 1 is contract level, section 2 is a synthetic multi-query verification over specification and statement pairs (it needs no restricted asset and is reported as synthetic verification,
never as a reproduction of the earlier deterministic receipts), section 3 runs the whole consultation on the original database and reads the exported bytes."""
import csv
import io
import zipfile

import pytest

from nl2sql.consultation import contract as CT
from nl2sql.consultation.controller import Consultation
from nl2sql.original_db import loader as L
from tests.consultation_support import SPEC_DELINQ, Script, decision, engine_for, make_server, need_pg, sql_answer

KEY = "tradeline_id"
FEAT_KEY = {"name": KEY, "definition": "the account identifier, carried as a feature", "sources": ["credit.credit_tradelines.tradeline_id"]}
FEAT_LIMIT = {"name": "credit_limit", "definition": "the account's credit limit", "sources": ["credit.credit_tradelines.credit_limit"]}
NO_TARGET = {"description": "", "source": ""}
OVERLAP = {**SPEC_DELINQ, "target": NO_TARGET, "features": [FEAT_KEY, FEAT_LIMIT]}
OVERLAP_TARGET = {**SPEC_DELINQ, "features": [FEAT_KEY]}                                    # every written feature is the key; a target is declared
FROM = "FROM credit.credit_tradelines t"


def codes(sql, spec):
    return sorted(f.code for f in CT.projection_findings(sql, spec))


# ------------------------------------------------------------------------------------------------------ 1. the contract
def test_a_key_that_is_also_a_feature_is_one_column_and_the_projection_stays_established():
    c = CT.from_spec(OVERLAP)
    assert c.keys == (KEY,) and c.features == ("credit_limit",) and c.overlap == (KEY,) and c.established
    assert c.expected() == [KEY, "credit_limit"] and c.as_payload()["columns_in_order"] == [KEY, "credit_limit"]
    only_key_feature = CT.from_spec({**OVERLAP, "features": [FEAT_KEY]})
    assert only_key_feature.features == () and only_key_feature.established is True            # decided on the specification as written, not after de-duplication
    assert only_key_feature.as_payload()["other_columns"] == "not allowed"


def test_repeats_are_removed_case_insensitively_keeping_the_first_spelling():
    c = CT.from_spec({**OVERLAP, "grain_key": ["credit.credit_tradelines.Tradeline_ID", "credit.credit_tradelines.tradeline_id"],
                      "features": [{**FEAT_KEY, "name": "TRADELINE_ID"}, {**FEAT_LIMIT, "name": "Credit_Limit"}, {**FEAT_LIMIT, "name": "credit_limit"}]})
    assert c.keys == ("Tradeline_ID",) and c.features == ("Credit_Limit",) and c.overlap == ("TRADELINE_ID",) and c.established


def test_a_specification_without_keys_or_without_features_is_unchanged():
    assert CT.from_spec({**OVERLAP, "grain_key": []}).established is False
    assert CT.from_spec({**OVERLAP, "features": []}).established is False
    assert CT.from_spec({"grain_key": [], "features": []}) is None and CT.from_spec(None) is None
    plain = CT.from_spec(SPEC_DELINQ)
    assert plain.overlap == () and plain.keys == (KEY,) and plain.features == ("credit_limit", "max_days_past_due")


def test_the_delivered_column_report_says_how_many_written_features_were_the_key():
    st, detail = CT.result_property([KEY, "credit_limit"], OVERLAP)
    assert st == "no_defect" and "1 key and 1 feature column(s)" in detail and "1 written feature(s) (tradeline_id) name a grain key and appear once" in detail
    st2, detail2 = CT.result_property([KEY], {**OVERLAP, "features": [FEAT_KEY]})
    assert st2 == "no_defect" and "1 key and 0 feature column(s)" in detail2 and "name a grain key" in detail2
    assert CT.result_property([KEY, KEY, "credit_limit"], OVERLAP)[0] == "defect"


# ------------------------------------------------------------------------------------------------------ 2. synthetic multi-query verification
# (id, specification, statement, expected finding codes). 14 pairs; each states what the contract must decide, independently of any model.
PAIRS = [
    ("key-as-feature-returned-once", OVERLAP, f"SELECT t.tradeline_id, t.credit_limit {FROM}", []),
    ("key-as-feature-returned-twice", OVERLAP, f"SELECT t.tradeline_id, t.tradeline_id, t.credit_limit {FROM}", ["projection_extra"]),
    ("key-as-feature-twice-with-alias", OVERLAP, f"SELECT t.tradeline_id AS account, t.tradeline_id, t.credit_limit {FROM}", ["projection_extra"]),
    ("case-variant-feature-returned-once", {**OVERLAP, "features": [{**FEAT_KEY, "name": "TRADELINE_ID"}, FEAT_LIMIT]}, f"SELECT t.tradeline_id, t.credit_limit {FROM}", []),
    ("case-variant-feature-returned-twice", {**OVERLAP, "features": [{**FEAT_KEY, "name": "TRADELINE_ID"}, FEAT_LIMIT]}, f"SELECT t.tradeline_id, t.tradeline_id AS TRADELINE_ID, t.credit_limit {FROM}", ["projection_extra"]),
    ("only-feature-is-the-key", {**OVERLAP, "features": [FEAT_KEY]}, f"SELECT t.tradeline_id {FROM}", []),
    ("only-feature-is-the-key-plus-extra", {**OVERLAP, "features": [FEAT_KEY]}, f"SELECT t.tradeline_id, t.credit_limit {FROM}", ["projection_extra"]),
    ("omitted-target-select-k-k", OVERLAP_TARGET, f"SELECT t.tradeline_id, t.tradeline_id {FROM}", ["projection_extra"]),
    ("target-column-allowed-once", OVERLAP_TARGET, f"SELECT t.tradeline_id, (t.credit_limit > 0) AS has_target {FROM}", []),
    ("target-plus-one-more", OVERLAP_TARGET, f"SELECT t.tradeline_id, (t.credit_limit > 0) AS has_target, t.interest_rate {FROM}", ["projection_extra"]),
    ("missing-feature", OVERLAP, f"SELECT t.tradeline_id {FROM}", ["projection_missing"]),
    ("missing-key", OVERLAP, f"SELECT t.credit_limit {FROM}", ["projection_missing"]),
    ("unchanged-specification-still-flags-extra", SPEC_DELINQ, f"SELECT t.tradeline_id, t.credit_limit, 1 AS max_days_past_due, t.interest_rate, t.account_status {FROM}", ["projection_extra"]),
    ("unchanged-specification-still-passes", {**SPEC_DELINQ, "target": NO_TARGET}, f"SELECT t.tradeline_id, t.credit_limit, 1 AS max_days_past_due {FROM}", []),
]


@pytest.mark.parametrize("name,spec,sql,expected", PAIRS, ids=[p[0] for p in PAIRS])
def test_synthetic_specification_and_statement_pairs(name, spec, sql, expected):
    assert codes(sql, spec) == expected


def test_the_synthetic_set_covers_the_kinds_of_case_the_gate_names():
    names = {p[0] for p in PAIRS}
    assert len(PAIRS) >= 12 and {"omitted-target-select-k-k", "key-as-feature-returned-twice", "case-variant-feature-returned-twice", "missing-feature", "unchanged-specification-still-flags-extra"} <= names


def test_a_repeat_is_reported_with_the_exact_problem_for_the_one_repair():
    f = CT.projection_findings(f"SELECT t.tradeline_id, t.tradeline_id, t.credit_limit {FROM}", OVERLAP)[0]
    assert f.severity == "defect" and "tradeline_id" in f.detail and "more than once" in f.detail and "return exactly: tradeline_id, credit_limit" in f.detail


# ------------------------------------------------------------------------------------------------------ 3. the whole consultation
@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    return L.load_original(server, "original_credit")


def new(db):
    s = Script()
    return Consultation(engine_for(db.reader_dsn, s), s), s


def start(c, s, spec):
    s.push("decide", decision("specify", spec=spec))
    c.send("Build a dataset for my objective.")
    s.push("decide", decision("extract"))


GOOD = f"SELECT t.tradeline_id, t.credit_limit {FROM} ORDER BY t.tradeline_id LIMIT 25"
DOUBLE = f"SELECT t.tradeline_id, t.tradeline_id, t.credit_limit {FROM} ORDER BY t.tradeline_id LIMIT 25"


@need_pg
def test_the_sql_step_is_told_each_column_once(db):
    c, s = new(db)
    start(c, s, OVERLAP)
    s.push("sql", sql_answer(GOOD))
    c.send("extract")
    ctx = s.calls("sql")[0][1]["content"].replace(" ", "")
    assert '"columns_in_order":["tradeline_id","credit_limit"]' in ctx


@need_pg
def test_a_statement_that_returns_the_key_twice_is_repaired_once_and_the_export_has_unique_headers_and_rows(db):
    c, s = new(db)
    start(c, s, OVERLAP)
    s.push("sql", sql_answer(DOUBLE))
    s.push("sql", sql_answer(GOOD))
    r = c.send("extract")
    assert len(s.calls("sql")) == 2 and r.run_id and "projection_extra" in s.calls("sql")[1][1]["content"] and "more than once" in s.calls("sql")[1][1]["content"]
    c.approve(r.run_id)
    d = c.delivered[r.run_id]
    assert list(d["columns"]) == [KEY, "credit_limit"] and len(d["rows"]) == 25 and all(len(row) == 2 for row in d["rows"])
    rep = {p["name"]: p["status"] for p in d["report"]["properties"]}
    assert rep["projection"] == "no_defect" and rep["features"] == "no_defect"
    z = zipfile.ZipFile(io.BytesIO(c.export(r.run_id)))
    raw = z.read("dataset.csv").decode()
    header = next(csv.reader(io.StringIO(raw)))                                                  # the bytes as written, before any dataframe could rename a repeated name
    assert header == [KEY, "credit_limit"] and len(set(h.lower() for h in header)) == len(header)
    body = list(csv.reader(io.StringIO(raw)))[1:]
    assert len(body) == 25 and all(len(row) == 2 for row in body) and body[0][0] != ""


@need_pg
def test_a_statement_that_still_returns_the_key_twice_after_the_repair_is_refused(db):
    c, s = new(db)
    start(c, s, OVERLAP)
    s.push("sql", sql_answer(DOUBLE))
    s.push("sql", sql_answer(DOUBLE))
    r = c.send("extract")
    assert r.stop_reason == "checks_failed" and not c.pending and not r.run_id


@need_pg
def test_lookups_and_profiles_do_not_pass_through_the_projection_contract_even_when_one_is_established(db):
    c, s = new(db)
    s.push("decide", decision("specify", spec=OVERLAP))
    c.send("Build a dataset for my objective.")                                              # an established projection is now in the workspace
    assert CT.from_spec(c.ws.plan).established
    s.push("decide", decision("lookup", lookup="How many lenders are there?"))
    s.push("sql", sql_answer("SELECT COUNT(*) AS n, MAX(lender_id) AS biggest, MIN(lender_id) AS smallest FROM credit.lenders"))
    r = c.send("How many lenders are there?")
    assert r.run_id and c.pending[r.run_id]["kind"] == "lookup" and not [f for f in c.pending[r.run_id]["findings"] if f.code.startswith("projection")]
    s.push("decide", {**decision("profile"), "profile": {"table": "credit.lenders", "columns": []}})
    r2 = c.send("Profile the lenders table.")
    assert r2.run_id and c.pending[r2.run_id]["kind"] == "profile" and not [f for f in c.pending[r2.run_id]["findings"] if f.code.startswith("projection")]
    assert len(s.calls("sql")) == 1                                                          # the profile statement was built by the application
