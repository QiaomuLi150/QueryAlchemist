"""One consultation: conversation -> grounded options -> plan -> governed SQL (M21 engine, approval, read-only run) -> validated dataset -> guidance.

The Streamlit app and the evaluation harness drive exactly this class. Nothing executes without `approve()`; the model cannot call it.
"""
from __future__ import annotations

import contextlib
import copy
import csv
import functools
import io
import json
import logging
import os
import re
import threading
import time
import zipfile
from pathlib import Path

from ..m21.registry import ARMS
from ..qa import authorization as AUTH
from ..qa.config import QAConfig
from ..qa.engine import Engine, LLMChat, ProbeRefused
from ..qa.session import AWAITING, CLARIFY, DECLINED, FAILED, PUBLISHED, REJECTED, REVISED, ApprovalError, QASession, sha
from . import access as AX
from . import claims
from . import budget as BG
from . import compare
from . import compile as K
from . import consultant as C
from . import context as CX
from . import dataset as D
from . import facts as F
from . import governance as G
from . import intent as I
from . import methodology as M
from . import provenance
from . import questions
from . import requirements as R
from . import routing
from . import sandbox
from . import scope as S
from . import sqlchecks
from . import temporal as T
from . import trace
from . import verify
from . import wording as P
from .discovery import Discovery
from .registry import DeliveryRegistry
from .workspace import Workspace, _core, no_requirements

log = logging.getLogger("nl2sql.consultant")
KEPT = 4                                          # delivered datasets whose rows are kept in memory (the newest); older ones can only be rebuilt
_FILLER = {"the", "dataset", "data", "one", "version", "with", "that", "earlier", "previous", "first", "last", "latest", "table", "give", "back", "restore", "bring", "please",
           "from", "them", "this", "those", "and", "for", "again", "own", "all"}

ARM = "A9C5X"                     # the qualified M21 backend: governed generator + evidence-driven repair
MAX_STEPS = 3                     # M24 (B3): consultant calls per user turn: at most one profile lookup, the action, at most one structural repair
REPAIRS = 1                       # M24 (B3): structural repairs of an invalid plan per turn; then the draft is kept for the analyst to edit
# M24: the consultant's prompt must leave room for its reply in the served window (16,384 tokens; up to 3,000 completion tokens; a 600-token margin).
# At 3.5 characters per token (measured 3.9-4.4 on these prompts with the deployed tokenizer) that is 44,000 characters.
PROMPT_CHARS = 44000
PROMPT_TOKENS = BG.input_budget()                                              # V1.1 / A: model window minus the 3,000-token reply (default_engine's max_tokens); the binding limit of the planning ladder
BUDGET_REFUSAL = ("This conversation holds more than I can keep in view without dropping part of what you have told me or decided, so I have stopped instead of guessing: "
                  "nothing was sent to the model, changed or run. Please start a new consultation and restate the essentials (your objective, exact values and periods, the "
                  "columns you want), or narrow the request.")
# V1.1 / A: the ladder of reductions a planning request goes down, one rung at a time, until it fits (catalogue compact?, history messages kept verbatim, state level).
# Never reduced on any rung: the user's own messages (verbatim), the objective, the current plan, the run status, the open assumptions and unresolved items of the dataset,
# the identity and provenance of every delivery and every plan version. A reduction is always named in the request itself ("omitted to fit").
LADDER = ((False, 14, 0), (True, 14, 0), (True, 14, 1), (True, 14, 2), (True, 8, 2), (True, 8, 3), (True, 4, 3), (True, 4, 4))
WITHHELD = "(not shown: it names data outside your current access)"      # M24-Q: application-written text the principal's scope no longer permits
_NS = {"type": "string", "maxLength": 320}             # bounded so the reply cannot run past the token limit and arrive as broken JSON
GUIDANCE_SYSTEM = """You are a data consultant advising on a dataset that has been extracted and checked. The FACTS, the ASSESSMENT (verified / assumed / unresolved)
and the allowed CHOICES were computed from the data by code and are shown to the user as they are. Your job: choose, among the allowed CHOICES only, what this
user should do next for their OBJECTIVE, and say briefly why.
- methods: 1-3 choices, best first. validation: 1-2 choices. metrics: up to 3 choices. preparation: ids of the 2-6 most important preparation steps, most important first.
- why: one or two plain sentences tied to the objective or to the facts. Do not repeat numbers. Never say a column is a strong or the best predictor or that
  anything causes or drives the outcome: nothing here has been modelled or tested.
- next_steps: 1-4 concrete analytical steps after preparation (what to compare, fit or check with the business).
- headline: one or two sentences, the most important thing to know or do with this dataset. If any check FAILED, say first that the dataset needs fixing.
- UNPLANNED COLUMNS, when listed, are in the result but were never defined, approved or checked, and every fact and choice above leaves them out. Never name them, recommend them as features or build a step on them."""


def guidance_schema(opts: dict) -> dict:
    item = lambda choices: {"type": "object", "additionalProperties": False, "required": ["choice", "why"],
                            "properties": {"choice": {"type": "string", "enum": choices}, "why": _NS}}
    props: dict = {"headline": _NS, "methods": {"type": "array", "minItems": 1, "maxItems": 3, "items": item(opts["methods"])},
                   "validation": {"type": "array", "minItems": 1, "maxItems": 2, "items": item(opts["validation"])},
                   "next_steps": {"type": "array", "minItems": 1, "maxItems": 4, "items": _NS}}
    if opts["metrics"]:
        props["metrics"] = {"type": "array", "minItems": 0, "maxItems": 3, "items": item(opts["metrics"])}
    if opts["preparation"]:
        props["preparation"] = {"type": "array", "minItems": 0, "maxItems": 6, "items": {"type": "string", "enum": [p["id"] for p in opts["preparation"]]}}
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(props)}


class RequireSQL:
    """The M21 governed generator's output schema does not list `sql` as required. On long extraction specifications the model closes the JSON
    object without it ("no sql"). This adapter adds `sql` to the required keys of that one schema (it stays nullable, so ASK and DECLINE are unchanged).
    The frozen arm code is not modified."""

    def __init__(self, chat):
        self.chat = chat

    @property
    def last_usage(self):
        return getattr(self.chat, "last_usage", None)

    def __call__(self, messages, schema=None):
        props = (schema or {}).get("properties", {})
        if "disposition" in props and "sql" in props and "sql" not in schema.get("required", []):
            schema = {**schema, "required": [*schema.get("required", []), "sql"]}
        return self.chat(messages, schema)


def default_engine(dsn: str, chat=None, **overrides) -> Engine:
    env = {"QA_ARM": ARM, "QA_ARM_REGISTRY": "m21", "QA_ROW_CAP": "100000", "QA_STATEMENT_TIMEOUT_MS": "60000", "QA_PROBE_TIMEOUT_MS": "30000", **overrides}
    return Engine(dsn, RequireSQL(chat or LLMChat(max_tokens=3000)), ARM, registry=ARMS, config=QAConfig.from_env(env))


def serialized(method=None, *, strict: bool = False):
    """One step of a consultation at a time. A user can type while a turn is still running; without this the slower turn
    finishes last and overwrites the newer one.

    M24-Q-R1: every step is also an authorized step (Consultation._step): the authorization context is read fresh before the step looks at the workspace. A step that
    finds it changed does not act on the earlier state and returns the access notice; one that cannot read it does nothing. `strict` steps (the export) raise
    access.AccessChanged / AccessUnavailable instead of returning a notice. A step called from inside another step of the same consultation is already authorized."""
    if method is None:
        return functools.partial(serialized, strict=strict)

    @functools.wraps(method)
    def locked(self, *a, **kw):
        with self._lock:
            step = AX.current()
            if step is not None and step.owner is self:
                return method(self, *a, **kw)
            return self._step(lambda: method(self, *a, **kw), strict)
    return locked


class OperatorsUnavailable(Exception):
    """The reviewed operators could not produce an approvable statement for this plan, and the user has not asked for the experimental model-written SQL.
    Nothing is proposed; `reasons` say why (M23-R1, correcting M23-Q3)."""

    def __init__(self, reasons: list[str]):
        self.reasons = reasons
        super().__init__("; ".join(reasons))


class ValidationFailed(Exception):
    """A result failed a material check (population, grain, structure, values, SQL logic, completeness of a non-preview): it never becomes a delivered dataset."""

    def __init__(self, validation: dict):
        open_ = set(validation.get("unestablished", []))
        self.reasons = [f"{c['id']}{' (could not be established)' if c['status'] != 'fail' else ''}: {c['detail'][:160]}" for c in validation["checks"] if c["status"] == "fail" or c["id"] in open_]
        super().__init__("; ".join(self.reasons))


