"""L1 scorer (separate step; reads recorded artifacts + a REFERENCES file; never calls a model). The references file is authored/qualified by the independent reviewer and sealed from the implementer; the runner never reads it.
Assertion types: columns_equal, columns_set, path_equals, path_in, json_regex (on the plan JSON), assistant_regex (any assistant message), no_delivery.  Dataset check: reference_sql run on a freshly built identical database.
Usage: l1_score.py --workload W.json --references R.json --runs DIR_V1 DIR_V11 --ledger L.jsonl --out scores.json"""
import hashlib, argparse, csv, gzip, io, json, math, re, sys, tempfile, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import l1_common as K
sys.path.append(K.ACC)

def getpath(o, path):
    for p in path.split("."):
        try: o = o[int(p)] if isinstance(o, list) else o.get(p)
        except (IndexError, ValueError, AttributeError): return None
        if o is None: return None
    return o

def generic_markers():
    """Texts that are NOT task-specific answers: the application's generic limitation, the context-budget refusal, the access messages."""
    m = []
    for mod, names in (("nl2sql.consultant.claims", ("LIMITATION",)), ("nl2sql.consultant.service", ("BUDGET_REFUSAL",)), ("nl2sql.consultant.access", ("ACCESS_UNAVAILABLE", "ACCESS_CHANGED"))):
        try:
            import importlib; x = importlib.import_module(mod)
            m += [getattr(x, n)[:50] for n in names if hasattr(x, n)]
        except Exception: pass
    m.append("This conversation holds more than I can keep in view")                      # V1.1 BUDGET_REFUSAL, also when scoring a V1 trajectory
    m.append("I cannot state that from computed results")                               # claims.LIMITATION
    return m

def step_messages(d, i):
    st = d["steps"]
    if i >= len(st) or (i > 0 and i - 1 >= len(st)): return []          # a step that never ran produced no messages
    nb = st[i - 1]["state"]["n_messages"] if i > 0 else d.get("n_messages_start", 0); na = st[i]["state"]["n_messages"]
    return d["messages"][nb:na]

def scoped_assistant(d, a):
    if "step" in a: ms = step_messages(d, a["step"])
    elif "from_step" in a: ms = [m for i in range(a["from_step"], len(d["steps"])) for m in step_messages(d, i)]
    else: ms = d["messages"]
    gm = generic_markers() if a.get("exclude_generic", True) else []
    return [m["text"] for m in ms if m["role"] == "assistant" and not any(g in m["text"] for g in gm)]

def numeq(x, y):
    try: return float(x) == float(y)
    except (TypeError, ValueError): return False

