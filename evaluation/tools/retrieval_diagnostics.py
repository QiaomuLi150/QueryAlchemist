"""Deterministic retrieval diagnostics over Dataset A (the 10,000-question bank on the original database). Offline: no model, no embeddings.

NOT held-out evidence. Dataset A's questions and gold SQL were used throughout development of earlier systems; this measures whether the recovered retrieval, graph and
context construction supply what a canonical answer needs, per question, and how that varies with the number of tables the answer joins.

For each question the gold tables, columns and join keys are parsed from the canonical SQL (sqlglot) and compared with the context pack built from the QUESTION ALONE
(the gold SQL and its metadata never reach the serving code):
  table_recall      every gold table is in the pack
  table_fraction    mean share of gold tables in the pack
  path_complete     every gold join equality is a declared foreign key whose two tables are both in the pack (the graph can ground the join)
  connected         the gold tables are connected to each other through declared keys inside the pack
  column_doc_hit    share of gold columns whose documentation the question matched (the retrieval of column-level meaning)
  tokens / latency  of the pack; fallback / insufficient / budget-exceeded rates

Dataset A's questions usually NAME their source tables ("... using risk assessments, credit tradelines as relationship evidence"), the explicit table-name leakage the earlier
evaluation work recorded. `--mask` therefore also removes every table name (in its natural-language form, singular or plural) from the question before retrieval, which is the
harder and more realistic diagnostic; the unmasked numbers must not be read as the system's ability to find tables from an analytical request.

Dataset B and C scenarios (`--scenarios`) are the realistic requests: an initial user message that avoids internal table names, with verified tables and declared relationships
as the reference. ONLY the development split is read, and only `initial_user_message`, `verified_tables` and the required relationships; validation and final-test scenarios are
never opened by this tool, and none of these fields exists in the serving code.

    python evaluation/tools/retrieval_diagnostics.py --assets DIR [--limit N] [--budget 4000] [--index bm25f|bm25] [--mask] [--out report.json]
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import sqlglot  # noqa: E402
from sqlglot import expressions as exp  # noqa: E402

from nl2sql.m20 import context as C  # noqa: E402
from nl2sql.original_db import identity as ID  # noqa: E402
from nl2sql.original_db.loader import original_database  # noqa: E402
from nl2sql.qa.engine import introspect, sample_values  # noqa: E402
from nl2sql.retrieval.context import ContextPolicy, ContextService  # noqa: E402
from nl2sql.retrieval.docs import read_constraints  # noqa: E402
from nl2sql.retrieval.relgraph import RelationalGraph  # noqa: E402


def gold_requirements(sql: str, ids: set) -> dict:
    """Tables, columns and join equalities the canonical SQL uses (schema-qualified), resolved through its aliases."""
    tree = sqlglot.parse_one(sql, read="postgres")
    alias = {}
    for t in tree.find_all(exp.Table):
        tid = f"{t.db}.{t.name}" if t.db else t.name
        if tid in ids:
            alias[t.alias_or_name] = tid
    cols, joins = set(), []
    for c in tree.find_all(exp.Column):
        tid = alias.get(c.table)
        if tid:
            cols.add((tid, c.name))
    for eq in tree.find_all(exp.EQ):
        l, r = eq.left, eq.right
        if isinstance(l, exp.Column) and isinstance(r, exp.Column) and alias.get(l.table) and alias.get(r.table) and alias[l.table] != alias[r.table]:
            joins.append(((alias[l.table], l.name), (alias[r.table], r.name)))
    return {"tables": set(alias.values()), "columns": cols, "joins": joins}


def mask_table_names(question: str, ids) -> str:
    """Replace natural-language mentions of table names ("credit tradelines", "credit_tradelines", "tradeline") by "records"."""
    names = set()
    for tid in ids:
        base = tid.split(".")[1]
        names.add(base)
    out = question
    for base in sorted(names, key=len, reverse=True):
        words = base.split("_")
        stem = [w[:-1] if w.endswith("s") and len(w) > 3 else w for w in words]
        pat = r"\b" + r"[ _]".join(re.escape(w) + (r"s?" if i == len(words) - 1 else "") for i, w in enumerate(stem)) + r"\b"
        out = re.sub(pat, "records", out, flags=re.I)
    return out


def pctl(xs: list, q: float):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else None


def run(assets: Path, limit: int | None, budget: int, index: str, mask: bool = False) -> dict:
    gold = json.loads((assets / "synthetic_credit_nl2sql_gold_10000.json").read_text())["examples"]
    if limit:
        gold = gold[::max(1, len(gold) // limit)][:limit]
    with original_database() as db:
        tables = introspect(db.reader_dsn)
        svc = ContextService(tables, samples=sample_values(db.reader_dsn, tables), constraints=read_constraints(db.reader_dsn, tables),
                             policy=ContextPolicy(budget_tokens=budget, ranker=index))
        ids = set(svc.scope.columns)
        edge_keys = {frozenset([(e.child, c, e.parent, p) for c, p in zip(e.child_cols, e.parent_cols)]) for e in svc.graph.edges}
        by = defaultdict(lambda: defaultdict(list))
        for i, g in enumerate(gold):
            req = gold_requirements(g["sql"], ids)
            n = len(req["tables"])
            t0 = time.perf_counter()
            question = mask_table_names(g["question"], ids) if mask else g["question"]
            pack = svc.retrieve(question)                          # the question alone
            ms = (time.perf_counter() - t0) * 1000
            sel = set(pack.tables)
            edges_in_pack = {(e["child"], tuple(e["child_columns"]), e["parent"], tuple(e["parent_columns"])) for e in pack.edges}
            def covered(j):
                (ta, ca), (tb, cb) = j
                return any((ta, (ca,), tb, (cb,)) in edges_in_pack or (tb, (cb,), ta, (ca,)) in edges_in_pack for _ in [0]) or \
                       any(e[0] == ta and e[2] == tb and ca in e[1] and cb in e[3] or e[0] == tb and e[2] == ta and cb in e[1] and ca in e[3] for e in edges_in_pack)
            sub = RelationalGraph([t for t in svc.tables if t["table_id"] in sel])
            comp = [c for c in sub.components() if c & req["tables"]]
            matched = svc._matched(svc.index.bound(question), question)
            m = by[n]
            m["table_recall"].append(req["tables"] <= sel)
            m["table_fraction"].append(len(req["tables"] & sel) / max(1, n))
            m["path_complete"].append(all(covered(j) for j in req["joins"]) and req["tables"] <= sel)
            m["connected"].append(req["tables"] <= sel and len(comp) <= 1)
            m["column_doc_hit"].append(len(req["columns"] & matched) / max(1, len(req["columns"])) if matched else None)
            m["tokens"].append(pack.tokens); m["ms"].append(ms)
            m["fallback"].append(pack.fallback["used"]); m["insufficient"].append(not pack.sufficient)
            m["over"].append(any(x.startswith("budget_exceeded") for x in pack.insufficiency)); m["n_tables"].append(len(sel))
        def summarize(m):
            avg = lambda k: round(sum(x for x in m[k] if x is not None) / max(1, len([x for x in m[k] if x is not None])), 4)
            return {"n": len(m["tokens"]), "table_recall": avg("table_recall"), "table_fraction": avg("table_fraction"), "path_complete": avg("path_complete"), "connected": avg("connected"),
                    "column_doc_hit": avg("column_doc_hit") if any(x is not None for x in m["column_doc_hit"]) else None, "tokens_p50": pctl(m["tokens"], .5), "tokens_p95": pctl(m["tokens"], .95),
                    "tables_in_pack_mean": round(statistics.mean(m["n_tables"]), 2), "ms_p50": round(pctl(m["ms"], .5), 2), "ms_p95": round(pctl(m["ms"], .95), 2),
                    "fallback_rate": avg("fallback"), "insufficient_rate": avg("insufficient"), "budget_exceeded_rate": avg("over")}
        allm = defaultdict(list)
        for n, m in by.items():
            for k, v in m.items():
                allm[k] += v
        return {"index": index, "masked_table_names": mask, "budget": budget, "questions": len(gold), "catalog": {"fingerprint": svc.catalog_fp, "graph": svc.graph.as_dict()}, "overall": summarize(allm),
                "by_gold_table_count": {str(n): summarize(m) for n, m in sorted(by.items())}, "full_reference_tokens": svc.reference().tokens,
                "note": "Dataset A is exposed development material, not held-out evidence."}


def run_scenarios(assets: Path, budget: int) -> dict:
    """Retrieval on the initial message of every DEVELOPMENT scenario of Datasets B and C; reference = the scenario's verified tables and required relationships."""
    scen = []
    for name in ("queryalchemist_partial_modeling_400.json", "queryalchemist_exploratory_consultation_300.json"):
        for sc in json.loads((assets / name).read_text())["scenarios"]:
            if sc["split"] != "development":                    # validation and final-test scenarios are not read beyond this test
                continue
            ev = sc.get("verified_feasibility_evidence") or sc.get("gold_database_evidence") or {}
            req_t = set(ev.get("required_tables") or sc.get("verified_tables") or [])
            if not req_t:
                continue
            rels = [(r["from_table"], tuple(r["from_columns"]), r["to_table"], tuple(r["to_columns"])) for r in ev.get("required_relationships") or []]
            scen.append((sc["scenario_id"], sc["initial_user_message"], req_t, rels))
    with original_database() as db:
        tables = introspect(db.reader_dsn)
        svc = ContextService(tables, samples=sample_values(db.reader_dsn, tables), constraints=read_constraints(db.reader_dsn, tables), policy=ContextPolicy(budget_tokens=budget))
        rows = []
        for sid, msg, req_t, rels in scen:
            pack = svc.retrieve(msg)
            sel = set(pack.tables)
            edges = {(e["child"], tuple(e["child_columns"]), e["parent"], tuple(e["parent_columns"])) for e in pack.edges}
            rel_ok = all((a, ac, b, bc) in edges or (b, bc, a, ac) in edges for a, ac, b, bc in rels)
            rows.append({"id": sid, "set": sid[0], "need": len(req_t), "missing": sorted(req_t - sel), "table_recall": req_t <= sel, "table_fraction": len(req_t & sel) / len(req_t), "relationships_in_pack": rel_ok and req_t <= sel,
                         "tokens": pack.tokens, "ms": pack.latency_ms.get("total"), "n_tables": len(sel), "insufficient": not pack.sufficient, "fallback": pack.fallback["used"]})
    def agg(rs):
        f = lambda k: round(sum(r[k] for r in rs) / max(1, len(rs)), 4)
        return {"n": len(rs), "table_recall": f("table_recall"), "table_fraction": f("table_fraction"), "relationships_in_pack": f("relationships_in_pack"), "insufficient_rate": f("insufficient"),
                "fallback_rate": f("fallback"), "tokens_p50": pctl([r["tokens"] for r in rs], .5), "tokens_p95": pctl([r["tokens"] for r in rs], .95), "tables_in_pack_mean": round(statistics.mean(r["n_tables"] for r in rs), 2),
                "ms_p50": round(pctl([r["ms"] for r in rs], .5), 2), "ms_p95": round(pctl([r["ms"] for r in rs], .95), 2)}
    return {"split": "development only", "budget": budget, "overall": agg(rows), "examples_of_misses": [{k: r[k] for k in ("id", "need", "missing")} for r in rows if not r["table_recall"]][:8], "by_set": {k: agg([r for r in rows if r["set"] == k]) for k in sorted({r["set"] for r in rows})},
            "by_tables_needed": {str(n): agg([r for r in rows if r["need"] == n]) for n in sorted({r["need"] for r in rows})},
            "note": "Development-split scenarios are exposed development material; this is a diagnostic, not held-out evidence."}


