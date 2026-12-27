"""Build the institutional knowledge pack from the exposed construction corpus (offline; no model call; disposable PostgreSQL).

    QA_ORIGINAL_ASSETS_DIR=/path/to/assets python scripts/build_knowledge.py [--out nl2sql/knowledge/data] [--holdout-family B:topic:type ...]

`--holdout-family` removes the topics of the named scenario families from the Type B recipes (used to build a development-qualification pack that has never seen them)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nl2sql.knowledge.construct.build import build  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "nl2sql" / "knowledge" / "data"))
    ap.add_argument("--assets", default=None)
    ap.add_argument("--holdout-family", action="append", default=[])
    ap.add_argument("--max-verify", type=int, default=None)
    a = ap.parse_args()
    out = build(a.out, a.assets, holdout_families=tuple(a.holdout_family), max_verify=a.max_verify)
    print(json.dumps(out["report"]["executable"], indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
