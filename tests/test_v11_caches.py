"""V1.1 / C: the two repeated-computation caches keep V1's exact output and the authorization filter's meaning.
Cache identity: Discovery.tables is keyed on the engine.tables list object (and its length); the name sets of context.permits live on the Scope instance, keyed on
`known`. Invalidation: a refresh replaces the list; a new request builds a new Scope. Reference: V1's permits, copied below, rebuilding the sets on every call."""
import re
import threading

import psycopg
import pytest

from nl2sql.consultant import context as CX
from nl2sql.consultant.data import READER, LendingDB
from nl2sql.consultant.discovery import Discovery
from tests.test_m22 import make


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("v11c"), applicants=200, unlabeled=20) as d:
        yield d


def v1_permits(scope, text, home=None, requires=(), strict=True, known=frozenset()):
    """V1's `permits` (fed5583b), the name sets rebuilt from the whole scope on every call."""
    if not all(scope.allows(r) for r in requires):
        return False
    rels, short, cols = CX.documented()
    schemas = {r.partition(".")[0] for r in rels} | {t.partition(".")[0] for t in scope.columns} | {k.partition(".")[0] for k in known if "." in k}
    bare_known = cols | scope.names | {k.rpartition(".")[2] for k in known if k.count(".") == 2}
    short_known = short | {k.partition(".")[2] for k in known if k.count(".") == 1}
    words = CX.format_words()
    low = text.lower()
    rest = []
    for m in CX._QUAL.finditer(low):
        a, b, c = m.groups()
        if a in schemas:
            if not scope.allows(f"{a}.{b}" + (f".{c}" if c else "")):
                return False
        else:
            rest += [w for w in (b, c) if w and "_" in w]
    low = CX._QUAL.sub(" ", low)
    home_cols = CX.documented_columns().get(home, frozenset()) | scope.columns.get(home, frozenset()) if home else frozenset()
    for w in CX._WORD.findall(low) + rest:
        if w in words:
            continue
        if w in short_known:
            if w not in scope.short:
                return False
            continue
        if home and w in home_cols:
            if not scope.allows(f"{home}.{w}"):
                return False
            continue
        if w in bare_known:
            if w not in scope.names:
                return False
            continue
        if strict:
            return False
    return True


def corpus(disc):
    out = []
    for t in disc.tables:
        m = disc.meta(t)
        out += [(m.get("title", ""), t), (m.get("grain", ""), t)] + [(n, t) for n in m.get("notes", [])] + [(d, t) for d in m.get("columns", {}).values()]
    out += [("hc.bureau.days_credit joined to hc.application", None), ("uses amt_credit_sum and days_credit_enddate", "hc.bureau"), ("the sk_id_prev of previous_application", None),
            ("hc.secret.token", None), ("a_made_up_word_here", None), ("see gone_metric for the definition", None), ("the gone_table is described elsewhere", None), ("hc.application.target and bureau", None), ("x.sk_id_prev", None)]
    return out


def scopes(disc):
    full = disc.scope()
    cols = {t: set(c) for t, c in full.columns.items()}
    no_bureau = {t: c for t, c in cols.items() if t != "hc.bureau"}
    no_col = {t: (c - {"amt_credit_sum"} if t == "hc.bureau" else c) for t, c in cols.items()}
    return [full, CX.Scope(no_bureau), CX.Scope(no_col), CX.Scope({})]


def test_permits_equals_v1_on_every_scope_text_and_known_set(db, tmp_path):
    c, _ = make(db, tmp_path)
    texts, n = corpus(c.disc), 0
    for sc in scopes(c.disc):
        for known in (frozenset(), frozenset({"hc.bureau.amt_credit_sum", "hc.bureau", "hc.gone.col", "hc.gone.gone_metric", "hc.gone_table"}), {"hc.bureau.amt_credit_sum"}, {"hc.gone.gone_metric"}):
            for text, home in texts:
                for strict in (True, False):
                    for _ in range(2):                                 # the second call is answered from the cache
                        assert CX.permits(sc, text, home, strict=strict, known=known) == v1_permits(sc, text, home, strict=strict, known=known), (text, home, strict)
                        n += 1
    assert n > 1000


def test_the_name_sets_live_on_the_scope_and_die_with_it(db, tmp_path):
    c, _ = make(db, tmp_path)
    a = c.disc.scope()
    assert "_name_sets" not in a.__dict__
    CX.permits(a, "hc.bureau.amt_credit_sum", None)
    assert a.__dict__["_name_sets"]
    b = CX.Scope({t: set(cs) for t, cs in a.columns.items() if t != "hc.bureau"})          # a request after a revocation
    assert "_name_sets" not in b.__dict__
    assert CX.permits(a, "hc.bureau.amt_credit_sum", None) and not CX.permits(b, "hc.bureau.amt_credit_sum", None)      # a's cache does not reach b, nor b's reach a
    assert CX.permits(a, "hc.bureau.amt_credit_sum", None)
    assert not any(isinstance(v, dict) and v and k.startswith("_C") for k, v in vars(CX).items())                     # no module-level cache


