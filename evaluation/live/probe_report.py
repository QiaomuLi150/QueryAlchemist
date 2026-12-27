"""Aggregate the Stage 3A retrieval probe (phase B): did the model improve on the deterministic progressive loop, and how good is the insufficiency signal?

For each development scenario (first message only): required tables found by (i) one retrieval, (ii) the deterministic progressive loop, (iii) after model-directed retrieval within the turn.
Also: how often the model chose to retrieve at all, and how the pack's insufficiency flag and the model's own choice (retrieve / ask) relate to a missing required table.
The misses are listed with the message so that each can be classified, by hand and labelled as one person's judgement, as NOT_IN_MESSAGE or RETRIEVAL_FAILURE.

    python evaluation/live/probe_report.py DIR"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def main(d: Path) -> int:
    rows = []
    for p in sorted(d.glob("wf_P_*.json")):
        w = json.loads(p.read_text())
        t = w["turns"][0]
        if not t["gathers"]:
            rows.append({"id": w["id"], "error": t.get("stop_reason"), "action": t.get("action")})
            continue
        g = t["gathers"]
        single = g[0].get("single_retrieval_coverage") or {}
        det = g[0].get("coverage") or {}
        model = g[-1].get("coverage") or {}
        rows.append({"id": w["id"][2:], "need": single.get("tables_required"), "single": single.get("tables_found"), "det": det.get("tables_found"), "model": model.get("tables_found"),
                     "single_all": single.get("tables_all"), "det_all": det.get("tables_all"), "model_all": model.get("tables_all"), "paths_single": single.get("paths_all"), "paths_model": model.get("paths_all"),
                     "action": t["action"], "stop": t["stop_reason"], "retrievals": len(g) - 1, "insufficient_first": not g[0]["sufficient"], "missing_single": single.get("missing_tables"),
                     "missing_model": model.get("missing_tables"), "pack_tokens": model.get("pack_tokens"), "message": t["analyst"], "model_calls": t["model_calls"], "failed_turn": t["stop_reason"] == "model_unavailable"})
    ok = [r for r in rows if "need" in r and not r["failed_turn"]]
    n = len(ok)
    pct = lambda x: f"{100 * x / n:.1f}%" if n else "n/a"  # noqa: E731
    frac = lambda k: f"{100 * sum(r[k] for r in ok) / max(1, sum(r['need'] for r in ok)):.1f}%"  # noqa: E731
    out = [f"scenarios run: {len(rows)}; analysed (model answered): {n}; model unavailable: {sum(1 for r in rows if r.get('failed_turn'))}"]
    if n:
        out += [f"all required tables: single retrieval {sum(r['single_all'] for r in ok)}/{n} ({pct(sum(r['single_all'] for r in ok))}); deterministic loop {sum(r['det_all'] for r in ok)}/{n}; after model-directed retrieval {sum(r['model_all'] for r in ok)}/{n} ({pct(sum(r['model_all'] for r in ok))})",
                f"share of required tables found: single {frac('single')}; deterministic {frac('det')}; model-directed {frac('model')}",
                f"relationship paths complete: single {sum(bool(r['paths_single']) for r in ok)}/{n}; after model {sum(bool(r['paths_model']) for r in ok)}/{n}",
                f"model chose to retrieve in {sum(1 for r in ok if r['retrievals'] > 0)}/{n} scenarios; actions: " + json.dumps({a: sum(1 for r in ok if r['action'] == a) for a in sorted({r['action'] for r in ok})}),
                f"model-directed retrieval improved coverage in {sum(1 for r in ok if r['model'] > r['single'])} scenarios, worsened in {sum(1 for r in ok if r['model'] < r['single'])}"]
        miss = [r for r in ok if not r["single_all"]]
        flag = [r for r in ok if r["insufficient_first"]]
        tp = sum(1 for r in ok if r["insufficient_first"] and not r["single_all"])
        out += [f"insufficiency flag: raised in {len(flag)}/{n}; precision {tp}/{len(flag) or 1} = {100 * tp / max(1, len(flag)):.1f}%; recall {tp}/{len(miss) or 1} = {100 * tp / max(1, len(miss)):.1f}%",
                f"model asked a question (stop clarification) in {sum(1 for r in ok if r['stop'] == 'clarification')}; of the {len(miss)} scenarios with a missing table, the model retrieved in {sum(1 for r in miss if r['retrievals'] > 0)}, asked in {sum(1 for r in miss if r['stop'] == 'clarification')}",
                f"pack tokens median {sorted(r['pack_tokens'] for r in ok)[n // 2]}", "", "MISSES (single retrieval) for classification:"]
        for r in miss:
            out.append(f"- {r['id']} missing {r['missing_single']} -> after model {r['missing_model']} | action {r['action']} | {r['message'][:260]!r}")
    text = "\n".join(out)
    (d / "probe_report.txt").write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