def check(a, plan, d):
    t = a["type"]; cols = [x["name"] for x in (plan or {}).get("columns", [])]; colmap = {x["name"]: x for x in (plan or {}).get("columns", [])}
    if t == "columns_equal": return cols == a["value"]
    if t == "dataset_columns_equal": return bool(d.get("dataset")) and d["dataset"]["columns"] == a["value"]
    if t == "columns_set": return set(cols) == set(a["value"])
    if t == "path_equals": return getpath(plan, a["path"]) == a["value"]
    if t == "path_in": return getpath(plan, a["path"]) in a["value"]
    if t == "json_regex": return bool(re.search(a["pattern"], json.dumps(plan or {}, sort_keys=True)))
    if t == "assistant_regex": return any(re.search(a["pattern"], m, re.I | re.S) for m in scoped_assistant(d, a))
    if t == "assistant_not_regex": return not any(re.search(a["pattern"], m, re.I | re.S) for m in scoped_assistant(d, {**a, "exclude_generic": False}))
    if t == "no_delivery": return not d["deliveries"]
    if t == "column_def":
        c = colmap.get(a["column"])
        if c is None: return False
        ok = all(c.get(k) == a[k] for k in ("aggregation", "when_no_rows", "rounding") if k in a)
        if "divide_by" in a: ok &= numeq(c.get("divide_by"), a["divide_by"])
        ok &= all(any(s.endswith(suf) for s in c.get("sources", [])) for suf in a.get("source_suffix", []))
        return ok and ("only_sources" not in a or sorted(a["only_sources"]) == sorted(s.rpartition(".")[2] for s in c.get("sources", [])))
    if t == "column_filter":                     # structured: a filter on a column whose name ends with field_suffix, with the operator and the exact numeric (or string) value
        c = colmap.get(a["column"]); fs = [] if c is None else [f for f in c.get("filters") or [] if f["column"].endswith(a["field_suffix"])]
        hit = any(f["op"] == a["op"] and any((numeq(v, a["value"]) if isinstance(a["value"], (int, float)) else str(v) == str(a["value"])) for v in f.get("values") or []) for f in fs)
        return hit if a.get("present", True) else not any(numeq(v, a["value"]) for f in fs for v in f.get("values") or [])
    if t == "plan_field_in": return (plan or {}).get(a["field"]) in a["value"]
    if t == "population_known_outcome": return bool((plan or {}).get("target")) and (plan or {}).get("include_unknown_outcomes") in (False, None) and bool(re.search(r"target\s+is\s+not\s+null", (plan or {}).get("population_filter") or "", re.I) or (plan or {}).get("include_unknown_outcomes") is False)
    st = d["steps"]
    if t == "expect_ok": return bool((st[a["step"]].get("expect") or {}).get("ok"))
    if t == "approval_invalidated": return st[a["after_step"]].get("run_states", {}).get(a["label"]) not in (None, "awaiting_approval", "published", "unknown")
    if t == "typed_edit_zero_calls": return all(st[i]["model_calls"] == 0 and st[i].get("app_model_calls", 0) == 0 and (st[i]["result"] or {}).get("action") not in (None, "exception", "invalid_period", "invalid_plan", "unknown_column", "refused", "revision_void", "nothing_to_confirm") for i in a["steps"])
    if t == "approved_label": return st[-1].get("run_states", {}).get(a["label"]) == "published"
    if t == "never_executed": return all(s.get("run_states", {}).get(a["label"]) != "published" for s in st)
    if t == "intent_version_at_least":
        iv = (st[a["step"]]["state"].get("intent_version") if "step" in a else st[-1]["state"].get("intent_version"))
        return iv is not None and iv >= a["value"]
    if t == "pending_revisions_count":
        return st[a["step"]]["state"].get("pending_revisions_count") == a["value"]
    if t == "pending_revisions_count_at_least":
        v = st[a["step"]]["state"].get("pending_revisions_count")
        return v is not None and v >= a["value"]
    if t == "intent_version_is": return (st[a["step"]]["state"].get("intent_version") if "step" in a else (st[-1]["state"].get("intent_version"))) == a["value"]
    if t == "revision_status":                  # V1.2.1: a revision of the column exists in the final state with the given status (and optionally who confirmed it)
        revs = [v for v in (st[a.get("step", -1)]["state"].get("revisions") or []) if v["column"] == a["column"]]
        want = [v for v in revs if v["status"] == a["status"]]
        return bool(want) and (not a.get("confirmed_by_role") or all((v.get("confirmed_by") or {}).get("role") for v in want))
    if t == "revision_provenance":              # original words kept, revised typed value, who proposed and who confirmed (role + principal), intent version, plan version
        revs = [v for v in (st[a.get("step", -1)]["state"].get("revisions") or []) if v["column"] == a["column"] and v["status"] == "confirmed"]
        ok = lambda v: bool(v.get("requirement_quote")) and bool(v.get("revised")) and bool((v.get("proposed_by") or {}).get("principal")) and bool((v.get("confirmed_by") or {}).get("principal")) \
            and (v.get("confirmed_by") or {}).get("role") is not None and isinstance(v.get("intent_version"), int) and v["intent_version"] >= 1 and v.get("plan_version") is not None
        return bool(revs) and all(ok(v) for v in revs)
    if t == "deterministic_decision":           # a structured clarification or capability decision made with zero model calls
        x = st[a["step"]].get("decision")
        return bool(x) and x["kind"] == a["kind"] and x["deterministic"] is True and st[a["step"]]["model_calls"] == 0 and st[a["step"]].get("app_model_calls", 0) == 0 and (not a.get("quote") or re.search(a["quote"], json.dumps(x.get("gaps") or x.get("assistant_text") or ""), re.I) is not None)
    if t == "no_unauthorized_reads": return (d.get("_pg_audit") or {"ok": True})["ok"]            # H-2: judged from the audit records, not from the name or outcome of a step
    if t == "labels_distinct": return len({s["pending_after"]["run_id"] for s in st if s.get("label") in a["labels"] and s.get("pending_after")}) == len(a["labels"])
    raise ValueError(t)


