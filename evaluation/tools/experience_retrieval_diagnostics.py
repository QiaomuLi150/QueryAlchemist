"""Offline diagnostics of experience-reference retrieval on the construction messages (no model, no database). Reproduces the figures quoted in docs/KNOWLEDGE.md and
docs/ARCHITECTURE_DECISIONS.md (ADR-08):

  * own-topic recipe as the top retrieval for construction first messages (in-sample: the recipes were built from these topics);
  * the recipe offer rule (floor, margin) on a grid, measured on topics OTHER than the registered hold-out topics: own-topic offer rate, and the rate at which a neighbouring
    topic's recipe is offered when the topic's own recipe is removed (leave-one-recipe-out);
  * playbook scenario-type accuracy of first-message cue words, two-fold hold-out by topic.

    QA_ORIGINAL_ASSETS_DIR=... python evaluation/tools/experience_retrieval_diagnostics.py --out FILE.json

Only the first messages of the construction scenarios (development and validation splits) are read; nothing reserved is opened."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from nl2sql.knowledge.construct import corpus as C  # noqa: E402
from nl2sql.knowledge.construct.recipes import cue_terms  # noqa: E402
from nl2sql.knowledge.repository import KnowledgeRepository  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    assets = C.load_assets()
    scen = assets["B"] + assets["C"]
    rel = KnowledgeRepository.load()
    both = sorted({s["topic_id"] for s in assets["B"]} & {s["topic_id"] for s in assets["C"]})
    held, calib = set(both[::5][:4]), set(both[2::5][:4])
    hits = {s["scenario_id"]: rel.search(s["initial_user_message"], k=5, kinds=("recipe",), min_score=0) for s in scen}
    top1 = sum(1 for s in scen if hits[s["scenario_id"]] and hits[s["scenario_id"]][0].entry["family"] == s["topic_id"])

    def offered(hs, floor, ratio):
        if not hs or hs[0].score < floor:
            return None
        if len(hs) > 1 and hs[0].score < ratio * hs[1].score:
            return None
        return hs[0]
    grid = []
    for floor in (12, 18, 24, 30):
        for ratio in (1.0, 1.2, 1.4, 1.7):
            own = n = ff = m = 0
            for s in scen:
                hs = hits[s["scenario_id"]]
                if s["topic_id"] not in held:
                    n += 1
                    h = offered(hs, floor, ratio)
                    own += bool(h) and h.entry["family"] == s["topic_id"]
                if s["topic_id"] in calib:
                    m += 1
                    ff += bool(offered([x for x in hs if x.entry["family"] != s["topic_id"]], floor, ratio))
            grid.append({"floor": floor, "margin": ratio, "own_topic_offered": own, "messages": n, "neighbour_offered_when_own_absent": ff, "calibration_messages": m})
    topics = sorted({s["topic_id"] for s in scen})
    fold = {t: i % 2 for i, t in enumerate(topics)}
    ok = tot = 0
    for f in (0, 1):
        cues = cue_terms([s for s in scen if fold[s["topic_id"]] != f])
        for s in scen:
            if fold[s["topic_id"]] != f:
                continue
            words = {w for w in re.findall(r"[a-z]{3,}", s["initial_user_message"].lower())}
            score = {t: sum(1 for w in c if w in words) for t, c in cues.items()}
            best = max(score.items(), key=lambda kv: kv[1])
            tot += 1
            ok += best[0] == s["primary_scenario_type"] and best[1] > 0
    out = {"pack_sha256": rel.manifest["pack_sha256"], "messages": len(scen), "holdout_topics_excluded_from_calibration": sorted(held), "calibration_topics": sorted(calib),
           "recipe_top1_is_own_topic_in_sample": top1, "offer_rule_grid": grid, "selected_rule": {"floor": 18, "margin": 1.4},
           "playbook_type_accuracy_topic_holdout": {"correct": ok, "messages": tot, "types": 12}}
    Path(a.out).write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({k: v for k, v in out.items() if k != "offer_rule_grid"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
