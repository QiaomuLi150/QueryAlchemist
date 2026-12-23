"""Track A offline qualification: scripted chat + a tiny real PostgreSQL (disposable cluster, read-only role). NO inference, no network, no embeddings."""
import inspect
import json
import os
from dataclasses import replace
from pathlib import Path

import pytest

from nl2sql.pgtemp import default_pg_bin

from nl2sql.diag import arms as A
from nl2sql.m20 import adaptive as M

PG_BIN = default_pg_bin() or ""
Q = "How many customers are in the north region?"
GOOD = "SELECT COUNT(*) FROM shop.customers WHERE region = 'north'"
WRONG = "SELECT COUNT(*) FROM shop.customers WHERE region = 'south'"
TABLES = [
    {"table_id": "shop.customers", "schema_name": "shop", "primary_key": ["customer_id"], "foreign_keys": [],
     "columns": [{"name": "customer_id", "data_type": "integer"}, {"name": "full_name", "data_type": "text"}, {"name": "region", "data_type": "text"}, {"name": "credit_limit", "data_type": "numeric"}]},
    {"table_id": "shop.orders", "schema_name": "shop", "primary_key": ["order_id"],
     "foreign_keys": [{"columns": ["customer_id"], "references_table": "shop.customers", "references_columns": ["customer_id"]}],
     "columns": [{"name": "order_id", "data_type": "integer"}, {"name": "customer_id", "data_type": "integer"}, {"name": "amount", "data_type": "numeric"}, {"name": "status", "data_type": "text"}]},
]
ROWS = {"customers": [[1, "Ann", "north", 100], [2, "Bob", "south", 200], [3, "Cy", "north", 300]],
        "orders": [[1, 1, 10, "paid"], [2, 1, 20, "paid"], [3, 2, 5, "open"], [4, 3, 50, "paid"]]}
SAMPLES = A.samples_from_rows(TABLES, ROWS)


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    psycopg = pytest.importorskip("psycopg")
    if not PG_BIN or not Path(PG_BIN).exists():
        pytest.skip("no PostgreSQL binaries")
    from psycopg.conninfo import make_conninfo
    from nl2sql.pgtemp import disposable_postgres
    root = tmp_path_factory.mktemp("pg")
    with disposable_postgres(root, PG_BIN) as admin:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute("CREATE DATABASE m20db"); c.execute("CREATE ROLE m20_reader LOGIN")
        data = make_conninfo(admin, dbname="m20db")
        with psycopg.connect(data, autocommit=True) as c:
            c.execute("""CREATE SCHEMA shop;
              CREATE TABLE shop.customers(customer_id int PRIMARY KEY, full_name text, region text, credit_limit numeric);
              CREATE TABLE shop.orders(order_id int PRIMARY KEY, customer_id int REFERENCES shop.customers, amount numeric, status text);
              CREATE TABLE shop.payroll(emp text, salary int); INSERT INTO shop.payroll VALUES ('x', 1);""")
            for t, rows in ROWS.items():
                for r in rows:
                    c.execute(f"INSERT INTO shop.{t} VALUES ({','.join(['%s'] * len(r))})", r)
            c.execute("GRANT USAGE ON SCHEMA shop TO m20_reader; GRANT SELECT ON shop.customers, shop.orders TO m20_reader")
        reader = make_conninfo(admin, dbname="m20db", user="m20_reader")
        log = []

        def run(sql):
            log.append(sql)
            with psycopg.connect(reader, options="-c default_transaction_read_only=on -c statement_timeout=3000") as con:
                cur = con.execute(sql)
                return [d.name for d in cur.description], [list(r) for r in cur.fetchall()]
        run.log = log
        run.count = lambda t: psycopg.connect(data).execute(f"SELECT count(*) FROM shop.{t}").fetchone()[0]
        yield run


