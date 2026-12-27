"""Summarise a Stage 3A campaign directory (wf_*.json + model_requests.json) into tables: workflow outcomes, model usage, retrieval sufficiency by stage, estimator accuracy,
failures. Reads only what the campaign wrote; nothing here touches the database or a model.

    python evaluation/live/summarize.py DIR [--md out.md]"""
from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path


def load(d: Path):
    wf = {p.stem[3:]: json.loads(p.read_text()) for p in sorted(d.glob("wf_*.json")) if not p.name.endswith(".incomplete.json")}
    req = json.loads((d / "model_requests.json").read_text())
    return wf, req


def usage(req: dict, workflow: str | None = None) -> dict:
    a = [x for x in req["attempts"] if workflow is None or x["workflow"] == workflow]
    ok = [x for x in a if x["outcome"] == "ok"]
    return {"requests": len(a), "failed": len(a) - len(ok), "prompt": sum(x["prompt_tokens"] for x in ok), "completion": sum(x["completion_tokens"] for x in ok), "latency_s": round(sum(x["latency_s"] for x in a), 1)}


def stages(w: dict) -> dict:
    """Retrieval coverage by stage for one workflow/probe scenario: single first retrieval, the deterministic progressive loop (first gather), after model-directed retrieval (last gather of
    the first turn), after clarification (last gather of the last turn that has one). Tables only (the references name them); columns and paths where the scenario has them."""
    first = w["turns"][0] if w.get("turns") else None
    if not first or not first["gathers"]:
        return {}
    g = first["gathers"]
    cov = lambda x: (x or {})  # noqa: E731
    out = {"single": cov(g[0].get("single_retrieval_coverage")), "deterministic": cov(g[0].get("coverage")), "model_directed": cov(g[-1].get("coverage"))}
    last = next((t for t in reversed(w["turns"][1:]) if t["gathers"]), None)
    out["after_clarification"] = cov(last["gathers"][-1].get("coverage")) if last else {}
    out["retrieve_actions"] = sum(1 for t in w["turns"][:1] if t["action"] == "retrieve") + (len(g) - 1)
    out["stop_reasons"] = [x["stop_reason"] for x in g]
    out["insufficient_first"] = not g[0]["sufficient"]
    return out


def table(rows: list, cols: list) -> str:
    out = ["| " + " | ".join(cols) + " |", "| " + " | ".join("---" for _ in cols) + " |"]
    out += ["| " + " | ".join(str(r.get(c, "")) for c in cols) + " |" for r in rows]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--md", default=None)
    a = ap.parse_args()
    wf, req = load(Path(a.dir))
    md = [f"# Campaign summary: {a.dir}", "", "## Model usage", "", json.dumps(req["totals"]), ""]
    rows = []
    for k, w in wf.items():
        st = w.get("statement") or {}
        cmp = st.get("comparison") or {}
        u = usage(req, k)
        seq = " > ".join(f"{t['action'] or 'ERR'}" for t in w.get("turns", []))
        rows.append({"workflow": k, "actions": seq, "requests": u["requests"], "failed": u["failed"], "prompt_tok": u["prompt"], "compl_tok": u["completion"], "latency_s": u["latency_s"],
                     "statement": "yes" if st.get("delivered") else ("offered" if st else "no"), "strict": cmp.get("correct_strict", ""), "relaxed": cmp.get("correct_relaxed", ""),
                     "stops": ",".join(str(t["stop_reason"]) for t in w.get("turns", []))})
    md += ["## Workflows", "", table(rows, ["workflow", "actions", "stops", "requests", "failed", "prompt_tok", "compl_tok", "latency_s", "statement", "strict", "relaxed"]), ""]
    rr = []
    for k, w in wf.items():
        s = stages(w)
        if s.get("single"):
            f = lambda x: f"{x.get('tables_found', '?')}/{x.get('tables_required', '?')}"  # noqa: E731
            rr.append({"id": k, "single": f(s["single"]), "deterministic": f(s["deterministic"]), "model_directed": f(s["model_directed"]), "after_clarification": f(s["after_clarification"]) if s["after_clarification"] else "",
                       "paths_single": s["single"].get("paths_all"), "paths_final": s["model_directed"].get("paths_all"), "pack_tokens": s["model_directed"].get("pack_tokens"),
                       "stops": ",".join(s["stop_reasons"]), "first_insufficient": s["insufficient_first"]})
    if rr:
        md += ["## Retrieval by stage (required tables found / required)", "", table(rr, ["id", "single", "deterministic", "model_directed", "after_clarification", "paths_single", "paths_final", "pack_tokens", "stops", "first_insufficient"]), ""]
    est = [(e["estimated"], e["actual"]) for w in wf.values() for t in w.get("turns", []) for e in t.get("estimate_vs_actual", []) if e["actual"]]
    if est:
        ratios = [a_ / e for e, a_ in est]
        md += ["## Token estimator against the server's count", "", f"n={len(est)}, actual/estimated mean {statistics.mean(ratios):.3f}, min {min(ratios):.3f}, max {max(ratios):.3f}; the estimate never under-counted: {all(e >= a_ for e, a_ in est)}", ""]
    fails = [x for x in req["attempts"] if x["outcome"] != "ok"]
    if fails:
        md += ["## Failed requests", "", table([{"workflow": x["workflow"], "turn": x["turn"], "path": x["path"], "outcome": x["outcome"], "latency_s": x["latency_s"]} for x in fails], ["workflow", "turn", "path", "outcome", "latency_s"]), ""]
    lat = [x["latency_s"] for x in req["attempts"] if x["outcome"] == "ok"]
    if lat:
        by = {}
        for x in req["attempts"]:
            if x["outcome"] == "ok":
                by.setdefault(x["path"], []).append(x["latency_s"])
        md += ["## Latency (successful requests)", "", f"median {statistics.median(lat):.1f}s, p90 {sorted(lat)[int(0.9 * (len(lat) - 1))]:.1f}s, max {max(lat):.1f}s", "",
               table([{"path": p, "n": len(v), "median_s": round(statistics.median(v), 1), "max_s": max(v)} for p, v in sorted(by.items())], ["path", "n", "median_s", "max_s"]), ""]
    text = "\n".join(md)
    if a.md:
        Path(a.md).write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
