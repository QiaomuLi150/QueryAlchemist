"""M24 P0-A: the reviewed context layer (nl2sql/consultant/concepts.json, nl2sql/consultant/context.py).

Each contrasting example is a plan in the plan format. It must be valid against the catalog, be computed by the reviewed operators (no model), and
deliver exactly what an independently written SQL reference over the RAW tables computes on the synthetic database (the references below were written
from the column documentation, not from the compiler's output). Every reference must also be non-trivial on the fixture, or the comparison proves nothing.

The rendering must reach the planner (catalog_text), and must not mention a table or column the principal cannot read."""
import copy
import math

import psycopg
import pytest

from nl2sql.consultant import compile as K
from nl2sql.consultant import consultant as C
from nl2sql.consultant import context as CX
from nl2sql.consultant.data import LendingDB, semantics
from tests.test_m22 import make

REFERENCES = {
    "X1": "SELECT a.sk_id_curr, (SELECT count(*) FROM hc.previous_application p WHERE p.sk_id_curr = a.sk_id_curr) FROM hc.application a",
    "X2": "SELECT p.sk_id_prev, p.amt_credit, a.amt_income_total FROM hc.previous_application p LEFT JOIN hc.application a ON a.sk_id_curr = p.sk_id_curr",
    "X3": "SELECT a.sk_id_curr, (SELECT count(*) FROM hc.credit_card_balance b WHERE b.sk_id_curr = a.sk_id_curr AND b.months_balance BETWEEN -3 AND -1 "
          "AND b.sk_dpd > 0) FROM hc.application a",
    "X4": "SELECT a.sk_id_curr, (SELECT avg(b.amt_balance) FROM hc.credit_card_balance b WHERE b.sk_id_curr = a.sk_id_curr AND b.months_balance BETWEEN -6 AND -1) "
          "FROM hc.application a",
    "X5": "SELECT a.sk_id_curr, (SELECT count(DISTINCT b.sk_id_prev) FROM hc.credit_card_balance b WHERE b.sk_id_curr = a.sk_id_curr) FROM hc.application a",
    "X6": "SELECT a.sk_id_curr, (SELECT count(*) FROM hc.previous_application p WHERE p.sk_id_curr = a.sk_id_curr AND p.name_contract_status = 'Refused') "
          "FROM hc.application a",
    # late instalments from the raw payment records, as documented: an instalment due before the application, with a payment made before the application
    # that came after its due day (payments on or after the application day are not yet made)
    "X7": "SELECT a.sk_id_curr, (SELECT count(*) FROM (SELECT 1 FROM hc.installments_payments i WHERE i.sk_id_curr = a.sk_id_curr AND i.days_instalment < 0 "
          "GROUP BY i.sk_id_prev, i.num_instalment_version, i.num_instalment_number "
          "HAVING bool_or(i.days_entry_payment < 0 AND i.days_entry_payment > i.days_instalment)) late) FROM hc.application a",
    "X8": "SELECT name_contract_type, avg(target::numeric) FROM hc.application WHERE target IS NOT NULL GROUP BY name_contract_type",
}


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("m24ctx"), applicants=300, unlabeled=30) as d:
        yield d


@pytest.fixture(scope="module")
def con(db, tmp_path_factory):
    c, _ = make(db, tmp_path_factory.mktemp("m24ctx-w"), operators=True)
    return c


def full(example: dict) -> dict:
    p = copy.deepcopy(example["plan"])
    return {"title": example["id"], "approach_type": "descriptive", "population": "everyone" if not p["population_filter"] else "applicants whose outcome is known",
            "target": "", "include_unknown_outcomes": False, "temporal": "", **p}


def rows(db, sql):
    with psycopg.connect(db.reader_dsn) as pg:
        cur = pg.execute(sql)
        return [d.name for d in cur.description], cur.fetchall()


def same(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, str) or isinstance(b, str):
        return a == b
    return math.isclose(float(a), float(b), rel_tol=1e-12, abs_tol=1e-12)


def test_every_example_has_a_reference():
    assert {x["id"] for x in CX.concepts()["contrasts"]} == set(REFERENCES)


@pytest.mark.parametrize("x", CX.concepts()["contrasts"], ids=lambda x: x["id"])
def test_each_example_is_a_valid_plan_computed_by_the_reviewed_operators_and_equal_to_its_reference(db, con, x):
    plan, problems = C.check_plan(full(x), con.disc)
    assert not problems, problems
    assert K.unsupported(plan, con.disc) == []
    names, got = rows(db, K.compile_plan(plan, con.disc))
    _, want = rows(db, REFERENCES[x["id"]])
    keys = 1                                                         # the first reference column identifies the row
    measured = [c["name"] for c in x["plan"]["columns"] if c["name"] not in x["plan"].get("group_by", [])]
    key_name = C.keys_of(plan, con.disc)[0] if plan["grain"] != "group" else plan["group_by"][0]
    have = {r[names.index(key_name)]: [r[names.index(m)] for m in measured] for r in got}
    ref = {r[0]: list(r[keys:]) for r in want}
    assert set(have) == set(ref), (len(have), len(ref))
    bad = [(k, have[k], ref[k]) for k in ref if not all(same(a, b) for a, b in zip(have[k], ref[k]))]
    assert not bad, bad[:5]
    values = [v for r in ref.values() for v in r if v is not None]
    assert values and any(v != 0 for v in values), "the reference is trivial on this fixture"