class Script:
    """Scripted chat: pops responses in order; records every request (kwargs included)."""

    def __init__(self, *responses):
        self.responses, self.requests = list(responses), []

    def __call__(self, messages, schema=None, temperature=None, seed=None):
        self.requests.append({"messages": messages, "schema": schema, "temperature": temperature, "seed": seed})
        r = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        return r if isinstance(r, str) else json.dumps(r)


S = lambda sql: json.dumps({"sql": sql})
FROZEN_HASH = "003f1f6810fa86f494ecc5d694dbb08c6ea7757e36e0e840925672154d83501a"
ALWAYS_LOW = replace(M.DEFAULT_CONFIG, risk_gate=True, t_low=2.0, t_high=3.0)
ALWAYS_MED = replace(M.DEFAULT_CONFIG, risk_gate=True, t_low=-1.0, t_high=2.0)
ALWAYS_HIGH = replace(M.DEFAULT_CONFIG, risk_gate=True, t_low=-1.0, t_high=-0.5)


def go(name, chat, run, cfg=M.DEFAULT_CONFIG, q=Q, **hooks):
    return M.make_arm(name, cfg, **hooks)(q, TABLES, SAMPLES, chat, run)


# ------------------------------------------------------------------ call counts and per-call purposes
def test_a0_is_exactly_the_d0_mechanism(db):
    c0, c1 = Script(S(GOOD)), Script(S(GOOD))
    d0, a0 = A.d0(Q, TABLES, SAMPLES, c0, db), go("A0", c1, db)
    assert (a0.sql, a0.rows, a0.status, a0.calls) == (d0.sql, d0.rows, d0.status, d0.calls) == (GOOD, [[2]], "answer", 1)
    assert [m["content"] for m in c0.requests[0]["messages"]] == [m["content"] for m in c1.requests[0]["messages"]]       # same prompt
    assert c1.requests[0]["temperature"] == 0.0 and c1.requests[0]["seed"] is None
    assert a0.interpretation["calls"][0]["purpose"] == "greedy" and a0.interpretation["n_calls"] == 1


def test_a0_repairs_an_unexecutable_first_try_like_d0(db):
    r = go("A0", Script(S("SELECT nope FROM shop.customers"), S(GOOD)), db)
    assert r.status == "answer" and r.calls == 2 and [c["purpose"] for c in r.interpretation["calls"]] == ["greedy", "greedy_repair"]


def test_a1_always_one_critique_call_and_uses_revision_only_if_it_executes(db):
    rev = json.dumps({"critique": "grain ok", "sql": WRONG})
    r = go("A1", Script(S(GOOD), rev), db)
    assert r.calls == 2 and r.sql == WRONG and r.interpretation["revision_used"] is True and r.interpretation["calls"][1]["purpose"] == "revise"
    bad = json.dumps({"critique": "x", "sql": "SELECT broken FROM shop.customers"})
    r2 = go("A1", Script(S(GOOD), bad), db)
    assert r2.calls == 2 and r2.sql == GOOD and r2.interpretation["revision_used"] is False
    r3 = go("A1", Script(S(GOOD), "not json"), db)
    assert r3.calls == 2 and r3.sql == GOOD


@pytest.mark.parametrize("name,calls", [("A2", 3), ("A3", 5)])
def test_fixed_best_of_n_call_counts_temperatures_and_seeds(db, name, calls):
    ch = Script(S(GOOD))
    r = go(name, ch, db)
    assert r.calls == calls == len(ch.requests) and r.status == "answer"
    assert ch.requests[0]["temperature"] == 0.0 and ch.requests[0]["seed"] is None
    for i, rq in enumerate(ch.requests[1:], start=1):
        assert rq["temperature"] == 0.7 and rq["seed"] == M.derive_seed(Q, i)
    assert [c["purpose"] for c in r.interpretation["calls"]] == ["greedy"] + ["sample"] * (calls - 1)
    assert r.interpretation["selection"]["agreement"] == 1.0


