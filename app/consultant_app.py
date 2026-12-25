"""QueryAlchemist AI Data Consultant: talk through an analytical goal, choose an approach, approve the SQL, get a checked dataset and next steps.

Run:   streamlit run app/consultant_app.py
Data:  QA_DB_URL=<read-only DSN>, or M22_PGDATA=<dir> with M22_CSV_DIR=<Home Credit CSVs>; with neither, a synthetic database is generated.
Model: NL2SQL_LLM_URL / NL2SQL_LLM_MODEL (OpenAI-compatible endpoint with JSON-schema output).
Other: M22_STATE_DIR (saved consultations), QA_AUDIT_DIR, QA_PRINCIPAL, QA_APPROVAL_TTL, QA_LEDGER (append-only model-call meter).
Every reply comes from the model and every number from the database; nothing is canned.
"""
from __future__ import annotations

import logging
import os
import sys
import tempfile
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import streamlit as st

from nl2sql.consultant.access import ACCESS_UNAVAILABLE, AccessUnavailable
from nl2sql.consultant import compile as K
from nl2sql.consultant import consultant as C
from nl2sql.consultant import context as CX
from nl2sql.consultant import editing as E
from nl2sql.consultant import dataset as D
from nl2sql.consultant import faults
from nl2sql.consultant import intent as I
from nl2sql.consultant import requirements as R
from nl2sql.consultant import wording as P
from nl2sql.consultant.data import LendingDB
from nl2sql.consultant.service import Consultation, default_engine
from nl2sql.consultant.workspace import Workspace
from nl2sql.qa.config import QAConfig, configure_logging
from nl2sql.qa.engine import LLMChat
from nl2sql.qa.session import AWAITING, CLARIFY, DECLINED, EXPIRED, FAILED, INVALIDATED, REJECTED

REPO = "https://github.com/QiaomuLi150/QueryAlchemist"
st.set_page_config(page_title="QueryAlchemist - AI Data Consultant", page_icon="\u2697\ufe0f", layout="wide",
                   menu_items={"Get help": f"{REPO}#readme", "Report a bug": f"{REPO}/issues",
                               "About": "**QueryAlchemist**: a research prototype of a conversational AI data consultant for governed dataset engineering. "
                                        "You agree a typed plan, approve the exact SQL, and receive a checked dataset with its specification. "
                                        f"Code, evaluation and engineering articles: {REPO}"})
CFG = QAConfig.from_env()
configure_logging(CFG.log_level)
_m22_log = logging.getLogger("nl2sql.consultant")                    # stage timings after each approval
if not any(getattr(h, "_m22", False) for h in _m22_log.handlers):
    _handler = logging.StreamHandler()
    _handler._m22 = True
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    _m22_log.addHandler(_handler)
    _m22_log.setLevel(logging.INFO)
STATE_DIR = Path(os.environ.get("M22_STATE_DIR") or Path(tempfile.gettempdir()) / "qa_consultations")


@st.cache_resource(show_spinner="Preparing the database (the first start loads the data and can take a minute)...")
def _build_engine():
    dsn, db = CFG.db_url, None
    if not dsn:
        csv_dir = os.environ.get("M22_CSV_DIR") or None
        pgdata = os.environ.get("M22_PGDATA") or str(Path(tempfile.gettempdir()) / ("qa_lending_hc" if csv_dir else "qa_lending_synthetic"))
        db = (LendingDB(pgdata, csv_dir) if csv_dir else LendingDB(pgdata, applicants=5000, unlabeled=500)).start()
        dsn = db.reader_dsn
    chat = faults.wrap_chat(LLMChat(max_tokens=3000, timeout=float(os.environ.get("NL2SQL_LLM_TIMEOUT", "180"))))
    if os.environ.get("QA_LEDGER"):
        from nl2sql.consultant.ledger import MeteredChat
        chat = MeteredChat(chat, os.environ["QA_LEDGER"], "app-" + uuid.uuid4().hex[:8], os.environ.get("QA_LEDGER_PHASE", "m22.1-development"), per_trajectory=False)
    engine = faults.wrap_engine(default_engine(dsn, chat))
    engine.lending_db = db                                    # keeps the embedded server alive
    engine.data_source = db.source if db else "external database"
    return engine


engine = st.session_state.get("m22_engine") or _build_engine()


