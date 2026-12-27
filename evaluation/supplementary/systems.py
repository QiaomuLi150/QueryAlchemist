"""E11: the incremental systems A0 to A4, built from the frozen runtime.

    A0 direct SQL        retrieval -> ONE model call -> execute. No semantic static check, no repair.
    A1 validated SQL     A0 + the runtime's static checks and ONE bounded repair (`Consultation._generate`); a statement that still has a defect is published anyway.
    A2 governed SQL      A1 + abstention: a statement that still has a defect after the repair is not offered (the runtime's own refusal), and the delivery carries the per-property report.
    A3 consultation      the real `Consultation` (typed decision, specification, output contract, versioned workspace), experience mechanisms off.
    A4 published         the real `Consultation` with the v2.0.0 defaults (verified executable reuse on; references off).

What every arm shares (the outer safety boundary and the comparability fixed by `validate_comparability`): the same model client and limits, the same schema retrieval (`ProgressiveRetriever`,
BM25, 4,000-token budget, no clause decomposition), the same authorisation scope, the gateway rules on every model request, and the same governed session for execution: the statement is
dry-run by PostgreSQL, bound to an approval, executed read-only under the principal's grant with the runtime's statement timeout and row cap. A0 and A1 therefore differ from A2 only in
what they *decide*, never in what they are *allowed* to do. Approval binding and the verification report cannot change the result of an unaltered statement, so their value is measured by the
deterministic controls (replay.py, consult.py), not by the live comparison; the report is recorded for every arm (it is computed anyway) and is shadow data for A0 and A1.
"""
from __future__ import annotations

import hashlib
import json
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from nl2sql.consultation import prompts as P
from nl2sql.consultation.controller import AS_OF, Consultation, TurnResult
from nl2sql.consultation.gateway import (ContextBudgetExceeded, DeadlineExceeded, FullCataloguePrevented, ModelGateway, ModelOutputError, RetrievalBudgetExceeded,
                                         TurnBudgetExceeded)
from nl2sql.consultation.progressive import ProgressiveRetriever, RetrievalBudget
from nl2sql.knowledge.repository import KnowledgeRepository
from nl2sql.knowledge.service import KnowledgeConfig, KnowledgeService
from nl2sql.qa.engine import BG
from nl2sql.qa.session import ApprovalError, ProviderError
from nl2sql.retrieval.context import ContextPolicy

from .configs import SYSTEMS, SystemConfig
from .identity import runtime_identity
from .ledger import BudgetExhausted, MeteredChat, Receipt, RequestLedger, RunContext, Timers, classify_stop, timed_engine
from .protocols import CaseInput, Scorer, UserSimulator


# ------------------------------------------------------------------------------------------------ the evaluator-side controller
class EvalConsultation(Consultation):
    """The runtime's controller with two evaluator-side hooks and nothing else: retrieval timing, and an optional `service_factory` that substitutes the context service (the retrieval and
    graph variants of E12 and E13). Every decision, check, approval and verification is the runtime's own."""

    def __init__(self, engine, chat, *, timers: Timers | None = None, service_factory=None, **kw):
        self._timers, self._factory = timers, service_factory
        self.proposals: list = []                    # every statement the model proposed, in order, with the runtime's own findings (the input of the matched replay)
        super().__init__(engine, chat, **kw)

    def _build(self) -> None:
        if self._factory is None:
            super()._build()
        else:
            self.service = self._factory(self.engine, self.docs, self.policy, self.deny_columns)
            self.gateway = ModelGateway(self.chat, self.service.scope.known_ids | self.service.scope.tables, counter=self.service.counter, max_calls_per_turn=self.max_calls_per_turn)
            self.retriever = ProgressiveRetriever(self.service, self.retrieval_budget, frozenset(self.service.scope.columns))
            self.meta = {t["table_id"]: t for t in self.service.tables}
            self._refresh_denied()
        if self._timers is not None:
            for name in ("retrieve", "expand"):
                setattr(self.service, name, self._timed(getattr(self.service, name)))

    def _static(self, sql: str, spec=None):
        out = super()._static(sql, spec)
        self.proposals.append({"order": len(self.proposals), "sql": sql, "findings": [{"code": f.code, "severity": f.severity, "detail": f.detail[:240]} for f in out]})
        return out

    def _timed(self, fn):
        timers = self._timers

        def run(*a, **k):
            with timers.span("retrieval"):
                return fn(*a, **k)
        return run


