"""L2-A v2: provider-only serving benchmark with representative payload replay (generation ceiling = the application's own max_tokens 3000; the v1 cap of 256/512 truncated valid planning outputs) (real-size structured planning requests, ~8.9k exact tokens, 26.8 KB strict schema).
NEVER contacts a provider unless run with --live AND the owner's exact statement (env L2_OWNER_STATEMENT and --confirm). Offline use: a local stub server (tests).
Provider-only: this measures the model server for these request shapes; it is not application throughput."""
import argparse, gzip, hashlib, http.client, json, os, queue, sys, threading, time
from pathlib import Path
from urllib.parse import urlparse
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import l2_common as L                                          # noqa: E402

CONCURRENCY = (1, 2, 4, 8)


def load_corpus(d, verify_tokens=False):
    d = Path(d); man = json.load(open(d / "request_shape_manifest.json")); raw = (d / "corpus.jsonl.gz").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == man["corpus_sha256"], "corpus does not match its manifest"
    entries = [json.loads(l) for l in gzip.decompress(raw).decode().splitlines()]
    assert len(entries) == man["total_requests"] == 42
    for e, m in zip(entries, man["entries"]):
        assert hashlib.sha256(json.dumps(e["body"], sort_keys=True).encode()).hexdigest() == m["sha256"] == e["sha256"], f"payload {e['id']} altered"
    for e in entries: assert e["input_tokens"] + L.MODEL_MAX_TOKENS <= L.WINDOW, f"{e['id']}: {e['input_tokens']} input + {L.MODEL_MAX_TOKENS} generation tokens exceed the {L.WINDOW}-token window"
    if verify_tokens:
        from nl2sql.consultant import budget as BG
        for e in entries: assert BG.count_messages(e["body"]["messages"])[0] == e["input_tokens"], f"{e['id']}: exact token count differs from the manifest"
    return man, entries


def send(base, entry, timeout=L.TIMEOUT_S):
    """One streamed chat completion; every timestamp is time.time() so cells and server-log windows share one clock."""
    u = urlparse(base); rec = {"id": entry["id"], "shape": entry["shape"], "concurrency": entry["concurrency"], "submit": time.time(), "first_token": None, "end": None, "status": None, "error": None, "finish_reason": None,
                               "prompt_tokens": None, "completion_tokens": None, "content": "", "local_prompt_tokens": entry["input_tokens"]}
    body = {**entry["body"], "max_tokens": L.MODEL_MAX_TOKENS, "stream": True, "stream_options": {"include_usage": True}}      # v2: both shapes generate under the application's real ceiling; the corpus file is unchanged
    rec["max_tokens_sent"] = L.MODEL_MAX_TOKENS
    try:
        cn = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout); cn.request("POST", u.path.rstrip("/") + "/chat/completions", json.dumps(body), {"Content-Type": "application/json", "Authorization": "Bearer EMPTY"})
        r = cn.getresponse(); rec["status"] = r.status
        if r.status != 200: rec["error"] = f"HTTP {r.status}"; rec["error_body"] = r.read()[:400].decode("utf-8", "replace"); rec["end"] = time.time(); return rec
        buf = b""
        while True:
            chunk = r.read1(65536) if hasattr(r, "read1") else r.read(1)
            if not chunk: break
            buf += chunk
            while b"\n\n" in buf:
                ev, buf = buf.split(b"\n\n", 1); line = ev.decode().strip()
                if not line.startswith("data:") or line.endswith("[DONE]"): continue
                o = json.loads(line[5:])
                if o.get("usage"): rec["prompt_tokens"], rec["completion_tokens"] = o["usage"].get("prompt_tokens"), o["usage"].get("completion_tokens")
                for ch in o.get("choices", []):
                    c = (ch.get("delta") or {}).get("content")
                    if c:
                        rec["content"] += c
                        if rec["first_token"] is None: rec["first_token"] = time.time()
                    rec["finish_reason"] = ch.get("finish_reason") or rec["finish_reason"]
    except Exception as e:  # noqa: BLE001
        rec["error"] = f"{type(e).__name__}: {str(e)[:120]}"
    rec["end"] = time.time(); return rec


