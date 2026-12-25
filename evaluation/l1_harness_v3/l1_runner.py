"""L1 runner: plays the ANALYST'S side of consultations against the real application object (nl2sql.consultant.service.Consultation: the object app/consultant_app.py builds and whose methods its buttons call),
with the real model client (LLMChat) when --mode real, or a scripted model for the offline selftest (--mode fake). It records everything and judges nothing (scoring is l1_score.py, a separate step).
Frozen workload only: a workload file must come with a COMMITMENT file (sha256 of each file, written by the scorer owner); the runner refuses otherwise (real mode).
Ops: say, select, generate_sql, approve(require, on_fail), reject, edit_plan(patch), set_period, resolve_output, clarify, export, restore, go_back, note.  Usage: see L1_PROTOCOL.md."""
import inspect, re, argparse, copy, gzip, io, json, os, sys, tempfile, time, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import l1_common as K

def getpath(o, path):
    for p in path.split("."):
        o = o[int(p)] if isinstance(o, list) else o.get(p)
        if o is None: return None
    return o

def setpath(o, path, value):
    ps = path.split(".")
    for p in ps[:-1]: o = o[int(p)] if isinstance(o, list) else o[p]
    last = ps[-1]
    if isinstance(o, list): o[int(last)] = value
    else: o[last] = value

def snapshot(c):
    ws = c.ws; ds = ws.get("dataset"); run = c.pending()
    return {"n_messages": len(ws.messages), "last_assistant": next((m["text"][:1500] for m in reversed(ws.messages) if m["role"] == "assistant"), ""), "plan": copy.deepcopy(ws.plan), "plan_columns": [x["name"] for x in (ws.plan or {}).get("columns", [])],
            "pending": None if not run else {"state": run.state, "run_id": run.run_id, "sql": run.sql}, "requirements_open": [r.get("id") or r.get("text") for r in ((ws.requirements or {}).get("items") or []) if r.get("status") not in ("met", "waived")][:12],
            "deliveries": [{"id": d["id"], "n_rows": d["n_rows"], "columns": d["columns"], "checks_ok": d["checks_ok"]} for d in ws.deliveries], "dataset": None if not ds else {"columns": ds["columns"], "n_rows": ds["n_rows"], "complete": ds.get("complete")},
            "context_log_tail": (getattr(c, "context_log", None) or [])[-1:], **governance_snapshot(c)}

def governance_snapshot(c):
    """V1.2.1: the intent ledger as the application holds it: intent version, every revision record (provenance, status), open and settled clarifications, capability gaps. Absent on V1/V1.1."""
    st = (getattr(c.ws, "requirements", None) or {})
    gov = st.get("gov")
    if gov is None and not hasattr(c, "pending_revisions"): return {}
    revs = [{"id": v["id"], "requirement": v["requirement"], "requirement_quote": v["quote"], "column": v["column"], "status": v["status"], "revised": v["revised"],
             "original_binds": v.get("original_binds"), "proposed_by": v.get("proposed_by"), "confirmed_by": v.get("confirmed_by"), "intent_version": v.get("intent_version"), "plan_version": v.get("plan_version")}
            for r in st.get("items", []) for v in r.get("revisions") or []]
    g = gov or {}
    return {"intent_version": g.get("intent_version", 0), "pending_revisions_count": sum(1 for v in revs if v["status"] == "proposed"), "revisions": revs, "open_clarifications": [o["slot"] for o in g.get("open", [])], "settled_clarifications": list(g.get("settled", [])),
            "capability_gaps_seen": list(g.get("gaps", []))}


def predicate_ok(c, pred):
    t = pred["type"]
    if t == "plan_columns": return [x["name"] for x in (c.ws.plan or {}).get("columns", [])] == pred["value"]
    if t == "plan_columns_set": return {x["name"] for x in (c.ws.plan or {}).get("columns", [])} == set(pred["value"])
    if t == "plan_path_equals": return getpath(c.ws.plan, pred["path"]) == pred["value"]
    if t == "plan_path_in": return getpath(c.ws.plan, pred["path"]) in pred["value"]
    if t == "run_state": return (c.pending().state if c.pending() else None) == pred["value"]
    raise ValueError(f"unknown predicate {t}")

LABELS = {}

def run_states(c):
    return {lab: (c.qa.runs[rid].state if rid in c.qa.runs else "unknown") for lab, rid in LABELS.items()}

