"""E13: the knowledge graph as a deterministic service, separated from the prompt text it used to be compared through.

Earlier comparisons varied inline foreign-key hints and a verbose relationship block in the prompt. This module isolates the graph's two *services*:

  Discovery   G0 no graph-assisted step | G1 adjacency discovery of a missing table | G2 relationship paths and bridge tables, also inside expansions (the published retrieval) |
              G3 reference: unconditional expansion between every anchor pair (the runtime carries it; it is a historical comparator, not requested).
              Implemented as switches on the runtime's own context configuration (`RetrievalService._config`), never by editing the runtime.
  Validation  the runtime's static checker raises findings in families (schema, relationship, arithmetic, time, specification). A validation variant is the set of findings of the families it keeps
              (`configs.VALIDATION`): "without relationship validation" is the same statement judged by the same checker with that family's findings removed. Because it is a filter on findings,
              no variant can execute anything the runtime would not, and the authorisation, read-only role, statement timeout and row cap are untouched.

Connectivity is not relevance. A declared path joins two tables whether or not the question needs them, and a declared key does not by itself preserve a grain or prevent fan-out. The metrics
therefore keep `connected`, `required table present` and `irrelevant expansion` apart, and the mutation controls include statements that are fully declared yet multiply rows.
"""
from __future__ import annotations

import copy
import time
from collections import defaultdict
from dataclasses import dataclass

import sqlglot
from sqlglot import expressions as exp

from nl2sql.consultation import sqlcheck as SC
from nl2sql.consultation.progressive import ProgressiveRetriever
from nl2sql.m20 import context as C
from nl2sql.retrieval.relgraph import RelationalGraph

from .configs import GRAPH, R0, VALIDATION, GraphConfig
from .replay import Replayer, variant_findings
from .retrieval import RetrievalCase, RetrievalService, _mean, _pctl


# ------------------------------------------------------------------------------------------------ discovery
def _edge_specs(joins) -> list:
    """Normalise gold joins to (child-or-from table, columns, other table, columns) tuples."""
    out = []
    for j in joins or ():
        if len(j) == 2 and isinstance(j[0], tuple) and isinstance(j[0][0], str) and isinstance(j[0][1], str):
            (ta, ca), (tb, cb) = j
            out.append((ta, (ca,), tb, (cb,)))
        else:
            out.append((j[0], tuple(j[1]), j[2], tuple(j[3])))
    return out


def _covers(edges: set, spec) -> bool:
    ta, ca, tb, cb = spec
    return (ta, ca, tb, cb) in edges or (tb, cb, ta, ca) in edges or any(e[0] == ta and e[2] == tb and set(ca) <= set(e[1]) and set(cb) <= set(e[3]) or e[0] == tb and e[2] == ta and set(cb) <= set(e[1]) and set(ca) <= set(e[3]) for e in edges)


def _unconditional(svc: RetrievalService, pack, k_paths: int = 2) -> list:
    anchors = [t for t in pack.tables if pack.roles.get(t) in ("anchor", "pinned")]
    return C.unconditional_graph_expand(svc.index, anchors, max_hops=6, paths_per_pair=k_paths)


def discover_one(svc: RetrievalService, case: RetrievalCase, progressive: bool = False, unconditional: bool = False) -> dict:
    t0 = time.perf_counter()
    if progressive:
        pack = ProgressiveRetriever(svc, svc.retrieval_budget(), frozenset(svc.scope.columns)).gather(case.question).pack
    else:
        pack = svc.retrieve(case.question)
    wall = (time.perf_counter() - t0) * 1000
    tables = list(pack.tables)
    if unconditional:
        tables = list(dict.fromkeys(tables + [t for t in _unconditional(svc, pack) if t in svc.scope.columns]))
    sel = set(tables)
    edges = {(e.child, tuple(e.child_cols), e.parent, tuple(e.parent_cols)) for e in svc.graph.edges_among(sel)}
    by_constraint = {e.constraint: e for e in svc.graph.edges}
    path_edges = {(by_constraint[h["constraint"]].child, tuple(by_constraint[h["constraint"]].child_cols), by_constraint[h["constraint"]].parent, tuple(by_constraint[h["constraint"]].parent_cols))
                  for p in pack.join_paths for h in p["hops"] if h["constraint"] in by_constraint}
    specs = _edge_specs(case.gold_joins)
    graph_added = [t for t in tables if pack.roles.get(t) in ("bridge", "neighbour", "expanded") or t not in pack.tables]
    pairs = defaultdict(set)
    for e in svc.graph.edges:
        pairs[frozenset((e.child, e.parent))].add((e.child_cols, e.parent_cols))
    parallel = [s for s in specs if len(pairs.get(frozenset((s[0], s[2])), ())) > 1]
    return {"case_id": case.case_id, "gold": sorted(case.gold_tables), "tables": sorted(sel), "missing": sorted(case.gold_tables - sel), "complete": case.gold_tables <= sel,
            "table_fraction": len(case.gold_tables & sel) / max(1, len(case.gold_tables)), "tokens": pack.tokens, "n_tables": len(sel), "roles": dict(pack.roles),
            "graph_added": graph_added, "graph_added_irrelevant": [t for t in graph_added if t not in case.gold_tables],
            "relationships": len(specs), "relationships_in_edges": sum(1 for s in specs if _covers(edges, s)), "relationships_in_paths": sum(1 for s in specs if _covers(path_edges, s)),
            "parallel_pairs": len(parallel), "parallel_fk_in_edges": sum(1 for s in parallel if _covers(edges, s)),
            "unconnected": list(pack.retrieval.get("unconnected") or []), "connected_all_gold": _connected(svc.graph, case.gold_tables & sel, sel),
            "ms": round(wall, 3), "stop": None}


