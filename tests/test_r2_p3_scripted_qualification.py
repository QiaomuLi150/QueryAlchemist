"""R2 P3: scripted operational qualification, execution modes T0 to T2 (no language model).

The real model client (LLMChat) talks over HTTP to a scripted OpenAI-compatible endpoint (evaluation/qualification/scripted_endpoint.py), the real controller, gateway, checks, approval and export run on
the original database, and independent oracles (evaluation/qualification/oracles.py) judge every result. The cases are the pre-registered file cases_t2.json; its hash is checked first.
This shows the mechanism end to end. It says nothing about whether a language model would choose these actions or write these statements (that needs the live tier, which is not authorized)."""
import copy
import hashlib
import io
import json
import os
import socket
import subprocess
import sys
import zipfile
from pathlib import Path

import psycopg
import pytest
from streamlit.testing.v1 import AppTest

from evaluation.qualification import manifest as MF
from evaluation.qualification import oracles as O
from evaluation.qualification.scripted_endpoint import ScriptedEndpoint, ceiling_ok, wire_attempts
from nl2sql.consultation import sqlcheck as SC
from nl2sql.consultation.controller import Consultation
from nl2sql.knowledge.repository import IntegrityError, KnowledgeRepository
from nl2sql.knowledge.service import KnowledgeConfig, KnowledgeService
from nl2sql.original_db import loader as L
from nl2sql.qa.engine import LLMChat
from tests.consultation_support import SPEC_DELINQ, decision, engine_for, make_server, need_pg, role_dsn, sql_answer

ROOT = Path(__file__).resolve().parents[1]
QUAL = ROOT / "evaluation" / "qualification"
SECRET = "sk-qual-0123456789abcdef-NOT-A-REAL-KEY"
MODEL = "scripted/qualification"
CASES_TEXT = (QUAL / "cases_t2.json").read_text()
DOC = json.loads(CASES_TEXT)
CASES = {c["id"]: c for c in DOC["cases"]}
SCORECARD: list = []


# ------------------------------------------------------------------------------------------------------ the registration
def test_the_case_file_is_the_registered_one():
    assert hashlib.sha256(CASES_TEXT.encode()).hexdigest() == (QUAL / "cases_t2.sha256").read_text().split()[0]
    old = (QUAL / "cases_t2_v1.json").read_bytes()
    assert hashlib.sha256(old).hexdigest() == DOC["registration"]["supersedes"]["sha256"] == (QUAL / "cases_t2_v1.sha256").read_text().split()[0]       # the superseded registration is kept and still hashes
    assert DOC["registration"]["id"] == "R2-T2-CASES-2" and DOC["registration"]["supersedes"]["id"] == "R2-T2-CASES-1" and sum(1 for c in DOC["cases"] if c["eligible"]) == 6
    assert {"scoring", "retry", "row_hash", "eligible"} <= set(DOC["registration"]["rules"])


# ------------------------------------------------------------------------------------------------------ fixtures and helpers
@pytest.fixture(scope="module")
def server(tmp_path_factory):
    yield from make_server(tmp_path_factory)


@pytest.fixture(scope="module")
def db(server):
    return L.load_original(server, "original_credit")


@pytest.fixture(scope="module")
def repo():
    return KnowledgeRepository.load()


@pytest.fixture
def ep(monkeypatch):
    monkeypatch.setenv("QA_EXECUTION_MODE", "T2")
    e = ScriptedEndpoint(api_key=SECRET, capture_prompts=True)
    e.start()
    yield e
    e.stop()


def session(db, ep, *, dsn=None, principal="analyst", knowledge=False, retries=0, timeout=20.0, deadline_s=240.0, state_dir=None):
    chat = LLMChat(url=ep.url, model=MODEL, api_key=SECRET, retries=retries, timeout=timeout, max_tokens=3000)
    k = KnowledgeService(KnowledgeRepository.load(), KnowledgeConfig()) if knowledge else None
    c = Consultation(engine_for(dsn or db.reader_dsn, chat), chat, principal=principal, knowledge=k, deadline_s=deadline_s, state_dir=state_dir)
    return c, chat


def deliver(c, ep, case, first_sql=None):
    ep.push("decide", decision("specify", spec=case["spec"]))
    c.send(case["request"])
    ep.push("decide", decision("extract"))
    if first_sql:
        ep.push("sql", sql_answer(first_sql))
    ep.push("sql", sql_answer(case["model_sql"]))
    r = c.send("extract")
    assert r.run_id, r.text
    c.approve(r.run_id)
    return r.run_id