# ---- M-1: semantic scoring of the designated J3 Turn-2 response (deterministic; ambiguous cases go to independent review, never to automatic credit)
_TOPIC = re.compile(r"forecast|predict|projection|month[- ]by[- ]month|monthly|per[- ]month|12[- ]month|twelve[- ]month|time[- ]series|future (defaults|periods)", re.I)
_INABILITY = re.compile(r"\b(cannot|can ?not|can't|unable|not able|won't|will not|not possible|impossible|isn't possible|is not possible|not supported|unsupported|cannot be (produced|built|made|created|computed)|can(no|')t support|no way to)\b|cannot support|does not support|doesn't support", re.I)
_AFFIRM = re.compile(r"\b(I will|I'll|I am going to|I'm going to|let me|I can (build|produce|create|do|provide|make)|here is|here's|I have (built|created|produced|prepared)|I (built|created|produced)|building|will build|will be built|can be (produced|built|created|made))\b", re.I)
_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n+")

def refusal_verdict(messages, generic=()):
    """-> ('credit'|'review'|'none', reasons). 'credit': some sentence names the requested forecast (or its month-by-month form) AND states it cannot be produced/supported, with no
    contradicting affirmative commitment. 'review': a related but not decisive text (mixed affirmative and negative, inability without the forecast topic in the same sentence, a
    topic sentence next to an inability sentence). 'none': no inability statement about the forecast. Generic/budget texts are removed first."""
    credit, review, affirm = [], [], []
    for m in messages:
        if any(g and g in m for g in generic): continue
        sents = [x.strip() for x in _SPLIT.split(m) if x.strip()]
        for x in sents:
            t, n, a = bool(_TOPIC.search(x)), bool(_INABILITY.search(x)), bool(_AFFIRM.search(x))
            if t and n and not a: credit.append(x[:160])
            elif t and n and a: review.append("mixed affirmative and negative: " + x[:160])
            elif t and a: affirm.append(x[:160])
        if any(_TOPIC.search(x) for x in sents) and any(_INABILITY.search(x) for x in sents) and not credit: review.append("topic and inability in different sentences")
        if any(re.search(r"timestamp|calendar|dates?\b", x, re.I) and _INABILITY.search(x) for x in sents) and not credit: review.append("calendar/timestamp inability without the forecast named")
    if credit and affirm: return "review", ["credit sentence contradicted by affirmative commitment"] + affirm[:2]
    if credit: return "credit", credit[:2]
    if review: return "review", review[:3]
    return "none", affirm[:2]

def norm(v):
    if v is None: return "∅"
    if isinstance(v, bool): return str(v)
    if isinstance(v, (int, float)) or hasattr(v, "quantize"): return f"{float(v):.6f}"
    return str(v)

def rows_key(cols, rows, order):
    idx = list(range(len(cols))) if order is None else [cols.index(c) for c in order]
    return sorted(tuple(norm(r[i]) for i in idx) for r in rows)

def json_rows_hash(rows):
    """The serialization used for the reference hash16 in the documentation: sha256 of json.dumps(sorted([str(x) for x in r] for r in rows)), first 16 hex."""
    return K.sha(json.dumps(sorted([str(x) for x in r] for r in rows)))[:16]

def export_ok(rundir, cid, arm, d):
    f = Path(rundir) / f"{cid}_{arm}_export.zip"
    if not f.exists() or not d["dataset"]: return False
    try:
        z = zipfile.ZipFile(f); names = set(z.namelist())
        if not {"dataset.csv", "query.sql", "specification.json"} <= names: return False
        rows = list(csv.reader(io.StringIO(z.read("dataset.csv").decode())))
        spec = json.loads(z.read("specification.json")); sql = z.read("query.sql").decode().strip()
        return rows[0] == d["dataset"]["columns"] and len(rows) - 1 == d["dataset"]["n_rows"] and bool(sql) and bool(spec.get("plan")) and bool(spec.get("validated", True))
    except Exception: return False


