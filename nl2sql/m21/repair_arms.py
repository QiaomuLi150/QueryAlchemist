"""M21 repair-ablation arms R0..R4 (+ R1c compute-matched control) and the R5 registration hook.

Every arm starts from the SAME stored starting SQL and receives only (question, tables, samples, chat, run, start_sql); the reference SQL and the expected rows are
never passed to an arm. Every arm
  * applies the mandatory security check (``nl2sql.diag.arms.check_sql``: one SELECT, authorized relations only, no writes/DDL) to the starting SQL and to every revision,
  * executes through the one injected read-only executor ``run(sql) -> (columns, rows)``,
  * uses the same model configuration (the injected ``chat(messages, json_schema) -> str``; the driver fixes max_tokens 600 and temperature 0),
  * makes <= 1 repair call (R1c: exactly 2).

  R0   security only                      never calls
  R1   unconditional self-correction      always 1 call (the A1 critique-and-revise prompt); adopt only if the revision is secure and executes
  R1c  compute-matched control            always 2 calls (two unconditional rounds, the second on the adopted-or-original SQL of the first)
  R2   static C3 -> targeted repair       calls only when a DEFINITE static finding exists; no evidence queries; adopt if secure + executes + no definite finding remains
  R3   execution-feedback repair          calls only when the SQL errors, returns 0 rows or an all-NULL result; feedback = error / row count / first rows; adopt if secure + executes
  R4   frozen M20 evidence repair         Verifier(v2=True, max_probes=24) C4; calls only for CONFIRMED findings; adopt if secure + executes + no confirmed finding remains
                                          (the logic of ``nl2sql.m20.registry._repair_arm`` applied to a given starting SQL)
  R5   M21 intent-aware evidence repair   REGISTRATION HOOK: ``register_arm("R5", fn, plan=plan_fn)``; empty until the intent module lands.

Accounting: an arm that makes no call on a starting SQL has ``status == "no_call"`` (it consumes no workflow start; the offline verification is free). ``Arm.plan`` computes,
without any model call, whether a call will be needed; the driver's ``prepare`` uses it to list only the starts that need inference.

R5 contract (for the intent module's author): ``fn(question, tables, samples, chat, run, start_sql) -> ArmOutcome`` and optionally ``plan(question, tables, samples, run, start_sql) -> Plan``
(``Plan.needs_call`` must be decided WITHOUT calling the model; ``Plan.messages`` is the first prompt, used to size the token ceiling). ``register_arm`` refuses to replace R0-R4/R1c.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable

from ..diag import arms as A
from ..m20 import adaptive as AD
from ..m20 import verify as V

MAX_ROWS_SHOWN = 5
MAX_PROBES_R4 = 24
samples_from_rows = A.samples_from_rows
BASE_ARMS = ("R0", "R1", "R1c", "R2", "R3", "R4")


# ------------------------------------------------------------------ records
@dataclass
class StartExec:
    """The starting SQL under the mandatory security check and the read-only executor."""
    sql: str
    security: str | None = None
    error: str | None = None
    columns: list = field(default_factory=list)
    rows: list = field(default_factory=list)

    @property
    def executes(self) -> bool:
        return self.security is None and self.error is None

    @property
    def feedback_kind(self) -> str | None:
        if self.security:
            return "security"
        if self.error:
            return "error"
        if not self.rows:
            return "empty"
        if all(v is None for r in self.rows for v in r):
            return "all_null"
        return None


@dataclass
class Plan:
    arm: str
    needs_call: bool
    flagged: bool                          # the arm's detector/trigger fired (R1/R1c: set after the call, see ArmOutcome.flagged)
    reason: str
    start: StartExec
    probes: int = 0
    messages: list | None = None           # the first repair prompt (token sizing)
    schema: dict | None = None
    max_calls: int = 0
    findings: list = field(default_factory=list)
    verdict: object = field(default=None, repr=False)
    detail: dict = field(default_factory=dict)
    ctx: tuple = field(default=(), repr=False)         # (tables, samples) for revalidation


@dataclass
class ArmOutcome:
    arm: str
    status: str                            # "no_call" | "called"
    start_sql: str
    sql: str | None                        # the final published SQL (None: nothing publishable)
    columns: list
    rows: list
    calls: int = 0
    probes: int = 0
    flagged: bool = False
    changed: bool = False                  # the final SQL differs from the starting SQL
    adopted: bool = False
    trail: list = field(default_factory=list)
    start_status: str = "ok"               # ok | security | error


# ------------------------------------------------------------------ shared helpers
def norm(sql: str | None) -> str:
    return " ".join((sql or "").split()).rstrip(";").strip().lower()


def execute_start(sql: str, allowed: set, run) -> StartExec:
    se = StartExec(sql=sql)
    se.security = A.check_sql(sql, allowed)
    if se.security:
        return se
    try:
        se.columns, se.rows = run(sql)
    except Exception as e:  # noqa: BLE001
        se.error = f"execution error: {str(e)[:160]}"
    return se


def _json_rows(rows) -> str:
    return json.dumps(rows[:MAX_ROWS_SHOWN], default=str)


def _schema_user(question: str, tables, samples) -> str:
    return f"SCHEMA:\n{A.render_schema(tables, samples)}\n\nQUESTION: {question}"


def _repair_messages(question, tables, samples, sql, instruction):
    """The conversation shape of registry._repair_arm: generation context, the SQL as the assistant's answer, then the targeted instruction."""
    return [{"role": "system", "content": A._SYS_SQL}, {"role": "user", "content": _schema_user(question, tables, samples)},
            {"role": "assistant", "content": json.dumps({"sql": sql})}, {"role": "user", "content": instruction}]


