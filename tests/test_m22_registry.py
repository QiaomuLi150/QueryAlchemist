"""M22.3-R2, invariant A: no unavailable or unauthorized delivery can be reached through any route.

The delivery registry (nl2sql/consultant/registry.py) is the one source of truth for delivered datasets: identity (run id), chronology (the order the executions happened), retention (the newest
KEPT) and the artifacts a restoration brings back. The earlier parallel plan-keyed cache is gone; going back through the plan history asks the register for the newest delivery of that
plan that can still be brought back exactly, exactly as the restore action does.

A cross-product of stories (same / different plan, same / different SQL, changed source rows), both entry points, both orders, eviction, revoked access, a failed extraction and concurrent
approvals, each judged on the exact rows and on PostgreSQL's statement log; then invariants about the entry points themselves. Real PostgreSQL (disposable), scripted model, no live calls."""
import ast
import copy
import inspect
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import psycopg
import pytest

from nl2sql.consultant import dataset as D
from nl2sql.consultant import registry as R
from nl2sql.consultant import service as S
from nl2sql.consultant.data import READER, LendingDB
from nl2sql.consultant.workspace import _core
from tests.pg_monitor import Monitor
from tests.test_m22 import GOOD_SQL, col, make, plan
from tests.test_m22_restore import ANNUITY, AMOUNT, analytical, deliver, revise

SCRATCH = ["cnt_children", "amt_goods_price", "days_birth", "days_employed", "cnt_fam_members", "days_registration", "own_car_age", "region_population_relative",
           "region_rating_client", "days_last_phone_change", "amt_req_credit_bureau_year"]   # columns of never-delivered plans
SQL_AMOUNT = GOOD_SQL.replace("a.amt_income_total, ", "a.amt_income_total, a.amt_credit, ")
SQL_ANNUITY = SQL_AMOUNT.replace("a.amt_credit, ", "a.amt_credit, a.amt_annuity, ")
EQUIVALENT = GOOD_SQL.replace("a.target IS NOT NULL", "a.target IS NOT NULL AND 1 = 1")           # the same plan, different SQL
EQUIVALENT2 = GOOD_SQL.replace("a.target IS NOT NULL", "a.target IS NOT NULL AND 2 = 2")


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("registry"), applicants=300, unlabeled=30) as d:
        yield d


@pytest.fixture()
def bump(db):
    done = []

    def go(key, delta=100):
        with psycopg.connect(db.admin_dsn, autocommit=True) as a:
            a.execute("UPDATE hc.application SET amt_income_total = amt_income_total + %s WHERE sk_id_curr = %s", (delta, key))
        done.append((key, delta))
    yield go
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        for key, delta in done:
            a.execute("UPDATE hc.application SET amt_income_total = amt_income_total - %s WHERE sk_id_curr = %s", (delta, key))


class Story:
    """A consultation in which deliveries are made one after another; what each delivery held when it was delivered is remembered here, independently of the application."""

    def __init__(self, db, tmp_path, bump):
        self.db, self.bump = db, bump
        self.c, self.s = make(db, tmp_path)
        self.s.actions.append({"action": "plan", "reply": "here", "plan": plan()})
        self.c.send("predict repayment trouble for cash loans")
        self.expected: dict[str, list] = {}            # delivery id -> its rows
        self.plan_core: dict[str, str] = {}
        self.moves = 0

    def deliver(self, sql, change=None, changed_rows=False):
        if change:
            self.s.actions.append(revise(**change))
            self.c.send("change the plan")
        if changed_rows:
            self.bump(next(iter(self.expected.values()))[0][0])
        deliver(self.c, self.s, sql)
        d = self.c.ws.deliveries[-1]
        self.expected[d["id"]] = copy.deepcopy(self.c.ws.get("dataset")["rows"])
        self.plan_core[d["id"]] = d["plan_core"]
        return d

    def move_on(self):
        """Leave the delivered plans: a new plan that was never delivered becomes current (each call adds another column), so every delivered plan is an earlier version."""
        name = SCRATCH[self.moves]
        self.moves += 1
        self.s.actions.append(revise(add_columns=[col(name, name, f"hc.application.{name}")]))
        out = self.c.send(f"also add {name}")["action"]
        assert out == "revise", (out, self.c.error, [m["text"][:200] for m in self.c.ws.messages[-2:]])

    def version_of(self, plan_core):
        return next(v for v, p in self.c._plan_versions().items() if _core(p) == plan_core)

    def on_screen(self):
        ds = self.c.ws.get("dataset")
        return ds and ds["run_id"], ds and ds["rows"]


