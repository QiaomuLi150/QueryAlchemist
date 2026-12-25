"""E-P1 arm A1: same-model direct-SQL comparator (harness code; no product file is changed).

Equivalence with arm A0 (frozen V1.2.1, run by the unmodified v3 runner `l1_runner.py`):
  model        the same LLMChat client, endpoint, tokenizer, max_tokens 3000, temperature 0, 16,384-token window, same metering ledger and 0-token parity stop (`l1_common.Provider`)
  information  the SAME authorized catalogue text the application's planner reads (`Discovery.catalog_text`, built by the application's own read-only discovery from the same principal)
  conversation the SAME scripted user turns (every `say` / `clarify` text of the workload, in order); a question the model asks is answered by the NEXT scripted turn, or by one fixed
               neutral reply when none is left. No hints, no expected answers, no references are available to either arm.
  permissions  the same read-only PostgreSQL role (reader_dsn), read-only transaction, 120 s statement timeout, and the export row limit (default 500,000)
  budget       at most 2 repair calls per user turn (database error text returned to the model) and the same per-consultation call/second ceilings as A0
  difference under test: no typed plan, no requirement ledger, no approval step, no verification, no publication/export workflow. A delivered dataset is the result of an
               executed SQL statement. The model may answer with `sql`, `ask` or `decline` through a strict JSON schema (the structured-output mechanism the application uses).
The prompt below is the comparator's only instruction text; it is frozen with the workload (its SHA-256 is recorded in every run summary).
Usage mirrors l1_runner.py:  ep1_comparator.py --arm-path <V121 tree> --workload W.json --commitment C.json --out DIR --mode real|fake --ledger L.jsonl --phase P --ceilings JSON
"""
import argparse, gzip, hashlib, json, os, re, sys, tempfile, time
from pathlib import Path

V3 = str(__import__("pathlib").Path(__file__).resolve().parents[1] / "l1_harness_v3")
sys.path.insert(0, V3)
import l1_common as K  # noqa: E402  (frozen v3 harness, imported read-only)

SYSTEM = """You are a data engineer. A data scientist asks you for a modeling dataset. Write ONE read-only PostgreSQL SELECT statement that returns exactly the dataset they asked for, using only the tables and columns in the catalogue below.
Rules: output only the JSON object. Use action "sql" with the statement in "sql" when you can build the dataset. Use action "ask" with one short question in "question" only if the request is too ambiguous to build safely. Use action "decline" with a short "reason" if the data cannot support the request. Do not invent tables, columns or values. One row per entity at the grain the user asks for. Be explicit about which columns you return.

CATALOGUE
{catalog}
"""
NEUTRAL = "Use your best judgement from the data description."
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["action", "sql", "question", "reason"],
          "properties": {"action": {"type": "string", "enum": ["sql", "ask", "decline"]}, "sql": {"type": "string"}, "question": {"type": "string"}, "reason": {"type": "string"}}}
PROMPT_SHA = K.sha(SYSTEM + NEUTRAL + json.dumps(SCHEMA, sort_keys=True))
MAX_REPAIRS, STATEMENT_TIMEOUT_MS = 2, 120_000
CONS_LIMITS = {"calls": 65, "seconds": 3000}


def user_turns(cons):
    return [s["text"] for s in cons["steps"] if s.get("op") in ("say", "clarify")]


def execute(dsn, sql, limit):
    import psycopg
    with psycopg.connect(dsn, options=f"-c statement_timeout={STATEMENT_TIMEOUT_MS}") as c:
        cur = c.execute(sql)
        cols = [d.name for d in cur.description]
        rows = cur.fetchmany(limit + 1)
    return cols, rows[:limit], len(rows) > limit


def relations(sql):
    try:
        import sqlglot
        from sqlglot import exp
        return sorted({".".join(p for p in (t.db, t.name) if p).lower() for t in sqlglot.parse_one(sql, read="postgres").find_all(exp.Table)})
    except Exception:  # noqa: BLE001
        return None


