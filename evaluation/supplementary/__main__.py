"""Command line of the evaluator-only harnesses. `python -m evaluation.supplementary --help`.

Run from the repository root. Deterministic commands need only the runtime's own offline environment (a disposable PostgreSQL, no GPU, no model). The only command that can reach a model is `run`,
which refuses to start without `--authorized-by` and is meant for the independent evaluator."""
from __future__ import annotations

import argparse
import importlib
import json
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def _emit(obj, out: str = "") -> None:
    text = json.dumps(obj, indent=1, default=str)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text)
    print(text if not out else json.dumps({"written": out, "bytes": len(text)}))


def _load(spec: str):
    mod, _, name = spec.partition(":")
    return getattr(importlib.import_module(mod), name)


def _cases(path: str):
    from .protocols import CaseInput
    return [CaseInput(c["case_id"], c["category"], c.get("turns", []), c.get("meta", {})) for c in json.loads(Path(path).read_text())]


@contextmanager
def dev_db():
    from nl2sql.original_db.loader import original_database
    from nl2sql.qa.engine import introspect, sample_values
    from nl2sql.retrieval.docs import read_constraints
    with original_database() as db:
        tables = introspect(db.reader_dsn)
        yield db, tables, sample_values(db.reader_dsn, tables), read_constraints(db.reader_dsn, tables)


# ------------------------------------------------------------------------------------------------ commands
def cmd_validate(a):
    from .configs import validate_all
    from .identity import runtime_identity, verify_runtime
    probs = verify_runtime()
    _emit({"ok": not probs, "problems": probs, "identity": runtime_identity(), "configs": validate_all()}, a.out)
    return 0 if not probs else 1


def cmd_matrix(a):
    from .plan import REASONS, matrix_markdown
    print(matrix_markdown())
    print()
    for k, v in REASONS.items():
        print(f"- {k}: {v}")
    return 0


def cmd_plan(a):
    from .plan import plan_runs, requests_upper_bound
    cases = _cases(a.cases)
    reuse = json.loads(Path(a.reuse).read_text()) if a.reuse else {}
    items = plan_runs(cases, repeats=a.repeats, include_derived_checks=a.derived_checks, reuse_applicable=reuse)
    from collections import Counter
    out = {"cases": Counter(c.category for c in cases), "items": Counter((i.arm, i.status) for i in items), "bound": requests_upper_bound(items, cases)}
    out["items"] = {f"{k[0]}:{k[1]}": v for k, v in out["items"].items()}
    _emit({**out, "plan": [i.__dict__ for i in items]} if a.out else out, a.out)
    return 0


def cmd_preflight(a):
    from .preflight import preflight
    r = preflight(model_url=a.model_url, embed_url=a.embed_url, dsn=a.dsn)
    _emit(r, a.out)
    return 0 if r["ok"] else 1


def _embedder(a):
    from .retrieval import CachedEmbedder, OpenAIEmbedder, SyntheticEmbedder
    if a.embedder == "synthetic":
        return CachedEmbedder(SyntheticEmbedder(a.dim))
    return CachedEmbedder(OpenAIEmbedder(url=a.embed_url, model=a.embed_model, authorized_by=a.authorized_by or "", max_requests=a.max_embed_requests,
                                         log_path=(Path(a.out).with_suffix(".embed.jsonl") if a.out else None)), a.embed_cache)


def cmd_retrieval_dev(a):
    from nl2sql.original_db import identity as ID
    from . import configs as C
    from . import devdata as D
    from . import retrieval as R
    assets = Path(a.assets or ID.assets_dir())
    emb = _embedder(a)
    try:
        return _retrieval_dev(a, assets, emb, D, C, R)
    finally:
        if hasattr(emb, "flush"):
            emb.flush()                                         # every paid-for embedding is kept, also when a cap or an error stops the run


