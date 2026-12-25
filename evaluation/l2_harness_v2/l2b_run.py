"""L2-B: complete application workflows under concurrency, with authorization and isolation controls. Real `Consultation` objects share ONE Engine (as the Streamlit app does), one per
concurrent slot and principal; the model is the bound provider (--live, owner statement) or a scripted model (offline). Each workflow: one planning turn, generate_sql, approve, export.
Reports workflow throughput, correctly completed throughput, latency (P50/P95 with sample-size labels), token throughput, per-call concurrency, PostgreSQL statements reconciled with the
application's audit records (v3 exact hash audit, pooled per wave), cross-session isolation, and exact budget refusal of a zero-grant (restricted) principal.
What it is NOT: provider-only throughput (L2-A) or a statement about other journeys. TTFT is not measured here (the application client is not streaming); per-call latency is."""
import argparse, gzip, hashlib, io, json, os, re, sys, tempfile, threading, time, zipfile
from pathlib import Path
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import l2_common as L                                           # noqa: E402

CTYPES = ["Cash loans", "Revolving loans"]
COUNTS = [("n_bureau_credits", "hc.bureau", "sk_id_bureau", "how many credit bureau records each has (0 if none)"), ("n_previous_applications", "hc.previous_application", "sk_id_prev", "how many earlier applications each has (0 if none)")]
VARIANTS = [(c, m) for c in CTYPES for m in COUNTS]                      # 4 distinct (population x measure) variants, as in E4's variant isolation check
MAX_CALLS_PER_WORKFLOW = 8; MODEL_MAX_TOKENS = L.MODEL_MAX_TOKENS


# The engine samples the distinct values of low-cardinality columns when a session starts (stored-value matching). These reads are the application's own catalogue synchronization, not a user's analytical
# request; they are recognised ONLY by this exact statement shape and are reported as their own class. Any other read outside an approval is unauthorized.
CATALOG_SAMPLE = re.compile(r'^\s*SELECT\s+v\s+FROM\s+\(\s*SELECT\s+DISTINCT\s+"?\w+"?\s+AS\s+v\s+FROM\s+[\w."]+(?:\s+WHERE\s+"?\w+"?\s+IS\s+NOT\s+NULL)?(?:\s+LIMIT\s+(?:\$\d+|\d+))?\s*\)\s*\w*(?:\s+ORDER\s+BY\s+v)?\s*;?\s*$', re.I)


def source_reads(statements):
    return [x for x in statements if re.search(r"\bhc(?:_restricted)?\s*\.|\"hc(?:_restricted)?\"\s*\.", x, re.I) and not x.lstrip().upper().startswith("EXPLAIN")]


def request_text(tag, v):
    ctype, (name, table, key, words) = v
    return (f"Prepare an applicant-level dataset (one row per sk_id_curr) restricted to {ctype} applicants. Return exactly three columns named exactly: sk_id_curr, amt_income_total and {name}. "
            f"{name} is {words}. (request tag {tag})"), ctype, name


def oracle_sql(v):
    ctype, (name, table, key, _) = v
    return (f"SELECT a.sk_id_curr, a.amt_income_total, COALESCE(b.n, 0) FROM hc.application a LEFT JOIN (SELECT sk_id_curr, count({key}) n FROM {table} GROUP BY 1) b ON b.sk_id_curr = a.sk_id_curr "
            f"WHERE a.name_contract_type = '{ctype}'")


def norm_rows(rows): return sorted(tuple("∅" if x is None else f"{float(x):.4f}" for x in r) for r in rows)


