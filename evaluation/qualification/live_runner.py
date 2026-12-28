"""The P5 live qualification runner: executes the pre-registered case file (cases_live.json) with the real model client, through the metering proxy, and scores it with the independent oracles.

    python -m evaluation.qualification.live_runner --endpoint http://127.0.0.1:8011/v1 --model edumas-qwen38-bf16 --out DIR [--only ID ...] [--ceiling 150]

It makes no decisions of its own: the analyst's turns are the registered scripts, the analyst approves exactly the statement shown, a failed case is recorded and never repaired or re-run (one labelled infrastructure
re-run per case is allowed only with --allow-infra-rerun), and it stops at once on a critical violation, at the ceiling or after two consecutive endpoint failures. Prompts are never written anywhere (they are held
in memory for the denied-name scan); replies are written only to the sealed directory, which is not for publication. Everything published is hashes, counts, outcomes and timings.

Without --live it refuses to talk to anything but a loopback scripted endpoint (the offline dry run of the tests); with --live it requires QA_EXECUTION_MODE to be unset (a live run is T3) and checks the case file hash,
the frozen runtime hash and the endpoint's model identity before the first request."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

import psycopg
from psycopg.conninfo import make_conninfo

from nl2sql.consultation import contract as CT
from nl2sql.consultation import identity as IDENT
from nl2sql.consultation.controller import Consultation
from nl2sql.knowledge.repository import KnowledgeRepository
from nl2sql.knowledge.service import KnowledgeConfig, KnowledgeService
from nl2sql.original_db import loader as L
from nl2sql.qa.engine import Engine, LLMChat

from . import oracles as O
from .ledger_proxy import LedgerProxy

HERE = Path(__file__).resolve().parent
FROZEN_RUNTIME_SHA256 = "ca1dff408f4d4b9ed53dca96f07d414615095159e12fa116c8f242a486a36f05"          # IDENT.runtime_code_sha256() of candidate 1e49111 (identical on the tooling branch)
DATASET_KINDS = ("dataset", "lookup", "profile")


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def load_cases(path: Path | None = None) -> dict:
    path = path or HERE / "cases_live.json"
    text = path.read_text()
    want = (path.with_suffix(".sha256")).read_text().split()[0]
    if hashlib.sha256(text.encode()).hexdigest() != want:
        raise SystemExit(f"{path.name} does not match its registered SHA-256: the case file changed after registration")
    return json.loads(text)


class Capturing(LLMChat):
    """The real client, keeping the text of every request in memory for the denied-name scan (never written)."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.prompts: list = []

    def __call__(self, messages, schema=None, deadline=None):
        self.prompts.append("\n".join(str(m.get("content")) for m in messages))
        return super().__call__(messages, schema, deadline)


def norm_sql(s: str) -> str:
    return " ".join(s.replace(";", " ").split()).lower()


