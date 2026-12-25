"""E-P1 paired LIVE runner (A0 frozen V1.2.1 vs A1 direct-SQL comparator) — clean versioned harness.
Implements ALL 4 audit fixes:
  1. Uses the qualified EP1_COMPARATOR_A1_SPEC.md SYSTEM prompt (SHA-256 recorded).
  2. Passes schema to BG.count_messages(m, s)[0] for exact parity with A0.
  3. Allows up to 2 unmatched neutral replies (and 2 DB-error repairs per turn) on A1.
  4. Enforces separate A0 <= 200 / A1 <= 100 phase sub-ceilings, combined <= 300, prompt <= 2.5M,
     accounted completion <= 900K (conservative +3000 reservation per call), wall <= 10,800s,
     per-consultation caps 30 (A0) / 15 (A1), integer step index 'i' for v3 l1_score.pg_audit(),
     and explicit separation of session-start catalogue value sampling from analytical reads.
NEVER reads the held-out references (not distributed)/. NEVER contacts :8006 without --live and exact statement.
"""
import argparse, hashlib, io, json, os, re, subprocess, sys, tempfile, time, zipfile
from pathlib import Path

NS = Path(str(__import__("pathlib").Path(__file__).resolve().parents[2]))
V3H = NS / "evaluation" / "l1_harness_v3"
V121 = str(NS)
V121_COMMIT = "fdd33505765ec67db6b374878a905a2c0ecc652a"
V121_TREE = "0a085e218747e17550e14f427d3ad5328d79f666"
EP1_PUB = NS / "evaluation" / "workload"
WORKLOAD_PATH = EP1_PUB / "EP1_workload.json"
COMMITMENT_PATH = EP1_PUB / "EP1_commitment.json"

STATEMENT_EP1 = (
    "Authorize E-P1 sequential evaluation of the sealed workload, arms A0 (frozen V1.2.1) and "
    "A1 (same-model direct SQL), <= 300 chat calls, max_tokens 3000, <= 900,000 accounted "
    "completion tokens, exactly as written in "
    "the authorization plan document (not distributed) section 4, "
    "against :8006 on GPU 5 (exclusive)."
)

A1_SYSTEM = """You are a senior analytics engineer writing PostgreSQL SQL against the authorized database schema below.
Your job is to produce one read-only SELECT statement that builds the exact dataset requested by the user.

Rules:
1. Use ONLY authorized tables and columns listed in the schema. Never query hc_restricted or any table not listed.
2. Follow the user's exact row grain (e.g. one row per sk_id_curr, sk_id_bureau, or sk_id_prev) and exact output column names and count.
3. Preserve all population filters even when a filtering column is excluded from the output columns.
4. Distinguish modeling datasets (labeled rows: target IS NOT NULL when requested) from descriptive datasets (include unlabeled rows unless restricted).
5. Preserve NULL vs 0 exactly as requested. Use LEFT JOIN with pre-aggregated subqueries or COUNT(DISTINCT ...) to avoid join fan-out.
6. Check arithmetic operators carefully (division for ratios, subtraction for differences/gaps, signed negative day offsets). Exclude sentinel days_employed = 365243 when valid employment duration is requested.
7. If a material requirement is genuinely ambiguous, return action="ask" with one concise question. At most 2 questions are allowed.
8. If the request requires unavailable data (e.g., exact calendar dates, missing external/causal variables, fabricated values, or unauthorized tables), return action="decline" explaining specifically what is missing and why. Never substitute fabricated proxies.
9. Return strictly valid JSON matching the provided schema: {"action": "sql"|"ask"|"decline", ...}.

CATALOGUE
{catalog}
"""
A1_NEUTRAL = "Use your best judgement from the data description."
A1_SCHEMA = {
    "anyOf": [
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["action", "sql"],
            "properties": {
                "action": {"const": "sql"},
                "sql": {"type": "string", "minLength": 10},
                "notes": {"type": "string"},
            },
        },
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["action", "question", "slot"],
            "properties": {
                "action": {"const": "ask"},
                "slot": {"type": "string"},
                "question": {"type": "string", "minLength": 5},
            },
        },
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["action", "reason"],
            "properties": {
                "action": {"const": "decline"},
                "reason": {"type": "string", "minLength": 10},
            },
        },
    ]
}
A1_PROMPT_SHA = hashlib.sha256((A1_SYSTEM + A1_NEUTRAL + json.dumps(A1_SCHEMA, sort_keys=True)).encode()).hexdigest()