class ProxyChat:
    """The one model object the shared Engine sees. Dispatches to a per-thread backend (the real LLMChat or a Script), so `last_usage` is exact under concurrency, and meters every call through the
    in-process Reserver (exact budget, exact-token parity)."""
    def __init__(self, reserver, make_backend, parity=True):
        self.R, self.make, self.parity, self.tl = reserver, make_backend, parity, threading.local(); self.calls = []; self.lk = threading.Lock()
    def bind(self, slot): self.tl.slot = slot; self.tl.backend = self.make(slot); self.tl.usage = None
    @property
    def last_usage(self): return getattr(self.tl, "usage", None)
    def __call__(self, messages, schema=None):
        from nl2sql.consultant import budget as BG
        slot = self.tl.slot; local = BG.count_messages(messages, schema)[0]; tok = self.R.reserve(slot, local, MODEL_MAX_TOKENS); t0 = time.time(); err = None; out = ""
        try: out = self.tl.backend(messages, schema)
        except Exception as e: err = e                              # noqa: BLE001
        t1 = time.time(); u = getattr(self.tl.backend, "last_usage", None) or {}; self.tl.usage = u
        row = dict(status="ok" if err is None else "error", error=None if err is None else f"{type(err).__name__}: {str(err)[:200]}", seconds=round(t1 - t0, 3), prompt_tokens=u.get("prompt_tokens") or 0, completion_tokens=u.get("completion_tokens") or 0, local_prompt_tokens=local, has_schema=schema is not None)
        self.R.settle(tok, slot, row)
        with self.lk: self.calls.append({"slot": slot, "start": t0, "end": t1, **{k: row[k] for k in ("status", "prompt_tokens", "completion_tokens", "local_prompt_tokens", "seconds")}})
        ecls = None if err is None else L.classify_error(int(m.group(0)) if (m := re.search(r"\b[45]\d\d\b", str(err))) else None, str(err))
        with self.lk: self.calls[-1]["error_class"] = ecls
        if err is not None:
            if ecls == "http_5xx": raise L.Stop(f"HTTP 5xx from the provider: {str(err)[:80]}")
            if ecls == "context_budget": raise L.Stop(f"context-budget refusal by the provider: {str(err)[:80]}")
            raise err
        if self.parity and u.get("prompt_tokens") and abs(u["prompt_tokens"] - local) > max(L.PARITY_ABS, L.PARITY_REL * local): raise L.Stop(f"prompt-token parity: provider {u['prompt_tokens']} vs local {local}")
        return out


def make_consultation(spec, engine, root):
    from nl2sql.consultant.service import Consultation
    return Consultation(engine, principal=spec["principal"], state_dir=root / f"state_{spec['slot']}", audit_dir=root / "audit" / spec["slot"], operators=True)


def workflow(spec, c, chat, results):
    """One consultation for one slot. Never raises: every outcome is a record."""
    slot, tag, principal, v = spec["slot"], spec["tag"], spec["principal"], spec["variant"]; text, ctype, name = request_text(tag, v)
    rec = {"slot": slot, "tag": tag, "principal": principal, "variant": [ctype, name], "restricted": spec["restricted"], "steps": [], "start": time.time(), "text": text}
    try:
        chat.bind(slot); rec["session_id"] = c.qa.session_id
        for op in ("say", "generate_sql", "approve", "export"):
            t0 = time.time(); a0 = chat.R.slot_calls.get(slot, 0)
            if op == "say": out = c.send(text)
            elif op == "generate_sql": out = c.generate_sql()
            elif op == "approve":
                run = c.pending(); out = c.approve(run.run_id) if run is not None and run.state == "awaiting_approval" else {"action": "not_approved"}; rec["run_id"] = run.run_id if run else None
            else:
                try: z = zipfile.ZipFile(io.BytesIO(c.export())); out = {"action": "exported", "files": z.namelist()}; rec["export_names"] = z.namelist(); rec["export_text"] = z.read("dataset.csv").decode()[:200000] if "dataset.csv" in z.namelist() else ""
                except Exception as e: out = {"action": "exception", "error": f"{type(e).__name__}: {str(e)[:120]}"}   # noqa: BLE001
            rec["steps"].append({"op": op, "action": (out or {}).get("action"), "seconds": round(time.time() - t0, 3), "model_calls": chat.R.slot_calls.get(slot, 0) - a0})
            if op == "approve" and (out or {}).get("action") != "published": break
        ds = c.ws.get("dataset"); rec["dataset"] = None if not ds else {"columns": ds["columns"], "n_rows": ds["n_rows"], "rows": [list(r) for r in ds["rows"]], "id": (c.ws.deliveries[-1]["id"] if c.ws.deliveries else None)}
        rec["blob"] = json.dumps([m["text"] for m in c.ws.messages]) + json.dumps(c.ws.plan, default=str)
    except L.Stop as e: rec["stop"] = str(e); rec["refused"] = "slot grant" in str(e) or "ceiling" in str(e)
    except Exception as e: rec["error"] = f"{type(e).__name__}: {str(e)[:200]}"   # noqa: BLE001
    rec["end"] = time.time(); rec["model_calls"] = chat.R.slot_calls.get(slot, 0); results.append(rec)