# the A1 critique-and-revise prompt (nl2sql.m20.adaptive._SYS_REVISE), plus a length bound so critique + SQL fit the common 600-token cap
_SYS_R1 = AD._SYS_REVISE + " Keep `critique` under 60 words."
_R1_SCHEMA = AD._REVISE_SCHEMA


def _r1_messages(question, tables, samples, sql, st: StartExec):
    ctx = A.render_schema(tables, samples)
    if st.executes:
        shown = st.rows[:MAX_ROWS_SHOWN]
        body = (f"SCHEMA:\n{ctx}\n\nQUESTION: {question}\n\nCANDIDATE SQL:\n{sql}\n\nCANDIDATE RESULT (columns {st.columns}; {len(st.rows)} rows, first {len(shown)}): "
                f"{json.dumps(shown, default=str)}")
    else:
        body = f"SCHEMA:\n{ctx}\n\nQUESTION: {question}\n\nCANDIDATE SQL (failed: {st.security or st.error}):\n{sql}"
    return [{"role": "system", "content": _SYS_R1}, {"role": "user", "content": body}]


def _parse_sql(raw) -> tuple[str | None, str | None]:
    try:
        sql = json.loads(raw)["sql"].strip().rstrip(";")
    except (ValueError, KeyError, TypeError, AttributeError):
        return None, "invalid_output"
    return (sql, None) if sql else (None, "empty_sql")


def _revision(raw, allowed, run) -> tuple[str | None, StartExec | None, str | None]:
    """Parse a reply and put the revision through the mandatory security check and the read-only executor. (sql, exec, rejection reason)."""
    sql, bad = _parse_sql(raw)
    if bad:
        return None, None, bad
    ex = execute_start(sql, allowed, run)
    if ex.security:
        return sql, ex, f"rejected: {ex.security}"
    if ex.error:
        return sql, ex, f"not executable: {ex.error[:80]}"
    return sql, ex, None


def _outcome(arm: str, plan: Plan, calls: int, probes: int, trail: list, final: StartExec | None, adopted: bool, flagged: bool | None = None) -> ArmOutcome:
    """final: the StartExec whose SQL is published (the start or an adopted revision); an unexecutable start publishes nothing."""
    pub = final if final is not None and final.executes else None
    return ArmOutcome(arm=arm, status="called" if calls else "no_call", start_sql=plan.start.sql, sql=pub.sql if pub else None,
                      columns=pub.columns if pub else [], rows=pub.rows if pub else [], calls=calls, probes=probes,
                      flagged=plan.flagged if flagged is None else flagged, changed=bool(pub and norm(pub.sql) != norm(plan.start.sql)), adopted=adopted,
                      trail=trail, start_status="ok" if plan.start.executes else ("security" if plan.start.security else "error"))


# ------------------------------------------------------------------ arms
class Arm:
    name = ""

    def plan(self, question, tables, samples, run, start_sql) -> Plan:                    # free: no model call
        raise NotImplementedError

    def __call__(self, question, tables, samples, chat, run, start_sql) -> ArmOutcome:
        allowed = {t["table_id"] for t in tables}
        plan = self.plan(question, tables, samples, run, start_sql)
        return self.execute(plan, question, tables, samples, chat, run, allowed)

    def execute(self, plan, question, tables, samples, chat, run, allowed) -> ArmOutcome:
        raise NotImplementedError

    def _single(self, plan, question, tables, samples, chat, run, allowed, probes_after=None) -> ArmOutcome:
        """One targeted repair call on the plan's prompt; adopt per ``self.accept``."""
        trail = [{"stage": self.name, "reason": plan.reason, **plan.detail}]
        if not plan.needs_call:
            return _outcome(self.name, plan, 0, plan.probes, trail, plan.start, False)
        raw = chat(plan.messages, plan.schema)
        sql, ex, rej = _revision(raw, allowed, run)
        if rej:
            trail.append({"repair": rej})
            return _outcome(self.name, plan, 1, plan.probes, trail, plan.start, False)
        ok, extra, more = self.accept(plan, sql, ex)
        trail.append({"repair": "adopted" if ok else "not_adopted", **extra})
        return _outcome(self.name, plan, 1, plan.probes + more, trail, ex if ok else plan.start, ok)

    def accept(self, plan, sql, ex):                                                     # (adopted, trail extras, extra probes)
        return True, {}, 0