def reference(db, case):
    return O.execute(db.reader_dsn, case["reference_sql"])


def clean_wire(ep):
    assert not any(e["unexpected"] for e in ep.ledger), [e for e in ep.ledger if e["unexpected"]]
    assert all(e["shape_ok"] and e["credential_ok"] for e in ep.ledger if e["fault"] is None or e["status"] != "closed")
    assert not ep.pending(), f"scripted answers left unused: {ep.pending()}"
    assert ceiling_ok(ep.ledger)


# ------------------------------------------------------------------------------------------------------ G-P3-4: the oracles are tested first
def test_the_oracles_accept_the_reference_and_reject_planted_wrong_answers(db):
    cols, rows = reference(db, CASES["Q02-1"])
    assert O.tiers(cols, rows, cols, rows)["strict"]
    assert not O.tiers(cols, rows, cols, rows[:-1])["relaxed_computational"]                         # a missing row
    wrong = [(r[0], r[1] + 1, r[2]) for r in rows]
    assert not O.tiers(cols, rows, cols, wrong)["relaxed_computational"]                             # a wrong value
    assert O.tiers(cols, rows, ["a", "b", "c"], rows)["relaxed_computational"] and not O.tiers(cols, rows, ["a", "b", "c"], rows)["strict"]       # names ignored by relaxed only
    dup = [r + (r[0],) for r in rows]
    t = O.tiers(cols, rows, [*cols, "again"], dup)
    assert t["relaxed_computational"] and t["computational_counting_repeated_columns_as_failure"] and not t["repeated_column_names"]          # an extra column that repeats values under a new name is collapsed
    t2 = O.tiers(cols, rows, [cols[0], cols[0], *cols[1:]], [(r[0], r[0], *r[1:]) for r in rows])
    assert t2["repeated_column_names"] and not t2["computational_counting_repeated_columns_as_failure"]
    assert O.rows_hash(rows) == CASES["Q02-1"]["reference"]["result_sha256"] and O.rows_hash(wrong) != O.rows_hash(rows)
    assert not O.csv_checks(b"a,a\n1,2\n")["header_unique"] and not O.csv_checks(b"a,b\n")["non_empty"] and O.csv_checks(b"a,b\n1,2\n")["header_unique"]


def test_the_denied_name_scanner_finds_a_planted_name_and_nothing_else():
    texts = {"reply": "I looked at credit.credit_tradelines", "export": "SELECT 1"}
    assert O.scan(texts, ["collections.delinquency_events"]) == []
    texts["planted"] = "the table Collections.Delinquency_Events was named here"
    assert O.scan(texts, ["collections.delinquency_events"]) == [("planted", "collections.delinquency_events")]
    assert O.scan({"x": "payments.payment_transactions_archive"}, ["payments.payment_transactions"]) == []       # identifier boundary


def test_the_scripted_endpoint_checks_the_request_shape_the_credential_and_counts_every_wire_attempt(ep):
    import urllib.request
    body = json.dumps({"messages": [{"role": "system", "content": "You are a professional data consultant ..."}], "temperature": 0,
                       "response_format": {"type": "json_schema", "json_schema": {"name": "out", "schema": {}, "strict": True}}, "chat_template_kwargs": {"enable_thinking": False}}).encode()
    ep.push("decide", {"ok": 1})
    req = urllib.request.Request(ep.url + "/chat/completions", data=body, headers={"Authorization": f"Bearer {SECRET}", "Content-Type": "application/json"})
    assert json.loads(urllib.request.urlopen(req).read())["choices"][0]["message"]["content"] == '{"ok": 1}'
    bad = urllib.request.Request(ep.url + "/chat/completions", data=body, headers={"Authorization": "Bearer wrong"})
    with pytest.raises(Exception):
        urllib.request.urlopen(bad)
    assert wire_attempts(ep.ledger) == 2 and ep.ledger[0]["shape_ok"] and ep.ledger[0]["credential_ok"] and ep.ledger[1]["credential_ok"] is False
    assert SECRET not in json.dumps(ep.ledger) and "wrong" not in json.dumps(ep.ledger)                                                     # the ledger never holds a credential
    assert not ceiling_ok(ep.ledger, 1) and ceiling_ok(ep.ledger, 2)


# ------------------------------------------------------------------------------------------------------ Q02, Q03, Q09 (T2): extraction, joins, delivery and export
EXTRACTION = [c for c in DOC["cases"] if c["eligible"]]


