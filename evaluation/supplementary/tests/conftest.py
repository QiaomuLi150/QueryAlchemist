"""Fixtures of the harness's own tests: the original database in a disposable PostgreSQL (once per session) and fresh scripted environments. No model, no embedding service, no GPU."""
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QA_REVIEWED_OPERATORS", "0")
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from nl2sql.pgtemp import default_pg_bin  # noqa: E402

need_pg = pytest.mark.skipif(not default_pg_bin(), reason="no PostgreSQL binaries")


@pytest.fixture(scope="session")
def db():
    from nl2sql.original_db.loader import original_database
    with original_database() as d:
        yield d


@pytest.fixture(scope="session")
def catalogue(db):
    from nl2sql.qa.engine import introspect, sample_values
    from nl2sql.retrieval.docs import read_constraints
    tables = introspect(db.reader_dsn)
    return tables, sample_values(db.reader_dsn, tables), read_constraints(db.reader_dsn, tables)


@pytest.fixture
def fresh(db, tmp_path):
    """fresh() -> (env, script): a new ledger and a new scripted model each call."""
    from evaluation.supplementary.doubles import Script
    from evaluation.supplementary.systems import make_env
    n = {"i": 0}

    def make(cap=60, **kw):
        n["i"] += 1
        s = Script()
        d = tmp_path / f"e{n['i']}"
        return make_env(db.reader_dsn, s, d / "ledger.jsonl", cap=cap, work=d / "w", counter=lambda x: len(x) // 4, **kw), s
    return make
