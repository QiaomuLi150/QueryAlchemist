"""R2 P2: the model credential from the environment, provenance that names the build, a long temporary directory, cleanup, and sessions that do not share state.

None of these tests needs a model or restricted assets; the ones that need a database skip without PostgreSQL like the rest of the consultation suite, and are listed as skips by the exact-allowlist guard (docs/r2)."""
import io
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path

import openai
import pytest
from streamlit.testing.v1 import AppTest

from nl2sql import __version__
from nl2sql import pgtemp
from nl2sql.consultation import identity as IDENT
from nl2sql.consultation.controller import Consultation
from nl2sql.original_db import loader as L
from nl2sql.qa.engine import LLMChat, ProviderError
from tests.consultation_support import PG_BIN, SPEC_DELINQ, SQL_GOOD, Script, decision, engine_for, make_server, need_pg, sql_answer

SECRET = "sk-test-0123456789abcdef-NOT-A-REAL-KEY"
APP = str(Path(__file__).resolve().parents[1] / "app" / "consultation_app.py")


# ------------------------------------------------------------------------------------------------------ the credential
class _Client:
    seen = []

    def __init__(self, **kw):
        _Client.seen.append(kw)
        self.chat = self
        self.completions = self

    def create(self, **kw):
        class M:
            content = "{}"
        return type("R", (), {"choices": [type("C", (), {"message": M})], "usage": None})


def _sent_key(monkeypatch, env=None, **kw):
    monkeypatch.delenv("NL2SQL_LLM_API_KEY", raising=False)
    for k, v in (env or {}).items():
        monkeypatch.setenv(k, v)
    _Client.seen = []
    monkeypatch.setattr(openai, "OpenAI", _Client)
    LLMChat(url="http://localhost:1/v1", model="m", **kw)([{"role": "user", "content": "hi"}])
    return _Client.seen[-1]["api_key"]


def test_the_credential_is_the_old_constant_when_the_variable_is_unset_or_empty(monkeypatch):
    assert _sent_key(monkeypatch) == "EMPTY"
    assert _sent_key(monkeypatch, {"NL2SQL_LLM_API_KEY": ""}) == "EMPTY"


def test_a_set_variable_is_sent_and_an_explicit_argument_wins(monkeypatch):
    assert _sent_key(monkeypatch, {"NL2SQL_LLM_API_KEY": SECRET}) == SECRET
    assert _sent_key(monkeypatch, {"NL2SQL_LLM_API_KEY": SECRET}, api_key="explicit-key") == "explicit-key"


def test_the_credential_is_not_in_the_representation_or_in_an_error(monkeypatch):
    monkeypatch.setenv("NL2SQL_LLM_API_KEY", SECRET)
    chat = LLMChat(url="http://localhost:1/v1", model="m", retries=0)
    assert SECRET not in repr(chat) and SECRET not in str(chat)

    class Failing(_Client):
        def create(self, **kw):
            raise openai.APIConnectionError(message=f"cannot reach the server with key {SECRET}", request=object())

    monkeypatch.setattr(openai, "OpenAI", Failing)
    with pytest.raises(ProviderError) as e:
        chat([{"role": "user", "content": "hi"}])
    assert SECRET not in str(e.value) and "[redacted]" in str(e.value) and e.value.__cause__ is None


# ------------------------------------------------------------------------------------------------------ the execution mode
def test_the_execution_mode_is_one_of_t1_t2_t3(monkeypatch):
    monkeypatch.delenv("QA_EXECUTION_MODE", raising=False)
    assert IDENT.execution_mode(Script()) == ("T1", "scripted demo model")
    live = LLMChat(url="http://localhost:1/v1", model="m")
    assert IDENT.execution_mode(live) == ("T3", "live")
    monkeypatch.setenv("QA_EXECUTION_MODE", "T2")
    assert IDENT.execution_mode(live) == ("T2", "scripted endpoint")
    assert IDENT.execution_mode(Script()) == ("T1", "scripted demo model")                  # no endpoint: the variable cannot relabel it
    monkeypatch.setenv("QA_EXECUTION_MODE", "scripted-endpoint")
    with pytest.raises(ValueError):
        IDENT.execution_mode(live)
    assert set(IDENT.MODES) == {"T0", "T1", "T2", "T3"}


