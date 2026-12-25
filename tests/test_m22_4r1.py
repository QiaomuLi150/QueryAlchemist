"""M22.4-R1: the four bounded authorization corrections after M22.4-Q.

P0-A  a direct source question gets a verification scope only in its one supported shape (one relation); joins, anti-joins, cross-relation conditions, repeated
      relations and subqueries are EXACT: the statement runs alone, the optional review is skipped (audited) and the answer says so.
P0-B  a parent relation read only to link a history relation is confined to the rows that link an eligible child; it is not authorized for standalone analysis.
P0-C  statement identity is the exact executable text: the gateway refuses any other text, including whitespace inside literals and line breaks that end comments.
P0-D  reviewed-operator provenance comes from the route bound into the approval, never from SQL equality.
Boundary: every verification read names a family from a finite inventory; the grant lists the families it permits; anything else fails closed. A required
certification read that is refused withholds the dataset; a refused optional diagnostic is omitted and disclosed.

Judge of what was read: PostgreSQL's own statement log. Excluded-row invariance: every statement the application sent is re-executed before and after a mutation
of a record its approval logically excludes."""
import copy
import hashlib
import io
import json
import threading
import zipfile

import psycopg
import pytest

from nl2sql.consultant import scope as S
from nl2sql.consultant.data import LendingDB
from nl2sql.qa import authorization as AUTH
from nl2sql.qa.engine import ProbeExecutor, ProbeRefused
from nl2sql.qa.session import ApprovalError
from tests.pg_monitor import Monitor
from tests.test_m22 import ask, col, make, plan
from tests.test_m22_restore import analytical

CASH = "a.name_contract_type = 'Cash loans'"
POP = CASH + " AND a.target IS NOT NULL"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("m224r1"), applicants=300, unlabeled=30) as d:
        with psycopg.connect(d.admin_dsn, autocommit=True) as a:
            a.execute("UPDATE hc.bureau SET cnt_credit_prolong = sk_id_bureau % 2")
            a.execute("ALTER TABLE hc.application ADD COLUMN intake_batch text")
            a.execute("UPDATE hc.application SET intake_batch = 'B-' || sk_id_curr::text")
            keys = [k[0] for k in a.execute("SELECT DISTINCT a.sk_id_curr FROM hc.application a JOIN hc.bureau b USING (sk_id_curr) WHERE " + CASH + " ORDER BY 1 LIMIT 2")]
            a.execute("UPDATE hc.application SET intake_batch = 'Batch-Review' WHERE sk_id_curr = ANY(%s)", (keys,))
            a.execute("UPDATE hc.bureau SET credit_active = 'Active' WHERE sk_id_curr = %s", (keys[0],))
            a.execute("UPDATE hc.bureau SET credit_active = 'Closed' WHERE sk_id_curr = %s", (keys[1],))
            a.execute("ANALYZE hc.application")
        d.eligible, d.excluded = keys
        yield d


def result(db, sql):
    s = sql.strip()
    if not s.upper().startswith(("SELECT", "WITH")):
        return None
    with psycopg.connect(db.reader_dsn, options="-c default_transaction_read_only=on") as pg:
        return hashlib.sha256(json.dumps(sorted(map(repr, pg.execute(s).fetchall()))).encode()).hexdigest()


def invariant(db, statements, mutate, revert):
    """Statements (as PostgreSQL logged them) whose results change when a logically excluded record is mutated."""
    before = [result(db, s) for s in statements]
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        mutate(a)
    try:
        after = [result(db, s) for s in statements]
    finally:
        with psycopg.connect(db.admin_dsn, autocommit=True) as a:
            revert(a)
    assert any(x is not None for x in before)
    return [s for s, x, y in zip(statements, before, after) if x != y]


def gate(c, run):
    return [e for e in c.qa.audit if e["event"] == "source_statement" and e["run"] == run.run_id]


def lookup(db, path, question, sql):
    c, s = make(db, path)
    s.actions.append(ask(question, "all_data"))
    s.sql.append(sql)
    c.send(question)
    run = c.lookup_run()
    shown = c.ws.messages[-1]["text"]
    m = Monitor(db)
    action = c.approve(run.run_id)["action"]
    return c, run, shown, action, analytical(m)