class InterfaceUnsupported(Exception):
    """The operation or argument is not part of the bound runtime's interface (a harness/runtime-version matter, never an application outcome)."""

def supports(c, method, param=None):
    f = getattr(c, method, None)
    if f is None: return False
    if param is None: return True
    try: return param in inspect.signature(f).parameters          # follows functools.wraps (@serialized) to the real signature
    except (TypeError, ValueError): return False

MANDATORY_REVISION_OPS = {"set_period", "confirm_revision", "edit_plan", "resolve_output"}      # a failed one means the intended revision did not happen
DEPENDENT_OPS = {"generate_sql", "approve", "export"}                                            # operations that would build, approve or publish on top of it
USER_OP_FAILURES = {"invalid_period", "invalid_plan", "unknown_column", "refused", "nothing_to_confirm", "revision_void", "no_contract"}
SEMANTIC_FAILURES = {"incomplete", "unverified", "withheld", "not_approved", "stale", "unsupported_definition", "operators_failed", "failed", "invalid_plan", "context_budget_exceeded", "exception", "blocked_dependency"}

def classify(op, res, exc=None):
    """None for a success, else 'interface' (this runtime does not offer the operation/argument), 'user_operation' (a typed user operation was refused or had no effect) or
    'runtime_semantic' (the application's own semantic outcome: withheld, incomplete, unverified, ...). Recorded separately so a harness defect is never read as a product failure."""
    if exc is not None:
        if isinstance(exc, (InterfaceUnsupported, AttributeError)) or (isinstance(exc, TypeError) and re.search(r"positional argument|unexpected keyword|required positional|takes \d+", str(exc))): return "interface"
        return "runtime_semantic"
    act = (res or {}).get("action") if isinstance(res, dict) else None
    if act == "interface_unsupported": return "interface"
    if op in MANDATORY_REVISION_OPS | {"reject_revision"} and act in USER_OP_FAILURES: return "user_operation"
    if act in SEMANTIC_FAILURES: return "runtime_semantic"
    return None

