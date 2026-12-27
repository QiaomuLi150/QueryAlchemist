"""Are the tables a specification needs still in the SQL-step context pack? (CTX-BUDGET: "the context budget could not hold every table this needs" although the table had been retrieved.)

For each development scenario of Datasets B and C (exposed material, initial message only) the pack is built with the scenario's required tables as `must_include`:
  legacy   the frozen candidate's inclusion order: each required table that is ABSENT is included one by one; a table already in the pack keeps its ranked role (neighbour / expansion)
  current  required tables already in the pack are pinned first, then the absent ones are included
Reported: scenarios in which a required table is missing from the pack; for those, whether it had been in the base pack and was dropped by the budget; pack tokens against the budget.

    QA_ORIGINAL_ASSETS_DIR=... python evaluation/tools/required_table_pinning_check.py --out FILE.json     (no model; one disposable PostgreSQL for the catalogue)"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from nl2sql.m20 import context as C                                              # noqa: E402
from nl2sql.original_db import identity as ID                                    # noqa: E402
from nl2sql.original_db.loader import original_database                          # noqa: E402
from nl2sql.qa.engine import introspect, sample_values                           # noqa: E402
from nl2sql.retrieval.context import ContextPolicy, ContextService               # noqa: E402
from nl2sql.retrieval.interfaces import ContextRequest                           # noqa: E402


def legacy_pack(svc: ContextService, q: str, must_include: tuple):
    """The inclusion order of 7249200 (ContextService.retrieve before the correction), reproduced for comparison."""
    budget = svc.policy.budget_tokens
    ix = svc.index.bound(q)
    cfg = svc._config(svc._matched(ix, q), q, budget)
    ctx = C.adaptive_context(q, svc.tables, svc.samples, svc.run, budget_tokens=budget, config=cfg, index=ix)
    for t in must_include:
        if t in svc.scope.columns and t not in ctx.tables:
            ctx = C.expand_context(ctx, C.Signal("include", t), svc.tables, svc.run, budget, cfg)
    return ctx


def scenarios(assets: Path) -> list:
    out = []
    for name in ("queryalchemist_partial_modeling_400.json", "queryalchemist_exploratory_consultation_300.json"):
        for sc in json.loads((assets / name).read_text())["scenarios"]:
            if sc["split"] != "development":
                continue
            ev = sc.get("verified_feasibility_evidence") or sc.get("gold_database_evidence") or {}
            req = sorted(set(ev.get("required_tables") or sc.get("verified_tables") or []))
            if req:
                out.append((sc["scenario_id"], sc["initial_user_message"], req))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--assets", default=str(ID.assets_dir() or ""))
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    scen = scenarios(Path(a.assets))
    res = {"legacy": [], "current": []}
    with original_database() as db:
        tables = introspect(db.reader_dsn)
        svc = ContextService(tables, samples=sample_values(db.reader_dsn, tables), constraints=read_constraints(db.reader_dsn, tables), policy=ContextPolicy())
        for sid, msg, req in scen:
            base = svc.retrieve(msg)
            leg = legacy_pack(svc, msg, tuple(req))
            cur = svc.retrieve(ContextRequest(msg, must_include=tuple(req)))
            for k, p in (("legacy", leg), ("current", cur)):
                miss = [t for t in req if t not in p.tables]
                res[k].append({"id": sid, "required": len(req), "missing": miss, "missing_were_in_base_pack": [t for t in miss if t in base.tables], "tokens": p.tokens, "budget": svc.policy.budget_tokens,
                               "over_budget": p.tokens > svc.policy.budget_tokens, "dropped_by_budget": [i for i in p.insufficiency if i.startswith("budget_dropped")]})
    def agg(rows):
        miss = [r for r in rows if r["missing"]]
        return {"scenarios": len(rows), "with_a_required_table_missing": len(miss), "of_which_it_had_been_in_the_base_pack": sum(1 for r in miss if r["missing_were_in_base_pack"]),
                "packs_over_the_nominal_budget": sum(r["over_budget"] for r in rows), "tokens_mean": round(statistics.mean(r["tokens"] for r in rows)), "tokens_max": max(r["tokens"] for r in rows),
                "missing_ids": [r["id"] for r in miss]}
    out = {"split": "development only (exposed)", "budget_tokens": 4000, "legacy": agg(res["legacy"]), "current": agg(res["current"]),
           "current_over_budget_detail": [{k: r[k] for k in ("id", "tokens", "required")} for r in res["current"] if r["over_budget"]][:10]}
    Path(a.out).write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))
    return 0


from nl2sql.retrieval.docs import read_constraints  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
