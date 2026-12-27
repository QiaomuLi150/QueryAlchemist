"""Required tables survive the SQL-step context pack (CTX-BUDGET). A table the specification needs, already in the pack only as a ranked neighbour or expansion, used to be dropped by the budget
when ANOTHER needed table was included, and the turn then refused with "the context budget could not hold every table this needs". Required tables are now pinned in place first.
The control is built from the catalogue and a plain question (no evaluation scenario): with a 2,000-token pack budget the frozen inclusion order drops the first table and keeps the second."""
import importlib.util
from pathlib import Path

import pytest

from nl2sql.original_db import loader as L
from nl2sql.qa.engine import introspect, sample_values
from nl2sql.retrieval.context import ContextPolicy, ContextService
from nl2sql.retrieval.docs import read_constraints
from nl2sql.retrieval.interfaces import ContextRequest
from tests.consultation_support import make_server, need_pg

QUESTION = "Which consumers have late payments and what is their credit limit?"
WEAK, OTHER = "utilities.utility_billing_cycles", "applications.application_channel_attribution"


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def svc(server):
    db = L.load_original(server, "original_credit")
    tables = introspect(db.reader_dsn)
    return ContextService(tables, samples=sample_values(db.reader_dsn, tables), constraints=read_constraints(db.reader_dsn, tables), policy=ContextPolicy(budget_tokens=2000))


@pytest.fixture(scope="module")
def legacy():
    p = Path(__file__).resolve().parents[1] / "evaluation" / "tools" / "required_table_pinning_check.py"
    spec = importlib.util.spec_from_file_location("required_table_pinning_check", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.legacy_pack


@need_pg
def test_the_control_reproduces_the_displacement_under_the_frozen_inclusion_order(svc, legacy):
    base = svc.retrieve(QUESTION)
    assert WEAK in base.tables and base.roles[WEAK] in ("neighbour", "expanded") and OTHER not in base.tables
    ctx = legacy(svc, QUESTION, (WEAK, OTHER))
    assert OTHER in ctx.tables and WEAK not in ctx.tables                    # the earlier-retrieved needed table was displaced


@need_pg
def test_required_tables_are_pinned_in_place_and_both_survive(svc):
    pack = svc.retrieve(ContextRequest(QUESTION, must_include=(WEAK, OTHER)))
    assert WEAK in pack.tables and OTHER in pack.tables
    assert pack.roles[WEAK] == "pinned" and pack.roles[OTHER] == "pinned"
    assert any("pinned" in s for s in pack.retrieval["steps"])


@need_pg
def test_pinning_is_order_independent_and_idempotent(svc):
    a = svc.retrieve(ContextRequest(QUESTION, must_include=(WEAK, OTHER)))
    b = svc.retrieve(ContextRequest(QUESTION, must_include=(OTHER, WEAK, WEAK)))
    assert set(a.tables) == set(b.tables) and a.roles == b.roles


@need_pg
def test_without_required_tables_nothing_changes_and_unrequired_tables_are_still_dropped_by_the_budget(svc):
    plain = svc.retrieve(QUESTION)
    same = svc.retrieve(ContextRequest(QUESTION, must_include=()))
    assert plain.tables == same.tables and plain.tokens == same.tokens and plain.roles == same.roles
    big = svc.retrieve(ContextRequest(QUESTION, must_include=(WEAK, OTHER)))
    assert {t for t in big.tables if big.roles[t] == "pinned"} == {WEAK, OTHER}                    # only what was required is pinned
    assert all(big.roles[t] in ("pinned", "anchor", "bridge", "neighbour", "expanded") for t in big.tables)       # bridges that connect an included table are added as before


@need_pg
def test_a_table_outside_the_scope_is_never_pinned_or_added(svc):
    pack = svc.retrieve(ContextRequest(QUESTION, must_include=("no.such_table", WEAK)))
    assert "no.such_table" not in pack.tables and WEAK in pack.tables