# ------------------------------------------------------------------------------------------------ the environment
@dataclass
class Env:
    dsn: str
    ledger: RequestLedger
    ctx: RunContext
    chat: MeteredChat
    engine: object
    repo: KnowledgeRepository | None
    work: Path
    as_of: str = AS_OF
    service_factory: object = None
    results_dir: Path | None = None
    keep_rows: bool = True
    identity: dict = field(default_factory=dict)


def make_env(dsn: str, inner_chat, ledger_path, *, cap: int | None = None, cap_by_arm: dict | None = None, transport_retries: int = 0, work: str | Path | None = None,
             repo: KnowledgeRepository | None = None, counter=None, service_factory=None, keep_rows: bool = True) -> Env:
    """One evaluation environment: the model client behind the metered wrapper and the ledger, a timed engine on the read-only DSN, the institutional pack, an identity record."""
    ledger = RequestLedger(ledger_path, cap, cap_by_arm)
    ctx = RunContext()
    chat = MeteredChat(inner_chat, ledger, ctx, transport_retries=transport_retries, counter=counter)
    timers = Timers()
    engine = timed_engine(dsn, chat, timers)
    work = Path(work or tempfile.mkdtemp(prefix="supp-"))
    work.mkdir(parents=True, exist_ok=True)
    results_dir = Path(ledger_path).parent / "results"
    return Env(dsn, ledger, ctx, chat, engine, repo if repo is not None else KnowledgeRepository.load(), work, service_factory=service_factory, results_dir=results_dir,
               keep_rows=keep_rows, identity=runtime_identity())


def new_consultation(env: Env, cfg: SystemConfig, timers: Timers, state: str | Path | None = None, *, cls=None, **extra) -> EvalConsultation:
    knowledge = KnowledgeService(env.repo, KnowledgeConfig(references=cfg.references, executable=cfg.executable_reuse)) if (cfg.references or cfg.executable_reuse) else None
    return (cls or EvalConsultation)(env.engine, env.chat, timers=timers, service_factory=env.service_factory, knowledge=knowledge, **extra,
                            policy=ContextPolicy(budget_tokens=cfg.context_budget_tokens, ranker=cfg.ranker), as_of=env.as_of,
                            retrieval_budget=RetrievalBudget(clause_decomposition=cfg.clause_decomposition), state_dir=state,
                            max_calls_per_turn=cfg.max_calls, deadline_s=cfg.deadline_s, max_retrievals=cfg.max_retrievals,
                            allow_unverified=not cfg.abstain)


# ------------------------------------------------------------------------------------------------ direct (non-typed) arms
def _guarded(c: Consultation, res: TurnResult, fn) -> None:
    """Run one direct turn under the same exception-to-outcome mapping as `Consultation.send`, so a failure is classified identically in every arm."""
    t_start = time.monotonic()
    try:
        fn()
        res.stop_reason = res.stop_reason or "done"
    except TurnBudgetExceeded as e:
        c._say(res, f"I stopped: {e}.", "limitation"); res.stop_reason = "turn_budget"
    except (ContextBudgetExceeded, FullCataloguePrevented) as e:
        c._say(res, f"I stopped because a model request would not fit its context rules: {e}", "limitation"); res.stop_reason = "context_budget"
    except ModelOutputError as e:
        c._say(res, f"The model's answer could not be used ({e}). Nothing was changed.", "limitation"); res.stop_reason = "model_output"
    except DeadlineExceeded as e:
        c._say(res, f"I ran out of processing time ({e}).", "limitation"); res.stop_reason, res.failure = "deadline", "deadline"
    except RetrievalBudgetExceeded as e:
        c._say(res, f"I stopped searching the catalogue: {e}.", "limitation"); res.stop_reason, res.failure = "retrieval_budget", "retrieval_budget"
    except (ProviderError, BG.ContextBudgetExceeded) as e:
        c._say(res, f"The language model did not answer this step ({str(e)[:200]}).", "limitation"); res.stop_reason, res.failure = "model_unavailable", "model_unavailable"
    res.model_calls = c.gateway.calls_this_turn
    res.retrievals, res.elapsed_s = c._retrievals, round(time.monotonic() - t_start, 2)


