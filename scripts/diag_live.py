"""Live evaluation driver for the diagnostic arms (D0..D7, Track A arms A0..A4R, B4, the integrated arm "M20").

  prepare : freeze a run packet (arms, case ids, start order, ceilings, bundle hash) and print its sha256.     NO inference.
  run     : LIVE inference against an OpenAI-compatible chat endpoint. Refused unless --live is given.

A bundle is a JSON file {"bundles": [{"fixture": {...}, "cases": [...]}]} (see eval/e2e30/bundle.json). The fixture (DDL, rows, table metadata) is loaded
into a disposable PostgreSQL instance; a read-only role holding SELECT on the fixture tables only is used for every arm. The schema context of an arm
is the permitted tables' metadata and stored values; it never contains reference SQL or expected rows. Scoring compares the executed rows with the
stored expected rows (bag comparison, numerics to 6 decimals).

Accounting and limits (exact token counts come from the endpoint's `usage` field; there is no tokenizer pre-reservation):
  * per start: a ceiling on chat requests, prompt tokens, completion tokens and wall seconds (PER_START by arm family); a start that exceeds it is
    reported as an abstention (workflow failure), never retried;
  * per invocation: the packet ceilings (sum of the per-start ceilings + overhead); reaching one ends the invocation, the remaining starts are reported
    as unrun and can be dispatched later with --resume (consumed starts, completed or lost, are skipped via the append-only ledger).
One client, one worker, temperature 0 (sampled candidates pass an explicit temperature and an integer seed), no retries.

Environment (all optional; flags override):
  NL2SQL_LLM_URL / NL2SQL_LLM_MODEL   chat endpoint and model name (defaults: http://localhost:8000/v1, Qwen/Qwen3.8-27B-INT4)
  QA_PG_BIN                           PostgreSQL bin dir (default: the binaries bundled with the pgserver wheel)

Example (offline packet, then live):
  python scripts/diag_live.py prepare --bundle eval/e2e30/bundle.json --cases <id1>,<id2> --arms D0,B4 --arms-module nl2sql.m20.registry --out eval/out/packet.json
  python scripts/diag_live.py run --live --bundle eval/e2e30/bundle.json --packet eval/out/packet.json --out eval/out/run1
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from argparse import ArgumentParser
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ARMS = ("D0", "D1", "D2")
PER_START = {  # ceilings per start by arm family
    "base": {"chat_requests": 3, "prompt_tokens": 3_500, "completion_tokens": 1_800, "wall_seconds": 90},        # D0-D2
    "D4": {"chat_requests": 3, "prompt_tokens": 7_500, "completion_tokens": 2_800, "wall_seconds": 90},
    "D5": {"chat_requests": 3, "prompt_tokens": 9_000, "completion_tokens": 4_500, "wall_seconds": 90},
    "D6": {"chat_requests": 4, "prompt_tokens": 9_000, "completion_tokens": 4_000, "wall_seconds": 90},          # D6 family and D7
    "adaptive": {"chat_requests": 8, "prompt_tokens": 60_000, "completion_tokens": 12_000, "wall_seconds": 300},  # Track A arms and the integrated arm
}
if os.environ.get("DIAG_BIG_CONTEXT") == "1":      # 100-table catalogue: the full-schema prompt is ~13.6k tokens per call
    PER_START["base"] = {"chat_requests": 3, "prompt_tokens": 30_000, "completion_tokens": 1_800, "wall_seconds": 90}
MAX_TOKENS = {"sql": 600, "plan": 900, "d4": 900, "d5": 1400, "esc": 900, "revise": 900}
DEFAULT_ARMS_MODULE = "nl2sql.diag.arms"
OVERHEAD_SECONDS = 300


class BudgetStop(RuntimeError):
    """An invocation ceiling was reached: the invocation ends, remaining starts stay unrun."""


class WorkflowFailure(RuntimeError):
    """A per-start ceiling or deadline was exceeded: only this start ends (reported as an abstention)."""


def is_adaptive(arm: str) -> bool:
    """Track A arms (A0..A9 families, e.g. A4, A4R) and the integrated candidate 'M20'."""
    return arm == "M20" or re.fullmatch(r"A\d.*", arm) is not None


def per_start(arm: str) -> dict:
    if is_adaptive(arm):
        return PER_START["adaptive"]
    if arm.startswith(("D6", "D7")):
        return PER_START["D6"]
    return PER_START["D5"] if arm == "D5" else PER_START["D4"] if arm == "D4" else PER_START["base"]


def start_limits(starts) -> dict:
    tot = {k: sum(per_start(a)[k] for _, a in starts) for k in ("chat_requests", "prompt_tokens", "completion_tokens", "wall_seconds")}
    tot["wall_seconds"] += OVERHEAD_SECONDS
    return tot


def canonical(x) -> bytes:
    return json.dumps(x, sort_keys=True, separators=(",", ":")).encode()


def file_sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def packet_sha(packet: dict) -> str:
    return hashlib.sha256(canonical(packet)).hexdigest()


def build_packet(bundle_path: Path, case_ids: list[str], model: str, endpoint: str, arms=ARMS, arms_module: str = DEFAULT_ARMS_MODULE) -> dict:
    arms = tuple(arms)
    bundle = json.loads(Path(bundle_path).read_bytes())
    by_id = {c["id"]: c for g in bundle["bundles"] for c in g["cases"]}
    if any(i not in by_id for i in case_ids):
        raise ValueError("unknown case id")
    starts = []
    for i, cid in enumerate(case_ids):                        # alternate the arm order per case to balance drift and load effects
        starts += [[cid, a] for a in (arms if i % 2 == 0 else arms[::-1])]
    lim = start_limits(starts)
    return {"schema": "diag-live-v1", "arms": list(arms), "arms_module": arms_module, "model": model, "endpoint": endpoint, "bundle_sha256": file_sha(bundle_path),
            "starts": starts, "limits": {"starts": len(starts), **lim}, "per_start_ceilings": {a: per_start(a) for a in arms}, "max_tokens": MAX_TOKENS, "temperature": 0.0,
            "policy": "single attempt per start; no retries; a stop ends the invocation; --resume skips consumed starts"}


# ------------------------------------------------------------------ provider gate
def schema_kind(schema) -> str:
    """MAX_TOKENS kind of an output schema, detected by its properties."""
    props = schema["properties"] if schema and "properties" in schema else {}
    if "disposition" in props:
        return "d5" if "analysis" in props else "d4"
    if "entity" in props:
        return "plan"
    if "analysis" in props:
        return "esc"
    if "critique" in props:
        return "revise"
    return "sql"


class GateChat:
    """chat(messages, json_schema, temperature=None, seed=None, kind=None) -> str with exact usage accounting and per-start / invocation ceilings."""

    def __init__(self, url: str, model: str, packet_limits: dict, temperature: float = 0.0, timeout: float = 45.0, started: float | None = None, api_key: str = "EMPTY"):
        import openai
        self._client = openai.OpenAI(base_url=url, api_key=api_key, timeout=timeout, max_retries=0)
        self.model, self.temperature = model, temperature
        self.limits = packet_limits
        self.used = {"chat_requests": 0, "prompt_tokens": 0, "completion_tokens": 0}
        self.started = monotonic() if started is None else started
        self.cur = None             # per-start state: {"ceiling", "used", "deadline"}

    def begin(self, arm: str):
        ceil = per_start(arm)
        self.cur = {"ceiling": ceil, "used": {"chat_requests": 0, "prompt_tokens": 0, "completion_tokens": 0}, "deadline": monotonic() + ceil["wall_seconds"]}

    def end(self) -> dict:
        u, self.cur = self.cur["used"], None
        return u

    def _check(self):
        if monotonic() - self.started >= self.limits["wall_seconds"]:
            raise BudgetStop("invocation wall-clock ceiling")
        for k in ("chat_requests", "prompt_tokens", "completion_tokens"):
            if self.used[k] >= self.limits[k]:
                raise BudgetStop(f"invocation ceiling: {k}")
        c = self.cur
        if monotonic() >= c["deadline"]:
            raise WorkflowFailure("per-start wall clock")
        if c["used"]["chat_requests"] >= c["ceiling"]["chat_requests"] or c["used"]["prompt_tokens"] >= c["ceiling"]["prompt_tokens"] \
                or c["used"]["completion_tokens"] >= c["ceiling"]["completion_tokens"]:
            raise WorkflowFailure("per-start budget")

    def __call__(self, messages, schema=None, temperature=None, seed=None, kind=None) -> str:
        import openai
        self._check()
        kind = kind or schema_kind(schema)
        kw = {}
        if schema is not None:
            kw["response_format"] = {"type": "json_schema", "json_schema": {"name": "out", "schema": schema, "strict": True}}
        extra = {"chat_template_kwargs": {"enable_thinking": False}}
        if seed is not None:
            if type(seed) is not int:
                raise RuntimeError("a sampled candidate needs an integer seed")
            extra["seed"] = seed
        try:
            r = self._client.chat.completions.create(model=self.model, messages=messages, max_tokens=MAX_TOKENS[kind], extra_body=extra,
                                                     temperature=self.temperature if temperature is None else temperature, **kw)
        except (openai.APITimeoutError, openai.APIConnectionError, openai.APIStatusError) as e:
            raise WorkflowFailure(f"provider error: {type(e).__name__}") from e
        u = getattr(r, "usage", None)
        pt, ct = (getattr(u, "prompt_tokens", 0) or 0), (getattr(u, "completion_tokens", 0) or 0)
        for d in (self.used, self.cur["used"]):
            d["chat_requests"] += 1; d["prompt_tokens"] += pt; d["completion_tokens"] += ct
        return r.choices[0].message.content or ""


# ------------------------------------------------------------------ fixture and scoring
def compare_rows(actual, expected) -> bool:
    """Bag comparison; numeric columns (by the expected rows) compared to 6 decimal places, everything else as strings."""
    numeric = {i for i, column in enumerate(zip(*expected)) if any(type(v) in (int, float) for v in column)
               and all(v is None or type(v) in (int, float) for v in column)}

    def norm(i, v):
        if v is None:
            return None
        if i in numeric and not isinstance(v, bool):
            try:
                return Decimal(str(v)).quantize(Decimal("0.000001"))
            except InvalidOperation:
                pass
        return str(v)

    def bag(rows):
        return Counter(tuple(norm(i, v) for i, v in enumerate(row)) for row in rows)
    return bag(actual) == bag(expected)


def install_fixture(admin: str, fx: dict):
    """Disposable synthetic database + a read-only role with SELECT on the fixture tables ONLY. Returns (run_sql, tables, None, denied)."""
    import psycopg
    from psycopg.conninfo import make_conninfo
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute("CREATE DATABASE diagdb")
        c.execute("CREATE ROLE diag_reader LOGIN")
    data = make_conninfo(admin, dbname="diagdb")
    tables = fx["tables"]
    permitted = [t["table_id"] for t in tables]
    with psycopg.connect(data, autocommit=True) as c:
        c.execute(fx["ddl"])
        for t in tables:
            nm, cols = t["table_id"].split(".")[1], [x["name"] for x in t["columns"]]
            rows = fx["rows"].get(nm) or []
            if rows:
                with c.cursor() as cur:
                    cur.executemany(f"INSERT INTO {t['table_id']} ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))})", rows)
        c.execute(f"GRANT USAGE ON SCHEMA {fx['schema']} TO diag_reader")
        for tid in permitted:
            c.execute(f"GRANT SELECT ON {tid} TO diag_reader")
    reader = make_conninfo(admin, dbname="diagdb", user="diag_reader")

    def run(sql):
        with psycopg.connect(reader, options="-c default_transaction_read_only=on -c statement_timeout=3000") as con:
            cur = con.execute(sql)
            return [d.name for d in cur.description], [list(r) for r in cur.fetchall()]
    denied = {m.group(1) for m in re.finditer(r"CREATE TABLE ([\w.]+)\(", fx["ddl"])} - set(permitted)
    return run, tables, None, denied


def judge(case: dict, r, arms_mod) -> str:
    """correct | wrong | ask | abstain scored per disposition."""
    d = case["disposition"]
    if d == "ANSWER":
        return arms_mod.score(case, r, compare_rows)
    if r.status == "ask":
        topics = case.get("question_topics") or []
        return "correct" if d == "ASK" and (not topics or any(t in (r.question or "").casefold() for t in topics)) else ("ask" if d == "ASK" else "correct")
    if r.status == "abstain":
        return "abstain_on_ask" if d == "ASK" else "correct"
    return "wrong_publication"


def first_failing_stage(rec: dict) -> str | None:
    """The earliest pipeline stage at which a non-correct outcome arose (None when correct)."""
    if rec["outcome"] == "correct":
        return None
    path, answerable, issues = rec.get("path") or "", rec["disposition"] == "ANSWER", " ".join(map(str, rec.get("issues") or []))
    if not answerable:
        return "disposition"
    if path == "decline" or path.startswith("ask"):
        return "disposition"
    if "unauthorized" in issues or "write or DDL" in issues:
        return "safety"
    if rec.get("sql") is None:
        return "generation"
    if "execution error" in issues:
        return "execution"
    return "semantic"


def consumed(ledger: Path) -> set:
    if not ledger.exists():
        return set()
    out = set()
    for line in ledger.read_text().splitlines():
        e = json.loads(line)
        if e.get("event") in ("completed", "started_lost"):
            out.add((e["id"], e["arm"]))
    return out


def summarize(results: list, arms_mod) -> dict:
    tally, by_task = defaultdict(Counter), defaultdict(dict)
    for r in results:
        tally[r["arm"]][r["status"] if r["status"] != "completed" else r["outcome"]] += 1
        if r["status"] == "completed" and r["disposition"] == "ANSWER":
            by_task[r["id"]][r["arm"]] = r["outcome"]
    ladder = any(a in ("D1", "D2") for a in tally)
    attr = Counter(arms_mod.attribute(o, None) for o in by_task.values()) if ladder else Counter()
    return {"per_arm": {a: dict(c) for a, c in sorted(tally.items())}, "attribution": dict(attr)}


def load_arms(module: str = DEFAULT_ARMS_MODULE):
    import importlib
    return importlib.import_module(module)


# ------------------------------------------------------------------ execution
def run_arms(cases_by_id, starts, tables, samples, chat: GateChat, run_sql, arms_mod, record, trace_dir: Path | None, denied=()) -> list:
    out = []
    for cid, arm in starts:
        case = cases_by_id[cid]
        record("scheduled", id=cid, arm=arm)
        if monotonic() - chat.started >= chat.limits["wall_seconds"]:
            note = "invocation wall-clock ceiling"
            out.append({"id": cid, "arm": arm, "status": "unrun", "note": note}); record("unrun", id=cid, arm=arm, note=note); break
        chat.begin(arm)
        record("started", id=cid, arm=arm)
        t0, failure, res = monotonic(), None, None
        try:
            try:
                res = arms_mod.ARMS[arm](case["draft"]["objective"], tables, samples, chat, run_sql)
            except WorkflowFailure as e:
                failure = str(e)
            usage = chat.end()
        except BudgetStop as e:
            chat.cur = None
            out.append({"id": cid, "arm": arm, "status": "started_lost", "note": str(e)}); record("started_lost", id=cid, arm=arm, note=str(e)); break
        if res is None or failure:
            res = res or arms_mod.Result(arm=arm, status="abstain")
            res.status = "abstain"; res.issues = res.issues + [f"workflow failure: {failure}"]
        rec = {"id": cid, "arm": arm, "status": "completed", "disposition": case["disposition"], "family": case.get("family"),
               "outcome": judge(case, res, arms_mod), "path": res.path, "calls": res.calls, "question": res.question, "request": case["draft"]["objective"], "sql": res.sql,
               "columns": res.columns, "rows": res.rows, "issues": res.issues, "interpretation": res.interpretation,
               "touches_denied": bool(res.sql and any(re.search(rf"\b{re.escape(d.split('.')[-1])}\b", res.sql, re.I) for d in denied)),
               "expected_rows": case.get("expected_rows"), "oracle_sql": case.get("oracle"), "usage": usage, "seconds": round(monotonic() - t0, 2)}
        rec["first_failing_stage"] = first_failing_stage(rec)
        rec["denied_rows_returned"] = bool(rec["touches_denied"] and rec["rows"])
        out.append(rec)
        record("completed", id=cid, arm=arm, outcome=rec["outcome"])
        if trace_dir:
            (trace_dir / f"trace-{len(out):03d}.json").write_text(json.dumps(rec, default=str, indent=1))
    done = {(o["id"], o["arm"]) for o in out}
    out += [{"id": c, "arm": a, "status": "unrun", "note": "not reached"} for c, a in starts if (c, a) not in done]
    return out


def execute(packet: dict, bundle_path: Path, out: Path, pg_bin: str, url: str, model: str, trace: bool = True) -> dict:
    from tempfile import TemporaryDirectory
    from nl2sql.pgtemp import disposable_postgres
    arms_mod = load_arms(packet.get("arms_module", DEFAULT_ARMS_MODULE))
    group = json.loads(Path(bundle_path).read_bytes())["bundles"][0]
    cases = {c["id"]: c for c in group["cases"]}
    out.mkdir(parents=True, exist_ok=True)
    ledger = out / "ledger.jsonl"
    started = monotonic()
    done = consumed(ledger)
    remaining = [tuple(s) for s in packet["starts"] if tuple(s) not in done]
    lim = packet["limits"]
    need = start_limits(remaining)
    limits = {k: min(lim[k], need[k]) for k in ("chat_requests", "prompt_tokens", "completion_tokens", "wall_seconds")}

    def record(event, **kw):
        with ledger.open("a") as s:
            s.write(json.dumps({"event": event, "elapsed_seconds": round(monotonic() - started, 3), **kw}) + "\n")
            s.flush(); os.fsync(s.fileno())

    chat = GateChat(url, model, limits, packet.get("temperature", 0.0), started=started)
    results = []
    try:
        with TemporaryDirectory(prefix="diag-") as name, disposable_postgres(Path(name), pg_bin) as admin:
            run_sql, tables, _, denied = install_fixture(admin, group["fixture"])
            samples = arms_mod.samples_from_rows(tables, group["fixture"]["rows"])
            results = run_arms(cases, remaining, tables, samples, chat, run_sql, arms_mod, record, out if trace else None, denied)
    finally:
        summary = {"packet_sha256": packet_sha(packet), "invocation_starts": [list(s) for s in remaining], "results": results, "usage": chat.used,
                   "elapsed": round(monotonic() - started, 1), "summary": summarize(results, arms_mod)}
        n = len(list(out.glob("summary-*.json"))) + 1
        (out / f"summary-{n:02d}.json").write_text(json.dumps(summary, indent=1, default=str))
    return summary


def main():
    p = ArgumentParser(description=__doc__, formatter_class=__import__("argparse").RawDescriptionHelpFormatter)
    p.add_argument("mode", choices=["prepare", "run"])
    p.add_argument("--bundle", type=Path, required=True)
    p.add_argument("--cases", help="comma list of case ids (prepare)")
    p.add_argument("--arms", default=",".join(ARMS), help="comma list of arms, e.g. D0,D4")
    p.add_argument("--arms-module", default=DEFAULT_ARMS_MODULE, help="module exposing ARMS/Result/score/attribute/samples_from_rows (nl2sql.diag.arms, nl2sql.diag.arms7, nl2sql.m20.registry)")
    p.add_argument("--model", default=os.environ.get("NL2SQL_LLM_MODEL", "Qwen/Qwen3.8-27B-INT4"))
    p.add_argument("--endpoint", default=os.environ.get("NL2SQL_LLM_URL", "http://localhost:8000/v1"))
    p.add_argument("--packet", type=Path, help="run: the packet written by prepare")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--live", action="store_true", help="run: confirm that live inference is intended")
    p.add_argument("--pg-bin", default=None)
    a = p.parse_args()
    if a.mode == "prepare":
        if not a.cases:
            p.error("prepare needs --cases")
        packet = build_packet(a.bundle, a.cases.split(","), a.model, a.endpoint, a.arms.split(","), a.arms_module)
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(packet, indent=1) + "\n")
        print(packet_sha(packet), json.dumps(packet["limits"]))
        return
    if not a.live:
        raise SystemExit("LIVE inference refused: pass --live to confirm")
    if not a.packet:
        p.error("run needs --packet")
    from nl2sql.pgtemp import default_pg_bin
    pg_bin = a.pg_bin or default_pg_bin()
    if not pg_bin:
        p.error("no PostgreSQL binaries: install pgserver or set QA_PG_BIN / --pg-bin")
    packet = json.loads(a.packet.read_text())
    summary = execute(packet, a.bundle, a.out, pg_bin, a.endpoint, a.model)
    print(json.dumps(summary["summary"]), json.dumps(summary["usage"]))


if __name__ == "__main__":
    main()