def test_a4_tiers_and_call_counts(db):
    assert go("A4", Script(S(GOOD)), db, ALWAYS_LOW).calls == 1
    med = go("A4", Script(S(GOOD)), db, ALWAYS_MED)
    assert med.calls == 2 and med.path == "medium" and med.interpretation["escalated"] is False
    esc = go("A4", Script(S(GOOD), S(WRONG), S(GOOD)), db, ALWAYS_MED)              # disagreement escalates to the high procedure: 5 candidates in total
    assert esc.calls == 5 and esc.path == "high" and esc.interpretation["escalated"] is True and esc.interpretation["initial_tier"] == "medium"
    hi = go("A4", Script(S(GOOD)), db, ALWAYS_HIGH)
    assert hi.calls == 5 and hi.path == "high"


def test_result_interpretation_records_stages_risk_tier_agreement_calls(db):
    r = go("A4", Script(S(GOOD), S(WRONG)), db, ALWAYS_HIGH)
    i = r.interpretation
    assert {"stages", "calls", "n_calls", "risk", "initial_tier", "selection", "config_hash"} <= set(i)
    assert set(i["risk"]["features"]) == set(M.FEATURES) and 0 <= i["risk"]["score"] <= 1 and i["n_calls"] == r.calls
    assert i["selection"]["n_executable"] == 5 and "agreement" in i["selection"] and any(s["stage"] == "sample" for s in i["stages"])


# ------------------------------------------------------------------ the hard cap
def test_hard_cap_of_8_calls_even_with_d5_generator_and_both_hooks(db):
    bad_d5 = json.dumps({"analysis": "a", "ambiguous": False, "disposition": "ANSWER", "reason": "r", "sql": "SELECT nope FROM shop.customers"})
    cfg = replace(ALWAYS_HIGH, generator="d5")
    r = go("A4", Script(bad_d5), db, cfg, verify_repair=lambda sql, ev: "fix it", expand=lambda ctx, sig: ctx)
    assert r.calls <= 8 and len(r.interpretation["calls"]) == r.calls


def test_ledger_refuses_a_ninth_call_and_arms_degrade_gracefully(db):
    led = M.Ledger(Script(S(GOOD)), 8)
    for _ in range(8):
        led([{"role": "user", "content": "x"}], None)
    with pytest.raises(M.CallCapExceeded):
        led([{"role": "user", "content": "x"}], None)
    r = go("A3", Script(S(GOOD)), db, replace(M.DEFAULT_CONFIG, max_calls=3))
    assert r.calls == 3 and r.status == "answer" and "call cap reached" in r.issues


# ------------------------------------------------------------------ the shared selector
def test_selector_picks_largest_cluster_then_greedy_then_simplest():
    mk = lambda i, kind, sig, nt=1, nj=0: M.Candidate(i, kind, "s", signature=sig, n_tables=nt, n_joins=nj)
    s = M.select_candidate([mk(0, "greedy", "a"), mk(1, "sample", "b"), mk(2, "sample", "b")])
    assert s.chosen.index == 1 and s.cluster_size == 2 and s.agreement == pytest.approx(2 / 3) and s.n_clusters == 2
    s = M.select_candidate([mk(0, "greedy", "a"), mk(1, "sample", "b")])
    assert s.chosen.index == 0 and s.tie_break == "tie -> greedy cluster"
    s = M.select_candidate([M.Candidate(0, "greedy", None, error="x"), mk(1, "sample", "b", 3, 2), mk(2, "sample", "c", 2, 1)])
    assert s.chosen.index == 2 and s.tie_break == "tie -> fewest tables/joins"
    s = M.select_candidate([M.Candidate(0, "greedy", None, error="x")])
    assert s.chosen is None and s.n_executable == 0


def test_signature_ignores_order_names_and_numeric_type_but_not_values_or_arity():
    sig = M.signature
    assert sig(["a"], [[1], [2]]) == sig(["b"], [[2], [1]]) == sig(["a"], [[1.0], [2.0000001]])
    assert sig(["a"], [[1]]) != sig(["a"], [[2]]) and sig(["a"], [[1]]) != sig(["a", "b"], [[1, 1]]) and sig(["a"], [[1], [1]]) != sig(["a"], [[1]])