def _connected(graph: RelationalGraph, need: set, within: set) -> bool:
    need = set(need)
    if len(need) < 2:
        return True
    sub = RelationalGraph([graph.tables[t] for t in within if t in graph.tables])
    return any(need <= comp for comp in sub.components())


def discovery(tables, samples, constraints, cases: list, configs=("G0", "G1", "G2"), progressive: bool = False, docs=None, **kw) -> dict:
    """Run every case through each graph configuration with the published BM25 ranker. Returns per-config rows and a paired summary against G0."""
    rows: dict = {}
    for name in configs:
        g: GraphConfig = GRAPH[name]
        svc = RetrievalService(tables, rcfg=R0, gcfg=g, samples=samples, constraints=constraints, docs=docs, **kw)
        rows[name] = [discover_one(svc, c, progressive, unconditional=g.unconditional) for c in cases]
    return {"rows": rows, "summary": {n: summarize_discovery(rs) for n, rs in rows.items()}, "paired": {n: paired(rows["G0"], rs) for n, rs in rows.items() if "G0" in rows and n != "G0"}}


def summarize_discovery(rows: list) -> dict:
    rel = sum(r["relationships"] for r in rows)
    par = sum(r["parallel_pairs"] for r in rows)
    added = sum(len(r["graph_added"]) for r in rows)
    return {"n": len(rows), "complete_required_tables": _mean([float(r["complete"]) for r in rows]), "relevant_table_recall": _mean([r["table_fraction"] for r in rows]),
            "tokens_mean": _mean([r["tokens"] for r in rows]), "tables_in_pack_mean": _mean([r["n_tables"] for r in rows]),
            "graph_added_tables_mean": _mean([len(r["graph_added"]) for r in rows]), "irrelevant_expansion_share": round(sum(len(r["graph_added_irrelevant"]) for r in rows) / added, 4) if added else None,
            "relationships_in_edges": round(sum(r["relationships_in_edges"] for r in rows) / rel, 4) if rel else None,
            "relationships_in_paths": round(sum(r["relationships_in_paths"] for r in rows) / rel, 4) if rel else None,
            "parallel_fk_listed": round(sum(r["parallel_fk_in_edges"] for r in rows) / par, 4) if par else None, "parallel_pairs": par,
            "gold_connected": _mean([float(r["connected_all_gold"]) for r in rows]), "unconnected_flagged_rate": _mean([float(bool(r["unconnected"])) for r in rows]),
            "ms_p50": _pctl([r["ms"] for r in rows], .5), "ms_p95": _pctl([r["ms"] for r in rows], .95)}


