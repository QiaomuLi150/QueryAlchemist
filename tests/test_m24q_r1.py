"""M24-Q-R1: the authorization lifecycle of a consultation (m24q_independent/REPORT.md, M24Q-AUTH-01 and M24Q-AUTH-02).

Every step of a consultation starts with a preflight that reads the authorization context fresh (application principal, PostgreSQL login, the fingerprint of the
catalog that login may read) and compares it with the binding its workspace carries. Under any other binding the workspace is replaced before anything is built
from it; only the text the user typed survives, and only under the same principal and login. Model requests leave only inside an authorized step, after a
fresh access read. When the access cannot be read, nothing is sent and nothing is run.

Leaks are tested on values, not names: the delivered row count and the figures derived from data the principal can no longer read must not reach a request,
and a request after a change must equal the one a brand-new consultation under the current access sends."""
import hashlib
import inspect
import json

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from nl2sql.consultant import access as AX
from nl2sql.consultant.data import LendingDB
from nl2sql.consultant.service import Consultation, default_engine
from nl2sql.consultant.workspace import Workspace
from tests.pg_monitor import Monitor
from tests.test_m22 import Script, ask, col, plan
from tests.test_m22_4r2 import data_reads
from tests.test_m23 import REPLY

PREDICATE = "sk_id_curr IN (SELECT sk_id_curr FROM hc.previous_application WHERE name_contract_status = 'Refused')"
OBJECTIVE = "Prepare an income dataset for applicants with an earlier refused application."
REVOKED = "hc.previous_application"


class Capture(Script):
    def __init__(self):
        super().__init__()
        self.wire = []
        self.hook = None

    def __call__(self, messages, schema=None):
        self.wire.append("\n".join(m["content"] for m in messages) + json.dumps(schema or {}, sort_keys=True))
        if self.hook:
            h, self.hook = self.hook, None
            h()
        return super().__call__(messages, schema)


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("m24qr1"), applicants=300, unlabeled=30) as d:
        with psycopg.connect(d.admin_dsn, autocommit=True) as c:
            c.execute("CREATE ROLE r1_limited LOGIN; GRANT USAGE ON SCHEMA hc TO r1_limited; GRANT SELECT ON hc.application TO r1_limited")
            c.execute("CREATE ROLE r1_twin LOGIN; GRANT USAGE ON SCHEMA hc TO r1_twin; GRANT SELECT ON ALL TABLES IN SCHEMA hc TO r1_twin")
        yield d


@pytest.fixture
def grants(db):
    yield lambda *sql: admin(db, *sql)
    admin(db, f"GRANT SELECT ON {REVOKED} TO qa_reader", "ALTER ROLE qa_reader LOGIN")


def admin(db, *sql):
    with psycopg.connect(db.admin_dsn, autocommit=True) as c:
        for s in sql:
            c.execute(s)


def consultation(dsn, path, principal="demo_user", workspace=None):
    s = Capture()
    return Consultation(default_engine(dsn, s), principal=principal, workspace=workspace, state_dir=path, operators=True), s


def delivered(db, path, pending=False):
    """A verified delivery whose population depends on REVOKED, its guidance, and (pending) a source lookup awaiting approval."""
    c, s = consultation(db.reader_dsn, path)
    s.actions.append({"action": "plan", "plan": plan(title="Eligibility cohort", approach_type="descriptive", population="selected applicants",
                                                     population_filter=PREDICATE, target="",
                                                     columns=[col("income", "applicant income", "hc.application.amt_income_total", aggregation="none")])})
    c.send(OBJECTIVE)
    c.generate_sql()
    assert c.approve(c.pending().run_id)["action"] == "published"
    assert c.advise()["action"] == "published"
    if pending:
        s.actions.append(ask("How many applicants have a cash loan?", "all_data"))
        s.sql.append("SELECT count(*) FROM hc.application WHERE name_contract_type = 'Cash loans'")
        c.send("How many applicants have a cash loan?")
        assert c.lookup_run().state == "awaiting_approval"
    d = c._current_delivery()
    return c, s, f"{d['n_rows']:,} rows", d


def fresh_reference(dsn, path, principal, carried):
    """What a brand-new consultation under the current access sends for the same next turn, holding only what may be carried and the notice."""
    c, s = consultation(dsn, path, principal)
    for t in carried:
        c.ws.typed.append(len(c.ws.messages))
        c.ws.say("user", t)
    c.ws.say("assistant", AX.ACCESS_CHANGED)
    s.actions.append(REPLY)
    c.send("What can you help me with now?")
    return s.wire