class Consultation:
    def __init__(self, engine: Engine, *, principal: str = "demo_user", workspace: Workspace | None = None, state_dir: str | Path | None = None,
                 chat=None, ttl_seconds: float = 600, audit_dir: str | Path | None = None, operators: bool | None = None):
        """`operators`: compute plans the reviewed operators cover with them (no model-written SQL). Default on (QA_REVIEWED_OPERATORS=0 turns it off: every plan
        then goes to the governed model-written SQL path, as in M22.3)."""
        self.operators = (os.environ.get("QA_REVIEWED_OPERATORS", "1") != "0") if operators is None else bool(operators)
        self.engine = engine
        self._lock = threading.RLock()
        engine.chat = AX.gated(engine.chat)        # M24-Q-R1: the governed SQL generator, its review and clarifications reach the model only inside an authorized step
        self.chat = AX.gated(chat) if chat else engine.chat
        try:                                       # V1.1 / B: a consultation that cannot read its access context is not opened (the same refusal as a step), not an unhandled driver error
            self._role = AX.login_role(engine.dsn)     # the PostgreSQL login this consultation reads as (part of its authorization context)
            self.disc = Discovery(engine)
        except Exception as e:  # noqa: BLE001  - fail closed
            log.warning("consultation not opened, authorization context unavailable: %s", type(e).__name__)
            raise AX.AccessUnavailable(f"the data access could not be read: {type(e).__name__}") from e
        self.ws = workspace or Workspace()
        self.state_dir = Path(state_dir) if state_dir else None
        self.qa = QASession(engine, principal=principal, ttl_seconds=ttl_seconds, review_reads="scoped")
        if audit_dir:
            Path(audit_dir).mkdir(parents=True, exist_ok=True)
            self.qa.audit_path = Path(audit_dir) / f"{self.qa.session_id}.jsonl"
        self.usage = {"consultant_calls": 0, "consultant_prompt_tokens": 0, "consultant_completion_tokens": 0}
        self.trace: list[dict] = []
        self.error: str = ""                       # last retryable failure
        self._retry = None
        self.screened: list[dict] = []             # model sentences removed by the claim screen
        self.component_log: list[dict] = []        # per step: which architecture components ran (when nl2sql.consultant.trace is installed)
        self.registry = DeliveryRegistry(self.ws)  # the one source of truth for delivered datasets: identity, retention (the newest KEPT), restorable artifacts, sandbox images
        self._asked = False                        # the last turn was a clarifying question
        self.blocks: list[dict] = []               # every time SQL was withheld because mandatory requirements were open
        self.timings: list[dict] = []              # seconds per stage of each approval (also logged)
        self.last_withheld: dict = {}              # diagnostics of the last withheld result: check ids, statuses and details only, never rows
        self.context_log: list[dict] = []          # V1.1 / A: every planning request built: its rung, size in tokens and characters, what was reduced, whether it was refused
        self.context_trims: list[dict] = []        # M24: prompts built compactly to leave room for the reply (PROMPT_CHARS)
        self.access_resets: list[dict] = []        # M24-Q-R1: when and why the workspace was replaced (cause and time only, never its contents)
        self._authorize()                          # a new workspace is bound now; a given one is used only under the binding it carries (else a fresh one)

    @property
    def _kept(self) -> dict:
        return self.registry.kept

    @property
    def _tables(self) -> dict:
        return self.registry.images

    # ------------------------------------------------------------------ model
    def _model(self, messages: list, schema: dict, purpose: str) -> str:
        self.usage["consultant_calls"] += 1
        t0, ok = time.perf_counter(), False
        try:
            out = self.chat(messages, schema)
            ok = True
            return out
        finally:
            u = getattr(self.chat, "last_usage", None) or {}
            self.usage["consultant_prompt_tokens"] += u.get("prompt_tokens", 0)
            self.usage["consultant_completion_tokens"] += u.get("completion_tokens", 0)
            self.trace.append({"purpose": purpose, **u, "ms": round((time.perf_counter() - t0) * 1000), "ok": ok})

    def total_calls(self) -> int:
        return self.usage["consultant_calls"] + self.qa.usage["chat_calls"]

    def total_tokens(self) -> tuple[int, int]:
        return (self.usage["consultant_prompt_tokens"] + self.qa.usage["prompt_tokens"],
                self.usage["consultant_completion_tokens"] + self.qa.usage["completion_tokens"])

    def _save(self):
        if self.state_dir:
            self.ws.save(self.state_dir)

    # ------------------------------------------------------------------ authorization context (M24-Q-R1)
    def _authorize(self) -> AX.Step:
        """The preflight of every step. Reads the authorization context fresh (principal, PostgreSQL login, and the fingerprint of the catalog that login may read,
        from the live catalog) and compares it with the binding of the workspace. Under any other binding the workspace is replaced (_rebind) before anything is
        read from it: application-derived state never crosses authorization contexts, whether it is in memory, in the registry or restored from disk.
        Raises access.AccessUnavailable when the context cannot be read."""
        try:
            self.disc.sync()
            current = {"principal": self.qa.principal, "role": self._role, "access": self.disc.fingerprint}
        except Exception as e:  # noqa: BLE001  - fail closed: no context, no step
            log.warning("authorization context unavailable: %s", type(e).__name__)
            raise AX.AccessUnavailable(f"the data access could not be read: {type(e).__name__}") from e
        bound, reset = self.ws.binding, None
        if bound != current:
            if bound is None and self.ws.pristine():
                self.ws.binding = current
            else:
                same = bool(bound) and (bound.get("principal"), bound.get("role")) == (current["principal"], current["role"])
                reset = "access" if same else "principal"
                self._rebind(current, carry=same, cause=reset)
        return AX.Step(self, current, reset)

    def _rebind(self, binding: dict, carry: bool, cause: str) -> None:
        """Start a fresh workspace bound to `binding`. Nothing application-derived is carried over: conversation replies, options, plans and their history,
        requirement-checker state, drafts, guidance, profiles and facts, side answers, delivered datasets and their rows, sandbox images, verification
        evidence, withheld-result diagnostics and the retry. Pending approvals and clarifications are invalidated. Under the SAME principal and login only
        the text the user typed is carried (the conversation policy: what the user wrote is theirs); a different principal or login carries nothing.
        The earlier workspace file, if saved, is left as it is: it carries its own binding and is never opened under another."""
        old = self.ws
        for run in self.qa.runs.values():
            if run.state in (AWAITING, CLARIFY):
                self.qa._invalidate(run, "authorization_changed")
        ws = Workspace(binding=binding)
        if carry:
            for i in old.typed:
                m = old.messages[i] if 0 <= i < len(old.messages) else None
                text = (m.get("said") if "said" in m else m["text"]) if m and m["role"] == "user" else ""
                if text:
                    ws.typed.append(len(ws.messages))
                    ws.say("user", text)
        ws.say("assistant", AX.ACCESS_CHANGED)
        self.ws, self.registry = ws, DeliveryRegistry(ws)
        self.disc.evidence, self.disc._profiles = [], {}
        self.screened, self.blocks, self.last_withheld = [], [], {}
        self.error, self._retry, self._asked, self._last_draft = "", None, False, None
        self.access_resets.append({"cause": cause, "at": round(time.time(), 1)})
        log.info("authorization context changed (%s): started a fresh workspace", cause)
        self._save()

    def _step(self, call, strict: bool = False):
        """Run one step under a fresh authorization (see `serialized`)."""
        try:
            step = self._authorize()
        except AX.AccessUnavailable:
            if strict:
                raise
            return {"action": "access_unavailable", "message": AX.ACCESS_UNAVAILABLE}
        if step.reset:
            if strict:
                raise AX.AccessChanged(AX.ACCESS_CHANGED)
            return {"action": "access_changed", "message": AX.ACCESS_CHANGED}
        token = AX._STEP.set(step)
        try:
            out = call()
        except (AX.AccessChanged, AX.AccessUnavailable) as e:
            step.stopped = step.stopped or e
        finally:
            AX._STEP.reset(token)
        if step.stopped is None:
            return out
        # the gate stopped a model request during the step (a lower layer may have absorbed the exception): nothing the step produced is trusted; the context is read again
        try:
            again = self._authorize()
        except AX.AccessUnavailable:
            again = None
        changed = again is not None and again.reset is not None
        if strict:
            raise AX.AccessChanged(AX.ACCESS_CHANGED) if changed else AX.AccessUnavailable(AX.ACCESS_UNAVAILABLE)
        return {"action": "access_changed", "message": AX.ACCESS_CHANGED} if changed else {"action": "access_unavailable", "message": AX.ACCESS_UNAVAILABLE}

    def authorize(self) -> dict:
        """The application calls this before it draws anything from the workspace: {"action": "authorized" | "access_changed" | "access_unavailable"}."""
        with self._lock:
            try:
                step = self._authorize()
            except AX.AccessUnavailable:
                return {"action": "access_unavailable", "message": AX.ACCESS_UNAVAILABLE}
            return {"action": "access_changed", "message": AX.ACCESS_CHANGED} if step.reset else {"action": "authorized"}

    @contextlib.contextmanager
    def authorized(self):
        """An authorized step for code that drives the query engine of this consultation directly (harnesses). Raises AccessChanged / AccessUnavailable."""
        with self._lock:
            active = AX.current()
            if active is not None and active.owner is self:
                yield active
                return
            step = self._authorize()
            if step.reset:
                raise AX.AccessChanged(AX.ACCESS_CHANGED)
            token = AX._STEP.set(step)
            try:
                yield step
            finally:
                AX._STEP.reset(token)

    # ------------------------------------------------------------------ prompt
    def _state_text(self, level: int = 0, focus: str = "") -> str:
        """The workspace as the planner sees it. `level` (V1.1 / A) 0: complete (as V1); 1: the profile reduced to the skew of each numeric column (every other
        figure of it is among the computed facts); 2: passing checks without their detail, the verified items counted (assumed and unresolved items stay in
        full); 3: delivered datasets without their column lists, plan versions older than the newest three without their description (their identity stays);
        4: of the computed facts only the 20 sharing most words with `focus` (the new message and the objective), the rest named as omitted. Facts are derived from the dataset,
        never requirements; every fact shown keeps its immutable id."""
        ws = self.ws
        out = [f"OBJECTIVE: {ws.objective or '(not stated yet)'}"]
        if ws.options and ws.get("recommendations") is not None:
            out.append("OPTIONS YOU OFFERED:")
            out += [f"{i + 1}. {o['title']} [{o['approach_type']}, {o['feasibility']}] columns: {', '.join(o['columns'])}" + (" <- SELECTED by the user" if ws.selected == i else "")
                    for i, o in enumerate(ws.options)]
        if ws.plan:
            out.append("CURRENT PLAN (confirmed requirements; keep unless the user changes them):\n" + json.dumps({k: v for k, v in I.model_view(ws.plan).items() if k != "population_count"}))
            if ws.plan.get("population_count") is not None:
                out.append(f"Population size: {ws.plan['population_count']} (counted after approval)")
        run = self.run()
        if run:
            out.append(f"SQL STATUS: {run.state}")
        if ws.answers:
            out.append("QUESTIONS ALREADY ANSWERED:")
            out += [f"- [{a['scope']}] {a['question'][:200]}" for a in ws.answers[-4:]]
        ds = ws.get("dataset")
        if ds:
            v = ws.get("validation") or {}
            unplanned = self._unplanned()
            out.append(f"EXTRACTED DATASET: {ds['n_rows']} rows; columns: {', '.join(c for c in ds['columns'] if c not in unplanned)}")
            if unplanned:
                out.append(f"UNPLANNED COLUMNS (in the result but not in the plan; nobody defined, approved or checked them; never recommend them or quote numbers for them): {', '.join(unplanned)}")
            out.append("CHECKS: " + "; ".join(f"{c['id']}={c['status']}" + ("" if level >= 2 and c["status"] == "pass" else f" ({c['detail']})") for c in v.get("checks", [])))
            meth = v.get("methodology") or {}
            if meth:
                out.append("WHAT THIS DATASET RESTS ON (computed; answer questions about leakage, timing and trust from this, never more certainly):")
                for k in ("verified", "assumed", "unresolved"):
                    if k == "verified" and level >= 2 and meth.get(k):
                        out.append(f"- verified: {len(meth[k])} items (omitted to fit the request)")
                    else:
                        out += [f"- {k}: {x}" for x in meth.get(k, [])]
            g = ws.get("guidance")
            if g and g.get("facts"):
                out.append("FACTS (computed from the dataset; cite these numbers):")
                out += [f"- {f['text']}" for f in g["facts"]]
            prof = ds.get("profile")
            if prof and level >= 1:
                skew = [f"{c['column']}={c['skew']}" for c in M.planned_only(prof, unplanned).get("columns", []) if c.get("skew") is not None]
                out.append("PROFILE (reduced to fit the request; only the skew of each numeric column is kept): " + ("; ".join(skew) if skew else "no numeric column"))
            elif prof:
                out.append("PROFILE: " + json.dumps(M.planned_only(prof, unplanned), default=str)[:3000])
            cat = F.catalog(self._facts())
            omitted = 0
            if cat and level >= 4 and len(cat) > 20:
                want = set(re.findall(r"[a-z_]{4,}", focus.lower()))
                keep = sorted(sorted(range(len(cat)), key=lambda i: (-len(want & set(re.findall(r"[a-z_]{4,}", F.text(cat[i], with_identity=False).lower()))), i))[:20])
                omitted, cat = len(cat) - 20, [cat[i] for i in keep]
            if cat:
                out.append("COMPUTED FACTS OF THE DATASET ON SCREEN (to show one, write its id in double brackets, e.g. [[" + cat[0].id + "]]: the system shows the fact with its group, "
                           "metric, numerator and denominator and DROPS the sentence you wrote it in, so put it alone. Anything you write about the data yourself, with a number or a "
                           "column, a group or the outcome in it, is not shown):\n" + "\n".join(f"- {f.id}: {F.text(f, with_identity=False)}" for f in cat)
                           + (f"\n({omitted} further computed facts are not listed in this request, to fit it)" if omitted else ""))
        stale = [f"{n} ({a['reason']})" for n, a in ws.artifacts.items() if a["status"] == "stale"]
        if stale:
            out.append("OUT OF DATE: " + "; ".join(stale))
        if ws.deliveries:
            cur = self._current_delivery()
            out.append("DELIVERED DATASETS (each was extracted under an approval and shown to the user; action restore brings one back, nothing is run):")
            for d in ws.deliveries:
                out.append(f"- {d['id']}: {d['title']} | {d['n_rows']:,} rows{'' if level >= 3 else ' | columns: ' + ', '.join(d['columns'][:8]) + (', ...' if len(d['columns']) > 8 else '')}"
                           + (" [CURRENT]" if cur and cur["id"] == d["id"] else "") + ("" if self.registry.retained(d) else " [not kept in memory: it would have to be rebuilt and approved again]")
                           + ("" if d["checks_ok"] else " [it failed its checks]"))
        versions = self._plan_versions()
        if versions:
            out.append("PLAN VERSIONS (earlier PLANS, whether or not they were ever extracted; use revert only to go back to a plan, never to get a dataset back):")
            newest = sorted(versions)[-3:]
            out += [f"- version {v}: " + (C.describe_plan(p, self.disc) if level < 3 or v in newest else "(description omitted to fit the request; going back to it shows it)")
                    + (" [its dataset is still available]" if self.plan_delivery(p) else "") for v, p in versions.items()]
        sc, known = self.disc.scope(), self._known_ids()             # M24-Q: an entry naming data outside the principal's current scope is not sent
        return "\n".join(x if CX.permits(sc, x, strict=False, known=known) else WITHHELD for x in out)

    def _known_ids(self) -> frozenset:
        """Data identifiers this conversation has named structurally (its plans, options) or any catalog of this consultation has held: what an
        application-written text must not name once the principal can no longer read it (a revocation, a workspace restored under another grant)."""
        out = set(self.disc.seen)
        for p in [self.ws.plan] + [h.get("plan") for h in self.ws.history]:
            if not p:
                continue
            out |= {p.get("unit_table") or "", p.get("target") or ""}
            for c in p.get("columns", []):
                out |= set(c.get("sources") or []) | {f.get("column", "") for f in c.get("filters") or []}
        for o in self.ws.options:
            out |= set(o.get("columns") or [])
        return frozenset(x for x in out if isinstance(x, str) and "." in x)

    def _plan_versions(self) -> dict[int, dict]:
        """Earlier plans (latest version of each distinct plan), excluding the current one."""
        cur = _core(self.ws.plan) if self.ws.plan else None
        out: dict[int, dict] = {}
        seen = {cur}
        for h in reversed(self.ws.history):
            p = h.get("plan")
            if p and _core(p) not in seen:
                seen.add(_core(p))
                out[h["version"]] = p
        return dict(sorted(out.items()))

    def plan_delivery(self, plan: dict) -> dict | None:
        """The delivery that going back to this plan brings back: the newest one made for it that can still be brought back exactly (None: it would have to be
        built and approved again). Derived from the register on every call; no copy of any rows is kept per plan."""
        return next((d for d in self.registry.for_plan(plan) if not d.get("preview") and not self._unavailable(d)), None)

    def _remember_dataset(self):
        self.registry.remember_guidance(self._current_delivery(), self.ws.get("guidance"))

    def _allowed_actions(self) -> list[str]:
        a = ["recommend", "plan", "ask", "question", "reply", "profile", "guide"]
        if self.ws.plan:
            a += ["revise", "extract"]
        if self._plan_versions():
            a += ["revert"]
        if self.ws.deliveries:
            a += ["restore"]
        return a

    def _messages(self, text: str) -> list:
        """The planning request. V1.1 / A: it must fit the input budget in TOKENS (PROMPT_TOKENS; budget.py) and, where the ladder can, V1's 44,000 characters. The
        request is built down the LADDER (compact catalogue, fewer verbatim assistant messages, a reduced state) until it fits; the first rung is V1's full request.
        What the user typed is never shortened (V1 cut each message to 600 characters, earlier ones to 400); the assistant's own earlier replies are cut to 350 characters
        as before. If even the last rung does not fit the token budget, nothing is sent: ContextBudgetExceeded (the step reports it; completions and refusals are counted
        apart in `context_log`). Every request records its rung, size and what was reduced."""
        sc, known = self.disc.scope(), self._known_ids()
        system = C.system_prompt(sc)                                  # M24-Q: examples naming data outside the scope are neutral
        said = lambda m: m["text"] if m["role"] == "user" or CX.permits(sc, m["text"], strict=False, known=known) else WITHHELD   # what the user wrote is never filtered
        named = self.disc.value_matches(text)
        matches = "\n\nWORDS IN THE NEW MESSAGE THAT ARE STORED VALUES\n" + "\n".join(named) if named else ""
        states, catalogs, cat_w, state_w = {}, {}, {}, {}
        prior = self.ws.messages[:-1]
        exact = BG.exact_available()
        values = f"VALUES (exact stored values)\n{self.disc.values_text()}{matches}"
        w_fixed = BG.weighted(values) + BG.weighted(text) + BG.weighted("CATALOG\n\n\nWORKSPACE\n\n\nCONVERSATION SO FAR\n\n\nUSER NOW SAYS\n")   # parts that do not change from rung to rung
        w_sys = BG.weighted(system)
        for rung, (compact, keep, level) in enumerate(LADDER):
            if level not in states:
                states[level] = self._state_text(level, f"{text} {self.ws.objective or ''}")
                state_w[level] = BG.weighted(states[level])
            if compact not in catalogs:
                catalogs[compact] = self.disc.catalog_text(self.ws.objective or text, compact=compact)
                cat_w[compact] = BG.weighted(catalogs[compact])
            window = prior[-keep:]
            earlier = [m["text"] for m in prior[:-keep] if m["role"] == "user"]
            history = "\n".join(f"{m['role'].upper()}: {said(m) if m['role'] == 'user' else said(m)[:350]}" for m in window)
            if earlier:
                history = "EARLIER USER MESSAGES (oldest first):\n" + "\n".join(f"- {t}" for t in earlier) + "\n...\n" + history
            hist = history or "(none)"
            chars = len(system) + len(catalogs[compact]) + len(values) + len(states[level]) + len(hist) + len(text) + 60      # + the section labels and breaks of the template below
            if exact:                                                  # the real count needs the assembled request
                ctx = self._assemble(catalogs[compact], values, states[level], hist, text)
                tokens, mode = BG.count([system, ctx])
            else:                                                      # additive estimate: each large part is measured once, not once per rung
                tokens, mode = BG.total([w_sys, w_fixed, cat_w[compact], state_w[level], BG.weighted(hist)], 2), "estimate"
            if tokens <= PROMPT_TOKENS and chars <= PROMPT_CHARS:
                break
        ctx = self._assemble(catalogs[compact], values, states[level], hist, text) if tokens <= PROMPT_TOKENS else ""
        chars = len(system) + len(ctx) if ctx else chars
        fits = tokens <= PROMPT_TOKENS
        entry = {"rung": rung, "tokens": tokens, "count": mode, "chars": chars, "compact": compact, "history_kept": keep, "state_level": level, "refused": not fits,
                 "over_chars": chars > PROMPT_CHARS}
        self.context_log.append(entry)
        if not fits:
            raise BG.ContextBudgetExceeded(f"{tokens} tokens at the most compact form, budget {PROMPT_TOKENS}")
        if compact:
            self.context_trims.append({"history_kept": keep, "chars": chars})
        return [{"role": "system", "content": system}, {"role": "user", "content": ctx}]

    @staticmethod
    def _assemble(catalog: str, values: str, state: str, history: str, text: str) -> str:
        return f"CATALOG\n{catalog}\n\n{values}\n\nWORKSPACE\n{state}\n\nCONVERSATION SO FAR\n{history}\n\nUSER NOW SAYS\n{text}"

    def _within(self, messages: list) -> list:
        """V1.1 / A: a request grown inside one turn (profile results, a correction round) is held to the same token budget; over it, the turn stops (nothing is sent)."""
        tokens, mode = BG.count_messages(messages)
        self.context_log.append({"followup": True, "tokens": tokens, "count": mode, "refused": tokens > PROMPT_TOKENS})
        if tokens > PROMPT_TOKENS:
            raise BG.ContextBudgetExceeded(f"{tokens} tokens after the follow-up, budget {PROMPT_TOKENS}")
        return messages

    def _known_column(self, name: str) -> str:
        """A catalog column identifier the model named ("schema.table.column", or a bare column name known to the catalog), else ""."""
        name = (name or "").strip()
        table, _, col = name.rpartition(".")
        if table and table in self.disc.tables:
            return name if col in self.disc.columns(table) else ""
        return name if not table and name in self._column_names() else ""

    def _reply(self, d: dict) -> None:
        """The model SELECTS; it does not write. Facts it names are rendered by code (with their delivery, denominator and completeness); topics it names are answered by the
        deterministic guide; pairs of catalog columns it proposes become untested hypotheses by a fixed template. Anything else it says is not shown: one limitation statement."""
        ws = self.ws
        ids = list(dict.fromkeys(d.get("facts") or []))
        topics = [t for t in dict.fromkeys(d.get("topics") or []) if t in M.TOPICS]
        pairs = [(a, b) for a, b in ((self._known_column(x.get("a", "")), self._known_column(x.get("b", ""))) for x in (d.get("to_test") or [])[:4]) if a and b and a != b]
        shown = False
        approaches = [x for x in dict.fromkeys(d.get("compare") or []) if x in compare.APPROACHES]
        if len(approaches) >= 2:
            ws.say("assistant", compare.render(approaches, self.disc.has("hc.application.target")), kind="proposal")
            shown = True
        if ids:
            found = [f for f in (self._resolve_fact(i) for i in ids) if f is not None]
            ws.say("assistant", ("**Computed from your data:**\n" + "\n".join(f"- {F.text(f)}" for f in found) +
                                 ("\n\n_Some of the figures named are not available: they belong to a delivery that can no longer be brought back._" if len(found) < len(ids) else ""))
                   if found else "None of those figures is available: they belong to a delivery that can no longer be brought back, or do not exist.")
            shown = True
        if topics:
            self._guide(topics, "")
            shown = True
        if pairs:
            ws.say("assistant", claims.hypotheses(pairs), kind="hypothesis")
            shown = True
        if not shown:
            ws.say("assistant", claims.LIMITATION, kind="limitation")

    def _delivery_facts(self, d: dict, current: bool) -> list:
        """The facts of one delivery: only if the registry still holds it and its checks passed, and never for an output that was not in the plan."""
        kept = self.registry.artifacts(d)
        if not kept:
            return []
        ds, v, plan = kept["dataset"], kept["validation"], (kept["sql"] or {}).get("plan")
        return F.from_dataset(ds, plan, d["id"], current, v, exclude=self._unplanned(ds, plan, v))

    def _facts(self) -> list:
        """The computed facts of the dataset on screen."""
        cd = self._current_delivery()
        return self._delivery_facts(cd, True) if cd else []

    def _resolve_fact(self, fact_id: str):
        """The fact an immutable id names, or None: the delivery must still be retained, unchanged, and authorized (access and schema as when it was delivered)."""
        m = re.fullmatch(r"(D\d+)\.F\d+", fact_id)
        d = self.registry.get(m.group(1)) if m else None
        if d is None or self._unavailable(d):
            return None
        cd = self._current_delivery()
        return next((f for f in self._delivery_facts(d, bool(cd and cd["id"] == d["id"])) if f.id == fact_id), None)

    def _column_names(self) -> set:
        return {c["name"] for t in self.engine.tables for c in t["columns"]} | ({c["name"] for c in self.ws.plan["columns"]} if self.ws.plan else set())

    # ------------------------------------------------------------------ a user turn
    @serialized
    def send(self, text: str, said: str | None = None) -> dict:
        """Process one user message. `said` = the part the user actually typed, when the app composed the message from a click. Returns {"action": ...}. Model failures are reported and can be retried with retry().
        While the query engine is waiting for a clarification, the message answers it."""
        text = text.strip()
        run = self.pending()
        if run and run.state == CLARIFY and (routing.restore_which(text) or routing.advice_topics(text)):
            self.qa._invalidate(run, "superseded_by_new_request", REJECTED)      # M23: a new request (bring a dataset back, a methodology question) is not an answer to it
            self.ws.decide("consultant", "set aside the query engine's clarifying question: the new message is a different request")
        elif run and run.state == CLARIFY:
            return self.clarify(text)
        self.ws.typed.append(len(self.ws.messages))         # M24-Q-R1: the user's own words (the `said` part when the application composed the message)
        self.ws.say("user", text)
        if said is not None:
            self.ws.messages[-1]["said"] = said
        before = trace.snapshot() if trace._INSTALLED else None
        out = self._guarded(lambda: self._turn(text))
        if before is not None:
            self.component_log.append({"step": "message", "action": out.get("action"), "components": trace.delta(before)})
        return out

    @serialized
    def retry(self) -> dict:
        if not self._retry:
            return {"action": "nothing_to_retry"}
        return self._guarded(self._retry)

    def _guarded(self, step) -> dict:
        self.error, self._retry = "", None
        try:
            out = step()
        except (AX.AccessChanged, AX.AccessUnavailable):
            raise                                            # M24-Q-R1: not a retryable failure; the step is stopped and re-authorized (_step)
        except BG.ContextBudgetExceeded as e:                # V1.1 / A: not retryable and not an outage: the essential state does not fit; nothing was sent
            log.warning("planning request refused: %s", e)
            self.ws.say("assistant", BUDGET_REFUSAL)
            self._save()
            return {"action": "context_budget_exceeded", "message": BUDGET_REFUSAL}
        except Exception as e:  # noqa: BLE001  - an outage or a bad model reply must never lose the consultation
            log.warning("turn failed: %s: %s", type(e).__name__, str(e)[:300])
            self.error = f"{type(e).__name__}: {str(e)[:200]}"
            self._retry = step
            self.ws.say("assistant", "I could not complete that step (the model or database did not respond properly). Nothing was changed or executed; you can retry.")
            out = {"action": "failed", "error": self.error}
        self._save()
        return out

    # ------------------------------------------------------------------ V1.2 (C): structured decisions the model does not make
    def _gov(self) -> dict:
        return self.ws.requirements.setdefault("gov", {"asked": [], "gaps": [], "intent_version": 0})

    @serialized
    def pending_revisions(self) -> list[dict]:
        """V1.2.1 (D-2): what the user must decide before a typed period edit supersedes their earlier requirement, for the interface: the original words, the proposed value, the
        scope and the consequence. Read-only; confirming is `confirm_revision` (a user act the model has no action for)."""
        out = []
        for r in self.ws.requirements.get("items", []):
            for v in r.get("revisions") or []:
                if v["status"] == "proposed":
                    old = "; ".join(f"{b.get('value')} days" for b in v.get("original_binds") or []) or "as written"
                    out.append({"id": v["id"], "column": v["column"], "original_requirement": v["quote"], "original_value": old, "proposed_value": v["revised"],
                                "scope": f"only the period of `{v['column']}` in this requirement; every other requirement and column keeps what you wrote",
                                "consequence": "queries already written or approved for this plan become unusable; after you confirm, ask for the query again and approve that one",
                                "proposed_by": v["proposed_by"]})
        return out

    @serialized
    def reject_revision(self, revision_id: str | None = None) -> dict:
        """V1.2.1 (D-2): the user keeps what they wrote: the proposal is void (history kept) and the requirement stays in force; the plan must be changed back to satisfy it."""
        def step():
            n = 0
            for r in self.ws.requirements["items"]:
                for v in r.get("revisions") or []:
                    if v["status"] == "proposed" and revision_id in (None, v["id"]):
                        v["status"] = "void"
                        n += 1
            if n:
                self.ws.decide("user", f"declined {n} proposed revision(s): the original requirement stays")
                self.ws.say("assistant", "Kept what you wrote. The proposed revision is discarded (recorded); change the plan back to what you asked for, or confirm a revision to replace it.")
            return {"action": "revision_declined" if n else "nothing_to_confirm"}
        return self._guarded(step)

    def _governance_gate(self, text: str) -> dict | None:
        """Before any model request, no model call: (1) open clarifications are resolved only by a GROUNDED answer (a definition, a bound, an explicit grouping or the choice of an
        offered reading); anything else leaves them open and they are asked again before anything is built; (2) a request the catalog's facts say the data cannot support is answered
        with a typed capability decision quoting the user's words (once per statement: a repeat is the user insisting); (3) a term that decides the outcome, period, a measure or
        the unit of a row, undefined, is asked about with grounded choices. None depends on how a model labelled the analysis."""
        ws, g = self.ws, self._gov()
        open_ = g.setdefault("open", [])
        for o in [o for o in open_ if G.resolves(o, text, self.disc)]:
            open_.remove(o)
            g.setdefault("settled", []).append(o["slot"])
            ws.decide("user", f"settled {o['slot']} with a grounded answer: “{text[:120]}”")
        if open_ and G._DROP.search(text):
            ws.decide("user", "withdrew the open clarification(s): " + ", ".join(o["slot"] for o in open_))
            g["settled"] = g.get("settled", []) + [o["slot"] for o in open_]
            open_.clear()
            return None
        gaps = [x for x in G.capability_gaps(text, self.disc) if x["quote"].lower() not in g["gaps"]]
        if gaps:
            g["gaps"] += [x["quote"].lower() for x in gaps]
            ws.say("assistant", G.render_gap(gaps), kind="limitation")
            ws.decide("consultant", "capability gap: " + "; ".join(f"{x['capability']} (“{x['quote']}”)" for x in gaps)[:240])
            return {"action": "capability_gap", "gaps": gaps}
        known = {o["slot"] for o in open_}
        for a in G.ambiguities(text, self.disc, g.get("settled", [])):
            if a["slot"] not in known:
                open_.append(a)
                g["asked"].append(a["slot"])
                ws.decide("consultant", f"material ambiguity: {a['slot']} (“{a['quote']}”); asked, nothing assumed or built")
        if open_ and not (G._QUESTION.match(text) and not G._COMPUTE.match(text)):
            a = open_[0]
            again = a["slot"] in known
            self._asked = True
            ws.say("assistant", G.render_ambiguity(a, claims.ASK[a["about"]], again=again), kind="question")
            return {"action": "ask", "decision": "material_ambiguity", "slot": a["slot"], "about": a["about"], "choices": a["choices"], "reasked": again}
        return None

    _in_model_turn = False

    def _turn(self, text: str) -> dict:
        if (gate := self._governance_gate(text)) is not None:
            return gate
        self._in_model_turn = True
        try:
            return self._turn_model(text)
        finally:
            self._in_model_turn = False

    def _turn_model(self, text: str) -> dict:
        messages = self._messages(text)
        allowed = self._allowed_actions()
        if self._asked:                                    # never two questions in a row: take the sensible default and say so
            allowed = [a for a in allowed if a != "ask"]
        self._asked = False
        corrections = 0
        self._last_draft = None
        for step in range(MAX_STEPS):
            if step == MAX_STEPS - 1:
                allowed = [a for a in allowed if a != "profile"]
            raw = self._model(messages, C.schema_for(allowed, list(self._plan_versions()), bool(self.ws.get("dataset")), [d["id"] for d in self.ws.deliveries], catalog=C.catalog_defs(self.disc)), "consultant")
            d = C.parse(raw)
            if d["action"] == "profile":
                results = [self.disc.profile(c) for c in d["columns"]]
                messages = self._within(messages + [{"role": "assistant", "content": raw}, {"role": "user", "content": "PROFILE RESULTS (observed): " + json.dumps(results, default=str) + "\nNow give your action."}])
                allowed = [a for a in allowed if a != "profile"]                # M24 (B3): one lookup per turn
                continue
            problems = self._apply(d, text)
            if not problems:
                return {"action": d["action"]}
            if corrections >= REPAIRS or step == MAX_STEPS - 1:
                return self._keep_draft(problems)
            corrections += 1
            messages = self._within(messages + [{"role": "assistant", "content": raw},
                                   {"role": "user", "content": "That plan is not valid against the data: " + "; ".join(problems) +
                                    (". Use action ask to find out which period relative to the application the user means." if any("no calendar dates" in x for x in problems) and "ask" in allowed else
                                     ". Fix it. If the data cannot support the request at all, use action reply and explain what is possible instead.")}])
        self.ws.say("assistant", "I was not able to settle on an answer. Could you rephrase or narrow the request?")
        return {"action": "gave_up"}

    def _apply(self, d: dict, text: str) -> list[str]:
        """Carry out a model action. Returns problems (only for plans) that the model should fix."""
        ws, a = self.ws, d["action"]
        if a == "question" and (topics := routing.advice_topics(text)):
            ws.decide("consultant", "answered a methodology question with guidance (it is not a data query)")      # M23: Phase E sent it to the query engine
            d, a = {"action": "guide", "topics": topics}, "guide"
        elif a not in ("restore", "revert") and (target := routing.restore_which(text)):
            d, a = {"action": "restore", "rebuild": False, **target}, "restore"                                      # M23: offered even when nothing was delivered
        if a == "recommend":
            if not ws.objective or (d.get("objective_changed") and (d["objective"] or text).strip() != ws.objective):
                if ws.objective:                                  # requirements belong to the goal they were stated for
                    ws.requirements = no_requirements(since=max(self._user_messages(since=0), default=0))
                ws.set_objective(text)                            # a new goal: the plan moves to history (the user can go back to it); the user's own words, not the model's restatement
            options = C.ground_options(d["options"], self.disc)
            for i, o in enumerate(options):
                kind = o["approach_type"].replace("_", " ")
                o["proposed"] = True                              # an option is a proposed analysis, never a finding
                o["title"] = f"Option {i + 1}: a {kind} dataset"  # the model chooses the approach, columns and feasibility; the words are the system's
                o["what_you_get"] = f"A dataset for {kind}" + (f" using {', '.join(c.rpartition('.')[2] for c in o['columns'][:8])}" if o["columns"] else "") + \
                    (", with an outcome to model" if o.get("needs_outcome") else "") + "."
                o["limitations"] = []
                o.update(M.approach_notes(o["approach_type"], o["feasibility"], bool(o.get("needs_outcome"))))   # M23: methods, validation and trade-offs, written by code
            ws.options, ws.selected = options, None
            ws.put("recommendations", {"options": options, "recommended": d["recommended"], "question": ""})
            ws.say("assistant", "Here are some proposed analyses; choose one below.\n\n" + "\n\n".join(M.describe_option(o) for o in options)
                   + ("\n\nYour current plan is unchanged; choose an option to replace it, or keep working on it." if ws.plan else ""), kind="proposal")
        elif a == "revert":
            return self._revert(int(d["version"]))
        elif a == "restore":
            return self._restore(d)
        elif a in ("plan", "revise"):
            if a == "revise" and not ws.plan:
                return ["there is no plan to revise; use action plan"]
            proposal = I.proposal_of(d)                                         # M26-F: what the model declared about the output (read once, then it is plan["output"])
            I.strip(d)
            prev_plan = ws.plan if a == "revise" else None
            draft = d["plan"] if a == "plan" else C.apply_changes(ws.plan, d["changes"])
            draft.pop("output", None)                                           # the output contract is decided again for every model action (_contract)
            canonical: list[str] = []
            plan, problems = C.check_plan(draft, self.disc, notes=canonical)
            if problems:
                self._last_draft = draft
                return problems
            changed = C.diff_plans(ws.plan, plan) if a == "revise" else []
            if a == "revise" and not changed:
                return self._restated()
            if not ws.objective:
                ws.set_objective(text)
            self._drop_pending()
            try:
                checked = self._check_requirements(plan)                        # M24 (B3): checked once; no automatic correction
            except Exception as e:  # noqa: BLE001  - the plan stands; it is checked again before any SQL is written
                log.warning("requirement check failed: %s: %s", type(e).__name__, str(e)[:200])
                checked = None
            vet_note = ""
            if checked is not None:                                             # M25 (P0) / M26-F: the plan is stored with its output contract settled
                plan, checked, vet_note = self._contract(plan, checked, proposal, prev_plan, C.introduced(ws.plan, plan))
            elif proposal and proposal["grounded"]:
                plan, _ = I.resolve(plan, proposal, prev_plan, self._user_messages(), [], C.introduced(ws.plan, plan), self.disc)
            hit = ws.set_plan(plan, f"{'revised' if a == 'revise' else 'planned'}: {C.describe_plan(plan, self.disc)}")
            ws.draft = None
            note = "\n\n**Changes:**\n" + "\n".join(f"- {x}" for x in changed) if changed else ""
            if hit:
                note += "\n\nBecause the plan changed, the earlier " + ", ".join(hit) + " no longer apply."
            lead = "I updated the plan; this is exactly what changed." if a == "revise" else "Here is a proposed plan."   # never the model's own account of a change
            if checked is None:
                status = "I could not check this plan against your requests yet; I will do so before writing the SQL."
                close = "Review it, change anything, or ask me to build it."
            else:
                status = R.summary(checked)
                close = ("**This plan is not complete yet.** Tell me how to change it, ask me to fix the open items, edit the plan yourself, tell me to drop that "
                         "request, or accept it as a partial plan." if R.open_mandatory(checked) else
                         "Please check the items marked **please confirm** (the automatic check could not settle them), then build it or change anything."
                         if R.to_confirm(checked) else "Review it, change anything, or ask me to build it.")
            shape = ("\n\n**Written in the standard form (same meaning):**\n" + "\n".join(f"- {x}" for x in canonical)) if canonical else ""
            shape += f"\n\n{vet_note}" if vet_note else ""
            ws.say("assistant", lead + note + f"\n\n**Plan:** {C.describe_plan(plan, self.disc)}."
                   + f"\n\n{P.columns_block(plan, self.disc.sem, verify.unverifiable(plan, self.disc))}" + shape
                   + (f"\n\n**Output contract:**\n{I.render(plan, self.disc)}" if I.contract_of(plan) else "") + "\n\n" + self._computed_by(plan)
                   + (f"\n\n{status}" if status else "") + f"\n\n{close}")
        elif a == "extract":
            ws.say("assistant", "Writing the query for this plan.")
            self._generate()
        elif a == "ask":
            self._asked = True
            topic = d.get("about") if d.get("about") in claims.ASK else "other"
            choices = [c for c in dict.fromkeys(self._known_column(x) for x in (d.get("choices") or [])[:8]) if c]
            ws.say("assistant", claims.ASK[topic] + (("\n\nColumns I can see that may help: " + ", ".join(f"`{c}`" for c in choices) + ".") if choices else ""), kind="question")
        elif a == "reply":
            self._reply(d)
        elif a == "guide":
            self._guide(d["topics"], "")
        elif a == "question":
            if d["scope"] == "dataset" and ws.get("dataset"):
                self._ask_dataset(text)
            else:
                if d["scope"] == "dataset":
                    ws.say("assistant", "There is no current dataset to ask about (it has not been built, or the plan changed since), so this question goes to the source data.")
                elif not ws.get("dataset") and self.last_withheld:      # M23: say which data the answer is about when the last build was withheld
                    ws.say("assistant", "No dataset is active: the last one you approved was withheld and never delivered. So this question is answered from the "
                           "**source data**, not from a dataset of yours.")
                self._direct(text)
        return []

    @serialized
    def go_back(self, version: int) -> dict:
        """The user clicks an earlier plan version (no model call)."""
        self.ws.say("user", f"Go back to plan version {version}.")
        return self._guarded(lambda: (self._revert(version), {"action": "revert"})[1])

    def _revert(self, version: int) -> list[str]:
        """Go back to an earlier plan. Its dataset comes back too if it was extracted in this session and access has not changed (nothing is re-run)."""
        ws = self.ws
        target = self._plan_versions().get(version)
        if target is None:
            return [f"there is no earlier plan version {version}"]
        plan, problems = C.check_plan(target, self.disc)
        if problems:
            ws.say("assistant", f"Version {version} can no longer be used: " + "; ".join(problems))
            return []
        self._drop_pending()
        hit = ws.set_plan(plan, f"went back to version {version}: {C.describe_plan(plan, self.disc)}")
        ws.decide("user", f"returned to plan version {version}")
        earlier = ws.requirements["snapshots"].get(_core(plan))
        if earlier is not None:                                      # what was asked for after that version no longer applies
            ws.requirements.update(items=copy.deepcopy(earlier), plan=_core(plan), through=len(ws.messages), accepted=None)
        delivery = self.plan_delivery(plan)                         # the register decides: the newest delivery for this plan that can still be brought back
        msg = f"Back to plan version {version}: {C.describe_plan(plan, self.disc)}."
        if delivery:
            self._install(delivery)
            msg += f" The newest dataset delivered for this plan ({delivery['id']}) is current again; no query was re-run."
        else:
            msg += (" The newer " + ", ".join(hit) + " no longer apply." if hit else "") + " Ask me to build it to get the data."
        ws.say("assistant", msg)
        return []

    # ------------------------------------------------------------------ the datasets the user received
    def _register_delivery(self, art: dict, data: dict, v: dict) -> dict:
        """Record a dataset that was extracted under an approval and shown to the user; the registry keeps its artifacts (the newest KEPT of them) so it can be brought back."""
        d = self.registry.register(art, data, v, KEPT)
        self.registry.prune()
        return d

    def _current_delivery(self) -> dict | None:
        return self.registry.current()

    def _delivered_text(self) -> str:
        cur = self._current_delivery()
        rows = [f"- **{d['id']}**: {d['title']} ({d['n_rows']:,} rows)" + (" - the one you are looking at" if cur and cur["id"] == d["id"] else "")
                + ("" if self.registry.retained(d) else " - no longer kept; it would have to be built and approved again") for d in self.ws.deliveries]
        return "\n\nDatasets you have received:\n" + "\n".join(rows) if rows else ""

    def _resolve_delivery(self, which: str, id_: str, words: str) -> tuple[dict | None, str]:
        """Which delivered dataset the user means, from the register only (never from plan versions): (dataset, "") or (None, why not)."""
        ds, cur = self.ws.deliveries, self._current_delivery()
        if not ds:
            why = ""
            if self.last_withheld:
                why = (" The last dataset you approved was withheld because it failed its checks ("
                       + ", ".join(self.last_withheld.get("failed", []) + self.last_withheld.get("unestablished", []))[:200] + "), so it was never delivered.")
            return None, "You have not received a dataset in this consultation yet, so there is nothing to bring back." + why
        if which == "id":
            key = id_.strip().upper()
            key = f"D{key}" if key.isdigit() else key
            hit = next((d for d in ds if d["id"] == key), None)
            return (hit, "") if hit else (None, f"There is no delivered dataset {id_!r}.")
        if which == "first":
            return ds[0], ""
        if which == "latest":
            return ds[-1], ""
        if which == "previous":
            if cur is None:
                return ds[-1], ""
            i = [d["id"] for d in ds].index(cur["id"])
            return (ds[i - 1], "") if i else (None, "There is no dataset before the one you are looking at.")
        tokens = [w for w in re.findall(r"[a-z0-9_]{3,}", words.lower()) if w not in _FILLER]
        if not tokens:
            return None, "I could not tell which dataset you mean."
        hay = lambda d: " ".join([d["title"], d["plan"].get("population", ""), *d["columns"], *(c["definition"] for c in d["plan"]["columns"])]).lower()
        hits = [d for d in ds if all(w in hay(d) for w in tokens)]
        if len(hits) == 1:
            return hits[0], ""
        if not hits:
            return None, f"None of the datasets you received matches {words!r}."
        return None, f"More than one dataset matches {words!r}: " + ", ".join(f"{d['id']} ({d['title']})" for d in hits) + ". Tell me which one."

    def _unavailable(self, d: dict) -> str:
        """Why this dataset cannot be brought back exactly as it was delivered, or "" when it can. Everything is checked before anything changes; every entry point that
        brings a delivery back (the restore action, the button, going back through the plan history) asks this first."""
        if d["id"] not in self.registry.kept:
            return "its rows are not kept any more (the application restarted, or newer datasets took its place)"
        if self.registry.artifacts(d) is None:
            return "what was kept of it is incomplete or does not match what was delivered"
        if self.engine.schema_fingerprint() != d["schema_fingerprint"]:
            return "your data access or the schema has changed since it was delivered, so it is no longer covered by the approval it was delivered under"
        _, problems = C.check_plan(copy.deepcopy(d["plan"]), self.disc)
        if problems:
            return "its plan can no longer be used: " + "; ".join(problems[:2])
        return ""

    def _restore(self, d: dict) -> list[str]:
        """Bring a delivered dataset back by its identity. Nothing changes unless it can be brought back exactly; no query is run."""
        ws = self.ws
        target, why = self._resolve_delivery(d["which"], d.get("id", ""), d.get("words", ""))
        if target is None:
            ws.say("assistant", why + (" Your current dataset is unchanged." if ws.get("dataset") else " Nothing was changed.") + self._delivered_text())
            return []
        cur = self._current_delivery()
        if cur and cur["id"] == target["id"]:
            ws.say("assistant", f"{target['id']} ({target['title']}) is already the dataset you are looking at.")
            return []
        problem = self._unavailable(target)
        if not problem:
            self._bring_back(target)
            return []
        _, invalid = C.check_plan(copy.deepcopy(target["plan"]), self.disc)
        if d.get("rebuild") and not invalid:
            self._rebuild(target)
            return []
        ws.say("assistant", f"I cannot bring back {target['id']} ({target['title']}): {problem}. Your current dataset is unchanged."
               + ("" if invalid else " I can build it again from its plan; you would approve the query again. Tell me to rebuild it if you want that.") + self._delivered_text())
        return []

    def _install(self, d: dict) -> None:
        """Put a delivery's artifacts back on screen. The only place retained rows become the workspace's dataset; callers have checked `_unavailable` and set the plan."""
        ws, kept = self.ws, self.registry.artifacts(d)
        assert kept is not None, "a delivery is installed only through the registry"
        assert d["checks_ok"] or d.get("preview"), "a delivery that failed material validation is never installed"
        for name in ("sql", "dataset", "validation", "guidance"):
            if kept.get(name) is not None:
                ws.put(name, kept[name])
        measured = (kept["sql"]["plan"] or {})
        ws.plan.update({k: measured[k] for k in ("population_count", "coverage") if k in measured})
        ws.plan_confirmed = True
        self.registry.prune()
        self._remember_dataset()

    def _bring_back(self, target: dict):
        ws = self.ws
        plan, _ = C.check_plan(copy.deepcopy(target["plan"]), self.disc)
        self._drop_pending()
        ws.set_plan(plan, f"brought back dataset {target['id']}: {C.describe_plan(plan, self.disc)}")
        ws.decide("user", f"brought back dataset {target['id']}")
        earlier = ws.requirements["snapshots"].get(_core(plan))
        if earlier is not None:
            ws.requirements.update(items=copy.deepcopy(earlier), plan=_core(plan), through=len(ws.messages), accepted=None)
        self._install(target)
        ws.say("assistant", f"Brought back {target['id']} ({target['title']}): {target['n_rows']:,} rows, exactly as delivered (run {target['run_id']}, approval {target['approval'][:12]}). "
               "No query was run." + self._delivered_text())

    def _rebuild(self, target: dict):
        """The dataset is no longer kept: its plan comes back, the SQL is written again and the user approves it again."""
        ws = self.ws
        plan, _ = C.check_plan(copy.deepcopy(target["plan"]), self.disc)
        self._drop_pending()
        ws.set_plan(plan, f"rebuilding dataset {target['id']}: {C.describe_plan(plan, self.disc)}")
        ws.decide("user", f"asked to build dataset {target['id']} again")
        ws.say("assistant", f"I have put the plan of {target['id']} back. Its data was not kept, so it has to be extracted again: you will see the query and approve it first.")
        self._generate()

    @serialized
    def restore_dataset(self, dataset_id: str, rebuild: bool = False) -> dict:
        """The user clicks a delivered dataset (no model call)."""
        self.ws.say("user", f"Bring back dataset {dataset_id}." if not rebuild else f"Build dataset {dataset_id} again.")
        return self._guarded(lambda: (self._restore({"which": "id", "id": dataset_id, "words": "", "rebuild": rebuild}), {"action": "restore"})[1])

    # ------------------------------------------------------------------ choosing an option
    @serialized
    def select(self, index: int, comment: str = "") -> dict:
        """The user clicks an option: record the decision and ask the consultant for a plan."""
        o = self.ws.options[index]
        self.ws.selected = index
        self.ws.decide("user", f"selected option: {o['title']}")
        if o["feasibility"] == "unsupported":
            self.ws.say("user", f"I choose: {o['title']}")
            self.ws.say("assistant", "That option is not supported by this data: " + "; ".join(o["checks"] + o["limitations"]) + " Pick another option or tell me what you need.")
            self._save()
            return {"action": "reply"}
        return self.send(f"I choose option {index + 1}: {o['title']}." + (f" {comment}" if comment else "") + " Draft the dataset plan.", said=comment)

    # ------------------------------------------------------------------ SQL through the governed engine
    def _drop_pending(self, kind: str | None = None):
        keep = {a["run_id"] for name in ("sql", "lookup") if kind and name != kind and (a := self.ws.get(name))}
        for run in self.qa.runs.values():
            if run.state == AWAITING and run.run_id not in keep:
                self.qa.reject(run.run_id)

    @serialized
    def generate_sql(self, experimental: bool = False, reviewed: bool = False) -> dict:
        """The user confirms the plan; the reviewed operators compute it (no model). A plan they cannot compute is not built: the user revises it, or asks
        for the EXPERIMENTAL governed model-written SQL (`experimental=True`, `use_model_sql`), which is checked after it runs. With the operators switched off
        (QA_REVIEWED_OPERATORS=0, the governed-model mode) every plan goes to the model-written SQL, as before."""
        if not self.ws.plan:
            return {"action": "no_plan"}
        if reviewed and (doubts := R.to_confirm(self.ws.requirements["items"])):         # M24: the analyst says they checked what the automatic check could not settle
            self.ws.decide("user", "reviewed the items to confirm: " + "; ".join(f'"{r["quote"]}"' for r in doubts)[:280])
        return self._guarded(lambda: self._generate(experimental))

    @serialized
    def use_model_sql(self) -> dict:
        """The user explicitly asks for the experimental model-written SQL for a plan the reviewed operators cannot compute."""
        if not self.ws.plan:
            return {"action": "no_plan"}
        self.ws.decide("user", "asked for the experimental model-written SQL")
        return self._guarded(lambda: self._generate(True))

    @serialized
    def accept_partial(self) -> dict:
        """The user accepts the current plan without the requirements it does not meet. Bound to this exact plan."""
        open_ = R.open_mandatory(self.ws.requirements["items"])
        if not self.ws.plan or not open_:
            return {"action": "nothing_to_accept"}
        self.ws.requirements["accepted"] = {"plan": _core(self.ws.plan), "version": self.ws.version, "open": [r["id"] for r in open_]}
        left_out = "; ".join(f'"{r["quote"]}"' for r in open_)
        self.ws.decide("user", f"accepted a partial plan (version {self.ws.version}) without: {left_out}"[:300])
        self.ws.say("assistant", f"You accepted this as a partial plan, version {self.ws.version}. It does **not** include: {left_out}.")
        return self.generate_sql()

    def incomplete(self) -> list[dict]:
        """Mandatory requirements known to be open for the current plan and not accepted. [] when the list is older than the user's
        last message (it is brought up to date when the SQL is asked for)."""
        st, plan = self.ws.requirements, self.ws.plan
        if not plan or st["plan"] != _core(plan) or st["through"] < max(self._user_messages(), default=-1):
            return []
        open_ = R.open_mandatory(st["items"])
        return [] if self._accepted(plan, open_) else open_

    def _accepted(self, plan: dict, open_: list[dict]) -> bool:
        a = self.ws.requirements.get("accepted")
        return bool(a and a["plan"] == _core(plan) and {r["id"] for r in open_} <= set(a["open"]))

    # ------------------------------------------------------------------ requirements
    def _user_messages(self, since: int | None = None) -> dict[int, str]:
        since = self.ws.requirements["since"] if since is None else since
        return {i: m.get("said", m["text"]) for i, m in enumerate(self.ws.messages)
                if i >= since and m["role"] == "user" and m.get("said", m["text"]) and not m["text"].startswith("Go back to plan version")}

    def _check_requirements(self, plan: dict) -> list[dict]:
        """The requirement list, brought up to date with every message and with this plan (one model call when either changed)."""
        st, said = self.ws.requirements, self._user_messages()
        if not said or (st["plan"] == _core(plan) and st["through"] >= max(said)):
            return st["items"]                                      # (a click with nothing typed adds nothing to check)
        read = {s.rpartition(".")[0] for c in plan["columns"] for s in c["sources"]} | {C.population_table(plan)}
        read |= set(re.findall(r"\bhc\.[a-z_]+", plan.get("population_filter") or ""))
        sc = self.disc.scope()
        about = {t: self.disc.documented(t, "title", scope=sc) for t in read if t in self.disc.tables}
        proj = C.projection(plan, self.disc)
        raw = self._model(R.messages(said, st["items"], plan, about, proj, scope=sc), R.schema(), "requirements")
        items = R.reconcile(st["items"], json.loads(raw)["requirements"], said, plan, proj)
        for r in items:
            r["plan_does"] = r.get("plan_does") or "see the plan"
        st.update(items=items, plan=_core(plan), through=max(said))
        st["snapshots"][_core(plan)] = copy.deepcopy(items)
        return items

    def _contract(self, plan: dict, items: list[dict], proposal: dict | None, prev: dict | None, introduced: set[str]) -> tuple[dict, list[dict], str]:
        """M26-F: the output contract of a plan a model action produced. A GROUNDED proposal (the model said why each column is there) is settled by intent.resolve: the user's
        words verified, the checker's mapping as a second witness, decisions already taken kept, no removal for how a field is used. An ungrounded one (no basis, no scope: a
        caller or stored plan without them) keeps the M25 vetting. Returns (plan, requirement items re-derived against it, a note for the user). No model call."""
        grounded = bool(proposal) and (proposal["grounded"] or (prev is not None and I.contract_of(prev) is not None))
        if not grounded:
            return self._vet_output(plan, items, introduced)
        said = self._user_messages()
        plan, notes = I.resolve(plan, proposal, prev, said, items, introduced, self.disc)
        st = self.ws.requirements
        items = R.reconcile(st["items"], [], said, plan, C.projection(plan, self.disc))
        st.update(items=items, plan=_core(plan), through=max(said, default=-1))
        st["snapshots"][_core(plan)] = copy.deepcopy(items)
        if notes:
            self.ws.decide("consultant", "output contract: " + " ".join(re.sub(r"[*`]", "", n) for n in notes)[:280])
        return plan, items, "\n\n".join(notes)

    def _vet_output(self, plan: dict, items: list[dict], introduced: set[str]) -> tuple[dict, list[dict], str]:
        """M25 (P0): the exact analytical output contract. Returns (plan, requirement items, a note for the user).

        When the user LISTED the fields they want (R.requested_outputs: mode exact), the dataset is those fields, the row key and the target: the columns this model action
        introduced that no requirement asks for are taken out of the plan BEFORE anything is built, and the plan records that its projection is exact
        (plan["output"]), so the build, the checks and the export all hold to it. Columns the plan already had (an analyst's, an earlier turn's) are not touched, and
        nothing is removed when a requested column could not be mapped to the plan (the item is then listed to confirm, as before) or when the user left the choice
        open ("and any other useful features"). The checker's silence alone never removes a column the user's words may refer to: it is kept and listed to check,
        and the projection is then not declared exact. Only a column that is provably there to filter, or that the words do not touch, is removed. The requirement list
        is re-derived deterministically against the new plan: no further model call."""
        said = self._user_messages()
        found = R.requested_outputs(items, said, plan)
        plan = copy.deepcopy(plan)
        if found["mode"] != "exact":
            plan.pop("output", None)
            return plan, items, ""
        by_name = {c["name"]: c for c in plan["columns"]}
        drop, held, why = [], [], {}
        for n in found["unrequested"]:
            if n not in introduced:
                continue
            c = by_name[n]
            if support := R.support_only(c, plan, found["requested"]):
                drop.append(n)
                why[n] = support
            elif not R.mentioned(c, said):
                drop.append(n)
                why[n] = "the applicant each record belongs to" if n == "sk_id_curr" else "not asked for"
            else:
                held.append(n)                                   # the user's words may refer to it and the checker did not list it: not removed on that silence
        if drop:
            plan["columns"] = [c for c in plan["columns"] if c["name"] not in drop]
        if found["order"]:                                       # the user said "in this order": that order, then any column kept from before
            rank = {n: i for i, n in enumerate(found["order"])}
            plan["columns"] = sorted(plan["columns"], key=lambda c: rank.get(c["name"], len(rank)))
        if held:                                                 # not established: the plan keeps those columns and the projection is not declared exact
            plan.pop("output", None)
        else:
            plan["output"] = {"mode": "exact", "by": "user_words", "dropped": drop}
        st = self.ws.requirements
        proj = C.projection(plan, self.disc)
        items = R.reconcile(st["items"], [], said, plan, proj)
        st.update(items=items, plan=_core(plan), through=max(said, default=-1))
        st["snapshots"][_core(plan)] = copy.deepcopy(items)
        note = ""
        if drop:
            note = ("**Output columns:** you listed the columns you want, so the dataset has exactly those" + (" and the row key" if plan["grain"] != "group" else "")
                    + (" and the outcome" if plan.get("target") else "") + ". I left out " + ", ".join(f"`{n}` ({why[n]})" for n in drop)
                    + ". Say so if you want one of them.")
            self.ws.decide("consultant", "output projection: left out " + ", ".join(drop) + " (not requested)")
        if held:
            note += ("\n\n" if note else "") + ("**Please check these columns:** your words may refer to " + ", ".join(f"`{n}`" for n in held)
                                                  + ", but the automatic check did not list " + ("it" if len(held) == 1 else "them") + " as something you asked for. I kept "
                                                  + ("it" if len(held) == 1 else "them") + "; tell me if you do not want " + ("it" if len(held) == 1 else "them") + ".")
        return plan, items, note

    def _keep_draft(self, problems: list[str]) -> dict:
        """The repair allowance is spent and the plan is still invalid (M24, B3): nothing is guessed further. A proposed plan is kept as an editable draft
        with what is wrong with it, and the current plan (if any) is unchanged."""
        draft = getattr(self, "_last_draft", None)
        if draft is not None:
            self.ws.draft = {"plan": copy.deepcopy(draft), "problems": list(problems), "version": self.ws.version}
        self.ws.say("assistant", "I could not turn that into a valid dataset plan:\n" + "\n".join(f"- {x}" for x in problems)
                    + ("\n\n**What you can do:** edit my draft directly in the plan editor (the problems above are shown next to it), or rephrase the request."
                       if draft is not None else "\n\nCould you adjust the request?"))
        return {"action": "invalid_plan", "problems": problems, "draft": draft is not None}

    @serialized
    def fix(self) -> dict:
        """The user asks the consultant to revise the plan for the open items: the established gaps and the items the automatic check could not confirm.
        Bounded (M24, B3): one revise call and one requirement check. The revision is kept only if it adds no established gap; otherwise the plan is unchanged."""
        items = self.ws.requirements["items"] if self.ws.plan and self.ws.requirements["plan"] == _core(self.ws.plan) else []
        targets = [r for r in items if r["state"] == "active" and r["status"] in ("unresolved", "conflicting", "to_confirm") and r.get("kind") != "contract"]
        if not targets:
            return {"action": "nothing_to_fix"}

        def step():
            plan = self.ws.plan
            note = ("(The user asked you to fix these; they have not typed anything new.) The CURRENT PLAN may not yet do these things the user asked for:\n"
                    + "\n".join(f'- "{r["quote"]}": {r["plan_does"]}' for r in targets)
                    + "\nUse action revise to change exactly what is needed and nothing else. If the plan already does it, or the data cannot, use action reply.")
            self.ws.decide("user", "asked the consultant to fix the open items")
            d = C.parse(self._model(self._messages(note), C.schema_for(["revise", "reply"], catalog=C.catalog_defs(self.disc)), "fix"))
            proposal = I.proposal_of(d)
            I.strip(d)
            fixed, problems = (C.check_plan({k: v for k, v in C.apply_changes(plan, d["changes"]).items() if k != "output"}, self.disc) if d["action"] == "revise" else (plan, []))
            changes = [] if problems else C.diff_plans(plan, fixed)
            if not changes:
                self.ws.say("assistant", "I did not find a valid change that does this" + (": " + "; ".join(problems) if problems else "")
                            + ". The plan is unchanged. You can edit it directly in the plan editor, say exactly what to change, or accept it as it is.")
                return {"action": "not_fixed", "problems": problems}
            before, open_before = copy.deepcopy(self.ws.requirements), {r["id"] for r in R.open_mandatory(items)}
            self.ws.set_plan(fixed, "revised the plan for the open items: " + "; ".join(changes)[:300])
            again = self._check_requirements(fixed)
            vet_note = ""
            vetted, again, vet_note = self._contract(fixed, again, proposal, plan, C.introduced(plan, fixed))              # M25 (P0) / M26-F
            if _core(vetted) != _core(fixed):
                fixed = vetted
                self.ws.set_plan(fixed, "output projection: left out columns that were not requested")
            if not {r["id"] for r in R.open_mandatory(again)} <= open_before:
                self.ws.set_plan(plan, "kept the earlier plan: the revision left a request unmet that the earlier plan met")
                self.ws.requirements = before
                self.ws.say("assistant", "My revision would have left something you asked for unmet, so the plan is unchanged. You can edit it directly in the plan editor.")
                return {"action": "not_fixed", "problems": []}
            self.ws.say("assistant", "I revised the plan for the open items:\n" + "\n".join(f"- {x}" for x in changes) + "\n\n" + R.summary(again) + (f"\n\n{vet_note}" if vet_note else ""))
            return {"action": "fixed"}
        return self._guarded(step)

    @serialized
    def edit_plan(self, plan: dict) -> dict:
        """The analyst edits the plan (or the kept draft) directly: no model call (M24, P0-D). The edit is checked like any plan (catalog, reviewed operators
        coverage, population filter planned by the database). The requirement list is re-derived deterministically: values the user stated, rounding and row
        words are checked again by code; the automatic checker is NOT run again, and its earlier findings about parts that changed become "please confirm".
        An analyst's edit does not establish that the plan is what the user originally meant."""

        def step():
            ws = self.ws
            base = I.carry_edit(plan, ws.plan) if ws.plan and I.contract_of(ws.plan) else {**copy.deepcopy(plan), "output": {"mode": "exact", "by": "analyst", "dropped": []}}
            fixed, problems = C.check_plan(base, self.disc)      # M25 (P0): what the analyst lists is the projection (M26-F: the columns' grounding is carried, the analyst's list is confirmed)
            if problems:
                ws.draft = {"plan": copy.deepcopy(plan), "problems": problems, "version": ws.version}
                ws.say("assistant", "Your edit is not a valid plan yet, so the current plan is unchanged:\n" + "\n".join(f"- {x}" for x in problems))
                return {"action": "invalid_plan", "problems": problems}
            changed = C.diff_plans(ws.plan, fixed) if ws.plan else ["new plan"]
            if ws.plan and not changed:
                ws.draft = None
                ws.say("assistant", "Your edit does not change the plan.")
                return {"action": "unchanged"}
            self._drop_pending()
            hit = ws.set_plan(fixed, "the analyst edited the plan: " + "; ".join(changed)[:280])
            ws.decide("user", "edited the plan directly")
            ws.draft = None
            st, said = ws.requirements, self._user_messages()
            items = R.reconcile(st["items"], [], said, fixed, C.projection(fixed, self.disc))
            st.update(items=items, plan=_core(fixed), through=max(said, default=-1))
            st["snapshots"][_core(fixed)] = copy.deepcopy(items)
            ws.say("assistant", "You edited the plan; this is exactly what changed:\n" + "\n".join(f"- {x}" for x in changed)
                   + (f"\n\nBecause the plan changed, the earlier {', '.join(hit)} no longer apply." if hit else "")
                   + f"\n\n**Plan:** {C.describe_plan(fixed, self.disc)}.\n\n{self._computed_by(fixed)}"
                   + (f"\n\n{R.summary(items)}" if R.summary(items) else "")
                   + "\n\nYour edit was checked against the data and by code; the automatic requirement check was not run again.")
            return {"action": "edited"}
        return self._guarded(step)

    def _adopt(self, fixed: dict, why: str, lead: str, changes: list[str], revise=None) -> dict:
        """M26-F: a plan the analyst changed through a structured control (an output decision, a period). No model call, and the requirement check is not run again; the
        requirement list is re-derived by code. Any change at all (the contract is part of the plan's identity) invalidates every approval and statement made for the old plan."""
        ws = self.ws
        if _core(fixed) == _core(ws.plan):
            ws.say("assistant", "That does not change the plan.")
            return {"action": "unchanged"}
        self._drop_pending()
        hit = ws.set_plan(fixed, why)
        ws.decide("user", why[:200])
        ws.draft = None
        st, said = ws.requirements, self._user_messages()
        note = revise(fixed) if revise else ""                       # V1.2 (B): revisions are recorded before the requirement list is re-derived against the new plan
        items = R.reconcile(st["items"], [], said, fixed, C.projection(fixed, self.disc))
        st.update(items=items, plan=_core(fixed), through=max(said, default=-1))
        st["snapshots"][_core(fixed)] = copy.deepcopy(items)
        ws.say("assistant", lead + "\n" + "\n".join(f"- {x}" for x in changes)
               + (f"\n\nBecause the plan changed, the earlier {', '.join(hit)} no longer apply." if hit else "")
               + (f"\n\n**Output contract:**\n{I.render(fixed, self.disc)}" if I.contract_of(fixed) else "") + f"\n\n{self._computed_by(fixed)}"
               + (f"\n\n{R.summary(items)}" if R.summary(items) else "") + "\n\nYou decided this directly: no model was asked and the automatic requirement check was not run again."
               + (f"\n\n{note}" if note else ""))
        return {"action": "contract_updated", **({"revision": True} if note else {})}

    @serialized
    def resolve_output(self, deliver: dict[str, bool] | None = None, scope: str | None = None, waive: list[str] | None = None) -> dict:
        """M26-F: the analyst's structured decision on the output contract: deliver or leave out proposed columns, choose listed or open, waive a requested field no column
        provides. Typed (no free text, no model)."""

        def step():
            ws = self.ws
            if not ws.plan or not I.contract_of(ws.plan):
                return {"action": "no_contract"}
            new, unknown = I.decide(ws.plan, deliver, scope, waive)
            if unknown:
                ws.say("assistant", "I do not have these columns in the plan: " + ", ".join(f"`{n}`" for n in unknown) + ". Nothing changed.")
                return {"action": "unknown_column", "names": unknown}
            fixed, problems = C.check_plan(new, self.disc)
            if problems:
                ws.say("assistant", "That decision does not give a valid plan, so the plan is unchanged:\n" + "\n".join(f"- {x}" for x in problems))
                return {"action": "invalid_plan", "problems": problems}
            done = [f"`{n}` is {'delivered' if want else 'left out'}" for n, want in (deliver or {}).items()] + ([f"the dataset has {'exactly the listed columns' if scope == 'listed' else 'the columns I proposed (open request)'}"] if scope else []) \
                + [f"you no longer need: “{q}”" for q in (waive or [])]
            return self._adopt(fixed, "the analyst decided the output contract: " + "; ".join(re.sub(r"`", "", x) for x in done), "You decided the output; this is exactly what changed:", done)
        return self._guarded(step)

    @serialized
    def set_period(self, column: str, field: str, relation: str, a: str, b: str = "", a_incl: bool = True, b_incl: bool = True, supersede: bool = False) -> dict:
        """M26-F: the analyst states a column's period as typed values (the time column, between / older / newer, exact decimal distances before the application, whether each
        end counts). The signs and operators are compiled here from those values; only the inequality conditions on that time column are replaced, every other condition stays."""

        def step():
            ws = self.ws
            plan = copy.deepcopy(ws.plan) if ws.plan else None
            col = next((c for c in (plan or {}).get("columns", []) if c["name"] == column), None)
            if col is None:
                ws.say("assistant", f"There is no column `{column}` in the plan. Nothing changed.")
                return {"action": "unknown_column"}
            if not field.rpartition(".")[2].startswith(("days_", "months_")):
                ws.say("assistant", f"`{field}` is not a time column (days_* or months_*). Nothing changed.")
                return {"action": "invalid_period"}
            try:
                new = I.compile_period(col, field, relation, a, b, a_incl, b_incl)
            except (ValueError, ArithmeticError) as e:
                ws.say("assistant", f"I cannot read that period: {e}. Nothing changed.")
                return {"action": "invalid_period"}
            plan["columns"] = [new if c["name"] == column else c for c in plan["columns"]]
            fixed, problems = C.check_plan(plan, self.disc)
            if problems:
                ws.say("assistant", "That period does not give a valid plan, so the plan is unchanged:\n" + "\n".join(f"- {x}" for x in problems))
                return {"action": "invalid_plan", "problems": problems}
            iv = R.interval_of(next(c for c in fixed["columns"] if c["name"] == column))
            return self._adopt(fixed, f"the analyst set the period of {column}", "You set a period; this is exactly what changed:", [f"`{column}`: {T.describe(iv)}"],
                               revise=lambda plan: self._record_revisions(plan, column, supersede))
        return self._guarded(step)

    def _actor(self) -> dict:
        return {"role": getattr(self, "_role", ""), "principal": self.qa.principal}

    def _record_revisions(self, plan: dict, column: str, confirmed: bool) -> str:
        """V1.2 (B). A typed period edit that disagrees with what the user's words said about THIS column becomes a revision of exactly those requirements: the original words and
        value are kept, the revised typed value, who made the decision and in what role, the intent version and the plan version. It supersedes only when `confirmed` (the typed
        call is the user's explicit confirmation) or when confirm_revision() is called; until then the original requirement stays in force and the build is held. An edit that
        agrees with the words records nothing. No model call."""
        st = self.ws.requirements
        confirmed = confirmed and not self._in_model_turn            # V1.2.1 (D-2): a model turn can propose, never confirm
        col = next(c for c in plan["columns"] if c["name"] == column)
        iv = R.interval_of(col)
        if iv is None:
            return ""
        key, gov, made = R.interval_key(iv), self._gov(), []
        for r in R.related_requirements(st["items"], column):
            claims_ = T.read(r.get("quote", ""))
            if len(claims_) == 1:
                est, doubt = T.compare(claims_[0], iv, column)
                if not est and not doubt:
                    continue                                          # the edit says what the user said: nothing to supersede
            for old in r.get("revisions") or []:
                if old["column"] == column and old["status"] in ("proposed", "confirmed"):
                    old["status"] = "superseded" if old["status"] == "confirmed" else "void"      # history stays; only the newest decision is in force
            rev = {"id": f"v{1 + sum(len(x.get('revisions') or []) for x in st['items'])}", "requirement": r["id"], "message": r["message"], "quote": r["quote"], "column": column,
                   "field": "window_days", "original_binds": [dict(b) for b in r.get("binds") or [] if b.get("field") == "window_days"],
                   "revised": T.describe(iv), "revised_interval": key, "status": "confirmed" if confirmed else "proposed", "proposed_by": self._actor(),
                   "confirmed_by": self._actor() if confirmed else None, "plan_version": self.ws.version, "intent_version": None}
            r.setdefault("revisions", []).append(rev)
            made.append(rev)
        if not made:
            return ""
        if confirmed:
            gov["intent_version"] += 1
            for v in made:
                v["intent_version"] = gov["intent_version"]
            self.ws.decide("user", f"confirmed revision of {column}: {made[0]['revised']} supersedes “{made[0]['quote'][:90]}” (intent v{gov['intent_version']})")
            return f"**Revision recorded (intent version {gov['intent_version']}):** you had written “{made[0]['quote'][:120]}”; your confirmed decision for `{column}` is now {made[0]['revised']}. The original words are kept in the record."
        self.ws.decide("user", f"proposed revision of {column}: {made[0]['revised']} (not confirmed; the requirement “{made[0]['quote'][:90]}” stays in force)")
        return (f"**This differs from what you wrote** (“{made[0]['quote'][:120]}”). It is recorded as a proposed revision and the requirement you wrote stays in force until you confirm it "
                f"(confirm_revision), so the query cannot be built from it yet.")

    @serialized
    def confirm_revision(self, revision_id: str | None = None) -> dict:
        """V1.2 (B): the user's explicit confirmation of proposed typed revisions (all, or one by id). Each supersedes only its own requirement and column; every pending approval
        is invalidated; the intent version rises once; the next approval binds to it. No model call."""
        def step():
            if self._in_model_turn:                                    # V1.2.1 (D-2): confirmation is the user's act; no model action reaches it
                return {"action": "refused", "reason": "a model turn cannot confirm a revision"}
            ws, st = self.ws, self.ws.requirements
            todo = [(r, v) for r in st["items"] for v in r.get("revisions") or [] if v["status"] == "proposed" and (revision_id in (None, v["id"]))]
            if not todo or not ws.plan:
                ws.say("assistant", "There is no proposed revision to confirm.")
                return {"action": "nothing_to_confirm"}
            cols = {c["name"]: c for c in ws.plan["columns"]}
            done = []
            for r, v in todo:
                iv = R.interval_of(cols[v["column"]]) if v["column"] in cols else None
                if iv is None or R.interval_key(iv) != v["revised_interval"]:
                    v["status"] = "void"                                  # the plan moved on since: this proposal no longer describes it
                    continue
                v["status"], v["confirmed_by"] = "confirmed", self._actor()
                done.append(v)
            if not done:
                ws.say("assistant", "The plan changed since that revision was proposed, so it no longer applies. Nothing was confirmed.")
                return {"action": "revision_void"}
            gov = self._gov()
            gov["intent_version"] += 1
            for v in done:
                v["intent_version"] = gov["intent_version"]
            self._drop_pending()
            ws.decide("user", "confirmed revision " + ", ".join(f"{v['id']} ({v['column']}: {v['revised']})" for v in done) + f" (intent v{gov['intent_version']})")
            said = self._user_messages()
            items = R.reconcile(st["items"], [], said, ws.plan, C.projection(ws.plan, self.disc))
            st.update(items=items, plan=_core(ws.plan), through=max(said, default=-1))
            st["snapshots"][_core(ws.plan)] = copy.deepcopy(items)
            ws.say("assistant", f"**Confirmed (intent version {gov['intent_version']}):** " + "; ".join(f"`{v['column']}` is {v['revised']}, superseding “{v['quote'][:100]}”" for v in done)
                   + ". Earlier approvals no longer apply; ask for the query again and approve that one." + (f"\n\n{R.summary(items)}" if R.summary(items) else ""))
            return {"action": "revision_confirmed", "intent_version": gov["intent_version"]}
        return self._guarded(step)

    def _restated(self) -> list[str]:
        """A revision that changes nothing: if what the user said is already in the plan, acknowledge it; nothing is regenerated."""
        items = self._check_requirements(self.ws.plan)
        open_ = R.open_mandatory(items)
        if open_:
            return ["your changes object does not alter the plan at all, but these requests are not met yet: "
                    + "; ".join(f'"{r["quote"]}"' for r in open_) + ". Put the complete new definition in change_columns, or change the population or grain"]
        if doubts := R.to_confirm(items):                  # M24: not established that the plan does it, so it is not said to be "already in the plan"
            self.ws.say("assistant", "Nothing in the plan changed. The automatic check could not confirm that the plan already does: "
                        + "; ".join(f'"{r["quote"]}"' for r in doubts) + ". Say exactly what to change, ask me to fix the open items, or edit the plan yourself.\n\n"
                        + R.summary(items))
            return []
        self.ws.say("assistant", "That is already in the plan, so nothing needed to change.\n\n" + R.summary(items))
        return []

    def _generate(self, experimental: bool = False) -> dict:
        ws = self.ws
        plan, problems = C.check_plan(ws.plan, self.disc)
        if problems:
            ws.say("assistant", "The plan can no longer be built: " + "; ".join(problems))
            return {"action": "invalid_plan", "problems": problems}
        items = self._check_requirements(plan)                   # M24 (B3): no automatic correction at build time; open items are reported
        open_ = R.open_mandatory(items)
        if not open_ and self.operators and not experimental and (why := K.unsupported(plan, self.disc)):
            ws.say("assistant", "I have not built this plan: " + self._computed_by(plan).split("\n", 1)[1].strip())
            return {"action": "unsupported_definition", "why": why}
        if open_ and not self._accepted(plan, open_):
            self.blocks.append({"version": ws.version, "open": [{"quote": r["quote"], "status": r["status"], "plan_does": r["plan_does"]} for r in open_]})
            ws.say("assistant", "I have not written the SQL, because the plan does not yet do everything you asked.\n\n" + R.summary(items)
                   + "\n\nTell me how to change it, ask me to fix the open items, edit the plan yourself, tell me to drop that request, or accept it as a partial plan.")
            return {"action": "incomplete"}
        self._drop_pending()
        ws.invalidate("sql", "new SQL was requested")
        ws.plan_confirmed = True
        ws.decide("user", "confirmed the plan and asked for SQL")
        bound = sha(_core(ws.plan))                            # the approval is for this SQL, written for the plan as saved (what approve() compares it with)
        try:
            run, found, not_compiled = self._compute(plan, items, bound, experimental)
        except OperatorsUnavailable as e:
            ws.plan_confirmed = False
            ws.say("assistant", "I have not built this plan: the reviewed operators could not produce an approvable statement for it ("
                   + "; ".join(e.reasons)[:400] + "). **Nothing was run and no model wrote SQL.**\n\n**What you can do:**\n"
                   + "".join(f"- {t}\n" for t in dict.fromkeys(K.suggestion(r) for r in e.reasons) if t)
                   + "- revise the plan and build again, or ask for the **experimental** model-written SQL (checked after it runs; withheld if it cannot be verified)")
            ws.decide("consultant", "stopped: the reviewed operators failed and no experimental opt-in was given")
            return {"action": "operators_failed", "why": e.reasons}
        traced = R.with_sql_evidence(copy.deepcopy(items), D.lineage(run.sql, self.engine.tables) if run.state == AWAITING else {})
        ws.put("sql", {"run_id": run.run_id, "intent_version": self._gov()["intent_version"], "sql": run.sql, "plan": plan, "requirements": traced, "left_out": [r["quote"] for r in open_],
                       "computation": "model_sql" if not_compiled else "reviewed_operators", "not_compiled": not_compiled,
                       "experimental": bool(not_compiled and self.operators)})
        self._report_run(run)
        if run.state == AWAITING:
            ws.say("assistant", "**How it is computed:** every column by the application's **reviewed operators**, straight from the definitions in the plan. No model wrote "
                   "this SQL; approving runs exactly this statement." if not not_compiled else
                   ("**How it is computed (experimental):** you asked for model-written SQL because the reviewed operators do not cover " if self.operators else
                    "**How it is computed:** the reviewed operators do not cover ") + "; ".join(not_compiled[:3]) + (" (and more)" if len(not_compiled) > 3 else "")
                   + ". So the SQL below was **written by the model**; after it runs, every column is checked against its definition, and the result is withheld if any column "
                   "cannot be.")
        if run.state == AWAITING and (doubts := R.to_confirm(items)):
            ws.say("assistant", "**Please confirm before approving** (the automatic check could not confirm these; they do not block the build):\n"
                   + "\n".join(f'- "{r["quote"]}": {r["plan_does"]}' for r in doubts))
        if found:
            ws.say("assistant", "**Check this query before approving it:** " + "; ".join(found) + ".")
        guessed = R.assumed(plan, items) if run.state == AWAITING else []
        if guessed:                                            # consequential choices the user's recorded words do not state: approving is confirming them
            ws.say("assistant", "**You did not state these choices; approving confirms them** (say what to change if any is wrong):\n" + "\n".join(f"- {x}" for x in guessed))
        look = sqlchecks.cautions(run.sql, self.engine.tables, self.disc.sem, plan) if run.state == AWAITING else []
        if look:
            ws.say("assistant", "**Worth a second look before you approve it:** " + "; ".join(look) + ".")
        return {"action": "extract"}

    def _computed_by(self, plan: dict) -> str:
        """How the plan would be computed, said BEFORE anything is built: by the reviewed operators, or which columns they cannot compute, why, and what would."""
        if not self.operators:
            return ("**How it would be computed:** governed model-written SQL (the reviewed operators are switched off in this mode); every column is checked after "
                    "the query runs and the result is withheld if a column cannot be verified.")
        why = K.unsupported(plan, self.disc)
        if not why:
            return "**How it would be computed:** every column by the application's reviewed operators, straight from the definitions above."
        lines = []
        for w in why:
            tip = K.suggestion(w)
            lines.append(f"- {w}" + (f". What would work: {tip}" if tip else ""))
        return ("**The reviewed operators cannot compute this plan as it stands:**\n" + "\n".join(lines)
                + "\n\nI will not build it like this. Revise the definition (see above), or ask for the **experimental** model-written SQL, which is checked after "
                "it runs and withheld if it cannot be verified.")

    def _compute(self, plan: dict, items: list, bound: str, experimental: bool = False):
        """(run awaiting approval, problems found in it, why the reviewed operators do not cover the plan). Reviewed operators when every column is one of their
        families (no model call); otherwise the governed model-written SQL with its one rewrite."""
        not_compiled = K.unsupported(plan, self.disc) if self.operators else ["computation by the reviewed operators is switched off"]
        if not_compiled and self.operators and not experimental:
            raise OperatorsUnavailable(not_compiled)
        if not not_compiled:
            try:
                sql = K.compile_plan(plan, self.disc)
            except Exception as e:  # noqa: BLE001  - never silently: the reason is shown and the model path is used
                not_compiled = [f"the reviewed operators failed on this plan ({str(e)[:120]})"]
            else:
                run = self.qa.submit(f"Reviewed operators for: {C.describe_plan(plan, self.disc)}", sql, context=bound)
                found = sqlchecks.problems(run.sql, self.engine.tables, self.disc.sem, plan) if run.state == AWAITING else []
                if run.state == AWAITING and not found:
                    self.ws.decide("consultant", "computed the plan with the reviewed operators (no model-written SQL)")
                    return run, [], []
                self.qa.reject(run.run_id)
                not_compiled = [f"the reviewed operators' statement was refused ({'; '.join(found)[:160] or (run.error or {}).get('message', '')[:160]})"]
        if self.operators and not experimental:                # a compile failure or a refused compiled statement: fail closed, never fall back to a model
            raise OperatorsUnavailable(not_compiled)
        request = C.extraction_request(plan, self.disc, R.for_sql(items))
        run = self._model_dataset_sql(request, bound, experimental)
        found = sqlchecks.problems(run.sql, self.engine.tables, self.disc.sem, plan) if run.state == AWAITING else []
        if found:                                              # one rewrite with the specific mistakes, before the user is asked to approve
            self.qa.reject(run.run_id)
            self.ws.decide("consultant", "rewrote the SQL before approval: " + found[0][:200])
            run = self._model_dataset_sql(request + "\n\nA previous attempt had these mistakes. Write the SQL again without them:\n- " + "\n- ".join(found), bound, experimental)
            found = sqlchecks.problems(run.sql, self.engine.tables, self.disc.sem, plan) if run.state == AWAITING else []
        return run, found, not_compiled

    def _model_dataset_sql(self, request: str, bound: str, experimental: bool):
        """THE only place a model is asked to write dataset SQL. In the default mode (reviewed operators on) it requires the user's explicit experimental
        opt-in for this build; in the governed-model mode (operators off) it is the normal path."""
        if self.operators and not experimental:
            raise OperatorsUnavailable(["model-written dataset SQL needs your explicit request for the experimental path"])
        return self.qa.ask(request, context=bound)

    def _said(self, default: str = "") -> str:
        return next((m["text"] for m in reversed(self.ws.messages) if m["role"] == "user"), default)

    def _direct(self, question: str):
        """A question about the source data: the M21 engine writes the query, an independent check compares it with the question (one rewrite),
        and the user approves it. A side lookup: the plan and dataset are untouched."""
        self._drop_pending("lookup")
        said = self._said(question)
        words = f"\n\nThe user's exact words: \"{said[:400]}\". Apply no filter that these words do not ask for."
        definitions = self.disc.definitions(question)
        request = f"{question}{words}\n\nData definitions (reference, not part of the question):\n{definitions}"
        run = self.qa.ask(request)
        doubt = ""
        if run.state == AWAITING:
            doubt = questions.judge(self._model, question, said, "SOURCE DATA (PostgreSQL):\n" + definitions, run.sql)
            if doubt:
                self.qa.reject(run.run_id)
                self.ws.decide("consultant", "rewrote a query before approval: " + doubt[:200])
                run = self.qa.ask(request + f"\n\nA reviewer rejected a previous query: {doubt} Write the correct query.")
                doubt = questions.judge(self._model, question, said, "SOURCE DATA (PostgreSQL):\n" + definitions, run.sql) if run.state == AWAITING else ""
        doubt = "an independent check questioned whether this query answers your question; review the SQL before approving it" if doubt else ""    # the objection's own words are not shown
        self.ws.put("lookup", {"run_id": run.run_id, "sql": run.sql, "question": question, "result": None, "doubt": doubt})
        self._report_run(run)
        if run.state == AWAITING:
            self.ws.say("assistant", "Approving runs **this query alone**, read-only, exactly as shown; nothing else is read. Its answer is **executed, not "
                        "verified**: it is the database's result for this SQL, not checked against your question or the data definitions after it runs. "
                        "A checked result needs a dataset built from a confirmed plan.")
        if doubt:
            self.ws.say("assistant", f"**Check this query before approving it:** an independent check says it may not answer your question: {doubt}")

    def _ask_dataset(self, question: str):
        """A question about the extracted rows: answered in the sandbox, without a new approval and without touching the database."""
        ds, plan = self.ws.get("dataset"), self.ws.get("sql")["plan"]
        version = self.ws.artifacts["dataset"]["version"]
        image = self.registry.image(ds, sandbox.build)
        df = D.frame(ds["columns"], ds["rows"])
        history = [a for a in self.ws.answers if a.get("dataset") == ds["run_id"]]
        res = questions.ask_dataset(self._model, image, questions.describe(plan, df), question, self._said(question), history)
        if res["status"] == "needs_other_data":
            why = ""                                   # what the writer said was missing is its own prose about the data: not shown
            self.ws.say("assistant", f"I cannot answer that from your dataset{why}, so I wrote a query on the source data instead. "
                        "It reads beyond your dataset, so it needs your approval.")
            self._direct(question)
            return
        if res["status"] == "failed":
            self.ws.say("assistant", f"I could not compute that from your dataset: {res['reason']}. Nothing was changed. Rephrase it, or ask me to query the source data.")
            return
        self.ws.answers.append({"scope": "dataset", "dataset": ds["run_id"], "delivery": (self._current_delivery() or {}).get("id", ""), "approval": ds["approval"], "version": version, "question": question, "sql": res["sql"],
                                "columns": res["columns"], "rows": res["rows"], "doubt": "an independent check questioned whether this query answers your question; review the SQL" if res.get("doubt") else "", "message": len(self.ws.messages)})
        if ds.get("truncated"):
            complete = f"**The dataset was cut off at {len(df):,} rows, so these figures describe only those rows, not the whole population.**"
        elif not ds.get("complete", True):
            complete = f"**This dataset is not established to be the whole result ({ds.get('incomplete_reason') or 'it failed its completeness checks'}), so these figures describe only the rows delivered.**"
        else:
            complete = "The dataset is complete."
        shown = len(res["rows"][:15])
        more = f" Only the first {shown} result rows are shown." if res["result_truncated"] or len(res["rows"]) > shown else ""
        parts = [markdown_table(D.frame(res["columns"], res["rows"][:15])) if res["rows"] else "_No rows match._",
                 f"_From **your extracted dataset** (version {version}): {len(df):,} rows; population: {P.population(plan)}. {complete}{more} "
                 "The source database was not queried._"]
        parts += self._zero_notes(plan, res["sql"], df)
        if self.ws.answers[-1]["doubt"]:
            parts.append(f"**Check this:** an independent check says the query may not answer your question: {self.ws.answers[-1]['doubt']}")
        parts.append(f"```sql\n{res['sql']}\n```")
        self.ws.say("assistant", "\n\n".join(x for x in parts if x))

    def _zero_notes(self, plan: dict, sql: str, df) -> list[str]:
        """When a query uses a column where "no history" matters, say how many rows have none: a 0 there mixes "none happened" with
        "no history", and an empty value is not a zero."""
        out = []
        for col in plan.get("columns", []):
            if not re.search(rf"\b{re.escape(col['name'])}\b", sql):
                continue
            if col.get("when_no_rows") == "null" and col["name"] in df.columns and df[col["name"]].isna().any():
                out.append(f"_{int(df[col['name']].isna().sum()):,} rows have no value for {col['name']} (nothing on record); that is not the same as 0._")
            if col.get("when_no_rows") != "zero":
                continue
            for t, k in (plan.get("coverage") or {}).items():
                if any(s.startswith(t + ".") for s in col["sources"]) and k < (plan.get("population_count") or 0):
                    out.append(f"_{plan['population_count'] - k:,} of these rows have no {t} records at all; their {col['name']} is 0 by definition, "
                               "so a zero mixes 'none happened' with 'no history'._")
        return out[:2]

    def _report_run(self, run):
        if run.state == AWAITING:
            conditions = P.sql_conditions(run.sql or "")
            self.ws.say("assistant", "I have written the query. Nothing has run on your behalf yet: review the SQL and approve it to execute (read-only)." +
                        (("\n\n**Conditions this query applies** (read from the SQL):\n" + "\n".join(f"- `{c}`" for c in conditions)) if conditions else ""))
        elif run.state == CLARIFY:
            self.ws.say("assistant", "Before writing the query I need one clarification: please state exactly which population, columns and period you want.", kind="question")
        elif run.state == DECLINED:
            self.ws.say("assistant", "The query engine declined this request: it cannot be answered from your authorized data.")
            self.ws.say("assistant", "Nothing was run. Ask for something the data can show, or ask what it can support.", kind="limitation")
        elif run.state == FAILED:
            self.ws.say("assistant", f"I could not produce a working query ({run.error['kind']}). You can retry.")

    def run(self):
        """The QA run behind the current dataset SQL, or None (stale artifacts are not returned)."""
        sql = self.ws.get("sql")
        return self.qa.runs.get(sql["run_id"]) if sql else None

    def lookup_run(self):
        """The QA run behind the current side question, or None."""
        look = self.ws.get("lookup")
        return self.qa.runs.get(look["run_id"]) if look else None

    def pending(self):
        """The run waiting for the user (approval or clarification), side question first."""
        for run in (self.lookup_run(), self.run()):
            if run and run.state in (AWAITING, CLARIFY):
                return run
        return None

    def _artifact_of(self, run_id: str):
        for name in ("sql", "lookup"):
            a = self.ws.get(name)
            if a and a["run_id"] == run_id:
                return name, a
        return None, None

    @serialized
    def clarify(self, text: str) -> dict:
        run = self.pending()
        if not run or run.state != CLARIFY:
            return {"action": "nothing_to_clarify"}
        self.ws.typed.append(len(self.ws.messages))
        self.ws.say("user", text)
        self.ws.decide("user", f"clarified: {text[:200]}")

        def step():
            self.qa.reply(run.run_id, text)
            self._artifact_of(run.run_id)[1]["sql"] = run.sql
            self._report_run(run)
            return {"action": "clarified"}
        return self._guarded(step)

    @serialized
    def retry_sql(self, run_id: str | None = None) -> dict:
        run = self.qa.runs.get(run_id) if run_id else self.run()
        if not run or not self._artifact_of(run.run_id)[0]:
            return {"action": "nothing_to_retry"}

        def step():
            kind, art = self._artifact_of(run.run_id)
            if art.get("computation") == "reviewed_operators":       # the same statement again: the operators are deterministic, no model is asked
                new = self.qa.submit(run.question, K.compile_plan(art["plan"], self.disc), context=run.context)
                art.update(run_id=new.run_id, sql=new.sql)
                self._report_run(new)
                return {"action": "retried"}
            if kind == "sql" and self.operators and not art.get("experimental"):    # model-written DATASET SQL is retried only under its own opt-in (a direct
                                                                                        # source lookup is model-written by design and is not dataset SQL)
                self.ws.say("assistant", "I have not retried: this query was not written by the reviewed operators and you did not ask for the experimental "
                            "model-written SQL. Nothing was run. Build the plan again, or ask for the experimental path.")
                return {"action": "refused", "reason": "experimental_opt_in_required"}
            new = self.qa.retry(run.run_id)
            art.update(run_id=new.run_id, sql=new.sql)
            self._report_run(new)
            return {"action": "retried"}
        return self._guarded(step)

    @serialized
    def reject(self, run_id: str | None = None):
        run = self.qa.runs.get(run_id) if run_id else self.run()
        if run and run.state == AWAITING:
            self.qa.reject(run.run_id)
            self.ws.decide("user", "rejected the SQL")
            prior = self._bring_prior_back() if self._artifact_of(run.run_id)[0] == "sql" else None
            self.ws.say("assistant", "Rejected; nothing was executed. Tell me what to change." +
                        (f" Your earlier dataset {prior['id']} for this same plan is on screen again, unchanged." if prior else ""))
            self._save()

    @serialized
    def approve(self, run_id: str | None = None) -> dict:
        """Execute the approved SQL. For the dataset query: validate, profile and advise. `run_id` is the run the user was looking at.
        The approved statement and every check of its result read ONE consistent state of the source (engine.snapshot), closed before guidance is written."""
        snapshot = contextlib.ExitStack()
        if hasattr(self.engine, "snapshot"):
            snapshot.enter_context(self.engine.snapshot())
        try:
            return self._approve(run_id, snapshot)
        finally:
            snapshot.close()

    def _approve(self, run_id: str | None, snapshot) -> dict:
        if run_id is None:
            current = self.pending() or self.run() or self.lookup_run()
            run_id = current.run_id if current else ""
        kind, art = self._artifact_of(run_id)
        run = self.qa.runs.get(run_id) if kind else None
        if art is not None and art.get("intent_version", 0) != self._gov()["intent_version"]:
            run = None                                                  # V1.2 (B): written for an earlier intent version; its approval can no longer be given
        if run is None:
            return {"action": "stale", "message": "that query belongs to an earlier version of the plan and can no longer be approved"}
        if run.approval and run.approval.consumed:                  # an approval is single-use: pressing the button again must not run, read, deliver or replace anything
            self.ws.say("assistant", "That approval was already used (the query ran once). Nothing was run again and nothing changed.")
            self._save()
            return {"action": "replayed"}
        t = {"kind": kind}
        self.timings.append(t)
        lap = self._lap(t)
        relations = C.relations_of_plan(art["plan"], self.disc) if kind == "sql" else set()
        # what verification may read besides the approved statement: the approved plan's analytical scope; a direct source question: NOTHING, whatever its
        # shape (M22.4-R2: no scope is ever derived from a direct statement's SQL)
        within = S.of_plan(art["plan"], self.disc) if kind == "sql" else AUTH.EXACT
        # provenance is the route that produced the statement, bound into the approval (origin) - never SQL equality alone; identity to the compiler's output is
        # required as well. Model-written SQL that happens to equal it keeps the model path's checks and review.
        operators = (kind == "sql" and run.approval is not None and run.approval.origin == AUTH.REVIEWED_OPERATORS
                     and D.computed_by_operators(art["plan"], run.sql, self.disc))
        try:
            self.qa.approve(run.run_id, principal=self.qa.principal, sql=run.sql, relations=relations,
                            context=sha(_core(self.ws.plan)) if kind == "sql" else None, scope=within, review=not operators)
            lap("execute")
        except ApprovalError as e:
            self.ws.say("assistant", f"Approval refused ({e.reason}): {e}")
            self._save()
            return {"action": "refused", "reason": e.reason}
        if run.state == REVISED:
            new = self.qa.runs[run.successor]
            art.update(run_id=new.run_id, sql=new.sql)
            self.ws.decide("consultant", "verification found a defect; a corrected query needs approval")
            self.ws.say("assistant", "I ran the query you approved, and checking its result showed a problem: " + " ".join(new.defects) +
                        "\n\nI have **not** run the corrected query and have not shown the faulty result. Review the new SQL and approve it if it is right.")
            self._save()
            return {"action": "revised"}
        if run.state != PUBLISHED:
            prior = self._bring_prior_back() if kind == "sql" else None
            self.ws.say("assistant", f"The query did not complete: {(run.error or {}).get('message', run.state)}. You can retry." +
                        (f" Your earlier dataset {prior['id']} for this same plan is on screen again, unchanged." if prior else ""))
            self._save()
            return {"action": "failed", "error": (run.error or {}).get("message", "")}
        self.ws.decide("user", "approved the SQL")
        pub = run.publication
        df = D.frame(pub.columns, pub.rows)
        t["rows"] = len(df)
        lap("to_dataframe")
        if kind == "lookup":
            art["result"] = {"columns": list(df.columns), "rows": pub.rows, "sql": pub.sql, "truncated": pub.truncated}
            self.ws.answers.append({"scope": "all_data", "question": art["question"], "sql": pub.sql, "columns": list(df.columns), "rows": pub.rows[:200],
                                    "doubt": art.get("doubt", ""), "message": len(self.ws.messages),
                                    "verification": "executed_not_verified"})     # a direct answer is never a verified result (M22.4-R2)
            sizes = self.disc.facts()
            rows_of = {t: f["rows"] for t, f in sizes.get("tables", {}).items()}
            rows_of["hc.application"] = sizes.get("applicants")
            read = ", ".join(f"{t} ({rows_of[t]:,} rows)" if rows_of.get(t) else t for t in sorted(D.tables_read(pub.sql)))
            complete = "**The result was cut off at the row limit, so it is incomplete.**" if pub.truncated else "The result is complete."
            complete += (" **Executed, not verified:** this is the database's result for the SQL you approved, run alone; nothing checked it against your "
                         "question or the data definitions afterwards. Only a dataset built from a confirmed plan is verified.")
            more = f" Showing the first 15 of {len(df):,} result rows." if len(df) > 15 else ""
            self.ws.say("assistant", "Here is the answer.\n\n" + markdown_table(df.head(15)) +
                        f"\n\n_From the **source data** ({read}), read just now, not from your extracted dataset. {complete}{more}_\n\n```sql\n{pub.sql}\n```")
            self._save()
            return {"action": "answered"}
        # The fetched rows are STAGED: they are not the workspace's dataset, nothing can export, query, profile or cite them, and no delivery exists, until every check has
        # run. A failure at any point withholds them entirely and leaves the workspace as it was.
        staged = {"columns": list(df.columns), "rows": pub.rows, "n_rows": len(df), "sql": pub.sql, "truncated": pub.truncated, "complete": not pub.truncated,
                  "row_limit": pub.provenance.get("row_limit"), "incomplete_reason": pub.provenance.get("incomplete_reason", ""),
                  "approval": pub.provenance["approval_digest"], "schema_fingerprint": pub.provenance["schema_fingerprint"], "run_id": run.run_id}
        plan = art["plan"]
        try:
            with self.qa.granted(run, relations):              # the checks read the source again, admitted by the gateway only inside this approval's scope (each statement is audited)
                self._measure(plan)
                v = D.validate(plan, pub.sql, df, pub.truncated, self.engine, self.disc)
                try:
                    v["methodology"] = M.assess(plan, pub.sql, v, self.disc, plan.get("coverage"))
                except Exception:  # noqa: BLE001
                    log.exception("methodology assessment failed")
            t.update({f"validate.{k}": x for k, x in v.get("timings", {}).items()})
            lap("validate")
            # a complete result must be positively certified; only a bounded preview (explicitly unvalidated) may fail `complete_result` or leave checks open, and it may fail nothing else
            blocking = set(v["failed"]) - {"complete_result"} if pub.truncated else set(v["failed"]) | set(v["unestablished"])
            if blocking:
                raise ValidationFailed(v)
            staged["profile"] = D.profile(plan, df, self.disc)
            lap("profile")
            staged["complete"], staged["incomplete_reason"] = D.completeness(pub.truncated, v, staged["incomplete_reason"])
            staged["validated"] = bool(v["ok"])
            staged["preview"] = bool(pub.truncated)                         # an intentional bounded preview: explicitly incomplete, never a validated delivery
            self._publish(art, staged, v)                    # the one step that changes the workspace: all of it, or none of it
        except ValidationFailed as e:
            self.last_withheld = {"failed": list(v["failed"]), "unestablished": list(v["unestablished"]), "checks": [{"id": c["id"], "status": c["status"], "detail": c["detail"]} for c in v["checks"]]}
            return self._withhold(run, "failed validation", "; ".join(e.reasons), reasons=e.reasons)
        except Exception as e:  # noqa: BLE001
            log.exception("extraction withheld")
            return self._withhold(run, type(e).__name__, str(e)[:200])
        data = staged
        passed = sum(c["status"] == "pass" for c in v["checks"])
        if data["truncated"]:
            cut = (f" **This dataset is INCOMPLETE:** the result was cut at the limit of {data['row_limit']:,} rows ({data['incomplete_reason'] or 'row limit'}), so these are only the "
                   f"first {len(df):,} rows and an export of them is not the dataset you asked for. Narrow the population, or ask for it in parts.")
        elif not data["complete"]:
            cut = f" **This dataset is INCOMPLETE:** {data['incomplete_reason']}. It is not the dataset you asked for; an export of it is marked incomplete."
        else:
            cut = " It is the whole result."
        self.ws.say("assistant", f"Extracted {len(df):,} rows.{cut} {passed} of {len(v['checks'])} checks passed." +
                    ("" if v["ok"] else " **Failed: " + ", ".join(v["failed"]) + "** - see the details before using this data.") +
                    (" " + P.verification(v) if v["ok"] else "") +
                    ("" if v["ok"] or not v["unestablished"] else " **Not established for this preview:** " + "; ".join(
                        f"{c['id']}: {c['detail'][:140]}" for c in v["checks"] if c["id"] in v["unestablished"]) + ". It is unvalidated and no figures are taken from it."))
        self._save()
        lap("save")
        snapshot.close()                                     # no source transaction is held while the model writes guidance
        out = self.advise()
        lap("guidance")
        log.info("after approval: %s", json.dumps(t))
        return out

    def _publish(self, art: dict, staged: dict, validation: dict) -> None:
        """Make a validated extraction the workspace's dataset and register it as a delivery. Atomic: if anything fails the workspace, the register and the retained
        artifacts are exactly what they were before, and the exception goes to the caller."""
        ws, reg = self.ws, self.registry
        before = (copy.deepcopy(ws.artifacts), len(ws.deliveries), dict(reg.kept), dict(reg.images))
        try:
            ws.put("dataset", staged)
            ws.put("validation", validation)
            self._register_delivery(art, staged, validation)
        except Exception:
            ws.artifacts = before[0]
            del ws.deliveries[before[1]:]
            reg.kept.clear()
            reg.kept.update(before[2])
            reg.images.clear()
            reg.images.update(before[3])
            raise

    def _bring_prior_back(self) -> dict | None:
        """A new query for the plan on screen hid its dataset while it was pending. If the query fails, is rejected or is withheld, the newest delivery that is still valid for this
        same plan is on screen again (None: there is none, and no dataset is active). A delivery of an earlier plan is never put back as this plan's result."""
        prior = self.plan_delivery(self.ws.plan) if self.ws.plan else None
        if prior and (self._current_delivery() or {}).get("id") != prior["id"]:
            self._install(prior)
        return prior

    def _withhold(self, run, kind: str, detail: str, reasons: list[str] | None = None) -> dict:
        """An approved extraction that could not be checked or published: its rows are discarded (never shown, queried, exported, profiled, cited or registered). The delivery
        for the plan on screen that was valid before comes back; a failed first extraction leaves no dataset active."""
        ws = self.ws
        run.publication = None
        prior = self._bring_prior_back()
        why = (" It failed these checks: " + "; ".join(reasons) + ".") if reasons else ""
        ws.say("assistant", f"The query ran, but its result could not be delivered ({kind}).{why} I have **withheld it entirely**: nothing from it was kept, shown, exported or delivered. " +
               (f"Your earlier dataset {prior['id']} for this same plan is on screen again, unchanged." if prior else
                "No dataset is active" + (f"; your earlier deliveries ({', '.join(d['id'] for d in ws.deliveries)}) belong to earlier plans and can be brought back from the list." if ws.deliveries else "."))
               + self._next_steps(reasons or [detail]))
        self._save()
        return {"action": "unverified", "error": detail}

    def _next_steps(self, reasons: list[str]) -> str:
        """What the user can do about a withheld result, from its reasons (M23: Phase E's withheld messages named checks but no way forward)."""
        art, steps = self.ws.get("sql") or {}, []
        plan = art.get("plan") or self.ws.plan
        uncomputable = K.unsupported(plan, self.disc) if plan and self.operators else []
        for w in uncomputable:
            tip = K.suggestion(w)
            steps.append(f"{w}" + (f": {tip}" if tip else ""))
        if not steps:
            for r in reasons:
                tip = K.suggestion(r)
                if tip and tip not in steps:
                    steps.append(tip)
        if art.get("computation") == "model_sql":
            steps.append("this result came from model-written SQL, which is checked against the definitions after it runs; a definition the reviewed operators compute "
                         "is certified without that step" if not uncomputable else "after revising, build again: the reviewed operators will compute it")
        steps.append("your plan is unchanged: tell me what to change and build again, or ask what this data can support")
        return "\n\n**What you can do:**\n" + "\n".join(f"- {x[0].upper()}{x[1:]}" for x in dict.fromkeys(steps))

    def _measure(self, plan: dict):
        """Exact population size and history coverage of an approved plan (needs its grant)."""
        try:                                                   # an optional diagnostic (coverage family): refused, it is simply not reported
            plan["population_count"] = self.disc.count_population(plan.get("population_filter", ""), C.population_table(plan))
        except ProbeRefused as e:
            log.info("population size not counted: %s", str(e)[:160])
        plan["coverage"] = M.coverage(plan, self.disc)
        if self.ws.plan and _core(self.ws.plan) == _core(plan):
            self.ws.plan.update(population_count=plan.get("population_count"), coverage=plan["coverage"])

    @staticmethod
    def _lap(into: dict):
        last = [time.perf_counter()]

        def lap(name: str):
            now = time.perf_counter()
            into[name], last[0] = round(now - last[0], 2), now
        return lap

    def _unplanned(self, ds: dict | None = None, plan: dict | None = None, v: dict | None = None) -> list[str]:
        """Columns of the delivered dataset that are not in the plan (nobody defined, approved or checked them)."""
        ds = ds or self.ws.get("dataset")
        if not ds:
            return []
        v = v or self.ws.get("validation") or {}
        if "unplanned" in v:
            return list(v["unplanned"])
        plan = plan or (self.ws.get("sql") or {}).get("plan")
        want = set(C.expected_columns(plan, self.disc)) if plan else set(ds["columns"])
        return [c for c in ds["columns"] if c not in want]

    def _guide(self, topics: list[str], lead: str) -> None:
        """A methodology question the system knows how to answer: what was observed (computed from this data), what is recommended and what is not established are
        written by code and shown apart. The model only chooses the topics and may add one introductory sentence."""
        ws = self.ws
        ds, v, art = ws.get("dataset"), ws.get("validation"), ws.get("sql")
        plan = art["plan"] if art else ws.plan
        topics = [t for t in dict.fromkeys(topics) if t in M.TOPICS] or list(M.TOPICS)
        df = assessment = opts = facts = None
        if ds and v and art:
            df = D.frame(ds["columns"], ds["rows"])
            profile = M.planned_only(ds["profile"], self._unplanned(ds, plan, v))
            keys, cover = C.keys_of(plan, self.disc), plan.get("coverage") or {}
            facts = M.facts(plan, df, profile, v, cover, keys)
            assessment = v.get("methodology") or M.assess(plan, ds["sql"], v, self.disc, cover)
            opts = M.options(plan, df, profile, v, cover, keys)
        else:
            v = None
        answers = M.topic_answers(topics, plan, df, v, assessment, opts, self.disc, facts)
        ws.say("assistant", M.render_guide(answers))         # all of it is written by code; the model's introductory sentence is not shown

    @serialized
    def advise(self) -> dict:
        """Guidance in four parts: observed facts and the assessment (code), recommendations (model choices among code-computed options, screened),
        next steps (model, screened)."""
        ds, v = self.ws.get("dataset"), self.ws.get("validation")
        if not ds or not v:
            return {"action": "no_dataset"}
        plan = self.ws.get("sql")["plan"]
        df = D.frame(ds["columns"], ds["rows"])
        keys = C.keys_of(plan, self.disc)
        cover = plan.get("coverage") or {}
        unplanned = self._unplanned(ds, plan, v)
        profile = M.planned_only(ds["profile"], unplanned)               # a column nobody planned is never a fact, an association or a preparation step
        facts = M.facts(plan, df, profile, v, cover, keys)
        assessment = v.get("methodology") or M.assess(plan, ds["sql"], v, self.disc, cover)
        kind = M.target_kind(plan, df)
        supervised = "possible" if kind and not {"target", "target_derivation"} & set(v["failed"]) else "not possible"
        opts = M.options(plan, df, profile, v, cover, keys)
        if supervised != "possible" and opts["family"] in ("binary", "association", "numeric"):
            opts.update(family="summary", methods=M.METHODS["summary"], validation=M.VALIDATION["summary"], metrics=[])
        sc = self.disc.scope()                          # M24-Q: a line naming data outside the principal's current scope is not sent
        listing = lambda xs: "\n".join(f"- {x}" for x in xs if CX.permits(sc, x, strict=False)) or "- (none)"
        user = (f"OBJECTIVE: {self.ws.objective}\nPLAN: {C.describe_plan(plan, self.disc)}\nSUPERVISED MODELLING: {supervised}\n"
                + (f"UNPLANNED COLUMNS: {', '.join(unplanned)}\n" if unplanned else "") +
                "CHECKS:\n" + listing(f"{c['id']}: {c['status'].upper()} - {c['detail'][:300]}" for c in v["checks"]) +
                "\nFACTS:\n" + listing(f"{f['id']}: {f['text']}" for f in facts) +
                "\nASSESSMENT - verified:\n" + listing(assessment["verified"]) + "\nassumed:\n" + listing(assessment["assumed"]) +
                "\nunresolved:\n" + listing(assessment["unresolved"]) +
                "\nCHOICES - methods:\n" + listing(opts["methods"]) + "\nvalidation:\n" + listing(opts["validation"]) +
                "\nmetrics:\n" + listing(opts["metrics"]) + "\npreparation:\n" + listing(f"{p['id']}: {p['text']}" for p in opts["preparation"]))

        def step():
            raw = self._model([{"role": "system", "content": GUIDANCE_SYSTEM}, {"role": "user", "content": user}], guidance_schema(opts), "guidance")
            g = json.loads(raw)
            recs = {}                                           # the model chooses among the code-computed options; the reasons and next steps it wrote are not shown
            for sec in ("methods", "validation", "metrics"):
                recs[sec] = [{"choice": x["choice"], "why": ""} for x in g.get(sec, [])]
            prep = {p["id"]: p["text"] for p in opts["preparation"]}
            recs["preparation"] = [prep[i] for i in dict.fromkeys(g.get("preparation", [])) if i in prep]
            steps: list[str] = []
            headline = "The dataset is checked."
            if not v["ok"]:
                headline = f"This dataset is an incomplete preview ({', '.join(v['failed'])}) and needs fixing before use."
            removed: list[dict] = []
            out = {"facts": facts, "assessment": assessment, "recommendations": recs, "next_steps": steps, "headline": headline,
                   "supervised_modelling": supervised, "family": opts["family"], "screened": removed}
            self.ws.put("guidance", out)
            self.screened += removed
            self.ws.say("assistant", headline + " The Guidance tab separates what the data shows, what I recommend, "
                        "what the dataset rests on and suggested next steps.")
            self._remember_dataset()
            return {"action": "published", "guidance": True}
        return self._guarded(step)

    # ------------------------------------------------------------------ export
    @serialized(strict=True)
    def export(self) -> bytes:
        """Zip of dataset.csv, query.sql and specification.json for the CURRENT dataset."""
        buf = io.BytesIO()
        self.export_to(buf)
        return buf.getvalue()

    @serialized(strict=True)
    def export_to(self, out) -> None:
        """Write the export to a file object, the rows in chunks. A dataset that was cut at the export limit is written as dataset_INCOMPLETE.csv with a note: it is
        never presented as the dataset."""
        ds = self.ws.get("dataset")
        if not ds:
            raise ValueError("there is no current dataset to export")
        plan = (self.ws.get("sql") or {}).get("plan")
        shown = C.projection(plan, self.disc) if plan else []
        complete = bool(ds.get("complete", not ds.get("truncated")))
        by = {e["name"]: e for e in shown}
        spec = {"objective": self.ws.objective, "workspace_version": self.ws.version, "plan": P.shown(plan), "complete": complete, "incomplete_reason": ds.get("incomplete_reason", ""), "validated": bool(ds.get("validated", False)), "rows": len(ds["rows"]), "row_limit": ds.get("row_limit"),
                "columns": [{"name": c, **({k: by[c][k] for k in ("role", "definition", "sources")} if c in by else {"role": "unplanned", "definition": "", "sources": []})} for c in ds["columns"]],
                "columns_missing_from_the_dataset": [e["name"] for e in shown if e["name"] not in ds["columns"]],
                "requirements": (self.ws.get("sql") or {}).get("requirements", []), "left_out": (self.ws.get("sql") or {}).get("left_out", []),
                "output_contract": ({**({"mode": "exact", "by": plan["output"].get("by"), "columns": [e["name"] for e in shown], "left_out": plan["output"].get("dropped", [])}
                                        if plan and (plan.get("output") or {}).get("mode") == "exact" else {"mode": "open", "columns": [e["name"] for e in shown]}),
                                     **({"grounding": {c["name"]: {k: v for k, v in (c.get("basis") or {}).items() if k != "claimed"} for c in [*plan["columns"], *plan["output"].get("left_out", [])]},
                                         "unmet": plan["output"].get("unmet", []), "excluded": plan["output"].get("excluded", [])} if plan and I.contract_of(plan) else {})}),
                "options_offered": self.ws.options, "decisions": self.ws.decisions, "validation": self.ws.get("validation"), "profile": ds.get("profile"),
                "guidance": self.ws.get("guidance"), "approval_digest": ds["approval"], "delivery": (self._current_delivery() or {}).get("id", ""), "run_id": ds.get("run_id"),
                "schema_fingerprint": ds["schema_fingerprint"], "provenance": provenance.record(self.chat)}
        v = self.ws.get("validation") or {}
        spec["verification"] = {"certified": bool(v.get("ok")), "columns": v.get("coverage", []), "not_established": v.get("unestablished", []), "failed": v.get("failed", []),
                                "computation": {"reviewed_operators": "every column computed by the application's reviewed operators from the confirmed definitions; "
                                                                      "the operators are tested against an independent reference; values are not recomputed at run time",
                                                "model_sql": "SQL written by the model; each column checked against its confirmed definition after execution"}.get(v.get("computation", "model_sql")),
                                "definitions": "as shown in the plan and confirmed by approving it", "match_with_the_requests_wording": "not independently verified",
                                "assumption": "the source did not change between the extraction and the checks"}
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            with z.open("dataset.csv" if complete else "dataset_INCOMPLETE.csv", "w", force_zip64=True) as raw:
                text = io.TextIOWrapper(raw, encoding="utf-8", newline="")
                w = csv.writer(text)
                w.writerow(ds["columns"])
                for i in range(0, len(ds["rows"]), 10000):
                    w.writerows(ds["rows"][i:i + 10000])
                text.flush()
                text.detach()
            z.writestr("query.sql", ds["sql"] + ";\n")
            if not complete:
                z.writestr("README_INCOMPLETE.txt", f"This is NOT the whole dataset: it is not established to be the whole result ({ds.get('incomplete_reason') or 'row limit'}). "
                           f"dataset_INCOMPLETE.csv holds the {len(ds['rows']):,} rows that were delivered. Narrow the population or extract it in parts.\n")
            z.writestr("specification.json", json.dumps(spec, indent=2, default=str))