def new_consultation(workspace=None) -> Consultation:
    try:
        c = Consultation(engine, principal=CFG.principal, workspace=workspace, state_dir=STATE_DIR, ttl_seconds=CFG.approval_ttl, audit_dir=CFG.audit_path)
    except AccessUnavailable as e:                           # V1.1 / B: the data access could not be read (e.g. a lock held on the catalog): say so, send and run nothing
        st.error(ACCESS_UNAVAILABLE)
        st.stop()
        raise e
    if workspace is not None and c.ws is workspace:          # M24-Q-R1: a saved workspace bound to another authorization context is not opened
        c.ws.say("assistant", "I restored your objective, plan and decisions. Approvals and extracted data are not kept across restarts, so generate and approve the SQL again when you are ready.")
    return c


if "m22" not in st.session_state:
    st.session_state["m22"] = new_consultation()
con: Consultation = st.session_state["m22"]
_access = con.authorize()                                    # M24-Q-R1: nothing is drawn from the workspace before the current access is confirmed
if _access["action"] == "access_unavailable":
    st.error(_access["message"])
    st.stop()
ws = con.ws


def md(text: str) -> str:
    return text.replace("$", "\\$")


def act(label: str, fn, *args):
    """Run a consultation step with a spinner, then redraw."""
    with st.spinner(label):
        out = fn(*args)
    if isinstance(out, dict) and out.get("action") in ("stale", "access_changed", "access_unavailable"):
        st.session_state["m22_notice"] = out["message"]
    st.rerun()


# ------------------------------------------------------------------ sidebar: the modelling workspace
with st.sidebar:
    st.header("Your workspace")
    st.markdown(f"**Objective:** {md(ws.objective) if ws.objective else '_tell me what you want to achieve_'}")
    if ws.selected is not None and ws.selected < len(ws.options):
        st.markdown(f"**Approach:** {md(ws.options[ws.selected]['title'])}")
    p = P.shown(ws.plan)
    if p:
        counted = f" ({p['population_count']:,})" if p.get("population_count") is not None else ""
        st.markdown(f"**Rows:** one per {', '.join(C.keys_of(p, con.disc))}  \n**Population:** {md(p['population'])}{counted}  \n"
                    f"**Target:** {('`' + p['target'] + '`') if p['target'] else 'none'}  \n**Columns:** {len(p['columns'])}")
    st.caption(f"Version {ws.version}")
    names = {"recommendations": "Options", "sql": "Query", "dataset": "Dataset", "validation": "Checks", "guidance": "Guidance", "lookup": "Side question"}
    for key, label in names.items():
        a = ws.artifacts.get(key)
        if a:
            st.markdown(f"- {label}: " + ("current" if a["status"] == "current" else f"**out of date** ({a['reason']})"))
    if ws.deliveries:
        with st.expander(f"Datasets you have received ({len(ws.deliveries)})", expanded=False):
            cur_ = con._current_delivery()
            for d_ in ws.deliveries:
                kept_ = con.registry.retained(d_)
                st.markdown(f"**{d_['id']}**: {md(d_['title'])} ({d_['n_rows']:,} rows)" + (" - _you are looking at this one_" if cur_ and cur_["id"] == d_["id"] else "")
                            + ("" if d_["complete"] else " - **incomplete**") + ("" if d_["checks_ok"] else " - _failed its checks_"))
                if not (cur_ and cur_["id"] == d_["id"]):
                    if kept_ and st.button(f"Bring back {d_['id']}", key=f"restore_{ws.version}_{d_['id']}"):
                        act("Restoring...", con.restore_dataset, d_["id"])
                    elif not kept_ and st.button(f"Build {d_['id']} again (you will approve the query)", key=f"rebuild_{ws.version}_{d_['id']}"):
                        act("Rebuilding...", con.restore_dataset, d_["id"], True)
    versions = con._plan_versions()
    if versions:
        with st.expander(f"Earlier plans ({len(versions)})"):
            for v_, p_ in versions.items():
                st.markdown(f"**Version {v_}**: {md(C.describe_plan(p_, con.disc))}" + (" _(its dataset is kept)_" if con.plan_delivery(p_) else ""))
                if st.button(f"Go back to version {v_}", key=f"back_{ws.version}_{v_}"):
                    act("Restoring...", con.go_back, v_)
    with st.expander("Decisions"):
        for d in ws.decisions:
            st.markdown(f"- v{d['version']} {d['who']}: {md(d['what'])}")
    if con.disc.evidence:
        with st.expander(f"Evidence queries run ({len(con.disc.evidence)})"):
            st.caption("Read-only queries I ran to check facts before advising. Every number I state comes from these or from your extracted data.")
            for e in con.disc.evidence[-30:]:
                st.code(e["sql"], language="sql")
    st.divider()
    st.caption(f"Data: {engine.data_source} | model calls {con.total_calls()} | tokens {sum(con.total_tokens()):,}")
    with st.expander("Data you can access"):
        for t in engine.authorized_tables:
            st.markdown(f"- `{t}`: {con.disc.documented(t, 'title')}")
    with st.expander("How the data is organised (analysis levels)"):
        st.caption("What one row of each table is and how it reaches the applicant. Reviewed documentation; the examples are checked against the data.")
        st.markdown(md(CX.render(con.disc.scope())).replace("\n- ", "\n\n- "))
    if st.button("New consultation"):
        st.session_state["m22"] = new_consultation()
        st.rerun()
    saved = sorted(STATE_DIR.glob("*.json"), key=lambda f: -f.stat().st_mtime)[:10] if STATE_DIR.exists() else []
    saved = [f for f in saved if f.stem != ws.workspace_id]
    if saved:
        pick = st.selectbox("Saved consultations", saved, format_func=lambda f: f.stem)
        if st.button("Resume saved consultation"):
            st.session_state["m22"] = new_consultation(Workspace.restore(pick))
            st.rerun()

