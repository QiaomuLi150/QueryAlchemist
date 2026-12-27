"""Does the output-column reader of the projection check name a statement's columns the way PostgreSQL does?  (no model)

Ground truth: PostgreSQL's own result description for `SELECT * FROM (<statement>) q LIMIT 0`, for every Dataset A reference statement (10,000) and every gold statement of the development and validation splits of
Datasets B and C (the loader returns no other split). `output_names()` reads the same names from the SQL text alone. Also reported: statements whose columns the reader declines to
name (a star): the projection check then makes no static claim and the result-metadata check decides after execution.

Mutation control of the check itself (`--mutate`): for each statement a contract is derived from its own columns (first column = key, the rest = features) and the check must (a) pass the
statement, (b) flag it when a feature is dropped, (c) flag it when an unrequested column is added (only for an established projection).

    QA_ORIGINAL_ASSETS_DIR=... python evaluation/tools/projection_extractor_check.py --out FILE.json"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from nl2sql.consultation import contract as CT                                      # noqa: E402
from nl2sql.original_db import identity as ID                                       # noqa: E402
from nl2sql.original_db.loader import original_database                             # noqa: E402


def statements(assets: Path) -> list:
    """Dataset A in full, and the gold statements of the development and validation splits of B and C (the loader returns no other split: nothing reserved is read)."""
    from nl2sql.knowledge.construct import corpus as C
    a = C.load_assets(assets)
    out = [("A", r["question_id"], r["sql"]) for r in a["A"]]
    out += [(tag, sc["scenario_id"], sc["gold_sql"]) for tag, key in (("B", "B"), ("C", "C")) for sc in a[key] if sc.get("gold_sql")]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--assets", default=str(ID.assets_dir() or ""))
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    stm = statements(Path(a.assets))
    agree = collections.Counter()
    bad, unread, mut = [], 0, collections.Counter()
    with original_database() as db:
        con = psycopg.connect(db.reader_dsn, options="-c default_transaction_read_only=on -c statement_timeout=20000", autocommit=True)
        for tag, sid, sql in stm:
            s = sql.strip().rstrip(";")
            try:
                with con.cursor() as cur:
                    cur.execute(f"SELECT * FROM ({s}) AS _q LIMIT 0")
                    truth = [d.name for d in cur.description]
            except psycopg.Error:
                agree[tag + ":not_executable"] += 1
                continue
            got = CT.output_names(s)
            if got is None:
                unread += 1
                agree[tag + ":unreadable"] += 1
                continue
            names = [n for n, _ in got]
            ok = [x.lower() for x in names] == [x.lower() for x in truth]
            agree[tag + (":agree" if ok else ":differ")] += 1
            if not ok and len(bad) < 12:
                bad.append({"id": sid, "sql": s[:160], "postgres": truth, "reader": names})
            if ok and len(truth) >= 2:                                           # mutation control: contract from the statement's own columns
                spec = {"grain_key": [f"x.t.{truth[0]}"], "features": [{"name": c, "definition": "", "sources": []} for c in truth[1:]], "target": {"description": "", "source": ""}}
                mut["contracts"] += 1
                mut["own_statement_passes"] += not [f for f in CT.projection_findings(s, spec) if f.severity == "defect"]
                if len(truth) >= 3:
                    drop = {**spec, "features": spec["features"] + [{"name": "zz_not_returned", "definition": "", "sources": []}]}
                    mut["missing_feature_tried"] += 1
                    mut["missing_feature_flagged"] += any(f.code == "projection_missing" for f in CT.projection_findings(s, drop))
                    short = {**spec, "features": spec["features"][:-1]}
                    mut["extra_column_tried"] += 1
                    mut["extra_column_flagged"] += any(f.code == "projection_extra" for f in CT.projection_findings(s, short))
        con.close()
    tot = {t: sum(v for k, v in agree.items() if k.startswith(t + ":")) for t in "ABC"}
    out = {"statements": len(stm), "by_source": dict(agree), "reader_declines_to_name_columns": unread, "differences": bad, "mutation_control": dict(mut), "totals": tot,
           "note": "ground truth = PostgreSQL's result description; Dataset A and the development/validation splits of B and C only"}
    Path(a.out).write_text(json.dumps(out, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k != "differences"}, indent=1))
    print("differences:", json.dumps(bad[:6], indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