def test_the_planner_sees_notes_levels_rules_and_examples(con):
    text = con.disc.catalog_text("number of previous applications per applicant")
    assert "NOTES: key: sk_id_prev, months_balance | monthly stocks" in text            # credit card snapshot semantics
    assert "past due when status IN ('1','2','3','4','5')" in text
    assert "ANALYSIS LEVELS" in text and "PLANNING RULES" in text and "CONTRASTING EXAMPLES" in text
    for x in CX.concepts()["contrasts"]:
        assert CX.render_example(x) in text
    assert "ANALYSIS LEVELS" in C.SYSTEM and "CONTRASTING EXAMPLES" in C.SYSTEM


def test_rendered_example_says_what_the_plan_does():
    x3 = next(x for x in CX.concepts()["contrasts"] if x["id"] == "X3")
    assert CX.render_example(x3) == ('X3 "For each applicant, how many card-months in the three months before the application had any days past due" -> grain applicant; '
                                     "n_card_months_past_due_3m = count of hc.credit_card_balance.sk_id_prev where months_balance >= -3 and months_balance <= -1 "
                                     "and sk_dpd > 0; no record -> 0. NOT: three columns, one per month, or grain history_record over hc.credit_card_balance; "
                                     "one count over the three months was asked for.")


def test_nothing_outside_the_grant_is_mentioned():
    sem = semantics()
    granted = {"hc.application", "hc.previous_application"}
    allowed = {"hc.application." + c for c in sem["tables"]["hc.application"]["columns"]} | {"hc.previous_application.sk_id_prev", "hc.previous_application.sk_id_curr"}
    text = CX.render(granted, lambda r: r in allowed)
    assert "credit_card_balance" not in text and "hc.bureau" not in text and "hc.instalment" not in text
    assert "X1 " in text and "X6 " not in text and "X2 " not in text            # X6 reads name_contract_status, X2 amt_credit: not granted
    cc = sem["tables"]["hc.credit_card_balance"]
    notes = CX.table_notes(cc, CX.Scope({"hc.credit_card_balance": {"sk_id_prev", "sk_id_curr", "months_balance"}}), "hc.credit_card_balance")   # M24-Q: scope form
    assert all("amt_balance" not in n and "amt_credit_limit_actual" not in n for n in notes)
    assert any(n.startswith("key: sk_id_prev, months_balance") for n in notes)


def test_the_context_adds_a_bounded_amount_of_prompt(con):
    """Recorded for the resource protocol: the planner's catalog grows by the notes and the context block, and stays well inside the 16,384-token window."""
    text = con.disc.catalog_text("x")
    block = CX.render(set(con.disc.tables), con.disc.has)
    assert len(block) < 9000 and len(text) < 26000, (len(block), len(text))


def test_a_prompt_near_the_window_is_built_compactly(db, tmp_path):
    """M24: a long conversation must leave room for the reply in the served window. The compact form drops the example plans first, then shortens the
    verbatim history; what the user said earlier is still listed IN FULL (requirements are never dropped to fit), so an extreme conversation can still
    exceed the budget: the guard reduces the prompt, it does not guarantee it (disclosed residual risk)."""
    from tests.test_m22 import Script
    from nl2sql.consultant import service as SV
    s = Script()
    c = SV.Consultation(SV.default_engine(db.reader_dsn, s), state_dir=tmp_path, operators=True)
    c.ws.say("user", "only cash loans, and keep every applicant with no history " + "please " * 20)
    for i in range(30):
        c.ws.say("user", f"message {i}: " + "a long explanation of what I need " * 15)
        c.ws.say("assistant", "noted " * 60)
    msgs = c._messages("one more")
    size = len(msgs[0]["content"]) + len(msgs[1]["content"])
    full = len(C.SYSTEM) + len(c.disc.catalog_text("x")) - len(c.disc.catalog_text("x", compact=True))
    assert c.context_trims and c.context_trims[-1]["history_kept"] in (8, 4) and "CONTRASTING EXAMPLES" not in msgs[1]["content"]   # V1.1 / A: the ladder has one rung below V1's last (4 verbatim messages), and nothing the user said is cut
    assert size == c.context_trims[-1]["chars"] and full > 0
    assert "only cash loans, and keep every applicant with no history" in msgs[1]["content"]          # earlier user words are kept
    short = SV.Consultation(SV.default_engine(db.reader_dsn, s), state_dir=tmp_path / "s", operators=True)
    short.ws.say("user", "hello")
    assert "CONTRASTING EXAMPLES" in short._messages("hello")[1]["content"] and not short.context_trims