st.title("QueryAlchemist: AI Data Consultant")
st.caption("Describe what you want to achieve with the lending data. We pick an approach together, you approve every query, and you leave with a checked dataset and next steps.")

if not ws.messages:                                          # first screen only: how a consultation runs, before anything is said
    with st.container(border=True):
        st.markdown("**How a consultation works**")
        for col, (head, body) in zip(st.columns(4), (
                ("1. Describe the goal", "Say what you want to model or measure, in your own words."),
                ("2. Agree the plan", "Pick an approach. Each column shows the words of yours it rests on, or that the consultant added it; you can edit the plan."),
                ("3. Approve the SQL", "You see the exact statement before it runs. It runs read-only, once, under your approval."),
                ("4. Get the dataset", "It arrives with its checks, its SQL and a specification, in one download."))):
            col.markdown(f"**{head}**  \n{body}")
        st.caption("For example: \u201cWhich of our customers might struggle to repay? Give me, for each applicant, the income and the number of bureau credits "
                   "opened more than 365 days before the application.\u201d The checks compare the dataset with the plan you confirm, not with what you meant, "
                   "so read the plan before you approve.")

for m in ws.messages:
    with st.chat_message(m["role"]):
        if m["role"] == "user" and m["text"].startswith("Build an analysis dataset"):
            st.write("(plan sent to the query engine)")
        else:
            st.markdown(md(m["text"]))
            note = {"proposal": "Proposed analyses: suggestions, not results computed from your data.",
                    "hypothesis": "Untested hypotheses: not findings. Nothing here has been computed from your data.",
                    "limitation": "Not established: the consultant does not state conclusions that have not been computed from your data.",
                    "question": "A question from the consultant: it states nothing about your data."}.get(m.get("kind", ""))
            if note:
                st.caption(note)

if notice := st.session_state.pop("m22_notice", None):
    st.warning(notice)
if con.error:
    st.error(f"That step failed: {con.error}")
    if st.button("Retry", key="retry_turn"):
        act("Retrying...", con.retry)

run = con.run()
lookup = con.lookup_run()
dataset = ws.get("dataset")