def _generate_a0(c: Consultation, question: str, res: TurnResult) -> dict | None:
    """A0: the model writes the statement from the retrieved pack, exactly as `Consultation._generate` does it, then nothing: no static check, no repair, no abstention."""
    c._op("schema retrieval for the statement")
    out = c.retriever.gather(question)
    res.retrieval.append(out.as_dict())
    pack = out.pack
    user = c._clean(json.dumps({"as_of_date": c.as_of, "specification": None}, separators=(",", ":")))
    allowed = c._allowed(pack) | c._conversation_tables()
    d = c.gateway.call("sql", P.SQL_SYSTEM, f"CONTEXT\n{pack.text}", user, P.SQL_SCHEMA, allowed, pack_fingerprint=pack.fingerprint(), mode=pack.mode, free_text=f"REQUEST: {question}")
    sql = (d.get("sql") or "").strip().rstrip(";")
    c.proposals.append({"order": len(c.proposals), "sql": sql, "findings": [], "unchecked": True})
    return {"sql": sql, "findings": [], "repaired": False, "notes": d.get("notes", ""), "pack": pack}


def _direct_turn(c: EvalConsultation, cfg: SystemConfig, text: str, sim: UserSimulator, case: CaseInput, rec: dict) -> TurnResult:
    res = TurnResult()
    c.gateway.new_turn(cfg.deadline_s)
    c._retrievals, c._turn_refs, c._expanded = 0, None, False
    c._ensure_current(res)
    c.ws.say("user", text)
    c.ws.set_objective(text)

    def go():
        g = _generate_a0(c, text, res) if not cfg.static_checks else c._generate(text, None, [], res)
        if g:
            rec["findings"] = [{"code": f.code, "severity": f.severity, "detail": f.detail[:200]} for f in g["findings"]]
            rec["repaired"] = g["repaired"]
            rec["proposed_sql"] = g["sql"]
            c._submit("lookup", text, None, g, res)
    _guarded(c, res, go)
    res.action = "direct_sql"
    return res


# ------------------------------------------------------------------------------------------------ modes: how an arm is built and how one analyst message is handled
class Mode:
    """An arm as the driver sees it. The E11 systems are `SystemMode`; E15's conversational and history-state comparators are modes defined in consult.py."""
    name: str
    digest: str
    multi_turn: bool
    deadline_s: float

    def build(self, env, timers, state):
        raise NotImplementedError

    def turn(self, c, text, rec, sim, case) -> TurnResult:
        raise NotImplementedError


class SystemMode(Mode):
    def __init__(self, cfg: SystemConfig):
        self.cfg, self.name, self.digest, self.multi_turn, self.deadline_s = cfg, cfg.name, cfg.digest(), cfg.typed, cfg.deadline_s

    def build(self, env, timers, state):
        return new_consultation(env, self.cfg, timers, state)

    def turn(self, c, text, rec, sim, case) -> TurnResult:
        return _direct_turn(c, self.cfg, text, sim, case, rec) if not self.cfg.typed else c.send(text)


# ------------------------------------------------------------------------------------------------ one attempt
def _sha(text: str) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()[:16]


def _publication(env: Env, c: Consultation, run_id: str, case: CaseInput, arm: str, attempt_idx: int, scorer: Scorer | None) -> dict:
    d = c.delivered[run_id]
    rows_digest = hashlib.sha256(json.dumps(d["rows"], default=str, sort_keys=True).encode()).hexdigest()[:16]
    pub = {"run_id": run_id, "sql": d["sql"], "columns": d["columns"], "row_count": len(d["rows"]), "rows_digest": rows_digest, "truncated": d["truncated"],
           "report": {p["name"]: p["status"] for p in d["report"]["properties"]}, "approval_digest": d["provenance"].get("approval_digest")}
    if env.keep_rows and env.results_dir is not None:
        env.results_dir.mkdir(parents=True, exist_ok=True)
        path = env.results_dir / f"{case.case_id}__{arm}__{attempt_idx}__{run_id}.json"
        path.write_text(json.dumps({"columns": d["columns"], "rows": d["rows"], "sql": d["sql"], "report": d["report"]}, default=str))
        pub["rows_file"] = path.name
    if scorer is not None:
        pub["score"] = scorer.score(case.case_id, arm, {"columns": d["columns"], "rows": d["rows"], "sql": d["sql"], "truncated": d["truncated"], "report": d["report"]})
    return pub


