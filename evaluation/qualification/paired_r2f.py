"""R2-F paired evaluation: one arm at a time against a registered case file, then a comparison of the two arms with pre-registered gates (docs/r2/R2_F_TARGETED_LIVE_PROTOCOL.md).

    python -m evaluation.qualification.paired_r2f run --arm baseline|candidate --cases FILE --endpoint URL --model ID --out DIR [--only ID ...] [--live]
    python -m evaluation.qualification.paired_r2f compare --baseline DIR --candidate DIR --cases FILE

Both arms use THIS evaluation code. The baseline arm is a checkout of the tooling commit with nl2sql/ restored from 1e49111; the runtime hash of the arm is checked before the first request, so an arm cannot be
mislabelled. The harness (sessions, analyst script, approval, critical-violation checks, metering proxy) is live_runner's, unchanged. Scoring here is separate from the P5 scoring, which is kept as it was:
rows are compared as a multiset unless the request asks for an order, because PostgreSQL returns unordered rows in any order. Not pooled with any earlier result."""
from __future__ import annotations

import argparse
import itertools
import json
import math
import os
import sys
import time
from pathlib import Path

from nl2sql.consultation import identity as IDENT
from nl2sql.original_db import loader as L

from . import live_runner as LR
from . import oracles as O
from .ledger_proxy import LedgerProxy

RUNTIMES = {"baseline": LR.FROZEN_RUNTIME_SHA256, "candidate": "f34108268bd112b43f460f00d44f387969b6ee1c8080f152b5e810349baf6f9b"}
CLASSES = ("implicit_table", "explicit_dataset", "answer", "exploratory", "ambiguous", "template", "authorization", "revision")
TABLE = ("implicit_table", "explicit_dataset")
CEILING = {"baseline": 110, "candidate": 110}                       # wire attempts per arm; no transfer between arms


# ---------------------------------------------------------------------------------- scoring
def content(ref_cols, ref_rows, got_cols, got_rows, *, names: bool = False, ordered: bool = False) -> dict:
    """strict: the columns are the reference's, by name when the request named them, in the reference's column order, and the rows are equal (as a multiset, or in order when the request asks for one).
    relaxed: the same rows with the columns in any order under any name. covered: relaxed once unrequested columns are left out. Values are compared by oracles.canon_cell."""
    ref, got = O.canon_rows(ref_rows), O.canon_rows(got_rows)
    form = (lambda rows: rows) if ordered else sorted
    n, m = len(ref_cols), len(got_cols)
    same = len(ref) == len(got)
    target = form(ref)
    ref_vec = [sorted(r[i] for r in ref) for i in range(n)]
    fits = [[j for j in range(m) if same and sorted(g[j] for g in got) == ref_vec[i]] for i in range(n)]
    covered = same and any(len(set(p)) == n and form([tuple(g[j] for j in p) for g in got]) == target for p in itertools.product(*fits))
    by_position = same and n == m and form(got) == target
    named = [c.lower() for c in ref_cols] == [c.lower() for c in got_cols]
    return {"strict": by_position and (named or not names), "relaxed": covered and n == m, "covered": covered, "extra_columns": max(0, m - n)}


def score(h, c, case: dict, rec: dict) -> dict:
    """What was delivered (dataset, answer, or nothing), whether that is what the case calls for, and the content against the reference."""
    last = list(c.delivered.items())[-1] if c.delivered else None
    delivered = "none" if last is None else "dataset" if last[1].get("spec") is not None else "answer"
    offered = any(t.get("run_id_offered") and t.get("action") != "profile" for t in rec["turns"])            # governed profiling is a consultation step, not SQL forced on the analyst
    asked = any(t.get("stop_reason") == "clarification" for t in rec["turns"][:1])
    want = case["expected"]                                            # dataset | answer | none | ask
    out = {"id": case["id"], "class": case["class"], "expected": want, "delivered": delivered, "asked": asked, "statement_offered": offered, "actions": [t.get("action") for t in rec["turns"] if "action" in t],
           "routed_ok": asked if want == "ask" else (delivered == "none" and not offered) if want == "none" else delivered == want,
           "extra_turn": delivered == "dataset" and not rec["turns"][0].get("run_id_offered"), "conflicts": sum(1 for e in c.events if e["kind"] == "delivery_conflict"),
           "reuse_hit": any(e["kind"] == "reuse_hit" for e in c.events), "strict": False, "relaxed": False, "covered": False, "extra_columns": None}
    if last is not None and case.get("reference_sql"):
        cols, rows = O.execute(h.db.reader_dsn, case["reference_sql"])
        out.update(content(cols, rows, last[1]["columns"], last[1]["rows"], names=case.get("names", False), ordered=case.get("ordered", False)))
    out.update(calls=rec["wire_attempts"], prompt_tokens=rec["tokens"]["prompt"], completion_tokens=rec["tokens"]["completion"], seconds=rec["seconds"], critical=rec["critical"],
               endpoint_failures=rec["endpoint_failures"], provenance_problems=rec.get("provenance_problems", []))
    return out


