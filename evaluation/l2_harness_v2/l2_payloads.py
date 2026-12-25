"""L2-A request corpus: sanitized, synthetic payloads with the structure, size and schema of the real V1.2.1 first-turn planning request. Offline only: no provider, no model.
Source structure: `v1_2_1_l1b_v3/preflight/l1a_request_v121.json` (the application's real request over the SYNTHETIC 20-table catalogue, 8,909 exact tokens, a 26,771-byte strict
json_schema). Every payload keeps the real system prompt, catalogue, planning rules and schema, and varies exactly what varies between real sessions: the order of the catalogue's table
blocks (it is ranked by relevance to each message), the stored-values lines, the workspace/conversation state and the user's request (generated from templates, synthetic). Shapes:
`plain` (no response_format, max_tokens 256) and `schema` (the real strict schema, max_tokens 512), as frozen in the independent reviewer's L2 protocol. No payload repeats; the shapes use disjoint requests so
one shape cannot warm the server's prefix cache for the other.
Usage (PYTHONPATH = V1.2.1 runtime, QA_TOKENIZER_DIR set): l2_payloads.py OUT_DIR"""
import gzip, hashlib, json, os, random, re, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import l2_common as L                                         # noqa: E402
BASE = L.NS / "v1_2_1_l1b_v3" / "preflight" / "l1a_request_v121.json"
TARGET, TOL = 8909, 0.015
SHAPES = {"plain": {"max_tokens": 256, "schema": False}, "schema": {"max_tokens": 512, "schema": True}}
CELLS = [("warmup", 1, 1)] + [("measured", c, max(4, c)) for c in (1, 2, 4, 8)]                  # (role, concurrency, requests); 1 + 4 + 4 + 4 + 8 = 21 per shape
FORBIDDEN = re.compile(r"PRIVATE|/(?:mnt|home)/|@gmail|api[_-]?key|password", re.I)

CTYPES = ["Cash loans", "Revolving loans"]
MEASURES = ["how many credit bureau records each has (0 if none)", "how many earlier applications each has (0 if none)", "their total credit amount", "their annuity",
            "how many instalments they have paid late (0 if none)", "their most recent bureau update"]
EXTRAS = ["", " Leave out gender.", " Name the columns exactly sk_id_curr, age_years, income and n_records.", " Only applicants whose repayment outcome is known.", " Nothing else.", " Please keep it to applicants above 30."]
HISTORY = ["I am preparing a dataset for a credit-risk review of the synthetic portfolio.", "Please keep the columns easy to read.", "Earlier I asked about the applicant table; now I need a dataset.", "Use only the tables you were shown."]


def requests(n):
    out = [(c, m, e) for c in CTYPES for m in MEASURES for e in EXTRAS]; random.Random(20261221).shuffle(out)
    if n > len(out): raise ValueError("request bank too small")
    return out[:n]


def split(user):
    a = user.index("TABLES (most relevant to the objective first):\n") + len("TABLES (most relevant to the objective first):\n"); b = user.index("RELATIONSHIPS"); t = user.index("WORDS IN THE NEW MESSAGE")
    blocks = re.split(r"(?m)^(?=## )", user[a:b]); blocks = [x for x in blocks if x]
    return user[:a], blocks, user[b:t], user[t:]


def build(i, spec, shape, base, regime, hist):
    ctype, measure, extra = spec; head, blocks, mid, tail = split(base["messages"][1]["content"])
    if regime == "reordered": rng = random.Random(7000 + i); blocks = blocks[:]; rng.shuffle(blocks)
    text = f"I want a dataset of {ctype.lower()} applicants with their age in years, their income and {measure}.{extra}"
    conv = "(none)" if not hist else "\n".join(f"user: {x}" for x in HISTORY[:hist])
    new_tail = (f"WORDS IN THE NEW MESSAGE THAT ARE STORED VALUES\nhc.application.name_contract_type = '{ctype}'\nhc.previous_application.name_contract_type = '{ctype}'\n\nWORKSPACE\nOBJECTIVE: (not stated yet)\n\n"
                f"CONVERSATION SO FAR\n{conv}\n\nUSER NOW SAYS\n{text}")
    msgs = [base["messages"][0], {"role": "user", "content": head + "".join(blocks) + mid + new_tail}]
    body = {"model": base["model"], "messages": msgs, "temperature": 0, "max_tokens": SHAPES[shape]["max_tokens"], "chat_template_kwargs": base["chat_template_kwargs"]}
    if SHAPES[shape]["schema"]: body["response_format"] = base["response_format"]
    return body, text


