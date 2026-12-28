"""AI Data Consultant over the ORIGINAL 100-table consumer-credit database (Streamlit).

    python -m streamlit run app/consultation_app.py

The application loads the original database into a throwaway PostgreSQL, reads it only through a read-only role, builds retrieval-first context for every model request, and
shows every statement for approval before it runs. By default a scripted demo model answers (no inference server is used); set NL2SQL_LLM_URL / NL2SQL_LLM_MODEL to use a real model."""
from __future__ import annotations

import atexit
import contextlib
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nl2sql.consultation import identity as IDENT  # noqa: E402
from nl2sql.consultation.controller import Consultation  # noqa: E402
from nl2sql.consultation.demo_model import DemoModel  # noqa: E402
from nl2sql.knowledge.repository import KnowledgeRepository  # noqa: E402
from nl2sql.knowledge.service import KnowledgeConfig, KnowledgeService  # noqa: E402
from nl2sql.original_db import identity as ID  # noqa: E402
from nl2sql.original_db.loader import original_database  # noqa: E402
from nl2sql.qa.engine import Engine, LLMChat  # noqa: E402

st.set_page_config(page_title="AI Data Consultant", layout="wide")


@st.cache_resource(show_spinner="Loading the original database into a throwaway PostgreSQL...")
def runtime():
    stack = contextlib.ExitStack()
    atexit.register(stack.close)
    db = stack.enter_context(original_database())
    work = Path(tempfile.mkdtemp(prefix="consultation-"))
    stack.callback(shutil.rmtree, work, True)                                    # closed before the database: nothing this process made outlives it (a SIGKILL cannot be handled)
    return db, ID.verify_database(db.reader_dsn), work


@st.cache_resource(show_spinner=False)
def institutional_repository() -> KnowledgeRepository:
    """The institutional knowledge pack, verified on load and read-only: the application cannot add to it."""
    return KnowledgeRepository.load()


def new_consultation(db, work: Path, chat, label: str) -> Consultation:
    engine = Engine(db.reader_dsn, chat, "R1", registry={"R1": lambda *a, **k: (_ for _ in ()).throw(RuntimeError("the consultation never uses the engine's arms"))})
    knowledge = KnowledgeService(institutional_repository(), KnowledgeConfig(references=False, executable=True))
    return Consultation(engine, chat, knowledge=knowledge, state_dir=Path(tempfile.mkdtemp(prefix="session-", dir=work)))        # one directory per session: sessions never share saved state


db, identity, work = runtime()
live = bool(os.environ.get("NL2SQL_LLM_URL"))
if "consultation" not in st.session_state:
    chat = LLMChat(max_tokens=3000, timeout=float(os.environ.get("NL2SQL_LLM_TIMEOUT", "230"))) if live else DemoModel()        # a decision reply can take minutes on a shared server; the turn deadline (240 s) still bounds it
    st.session_state.consultation = new_consultation(db, work, chat, "live model" if live else DemoModel.label)
c: Consultation = st.session_state.consultation
mode, mode_label = IDENT.execution_mode(c.chat)

st.title("AI Data Consultant")
st.caption("Original synthetic consumer-credit database: " + ("verified (100 tables, 950 columns, 10,000 rows, 140 foreign keys)" if identity.ok else "NOT VERIFIED") +
           " | model: " + (f"{mode_label} ({mode})" if live else f"{DemoModel.label} ({mode})"))
with st.sidebar:
    st.header("What the model was given")
    if c.gateway.log:
        r = c.gateway.log[-1]
        st.metric("Last request, tokens", r.tokens)
        st.write(f"path `{r.path}`, {len(r.tables_named)} of 100 tables named")
    st.write(f"Model requests: {len(c.gateway.log)}")
    if c.ws.plan:
        st.subheader("Specification")
        st.json(c.ws.plan, expanded=False)
    st.header("Institutional experience (read-only)")
    repo = c.knowledge.repo
    st.caption(f"{len(repo)} entries ({', '.join(f'{k}: {v}' for k, v in repo.counts().items())}). Nothing you do here adds to it: it is built and verified offline.")
    c.knowledge.config.references = st.checkbox("Use experience references (recipes, playbooks, patterns)", value=c.knowledge.config.references)
    c.knowledge.config.executable = st.checkbox("Reuse independently verified templates", value=c.knowledge.config.executable)
    kn = st.session_state.get("last_knowledge") or {}
    if kn.get("references", {}).get("retrieved"):
        st.write("References used: " + ", ".join(r["id"] for r in kn["references"]["retrieved"]))
    exp = kn.get("expansion") or {}
    if exp.get("accepted") or exp.get("rejected"):
        st.write("Schema expansion from experience: accepted " + (", ".join(a["table"] for a in exp.get("accepted", [])) or "none") + "; rejected " + (", ".join(f"{r['table']} ({r['reason']})" for r in exp.get("rejected", [])) or "none"))
    if kn.get("reuse", {}).get("level"):
        st.write(f"Reused template {kn['reuse']['entry']} ({kn['reuse']['level']}); a new approval is still required.")
    st.caption(f"Each turn has a {c.deadline_s:.0f} s processing deadline; waiting for your approval is not counted.")
    if st.button("Start over"):
        shutil.rmtree(c.state_dir, ignore_errors=True)
        del st.session_state.consultation
        st.rerun()

for m in c.ws.messages:
    with st.chat_message("user" if m["role"] == "user" else "assistant"):
        st.markdown(m["text"])

for run_id, info in list(c.pending.items()):
    with st.container(border=True):
        st.write(f"**Statement awaiting your approval** ({info['kind']})")
        st.code(info["sql"], language="sql")
        if st.button("Approve and run exactly this statement", key=f"approve-{run_id}"):
            c.approve(run_id)
            st.rerun()

for run_id, d in c.delivered.items():
    with st.container(border=True):
        st.write(f"**Delivered {len(d['rows'])} row(s)**" + (" (truncated)" if d["truncated"] else ""))
        st.dataframe(pd.DataFrame(d["rows"], columns=d["columns"]).head(50))
        st.table(pd.DataFrame(d["report"]["properties"]))
        st.download_button("Export dataset, SQL, specification, verification and provenance (zip)", c.export(run_id), file_name=f"dataset-{run_id}.zip", key=f"export-{run_id}")
        st.caption("Confirming records that this definition is what you meant. It does not verify that the SQL computes it correctly and it adds nothing to institutional experience: only an offline independent verification does.")
        if st.button("This is the definition I meant (records my intent only)", key=f"confirm-{run_id}"):
            c.confirm_definition(run_id)
            st.rerun()

if prompt := st.chat_input("Describe what you want to model, ask for approaches, ask a question about the data, or say 'extract'"):
    with st.spinner("Working on it (within the processing deadline)..."):
        r = c.send(prompt)
    st.session_state.last_knowledge = r.knowledge
    st.rerun()