# ------------------------------------------------------------------------------------------------------ the database tests
@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    return L.load_original(server, "original_credit")


class Endpoint(LLMChat):
    """A chat client that has an endpoint address and a credential but answers from a script (no network)."""

    def __init__(self, script, **kw):
        super().__init__(**kw)
        self.script = script

    def __call__(self, messages, schema=None, deadline=None):
        return self.script(messages, schema)


def _deliver(db, chat, script, state_dir=None):
    c = Consultation(engine_for(db.reader_dsn, script), chat, state_dir=state_dir)
    script.push("decide", decision("specify", spec=SPEC_DELINQ))
    c.send("Build a dataset for my objective.")
    script.push("decide", decision("extract"))
    script.push("sql", sql_answer(SQL_GOOD))
    r = c.send("extract")
    c.approve(r.run_id)
    return c, r.run_id


@need_pg
def test_provenance_names_the_build_the_model_and_the_mode_and_never_a_secret(db, monkeypatch, tmp_path):
    monkeypatch.setenv("NL2SQL_LLM_API_KEY", SECRET)
    monkeypatch.setenv("QA_EXECUTION_MODE", "T2")
    url = "http://127.0.0.1:59999/v1"
    s = Script()
    chat = Endpoint(s, url=url, model="scripted/model-id", retries=0)
    c, rid = _deliver(db, chat, s, state_dir=tmp_path / "state")
    prov = c.delivered[rid]["provenance"]
    assert prov["software_version"] == __version__ and prov["execution_mode"] == "T2" and prov["mode_label"] == "scripted endpoint" and prov["model_id"] == "scripted/model-id"
    assert re.fullmatch(r"[0-9a-f]{40}|unknown", prov["runtime_commit"]) and re.fullmatch(r"[0-9a-f]{64}", prov["runtime_code_sha256"]) and prov["pack_digest"] == "none"
    z = zipfile.ZipFile(io.BytesIO(c.export(rid)))
    blobs = {n: z.read(n).decode() for n in z.namelist()}
    assert set(blobs) == {"dataset.csv", "query.sql", "specification.json", "verification.json", "provenance.json"}
    parts = {**{f"export:{n}": b for n, b in blobs.items()}, "delivered": json.dumps(c.delivered[rid], default=str), "gateway": repr(c.gateway.log), "workspace": json.dumps(c.ws.__dict__, default=str),
             "chat": repr(c.chat), "session": repr(getattr(c.session, "__dict__", ""))}
    parts.update({f"state:{p.name}": p.read_text(errors="replace") for p in (tmp_path / "state").rglob("*") if p.is_file()})
    leaks = [k for k, v in parts.items() if SECRET in v]
    assert not leaks, leaks
    assert "127.0.0.1:59999" not in "".join(v for k, v in parts.items() if k != "chat" and k != "session")      # the address appears only in the client's own representation
    everything = ""


@need_pg
def test_a_scripted_demo_run_is_t1_and_the_page_says_so_and_holds_no_secret(monkeypatch):
    monkeypatch.delenv("NL2SQL_LLM_URL", raising=False)
    monkeypatch.setenv("NL2SQL_LLM_API_KEY", SECRET)               # present in the environment, but no endpoint is configured: the demo model is used
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    assert not at.exception, at.exception
    assert any("scripted demo model (not a language model) (T1)" in c.value for c in at.caption)
    for text in ("Recommend approaches for delinquency risk", "Write a specification for a delinquency dataset", "extract"):
        at.chat_input[0].set_value(text).run()
    [b for b in at.button if b.label.startswith("Approve and run exactly this statement")][0].click().run()
    c = at.session_state["consultation"]
    rid = next(iter(c.delivered))
    prov = c.delivered[rid]["provenance"]
    assert prov["execution_mode"] == "T1" and prov["model_id"] == "scripted" and prov["pack_digest"] == "15a41e581e13bd4ea780c9236b5de4cd793cb103439e11a51949376ffae4e20d"
    rendered = " ".join(str(x.value) for kind in (at.markdown, at.caption, at.text, at.code, at.json, at.table, at.title) for x in kind) + " ".join(str(x) for x in at.sidebar)
    assert SECRET not in rendered and SECRET not in json.dumps(c.delivered[rid], default=str)


