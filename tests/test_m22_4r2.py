"""M22.4-R2: final containment. Every direct source-query approval is EXACT, whatever its shape.

M22.4-R1-Q found that the one-relation statement scope dropped PostgreSQL relation modifiers (ONLY, TABLESAMPLE): the review read rows the approved statement
excluded. R2 removes statement-derived scope instead of patching modifiers: the approved statement runs alone, no verification read is admitted under its
grant, the optional review is skipped (audited), and the answer is labelled "executed, not verified". Datasets keep their plan-scoped verification.

Judge of what was read: PostgreSQL's own statement log (every statement since the mark, not only those naming a source relation). Excluded-row invariance: the
logged statements are re-executed before and after a mutation of a record the approved statement excludes."""
import re

import psycopg
import pytest

from nl2sql.consultant import scope as S
from nl2sql.consultant.data import LendingDB
from nl2sql.qa import authorization as AUTH
from nl2sql.qa.engine import ProbeExecutor, ProbeRefused
from tests.pg_monitor import Monitor
from tests.test_m22 import ask, col, make, plan
from tests.test_m22_4r1 import invariant


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("m224r2"), applicants=300, unlabeled=30) as d:
        with psycopg.connect(d.admin_dsn, autocommit=True) as a:
            a.execute("ALTER TABLE hc.application ADD COLUMN intake_batch text")
            a.execute("UPDATE hc.application SET intake_batch = 'B-' || sk_id_curr::text")
            a.execute("UPDATE hc.application SET intake_batch = 'Selected' WHERE sk_id_curr = (SELECT min(sk_id_curr) FROM hc.application)")
            # the M22.4-R1-Q fixture: an inherited relation holding one more 'Selected' record
            a.execute("CREATE TABLE hc.archived_application_fixture () INHERITS (hc.application)")
            a.execute("INSERT INTO hc.archived_application_fixture (sk_id_curr, name_contract_type, intake_batch) VALUES (900001, 'Cash loans', 'Selected')")
            a.execute("GRANT SELECT ON hc.archived_application_fixture TO PUBLIC")
            a.execute("ANALYZE hc.application")
        yield d


SHAPES = {   # representative direct-query shapes, including the two R1-Q counterexamples
    "single_relation": "SELECT count(*) AS n FROM hc.application a WHERE a.intake_batch = 'Selected'",
    "only_parent": "SELECT count(*) AS n FROM ONLY hc.application a WHERE a.intake_batch = 'Selected'",
    "tablesample": "SELECT count(*) AS n FROM hc.application AS a TABLESAMPLE BERNOULLI (25) REPEATABLE (17) WHERE a.intake_batch = 'Selected'",
    "derived_table": "SELECT count(*) AS n FROM (SELECT sk_id_curr FROM hc.application WHERE intake_batch = 'Selected') AS eligible",
    "inner_join": "SELECT count(DISTINCT a.sk_id_curr) AS n FROM hc.application a JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr WHERE b.credit_active = 'Active'",
    "left_anti_join": "SELECT count(*) AS n FROM hc.application a LEFT JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr WHERE b.sk_id_bureau IS NULL",
    "cross_relation_or": "SELECT count(DISTINCT a.sk_id_curr) AS n FROM hc.application a JOIN hc.bureau b ON b.sk_id_curr = a.sk_id_curr "
                         "WHERE a.target = 1 OR b.credit_active = 'Active'",
    "repeated_relation": "SELECT count(*) AS n FROM hc.application a JOIN hc.application b ON b.name_contract_type = a.name_contract_type "
                         "AND b.sk_id_curr < a.sk_id_curr WHERE a.intake_batch = 'Selected'",
    "exists_subquery": "SELECT count(*) AS n FROM hc.application a WHERE EXISTS (SELECT 1 FROM hc.bureau b WHERE b.sk_id_curr = a.sk_id_curr)",
    "scalar_subquery": "SELECT (SELECT count(*) FROM hc.bureau) AS n",
    "cte": "WITH x AS (SELECT sk_id_curr FROM hc.application WHERE target = 1) SELECT count(*) AS n FROM x",
    "union": "SELECT count(*) AS n FROM (SELECT sk_id_curr FROM hc.application UNION SELECT sk_id_curr FROM hc.bureau) u",
    "group_having": "SELECT name_contract_type, count(*) AS n FROM hc.application GROUP BY 1 HAVING count(*) > 1",
    "window_function": "SELECT sk_id_curr, rank() OVER (ORDER BY amt_income_total DESC) AS r FROM hc.application ORDER BY r LIMIT 5",
    "distinct": "SELECT DISTINCT name_contract_type FROM hc.application",
}


def lookup(db, path, question, sql):
    c, s = make(db, path)
    s.actions.append(ask(question, "all_data"))
    s.sql.append(sql)
    c.send(question)
    run = c.lookup_run()
    shown = c.ws.messages[-1]["text"]
    m = Monitor(db)
    action = c.approve(run.run_id)["action"]
    return c, run, shown, action, m.statements()


CONTROL = ("BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT", "RELEASE", "SET ", "SHOW ", "RESET ", "EXPLAIN ")