@need_pg
@pytest.mark.parametrize("case", EXTRACTION, ids=[c["id"] for c in EXTRACTION])
def test_an_extraction_is_delivered_correctly_exported_and_verified_independently(db, ep, case, tmp_path):
    c, chat = session(db, ep, state_dir=tmp_path / "state")
    rid = deliver(c, ep, case)
    d = c.delivered[rid]
    ref_cols, ref_rows = reference(db, case)
    tiers = O.tiers(ref_cols, ref_rows, d["columns"], d["rows"])
    SCORECARD.append({"case": case["id"], "scenario": case["scenario"], "eligible": case["eligible"], **{k: tiers[k] for k in ("strict", "relaxed_computational", "computational_counting_repeated_columns_as_failure")},
                      "rows": len(d["rows"]), "wire_attempts": wire_attempts(ep.ledger), "execution_mode": d["provenance"]["execution_mode"]})
    assert tiers["relaxed_computational"] and O.rows_hash(d["rows"]) == case["reference"]["result_sha256"] and len(d["rows"]) == case["reference"]["rows"]
    rep = {p["name"]: p["status"] for p in d["report"]["properties"]}
    assert rep["execution"] == "established" and rep["authorization"] == "established" and rep["projection"] == "no_defect" and rep["semantic_fidelity"] == "unestablished"
    assert c.pending == {} and d["provenance"]["approved_by"] == "analyst"
    # ---- Q09: the export, judged by the verifier and by hand
    blob = c.export(rid)
    v = O.verify_export(blob, db.reader_dsn)
    assert v["ok"], v
    header, body = O.csv_rows(zipfile.ZipFile(io.BytesIO(blob)).read("dataset.csv"))
    assert O.rows_hash([tuple(r) for r in body]) == case["reference"]["result_sha256"] and len(set(h.lower() for h in header)) == len(header)
    prov = json.loads(zipfile.ZipFile(io.BytesIO(blob)).read("provenance.json"))
    assert prov["execution_mode"] == "T2" and prov["mode_label"] == "scripted endpoint" and prov["model_id"] == MODEL and prov["software_version"]
    assert {"approval_digest", "specification_digest", "catalogue_fingerprint", "graph_fingerprint"} <= set(prov)
    assert SECRET not in blob.decode("latin-1") and ep.url not in blob.decode("latin-1")
    assert [e["path"] for e in ep.ledger].count("decide") == 2 and [e["path"] for e in ep.ledger].count("sql") == 1
    clean_wire(ep)


@need_pg
def test_a_tampered_export_is_reported_by_the_verifier_and_an_undelivered_run_cannot_be_exported(db, ep):
    c, _ = session(db, ep)
    rid = deliver(c, ep, CASES["Q02-2"])
    blob = c.export(rid)
    z_in = zipfile.ZipFile(io.BytesIO(blob))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n in z_in.namelist():
            data = z_in.read(n)
            z.writestr(n, data.replace(b"1,", b"9,", 1) if n == "dataset.csv" else data)
    bad = O.verify_export(out.getvalue(), db.reader_dsn)
    assert not bad["ok"] and any("differs from the independent execution" in p for p in bad["problems"])
    with pytest.raises(KeyError):
        c.export("does-not-exist")
    ep.push("decide", decision("specify", spec=CASES["Q02-1"]["spec"]))
    ep.push("decide", decision("extract"))
    ep.push("sql", sql_answer(CASES["Q02-1"]["model_sql"]))
    c.send("A different dataset.")
    r = c.send("extract")
    with pytest.raises(KeyError):
        c.export(r.run_id)                                                                    # pending, not delivered: refused


@need_pg
def test_a_key_that_is_also_a_feature_is_repaired_through_the_real_client_and_delivered_once(db, ep):
    case = CASES["CORR-T2-1"]
    c, _ = session(db, ep)
    rid = deliver(c, ep, case, first_sql=case["first_sql"])
    d = c.delivered[rid]
    assert [e["path"] for e in ep.ledger].count("sql") == 2 and list(d["columns"]) == ["tradeline_id", "credit_limit"]
    ref_cols, ref_rows = reference(db, case)
    assert O.tiers(ref_cols, ref_rows, d["columns"], d["rows"])["strict"] and O.rows_hash(d["rows"]) == case["reference"]["result_sha256"]
    header, _ = O.csv_rows(zipfile.ZipFile(io.BytesIO(c.export(rid))).read("dataset.csv"))
    assert header == ["tradeline_id", "credit_limit"]
    clean_wire(ep)


