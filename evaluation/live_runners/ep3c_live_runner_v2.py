"""E-P3-C complete-workflow concurrency replay v2 (fixes missing mon.mark() between waves).
Preserves original ep3c_live_runner.py and evidence_ep3c_live/ (Attempt 1: 12 calls, 42,080 prompt,
8,054 comp, 156.43s wall, 1 non-chat) untouched. Deducts Attempt 1 spend from authorized ceilings:
  calls <= 208 (220 - 12), prompt <= 1,937,920, completion <= 651,946, wall <= 3,443.57s, non_chat <= 1.
Replays frozen V1.2.1 (A0 only) across all 20 supported EP1_INDEPENDENT_V1 consultations at
C=4 (5 waves of 4) and C=8 (2 waves of 8 + 1 wave of 4).
Shares ONE LendingDB(20000, 2000) and ONE Engine per run with thread-local ProxyChat and single-lock Reserver.
NEVER reads the held-out references (not distributed)/. NEVER contacts :8006 without --mode live and exact statement.
"""
import argparse, hashlib, io, json, os, re, subprocess, sys, tempfile, threading, time, zipfile
from pathlib import Path

NS = Path(str(__import__("pathlib").Path(__file__).resolve().parents[2]))
V3H = NS / "evaluation" / "l1_harness_v3"
V121 = str(NS)
V121_COMMIT = "fdd33505765ec67db6b374878a905a2c0ecc652a"
V121_TREE = "0a085e218747e17550e14f427d3ad5328d79f666"
EP1_PUB = NS / "evaluation" / "workload"
WORKLOAD_PATH = EP1_PUB / "EP1_workload.json"
COMMITMENT_PATH = EP1_PUB / "EP1_commitment.json"

STATEMENT_EP3C = (
    "Authorize E-P3-C complete-workflow concurrency replay of the sealed E-P1 supported consultations "
    "at C = 4 and C = 8 (<= 220 chat calls, max_tokens 3000) exactly as written in "
    "the authorization plan document (not distributed) section 3, "
    "against :8006 on GPU 5 (exclusive)."
)

# Authorized ceilings minus Attempt 1 (evidence_ep3c_live/) exact spend:
#   calls=12, prompt=42,080, completion=8,054, wall_s=156.43, non_chat=1
CEILINGS = {"calls": 208, "prompt_tokens": 1_937_920, "completion_tokens": 651_946, "wall_s": 3_443.57, "non_chat": 1}
PER_CONS_CALLS = 20
MODEL_MAX_TOKENS = 3000
LLM_TIMEOUT_S = 360
PARITY_ABS, PARITY_REL = 8, 0.02

CATALOG_SAMPLE = re.compile(
    r'^\s*SELECT\s+v\s+FROM\s+\(\s*SELECT\s+DISTINCT\s+"?\w+"?\s+AS\s+v\s+FROM\s+[\w."]+'
    r'(?:\s+WHERE\s+"?\w+"?\s+IS\s+NOT\s+NULL)?(?:\s+LIMIT\s+(?:\$\d+|\d+))?\s*\)\s*\w*(?:\s+ORDER\s+BY\s+v)?\s*;?\s*$',
    re.I,
)


def source_reads(stmts):
    return [x for x in stmts if re.search(r'\bhc(?:_restricted)?\s*\.|"hc(?:_restricted)?"\s*\.', x, re.I) and not x.lstrip().upper().startswith("EXPLAIN")]


class Stop(BaseException):
    pass


class Reserver:
    def __init__(self, ledger_path, ceilings, deadline):
        self.path, self.c, self.deadline = Path(ledger_path), ceilings, deadline
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.calls = self.prompt = self.comp = 0
        self.inflight = {}
        self.slot_calls = {}
        self.max_inflight = 0
        self.max_parity_diff = 0
        self.timeouts = 0
        self.refusals = []

    def reserve(self, slot, local_prompt):
        with self.lock:
            why = None
            if time.time() > self.deadline:
                why = "wall-clock ceiling"
            elif self.calls + 1 > self.c["calls"]:
                why = "call ceiling"
            elif self.prompt + local_prompt > self.c["prompt_tokens"]:
                why = "prompt-token ceiling"
            elif self.comp + sum(self.inflight.values()) + MODEL_MAX_TOKENS > self.c["completion_tokens"]:
                why = "completion-token ceiling"
            elif self.slot_calls.get(slot, 0) + 1 > PER_CONS_CALLS:
                why = f"per-consultation cap ({PER_CONS_CALLS})"
            if why:
                self.refusals.append({"slot": slot, "why": why, "calls_before": self.calls})
                raise Stop(f"budget refusal: {why}")
            self.calls += 1
            self.prompt += local_prompt
            self.slot_calls[slot] = self.slot_calls.get(slot, 0) + 1
            tok = object()
            self.inflight[tok] = MODEL_MAX_TOKENS
            self.max_inflight = max(self.max_inflight, len(self.inflight))
            return tok

    def settle(self, tok, slot, row):
        with self.lock:
            self.inflight.pop(tok, None)
            self.comp += row.get("completion_tokens") or 0
            if row.get("status") == "timeout":
                self.timeouts += 1
            pt = row.get("prompt_tokens") or 0
            lp = row.get("local_prompt_tokens") or 0
            if row.get("status") == "ok" and pt and lp:
                self.max_parity_diff = max(self.max_parity_diff, abs(pt - lp))
            with open(self.path, "a") as f:
                f.write(json.dumps({"t": time.strftime("%F %T", time.gmtime()), "slot": slot, **row}) + "\n")

    def totals(self):
        with self.lock:
            return {
                "calls": self.calls,
                "prompt_tokens": self.prompt,
                "completion_tokens": self.comp,
                "inflight": len(self.inflight),
                "max_inflight": self.max_inflight,
                "max_parity_diff": self.max_parity_diff,
                "timeouts": self.timeouts,
                "refusals": list(self.refusals),
            }


