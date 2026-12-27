"""Stage 3A live-qualification harness: a recording model client with hard budget caps, an environment manifest, result comparison against reference SQL, and retrieval coverage.

Nothing here changes application behaviour. The recording client wraps the application's own `LLMChat` (same request shape, same retries) at the level of the HTTP call, so every
attempt, including failures and timeouts, is recorded and counted against the pre-registered budget."""
from __future__ import annotations

import datetime as dt
import decimal
import hashlib
import json
import re
import subprocess
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import openai

from nl2sql.qa.engine import LLMChat

PATH_OF = (("You are a professional data consultant", "decide"), ("You write ONE", "sql"), ("You advise", "guidance"))


class BudgetExhausted(Exception):
    """The next request would exceed a pre-registered cap; nothing was sent."""


@dataclass
class Caps:
    phases: dict = field(default_factory=lambda: {"A": 120, "B": 90, "C": 20, "D": 50})
    total_requests: int = 280
    prompt_tokens: int = 1_600_000
    completion_tokens: int = 350_000


class Recorder:
    """Every attempted request: phase, workflow, path, latency, tokens as the server counted them, outcome. Persisted after every attempt (a crash loses nothing)."""

    def __init__(self, out: Path, caps: Caps | None = None):
        self.out, self.caps = Path(out), caps or Caps()
        self.attempts: list[dict] = []
        self.phase, self.workflow, self.turn = "A", "", 0
        self.out.parent.mkdir(parents=True, exist_ok=True)
        if self.out.exists():                                    # a resumed campaign keeps counting where it stopped
            self.attempts = json.loads(self.out.read_text())["attempts"]

    def used(self, phase: str | None = None) -> int:
        return sum(1 for a in self.attempts if phase is None or a["phase"] == phase)

    def totals(self) -> dict:
        ok = [a for a in self.attempts if a["outcome"] == "ok"]
        return {"requests": len(self.attempts), "ok": len(ok), "failed": len(self.attempts) - len(ok), "prompt_tokens": sum(a["prompt_tokens"] for a in ok),
                "completion_tokens": sum(a["completion_tokens"] for a in ok), "latency_s": round(sum(a["latency_s"] for a in self.attempts), 1)}

    def check(self) -> None:
        t = self.totals()
        if self.used(self.phase) >= self.caps.phases.get(self.phase, 0):
            raise BudgetExhausted(f"phase {self.phase} cap of {self.caps.phases.get(self.phase)} requests reached")
        if t["requests"] >= self.caps.total_requests or t["prompt_tokens"] >= self.caps.prompt_tokens or t["completion_tokens"] >= self.caps.completion_tokens:
            raise BudgetExhausted(f"campaign cap reached: {t}")

    def add(self, rec: dict) -> None:
        self.attempts.append(rec)
        self.out.write_text(json.dumps({"caps": self.caps.__dict__, "totals": self.totals(), "attempts": self.attempts}, indent=1, default=str))


def path_of(messages: list) -> str:
    s = messages[0]["content"] if messages else ""
    return next((p for pre, p in PATH_OF if s.startswith(pre)), "other")


def make_chat(url: str, model: str, rec: Recorder, *, timeout: float = 180.0, max_tokens: int = 3000, retries: int = 1) -> LLMChat:
    """The application's LLMChat, with its HTTP call wrapped by the recorder."""
    chat = LLMChat(url=url, model=model, timeout=timeout, max_tokens=max_tokens, retries=retries)
    chat._client = openai.OpenAI(base_url=url, api_key="EMPTY", timeout=timeout, max_retries=0)
    inner = chat._client.chat.completions.create

    def create(**kw):
        rec.check()
        t0 = time.perf_counter()
        base = {"phase": rec.phase, "workflow": rec.workflow, "turn": rec.turn, "path": path_of(kw.get("messages") or []), "t": round(time.time(), 2),
                "request_chars": sum(len(m["content"]) for m in kw.get("messages") or []), "messages": kw.get("messages"), "schema_name": (kw.get("response_format") or {}).get("json_schema", {}).get("name")}
        try:
            r = inner(**kw)
        except Exception as e:  # noqa: BLE001 - every failure is recorded, then re-raised for the application's own handling
            rec.add({**base, "outcome": f"error:{type(e).__name__}", "error": str(e)[:300], "latency_s": round(time.perf_counter() - t0, 2), "prompt_tokens": 0, "completion_tokens": 0, "response": None})
            raise
        u = getattr(r, "usage", None)
        ch = r.choices[0]
        rec.add({**base, "outcome": "ok", "latency_s": round(time.perf_counter() - t0, 2), "prompt_tokens": getattr(u, "prompt_tokens", 0) or 0, "completion_tokens": getattr(u, "completion_tokens", 0) or 0,
                 "finish_reason": ch.finish_reason, "response": ch.message.content or ""})
        return r

    chat._client.chat.completions.create = create
    return chat