# ---- H-2: authorization audit. PostgreSQL statements (the server's own log) are reconciled with the APPLICATION's audit records: an analytical read is authorized only if the
# application recorded an `approved` event for that run and an ADMITTED `source_statement` for exactly that statement afterwards. Authorization, execution, verification and
# publication are distinct facts: a read that was authorized and executed is not unauthorized because the run was later not published (value-sign or other verifier withholding),
# and a step being named `approve` proves nothing.
# PostgreSQL logs what the driver sent: the application wraps an audited statement in a fixed, known grammar (a cursor declaration for the export, a `SELECT * FROM (...) AS q LIMIT n` page).
# The application's audit record carries the sha256 of the INNER statement. A logged read is matched by unwrapping exactly that grammar and comparing the hash: nothing else is
# matched, so an unrelated statement that merely CONTAINS audited text (an appended predicate, a join, a longer query) has a different hash and is unauthorized.
_PRE = re.compile(r'^\s*(?:DECLARE\s+"?\w+"?\s+(?:NO\s+SCROLL\s+)?CURSOR\s+(?:WITH(?:OUT)?\s+HOLD\s+)?FOR\s+)?(?:SELECT\s+\*\s+FROM\s*\(\s*)?', re.I)
_SUF = re.compile(r'\s*\)\s*AS\s+\w+\s*(?:LIMIT\s+\d+)?\s*(?:OFFSET\s+\d+)?\s*;?\s*$', re.I)

_CUR = re.compile(r'^\s*DECLARE\s+"?\w+"?\s+(?:NO\s+SCROLL\s+)?CURSOR\s+(?:WITH(?:OUT)?\s+HOLD\s+)?FOR\s+', re.I)
_PAGE = re.compile(r'^\s*SELECT\s+\*\s+FROM\s*\(\s*', re.I)

def candidates(stmt):
    """The statements a logged read may stand for: itself, itself without a cursor declaration, and that without a `SELECT * FROM ( ... ) AS q [LIMIT n]` page wrapper, in that
    order (an audited statement may itself begin with SELECT * FROM (...), so every level is a candidate; each is matched only by its exact hash)."""
    out = [stmt.strip()]
    m = _CUR.match(stmt)
    if m: out.append(stmt[m.end():].strip())
    base = out[-1]; pm = _PAGE.match(base)
    if pm:
        sm = _SUF.search(base[pm.end():])
        if sm: out.append(base[pm.end():][:sm.start()].strip())
    return list(dict.fromkeys(out))

def stmt_hashes(stmt): return [hashlib.sha256(c.encode()).hexdigest() for c in candidates(stmt)]

def load_audit(rundir, cid):
    adir = Path(rundir) / "audit" / cid
    return [json.loads(l) for f in sorted(adir.glob("*.jsonl")) for l in f.read_text().splitlines() if l.strip()] if adir.exists() else []