# ------------------------------------------------------------------ P0-A: direct source questions
JOINED = {
    "inner_join_membership": "SELECT count(DISTINCT a.sk_id_curr) AS applicants FROM hc.application a JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr "
                             "WHERE " + CASH + " AND a.intake_batch = 'Batch-Review' AND b.credit_active = 'Active'",
    "left_anti_join": "SELECT count(*) AS applicants FROM hc.application a LEFT JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr AND b.credit_active = 'Active' "
                      "WHERE b.sk_id_bureau IS NULL AND a.intake_batch = 'Batch-Review'",
    "cross_relation_or": "SELECT count(DISTINCT a.sk_id_curr) AS applicants FROM hc.application a JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr "
                         "WHERE a.intake_batch = 'Batch-Review' AND (a.target = 1 OR b.credit_active = 'Active')",
    "repeated_relation": "SELECT count(*) AS pairs FROM hc.application a JOIN hc.application b ON b.intake_batch = a.intake_batch AND b.sk_id_curr < a.sk_id_curr "
                         "WHERE a.intake_batch = 'Batch-Review'",
    "predicate_subquery": "SELECT count(*) AS applicants FROM hc.application a WHERE a.intake_batch = 'Batch-Review' AND EXISTS "
                          "(SELECT 1 FROM hc.bureau b WHERE b.sk_id_curr = a.sk_id_curr AND b.credit_active = 'Active')",
}


@pytest.mark.parametrize("shape", list(JOINED))
def test_a_source_question_whose_membership_depends_on_another_relation_runs_alone(db, tmp_path, shape):
    sql = JOINED[shape]
    c, run, shown, action, sent = lookup(db, tmp_path, "How many applicants in batch Batch-Review qualify?", sql)
    assert "Approving runs **this query alone**" in shown and "executed, not verified" in shown       # M22.4-R2 wording
    assert action == "answered"
    with psycopg.connect(db.reader_dsn) as pg:
        assert c.ws.answers[-1]["rows"] == [list(r) for r in pg.execute(sql).fetchall()]
    assert len(sent) == 1 and sql in sent[0], sent                                  # the approved statement and nothing else reached PostgreSQL
    assert [e["operation"] for e in gate(c, run)] == ["approved"]
    assert [e for e in c.qa.audit if e["event"] == "review_skipped" and e["run"] == run.run_id]
    assert "Executed, not verified" in c.ws.messages[-1]["text"]


def test_the_joined_counterexample_reads_nothing_an_excluded_applicant_can_change(db, tmp_path):
    """M22.4-Q: the auxiliary read of this approval kept the batch and cash-loan filters but lost the active-credit requirement."""
    c, run, _, action, sent = lookup(db, tmp_path, "How many cash-loan applicants in batch Batch-Review have at least one active bureau credit?", JOINED["inner_join_membership"])
    assert action == "answered" and c.ws.answers[-1]["rows"] == [[1]]
    changed = invariant(db, sent, lambda a: a.execute("UPDATE hc.application SET intake_batch = 'Moved' WHERE sk_id_curr = %s", (db.excluded,)),
                        lambda a: a.execute("UPDATE hc.application SET intake_batch = 'Batch-Review' WHERE sk_id_curr = %s", (db.excluded,)))
    assert changed == []


def test_a_one_relation_source_question_also_runs_alone(db, tmp_path):
    """M22.4-R2 (was: checked only on its own rows by a statement-derived scope; that scope was withdrawn after it dropped ONLY and TABLESAMPLE)."""
    sql = "SELECT count(*) AS n FROM hc.application a WHERE " + CASH + " AND a.intake_batch = 'Batch-Review'"
    c, run, shown, action, sent = lookup(db, tmp_path, "How many cash-loan applicants are in batch Batch-Review?", sql)
    assert "Approving runs **this query alone**" in shown and action == "answered"
    assert [e["operation"] for e in gate(c, run)] == ["approved"] and len(sent) == 1 and sql in sent[0], sent
    with psycopg.connect(db.reader_dsn) as pg:
        other = pg.execute("SELECT min(sk_id_curr) FROM hc.application WHERE name_contract_type <> 'Cash loans'").fetchone()[0]
    changed = invariant(db, sent, lambda a: a.execute("UPDATE hc.application SET intake_batch = 'Batch-Review' WHERE sk_id_curr = %s", (other,)),
                        lambda a: a.execute("UPDATE hc.application SET intake_batch = 'B-' || sk_id_curr::text WHERE sk_id_curr = %s", (other,)))
    assert changed == []


