"""Arm registry for the M20 live evaluation: every earlier arm (D0..D7, A0..A4R, M20) plus the Track B downstream arms.

B4   adaptive relational context (nl2sql.m20.context.adaptive_context, no expansion, no value discovery) + the unchanged D0 generation mechanism.
B4N  the same context WITHOUT the join/cardinality evidence lines (isolates the effect of the new text from the effect of table selection).
Nothing here is imported by the application; flags/arms are selected explicitly by the evaluation driver."""
from __future__ import annotations

import json

from ..diag import arms as A
from . import context as C
from .adaptive import ARMS as _BASE

_BUDGET = 4000


def _make(name: str, emit_join_evidence: bool):
    cfg = C.ContextConfig(max_expansions=0, discover_values=False, emit_join_evidence=emit_join_evidence)

    def arm(question: str, tables: list[dict], samples: dict, chat, run) -> A.Result:
        ctx = C.adaptive_context(question, tables, samples, run_readonly=None, budget_tokens=_BUDGET, config=cfg)
        res = A._gen_sql(name, question, ctx.text, {t["table_id"] for t in tables}, chat, run)
        res.issues.append(f"context: {len(ctx.tables)} tables, ~{ctx.tokens} tokens, full_schema={ctx.full_schema}, sufficient={ctx.sufficient}: " + ",".join(ctx.tables))
        res.interpretation = {"context_tables": ctx.tables, "context_tokens": ctx.tokens, "full_schema": ctx.full_schema, "steps": ctx.steps}
        return res
    arm.__name__ = f"arm_{name}"
    return arm


def _m20():
    """The integrated candidate: the D5 governed single-agent generator (disposition + SQL in one call) over the adaptive relational context.
    On schemas whose full rendering fits the context cap B4 returns the full schema byte-identically, so the prompt equals D5's; the context stage only changes
    the prompt on large schemas. No sampling (Track A not adopted) and no repair (Track C not adopted); the evidence verifier is report-only telemetry elsewhere."""
    from ..diag import d4 as D
    cfg = C.ContextConfig(max_expansions=0, discover_values=False)

    def arm(question: str, tables: list[dict], samples: dict, chat, run) -> A.Result:
        ctx = C.adaptive_context(question, tables, samples, run_readonly=None, budget_tokens=_BUDGET, config=cfg)
        orig = A.render_schema

        def patched(tbls, smp, only=None):
            return ctx.text if only is None else orig(tbls, smp, only)
        A.render_schema = patched                      # the D5 arm renders its schema exactly once, with only=None; restored in finally (arms run serially)
        try:
            res = D.d4(question, tables, samples, chat, run)
        finally:
            A.render_schema = orig
        res.arm = "M20"
        res.issues.append(f"context: {len(ctx.tables)} tables, ~{ctx.tokens} tokens, full_schema={ctx.full_schema}")
        return res
    arm.__name__ = "arm_M20"
    return arm


def _a2d5():
    from dataclasses import replace
    from .adaptive import DEFAULT_CONFIG, make_arm
    arm = make_arm("A2", replace(DEFAULT_CONFIG, generator="d5"))
    arm.__name__ = "arm_A2D5"
    return arm


def _repair_arm(name: str, generator: str, v2: bool = False):
    """Evidence-driven repair arm (Track C live): generate with the D0 or D5 mechanism, run the C4 verifier (evidence through the same read-only executor), and ONLY when a
    finding is CONFIRMED by data make one targeted repair call; the repaired SQL is adopted only if it passes security, executes and no confirmed finding remains."""
    from . import verify as V
    from ..diag import d4 as D

    def arm(question: str, tables: list[dict], samples: dict, chat, run) -> A.Result:
        allowed = {t["table_id"] for t in tables}
        res = A._gen_sql(name, question, A.render_schema(tables, samples), allowed, chat, run) if generator == "d0" else D.d4(question, tables, samples, chat, run)
        res.arm = name
        trail = {"stage": "c4", "generator": generator, "verified": False}
        res.interpretation = {"stages": [trail]}
        if res.status != "answer" or not res.sql:
            return res
        ver = V.Verifier(tables, samples=samples, run_readonly=run, v2=v2, max_probes=24 if v2 else 16)
        verdict = ver.verify(res.sql, "C4")
        trail.update(verified=True, confirmed=[f.code for f in verdict.confirmed], evidence_queries=verdict.evidence_queries)
        instr = verdict.repair
        if not instr:
            return res
        res.calls += 1
        msgs = [{"role": "system", "content": A._SYS_SQL}, {"role": "user", "content": f"SCHEMA:\n{A.render_schema(tables, samples)}\n\nQUESTION: {question}"},
                {"role": "assistant", "content": json.dumps({"sql": res.sql})}, {"role": "user", "content": instr}]
        raw = chat(msgs, V.REPAIR_SCHEMA)
        try:
            new_sql = json.loads(raw)["sql"].strip().rstrip(";")
        except (ValueError, KeyError, TypeError, AttributeError):
            trail["repair"] = "invalid_output"; return res
        bad = A.check_sql(new_sql, allowed)
        if bad:
            trail["repair"] = f"rejected: {bad}"; return res
        rv = ver.revalidate(new_sql, verdict)
        try:
            cols, rows = run(new_sql)
        except Exception as e:  # noqa: BLE001
            trail["repair"] = f"not executable: {str(e)[:80]}"; return res
        trail.update(repair="adopted" if rv.accepted else "not_adopted", resolved=rv.resolved, persisting=rv.persisting, introduced=rv.introduced, before_sql=res.sql)
        if rv.accepted:
            res.sql, res.columns, res.rows = new_sql, cols, rows
        return res
    arm.__name__ = f"arm_{name}"
    return arm


ARMS = {**_BASE, "B4": _make("B4", True), "B4N": _make("B4N", False), "M20": _m20(), "A2D5": _a2d5(), "A9C0": _repair_arm("A9C0", "d0"), "A9C5": _repair_arm("A9C5", "d5"),
        "A9C0X": _repair_arm("A9C0X", "d0", v2=True), "A9C5X": _repair_arm("A9C5X", "d5", v2=True)}
Result, score, attribute, samples_from_rows = A.Result, A.score, A.attribute, A.samples_from_rows