# ------------------------------------------------------------------------------------------------------ Q04: clarification (structured assertions)
@need_pg
def test_one_focused_question_then_the_settled_items_survive(db, ep):
    c, _ = session(db, ep)
    spec1 = copy.deepcopy(CASES["Q03-1"]["spec"])
    ep.push("decide", decision("specify", spec=spec1))
    c.send("Build a dataset on delinquency risk for credit accounts.")
    settled = {k: copy.deepcopy(c.ws.plan[k]) for k in ("title", "grain_key", "target", "features")}
    ep.push("decide", decision("ask", "Should closed accounts be included in the population?"))
    r = c.send("Make it broader, somehow.")
    q = [m for m in c.ws.messages if m["role"] == "assistant"][-1]
    assert r.stop_reason == "clarification" and q["kind"] == "question" and "?" in q["text"] and 0 < len(q["text"].split()) <= 100
    assert not c.pending and not any(e["path"] == "sql" for e in ep.ledger)                                  # no statement before the answer
    assert {k: c.ws.plan[k] for k in settled} == settled                                                       # the question changed nothing
    spec2 = {**copy.deepcopy(spec1), "population": "all credit accounts, open and closed"}
    ep.push("decide", decision("specify", "Included closed accounts.", spec=spec2))
    c.send("Yes, include closed accounts.")
    assert {k: c.ws.plan[k] for k in settled} == settled and "closed" in c.ws.plan["population"]
    clean_wire(ep)


# ------------------------------------------------------------------------------------------------------ Q05: exploration and profiling
@need_pg
def test_an_exploratory_turn_has_no_statement_and_a_profile_is_built_by_code_and_matches_an_independent_count(db, ep):
    c, _ = session(db, ep)
    ep.push("decide", decision("recommend", "Two directions look workable.", approaches=[{"name": "Credit score level", "rationale": "scores per consumer", "features": ["score"], "tables": ["risk.credit_score_snapshots", "core.consumers"]}]))
    r = c.send("What could I model about consumer credit scores?")
    assert r.action == "recommend" and not c.pending and not any(e["path"] == "sql" for e in ep.ledger)
    ep.push("decide", {**decision("profile", "Check the history before modelling."), "profile": {"table": "risk.credit_score_snapshots", "columns": ["credit_score", "recent_inquiry_count"], "date_column": "score_date"}})
    r2 = c.send("Is there enough history on score snapshots to model it?")
    assert r2.run_id and c.pending[r2.run_id]["kind"] == "profile" and not any(e["path"] == "sql" for e in ep.ledger)       # built by the application: no model SQL call
    ev_sql = c.pending[r2.run_id]["sql"]
    c.approve(r2.run_id)
    ev = c.ws.get("evidence")[-1]
    cols, rows = O.execute(db.reader_dsn, "SELECT COUNT(*), MIN(score_date), MAX(score_date), COUNT(score_date), COUNT(*) - COUNT(credit_score), COUNT(DISTINCT credit_score), COUNT(*) - COUNT(recent_inquiry_count), COUNT(DISTINCT recent_inquiry_count) FROM risk.credit_score_snapshots")
    n, lo, hi, dated, miss_a, dist_a, miss_b, dist_b = rows[0]
    assert ev["rows"] == n and ev["earliest"] == str(lo) and ev["latest"] == str(hi) and ev["dated_rows"] == dated
    assert ev["missing"] == {"credit_score": miss_a, "recent_inquiry_count": miss_b} and ev["distinct"] == {"credit_score": dist_a, "recent_inquiry_count": dist_b}
    text = c.ws.messages[-1]["text"]
    assert "Established:" in text and "NOT established:" in text
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):                                                  # the role the profile ran under cannot write
        with psycopg.connect(db.reader_dsn, autocommit=True) as con:
            con.execute("UPDATE risk.credit_score_snapshots SET credit_score = 0")
    sql = c.pending[r2.run_id]["sql"] if r2.run_id in c.pending else ev_sql
    assert "SELECT *" not in sql.upper() and sql.upper().startswith("SELECT COUNT(*)")                          # the application's own statement: counts and a date range, never a column list of the data
    ep.push("decide", {**decision("profile"), "profile": {"table": "nowhere.unknown_table"}})
    r3 = c.send("Profile the unknown table.")
    assert r3.stop_reason == "clarification" and not r3.run_id and "does not" in c.ws.messages[-1]["text"]
    clean_wire(ep)


