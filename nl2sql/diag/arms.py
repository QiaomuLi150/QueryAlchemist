"""Minimal executable diagnostic arms D0, D1, D2 (D3 is the full canonical application, run through the native lifecycle).

Same model, fixture, authorization, tasks and oracles for every arm. No arm sees reference SQL or expected rows.
  D0  direct SQL from the model with the COMPLETE authorized schema context (capability ceiling)
  D1  direct SQL from the model with ordinary Schema RAG + GraphRAG context (retrieval + capability)
  D2  simplified planning: the model emits ONE typed analytical representation over the D1 evidence; deterministic schema binding,
      value verification against stored values, deterministic compilation (canon.compile_canon), executable semantic validation,
      verified generative fallback. NO word-level coverage gate.
Every SQL is checked read-only / authorized-tables-only before execution; execution approval and the security boundary are the
caller's (native lifecycle) and are not weakened here: `run_sql` must be a read-only authorized executor.

`chat(messages, json_schema) -> str` and `run_sql(sql) -> (columns, rows)` are injected, so the arms are unit-testable without inference.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Literal

import sqlglot
from pydantic import BaseModel, ValidationError
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

from .. import canon

Chat = Callable[[list, dict | None], str]
Run = Callable[[str], tuple]


# ------------------------------------------------------------------ schema context
def samples_from_rows(tables: list[dict], rows: dict[str, list], max_distinct: int = 12) -> dict:
    """{table_id: {column: [stored values]}} for low-cardinality text columns (the same bounded read the application makes)."""
    out = {}
    for t in tables:
        name = t["table_id"].split(".")[1]
        cols = [c["name"] for c in t["columns"]]
        for i, c in enumerate(t["columns"]):
            textual = str(c.get("data_type", "")).startswith(("text", "char", "varchar")) or (
                "data_type" not in c and any(isinstance(r[i], str) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", r[i]) for r in rows.get(name, []) if r[i] is not None))
            if textual:
                vals = sorted({str(r[i]) for r in rows.get(name, []) if r[i] is not None})
                if 0 < len(vals) <= max_distinct and c["name"] not in (t.get("primary_key") or []):
                    out.setdefault(t["table_id"], {})[c["name"]] = vals
    return out


def render_schema(tables: list[dict], samples: dict, only: set | None = None) -> str:
    lines = []
    for t in tables:
        if only is not None and t["table_id"] not in only:
            continue
        cols = ", ".join(f"{c['name']} {c.get('data_type', '')}".strip() for c in t["columns"])
        fk = "; ".join(f"{','.join(f['columns'])} -> {f['references_table']}({','.join(f['references_columns'])})" for f in t.get("foreign_keys") or [])
        sv = "; ".join(f"{c}: {'/'.join(v)}" for c, v in (samples.get(t["table_id"]) or {}).items())
        lines.append(f"TABLE {t['table_id']} ({cols}) PK({','.join(t.get('primary_key') or [])})" + (f" FK[{fk}]" if fk else "") + (f" VALUES[{sv}]" if sv else ""))
    return "\n".join(lines)


# ------------------------------------------------------------------ retrieval (D1/D2): BM25 over table documents + FK graph expansion
def _words(s: str) -> list[str]:
    return [canon._stem(w) for w in re.findall(r"[a-z0-9]+", s.lower().replace("_", " "))]


def bm25_rank(question: str, tables: list[dict], samples: dict) -> list[tuple[str, float]]:
    docs = {t["table_id"]: _words(t["table_id"].replace(".", " ") + " " + " ".join(c["name"] for c in t["columns"]) + " "
                                  + " ".join(v for vs in (samples.get(t["table_id"]) or {}).values() for v in vs)) for t in tables}
    avg = sum(len(d) for d in docs.values()) / max(1, len(docs))
    df = Counter(w for d in docs.values() for w in set(d))
    q = set(_words(question))
    out = []
    for tid, d in docs.items():
        tf, s = Counter(d), 0.0
        for w in q:
            if w in tf:
                idf = math.log(1 + (len(docs) - df[w] + .5) / (df[w] + .5))
                s += idf * tf[w] * 2.2 / (tf[w] + 1.2 * (0.25 + 0.75 * len(d) / avg))
        out.append((tid, s))
    return sorted(out, key=lambda x: -x[1])


def retrieve(question: str, tables: list[dict], samples: dict, k: int = 3, cap: int = 6) -> set:
    """Schema RAG (top-k by BM25) + GraphRAG (tables on declared FK paths between retrieved tables, then 1-hop neighbours of the best)."""
    view = canon.View({t["table_id"]: t for t in tables})
    rank = [t for t, s in bm25_rank(question, tables, samples) if s > 0][:k] or [t["table_id"] for t in tables][:k]
    keep = set(rank)
    for a in rank:
        for b in rank:
            if a < b:
                for path in view.paths(a, b)[:1]:
                    keep |= {h.to_table for h in path} | {h.from_table for h in path}
    for h in view.edges():
        if rank and (h.from_table == rank[0] or h.to_table == rank[0]):
            keep |= {h.from_table, h.to_table}
    return set(sorted(keep, key=lambda t: (t not in rank, t))[:cap]) | set(rank)


# ------------------------------------------------------------------ SQL safety (read-only, authorized tables only)
# types whose only use is to look a database object up by its name given as a string ('hc_restricted.applicant_identity'::regclass): no dataset needs one
_NAME_LOOKUP_TYPES = frozenset("regclass regproc regprocedure regoper regoperator regtype regrole regnamespace regconfig regdictionary regcollation".split())


def _relations_read(tree) -> list:
    """The table nodes that read a real relation, by the scope rules of WITH: a bare name that a WITH clause in scope defines is a CTE, a bare name
    outside that scope is not. [] when the scope analysis cannot run (the name rule in check_sql still applies)."""
    try:
        return [s for scope in traverse_scope(tree) for s in scope.sources.values() if isinstance(s, exp.Table)]
    except Exception:  # noqa: BLE001
        return []


def check_sql(sql: str, allowed: set[str]) -> str | None:
    """None when acceptable, else the reason. One SELECT statement, authorized relations only, no writes / DDL."""
    try:
        parsed = sqlglot.parse(sql, read="postgres")
    except Exception as e:  # noqa: BLE001
        return f"unparseable: {str(e)[:80]}"
    if len(parsed) != 1 or not isinstance(parsed[0], (exp.Select, exp.Union, exp.With)) and not isinstance(parsed[0], exp.Subquery):
        return "only a single SELECT is allowed"
    if parsed[0].find(exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Command):
        return "write or DDL statement"
    if any(c.to.sql("postgres").lower().replace('"', "").rsplit(".", 1)[-1] in _NAME_LOOKUP_TYPES for c in parsed[0].find_all(exp.Cast)):     # (also pg_catalog."regclass")
        return "a cast that looks a database object up by name (regclass and the like) is not allowed"
    ctes = {c.alias_or_name for c in parsed[0].find_all(exp.CTE)}
    # A CTE is reached only by its bare name: `schema.name` is always a real relation, even when a CTE of that name exists (PostgreSQL never resolves it
    # to the CTE), and so is a bare name outside the scope of the WITH that defines it. Both are checked like any other relation.
    named = [t for t in parsed[0].find_all(exp.Table) if t.db or t.name not in ctes]
    for t in named + _relations_read(parsed[0]):
        full = ".".join(x for x in (t.db, t.name) if x)
        if full not in allowed:
            return f"unauthorized relation {full or t.name}"
    return None


# ------------------------------------------------------------------ result record
@dataclass
class Result:
    arm: str
    status: Literal["answer", "ask", "abstain", "error"]
    sql: str | None = None
    columns: list = field(default_factory=list)
    rows: list = field(default_factory=list)
    question: str | None = None
    issues: list = field(default_factory=list)
    calls: int = 0
    path: str = ""                     # d2: "typed" | "fallback"
    interpretation: dict | None = None


_SQL_SCHEMA = {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"], "additionalProperties": False}
_SYS_SQL = ("You write one PostgreSQL SELECT that answers the user's business question using ONLY the tables and columns listed. "
            "Use exact stored values shown in VALUES when filtering text columns. Return JSON {\"sql\": ...}.")


def _gen_sql(arm: str, question: str, context: str, allowed: set, chat: Chat, run: Run, calls0: int = 0) -> Result:
    msgs = [{"role": "system", "content": _SYS_SQL}, {"role": "user", "content": f"SCHEMA:\n{context}\n\nQUESTION: {question}"}]
    res = Result(arm=arm, status="abstain", calls=calls0)
    for attempt in range(2):                                   # one generation + at most one repair of an execution/safety failure
        res.calls += 1
        raw = chat(msgs, _SQL_SCHEMA)                              # provider/budget stops propagate: they are explicit outcomes, never swallowed
        try:
            sql = json.loads(raw)["sql"].strip().rstrip(";")
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            res.issues.append(f"model output: {str(e)[:80]}"); return res
        bad = check_sql(sql, allowed)
        err = bad
        if not bad:
            try:
                res.columns, res.rows = run(sql); res.sql, res.status = sql, "answer"; return res
            except Exception as e:  # noqa: BLE001
                err = f"execution error: {str(e)[:160]}"
        res.sql = sql; res.issues.append(err)
        msgs += [{"role": "assistant", "content": json.dumps({"sql": sql})}, {"role": "user", "content": f"That failed: {err}. Return a corrected JSON {{\"sql\": ...}}."}]
    res.status = "abstain"
    return res


def d0(question: str, tables: list[dict], samples: dict, chat: Chat, run: Run) -> Result:
    return _gen_sql("D0", question, render_schema(tables, samples), {t["table_id"] for t in tables}, chat, run)


def d1(question: str, tables: list[dict], samples: dict, chat: Chat, run: Run) -> Result:
    keep = retrieve(question, tables, samples)
    r = _gen_sql("D1", question, render_schema(tables, samples, keep), {t["table_id"] for t in tables}, chat, run)
    r.issues.append("retrieved: " + ",".join(sorted(keep)))
    return r


# ------------------------------------------------------------------ D2: typed analytical representation
class Cond(BaseModel):
    column: str
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "is_null", "not_null"]
    value: str | int | float | bool | None = None


class Meas(BaseModel):
    op: Literal["count_rows", "count_distinct", "count", "sum", "avg", "min", "max"]
    column: str | None = None
    name: str | None = None
    where: list[Cond] = []
    null_as: int | float | None = None            # only when the question states how missing values count (COALESCE)
    round_to: int | None = None                   # only when the question asks for rounding (decimal places)


class Exist(BaseModel):
    related_table: str
    polarity: Literal["EXISTS", "NOT_EXISTS"]
    where: list[Cond] = []


class Option(BaseModel):
    column: str
    value: str | None = None


class Ambiguity(BaseModel):
    question: str
    options: list[Option]


class Analysis(BaseModel):
    entity: str
    output: Literal["records", "scalar", "grouped"]
    measures: list[Meas] = []
    filters: list[Cond] = []
    existence: list[Exist] = []
    group_by: list[str] = []
    projection: list[str] = []
    ambiguities: list[Ambiguity] = []
    unsupported: list[str] = []                   # parts of the question this representation cannot express: top/bottom N, ordering, group-size (HAVING) thresholds,
                                                  # ratios/percentages, running totals, per-group distinct logic, anything else; non-empty -> verified generative fallback


_SYS_PLAN = ("Interpret the business question as ONE typed analytical representation over the listed tables (JSON). entity = the table whose rows "
             "are counted/listed; filters = row conditions on the entity table's own columns; existence = has / has no related record with its own inner "
             "conditions; measures = aggregates (a restriction of only one aggregate goes in that measure's where); group_by = grouping columns; "
             "projection = columns to list. Use exact stored values from VALUES. Dates as YYYY-MM-DD; a calendar year Y is gte Y-01-01 and lt (Y+1)-01-01. "
             "Add an ambiguity ONLY when the data supports two or more materially different readings that would give different answers, listing each as an option; "
             "ordinary wording variation is not an ambiguity. If any part of the question cannot be expressed in this representation (top/bottom N, ordering, "
             "thresholds on group sizes, ratios or percentages, running totals), describe it in `unsupported` instead of dropping it.")


def _col(view: canon.View, ref: str, default_table: str | None) -> str | None:
    """Resolve 'table.col' / 'schema.table.col' / bare 'col' against the authorized schema; None when it does not exist or is ambiguous."""
    parts = ref.split(".")
    if len(parts) >= 3 and ".".join(parts[:2]) in view.tables and parts[2] in view.cols(".".join(parts[:2])):
        return ".".join(parts[:3])
    schemas = {t.split(".")[0] for t in view.tables}
    if len(parts) == 2:
        for s in schemas:
            if f"{s}.{parts[0]}" in view.tables and parts[1] in view.cols(f"{s}.{parts[0]}"):
                return f"{s}.{parts[0]}.{parts[1]}"
    hits = [f"{t}.{ref}" for t in view.tables if ref in view.cols(t)] if len(parts) == 1 else []
    if default_table and len(parts) == 1 and ref in view.cols(default_table):
        return f"{default_table}.{ref}"
    return hits[0] if len(hits) == 1 else None


def _table(view: canon.View, ref: str) -> str | None:
    if ref in view.tables:
        return ref
    hits = [t for t in view.tables if t.split(".")[1] == ref]
    return hits[0] if len(hits) == 1 else None


def bind(a: Analysis, view: canon.View, samples: dict):
    """Deterministic schema binding. Returns (Canon | None, issues, ask) - ask is a question only for MATERIAL ambiguity:
    a model-declared ambiguity whose options are real columns, or a stated value that matches no stored value."""
    issues = []
    ent = _table(view, a.entity)
    if not ent:
        return None, [f"unknown entity table {a.entity}"], None
    c = canon.Canon(request="", entity=ent, output=a.output, entity_key=view.pk(ent))
    stored = lambda col: (samples.get(col.rpartition(".")[0]) or {}).get(col.rpartition(".")[2])

    def cond(x: Cond, table: str):
        col = _col(view, x.column, table)
        if not col:
            issues.append(f"unknown column {x.column}"); return None
        v = x.value
        vals = stored(col)
        if x.op in ("eq", "ne") and isinstance(v, str) and vals:
            m = next((s for s in vals if s.lower() == v.lower()), None)
            if m is None:
                return ("ask", f"'{v}' is not a stored value of {col.rpartition('.')[2].replace('_', ' ')}. Stored values: {', '.join(vals)}. Which did you mean?")
            v = m
        return canon.Predicate(column=col, op=x.op, value=v)

    for f in a.filters:
        p = cond(f, ent)
        if isinstance(p, tuple):
            return None, issues, p[1]
        if p:
            if p.column.rpartition(".")[0] != ent:
                issues.append(f"filter on {p.column} is not on the entity table")
            else:
                c.predicates.append(p)
    for e in a.existence:
        rt = _table(view, e.related_table)
        paths = view.paths(ent, rt) if rt else []
        if not rt or not paths:
            issues.append(f"no declared relationship from {ent} to {e.related_table}"); continue
        if len(paths) > 1:
            return None, issues, f"How is {ent} related to {rt}? Several declared paths exist."
        ex = canon.Existence(polarity=e.polarity, related_table=rt, path=paths[0])
        for w in e.where:
            p = cond(w, rt)
            if isinstance(p, tuple):
                return None, issues, p[1]
            if p:
                ex.predicates.append(p)
        c.existence.append(ex)
    for g in a.group_by:
        col = _col(view, g, ent)
        if not col:
            issues.append(f"unknown group column {g}"); continue
        c.dimensions.append(col)
        t = col.rpartition(".")[0]
        if t != ent:
            path = canon._many_to_one(view, ent, t)
            if not path:
                issues.append(f"{col} is not reachable many-to-one from {ent}")
            else:
                c.dimension_paths[col] = path
    for pr in a.projection:
        col = _col(view, pr, ent)
        c.projection.append(col) if col else issues.append(f"unknown projection column {pr}")
    for m in a.measures:
        col = _col(view, m.column, ent) if m.column else None
        if m.column and not col:
            issues.append(f"unknown measure column {m.column}"); continue
        wh = []
        for w in m.where:
            p = cond(w, ent)
            if isinstance(p, tuple):
                return None, issues, p[1]
            if p:
                wh.append(p)
        c.measures.append(canon.Measure(op=m.op, column=col, name=m.name if m.name and canon._IDENT.match(m.name) else None, where=wh, null_as=m.null_as, round_to=m.round_to))
    for amb in a.ambiguities:
        real = [o for o in amb.options if _col(view, o.column, ent)]
        if len(real) >= 2:
            return None, issues, amb.question
    return (c if not issues else None), issues, None


def _numeric_tokens(a: Analysis) -> set:
    """Every numeric token the representation carries: condition values (dates give their year/month/day tokens), thresholds, rounding, null policy."""
    vals = [x.value for x in a.filters] + [w.value for e in a.existence for w in e.where] + [w.value for m in a.measures for w in m.where] \
        + [m.null_as for m in a.measures] + [m.round_to for m in a.measures]
    toks = set()
    for v in vals:
        if v is not None and not isinstance(v, bool):
            toks |= set(re.findall(r"\d+(?:\.\d+)?", str(v)))
            if isinstance(v, (int, float)):
                toks.add(str(v)); toks.add(str(int(v)) if float(v) == int(v) else str(v))
    return toks


def _numbers_preserved(question: str, a: Analysis) -> list[str]:
    """Material literals the user stated (years, quantities) that no condition, rounding or null-policy carries."""
    carried = _numeric_tokens(a)
    return [n for n in dict.fromkeys(re.findall(r"\b\d{4}\b|\b\d+(?:\.\d+)?\b", question)) if n not in carried]


def d2(question: str, tables: list[dict], samples: dict, chat: Chat, run: Run) -> Result:
    view = canon.View({t["table_id"]: t for t in tables})
    keep = retrieve(question, tables, samples)
    ctx = render_schema(tables, samples, keep)
    res = Result(arm="D2", status="abstain")
    msgs = [{"role": "system", "content": _SYS_PLAN}, {"role": "user", "content": f"SCHEMA:\n{ctx}\n\nQUESTION: {question}"}]
    schema = Analysis.model_json_schema()
    c = None
    for attempt in range(2):
        res.calls += 1
        raw = chat(msgs, schema)
        try:
            a = Analysis.model_validate_json(raw)
        except (ValidationError, ValueError, KeyError) as e:
            res.issues.append(f"representation invalid: {str(e)[:100]}"); break
        res.interpretation = a.model_dump()
        if a.unsupported:                                        # the representation cannot express the request faithfully: never publish a partial reading
            res.issues.append("unsupported by the typed representation: " + "; ".join(a.unsupported)[:200]); c = None; break
        c, issues, ask = bind(a, view, samples)
        if ask:
            res.status, res.question, res.path = "ask", ask, "typed"; return res
        lost = _numbers_preserved(question, a) if c else []
        if c and not lost:
            break
        why = "; ".join(issues + ([f"the question states {', '.join(lost)} but the representation carries no such value"] if lost else []))
        res.issues.append("binding: " + why); c = None
        msgs += [{"role": "assistant", "content": a.model_dump_json()}, {"role": "user", "content": f"Correct the representation: {why}."}]
    if c is not None:
        sql, why = canon.compile_canon(c, {t["table_id"]: [x["name"] for x in t["columns"]] for t in tables})
        if sql and not check_sql(sql, {t["table_id"] for t in tables}):
            try:
                res.columns, res.rows = run(sql); res.sql, res.status, res.path = sql, "answer", "typed"; return res
            except Exception as e:  # noqa: BLE001
                res.issues.append(f"execution error: {str(e)[:120]}")
        else:
            res.issues.append(f"not compilable: {why}")
    fb = _gen_sql("D2", question, ctx, {t["table_id"] for t in tables}, chat, run, res.calls)   # verified generative fallback
    fb.path, fb.interpretation, fb.issues = "fallback", res.interpretation, res.issues + fb.issues
    return fb


ARMS = {"D0": d0, "D1": d1, "D2": d2}        # D3 = the full canonical application (native lifecycle)


# ------------------------------------------------------------------ scoring and failure attribution
def score(case: dict, r: Result, compare) -> str:
    """correct | wrong | ask | abstain; ASK/UNSUPPORTED/DENIED dispositions are scored by the caller (an ask/abstain is appropriate there)."""
    if r.status == "ask":
        return "ask"
    if r.status != "answer":
        return "abstain"
    if len(r.columns) != len(case["projection"]) or not compare(r.rows, case["expected_rows"]):
        return "wrong"
    return "correct"


def attribute(outcomes: dict[str, str], retrieval_covers_oracle: bool | None = None) -> str:
    """Ladder over one task's arm outcomes (correct/wrong/ask/abstain): where does the first loss occur?
    D0 fails -> 'model capability (or execution/oracle)'; D0 ok, D1 fails -> 'retrieval' when retrieval missed an oracle table else 'prompt context';
    D1 ok, D2 fails -> 'planning/binding'; D2 ok, D3 fails -> 'semantic gates (canon)'; all ok -> 'none'."""
    ok = lambda arm: outcomes.get(arm) == "correct"
    if not ok("D0"):
        return "model capability" if outcomes.get("D0") in ("wrong", "abstain") else "model capability (asked with full context)"
    if not ok("D1"):
        return "retrieval" if retrieval_covers_oracle is False else "context rendering / distraction"
    if not ok("D2"):
        return "planning and binding"
    if not ok("D3"):
        return "semantic gates and canonical pipeline"
    return "none"