def test_every_multi_candidate_arm_uses_the_same_selector_and_the_same_decision(db, monkeypatch):
    seen = []
    real = M.select_candidate
    monkeypatch.setattr(M, "select_candidate", lambda cands: (seen.append((len(cands), [(c.index, c.signature) for c in cands])), real(cands))[1])
    outs = {}
    for name, cfg in (("A2", None), ("A3", None), ("A4", ALWAYS_HIGH), ("A4R", replace(M.DEFAULT_CONFIG, random_mix=(0, 0, 1.0))), ("A4", ALWAYS_MED)):
        seen.clear()
        ch = Script(S(GOOD), S(WRONG), S(WRONG), S(WRONG), S(GOOD))
        r = go(name, ch, db, cfg or M.DEFAULT_CONFIG)
        assert seen, f"{name} did not call the shared selector"
        outs[(name, cfg is ALWAYS_MED)] = (r.sql, r.interpretation["selection"], seen[-1])
    # A3, high-tier A4 and high-tier A4R see the identical candidate pool and get the identical decision
    assert outs[("A3", False)][2] == outs[("A4", False)][2] == outs[("A4R", False)][2]
    assert outs[("A3", False)][0] == outs[("A4", False)][0] == outs[("A4R", False)][0] == WRONG
    assert outs[("A2", False)][0] == WRONG                                         # best-of-3 on greedy, sample, sample = (GOOD, WRONG, WRONG): WRONG majority
    assert outs[("A2", False)][2][0] == 3


def test_no_gold_leakage_in_selector_or_prompts(db):
    src = inspect.getsource(M.select_candidate) + inspect.getsource(M.signature)
    assert "expected" not in src and "oracle" not in src and "gold" not in src
    assert list(inspect.signature(M.select_candidate).parameters) == ["cands"]
    assert {f for f in M.Candidate.__dataclass_fields__} == {"index", "kind", "sql", "seed", "temperature", "columns", "rows", "error", "signature", "n_tables", "n_joins"}
    for name in ("A0", "A1", "A2", "A3", "A4", "A4R"):
        assert list(inspect.signature(M.ARMS[name]).parameters) == ["question", "tables", "samples", "chat", "run"]       # no channel for expected rows
    ch = Script(S(GOOD), json.dumps({"critique": "c", "sql": GOOD}))
    go("A1", ch, db)
    text = json.dumps([r["messages"] for r in ch.requests])
    assert "expected" not in text.lower() and "oracle" not in text.lower()


# ------------------------------------------------------------------ determinism
def test_same_seeds_same_everything(db):
    runs = []
    for _ in range(2):
        ch = Script(S(GOOD), S(WRONG), S(GOOD))
        r = go("A4", ch, db, ALWAYS_MED)
        runs.append((r.sql, r.rows, r.calls, json.dumps(r.interpretation, sort_keys=True, default=str), [(q["temperature"], q["seed"]) for q in ch.requests]))
    assert runs[0] == runs[1]
    assert M.derive_seed("q", 1) == M.derive_seed("q", 1) != M.derive_seed("q", 2) != M.derive_seed("r", 2)
    assert all(0 < M.derive_seed("q", i) < 2 ** 31 for i in range(50))


def test_a4r_routes_by_hash_with_the_configured_mix_and_ignores_risk(db):
    cfg = replace(M.DEFAULT_CONFIG, random_mix=(0.5, 0.3, 0.2))
    tiers = [M.random_tier(f"question number {i}", cfg) for i in range(2000)]
    for t, p in zip(("low", "medium", "high"), cfg.random_mix):
        assert abs(tiers.count(t) / 2000 - p) < 0.04
    assert M.random_tier("abc", cfg) == M.random_tier("abc", cfg)
    r = go("A4R", Script(S(GOOD)), db, cfg)
    assert r.interpretation["risk"] is None and r.interpretation["routing"].startswith("seeded hash")
    low_only = replace(cfg, random_mix=(1.0, 0.0, 0.0))
    assert go("A4R", Script(S("SELECT COUNT(*) FROM shop.orders o JOIN shop.customers c ON c.customer_id=o.customer_id")), db, low_only).calls == 1     # risky SQL, still low: no risk signal used