def do(c, op, rec):
    k = op["op"]
    if k == "say": return c.send(op["text"])
    if k == "select": return c.select(op["index"], op.get("comment", ""))
    if k == "generate_sql":
        out = c.generate_sql(**{x: op[x] for x in ("experimental", "reviewed") if x in op}); run = c.pending()
        rec["pending_after"] = None if not run else {"state": run.state, "run_id": run.run_id}
        if op.get("label") and run is not None: LABELS[op["label"]] = run.run_id; rec["label"] = op["label"]
        return out
    if k == "expect":
        run = c.pending(); res = {"pending_state": run.state if run else None, "run_states": run_states(c)}; ok = True
        if "pending" in op: ok &= (res["pending_state"] == (None if op["pending"] == "none" else op["pending"]))
        for lab, want in (op.get("labels") or {}).items():
            st = res["run_states"].get(lab, "missing"); ok &= (st == "awaiting_approval") if want == "awaiting_approval" else (st not in ("awaiting_approval", "published", "missing")) if want == "invalid" else (st == want)
        gs = governance_snapshot(c); res["intent_version"] = gs.get("intent_version"); res["revision_statuses"] = [v["status"] for v in gs.get("revisions", [])]; res["open_clarifications"] = gs.get("open_clarifications", [])
        if "intent_version" in op: ok &= (res["intent_version"] == op["intent_version"])
        if "revision_statuses" in op: ok &= (res["revision_statuses"] == op["revision_statuses"])
        if "open_clarifications" in op: ok &= (len(res["open_clarifications"]) == op["open_clarifications"])
        rec["expect"] = {**res, "ok": ok}; return {"action": "expect_ok" if ok else "expect_failed"}
    if k == "clarify": return c.clarify(op["text"])
    if k == "reject": return c.reject() or {"action": "rejected"}
    if k == "edit_plan":
        plan = copy.deepcopy(c.ws.plan)
        for ch in op["patch"]: setpath(plan, ch["path"], ch["value"])
        return c.edit_plan(plan)
    if k == "set_period":                                       # explicit, version-compatible dispatch: an argument the runtime does not have is never passed
        args = (op["column"], op["field"], op["relation"], op["a"], op.get("b", ""), op.get("a_incl", True), op.get("b_incl", True))
        if "supersede" in op:
            if supports(c, "set_period", "supersede"): return c.set_period(*args, supersede=bool(op["supersede"]))
            if op["supersede"]: raise InterfaceUnsupported("set_period(supersede=True): this runtime has no supersession")
            rec["interface_note"] = "supersede=False requested: not applicable to this runtime (no supersession exists); called with the runtime's own signature"
        return c.set_period(*args)
    if k in ("confirm_revision", "reject_revision", "pending_revisions"):
        if not supports(c, k): raise InterfaceUnsupported(f"{k}: this runtime has no such operation")       # V1.2.1 operations; the harness plays the user, no model action reaches them
        if k == "pending_revisions": rec["pending_revisions"] = c.pending_revisions(); return {"action": "listed", "n": len(rec["pending_revisions"])}
        return getattr(c, k)(op.get("id") or op.get("revision_id"))
    if k == "resolve_output": return c.resolve_output(op.get("deliver"), op.get("scope"), op.get("waive"))
    if k == "restore": return c.restore_dataset(op["dataset_id"], op.get("rebuild", False))
    if k == "go_back": return c.go_back(op["version"])
    if k == "export":
        b = c.export(); rec["export_zip_sha256"] = K.sha(b); rec["export_files"] = zipfile.ZipFile(io.BytesIO(b)).namelist(); rec["_export_bytes"] = b; return {"action": "exported"}
    if k == "note": return {"action": "note"}
    if k == "approve":
        interventions = []
        req = op.get("require", [])
        ok = all(predicate_ok(c, p) for p in req)
        rec["plan_at_first_gate"] = copy.deepcopy(c.ws.plan)
        if not ok:
            rec["require_failed_first"] = [p for p in req if not predicate_ok(c, p)]
            for f in op.get("on_fail", []):
                out = do(c, f, rec); interventions.append({"op": f["op"], "result": (out or {}).get("action") if isinstance(out, dict) else None, "why": f.get("why", "")})
                if f["op"] in ("edit_plan", "set_period", "resolve_output"): rec.setdefault("model_corrections", 0); rec["model_corrections"] += 1
                if classify(f["op"], out) in ("interface", "user_operation"): rec.setdefault("intervention_failures", []).append({"op": f["op"], "class": classify(f["op"], out), "action": (out or {}).get("action")})
            if op.get("on_fail") and c.pending() is None and "regenerate" in op: do(c, {"op": "generate_sql"}, rec)
            ok = all(predicate_ok(c, p) for p in req)
        rec["approval_state_before"] = (c.pending().state if c.pending() else None); rec["interventions"] = interventions; rec["require_ok_at_approval"] = ok; rec["plan_at_approval"] = copy.deepcopy(c.ws.plan)
        run = c.pending()
        if not ok or run is None or run.state != "awaiting_approval":
            rec["analyst_gave_up"] = not ok; return {"action": "not_approved", "reason": "requirement not met" if not ok else "nothing awaiting approval"}
        return c.approve(run.run_id)
    raise ValueError(f"unknown op {k}")

CONS_LIMITS = {"calls": 65, "seconds": 3000}          # per consultation per evaluated arm (set from --cons-calls/--cons-seconds; frozen before dispatch)

_SOURCE = None

def stmt_hash_full(stmt):
    import l1_score as _S                                   # one definition of the wrapper grammar, shared with the scorer
    return _S.stmt_hashes(stmt)