# ---------------------------------------------------------------------------------------------------- manifest
def _get(url: str):
    try:
        with urllib.request.urlopen(url, timeout=8) as r:           # read-only endpoints; no inference
            return json.loads(r.read().decode())
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)[:120]}


def manifest(base_url: str, repo: Path) -> dict:
    port = re.search(r":(\d+)", base_url).group(1)
    models = _get(base_url.rstrip("/") + "/models")
    root = ((models.get("data") or [{}])[0]).get("root", "")
    cfg = json.loads((Path(root) / "config.json").read_text()) if root and (Path(root) / "config.json").exists() else {}
    tok = Path(root) / "tokenizer.json"
    ps = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout.splitlines()
    cmd = next((l for l in ps if "vllm serve" in l and f"--port {port}" in l), "")
    flags = re.findall(r"(--[a-z0-9-]+)(?: ([^ -][^ ]*|\{[^}]*\}))?", cmd.split("vllm serve", 1)[-1]) if cmd else []
    text = cfg.get("text_config", {})
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True).stdout.strip()
    return {"captured_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "candidate_commit": git("rev-parse", "HEAD"), "git_clean": git("status", "--porcelain") == "",
            "endpoint": base_url, "served_model_name": ((models.get("data") or [{}])[0]).get("id"), "max_model_len": ((models.get("data") or [{}])[0]).get("max_model_len"),
            "model_snapshot": Path(root).name if root else None, "vllm_version": _get(base_url.replace("/v1", "") + "/version").get("version"),
            "server_flags": {k: v for k, v in flags if k not in ("--host",)}, "architectures": cfg.get("architectures"), "weights_dtype": text.get("dtype") or cfg.get("torch_dtype"),
            "quantization": cfg.get("quantization_config") or "none (bfloat16 weights)", "tokenizer_json_sha256": hashlib.sha256(tok.read_bytes()).hexdigest() if tok.exists() else None,
            "tokenizer_note": "the served tokenizer is the snapshot's own; the application's token counts are an estimator (nl2sql.consultant.budget) compared with the server's counts in the results",
            "sampling": {"temperature": 0, "enable_thinking": False, "response_format": "strict json_schema", "max_tokens": 3000},
            "request_limits": {"window_tokens": 16384, "reply_reserve": 3000, "max_request_tokens": 13384, "max_calls_per_turn": 6, "client_timeout_s": 180, "client_retries": 1, "server_max_num_seqs": 4},
            "campaign_stream": "sequential, one request at a time", "gpu_note": "shared server, not reconfigured or restarted"}


# ---------------------------------------------------------------------------------------------------- comparison with the reference
def nv(v):
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float, decimal.Decimal)):
        return round(float(v), 4)
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()[:10]
    return str(v)


def _eq(a, b, relaxed: bool) -> bool:
    if a == b:
        return True
    return relaxed and ((a is None and b == 0) or (b is None and a == 0))