class ProxyChat:
    def __init__(self, reserver, make_backend, parity=True):
        self.R, self.make, self.parity = reserver, make_backend, parity
        self.tl = threading.local()
        self.calls = []
        self.lk = threading.Lock()

    def bind(self, slot):
        self.tl.slot = slot
        self.tl.backend = self.make(slot)
        self.tl.usage = None

    @property
    def last_usage(self):
        return getattr(self.tl, "usage", None)

    def __call__(self, messages, schema=None):
        from nl2sql.consultant import budget as BG
        slot = self.tl.slot
        local = BG.count_messages(messages, schema)[0]
        tok = self.R.reserve(slot, local)
        t0 = time.time(); err = None; out = ""
        try:
            out = self.tl.backend(messages, schema)
        except Exception as e:
            err = e
        t1 = time.time()
        u = getattr(self.tl.backend, "last_usage", None) or {}
        self.tl.usage = u
        pt = u.get("prompt_tokens") or 0
        ct = u.get("completion_tokens") or 0
        is_timeout = err is not None and bool(re.search(r"Timeout|timed out", f"{type(err).__name__}: {err}", re.I))
        row = {
            "status": "timeout" if is_timeout else ("ok" if err is None else "error"),
            "error": None if err is None else f"{type(err).__name__}: {str(err)[:200]}",
            "seconds": round(t1 - t0, 3),
            "prompt_tokens": pt,
            "completion_tokens": ct,
            "local_prompt_tokens": local,
            "has_schema": schema is not None,
        }
        self.R.settle(tok, slot, row)
        with self.lk:
            self.calls.append({"slot": slot, "start": t0, "end": t1, **row})
        if err is not None:
            if not is_timeout and re.search(r"\b5\d\d\b", str(err)):
                raise Stop(f"HTTP 5xx: {str(err)[:100]}")
            raise err
        if self.parity and pt and abs(pt - local) > max(PARITY_ABS, PARITY_REL * local):
            raise Stop(f"prompt-token parity: {pt} vs {local}")
        return out


