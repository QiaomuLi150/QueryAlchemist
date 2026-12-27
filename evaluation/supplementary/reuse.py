"""E14: verified-template reuse at workload level, by deterministic replay and analytical projection.

Three kinds of evidence are produced here and must stay labelled as what they are:
  measured live              from the independent evaluator's runs (`merge_live`): calls, tokens and seconds per hit and per miss, on that evaluator's model and workload;
  measured by replay         deterministic and offline: whether the runtime's matcher accepts or refuses each request of a controlled workload, how long matching takes, whether a reused statement's
                             result equals the construction oracle's, and what the approval, execution and verification path costs when the model is scripted (model calls counted, not timed);
  analytical projection      expected cost per request as a function of the eligible share, built from the replay's hit rate and from per-hit and per-miss costs. A projection uses a recorded per-hit
                             cost only when the recording's configuration is *identical* to the run's (`compatible`): otherwise it needs the live measurement.
A controlled mixture sets the share of requests that a template could serve (0, 10, 25, 50, 75, 100 percent). It is a sensitivity axis, NOT an estimate of how often analysts recur in production.

Nothing here expands the repository or alters the literal-matching policy: matching is the runtime's `ExecutableReuse.match`, called as it is.
"""
from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass

from nl2sql.knowledge.construct import oracle as O
from nl2sql.knowledge.construct import verify as V
from nl2sql.knowledge.repository import KnowledgeRepository
from nl2sql.knowledge.reuse import ExecutableReuse, norm
from nl2sql.retrieval.context import ContextService

from .retrieval import _mean, _pctl

MIXES = (0.0, 0.10, 0.25, 0.50, 0.75, 1.00)
ELIGIBLE_KINDS = ("exact", "whitespace", "numeric", "categorical", "date", "out_of_range")          # a template can serve these (out_of_range: type-valid, beyond the data's range: the policy accepts it)
INELIGIBLE_KINDS = ("paraphrase", "near_miss", "repeated_literal", "invalid_domain", "unstored_category", "novel")
_SWAPS = (("total", "average"), ("average", "total"), ("maximum", "minimum"), ("minimum", "maximum"), ("more than", "fewer than"), ("fewer than", "more than"),
          ("greater than", "less than"), ("less than", "greater than"), ("equal to", "not equal to"), ("highest", "lowest"), ("lowest", "highest"), ("earliest", "latest"),
          ("latest", "earliest"), ("how many", "what share of"), ("count", "sum"))


@dataclass
class Req:
    rid: str
    text: str
    kind: str
    expect: str                      # hit_L1 | hit_L2 | miss
    entry: str = ""                  # the template expected to answer, for hits
    note: str = ""


# ------------------------------------------------------------------------------------------------ the pools
def _paraphrases(text: str) -> list[str]:
    t = text.strip()
    out = ["Please tell me: " + t[0].lower() + t[1:] if t else t]
    for a, b in (("What is", "Tell me"), ("How many", "What is the number of"), ("Which", "Name the"), ("What are", "List")):
        if t.startswith(a):
            out.append(b + t[len(a):])
            break
    out.append(re.sub(r"\?$", "", t) + ", if you can?")
    return [o for o in dict.fromkeys(out) if norm(o) != norm(t)]


def _near_miss(text: str) -> str | None:
    low = text.lower()
    for a, b in _SWAPS:
        m = re.search(r"\b" + re.escape(a) + r"\b", low)
        if m:
            return text[:m.start()] + b + text[m.end():]
    return None