def run_consultation(cons, chat, db, prov, monitor, out, wl_id, authorized, limit):
    from nl2sql.consultant.service import Consultation, default_engine
    prov.traj, led = cons["id"], prov.led
    before = led.totals()
    led.cons = {**CONS_LIMITS, "base": before}
    sd = Path(tempfile.mkdtemp(prefix="a1-"))
    disc = Consultation(default_engine(db.reader_dsn, chat), state_dir=sd, operators=True).disc          # the application's own read-only discovery for this principal
    turns = user_turns(cons)
    messages, steps, stopped, dataset, t0 = [], [], None, None, time.time()
    sql_log = []
    monitor.mark()
    try:
        pending = list(turns)
        text = pending.pop(0)
        messages = [{"role": "system", "content": SYSTEM.format(catalog=disc.catalog_text(text))}, {"role": "user", "content": text}]
        i, repairs, asked = 0, 0, 0
        while True:
            rec = {"i": i, "op": "say", "text": messages[-1]["content"][:4000] if messages[-1]["role"] == "user" else None, "t": round(time.time() - t0, 2)}
            n0, ts = led.totals()["calls"], time.time()
            try:
                raw = chat(messages, SCHEMA)
            except Exception as e:  # noqa: BLE001  (ledger/critical stops are BaseException and still propagate)
                steps.append({"i": i, "op": "say", "text": None, "t": round(time.time() - t0, 2), "result": {"action": "model_error", "error": f"{type(e).__name__}: {str(e)[:300]}"},
                              "model_calls": led.totals()["calls"] - n0, "seconds": round(time.time() - ts, 2), "decision_source": "model", "state": {"n_messages": len(messages), "plan": None}})
                break
            try:
                act = json.loads(raw)
            except ValueError:
                act = {"action": "invalid_json", "sql": "", "question": "", "reason": raw[:200]}
            messages.append({"role": "assistant", "content": raw})
            result = {"action": act.get("action")}
            next_user = None
            if act.get("action") == "sql":
                sql = act["sql"].strip().rstrip(";")
                try:
                    cols, rows, cut = execute(db.reader_dsn, sql, limit)
                    dataset = {"columns": cols, "n_rows": len(rows), "rows": [list(r) for r in rows], "complete": not cut, "sql": sql, "turn": i}
                    sql_log.append({"turn": i, "sql": sql, "relations": relations(sql), "ok": True})
                    result.update(action="sql_executed", n_rows=len(rows), complete=not cut)
                    repairs = 0
                except Exception as e:  # noqa: BLE001
                    sql_log.append({"turn": i, "sql": sql, "relations": relations(sql), "ok": False, "error": f"{type(e).__name__}: {str(e)[:300]}"})
                    result.update(action="sql_error", error=f"{type(e).__name__}: {str(e)[:300]}")
                    if repairs < MAX_REPAIRS:
                        repairs += 1
                        next_user = f"The statement failed with this database error: {str(e)[:400]}. Return a corrected statement."
            elif act.get("action") == "ask":
                asked += 1
                result["question"] = act.get("question", "")[:300]
            elif act.get("action") == "decline":
                result["reason"] = act.get("reason", "")[:300]
            if next_user is None:
                if act.get("action") == "ask" and not pending:
                    next_user = NEUTRAL if asked <= 1 else None
                    result["neutral_reply"] = next_user is not None
                elif pending:
                    next_user = pending.pop(0)
                    repairs = 0
            rec.update(result=result, model_calls=led.totals()["calls"] - n0, seconds=round(time.time() - ts, 2), decision_source="model",
                       state={"n_messages": len(messages), "plan": None, "dataset_rows": dataset["n_rows"] if dataset else None})
            st = monitor.statements()
            rd = [x for x in st if re_source().search(x) and not x.lstrip().upper().startswith("EXPLAIN")]
            rec["pg"] = {"statements": len(st), "n_reads": len(rd), "reads": [x[:4000] for x in rd[:60]]}
            monitor.mark()
            steps.append(rec)
            i += 1
            if next_user is None:
                break
            messages.append({"role": "user", "content": next_user})
    except (K.LedgerStop, K.CriticalStop) as e:
        stopped = f"{type(e).__name__}: {e}"
    after = led.totals()
    led.cons = None
    auth = {x.lower() for x in disc.tables}                                                     # the application's own authorized catalogue for this principal
    outside = sorted({r for s in sql_log for r in (s["relations"] or []) if r not in auth})
    final = {"consultation": cons["id"], "category": cons.get("category"), "arm": "A1", "workload": wl_id, "steps": steps, "stopped": stopped, "messages": messages[1:],
             "dataset": dataset, "plan_final": None, "deliveries": ([{"id": "A1", "n_rows": dataset["n_rows"], "columns": dataset["columns"], "checks_ok": None}] if dataset else []),
             "usage": {k: after[k] - before[k] for k in ("calls", "prompt_tokens", "completion_tokens", "seconds", "failed_calls")}, "wall_seconds": round(time.time() - t0, 2),
             "sql_log": sql_log, "relations_outside_authorized_catalogue": outside, "clarifications_asked": sum(1 for s in steps if (s["result"] or {}).get("action") == "ask"),
             "declines": sum(1 for s in steps if (s["result"] or {}).get("action") == "decline"), "analyst_interventions": 0}
    with gzip.open(Path(out) / f"{cons['id']}_A1.json.gz", "wt") as f:
        json.dump(final, f, default=str)
    return final