def _retrieval_dev(a, assets, emb, D, C, R):
    with dev_db() as (db, tables, samples, cons):
        ids = {t["table_id"] for t in tables}
        cases = D.scenarios(assets) + D.dataset_a(assets, ids, a.n_a, mask=True) + (D.dataset_a(assets, ids, a.n_named, mask=False) if a.n_named else [])
        plan = [("R0", C.R0), ("R0+G", C.PUBLISHED_RETRIEVAL), ("R1", C.R1), ("R1+G", C.with_graph(C.R1)), ("R2", C.R2), ("R2+G", C.with_graph(C.R2)), ("R3", C.R3), ("R3+G", C.with_graph(C.R3)), ("R4", C.R4)]
        out = {"evidence_grade": emb.evidence_grade, "workloads": {"development_scenarios": sum(1 for c in cases if c.stratum.endswith("scenario")), "dataset_a_masked": a.n_a, "dataset_a_named": a.n_named},
               "note": "exposed development material, not held-out evidence" + ("; TEST DOUBLE EMBEDDER: these numbers are mechanics only and must not be reported as retrieval quality" if emb.evidence_grade != "live" else ""),
               "configs": {}, "index_construction": None}
        vecs = None
        emb.encode([c.question for c in cases], "query")       # one batched pass over every case question: a live embedder is then asked for each distinct text exactly once, in batches
        for label, rc in plan:
            if rc.ranker in ("dense", "hybrid") and vecs is None:
                with R.ResourceMeter() as m:
                    svc = R.RetrievalService(tables, rcfg=rc, embedder=emb, samples=samples, constraints=cons)
                vecs = svc.index.vecs
                out["index_construction"] = {"cold": R.index_cost(svc, emb), "resources": m.result}
            else:
                svc = R.RetrievalService(tables, rcfg=rc, embedder=emb if rc.ranker in ("dense", "hybrid") else None, doc_vecs=vecs if rc.ranker in ("dense", "hybrid") else None,
                                         samples=samples, constraints=cons)
            res = R.evaluate(svc, cases, progressive=a.progressive)
            out["configs"][label] = {"config": rc.as_dict(), "digest": rc.digest(), "summary": res["summary"], "cost": R.index_cost(svc, emb if rc.ranker in ("dense", "hybrid") else None)}
            if a.rows:
                out["configs"][label]["rows"] = res["rows"]
        out["embedder"] = emb.describe()
        out["embedding_budget"] = R.embedding_budget(emb)
        if a.select:
            if emb.evidence_grade != "live":
                out["selection"] = "refused: parameters are not selected with a test-double embedder"
            else:
                base = out["configs"]["R0+G"]["summary"]["overall"]["tokens_mean"]
                sel = {}
                for name, rc0 in (("R2", C.R2), ("R3", C.R3), ("R4", C.R4)):
                    grid = []
                    for ar in R.GRID["anchor_rel"]:
                        for ds in R.GRID["dense_score"]:
                            for pl, pd in (R.GRID["pools"] if rc0.ranker == "hybrid" else [(20, 20)]):
                                rc = C.replace(rc0, graph=True, anchor_rel=ar, dense_score=ds, pool_lexical=pl, pool_dense=pd)
                                svc = R.RetrievalService(tables, rcfg=rc, embedder=emb, doc_vecs=vecs, samples=samples, constraints=cons)
                                grid.append({"params": {"anchor_rel": ar, "dense_score": ds, "pool_lexical": pl, "pool_dense": pd}, "summary": R.evaluate(svc, cases)["summary"]["overall"]})
                    sel[name] = R.select_parameters(grid, base)
                out["selection"] = sel
                if a.freeze:
                    out["frozen"] = R.freeze_parameters(a.freeze, {"R2": C.R2, "R3": C.R3, "R4": C.R4}, sel, emb.describe(), out["workloads"])
    _emit(out, a.out)
    return 0