def build_pools(repo: KnowledgeRepository, data: O.Data, samples: dict, controls: list[str] | None = None) -> dict:
    """Every request kind, with the outcome it should have by construction (not by asking the matcher)."""
    pools: dict = {k: [] for k in (*ELIGIBLE_KINDS, *INELIGIBLE_KINDS)}
    seen_texts = set()
    for e in sorted(repo.templates(), key=lambda x: x["id"]):
        ex = e["executable"]
        q, tpl = ex["orig_request"], ex.get("template")
        seen_texts.add(norm(q))
        pools["exact"].append(Req(f"{e['id']}:exact", q, "exact", "hit_L1", e["id"]))
        pools["whitespace"].append(Req(f"{e['id']}:ws", "  " + q.replace(" ", "  ", 1) + " ", "whitespace", "hit_L1", e["id"], "whitespace only; matching normalises it"))
        for i, p in enumerate(_paraphrases(q)[:2]):
            pools["paraphrase"].append(Req(f"{e['id']}:para{i}", p, "paraphrase", "miss", e["id"], "literal matching: a paraphrase is a miss"))
        nm = _near_miss(q)
        if nm:
            pools["near_miss"].append(Req(f"{e['id']}:near", nm, "near_miss", "miss", e["id"], "a semantic change of one word"))
        if not tpl:
            continue
        sets = V.variant_tokens(tpl, data)
        if not sets:
            continue
        p0 = tpl["params"][0]
        base = dict(sets[0])
        bad = {"int": "10000000000000000", "decimal": "10000000000000000", "date": "2101-06-15", "string": "Zzyzx Unlisted"}[p0["kind"]]
        base[p0["name"]] = bad
        pools["unstored_category" if p0["kind"] == "string" else "invalid_domain"].append(
            Req(f"{e['id']}:bad", V.fill(tpl, base), "unstored_category" if p0["kind"] == "string" else "invalid_domain", "miss", e["id"],
                "a category that is not stored for the column" if p0["kind"] == "string" else "a value outside the slot's domain (magnitude above 1e15 or a year after 2100)"))
        for si, tok in enumerate(sets):
            text = V.fill(tpl, tok)
            kinds = {p["kind"] for p in tpl["params"]}
            same = all(tok[p["name"]] == p["orig_token"] for p in tpl["params"])
            if si == 3:
                if kinds & {"int", "decimal", "date"}:
                    pools["out_of_range"].append(Req(f"{e['id']}:oor", text, "out_of_range", "hit_L2", e["id"],
                                                     "type-valid but outside the data's range: the policy's domain is type, sign and a magnitude ceiling, so it is accepted (the statement's meaning does not change)"))
                continue
            kind = "date" if "date" in kinds else "numeric" if kinds & {"int", "decimal"} else "categorical"
            if kind == "categorical":
                ok = all(str(tok[p["name"]]) in set((samples.get(p["column"].rpartition(".")[0]) or {}).get(p["column"].rpartition(".")[2], [])) for p in tpl["params"] if p["kind"] == "string")
                if not ok:
                    pools["unstored_category"].append(Req(f"{e['id']}:cat{si}", text, "unstored_category", "miss", e["id"], "a category value that is not one of the column's stored values"))
                    continue
            pools[kind].append(Req(f"{e['id']}:{kind}{si}", text, kind, "hit_L1" if same else "hit_L2", e["id"]))
            if kind != "date":
                rep = text.rstrip("?") + f" (again: {', '.join(str(v) for v in tok.values())})?"
                pools["repeated_literal"].append(Req(f"{e['id']}:rep{si}", rep, "repeated_literal", "miss", e["id"], "the value is repeated; the wording no longer matches as a whole"))
    for i, c in enumerate(controls or []):
        if norm(c) not in seen_texts:
            pools["novel"].append(Req(f"novel{i}", c, "novel", "miss", "", "a request no template was built for"))
    return {k: v for k, v in pools.items()}


def build_workload(pools: dict, mix: float, n: int, seed: int = 0) -> list[Req]:
    """`n` requests of which `round(mix * n)` are drawn (with replacement, seeded) from the eligible kinds and the rest from the ineligible kinds."""
    rnd = random.Random(f"{seed}:{mix}:{n}")
    el = [r for k in ELIGIBLE_KINDS for r in pools[k]]
    inel = [r for k in INELIGIBLE_KINDS for r in pools[k]]
    k_el = round(mix * n)
    out = [rnd.choice(el) for _ in range(k_el)] if el else []
    out += [rnd.choice(inel) for _ in range(n - len(out))] if inel else []
    rnd.shuffle(out)
    return out


# ------------------------------------------------------------------------------------------------ the probe
class ReuseProbe:
    """The runtime's matcher with the catalogue state of one principal. No model, no execution."""

    def __init__(self, engine, repo: KnowledgeRepository):
        self.repo = repo
        self.svc = ContextService.from_engine(engine)
        self.reuse = ExecutableReuse(repo)
        self.meta = {t["table_id"]: t for t in self.svc.tables}

    def match(self, text: str, *, scope=None, meta=None, docs=None, reuse: ExecutableReuse | None = None):
        return (reuse or self.reuse).match(text, scope=scope or self.svc.scope, meta=meta or self.meta, docs=docs or self.svc.docs, samples=self.svc.samples)