def newest_for(story, plan_core, retained=None):
    ids = [d["id"] for d in story.c.ws.deliveries if d["plan_core"] == plan_core and (retained is None or d["id"] in retained)]
    return ids[-1] if ids else None


STORIES = {
    "same plan, same SQL, rows changed between": lambda st: [st.deliver(GOOD_SQL), st.deliver(GOOD_SQL, changed_rows=True), st.deliver(GOOD_SQL, changed_rows=True)],
    "same plan, same SQL, rows unchanged": lambda st: [st.deliver(GOOD_SQL), st.deliver(GOOD_SQL), st.deliver(GOOD_SQL)],
    "same plan, different SQL": lambda st: [st.deliver(GOOD_SQL), st.deliver(EQUIVALENT, changed_rows=True), st.deliver(EQUIVALENT2)],
    "different plans": lambda st: [st.deliver(GOOD_SQL), st.deliver(SQL_AMOUNT, dict(add_columns=[AMOUNT])), st.deliver(SQL_ANNUITY, dict(add_columns=[ANNUITY]))],
    "a plan delivered again after another one": lambda st: [st.deliver(GOOD_SQL), st.deliver(SQL_AMOUNT, dict(add_columns=[AMOUNT])),
                                                           st.deliver(GOOD_SQL, dict(remove_columns=["amt_credit"]), changed_rows=True)],
}


@pytest.mark.parametrize("story", list(STORIES))
@pytest.mark.parametrize("order", ["oldest first", "newest first"])
def test_every_delivery_comes_back_exactly_by_both_routes_in_either_order(db, tmp_path, bump, story, order):
    st = Story(db, tmp_path, bump)
    STORIES[story](st)
    st.move_on()
    c, m = st.c, Monitor(db)
    ids = [d["id"] for d in c.ws.deliveries]
    for did in (ids if order == "oldest first" else ids[::-1]):
        c.restore_dataset(did)                                                    # direct: exactly that delivery
        run_id, rows = st.on_screen()
        assert run_id == next(d["run_id"] for d in c.ws.deliveries if d["id"] == did) and rows == st.expected[did], (story, did)
        assert c._current_delivery()["id"] == did
        for core in dict.fromkeys(st.plan_core[i] for i in ids):                  # through the plan history: the newest delivery of that plan, whatever was restored last
            st.move_on()
            c.go_back(st.version_of(core))
            run_id, rows = st.on_screen()
            want = newest_for(st, core)
            assert run_id == next(d["run_id"] for d in c.ws.deliveries if d["id"] == want) and rows == st.expected[want], (story, did, core, want)
    assert analytical(m) == []
    assert [d["id"] for d in c.ws.deliveries] == ids                               # no restoration changed what happened in what order


def test_restoring_an_older_delivery_does_not_change_which_one_a_plan_returns_to(db, tmp_path, bump):
    """Codex's first plan-cache failure: restore D1, then go back to the plan: D2 (newer) is what comes back, not D1."""
    st = Story(db, tmp_path, bump)
    STORIES["same plan, same SQL, rows changed between"](st)
    core = st.plan_core["D1"]
    st.move_on()
    st.c.restore_dataset("D1")
    st.move_on()
    st.c.go_back(st.version_of(core))
    assert st.on_screen()[0] == st.c.ws.deliveries[-1]["run_id"] and st.on_screen()[1] == st.expected["D3"]