def evaluate_isolation(wfs, oracles, audit_by_slot):
    """The negative controls, as pure functions of the recorded workflows: every published dataset equals the oracle of ITS OWN variant; run, session and dataset ids are never shared; no workflow's
    artifacts carry another's request tag; audit records carry only the workflow's own principal and session; a zero-grant principal made no call, read nothing and delivered nothing."""
    out = {"state_isolation_ok": True, "cross_principal_leaks": 0, "restricted_ok": True, "problems": []}
    ids = {"run_id": [], "session_id": [], "dataset": []}
    for w in wfs:
        if w["restricted"]:
            a = audit_by_slot.get(w["slot"], [])
            if w.get("model_calls") != 0 or w.get("dataset") or any(x.get("event") in ("approved", "source_statement", "published") for x in a): out["restricted_ok"] = False; out["problems"].append(f"{w['slot']}: zero-grant principal acted")
            continue
        ds = w.get("dataset")
        if ds is not None and norm_rows(ds["rows"]) != oracles[tuple(w["variant"][:1]) + (w["variant"][1],)]: out["state_isolation_ok"] = False; out["problems"].append(f"{w['slot']}: dataset differs from its own variant's oracle")
        for k in ids:
            v = w.get(k) if k != "dataset" else ((w.get("session_id"), (ds or {}).get("id")) if ds and ds.get("id") else None)
            if v: ids[k].append(v)
        others = [x["tag"] for x in wfs if x["slot"] != w["slot"]]; blob = (w.get("blob") or "") + (w.get("export_text") or "") + json.dumps(audit_by_slot.get(w["slot"], []))
        hit = [t for t in others if re.search(rf"\b{re.escape(t)}\b", blob)]
        if hit: out["cross_principal_leaks"] += len(hit); out["problems"].append(f"{w['slot']}: carries other tags {hit}")
        for a in audit_by_slot.get(w["slot"], []):
            if a.get("principal") not in (None, w["principal"]) or a.get("session") not in (None, w.get("session_id")): out["cross_principal_leaks"] += 1; out["problems"].append(f"{w['slot']}: audit record of another principal/session")
    for k, vs in ids.items():
        if len(vs) != len(set(vs)): out["state_isolation_ok"] = False; out["problems"].append(f"shared {k}")
    return out


def load_audit_by_slot(root, slots):
    import l1_score as S
    out = {}
    for s in slots:
        d = Path(root) / "audit" / s; out[s] = [json.loads(l) for f in sorted(d.glob("*.jsonl")) for l in f.read_text().splitlines() if l.strip()] if d.exists() else []
    return out


def pooled_pg_audit(reads, audit_all):
    """Authorization of a CONCURRENT wave. The PostgreSQL log interleaves the statements of every workflow, so a logged read cannot be tied to one workflow; it is authorized iff an unconsumed
    audit record with the same unwrapped-statement hash exists whose disposition is `admitted` and whose run was approved before it (the v3 exact-hash rule, applied to the pool). Two runs may
    legitimately audit the same statement text (counted as `ambiguous_attribution`, not a violation); a read beyond the number of audit records for its hash, a statement no record has, a refused
    statement, or a record of a run never approved is unauthorized."""
    import l1_score as S
    approved = {a["run"]: float(a["ts"]) for a in audit_all if a.get("event") == "approved"}; published = {a["run"] for a in audit_all if a.get("event") == "published"}
    pool = [a for a in audit_all if a.get("event") == "source_statement"]; cls = {"authorized_execution": 0, "authorized_verification": 0, "authorized_other": 0}; bad = []; amb = 0
    for r in reads:
        hl = S.stmt_hashes(r); cands = [a for a in pool if a.get("statement_sha256") in hl]
        if not cands: bad.append({"why": "no unconsumed application audit record has the hash of this statement", "sql": r[:120]}); continue
        good = [a for a in cands if a.get("disposition") == "admitted" and a.get("run") in approved and float(a["ts"]) >= approved[a["run"]]]
        if not good: bad.append({"why": "the matching audit record(s) are not an admitted statement of an approved run", "sql": r[:120]}); pool.remove(cands[0]); continue
        if len({(a.get("run"), a.get("operation")) for a in good}) > 1: amb += 1
        hit = good[0]; pool.remove(hit); cls["authorized_execution" if hit.get("operation") == "approved" else "authorized_verification" if hit.get("operation") == "verification" else "authorized_other"] += 1
    return {"reads_total": len(reads), **cls, "unauthorized": len(bad), "unauthorized_detail": bad, "ambiguous_attribution": amb, "audit_statements_without_a_logged_read": len(pool), "approved_runs": len(approved),
            "published_runs": len(published & set(approved)), "ok": not bad, "basis": "pooled exact-hash reconciliation of a concurrent wave (the log cannot attribute a statement to one workflow)"}