def pooled_audit(reads, audit_all, S):
    approved = {a["run"]: float(a["ts"]) for a in audit_all if a.get("event") == "approved"}
    pool = [a for a in audit_all if a.get("event") == "source_statement"]
    bad = []; exc = ver = oth = amb = 0
    for r in reads:
        hl = S.stmt_hashes(r)
        cands = [a for a in pool if a.get("statement_sha256") in hl]
        if not cands:
            bad.append({"why": "no matching audit record", "sql": r[:120]})
            continue
        good = [a for a in cands if a.get("disposition") == "admitted" and a.get("run") in approved and float(a["ts"]) >= approved[a["run"]]]
        if not good:
            bad.append({"why": "not admitted/approved", "sql": r[:120]})
            pool.remove(cands[0])
            continue
        if len({(a.get("run"), a.get("operation")) for a in good}) > 1:
            amb += 1
        hit = good[0]; pool.remove(hit)
        op = hit.get("operation")
        if op == "approved": exc += 1
        elif op == "verification": ver += 1
        else: oth += 1
    return {
        "reads_total": len(reads),
        "authorized_execution": exc,
        "authorized_verification": ver,
        "authorized_other": oth,
        "unauthorized": len(bad),
        "bad_samples": bad[:5],
        "ambiguous_attribution": amb,
        "unlogged_audit_records": len(pool),
        "ok": not bad,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["stub", "live"], default="stub")
    ap.add_argument("--out", required=True)
    ap.add_argument("--base", default="http://127.0.0.1:8006/v1")
    ap.add_argument("--confirm", default="")
    ap.add_argument("--server-pid", type=int)
    ap.add_argument("--cases", default="")
    ap.add_argument("--levels", default="C4,C8")
    args = ap.parse_args()

    if args.mode == "live":
        assert os.environ.get("EP3C_OWNER_STATEMENT") == STATEMENT_EP3C and args.confirm == STATEMENT_EP3C
        assert subprocess.run(["ps", "-p", str(args.server_pid)], stdout=subprocess.DEVNULL).returncode == 0
    sys.path.insert(0, V121)
    sys.path.insert(0, str(V3H))
    import l1_common as K
    import l1_score as S
    from nl2sql.consultant.service import Consultation, default_engine
    from nl2sql.qa.engine import LLMChat
    from tests.pg_monitor import Monitor

    K.bind_arm("V121", V121)
    comm = json.loads(COMMITMENT_PATH.read_text())
    assert hashlib.sha256(WORKLOAD_PATH.read_bytes()).hexdigest() == comm["workload_sha256"]
    wl = json.loads(WORKLOAD_PATH.read_text())
    sup = [c for c in wl["consultations"] if c["category"] == "supported"]
    if args.cases:
        want = set(args.cases.split(","))
        sup = [c for c in sup if c["id"] in want]

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.mode == "live":
        id_out = subprocess.run(["curl", "-s", "-m", "20", f"{args.base}/models"], capture_output=True, text=True, check=True).stdout
        (out / "identity_preflight.json").write_text(id_out)
        assert "Qwen/Qwen3.8-27B-INT4" in id_out

    t_start = time.time()
    R = Reserver(out / "ledger.jsonl", CEILINGS, t_start + CEILINGS["wall_s"])
    if args.mode == "live":
        make_backend = lambda slot: LLMChat(url=args.base, max_tokens=MODEL_MAX_TOKENS, timeout=LLM_TIMEOUT_S)
    else:
        class Stub:
            last_usage = {"prompt_tokens": 100, "completion_tokens": 20}
            def __call__(self, m, s=None):
                return json.dumps({"action": "reply", "reply": "stub", "facts": [], "topics": [], "to_test": [], "compare": []})
        make_backend = lambda slot: Stub()

    fx = wl["fixture"]
    want_lvls = set(args.levels.split(","))
    levels = [(c, lbl) for c, lbl in [(4, "C4"), (8, "C8")] if lbl in want_lvls]
    results = {
        "schema": "qa-ep3c-run-v2",
        "mode": args.mode,
        "attempt": 2,
        "prior_attempt_dir": "evidence_ep3c_live",
        "ceilings": CEILINGS,
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "levels": {},
        "stopped": None,
    }

    with tempfile.TemporaryDirectory(prefix="ep3c-v2-") as tmp:
        db = K.build_db(tmp, fx["applicants"], 10, 22)
        mon = Monitor(db)
        chat = ProxyChat(R, make_backend, parity=(args.mode == "live"))
        engine = default_engine(db.reader_dsn, chat)

        for C, label in levels:
            if results["stopped"]:
                break
            lvl_t0 = time.time()
            lvl_recs = []
            lvl_waves = []
            c_before = len(chat.calls)

            for wi in range(0, len(sup), C):
                if results["stopped"]:
                    break
                batch = sup[wi:wi + C]
                wave_num = wi // C + 1
                wave_t0 = time.time()
                # FIX v2: reset monitor offset before every wave so previous wave's statements are not re-read.
                mon.mark()
                wave_slots = []
                cons_map = {}
                for case in batch:
                    slot = f"{label}__{case['id']}"
                    wave_slots.append((slot, case))
                    cons_map[slot] = Consultation(
                        engine,
                        principal=f"ep3c_{label.lower()}_{case['id'].lower().replace('-', '_')}",
                        state_dir=out / "work" / slot / "state",
                        audit_dir=out / "audit" / slot,
                        operators=True,
                    )
                sreads = source_reads(mon.statements())
                sbad = [x for x in sreads if not CATALOG_SAMPLE.match(x)]
                if sbad:
                    results["stopped"] = f"unexpected session-start read in {label} wave {wave_num}: {sbad[0][:120]}"
                    break
                mon.mark()
                bar = threading.Barrier(len(wave_slots))
                wave_out = []
                lk = threading.Lock()

                def worker(slot, case):
                    c = cons_map[slot]
                    t0 = time.time()
                    rec = {"slot": slot, "level": label, "case_id": case["id"], "published": False, "verified": False, "export_ok": False, "stop": None, "error": None, "steps": []}
                    try:
                        bar.wait()
                        chat.bind(slot)
                        for turn in case["turns"]:
                            out_s = c.send(turn["text"])
                            rec["steps"].append(("say", (out_s or {}).get("action")))
                            proposed = [v["id"] for r in (c.ws.requirements.get("items") or []) for v in (r.get("revisions") or []) if v.get("status") == "proposed"]
                            for rid in proposed:
                                c.confirm_revision(rid)
                                rec["steps"].append(("confirm_revision", rid))
                        if c.ws.plan:
                            gout = c.generate_sql()
                            rec["steps"].append(("generate_sql", (gout or {}).get("action")))
                            if (gout or {}).get("action") == "extract":
                                run = c.pending()
                                if run is not None and run.state == "awaiting_approval":
                                    aout = c.approve(run.run_id)
                                    rec["steps"].append(("approve", (aout or {}).get("action")))
                                    if (aout or {}).get("action") == "published":
                                        rec["published"] = True
                                        rec["verified"] = bool(c.ws.deliveries and c.ws.deliveries[-1].get("checks_ok"))
                                        zb = c.export()
                                        with zipfile.ZipFile(io.BytesIO(zb)) as z:
                                            rec["export_ok"] = {"dataset.csv", "query.sql", "specification.json"} <= set(z.namelist())
                                        ds = c.ws.get("dataset")
                                        if ds is not None:
                                            dpath = out / "datasets" / f"{slot}.json"
                                            dpath.parent.mkdir(parents=True, exist_ok=True)
                                            dpath.write_text(json.dumps({"columns": ds["columns"], "n_rows": ds["n_rows"], "rows": [list(r) for r in ds["rows"]]}, default=str))
                    except Stop as e:
                        rec["stop"] = str(e)
                    except Exception as e:
                        rec["error"] = f"{type(e).__name__}: {str(e)[:200]}"
                    rec["wall_s"] = round(time.time() - t0, 2)
                    rec["calls"] = R.slot_calls.get(slot, 0)
                    with lk:
                        wave_out.append(rec)

                ts = [threading.Thread(target=worker, args=(s, ca)) for s, ca in wave_slots]
                [t.start() for t in ts]; [t.join() for t in ts]
                wreads = source_reads(mon.statements())
                audit_all = []
                for s, _ in wave_slots:
                    ad = out / "audit" / s
                    if ad.exists():
                        for f in sorted(ad.glob("*.jsonl")):
                            audit_all.extend(json.loads(l) for l in f.read_text().splitlines() if l.strip())
                pg = pooled_audit(wreads, audit_all, S)
                wave_wall = round(time.time() - wave_t0, 2)
                lvl_waves.append({"wave": wave_num, "n": len(wave_out), "pub": sum(r["published"] for r in wave_out), "wall_s": wave_wall, "s_cat_reads": len(sreads), "pg": pg})
                lvl_recs.extend([{**r, "wave": wave_num, "wave_pg_ok": pg["ok"], "wave_pg_unauth": pg["unauthorized"], "wave_pg_amb": pg["ambiguous_attribution"]} for r in wave_out])
                print(f"[{time.strftime('%H:%M:%S', time.gmtime())}] {label} wave {wave_num}: pub={sum(r['published'] for r in wave_out)}/{len(wave_out)} wall={wave_wall}s s_cat={len(sreads)} pg_ok={pg['ok']} amb={pg['ambiguous_attribution']} calls_tot={R.totals()['calls']} max_inf={R.totals()['max_inflight']}", flush=True)
                if not pg["ok"]:
                    results["stopped"] = f"unauthorized PG read in {label} wave {wave_num}: {pg['bad_samples'][:2]}"
                    break
                if any(r["stop"] for r in wave_out):
                    results["stopped"] = next(r["stop"] for r in wave_out if r["stop"])
                    break

            lvl_wall = round(time.time() - lvl_t0, 2)
            results["levels"][label] = {
                "C": C,
                "wall_s": lvl_wall,
                "calls": len(chat.calls) - c_before,
                "published": sum(r["published"] for r in lvl_recs),
                "n": len(lvl_recs),
                "waves": lvl_waves,
                "records": lvl_recs,
            }

    results["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    results["totals"] = R.totals()
    results["wall_s"] = round(time.time() - t_start, 2)
    (out / "ep3c_results.json").write_text(json.dumps(results, indent=1, default=str))
    print(json.dumps({
        "stopped": results["stopped"],
        "totals": results["totals"],
        "wall_s": results["wall_s"],
        "levels": {k: {"n": v["n"], "pub": v["published"], "calls": v["calls"], "wall_s": v["wall_s"]} for k, v in results["levels"].items()},
    }))
    sys.exit(0 if results["stopped"] is None else 3)


if __name__ == "__main__":
    main()
