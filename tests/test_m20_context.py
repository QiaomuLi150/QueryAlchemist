"""Track B adaptive relational context: deterministic, no LLM, no network. Real-PostgreSQL value-discovery test is opt-in/auto-skipped
when the pgserver binaries are not found (set QA_PG_BIN to override)."""
import os
import socket
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from nl2sql.pgtemp import default_pg_bin

from nl2sql.diag.arms import render_schema
from nl2sql.m20 import context as C
from nl2sql.m20.context import ContextConfig, Signal, SchemaIndex, adaptive_context, build_context, expand_context, unconditional_graph_expand


def T(tid, cols, pk, fks=(), nullable=()):
    return {"table_id": tid, "schema_name": tid.split(".")[0], "primary_key": [pk],
            "columns": [{"name": c, "data_type": ty, **({"nullable": True} if c in nullable else {})} for c, ty in cols],
            "foreign_keys": [{"columns": [c], "references_table": r, "references_columns": [rc], "constraint_name": f"fk_{tid}_{c}"} for c, r, rc in fks]}


TABLES = [
    T("shop.customers", [("customer_id", "integer"), ("customer_name", "text"), ("region", "text"), ("segment", "text")], "customer_id"),
    T("shop.orders", [("order_id", "integer"), ("customer_id", "integer"), ("order_status", "text"), ("order_total", "numeric")], "order_id",
      [("customer_id", "shop.customers", "customer_id")], nullable=("customer_id",)),
    T("shop.order_items", [("item_id", "integer"), ("order_id", "integer"), ("product_id", "integer"), ("quantity", "integer")], "item_id",
      [("order_id", "shop.orders", "order_id"), ("product_id", "shop.products", "product_id")]),
    T("shop.products", [("product_id", "integer"), ("product_name", "text"), ("category", "text"), ("supplier_id", "integer")], "product_id",
      [("supplier_id", "shop.suppliers", "supplier_id")]),
    T("shop.suppliers", [("supplier_id", "integer"), ("supplier_name", "text"), ("country", "text")], "supplier_id"),
    T("shop.shipments", [("shipment_id", "integer"), ("order_id", "integer"), ("carrier", "text")], "shipment_id", [("order_id", "shop.orders", "order_id")]),
    T("hr.employees", [("employee_id", "integer"), ("employee_name", "text"), ("department", "text")], "employee_id"),
    T("hr.payroll_runs", [("payroll_id", "integer"), ("employee_id", "integer"), ("gross_pay", "numeric")], "payroll_id", [("employee_id", "hr.employees", "employee_id")]),
    T("ops.audit_logs", [("log_id", "integer"), ("event_name", "text")], "log_id"),
]
ADAPT = ContextConfig(full_schema_cap_tokens=0)        # force the adaptive path on this small schema


def test_small_schema_returns_full_schema_identical_to_d0():
    samples = {"shop.customers": {"region": ["EU", "US"]}}
    ctx = build_context("How many orders per customer region?", TABLES, samples, budget_tokens=4000)
    assert ctx.full_schema and ctx.text == render_schema(TABLES, samples) and ctx.sufficient and ctx.expansions == 0
    assert set(ctx.tables) == {t["table_id"] for t in TABLES}
    assert ctx.tokens == C.approx_tokens(ctx.text) and "full schema fits" in ctx.steps[0]


def test_full_schema_not_used_when_over_cap_or_budget():
    ctx = build_context("How many orders per customer region?", TABLES, {}, budget_tokens=4000, config=ContextConfig(full_schema_cap_tokens=50))
    assert not ctx.full_schema and len(ctx.tables) < len(TABLES)


