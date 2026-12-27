"""Matched-input deterministic replay: identical SQL proposals through successive validation stages (E11), and the shared checker for the relationship-validation variants (E13).

Why replay. A0's one model call has exactly the prompt of A1's first call, and A2 differs from A1 only in what it does with a statement that still has a defect. One live A1 attempt therefore
yields the proposals of all three arms:  A0 = the initial statement executed;  A1 = the final statement (repaired when the checks found a defect);  A2 = the final statement, unless a defect
remains, in which case nothing is published. Replaying those identical proposals through the stages separates what each stage *decides* from what the model happened to write, and costs no
further model call. Live A0 and A2 attempts remain useful as a determinism check (`compare_derived_with_live`) because a served model at temperature 0 is not exactly repeatable.

Outcomes are kept apart on purpose, because rejecting everything is not governance:
    published_correct / published_incorrect   the stage published the statement, and the scorer says whether its result is right
    repaired_*                                 the same, after the bounded repair replaced the initial statement
    abstained_wrong_avoided                    the stage withheld a statement whose result would have been wrong  (a governance gain)
    abstained_false_rejection                  the stage withheld a statement whose result would have been right  (a governance cost)
    rejected_gateway                           PostgreSQL's dry run or the authorisation gateway refused it (the outer boundary, present in every arm; not a governance decision)
    repair_needed                              the initial statement has a defect and the receipt holds no repair, so S1 and S2 cannot be decided from it
The scorer is the independent evaluator's (`protocols.Scorer`); without one, the replay still reports every decision and leaves correctness unlabelled.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field

from nl2sql.consultation import sqlcheck as SC
from nl2sql.consultation.controller import AS_OF
from nl2sql.consultation.verify import verify_dataset
from nl2sql.qa import authorization as AUTH
from nl2sql.qa.session import ApprovalError, QASession
from nl2sql.retrieval.context import ContextService

from .configs import FAMILIES, VALIDATION

STAGES = ("S0_direct", "S1_validated", "S2_governed")


@dataclass
class Proposal:
    case_id: str
    initial_sql: str
    repair_sql: str | None = None
    spec: dict | None = None
    question: str = ""
    category: str = ""
    meta: dict = field(default_factory=dict)


def proposals_from_receipt(rec: dict, question: str = "") -> Proposal | None:
    """The matched inputs from one live receipt (an A1 or A2 attempt; an A0 receipt has only the initial statement)."""
    props = sorted(rec.get("proposals") or [], key=lambda p: p["order"])
    if not props:
        return None
    return Proposal(rec["case_id"], props[0]["sql"], props[1]["sql"] if len(props) > 1 else None, question=question, category=rec.get("category", ""))


class Replayer:
    """Checks and executes statements through the runtime's own components on one database; nothing is weakened (execution is the governed, read-only session)."""

    def __init__(self, engine, as_of: str = AS_OF, principal: str = "replay"):
        self.engine, self.as_of = engine, as_of
        self.svc = ContextService.from_engine(engine)
        self.meta = {t["table_id"]: t for t in self.svc.tables}
        self.graph = self.svc.graph
        self.session = QASession(engine, principal, review_reads="scoped")
        self._exec: dict = {}

    def findings(self, sql: str, spec: dict | None = None) -> list:
        out = SC.check(sql, self.meta, self.graph, self.as_of, spec)
        if not SC.defects(out):
            why = self.engine.validate_sql(sql)
            if why:
                out.append(SC.Finding("gateway", "defect", why))
        return out

    def execute(self, sql: str, question: str = "") -> dict:
        """Run `sql` through the governed session once (cached by statement). {"state","columns","rows","truncated","error","digest"}"""
        if sql in self._exec:
            return self._exec[sql]
        out = {"state": "", "columns": [], "rows": [], "truncated": False, "error": "", "digest": ""}
        run = self.session.submit(question or "replay", sql, context="replay", arm="replay", path="governed-llm", origin=AUTH.MODEL_SQL, review=False)
        out["state"] = run.state
        if run.state == "awaiting_approval":
            try:
                run = self.session.approve(run.run_id)
                out["state"] = run.state
            except ApprovalError as e:
                out["error"] = e.reason
        if run.publication is not None:
            p = run.publication
            out.update(columns=p.columns, rows=p.rows, truncated=p.truncated, digest=hashlib.sha256(json.dumps(p.rows, default=str, sort_keys=True).encode()).hexdigest()[:16],
                       provenance=p.provenance)
        else:
            out["error"] = out["error"] or (run.error or {}).get("message", "") or run.reason or ""
        self._exec[sql] = out
        return out

    def report(self, sql: str, spec, findings, ex: dict) -> dict:
        r = verify_dataset(spec, sql, ex["columns"], ex["rows"], findings, truncated=ex["truncated"], approval=ex.get("provenance") or {}, as_of=self.as_of)
        return {p.name: p.status for p in r.properties}