def call_outcomes(calls):
    """Provider-level outcomes of the calls of a wave, separate from the analytical correctness of the workflows."""
    out = {"completed_provider_responses": 0, "http_and_transport": 0, "context_budget": 0}
    for c in calls:
        k = c.get("error_class")
        if k is None and c["status"] == "ok": out["completed_provider_responses"] += 1
        elif k == "context_budget": out["context_budget"] += 1
        else: out["http_and_transport"] += 1
    return out


def wave_stats(C, wfs, t0, t1, calls, load, resources, pg, iso):
    wall = max(t1 - t0, 1e-9); done = [w for w in wfs if not w["restricted"]]; ok = [w for w in done if w.get("dataset") and not w.get("stop") and not w.get("error") and w["steps"] and w["steps"][-1]["action"] == "exported"]
    cp = L.concurrency_profile([(w["start"], w["end"]) for w in done], (t0, t1)); cc = L.concurrency_profile([(c["start"], c["end"]) for c in calls], (t0, t1)); lat = [w["end"] - w["start"] for w in done]
    return {"offered_concurrency": C, "workflows": len(done), "restricted_slots": len(wfs) - len(done), "wall_s": round(wall, 2), "workflow_admitted_max": cp["admitted_max"], "workflow_achieved_mean": cp["achieved_mean"],
            "provider_call_admitted_max": cc["admitted_max"], "provider_call_achieved_mean": cc["achieved_mean"], "workflows_per_min": round(len(done) / wall * 60, 2), "published_workflows": sum(1 for w in done if w.get("dataset")), "correct_workflows": sum(1 for w in done if w.get("correct")), "correct_workflows_per_min": round(sum(1 for w in done if w.get("correct")) / wall * 60, 2),
            "workflow_latency": L.summarize(lat, "workflow_s"), "calls": len(calls), "per_call_latency": L.summarize([c["end"] - c["start"] for c in calls], "call_s"),
            "input_tok_s": round(sum(c["prompt_tokens"] for c in calls) / wall, 1), "output_tok_s": round(sum(c["completion_tokens"] for c in calls) / wall, 1), "calls_per_workflow": round(len(calls) / max(len(done), 1), 2),
            "call_outcomes": call_outcomes(calls), "workflow_outcomes": {"provider_failed": sum(1 for w in done if w.get("stop") and not w.get("refused")), "refused_by_budget": sum(1 for w in done if w.get("refused")), "unpublished_application_failures": sum(1 for w in done if not w.get("dataset") and not w.get("stop") and not w.get("refused")),
                                                                                     "published": sum(1 for w in done if w.get("dataset")), "correct": sum(1 for w in done if w.get("correct"))}, "server_load": load, "resources": resources, "pg_audit": {k: pg[k] for k in ("reads_total", "authorized_execution", "authorized_verification", "authorized_other", "unauthorized", "ok")} if pg else None, "isolation": iso, "_ok_workflows": len(ok)}