def data_reads(statements):
    """Every logged statement that can read row data: all of them except transaction/session control, EXPLAIN (plans only), `SELECT 1`, and catalog queries
    that name no source relation. Catalog statistics (pg_stats / pg_statistic hold column values) count as data reads."""
    out = []
    for x in statements:
        u = x.strip().upper()
        if u.startswith(CONTROL) or u == "SELECT 1":
            continue
        catalog_only = ("PG_" in u or "INFORMATION_SCHEMA" in u) and not re.search(r"\bHC(_RESTRICTED)?\s*\.|\"HC\"\s*\.", u)
        if catalog_only and "PG_STAT" not in u:
            continue
        out.append(x)
    return out


@pytest.mark.parametrize("shape", list(SHAPES))
def test_every_direct_source_query_runs_alone_and_is_labelled_unverified(db, tmp_path, shape):
    sql = SHAPES[shape]
    c, run, shown, action, logged = lookup(db, tmp_path, "Answer this question about the source data.", sql)
    assert "Approving runs **this query alone**" in shown and "executed, not verified" in shown
    assert action == "answered", c.ws.messages[-1]["text"]
    assert run.scope is AUTH.EXACT
    reads = data_reads(logged)
    assert len(reads) == 1 and sql in reads[0], reads                                 # PostgreSQL received the approved statement and no other read
    audit = [e for e in c.qa.audit if e["run"] == run.run_id]
    assert [e["operation"] for e in audit if e["event"] == "source_statement"] == ["approved"]
    assert [e for e in audit if e["event"] == "review_skipped"]
    assert [e["auxiliary_reads"] for e in audit if e["event"] == "approved"] == ["none"]
    with psycopg.connect(db.reader_dsn) as pg:
        assert c.ws.answers[-1]["rows"] == [list(r) for r in pg.execute(sql).fetchall()]
    assert c.ws.answers[-1]["verification"] == "executed_not_verified"
    assert "Executed, not verified" in c.ws.messages[-1]["text"]


def test_the_only_counterexample_reads_nothing_the_inherited_record_can_change(db, tmp_path):
    """R1-Q: the review of this ONLY query counted the inherited record (2) although the approved statement excluded it (1)."""
    c, run, _, action, logged = lookup(db, tmp_path, "Count Selected applicants in the parent table only.", SHAPES["only_parent"])
    assert action == "answered" and c.ws.answers[-1]["rows"] == [[1]]
    reads = data_reads(logged)
    assert len(reads) == 1
    changed = invariant(db, reads, lambda a: a.execute("UPDATE hc.archived_application_fixture SET intake_batch = 'Different' WHERE sk_id_curr = 900001"),
                        lambda a: a.execute("UPDATE hc.archived_application_fixture SET intake_batch = 'Selected' WHERE sk_id_curr = 900001"))
    assert changed == []


def test_the_tablesample_counterexample_reads_only_the_approved_sample(db, tmp_path):
    """R1-Q: the review of this sampled query counted the whole relation. Now only the approved statement runs; its own result is the database's answer
    over its sample, and nothing else is read."""
    c, run, _, action, logged = lookup(db, tmp_path, "In a reproducible 25 percent sample, count Selected applicants.", SHAPES["tablesample"])
    assert action == "answered"
    reads = data_reads(logged)
    assert len(reads) == 1 and "TABLESAMPLE BERNOULLI (25) REPEATABLE (17)" in reads[0]
    assert not any("intake_batch = 'Selected'" in x and "TABLESAMPLE" not in x for x in logged)


def test_no_verification_family_is_admitted_under_a_direct_source_grant(db, tmp_path):
    c, run, _, action, _ = lookup(db, tmp_path, "Count Selected applicants.", SHAPES["single_relation"])
    assert action == "answered"
    m = Monitor(db)
    with c.qa.granted(run):
        assert c.engine.grant().families == frozenset()
        for family in list(AUTH.FAMILIES) + [None, "anything"]:
            for probe in ("SELECT count(*) FROM hc.application", "SELECT count(*) FROM ONLY hc.application",
                          "SELECT count(*) FROM hc.application TABLESAMPLE BERNOULLI (25)", "SELECT count(*) FROM hc.bureau"):
                with pytest.raises(ProbeRefused):
                    ProbeExecutor(c.engine, family=family)(probe)
                with pytest.raises(AUTH.NotAuthorized):
                    c.engine.execute(probe, operation=AUTH.VERIFICATION, family=family)
    assert data_reads(m.statements()) == []
    denied = [e for e in c.qa.audit if e["event"] == "source_statement" and e["run"] == run.run_id and e["disposition"] != "admitted"]
    assert denied and all(e["operation"] == "verification" for e in denied)


def test_the_statement_scope_path_is_removed():
    assert not hasattr(S, "of_statement")
    assert AUTH.families_of(AUTH.EXACT) == frozenset()


def test_a_dataset_keeps_its_plan_scoped_verification(db, tmp_path):
    """The containment is limited to direct source questions: a dataset approval still carries the plan's scope and its required and optional families."""
    p = plan(columns=[col("bureau_credits", "number of bureau credits", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero")])
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": p})
    c.send("build")
    assert c.generate_sql()["action"] == "extract"
    run = c.run()
    assert c.approve(run.run_id)["action"] == "published", c.ws.messages[-1]["text"]
    assert run.scope is not AUTH.EXACT and AUTH.families_of(run.scope) == AUTH.PLAN_FAMILIES
    fams = {e["family"] for e in c.qa.audit if e["event"] == "source_statement" and e["run"] == run.run_id and e["operation"] == "verification"
            and e["disposition"] == "admitted"}
    assert AUTH.REFERENCE in fams
