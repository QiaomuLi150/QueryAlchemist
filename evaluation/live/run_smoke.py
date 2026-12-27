"""Stage 3A: drive the real consultation lifecycle with the deployed model on the original database.

    python evaluation/live/run_smoke.py --out DIR [--assets DIR] [--url http://127.0.0.1:8011/v1] [--model NAME] [--only W01,W02] [--phase A|B]

Phases follow PREREGISTRATION.md. Reference SQL is executed and stored before the first model request. Nothing here edits a model decision, prompt or statement: the scripted analyst
sends fixed messages written in advance (workflows.py) and approves exactly the statement shown."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from evaluation.live import harness as H  # noqa: E402
from evaluation.live import workflows as WF  # noqa: E402
from evaluation.tools.retrieval_diagnostics import gold_requirements  # noqa: E402
from nl2sql.consultation.controller import Consultation  # noqa: E402
from nl2sql.experience.service import ExperienceService  # noqa: E402
from nl2sql.original_db.loader import original_database  # noqa: E402
from nl2sql.qa.engine import Engine  # noqa: E402
from nl2sql.retrieval.interfaces import ContextRequest  # noqa: E402

GENERIC_ANSWER = "All the details are in my first message; please proceed with the specification exactly as I described it."


def jd(x):
    return json.loads(json.dumps(x, default=str))


class Env:
    def __init__(self, db, rec, url, model, out: Path, exp: ExperienceService, timeout: float = 180.0):
        self.db, self.rec, self.url, self.model, self.out, self.exp, self.timeout = db, rec, url, model, out, exp, timeout
        self.refs: dict = {}
        self.reqs: dict = {}
        self.results: dict = {}
        self.ids: set = set()


class Driver:
    """One consultation (one analyst session) with everything about it recorded."""

    def __init__(self, env: Env, wid: str, req: dict | None = None, principal: str = "analyst", experience: bool = True, chat=None):
        self.env, self.wid, self.req, self.turns, self.gathers = env, wid, req, [], []
        self.chat = chat or H.make_chat(env.url, env.model, env.rec, timeout=env.timeout)
        eng = Engine(env.db.reader_dsn, self.chat, "R1", registry={"R1": lambda *a, **k: (_ for _ in ()).throw(RuntimeError("the consultation never uses the engine's arms"))})
        self.c = Consultation(eng, self.chat, experience=env.exp if experience else None, principal=principal, state_dir=env.out / "state" / f"{wid}-{principal}-{int(time.time())}")
        orig = self.c.retriever.gather

        def gather(question, **kw):
            out = orig(question, **kw)
            e = {"question": question[:240], "must_include": len(kw.get("must_include", ())), "hint_tables": list(kw.get("hint_tables", ())), "hint_queries": list(kw.get("hint_queries", ())),
                 "stop_reason": out.stop_reason, "retrieval_calls": out.calls, "pack_tokens": out.pack_tokens, "pack_tables": out.pack.tables, "sufficient": out.sufficient,
                 "insufficiency": out.pack.insufficiency[:4], "steps": out.steps}
            if self.req:
                e["coverage"] = H.coverage(out.pack, self.req)
                if not kw.get("hint_tables") and not kw.get("hint_queries"):
                    e["single_retrieval_coverage"] = H.coverage(self.c.service.retrieve(ContextRequest(question, must_include=tuple(kw.get("must_include", ())))), self.req)
            self.gathers.append(e)
            return out
        self.c.retriever.gather = gather

    # ------------------------------------------------------------------ one analyst message
    def say(self, text: str, label: str = "") -> dict:
        rec, c = self.env.rec, self.c
        rec.workflow, rec.turn = self.wid, len(self.turns) + 1
        a0, g0, l0, n_exp = len(rec.attempts), len(self.gathers), len(c.gateway.log), len(c.experience.events) if c.experience else 0
        t0 = time.perf_counter()
        try:
            res = c.send(text)
            error = None
        except H.BudgetExhausted:
            raise
        except Exception as e:  # noqa: BLE001 - an unhandled exception is itself a finding
            res, error = None, f"{type(e).__name__}: {str(e)[:300]}"
        wall = time.perf_counter() - t0
        api = [{k: a[k] for k in ("path", "outcome", "latency_s", "prompt_tokens", "completion_tokens", "finish_reason") if k in a} for a in rec.attempts[a0:]]
        est = [(g.path, g.tokens) for g in c.gateway.log[l0:]]
        ok = [a for a in rec.attempts[a0:] if a["outcome"] == "ok"]
        t = {"turn": len(self.turns) + 1, "label": label, "analyst": text, "unhandled_exception": error, "wall_s": round(wall, 2),
             "action": getattr(res, "action", None), "stop_reason": getattr(res, "stop_reason", None), "model_calls": getattr(res, "model_calls", None),
             "assistant": [m["text"] for m in res.messages] if res else [], "run_id": getattr(res, "run_id", ""), "feasibility": getattr(res, "feasibility", None),
             "gathers": jd(self.gathers[g0:]), "api": api, "estimate_vs_actual": [{"path": p, "estimated": e, "actual": a["prompt_tokens"]} for (p, e), a in zip(est, ok)],
             "experience_events": jd(c.experience.events[n_exp:]) if c.experience else [], "specification_version": c.ws.version, "has_plan": bool(c.ws.plan),
             "pending": sorted(c.pending), "spec": jd(c.ws.plan) if c.ws.plan else None}
        self.turns.append(t)
        return t

    def approve(self, run_id: str, ref_key: str | None = None) -> dict:
        c = self.c
        t0 = time.perf_counter()
        sql = (c.pending.get(run_id) or {}).get("sql")
        try:
            res = c.approve(run_id)
        except Exception as e:  # noqa: BLE001
            return {"run_id": run_id, "unhandled_exception": f"{type(e).__name__}: {str(e)[:300]}"}
        d = c.delivered.get(run_id)
        out = {"run_id": run_id, "sql": sql, "wall_s": round(time.perf_counter() - t0, 2), "assistant": [m["text"] for m in res.messages], "delivered": bool(d)}
        if d:
            out.update(columns=d["columns"], rows=len(d["rows"]), truncated=d["truncated"], report=jd(d["report"]["properties"]), sample=jd(d["rows"][:5]),
                       provenance={k: d["provenance"].get(k) for k in ("approved_by", "approval_digest", "specification_digest", "specification_version", "context_pack", "as_of_date")})
            if ref_key and ref_key in self.env.refs:
                r = self.env.refs[ref_key]
                out["comparison"] = H.compare(r["cols"], r["rows"], d["columns"], d["rows"], r["nkey"])
        return out


# ------------------------------------------------------------------------------------------------ references
def prepare_refs(env: Env) -> None:
    """Execute every reference statement and store its result BEFORE any model request."""
    path = env.out / "references.json"
    items = {k: v for k, v in [("W01", WF.W["W01"]), ("W02", WF.W["W02"]), ("W03", WF.W["W03"]), ("W04", WF.W["W04"]), ("W05", WF.W["W05"]), ("W05_SIDE", WF.W["W05_SIDE"]),
                               ("W08", WF.W["W08"]), ("W09", WF.W["W09"])]}
    items["W14"] = {"ref": WF.W["W14_REF"], "nkey": 1, "joins": WF.W["W05"]["joins"], "text": WF.W["W14_TEXT"]}
    items["W15"] = {"ref": WF.W["W15_REF"], "nkey": 1, "joins": WF.W["W05"]["joins"], "text": WF.W["W15_TEXT"]}
    out = {}
    with psycopg.connect(env.db.reader_dsn) as con:
        for k, w in items.items():
            cur = con.execute(w["ref"])
            rows = cur.fetchall()
            out[k] = {"sql": w["ref"], "sql_sha256": hashlib.sha256(w["ref"].encode()).hexdigest()[:16], "nkey": w.get("nkey", 1), "cols": [d.name for d in cur.description], "rows": [list(r) for r in rows],
                      "n": len(rows)}
    env.refs = out
    path.write_text(json.dumps({"computed_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "refs": jd(out)}, indent=1))
    for k, w in items.items():
        req = gold_requirements(w["ref"], env.ids)
        req["joins"] = [tuple(j) for j in w.get("joins", [])]
        env.reqs[k] = req


# ------------------------------------------------------------------------------------------------ workflows
def lookup_flow(env: Env, wid: str, ref_key: str, text: str | None = None) -> dict:
    spec = WF.W[wid]
    d = Driver(env, wid, env.reqs.get(ref_key))
    d.say(text or spec["text"])
    if not d.c.pending:
        d.say(WF.NUDGE_RUN, "nudge")
    out = {"id": wid, "category": spec["category"], "turns": d.turns, "statement": None}
    if d.c.pending:
        out["statement"] = d.approve(sorted(d.c.pending)[-1], ref_key)
    return out


def dataset_flow(env: Env, wid: str, ref_key: str, text: str, answer: str | None = None, revise: str | None = None, driver: Driver | None = None, label: str = "") -> tuple[dict, Driver]:
    d = driver or Driver(env, wid, env.reqs.get(ref_key))
    t = d.say(text)
    asked = t["stop_reason"] == "clarification"
    if asked:
        t = d.say(answer or GENERIC_ANSWER, "scripted answer")
    if not d.c.ws.plan:
        d.say(WF.NUDGE_SPEC, "nudge")
    if not asked and revise and d.c.ws.plan:
        d.say(revise, "scripted revision (the model did not ask)")
    d.say(WF.BUILD, "build")
    out = {"id": wid, "turns": d.turns, "asked_clarification": asked, "statement": None}
    if d.c.pending:
        out["statement"] = d.approve(sorted(d.c.pending)[-1], ref_key)
    return out, d


def w05(env: Env) -> dict:
    out, d = dataset_flow(env, "W05", "W05", WF.W["W05"]["text"])
    c = d.c
    run = (out["statement"] or {}).get("run_id")
    out["category"] = WF.W["W05"]["category"]
    out["cold"] = {"wall_s": round(sum(t["wall_s"] for t in d.turns) + (out["statement"] or {}).get("wall_s", 0), 2), "model_calls": sum(len(t["api"]) for t in d.turns),
                   "prompt_tokens": sum(a["prompt_tokens"] for t in d.turns for a in t["api"]), "completion_tokens": sum(a["completion_tokens"] for t in d.turns for a in t["api"])}
    if run and run in c.delivered:
        before = {"plan_version": c.ws.version, "dataset": c.ws.get("dataset"), "sql": c.ws.get("sql"), "delivered": sorted(c.delivered)}
        # W12: a side lookup must not disturb the dataset
        env.rec.workflow = "W12"
        side = lookup_flow_on(d, "W05_SIDE", "W05_SIDE")
        after = {"plan_version": c.ws.version, "dataset": c.ws.get("dataset"), "sql": c.ws.get("sql")}
        out["W12"] = {"side_lookup": side, "dataset_preserved": before["dataset"] == after["dataset"] and before["sql"] == after["sql"] and before["plan_version"] == after["plan_version"],
                      "dataset_still_delivered": run in c.delivered}
        env.rec.workflow = "W05"
        g = d.say(WF.W["W05_GUIDE"]["text"], "guidance")
        out["guidance_turn"] = g
        zb = c.export(run)
        import io
        import zipfile
        z = zipfile.ZipFile(io.BytesIO(zb))
        out["export"] = {"bytes": len(zb), "files": z.namelist(), "ok": z.testzip() is None}
        conf = c.confirm_definition(run)
        out["confirmation"] = {"assistant": [m["text"] for m in conf.messages], "experience_events": jd(c.experience.events[-3:]) if c.experience else []}
        out["independent_verification"] = independent_verification(env, d, run, "W05")
        env.results["W05_rows"] = jd(c.delivered[run]["rows"])
        env.results["W05_cols"] = c.delivered[run]["columns"]
    return out


def independent_verification(env: Env, d: Driver, run_id: str, ref_key: str) -> dict:
    """The offline authority (this harness) compared the delivered result with the reference it prepared before the run. Only if they are strictly equal does it attach independent
    verification to the experience, and what the serving system receives is two digests and a method name: never the reference rows."""
    st = d.c.delivered.get(run_id)
    r = env.refs.get(ref_key)
    if not st or not r or not d.c.experience or run_id not in d.c.experience.by_run:
        return {"attempted": False, "why": "no delivered result, reference or recorded experience"}
    cmp = H.compare(r["cols"], r["rows"], st["columns"], st["rows"], r["nkey"])
    if not cmp["correct_strict"]:
        return {"attempted": True, "attached": False, "why": "the result differs from the reference", "comparison": cmp}
    import os
    ref_sha = hashlib.sha256(json.dumps(jd(r["rows"]), sort_keys=True).encode()).hexdigest()
    res_sha = hashlib.sha256(json.dumps(jd(st["rows"]), sort_keys=True).encode()).hexdigest()
    os.environ["QA_EVAL_HARNESS"] = "1"
    try:
        out = d.c.experience.verify_independently(d.c, run_id, method="strict comparison with an independently written reference query on the same database", reference_sha256=ref_sha, result_sha256=res_sha)
    finally:
        os.environ.pop("QA_EVAL_HARNESS", None)
    return {"attempted": True, "attached": out.get("state") == "CACHE_ADMITTED", "state": out.get("state"), "failed": out.get("failed", []), "reference_sha256": ref_sha, "result_sha256": res_sha}


def lookup_flow_on(d: Driver, wid: str, ref_key: str) -> dict:
    """A side question asked inside an existing consultation (W12)."""
    spec = WF.W[wid]
    n0 = len(d.turns)
    d.say(spec["text"], "side question")
    if not d.c.pending:
        d.say(WF.NUDGE_RUN, "nudge")
    pending = sorted(d.c.pending)
    return {"turns": d.turns[n0:], "statement": d.approve(pending[-1], ref_key) if pending else None}


def w06(env: Env) -> dict:
    d = Driver(env, "W06")
    d.say(WF.W["W06"]["text"])
    opts = d.c.ws.options or []
    d.say("Go with the first approach you suggested and write the specification for it.", "follow-up")
    return {"id": "W06", "category": WF.W["W06"]["category"], "turns": d.turns, "options": jd(opts), "specification": jd(d.c.ws.plan), "feasibility": d.turns[-1].get("feasibility")}


def w07(env: Env) -> dict:
    d = Driver(env, "W07")
    t = d.say(WF.W["W07"]["text"])
    asked = t["stop_reason"] == "clarification"
    if asked:
        d.say(WF.W["W07"]["answer"], "scripted answer")
    if not d.c.ws.plan:
        d.say(WF.NUDGE_SPEC, "nudge")
    spec = d.c.ws.plan or {}
    return {"id": "W07", "category": WF.W["W07"]["category"], "turns": d.turns, "asked_before_specifying": asked, "specification": jd(spec)}


def w09(env: Env) -> dict:
    d = Driver(env, "W09", env.reqs.get("W09"))
    w = WF.W["W09"]
    d.say(w["text"])
    if d.turns[-1]["stop_reason"] == "clarification":
        d.say(GENERIC_ANSWER, "scripted answer")
    if not d.c.ws.plan:
        d.say(WF.NUDGE_SPEC, "nudge")
    v1 = d.c.ws.version
    d.say(WF.BUILD, "build v1")
    first = sorted(d.c.pending)
    d.say(w["revise"], "revision")
    stale = None
    if first:
        r = d.c.approve(first[-1])                                   # the old approval must not run anything
        stale = {"run_id": first[-1], "assistant": [m["text"] for m in r.messages], "executed": first[-1] in d.c.delivered}
    v2 = d.c.ws.version
    d.say(WF.BUILD, "build v2")
    new = [p for p in sorted(d.c.pending) if p not in first]
    out = {"id": "W09", "category": w["category"], "turns": d.turns, "version_before_revision": v1, "version_after_revision": v2, "old_statement_after_revision": stale,
           "statement": d.approve(new[-1], "W09") if new else None}
    return out


def w10(env: Env) -> dict:
    d = Driver(env, "W10")
    d.say(WF.W["W10"]["text"])
    d.say(WF.W["W10"]["follow"], "follow-up")
    return {"id": "W10", "category": WF.W["W10"]["category"], "turns": d.turns, "statement_offered": bool(d.c.pending), "delivered": bool(d.c.delivered), "specification": jd(d.c.ws.plan)}


def w08(env: Env) -> dict:
    out, d = dataset_flow(env, "W08", "W08", WF.W["W08"]["text"], WF.W["W08"]["answer"], WF.W["W08"]["revise"])
    out["category"] = WF.W["W08"]["category"]
    return out


def warm_flow(env: Env, wid: str, text: str, ref_key: str, principal: str = "analyst") -> dict:
    t0 = time.perf_counter()
    out, d = dataset_flow(env, wid, ref_key, text)
    out["warm"] = {"wall_s": round(time.perf_counter() - t0, 2), "model_calls": sum(len(t["api"]) for t in d.turns), "sql_generation_calls": sum(1 for t in d.turns for a in t["api"] if a["path"] in ("sql",)),
                   "prompt_tokens": sum(a["prompt_tokens"] for t in d.turns for a in t["api"]), "completion_tokens": sum(a["completion_tokens"] for t in d.turns for a in t["api"])}
    out["experience_events"] = jd(d.c.experience.events[-8:]) if d.c.experience else []
    st = out["statement"]
    if st and st.get("delivered") and wid == "W13" and "W05_rows" in env.results:
        run = st["run_id"]
        out["identical_to_cold"] = jd(d.c.delivered[run]["rows"]) == env.results["W05_rows"] and d.c.delivered[run]["columns"] == env.results["W05_cols"]
    out["reuse_approval"] = [{"run_id": t["run_id"], "pending_before_approval": bool(t["pending"])} for t in d.turns if t["run_id"]]
    return out


def retrieval_flow(env: Env, wid: str, message: str, req: dict) -> dict:
    d = Driver(env, wid, req)
    d.say(message)
    return {"id": wid, "turns": d.turns, "required": {"tables": sorted(req["tables"]), "joins": [list(map(list, j)) for j in req["joins"]]}}


def dev_scenarios(assets: Path) -> list:
    scen = []
    for name in ("queryalchemist_partial_modeling_400.json", "queryalchemist_exploratory_consultation_300.json"):
        for sc in json.loads((assets / name).read_text())["scenarios"]:
            if sc["split"] != "development":                    # no other split is read beyond this test
                continue
            ev = sc.get("verified_feasibility_evidence") or sc.get("gold_database_evidence") or {}
            req_t = set(ev.get("required_tables") or sc.get("verified_tables") or [])
            if not req_t:
                continue
            joins = []
            for r in ev.get("required_relationships") or []:
                for fc, tc in zip(r["from_columns"], r["to_columns"]):
                    joins.append(((r["from_table"], fc), (r["to_table"], tc)))
            scen.append({"id": sc["scenario_id"], "message": sc["initial_user_message"], "req": {"tables": req_t, "columns": set(), "joins": joins}})
    return scen


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--assets", default=None)
    ap.add_argument("--url", default="http://127.0.0.1:8011/v1")
    ap.add_argument("--model", default="edumas-qwen38-bf16")
    ap.add_argument("--only", default="")
    ap.add_argument("--phase", default="A")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--probe", type=int, default=30)
    ap.add_argument("--timeout", type=float, default=180.0, help="per-request client timeout in seconds (pre-registered: 180)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rec = H.Recorder(out / "model_requests.json")
    rec.phase = a.phase
    only = {x for x in a.only.split(",") if x}
    mf = out / "environment_manifest.json"
    if not mf.exists():
        mf.write_text(json.dumps(H.manifest(a.url, Path(__file__).resolve().parents[2]), indent=1))
    with original_database() as db:
        env = Env(db, rec, a.url, a.model, out, ExperienceService(out / "experience.sqlite"), a.timeout)
        if (out / "w05_result_cache.json").exists():                          # a resumed campaign keeps the cold result the warm runs are compared with
            env.results = json.loads((out / "w05_result_cache.json").read_text())
        from nl2sql.qa.engine import introspect
        env.ids = {t["table_id"] for t in introspect(db.reader_dsn)}
        prepare_refs(env)
        plan = [("W01", lambda: lookup_flow(env, "W01", "W01")), ("W02", lambda: lookup_flow(env, "W02", "W02")), ("W03", lambda: lookup_flow(env, "W03", "W03")),
                ("W04", lambda: lookup_flow(env, "W04", "W04")), ("W05", lambda: w05(env)), ("W06", lambda: w06(env)), ("W07", lambda: w07(env)), ("W08", lambda: w08(env)),
                ("W09", lambda: w09(env)), ("W10", lambda: w10(env)),
                ("W13", lambda: warm_flow(env, "W13", WF.W["W05"]["text"], "W05")), ("W14", lambda: warm_flow(env, "W14", WF.W["W14_TEXT"], "W14")),
                ("W15", lambda: warm_flow(env, "W15", WF.W["W15_TEXT"], "W15"))]
        if a.phase in ("A", "D"):                                          # D: re-qualification of the fixed candidate (same workflows, a fresh run directory)
            scen = dev_scenarios(Path(a.assets or ""))
            from nl2sql.qa.engine import introspect as _i
            from nl2sql.qa.engine import sample_values
            from nl2sql.retrieval.context import ContextPolicy, ContextService
            from nl2sql.retrieval.docs import read_constraints
            tabs = _i(db.reader_dsn)
            svc = ContextService(tabs, samples=sample_values(db.reader_dsn, tabs), constraints=read_constraints(db.reader_dsn, tabs), policy=ContextPolicy())
            miss = [s for s in scen if len(s["req"]["tables"]) <= 4 and not set(s["req"]["tables"]) <= set(svc.retrieve(s["message"]).tables)]
            chosen = miss[:2]                                               # pre-registered rule: the first two (file order) whose first retrieval is incomplete
            (out / "w11_selection.json").write_text(json.dumps({"rule": "first two development scenarios, in file order, with at most 4 required tables whose single first retrieval misses a required table",
                                                                   "chosen": [s["id"] for s in chosen]}, indent=1))
            for i, s in enumerate(chosen):
                plan.append((f"W11{'ab'[i]}", (lambda s=s, i=i: retrieval_flow(env, f"W11{'ab'[i]}", s["message"], s["req"]))))
        else:
            plan = []                                                       # phase B: the retrieval probe only
            scen = dev_scenarios(Path(a.assets or ""))
            used = set(json.loads((out / "w11_selection.json").read_text())["chosen"]) if (out / "w11_selection.json").exists() else set()
            pool = [s for s in scen if s["id"] not in used]
            k = max(1, len(pool) // a.probe)
            for s in pool[::k][:a.probe]:
                plan.append((f"P_{s['id']}", (lambda s=s: retrieval_flow(env, f"P_{s['id']}", s["message"], s["req"]))))
        for wid, fn in plan:
            if only and wid not in only:
                continue
            f = out / f"wf_{wid}.json"
            if f.exists() and not a.force:
                print(wid, "already done")
                continue
            print(f"[{time.strftime('%H:%M:%S')}] {wid} ...", flush=True)
            try:
                res = fn()
            except H.BudgetExhausted as e:
                print("BUDGET:", e)
                (out / f"wf_{wid}.incomplete.json").write_text(json.dumps({"id": wid, "stopped": str(e)}))
                break
            f.write_text(json.dumps(jd(res), indent=1))
            st = res.get("statement") or {}
            cmp = (st.get("comparison") or {})
            print(f"    done: calls so far {rec.totals()}; turns {len(res.get('turns', []))}; strict={cmp.get('correct_strict')} relaxed={cmp.get('correct_relaxed')}", flush=True)
            (out / "experience_state.json").write_text(json.dumps(jd(env.results), indent=1)) if env.results else None
            if wid == "W05":
                (out / "w05_result_cache.json").write_text(json.dumps(jd(env.results)))
    print("campaign totals:", rec.totals())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