@need_pg
def test_a_live_configured_page_shows_the_credential_nowhere_even_when_the_endpoint_fails(monkeypatch):
    monkeypatch.setenv("NL2SQL_LLM_URL", "http://127.0.0.1:9/v1")      # a closed port: the request fails at once
    monkeypatch.setenv("NL2SQL_LLM_MODEL", "no/such-model")
    monkeypatch.setenv("NL2SQL_LLM_API_KEY", SECRET)
    monkeypatch.setenv("NL2SQL_LLM_RETRIES", "0")
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    assert not at.exception, at.exception
    assert any("live (T3)" in c.value for c in at.caption)
    at.chat_input[0].set_value("Recommend approaches for delinquency risk").run()
    rendered = " ".join(str(m.value) for m in at.markdown) + " ".join(str(c.value) for c in at.caption) + " ".join(str(x) for x in at.sidebar) + str(at.exception)
    assert SECRET not in rendered and "model_unavailable" in json.dumps([m for m in at.session_state["consultation"].ws.messages]) + rendered or "model" in rendered.lower()
    assert SECRET not in repr(at.session_state["consultation"].chat) and SECRET not in json.dumps(at.session_state["consultation"].ws.messages, default=str)


# ------------------------------------------------------------------------------------------------------ temporary paths and cleanup
def _entries(d):
    return sorted(p.name for p in Path(d).iterdir())


def _postgres_under(root):
    out = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace")
        except OSError:
            continue
        if "postgres" in cmd and str(root) in cmd:
            out.append(pid)
    return out


def test_a_root_whose_socket_path_is_too_long_is_refused_with_an_actionable_error(tmp_path):
    long_root = tmp_path / ("d" * 100)
    with pytest.raises(pgtemp.TempPathTooLong) as e:
        pgtemp.check_socket_path(long_root)
    msg = str(e.value)
    assert "TMPDIR" in msg and "107" in msg and "bytes" in msg and "shorter" in msg
    pgtemp.check_socket_path(tmp_path)                                                   # a short root is accepted
    assert not long_root.exists()
    with pytest.raises(pgtemp.TempPathTooLong):
        with pgtemp.disposable_postgres(long_root, PG_BIN or "/nonexistent"):
            pass
    assert not long_root.exists()                                                        # refused before anything was created


def test_starting_the_database_as_root_is_refused_with_an_actionable_error_before_anything_is_created(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    root = tmp_path / "pg"
    with pytest.raises(pgtemp.RunningAsRoot) as e:
        with pgtemp.disposable_postgres(root, PG_BIN or "/nonexistent"):
            pass
    msg = str(e.value)
    assert "root" in msg and "unprivileged user" in msg and "Dockerfile" in msg
    assert not root.exists()                                                             # refused before anything was created
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    pgtemp.check_not_root()                                                              # an unprivileged user is accepted


@need_pg
def test_a_long_tmpdir_ends_the_database_start_in_one_error_and_creates_nothing(tmp_path, monkeypatch):
    long_tmp = tmp_path / ("t" * 90)
    long_tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(long_tmp))
    with pytest.raises(pgtemp.TempPathTooLong) as e:
        with L.original_database():
            pass
    assert "TMPDIR" in str(e.value) and _entries(long_tmp) == [] and _postgres_under(long_tmp) == []