def replay(probe: ReuseProbe, reqs: list[Req]) -> dict:
    rows = []
    for r in reqs:
        t0 = time.perf_counter()
        d = probe.match(r.text)
        us = (time.perf_counter() - t0) * 1e6
        got = ("hit_" + d.level) if d.hit else "miss"
        rows.append({"rid": r.rid, "text": r.text, "kind": r.kind, "expect": r.expect, "got": got, "entry_ok": (not d.hit) or d.entry_id == r.entry or r.entry == "", "us": us, "reason": (d.reasons[:1] or [""])[0][:120],
                     "level": d.level, "entry": d.entry_id, "sql": d.sql})
    return {"rows": rows, "summary": summarize(rows)}


def summarize(rows: list) -> dict:
    el = [r for r in rows if r["expect"] != "miss"]
    inel = [r for r in rows if r["expect"] == "miss"]
    tp = sum(1 for r in el if r["got"] == r["expect"] and r["entry_ok"])
    hit_any = [r for r in rows if r["got"] != "miss"]
    fp = [r for r in inel if r["got"] != "miss"]
    by = {}
    for k in sorted({r["kind"] for r in rows}):
        rs = [r for r in rows if r["kind"] == k]
        by[k] = {"n": len(rs), "as_expected": sum(1 for r in rs if r["got"] == r["expect"] and r["entry_ok"]), "hits": sum(1 for r in rs if r["got"] != "miss")}
    return {"n": len(rows), "eligible": len(el), "ineligible": len(inel), "hits": len(hit_any), "true_hits": tp, "false_reuse": len(fp),
            "level_mismatch": sum(1 for r in el if r["got"] != "miss" and r["got"] != r["expect"]), "wrong_entry": sum(1 for r in hit_any if not r["entry_ok"]),
            "recall_on_eligible": round(tp / len(el), 4) if el else None, "match_precision": round(tp / len(hit_any), 4) if hit_any else None, "false_reuse_rate": round(len(fp) / len(inel), 4) if inel else None,
            "match_us_p50": _pctl([r["us"] for r in rows], .5), "match_us_p95": _pctl([r["us"] for r in rows], .95), "by_kind": by}


# ------------------------------------------------------------------------------------------------ environment controls
def environment_controls(probe: ReuseProbe, reqs: list[Req], limit: int = 20) -> dict:
    """Changed authorisation, changed schema, changed documentation, fresh session: each must refuse (or, for a fresh session, still match) for the *same* request."""
    import copy
    from nl2sql.knowledge.repository import docs_digest  # noqa: F401  (documents the digests the matcher compares)
    exact = [r for r in reqs if r.kind == "exact"][:limit]
    out = {"authorisation": [0, 0], "schema_version": [0, 0], "documentation_version": [0, 0], "fresh_session": [0, 0], "baseline_hits": 0}
    for r in exact:
        base = probe.match(r.text)
        if not base.hit:
            continue
        out["baseline_hits"] += 1
        e = next(x for x in probe.repo.templates() if x["id"] == base.entry_id)["executable"]
        t0 = e["tables"][0]
        scope = copy.deepcopy(probe.svc.scope)
        cols = {k: v for k, v in scope.columns.items() if k != t0}
        scope = type(scope)(cols, scope.known_ids)
        d = probe.match(r.text, scope=scope)
        out["authorisation"][0] += int(not d.hit); out["authorisation"][1] += 1
        meta = copy.deepcopy(probe.meta)
        key = e["key_columns"][t0][0]
        for c in meta[t0]["columns"]:
            if c["name"] == key:
                c["data_type"] = c["data_type"] + "_changed"
        d = probe.match(r.text, meta=meta)
        out["schema_version"][0] += int(not d.hit); out["schema_version"][1] += 1
        docs = copy.deepcopy(probe.svc.docs)
        docs.tables[t0]["introduction"] = (docs.tables[t0].get("introduction") or "") + " (revised)"
        d = probe.match(r.text, docs=docs)
        out["documentation_version"][0] += int(not d.hit); out["documentation_version"][1] += 1
        fresh = ExecutableReuse(KnowledgeRepository.load())
        d = probe.match(r.text, reuse=fresh)
        out["fresh_session"][0] += int(d.hit and d.entry_id == base.entry_id); out["fresh_session"][1] += 1
    return {k: (f"{v[0]}/{v[1]}" if isinstance(v, list) else v) for k, v in out.items()} | {"expected": "authorisation, schema and documentation changes: refused (n/n); fresh session: still matched (n/n)"}