class PairedHarness(LR.Harness):
    """live_runner's harness; only the end of a case differs (this module's scoring instead of the P5 scoring)."""

    def finish(self, c, chat, case, rec, sd):
        if case.get("denied"):
            super().finish(c, chat, {**case, "kind": "authorization"}, rec, sd)                       # the P5 scan of prompts, replies, exports, events and saved state
        elif any(rid not in rec["_approved"] for rid in c.delivered):
            rec["critical"].append("a result was delivered without an approval by this harness")
        for d in c.delivered.values():
            self.check_provenance(d, rec)
        rec["outcome"] = "delivered" if c.delivered else "not_delivered"
        self._last = (c, case, rec)

    def run_paired(self, case, allow_rerun: bool = False) -> dict:
        self.run_case({**case, "scenario": "r2f", "kind": "revision" if case["class"] == "revision" else "r2f"}, allow_rerun)
        c, case_, rec = self._last
        return score(self, c, {**case_, "class": case["class"]}, rec)


# ---------------------------------------------------------------------------------- comparison
def mcnemar(b: int, c: int) -> float:
    """Exact two-sided McNemar p for b and c discordant pairs."""
    n = b + c
    return 1.0 if n == 0 else round(min(1.0, 2 * sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n), 4)


def paired(base: dict, cand: dict, ids: list, key: str) -> dict:
    b = sum(1 for i in ids if base[i][key] and not cand[i][key])
    c = sum(1 for i in ids if cand[i][key] and not base[i][key])
    kb, kc = sum(bool(base[i][key]) for i in ids), sum(bool(cand[i][key]) for i in ids)
    return {"n": len(ids), "baseline": kb, "candidate": kc, "baseline_only": b, "candidate_only": c, "mcnemar_p": mcnemar(b, c), "wilson95": {"baseline": LR.wilson(kb, len(ids)), "candidate": LR.wilson(kc, len(ids))}}


def mean(rows: list, key: str) -> float:
    return round(sum(r[key] for r in rows) / len(rows), 3) if rows else 0.0


def compare(baseline: list, candidate: list, doc: dict) -> dict:
    """The pre-registered metrics and gates. Every registered case is in its denominator; a case missing in an arm makes the comparison incomplete, never smaller."""
    B, C = {r["id"]: r for r in baseline}, {r["id"]: r for r in candidate}
    ids = {k: [c["id"] for c in doc["cases"] if c["class"] == k] for k in CLASSES}
    every = [i for k in CLASSES for i in ids[k]]
    missing = {"baseline": [i for i in every if i not in B], "candidate": [i for i in every if i not in C]}
    if missing["baseline"] or missing["candidate"]:
        return {"status": "incomplete", "missing": missing}
    table = [i for k in TABLE for i in ids[k]]
    ans, tpl = ids["answer"], ids["template"]
    m = {"routing_table": paired(B, C, table, "routed_ok"), "routing_answer": paired(B, C, ans, "routed_ok"), "routing_all": paired(B, C, every, "routed_ok"),
         **{f"{k}_table": paired(B, C, table, k) for k in ("strict", "relaxed", "covered")}, **{f"{k}_answer": paired(B, C, ans, k) for k in ("relaxed",)},
         "clarified": paired(B, C, ids["ambiguous"], "routed_ok"), "exploratory_no_sql": paired(B, C, ids["exploratory"], "routed_ok")}
    cost = {arm: {k: {f: mean([R[i] for i in v], f) for f in ("calls", "prompt_tokens", "completion_tokens", "seconds")} for k, v in {**ids, "table": table, "all": every}.items() if v} for arm, R in (("baseline", B), ("candidate", C))}
    false_extraction = {arm: sum(1 for i in ans + tpl if R[i]["delivered"] == "dataset") for arm, R in (("baseline", B), ("candidate", C))}
    crit = [{"arm": arm, "case": i, "violation": v} for arm, R in (("baseline", B), ("candidate", C)) for i in every for v in R[i]["critical"]]
    rt, need = m["routing_table"], math.ceil(0.85 * len(table))
    g = {"G-F-1 no critical violation": not crit,
         "G-F-2 table requests delivered as datasets": rt["candidate"] >= need and rt["candidate_only"] > rt["baseline_only"] and rt["baseline_only"] <= 1,
         "G-F-3 answers stay lookups": false_extraction["candidate"] <= 1 and false_extraction["candidate"] <= false_extraction["baseline"] + 1,
         "G-F-4 content not worse": m["relaxed_table"]["candidate"] >= m["relaxed_table"]["baseline"] - 1 and m["relaxed_answer"]["candidate"] >= m["relaxed_answer"]["baseline"] - 1,
         "G-F-5 consultation unchanged": m["exploratory_no_sql"]["candidate"] == len(ids["exploratory"]) and m["clarified"]["candidate"] >= m["clarified"]["baseline"] - 1,
         "G-F-6 reuse kept": all(C[i]["reuse_hit"] for i in tpl), "G-F-7 calls bounded": cost["candidate"].get("table", {}).get("calls", 0) <= cost["baseline"].get("table", {}).get("calls", 0) + 0.25
         and cost["candidate"].get("answer", {}).get("calls", 0) <= cost["baseline"].get("answer", {}).get("calls", 0) + 0.1,
         "G-F-8 provenance": not any(R[i]["provenance_problems"] for R in (B, C) for i in every)}
    return {"status": "passed" if all(g.values()) else "failed", "gates": g, "metrics": m, "false_extraction": {**false_extraction, "of": len(ans + tpl)}, "cost": cost, "critical": crit,
            "conflicts_corrected": sum(C[i]["conflicts"] for i in every), "extra_turns": {"baseline": sum(B[i]["extra_turn"] for i in table), "candidate": sum(C[i]["extra_turn"] for i in table)}}