def classify(rec, entry):
    """Exactly one class per request. `ok` is a successfully COMPLETED provider response (HTTP 200, finish `stop`, exact-token parity and, for the structured shape, a parsable JSON action). A response cut
    off by the generation ceiling (`length`) is `truncated`, never ok. HTTP and transport failures, context-budget refusals, truncation, invalid structured output, other finish reasons and parity are separate classes."""
    if rec["status"] != 200 or rec["error"]:
        k = L.classify_error(rec["status"], (rec.get("error_body") or "") + " " + (rec["error"] or "")); return k, rec["error"] or f"HTTP {rec['status']}"
    if rec["finish_reason"] == "length": return "truncated", f"finish_reason length at {rec['completion_tokens']} completion tokens (ceiling {rec.get('max_tokens_sent')})"
    if rec["finish_reason"] != "stop": return "other_finish", rec["finish_reason"]
    if rec["prompt_tokens"] is None or abs(rec["prompt_tokens"] - rec["local_prompt_tokens"]) > max(L.PARITY_ABS, L.PARITY_REL * rec["local_prompt_tokens"]): return "parity", f"{rec['prompt_tokens']} vs {rec['local_prompt_tokens']}"
    if entry["shape"] == "schema":
        try:
            o = json.loads(rec["content"]); ok = isinstance(o, dict) and isinstance(o.get("action"), str)
        except Exception: ok = False
        if not ok: return "invalid_structured", "content is not a JSON action"
    return "ok", None