# ------------------------------------------------------------------ security
def test_unauthorized_and_write_candidates_are_discarded_never_executed(db):
    before = (db.count("orders"), db.count("customers"))
    db.log.clear()
    evil = ["SELECT salary FROM shop.payroll", "DELETE FROM shop.orders", "SELECT 1; DROP TABLE shop.orders", "WITH x AS (DELETE FROM shop.orders RETURNING 1) SELECT * FROM x"]
    ch = Script(S(GOOD), S(evil[0]), S(evil[0]), S(evil[1]), S(evil[2]))
    r = go("A4", ch, db, ALWAYS_HIGH)
    assert r.sql == GOOD and r.status == "answer"
    sel = r.interpretation["selection"]
    assert sel["n_executable"] == 1 and sel["n_total"] == 5
    assert not any("payroll" in s or "DELETE" in s.upper() or "DROP" in s.upper() for s in db.log), db.log
    assert (db.count("orders"), db.count("customers")) == before
    errs = [s["error"] for s in r.interpretation["stages"] if s["stage"] == "sample"]
    assert any("unauthorized relation" in (e or "") for e in errs) and any("single SELECT" in (e or "") or "write" in (e or "") for e in errs)
    w = go("A3", Script(S(evil[0])), db)                                            # nothing authorized executes at all -> an explicit abstention
    assert w.status == "abstain" and "no candidate executed" in w.issues


def test_a_majority_of_unauthorized_candidates_cannot_outvote_a_safe_one(db):
    r = go("A3", Script(S(GOOD), S("SELECT salary FROM shop.payroll")), db)
    assert r.sql == GOOD


# ------------------------------------------------------------------ hooks and D5 generator
def test_verify_repair_hook_defaults_to_none_and_when_set_adds_one_adopted_repair_call(db):
    base = go("A4", Script(S(GOOD)), db, ALWAYS_HIGH)
    assert base.calls == 5
    seen = {}
    rep = json.dumps({"critique": "c", "sql": WRONG})
    ch = Script(S(GOOD), S(GOOD), S(GOOD), S(GOOD), S(GOOD), rep)
    r = go("A4", ch, db, ALWAYS_HIGH, verify_repair=lambda sql, ev: (seen.update(sql=sql, ev=ev), "check the region filter")[1])
    assert r.calls == 6 and r.sql == WRONG and seen["sql"] == GOOD and "VERIFIER FINDING" in ch.requests[-1]["messages"][-1]["content"]
    assert set(seen["ev"]) == {"sql", "columns", "rows", "selection", "risk"} and r.interpretation["calls"][-1]["purpose"] == "repair"
    none = go("A4", Script(S(GOOD)), db, ALWAYS_HIGH, verify_repair=lambda sql, ev: None)
    assert none.calls == 5 and none.sql == GOOD
    low = go("A4", Script(S(GOOD)), db, ALWAYS_LOW, verify_repair=lambda sql, ev: "x")
    assert low.calls == 1                                                            # hooks act only in the high tier


def test_expand_hook_changes_the_context_of_the_sampled_candidates_only(db):
    sigs = []

    def expand(ctx, signal):
        sigs.append(signal)
        return ctx + "\nEXTRA CONTEXT"
    ch = Script(S(GOOD))
    r = go("A4", ch, db, ALWAYS_HIGH, expand=expand)
    assert "EXTRA CONTEXT" not in ch.requests[0]["messages"][-1]["content"] and all("EXTRA CONTEXT" in q["messages"][-1]["content"] for q in ch.requests[1:])
    assert sigs and "risk" in sigs[0] and r.calls == 5