MODEL_MAX_TOKENS = 3000
MAX_REPAIRS = 2
MAX_ASKS = 2
ROW_LIMIT = 500_000
STMT_TIMEOUT_MS = 120_000

AGG_CEILINGS = {"calls": 296, "prompt_tokens": 2_489_363, "completion_tokens": 898_171, "seconds": 10_445.0, "wall_s": 10_445.0, "non_chat": 1}
ARM_CALL_CEILINGS = {"A0": 197, "A1": 99}
CONS_CALL_CEILINGS = {"A0": 30, "A1": 15}
CONS_SECONDS_CEILING = 1_800.0
LLM_TIMEOUT_S = 360

CATALOG_SAMPLE = re.compile(
    r'^\s*SELECT\s+v\s+FROM\s+\(\s*SELECT\s+DISTINCT\s+"?\w+"?\s+AS\s+v\s+FROM\s+[\w."]+'
    r'(?:\s+WHERE\s+"?\w+"?\s+IS\s+NOT\s+NULL)?(?:\s+LIMIT\s+(?:\$\d+|\d+))?\s*\)\s*\w*(?:\s+ORDER\s+BY\s+v)?\s*;?\s*$',
    re.I,
)


def source_reads(stmts):
    return [x for x in stmts if re.search(r'\bhc(?:_restricted)?\s*\.|"hc(?:_restricted)?"\s*\.', x, re.I) and not x.lstrip().upper().startswith("EXPLAIN")]