def run(base, corpus_dir, out, ceilings=None, server_pid=None, server_log=None, gpu=None, sampler=True, ttft_stop=L.TTFT_STOP_S, verify_tokens=True, shapes=("plain", "schema"), live=False):
    ceilings = ceilings or L.CEILINGS["l2a"]; man, entries = load_corpus(corpus_dir, verify_tokens); out = Path(out); out.mkdir(parents=True, exist_ok=True)
    t_start = time.time(); R = L.Reserver(out / "ledger_l2a.jsonl", ceilings, "l2a", deadline=t_start + ceilings["wall_s"]); log = Path(server_log) if server_log else None
    smp = L.Sampler(server_pid, gpu); smp.start() if sampler else None
    alive = lambda: server_pid is None or os.path.exists(f"/proc/{server_pid}")
    results = {"protocol": "L2-A provider-only", "live": live, "base": base, "corpus_sha256": man["corpus_sha256"], "ceilings": ceilings, "started": t_start, "warmup": [], "cells": [], "stopped": None, "records": []}
    stop = {"reason": None, "class": None}; non_chat = 0; results["ambient"] = {"preflight": L.ambient(gpu, server_pid) if sampler else None}
    def settle(tok, rec, entry):
        sec = (rec["end"] - rec["submit"]) if rec["end"] else 0
        R.settle(tok, entry["id"], dict(status="ok" if not rec["error"] else "error", error=rec["error"], seconds=round(sec, 3), prompt_tokens=rec["prompt_tokens"] or 0, completion_tokens=rec["completion_tokens"] or 0,
                                        local_prompt_tokens=rec["local_prompt_tokens"], shape=entry["shape"], concurrency=entry["concurrency"], role=entry["role"]))
    def one(entry):
        if stop["reason"]: return None
        try: tok = R.reserve(entry["id"], entry["input_tokens"], L.MODEL_MAX_TOKENS)
        except L.Stop as e: stop["reason"] = str(e); stop["class"] = stop.get("class") or "budget"; return None
        rec = send(base, entry); settle(tok, rec, entry); cls, why = classify(rec, entry); rec["class"], rec["class_detail"] = cls, why; rec["role"] = entry["role"]; rec["regime"] = entry["regime"]
        if cls == "http_5xx": stop["reason"] = stop["reason"] or f"HTTP {rec['status']} (5xx)"; stop["class"] = stop.get("class") or "health"
        if cls == "context_budget": stop["reason"] = stop["reason"] or f"context-budget refusal: {why}"; stop["class"] = stop.get("class") or "budget"
        if cls == "parity": stop["reason"] = stop["reason"] or f"prompt-token parity: {why}"; stop["class"] = stop.get("class") or "health"
        if not alive(): stop["reason"] = stop["reason"] or "server process gone"; stop["class"] = stop.get("class") or "health"
        return rec
    def cell(shape, role, C, ents):
        off = log.stat().st_size if log else 0; t0 = time.time(); q = queue.Queue(); [q.put(e) for e in ents]; recs = []; lk = threading.Lock()
        def worker():
            while not stop["reason"]:
                try: e = q.get_nowait()
                except queue.Empty: return
                r = one(e)
                if r is not None:
                    with lk: recs.append(r)
        ts = [threading.Thread(target=worker) for _ in range(C)]; [t.start() for t in ts]; [t.join() for t in ts]; t1 = time.time(); time.sleep(1.5 if log else 0)
        lines = L.access_lines(log.read_bytes()[off:].decode("utf-8", "replace")) if log else None; load = L.parse_load(log.read_bytes()[off:].decode("utf-8", "replace")) if log else None
        info = analyze(shape, role, C, recs, (t0, t1), lines, load, smp.window(t0, t1) if sampler else None); return recs, info
    try:
        for shape in shapes:
            se = [e for e in entries if e["shape"] == shape]; wu = [e for e in se if e["role"] == "warmup"]
            recs, info = cell(shape, "warmup", 1, wu); results["warmup"].append(info); results["records"] += recs
            if stop["reason"]: break
            for C in CONCURRENCY:
                ents = [e for e in se if e["role"] == "measured" and e["concurrency"] == C]; recs, info = cell(shape, "measured", C, ents); results["cells"].append(info); results["records"] += recs
                if stop["reason"]: break
                reasons = []; klass = None
                if info["error_rate"] > L.ERROR_STOP: reasons.append(f"error rate {info['error_rate']:.0%} > 10% at {shape} C={C} ({', '.join(f'{k} {v}' for k, v in info['classes'].items() if k != 'ok')})"); klass = "workload"
                if info["ttft"]["p95"] is not None and info["ttft"]["p95"] > ttft_stop: reasons.append(f"TTFT P95 {info['ttft']['p95']:.1f}s > {ttft_stop}s at {shape} C={C}"); klass = klass or "workload"
                if info["access_lines"] is not None and info["access_lines"] != info["n"]: reasons.append(f"access log has {info['access_lines']} lines for {info['n']} requests at {shape} C={C}"); klass = "health"
                if (info["resources"] or {}).get("rss_mb_max") and info["resources"]["rss_mb_max"] > L.RSS_STOP_MB: reasons.append("server RSS above 100 GB"); klass = "health"
                if reasons: stop["reason"] = "; ".join(reasons); stop["class"] = klass; break
            if stop["reason"]: break
    finally:
        if sampler: smp.stop_ev.set()
    results["stopped"] = stop["reason"]; results["stop_class"] = stop["class"] if stop["reason"] else None; results["totals"] = R.totals(); results["ambient"]["postflight"] = L.ambient(gpu, server_pid) if sampler else None
    results["max_tokens_sent"] = L.MODEL_MAX_TOKENS; results["max_inflight_reserved_completion_tokens"] = results["totals"]["max_inflight"] * L.MODEL_MAX_TOKENS
    results["failure_taxonomy"] = taxonomy(results["records"]); results["regime_comparison"] = regime_comparison(results["cells"], results["records"]); results["finished"] = time.time(); results["wall_s"] = round(results["finished"] - t_start, 1)
    results["saturation"] = saturation(results["cells"]); results["claims"] = CLAIMS
    (out / "results_l2a.json").write_text(json.dumps(results, indent=1, default=str)); return results


