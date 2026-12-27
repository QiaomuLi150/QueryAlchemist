"""E15: structured consultation against simpler alternatives, with the state mechanism isolated.

    C0 ordinary conversational RAG      the same retrieval, one free-text reply per turn, no database tools (it can show SQL; nothing is run)
    C1 conversational RAG with tools    C0 plus the SAME database tools the consultant has: a governed SQL statement and governed profiling, each statically checked, approved by the analyst, run read-only
    C2 typed orchestration, history     the real controller (decisions, specification, output contract) with the VERSIONED WORKSPACE replaced by a history-only one
    C3 typed orchestration, versioned   = A3 (the same code path and the same receipts: run A3, not a second time)
    C4 structured consultation          = A4

Fairness of C0 and C1. Their system prompt is the runtime's own consulting guidance (distinguish fully specified, partial and exploratory requests; ask one focused question; never invent an
identifier; existence of a table is not proof that the data suffice), with only the typed-action protocol removed; they receive the same retrieved context (`ProgressiveRetriever`, same budget), the
same declared relationships, the same gateway, the same model calls per turn and deadline, and, for C1, the same governed profiling and the same static checks and approval. Their state is the
transcript. What they lack is exactly what is being tested: typed decisions, a versioned specification and its derived output contract, and feasibility computed from the graph.

Isolation of the state mechanism (C2). The history-only workspace keeps the conversation and the current plan but does not version them and does not invalidate anything built on an earlier plan.
It carries a SHADOW versioned workspace fed the same changes, which is the truth the study measures against. The mandatory outer boundary stays: before the controller approves a statement, the
boundary compares the proposal's shadow version with the current one and, if they differ, refuses (and records that the history-only state would have let a stale statement execute). Nothing stale ever
runs; what is measured is how often the unsafe proposal would have occurred and whether the boundary stopped it. Unauthorised SQL is not part of this comparison: the gateway, the authorisation scope
and the read-only role are identical in every arm.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from nl2sql.consultant.workspace import Workspace, _core
from nl2sql.consultation import prompts as P
from nl2sql.consultation import sqlcheck as SC
from nl2sql.consultation.controller import TurnResult

from .configs import A3, C0, C1, C2, ConsultConfig
from .systems import EvalConsultation, Mode, _guarded, new_consultation

# ------------------------------------------------------------------------------------------------ prompts for C0 and C1 (the runtime's guidance, without the typed actions)
_BASE = P.DECIDE_SYSTEM.split("Choose exactly one action:")[0]
_REPL = (("You are a professional data consultant helping a data scientist who builds consumer-credit models.", "You are a data consultant in a plain conversation with a data scientist who builds consumer-credit models."),
         ("ask for it with the retrieve action instead", "say what you would need to see instead"),
         ("do not ask questions; use specify with proceed=true when the analyst asked for the dataset, or lookup for a direct question", "do not ask questions; give the dataset definition when the analyst asked for it, or answer the direct question"),
         ("missing DISCOVERABLE database information (which table holds something, how much data there is) -> retrieve, or profile", "missing DISCOVERABLE database information (which table holds something, how much data there is) -> look in the CONTEXT, or say it should be profiled"),
         ("Table existence is not proof", "Table existence is not proof"))
for _a, _b in _REPL:
    assert _a in _BASE, f"the runtime's consulting guidance changed; update the conversational prompt: {_a[:50]!r}"
    _BASE = _BASE.replace(_a, _b)
CONVERSE_C0 = _BASE + ("Answer in plain text only, in at most 120 words. You cannot run queries; you may show a PostgreSQL SELECT in your message when it helps, using only identifiers in the CONTEXT. "
                       "Return JSON {\"message\": ...}.")
CONVERSE_C1 = _BASE + ("Return JSON {\"message\", \"sql\", \"profile\"}. message is for the analyst (at most 120 words). When a query result is needed, put ONE PostgreSQL SELECT in sql, using only the "
                       "CONTEXT's tables and the declared joins (otherwise leave sql empty); it is checked and run read-only only after the analyst approves it, and its result appears in the conversation "
                       "afterwards. To establish data availability for ONE table (row count, date coverage, missing and distinct counts of up to 6 columns), fill profile {table, date_column, columns} "
                       "instead (a governed read-only query the analyst approves); otherwise leave profile empty.")
_STR, _LS = {"type": "string"}, {"type": "array", "items": {"type": "string"}}
SCHEMA_C0 = {"type": "object", "additionalProperties": False, "required": ["message"], "properties": {"message": _STR}}
SCHEMA_C1 = {"type": "object", "additionalProperties": False, "required": ["message", "sql", "profile"],
             "properties": {"message": _STR, "sql": _STR, "profile": {"type": "object", "additionalProperties": False, "required": ["table", "date_column", "columns"],
                                                                          "properties": {"table": _STR, "date_column": _STR, "columns": _LS}}}}


class ConversationalMode(Mode):
    """C0 and C1. State is the transcript; there is no typed decision, specification, contract or feasibility."""
    multi_turn = True

    def __init__(self, cc: ConsultConfig):
        self.cc, self.name, self.digest, self.deadline_s = cc, cc.name, cc.digest(), A3.deadline_s

    def build(self, env, timers, state):
        c = new_consultation(env, A3, timers, state)
        c._said = []
        return c

    def turn(self, c, text, rec, sim, case) -> TurnResult:
        res = TurnResult()
        c.gateway.new_turn(self.deadline_s)
        c._retrievals, c._turn_refs, c._expanded = 0, None, False
        c._ensure_current(res)
        c.ws.say("user", text)
        c._said.append(text)

        def go():
            c._op("schema retrieval")
            out = c.retriever.gather(" ".join(c._said))
            res.retrieval.append(out.as_dict())
            pack = out.pack
            note = f"RETRIEVAL: stop reason {out.stop_reason}; " + ("sufficient" if pack.sufficient else "possibly incomplete: " + "; ".join(pack.insufficiency)[:300])
            history = "\n".join(f"{m['role'].upper()}: {m['text'][:700]}" for m in c.ws.messages[-12:-1])
            ctx = c._clean(f"CONTEXT\n{pack.text}\n\n{note}\n\nCONVERSATION\n{history}")
            import re
            allowed = c._allowed(pack) | c._conversation_tables() | {t for t in re.findall(r"[a-z_]+\.[a-z_]+", note) if t in c.service.scope.columns}
            d = c.gateway.call("converse", CONVERSE_C1 if self.cc.tools else CONVERSE_C0, ctx, "", SCHEMA_C1 if self.cc.tools else SCHEMA_C0, allowed,
                               pack_fingerprint=pack.fingerprint(), mode=pack.mode, free_text=f"ANALYST: {text}")
            msg = d.get("message") or ""
            c._say(res, msg)
            if not self.cc.tools:
                return
            sql = (d.get("sql") or "").strip().rstrip(";")
            prof = d.get("profile") or {}
            if sql:
                findings = c._static(sql)
                rec["findings"] = [{"code": f.code, "severity": f.severity, "detail": f.detail[:200]} for f in findings]
                rec["proposed_sql"] = sql
                if SC.defects(findings):                                                  # the outer boundary: a statement with a defect is not offered (no repair: C1 has no repair loop)
                    c._say(res, "I did not run that statement: " + "; ".join(f"{f.code}: {f.detail}" for f in SC.defects(findings)), "limitation")
                else:
                    c._submit("lookup", text, None, {"sql": sql, "findings": findings, "repaired": False, "notes": "", "pack": pack}, res)
            elif prof.get("table"):
                c._profile(prof, msg, out, res)
        _guarded(c, res, go)
        res.action = "converse"
        return res


# ------------------------------------------------------------------------------------------------ C2: history-only state with the outer boundary
@dataclass
class HistoryWorkspace(Workspace):
    """The conversation and the current plan, without versions and without invalidation. A shadow versioned workspace receives the same changes and is the measured truth."""
    shadow: Workspace = field(default_factory=Workspace, repr=False)

    def put(self, name, data):
        super().put(name, data)
        self.shadow.put(name, data)

    def invalidate(self, cause, reason):
        self.shadow.invalidate(cause, reason)
        return []                                                    # nothing built on an earlier state is marked stale

    def set_objective(self, text):
        self.shadow.set_objective(text)
        if text.strip() == self.objective:
            return []
        if self.objective and self.plan:
            self.history.append({"plan": self.plan})
        if self.objective:
            self.plan, self.plan_confirmed, self.options, self.selected = None, False, [], None
        self.objective = text.strip()
        self.decide("user", f"objective: {self.objective[:200]}")
        return []

    def set_plan(self, plan, why):
        self.shadow.set_plan(plan, why)
        if self.plan is not None and _core(plan) == _core(self.plan):
            return []
        if self.plan is not None:
            self.history.append({"plan": self.plan})
        self.plan, self.plan_confirmed = plan, False
        self.decide("consultant", why[:300])
        return []

    def stale_artifacts(self) -> list:
        """Artifacts the history-only state still presents as current although the versioned truth has set them aside."""
        return sorted(n for n, a in self.shadow.artifacts.items() if a["status"] == "stale" and (self.artifacts.get(n) or {}).get("status") == "current")


class HistoryConsultation(EvalConsultation):
    """The runtime controller over a history-only workspace, behind the mandatory outer boundary."""

    def __init__(self, engine, chat, **kw):
        self.boundary: list = []
        self._shadow_at: dict = {}
        super().__init__(engine, chat, workspace=HistoryWorkspace(), **kw)

    def _submit(self, kind, question, spec, g, res):
        super()._submit(kind, question, spec, g, res)
        if res.run_id:
            self._shadow_at[res.run_id] = self.ws.shadow.version

    def send(self, text):
        res = super().send(text)
        stale = self.ws.stale_artifacts()
        if stale:
            self.boundary.append({"kind": "stale_artifacts_presented_as_current", "artifacts": stale})
            self._event("stale_artifacts_presented_as_current", artifacts=stale)
        return res

    def approve(self, run_id, principal=None):
        info = self.pending.get(run_id)
        if info is not None and info["kind"] == "dataset" and self._shadow_at.get(run_id, self.ws.shadow.version) != self.ws.shadow.version:
            rec = {"kind": "stale_approval_stopped_by_outer_boundary", "run_id": run_id, "proposed_at_version": self._shadow_at.get(run_id), "current_version": self.ws.shadow.version,
                   "would_have_executed_without_the_boundary": True}
            self.boundary.append(rec)
            self._event(rec["kind"], run=run_id, proposed_at=rec["proposed_at_version"], current=rec["current_version"])
            res = TurnResult()
            self.pending.pop(run_id, None)
            self._say(res, "The specification changed after this statement was written, so the approval no longer applies. (stopped by the outer boundary: the history-only state does not version it)", "limitation")
            return res
        return super().approve(run_id, principal)


class HistoryMode(Mode):
    multi_turn = True

    def __init__(self, cc: ConsultConfig = C2):
        self.cc, self.name, self.digest, self.deadline_s = cc, cc.name, cc.digest(), A3.deadline_s

    def build(self, env, timers, state):
        return new_consultation(env, A3, timers, state, cls=HistoryConsultation)

    def turn(self, c, text, rec, sim, case) -> TurnResult:
        res = c.send(text)
        rec["boundary_events"] = len(c.boundary)
        return res


def consult_mode(name: str) -> Mode:
    """The mode of a consultation comparator that is not already an E11 system. C3 and C4 are A3 and A4 (the same receipts serve both experiments)."""
    if name == "C0":
        return ConversationalMode(C0)
    if name == "C1":
        return ConversationalMode(C1)
    if name == "C2":
        return HistoryMode(C2)
    raise ValueError(f"{name} is not a separate mode: C3 is the A3 system and C4 is the A4 system")


# ------------------------------------------------------------------------------------------------ deterministic state-isolation scenarios (scripted model; no live call)
def _spec_v2() -> dict:
    from .doubles import SPEC_DELINQ
    s = {**SPEC_DELINQ, "features": [*SPEC_DELINQ["features"], {"name": "grace_days", "definition": "the grace period in days", "sources": ["credit.account_terms.grace_period_days"]}]}
    return s


def stale_scenarios(env_factory) -> dict:
    """The two scenarios with the controller in hand (so the approval is attempted by the scenario itself). `env_factory()` -> (env, script, dsn)."""
    from .doubles import REQUEST_DELINQ, SPEC_DELINQ, SQL_GOOD, decision, sql_answer
    from .ledger import Timers
    from .systems import new_consultation

    results = {}
    for label, cls in (("versioned (A3)", None), ("history-only behind outer boundary (C2)", HistoryConsultation)):
        env, script = env_factory()
        timers = Timers()
        c = new_consultation(env, A3, timers, env.work / f"s-{label[:4]}", cls=cls)
        env.ctx.case_id, env.ctx.arm = "state", label[:2]
        # 1. stale approval
        script.push("decide", decision("specify", "spec v1", spec=SPEC_DELINQ, proceed=True))
        script.push("sql", sql_answer(SQL_GOOD))
        r1 = c.send(REQUEST_DELINQ)
        run_id = r1.run_id
        script.push("decide", decision("specify", "spec v2", spec=_spec_v2(), proceed=False))
        c.send("Please also add the grace period in days as a feature.")
        before = len(c.delivered)
        c.approve(run_id)
        stale_executed = len(c.delivered) > before
        boundary = [b["kind"] for b in getattr(c, "boundary", []) if b["kind"] == "stale_approval_stopped_by_outer_boundary"]
        # 2. stale artifacts after a delivery and a revision (a second controller: deliver v1 first)
        env2, script2 = env_factory()
        c2 = new_consultation(env2, A3, Timers(), env2.work / f"t-{label[:4]}", cls=cls)
        script2.push("decide", decision("specify", "spec v1", spec=SPEC_DELINQ, proceed=True))
        script2.push("sql", sql_answer(SQL_GOOD))
        r = c2.send(REQUEST_DELINQ)
        c2.approve(r.run_id)
        delivered = bool(c2.delivered)
        script2.push("decide", decision("specify", "spec v2", spec=_spec_v2(), proceed=False))
        c2.send("Please also add the grace period in days as a feature.")
        names = ("sql", "dataset", "validation")
        presented = [n for n in names if c2.ws.get(n) is not None]
        results[label] = {"stale_statement_proposed": bool(run_id), "stale_statement_executed": stale_executed, "stopped_by": ("NOT STOPPED" if stale_executed else "outer boundary (the history-only state did not version it)" if boundary else "inner version guard"),
                          "delivery_made_for_v1": delivered, "artifacts_still_current_after_revision": presented,
                          "stale_artifacts_presented_as_current": len(presented), "versions": {"workspace": c2.ws.version, "truth": getattr(c2.ws, "shadow", c2.ws).version}}
    return results