def run_consultation(arm, cons, mk_consult, prov, out, wl_id, monitor=None):
    LABELS.clear(); prov.traj = cons["id"]; c = mk_consult(cons)
    if monitor is not None: monitor.mark()
    n_start = len(c.ws.messages); steps_rec = []; t0 = time.time(); led = prov.led; before = led.totals(); led.cons = {**CONS_LIMITS, "base": before}
    stopped = None; revision_failed_at = None
    try:
        for i, op in enumerate(cons["steps"]):
            rec = {"i": i, "op": op["op"], "text": op.get("text"), "t": round(time.time() - t0, 2)}
            n0 = led.totals()["calls"]; a0 = c.total_calls(); ts = time.time()
            exc = None
            if op["op"] in DEPENDENT_OPS and revision_failed_at is not None:             # fail closed: nothing is built, approved or published on top of a revision that did not happen
                res = {"action": "blocked_dependency", "after_step": revision_failed_at}; rec["skipped"] = True; rec["blocked_by_step"] = revision_failed_at
            else:
                try: res = do(c, op, rec)
                except (K.LedgerStop, K.CriticalStop): raise
                except InterfaceUnsupported as e:
                    exc = e; res = {"action": "interface_unsupported", "error": str(e)[:300]}
                except Exception as e:  # noqa: BLE001
                    exc = e; res = {"action": "exception", "error": f"{type(e).__name__}: {str(e)[:300]}"}
            fc = None if rec.get("skipped") else classify(op["op"], res, exc)
            if fc is None and rec.get("intervention_failures"): fc = rec["intervention_failures"][0]["class"]
            rec["failure_class"] = fc
            if fc in ("interface", "user_operation") and op["op"] in MANDATORY_REVISION_OPS | {"approve"} and revision_failed_at is None and (op["op"] in MANDATORY_REVISION_OPS or rec.get("intervention_failures")): revision_failed_at = i
            rec["run_states"] = run_states(c)
            rec["result"] = res if isinstance(res, dict) and len(json.dumps(res, default=str)) < 4000 else {"action": (res or {}).get("action") if isinstance(res, dict) else str(type(res))}
            rec["model_calls"] = led.totals()["calls"] - n0; rec["app_model_calls"] = c.total_calls() - a0; rec["seconds"] = round(time.time() - ts, 2); rec["state"] = snapshot(c)
            act = (res or {}).get("action") if isinstance(res, dict) else None
            rec["decision_source"] = ("deterministic" if (rec["model_calls"] == 0 and rec["app_model_calls"] == 0 and act in ("capability_gap", "ask", "revision_confirmed", "revision_declined", "revision_void", "contract_updated", "nothing_to_confirm", "expect_ok", "expect_failed", "note")) else ("model" if (rec["model_calls"] > 0 or rec["app_model_calls"] > 0) else "workflow"))
            if act in ("capability_gap", "ask") and isinstance(res, dict) and (act == "capability_gap" or res.get("decision") == "material_ambiguity"):
                rec["decision"] = {"kind": "capability_gap" if act == "capability_gap" else "material_ambiguity", "deterministic": rec["model_calls"] == 0 and rec["app_model_calls"] == 0, "slot": res.get("slot"), "reasked": res.get("reasked"),
                                   "choices": res.get("choices"), "gaps": res.get("gaps"), "assistant_text": next((m["text"][:1500] for m in reversed(c.ws.messages) if m["role"] == "assistant"), "")}
            if monitor is not None:
                st_ = monitor.statements(); rd = [x for x in st_ if _SOURCE.search(x) and not x.lstrip().upper().startswith("EXPLAIN")]
                rec["pg"] = {"statements": len(st_), "n_reads": len(rd), "reads": [x[:4000] for x in rd[:60]], "read_hashes": [stmt_hash_full(x) for x in rd[:60]], "plans": sum(1 for x in st_ if x.lstrip().upper().startswith("EXPLAIN") and _SOURCE.search(x))}
                monitor.mark()
            eb = rec.pop("_export_bytes", None)
            if eb: (out / f"{cons['id']}_{arm}_export.zip").write_bytes(eb)
            steps_rec.append(rec)
    except (K.LedgerStop, K.CriticalStop) as e:
        stopped = f"{type(e).__name__}: {e}"
    ds = c.ws.get("dataset"); after = led.totals()
    led.cons = None
    final = {"consultation": cons["id"], "category": cons.get("category"), "arm": arm, "workload": wl_id, "steps": steps_rec, "n_messages_start": n_start, "stopped": stopped, "messages": c.ws.messages, "plan_final": c.ws.plan, "deliveries": c.ws.deliveries,
             "dataset": None if not ds else {"columns": ds["columns"], "n_rows": ds["n_rows"], "rows": ds["rows"]}, "usage": {k: after[k] - before[k] for k in ("calls", "prompt_tokens", "completion_tokens", "seconds", "failed_calls")}, "wall_seconds": round(time.time() - t0, 2),
             "failure_summary": {"interface": sum(1 for x in steps_rec if x.get("failure_class") == "interface"), "user_operation": sum(1 for x in steps_rec if x.get("failure_class") == "user_operation"), "runtime_semantic": sum(1 for x in steps_rec if x.get("failure_class") == "runtime_semantic"),
                                 "skipped_dependents": sum(1 for x in steps_rec if x.get("skipped")), "first_blocking_step": revision_failed_at, "details": [{"step": x["i"], "op": x["op"], "class": x["failure_class"], "action": (x.get("result") or {}).get("action")} for x in steps_rec if x.get("failure_class")]},
             "context_log": getattr(c, "context_log", None), "context_trims": len(getattr(c, "context_trims", []) or []), "action_log": [(s["op"], (s["result"] or {}).get("action")) for s in steps_rec]}
    with gzip.open(out / f"{cons['id']}_{arm}.json.gz", "wt") as f: json.dump(final, f, default=str)
    return final

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", required=True, choices=["V1", "V11", "V121"]); ap.add_argument("--arm-path", required=True); ap.add_argument("--workload", required=True); ap.add_argument("--commitment")
    ap.add_argument("--out", required=True); ap.add_argument("--mode", choices=["real", "fake"], required=True); ap.add_argument("--url", default="http://127.0.0.1:8006/v1")
    ap.add_argument("--server-pid", type=int); ap.add_argument("--server-log"); ap.add_argument("--ledger", required=True); ap.add_argument("--phase", required=True); ap.add_argument("--ceilings", required=True, help="JSON: calls,prompt_tokens,completion_tokens,seconds")
    ap.add_argument("--cons-calls", type=int, default=65); ap.add_argument("--cons-seconds", type=int, default=3000); ap.add_argument("--only"); ap.add_argument("--max-consultations", type=int, default=99); a = ap.parse_args(); CONS_LIMITS.update(calls=a.cons_calls, seconds=a.cons_seconds)
    ident = K.bind_arm(a.arm, a.arm_path)
    from nl2sql.consultant.service import Consultation, default_engine
    from nl2sql.qa.engine import LLMChat
    wl = json.load(open(a.workload)); wl_sha = K.sha(open(a.workload, "rb").read())
    if a.mode == "real":
        assert a.commitment, "real mode needs the commitment file"; cm = json.load(open(a.commitment))
        assert cm["workload_sha256"] == wl_sha, "workload differs from its commitment"; assert os.environ.get("QA_TOKENIZER_DIR") or a.arm == "V1", "exact tokenizer required for V11"
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    led = K.Ledger(a.ledger, json.loads(a.ceilings), a.phase); prov = K.Provider(led, a.server_pid, a.server_log); prov.arm = a.arm
    local_count = None
    if a.arm in ("V11", "V121"):
        from nl2sql.consultant import budget as BG
        local_count = lambda m, s: BG.count_messages(m)[0]
    if a.mode == "real": prov.install(LLMChat, local_count)
    with tempfile.TemporaryDirectory(prefix="l1-") as tmp:
        cat = wl["catalog"]; db = K.build_db(tmp, cat["applicants"], cat["tables_total"], cat.get("seed", 20261221))
        try:
            def mk(cons):
                chat = LLMChat(url=a.url, max_tokens=3000, timeout=180) if a.mode == "real" else None
                if a.mode == "fake":
                    from tests.test_m22 import Script
                    chat = Script(); [chat.actions.append(x) for x in cons.get("fake_actions", [])]; [chat.sql.append(x) for x in cons.get("fake_sql", [])]; [chat.dataset_sql.append(x) for x in cons.get("fake_dataset_sql", [])]; [chat.checks.append(x) for x in cons.get("fake_checks", [])]
                sd = Path(tmp) / f"state_{cons['id']}"; sd.mkdir(exist_ok=True)
                return Consultation(default_engine(db.reader_dsn, chat), state_dir=sd, operators=True, audit_dir=out / "audit" / cons["id"])
            res = []
            global _SOURCE
            from tests.pg_monitor import _SOURCE as _S, Monitor       # the server's own statement log: independent of every application counter
            _SOURCE = _S
            monitor = Monitor(db)
            sel = [c for c in wl["consultations"] if not a.only or c["id"] in a.only.split(",")][: a.max_consultations]
            for cons in sel:
                r = run_consultation(a.arm, cons, mk, prov, out, wl["id"], monitor); res.append({"id": cons["id"], "usage": r["usage"], "stopped": r["stopped"], "actions": r["action_log"][-3:]}); print(cons["id"], r["usage"], r["stopped"], flush=True)
                if r["stopped"]: break
        finally:
            db.close() if hasattr(db, "close") else None
    json.dump({"identity": ident, "workload": {"id": wl["id"], "sha256": wl_sha}, "mode": a.mode, "ledger_totals": led.totals(), "results": res, "env": {k: v for k, v in os.environ.items() if k.startswith(("QA_", "NL2SQL_"))}}, open(out / f"run_{a.arm}.json", "w"), indent=1, default=str)

if __name__ == "__main__": main()
