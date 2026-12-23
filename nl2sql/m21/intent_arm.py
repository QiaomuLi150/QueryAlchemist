"""Arm R5 (M21 intent-aware evidence repair) for the repair-ablation harness ``nl2sql.m21.repair_arms``.

    from nl2sql.m21 import intent_arm
    intent_arm.register()          # -> repair_arms.register_arm("R5", arm, plan=arm.plan)

plan (free, no model call): verify with ask=None. A start needs inference when something is CONFIRMED (one repair call) or an evidence-supported suspicion is waiting for
the ask stage (<= max_asks short calls, then at most one repair call). So max_calls = pending asks + 1 <= max_asks + 1 = 3.
execute: ask stage (``make_ask(chat)``) -> repair prompt from confirmed findings only -> one repair call -> adopt iff secure, executes and ``revalidate`` accepts
(revalidation itself makes no model call: an obligation still supported by evidence counts as persisting).
"""
from __future__ import annotations

import json

from ..m20 import verify as V
from . import intent as I


def build(max_asks: int = 2, contract_asks: bool = False, entity_asks: bool = False):
    from . import repair_arms as R

    class R5(R.Arm):
        name = "R5"

        def verifier(self, tables, samples, run, ask=None):
            return I.IntentVerifier(tables, samples, run, ask=ask, max_asks=max_asks, contract_asks=contract_asks, entity_asks=entity_asks)

        def plan(self, question, tables, samples, run, start_sql):
            st = R.execute_start(start_sql, {t["table_id"] for t in tables}, run)
            v = self.verifier(tables, samples, run).verify(question, start_sql)
            pending = v.uncertain[:max_asks] if st.executes else []
            instr = v.repair if st.executes else None
            codes = [f.code for f in v.confirmed]
            if pending:
                f = pending[0]
                messages, schema = I.ask_messages(question, f.msg, start_sql, I.evidence_summary(f.evidence)), I.ASK_SCHEMA
            elif instr:
                messages, schema = R._repair_messages(question, tables, samples, start_sql, instr), V.REPAIR_SCHEMA
            else:
                messages, schema = None, None
            reason = "; ".join(x for x in (("confirmed: " + ",".join(codes)) if codes else "", ("ask: " + ",".join(f.code for f in pending)) if pending else "") if x) or "nothing confirmed or pending"
            return R.Plan("R5", bool(instr or pending), bool(codes) or bool(v.security), reason, st, probes=v.evidence_queries, messages=messages, schema=schema,
                          max_calls=len(pending) + (1 if (instr or pending) else 0), findings=codes, verdict=v,
                          detail={"confirmed": codes, "pending_asks": [f.code for f in pending], "evidence_queries": v.evidence_queries})

        def execute(self, plan, question, tables, samples, chat, run, allowed):
            trail = [{"stage": "R5", "reason": plan.reason, **plan.detail}]
            if not plan.needs_call:
                return R._outcome("R5", plan, 0, plan.probes, trail, plan.start, False)
            verdict, calls, probes = plan.verdict, 0, plan.probes
            if plan.detail.get("pending_asks"):
                verdict = self.verifier(tables, samples, run, ask=I.make_ask(chat)).verify(question, plan.start.sql)
                calls, probes = verdict.calls_to_ask, probes + verdict.evidence_queries
                trail.append({"asked": verdict.asked})
            instr = verdict.repair
            if not instr:
                return R._outcome("R5", plan, calls, probes, trail, plan.start, False, flagged=bool(verdict.confirmed))
            raw = chat(R._repair_messages(question, tables, samples, plan.start.sql, instr), V.REPAIR_SCHEMA)
            calls += 1
            sql, ex, rej = R._revision(raw, allowed, run)
            if rej:
                trail.append({"repair": rej})
                return R._outcome("R5", plan, calls, probes, trail, plan.start, False, flagged=True)
            rv = self.verifier(tables, samples, run).revalidate(question, sql, verdict)
            probes += rv.verdict.evidence_queries if rv.verdict else 0
            trail.append({"repair": "adopted" if rv.accepted else "not_adopted", "confirmed": [f.code for f in verdict.confirmed], "resolved": rv.resolved,
                          "persisting": rv.persisting, "introduced": rv.introduced, "before_sql": plan.start.sql})
            return R._outcome("R5", plan, calls, probes, trail, ex if rv.accepted else plan.start, rv.accepted, flagged=True)

    return R5()


def register(**kw):
    from . import repair_arms as R
    arm = build(**kw)
    R.register_arm("R5", arm, plan=arm.plan)
    return arm