def test_tables_dict_is_built_once_per_engine_list_and_equals_the_fresh_build(db, tmp_path):
    c, _ = make(db, tmp_path)
    d = c.disc
    assert d.tables is d.tables and d.tables == {t["table_id"]: t for t in d.engine.tables}
    old = d.tables
    d.engine.tables = list(d.engine.tables)                                  # refresh() always assigns a new list
    assert d.tables is not old and d.tables == old
    d.engine.tables.append({"table_id": "hc.zzz", "columns": [], "foreign_keys": [], "primary_key": [], "schema_name": "hc"})      # an in-place edit is seen through the length
    assert "hc.zzz" in d.tables
    d.engine.tables.pop()
    assert "hc.zzz" not in d.tables


def test_a_table_dropped_or_added_is_reflected_on_the_next_sync_and_the_next_request(db, tmp_path):
    c, _ = make(db, tmp_path)
    d = c.disc
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute("CREATE TABLE hc.v11_probe (id integer primary key, label text)")
        a.execute(f"GRANT SELECT ON hc.v11_probe TO {READER}")
        try:
            assert "hc.v11_probe" not in d.tables                               # nothing changes until the catalog is read again
            assert d.sync() and "hc.v11_probe" in d.tables and "hc.v11_probe" in d.scope().columns
            assert CX.permits(d.scope(), "hc.v11_probe.label", None)
            a.execute("ALTER TABLE hc.v11_probe ADD COLUMN extra_flag integer")
            assert d.sync() and "extra_flag" in d.columns("hc.v11_probe")
        finally:
            a.execute("DROP TABLE hc.v11_probe")
    assert d.sync() and "hc.v11_probe" not in d.tables and not CX.permits(d.scope(), "hc.v11_probe.label", None)


def test_a_revoked_grant_leaves_no_trace_in_the_next_request(db, tmp_path):
    c, _ = make(db, tmp_path)
    d = c.disc
    assert CX.permits(d.scope(), "hc.bureau.amt_credit_sum", None) and "hc.bureau" in d.tables
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute(f"REVOKE SELECT ON hc.bureau FROM {READER}")
        try:
            assert d.sync()
            assert "hc.bureau" not in d.tables and not CX.permits(d.scope(), "hc.bureau.amt_credit_sum", None)
        finally:
            a.execute(f"GRANT SELECT ON hc.bureau TO {READER}")
    assert d.sync() and "hc.bureau" in d.tables


def test_concurrent_readers_and_a_refresher_agree_and_never_error(db, tmp_path):
    c, _ = make(db, tmp_path)
    d, errors, stop = c.disc, [], threading.Event()
    want = {text: CX.permits(d.scope(), text, home) for text, home in corpus(d)[:60]}

    def read():
        try:
            while not stop.is_set():
                sc = d.scope()
                for text, home in corpus(d)[:60]:
                    assert CX.permits(sc, text, home) == want[text]
                assert set(d.tables) == {t["table_id"] for t in d.engine.tables}
        except Exception as e:  # noqa: BLE001
            errors.append(repr(e))

    ts = [threading.Thread(target=read) for _ in range(4)]
    [t.start() for t in ts]
    for _ in range(15):                                                      # the refresher: a new list each time, as engine.refresh()
        d.engine.tables = list(d.engine.tables)
    stop.set()
    [t.join(20) for t in ts]
    assert errors == []


def test_a_failed_refresh_clears_the_cached_catalog(db, tmp_path):
    c, _ = make(db, tmp_path)
    d = c.disc
    assert d.tables
    d.engine.tables, d.engine._fp = [], None                                 # what Engine.refresh() leaves when the catalog cannot be read
    assert d.tables == {} and d.scope().columns == {}


def test_two_principals_interleaved_share_no_cached_name_or_table(db, tmp_path):
    """Principal change: a second login that can read one table only, served by the same process, interleaved with the first. Nothing cached for one may be seen by the other."""
    from psycopg.conninfo import make_conninfo
    from nl2sql.consultant.service import Consultation, default_engine
    from tests.test_m22 import Script
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute("DROP ROLE IF EXISTS v11_other")
        a.execute("CREATE ROLE v11_other LOGIN")
        a.execute("GRANT USAGE ON SCHEMA hc TO v11_other")
        a.execute("GRANT SELECT ON hc.application TO v11_other")
    try:
        big, _ = make(db, tmp_path / "a")
        small = Consultation(default_engine(make_conninfo(db.reader_dsn, user="v11_other"), Script()), state_dir=tmp_path / "b", operators=True)
        assert set(small.disc.tables) == {"hc.application"} and len(big.disc.tables) > 1
        for _ in range(3):                                                    # interleaved: each answer comes from its own cache
            assert CX.permits(big.disc.scope(), "hc.bureau.amt_credit_sum", None) and not CX.permits(small.disc.scope(), "hc.bureau.amt_credit_sum", None)
            assert CX.permits(small.disc.scope(), "hc.application.target", None) and "hc.bureau" in big.disc.tables and "hc.bureau" not in small.disc.tables
        assert big.disc.tables is not small.disc.tables and big.disc._tables_cache is not small.disc._tables_cache
    finally:
        with psycopg.connect(db.admin_dsn, autocommit=True) as a:
            a.execute("DROP OWNED BY v11_other")
            a.execute("DROP ROLE IF EXISTS v11_other")