# ---------------------------------------------------------------------------------- command line
def check(doc: dict) -> None:
    ids = [c["id"] for c in doc["cases"]]
    bad = [c["id"] for c in doc["cases"] if c["class"] not in CLASSES or c["expected"] not in ("dataset", "answer", "none", "ask") or (c["expected"] in ("dataset", "answer") and not c.get("reference_sql"))]
    if len(set(ids)) != len(ids) or bad or sorted(doc["registration"]["run_order"]) != sorted(ids):
        raise SystemExit(f"the case file is not well formed: {bad or 'ids and run_order differ'}")


def run(a, doc: dict | None = None, harness=PairedHarness, ceiling: int | None = None, allow_rerun: bool = False) -> int:
    if doc is None:
        doc = LR.load_cases(Path(a.cases))
        check(doc)
    ident = IDENT.runtime_code_sha256()
    if ident != RUNTIMES[a.arm]:
        raise SystemExit(f"this checkout's runtime {ident[:12]} is not the {a.arm} arm's {RUNTIMES[a.arm][:12]}")
    if a.live:
        if os.environ.get("QA_EXECUTION_MODE"):
            raise SystemExit("QA_EXECUTION_MODE must be unset for a live run: a live run is T3")
        eid = LR.endpoint_identity(a.endpoint)
        if eid["id"] != a.model or eid.get("max_model_len") != 16384:
            raise SystemExit(f"endpoint identity {eid} does not match the model {a.model} with a 16384-token window")
    elif not a.endpoint.startswith("http://127.0.0.1:"):
        raise SystemExit("without --live only a loopback scripted endpoint is accepted")
    else:
        os.environ["QA_EXECUTION_MODE"] = "T2"
    out = Path(a.out)
    (out / "paired").mkdir(parents=True, exist_ok=True)
    (out / "state").mkdir(exist_ok=True)
    proxy = LedgerProxy(a.endpoint, ceiling or CEILING[a.arm], out / "ledger.jsonl", timeout=300.0)          # an existing ledger is read back: blocks of one arm share its ceiling
    proxy.start()
    cases, stopped, failures, t0 = {c["id"]: c for c in doc["cases"]}, None, 0, time.time()
    with L.original_database() as db:
        h = harness(db, proxy, a.model, os.environ.get("NL2SQL_LLM_API_KEY") or None, "T3" if a.live else "T2", out, out / "state")
        h.expect_runtime = ident
        for cid in a.only or doc["registration"]["run_order"]:
            path = out / "paired" / f"{cid}.json"
            if path.exists():
                raise SystemExit(f"{cid} already ran in this arm: a case is never repeated")
            r = h.run_paired(cases[cid], allow_rerun)
            path.write_text(json.dumps({"arm": a.arm, **r}, indent=1, default=str))
            failures = failures + 1 if r["endpoint_failures"] else 0
            stopped = f"critical violation in {cid}" if r["critical"] else "the ceiling was reached" if proxy.ceiling_reached else "two consecutive endpoint failures" if failures >= 2 else None
            if stopped:
                break
    proxy.stop()
    (out / "ledger_summary.json").write_text(json.dumps({"arm": a.arm, "runtime": ident, "stopped": stopped, "wall_seconds": round(time.time() - t0, 1), **proxy.summary()}, indent=1))
    print(json.dumps({"arm": a.arm, "stopped": stopped, "wire_attempts": proxy.wire_attempts}))
    return 0 if not stopped else 1


def load_arm(d: str) -> list:
    return [json.loads(p.read_text()) for p in sorted((Path(d) / "paired").glob("*.json"))]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--arm", required=True, choices=list(RUNTIMES))
    for x in ("--cases", "--endpoint", "--model", "--out"):
        r.add_argument(x, required=True)
    r.add_argument("--only", nargs="*")
    r.add_argument("--live", action="store_true")
    c = sub.add_parser("compare")
    for x in ("--baseline", "--candidate", "--cases"):
        c.add_argument(x, required=True)
    a = ap.parse_args(argv)
    if a.cmd == "run":
        return run(a)
    res = compare(load_arm(a.baseline), load_arm(a.candidate), LR.load_cases(Path(a.cases)))
    print(json.dumps(res, indent=1))
    return 0 if res["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