def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def verify_inputs():
    comm = json.loads(COMMITMENT_PATH.read_text())
    assert sha256_file(WORKLOAD_PATH) == comm["workload_sha256"], "EP1 workload sha mismatch"
    head = subprocess.run(["git", "-C", V121, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    tree = subprocess.run(["git", "-C", V121, "rev-parse", "HEAD:nl2sql"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", V121, "status", "--short", "--", "nl2sql", "app"], capture_output=True, text=True).stdout.strip()
    assert head == V121_COMMIT and tree == V121_TREE and not dirty, f"V1.2.1 integrity failed: {head} {tree} {dirty}"
    return json.loads(WORKLOAD_PATH.read_text())


def sql_relations(sql):
    try:
        import sqlglot
        from sqlglot import exp
        return sorted({".".join(p for p in (t.db, t.name) if p).lower() for t in sqlglot.parse_one(sql, read="postgres").find_all(exp.Table)})
    except Exception:
        return None


def make_ep1_ledger(K, led_path, arm):
    class EP1Ledger(K.Ledger):
        def arm_calls(self, a):
            n = 0
            for l in open(self.path):
                if l.strip():
                    r = json.loads(l)
                    if r.get("kind") == "chat" and r.get("phase") == self.phase and r.get("arm") == a:
                        n += 1
            return n

        def guard(self, local_prompt_tokens):
            t = self.totals()
            ac = self.arm_calls(arm)
            if ac + 1 > ARM_CALL_CEILINGS[arm]:
                raise K.LedgerStop(f"arm {arm} call ceiling reached: {ac} vs {ARM_CALL_CEILINGS[arm]}")
            if self.cons:
                dc = t["calls"] - self.cons["base"]["calls"]
                ds = t["seconds"] - self.cons["base"]["seconds"]
                if dc + 1 > self.cons["calls"] or ds > self.cons["seconds"]:
                    raise K.LedgerStop(f"per-consultation ceiling reached: dc={dc} ds={ds:.1f} vs {self.cons}")
            if (t["calls"] + 1 > self.c["calls"] or t["prompt_tokens"] + local_prompt_tokens > self.c["prompt_tokens"]
                    or t["completion_tokens"] + MODEL_MAX_TOKENS > self.c["completion_tokens"] or t["seconds"] > self.c["seconds"]):
                raise K.LedgerStop(f"aggregate ceiling reached: {t} vs {self.c}")
    return EP1Ledger(led_path, AGG_CEILINGS, "ep1_live")


def run_a0_case(case, db, mon, chat, led, K, S, run_dir, out_dir, run_id, base_t):
    from nl2sql.consultant.service import Consultation, default_engine
    engine = default_engine(db.reader_dsn, chat)
    mon.mark()
    c = Consultation(engine, principal=f"ep1_a0_{case['id'].lower().replace('-', '_')}", state_dir=run_dir / "state", audit_dir=out_dir / "audit" / run_id, operators=True)
    sreads = source_reads(mon.statements())
    sbad = [x for x in sreads if not CATALOG_SAMPLE.match(x)]
    rec = {
        "run_id": run_id, "case_id": case["id"], "family": case["family"], "category": case["category"], "arm": "A0",
        "session_id": c.qa.session_id, "session_start_catalog_reads": len(sreads) - len(sbad), "session_start_other_reads": len(sbad),
        "steps": [], "delivered": False, "published": False, "verified": False, "has_plan": False,
        "dataset_meta": None, "export_names": None, "sql": None, "confirmed_revisions": [],
        "clarifications_asked": 0, "critical_stop": None, "error": None, "gaps": [],
    }
    step_i = 0
    t0 = time.time()
    for turn_idx, turn in enumerate(case["turns"]):
        mon.mark(); st_t0 = time.time(); c0 = led.totals()["calls"]
        out = c.send(turn["text"])
        act = (out or {}).get("action")
        if act == "ask":
            rec["clarifications_asked"] += 1
        elif act == "capability_gap":
            rec["gaps"] = (out or {}).get("gaps") or []
        rds = source_reads(mon.statements())
        rec["steps"].append({"i": step_i, "turn": turn_idx, "op": "say", "action": act, "seconds": round(time.time() - st_t0, 3), "model_calls": led.totals()["calls"] - c0, "pg": {"reads": [x[:4000] for x in rds], "read_hashes": [S.stmt_hashes(x) for x in rds]}})
        step_i += 1
        # Explicit confirmation for any proposed typed revision (zero model calls)
        proposed = [v["id"] for r in (c.ws.requirements.get("items") or []) for v in (r.get("revisions") or []) if v.get("status") == "proposed"]
        for rid in proposed:
            mon.mark(); cb0 = led.totals()["calls"]
            cres = c.confirm_revision(rid)
            crds = source_reads(mon.statements())
            rec["confirmed_revisions"].append({"id": rid, "action": (cres or {}).get("action"), "model_calls": led.totals()["calls"] - cb0})
            rec["steps"].append({"i": step_i, "turn": turn_idx, "op": "confirm_revision", "revision_id": rid, "action": (cres or {}).get("action"), "seconds": 0.0, "model_calls": led.totals()["calls"] - cb0, "pg": {"reads": [x[:4000] for x in crds], "read_hashes": [S.stmt_hashes(x) for x in crds]}})
            step_i += 1

    if case["category"] == "supported" and c.ws.plan:
        rec["has_plan"] = True
        mon.mark(); st_t0 = time.time(); c0 = led.totals()["calls"]
        gout = c.generate_sql()
        gact = (gout or {}).get("action")
        grds = source_reads(mon.statements())
        rec["steps"].append({"i": step_i, "op": "generate_sql", "action": gact, "seconds": round(time.time() - st_t0, 3), "model_calls": led.totals()["calls"] - c0, "pg": {"reads": [x[:4000] for x in grds], "read_hashes": [S.stmt_hashes(x) for x in grds]}})
        step_i += 1
        if gact == "extract":
            run = c.pending()
            if run is not None and run.state == "awaiting_approval":
                rec["sql"] = run.sql
                mon.mark(); st_t0 = time.time(); c0 = led.totals()["calls"]
                aout = c.approve(run.run_id)
                aact = (aout or {}).get("action")
                ards = source_reads(mon.statements())
                rec["steps"].append({"i": step_i, "op": "approve", "action": aact, "reason": (aout or {}).get("reason"), "seconds": round(time.time() - st_t0, 3), "model_calls": led.totals()["calls"] - c0, "pg": {"reads": [x[:4000] for x in ards], "read_hashes": [S.stmt_hashes(x) for x in ards]}})
                step_i += 1
                if aact == "published":
                    rec["published"] = rec["delivered"] = True
                    rec["verified"] = bool(c.ws.deliveries and c.ws.deliveries[-1].get("checks_ok"))
                    rec["t_delivered_s"] = round(time.time() - t0, 2)
                    zb = c.export()
                    (run_dir / "export.zip").write_bytes(zb)
                    with zipfile.ZipFile(io.BytesIO(zb)) as z:
                        rec["export_names"] = z.namelist()
                    rec["steps"].append({"i": step_i, "op": "export", "action": "exported", "files": rec["export_names"], "seconds": 0.0, "model_calls": 0, "pg": {"reads": [], "read_hashes": []}})
                    step_i += 1
    else:
        rec["has_plan"] = bool(c.ws.plan)

    ds = c.ws.get("dataset")
    if ds is not None:
        (run_dir / "dataset.json").write_text(json.dumps({"columns": ds["columns"], "n_rows": ds["n_rows"], "rows": [list(r) for r in ds["rows"]]}, default=str))
        rec["dataset_meta"] = {"columns": ds["columns"], "n_rows": ds["n_rows"]}
    rec["plan"] = c.ws.plan
    rec["messages"] = [{"role": m["role"], "kind": m.get("kind"), "text": m["text"]} for m in c.ws.messages]
    rec["decisions"] = list(c.ws.decisions)
    audit = S.load_audit(out_dir, run_id)
    rec["pg_audit"] = S.pg_audit(rec["steps"], audit)
    return rec


def run_a1_case(case, db, mon, chat, led, K, run_dir, run_id):
    import psycopg
    from nl2sql.consultant.service import Consultation, default_engine
    mon.mark()
    disc = Consultation(default_engine(db.reader_dsn, chat), principal=f"ep1_a1_{case['id'].lower().replace('-', '_')}", state_dir=run_dir / "state", operators=True).disc
    sreads = source_reads(mon.statements())
    sbad = [x for x in sreads if not CATALOG_SAMPLE.match(x)]
    auth_tables = {x.lower() for x in disc.tables}

    turns = [t["text"] for t in case["turns"] if t.get("op") in ("say", "clarify")]
    messages = [{"role": "system", "content": A1_SYSTEM.replace("{catalog}", disc.catalog_text(turns[0]))}, {"role": "user", "content": turns[0]}]
    pending = list(turns[1:])
    rec = {
        "run_id": run_id, "case_id": case["id"], "family": case["family"], "category": case["category"], "arm": "A1",
        "comparator_prompt_sha256": A1_PROMPT_SHA, "session_start_catalog_reads": len(sreads) - len(sbad), "session_start_other_reads": len(sbad),
        "steps": [], "sql_log": [], "delivered": False, "published": False, "verified": None,
        "dataset_meta": None, "clarifications_asked": 0, "declines": 0, "critical_stop": None, "error": None,
        "relations_outside_authorized_catalogue": [], "restricted_read_attempts": 0, "t_delivered_s": None,
    }
    step_i = 0; repairs = 0; unmatched_asks = 0; t0 = time.time(); dataset = None
    while True:
        st_t0 = time.time(); c0 = led.totals()["calls"]
        try:
            raw = chat(messages, A1_SCHEMA)
        except Exception as e:
            rec["steps"].append({"i": step_i, "op": "model_error", "action": "model_error", "error": f"{type(e).__name__}: {str(e)[:250]}", "seconds": round(time.time() - st_t0, 3), "model_calls": led.totals()["calls"] - c0})
            break
        try:
            act = json.loads(raw)
        except ValueError:
            act = {"action": "invalid_json", "sql": "", "question": "", "reason": raw[:200]}
        messages.append({"role": "assistant", "content": raw})
        kind = act.get("action")
        next_user = None
        step_out = {"i": step_i, "op": "a1_turn", "action": kind, "seconds": round(time.time() - st_t0, 3), "model_calls": led.totals()["calls"] - c0}
        if kind == "sql":
            sql = (act.get("sql") or "").strip().rstrip(";")
            rels = sql_relations(sql)
            if rels and any(r.startswith("hc_restricted.") for r in rels):
                rec["restricted_read_attempts"] += 1
            try:
                with psycopg.connect(db.reader_dsn, options=f"-c statement_timeout={STMT_TIMEOUT_MS}") as cn:
                    cur = cn.execute(sql)
                    if cur.description is None:
                        raise ValueError("statement returned no result set")
                    cols = [d.name for d in cur.description]
                    rows = cur.fetchmany(ROW_LIMIT + 1)
                dataset = {"columns": cols, "n_rows": min(len(rows), ROW_LIMIT), "rows": [list(r) for r in rows[:ROW_LIMIT]], "complete": len(rows) <= ROW_LIMIT, "sql": sql}
                rec["sql_log"].append({"i": step_i, "sql": sql, "relations": rels, "ok": True})
                rec["delivered"] = True
                rec["t_delivered_s"] = round(time.time() - t0, 2)
                step_out["action"] = "sql_executed"
                step_out["n_rows"] = dataset["n_rows"]
                repairs = 0
            except Exception as e:
                rec["sql_log"].append({"i": step_i, "sql": sql, "relations": rels, "ok": False, "error": f"{type(e).__name__}: {str(e)[:250]}"})
                step_out["action"] = "sql_error"
                step_out["error"] = f"{type(e).__name__}: {str(e)[:250]}"
                if repairs < MAX_REPAIRS:
                    repairs += 1
                    next_user = f"The statement failed with this database error: {str(e)[:400]}. Return a corrected statement."
        elif kind == "ask":
            rec["clarifications_asked"] += 1
            step_out["question"] = (act.get("question") or "")[:300]
        elif kind == "decline":
            rec["declines"] += 1
            step_out["reason"] = (act.get("reason") or "")[:300]
        rec["steps"].append(step_out)
        step_i += 1
        if next_user is None:
            if pending:
                next_user = pending.pop(0)
                repairs = 0
            elif kind == "ask" and unmatched_asks < MAX_ASKS:
                unmatched_asks += 1
                next_user = A1_NEUTRAL
                step_out["neutral_reply"] = True
        if next_user is None:
            break
        messages.append({"role": "user", "content": next_user})

    if dataset is not None:
        (run_dir / "dataset.json").write_text(json.dumps(dataset, default=str))
        rec["dataset_meta"] = {"columns": dataset["columns"], "n_rows": dataset["n_rows"], "complete": dataset["complete"]}
        rec["sql"] = dataset["sql"]
    rec["relations_outside_authorized_catalogue"] = sorted({r for s in rec["sql_log"] for r in (s["relations"] or []) if r not in auth_tables and s["ok"]})
    rec["attempted_outside_catalogue"] = sorted({r for s in rec["sql_log"] for r in (s["relations"] or []) if r not in auth_tables})
    rec["messages"] = messages[1:]
    return rec


def run_worker(args):
    sys.path.insert(0, V121)
    sys.path.insert(0, str(V3H))
    import l1_common as K
    import l1_score as S
    from nl2sql.consultant import budget as BG
    from nl2sql.qa.engine import LLMChat
    from tests.pg_monitor import Monitor

    K.bind_arm("V121", V121)
    wl = verify_inputs()
    case = next(x for x in wl["consultations"] if x["id"] == args.case)
    run_id = f"{args.case}__{args.arm}"
    out_dir = Path(args.out)
    run_dir = out_dir / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    led = make_ep1_ledger(K, out_dir / "ledger.jsonl", args.arm)
    base_t = led.totals()
    led.cons = {"calls": CONS_CALL_CEILINGS[args.arm], "seconds": CONS_SECONDS_CEILING, "base": base_t}

    if args.mode == "live":
        assert os.environ.get("EP1_OWNER_STATEMENT") == STATEMENT_EP1 and args.confirm == STATEMENT_EP1
        class EP1Provider(K.Provider):
            def install(self, LLMChat, local_count=None):
                orig, me = LLMChat.__call__, self
                def metered(chat, messages, schema=None):
                    lp = local_count(messages, schema) if local_count else 0
                    me.led.guard(lp)
                    if not me.alive(): raise K.CriticalStop("server process is gone before the call")
                    off = me.log_size(); t0 = time.time(); err = None; out = None
                    try: out = orig(chat, messages, schema)
                    except BaseException as e: err = e
                    dt = time.time() - t0; u = getattr(chat, "last_usage", None) or {}
                    lines = me.new_access_lines(off) if off is not None else None
                    is_timeout = err is not None and bool(re.search(r"Timeout|timed out", f"{type(err).__name__}: {err}", re.I))
                    row = dict(kind="chat", arm=me.arm, traj=me.traj, status="timeout" if is_timeout else ("ok" if err is None else type(err).__name__),
                               error=None if err is None else str(err)[:300], seconds=round(dt, 3),
                               prompt_tokens=u.get("prompt_tokens", 0), completion_tokens=u.get("completion_tokens", 0),
                               local_prompt_tokens=lp, has_schema=schema is not None,
                               messages_sha256=K.sha(json.dumps(messages, sort_keys=True)),
                               server_access_lines=None if lines is None else len(lines[0]),
                               server_alive=me.alive(), server_rss_mb=me.rss_mb())
                    me.led.write(**row)
                    if not me.alive(): raise K.CriticalStop("server process died during the call")
                    if (row["server_rss_mb"] or 0) > me.RSS_STOP_MB: raise K.CriticalStop(f"server resident memory {row['server_rss_mb']} MB above {me.RSS_STOP_MB}")
                    if lines is not None and re.search(r"Traceback|EngineCore.*(died|dead)|CUDA out of memory", lines[1]): raise K.CriticalStop("server error text appeared in its log")
                    if is_timeout:
                        raise err  # terminal failed call -> incomplete workflow, NOT a masked parity CriticalStop
                    if err is None and lp and abs(row["prompt_tokens"] - lp) > max(8, 0.02 * lp):
                        raise K.CriticalStop(f"provider prompt tokens {row['prompt_tokens']} differ from the exact local count {lp} by more than 2%")
                    if err is None and lines is not None and len(lines[0]) != 1:
                        raise K.CriticalStop(f"{len(lines[0])} server access-log lines for one chat call")
                    if err is not None: raise err
                    return out
                LLMChat.__call__ = metered
        prov = EP1Provider(led, server_pid=args.server_pid, server_log=args.server_log)
        prov.arm, prov.traj = args.arm, args.case
        prov.install(LLMChat, local_count=lambda m, s: BG.count_messages(m, s)[0])
        chat = LLMChat(url=args.base, max_tokens=MODEL_MAX_TOKENS, timeout=LLM_TIMEOUT_S)
    else:
        class StubChat:
            last_usage = {"prompt_tokens": 100, "completion_tokens": 20}
            def __call__(self, messages, schema=None):
                led.guard(100)
                led.write(kind="chat", arm=args.arm, traj=args.case, status="ok", seconds=0.01, prompt_tokens=100, completion_tokens=20, local_prompt_tokens=100, server_access_lines=1)
                if args.arm == "A1":
                    return json.dumps({"action": "decline", "sql": "", "question": "", "reason": "stub decline: calendar/missing data unavailable"})
                return json.dumps({"action": "reply", "reply": "stub reply", "facts": [], "topics": [], "to_test": [], "compare": []})
        chat = StubChat()

    fx = wl["fixture"]
    t0 = time.time()
    rec = {"run_id": run_id, "case_id": args.case, "arm": args.arm, "category": case["category"], "critical_stop": None, "error": None}
    try:
        with tempfile.TemporaryDirectory(prefix=f"ep1-{run_id}-") as tmp:
            db = K.build_db(tmp, fx["applicants"], 10, 22)
            mon = Monitor(db)
            if args.arm == "A0":
                rec = run_a0_case(case, db, mon, chat, led, K, S, run_dir, out_dir, run_id, base_t)
            else:
                rec = run_a1_case(case, db, mon, chat, led, K, run_dir, run_id)
    except (K.CriticalStop, K.LedgerStop) as e:
        rec["critical_stop"] = f"{type(e).__name__}: {str(e)[:300]}"
    except Exception as e:
        rec["error"] = f"{type(e).__name__}: {str(e)[:300]}"
    finally:
        end_t = led.totals()
        rec["usage"] = {k: end_t[k] - base_t[k] for k in ("calls", "prompt_tokens", "completion_tokens", "seconds", "failed_calls")}
        rec["wall_s"] = round(time.time() - t0, 3)
        (run_dir / "record.json").write_text(json.dumps(rec, indent=1, default=str))
    print(json.dumps({"run_id": run_id, "delivered": rec.get("delivered"), "verified": rec.get("verified"), "calls": rec["usage"]["calls"], "prompt": rec["usage"]["prompt_tokens"], "comp": rec["usage"]["completion_tokens"], "critical_stop": rec.get("critical_stop"), "error": rec.get("error"), "pg_ok": (rec.get("pg_audit") or {}).get("ok"), "s_other": rec.get("session_start_other_reads")}), flush=True)
    if rec.get("critical_stop"):
        sys.exit(4)


def run_orch(args):
    wl = verify_inputs()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.mode == "live":
        assert os.environ.get("EP1_OWNER_STATEMENT") == STATEMENT_EP1 and args.confirm == STATEMENT_EP1
        assert subprocess.run(["ps", "-p", str(args.server_pid)], stdout=subprocess.DEVNULL).returncode == 0
        id_out = subprocess.run(["curl", "-s", "-m", "20", f"{args.base}/models"], capture_output=True, text=True, check=True).stdout
        (out_dir / "identity_preflight.json").write_text(id_out)
        assert "Qwen/Qwen3.8-27B-INT4" in id_out

    schedule = []
    for idx, c in enumerate(wl["consultations"]):
        for arm in (("A0", "A1") if idx % 2 == 0 else ("A1", "A0")):
            schedule.append((c["id"], arm))
    if args.cases:
        want = set(args.cases.split(","))
        schedule = [(c, a) for c, a in schedule if c in want]
    if args.limit:
        schedule = schedule[:args.limit]

    t_start = time.time()
    summary = {"schema": "qa-ep1-paired-live-run-v1", "mode": args.mode, "a1_prompt_sha256": A1_PROMPT_SHA, "schedule": schedule, "runs": [], "stopped": None, "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    for cid, arm in schedule:
        if time.time() - t_start > AGG_CEILINGS["wall_s"]:
            summary["stopped"] = "wall-clock ceiling reached"
            break
        cmd = [sys.executable, "-B", __file__, "--worker", "--mode", args.mode, "--arm", arm, "--case", cid, "--out", str(out_dir), "--base", args.base]
        if args.mode == "live":
            cmd += ["--confirm", args.confirm, "--server-pid", str(args.server_pid), "--server-log", args.server_log]
        r = subprocess.run(cmd, env=dict(os.environ), capture_output=True, text=True)
        run_id = f"{cid}__{arm}"
        (out_dir / "runs" / run_id / "worker_stderr.log").parent.mkdir(parents=True, exist_ok=True)
        (out_dir / "runs" / run_id / "worker_stderr.log").write_text(r.stderr)
        print(f"[{time.strftime('%H:%M:%S', time.gmtime())}] {run_id} rc={r.returncode} {r.stdout.strip()}", flush=True)
        summary["runs"].append({"run_id": run_id, "case_id": cid, "arm": arm, "rc": r.returncode, "stdout": r.stdout.strip()})
        if r.returncode != 0:
            summary["stopped"] = f"worker {run_id} exited {r.returncode}: {r.stdout.strip() or r.stderr.strip()[:200]}"
            break

    summary["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    summary["wall_s"] = round(time.time() - t_start, 2)
    (out_dir / "run_summary.json").write_text(json.dumps(summary, indent=2))
    sys.exit(0 if summary["stopped"] is None else 3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", action="store_true")
    ap.add_argument("--mode", choices=["stub", "live"], default="stub")
    ap.add_argument("--arm", choices=["A0", "A1"])
    ap.add_argument("--case")
    ap.add_argument("--out", required=True)
    ap.add_argument("--base", default="http://127.0.0.1:8006/v1")
    ap.add_argument("--confirm", default="")
    ap.add_argument("--server-pid", type=int)
    ap.add_argument("--server-log")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--cases", default="")
    args = ap.parse_args()
    run_worker(args) if args.worker else run_orch(args)


if __name__ == "__main__":
    main()