def compare(ref_cols: list, ref_rows: list, got_cols: list, got_rows: list, nkey: int = 1) -> dict:
    """Result against reference. Rows are matched on the first `nkey` reference columns; each reference value column must equal SOME returned column, per key, strictly
    or with NULL treated as 0 (relaxed). Returns what differs; `correct_strict` is true only if the key set is identical, no key repeats, and every column matches strictly."""
    rk = [tuple(nv(r[i]) for i in range(nkey)) for r in ref_rows]
    out: dict = {"ref_rows": len(ref_rows), "got_rows": len(got_rows)}
    # find the returned columns that carry the key (same name first, else by value)
    def key_cols(cands):
        for combo in ([[c] for c in cands] if nkey == 1 else [cands[:nkey]]):
            ks = sorted((tuple(nv(r[got_cols.index(c)]) for c in combo) for r in got_rows), key=repr)
            if ks == sorted(rk, key=repr):
                return combo
        return None
    named = [c for c in got_cols if c in ref_cols[:nkey]]
    kc = key_cols(named + [c for c in got_cols if c not in named]) if got_rows else None
    if kc is None:                                                         # the key set differs: say how, using the best same-named column
        gk = {tuple(nv(r[got_cols.index(c)]) for c in (named[:nkey] or got_cols[:nkey])) for r in got_rows}
        out.update(key_set_match=False, missing_keys=sorted(map(str, set(rk) - gk))[:10], extra_keys=sorted(map(str, gk - set(rk)))[:10], duplicate_rows=len(got_rows) - len(gk) if got_rows else 0,
                   correct_strict=False, correct_relaxed=False, columns={})
        return out
    idx = [got_cols.index(c) for c in kc]
    seen: dict = {}
    for r in got_rows:
        seen.setdefault(tuple(nv(r[i]) for i in idx), r)
    out.update(key_set_match=True, key_columns=list(kc), duplicate_rows=len(got_rows) - len(seen), missing_keys=[], extra_keys=[])
    cols = {}
    for j in range(nkey, len(ref_cols)):
        best = None
        for gi, gc in enumerate(got_cols):
            if gi in idx:
                continue
            strict = all(_eq(nv(r[j]), nv(seen[tuple(nv(r[i]) for i in range(nkey))][gi]), False) for r in ref_rows)
            relaxed = strict or all(_eq(nv(r[j]), nv(seen[tuple(nv(r[i]) for i in range(nkey))][gi]), True) for r in ref_rows)
            if strict:
                best = {"match": "strict", "got": gc}
                break
            if relaxed and best is None:
                best = {"match": "relaxed_null_as_zero", "got": gc}
        cols[ref_cols[j]] = best or {"match": "none", "got": None}
    out["columns"] = cols
    out["correct_strict"] = out["duplicate_rows"] == 0 and all(v["match"] == "strict" for v in cols.values())
    out["correct_relaxed"] = out["duplicate_rows"] == 0 and all(v["match"] in ("strict", "relaxed_null_as_zero") for v in cols.values())
    return out


# ---------------------------------------------------------------------------------------------------- retrieval coverage
def coverage(pack, req: dict) -> dict:
    """Tables, columns and join equalities the reference needs, against a context pack (`req` as `gold_requirements` returns)."""
    sel = set(pack.tables)
    edges = {(e["child"], tuple(e["child_columns"]), e["parent"], tuple(e["parent_columns"])) for e in pack.edges}

    def joined(j):
        (ta, ca), (tb, cb) = j
        return any((e[0] == ta and e[2] == tb and ca in e[1] and cb in e[3]) or (e[0] == tb and e[2] == ta and cb in e[1] and ca in e[3]) for e in edges)
    cols_in = {(t, c) for t, cs in pack.columns.items() for c in cs}
    rt = req["tables"]
    return {"tables_required": len(rt), "tables_found": len(rt & sel), "tables_all": rt <= sel, "missing_tables": sorted(rt - sel),
            "columns_required": len(req["columns"]), "columns_found": len(req["columns"] & cols_in), "columns_all": req["columns"] <= cols_in,
            "joins_required": len(req["joins"]), "joins_in_pack": sum(joined(j) for j in req["joins"]), "paths_all": all(joined(j) for j in req["joins"]) and rt <= sel,
            "pack_tables": len(sel), "pack_tokens": pack.tokens}