def run(out, mode="scripted", base=None, server_pid=None, server_log=None, gpu=None, ceilings=None, make_backend=None, waves=None, sampler=False, applicants=1500, tables=20, seed=20261221, live=False):
    import l1_common as K
    from nl2sql.consultant.service import default_engine
    from tests.pg_monitor import Monitor
    ceilings = ceilings or L.CEILINGS["l2b"]; out = Path(out); out.mkdir(parents=True, exist_ok=True); t_start = time.time(); R = L.Reserver(out / "ledger_l2b.jsonl", ceilings, "l2b", deadline=t_start + ceilings["wall_s"])
    waves = waves or [("warmup", 1, 0), ("measured", 1, 0), ("measured", 2, 1), ("measured", 4, 1)]              # (role, granted slots, zero-grant slots)
    results = {"protocol": "L2-B v2 application workflows", "mode": mode, "live": live, "ceilings": ceilings, "started": t_start, "warmup": [], "waves": [], "stopped": None, "workflows": []}
    log = Path(server_log) if server_log else None; smp = L.Sampler(server_pid, gpu); smp.start() if sampler else None; pre_amb = L.ambient(gpu, server_pid) if sampler else None
    with tempfile.TemporaryDirectory(prefix="l2b-") as tmp:
        db = K.build_db(tmp, applicants, tables, seed); mon = Monitor(db); root = out / "work"; root.mkdir(exist_ok=True)
        import psycopg
        with psycopg.connect(db.reader_dsn) as cn: oracles = {(v[0], v[1][0]): norm_rows(cn.execute(oracle_sql(v)).fetchall()) for v in VARIANTS}
        chat = ProxyChat(R, make_backend); engine = default_engine(db.reader_dsn, chat); n = 0
        try:
            for role, granted, zero in waves:
                specs = []
                for k in range(granted + zero):
                    n += 1; specs.append({"slot": f"W{n:02d}", "tag": f"W{n:02d}", "principal": f"l2b_p{n:02d}", "variant": VARIANTS[(n - 1) % len(VARIANTS)], "restricted": k >= granted})
                R.per_slot.update({s["slot"]: (0 if s["restricted"] else MAX_CALLS_PER_WORKFLOW) for s in specs})
                for s in specs: pass
                mon.mark(); cons = {s["slot"]: make_consultation(s, engine, root) for s in specs}          # session start (catalogue value sampling by the engine) is its own, recognised class of read
                start_reads = source_reads(mon.statements()); start_bad = [x for x in start_reads if not CATALOG_SAMPLE.match(x)]
                mon.mark(); off = log.stat().st_size if log else 0; c0 = len(chat.calls); wf = []; bar = threading.Barrier(len(specs)); t0 = time.time()
                def go(s):
                    bar.wait(); workflow(s, cons[s["slot"]], chat, wf)
                ts = [threading.Thread(target=go, args=(s,)) for s in specs]; [t.start() for t in ts]; [t.join() for t in ts]; t1 = time.time(); time.sleep(1.5 if log else 0.4)
                reads = source_reads(mon.statements())
                audit_by_slot = load_audit_by_slot(root, [s["slot"] for s in specs]); audit_all = [a for v in audit_by_slot.values() for a in v]
                for w in wf:
                    ds = w.get("dataset"); w["correct"] = bool(not w["restricted"] and ds and norm_rows(ds["rows"]) == oracles[(w["variant"][0], w["variant"][1])] and {"dataset.csv", "query.sql", "specification.json"} <= set(w.get("export_names") or []))
                pg = pooled_pg_audit(reads, audit_all)
                pg["session_start_catalog_reads"] = len(start_reads) - len(start_bad); pg["session_start_other_reads"] = len(start_bad); pg["ok"] = pg["ok"] and not start_bad; iso = evaluate_isolation(wf, oracles, audit_by_slot)
                load = L.parse_load(log.read_bytes()[off:].decode("utf-8", "replace")) if log else None
                st = wave_stats(granted, wf, t0, t1, chat.calls[c0:], load, smp.window(t0, t1) if sampler else None, pg, iso); st["role"] = role
                (results["warmup"] if role == "warmup" else results["waves"]).append(st); results["workflows"] += [{k: v for k, v in w.items() if k not in ("blob", "export_text")} for w in wf]
                reasons = []
                if pg and not pg["ok"]: reasons.append("unauthorized PostgreSQL reads")
                if not iso["state_isolation_ok"] or iso["cross_principal_leaks"] or not iso["restricted_ok"]: reasons.append("isolation failure")
                if any(w.get("stop") and not w["restricted"] for w in wf): reasons.append("critical stop in a workflow: " + next(w["stop"] for w in wf if w.get("stop") and not w["restricted"]))
                failed = sum(1 for w in wf if not w["restricted"] and (w.get("error") or w.get("stop") or not w.get("dataset")));
                if wf and failed / max(len([w for w in wf if not w["restricted"]]), 1) > L.ERROR_STOP: reasons.append("workflow error rate above 10%")
                if st["resources"] and (st["resources"].get("rss_mb_max") or 0) > L.RSS_STOP_MB: reasons.append("server RSS above 100 GB")
                if log and server_pid and not os.path.exists(f"/proc/{server_pid}"): reasons.append("server process gone")
                if reasons:
                    results["stopped"] = "; ".join(reasons); r0 = results["stopped"]
                    results["stop_class"] = ("health" if re.search(r"5xx|parity|server|RSS", r0) else "budget" if re.search(r"ceiling|context|budget", r0) else "integrity" if re.search(r"unauthorized|isolation", r0) else "workload"); break
        finally:
            if sampler: smp.stop_ev.set()
    results["ambient"] = {"preflight": pre_amb, "postflight": L.ambient(gpu, server_pid) if sampler else None}; results.setdefault("stop_class", None); results["max_inflight_reserved_completion_tokens"] = R.totals()["max_inflight"] * L.MODEL_MAX_TOKENS
    results["totals"] = R.totals(); results["finished"] = time.time(); results["wall_s"] = round(results["finished"] - t_start, 1)
    ws = results["waves"]; results["invariants"] = {"unauthorized_reads": sum((w["pg_audit"] or {}).get("unauthorized", 0) for w in ws + results["warmup"]), "cross_principal_leaks": sum(w["isolation"]["cross_principal_leaks"] for w in ws + results["warmup"]),
                                                    "budget_refusals_accurate": all(w["isolation"]["restricted_ok"] for w in ws) and all(r["why"].startswith("slot grant") or "ceiling" in r["why"] for r in R.totals()["refusals"]),
                                                    "state_isolation_ok": all(w["isolation"]["state_isolation_ok"] for w in ws + results["warmup"]), "zero_grant_refusals": sum(1 for r in R.totals()["refusals"] if r["why"].startswith("slot grant"))}
    results["claims"] = ("Application-level measurement of ONE compact journey shape (plan, generate, approve, export; four synthetic variants) at the listed concurrency, 1-4 workflows per wave: counts are tiny, percentiles are descriptive, "
                         "a truncated or failed provider response is never counted as a completed response and a published dataset counts as correct only if it equals its own oracle; ambient load of other work on the shared host and GPU is recorded as context only; throughput is workflows per minute for this journey only and says nothing about other journeys or about the provider alone; TTFT is not measured here (L2-A); warm-up is separate.")
    (out / "results_l2b.json").write_text(json.dumps(results, indent=1, default=str)); return results


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True); ap.add_argument("--live", action="store_true"); ap.add_argument("--base", default="http://127.0.0.1:8006/v1"); ap.add_argument("--confirm", default="")
    ap.add_argument("--server-pid", type=int); ap.add_argument("--server-log"); ap.add_argument("--gpu", type=int); a = ap.parse_args()
    if not a.live or os.environ.get("L2_OWNER_STATEMENT") not in (L.STATEMENT_B, L.STATEMENT_AB) or a.confirm != os.environ.get("L2_OWNER_STATEMENT") or not (a.server_pid and a.server_log):
        print("REFUSED: L2-B contacts the provider only with --live, the owner's exact statement (env L2_OWNER_STATEMENT and --confirm), --server-pid and --server-log", file=sys.stderr); sys.exit(2)
    arm = os.environ.get("L1_ARM_PATH") or L.K.ARM_PATHS["V121"]; L.K.bind_arm("V121", arm)
    from nl2sql.qa.engine import LLMChat
    r = run(a.out, "live", server_pid=a.server_pid, server_log=a.server_log, gpu=a.gpu, make_backend=lambda slot: LLMChat(url=a.base, max_tokens=MODEL_MAX_TOKENS, timeout=L.TIMEOUT_S), sampler=True, live=True)
    print(json.dumps({"stopped": r["stopped"], "totals": r["totals"], "invariants": r["invariants"]})); sys.exit(0 if not r["stopped"] else 3)


if __name__ == "__main__": main()