def cmd_graph_dev(a):
    from nl2sql.original_db import identity as ID
    from nl2sql.qa.engine import Engine
    from . import devdata as D
    from . import graphlab as G
    from .doubles import Script
    from .replay import Replayer
    assets = Path(a.assets or ID.assets_dir())
    with dev_db() as (db, tables, samples, cons):
        ids = {t["table_id"] for t in tables}
        cases = D.scenarios(assets) + D.dataset_a(assets, ids, a.n_a, mask=True)
        out = {"note": "exposed development material; graph variants are filters on the runtime checker's findings", "workloads": {"cases": len(cases)}}
        out["discovery"] = G.discovery(tables, samples, cons, cases, configs=("G0", "G1", "G2", "G3"), progressive=a.progressive)
        if not a.rows:
            out["discovery"].pop("rows", None)
        eng = Engine(db.reader_dsn, Script(), "R1", registry={"R1": lambda *x, **k: None})
        rp = Replayer(eng)
        gold = json.loads((assets / D.GOLD_FILE).read_text())["examples"]
        step = max(1, len(gold) // a.n_gold)
        ctr = G.gold_controls([g["sql"] for g in gold[::step][:a.n_gold]], rp.graph, rp.meta) + G.structural_controls(rp.graph, rp.meta, 24)
        vm = G.validation_matrix(rp, ctr)
        vm.pop("rows", None) if not a.rows else None
        out["validation"] = vm
        out["scope"] = [G.scope_probe(tables, samples, cons, cases, {h}) for h in a.hide.split(",") if h in ids]
        out["graph_scale"] = G.graph_scale(tables)
    _emit(out, a.out)
    return 0


def cmd_reuse_replay(a):
    from nl2sql.knowledge.construct import oracle as O
    from nl2sql.knowledge.repository import KnowledgeRepository
    from nl2sql.original_db import identity as ID
    from . import devdata as D
    from . import reuse as U
    from .doubles import Script
    from .replay import Replayer
    from .systems import make_env
    assets = Path(a.assets or ID.assets_dir())
    repo = KnowledgeRepository.load()
    data = O.Data.from_snapshot(json.loads(ID.SNAPSHOT.read_text()))
    with dev_db() as (db, tables, samples, cons), tempfile.TemporaryDirectory() as wd:
        script = Script()
        env = make_env(db.reader_dsn, script, Path(wd) / "ledger.jsonl", cap=100, work=Path(wd) / "w", counter=lambda x: len(x) // 4)
        ids = {t["table_id"] for t in tables}
        controls = [c.question for c in D.dataset_a(assets, ids, a.n_controls, mask=False)] + [c.question for c in D.scenarios(assets, 80)]
        pools = U.build_pools(repo, data, samples, controls)
        probe = U.ReuseProbe(env.engine, repo)
        everything = [r for v in pools.values() for r in v]
        base = U.replay(probe, everything)
        out = {"note": "controlled mixtures are a sensitivity axis, not production recurrence; eligibility is by construction; per-hit live cost comes from the independent evaluator", "pool_sizes": {k: len(v) for k, v in pools.items()},
               "all_kinds": base["summary"], "environment_controls": U.environment_controls(probe, pools["exact"]),
               "conditional_correctness": U.conditional_correctness(Replayer(env.engine), base["rows"], data, repo, a.oracle_limit)}
        out["mixtures"] = {}
        for mix in U.MIXES:
            wl = U.build_workload(pools, mix, a.n, seed=a.seed)
            s = U.replay(probe, wl)["summary"]
            out["mixtures"][f"{int(mix * 100)}%"] = {k: s[k] for k in ("n", "eligible", "hits", "true_hits", "false_reuse", "recall_on_eligible", "match_precision", "false_reuse_rate", "match_us_p50", "match_us_p95")}
        tpl = sorted(repo.templates(), key=lambda x: x["id"])[0]
        out["path_costs"] = U.path_costs(env, script, tpl)
        from .configs import published_runtime_defaults
        from .identity import canonical_digest
        dd = canonical_digest(published_runtime_defaults())
        rec = U.recorded_confirmation_costs(repo.manifest.get("pack_sha256", ""), dd)
        cur = {"pack_sha256": repo.manifest.get("pack_sha256"), "model": "edumas-qwen38-bf16 (Qwen3.8-27B BF16)", "defaults_digest": dd}
        out["recorded_cost_compatibility"] = {k: dict(zip(("compatible", "differs_in"), v.compatible(cur))) for k, v in rec.items()}
        out["projection_example"] = {"note": "illustrative, analytical: seconds from the recorded campaign only if compatible; token counts were not recorded", "rows": [
            U.project(m, base["summary"]["recall_on_eligible"] or 0, rec["hit"].cost, rec["miss"].cost, base["summary"]["match_us_p50"] / 1e6, base["summary"]["false_reuse_rate"] or 0) for m in U.MIXES]}
    _emit(out, a.out)
    return 0


def cmd_state_replay(a):
    from . import consult as K
    from .doubles import Script
    from .systems import make_env
    with dev_db() as (db, tables, samples, cons), tempfile.TemporaryDirectory() as wd:
        def fresh():
            s = Script()
            return make_env(db.reader_dsn, s, Path(tempfile.mkdtemp(dir=wd)) / "l.jsonl", cap=100, work=Path(tempfile.mkdtemp(dir=wd)), counter=lambda x: len(x) // 4), s
        out = {"note": "scripted model, deterministic: counts what each state mechanism leaves current or lets through; nothing stale executes in either arm", "scenarios": K.stale_scenarios(fresh)}
    _emit(out, a.out)
    return 0


def cmd_replay(a):
    from nl2sql.qa.engine import Engine
    from . import replay as RP
    from .doubles import Script
    from .ledger import RequestLedger
    scorer = _load(a.scorer)() if a.scorer else None
    recs = [r for r in RequestLedger(a.ledger).attempts() if r["arm"] == a.arm and r["attempt_idx"] == 0]
    props = [p for p in (RP.proposals_from_receipt(r) for r in recs) if p]
    eng = Engine(a.dsn, Script(), "R1", registry={"R1": lambda *x, **k: None})
    rows = RP.replay(RP.Replayer(eng), props, scorer, arm_name=a.arm)
    _emit({"arm_receipts": len(recs), "proposals": len(props), "summary": RP.summarize(rows), "rows": rows if a.rows else "omitted (--rows)"}, a.out)
    return 0


def cmd_run(a):
    if not a.authorized_by:
        print("refused: a live run needs --authorized-by. The independent evaluator owns the live campaign; this harness never starts one on its own.", file=sys.stderr)
        return 2
    from .consult import consult_mode
    from .identity import verify_runtime
    from .systems import make_env, run_attempt
    probs = verify_runtime()
    if probs:
        print("refused: " + "; ".join(probs), file=sys.stderr)
        return 2
    chat = _load(a.chat)()
    sim = _load(a.simulator)()
    scorer = _load(a.scorer)() if a.scorer else None
    cases = _cases(a.cases)
    env = make_env(a.dsn, chat, a.ledger, cap=a.cap, transport_retries=a.transport_retries, work=a.work)
    done = 0
    from .ledger import BudgetExhausted
    try:
        for name in a.systems.split(","):
            if name in ("C3", "C4"):
                print(f"{name} is the {'A3' if name == 'C3' else 'A4'} system: run {'A3' if name == 'C3' else 'A4'}; the same receipts serve both experiments", file=sys.stderr)
                return 2
            mode = consult_mode(name) if name in ("C0", "C1", "C2") else name
            for c in cases:
                r = run_attempt(env, mode, c, sim, 0, scorer)
                done += int(r is not None)
    except BudgetExhausted as e:
        print(f"stopped: {e}", file=sys.stderr)
    print(json.dumps({"attempts_run": done, "ledger": a.ledger, "requests_used": env.ledger.used}))
    return 0


def cmd_manifest(a):
    from .manifest import build_manifest
    _emit(build_manifest(), a.out)
    return 0


def cmd_verify(a):
    """Check that the evaluator files and the runtime are exactly what the manifest recorded."""
    from .identity import evaluator_files, verify_runtime
    m = json.loads(Path(a.manifest).read_text())
    now = evaluator_files()
    changed = sorted(k for k, h in m["evaluator_files"].items() if k in now and now[k] != h)
    missing = sorted(k for k in m["evaluator_files"] if k not in now)
    extra = sorted(k for k in now if k not in m["evaluator_files"])
    runtime = verify_runtime()
    ok = not (changed or missing or extra or runtime)
    _emit({"ok": ok, "evaluator_files": len(m["evaluator_files"]), "changed": changed, "missing": missing, "extra": extra, "runtime_problems": runtime}, a.out)
    return 0 if ok else 1


def cmd_smoke(a):
    from . import smoke
    r = smoke.run()
    _emit(r, a.out)
    return 0 if r["ok"] else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m evaluation.supplementary", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, **kw):
        p = sub.add_parser(name, **kw)
        p.set_defaults(fn=fn)
        p.add_argument("--out", default="")
        return p
    add("validate", cmd_validate)
    add("matrix", cmd_matrix)
    p = add("plan", cmd_plan); p.add_argument("--cases", required=True); p.add_argument("--reuse", default=""); p.add_argument("--repeats", type=int, default=1); p.add_argument("--derived-checks", action="store_true")
    p = add("preflight", cmd_preflight); p.add_argument("--model-url", default=""); p.add_argument("--embed-url", default=""); p.add_argument("--dsn", default="")
    p = add("retrieval-dev", cmd_retrieval_dev)
    p.add_argument("--assets", default=""); p.add_argument("--embedder", choices=["synthetic", "openai"], default="synthetic"); p.add_argument("--dim", type=int, default=256)
    p.add_argument("--authorized-by", default=""); p.add_argument("--embed-url", default=""); p.add_argument("--embed-model", default=""); p.add_argument("--embed-cache", default="")
    p.add_argument("--max-embed-requests", type=int, default=400); p.add_argument("--n-a", type=int, default=300); p.add_argument("--n-named", type=int, default=0)
    p.add_argument("--progressive", action="store_true"); p.add_argument("--rows", action="store_true"); p.add_argument("--select", action="store_true"); p.add_argument("--freeze", default="")
    p = add("graph-dev", cmd_graph_dev); p.add_argument("--assets", default=""); p.add_argument("--n-a", type=int, default=200); p.add_argument("--n-gold", type=int, default=60)
    p.add_argument("--hide", default="credit.credit_tradelines,income.income_records"); p.add_argument("--progressive", action="store_true"); p.add_argument("--rows", action="store_true")
    p = add("reuse-replay", cmd_reuse_replay); p.add_argument("--assets", default=""); p.add_argument("--n", type=int, default=400); p.add_argument("--seed", type=int, default=0)
    p.add_argument("--n-controls", type=int, default=200); p.add_argument("--oracle-limit", type=int, default=120)
    add("state-replay", cmd_state_replay)
    p = add("replay", cmd_replay); p.add_argument("--ledger", required=True); p.add_argument("--dsn", required=True); p.add_argument("--arm", default="A1"); p.add_argument("--scorer", default=""); p.add_argument("--rows", action="store_true")
    p = add("run", cmd_run)
    p.add_argument("--authorized-by", default=""); p.add_argument("--chat", required=True); p.add_argument("--simulator", required=True); p.add_argument("--scorer", default="")
    p.add_argument("--dsn", required=True); p.add_argument("--cases", required=True); p.add_argument("--systems", required=True); p.add_argument("--ledger", required=True)
    p.add_argument("--cap", type=int, default=None); p.add_argument("--transport-retries", type=int, default=0); p.add_argument("--work", default="")
    add("manifest", cmd_manifest)
    p = add("verify", cmd_verify); p.add_argument("--manifest", default=str(ROOT / "docs/supplementary/SUPPLEMENTARY_COMPARATOR_MANIFEST.json"))
    add("smoke", cmd_smoke)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