def run_insufficiency(assets: Path, budget: int, ranker: str = "bm25") -> dict:
    """Is the 'insufficient' flag reliable? Development scenarios of Datasets B and C, initial message only. Truth = a required table is missing from the pack. Reported for the single
    retrieval of Stage 1 and for the bounded progressive retriever of the consultation (decomposition, merge, graph expansion; no model)."""
    from nl2sql.consultation.progressive import ProgressiveRetriever, RetrievalBudget
    scen = []
    for name in ("queryalchemist_partial_modeling_400.json", "queryalchemist_exploratory_consultation_300.json"):
        for sc in json.loads((assets / name).read_text())["scenarios"]:
            if sc["split"] != "development":
                continue
            ev = sc.get("verified_feasibility_evidence") or sc.get("gold_database_evidence") or {}
            req = set(ev.get("required_tables") or sc.get("verified_tables") or [])
            if req:
                scen.append((sc["initial_user_message"], req))
    with original_database() as db:
        tables = introspect(db.reader_dsn)
        svc = ContextService(tables, samples=sample_values(db.reader_dsn, tables), constraints=read_constraints(db.reader_dsn, tables), policy=ContextPolicy(budget_tokens=budget, ranker=ranker))
        scope = frozenset(svc.scope.columns)
        variants = {"progressive_clause_loop": ProgressiveRetriever(svc, RetrievalBudget(clause_decomposition=True), scope),   # the 7249200 default
                    "progressive_default": ProgressiveRetriever(svc, RetrievalBudget(), scope)}                                 # release-correction default: no clause loop
        res = {"single": [], **{k: [] for k in variants}}
        stops = {k: defaultdict(int) for k in variants}
        calls = {k: [] for k in variants}
        ms = {"single": [], **{k: [] for k in variants}}
        import time as _t
        for msg, req in scen:
            t0 = _t.perf_counter()
            p1 = svc.retrieve(msg)
            ms["single"].append((_t.perf_counter() - t0) * 1000)
            res["single"].append((not p1.sufficient, not (req <= set(p1.tables)), len(req & set(p1.tables)) / len(req), p1.tokens))
            for k, pr in variants.items():
                t0 = _t.perf_counter()
                o = pr.gather(msg)
                ms[k].append((_t.perf_counter() - t0) * 1000)
                stops[k][o.stop_reason] += 1
                calls[k].append(o.calls)
                res[k].append((not o.pack.sufficient, not (req <= set(o.pack.tables)), len(req & set(o.pack.tables)) / len(req), o.pack.tokens))
    def stat(rows, times):
        flagged = [r for r in rows if r[0]]
        missing = [r for r in rows if r[1]]
        tp = sum(1 for r in rows if r[0] and r[1])
        ts = sorted(times)
        return {"n": len(rows), "flagged": len(flagged), "truly_missing": len(missing), "precision": round(tp / len(flagged), 3) if flagged else None,
                "recall": round(tp / len(missing), 3) if missing else None, "table_fraction": round(sum(r[2] for r in rows) / len(rows), 4),
                "all_required_found": round(1 - len(missing) / len(rows), 4), "tokens_mean": round(sum(r[3] for r in rows) / len(rows)),
                "ms_p50": round(ts[len(ts) // 2], 1), "ms_p95": round(ts[int(len(ts) * .95) - 1], 1)}
    out = {"split": "development only", "ranker": ranker, "single": stat(res["single"], ms["single"])}
    for k in variants:
        out[k] = stat(res[k], ms[k]) | {"stop_reasons": dict(stops[k]), "retrieval_calls_mean": round(sum(calls[k]) / len(calls[k]), 2), "retrieval_calls_max": max(calls[k])}
    out["note"] = ("precision = share of flagged packs that really lack a required table; recall = share of packs lacking one that were flagged; all_required_found = share of scenarios whose pack holds every "
                   "required table. Latency is wall time of the retrieval work on one CPU, no model.")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--assets", default=str(ID.assets_dir() or ""))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--budget", type=int, default=4000)
    ap.add_argument("--index", default="bm25", choices=["bm25f", "bm25"])
    ap.add_argument("--insufficiency", action="store_true", help="precision and recall of the insufficiency flag, single and progressive")
    ap.add_argument("--scenarios", action="store_true", help="Datasets B and C, development split only")
    ap.add_argument("--mask", action="store_true", help="remove table names from the questions first")
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    assets = Path(a.assets)
    bad = ID.verify_assets(assets)
    if any(not c[1] for c in bad.checks if c[0] == "synthetic_credit_nl2sql_gold_10000.json"):
        print("Dataset A is missing or not the recorded file", file=sys.stderr)
        return 2
    rep = run_insufficiency(assets, a.budget, a.index) if a.insufficiency else run_scenarios(assets, a.budget) if a.scenarios else run(assets, a.limit or None, a.budget, a.index, a.mask)
    text = json.dumps(rep, indent=1)
    if a.out:
        Path(a.out).write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