def test_a_direct_source_grant_admits_no_verification_family(db, tmp_path):
    """M22.4-R2 (was: a statement grant admitted only the review family on its one relation)."""
    sql = "SELECT count(*) FROM hc.application WHERE hc.application.target = 1"
    c, run, _, action, _ = lookup(db, tmp_path, "How many applicants defaulted?", sql)
    assert action == "answered" and run.scope is AUTH.EXACT
    m = Monitor(db)
    with c.qa.granted(run):
        assert c.engine.grant().families == frozenset() and c.engine.grant().scope is AUTH.EXACT
        for family in (AUTH.REVIEW, AUTH.REFERENCE, AUTH.TIMING, AUTH.COVERAGE, None, "anything"):
            with pytest.raises(ProbeRefused):
                ProbeExecutor(c.engine, family=family)("SELECT count(*) FROM hc.application")
    assert analytical(m) == []


# ------------------------------------------------------------------ P0-B: foreign-key parents
BALANCES = col("last_six_balances", "Count monthly balances in the last 6 months.", "hc.bureau_balance.months_balance", aggregation="count", when_no_rows="zero",
               window={"column": "hc.bureau_balance.months_balance", "last": 6, "include_application": False})


def dataset(db, path, p, goal="build the dataset", operators=True, sql=None):
    c, s = make(db, path, operators=operators)
    s.actions.append({"action": "plan", "plan": p})
    assert c.send(goal)["action"] == "plan", c.ws.messages[-1]["text"]
    if sql:
        s.sql.append(sql)
    assert c.generate_sql()["action"] == "extract", c.ws.messages[-1]["text"]
    run = c.run()
    m = Monitor(db)
    action = c.approve(run.run_id)["action"]
    v = c.ws.get("validation") or c.last_withheld or {}
    return c, run, action, analytical(m), v


def test_a_linking_parent_is_read_only_where_it_links_an_eligible_child(db, tmp_path):
    """M22.4-Q: the parent timing read covered every bureau record of the approved applicants (176 without an eligible balance)."""
    c, run, action, sent, v = dataset(db, tmp_path / "a", plan(columns=[copy.deepcopy(BALANCES)]))
    assert action == "published", c.ws.messages[-1]["text"]
    parent = [x for x in sent if "max(days_credit_update)" in x.lower()]
    assert parent and all("EXISTS(SELECT 1 FROM (SELECT x.* FROM hc.bureau_balance AS x WHERE" in x and "months_balance BETWEEN -6 AND -1" in x for x in parent), parent
    with psycopg.connect(db.reader_dsn) as pg:
        orphan, n = pg.execute("SELECT min(b.sk_id_bureau), count(*) FROM hc.bureau b JOIN hc.application a USING (sk_id_curr) WHERE " + POP +
                               " AND NOT EXISTS (SELECT 1 FROM hc.bureau_balance bb WHERE bb.sk_id_bureau = b.sk_id_bureau AND bb.months_balance BETWEEN -6 AND -1)").fetchone()
        old = pg.execute("SELECT days_credit_update FROM hc.bureau WHERE sk_id_bureau = %s", (orphan,)).fetchone()[0]
    assert n > 0
    assert invariant(db, sent, lambda a: a.execute("UPDATE hc.bureau SET days_credit_update = 40, credit_active = 'Sold' WHERE sk_id_bureau = %s", (orphan,)),
                     lambda a: a.execute("UPDATE hc.bureau SET days_credit_update = %s, credit_active = 'Closed' WHERE sk_id_bureau = %s", (old, orphan))) == []
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:          # and end to end: same checks, same dataset
        prev = a.execute("SELECT credit_active FROM hc.bureau WHERE sk_id_bureau = %s", (orphan,)).fetchone()[0]
        a.execute("UPDATE hc.bureau SET days_credit_update = 40 WHERE sk_id_bureau = %s", (orphan,))
    try:
        c2, _, action2, _, v2 = dataset(db, tmp_path / "b", plan(columns=[copy.deepcopy(BALANCES)]))
        assert action2 == "published"
        assert [(x["id"], x["status"], x["detail"]) for x in v2["checks"]] == [(x["id"], x["status"], x["detail"]) for x in v["checks"]]
        assert c2.ws.get("dataset")["rows"] == c.ws.get("dataset")["rows"]
    finally:
        with psycopg.connect(db.admin_dsn, autocommit=True) as a:
            a.execute("UPDATE hc.bureau SET days_credit_update = %s, credit_active = %s WHERE sk_id_bureau = %s", (old, prev, orphan))


