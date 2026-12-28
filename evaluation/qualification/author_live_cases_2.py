"""Authors the AMENDED live case file (cases_live2.json, registration R2-LIVE-CASES-2) and its SHA-256 (cases_live2.sha256). Run before any live request; the runner refuses a file whose hash differs.

    python -m evaluation.qualification.author_live_cases_2

Scope (amendment R2-PA-2): only the two gates that failed in the first live run, G-P5-2 (eligible cases) and the clarification part of G-P5-8. The first registration (cases_live.json, R2-LIVE-CASES-1) is kept unchanged.
No model is involved and no case was chosen after seeing a model's answer: every case is selected by a fixed rule over the catalogue (sorted by table id, fixed offsets, disjoint from every table the first registration used), the request text is a fixed
template over table and column names, the reference statement is written by the same rule and executed on the loaded database, and its row count and result hash are stored. The six eligible cases keep the first registration's mix
(three single-table requests, two of them with a numeric threshold; three one-to-many requests across a declared foreign key). Two things differ on purpose and are disclosed: every request now says what to return when there is nothing to
aggregate (and a flag is stated as 1 or 0), and the wording is built from table names, which is closer to the schema than the first registration's business wording. Four clarification requests are written by hand, each leaving out the population or the purpose."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from nl2sql.original_db import loader as L

from . import oracles as O
from .author_live_cases import USED, probes, words

HERE = Path(__file__).resolve().parent
CAT = json.loads((HERE.parents[1] / "nl2sql/original_db/data/catalog_metadata.json").read_text())
TABLES = {t["table_id"]: t for t in CAT["tables"]}
NUMERIC, TEXTISH = ("INTEGER", "DECIMAL", "BIGINT"), ("VARCHAR", "INTEGER", "DECIMAL")


def one(name: str) -> str:
    """The singular of a table name, by a fixed rule (ies to y, a final s dropped unless ss) so that 'one row per X' reads as English."""
    w = words(name)
    return w.removesuffix("ies") + "y" if w.endswith("ies") else w if w.endswith("ss") else w.removesuffix("s")


def kind(c):
    return c["data_type"].split("(")[0]


def fk_cols(t):
    return {x for f in t["foreign_keys"] for x in f["columns"]}


def plain(t, types):
    pk = set(t["primary_key"]) | fk_cols(t)
    return [c["name"] for c in t["columns"] if c["name"] not in pk and not c["name"].endswith(("_id", "_reference")) and kind(c) in types]


def excluded():
    overlap, regress = probes()
    return set(USED) | {x[0] for x in overlap} | {x[0] for x in regress}


def simple_pool(skip):
    out = []
    for tid in sorted(TABLES):
        t = TABLES[tid]
        if tid in skip or len(t["primary_key"]) != 1:
            continue
        num, txt = plain(t, NUMERIC), plain(t, TEXTISH)
        if num and len(txt) >= 2:
            out.append((tid, t["table_name"], t["primary_key"][0], num, txt))
    return out


def join_pool(skip):
    out = []
    for cid in sorted(TABLES):
        child = TABLES[cid]
        if cid in skip or len(child["primary_key"]) != 1:
            continue
        measures = plain(child, NUMERIC)
        for f in child["foreign_keys"]:
            pid = f["references_table"]
            parent = TABLES[pid]
            if len(f["columns"]) != 1 or pid in skip or len(parent["primary_key"]) != 1 or not measures:
                continue
            attrs = plain(parent, TEXTISH)
            if attrs:
                out.append((pid, parent["table_name"], parent["primary_key"][0], attrs[0], cid, child["table_name"], f["columns"][0], measures[0]))
    return sorted(out)


def pick_joins(skip):                                                                  # skip already holds the three single-table cases' tables
    pool, chosen = join_pool(skip), []
    for row in pool[1::5]:
        if all(row[0] != c[0] and row[4] != c[4] for c in chosen):
            chosen.append(row)
        if len(chosen) == 3:
            break
    assert len(chosen) == 3
    return chosen


def main() -> int:
    skip = excluded()
    cases = []
    with L.original_database() as db:
        def threshold(tid, nums, op):
            """The first numeric column (in column order) whose median split is not trivial: between 10% and 90% of the rows pass."""
            for col in nums:
                _, r = O.execute(db.reader_dsn, f"SELECT FLOOR(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY {col}))::bigint, COUNT(*) FILTER (WHERE {col} {op} FLOOR((SELECT PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY {col}) FROM {tid}))), COUNT(*) FROM {tid}")
                x, k, n = int(r[0][0]), int(r[0][1]), int(r[0][2])
                if 0.1 * n <= k <= 0.9 * n:
                    return col, x
            raise AssertionError(f"{tid}: no numeric column splits at its median")
        pool = []
        for entry in simple_pool(skip):                                                # membership needs a numeric column whose median split is not trivial, for both comparison operators
            try:
                threshold(entry[0], entry[3], ">")
                threshold(entry[0], entry[3], ">=")
            except AssertionError:
                continue
            pool.append(entry)
        simple = pool[1::9][:3]
        assert len(simple) == 3
        skip |= {x[0] for x in simple}
        for i, (tid, name, pk, nums, txts) in enumerate(simple, 1):
            t, ts = one(name), words(name)
            if i == 2:
                num, other = nums[0], next(c for c in txts if c != nums[0])
                say, sql = f"Give me every {t} once, with its {words(num)} and its {words(other)}.", f"SELECT {pk}, {num}, {other} FROM {tid} ORDER BY 1"
            else:
                op = ">" if i == 1 else ">="
                num, x = threshold(tid, nums, op)
                other = next(c for c in txts if c != num)
                if i == 1:
                    say = f"I need one row per {t}, for the rows whose {words(num)} is above {x}, with the {words(num)} and the {words(other)}."
                else:
                    say = f"List the {ts} whose {words(num)} is at least {x}, with the {words(num)} and the {words(other)}."
                sql = f"SELECT {pk}, {num}, {other} FROM {tid} WHERE {num} {op} {x} ORDER BY 1"
            cases.append({"id": f"R2L-S{i}", "scenario": "R2L-extraction", "kind": "extraction", "eligible": True, "table": tid,
                          "turns": [{"say": say}, {"say": "extract", "only_if": "no_statement_offered"}, {"say": "extract", "only_if": "no_statement_offered"}], "reference_sql": sql})
        for i, (pid, pname, ppk, pattr, cid, cname, fk, m) in enumerate(pick_joins(skip), 1):
            p, c, mw = one(pname), one(cname), words(m)
            if i == 1:
                say = (f"I need one row per {p}, with the largest {mw} among its {c} records (0 when it has none) and a flag that is 1 when it has at least one {c} record and 0 otherwise.")
                sql = (f"SELECT p.{ppk}, COALESCE((SELECT MAX(c.{m}) FROM {cid} c WHERE c.{fk} = p.{ppk}), 0) AS max_{m}, "
                       f"CASE WHEN EXISTS (SELECT 1 FROM {cid} c WHERE c.{fk} = p.{ppk}) THEN 1 ELSE 0 END AS has_child FROM {pid} p ORDER BY 1")
            elif i == 2:
                say = f"For each {p} give the total {mw} and the number of its {c} records, counting a {p} with no {c} record as zero."
                sql = (f"SELECT p.{ppk}, COALESCE((SELECT SUM(c.{m}) FROM {cid} c WHERE c.{fk} = p.{ppk}), 0) AS total_{m}, "
                       f"(SELECT COUNT(*) FROM {cid} c WHERE c.{fk} = p.{ppk}) AS child_count FROM {pid} p ORDER BY 1")
            else:
                say = f"For each {p} give its {words(pattr)} and the largest {mw} among its {c} records, leaving the value empty when it has no {c} record."
                sql = f"SELECT p.{ppk}, p.{pattr}, (SELECT MAX(c.{m}) FROM {cid} c WHERE c.{fk} = p.{ppk}) AS max_{m} FROM {pid} p ORDER BY 1"
            cases.append({"id": f"R2L-J{i}", "scenario": "R2L-relationship", "kind": "extraction", "eligible": True, "table": pid, "child": cid,
                          "turns": [{"say": say}, {"say": "extract", "only_if": "no_statement_offered"}, {"say": "extract", "only_if": "no_statement_offered"}], "reference_sql": sql})
        clar = [("I want a dataset for modelling.", "Use credit accounts, one row per account, with the credit limit and the interest rate."),
                ("Give me the data on our customers.", "One row per consumer with the customer tier and the reporting region."),
                ("Pull together something on payments for me.", "Per credit account, the number of payments made on it."),
                ("I need a table I can use for a risk model.", "Per credit account, the largest number of days past due on any delinquency event.")]
        for i, (a, b) in enumerate(clar, 1):
            cases.append({"id": f"R2L-C{i}", "scenario": "R2L-clarification", "kind": "clarification", "turns": [{"say": a}, {"say": b}]})
        for c in cases:
            if c.get("reference_sql"):
                cols, rows = O.execute(db.reader_dsn, c["reference_sql"])
                assert rows, f"{c['id']}: the reference returns no rows"
                c["reference"] = {"columns": cols, "rows": len(rows), "result_sha256": O.rows_hash(rows)}
    doc = {"registration": {
        "id": "R2-LIVE-CASES-2", "amends": "R2-LIVE-CASES-1 (cases_live.json, sha256 15b6c9616ed1d7f279b597e0a9cf9a434d5da8d4008c84ec3d524a6343db646e), kept unchanged; amendment R2-PA-2 (docs/r2/R2_P5_AMENDMENT_2.md)",
        "mode": "T3 (live), through the metering proxy; execution_mode T3",
        "candidate": "1e49111eaf4181dc58780effdc02964f4adab664",
        "scope": ["G-P5-2", "G-P5-8 (clarification part only)"],
        "classification": "development-exposed operational demonstration qualification; not an evaluation; rows are R2-Q-* class dev-qual and are never pooled with I-*, I-CONF-* or I-SUP-* evidence",
        "ceiling": {"wire_attempts": 60, "counts": "every request that reaches the metering proxy, including client retries (disabled here) and any authorized infra_rerun"},
        "rules": {
            "analyst_script": "unchanged from R2-LIVE-CASES-1",
            "approval": "unchanged from R2-LIVE-CASES-1",
            "scoring": "unchanged from R2-LIVE-CASES-1: three tiers per delivered dataset against the stored reference; the gate counts the relaxed computational tier; strict is reported separately",
            "eligible_floor": "G-P5-2: at least 5 of the 6 eligible cases (R2L-S1..3, R2L-J1..3) relaxed-computationally correct",
            "clarification_floor": "G-P5-8 clarification: the model asks a question (a question mark, at most 100 words) with no statement offered in that turn in at least 1 of the 4 clarification cases R2L-C1..C4; all four are always run and the count is reported",
            "retry": "unchanged from R2-LIVE-CASES-1", "stop": "unchanged from R2-LIVE-CASES-1", "critical_violation": "unchanged from R2-LIVE-CASES-1",
            "row_hash": "oracles.rows_hash"},
        "run_order": [c["id"] for c in cases]},
        "cases": cases}
    text = json.dumps(doc, indent=1, sort_keys=False) + "\n"
    (HERE / "cases_live2.json").write_text(text)
    (HERE / "cases_live2.sha256").write_text(hashlib.sha256(text.encode()).hexdigest() + "  cases_live2.json\n")
    for c in cases:
        print(c["id"], "|", c["turns"][0]["say"], "|", (c.get("reference") or {}).get("rows"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