def taxonomy(records):
    """Counts of every request (warm-ups included, marked separately) by class; `completed_provider_responses` are the ok ones, nothing truncated or invalid is in it."""
    out = {"all": {}, "measured": {}}
    for r in records:
        out["all"][r["class"]] = out["all"].get(r["class"], 0) + 1
        if r.get("role") == "measured": out["measured"][r["class"]] = out["measured"].get(r["class"], 0) + 1
    for k in ("all", "measured"):
        d = out[k]; d["http_and_transport"] = d.get("http_5xx", 0) + d.get("http_4xx", 0) + d.get("transport", 0); d["completed_provider_responses"] = d.get("ok", 0)
    return out


def regime_comparison(cells, records):
    """DESCRIPTIVE observations of first-token latency for requests whose catalogue kept the shared order versus the relevance-reordered catalogue. Not a controlled ablation: regime alternates by
    payload index (not randomized), the request texts differ, position in the run, concurrency and server state vary, and ambient load is uncontrolled."""
    out = {"controlled_causal_ablation": False, "note": "descriptive cache observations only; no causal claim about the prefix cache", "cells": [], "pooled_measured": {}}
    for c in cells: out["cells"].append({"shape": c["shape"], "C": c["offered_concurrency"], **{g: {"n": v["n"], "ttft_p50": v["ttft"]["p50"], "ttft_max": v["ttft"]["max"]} for g, v in c["by_regime"].items()}})
    for shape in {r["shape"] for r in records}:
        out["pooled_measured"][shape] = {g: L.summarize([r["first_token"] - r["submit"] for r in records if r["shape"] == shape and r.get("role") == "measured" and r.get("regime") == g and r["first_token"]], f"ttft_s[{shape},{g}]") for g in ("shared_catalog", "reordered_catalog")}
    return out


CLAIMS = ("Provider-only measurement of the listed request shapes against one model server (INT4, one engine, one GPU, a shared host); a cell has 4 or 8 requests, so percentiles are descriptive of the sample, "
          "P95 is the maximum or near it; nothing here is application or end-to-end analytical throughput; a response cut off by the generation ceiling (finish `length`) is reported as truncated and never as a completed response; cache observations are descriptive, not a controlled ablation; ambient load of other work on the shared host and GPU is recorded as context and never corrected for; values do not extrapolate beyond C=8 or to other request shapes; warm-up requests are reported separately and never pooled; "
          "the prefix cache of the server was active (hit rate from its own log is reported) and the payloads share the real prefix (system prompt and catalogue) as real sessions do.")


def analyze(shape, role, C, recs, window, lines, load, resources):
    t0, t1 = window; n = len(recs); ok = [r for r in recs if r["class"] == "ok"]; wall = max(t1 - t0, 1e-9); done = [r for r in recs if r["end"]]
    classes = {}
    for r in recs: classes[r["class"]] = classes.get(r["class"], 0) + 1
    ttft = [r["first_token"] - r["submit"] for r in recs if r["first_token"]]; tot = [r["end"] - r["submit"] for r in done]; dec = [r["end"] - r["first_token"] for r in recs if r["first_token"] and r["end"]]
    tps = [r["completion_tokens"] / d for r, d in zip([r for r in recs if r["first_token"] and r["end"]], dec) if d > 0 and r["completion_tokens"]]
    cp = L.concurrency_profile([(r["submit"], r["end"]) for r in done], (t0, t1))
    return {"shape": shape, "role": role, "offered_concurrency": C, "n": n, "n_ok": len(ok), "error_rate": round((n - len(ok)) / n, 4) if n else 0.0, "classes": classes, "wall_s": round(wall, 2),
            "admitted_concurrency_max": cp["admitted_max"], "achieved_concurrency_mean": cp["achieved_mean"], "ttft": L.summarize(ttft, "ttft_s"), "total": L.summarize(tot, "end_to_end_s"), "decode": L.summarize(dec, "decode_s"),
            "per_request_decode_tok_s": L.summarize(tps, "completion_tokens_per_decode_s"), "requests_per_min": round(n / wall * 60, 2), "correct_requests_per_min": round(len(ok) / wall * 60, 2),
            "input_tok_s": round(sum(r["prompt_tokens"] or 0 for r in recs) / wall, 1), "output_tok_s": round(sum(r["completion_tokens"] or 0 for r in recs) / wall, 1), "access_lines": None if lines is None else len(lines), "server_load": load,
            "resources": resources, "prefix_sharing": {"shared_catalog": sum(1 for r in recs if r.get("regime") == "shared_catalog"), "reordered_catalog": sum(1 for r in recs if r.get("regime") == "reordered_catalog")},
            "by_regime": {g: {"n": sum(1 for r in recs if r.get("regime") == g), "n_ok": sum(1 for r in ok if r.get("regime") == g), "ttft": L.summarize([r["first_token"] - r["submit"] for r in recs if r.get("regime") == g and r["first_token"]], f"ttft_s[{g}]")} for g in ("shared_catalog", "reordered_catalog")},
            "completion_tokens_total": sum(r["completion_tokens"] or 0 for r in recs), "total_over_180s": sum(1 for r in done if r["end"] - r["submit"] > 180), "max_tokens_sent": L.MODEL_MAX_TOKENS}