def query_panel(r, title: str):
    """Clarification, approval or failure of one query."""
    if r.state == CLARIFY:
        st.subheader("One question before the query")
        with st.form(f"clarify_{r.run_id}"):
            answer = st.text_input(r.clarification or "Please clarify")
            if st.form_submit_button("Send answer") and answer.strip():
                act("Rewriting the query...", con.clarify, answer)
    elif r.state == AWAITING:
        st.subheader(title)
        if r.defects:
            st.warning("**Corrected query, not yet run.** Checking the result of the query you approved showed: " + md(" ".join(d.rstrip(".") + "." for d in r.defects))
                       + " This new query needs your approval.")
        art = ws.get("sql") or {}
        if art.get("run_id") == r.run_id:
            if art.get("left_out"):
                st.warning("**Partial plan.** This query does not include: " + "; ".join(f'"{md(q)}"' for q in art["left_out"]))
            if R.summary(art.get("requirements") or []):
                st.markdown(md(R.summary(art["requirements"])))
            if art.get("computation") == "reviewed_operators":
                st.info("**Computed by reviewed operators.** Every column is computed by the application's reviewed operators straight from the definitions in the plan; "
                        "no model wrote this SQL.")
            elif art.get("not_compiled"):
                st.info(("**Experimental: written by the model.** " if art.get("experimental") else "**Written by the model.** ") + "The reviewed operators do not cover: " + md("; ".join(art["not_compiled"][:3]))
                        + ". After it runs, each column is checked against its definition; a result that cannot be checked is withheld.")
        elif (look := ws.get("lookup")) and look.get("run_id") == r.run_id:
            st.warning("**Direct source query: executed, not verified.** Approving runs this exact SQL alone, read-only; nothing else is read. "
                       "Its answer is the database's result for this SQL and is not checked afterwards. Only a dataset built from a confirmed plan is verified.")
        if found := P.sql_conditions(r.sql or ""):
            st.markdown("**Conditions this query applies** (read from the SQL):\n" + "\n".join(f"- `{c}`" for c in found))
        st.code(r.sql, language="sql")
        st.caption(f"Read-only. Approval {r.approval.digest[:12]} is bound to this exact SQL, your data access and this session; it expires in {max(0, int(r.approval.expires_at - con.qa.clock()))} s.")
        a, b, _ = st.columns([1, 1, 4])
        if a.button("Approve and run", type="primary", key=f"approve_{r.run_id}"):
            act("Running the query and checking the result...", con.approve, r.run_id)
        if b.button("Reject", key=f"reject_{r.run_id}"):
            con.reject(r.run_id)
            st.rerun()
    elif r.state in (FAILED, EXPIRED, INVALIDATED):
        st.error((r.error or {}).get("message") or f"The approval is no longer valid ({r.approval.invalidated if r.approval else r.state}). Nothing was executed.")
        if st.button("Write the query again", key=f"again_{r.run_id}"):
            act("Starting a new run...", con.retry_sql, r.run_id)
    elif r.state == DECLINED:
        st.warning("The query engine declined: " + (r.reason or "not answerable from your data."))
    elif r.state == REJECTED:
        st.info("Query rejected; nothing was executed.")


# ------------------------------------------------------------------ options
recs = ws.get("recommendations")
if recs and ws.plan is None:
    st.subheader("Approaches")
    icon = {"feasible": ":green[Feasible]", "conditional": ":orange[Conditional]", "unsupported": ":red[Not supported by this data]"}
    for i, o in enumerate(recs["options"]):
        with st.container(border=True):
            st.markdown(f"**{i + 1}. {md(o['title'])}** - {icon[o['feasibility']]}" + ("  _(suggested)_" if i == recs.get("recommended") and o["feasibility"] != "unsupported" else ""))
            st.markdown(md(o["what_you_get"]))
            st.caption("Proposed by the consultant: a suggestion, not a result computed from your data.")
            if o["evidence"]:
                st.caption("Observed in your data: " + " | ".join(o["evidence"]))
            for x in o["limitations"] + o["checks"]:
                st.caption("Limitation: " + md(x))
            if o.get("trade_offs"):
                if o["feasibility"] != "unsupported":
                    st.markdown("**Methods:** " + md("; ".join(o["methods"])) + "  \n**How to check it:** " + md("; ".join(o["validation"])))
                st.markdown("**Trade-offs:** " + md(" ".join(o["trade_offs"])))
            if o["columns"]:
                with st.expander("Data it would use"):
                    st.markdown("\n".join(f"- `{c}`" for c in o["columns"]))
            if o["feasibility"] != "unsupported" and st.button(f"Choose option {i + 1}", key=f"choose_{ws.version}_{i}"):
                act("Drafting the dataset plan...", con.select, i)

def revision_panel(key: str):
    """V1.2.1 (D-2): a typed period change that differs from what the user wrote is only PROPOSED until the user confirms it here. The panel shows the original requirement, the proposed
    value, exactly what the confirmation replaces and what it invalidates. Nothing is confirmed by opening or editing a widget: only the two buttons act, and the model has no action
    that reaches them."""
    for v in con.pending_revisions():
        with st.container(border=True):
            st.markdown(f"**A change differs from what you wrote** (proposed by {v['proposed_by'].get('role') or 'the analyst'}, principal `{v['proposed_by'].get('principal')}`)")
            st.markdown(f"Your requirement: \u201c{md(v['original_requirement'])}\u201d  \nYour value: **{md(v['original_value'])}**  \nProposed value: **{md(v['proposed_value'])}** for `{v['column']}`")
            st.caption(f"Scope: {v['scope']}.  If you confirm: {v['consequence']}.  Until then the requirement you wrote stays in force and the query cannot be built from this change.")
            c1, c2 = st.columns(2)
            if c1.button("Confirm: this replaces what I wrote", key=f"rev_ok_{key}_{v['id']}"):
                act("Recording your decision...", con.confirm_revision, v["id"])
            if c2.button("Keep what I wrote", key=f"rev_no_{key}_{v['id']}"):
                act("Keeping your requirement...", con.reject_revision, v["id"])