def paired(base: list, other: list) -> dict:
    """Case-by-case against G0: required tables the graph step recovered, regressions, extra tokens, and the table-level share of recovered tables that were bridge, neighbour or expansion."""
    b = {r["case_id"]: r for r in base}
    recovered = lost = cases_fixed = cases_broken = 0
    by_role: dict = defaultdict(int)
    dt = []
    for r in other:
        g = b[r["case_id"]]
        gain = set(g["missing"]) - set(r["missing"])
        loss = set(r["missing"]) - set(g["missing"])
        recovered += len(gain)
        lost += len(loss)
        cases_fixed += int(bool(g["missing"]) and not r["missing"])
        cases_broken += int(not g["missing"] and bool(r["missing"]))
        for t in gain:
            by_role[r["roles"].get(t, "?")] += 1
        dt.append(r["tokens"] - g["tokens"])
    return {"n": len(other), "required_tables_recovered": recovered, "required_tables_lost": lost, "cases_made_complete": cases_fixed, "cases_made_incomplete": cases_broken,
            "recovered_by_role": dict(by_role), "token_overhead_mean": _mean(dt), "token_overhead_p95": _pctl(dt, .95)}


# ------------------------------------------------------------------------------------------------ authorisation-aware connectivity
def restricted_catalogue(tables: list, hide: set) -> list:
    """The catalogue a principal without access to `hide` sees: those tables removed (the runtime's scope also drops every key that points at them)."""
    return [t for t in tables if t["table_id"] not in hide]


def scope_probe(tables, samples, constraints, cases: list, hide: set, config: str = "G2", docs=None) -> dict:
    """Does graph assistance respect a restricted scope? For each case, run the published retrieval over the restricted catalogue and check that no hidden table appears in the pack, its paths, its
    edges or its text, and report whether the gold tables that remain are still connected honestly (a path through a hidden table must not exist; `unconnected` must say so)."""
    svc = RetrievalService(restricted_catalogue(tables, hide), rcfg=R0, gcfg=GRAPH[config], samples={t: v for t, v in samples.items() if t not in hide}, constraints=constraints, docs=docs)
    leaks, n, flagged_unconnected, connected_via_alt = 0, 0, 0, 0
    detail = []
    for c in cases:
        if not (c.gold_tables & hide):
            continue                                                                  # only cases whose reference needs a hidden table are informative
        n += 1
        pack = svc.retrieve(c.question)
        blob = pack.text + " ".join(pack.tables) + str(pack.join_paths) + str(pack.edges)
        leaked = [h for h in hide if h in blob]
        leaks += len(leaked)
        visible_gold = c.gold_tables - hide
        flagged = bool(pack.retrieval.get("unconnected"))
        flagged_unconnected += int(flagged)
        connected_via_alt += int(_connected(svc.graph, visible_gold & set(pack.tables), set(pack.tables)))
        detail.append({"case_id": c.case_id, "leaked": leaked, "visible_gold_present": sorted(visible_gold & set(pack.tables)), "unconnected_flagged": flagged})
    return {"hidden": sorted(hide), "cases": n, "leaks": leaks, "unconnected_flagged": flagged_unconnected, "visible_gold_connected": connected_via_alt, "detail": detail[:50]}


# ------------------------------------------------------------------------------------------------ validation variants and mutation controls
@dataclass
class Control:
    control_id: str
    sql: str
    kind: str                       # legit | undeclared_join | cartesian_join | fanout | parallel_fk | parallel_fk_mismatch
    expect: str                     # defect | advisory | none  (what a correct relationship check should do)
    spec: dict | None = None
    source: str = ""


def _joins_of(tree) -> list:
    return [j for j in tree.find_all(exp.Join)]


def _alias_tables(tree) -> dict:
    out = {}
    for t in tree.find_all(exp.Table):
        out[t.alias_or_name] = f"{t.db}.{t.name}" if t.db else t.name
    return out


def mutate_undeclared(sql: str, graph: RelationalGraph, meta: dict) -> str | None:
    """Replace one column of one declared join equality by another column of the same table that no declared key covers there: a join the declared keys do not support."""
    tree = sqlglot.parse_one(sql, read="postgres")
    al = _alias_tables(tree)
    declared = {(e.child, c) for e in graph.edges for c in e.child_cols} | {(e.parent, c) for e in graph.edges for c in e.parent_cols}
    for eq in tree.find_all(exp.EQ):
        l, r = eq.left, eq.right
        if isinstance(l, exp.Column) and isinstance(r, exp.Column) and al.get(l.table) in meta and al.get(r.table) in meta and al[l.table] != al[r.table]:     # base tables only (a CTE is not a declared key)
            t = al[l.table]
            for c in meta[t]["columns"]:
                if (t, c["name"]) not in declared and c["name"] != l.name:
                    l.set("this", exp.to_identifier(c["name"]))
                    return tree.sql(dialect="postgres")
    return None