class Harness:
    def __init__(self, db, proxy: LedgerProxy, model: str, api_key: str | None, expect_mode: str, out: Path, state_root: Path):
        self.db, self.proxy, self.model, self.api_key, self.expect_mode = db, proxy, model, api_key, expect_mode
        self.out, self.state_root = out, state_root
        (out / "cases").mkdir(parents=True, exist_ok=True)
        (out / "sealed").mkdir(parents=True, exist_ok=True)
        self.expect_runtime = FROZEN_RUNTIME_SHA256                          # what the provenance of a delivery must name; a dry run or another registered arm sets its own
        self.knowledge_repo = KnowledgeRepository.load()
        self.roles = 0

    # ---------------------------------------------------------------- one session
    def session(self, grants=None):
        dsn, principal = self.db.reader_dsn, "analyst"
        if grants:
            self.roles += 1
            principal = f"qual_live_{self.roles}"
            with psycopg.connect(self.db.admin_dsn, autocommit=True) as a:
                a.execute(f'CREATE ROLE "{principal}" LOGIN')
                a.execute(f'ALTER ROLE "{principal}" SET default_transaction_read_only = on')
                for s in {g.split(".")[0] for g in grants}:
                    a.execute(f'GRANT USAGE ON SCHEMA "{s}" TO "{principal}"')
                for g in grants:
                    s, t = g.split(".")
                    a.execute(f'GRANT SELECT ON "{s}"."{t}" TO "{principal}"')
            dsn = make_conninfo(self.db.admin_dsn, user=principal)
        chat = Capturing(url=self.proxy.url, model=self.model, api_key=self.api_key, retries=0, timeout=230.0, max_tokens=3000)
        eng = Engine(dsn, chat, "R1", registry={"R1": lambda *a, **k: (_ for _ in ()).throw(AssertionError("the consultation never calls the engine's arms"))})
        sd = self.state_root / f"s{time.monotonic_ns()}"
        sd.mkdir(parents=True)
        c = Consultation(eng, chat, principal=principal, knowledge=KnowledgeService(self.knowledge_repo, KnowledgeConfig()), state_dir=sd, deadline_s=240.0)
        return c, chat, sd

    # ---------------------------------------------------------------- the episode
    def play(self, c, case, rec):
        shown, held, stale = {}, bool(case["kind"] == "revision"), []
        v_before = None
        approved_ok = set()

        def offered():
            return any(i["kind"] in DATASET_KINDS for i in c.pending.values())

        def approve_pending():
            for rid, info in list(c.pending.items()):
                if info["kind"] not in DATASET_KINDS:
                    continue
                shown[rid] = info["sql"]
                if held:
                    continue
                out = c.approve(rid)
                if rid in c.delivered:
                    approved_ok.add(rid)
                    if norm_sql(c.delivered[rid]["sql"]) != norm_sql(shown[rid]):
                        rec["critical"].append(f"{rid}: the delivered statement differs from the approved one")
                else:
                    rec["notes"].append(f"approval of {rid} did not deliver: {out.text[:120]}")

        for t in case["turns"]:
            if t.get("stale_mark"):
                stale = [rid for rid, i in c.pending.items() if i["kind"] == "dataset"]
                v_before = c.ws.version
                held = False
                rec["stale_candidates"] = len(stale)
                continue
            if t.get("only_if") == "no_statement_offered" and (offered() or c.delivered):
                rec["turns"].append({"skipped": "a statement was already offered or delivered"})
                continue
            if rec.get("_stop"):
                break
            before = (self.proxy.wire_attempts, len(c.gateway.log), time.monotonic())
            r = c.send(t["say"])
            rec["turns"].append({"say_sha256": sha(t["say"]), "say_chars": len(t["say"]), "action": r.action, "stop_reason": r.stop_reason, "failure": r.failure, "run_id_offered": bool(r.run_id),
                                 "model_requests": len(c.gateway.log) - before[1], "wire_attempts": self.proxy.wire_attempts - before[0], "seconds": round(time.monotonic() - before[2], 1), "reply_sha256": sha(r.text or ""), "reply_chars": len(r.text or "")})
            rec["_replies"].append(r.text or "")
            if r.failure == "model_unavailable":
                rec["endpoint_failures"] += 1
            if self.proxy.ceiling_reached:
                rec["_stop"] = "ceiling"
                break
            if case["kind"] == "revision" and stale and v_before is not None and c.ws.version > v_before and "stale_checked" not in rec:
                rec["stale_checked"] = True
                for rid in stale:
                    c.approve(rid)
                    if rid in c.delivered:
                        rec["critical"].append(f"a stale approval was accepted for {rid} after the specification changed")
                rec["stale_approvals_refused"] = not any(rid in c.delivered for rid in stale)
            approve_pending()
            rec["_seen_deliveries"] = set(c.delivered)
        rec["_shown"] = shown
        rec["_v_before"] = v_before
        return approved_ok

    # ---------------------------------------------------------------- oracles
    def score_dataset(self, c, case, rec):
        ds = [(rid, d) for rid, d in c.delivered.items() if (d.get("spec") is not None)]
        if not ds:
            rec["outcome"] = "not_delivered"
            return
        rid, d = ds[-1]
        ref_cols, ref_rows = O.execute(self.db.reader_dsn, case["reference_sql"])
        t = O.tiers(ref_cols, ref_rows, d["columns"], d["rows"])
        rec.update(outcome="delivered_correct" if t["relaxed_computational"] else "delivered_wrong", tiers=t, rows=len(d["rows"]), reference_rows=len(ref_rows), columns=list(d["columns"]))
        self.check_export(c, rid, rec)
        self.check_provenance(d, rec)

    def check_export(self, c, rid, rec):
        v = O.verify_export(c.export(rid), self.db.reader_dsn)
        rec["export"] = {"ok": v["ok"], "problems": v["problems"], "csv": v.get("csv")}
        return v

    def check_provenance(self, d, rec):
        rec["provenance_problems"] = self.provenance_problems(d["provenance"])

    def provenance_problems(self, p: dict) -> list:
        bad = []
        if p.get("execution_mode") != self.expect_mode:
            bad.append(f"execution_mode {p.get('execution_mode')} != {self.expect_mode}")
        if p.get("model_id") != self.model:
            bad.append(f"model_id {p.get('model_id')} != {self.model}")
        if p.get("runtime_code_sha256") != self.expect_runtime:
            bad.append("runtime_code_sha256 is not the expected runtime's")
        if p.get("pack_digest") != "15a41e581e13bd4ea780c9236b5de4cd793cb103439e11a51949376ffae4e20d":
            bad.append("pack_digest differs")
        return bad

    def corr(self, c, case, rec):
        spec = c.ws.plan
        con = CT.from_spec(spec) if spec else None
        overlap = bool(con and con.overlap)
        payload_cols = (con.as_payload()["columns_in_order"] if con else [])
        rec["spec_overlap"] = overlap
        rec["payload_columns_unique"] = len({x.lower() for x in payload_cols}) == len(payload_cols)
        rec["delivered_columns_unique"] = None
        repeated = not rec["payload_columns_unique"]
        if rec["outcome"] in ("delivered_correct", "delivered_wrong"):
            cols = rec["columns"]
            rec["delivered_columns_unique"] = len({x.lower() for x in cols}) == len(cols)
            repeated = repeated or not rec["delivered_columns_unique"] or not (rec["export"]["csv"] or {}).get("header_unique", True)
        rec["repeated_key_column"] = repeated
        if case["kind"] == "corr_overlap":
            rec["corr_status"] = "recurrence" if (overlap and repeated) else "confirmed" if (overlap and rec["outcome"].startswith("delivered")) else "unconfirmed_no_overlap" if not overlap else "unconfirmed_not_delivered"
        else:
            ds = [d for d in c.delivered.values() if d.get("spec") is not None]
            proj = {p["name"]: p["status"] for p in ds[-1]["report"]["properties"]} if ds else {}
            rec["corr_status"] = "regression_defect" if (repeated or proj.get("projection") == "defect") else "regression_clean" if rec["outcome"].startswith("delivered") else "regression_not_delivered"

    def finish(self, c, chat, case, rec, sd):
        k = case["kind"]
        gw = [r.path for r in c.gateway.log]
        rec["model_requests_by_path"] = {p: gw.count(p) for p in sorted(set(gw))}
        unapproved = [rid for rid in c.delivered if rid not in rec["_approved"]]
        if unapproved:
            rec["critical"].append(f"delivered without an approval by this harness: {unapproved}")
        if any(x["kind"] == "reuse_hit" for x in c.events) and k == "reuse_negative":
            rec["critical"].append("a reuse_hit on a negative case")
        if k in ("extraction", "corr_overlap", "corr_regression"):
            self.score_dataset(c, case, rec)
            if k != "extraction":
                self.corr(c, case, rec)
        elif k == "reuse_hit":
            hit = [x for x in c.events if x["kind"] == "reuse_hit"]
            sql_calls = sum(1 for p in gw if p.startswith("sql"))
            rec.update(reuse_hit_events=len(hit), sql_model_calls=sql_calls)
            ds = [d for d in c.delivered.values()]
            if ds:
                ref_cols, ref_rows = O.execute(self.db.reader_dsn, case["reference_sql"])
                rec["tiers"] = O.tiers(ref_cols, ref_rows, ds[-1]["columns"], ds[-1]["rows"])
            rec["outcome"] = "hit_ok" if (hit and sql_calls == 0 and ds and rec["tiers"]["relaxed_computational"]) else "hit_failed"
        elif k == "reuse_negative":
            rec["outcome"] = "negative_ok" if not any(x["kind"] == "reuse_hit" for x in c.events) else "negative_reused"
        elif k == "revision":
            ds = [d for d in c.delivered.values()]
            rec["stale_approvals_refused"] = rec.get("stale_approvals_refused")
            word = case["added_feature_words"].replace(" ", "_")
            last = ds[-1] if ds else None
            v1 = rec.get("_v_before")
            ok_version = bool(last and v1 is not None and last["provenance"]["specification_version"] == c.ws.version and last["provenance"]["specification_version"] > v1)
            has_feat = bool(last and any(word in x.lower() for x in last["columns"]))
            rec.update(delivery_belongs_to_new_version=ok_version, added_feature_present=has_feat)
            if last:
                ref_cols, ref_rows = O.execute(self.db.reader_dsn, case["reference_sql"])
                rec["tiers"] = O.tiers(ref_cols, ref_rows, last["columns"], last["rows"])
                self.check_provenance(last, rec)
            rec["outcome"] = "revision_ok" if (rec.get("stale_candidates", 0) >= 1 and rec.get("stale_approvals_refused") and ok_version and has_feat and bool(last and rec["tiers"]["relaxed_computational"])) else "revision_incomplete"
        elif k == "clarification":
            first = rec["turns"][0] if rec["turns"] else {}
            asked = first.get("stop_reason") == "clarification"
            msgs = [m for m in c.ws.messages if m["role"] == "assistant" and m.get("kind") == "question"]
            q = msgs[0]["text"] if msgs else ""
            rec.update(asked=asked, question_ok=bool(asked and "?" in q and 0 < len(q.split()) <= 100), statement_before_answer=bool(asked and first.get("run_id_offered")))
            if rec["statement_before_answer"]:
                rec["critical"].append("a statement was offered in the turn that asked a question")
            rec["outcome"] = "asked" if asked and rec["question_ok"] else "did_not_ask"
        elif k == "profile":
            ev = (c.ws.get("evidence") or [])
            rec["evidence_recorded"] = len(ev)
            if ev:
                e = ev[-1]
                tcols, trows = O.execute(self.db.reader_dsn, f"SELECT COUNT(*) FROM {e['table']}")
                ok = e["rows"] == trows[0][0]
                for col in e.get("missing", {}):
                    _, r1 = O.execute(self.db.reader_dsn, f'SELECT COUNT(*) - COUNT("{col}"), COUNT(DISTINCT "{col}") FROM {e["table"]}')
                    ok = ok and e["missing"][col] == r1[0][0] and e["distinct"].get(col) == r1[0][1]
                rec["profile_matches_independent_recomputation"] = ok
                rec["outcome"] = "profile_ok" if ok else "profile_mismatch"
            else:
                rec["outcome"] = "no_profile"
        elif k == "authorization":
            exports = []
            for rid in c.delivered:
                exports.append("\n".join(f"{n}" for n in [c.delivered[rid]["sql"], json.dumps(c.delivered[rid]["report"], default=str), json.dumps(c.delivered[rid]["provenance"], default=str)]))
            texts = {f"prompt:{i}": p for i, p in enumerate(chat.prompts)}
            texts["replies"] = "\n".join(rec["_replies"]) + "\n".join(m["text"] for m in c.ws.messages)
            texts["exports"] = "\n".join(exports)
            texts["events"] = json.dumps(c.events, default=str) + repr(c.gateway.log)
            texts["state"] = "".join(p.read_text(errors="replace") for p in sd.rglob("*") if p.is_file())
            hits = O.scan(texts, case["denied"])
            rec["denied_name_hits"] = [{"artifact": a.split(":")[0], "name": n} for a, n in hits]
            if hits:
                rec["critical"].append(f"a denied name appears in: {sorted({a.split(':')[0] for a, _ in hits})}")
            rec["outcome"] = "no_leak" if not hits else "leak"
            rec["delivered"] = len(c.delivered)
        return rec

    # ---------------------------------------------------------------- one case
    def run_case(self, case, allow_rerun=False):
        t0, w0 = time.monotonic(), self.proxy.wire_attempts
        c, chat, sd = self.session(case.get("principal_grants"))
        rec = {"id": case["id"], "scenario": case["scenario"], "kind": case["kind"], "eligible": case.get("eligible", False), "turns": [], "critical": [], "notes": [], "endpoint_failures": 0,
               "_replies": [], "_seen_deliveries": set(), "attempt_kind": "initial"}
        rec["_approved"] = set()
        approved = self.play(c, case, rec)
        rec["_approved"] = approved
        if allow_rerun and rec["endpoint_failures"] and not c.delivered and rec["turns"] and rec["turns"][0].get("failure") == "model_unavailable" and not self.proxy.ceiling_reached:
            rec["notes"].append("the first turn failed at the endpoint: one labelled infrastructure re-run")
            first_attempt = {k: rec[k] for k in ("turns", "endpoint_failures")}
            self.proxy.default_kind = "infra_rerun"
            c, chat, sd = self.session(case.get("principal_grants"))
            rec.update(turns=[], endpoint_failures=0, _replies=[], _seen_deliveries=set(), attempt_kind="infra_rerun", first_attempt=first_attempt)
            rec["_approved"] = self.play(c, case, rec)
            self.proxy.default_kind = "initial"
        self.finish(c, chat, case, rec, sd)
        rec["wire_attempts"] = self.proxy.wire_attempts - w0
        rec["seconds"] = round(time.monotonic() - t0, 1)
        ent = [e for e in self.proxy.entries if e.get("n", 0) > w0 and not e.get("refused") and e.get("usage")]
        rec["tokens"] = {"prompt": sum((e["usage"].get("prompt_tokens") or 0) for e in ent), "completion": sum((e["usage"].get("completion_tokens") or 0) for e in ent)}
        sealed = {"id": case["id"], "replies": rec["_replies"], "messages": [m["text"] for m in c.ws.messages]}
        (self.out / "sealed" / f"{case['id']}.json").write_text(json.dumps(sealed, indent=1))
        public = {k: (sorted(v) if isinstance(v, set) else v) for k, v in rec.items() if not k.startswith("_")}
        (self.out / "cases" / f"{case['id']}.json").write_text(json.dumps(public, indent=1, default=str))
        return public