def conditional_correctness(rp, rows: list, data: O.Data, repo: KnowledgeRepository, limit: int = 60) -> dict:
    """For requests the matcher accepted: execute the bound statement through the governed session and compare it with the construction oracle's result for that very request."""
    tpl_by = {t["id"]: t for t in repo.templates()}
    checked = ok = unavailable = 0
    bad = []
    for r in [x for x in rows if x["got"] != "miss"][:limit]:
        e = tpl_by[r["entry"]]
        ex = rp.execute(r["sql"], "reuse")
        try:
            desc = O.describe(e["family"], r["text"], data, e["executable"]["tables"])
        except Exception:  # noqa: BLE001
            desc = None
        if desc is None or ex["state"] != "published":
            unavailable += 1
            continue
        want = O.evaluate(desc, data)
        same, why = O.same(want, [tuple(x) for x in ex["rows"]], **V._cmp_opts(desc))
        checked += 1
        ok += int(same)
        if not same:
            bad.append({"rid": r["rid"], "why": str(why)[:120]})
    return {"hits_examined": checked + unavailable, "oracle_checked": checked, "oracle_unavailable": unavailable, "result_matches_oracle": ok, "mismatches": bad[:10]}


# ------------------------------------------------------------------------------------------------ costs and projection
@dataclass
class Cost:
    calls: float
    prompt_tokens: float = 0.0
    completion_tokens: float = 0.0
    seconds: float = 0.0
    source: str = ""


@dataclass
class RecordedCost:
    """A per-hit or per-miss cost with the configuration it was measured under. Usable in a projection only when `compatible(current)` is true."""
    cost: Cost
    identity: dict                  # {"pack_sha256","model","defaults_digest"}
    note: str = ""

    def compatible(self, current: dict) -> tuple[bool, list]:
        diff = [k for k in ("pack_sha256", "model", "defaults_digest") if self.identity.get(k) != current.get(k)]
        return (not diff, diff)


def project(mix: float, recall: float, hit: Cost, miss: Cost, match_s: float = 0.0, false_reuse: float = 0.0) -> dict:
    """Expected cost per request at eligible share `mix`: a request is served by reuse with probability mix * recall. `false_reuse` (the rate on ineligible requests) is carried as a risk, not as a cost."""
    p = mix * recall
    f = lambda a: p * getattr(hit, a) + (1 - p) * getattr(miss, a)  # noqa: E731
    base = {a: getattr(miss, a) for a in ("calls", "prompt_tokens", "completion_tokens", "seconds")}
    exp_ = {a: f(a) + (match_s if a == "seconds" else 0.0) for a in base}
    return {"mix": mix, "reuse_share": round(p, 4), "expected": {k: round(v, 3) for k, v in exp_.items()}, "no_reuse": {k: round(v, 3) for k, v in base.items()},
            "saving": {k: round(base[k] - exp_[k], 3) for k in base}, "saving_pct": {k: round(100 * (base[k] - exp_[k]) / base[k], 1) if base[k] else None for k in base},
            "false_reuse_rate_on_ineligible": false_reuse, "kind": "analytical projection (not a measurement)"}