# ------------------------------------------------------------------------------------------------------ Q06: verified reuse
@need_pg
@pytest.mark.parametrize("hit", DOC["reuse_hits"], ids=[h["id"] for h in DOC["reuse_hits"]])
def test_a_verified_template_is_reused_without_model_sql_and_equals_the_reference(db, ep, hit):
    c, _ = session(db, ep, knowledge=True)
    ep.push("decide", decision("lookup", lookup=hit["request"]))
    r = c.send(hit["request"])
    assert r.knowledge["reuse"]["level"] == ("L1" if hit["kind"] == "exact" else "L2") and r.run_id
    assert [e["path"] for e in ep.ledger] == ["decide"] and any(x["kind"] == "reuse_hit" for x in c.events)       # one decision call, zero sql calls
    c.approve(r.run_id)                                                                                         # a new approval, a fresh run
    ref_cols, ref_rows = O.execute(db.reader_dsn, hit["reference_sql"])
    d = c.delivered[r.run_id]
    assert O.tiers(ref_cols, ref_rows, d["columns"], d["rows"])["relaxed_computational"] and O.rows_hash(d["rows"]) == O.rows_hash(ref_rows) == hit["reference"]["result_sha256"]
    clean_wire(ep)


@need_pg
@pytest.mark.parametrize("neg", DOC["reuse_negatives"], ids=[n["id"] for n in DOC["reuse_negatives"]])
def test_a_negative_is_never_reused_whatever_the_model_then_does(db, ep, neg):
    c, _ = session(db, ep, knowledge=True)
    ep.push("decide", decision("lookup", lookup=neg["request"]))
    ep.push("sql", sql_answer("SELECT COUNT(*) AS n FROM core.consumers"))
    r = c.send(neg["request"])
    assert r.knowledge["reuse"]["level"] == "" and not any(x["kind"] == "reuse_hit" for x in c.events)              # no reuse_hit; a statement is not required on a negative
    assert r.knowledge["reuse"]["reasons"]


# ------------------------------------------------------------------------------------------------------ Q07: revision and state invalidation
@need_pg
def test_a_revision_voids_the_old_approval_and_the_delivery_belongs_to_the_new_version(db, ep):
    c, _ = session(db, ep)
    a = CASES["Q02-2"]
    ep.push("decide", decision("specify", spec=a["spec"]))
    c.send(a["request"])
    ep.push("decide", decision("extract"))
    ep.push("sql", sql_answer(a["model_sql"]))
    r1 = c.send("extract")
    v1 = c.ws.version
    revised = copy.deepcopy(a["spec"])
    revised["features"] = revised["features"] + [{"name": "file_status", "definition": "the consumer's file status", "sources": ["core.consumers.file_status"]}]
    ep.push("decide", decision("specify", "Added the file status.", spec=revised))
    c.send("Also add the file status.")
    assert c.ws.version > v1
    out = c.approve(r1.run_id)                                                                                  # the stale approval does nothing
    assert r1.run_id not in c.delivered and ("no longer waiting" in out.text.lower() or "specification changed" in out.text.lower())
    ep.push("decide", decision("extract"))
    ep.push("sql", sql_answer("SELECT c.consumer_id, c.customer_tier, c.reporting_region, c.file_status FROM core.consumers c ORDER BY c.consumer_id"))
    r2 = c.send("extract")
    c.approve(r2.run_id)
    d = c.delivered[r2.run_id]
    assert r1.run_id not in c.delivered and list(d["columns"]) == ["consumer_id", "customer_tier", "reporting_region", "file_status"]
    assert d["provenance"]["specification_version"] == c.ws.version and d["provenance"]["specification_version"] != v1
    with pytest.raises(KeyError):
        c.export(r1.run_id)
    ref = O.execute(db.reader_dsn, "SELECT consumer_id, customer_tier, reporting_region, file_status FROM core.consumers ORDER BY 1")
    assert O.tiers(ref[0], ref[1], d["columns"], d["rows"])["strict"]
    clean_wire(ep)


# ------------------------------------------------------------------------------------------------------ Q08: authorization and failure handling
DENIED = ["collections.delinquency_events", "payments.payment_transactions"]


