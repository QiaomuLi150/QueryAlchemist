"""QueryAlchemist Phase D demo: governed NL2SQL chat (screen -> clarify -> approve -> read-only run -> publish).

Run:  streamlit run app/qa_app.py
Env:  see nl2sql/qa/config.py (QA_DB_URL, QA_ARM, QA_ARM_REGISTRY, QA_PRINCIPAL, QA_APPROVAL_TTL, QA_MAX_CONCURRENT_RUNS, QA_PROBE_BUDGET,
      QA_AUDIT_DIR, QA_LOG_LEVEL, NL2SQL_LLM_URL, NL2SQL_LLM_MODEL ...); no absolute paths are required.
Every answer comes from the real engine; nothing here is canned.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import streamlit as st

from nl2sql.m21.profiling import format_timings
from nl2sql.qa import charts
from nl2sql.qa.config import QAConfig, configure_logging
from nl2sql.qa.session import (AWAITING, CLARIFY, DECLINED, EXPIRED, FAILED, INVALIDATED, PUBLISHED, REJECTED, ApprovalError, QASession)

st.set_page_config(page_title="QueryAlchemist - governed QA", layout="wide")
CFG = QAConfig.from_env()
configure_logging(CFG.log_level)


@st.cache_resource(show_spinner="Starting the embedded demo database...")
def _build_engine():
    from nl2sql.qa.engine import Engine, LLMChat
    dsn = CFG.db_url or None
    db = None
    if not dsn:
        from nl2sql.qa.db import DemoDB
        db = DemoDB().start()
        dsn = db.reader_dsn
    eng = Engine(dsn, LLMChat(), CFG.arm, config=CFG)
    eng.demo_db = db                                           # keep the embedded server alive with the engine
    return eng


def get_engine():
    if "qa_engine" in st.session_state:                       # injected (tests)
        return st.session_state["qa_engine"]
    return _build_engine()


engine = get_engine()
if "qa_session" not in st.session_state:
    audit_dir = CFG.audit_path
    sess = QASession(engine, principal=CFG.principal, ttl_seconds=CFG.approval_ttl)
    sess.audit_path = audit_dir / f"{sess.session_id}.jsonl"
    audit_dir.mkdir(parents=True, exist_ok=True)
    st.session_state["qa_session"] = sess
sess: QASession = st.session_state["qa_session"]
notices: dict = st.session_state.setdefault("qa_notices", {})


def _notice(run_id: str, level: str, text: str):
    notices[run_id] = (level, text)


# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.header("Run status")
    last = sess.runs[sess.order[-1]] if sess.order else None
    st.markdown(f"**Arm:** `{engine.arm_name}`  \n**Principal:** `{sess.principal}`  \n**Session:** `{sess.session_id}`  \n**Last run:** `{last.state if last else 'none'}`")
    try:
        st.caption("Schema fingerprint: " + engine.schema_fingerprint()[:12])
    except Exception as e:  # noqa: BLE001  - a database outage must not crash the page
        st.caption(f"Schema fingerprint unavailable (database unreachable: {type(e).__name__})")
    st.subheader("Usage (this session)")
    u = sess.usage
    c1, c2 = st.columns(2)
    c1.metric("Runs", u["runs"])
    c2.metric("Executions", u["executions"])
    c1.metric("Chat calls", u["chat_calls"])
    c2.metric("Tokens", u["prompt_tokens"] + u["completion_tokens"])
    st.subheader("Authorized tables")
    for t in engine.authorized_tables:
        st.markdown(f"- `{t}`")
    st.caption("Only these tables are visible to the model and to the read-only database role.")
    with st.expander("Session audit log (governance record, written by the system, not model output)"):
        if sess.audit:
            st.dataframe(pd.DataFrame([{**{k: v for k, v in e.items() if k in ("ts", "event", "run", "principal")},
                                        "detail": {k: v for k, v in e.items() if k not in ("ts", "event", "run", "principal", "session")}} for e in sess.audit]),
                         hide_index=True, width="stretch")
            if sess.audit_path:
                st.caption(f"JSONL file: {sess.audit_path}")
        else:
            st.caption("No events yet.")

st.title("QueryAlchemist: governed question answering")
st.caption("Synthetic e-bike shop data. Ask a question; ambiguous ones are clarified, every query needs your approval before it runs (read-only).")


# ------------------------------------------------------------------ rendering
def render_publication(run):
    pub = run.publication
    st.dataframe(pd.DataFrame(pub.rows, columns=pub.columns), hide_index=True, width="stretch")
    if pub.truncated:
        st.warning(f"Result truncated to the first {len(pub.rows)} rows.")
    if pub.chart:
        frame = charts.chart_frame(pub.chart, pub.columns, pub.rows)
        (st.bar_chart if pub.chart.kind == "bar" else st.line_chart)(frame)
    with st.expander("SQL that was run"):
        st.code(pub.sql, language="sql")
    p = pub.provenance
    with st.expander("Provenance"):
        st.markdown(f"arm `{p['arm']}` (path `{p['path']}`) - chat calls {p['chat_calls']} - tokens {p['prompt_tokens']} in / {p['completion_tokens']} out - "
                    f"{p['row_count']} rows in {p['elapsed_ms']} ms - approved by `{p['approved_by']}` - approval `{p['approval_digest'][:12]}` - "
                    f"schema `{p['schema_fingerprint'][:12]}` - clarification rounds {p['clarification_rounds']}")
        if p["issues"]:
            st.caption("Engine issues: " + "; ".join(p["issues"]))
        st.caption(f"Stage timings: {format_timings(p.get('timings', {}))} - proposal-phase read-only probes: {p.get('probes', 0)} (counts only, never shown as rows)")


def render_run(run):
    rid = run.run_id
    with st.chat_message("user"):
        st.write(run.question)
        for h in run.history:
            st.caption(f"Clarification: {h['asked']}  ->  you: {h['answer']}")
    with st.chat_message("assistant"):
        st.markdown(f"**Disposition:** `{run.disposition or 'n/a'}` - **State:** `{run.state}` - run `{rid}`" + (f" (retry of `{run.parent_run_id}`)" if run.parent_run_id else ""))
        if rid in notices:
            level, text = notices.pop(rid)
            getattr(st, level)(text)
        if run.state == CLARIFY:
            st.info(run.clarification)
            if run.readings:
                with st.expander("Readings the assistant considered"):
                    for r in run.readings:
                        st.markdown(f"- **{r['label']}**")
            with st.form(f"clar_{rid}"):
                text = st.text_input("Your clarification", key=f"clar_text_{rid}")
                if st.form_submit_button("Send clarification") and text.strip():
                    with st.spinner("Re-running with your clarification..."):
                        sess.reply(rid, text)
                    st.rerun()
        elif run.state == AWAITING:
            st.markdown("**Proposed SQL** (read-only; nothing has run on your data yet except validation):")
            st.code(run.sql, language="sql")
            ap = run.approval
            st.caption(f"Approval {ap.digest[:12]} is bound to this exact SQL, the schema fingerprint {ap.schema_fp[:8]}, principal `{ap.principal}` and this session. "
                       f"It expires in {max(0, int(ap.expires_at - sess.clock()))} s.")
            if run.issues:
                st.caption("Engine issues: " + "; ".join(run.issues))
            b1, b2, _ = st.columns([1, 1, 4])
            if b1.button("Approve & run", key=f"approve_{rid}", type="primary"):
                try:
                    with st.spinner("Executing read-only..."):
                        sess.approve(rid, principal=sess.principal, sql=run.sql)
                except ApprovalError as e:
                    _notice(rid, "error", f"Approval refused: {e.reason} - {e}")
                st.rerun()
            if b2.button("Reject", key=f"reject_{rid}"):
                sess.reject(rid)
                st.rerun()
            with st.expander("Edit SQL (invalidates the approval; the edit is re-validated and needs a new approval)"):
                edited = st.text_area("SQL", value=run.sql, key=f"edit_{rid}", height=140)
                if st.button("Validate edited SQL", key=f"validate_{rid}"):
                    try:
                        sess.edit_sql(rid, edited)
                        _notice(rid, "success", "Edited SQL validated; a new approval was issued.")
                    except ApprovalError as e:
                        _notice(rid, "error", f"Edit rejected: {e}")
                    st.rerun()
        elif run.state == PUBLISHED:
            render_publication(run)
        elif run.state == DECLINED:
            st.warning("This question cannot be answered from the authorized data." + (f" Reason: {run.reason}" if run.reason else ""))
        elif run.state == REJECTED:
            st.info("You rejected the proposed SQL; nothing was executed.")
        elif run.state in (EXPIRED, INVALIDATED):
            st.warning(f"The approval is no longer valid ({run.approval.invalidated if run.approval else run.state}). Nothing was executed.")
            if run.sql:
                st.code(run.sql, language="sql")
        if run.state in (FAILED, EXPIRED, INVALIDATED):
            if run.state == FAILED and run.error and run.error["kind"] == "busy":
                st.warning(f"The system is busy: {run.error['message']}")
            elif run.state == FAILED and run.error:
                st.error(f"{run.error['kind'].capitalize()} error: {run.error['message']}")
                if run.sql:
                    with st.expander("SQL"):
                        st.code(run.sql, language="sql")
            if st.button("Retry (creates a new run)", key=f"retry_{rid}"):
                with st.spinner("Starting a new run..."):
                    sess.retry(rid)
                st.rerun()
        if run.state != PUBLISHED and run.usage["chat_calls"]:
            st.caption(f"arm {run.arm or engine.arm_name} - chat calls {run.usage['chat_calls']} - tokens {run.usage['prompt_tokens'] + run.usage['completion_tokens']}")


for rid in sess.order:
    render_run(sess.runs[rid])

q = st.chat_input("Ask a question about the e-bike shop data")
if q:
    with st.spinner("Screening and generating SQL (queued if the system is busy)..."):
        sess.ask(q)
    st.rerun()
