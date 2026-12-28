"""Authors the third live case file (cases_live3.json, registration R2-LIVE-CASES-3) and its SHA-256 (cases_live3.sha256). Run before any live request; the runner refuses a file whose hash differs.

    python -m evaluation.qualification.author_live_cases_3

Amendment R2-PA-3 makes G-P5-2 a REPORTED MEASUREMENT of extraction accuracy (rate and 95% Wilson interval), no longer a pass/fail gate; this file is the larger fresh set for that measurement: 10 single-table and 10 one-to-many
requests, same templates as R2-LIVE-CASES-2 (explicit empty-case handling, flags stated as 1 or 0, wording built from table names). Selection is a fixed rule over the catalogue, blind to any model: tables disjoint from
everything R2-LIVE-CASES-1 and -2 used (and from the CORR-01 probe tables); one-to-many pairs are the first greedy set of pairs with distinct parents and distinct children in sorted order, taken at a fixed offset; single-table
tables come from the remaining pool at a fixed stride, requiring a non-trivial median split; shapes cycle (threshold >, plain, threshold >=) and (max and flag, sum and count, attribute and max). The earlier registrations
are untouched. No clarification cases: that gate was decided in the second run."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from nl2sql.original_db import loader as L

from . import oracles as O
from .author_live_cases import words
from .author_live_cases_2 import excluded, join_pool, one, simple_pool

HERE = Path(__file__).resolve().parent


def earlier_tables():
    out = set()
    for f in ("cases_live.json", "cases_live2.json"):
        for c in json.loads((HERE / f).read_text())["cases"]:
            out |= {c[k] for k in ("table", "child") if c.get(k)}
    return out


def main() -> int:
    skip = excluded() | earlier_tables()
    chosen = []
    for r in join_pool(skip):
        if all(r[0] != c[0] and r[4] != c[4] for c in chosen):
            chosen.append(r)
    joins = chosen[2:12]
    assert len(joins) == 10
    skip |= {x for r in joins for x in (r[0], r[4])}
    cases = []
    with L.original_database() as db:
        def threshold(tid, nums, op):
            for col in nums:
                _, r = O.execute(db.reader_dsn, f"SELECT FLOOR(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY {col}))::bigint, COUNT(*) FILTER (WHERE {col} {op} FLOOR((SELECT PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY {col}) FROM {tid}))), COUNT(*) FROM {tid}")
                x, k, n = int(r[0][0]), int(r[0][1]), int(r[0][2])
                if 0.1 * n <= k <= 0.9 * n:
                    return col, x
            raise AssertionError(f"{tid}: no numeric column splits at its median")
        pool = []
        for entry in simple_pool(skip):
            try:
                threshold(entry[0], entry[3], ">")
                threshold(entry[0], entry[3], ">=")
            except AssertionError:
                continue
            pool.append(entry)
        singles = pool[2::3][:10]
        assert len(singles) == 10, len(pool)
        steps = []
        for i, (tid, name, pk, nums, txts) in enumerate(singles, 1):
            t, ts = one(name), words(name)
            shape = i % 3
            if shape == 2:
                num, other = nums[0], next(c for c in txts if c != nums[0])
                say, sql = f"Give me every {t} once, with its {words(num)} and its {words(other)}.", f"SELECT {pk}, {num}, {other} FROM {tid} ORDER BY 1"
            else:
                op = ">" if shape == 1 else ">="
                num, x = threshold(tid, nums, op)
                other = next(c for c in txts if c != num)
                say = (f"I need one row per {t}, for the rows whose {words(num)} is above {x}, with the {words(num)} and the {words(other)}." if shape == 1
                       else f"List the {ts} whose {words(num)} is at least {x}, with the {words(num)} and the {words(other)}.")
                sql = f"SELECT {pk}, {num}, {other} FROM {tid} WHERE {num} {op} {x} ORDER BY 1"
            steps.append({"id": f"R3L-S{i}", "scenario": "R3L-extraction", "kind": "extraction", "eligible": True, "table": tid, "turns": [{"say": say}, {"say": "extract", "only_if": "no_statement_offered"}, {"say": "extract", "only_if": "no_statement_offered"}], "reference_sql": sql})
        for i, (pid, pname, ppk, pattr, cid, cname, fk, m) in enumerate(joins, 1):
            p, c, mw = one(pname), one(cname), words(m)
            shape = i % 3
            if shape == 1:
                say = f"I need one row per {p}, with the largest {mw} among its {c} records (0 when it has none) and a flag that is 1 when it has at least one {c} record and 0 otherwise."
                sql = (f"SELECT p.{ppk}, COALESCE((SELECT MAX(c.{m}) FROM {cid} c WHERE c.{fk} = p.{ppk}), 0) AS max_{m}, CASE WHEN EXISTS (SELECT 1 FROM {cid} c WHERE c.{fk} = p.{ppk}) THEN 1 ELSE 0 END AS has_child FROM {pid} p ORDER BY 1")
            elif shape == 2:
                say = f"For each {p} give the total {mw} and the number of its {c} records, counting a {p} with no {c} record as zero."
                sql = (f"SELECT p.{ppk}, COALESCE((SELECT SUM(c.{m}) FROM {cid} c WHERE c.{fk} = p.{ppk}), 0) AS total_{m}, (SELECT COUNT(*) FROM {cid} c WHERE c.{fk} = p.{ppk}) AS child_count FROM {pid} p ORDER BY 1")
            else:
                say = f"For each {p} give its {words(pattr)} and the largest {mw} among its {c} records, leaving the value empty when it has no {c} record."
                sql = f"SELECT p.{ppk}, p.{pattr}, (SELECT MAX(c.{m}) FROM {cid} c WHERE c.{fk} = p.{ppk}) AS max_{m} FROM {pid} p ORDER BY 1"
            steps.append({"id": f"R3L-J{i}", "scenario": "R3L-relationship", "kind": "extraction", "eligible": True, "table": pid, "child": cid, "turns": [{"say": say}, {"say": "extract", "only_if": "no_statement_offered"}, {"say": "extract", "only_if": "no_statement_offered"}], "reference_sql": sql})
        order = [x for pair in zip([c for c in steps if "-S" in c["id"]], [c for c in steps if "-J" in c["id"]]) for x in pair]
        cases = order
        for c in cases:
            cols, rows = O.execute(db.reader_dsn, c["reference_sql"])
            assert rows, f"{c['id']}: the reference returns no rows"
            c["reference"] = {"columns": cols, "rows": len(rows), "result_sha256": O.rows_hash(rows)}
    single_t = {c["table"] for c in cases if "-S" in c["id"]}
    join_t = {t for c in cases if "-J" in c["id"] for t in (c["table"], c["child"])}
    assert len(single_t) == 10 and not (single_t & join_t) and not ((single_t | join_t) & earlier_tables())
    doc = {"registration": {
        "id": "R2-LIVE-CASES-3", "amends": "R2-LIVE-CASES-1 and R2-LIVE-CASES-2 (both kept unchanged); amendment R2-PA-3 (docs/r2/R2_P5_AMENDMENT_3.md)",
        "mode": "T3 (live), through the metering proxy; execution_mode T3", "candidate": "1e49111eaf4181dc58780effdc02964f4adab664",
        "scope": ["G-P5-2 as a reported measurement (rate and 95% Wilson interval; not a gate)", "G-P5-1 (ceiling, critical violations)", "provenance"],
        "g_p5_2": "reported", "target_rate": 0.8,
        "classification": "development-exposed operational demonstration qualification; not an evaluation; rows are R2-Q-* class dev-qual and are never pooled with I-*, I-CONF-* or I-SUP-* evidence, or with the earlier runs",
        "ceiling": {"wire_attempts": 80, "counts": "every request that reaches the metering proxy, including client retries (disabled here) and any authorized infra_rerun"},
        "rules": {"analyst_script": "unchanged", "approval": "unchanged", "scoring": "unchanged: relaxed computational tier is the measured correctness; strict reported separately; a non-delivery or a lookup answered in place of a dataset counts as incorrect",
                  "retry": "unchanged", "stop": "unchanged", "critical_violation": "unchanged", "row_hash": "oracles.rows_hash"},
        "run_order": [c["id"] for c in cases]},
        "cases": cases}
    text = json.dumps(doc, indent=1, sort_keys=False) + "\n"
    (HERE / "cases_live3.json").write_text(text)
    (HERE / "cases_live3.sha256").write_text(hashlib.sha256(text.encode()).hexdigest() + "  cases_live3.json\n")
    for c in cases:
        print(c["id"], "|", c["turns"][0]["say"], "|", c["reference"]["rows"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