def test_selective_selection_bridges_only_between_anchors_and_no_distractors():
    q = "What is the total quantity of order items for each supplier country?"
    ctx = adaptive_context(q, TABLES, {}, budget_tokens=4000, config=ADAPT)
    assert "shop.order_items" in ctx.tables and "shop.suppliers" in ctx.tables
    assert "shop.products" in ctx.tables and ctx.roles["shop.products"] == "bridge"       # on the FK path order_items -> products -> suppliers
    assert not any(t.startswith(("hr.", "ops.")) for t in ctx.tables)
    assert "shop.shipments" not in ctx.tables                                               # neighbour of orders, no question term names it


def test_neighbour_added_only_on_unresolved_term_evidence():
    one = ContextConfig(full_schema_cap_tokens=0, anchor_k=1, min_anchors=1, use_mentions=False)     # one anchor: neighbours can only come from evidence
    base = build_context("How many order items have quantity above five?", TABLES, {}, config=one)
    assert base.tables == ["shop.order_items"]
    with_term = build_context("How many order items per product?", TABLES, {}, config=one)          # child-grain cue: FK column product_id does not explain 'product'
    assert with_term.tables[0] == "shop.order_items" and "shop.products" in with_term.tables and with_term.roles["shop.products"] == "neighbour"
    assert any(e.kind == "neighbour" and "shop.products" in e.tables for e in with_term.evidence)
    plain = build_context("How many order items mention a product?", TABLES, {}, config=one)         # no grain cue: the FK column resolves the term
    assert plain.tables == ["shop.order_items"]


def test_explicit_table_mention_is_an_anchor():
    ctx = build_context("List order items together with suppliers", TABLES, {}, config=ADAPT)
    assert {"shop.order_items", "shop.suppliers"} <= set(ctx.tables)


def test_cardinality_evidence_and_fanout_warning():
    ctx = build_context("What is the total order total per customer region?", TABLES, {}, config=ADAPT)
    kinds = {e.kind for e in ctx.evidence}
    assert "join" in kinds and "fanout" in kinds
    assert "shop.orders.customer_id -> shop.customers.customer_id (N:1, nullable FK" in ctx.text
    assert "FAN-OUT shop.customers 1:N shop.orders" in ctx.text
    ctx2 = build_context("List customers in each region", TABLES, {}, config=ADAPT)
    assert not any(e.kind == "fanout" for e in ctx2.evidence)                                # no aggregate cue, no warning


def test_one_to_one_edge_detected():
    tabs = [T("a.person", [("pid", "integer"), ("nm", "text")], "pid"), T("a.passport", [("pid", "integer"), ("num", "text")], "pid", [("pid", "a.person", "pid")])]
    e = SchemaIndex(tabs).edges[0]
    assert "1:1" in C._edge_note(SchemaIndex(tabs), e, True)[0] and C._edge_note(SchemaIndex(tabs), e, True)[1] == ""


def test_columns_reduced_for_wide_tables_but_keys_kept():
    cols = [("id", "integer"), ("parent_id", "integer")] + [(f"c{i}", "text") for i in range(30)] + [("special_flag", "text")]
    tabs = [T("w.wide", cols, "id", [("parent_id", "w.parent", "id")]), T("w.parent", [("id", "integer"), ("label", "text")], "id")]
    ctx = build_context("count wide rows by special flag", tabs, {}, config=ADAPT)
    shown = ctx.columns["w.wide"]
    assert "special_flag" in shown and "id" in shown and "parent_id" in shown and len(shown) <= 13
    assert "more columns not shown" in ctx.text


