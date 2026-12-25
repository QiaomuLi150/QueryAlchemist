"""L1a: ONE bounded structured-generation probe with the application's real planning request and a representative-maximum schema (26.7 KB compact, 20-table catalogue).
Requests (all recorded): 1 identity GET, 1 encode-only /tokenize of the same messages, 1 streamed chat completion (max_tokens 3,000). Streaming gives time-to-first-token (= queueing + grammar compilation + prefill).
--dry-run sends nothing. Critical stop on any deviation. Usage: PYTHONPATH=<V11 runtime>:<overlay> QA_TOKENIZER_DIR=... python l1a_probe.py --payload l1a_request.json --dry-run | --dispatch --server-pid N --server-log F --confirm "<owner statement>" --out DIR [--base URL]"""
import argparse, http.client, json, os, re, sys, time, urllib.parse
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import l1_common as K
ident = K.bind_arm("V121", os.environ.get("L1_ARM_PATH", K.ARM_PATHS["V121"]))
from nl2sql.consultant import budget as BG, consultant as C

TTFT_LIMIT_S = 120.0          # the existing L1a time-to-first-token ceiling (L1A_RESULT.md: limit 120 s)
EXIT_PASS, EXIT_STOP, EXIT_INCOMPLETE = 0, 3, 4

def req(base, method, path, payload=None, stream=False):
    u = urllib.parse.urlparse(base); cn = http.client.HTTPConnection(u.hostname, u.port, timeout=180); t0 = time.time()
    cn.request(method, path, None if payload is None else json.dumps(payload), {"Content-Type": "application/json", "Authorization": "Bearer EMPTY"}); r = cn.getresponse()
    if not stream: b = r.read(); return r.status, b, time.time() - t0, None
    first = None; chunks = []; usage = None; finish = None
    while True:
        line = r.readline()
        if not line: break
        line = line.decode().strip()
        if not line.startswith("data:"): continue
        if first is None: first = time.time() - t0
        d = line[5:].strip()
        if d == "[DONE]": break
        j = json.loads(d)
        for ch in j.get("choices", []):
            chunks.append((ch.get("delta") or {}).get("content") or ""); finish = ch.get("finish_reason") or finish
        usage = j.get("usage") or usage
    return r.status, {"content": "".join(chunks), "usage": usage, "finish_reason": finish}, time.time() - t0, first

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--payload", required=True); ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--dispatch", action="store_true"); ap.add_argument("--base", default="http://127.0.0.1:8006")
    ap.add_argument("--server-pid", type=int); ap.add_argument("--server-log"); ap.add_argument("--confirm", default=""); ap.add_argument("--out", default="l1a_evidence"); ap.add_argument("--ttft-limit", type=float, default=TTFT_LIMIT_S); a = ap.parse_args()
    assert BG.status()[0] == "exact", "exact tokenizer required"
    pay = json.load(open(a.payload)); msgs = pay["messages"]; local = BG.count_messages(msgs)[0]; assert pay["max_tokens"] == 3000 and pay["response_format"]["json_schema"]["strict"] is True
    schema_bytes = len(json.dumps(pay["response_format"]["json_schema"]["schema"], separators=(",", ":")))
    print("local exact input tokens", local, "| allowance 13384 | schema bytes", schema_bytes, "| payload sha", K.sha(json.dumps(pay, sort_keys=True))[:16])
    assert local <= 13384
    if a.dry_run: return
    assert a.dispatch and a.confirm and a.server_pid and a.server_log
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True); led = open(out / "l1a_ledger.jsonl", "a"); log = Path(a.server_log)
    def rec(**kw): led.write(json.dumps(kw, default=str) + "\n"); led.flush(); os.fsync(led.fileno())
    alive = lambda: os.path.exists(f"/proc/{a.server_pid}")
    rec(event="START", confirm=a.confirm, identity=ident, server_alive=alive(), local_tokens=local, schema_bytes=schema_bytes, payload_sha256=K.sha(json.dumps(pay, sort_keys=True)))
    seq = [("identity", "GET", "/v1/models", None, False), ("encode_only", "POST", "/tokenize", {"model": pay["model"], "messages": msgs, "add_generation_prompt": True, "chat_template_kwargs": pay["chat_template_kwargs"]}, False),
           ("generation", "POST", "/v1/chat/completions", {**pay, "stream": True, "stream_options": {"include_usage": True}}, True)]
    stopped, generated = None, False
    for kind, m, path, body, stream in seq:
        off = log.stat().st_size; st, res, dt, ttft = req(a.base, m, path, body, stream); time.sleep(1.5)
        lines = [l for l in log.read_bytes()[off:].decode("utf-8", "replace").splitlines() if re.search(r'"(GET|POST) /', l)]
        if not stream:
            try: res = json.loads(res)
            except Exception: res = {"raw": res[:500].decode("utf-8", "replace")}
        row = {"event": "REQUEST", "kind": kind, "path": path, "http_status": st, "seconds": round(dt, 3), "ttft_seconds": None if ttft is None else round(ttft, 3), "response": res if kind != "encode_only" else {k: v for k, v in res.items() if k != "tokens"}, "server_access_lines": len(lines), "server_alive": alive()}
        stop = None
        if kind == "identity" and not (st == 200 and res["data"][0]["id"] == pay["model"] and res["data"][0]["max_model_len"] == 16384): stop = "identity mismatch"
        if kind == "encode_only" and not (st == 200 and res.get("count") == local): stop = f"encode-only mismatch: provider {res.get('count')} vs local {local}"
        if kind == "generation":
            u = res.get("usage") or {}; txt = res.get("content", "")
            try: js = json.loads(txt); parsed = True
            except Exception: js, parsed = None, False
            ok_app = False
            try: C.parse(txt); ok_app = True
            except Exception as e: row["app_parse_error"] = f"{type(e).__name__}: {str(e)[:200]}"
            row.update(prompt_tokens=u.get("prompt_tokens"), completion_tokens=u.get("completion_tokens"), finish_reason=res.get("finish_reason"), json_valid=parsed, application_parser_accepts=ok_app, action=(js or {}).get("action") if isinstance(js, dict) else None, content_head=txt[:300])
            if st != 200 or u.get("prompt_tokens") != local or res.get("finish_reason") != "stop" or not parsed or not ok_app or (u.get("completion_tokens") or 9e9) > 3000: stop = "L1a criteria not met (see row)"
            if ttft is None or ttft > a.ttft_limit: stop = f"time to first token {None if ttft is None else round(ttft, 3)} s exceeds the {a.ttft_limit} s ceiling" if ttft is not None else "no first token observed"
        if len(lines) != 1: stop = stop or f"{len(lines)} server access-log lines for one request"
        if not alive(): stop = stop or "server process gone"
        rec(**row); print(kind, st, round(dt, 2), "s", "ttft", None if ttft is None else round(ttft, 2), {k: row.get(k) for k in ("prompt_tokens", "completion_tokens", "finish_reason", "action", "json_valid", "application_parser_accepts")} if kind == "generation" else "")
        if stop: rec(event="STOP", reason=stop); print("STOP:", stop); stopped = stop; break
        if kind == "generation": generated = True
    rec(event="END", server_alive=alive())
    status = "STOP" if stopped else ("PASS" if generated and alive() else "INCOMPLETE")      # H-1: fail closed: only a completed, criteria-meeting probe is a PASS
    json.dump({"status": status, "stop_reason": stopped, "ttft_limit_s": a.ttft_limit, "server_alive": alive()}, open(out / "PROBE_RESULT.json", "w"), indent=1)
    print("PROBE_RESULT:", status)
    sys.exit({"PASS": EXIT_PASS, "STOP": EXIT_STOP}.get(status, EXIT_INCOMPLETE))
if __name__ == "__main__": main()