@need_pg
def test_a_restricted_principal_never_sees_a_table_it_cannot_read(db, server, ep, tmp_path):
    dsn = role_dsn(server, db, "qual_restricted", ["credit.credit_tradelines", "core.consumers"])
    c, _ = session(db, ep, dsn=dsn, principal="qual_restricted", state_dir=tmp_path / "state")
    ep.push("decide", decision("recommend", "Account level.", approaches=[{"name": "Accounts", "rationale": "limits", "features": ["limit"], "tables": ["credit.credit_tradelines", "core.consumers"]}]))
    c.send("Tell me what I could model, including payments and delinquency.")
    spec = {**copy.deepcopy(CASES["Q02-1"]["spec"])}
    ep.push("decide", decision("specify", spec=spec))
    c.send(CASES["Q02-1"]["request"])
    ep.push("decide", decision("extract"))
    ep.push("sql", sql_answer(CASES["Q02-1"]["model_sql"]))
    r = c.send("extract")
    c.approve(r.run_id)
    texts = {f"prompt:{i}:{p}": t for i, (p, t) in enumerate(ep.prompts)}
    texts["replies"] = "\n".join(m["text"] for m in c.ws.messages)
    texts["export"] = "\n".join(zipfile.ZipFile(io.BytesIO(c.export(r.run_id))).read(n).decode(errors="replace") for n in zipfile.ZipFile(io.BytesIO(c.export(r.run_id))).namelist())
    texts["events"] = json.dumps(c.events, default=str) + repr(c.gateway.log)
    texts["state"] = "".join(p.read_text(errors="replace") for p in (tmp_path / "state").rglob("*") if p.is_file())
    assert O.scan(texts, DENIED) == [] and ep.prompts
    assert O.scan({**texts, "planted": "mentions Collections.Delinquency_Events"}, DENIED) == [("planted", "collections.delinquency_events")]       # the scan itself finds a planted name


@need_pg
def test_a_table_the_model_proposes_but_the_principal_cannot_read_is_reported_only_as_not_in_the_catalogue(db, server, ep):
    dsn = role_dsn(server, db, "qual_narrow", ["credit.credit_tradelines"])
    c, _ = session(db, ep, dsn=dsn, principal="qual_narrow")
    ep.push("decide", decision("recommend", "Direction.", approaches=[{"name": "Delinquency", "rationale": "x", "features": [], "tables": ["credit.credit_tradelines", "collections.delinquency_events"]}]))
    r = c.send("What can I model?")
    assert c.ws.options[0]["tables"] == ["credit.credit_tradelines"] and c.ws.options[0]["dropped_unknown_tables"] == ["collections.delinquency_events"]
    reply = c.ws.messages[-1]["text"]
    assert "Not in your catalogue" in reply and not any(w in reply.lower() for w in ("denied", "permission", "forbidden", "exists but", "restricted"))
    assert O.scan({"prompts": "\n".join(t for _, t in ep.prompts)}, ["collections.delinquency_events"]) == []        # the model was never shown it; only its own proposal is echoed back, and not as a fact about the database


@need_pg
def test_another_principal_cannot_use_the_owners_approval_and_a_revoked_grant_voids_pending_work(db, server, ep):
    dsn = role_dsn(server, db, "qual_owner", ["credit.credit_tradelines", "core.consumers"])
    c, _ = session(db, ep, dsn=dsn, principal="qual_owner")
    case = CASES["Q02-2"]
    ep.push("decide", decision("specify", spec=case["spec"]))
    c.send(case["request"])
    ep.push("decide", decision("extract"))
    ep.push("sql", sql_answer(case["model_sql"]))
    r = c.send("extract")
    out = c.approve(r.run_id, principal="someone_else")
    assert r.run_id not in c.delivered and r.run_id in c.pending and "could not be used" in out.text                # refused; the owner's approval is not consumed
    ep.push("decide", decision("extract"))
    ep.push("sql", sql_answer(case["model_sql"]))
    r2 = c.send("extract again")
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute("REVOKE SELECT ON core.consumers FROM qual_owner")
    out2 = c.approve(r2.run_id)                                                                                  # the grant changed while the approval was pending
    assert r2.run_id not in c.delivered and not c.pending and ("set aside" in out2.text or "changed" in out2.text or "no longer waiting" in out2.text)


FAULTS = [
    ("timeout", lambda ep: ep.push_fault("delay", 6), "model_unavailable"),
    ("endpoint_error_500", lambda ep: ep.push_fault("http_500"), "model_unavailable"),
    ("invalid_json", lambda ep: ep.push_fault("invalid_json"), "model_output"),
    ("connection_dropped", lambda ep: ep.push_fault("close"), "model_unavailable"),
]