def contract_panel(plan: dict, key: str):
    """M26-F: the output contract and the periods, written by code from the typed plan. One typed decision per control; the decision changes the typed plan directly, no model is asked
    and the requirement check is not run again. Any change makes an earlier approval of this plan unusable."""
    out = I.contract_of(plan)
    revision_panel(key)
    st.markdown("**Output contract** - what the dataset delivers, and what each column rests on")
    st.markdown(md(I.render(plan, con.disc)))
    st.caption("Written by code from the plan. A quote is shown only if you really wrote those words; 'my own addition' means I added the column myself.")
    if out:
        shown = {c["name"] for c in plan["columns"]}
        with st.form(f"contract_{key}"):
            deliver = {}
            for c in [*plan["columns"], *out["left_out"]]:
                if c["name"] in out.get("pending", []):
                    pick = st.radio(f"`{c['name']}`: {I.basis_text(c)}", ["undecided", "deliver", "leave out"], horizontal=True, key=f"ct_{key}_{c['name']}")
                    if pick != "undecided":
                        deliver[c["name"]] = pick == "deliver"
                else:
                    want = st.checkbox(f"Deliver `{c['name']}` - {I.basis_text(c)}", value=c["name"] in shown, key=f"ct_{key}_{c['name']}")
                    if want != (c["name"] in shown):
                        deliver[c["name"]] = want
            now = "listed" if out["mode"] == "exact" else "open"
            scope = st.radio("The dataset has", ["listed", "open"], index=0 if now == "listed" else 1, horizontal=True, key=f"sc_{key}",
                             format_func={"listed": "exactly the columns ticked above (I listed what I want)", "open": "the proposed columns plus useful extras (my request is open)"}.get)
            waive = [q for q in out.get("unmet", []) if st.checkbox(f"I no longer need, or have added myself: \u201c{q}\u201d", key=f"wv_{key}_{q}")]
            if st.form_submit_button("Apply my output decisions"):
                act("Applying your decisions...", con.resolve_output, deliver or None, scope if scope != now else None, waive or None)
    with st.expander("Set a column's period (typed values)"):
        timed = [c for c in plan["columns"] if any(not s.startswith("hc.application.") for s in c["sources"])]
        if not timed:
            st.caption("No column of this plan reads a history table, so none has a period.")
        else:
            with st.form(f"period_{key}"):
                st.caption("Distances are counted before the application, as exact numbers; the signs and operators are written for you. Only the conditions on the chosen time column change.")
                name = st.selectbox("Column", [c["name"] for c in timed])
                chosen = next(c for c in timed if c["name"] == name)
                tables = sorted({s.rpartition(".")[0] for s in chosen["sources"] if not s.startswith("hc.application.")})
                fields = [f"{t}.{x}" for t in tables for x in con.disc.columns(t) if x.startswith(("days_", "months_"))]
                field = st.selectbox("Time column", fields or [""])
                rel = st.selectbox("The records are", ["between", "older", "newer", "none"], format_func={
                    "between": "between two distances before the application", "older": "farther back than one distance (older)",
                    "newer": "nearer than one distance (newer)", "none": "no condition on this time column"}.get)
                a_, b_ = st.columns(2)
                a = a_.text_input("Distance (the farther one for 'between')", "")
                b = b_.text_input("The nearer distance (only for 'between')", "")
                ai = a_.checkbox("this end counts", True)
                bi = b_.checkbox("the nearer end counts", True)
                sup = st.checkbox("If this differs from what I wrote, it replaces my earlier requirement (otherwise it is only proposed and I confirm it above)", False, key=f"sup_{key}")
                if st.form_submit_button("Apply this period"):
                    act("Setting the period...", con.set_period, name, field, rel, a, b, ai, bi, bool(sup))