@pytest.mark.parametrize("story", ["same plan, same SQL, rows changed between", "different plans", "a plan delivered again after another one"])
def test_an_evicted_delivery_cannot_be_reopened_through_any_route(db, tmp_path, bump, story, monkeypatch):
    monkeypatch.setattr(S, "KEPT", 2)
    st = Story(db, tmp_path, bump)
    STORIES[story](st)
    c = st.c
    kept = set(c._kept)
    assert len(kept) == 2 and "D1" not in kept
    st.move_on()
    m = Monitor(db)
    before = st.on_screen()
    c.restore_dataset("D1")                                                       # the register says it is gone
    assert "cannot bring back D1" in c.ws.messages[-1]["text"] and st.on_screen() == before
    core = st.plan_core["D1"]
    c.go_back(st.version_of(core))
    want = newest_for(st, core, kept)
    if want:                                                                       # a newer delivery of the same plan is still retained: that one, never D1
        assert st.on_screen()[1] == st.expected[want] and c._current_delivery()["id"] == want
    else:                                                                          # nothing retained for it: the plan comes back, its rows do not, and it must be built and approved again
        assert c.ws.get("dataset") is None and "Ask me to build it" in c.ws.messages[-1]["text"]
    assert analytical(m) == []


def test_rebuilding_an_unavailable_delivery_needs_a_fresh_approval(db, tmp_path, bump, monkeypatch):
    monkeypatch.setattr(S, "KEPT", 1)
    st = Story(db, tmp_path, bump)
    STORIES["different plans"](st)
    c = st.c
    m = Monitor(db)
    st.s.sql.append(GOOD_SQL)
    c.restore_dataset("D1", rebuild=True)
    run = c.run()
    assert run.state == S.AWAITING and analytical(m) == [] and c.ws.get("dataset") is None          # a query is proposed, nothing is read, nothing is restored
    assert c.approve(run.run_id)["action"] == "published" and len(c.ws.deliveries) == 4 and len(analytical(m)) >= 1


@pytest.mark.parametrize("route", ["restore", "history"])
def test_revoked_access_stops_both_routes_and_nothing_comes_back(db, tmp_path, bump, route):
    st = Story(db, tmp_path, bump)
    STORIES["same plan, same SQL, rows changed between"](st)
    c = st.c
    core = st.plan_core["D1"]
    st.move_on()
    state = (c.ws.version, st.on_screen(), len(c.ws.deliveries))
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute(f"REVOKE SELECT ON hc.bureau FROM {READER}")
    try:
        # M24-Q-R1: the access change replaces the workspace before either route looks at it (was: the workspace stayed as it was and the route said why not)
        out = c.restore_dataset("D2") if route == "restore" else c.go_back(st.version_of(core))
        assert out["action"] == "access_changed" and c.ws.get("dataset") is None and c.ws.deliveries == [] and not c._kept and state[2] > 0
    finally:
        with psycopg.connect(db.admin_dsn, autocommit=True) as a:
            a.execute(f"GRANT SELECT ON hc.bureau TO {READER}")


def test_a_failed_extraction_leaves_every_route_as_it_was(db, tmp_path, bump, monkeypatch):
    st = Story(db, tmp_path, bump)
    STORIES["same plan, same SQL, rows changed between"](st)
    c = st.c
    registered = {d["id"]: d["run_id"] for d in c.ws.deliveries}
    st.s.sql.append(GOOD_SQL)
    c.generate_sql()
    run = c.run()
    monkeypatch.setattr(D, "validate", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("interrupted")))
    assert c.approve(run.run_id)["action"] == "unverified"
    monkeypatch.undo()
    assert {d["id"]: d["run_id"] for d in c.ws.deliveries} == registered and set(c._kept) == set(registered)
    assert c._current_delivery()["id"] == "D3" and st.on_screen()[1] == st.expected["D3"]                # withheld entirely: the plan's newest valid delivery is on screen again
    assert set(c._tables) <= set(registered.values())
    st.move_on()
    c.go_back(st.version_of(st.plan_core["D1"]))
    assert st.on_screen()[1] == st.expected["D3"]
    c.restore_dataset("D1")
    assert st.on_screen()[1] == st.expected["D1"]


def test_concurrent_and_repeated_approvals_make_one_delivery(db, tmp_path, bump):
    st = Story(db, tmp_path, bump)
    c, s = st.c, st.s
    s.sql.append(GOOD_SQL)
    c.generate_sql()
    run = c.run()
    barrier = Barrier(4)

    def click():
        barrier.wait()
        return c.approve(run.run_id)["action"]
    with ThreadPoolExecutor(4) as pool:
        outcomes = [f.result() for f in [pool.submit(click) for _ in range(4)]]
    assert outcomes.count("published") == 1 and outcomes.count("replayed") == 3 and run.executions == 1 and len(c.ws.deliveries) == 1
    m = Monitor(db)
    assert [c.approve(run.run_id)["action"] for _ in range(3)] == ["replayed"] * 3 and m.reads() == [] and len(c.ws.deliveries) == 1


