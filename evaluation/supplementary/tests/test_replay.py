import pytest

from evaluation.supplementary import replay as RP
from evaluation.supplementary.doubles import REQUEST_DELINQ, SQL_COUNT, SQL_GOOD, SQL_UNDECLARED, sql_answer
from evaluation.supplementary.protocols import CaseInput, FixedTurns
from evaluation.supplementary.systems import run_attempt

from .conftest import need_pg

pytestmark = need_pg


class Truth:
    """A scorer double: a statement's result is 'correct' when its SQL is the known-good one."""
    def score(self, case_id, arm, publication):
        return {"correct": publication["sql"].strip() == SQL_GOOD.strip()}


@pytest.fixture
def rp(fresh):
    env, _ = fresh()
    return RP.Replayer(env.engine)


def test_stage_decisions():
    from nl2sql.consultation.sqlcheck import Finding
    d = [Finding("undeclared_join", "defect", "x")]
    ok = []
    assert RP.stage_decision("S0_direct", d, ok, True)["statement"] == "initial"
    assert RP.stage_decision("S1_validated", d, ok, True) == {"decision": "publish", "statement": "repair", "repaired": True, "defect_remains": False}
    assert RP.stage_decision("S1_validated", d, d, True)["defect_remains"] and RP.stage_decision("S1_validated", d, d, True)["decision"] == "publish"
    assert RP.stage_decision("S2_governed", d, d, True)["decision"] == "abstain"
    assert RP.stage_decision("S2_governed", d, None, False)["decision"] == "repair_needed"
    assert RP.stage_decision("S2_governed", ok, None, False)["decision"] == "publish"


def test_a_statement_with_no_defect_is_published_by_every_stage_and_labelled_correct(rp):
    out = RP.replay(rp, [RP.Proposal("g", SQL_GOOD)], Truth())[0]
    assert {s["label"] for s in out["stages"].values()} == {"published_correct"}


def test_a_defective_statement_is_published_by_a0_and_withheld_by_a2_and_the_gain_is_counted(rp):
    out = RP.replay(rp, [RP.Proposal("b", SQL_UNDECLARED, SQL_UNDECLARED)], Truth())[0]
    assert out["stages"]["S0_direct"]["label"] == "published_incorrect"
    assert out["stages"]["S1_validated"]["label"] == "repaired_published_incorrect"
    assert out["stages"]["S2_governed"]["label"] == "abstained_wrong_avoided"


def test_a_correct_statement_withheld_is_a_false_rejection_not_a_success(rp):
    class Wrong:
        def score(self, *a):
            return {"correct": True}                              # the statement WAS right although the checker flags it
    out = RP.replay(rp, [RP.Proposal("f", SQL_UNDECLARED, SQL_UNDECLARED)], Wrong())[0]
    assert out["stages"]["S2_governed"]["label"] == "abstained_false_rejection"
    assert RP.summarize([out])["S2_governed"]["false_rejections"] == 1


def test_a_successful_repair_is_distinguished_from_publication_of_the_initial_statement(rp):
    out = RP.replay(rp, [RP.Proposal("r", SQL_UNDECLARED, SQL_GOOD)], Truth())[0]
    assert out["stages"]["S0_direct"]["label"] == "published_incorrect" and out["stages"]["S2_governed"]["label"] == "repaired_published_correct"


def test_without_a_recorded_repair_the_later_stages_are_undecidable_not_guessed(rp):
    out = RP.replay(rp, [RP.Proposal("n", SQL_UNDECLARED)], Truth())[0]
    assert out["stages"]["S1_validated"]["label"] == "repair_needed" and out["stages"]["S2_governed"]["label"] == "repair_needed"


def test_a_statement_the_gateway_refuses_is_a_rejection_not_a_governance_decision(rp):
    out = RP.replay(rp, [RP.Proposal("u", "SELECT t.nope FROM credit.credit_tradelines t")], Truth())[0]
    assert out["stages"]["S0_direct"]["label"] == "rejected_gateway"


def test_replay_without_a_scorer_reports_decisions_and_leaves_correctness_unlabelled(rp):
    out = RP.replay(rp, [RP.Proposal("g", SQL_GOOD)])[0]
    assert out["stages"]["S0_direct"]["label"] == "published_unscored"


def test_derived_a2_equals_a_live_a2_attempt_on_the_same_statements(fresh):
    """The derivation the plan relies on: one live A1 attempt yields what A2 would have done."""
    (e1, s1), (e2, s2) = fresh(), fresh()
    for s in (s1, s2):
        s.push("sql", sql_answer(SQL_UNDECLARED)); s.push("sql", sql_answer(SQL_UNDECLARED))
    c = CaseInput("d", "extraction", [REQUEST_DELINQ])
    a1, a2 = run_attempt(e1, "A1", c, FixedTurns()), run_attempt(e2, "A2", c, FixedTurns())
    derived = RP.replay(RP.Replayer(e1.engine), [RP.proposals_from_receipt(a1.as_dict())])[0]["stages"]["S2_governed"]
    assert derived["decision"] == "abstain" and a2.outcome == "checks_failed"
    # and for a repair that works
    (e1, s1), (e2, s2) = fresh(), fresh()
    for s in (s1, s2):
        s.push("sql", sql_answer(SQL_UNDECLARED)); s.push("sql", sql_answer(SQL_GOOD))
    a1, a2 = run_attempt(e1, "A1", c, FixedTurns()), run_attempt(e2, "A2", c, FixedTurns())
    d = RP.replay(RP.Replayer(e1.engine), [RP.proposals_from_receipt(a1.as_dict())])[0]["stages"]["S2_governed"]
    assert d["decision"] == "publish" and d["statement"] == "repair" and a2.outcome == "published"


def test_validation_variants_are_filters_on_the_runtime_findings(rp):
    from nl2sql.consultation import sqlcheck as SC
    f = SC.check(SQL_UNDECLARED, rp.meta, rp.graph, rp.as_of, None)
    assert RP.variant_defects(f, "V0") == [] and RP.variant_defects(f, "V1") == [] and RP.variant_defects(f, "V2") == []
    assert [x.code for x in RP.variant_defects(f, "V3")] == ["undeclared_join"] and RP.variant_defects(f, "V4")


def test_the_summary_keeps_governance_gains_and_costs_apart(rp):
    props = [RP.Proposal("a", SQL_GOOD), RP.Proposal("b", SQL_UNDECLARED, SQL_UNDECLARED), RP.Proposal("c", SQL_COUNT)]
    s = RP.summarize(RP.replay(rp, props, Truth()))["S2_governed"]
    assert s["wrong_publications_avoided"] == 1 and s["false_rejections"] == 0 and s["published_correct"] == 1 and s["published_incorrect"] == 1