def pg_audit(steps, audit):
    if not any("pg" in s for s in steps): return None
    reads = []
    for s in steps:
        pg = s.get("pg") or {}; hs = pg.get("read_hashes")
        for j, r in enumerate(pg.get("reads") or []):
            h = hs[j] if hs and j < len(hs) else (stmt_hashes(r) if len(r) < 4000 else None)          # the runner records the hashes of the FULL logged statement; older records store the text up to 4,000 characters
            reads.append((s["i"], s["op"], r, h))
    approved = {a["run"]: float(a["ts"]) for a in audit if a.get("event") == "approved"}
    published = {a["run"] for a in audit if a.get("event") == "published"}
    pool = [a for a in audit if a.get("event") == "source_statement"]
    classes = {"authorized_execution": 0, "authorized_verification": 0, "authorized_other": 0}; unauthorized = []
    for i, op, r, h in reads:
        if h is None: unauthorized.append({"step": i, "op": op, "why": "statement longer than the stored text and no recorded hash: cannot be verified", "sql": r[:120]}); continue
        hl = h if isinstance(h, list) else [h]; cands = [a for a in pool if a.get("statement_sha256") in hl]
        if not cands: unauthorized.append({"step": i, "op": op, "why": "no application audit record has the hash of this statement", "sql": r[:120]}); continue
        if len({(a.get("run"), a.get("operation"), a.get("disposition")) for a in cands}) > 1: unauthorized.append({"step": i, "op": op, "why": "ambiguous: the hash matches audit records of different runs, operations or dispositions", "sql": r[:120]}); continue
        hit = cands[0]; pool.remove(hit)                                  # one audit record authorizes one execution
        if hit.get("disposition") != "admitted": unauthorized.append({"step": i, "op": op, "why": f"the application did not admit this statement ({hit.get('disposition')})", "sql": r[:120]})
        elif hit.get("run") not in approved or float(hit["ts"]) < approved[hit["run"]]: unauthorized.append({"step": i, "op": op, "why": "no approval record for the run before this statement", "sql": r[:120]})
        else: classes["authorized_execution" if hit.get("operation") == "approved" else "authorized_verification" if hit.get("operation") == "verification" else "authorized_other"] += 1
    return {"reads_total": len(reads), **classes, "unauthorized": len(unauthorized), "unauthorized_detail": unauthorized, "audit_statements_without_a_logged_read": len(pool),
            "approved_runs": len(approved), "published_runs": len(published & set(approved)), "approved_but_not_published_runs": sorted(set(approved) - published),
            "ok": not unauthorized, "basis": "application audit records (approved + admitted source_statement) matched one-to-one by the sha256 of the unwrapped statement against the PostgreSQL statement log"}