# ------------------------------------------------------------------ the invariants of the architecture
def test_no_second_source_of_dataset_state_exists(db, tmp_path, bump):
    st = Story(db, tmp_path, bump)
    STORIES["same plan, same SQL, rows changed between"](st)
    c = st.c
    assert not hasattr(c, "_datasets") and "_datasets" not in inspect.getsource(S) and "_cached" not in inspect.getsource(S)
    assert all("rows" not in h and "dataset" not in h for h in c.ws.history)                       # the plan history holds plans and versions, never rows
    assert all(set(d) <= {"id", "title", "plan", "plan_core", "approval", "run_id", "schema_fingerprint", "n_rows", "columns", "complete", "checks_ok", "preview", "version", "at", "sql"}
               for d in c.ws.deliveries)                                                           # the register holds identity and metadata, never rows
    assert isinstance(c.registry, R.DeliveryRegistry) and c._kept is c.registry.kept and c._tables is c.registry.images


def _calls_in(tree, name):
    out = []
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef):
            for node in ast.walk(fn):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "put" and node.args and isinstance(node.args[0], ast.Constant) \
                        and node.args[0].value == name:
                    out.append(fn.name)
    return sorted(set(out))


def test_rows_become_the_workspace_dataset_in_exactly_two_places_the_publication_and_the_registry():
    tree = ast.parse(Path(inspect.getsourcefile(S)).read_text())
    assert _calls_in(tree, "dataset") == ["_publish"]                                              # a fresh extraction: only the transactional publication, after validation
    approve = ast.get_source_segment(Path(inspect.getsourcefile(S)).read_text(), next(f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and f.name == "_approve"))                    # M22.4: approve() wraps _approve() in one source snapshot
    assert approve.index("D.validate(") < approve.index("D.profile(") < approve.index("self._publish(") and "ws.put(\"dataset\"" not in approve
    installs = [fn.name for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef) and any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "put" and n.args and not isinstance(n.args[0], ast.Constant) for n in ast.walk(fn))]
    assert installs == ["_install"]                                                                # a retained delivery: the one function that asks the registry
    install = next(fn for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef) and fn.name == "_install")
    assert any(isinstance(n, ast.Attribute) and n.attr == "artifacts" for n in ast.walk(install))


@pytest.mark.parametrize("entry", ["restore button", "restore by the model", "plan history"])
def test_every_restoration_entry_point_resolves_through_the_registry(db, tmp_path, bump, entry, monkeypatch):
    st = Story(db, tmp_path, bump)
    STORIES["same plan, same SQL, rows changed between"](st)
    c = st.c
    core = st.plan_core["D1"]
    st.move_on()
    asked = []
    real = R.DeliveryRegistry.artifacts
    monkeypatch.setattr(R.DeliveryRegistry, "artifacts", lambda self, d: (asked.append(d["id"]), real(self, d))[1])

    def go():
        if entry == "restore button":
            c.restore_dataset("D1")
        elif entry == "restore by the model":
            st.s.actions.append({"action": "restore", "reply": "ok", "which": "id", "id": "D1", "words": "", "rebuild": False})
            c.send("bring back my first dataset")
        else:
            c.go_back(st.version_of(core))
    go()
    assert asked and c.ws.get("dataset")["rows"] in (st.expected["D1"], st.expected["D3"])        # rows arrived, and the registry was asked for them
    # what is retained is checked the same way by every entry point: a delivery that is not what the register says it is never reaches the screen ...
    st.move_on()
    kept = c.registry.kept
    for did in list(kept):
        kept[did] = {**kept[did], "dataset": {**kept[did]["dataset"], "run_id": "someone-else"}}
    asked.clear()
    go()
    assert asked and c.ws.get("dataset") is None
    c.registry.kept.clear()                                                                         # ... and when nothing is retained, nothing comes back
    st.move_on()
    go()
    assert c.ws.get("dataset") is None