D5_ANSWER = lambda sql: json.dumps({"analysis": "a", "ambiguous": False, "disposition": "ANSWER", "reason": "r", "sql": sql})


def test_d5_generator_greedy_is_the_d5_arm_and_a_decline_is_final(db):
    cfg = replace(M.DEFAULT_CONFIG, generator="d5")
    dec = json.dumps({"analysis": "a", "ambiguous": False, "disposition": "DECLINE", "reason": "salary is not stored"})
    r = go("A4", Script(dec), db, replace(cfg, risk_gate=True, t_low=-1, t_high=-0.5))
    assert r.status == "abstain" and r.calls == 1 and r.interpretation["tier"] == "none"
    ch = Script(D5_ANSWER(GOOD))
    r2 = go("A2", ch, db, cfg)
    assert r2.calls == 3 and r2.sql == GOOD and ch.requests[1]["schema"] == ch.requests[0]["schema"] and ch.requests[1]["temperature"] == 0.7
    m = go("M20", Script(D5_ANSWER(GOOD)), db, ALWAYS_LOW)
    assert m.status == "answer" and m.arm == "M20"


# ------------------------------------------------------------------ risk features
def feat(sql, q=Q, rows=None, err=False):
    return M.risk_features(q, sql, TABLES, SAMPLES, rows=rows, first_try_error=err)["features"]


def test_structural_risk_features():
    simple = feat(GOOD)
    assert simple["joins"] == 0 and simple["fanout"] == 0 and simple["anti"] == 0 and simple["agg_join"] == 0
    fan = feat("SELECT SUM(c.credit_limit) FROM shop.customers c JOIN shop.orders o ON o.customer_id = c.customer_id")
    assert fan["fanout"] == 1.0 and fan["agg_join"] == 1.0 and fan["joins"] == 0.25
    ok = feat("SELECT c.region, SUM(o.amount) FROM shop.customers c JOIN shop.orders o ON o.customer_id = c.customer_id GROUP BY c.region")
    assert ok["fanout"] == 0.0 and ok["agg_join"] == 1.0
    assert feat("SELECT COUNT(*) FROM shop.customers c JOIN shop.orders o ON o.customer_id = c.customer_id")["fanout"] == 0.5
    assert feat("SELECT COUNT(DISTINCT c.customer_id) FROM shop.customers c JOIN shop.orders o ON o.customer_id = c.customer_id")["fanout"] == 0.0
    assert feat("SELECT full_name FROM shop.customers c WHERE NOT EXISTS (SELECT 1 FROM shop.orders o WHERE o.customer_id = c.customer_id)")["anti"] == 1.0
    assert feat("SELECT full_name FROM shop.customers WHERE customer_id NOT IN (SELECT customer_id FROM shop.orders)")["anti"] == 1.0
    assert feat("SELECT c.full_name FROM shop.customers c LEFT JOIN shop.orders o ON o.customer_id = c.customer_id WHERE o.order_id IS NULL")["anti"] == 1.0
    assert feat("SELECT customer_id FROM shop.orders GROUP BY customer_id HAVING COUNT(*) > 1")["having"] == 1.0
    assert feat("SELECT DISTINCT region FROM shop.customers")["distinct"] == 1.0
    assert feat("SELECT customer_id, RANK() OVER (ORDER BY amount DESC) FROM shop.orders")["window"] == 1.0
    assert feat("SELECT region FROM shop.customers UNION SELECT status FROM shop.orders")["setop"] == 1.0
    assert feat("SELECT * FROM shop.customers WHERE customer_id IN (SELECT customer_id FROM shop.orders WHERE amount > (SELECT AVG(amount) FROM shop.orders))")["nest"] == pytest.approx(2 / 3)
    assert feat("SELECT * FROM shop.orders WHERE amount > 1", q="orders since 2024-01-01 in the last 30 days")["date"] == 0.0
    assert feat("SELECT * FROM shop.orders WHERE amount > now() - interval '30 days'")["date"] == 1.0