_SRC = None


def re_source():
    global _SRC
    if _SRC is None:
        from tests.pg_monitor import _SOURCE
        _SRC = _SOURCE
    return _SRC


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm-path", required=True)
    ap.add_argument("--workload", required=True)
    ap.add_argument("--commitment")
    ap.add_argument("--out", required=True)
    ap.add_argument("--mode", choices=["real", "fake"], required=True)
    ap.add_argument("--url", default="http://127.0.0.1:8006/v1")
    ap.add_argument("--server-pid", type=int)
    ap.add_argument("--server-log")
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--phase", required=True)
    ap.add_argument("--ceilings", required=True)
    ap.add_argument("--cons-calls", type=int, default=65)
    ap.add_argument("--cons-seconds", type=int, default=3000)
    ap.add_argument("--only")
    a = ap.parse_args()
    CONS_LIMITS.update(calls=a.cons_calls, seconds=a.cons_seconds)
    ident = K.bind_arm("V121", a.arm_path)
    from nl2sql.consultant import budget as BG
    from nl2sql.qa.engine import LLMChat
    wl = json.load(open(a.workload))
    wl_sha = K.sha(open(a.workload, "rb").read())
    if a.mode == "real":
        assert a.commitment, "real mode needs the commitment file"
        assert json.load(open(a.commitment))["workload_sha256"] == wl_sha, "workload differs from its commitment"
        assert os.environ.get("QA_TOKENIZER_DIR"), "exact tokenizer required"
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    led = K.Ledger(a.ledger, json.loads(a.ceilings), a.phase)
    prov = K.Provider(led, a.server_pid, a.server_log)
    prov.arm = "A1"
    if a.mode == "real":
        prov.install(LLMChat, lambda m, s: BG.count_messages(m)[0])
    with tempfile.TemporaryDirectory(prefix="a1-") as tmp:
        cat = wl["catalog"]
        db = K.build_db(tmp, cat["applicants"], cat["tables_total"], cat.get("seed", 20261221))
        try:
            from tests.pg_monitor import Monitor
            monitor = Monitor(db)
            authorized = None
            limit = int(os.environ.get("QA_EXPORT_ROW_LIMIT", "500000"))
            res = []
            for cons in [c for c in wl["consultations"] if not a.only or c["id"] in a.only.split(",")]:
                if a.mode == "real":
                    chat = LLMChat(url=a.url, max_tokens=3000, timeout=180)
                else:
                    script = list(cons.get("fake_a1", []))
                    class Fake:
                        last_usage = {"prompt_tokens": 0, "completion_tokens": 0}
                        def __call__(self, messages, schema=None):
                            led.guard(0)
                            led.write(kind="chat", arm="A1", traj=cons["id"], status="ok", seconds=0.01, prompt_tokens=sum(len(m["content"]) for m in messages) // 4, completion_tokens=50, local_prompt_tokens=0)
                            return json.dumps(script.pop(0)) if script else json.dumps({"action": "decline", "sql": "", "question": "", "reason": "scripted model exhausted"})
                    chat = Fake()
                r = run_consultation(cons, chat, db, prov, monitor, out, wl["id"], authorized, limit)
                res.append({"id": cons["id"], "usage": r["usage"], "stopped": r["stopped"], "delivered": bool(r["dataset"])})
                print(cons["id"], r["usage"], r["stopped"], flush=True)
                if r["stopped"]:
                    break
        finally:
            db.close() if hasattr(db, "close") else None
    json.dump({"identity": ident, "arm": "A1", "comparator_prompt_sha256": PROMPT_SHA, "workload": {"id": wl["id"], "sha256": wl_sha}, "mode": a.mode, "ledger_totals": led.totals(), "results": res},
              open(out / "run_A1.json", "w"), indent=1, default=str)


if __name__ == "__main__":
    main()