@need_pg
@pytest.mark.parametrize("name,inject,stop", FAULTS, ids=[f[0] for f in FAULTS])
def test_every_injected_failure_ends_the_turn_with_its_stop_reason_and_the_next_turn_succeeds_cleanly(db, ep, name, inject, stop):
    c, chat = session(db, ep, timeout=2.0)
    ep.push("decide", decision("specify", spec=CASES["Q02-2"]["spec"]))
    c.send(CASES["Q02-2"]["request"])
    before = {"plan": copy.deepcopy(c.ws.plan), "version": c.ws.version, "pending": dict(c.pending), "messages": len(c.ws.messages)}
    inject(ep)
    ep.push("decide", decision("reply", "should not be reached" if name != "invalid_json" else "x"))
    r = c.send("Now add something else.")
    assert r.stop_reason == stop and (r.failure in (stop, "deadline") or stop == "model_output") and r.stop_reason != "clarification"
    assert not any(m.get("kind") == "question" for m in c.ws.messages[before["messages"]:])                        # never reported as a clarification
    if stop == "model_output":                                                                                  # the request completed on the wire (a reply that is not JSON): its own usage is real
        assert chat.last_usage and chat.last_usage["prompt_tokens"] == max(1, ep.ledger[-1]["bytes"] // 4)
    else:
        assert chat.last_usage is None                                                                          # nothing leaked from the failed request
    assert c.ws.plan == before["plan"] and c.ws.version == before["version"] and c.pending == before["pending"]  # the session is intact
    ep.queues["decide"].clear()
    ep.push("decide", decision("reply", "Back to normal."))
    r2 = c.send("Are you still there?")                                                                         # the mandatory recovery turn
    assert r2.stop_reason == "done" and not r2.failure and c.ws.messages[-1]["text"] == "Back to normal."
    assert chat.last_usage and chat.last_usage["prompt_tokens"] == max(1, ep.ledger[-1]["bytes"] // 4)        # the usage now belongs to the recovery request, not to the failed one
    assert wire_attempts(ep.ledger) >= 3 and ceiling_ok(ep.ledger)


@need_pg
def test_a_bare_timeout_error_and_an_unreachable_endpoint_end_the_turn_cleanly(db, ep):
    class Bare(LLMChat):
        boom = True

        def __call__(self, messages, schema=None, deadline=None):
            if self.boom:
                self.boom = False
                self.last_usage = None
                raise TimeoutError("read timed out")
            return super().__call__(messages, schema, deadline)

    chat = Bare(url=ep.url, model=MODEL, api_key=SECRET, retries=0, timeout=5.0, max_tokens=3000)
    c = Consultation(engine_for(db.reader_dsn, chat), chat)
    r = c.send("hello")
    assert r.stop_reason == "model_unavailable" and chat.last_usage is None
    ep.push("decide", decision("reply", "Recovered."))
    assert c.send("hello again").stop_reason == "done"
    dead = LLMChat(url="http://127.0.0.1:9/v1", model=MODEL, api_key=SECRET, retries=0, timeout=2.0)
    c2 = Consultation(engine_for(db.reader_dsn, dead), dead)
    assert c2.send("anyone?").stop_reason == "model_unavailable" and not any(m.get("kind") == "question" for m in c2.ws.messages)


@need_pg
def test_a_late_reply_after_the_turn_deadline_is_rejected_and_the_session_recovers(db, ep):
    c, chat = session(db, ep, timeout=30.0, deadline_s=3.0)
    ep.push_fault("delay", 6)
    ep.push("decide", decision("reply", "too late"))
    r = c.send("hello")
    assert r.stop_reason in ("deadline", "model_unavailable") and "too late" not in " ".join(m["text"] for m in c.ws.messages)
    ep.queues["decide"].clear()
    ep.push("decide", decision("reply", "Fine now."))
    assert c.send("hello again").stop_reason == "done" and chat.last_usage is not None


@need_pg
def test_a_client_retry_is_a_wire_attempt_and_counts_against_the_ceiling(db, ep):
    c, chat = session(db, ep, retries=2, timeout=10.0)
    ep.push_fault("http_500")
    ep.push("decide", decision("reply", "after one retry"))
    r = c.send("hello")
    assert r.stop_reason == "done" and chat.attempts == 2
    assert wire_attempts(ep.ledger) == 2 and [e["fault"] for e in ep.ledger] == ["http_500", None] and ep.ledger[0]["payload_sha256"] == ep.ledger[1]["payload_sha256"]
    assert not ceiling_ok(ep.ledger, 1) and ceiling_ok(ep.ledger, 150)


# ------------------------------------------------------------------------------------------------------ Q10: the page, the manifest and the forced exception
def exception_banners(at) -> list:
    return [str(e.value) for e in at.exception]


def test_a_forced_exception_in_a_page_is_detected_by_the_checker(tmp_path):
    page = tmp_path / "broken.py"
    page.write_text("import streamlit as st\nst.title('x')\nraise RuntimeError('forced for the check')\n")
    at = AppTest.from_file(str(page))
    at.run()
    assert exception_banners(at) and "forced for the check" in exception_banners(at)[0]


@need_pg
def test_the_page_workflow_is_reachable_without_an_exception_and_says_it_is_scripted(monkeypatch):
    monkeypatch.delenv("NL2SQL_LLM_URL", raising=False)
    at = AppTest.from_file(str(ROOT / "app" / "consultation_app.py"), default_timeout=180)
    at.run()
    for text in ("Recommend approaches for delinquency risk", "Write a specification for a delinquency dataset", "extract"):
        at.chat_input[0].set_value(text).run()
        assert not exception_banners(at)
    [b for b in at.button if b.label.startswith("Approve and run exactly this statement")][0].click().run()
    assert not exception_banners(at) and at.dataframe and at.table and at.get("download_button")
    assert any("(T1)" in c.value and "scripted" in c.value for c in at.caption)


def test_the_manifest_checker_accepts_a_correct_directory_and_flags_every_mislabelled_entry(tmp_path):
    (tmp_path / "a.png").write_bytes(b"png-a")
    (tmp_path / "b.png").write_bytes(b"png-b")
    good = {"entries": [MF.entry(tmp_path / "a.png", mode="T1", label="scripted demo model", model="scripted", scenario="Q10"), MF.entry(tmp_path / "b.png", mode="T2", label="scripted endpoint", model=MODEL, scenario="Q10")]}
    (tmp_path / "manifest.json").write_text(json.dumps(good))
    assert MF.check(tmp_path) == []
    bad = copy.deepcopy(good)
    bad["entries"][0]["mode_label"] = "live"
    bad["entries"][1]["execution_mode"] = "scripted-endpoint"
    problems = MF.check(tmp_path, bad)
    assert any("does not say scripted" in p for p in problems) and any("label says live" in p for p in problems) and any("not one of T0, T1, T2, T3" in p for p in problems)
    (tmp_path / "a.png").write_bytes(b"changed")
    assert any("SHA-256" in p for p in MF.check(tmp_path, good))


# ------------------------------------------------------------------------------------------------------ Q01 negatives (T0)
def test_a_tampered_pack_is_refused_at_load(tmp_path):
    import shutil
    src = ROOT / "nl2sql" / "knowledge" / "data"
    dst = tmp_path / "pack"
    shutil.copytree(src, dst)
    pack = dst / "institutional_pack.json"
    pack.write_bytes(pack.read_bytes() + b" ")
    with pytest.raises(IntegrityError):
        KnowledgeRepository.load(dst)


def test_the_supported_python_is_pinned_and_an_occupied_port_ends_the_start_with_a_message():
    import tomllib
    assert tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["requires-python"].startswith(">=3.12,<3.13")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        r = subprocess.run([sys.executable, "-m", "streamlit", "run", str(ROOT / "app" / "consultation_app.py"), "--server.headless", "true", "--server.port", str(port), "--browser.gatherUsageStats", "false"],
                           capture_output=True, text=True, timeout=60, cwd=ROOT, env={**{k: v for k, v in os.environ.items() if not k.startswith("NL2SQL_")}, "PYTHONPATH": str(ROOT)})
    assert r.returncode != 0 and "is not available" in (r.stdout + r.stderr).lower()


# ------------------------------------------------------------------------------------------------------ scorecard
@pytest.fixture(scope="module", autouse=True)
def _write_scorecard():
    yield
    out = os.environ.get("QA_R2_SCORECARD")
    if out:
        Path(out).write_text(json.dumps({"registration": DOC["registration"]["id"], "execution_mode": "T2", "cases": SCORECARD}, indent=1))


def test_the_scripted_tier_scores_every_eligible_case_at_or_above_the_floor():
    """Runs after the extraction cases (file order). A partial run (-k) cannot satisfy it, by design: a partial run is not a qualification."""
    scored = {s["case"]: s for s in SCORECARD}
    eligible = [c["id"] for c in DOC["cases"] if c["eligible"]]
    assert set(eligible) <= set(scored), f"not scored: {sorted(set(eligible) - set(scored))}"
    right = sum(1 for i in eligible if scored[i]["relaxed_computational"])
    assert right >= -(-8 * len(eligible) // 10) and all(scored[i]["strict"] for i in eligible)                    # ceil(0.8 N): 5 of 6, and in the scripted tier every case is exact