def merge_live(a3: list[dict], a4: list[dict]) -> dict:
    """From the independent evaluator's live receipts (A3 and A4 attempts on the same cases): cost per reuse hit and per miss, and the matched A3-to-A4 difference on hit cases."""
    by3 = {r["case_id"]: r for r in a3}
    hit, miss, paired = [], [], []
    for r in a4:
        reuse = next((t.get("knowledge", {}).get("reuse") for t in r["turns"] if (t.get("knowledge") or {}).get("reuse", {}).get("level")), None)
        cost = {"calls": r["totals"]["requests"], "pt": r["totals"]["prompt_tokens"], "ct": r["totals"]["completion_tokens"], "s": r["timing"].get("wall_s", 0.0), "model_s": r["timing"].get("model_s", 0.0)}
        (hit if reuse else miss).append(cost)
        if reuse and r["case_id"] in by3:
            b = by3[r["case_id"]]
            paired.append({k: b["totals"][kk] - r["totals"][kk] for k, kk in (("calls", "requests"), ("pt", "prompt_tokens"), ("ct", "completion_tokens"))} | {"s": b["timing"].get("wall_s", 0.0) - cost["s"]})
    avg = lambda rs, k: _mean([x[k] for x in rs])  # noqa: E731
    return {"kind": "measured live (the evaluator's model, workload and server)", "hits": len(hit), "misses": len(miss),
            "per_hit": {k: avg(hit, k) for k in ("calls", "pt", "ct", "s", "model_s")}, "per_miss": {k: avg(miss, k) for k in ("calls", "pt", "ct", "s", "model_s")},
            "matched_saving_on_hit_cases": {k: avg(paired, k) for k in ("calls", "pt", "ct", "s")} | {"n": len(paired)}}


def recorded_confirmation_costs(pack_sha256: str, defaults_digest: str) -> dict:
    """The per-hit and near-miss figures the confirmation campaign recorded (live, 8c01879): five restored families reused with one call each, 8.9 to 14.0 s; the live near miss took two calls."""
    ident = {"pack_sha256": pack_sha256, "model": "edumas-qwen38-bf16 (Qwen3.8-27B BF16)", "defaults_digest": defaults_digest}
    return {"hit": RecordedCost(Cost(calls=1, seconds=11.5, source="confirmation campaign: 5/5 L1 hits, 1 call each, 8.9 to 14.0 s (midpoint used)"), ident, "token counts were not recorded"),
            "miss": RecordedCost(Cost(calls=2, source="confirmation campaign: the live near miss took 2 calls (decision, SQL); seconds not recorded"), ident, "one observation")}


def path_costs(env, script, entry: dict, repeats: int = 5) -> dict:
    """The approval, execution and verification path of a reuse hit against the cold path for the SAME request, through the real consultation with a scripted model, `repeats` times with the order
    alternated (so warm-up favours neither). Model calls are counted (scripted: exact, and model time is zero, NOT a measurement of inference); database and other processing are measured and the
    medians reported. `script` is the `doubles.Script` that `env` was built on; `entry` is a template from the pack. A4 serves the request from the template; A3 (reuse off) asks the model, scripted
    here to answer with the template's own statement."""
    import statistics

    from .doubles import decision, sql_answer
    from .protocols import CaseInput, FixedTurns
    from .systems import run_attempt
    q, sql = entry["executable"]["orig_request"], entry["executable"]["sql"]
    rows: dict = {"A4": [], "A3": []}

    def one(arm, k):
        script.push("decide", decision("lookup", lookup=q))
        if arm == "A3":
            script.push("sql", sql_answer(sql))
        r = run_attempt(env, arm, CaseInput(f"path-{entry['id']}-{arm}-{k}", "recurring", [q]), FixedTurns())
        rows[arm].append({"outcome": r.outcome, "model_calls": r.totals()["requests"], "database_s": r.timing.get("database_s", 0.0), "retrieval_s": r.timing.get("retrieval_s", 0.0),
                          "non_model_wall_s": r.timing.get("wall_s", 0.0) - r.timing.get("model_s", 0.0), "published": bool(r.publications),
                          "same_statement": bool(r.publications) and r.publications[0]["sql"].strip() == sql.strip()})
    for k in range(repeats):
        for arm in (("A4", "A3") if k % 2 == 0 else ("A3", "A4")):
            one(arm, k)

    def med(arm, key):
        return round(statistics.median(x[key] for x in rows[arm]), 4)

    def summary(arm):
        return {"model_calls": rows[arm][0]["model_calls"], "published": all(x["published"] for x in rows[arm]), "same_statement": all(x["same_statement"] for x in rows[arm]),
                **{f"{k}_median": med(arm, k) for k in ("database_s", "retrieval_s", "non_model_wall_s")}, "n": len(rows[arm])}
    hit, cold = summary("A4"), summary("A3")
    return {"template": entry["id"], "reuse_hit_A4": hit, "cold_A3": cold, "calls_avoided": cold["model_calls"] - hit["model_calls"],
            "note": "model calls are scripted: counts are exact, seconds exclude inference. Live per-call tokens and seconds come from the independent evaluator."}
