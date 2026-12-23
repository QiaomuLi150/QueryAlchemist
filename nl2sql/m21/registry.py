"""Arm registry for the M21 final comparison and the application (QA_ARM_REGISTRY=m21).

A1B4  (baseline B4) the D5 governed generator + ONE unconditional self-correction call (repair-harness arm R1) on every published SQL.
A9QA  (final system QA) the D5 governed generator + R5, the intent-aware evidence-driven repair (confirmed findings only, revalidated).
Every earlier arm (D0..D7, A9C5X = frozen M20 repair = baseline B5, ...) is available unchanged. Asks and declines from the generator are final: repair only ever runs on a published SQL.
"""
from __future__ import annotations

from ..diag import arms as A
from ..diag import d4 as D
from ..m20.registry import ARMS as _BASE
from . import repair_arms as RA


def _governed_with_repair(name: str, repair: str):
    def arm(question: str, tables: list[dict], samples: dict, chat, run) -> A.Result:
        res = D.d4(question, tables, samples, chat, run)
        res.arm = name
        trail = {"stage": "repair", "arm": repair, "ran": False}
        res.interpretation = {"stages": [trail]}
        if res.status != "answer" or not res.sql:
            return res
        out = RA.ARMS[repair](question, tables, samples, chat, run, res.sql)
        res.calls += out.calls
        trail.update(ran=True, flagged=out.flagged, called=out.calls > 0, adopted=out.adopted, probes=out.probes, changed=out.changed, before_sql=res.sql, detail=out.trail)
        if out.changed and out.sql:
            res.sql, res.columns, res.rows = out.sql, out.columns, out.rows
        return res
    arm.__name__ = f"arm_{name}"
    return arm


ARMS = {**_BASE, "A1B4": _governed_with_repair("A1B4", "R1"), "A9QA": _governed_with_repair("A9QA", "R5")}
Result, score, attribute, samples_from_rows = A.Result, A.score, A.attribute, A.samples_from_rows