class R0(Arm):
    """Security only: the starting SQL is published when it passes the security check and executes. No model call, ever."""
    name = "R0"

    def plan(self, question, tables, samples, run, start_sql):
        st = execute_start(start_sql, {t["table_id"] for t in tables}, run)
        return Plan("R0", False, bool(st.security), "security-only", st)

    def execute(self, plan, question, tables, samples, chat, run, allowed):
        return _outcome("R0", plan, 0, 0, [{"stage": "R0", "security": plan.start.security, "error": plan.start.error}], plan.start, False)


class R1(Arm):
    """Unconditional single self-correction (the A1 prompt): always one call; adopt the revision only if it is secure and executes."""
    name = "R1"

    def plan(self, question, tables, samples, run, start_sql):
        st = execute_start(start_sql, {t["table_id"] for t in tables}, run)
        return Plan(self.name, True, False, "unconditional", st, messages=_r1_messages(question, tables, samples, start_sql, st), schema=_R1_SCHEMA, max_calls=1)

    def execute(self, plan, question, tables, samples, chat, run, allowed):
        trail = [{"stage": "R1", "reason": plan.reason}]
        raw = chat(plan.messages, plan.schema)
        sql, ex, rej = _revision(raw, allowed, run)
        if rej:
            trail.append({"repair": rej})
            return _outcome("R1", plan, 1, 0, trail, plan.start, False, flagged=False)
        changed = norm(sql) != norm(plan.start.sql)
        trail.append({"repair": "adopted" if changed else "unchanged"})
        return _outcome("R1", plan, 1, 0, trail, ex, changed, flagged=changed)             # flagged = the model changed the query


class R1c(R1):
    """Compute-matched control: two unconditional rounds (always 2 calls); round 2 revises the adopted-or-original SQL of round 1."""
    name = "R1c"

    def plan(self, question, tables, samples, run, start_sql):
        p = super().plan(question, tables, samples, run, start_sql)
        p.max_calls = 2
        return p

    def execute(self, plan, question, tables, samples, chat, run, allowed):
        trail, cur, flagged = [{"stage": "R1c", "reason": plan.reason}], plan.start, False
        for rnd in (1, 2):
            msgs = plan.messages if rnd == 1 else _r1_messages(question, tables, samples, cur.sql, cur)
            raw = chat(msgs, plan.schema)
            sql, ex, rej = _revision(raw, allowed, run)
            if rej:
                trail.append({"round": rnd, "repair": rej})
                continue
            moved = norm(sql) != norm(cur.sql)
            trail.append({"round": rnd, "repair": "adopted" if moved else "unchanged"})
            if moved:
                cur, flagged = ex, True
        return _outcome("R1c", plan, 2, 0, trail, cur, norm(cur.sql) != norm(plan.start.sql), flagged=flagged)


class R2(Arm):
    """Static C3 findings (definite tier, v2 detectors, NO evidence queries) -> targeted repair instruction, only when flagged."""
    name = "R2"

    def plan(self, question, tables, samples, run, start_sql):
        allowed = {t["table_id"] for t in tables}
        st = execute_start(start_sql, allowed, run)
        ver = V.Verifier(tables, samples=samples, run_readonly=None, v2=True, max_probes=0)
        v = ver.verify(start_sql, "C3")
        instr = V.repair_instruction(v.findings, start_sql) if (v.findings and not v.security) else None
        return Plan("R2", bool(instr), bool(v.findings) or bool(v.security), "static C3 findings: " + ",".join(f.code for f in v.findings) if v.findings else "no static finding",
                    st, messages=_repair_messages(question, tables, samples, start_sql, instr) if instr else None, schema=V.REPAIR_SCHEMA, max_calls=1,
                    findings=[f.code for f in v.findings], verdict=v, detail={"findings": [f.code for f in v.findings]}, ctx=(tables, samples))

    def execute(self, plan, question, tables, samples, chat, run, allowed):
        return self._single(plan, question, tables, samples, chat, run, allowed)

    def accept(self, plan, sql, ex):
        v = V.Verifier(plan.ctx[0], samples=plan.ctx[1], run_readonly=None, v2=True, max_probes=0).verify(sql, "C3")
        before = {f.key for f in plan.verdict.findings}
        persisting = sorted(before & {f.key for f in v.findings})
        introduced = sorted({f.key for f in v.findings} - before)
        return (not v.findings), {"persisting": persisting, "introduced": introduced, "before_sql": plan.start.sql}, 0