def plan_editor(source: dict, key: str, label: str):
    """The analyst edits a plan or a draft directly (M24): no model call; the edit is checked like any plan. The form shows the plan as the page does
    (P.shown: titles, population wording and definitions written by code), so no sentence the model wrote is displayed."""
    head, rows = E.to_form(P.shown(source))
    tables = sorted(con.disc.tables)
    cols = [f"{t}.{c}" for t in tables for c in con.disc.columns(t)]
    with st.form(f"edit_{key}"):
        st.caption("Sources are schema.table.column. Conditions: one per line or separated by ';', as  column op value  (op: = != > >= < <= in not_in "
                   "is_null not_null; lists after in / not_in separated by commas). Periods are conditions on the time column, e.g. months_balance >= -3; "
                   "months_balance <= -1. Values are used exactly as typed.")
        a_, b_, c_ = st.columns(3)
        head["title"] = a_.text_input("Title", head["title"] or "")
        grains = ["applicant", "history_record", "group"]
        head["grain"] = b_.selectbox("One row per", grains, index=grains.index(head["grain"]) if head["grain"] in grains else 0,
                                     format_func={"applicant": "applicant", "history_record": "record of the row table", "group": "group (summary)"}.get)
        head["unit_table"] = c_.selectbox("Row table", tables, index=tables.index(head["unit_table"]) if head["unit_table"] in tables else 0)
        head["population_filter"] = st.text_input("Population filter (a condition over the row table; empty = everyone)", head["population_filter"] or "")
        d_, e_, f_ = st.columns(3)
        head["target"] = d_.selectbox("Outcome column", ["", *cols], index=([""] + cols).index(head["target"]) if head["target"] in cols else 0)
        head["approach_type"] = e_.selectbox("Approach", C.APPROACHES, index=C.APPROACHES.index(head["approach_type"]) if head["approach_type"] in C.APPROACHES else 0)
        head["group_by"] = f_.text_input("Group by (plan column names, comma-separated)", head["group_by"])
        head["include_unknown_outcomes"] = st.checkbox("Include applicants whose outcome is not known", bool(head["include_unknown_outcomes"]))
        edited = st.data_editor(pd.DataFrame(rows, columns=E.ROW), num_rows="dynamic", hide_index=True, width="stretch", key=f"cols_{key}",
                                column_config={"aggregation": st.column_config.SelectboxColumn(options=C.AGGREGATIONS),
                                               "when_no_rows": st.column_config.SelectboxColumn(options=C.NO_ROWS),
                                               "combine": st.column_config.SelectboxColumn(options=["none", "difference", "sum", "product"]),
                                               "rounding": st.column_config.SelectboxColumn(options=C.ROUNDING)})
        if st.form_submit_button(label):
            try:
                edited_plan = E.from_form(head, edited.fillna("").to_dict("records"))
            except E.EditError as e:
                st.session_state["m22_notice"] = f"The edit could not be read: {e}"
                st.rerun()
            act("Checking your edit...", con.edit_plan, edited_plan)


# ------------------------------------------------------------------ a draft that failed its checks (M24): the analyst-assisted path
if ws.draft and not dataset and not (run and run.state in (AWAITING, CLARIFY)):
    st.subheader("Draft plan (not valid yet)")
    with st.container(border=True):
        st.warning("**The consultant's draft did not pass the checks**, so it is not your plan" + (" (your current plan is unchanged)" if ws.plan else "")
                   + ":\n" + "\n".join(f"- {md(x)}" for x in ws.draft["problems"]))
        plan_editor(ws.draft["plan"], f"draft_{ws.version}", "Check and use this plan")