def assert_fresh(c):
    ws = c.ws
    assert not (ws.deliveries or ws.plan or ws.history or ws.options or ws.answers or getattr(ws, "draft", None) or ws.artifacts or ws.objective
                or ws.requirements["items"])                                                     # (draft: from M24 B3 on; this file also runs on B1 and B2)
    assert not (c.registry.kept or c.registry.images or c.disc.evidence or c.last_withheld or c._retry)
    assert [m["text"] for m in ws.messages if m["role"] == "assistant"] == [AX.ACCESS_CHANGED]


# ---------------------------------------------------------------------------------------------------------------- the reproduced findings
def test_guidance_after_revocation_sends_nothing_and_starts_fresh(db, tmp_path, grants):
    """M24Q-AUTH-01: the Generate guidance callback after a revocation."""
    c, s, rows, _ = delivered(db, tmp_path)
    grants(f"REVOKE SELECT ON {REVOKED} FROM qa_reader")
    s.wire.clear()
    assert c.advise() == {"action": "access_changed", "message": AX.ACCESS_CHANGED}
    assert s.wire == []
    assert_fresh(c)
    assert [m["text"] for m in c.ws.messages if m["role"] == "user"] == [OBJECTIVE]            # same principal: only what the user typed
    assert c.ws.binding["access"] == c.engine.schema_fingerprint()


def test_a_delivered_count_never_reaches_a_request_after_revocation(db, tmp_path, grants):
    """M24Q-AUTH-02, same principal: the next turn equals a fresh consultation's under the current access (the count is a value, not a name)."""
    c, s, rows, d = delivered(db, tmp_path / "a")
    s.actions.append(REPLY)
    c.send("What can you help me with now?")
    assert rows in s.wire[-1] and d["title"] in s.wire[-1]                                       # the canary is detectable while access is unchanged
    grants(f"REVOKE SELECT ON {REVOKED} FROM qa_reader")
    s.wire.clear()
    s.actions.append(REPLY)
    assert c.send("What can you help me with now?")["action"] == "access_changed"
    assert s.wire == []                                                                          # the triggering step does not act on the earlier state
    s.actions.append(REPLY)
    c.send("What can you help me with now?")
    assert not any(rows in w or d["title"] in w or d["run_id"] in w for w in s.wire)
    carried = [c.ws.messages[i]["text"] for i in c.ws.typed[:-1]]
    assert s.wire == fresh_reference(db.reader_dsn, tmp_path / "ref", "demo_user", carried)


@pytest.mark.parametrize("role,principal", [("r1_limited", "r1_limited"), ("r1_twin", "r1_twin"), ("qa_reader", "another_user")])
def test_a_saved_workspace_is_not_opened_under_another_principal(db, tmp_path, role, principal):
    """M24Q-AUTH-02, reopened: a differing grant, an identical grant, and another application principal on the same login all get a fresh workspace."""
    c, s, rows, d = delivered(db, tmp_path / "a")
    saved = c.ws.save(tmp_path / "saved")
    restored = Workspace.restore(saved)
    dsn = make_conninfo(db.reader_dsn, user=role)
    b, sb = consultation(dsn, tmp_path / "b", principal, restored)
    if role == "r1_twin":
        assert b.disc.fingerprint == c.disc.fingerprint                                          # identical grants: the same authorized catalog
    assert b.ws is not restored
    assert [m["text"] for m in b.ws.messages] == [AX.ACCESS_CHANGED]                             # nothing of the other principal's conversation
    sb.actions.append(REPLY)
    b.send("What can you help me with now?")
    assert not any(rows in w or d["title"] in w or OBJECTIVE in w for w in sb.wire)
    assert sb.wire == fresh_reference(dsn, tmp_path / "ref", principal, [])


def test_the_same_principal_reopens_its_workspace_while_access_is_unchanged(db, tmp_path):
    c, s, rows, d = delivered(db, tmp_path / "a")
    restored = Workspace.restore(c.ws.save(tmp_path / "saved"))
    b, sb = consultation(db.reader_dsn, tmp_path / "b", "demo_user", restored)
    assert b.ws is restored and b.ws.deliveries and not b.access_resets
    sb.actions.append(REPLY)
    b.send("What can you help me with now?")
    assert rows in sb.wire[-1]                                                                   # continuity: the earlier delivery is still listed


def test_a_workspace_without_a_binding_is_not_opened(db, tmp_path):
    c, s, rows, d = delivered(db, tmp_path / "a")
    path = c.ws.save(tmp_path / "saved")
    raw = json.loads(path.read_text())
    raw.pop("binding")
    path.write_text(json.dumps(raw))
    b, _ = consultation(db.reader_dsn, tmp_path / "b", "demo_user", Workspace.restore(path))
    assert_fresh(b)
    assert b.ws.messages == [{"role": "assistant", "text": AX.ACCESS_CHANGED}]