class R3(Arm):
    """Execution-feedback repair: one call only when the SQL errors, returns no rows or an all-NULL result."""
    name = "R3"

    def plan(self, question, tables, samples, run, start_sql):
        st = execute_start(start_sql, {t["table_id"] for t in tables}, run)
        kind = st.feedback_kind
        if kind is None:
            return Plan("R3", False, False, "result looks populated", st, max_calls=1)
        if kind in ("security", "error"):
            fb = f"The SQL failed: {st.security or st.error}."
        elif kind == "empty":
            fb = "The SQL executed but returned 0 rows."
        else:
            fb = f"The SQL executed but every value of the {len(st.rows)} returned row(s) is NULL. First rows: {_json_rows(st.rows)}."
        instr = f"{fb} Check the joins, filters and stored values against the question, and return a corrected JSON {{\"sql\": ...}}."
        return Plan("R3", True, True, f"execution feedback: {kind}", st, messages=_repair_messages(question, tables, samples, start_sql, instr), schema=V.REPAIR_SCHEMA,
                    max_calls=1, detail={"feedback": kind})

    def execute(self, plan, question, tables, samples, chat, run, allowed):
        return self._single(plan, question, tables, samples, chat, run, allowed)


class R4(Arm):
    """Frozen M20 evidence repair (Verifier v2.0, C4, confirmed findings only, one repair call, revalidation)."""
    name = "R4"

    def plan(self, question, tables, samples, run, start_sql):
        allowed = {t["table_id"] for t in tables}
        st = execute_start(start_sql, allowed, run)
        ver = V.Verifier(tables, samples=samples, run_readonly=run, v2=True, max_probes=MAX_PROBES_R4)
        v = ver.verify(start_sql, "C4")
        instr = v.repair
        codes = [f.code for f in v.confirmed]
        return Plan("R4", bool(instr), bool(v.confirmed) or bool(v.security), ("confirmed: " + ",".join(codes)) if codes else "no confirmed finding", st, probes=v.evidence_queries,
                    messages=_repair_messages(question, tables, samples, start_sql, instr) if instr else None, schema=V.REPAIR_SCHEMA, max_calls=1,
                    findings=codes, verdict=v, detail={"stage": "c4", "confirmed": codes, "evidence_queries": v.evidence_queries})

    def execute(self, plan, question, tables, samples, chat, run, allowed):
        plan.ctx = (tables, samples, run)
        return self._single(plan, question, tables, samples, chat, run, allowed)

    def accept(self, plan, sql, ex):
        rv = V.Verifier(plan.ctx[0], samples=plan.ctx[1], run_readonly=plan.ctx[2], v2=True, max_probes=MAX_PROBES_R4).revalidate(sql, plan.verdict)
        return rv.accepted, {"resolved": rv.resolved, "persisting": rv.persisting, "introduced": rv.introduced, "before_sql": plan.start.sql}, (rv.verdict.evidence_queries if rv.verdict else 0)


# ------------------------------------------------------------------ registry and the R5 hook
ARMS: dict[str, Callable] = {"R0": R0(), "R1": R1(), "R1c": R1c(), "R2": R2(), "R3": R3(), "R4": R4()}
PLANS: dict[str, Callable] = {n: a.plan for n, a in ARMS.items()}
PENDING = ("R5",)                          # arms defined by the pre-registration whose implementation has not landed


def register_arm(name: str, fn: Callable, plan: Callable | None = None) -> None:
    """Registration hook for arm R5 (M21 intent-aware evidence repair). ``fn(question, tables, samples, chat, run, start_sql) -> ArmOutcome``;
    ``plan(question, tables, samples, run, start_sql) -> Plan`` (free; decides whether a call is needed). Without a plan the driver cannot size the packet and refuses to prepare the arm."""
    if name in BASE_ARMS:
        raise ValueError(f"{name} is frozen and cannot be replaced")
    if name not in PENDING:
        raise ValueError(f"unknown arm {name}; only {PENDING} may be registered")
    ARMS[name] = fn
    if plan is not None:
        PLANS[name] = plan
    else:
        PLANS.pop(name, None)


def has_plan(name: str) -> bool:
    return name in PLANS


# R5 (intent-aware evidence repair) registers itself through the hook above; imported last to avoid a cycle.
from . import intent_arm as _intent_arm  # noqa: E402

_intent_arm.register()