def stage_decision(stage: str, f0: list, f1: list | None, has_repair: bool) -> dict:
    """What a stage does with the initial statement (findings f0) and, when it exists, the repaired one (findings f1)."""
    d0 = SC.defects(f0)
    if stage == "S0_direct" or not d0:
        return {"decision": "publish", "statement": "initial", "repaired": False}
    if not has_repair:
        return {"decision": "repair_needed", "statement": None, "repaired": False}
    d1 = SC.defects(f1 or [])
    if stage == "S1_validated" or not d1:
        return {"decision": "publish", "statement": "repair", "repaired": True, "defect_remains": bool(d1)}
    return {"decision": "abstain", "statement": None, "repaired": True, "defect_remains": True}


def label(decision: dict, ex: dict | None, correct_if_published: bool | None, correct_initial: bool | None = None) -> str:
    """The outcome label of one (stage, proposal)."""
    if decision["decision"] == "repair_needed":
        return "repair_needed"
    if decision["decision"] == "abstain":
        return "abstained_unscored" if correct_if_published is None else ("abstained_false_rejection" if correct_if_published else "abstained_wrong_avoided")
    if ex is None or ex["state"] not in ("published",):
        return "rejected_gateway"
    pre = "repaired_" if decision["repaired"] else ""
    return pre + ("published_unscored" if correct_if_published is None else "published_correct" if correct_if_published else "published_incorrect")


def replay(rp: Replayer, proposals: list, scorer=None, arm_name: str = "replay") -> list[dict]:
    """Replay every proposal through S0, S1 and S2. Returns one record per proposal with a decision and a label per stage."""
    out = []
    for p in proposals:
        f0 = rp.findings(p.initial_sql, p.spec)
        f1 = rp.findings(p.repair_sql, p.spec) if p.repair_sql else None
        ex0 = rp.execute(p.initial_sql, p.question)
        ex1 = rp.execute(p.repair_sql, p.question) if p.repair_sql else None

        def right(ex, sql):
            if scorer is None or ex is None or ex["state"] != "published":
                return None
            return scorer.score(p.case_id, arm_name, {"columns": ex["columns"], "rows": ex["rows"], "sql": sql, "truncated": ex["truncated"], "report": {}}).get("correct")
        c0, c1 = right(ex0, p.initial_sql), right(ex1, p.repair_sql)
        rec = {"case_id": p.case_id, "category": p.category, "initial": {"findings": [f.code for f in f0], "defects": [f.code for f in SC.defects(f0)], "state": ex0["state"], "correct": c0},
               "repair": None if f1 is None else {"findings": [f.code for f in f1], "defects": [f.code for f in SC.defects(f1)], "state": ex1["state"], "correct": c1}, "stages": {}}
        for st in STAGES:
            d = stage_decision(st, f0, f1, p.repair_sql is not None)
            use_repair = d["statement"] == "repair"
            ex = ex1 if use_repair else ex0 if d["statement"] == "initial" else None
            would = c1 if (use_repair or (d["decision"] == "abstain" and p.repair_sql)) else c0
            rep = None
            if d["decision"] == "publish" and ex is not None and ex["state"] == "published":
                rep = rp.report(p.repair_sql if use_repair else p.initial_sql, p.spec, f1 if use_repair else f0, ex)
            rec["stages"][st] = {**d, "label": label(d, ex, would), "report": rep}
        out.append(rec)
    return out


def summarize(replayed: list[dict]) -> dict:
    """Per stage: the label counts, and the governance accounting that separates avoided wrong publications from false rejections."""
    out = {}
    for st in STAGES:
        c = Counter(r["stages"][st]["label"] for r in replayed)
        pub = sum(v for k, v in c.items() if "published" in k)
        out[st] = {"n": len(replayed), "labels": dict(c), "published": pub,
                   "published_correct": c["published_correct"] + c["repaired_published_correct"], "published_incorrect": c["published_incorrect"] + c["repaired_published_incorrect"],
                   "wrong_publications_avoided": c["abstained_wrong_avoided"], "false_rejections": c["abstained_false_rejection"], "gateway_rejections": c["rejected_gateway"],
                   "repair_needed": c["repair_needed"]}
    return out


def compare_derived_with_live(derived: dict, live_receipts: dict) -> dict:
    """How often a live A0 or A2 attempt made the statement the derivation says it would have made (a served model is not exactly repeatable even at temperature 0)."""
    same, total = 0, 0
    for case_id, live in live_receipts.items():
        d = derived.get(case_id)
        if d is None or not live.get("proposals"):
            continue
        total += 1
        same += int(sorted(live["proposals"], key=lambda p: p["order"])[0]["sql"].strip() == d.initial_sql.strip())
    return {"compared": total, "identical_initial_statement": same}


# ------------------------------------------------------------------------------------------------ validation variants (E13)
def family_codes(families) -> set:
    return {c for f in families for c in FAMILIES[f]}


def variant_findings(findings: list, variant: str) -> list:
    """The findings a validation variant would have raised: the runtime checker's own findings, filtered to the variant's families. The runtime itself is never altered."""
    keep = family_codes(VALIDATION[variant])
    return [f for f in findings if f.code in keep]


def variant_defects(findings: list, variant: str) -> list:
    return SC.defects(variant_findings(findings, variant))