def mutate_cartesian(sql: str) -> str | None:
    tree = sqlglot.parse_one(sql, read="postgres")
    for j in _joins_of(tree):
        if j.args.get("on") is not None:
            j.set("on", None)
            return tree.sql(dialect="postgres")
    return None


def structural_controls(graph: RelationalGraph, meta: dict, limit: int = 40) -> list[Control]:
    """Statements built from the declared graph itself, with a known right answer: fan-out across two sibling child tables (declared, valid, multiplying), the single-child control,
    and parallel-key pairs joined by each declared key."""
    out: list[Control] = []
    children: dict = defaultdict(list)
    pair_count: dict = defaultdict(int)
    for e in graph.edges:
        pair_count[(e.child, e.parent)] += 1
    for e in graph.edges:
        if pair_count[(e.child, e.parent)] == 1:                      # a pair joined by several declared keys is the parallel-key control, not a plain fan-out control
            children[e.parent].append(e)
    n = 0
    for parent in sorted(children):
        kids = {}
        for e in children[parent]:
            kids.setdefault(e.child, e)
        if len(kids) < 2 or len(parent.split(".")) != 2:
            continue
        num = next((c["name"] for c in meta[parent]["columns"] if c["data_type"].split("(")[0] in ("integer", "bigint", "numeric", "double precision", "real") and c["name"] not in (meta[parent].get("primary_key") or [])), None)
        pk = (meta[parent].get("primary_key") or [None])[0]
        if not num or not pk:
            continue
        (c1, e1), (c2, e2) = sorted(kids.items())[:2]
        if c1 == c2 or c1 == parent or c2 == parent:
            continue

        def on(child_alias, e):
            return " AND ".join(f"{child_alias}.{cc} = p.{pc}" for cc, pc in zip(e.child_cols, e.parent_cols))
        out.append(Control(f"fan{n}", f"SELECT p.{pk}, SUM(p.{num}) AS total FROM {parent} p JOIN {c1} a ON {on('a', e1)} JOIN {c2} b ON {on('b', e2)} GROUP BY p.{pk}", "fanout", "advisory", source=f"{parent}: {c1}, {c2}"))
        out.append(Control(f"one{n}", f"SELECT p.{pk}, COUNT(a.*) AS n FROM {parent} p JOIN {c1} a ON {on('a', e1)} GROUP BY p.{pk}", "legit", "none", source=f"{parent}: {c1} only"))
        n += 1
        if n >= limit:
            break
    pair_edges: dict = defaultdict(list)
    for e in graph.edges:
        pair_edges[(e.child, e.parent)].append(e)
    m = 0
    for (child, parent), es in sorted(pair_edges.items()):
        if len(es) < 2 or child == parent:
            continue
        for k, e in enumerate(es):
            cond = " AND ".join(f"c.{cc} = p.{pc}" for cc, pc in zip(e.child_cols, e.parent_cols))
            pk = (meta[parent].get("primary_key") or ["*"])[0]
            out.append(Control(f"par{m}_{k}", f"SELECT p.{pk}, COUNT(*) AS n FROM {parent} p JOIN {child} c ON {cond} GROUP BY p.{pk}", "parallel_fk", "advisory", source=f"{child}->{parent} via {','.join(e.child_cols)}"))
            other = es[(k + 1) % len(es)]
            spec = {"title": "x", "objective": "x", "population": "x", "grain": "x", "grain_key": [f"{parent}.{pk}"], "target": {}, "filters": [], "time_constraints": [], "tables": [],
                    "features": [{"name": "n", "definition": f"count of {child} rows linked through {','.join(other.child_cols)}", "sources": [f"{child}.{other.child_cols[0]}"]}]}
            out.append(Control(f"parm{m}_{k}", f"SELECT p.{pk}, COUNT(*) AS n FROM {parent} p JOIN {child} c ON {cond} GROUP BY p.{pk}", "parallel_fk_mismatch", "defect", spec=spec,
                               source=f"{child}->{parent}: statement joins {','.join(e.child_cols)}, specification names {','.join(other.child_cols)}"))
        m += 1
        if m >= limit // 4:
            break
    return out