def test_every_stale_reference_is_gone_after_revocation(db, tmp_path, grants):
    c, s, rows, d = delivered(db, tmp_path, pending=True)
    pending = c.lookup_run().run_id
    grants(f"REVOKE SELECT ON {REVOKED} FROM qa_reader")
    assert c.authorize()["action"] == "access_changed"                                          # the app, before it draws anything
    assert_fresh(c)
    mon = Monitor(db)
    assert c.restore_dataset(d["id"])["action"] == "restore" and not c.ws.get("dataset")
    assert c.approve(pending)["action"] == "stale"
    assert c.qa.runs[pending].state == "approval_invalidated" and not c.qa.runs[pending].approval.consumed
    assert not any("Cash loans" in x for x in data_reads(mon.statements()))
    with pytest.raises(ValueError):
        c.export()


# ---------------------------------------------------------------------------------------------------------------- freshness and failure
def test_the_access_cannot_be_read_nothing_is_sent_or_run(db, tmp_path, grants):
    c, s, rows, d = delivered(db, tmp_path, pending=True)
    pending = c.lookup_run().run_id
    s.wire.clear()
    grants("ALTER ROLE qa_reader NOLOGIN")
    mon = Monitor(db)                                                                            # counts what the consultation sends from here
    assert c.approve(pending)["action"] == "access_unavailable"
    s.actions.append(REPLY)
    assert c.send("What can you help me with now?")["action"] == "access_unavailable"
    assert c.advise()["action"] == "access_unavailable"
    with pytest.raises(AX.AccessUnavailable):
        c.export()
    assert s.wire == [] and data_reads(mon.statements()) == []
    assert c.qa.runs[pending].state == "awaiting_approval" and c.ws.deliveries                   # nothing was changed either
    grants("ALTER ROLE qa_reader LOGIN")
    mon.mark()
    assert c.approve(pending)["action"] == "answered"                                           # unchanged access: the approval proceeds
    assert any("Cash loans" in x for x in data_reads(mon.statements()))


def test_a_change_during_a_step_stops_its_next_request(db, tmp_path, grants):
    c, s, rows, d = delivered(db, tmp_path)
    s.wire.clear()
    s.hook = lambda: grants(f"REVOKE SELECT ON {REVOKED} FROM qa_reader")
    s.actions += [{"action": "profile", "columns": ["hc.application.amt_income_total"]}, REPLY]
    assert c.send("What can you help me with now?")["action"] == "access_changed"
    assert len(s.wire) == 1                                                                      # the second request of the turn never left
    assert_fresh(c)


def test_no_model_request_outside_an_authorized_step(db, tmp_path):
    c, s = consultation(db.reader_dsn, tmp_path)
    s.sql.append("SELECT count(*) FROM hc.application")
    run = c.qa.ask("How many applicants are there?")                 # the session records the refusal as a failed proposal
    assert run.state == "failed" and "AccessUnavailable" in (run.error or {}).get("detail", str(run.error))
    with pytest.raises(AX.AccessUnavailable):
        c.chat([{"role": "user", "content": "x"}], None)
    assert s.wire == []
    with c.authorized():
        assert c.qa.ask("How many applicants are there?").state == "awaiting_approval"
    assert len(s.wire) == 1


def test_every_entry_point_is_an_authorized_step():
    """Structural: each public method that can change the workspace, run a statement or call the model goes through the preflight."""
    reads = {"total_calls", "total_tokens", "plan_delivery", "incomplete", "run", "lookup_run", "pending", "authorize", "authorized"}
    public = {n for n, f in inspect.getmembers(Consultation, inspect.isfunction) if not n.startswith("_")}
    assert public - reads, public
    for n in public - reads:
        assert getattr(getattr(Consultation, n), "__wrapped__", None) is not None, n


def test_stable_access_keeps_the_conversation(db, tmp_path):
    c, s, rows, d = delivered(db, tmp_path)
    before = len(c.ws.messages)
    s.actions.append(ask("What is the total income of this cohort?", "dataset"))
    s.dataset_sql.append("SELECT SUM(income) FROM dataset")
    c.send("What is the total income of this cohort?")
    assert c.restore_dataset(d["id"])["action"] == "restore"
    assert len(c.ws.messages) > before and c.ws.deliveries and not c.access_resets
    assert hashlib.sha256(c.export()).hexdigest()