def test_hard_budget_is_enforced_with_drop_order():
    q = "What is the total order total per customer region and supplier country for each carrier?"
    big = build_context(q, TABLES, {}, config=ADAPT, budget_tokens=4000)
    small = build_context(q, TABLES, {}, config=ADAPT, budget_tokens=max(60, big.tokens // 3))
    assert small.tokens <= max(60, big.tokens // 3) or "budget_exceeded" in small.insufficiency
    assert small.tokens < big.tokens and any(s.startswith("budget:") for s in small.steps)
    assert small.sufficient is False and any(x.startswith("budget_dropped") for x in small.insufficiency) or small.tokens <= big.tokens


def test_insufficiency_signals_and_expand():
    # 'payroll' names a table of another FK component; with only the shop tables selected, the anchors become disconnected
    ctx = build_context("How many orders and how many payroll runs?", TABLES, {}, config=ADAPT)
    assert any(x.startswith("disconnected_anchors") for x in ctx.insufficiency) and not ctx.sufficient
    nxt = expand_context(ctx, "disconnected", TABLES, config=ADAPT)
    assert nxt is not ctx and nxt.expansions == ctx.expansions + 1 and "no_expansion_possible" in nxt.steps[-1]      # no FK path exists: reported, not invented


def test_expand_missing_identifier_adds_table_and_bridge_and_does_not_mutate():
    ctx = build_context("How many orders were placed?", TABLES, {}, config=ADAPT)
    assert "shop.suppliers" not in ctx.tables
    before = (list(ctx.tables), ctx.text, list(ctx.steps))
    nxt = expand_context(ctx, "missing_identifier:supplier_name", TABLES, config=ADAPT)
    assert "shop.suppliers" in nxt.tables and "shop.products" in nxt.tables and nxt.roles["shop.suppliers"] == "expanded"
    assert before == (ctx.tables, ctx.text, ctx.steps)
    assert nxt.tokens > ctx.tokens


def test_expand_full_schema_when_it_fits():
    ctx = build_context("How many orders were placed?", TABLES, {}, config=ADAPT)
    full = expand_context(ctx, Signal("full_schema"), TABLES, budget_tokens=4000, config=ADAPT)
    assert full.full_schema and set(full.tables) == {t["table_id"] for t in TABLES}
    too_small = expand_context(ctx, Signal("full_schema"), TABLES, budget_tokens=10, config=ADAPT)
    assert not too_small.full_schema


def test_deterministic():
    q = "total quantity of order items per supplier country"
    a, b = adaptive_context(q, TABLES, {}, config=ADAPT), adaptive_context(q, TABLES, {}, config=ADAPT)
    assert (a.text, a.tables, a.steps, a.insufficiency) == (b.text, b.tables, b.steps, b.insufficiency)


def test_unconditional_graph_expansion_reference_adds_all_pairwise_paths():
    ix = SchemaIndex(TABLES)
    out = unconditional_graph_expand(ix, ["shop.customers", "shop.suppliers"])
    assert out[:2] == ["shop.customers", "shop.suppliers"] and {"shop.orders", "shop.order_items", "shop.products"} <= set(out)


# ------------------------------------------------------------------ value discovery (injected read-only callable)
def test_value_discovery_is_targeted_bounded_and_authorized_only():
    calls = []

    def run(sql):
        calls.append(sql)
        return ["v"], [["EU"], ["US"]] if "region" in sql else [["x%d" % i] for i in range(40)]
    ctx = build_context("Which customers in the EU region are in the enterprise segment?", TABLES, {}, run_readonly=run, config=ADAPT)
    assert calls and all(c.startswith('SELECT DISTINCT "') and ' LIMIT 13' in c for c in calls)
    assert all('"shop"."customers"' in c for c in calls)                                       # only authorized selected tables
    assert not any("hr" in c or "audit" in c for c in calls)
    assert len(calls) <= ADAPT.max_value_queries and ctx.n_value_queries == len(calls)
    assert "region: EU/US" in ctx.text                                                           # discovered values rendered
    assert not any("segment: x" in ctx.text for _ in [0])                                       # high-cardinality results are not rendered
    assert not any(k in c for c in calls for k in ("customer_id", "order_total"))               # keys / numeric columns never probed


def test_no_callable_means_no_queries_and_only_provided_samples():
    ctx = build_context("customers in the EU region", TABLES, {"shop.customers": {"region": ["EU"]}}, run_readonly=None, config=ADAPT)
    assert ctx.n_value_queries == 0 and "region: EU" in ctx.text


def test_callable_failure_is_contained():
    def run(sql):
        raise RuntimeError("permission denied")
    ctx = build_context("customers in the EU region", TABLES, {}, run_readonly=run, config=ADAPT)
    assert ctx.tables and any("value discovery failed" in s for s in ctx.steps)


def test_discovery_skips_unsafe_identifiers():
    tabs = [T("s.t", [("id", "integer"), ("bad col", "text"), ("region", "text")], "id")]
    seen = []
    build_context("region and bad col", tabs, {}, run_readonly=lambda sql: (seen.append(sql), (["v"], [["a"]]))[1], config=ADAPT)
    assert seen and all("bad col" not in s for s in seen)


def test_discovery_disabled_by_config():
    seen = []
    build_context("customers in the EU region", TABLES, {}, run_readonly=lambda s: (seen.append(s), (["v"], []))[1], config=ContextConfig(full_schema_cap_tokens=0, discover_values=False))
    assert not seen


# ------------------------------------------------------------------ no network / no model
def test_no_network_no_llm(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    ctx = adaptive_context("How many orders per supplier country?", TABLES, {}, config=ADAPT)
    assert ctx.tables and not C.enabled()
    ctx2 = adaptive_context("How many orders per supplier country?", TABLES, {}, config=ADAPT, dense={"shop.orders": .9, "shop.suppliers": .8})
    assert ctx2.tables


def test_feature_flag(monkeypatch):
    monkeypatch.setenv("NL2SQL_M20_CONTEXT", "1")
    assert C.enabled()


def test_dense_scores_fuse_with_bm25():
    q = "Where do the buyers live?"                                       # lexically empty; only the dense signal can anchor it
    none = build_context(q, TABLES, {}, config=ADAPT)
    dense = build_context(q, TABLES, {}, config=ADAPT, dense={"shop.customers": 0.9, "shop.orders": 0.5})
    assert "shop.customers" in dense.tables and "shop.customers" not in none.tables
    assert "no_match" in " ".join(none.insufficiency)


# ------------------------------------------------------------------ real PostgreSQL (opt-in: auto-skipped when no binaries)
def _pg_bin():
    return default_pg_bin()


@pytest.mark.skipif(_pg_bin() is None, reason="no PostgreSQL binaries (set QA_PG_BIN)")
def test_value_discovery_against_real_postgresql():
    import psycopg
    from nl2sql.pgtemp import disposable_postgres
    with TemporaryDirectory(prefix="m20-ctx-pg-") as root, disposable_postgres(Path(root), _pg_bin()) as admin:
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute("CREATE SCHEMA shop; CREATE SCHEMA hr")
            conn.execute("CREATE TABLE shop.customers(customer_id int PRIMARY KEY, customer_name text, region text, segment text)")
            conn.execute("INSERT INTO shop.customers SELECT i, 'name' || i, (ARRAY['EU','US','APAC'])[1 + i % 3], 'seg' || i FROM generate_series(1, 60) i")
            conn.execute("CREATE TABLE hr.payroll_secret(pid int PRIMARY KEY, employee_name text)")
            conn.execute("INSERT INTO hr.payroll_secret VALUES (1, 'x')")
        issued = []

        def run_readonly(sql):
            issued.append(sql)
            with psycopg.connect(admin, autocommit=True) as c:
                c.execute("SET default_transaction_read_only = on")
                cur = c.execute(sql)
                return [d.name for d in cur.description], cur.fetchall()
        authorized = [t for t in TABLES if t["table_id"] in ("shop.customers", "shop.orders")]
        ctx = build_context("Which customers in the EU region?", authorized, {}, run_readonly=run_readonly, config=ADAPT)
        assert "region: APAC/EU/US" in ctx.text                                  # real DISTINCT values from the database
        assert not any("seg" in v for e in ctx.evidence for v in [e.text] if e.kind == "value" and "segment" in e.text)   # 60 distinct: truncated, not rendered
        assert issued and all(s.startswith("SELECT DISTINCT") and "payroll" not in s for s in issued)