def test_a_parent_that_is_also_a_feature_keeps_its_own_conditions_or_an_eligible_child(db, tmp_path):
    c, _ = make(db, tmp_path)
    active = col("active_count", "Count active credits.", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero",
                 filters=[{"column": "hc.bureau.credit_active", "op": "=", "values": ["Active"]}],
                 window={"column": "hc.bureau.days_credit", "last": 365, "include_application": False})
    both = S.of_plan(plan(columns=[active, copy.deepcopy(BALANCES)]), c.disc)("SELECT count(*) FROM hc.bureau")
    assert "credit_active = 'Active'" in both and "EXISTS(SELECT 1 FROM (SELECT x.* FROM hc.bureau_balance" in both and " OR " in both, both
    only_link = S.of_plan(plan(columns=[copy.deepcopy(BALANCES)]), c.disc)("SELECT count(*) FROM hc.bureau")
    assert "EXISTS(SELECT 1 FROM (SELECT x.* FROM hc.bureau_balance" in only_link and "credit_active" not in only_link
    with pytest.raises(S.OutOfScope):
        S.of_plan(plan(columns=[copy.deepcopy(BALANCES)]), c.disc)("SELECT count(*) FROM hc.previous_application")


def test_a_record_eligible_only_for_one_feature_changes_nothing_of_another(db, tmp_path):
    """Feature-specific membership (M22.4-Q A/B experiment), on the statements the database received."""
    a = col("recent_active_share", "Fraction prolonged among active credits opened in the last 90 days.", "hc.bureau.cnt_credit_prolong", aggregation="share",
            when_no_rows="null", filters=[{"column": "hc.bureau.credit_active", "op": "=", "values": ["Active"]}],
            window={"column": "hc.bureau.days_credit", "last": 90, "include_application": False})
    c, run, action, sent, v = dataset(db, tmp_path, plan(columns=[a]))
    assert action == "published", c.ws.messages[-1]["text"]
    with psycopg.connect(db.reader_dsn) as pg:
        rec, old = pg.execute("SELECT b.sk_id_bureau, b.cnt_credit_prolong FROM hc.bureau b JOIN hc.application a USING (sk_id_curr) WHERE " + POP +
                              " AND b.credit_active = 'Closed' AND b.days_credit BETWEEN -365 AND -1 ORDER BY 1 LIMIT 1").fetchone()
    assert invariant(db, sent, lambda x: x.execute("UPDATE hc.bureau SET cnt_credit_prolong = 7 WHERE sk_id_bureau = %s", (rec,)),
                     lambda x: x.execute("UPDATE hc.bureau SET cnt_credit_prolong = %s WHERE sk_id_bureau = %s", (old, rec))) == []


# ------------------------------------------------------------------ P0-C: statement identity at the gateway
APPROVED_TEXT = {
    "whitespace_inside_literal": ("SELECT count(*) AS n FROM hc.application WHERE name_contract_type = 'Cash  loans'",
                                  "SELECT count(*) AS n FROM hc.application WHERE name_contract_type = 'Cash loans'"),
    "escaped_quote": ("SELECT count(*) AS n FROM hc.application WHERE name_contract_type <> 'it''s  x'",
                      "SELECT count(*) AS n FROM hc.application WHERE name_contract_type <> 'it''s x'"),
    "quoted_identifier": ('SELECT count(*) AS "n  x" FROM hc.application', 'SELECT count(*) AS "n x" FROM hc.application'),
    "comment_line_break": ("SELECT count(*) AS n FROM hc.application --note\nWHERE target = 1", "SELECT count(*) AS n FROM hc.application --note WHERE target = 1"),
    "comment_text": ("SELECT count(*) AS n FROM hc.application /* a */ WHERE target = 1", "SELECT count(*) AS n FROM hc.application /* b */ WHERE target = 1"),
    "modified_predicate": ("SELECT count(*) AS n FROM hc.application WHERE target = 1", "SELECT count(*) AS n FROM hc.application WHERE target = 0"),
    "literal_case": ("SELECT count(*) AS n FROM hc.application WHERE name_contract_type = 'Cash loans'",
                     "SELECT count(*) AS n FROM hc.application WHERE name_contract_type = 'cash loans'"),
    "whitespace_between_tokens": ("SELECT count(*) AS n FROM hc.application WHERE target = 1", "SELECT count(*) AS n  FROM hc.application WHERE target = 1"),
}