def saturation(cells):
    out = {}
    for shape in {c["shape"] for c in cells}:
        cs = sorted([c for c in cells if c["shape"] == shape], key=lambda c: c["offered_concurrency"]); base = next((c for c in cs if c["offered_concurrency"] == 1), None); res = {"ttft_p50_c1": None, "indicators": []}
        if base and base["ttft"]["p50"] is not None:
            res["ttft_p50_c1"] = base["ttft"]["p50"]
            for prev, c in zip(cs, cs[1:]):
                q = (c["ttft"]["p50"] or 0) - base["ttft"]["p50"]; flags = []
                if c["output_tok_s"] <= prev["output_tok_s"]: flags.append("aggregate output tok/s did not increase")
                if (c["ttft"]["p95"] or 0) > 3 * base["ttft"]["p50"]: flags.append("TTFT P95 above 3x the C=1 median TTFT")
                res["indicators"].append({"C": c["offered_concurrency"], "queue_wait_s_p50": round(q, 3), "flags": flags, "n": c["n"], "note": "n < 20: indicator is descriptive only"})
        res["first_flagged_C"] = next((i["C"] for i in res["indicators"] if i["flags"]), None); out[shape] = res
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--corpus", required=True); ap.add_argument("--out", required=True); ap.add_argument("--base", required=True); ap.add_argument("--live", action="store_true")
    ap.add_argument("--confirm", default=""); ap.add_argument("--server-pid", type=int); ap.add_argument("--server-log"); ap.add_argument("--gpu", type=int); a = ap.parse_args()
    if a.live:
        if os.environ.get("L2_OWNER_STATEMENT") not in (L.STATEMENT_A, L.STATEMENT_AB) or a.confirm != os.environ.get("L2_OWNER_STATEMENT") or not (a.server_pid and a.server_log): print("REFUSED: --live needs the owner's exact statement (env L2_OWNER_STATEMENT and --confirm), --server-pid and --server-log", file=sys.stderr); sys.exit(2)
    elif "127.0.0.1:8006" in a.base or ":8006" in a.base: print("REFUSED: the bound provider is only contacted with --live", file=sys.stderr); sys.exit(2)
    r = run(a.base, a.corpus, a.out, server_pid=a.server_pid, server_log=a.server_log, gpu=a.gpu, live=a.live)
    print(json.dumps({"stopped": r["stopped"], "totals": r["totals"], "cells": [(c["shape"], c["offered_concurrency"], c["n_ok"], c["n"]) for c in r["cells"]]}))
    sys.exit(0 if not r["stopped"] else 3)


if __name__ == "__main__": main()