# ------------------------------------------------------------------ plan
if ws.plan and not (run and run.state in (AWAITING, CLARIFY)) and not dataset:
    p = P.shown(ws.plan)
    st.subheader("Dataset plan")
    with st.container(border=True):
        st.markdown(f"**{md(p['title'])}**  \nOne row per {', '.join(C.keys_of(p, con.disc))} | population: {md(p['population'])}"
                    + (f" ({p['population_count']:,})" if p.get("population_count") is not None else " (counted after you approve the query)") +
                    (f" | target `{p['target']}`" if p["target"] else ""))
        st.caption(P.RULE_NOTE)
        rule = {"zero": "0", "null": "empty", "not_applicable": ""}
        st.dataframe(pd.DataFrame([{"column": c["name"], "definition": c["definition"], "computed exactly as": P.definition(c, con.disc.sem),
                                    "no history": rule.get(c.get("when_no_rows", ""), ""), "from": ", ".join(c["sources"])} for c in p["columns"]]), hide_index=True, width="stretch")
        st.caption("'Computed exactly as' is the definition the dataset is built and checked from: population, period, which records count, unit, rounding, "
                   "counting and the value when there is no history. Change any of it by typing below.")
        pop = p.get("population_count") or 0
        for t_, n_ in (p.get("coverage") or {}).items():
            if pop and n_ < pop:
                st.caption(f"{pop - n_:,} of {pop:,} in the population have no qualifying records in {t_}; the 'no history' column shows what they get.")
        if R.summary(ws.requirements["items"]):
            st.markdown(md(R.summary(ws.requirements["items"])))
            st.caption("Implemented / not implemented items marked by code are established from your words and the plan; **please confirm** items are the "
                       "automatic check's own reading and do not block the build.")
        contract_panel(ws.plan, f"plan_{ws.version}")
        st.caption("Change anything by typing below, for example: 'only cash loans' or 'add the number of late payments'.")
        doubts = R.to_confirm(ws.requirements["items"]) if ws.requirements.get("plan") else []
        fixable = [r for r in ws.requirements["items"] if r["state"] == "active" and r["status"] in ("unresolved", "conflicting", "to_confirm") and r.get("kind") != "contract"]
        with st.expander("Edit the plan yourself"):
            plan_editor(ws.plan, f"plan_{ws.version}", "Check and use my edit")
        if fixable and st.button("Ask the consultant to fix the open items", key=f"fix_{ws.version}"):
            act("Revising the plan...", con.fix)
        reviewed = st.checkbox("I have checked the items marked **please confirm**", key=f"reviewed_{ws.version}") if doubts else False
        open_ = con.incomplete()
        if open_:
            st.warning("**This plan is incomplete.** It does not yet do: " + "; ".join(f'"{md(r["quote"])}"' for r in open_)
                       + ". Type how to change it or that you no longer need it, or accept it as it is.")
            if st.button("Accept partial plan and write the SQL", key=f"partial_{ws.version}"):
                act("Writing and checking the SQL...", con.accept_partial)
        elif con.operators and (uncovered := K.unsupported(ws.plan, con.disc)):
            st.warning("**The reviewed operators cannot compute this plan as it stands.** " + md("; ".join(uncovered[:3]))
                       + ". Revise it by typing below, or use the experimental model-written SQL (checked after it runs; withheld if it cannot be verified).")
            if st.button("Use experimental model-written SQL", key=f"experimental_{ws.version}"):
                act("Writing and checking the SQL (experimental)...", con.use_model_sql)
        elif st.button("Confirm plan and write the SQL", type="primary", key=f"generate_{ws.version}"):
            act("Writing and checking the SQL...", con.generate_sql, False, reviewed)

# ------------------------------------------------------------------ queries
if run and run.state == AWAITING and not dataset and ws.plan:
    with st.expander("Change the output or a period instead (this makes the statement below unusable)"):
        st.caption("A change to the confirmed definition discards the statement awaiting approval: a new one is written for the new definition, and you approve that.")
        contract_panel(ws.plan, f"await_{ws.version}")
if run and not dataset:
    query_panel(run, "Review and approve the query")
if lookup and not ws.get("lookup").get("result"):
    query_panel(lookup, "Review and approve the query for your question")