@pytest.fixture
def short_tmp(monkeypatch):
    root = Path(tempfile.mkdtemp(prefix="qa-"))
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    yield root
    import shutil
    shutil.rmtree(root, ignore_errors=True)


@need_pg
def test_the_database_directory_is_removed_after_a_normal_exit(short_tmp):
    with L.original_database() as odb:
        assert odb.report.ok and any(n.startswith("orig-db-") for n in _entries(short_tmp)) and _postgres_under(short_tmp)
    assert _entries(short_tmp) == [] and _postgres_under(short_tmp) == []


@need_pg
def test_the_database_directory_is_removed_after_a_failure_inside_the_block(short_tmp):
    with pytest.raises(RuntimeError, match="boom"):
        with L.original_database():
            raise RuntimeError("boom")
    assert _entries(short_tmp) == [] and _postgres_under(short_tmp) == []


@need_pg
def test_the_database_directory_is_removed_when_loading_fails(short_tmp, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("load failed")
    monkeypatch.setattr(L, "load_original", broken)
    with pytest.raises(RuntimeError, match="load failed"):
        with L.original_database():
            pass
    assert _entries(short_tmp) == [] and _postgres_under(short_tmp) == []


@need_pg
def test_a_directory_the_caller_supplies_is_left_alone(short_tmp, tmp_path):
    mine = tmp_path / "mine"
    mine.mkdir()
    with L.original_database(workdir=mine):
        pass
    assert mine.exists() and _entries(short_tmp) == []


# ------------------------------------------------------------------------------------------------------ sessions
@need_pg
def test_two_sessions_of_one_process_share_nothing_and_a_failure_in_one_leaves_the_other_intact(db, tmp_path):
    sa, sb = Script(), Script()
    a = Consultation(engine_for(db.reader_dsn, sa), sa, state_dir=tmp_path / "a")
    b = Consultation(engine_for(db.reader_dsn, sb), sb, state_dir=tmp_path / "b")
    sa.push("decide", decision("specify", spec=SPEC_DELINQ))
    a.send("Specify a delinquency dataset.")
    sb.push("decide", decision("reply", "Only B talks here."))
    b.send("hello from B")
    assert a.ws.plan and not b.ws.plan
    assert all("hello from B" not in m["text"] for m in a.ws.messages) and all("delinquency" not in m["text"].lower() for m in b.ws.messages)
    sa.push("decide", decision("extract"))
    sa.push("sql", sql_answer(SQL_GOOD))
    ra = a.send("extract")
    assert ra.run_id in a.pending and not b.pending
    before = (len(b.ws.messages), dict(b.pending), len(b.gateway.log))
    sa.push("decide", "not json at all")                                                 # a failure inside A's turn
    a.send("one more thing")
    assert (len(b.ws.messages), dict(b.pending), len(b.gateway.log)) == before
    assert not (a.state_dir / "x").exists() and a.state_dir != b.state_dir
    out = b.approve(ra.run_id)                                                           # B can never use A's approval
    assert ra.run_id not in b.delivered and "no longer waiting" in out.text
    a.approve(ra.run_id)
    assert ra.run_id in a.delivered and not b.delivered


@need_pg
def test_two_page_sessions_have_their_own_state_directories_and_conversations():
    a, b = AppTest.from_file(APP, default_timeout=180), AppTest.from_file(APP, default_timeout=180)
    a.run()
    b.run()
    a.chat_input[0].set_value("Recommend approaches for delinquency risk").run()
    ca, cb = a.session_state["consultation"], b.session_state["consultation"]
    assert ca is not cb and ca.state_dir != cb.state_dir and Path(ca.state_dir).parent == Path(cb.state_dir).parent
    assert len(ca.ws.messages) > 0 and len(cb.ws.messages) == 0
    b.chat_input[0].set_value("write a specification for a delinquency dataset").run()
    assert not a.exception and not b.exception and all("specification" not in m["text"].lower() for m in ca.ws.messages if m["role"] == "user")