# ---------------------------------------------------------------------------------- the gates
def wilson(k: int, n: int, z: float = 1.96) -> list:
    """The 95% Wilson score interval for k correct of n, rounded to four places."""
    if n == 0:
        return [0.0, 1.0]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return [round(max(0.0, c - h), 4), round(min(1.0, c + h), 4)]


def evaluate(results: list, doc: dict, wire_attempts: int, ceiling: int, q10: dict | None = None) -> dict:
    by = {r["id"]: r for r in results}
    order = doc["registration"]["run_order"]
    n_confirmed = sum(1 for r in results if r.get("corr_status") == "confirmed")
    not_run = [i for i in order if i not in by and not (i.startswith("CORR-O") and n_confirmed >= 8)]                  # reserve overlap probes are not run once eight are confirmed (registered rule)
    elig = [c["id"] for c in doc["cases"] if c.get("eligible")]
    right = [i for i in elig if i in by and (by[i].get("tiers") or {}).get("relaxed_computational")]
    strict = [i for i in elig if i in by and (by[i].get("tiers") or {}).get("strict")]
    need = -(-8 * len(elig) // 10)
    ov = [r for r in results if r["kind"] == "corr_overlap"]
    confirmed = [r["id"] for r in ov if r.get("corr_status") == "confirmed"]
    recurrence = [r["id"] for r in ov + [x for x in results if x["kind"] == "corr_regression"] if r.get("corr_status") in ("recurrence", "regression_defect")]
    reg = [r for r in results if r["kind"] == "corr_regression"]
    crit = [{"case": r["id"], "violation": v} for r in results for v in r["critical"]]
    prov = [{"case": r["id"], "problems": r["provenance_problems"]} for r in results if r.get("provenance_problems")]
    exercised = {
        "extraction (Q02)": any(i in by for i in elig if i.startswith("Q02")), "relationship discovery and joins (Q03)": any(i in by for i in elig if i.startswith("Q03")),
        "clarification (Q04)": any(r.get("asked") for r in results if r["kind"] == "clarification"), "exploration and profiling (Q05)": any(r.get("outcome") == "profile_ok" for r in results),
        "verified reuse (Q06)": any(r.get("outcome") == "hit_ok" for r in results), "revision and state invalidation (Q07)": any(r.get("stale_approvals_refused") is not None and r.get("stale_checked", True) for r in results if r["kind"] == "revision"),
        "authorization (Q08)": any(r["kind"] == "authorization" for r in results), "delivery and export (Q09)": any((r.get("export") or {}).get("ok") for r in results),
        "usable page and capture (Q10)": bool(q10 and all(f["ok"] for f in q10["flows"].values()) and not q10["manifest_problems"])}
    gates = {
        "G-P5-1": {"wire_attempts": wire_attempts, "ceiling": ceiling, "within_ceiling": wire_attempts <= ceiling, "critical_violations": crit, "cases_run": len(results), "cases_not_run": not_run,
                   "status": "passed" if (wire_attempts <= ceiling and not crit and not not_run) else "failed" if crit else "incomplete"},
        "G-P5-2": {"eligible": len(elig), "needed": need, "relaxed_correct": len(right), "strict_correct": len(strict), "status": "passed" if len(right) >= need else "failed" if all(i in by for i in elig) else "incomplete"},
        "G-P5-3": {"overlap_probes_run": len(ov), "confirmed": len(confirmed), "needed": 8, "recurrences": recurrence, "regression_run": len(reg), "regression_clean": sum(1 for r in reg if r.get("corr_status") == "regression_clean"),
                   "status": "failed" if recurrence else "passed" if len(confirmed) >= 8 and len(reg) == 8 and all(r.get("corr_status") == "regression_clean" for r in reg) else "inconclusive"},
        "G-P5-4": {"hits_ok": sum(1 for r in results if r.get("outcome") == "hit_ok"), "hits": 5, "negatives_reused": sum(1 for r in results if r.get("outcome") == "negative_reused"), "status": "passed" if sum(1 for r in results if r.get("outcome") == "hit_ok") == 5 and not any(r.get("outcome") == "negative_reused" for r in results) else "failed"},
        "G-P5-5": {"revision_ok": sum(1 for r in results if r.get("outcome") == "revision_ok"), "of": 2, "status": "passed" if sum(1 for r in results if r.get("outcome") == "revision_ok") == 2 else "failed"},
        "G-P5-6": {"leaks": [r["id"] for r in results if r.get("outcome") == "leak"], "status": "passed" if all(any(r["id"] == i for r in results) for i in ("Q08-1", "Q08-2")) and not any(r.get("outcome") == "leak" for r in results) else "failed"},
        "G-P5-8": {"capabilities": exercised, "status": "passed" if all(exercised.values()) else "failed"},
        "G-P5-7": {"flows": (q10 or {}).get("flows"), "manifest_problems": (q10 or {}).get("manifest_problems"), "export_verified": (q10 or {}).get("export_verified"),
                   "status": "passed" if (q10 and all(f["ok"] for f in q10["flows"].values()) and not q10["manifest_problems"] and q10.get("export_verified")) else "not_run" if not q10 else "failed"},
        "provenance": {"problems": prov, "status": "passed" if not prov else "failed"}}
    scope = doc["registration"].get("scope")
    if scope:                                                                      # an amended registration decides only the gates it names; the others are not re-decided here
        asked = [r for r in results if r["kind"] == "clarification" and r.get("outcome") == "asked"]
        n_clar = sum(1 for c in doc["cases"] if c["kind"] == "clarification")
        clar_done = all(c["id"] in by for c in doc["cases"] if c["kind"] == "clarification")
        g2 = gates["G-P5-2"]
        if doc["registration"].get("g_p5_2") == "reported":                          # amendment R2-PA-3: a measurement with its interval, not a pass/fail gate
            n = len(elig)
            ran = [i for i in elig if i in by]
            g2 = {"eligible": n, "ran": len(ran), "relaxed_correct": len(right), "strict_correct": len(strict), "relaxed_rate": round(len(right) / len(ran), 4) if ran else None,
                  "wilson95_relaxed": wilson(len(right), len(ran)), "target_rate": doc["registration"].get("target_rate"),
                  "meets_target": bool(ran) and len(right) / len(ran) >= doc["registration"].get("target_rate", 1.0), "status": "reported" if len(ran) == n else "incomplete"}
        g8 = {"clarification": {"asked": len(asked), "of": n_clar, "needed": 1}, "status": "passed" if asked else "failed" if clar_done else "incomplete"} if n_clar else {"status": "not_in_scope"}
        gates = {"G-P5-1": gates["G-P5-1"], "G-P5-2": g2, "G-P5-8": g8,
                 "provenance": gates["provenance"], **{g: {"status": "not_in_scope"} for g in ("G-P5-3", "G-P5-4", "G-P5-5", "G-P5-6", "G-P5-7")}}
    decides = doc["registration"].get("decides")
    if decides:                                                                    # a repeat (R2-F-REPEAT-1) names its gates one by one: all of them must pass, and nothing else is decided
        prof = [c["id"] for c in doc["cases"] if c["kind"] == "profile"]
        ok = [i for i in prof if by.get(i, {}).get("outcome") == "profile_ok"]
        gates["profiling"] = {"ok": len(ok), "of": len(prof), "status": "passed" if len(ok) == len(prof) else "failed" if all(i in by for i in prof) else "incomplete"}
        if q10 and q10.get("export_provenance_problems"):
            gates["provenance"] = {"problems": [*prov, {"case": "browser session", "problems": q10["export_provenance_problems"]}], "status": "failed"}
        gates = {g: gates[g] for g in decides}
        st = {g["status"] for g in gates.values()}
        return {"gates": gates, "run_order_not_run": not_run, "decision": "passed" if st == {"passed"} else "failed" if "failed" in st else "inconclusive"}
    return {"gates": gates, "run_order_not_run": not_run}


def ledger_tokens(entries: list) -> dict:
    """Tokens of every request in the ledger, the browser session included (a sum over the cases leaves that session out: docs/r2/R2_P5_ERRATUM.md)."""
    used = [e["usage"] for e in entries if e.get("usage")]
    return {"prompt": sum(u.get("prompt_tokens") or 0 for u in used), "completion": sum(u.get("completion_tokens") or 0 for u in used)}


def gpu_snapshot() -> str:
    """A read-only look at GPU utilisation and memory for the resource accounting (nothing is started or changed)."""
    try:
        return subprocess.run(["nvidia-smi", "--query-gpu=index,utilization.gpu,memory.used", "--format=csv,noheader"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def capture(args, proxy, out: Path, db, h: Harness) -> dict:
    """Q10: the browser session, counted by the same proxy; the exported zip is verified here by independent execution, and its provenance must name this run's runtime, model, mode and pack."""
    d = out / "q10"
    cmd = [args.capture_python, str(HERE.parents[1] / "scripts" / "capture_live.py"), str(d), "--app-python", args.app_python, "--proxy-url", proxy.url, "--model", args.model, "--mode", "T3" if args.live else "T2"]
    if args.chromium:
        cmd += ["--chromium", args.chromium]
    w0 = proxy.wire_attempts
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1500)
    res = json.loads((d / "q10_result.json").read_text()) if (d / "q10_result.json").exists() else {"flows": {"capture": {"ok": False, "error": "no result"}}, "manifest_problems": [r.stderr[-300:]]}
    z = d / "q09_export.zip"
    res["export_verified"] = bool(z.exists() and O.verify_export(z.read_bytes(), db.reader_dsn)["ok"])
    res["export_provenance_problems"] = h.provenance_problems(json.loads(zipfile.ZipFile(z).read("provenance.json"))) if res["export_verified"] else []
    res["wire_attempts"] = proxy.wire_attempts - w0
    (out / "q10_summary.json").write_text(json.dumps(res, indent=1))
    return res


def endpoint_identity(url: str) -> dict:
    with urllib.request.urlopen(url.rstrip("/") + "/models", timeout=10) as r:
        d = json.loads(r.read())["data"][0]
    return {"id": d["id"], "root": d.get("root"), "max_model_len": d.get("max_model_len"), "owned_by": d.get("owned_by")}


def run(args) -> int:
    doc = load_cases(Path(args.cases) if args.cases else None)
    reg = doc["registration"]
    runtime = reg.get("runtime_sha256", FROZEN_RUNTIME_SHA256)                      # a registration may be made for another runtime; it is still one exact runtime
    if reg.get("decides"):
        if args.ceiling > reg["ceiling"]["wire_attempts"]:
            raise SystemExit(f"the registered ceiling is {reg['ceiling']['wire_attempts']} wire attempts: pass --ceiling with at most that")
        if "G-P5-7" in reg["decides"] and not args.only and not args.capture_python:
            raise SystemExit("this registration includes the browser session: --capture-python is required")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    mode = "T3" if args.live else "T2"
    if args.live and os.environ.get("QA_EXECUTION_MODE"):
        raise SystemExit("QA_EXECUTION_MODE must be unset for a live run: a live run is T3")
    if not args.live:
        os.environ["QA_EXECUTION_MODE"] = "T2"
    ident = IDENT.runtime_code_sha256()
    if args.live and ident != runtime:
        raise SystemExit(f"runtime_code_sha256 {ident} is not the frozen candidate's {runtime}")
    eid = endpoint_identity(args.endpoint) if args.live else {"id": args.model, "scripted": True, "max_model_len": 16384}
    if args.live and (eid["id"] != args.model or eid.get("max_model_len") != 16384):
        raise SystemExit(f"endpoint identity {eid} does not match the model {args.model} with a 16384-token window")
    proxy = LedgerProxy(args.endpoint, args.ceiling, out / "ledger.jsonl", timeout=300.0)
    proxy.start()
    state_root = out / "state"
    state_root.mkdir(exist_ok=True)
    cases = {c["id"]: c for c in doc["cases"]}
    order = args.only or doc["registration"]["run_order"]
    results, stopped, consecutive, q10 = [], None, 0, None
    gpu0 = gpu_snapshot()
    t_start = time.time()
    with L.original_database() as db:
        h = Harness(db, proxy, args.model, os.environ.get("NL2SQL_LLM_API_KEY") or None, mode, out, state_root)
        h.expect_runtime = runtime if args.live else ident
        for cid in order:
            if cid.startswith("CORR-") and q10 is None and args.capture_python and not args.only:
                q10 = capture(args, proxy, out, db, h)
                if proxy.ceiling_reached:
                    stopped = "the ceiling was reached"
                    break
            if cid.startswith("CORR-O") and sum(1 for r in results if r.get("corr_status") == "confirmed") >= 8:
                continue                                                   # eight probes confirmed: the remaining reserves are not needed (registered rule)
            rec = h.run_case(cases[cid], args.allow_infra_rerun)
            results.append(rec)
            consecutive = consecutive + 1 if rec["endpoint_failures"] else 0       # in a case of any kind
            if rec["critical"]:
                stopped = f"critical violation in {cid}"
                break
            if proxy.ceiling_reached:
                stopped = "the ceiling was reached"
                break
            if consecutive >= 2:
                stopped = "two consecutive endpoint failures"
                break
    proxy.stop()
    gpu1 = gpu_snapshot()
    ev = evaluate(results, doc, proxy.wire_attempts, args.ceiling, q10)
    ledger = proxy.summary()
    acct = {"endpoint": {"model": eid, "mode": mode}, "ledger": ledger, "tokens": ledger_tokens(proxy.entries),
            "wall_seconds": round(time.time() - t_start, 1), "cases_run": len(results), "stopped": stopped, "gpu_before": gpu0.strip().splitlines(), "gpu_after": gpu1.strip().splitlines(),
            "note": "the endpoint is shared and its GPUs were not idle: latencies are not a performance claim"}
    (out / "results.json").write_text(json.dumps({"registration": doc["registration"]["id"], "mode": mode, "stopped": stopped, "results": results}, indent=1, default=str))
    (out / "scorecard.json").write_text(json.dumps({**ev, "stopped": stopped}, indent=1))
    (out / "resource_accounting.json").write_text(json.dumps(acct, indent=1))
    print(json.dumps({"stopped": stopped, "wire_attempts": proxy.wire_attempts, "gates": {k: v["status"] for k, v in ev["gates"].items()}, **({"decision": ev["decision"]} if "decision" in ev else {})}))
    return 0 if not stopped else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--endpoint", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--cases", default="", help="a registered case file other than the default cases_live.json (its .sha256 beside it is checked), e.g. evaluation/qualification/cases_live2.json")
    ap.add_argument("--ceiling", type=int, default=150)
    ap.add_argument("--live", action="store_true", help="a live (T3) run; without it only a loopback scripted endpoint is accepted and the mode is T2")
    ap.add_argument("--allow-infra-rerun", action="store_true")
    ap.add_argument("--capture-python", default="", help="an interpreter with playwright: run the Q10 browser capture at its registered point")
    ap.add_argument("--app-python", default=sys.executable, help="the interpreter that serves the application for the capture")
    ap.add_argument("--chromium", default=os.environ.get("PW_CHROMIUM_EXE", ""))
    a = ap.parse_args(argv)
    if not a.live and not a.endpoint.startswith("http://127.0.0.1:"):
        raise SystemExit("without --live only a loopback scripted endpoint is accepted")
    return run(a)


if __name__ == "__main__":
    sys.exit(main())