# ------------------------------------------------------------------ dataset
if dataset:
    df = D.frame(dataset["columns"], dataset["rows"])
    v, g = ws.get("validation"), ws.get("guidance")
    st.subheader(f"Your dataset: {len(df):,} rows x {len(df.columns)} columns")
    if dataset.get("truncated"):
        st.error(f"**This dataset is INCOMPLETE.** The result was cut at the limit of {dataset.get('row_limit') or len(df):,} rows ({dataset.get('incomplete_reason') or 'row limit'}): "
                 f"these are only the first {len(df):,} rows, and the download is marked incomplete too. Narrow the population, or ask for the data in parts.")
    elif not dataset.get("complete", True):
        st.error(f"**This dataset is INCOMPLETE.** {dataset.get('incomplete_reason')}. The download is marked incomplete too.")
    if v and not v["ok"]:
        st.error("This dataset failed these checks and should not be used as is: " + ", ".join(v["failed"]))
    t_guide, t_checks, t_data, t_profile, t_sql = st.tabs(["Guidance", "Checks", "Data", "Profile", "SQL"])
    with t_guide:
        if g:
            st.markdown(md(g["headline"]))
            if g["supervised_modelling"] != "possible":
                st.info("This dataset does not support training a predictive model (no usable outcome at this grain).")
            st.markdown("#### 1. What the data shows\n" + "\n".join(f"- {md(f['text'])}" for f in g["facts"]))
            st.caption("Computed from the extracted rows. Associations are not evidence of predictive value or cause.")
            r = g["recommendations"]
            lines = []
            for title, key in (("Methods", "methods"), ("How to validate", "validation"), ("How to measure", "metrics")):
                if r.get(key):
                    lines.append(f"**{title}**\n" + "\n".join(f"- **{md(x['choice'])}**" + (f": {md(x['why'])}" if x["why"] else "") for x in r[key]))
            if r.get("preparation"):
                lines.append("**Preparation**\n" + "\n".join(f"- {md(x)}" for x in r["preparation"]))
            st.markdown("#### 2. Recommended approach\n" + "\n\n".join(lines))
            a_ = g["assessment"]
            st.markdown("#### 3. What this dataset rests on")
            for title, key, how in (("Verified", "verified", st.success), ("Assumed", "assumed", st.info), ("Not established / risks", "unresolved", st.warning)):
                if a_.get(key):
                    how(f"**{title}**\n" + "\n".join(f"- {md(x)}" for x in a_[key]))
            if g["next_steps"]:
                st.markdown("#### 4. Next steps\n" + "\n".join(f"- {md(x)}" for x in g["next_steps"]))
            if g.get("screened"):
                with st.expander(f"Statements removed because the data does not support them ({len(g['screened'])})"):
                    for x in g["screened"]:
                        st.caption(f"[{', '.join(x['categories'])}] {x['sentence']}")
        else:
            st.caption("No guidance yet.")
            if v and st.button("Generate guidance", key="advise"):
                act("Preparing guidance...", con.advise)
    with t_checks:
        if v:
            mark = {"pass": "PASS", "warn": "WARNING", "fail": "FAIL", "not_verified": "NOT VERIFIED"}
            st.dataframe(pd.DataFrame([{"result": mark[c["status"]], "check": c["id"].replace("_", " "), "detail": c["detail"]} for c in v["checks"]]), hide_index=True, width="stretch")
            st.caption("Computation: " + ("reviewed operators (no model-written SQL)" if v.get("computation") == "reviewed_operators" else "SQL written by the model, checked against the definitions"))
            if v.get("coverage"):
                st.markdown("**How each column was verified**")
                st.dataframe(pd.DataFrame(v["coverage"]), hide_index=True, width="stretch")
                st.caption(P.verification(v))
            meth = v.get("methodology")
            if meth:
                with st.expander("What this dataset rests on (verified / assumed / not established)", expanded=False):
                    for title, key in (("Verified", "verified"), ("Assumed", "assumed"), ("Not established / risks", "unresolved")):
                        if meth.get(key):
                            st.markdown(f"**{title}**\n" + "\n".join(f"- {md(x)}" for x in meth[key]))
            with st.expander("Where each column comes from"):
                st.dataframe(pd.DataFrame([{"column": r["column"], "planned sources": ", ".join(r["planned"]), "SQL reads": ", ".join(r["sql_reads"] or ["not traced"])} for r in v["lineage"]]), hide_index=True, width="stretch")
    with t_data:
        st.dataframe(df.head(500), hide_index=True, width="stretch")
        st.caption(f"Preview: the first {min(500, len(df)):,} of {len(df):,} rows. " + ("The download has all of them." if dataset.get("complete", not dataset.get("truncated")) else
                   "The download holds the same first rows only and is marked incomplete."))
    with t_profile:
        prof = dataset.get("profile")
        if prof:
            st.dataframe(pd.DataFrame([{k: (str(x) if isinstance(x, list) else x) for k, x in c.items()} for c in prof["columns"]]), hide_index=True, width="stretch")
    with t_sql:
        st.code(dataset["sql"], language="sql")
        st.caption(f"Extraction {dataset['run_id']} (authorized by approval {dataset['approval'][:12]})")
    st.download_button("Download dataset, SQL and specification (zip)", con.export, file_name=f"consultation_{ws.workspace_id}.zip", mime="application/zip",
                       on_click="ignore")          # a download changes nothing: a rerun started by the click could cancel the deferred file request

text = st.chat_input("What would you like to achieve? Or ask a follow-up.")
if text:
    act("Thinking...", con.send, text)