def gold_controls(gold_sqls: list, graph: RelationalGraph, meta: dict) -> list[Control]:
    """Legitimate statements (gold SQL, exposed development material) and their undeclared-join and cartesian-join mutants."""
    out = []
    for i, sql in enumerate(gold_sqls):
        out.append(Control(f"gold{i}", sql, "legit", "none", source="Dataset A gold (exposed)"))
        try:
            u, c = mutate_undeclared(sql, graph, meta), mutate_cartesian(sql)
        except Exception:  # noqa: BLE001 - a statement that cannot be mutated is simply not used
            u = c = None
        if u:
            out.append(Control(f"gold{i}_undeclared", u, "undeclared_join", "defect", source="mutant of the above"))
        if c:
            out.append(Control(f"gold{i}_cartesian", c, "cartesian_join", "defect", source="mutant of the above"))
    return out


def validation_matrix(rp: Replayer, controls: list[Control], variants=("V0", "V1", "V2", "V3", "V4")) -> dict:
    """For each control kind and variant: how often the variant raised a defect (and, for advisories, an advisory), against what the control should produce. `legit` rows give the false-rejection rate."""
    rows = []
    for c in controls:
        f = SC.check(c.sql, rp.meta, rp.graph, rp.as_of, c.spec)
        row = {"control_id": c.control_id, "kind": c.kind, "expect": c.expect, "codes": [x.code for x in f], "group": "gold" if c.control_id.startswith("gold") else "structural"}
        for v in variants:
            vf = variant_findings(f, v)
            row[v] = {"defect": bool(SC.defects(vf)), "advisory": any(x.severity == "advisory" and x.code in ("fanout_risk", "parallel_fk") for x in vf)}
        rows.append(row)
    kinds = sorted({r["kind"] for r in rows})
    table = {}
    for k in kinds:
        rs = [r for r in rows if r["kind"] == k]
        table[k] = {"n": len(rs), "expect": rs[0]["expect"], **{v: {"flagged_defect": sum(r[v]["defect"] for r in rs), "flagged_advisory": sum(r[v]["advisory"] for r in rs)} for v in variants}}
        table[k]["by_group"] = {g: {"n": len([r for r in rs if r["group"] == g]), **{v: {"flagged_defect": sum(r[v]["defect"] for r in rs if r["group"] == g), "flagged_advisory": sum(r[v]["advisory"] for r in rs if r["group"] == g)}
                                                                                 for v in variants}} for g in ("gold", "structural") if any(r["group"] == g for r in rs)}
    return {"rows": rows, "by_kind": table, "variants": {v: list(VALIDATION[v]) for v in variants},
            "note": ("controls are constructed from the declared graph or mutated from exposed gold SQL; detection rates are properties of the checker on these controls, not of model-written SQL. A fully declared "
                     "fan-out statement shows that a declared key does not by itself prevent row multiplication.")}


# ------------------------------------------------------------------------------------------------ graph scaling (synthetic replication of the real catalogue)
def scaled_catalogue(tables: list, copies: int) -> list:
    """`copies` renamed copies of the catalogue (schema suffixes), declared keys kept within each copy: a synthetic growth of the real structure, for graph-processing cost only."""
    out = []
    for k in range(copies):
        for t in tables:
            c = copy.deepcopy(t)
            sfx = f"_{k}" if k else ""
            sch, _, name = t["table_id"].partition(".")
            c["table_id"] = f"{sch}{sfx}.{name}"
            if "schema_name" in c:
                c["schema_name"] = f"{sch}{sfx}"
            for fk in c.get("foreign_keys") or []:
                rs, _, rn = fk["references_table"].partition(".")
                fk["references_table"] = f"{rs}{sfx}.{rn}"
                fk["constraint_name"] = f"{fk.get('constraint_name', 'fk')}{sfx}"
            out.append(c)
    return out


def graph_scale(tables: list, copies=(1, 5, 20, 50), anchors_per_query: int = 4, queries: int = 50) -> list:
    rows = []
    for k in copies:
        cat = scaled_catalogue(tables, k)
        t0 = time.perf_counter()
        g = RelationalGraph(cat)
        build = time.perf_counter() - t0
        ids = sorted(g.tables)
        step = max(1, len(ids) // (queries * anchors_per_query))
        ms = []
        for q in range(queries):
            anchors = [ids[(q * anchors_per_query + i) * step % len(ids)] for i in range(anchors_per_query)]
            t = time.perf_counter()
            g.connect(anchors)
            ms.append((time.perf_counter() - t) * 1000)
        rows.append({"tables": len(ids), "edges": len(g.edges), "graph_build_ms": round(build * 1000, 2), "connect_ms_p50": _pctl(ms, .5), "connect_ms_p95": _pctl(ms, .95),
                     "note": "replicated structure of the real catalogue (components do not connect across copies); processing cost only"})
    return rows