def common_prefix_fraction(a, b):
    n = min(len(a), len(b)); i = 0
    while i < n and a[i] == b[i]: i += 1
    return i / max(len(a), 1)


def main(out):
    from nl2sql.consultant import budget as BG
    base = json.load(open(BASE)); out = Path(out); out.mkdir(parents=True, exist_ok=True); base_text = base["messages"][0]["content"] + base["messages"][1]["content"]
    plan = []                                                           # (shape, role, C, rep) in execution order
    for shape in SHAPES:
        for role, c, n in CELLS:
            for r in range(n): plan.append((shape, role, c, r))
    bank = requests(len(plan)); entries = []; seen = set()
    for i, ((shape, role, c, r), spec) in enumerate(zip(plan, bank)):
        regime = "shared_catalog" if i % 2 == 0 else "reordered_catalog"; hist = (0, 2, 3, 1)[i % 4]
        body, text = build(i, spec, shape, base, "reordered" if regime == "reordered_catalog" else "shared", hist)
        tokens = BG.count_messages(body["messages"])[0]
        if abs(tokens - TARGET) / TARGET > TOL: raise SystemExit(f"payload {i}: {tokens} tokens outside {TARGET} +/- {TOL:.1%}")
        raw = json.dumps(body, sort_keys=True); h = hashlib.sha256(raw.encode()).hexdigest()
        if FORBIDDEN.search(raw.replace(base["model"], "")): raise SystemExit(f"payload {i}: forbidden content")
        if h in seen: raise SystemExit("duplicate payload")
        seen.add(h)
        e = {"id": f"{shape[0].upper()}{i:02d}", "shape": shape, "role": role, "concurrency": c, "rep": r, "regime": regime, "history_lines": hist, "input_tokens": tokens, "max_tokens": body["max_tokens"],
             "schema_bytes": len(json.dumps(body["response_format"]["json_schema"]["schema"], separators=(",", ":"))) if "response_format" in body else 0, "sha256": h, "request_text": text,
             "shared_prefix_fraction_with_real": round(common_prefix_fraction(base_text, body["messages"][0]["content"] + body["messages"][1]["content"]), 4), "body": body}
        entries.append(e)
    with gzip.open(out / "corpus.jsonl.gz", "wt") as f:
        for e in entries: f.write(json.dumps(e, sort_keys=True) + "\n")
    man = {"schema": "qa-l2-request-shape-manifest-v1", "source": "v1_2_1_l1b_v3/preflight/l1a_request_v121.json (synthetic 20-table catalogue; sha256 " + hashlib.sha256(BASE.read_bytes()).hexdigest() + ")",
           "model": base["model"], "exact_tokenizer": True, "target_input_tokens": TARGET, "tolerance": TOL, "corpus_sha256": hashlib.sha256((out / "corpus.jsonl.gz").read_bytes()).hexdigest(),
           "counts": {s: {"warmup": 1, "measured": sum(1 for e in entries if e["shape"] == s and e["role"] == "measured")} for s in SHAPES}, "total_requests": len(entries),
           "entries": [{k: v for k, v in e.items() if k != "body"} for e in entries]}
    toks = [e["input_tokens"] for e in entries]
    man["summary"] = {"input_tokens": {"min": min(toks), "max": max(toks), "mean": round(sum(toks) / len(toks), 1)}, "schema_bytes": sorted({e["schema_bytes"] for e in entries}), "max_tokens": {s: SHAPES[s]["max_tokens"] for s in SHAPES},
                      "regimes": {r: sum(1 for e in entries if e["regime"] == r) for r in ("shared_catalog", "reordered_catalog")}}
    (out / "request_shape_manifest.json").write_text(json.dumps(man, indent=1)); print(json.dumps(man["summary"], indent=1), man["total_requests"], "requests")
    return man


if __name__ == "__main__": main(sys.argv[1])