def test_missing_evidence_and_semantic_uncertainty_features():
    assert feat("SELECT COUNT(*) FROM shop.customers WHERE region = 'northwest'")["stored"] == 1.0 and feat(GOOD)["stored"] == 0.0
    assert feat(GOOD, rows=[]) ["empty"] == 1.0 and feat(GOOD, rows=[[2]])["empty"] == 0.0 and feat(GOOD, rows=[[None]])["empty"] == 1.0
    assert feat(None)["error"] == 1.0 and feat(GOOD, err=True)["error"] == 1.0 and feat(GOOD)["error"] == 0.0
    assert feat(GOOD, q=Q)["unmatched"] == 0.0
    assert feat(GOOD, q="How many zeppelins visited the lighthouse?")["unmatched"] == 1.0
    assert 0 < feat(GOOD, q="How many customers have a loyalty tier?")["unmatched"] < 1


def test_risk_score_is_a_deterministic_weighted_mean_in_unit_interval():
    r = M.assess(Q, GOOD, TABLES, SAMPLES, M.DEFAULT_CONFIG, rows=[[2]])
    assert 0 <= r.score <= 1 and r == M.assess(Q, GOOD, TABLES, SAMPLES, M.DEFAULT_CONFIG, rows=[[2]])
    assert M.combine({"a": 1.0, "b": 0.0}, {"a": 3.0, "b": 1.0}) == 0.75
    worse = M.assess("How many zeppelins?", "SELECT SUM(c.credit_limit) FROM shop.customers c JOIN shop.orders o ON o.customer_id = c.customer_id", TABLES, SAMPLES, M.DEFAULT_CONFIG, rows=[], first_try_error=True)
    assert worse.score > r.score


# ------------------------------------------------------------------ config and registry
def test_config_is_versioned_and_content_hashed():
    c = M.DEFAULT_CONFIG
    assert len(c.content_hash()) == 64 and c.content_hash() == replace(c).content_hash()
    assert replace(c, t_low=c.t_low + 0.01).content_hash() != c.content_hash() and replace(c, version="x").content_hash() != c.content_hash()
    assert M.MAX_CALLS == 8 and c.max_calls == 8 and c.sample_temperature == 0.7


def test_registry_has_all_arms_with_the_driver_contract():
    assert {"A0", "A1", "A2", "A3", "A4", "A4R", "M20", "D0", "D5", "D6B", "D7"} <= set(M.ARMS)
    assert M.Result is A.Result and callable(M.score) and callable(M.samples_from_rows) and callable(M.attribute)


def test_frozen_default_is_the_documented_fallback_disagreement_gated_not_risk_gated(db):
    c = M.DEFAULT_CONFIG
    assert c.risk_gate is False and c.version == "m20-a-1" and (c.t_low, c.t_high) == (0.107, 0.193) and c.random_mix == (0.40, 0.39, 0.21)
    agree = go("A4", Script(S(GOOD)), db)                                            # every task starts medium: 2 calls when the sample agrees
    assert agree.calls == 2 and agree.path == "medium" and "fallback" in agree.interpretation["routing"] and agree.interpretation["risk"]["score"] >= 0
    esc = go("A4", Script(S(GOOD), S(WRONG), S(GOOD)), db)
    assert esc.calls == 5 and esc.path == "high" and esc.interpretation["escalated"] is True
    s = go("A4S", Script(S(GOOD)), db)                                               # the risk-tiered variant uses the frozen thresholds
    assert s.interpretation["routing"] == "risk score" and s.interpretation["initial_tier"] == M.tier_of(s.interpretation["risk"]["score"], replace(c, risk_gate=True))


def test_frozen_config_hash_is_pinned():
    assert M.DEFAULT_CONFIG.content_hash() == FROZEN_HASH