def markdown_table(df) -> str:
    def f(x):
        if not isinstance(x, float):
            return str(x)
        if x != x:
            return ""
        if x.is_integer():
            return f"{int(x):,}"
        return f"{x:,.0f}" if abs(x) >= 1000 else f"{x:.4g}"            # never scientific notation
    head = "| " + " | ".join(map(str, df.columns)) + " |"
    return "\n".join([head, "|" + "---|" * len(df.columns)] + ["| " + " | ".join(f(x) for x in row) + " |" for row in df.itertuples(index=False)])


def unverified_numbers(text: str, *sources) -> list[str]:
    """Decimal numbers and percentages quoted in the findings that match nothing observed (as a value, a percentage or a rounding of one)."""
    seen: set[float] = set()
    for m in re.finditer(r"-?\d+(?:\.\d+)?", json.dumps(sources, default=str)):
        seen.add(abs(float(m.group())))
    known = sorted(seen | {v * 100 for v in seen})
    out = []
    for tok in re.findall(r"(?<![\w.])\d[\d,]*\.\d+%?|(?<![\w.])\d[\d,]*%", text):
        x = float(tok.rstrip("%").replace(",", ""))
        places = len(tok.rstrip("%").split(".")[1]) if "." in tok else 0
        tol = 0.6 * 10 ** -places
        if not any(abs(x - k) <= tol for k in known):
            out.append(tok)
    return out
