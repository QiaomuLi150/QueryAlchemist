"""No hidden full-catalogue path: every model-request path of the consultation is exercised with every whole-catalogue renderer made to fail, and the sources are audited."""
import re
from pathlib import Path

import pytest

from nl2sql.consultation.controller import Consultation
from nl2sql.experience.service import ExperienceService
from nl2sql.original_db import loader as L
from tests.consultation_support import SPEC_DELINQ, SQL_GOOD, SQL_UNDECLARED, Script, decision, engine_for, make_server, need_pg, sql_answer

pytestmark = need_pg
ROOT = Path(__file__).resolve().parents[1] / "nl2sql"


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    return L.load_original(server, "original_credit")


def test_no_path_of_a_full_consultation_renders_the_whole_catalogue(db, tmp_path, monkeypatch):
    import nl2sql.diag.arms as A
    import nl2sql.m20.context as M
    import nl2sql.retrieval.context as RC

    def boom(*a, **k):
        raise AssertionError("a whole-catalogue render was reached")
    monkeypatch.setattr(A, "render_schema", boom)                  # the engine arms' renderer (generation, repair, post-approval review)
    monkeypatch.setattr(M, "render_schema", boom)                  # the adaptive context's default renderer and its full-schema shortcut
    monkeypatch.setattr(RC, "render_full", boom)                   # the retrieval service's reference / fallback / baseline
    s = Script()
    c = Consultation(engine_for(db.reader_dsn, s), s, experience=ExperienceService(tmp_path / "x.sqlite"))
    s.push("decide", decision("recommend", approaches=[{"name": "A", "rationale": "r", "features": [], "tables": ["credit.credit_tradelines"]}])); c.send("What can I model about credit accounts?")
    s.push("decide", decision("retrieve", retrieve={"queries": ["delinquency"], "tables": []})); s.push("decide", decision("specify", spec=SPEC_DELINQ)); c.send("Add delinquency history.")
    s.push("decide", decision("extract")); s.push("sql", sql_answer(SQL_UNDECLARED)); s.push("sql", sql_answer(SQL_GOOD))          # generation and repair
    r = c.send("Build it.")
    calls_before = len(s.seen)
    out = c.approve(r.run_id)                                      # approval, execution and verification
    assert "The statement ran" in out.text and len(s.seen) == calls_before                    # post-approval review: no model request at all
    c.confirm_definition(r.run_id)
    s.push("decide", decision("lookup", lookup="How many lenders?")); s.push("sql", sql_answer("SELECT COUNT(*) FROM credit.lenders")); c.send("How many lenders?")
    s.push("decide", decision("guide")); s.push("guidance", {"guidance": [], "limitations": []}); c.send("Guidance please")
    c2 = Consultation(engine_for(db.reader_dsn, s), s, experience=ExperienceService(tmp_path / "x.sqlite"))              # reuse path
    s.push("decide", decision("specify", spec=SPEC_DELINQ)); c2.send("spec"); s.push("decide", decision("extract")); s.push("sql", sql_answer(SQL_GOOD)); r2 = c2.send("extract")
    assert r2.run_id and "reused from experience" not in r2.text                                   # a confirmation admitted nothing: the statement is generated again
    assert {r.path for r in c.gateway.log} >= {"decide", "sql", "sql_repair", "guidance"}


def test_the_consultation_sources_never_reference_the_whole_catalogue_renderers():
    for pkg in ("consultation", "experience"):
        for f in (ROOT / pkg).glob("*.py"):
            text = f.read_text()
            assert not re.search(r"render_schema|render_full|\.reference\(|mode=.full.", text), f"{f.name} reaches a whole-catalogue path"


def test_the_consultation_never_uses_the_engine_arms_or_the_seven_table_consultant():
    for f in (ROOT / "consultation").glob("*.py"):
        text = f.read_text()
        imports = re.findall(r"^\s*(?:from|import)\s+(\S+)", text, re.M)
        assert [i for i in imports if "consultant" in i] in ([], ["..consultant.workspace"]), (f.name, imports)                    # only the generic versioned workspace is shared
        assert not re.search(r"\bhc\.|sk_id_curr|home credit", text, re.I), f.name
        assert not re.search(r"engine\.propose|\.review\(", text), f.name
