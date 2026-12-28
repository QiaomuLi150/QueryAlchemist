"""Authors the pre-registered scripted case file (cases_t2.json) and its SHA-256 (cases_t2.sha256).

Run once, before any scenario test: `python -m evaluation.qualification.author_cases`. Every reference statement is written by hand here, executed on the loaded database, and its result hash and row
count are stored; the statement the scripted endpoint hands back as 'the model's answer' is written differently from the reference, so the oracle is not the thing under test. The reuse cases are chosen by a
fixed rule from the shipped pack (first entries in id order). Requests are plain English, none equal to a shipped template wording except the reuse hits, which are meant to be.
The file is hashed and committed before the tests that read it run (RULE-4); the tests refuse a file whose hash differs."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from nl2sql.knowledge.repository import KnowledgeRepository
from nl2sql.original_db import loader as L

from . import oracles as O

HERE = Path(__file__).resolve().parent
T = lambda n, c: {"table": n, "column": c}                                           # noqa: E731


def feat(name, definition, *sources):
    return {"name": name, "definition": definition, "sources": list(sources)}


def spec(title, objective, population, grain, key, features, target=None, filters=()):
    return {"title": title, "objective": objective, "population": population, "grain": grain, "grain_key": [key], "target": target or {"description": "", "source": ""},
            "features": features, "filters": list(filters), "time_constraints": [], "tables": []}


CASES = [
    # ------------------------------------------------------------------ Q02: single-table extraction, three schemas
    {"id": "Q02-1", "scenario": "Q02", "eligible": True, "request": "I need one row per credit account for the accounts whose limit is above 10000, with the limit and the interest rate.",
     "spec": spec("High-limit credit accounts", "profile accounts with a large credit limit", "credit accounts with a limit above 10000", "one row per credit account", "credit.credit_tradelines.tradeline_id",
                  [feat("credit_limit", "the account's credit limit", "credit.credit_tradelines.credit_limit"), feat("interest_rate", "the account's interest rate", "credit.credit_tradelines.interest_rate")],
                  filters=["credit limit above 10000"]),
     "model_sql": "SELECT t.tradeline_id, t.credit_limit, t.interest_rate FROM credit.credit_tradelines t WHERE t.credit_limit > 10000 ORDER BY t.tradeline_id",
     "reference_sql": "SELECT tradeline_id, credit_limit, interest_rate FROM credit.credit_tradelines WHERE credit_limit - 10000 > 0 ORDER BY 1"},
    {"id": "Q02-2", "scenario": "Q02", "eligible": True, "request": "Give me every consumer once, with their customer tier and reporting region.",
     "spec": spec("Consumer tier and region", "describe consumers by tier and region", "all consumers", "one row per consumer", "core.consumers.consumer_id",
                  [feat("customer_tier", "the consumer's customer tier", "core.consumers.customer_tier"), feat("reporting_region", "the consumer's reporting region", "core.consumers.reporting_region")]),
     "model_sql": "SELECT c.consumer_id, c.customer_tier, c.reporting_region FROM core.consumers c ORDER BY c.consumer_id",
     "reference_sql": "SELECT consumer_id, customer_tier, reporting_region FROM core.consumers ORDER BY consumer_id"},
    {"id": "Q02-3", "scenario": "Q02", "eligible": True, "request": "List the credit score snapshots with a score of at least 700, with the score and the number of recent inquiries.",
     "spec": spec("Strong credit score snapshots", "look at snapshots with a strong score", "score snapshots with a score of at least 700", "one row per score snapshot", "risk.credit_score_snapshots.score_snapshot_id",
                  [feat("credit_score", "the snapshot's credit score", "risk.credit_score_snapshots.credit_score"), feat("recent_inquiry_count", "recent inquiries at the snapshot", "risk.credit_score_snapshots.recent_inquiry_count")],
                  filters=["credit score of at least 700"]),
     "model_sql": "SELECT s.score_snapshot_id, s.credit_score, s.recent_inquiry_count FROM risk.credit_score_snapshots s WHERE s.credit_score >= 700 ORDER BY s.score_snapshot_id",
     "reference_sql": "SELECT score_snapshot_id, credit_score, recent_inquiry_count FROM risk.credit_score_snapshots WHERE NOT (credit_score < 700) ORDER BY 1"},
    # ------------------------------------------------------------------ Q03: multi-table relationships and joins
    {"id": "Q03-1", "scenario": "Q03", "eligible": True, "request": "For each credit account give the limit, the largest days past due on any delinquency event of the account, and a flag for whether it ever had one.",
     "spec": spec("Delinquency per credit account", "early delinquency risk on credit accounts", "all credit accounts", "one row per credit account", "credit.credit_tradelines.tradeline_id",
                  [feat("credit_limit", "the account's credit limit", "credit.credit_tradelines.credit_limit"),
                   feat("max_days_past_due", "the most days past due on any delinquency event of the account", "collections.delinquency_events.days_past_due")],
                  target={"description": "the account has a delinquency event", "source": "collections.delinquency_events.delinquency_id"}),
     "model_sql": ("SELECT t.tradeline_id, t.credit_limit, COALESCE(d.m, 0) AS max_days_past_due, (d.m IS NOT NULL) AS has_delinquency FROM credit.credit_tradelines t "
                   "LEFT JOIN (SELECT tradeline_id, MAX(days_past_due) AS m FROM collections.delinquency_events GROUP BY tradeline_id) d ON d.tradeline_id = t.tradeline_id ORDER BY t.tradeline_id"),
     "reference_sql": ("SELECT t.tradeline_id, t.credit_limit, COALESCE((SELECT MAX(d.days_past_due) FROM collections.delinquency_events d WHERE d.tradeline_id = t.tradeline_id), 0) AS max_days_past_due, "
                       "EXISTS (SELECT 1 FROM collections.delinquency_events d WHERE d.tradeline_id = t.tradeline_id) AS has_delinquency FROM credit.credit_tradelines t ORDER BY 1")},
    {"id": "Q03-2", "scenario": "Q03", "eligible": True, "request": "For each credit account give the total amount paid and the number of payments made on it, counting accounts with no payments as zero.",
     "spec": spec("Payments per credit account", "payment behaviour per account", "all credit accounts", "one row per credit account", "credit.credit_tradelines.tradeline_id",
                  [feat("total_paid", "the sum of the account's payment amounts", "payments.payment_transactions.payment_amount"), feat("payment_count", "the number of payments on the account", "payments.payment_transactions.payment_id")]),
     "model_sql": ("SELECT t.tradeline_id, COALESCE(SUM(p.payment_amount), 0) AS total_paid, COUNT(p.payment_id) AS payment_count FROM credit.credit_tradelines t "
                   "LEFT JOIN payments.payment_transactions p ON p.tradeline_id = t.tradeline_id GROUP BY t.tradeline_id ORDER BY t.tradeline_id"),
     "reference_sql": ("SELECT t.tradeline_id, COALESCE((SELECT SUM(p.payment_amount) FROM payments.payment_transactions p WHERE p.tradeline_id = t.tradeline_id), 0) AS total_paid, "
                       "(SELECT COUNT(*) FROM payments.payment_transactions p WHERE p.tradeline_id = t.tradeline_id) AS payment_count FROM credit.credit_tradelines t ORDER BY 1")},
    {"id": "Q03-3", "scenario": "Q03", "eligible": True, "request": "For each consumer give the customer tier and the best credit score they ever had, leaving the score empty for consumers without a snapshot.",
     "spec": spec("Best score per consumer", "score level by consumer", "all consumers", "one row per consumer", "core.consumers.consumer_id",
                  [feat("customer_tier", "the consumer's customer tier", "core.consumers.customer_tier"), feat("best_score", "the highest credit score among the consumer's snapshots", "risk.credit_score_snapshots.credit_score")]),
     "model_sql": ("SELECT c.consumer_id, c.customer_tier, MAX(s.credit_score) AS best_score FROM core.consumers c LEFT JOIN risk.credit_score_snapshots s ON s.consumer_id = c.consumer_id "
                   "GROUP BY c.consumer_id, c.customer_tier ORDER BY c.consumer_id"),
     "reference_sql": "SELECT c.consumer_id, c.customer_tier, (SELECT MAX(s.credit_score) FROM risk.credit_score_snapshots s WHERE s.consumer_id = c.consumer_id) AS best_score FROM core.consumers c ORDER BY 1"},
    # ------------------------------------------------------------------ CORR-01 mechanism through the real client (a key that is also a feature)
    {"id": "CORR-T2-1", "scenario": "Q02", "eligible": False, "request": "One row per credit account with the account identifier carried as a feature and the credit limit.",
     "spec": spec("Identifier as a feature", "check the contract", "all credit accounts", "one row per credit account", "credit.credit_tradelines.tradeline_id",
                  [feat("tradeline_id", "the account identifier as a feature", "credit.credit_tradelines.tradeline_id"), feat("credit_limit", "the account's credit limit", "credit.credit_tradelines.credit_limit")]),
     "first_sql": "SELECT t.tradeline_id, t.tradeline_id, t.credit_limit FROM credit.credit_tradelines t ORDER BY t.tradeline_id",
     "model_sql": "SELECT t.tradeline_id, t.credit_limit FROM credit.credit_tradelines t ORDER BY t.tradeline_id",
     "reference_sql": "SELECT tradeline_id, credit_limit FROM credit.credit_tradelines ORDER BY 1"},
]


def reuse_cases(repo) -> tuple[list, list]:
    tpl = sorted(repo.templates(), key=lambda e: e["id"])
    exact = [e for e in tpl if not e["executable"]["template"]][:3]
    typed = []
    for e in tpl:
        t = e["executable"]["template"]
        if t and t["params"][0]["kind"] in ("int", "float") and t["params"][0]["domain"].get("min") == 0:
            typed.append(e)
        if len(typed) == 2:
            break
    hits = [{"id": f"Q06-hit-{i + 1}", "kind": "exact", "entry": e["id"], "request": e["executable"]["orig_request"], "reference_sql": e["executable"]["sql"]} for i, e in enumerate(exact)]
    for i, e in enumerate(typed):
        p = e["executable"]["template"]["params"][0]
        v = "1" if p["kind"] == "int" else "1.5"
        sql = e["executable"]["sql"].replace(str(p["orig_token"]), v)
        hits.append({"id": f"Q06-hit-{4 + i}", "kind": "typed", "entry": e["id"], "request": e["executable"]["template"]["orig_request"].replace(p["orig_token"], v), "reference_sql": sql, "value": v})
    base = exact[0]["executable"]["orig_request"]
    p = typed[0]["executable"]["template"]["params"][0]
    negatives = [
        {"id": "Q06-neg-1", "kind": "near_miss", "request": base.replace(" recorded", " stored").replace("What is", "What would be").replace("How many", "Roughly how many") + " Please keep it approximate."},
        {"id": "Q06-neg-2", "kind": "paraphrase", "request": "Tell me, for the whole portfolio, the figure that answers this: " + base[0].lower() + base[1:]},
        {"id": "Q06-neg-3", "kind": "out_of_domain", "request": typed[0]["executable"]["template"]["orig_request"].replace(p["orig_token"], "-7")},
    ]
    return hits, negatives


def main() -> int:
    repo = KnowledgeRepository.load()
    hits, negatives = reuse_cases(repo)
    with L.original_database() as db:
        for c in CASES + hits:
            cols, rows = O.execute(db.reader_dsn, c["reference_sql"])
            assert rows, f"{c['id']}: the reference returns no rows"
            c["reference"] = {"columns": cols, "rows": len(rows), "result_sha256": O.rows_hash(rows)}
            if "model_sql" in c:
                mcols, mrows = O.execute(db.reader_dsn, c["model_sql"])
                assert O.rows_hash(mrows) == c["reference"]["result_sha256"], f"{c['id']}: the scripted statement and the reference differ"
    doc = {"registration": {"id": "R2-T2-CASES-2", "supersedes": {"id": "R2-T2-CASES-1", "file": "cases_t2_v1.json", "sha256": "19154936e266fe22d278c8a81be2838b27b2ee2a82c5e33f07039e6563d396f4", "reason": "the first run of the scenario tests against registration 1 showed that three Q03 reference statements left their output columns unnamed, so the strict tier (exact output names) could not be scored; registration 2 only names those columns in the reference statements, with the specification's feature names; no request, no specification, no scripted statement and no result hash changed"}, "mode": "T2 (scripted endpoint through the real client) and T1", "rules": {
        "scoring": "three tiers per case: strict, relaxed computational, computational counting repeated columns as failure; every attempt counts; no outcome is repaired or re-run",
        "retry": "an infrastructure re-run is allowed once, only for an endpoint failure; it never replaces a scored outcome and counts as a wire attempt",
        "row_hash": "oracles.rows_hash: cells canonicalised by oracles.canon_cell, joined by 0x1F, rows by 0x1E, SHA-256, rows in the query's order",
        "eligible": "the cases with eligible true are the Q02 and Q03 cases (6)"}},
        "cases": CASES, "reuse_hits": hits, "reuse_negatives": negatives}
    text = json.dumps(doc, indent=1, sort_keys=True) + "\n"
    (HERE / "cases_t2.json").write_text(text)
    (HERE / "cases_t2.sha256").write_text(hashlib.sha256(text.encode()).hexdigest() + "  cases_t2.json\n")
    print("cases:", len(CASES), "reuse hits:", len(hits), "negatives:", len(negatives))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