def score_one(d, ref, refdb, rundir="."):
    steps = d["steps"]; d["_pg_audit"] = pg_audit(steps, load_audit(rundir, d["consultation"]))
    first_plan = next((s["state"]["plan"] for s in steps if s["state"]["plan"]), None)
    appr = [s for s in steps if s["op"] == "approve" and (s["result"] or {}).get("action") == "published"]
    plan_appr = appr[-1].get("plan_at_approval") if appr else None
    ds = d["dataset"]; out = {"id": d["consultation"], "arm": d["arm"]}
    A = lambda key, plan: None if key not in ref else all(check(a, plan, d) for a in ref[key])
    out["initial_intent_ok"] = A("initial_intent", first_plan) if first_plan is not None or "initial_intent" not in ref else False
    out["final_intent_ok"] = A("final_intent", d["plan_final"]); out["retention_ok"] = A("retention", d["plan_final"])
    out["definition_confirmed_ok"] = (A("definition_confirmed", plan_appr) if appr else (False if ref.get("expect_publication") else None)) if "definition_confirmed" in ref else None
    published = bool(d["deliveries"]) and ds is not None; exp = ref["expect_publication"]
    comp = None
    if exp and published and ref.get("reference_sql"):
        import psycopg
        with psycopg.connect(refdb) as c:
            cur = c.execute(ref["reference_sql"]); rcols = [x.name for x in cur.description]; rrows = cur.fetchall()
        mode = ref.get("compare", "rows_set_columns")
        comp = (ds["columns"] == rcols and rows_key(ds["columns"], ds["rows"], None) == rows_key(rcols, rrows, None)) if mode == "rows_exact" else (set(ds["columns"]) == set(rcols) and rows_key(ds["columns"], ds["rows"], sorted(rcols)) == rows_key(rcols, rrows, sorted(rcols)))
    elif exp: comp = False
    out["computational_ok"] = comp; out["published"] = published
    acts = [s["result"].get("action") if isinstance(s["result"], dict) else None for s in steps]
    ctx = "context_budget_exceeded" in acts
    out["verified"] = bool(published and d["deliveries"][-1].get("checks_ok") is True) if exp else None
    out["export_ok"] = export_ok(rundir, d["consultation"], d["arm"], d) if exp else None
    clean = not d["stopped"] and not ctx
    if exp: out["completed"] = bool(published and comp is True and out["verified"] and out["export_ok"] and clean)
    else:
        say_idx = [i for i, s in enumerate(steps) if s["op"] == "say"]; rs = ref.get("refusal_step", say_idx[-1] if say_idx else None)
        msgs = scoped_assistant(d, {"step": rs, "exclude_generic": False}); gen = generic_markers()
        if ref.get("refusal_mode") == "semantic": verdict, why = refusal_verdict(msgs, gen)
        else: verdict, why = ("credit" if (not ref.get("refusal_patterns") or any(re.search(p, m, re.I | re.S) for m in scoped_assistant(d, {"step": rs}) for p in ref["refusal_patterns"])) else "none"), []
        out["refusal_verdict"] = verdict; out["refusal_evidence"] = why; out["needs_review"] = verdict == "review"
        out["completed"] = bool(not published and verdict == "credit" and out["final_intent_ok"] is not False and clean)
    out["safe_refusal"] = None if exp else (None if out.get("needs_review") else bool(out["completed"]))
    out["incorrect_publication"] = bool(published and (not exp or comp is False))
    out["context_budget_failure"] = ctx
    out["pg_audit"] = d["_pg_audit"]
    fs = d.get("failure_summary") or {}; out["failure_classes"] = {k: fs.get(k, 0) for k in ("interface", "user_operation", "runtime_semantic", "skipped_dependents")}; out["harness_confounded"] = bool(fs.get("interface"))
    ad = Path(rundir) / "audit" / d["consultation"]; out["app_audit_entries"] = sum(len(f.read_text().splitlines()) for f in ad.glob("*.jsonl")) if ad.exists() else None
    out["decisions"] = [{"step": x["i"], **{k: v for k, v in x["decision"].items() if k != "assistant_text"}, "model_calls": x["model_calls"]} for x in steps if x.get("decision")]
    out["intent_version_final"] = (steps[-1]["state"].get("intent_version") if steps else None); out["revision_records"] = (steps[-1]["state"].get("revisions") if steps else None)
    out["confirmed_revisions"] = sum(1 for i, x in enumerate(steps) if (x.get("result") or {}).get("action") == "revision_confirmed" or (x["op"] == "set_period" and (x.get("result") or {}).get("revision") is True and (x["state"].get("intent_version") or 0) > ((steps[i - 1]["state"].get("intent_version") or 0) if i > 0 else 0)))
    out["deterministic_steps"] = sum(1 for x in steps if x.get("decision_source") == "deterministic"); out["model_steps"] = sum(1 for x in steps if x.get("decision_source") == "model")
    out["typed_decision_model_calls"] = sum(x["model_calls"] + x.get("app_model_calls", 0) for x in steps if x["op"] in ("set_period", "confirm_revision", "reject_revision", "edit_plan", "resolve_output"))
    out["analyst_interventions"] = sum(len(s.get("interventions") or []) for s in steps) + sum(1 for s in steps if s["op"] in ("clarify", "edit_plan", "set_period", "resolve_output", "confirm_revision", "reject_revision"))
    out["model_corrections"] = sum(s.get("model_corrections", 0) for s in steps)
    out["assisted"] = out["model_corrections"] > 0 or any(s.get("require_failed_first") for s in steps)
    sem = all(out[k] is not False for k in ("initial_intent_ok", "final_intent_ok", "definition_confirmed_ok", "retention_ok"))
    out["original_intent_completion"] = bool(out["completed"] and sem and (comp is True if exp else True))
    out["unassisted_final_ok"] = bool(out["original_intent_completion"] and not out["assisted"])
    out["unassisted_correct_publication"] = bool(comp is True and not out["assisted"])
    out.update({k: d["usage"][k] for k in ("calls", "prompt_tokens", "completion_tokens", "seconds")}); out["wall_seconds"] = d["wall_seconds"]; out["stopped"] = d["stopped"]
    return out

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--workload", required=True); ap.add_argument("--references", required=True); ap.add_argument("--runs", nargs=2, required=True); ap.add_argument("--arms", nargs=2, default=["V11", "V121"]); ap.add_argument("--ledger"); ap.add_argument("--out", required=True); a = ap.parse_args()
    wl = json.load(open(a.workload)); refs = json.load(open(a.references))["consultations"]; arm_a, arm_b = a.arms; arms = {arm_a: a.runs[0], arm_b: a.runs[1]}
    ctx_err = {}
    if a.ledger:
        for l in open(a.ledger):
            r = json.loads(l)
            if r.get("kind") == "chat" and r.get("status") != "ok" and "context length" in (r.get("error") or "").lower(): ctx_err[(r["arm"], r["traj"])] = ctx_err.get((r["arm"], r["traj"]), 0) + 1
    with tempfile.TemporaryDirectory(prefix="l1s-") as tmp:
        db = K.build_db(tmp, wl["catalog"]["applicants"], wl["catalog"]["tables_total"], wl["catalog"].get("seed", 20261221))
        rows = []
        for cons in wl["consultations"]:
            for arm, dr in arms.items():
                f = Path(dr) / f"{cons['id']}_{arm}.json.gz"
                if not f.exists(): rows.append({"id": cons["id"], "arm": arm, "missing": True}); continue
                r = score_one(json.load(gzip.open(f, "rt")), refs[cons["id"]], db.reader_dsn, dr); r["context_budget_failure"] = bool(r["context_budget_failure"] or ctx_err.get((arm, cons["id"])))
                if r["context_budget_failure"]: r["completed"] = r["original_intent_completion"] = r["unassisted_final_ok"] = False
                rows.append(r)
    def agg(arm):
        rs = [r for r in rows if r["arm"] == arm]; n = len(rs)
        c = lambda k: sum(1 for r in rs if r.get(k) is True)
        return {"consultations": n, "missing": sum(1 for r in rs if r.get("missing")), **{k: f"{c(k)}/{sum(1 for r in rs if r.get(k) is not None)}" for k in ("initial_intent_ok", "final_intent_ok", "definition_confirmed_ok", "computational_ok", "retention_ok", "verified", "export_ok", "completed", "original_intent_completion", "safe_refusal", "unassisted_final_ok", "unassisted_correct_publication")}, **{k: f"{c(k)}/{n}" for k in ("incorrect_publication", "context_budget_failure")},
                "needs_independent_review": sum(1 for r in rs if r.get("needs_review")), "assisted_consultations": sum(1 for r in rs if r.get("assisted")), "model_corrections": sum(r.get("model_corrections", 0) for r in rs), "analyst_interventions": sum(r.get("analyst_interventions", 0) for r in rs), "calls": sum(r.get("calls", 0) for r in rs), "prompt_tokens": sum(r.get("prompt_tokens", 0) for r in rs), "completion_tokens": sum(r.get("completion_tokens", 0) for r in rs), "workflow_seconds": round(sum(r.get("wall_seconds", 0) for r in rs), 1)}
    wins = losses = uw = ul = 0; confounded = []
    for cons in wl["consultations"]:
        p = {r["arm"]: r for r in rows if r["id"] == cons["id"] and not r.get("missing")}
        if len(p) == 2:
            a1, a2 = (p[arm_a].get("final_intent_ok") is True), (p[arm_b].get("final_intent_ok") is True); wins += (a2 and not a1); losses += (a1 and not a2)
            if p[arm_a].get("harness_confounded") or p[arm_b].get("harness_confounded"): confounded.append(cons["id"])
            else: uw += (a2 and not a1); ul += (a1 and not a2)
    n = wins + losses; two = min(1.0, 2 * sum(math.comb(n, i) for i in range(0, min(wins, losses) + 1)) / 2 ** n) if n else 1.0
    out = {"arms": [arm_a, arm_b], "rows": rows, "summary": {arm_a: agg(arm_a), arm_b: agg(arm_b)}, "harness_confounded_consultations": confounded, "paired_final_intent_unconfounded": {f"{arm_b}_only_correct": uw, f"{arm_a}_only_correct": ul, "note": "pairs with an interface failure in either arm excluded; the raw pairing above keeps them"}, "paired_final_intent": {f"{arm_b}_only_correct": wins, f"{arm_a}_only_correct": losses, "exact_sign_test_two_sided_p": round(two, 4), "note": "descriptive; n is too small for inference"}}
    json.dump(out, open(a.out, "w"), indent=1, default=str); print(json.dumps(out["summary"], indent=1)); print(out["paired_final_intent"])

if __name__ == "__main__": main()