def grant_for(c, sql, scope=AUTH.EXACT):
    return AUTH.Grant("d", "p", "s", c.engine.schema_fingerprint(), frozenset(c.engine.allowed), AUTH.statement_id(sql), scope)


@pytest.mark.parametrize("case", list(APPROVED_TEXT))
def test_the_gateway_refuses_any_text_but_the_approved_statement(db, tmp_path, case):
    approved, other = APPROVED_TEXT[case]
    c, _ = make(db, tmp_path)
    m = Monitor(db)
    with c.engine.granted(grant_for(c, approved)):
        with pytest.raises(AUTH.NotAuthorized, match="not the statement that was approved"):
            c.engine.execute(other)
    assert analytical(m) == []                                         # refused before PostgreSQL
    with c.engine.granted(grant_for(c, approved)):
        c.engine.execute("\n  " + approved + " ;\n")                  # surrounding whitespace and one final semicolon are not part of a statement
    assert len(analytical(m)) == 1


def test_concurrent_approvals_each_admit_only_their_own_text(db, tmp_path):
    c, _ = make(db, tmp_path)
    one, two = APPROVED_TEXT["whitespace_inside_literal"]
    outcome, barrier = {}, threading.Barrier(2)

    def worker(mine, theirs):
        with c.engine.granted(grant_for(c, mine)):
            barrier.wait()
            got = c.engine.execute(mine).rows
            try:
                c.engine.execute(theirs)
                outcome[mine] = ("substituted", got)
            except AUTH.NotAuthorized:
                outcome[mine] = ("refused", got)
    ts = [threading.Thread(target=worker, args=(one, two)), threading.Thread(target=worker, args=(two, one))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert outcome[one] == ("refused", [[0]]) and outcome[two][0] == "refused" and outcome[two][1][0][0] > 0


def test_an_approval_is_bound_to_its_exact_text_and_is_not_replayed(db, tmp_path):
    one = "SELECT count(*) AS n, 'North  branch' AS label FROM hc.application"
    two = one.replace("North  branch", "North branch")
    c, s = make(db, tmp_path)
    s.actions.append(ask("How many applicants are there, labelled for the North branch?", "all_data"))
    s.sql.append(one)
    c.send("How many applicants are there, labelled for the North branch?")
    run = c.lookup_run()
    with pytest.raises(ApprovalError, match="sql_changed"):
        c.qa.approve(run.run_id, sql=two)
    c2, s2 = make(db, tmp_path / "b")
    s2.actions.append(ask("How many applicants are there, labelled for the North branch?", "all_data"))
    s2.sql.append(one)
    c2.send("How many applicants are there, labelled for the North branch?")
    run2 = c2.lookup_run()
    m = Monitor(db)
    assert c2.approve(run2.run_id)["action"] == "answered" and c2.ws.answers[-1]["rows"] == [[330, "North  branch"]]
    assert c2.approve(run2.run_id)["action"] == "replayed"
    assert len([x for x in analytical(m) if "North" in x]) == 1


# ------------------------------------------------------------------ P0-D: provenance
AGE = plan(columns=[col("age_years", "Age in years", "hc.application.days_birth", aggregation="none", divide_by=365.25),
                    col("amt_income_total", "Income as recorded", "hc.application.amt_income_total")])


def test_model_sql_equal_to_the_compilers_keeps_the_model_path_and_its_review(db, tmp_path):
    """M22.4-Q: equality assigned reviewed-operator coverage and skipped model-path review."""
    c0, r0, a0, _, v0 = dataset(db, tmp_path / "operators", copy.deepcopy(AGE))
    assert a0 == "published" and r0.approval.origin == AUTH.REVIEWED_OPERATORS and v0["computation"] == "reviewed_operators"
    assert "reviewed_operator" in {x["id"] for x in v0["checks"]}
    c1, r1, a1, _, v1 = dataset(db, tmp_path / "model", copy.deepcopy(AGE), operators=False, sql=r0.sql)
    assert r1.sql == r0.sql and r1.approval.origin == AUTH.MODEL_SQL and c1.ws.get("sql")["computation"] == "model_sql"
    assert a1 == "published" and v1["computation"] == "model_sql"
    ids = {x["id"] for x in v1["checks"]}
    assert "reviewed_operator" not in ids and {"feature_lineage", "source_values"} <= ids
    assert not [e for e in c1.qa.audit if e["event"] == "review_skipped" and e["run"] == r1.run_id]
    assert r1.publication.provenance["origin"] == AUTH.MODEL_SQL
    with zipfile.ZipFile(io.BytesIO(c1.export())) as z:
        assert json.loads(z.read("specification.json"))["verification"]["computation"].startswith("SQL written by the model")


def test_a_route_changed_after_the_proposal_invalidates_the_approval(db, tmp_path):
    c, s = make(db, tmp_path, operators=False)
    s.actions.append({"action": "plan", "plan": copy.deepcopy(AGE)})
    c.send("build")
    c0, _ = make(db, tmp_path / "k", operators=True)
    from nl2sql.consultant import compile as K
    s.sql.append(K.compile_plan(copy.deepcopy(AGE), c0.disc))
    c.generate_sql()
    run = c.run()
    run.origin = AUTH.REVIEWED_OPERATORS                                 # claiming the operators' route after the fact
    m = Monitor(db)
    assert c.approve(run.run_id) == {"action": "refused", "reason": "origin_changed"}
    assert analytical(m) == []


def test_an_edited_compiled_statement_is_no_longer_the_operators(db, tmp_path):
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": copy.deepcopy(AGE)})
    c.send("build")
    c.generate_sql()
    run = c.run()
    assert run.origin == AUTH.REVIEWED_OPERATORS
    c.qa.edit_sql(run.run_id, run.sql + " ")                             # even a change that does not alter the statement
    assert run.origin == AUTH.USER_EDITED and run.approval.origin == AUTH.USER_EDITED
    assert c.approve(run.run_id)["action"] == "published"
    v = c.ws.get("validation")
    assert v["computation"] == "model_sql" and "reviewed_operator" not in {x["id"] for x in v["checks"]}


# ------------------------------------------------------------------ the boundary: families, required vs optional
def test_a_verification_read_without_a_permitted_family_never_reaches_the_database(db, tmp_path):
    c, _ = make(db, tmp_path)
    p = plan(columns=[copy.deepcopy(BALANCES)])
    approved = "SELECT count(*) FROM hc.application"
    m = Monitor(db)
    with c.engine.granted(grant_for(c, approved, S.of_plan(p, c.disc))):
        for family in (None, "", "ad_hoc"):
            with pytest.raises(AUTH.NotAuthorized, match="family"):
                c.engine.execute("SELECT count(*) FROM hc.application", operation=AUTH.VERIFICATION, family=family)
        assert c.engine.execute("SELECT count(*) FROM hc.application", operation=AUTH.VERIFICATION, family=AUTH.REFERENCE).rows
    assert len(analytical(m)) == 1


def _without(monkeypatch, *families):
    real = S.of_plan

    def narrowed(p, disc):
        r = real(p, disc)
        r.families = frozenset(r.families) - set(families)
        return r
    monkeypatch.setattr(S, "of_plan", narrowed)


def test_a_refused_required_check_withholds_the_dataset(db, tmp_path, monkeypatch):
    _without(monkeypatch, AUTH.REFERENCE)
    c, run, action, sent, v = dataset(db, tmp_path, plan(columns=[copy.deepcopy(BALANCES)]))
    assert action == "unverified" and c.ws.get("dataset") is None
    denied = [e for e in gate(c, run) if e["disposition"] == "denied"]
    assert denied and all(e["family"] == AUTH.REFERENCE for e in denied)


def test_refused_optional_diagnostics_are_omitted_and_disclosed_not_certified(db, tmp_path, monkeypatch):
    _without(monkeypatch, AUTH.TIMING, AUTH.COVERAGE)
    c, run, action, sent, v = dataset(db, tmp_path, plan(columns=[copy.deepcopy(BALANCES)]))
    assert action == "published", c.ws.messages[-1]["text"]
    timing = next(x for x in v["checks"] if x["id"] == "timing")
    assert timing["status"] == "warn" and "not examined" in timing["detail"]
    assert not any("max(days_credit_update)" in x.lower() for x in sent)
    assert c.ws.get("sql")["plan"].get("population_count") is None