def run_attempt(env: Env, system, case: CaseInput, sim: UserSimulator, attempt_idx: int = 0, scorer: Scorer | None = None,
                skip_completed: bool = True) -> Receipt | None:
    """One attempt of one arm on one case. `system` is an E11 system name or config, or a `Mode`. Returns the receipt (also appended to the ledger), or None when it was completed earlier."""
    mode = system if isinstance(system, Mode) else SystemMode(SYSTEMS[system] if isinstance(system, str) else system)
    if skip_completed and env.ledger.completed(case.case_id, mode.name, attempt_idx):
        return None
    timers = Timers()
    env.chat.timers, env.engine.timers = timers, timers
    env.ctx.case_id, env.ctx.arm, env.ctx.attempt_idx, env.ctx.turn = case.case_id, mode.name, attempt_idx, 0
    first_req = len(env.chat.records)
    r = Receipt(case.case_id, mode.name, attempt_idx, mode.digest, env.identity, category=case.category)
    state = env.work / f"state-{case.case_id}-{mode.name}-{attempt_idx}"
    t_setup = time.perf_counter()
    c = mode.build(env, timers, state)
    r.timing["setup_s"] = round(time.perf_counter() - t_setup, 4)
    timers.t0 = time.perf_counter()
    last: TurnResult | None = None
    seen_runs: set = set()
    stmts: dict = {}
    try:
        turn = 0
        text = sim.next_message(c.ws.messages, case, 0)
        while text is not None and turn < 40:
            env.ctx.turn = turn
            rec = {"turn": turn, "text_sha": _sha(text), "text_len": len(text)}
            last = mode.turn(c, text, rec, sim, case)
            rec.update(action=last.action, stop_reason=last.stop_reason, failure=last.failure, model_calls=last.model_calls, retrievals=last.retrievals,
                       elapsed_s=last.elapsed_s, knowledge={k: v for k, v in (last.knowledge or {}).items() if k in ("reuse", "references")})
            if last.run_id and last.run_id not in seen_runs:
                seen_runs.add(last.run_id)
                p = c.pending.get(last.run_id) or {}
                stmts[last.run_id] = {"run_id": last.run_id, "kind": p.get("kind"), "sql": p.get("sql"), "findings": [{"code": f.code, "severity": f.severity, "detail": f.detail[:200]}
                                                                                                                    for f in p.get("findings", [])], "repaired": rec.get("repaired"),
                                      "reuse": (last.knowledge or {}).get("reuse")}
                decision = sim.on_proposal({"run_id": last.run_id, "kind": p.get("kind"), "sql": p.get("sql"), "repaired": rec.get("repaired"),
                                            "advisories": [f.detail for f in p.get("findings", []) if f.severity == "advisory"]}, case)
                rec["approval"] = decision
                if decision == "approve":
                    try:
                        c.approve(last.run_id)
                    except ApprovalError as e:
                        rec["approval_error"] = e.reason
                elif decision == "reject":
                    c.session.reject(last.run_id)
                    c.pending.pop(last.run_id, None)
            r.turns.append(rec)
            if last.failure in ("deadline", "model_unavailable") or not mode.multi_turn:
                break                                           # the direct arms are single requests; a typed conversation ends on an infrastructure failure
            turn += 1
            text = sim.next_message(c.ws.messages, case, turn)
        pubs = [_publication(env, c, rid, case, mode.name, attempt_idx, scorer) for rid in c.delivered]
        r.publications = pubs
        r.outcome = "published" if pubs else ("completed_no_dataset" if (last and classify_stop(last.stop_reason, last.failure) == "ok") else classify_stop(last.stop_reason, last.failure) if last else "harness_error")
    except BudgetExhausted as e:
        r.outcome, r.notes["budget"] = "budget_stopped", str(e)
    except Exception as e:  # noqa: BLE001 - recorded as a harness error, never retried
        r.outcome, r.notes["error"] = "harness_error", f"{type(e).__name__}: {str(e)[:300]}"
    finally:
        r.statements = list(stmts.values()) or [{"run_id": x.run_id, "sql": x.sql, "state": x.state, "reason": x.reason or ((x.error or {}).get("message") if x.error else "")}
                                                  for x in c.session.runs.values()]
        r.requests = env.chat.records[first_req:]
        r.timing.update(timers.summary())
        r.events = c.events[:50]
        r.proposals = c.proposals
        r.notes["gateway"] = c.gateway.summary()
        try:
            r.notes["profiles"] = c.ws.get("evidence")                      # governed profiling results (they create no delivery)
        except Exception:  # noqa: BLE001
            pass
        r.notes["abandoned_requests"] = c.gateway.abandoned
        env.ledger.record_attempt(r.as_dict())
    return r
