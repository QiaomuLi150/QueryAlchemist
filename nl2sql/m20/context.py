"""Track B: adaptive relational context engineering for NL2SQL schema prompts.  Deterministic, no LLM, no network.

API
  build_context(question, tables, samples, run_readonly=None, budget_tokens=4000, config=None, dense=None) -> ContextResult
  expand_context(ctx, signal, ...) -> ContextResult            one evidence-driven expansion step (new object; ctx is not mutated)
  adaptive_context(...)                                         build + automatic expansion while insufficient (<= config.max_expansions)

Mechanism (B4)
  1. Budget-aware: when the FULL authorized schema (rendered exactly as the D0 arm renders it) fits `config.full_schema_cap_tokens`
     (and the budget), the full schema is returned unchanged.  Retrieval can only remove needed tables there (measured earlier on a ~10-table schema: 18 vs 23 correct).
  2. Otherwise: BM25 over table docs (+ optional dense scores fused by RRF) selects ANCHORS; BM25 over column docs selects columns.
  3. Selective FK expansion: bridge tables only on shortest declared-FK paths BETWEEN anchors (Steiner-style, nearest connected
     table first); a one-hop neighbour is added only when an unresolved question term (entity / child-grain cue such as
     "per X", "each X") names it.  No unconditional neighbourhood expansion.
  4. Compact join / cardinality evidence (FK direction, N:1 / 1:1, nullable FK, fan-out warning for aggregates over 1:N edges).
  5. Targeted categorical value discovery through the injected read-only callable (SELECT DISTINCT col ... LIMIT n; only
     authorized tables, only columns whose name/description matches question terms, bounded count, never without the callable).
  6. Hard token budget with a documented drop order; sufficiency signals drive expand_context.
Tokens: `config.token_counter` (e.g. `hf_token_counter(path)` for the pinned tokenizer) else `approx_tokens` = ceil(chars / 3.9)
(measured on schema renders against the pinned Qwen3.8 tokenizer: 3.78-4.07 chars/token, 40k-char full schema 3.97).
Feature flag: `enabled()` reads NL2SQL_M20_CONTEXT (default off); nothing in the application imports this module by default.
"""
from __future__ import annotations

import math
import os
import re
from collections import Counter, deque
from dataclasses import dataclass, field, replace
from typing import Callable, Mapping

from ..diag.arms import render_schema

Run = Callable[[str], tuple]


def enabled() -> bool:
    return os.environ.get("NL2SQL_M20_CONTEXT", "0").lower() in ("1", "true", "yes", "on")


# ------------------------------------------------------------------ tokens
def approx_tokens(text: str) -> int:
    return math.ceil(len(text) / 3.9)


def hf_token_counter(tokenizer_dir: str) -> Callable[[str], int]:
    """Pinned-tokenizer counter (needs `transformers`, local files only). Not used by default."""
    from transformers import AutoTokenizer
    tk = AutoTokenizer.from_pretrained(tokenizer_dir, local_files_only=True)
    return lambda s: len(tk(s, add_special_tokens=False)["input_ids"])


# ------------------------------------------------------------------ text helpers
def _stem(w: str) -> str:
    for suf in ("ments", "ment", "ings", "ing", "ed", "es", "s"):
        if suf == "s" and w.endswith(("ss", "us", "is")):
            continue
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[:-len(suf)]
            break
    if w.endswith("ie") and len(w) > 4:
        w = w[:-2] + "y"
    return w[:-1] if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "aeiouls" else w


def toks(s: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", str(s).lower().replace("_", " "))]


_STOP = set("""a an the of in on at for to from by with without and or not no nor as is are was were be been being do does did have has had having
that which who whom whose what when where why how this these those it its their there then than also any all each every per both either
many much more most less least few fewer other another same such only own very can could should would will shall may might must
number numbers count counts total totals sum average mean avg maximum minimum max min list show give find return display get tell me us
record records row rows entry entries linked link links linking through using use used via associated association related relate
relationship relationships classified classify between among across over under into onto about above below after before during since
until within per whether whose if else but so up out off again further once please one two three four five six seven eight nine ten
first last latest earliest highest lowest top bottom best worst greater lower larger smaller least exactly least at
distinct category categories represent represented lack lacks lacking proportion percent percentage share connected connect
evidence group groups kind kinds type value values item items data information""".split())
_AGG = re.compile(r"\b(how many|number of|count|total|sum|average|mean|avg|maximum|minimum|max|min|median|percent|ratio|per)\b", re.I)
_GRAIN = re.compile(r"\b(?:per|each|every|by|for each|for every|grouped by|broken down by|group by)\s+((?:[a-z_]+\s+){0,1}[a-z_]+)", re.I)
_LITERAL_Q = re.compile(r"'([^']{1,60})'|\"([^\"]{1,60})\"")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
_TEXT_TYPES = ("text", "char", "varchar", "enum", "citext")
_KEYWORDS_LIKE_ID = ("_id", "id_")


def content_terms(question: str) -> list[str]:
    """Stemmed, de-duplicated (order-preserving) question terms that carry meaning (stop words, numbers removed)."""
    out, seen = [], set()
    for t in toks(question):
        if t in seen or t.isdigit() or len(t) < 3 or t in _STOP or _stem(t) in _STOP:
            continue
        seen.add(t)
        out.append(t)
    return out


def grain_terms(question: str) -> set[str]:
    out = set()
    for m in _GRAIN.finditer(question):
        out |= {t for t in toks(m.group(1)) if t not in _STOP and len(t) >= 3}
    return out


def literal_terms(question: str) -> list[str]:
    """String-literal candidates: quoted text and Capitalised words that are not sentence-initial (likely stored values)."""
    lits = [a or b for a, b in _LITERAL_Q.findall(question)]
    for i, m in enumerate(re.finditer(r"[A-Za-z][A-Za-z0-9\-]*", question)):
        w = m.group(0)
        if i > 0 and w[0].isupper() and (not w.isupper() or len(w) > 3):
            lits.append(w)
    return list(dict.fromkeys(l for l in lits if l))


# ------------------------------------------------------------------ BM25
class _BM25:
    def __init__(self, docs: dict[str, list[str]], k1: float = 1.2, b: float = 0.75):
        self.docs, self.k1, self.b = docs, k1, b
        self.tf = {i: Counter(d) for i, d in docs.items()}
        self.avg = sum(len(d) for d in docs.values()) / max(1, len(docs))
        self.df = Counter(w for d in docs.values() for w in set(d))
        self.n = len(docs)

    def score(self, q: list[str]) -> dict[str, float]:
        out = {}
        qs = set(q)
        for i, tf in self.tf.items():
            dl, s = len(self.docs[i]), 0.0
            for w in qs:
                f = tf.get(w)
                if f:
                    idf = math.log(1 + (self.n - self.df[w] + .5) / (self.df[w] + .5))
                    s += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avg))
            out[i] = s
        return out


# ------------------------------------------------------------------ types
@dataclass(frozen=True)
class Evidence:
    kind: str                      # anchor|bridge|neighbour|expanded|join|fanout|value|value_miss|full_schema|note
    text: str
    tables: tuple = ()
    terms: tuple = ()


@dataclass(frozen=True)
class Signal:
    kind: str                      # auto|unmatched_terms|disconnected|widen|missing_identifier|value_miss|full_schema
    detail: str = ""


@dataclass(frozen=True)
class ContextConfig:
    anchor_k: int = 5
    anchor_rel: float = 0.30              # an anchor needs >= this fraction of the best table score
    min_anchors: int = 2
    max_hops: int = 5                      # longest FK path between anchors that is bridged
    max_bridge_tables: int = 6
    max_neighbours: int = 2
    neighbour_min_match: int = 1           # unresolved terms that must name the neighbour
    use_mentions: bool = True              # explicitly named tables are always anchors
    max_mentions: int = 6
    fill_rel: float = 0.60                 # when tables are named explicitly, extra BM25 anchors need this fraction of the best score
    full_schema_cap_tokens: int = 3000     # use the full schema when it fits this (and the budget)
    full_schema_evidence: bool = False     # append join/cardinality evidence to a full-schema context (off: identical to D0)
    max_cols_full: int = 24                # tables with more columns are reduced to key + question-matched columns
    reduced_cols: int = 12
    include_samples: bool = True           # provided stored-value samples of selected tables (D0/D1 style VALUES[...])
    emit_join_evidence: bool = True
    max_join_lines: int = 12
    discover_values: bool = True           # only effective when run_readonly is given
    max_value_queries: int = 4
    discover_limit: int = 12
    max_expansions: int = 2
    rrf_k: int = 60
    dense_k: int = 20
    token_counter: Callable[[str], int] | None = None
    renderer: Callable | None = None       # recovery: renderer(tables, samples, selected_ids, roles) -> text, replacing render_schema (None = unchanged behaviour)


@dataclass
class ContextResult:
    question: str
    tables: list[str]
    text: str
    evidence: list[Evidence]
    tokens: int
    steps: list[str]
    sufficient: bool
    insufficiency: list[str]
    columns: dict = field(default_factory=dict)      # table -> rendered column names
    roles: dict = field(default_factory=dict)        # table -> anchor|bridge|neighbour|expanded|full
    full_schema: bool = False
    expansions: int = 0
    n_value_queries: int = 0
    _st: dict = field(default_factory=dict, repr=False)   # internal state needed by expand_context


# ------------------------------------------------------------------ schema index (shared by every arm: B1/B2/B3/B4)
class SchemaIndex:
    def __init__(self, tables: list[dict], samples: Mapping | None = None):
        self.tables = {t["table_id"]: t for t in tables}
        self.order = sorted(self.tables)
        self.samples = samples or {}
        self.fkcols = {tid: {c for fk in (t.get("foreign_keys") or []) for c in fk["columns"]} for tid, t in self.tables.items()}
        self.pkcols = {tid: set(t.get("primary_key") or []) for tid, t in self.tables.items()}
        tdocs, self.name_toks, self.coltok = {}, {}, {}
        cdocs = {}
        for tid, t in self.tables.items():
            nt = toks(tid.split(".")[-1])
            self.name_toks[tid] = set(nt)
            doc = nt * 3 + toks(tid.split(".")[0]) + toks(t.get("introduction") or "")
            for c in t["columns"]:
                ct = toks(c["name"]); dt = toks(c.get("description") or "")
                doc += ct + dt
                cdocs[(tid, c["name"])] = ct * 2 + dt
                self.coltok[(tid, c["name"])] = set(ct)
            for vs in (self.samples.get(tid) or {}).values():
                doc += [w for v in vs for w in toks(v)]
            tdocs[tid] = doc
        self.tbm25 = _BM25(tdocs)
        keys = sorted(cdocs)
        self.cbm25 = _BM25({f"{a}\x00{b}": cdocs[(a, b)] for a, b in keys})
        # undirected FK adjacency with edge metadata (child, child cols, parent, parent cols)
        self.adj: dict[str, dict[str, list]] = {tid: {} for tid in self.tables}
        self.edges = []
        for tid, t in self.tables.items():
            for fk in t.get("foreign_keys") or []:
                p = fk["references_table"]
                if p in self.tables:
                    e = (tid, tuple(fk["columns"]), p, tuple(fk["references_columns"]))
                    self.edges.append(e)
                    self.adj[tid].setdefault(p, []).append(e)
                    self.adj[p].setdefault(tid, []).append(e)
        self.name_seq = {tid: toks(tid.split(".")[-1]) for tid in self.tables}
        self.all_name_toks = set().union(*self.name_toks.values()) if self.name_toks else set()
        self.vocab = self.all_name_toks | set().union(*self.coltok.values()) if self.coltok else set(self.all_name_toks)   # schema name vocabulary

    def mentioned(self, question: str) -> list[str]:
        """Tables whose whole (stemmed) name appears as a contiguous phrase in the question: an explicit mention beats BM25 spread."""
        q = toks(question)
        out = []
        for tid, seq in self.name_seq.items():
            n = len(seq)
            if n and any(q[i:i + n] == seq for i in range(len(q) - n + 1)):
                out.append(tid)
        return sorted(out, key=lambda t: (-len(self.name_seq[t]), t))

    # retrieval
    def table_scores(self, terms: list[str]) -> dict[str, float]:
        return self.tbm25.score(terms)

    def col_scores(self, terms: list[str]) -> dict[tuple, float]:
        return {tuple(k.split("\x00")): v for k, v in self.cbm25.score(terms).items()}

    def rank(self, terms: list[str], dense: Mapping | None, cfg: ContextConfig) -> list[tuple[str, float]]:
        sc = self.table_scores(terms)
        bm = sorted(((t, s) for t, s in sc.items() if s > 0), key=lambda x: (-x[1], x[0]))
        if not dense:
            return bm
        dn = sorted(dense.items(), key=lambda x: (-x[1], x[0]))[:cfg.dense_k]
        f: dict[str, float] = {}
        for r, (t, _) in enumerate(bm[:cfg.dense_k]):
            f[t] = f.get(t, 0) + 1 / (cfg.rrf_k + r + 1)
        for r, (t, _) in enumerate(dn):
            f[t] = f.get(t, 0) + 1 / (cfg.rrf_k + r + 1)
        return sorted(f.items(), key=lambda x: (-x[1], x[0]))

    # graph
    def shortest_path(self, src: set[str], dst: str, max_hops: int, score: Mapping) -> list[str] | None:
        """Shortest undirected FK path from any table in `src` to `dst` (tables, inclusive). Ties: higher summed score, then names."""
        if dst in src:
            return [dst]
        best = {s: (0, 0.0, [s]) for s in sorted(src)}
        q = deque(sorted(src))
        found = None
        while q:
            u = q.popleft()
            d, sc, path = best[u]
            if found is not None and d >= found[0]:
                continue
            if d >= max_hops:
                continue
            for v in sorted(self.adj[u]):
                cand = (d + 1, sc + score.get(v, 0.0), path + [v])
                if v == dst:
                    if found is None or (cand[0], -cand[1]) < (found[0], -found[1]):
                        found = cand
                    continue
                if v not in best:
                    best[v] = cand
                    q.append(v)
        return found[2] if found else None

    def components(self, tabs: set[str]) -> list[set[str]]:
        seen, out = set(), []
        for t in sorted(tabs):
            if t in seen:
                continue
            comp, q = {t}, deque([t])
            while q:
                u = q.popleft()
                for v in self.adj[u]:
                    if v not in comp:
                        comp.add(v); q.append(v)
            seen |= comp
            out.append(comp)
        return out

    def connected(self, a: str, b: str) -> bool:
        return any(a in c and b in c for c in self.components({a, b}))


def unconditional_graph_expand(index: SchemaIndex, anchors: list[str], max_hops: int = 6, paths_per_pair: int = 2) -> list[str]:
    """B3 reference: conventional GraphRAG expansion = anchors + every table on up to `paths_per_pair` shortest FK paths between EVERY
    anchor pair (what `retrieval.find_join_paths` does), regardless of whether the question needs them."""
    out = list(anchors)
    for i, a in enumerate(anchors):
        for b in anchors[i + 1:]:
            for path in _all_shortest(index, a, b, max_hops)[:paths_per_pair]:
                out += [t for t in path if t not in out]
    return out


def _all_shortest(index: SchemaIndex, a: str, b: str, max_hops: int) -> list[list[str]]:
    res, best, q = [], None, deque([[a]])
    while q:
        p = q.popleft()
        if best is not None and len(p) - 1 > best:
            break
        if p[-1] == b:
            best = len(p) - 1; res.append(p); continue
        if len(p) - 1 >= max_hops:
            continue
        for v in sorted(index.adj[p[-1]]):
            if v not in p:
                q.append(p + [v])
    return res


# ------------------------------------------------------------------ internals
def _count(cfg: ContextConfig, text: str) -> int:
    return (cfg.token_counter or approx_tokens)(text)


def _is_text(c: dict) -> bool:
    return str(c.get("data_type", "")).lower().startswith(_TEXT_TYPES)


def _resolved_terms(ix: SchemaIndex, sel: list[str], grain: set[str], values: Mapping, samples: Mapping) -> set[str]:
    """Question terms explained by selected tables: table-name tokens, non-key column-name tokens (key columns do not resolve a
    child-grain term), stored/discovered value tokens."""
    res = set()
    for t in sel:
        res |= ix.name_toks[t]
        for c in ix.tables[t]["columns"]:
            k = c["name"]
            if k in ix.pkcols[t] or k in ix.fkcols[t]:
                res |= {w for w in ix.coltok[(t, k)] if w not in grain and w not in ix.name_toks[t]}   # key column explains plain terms, not grain terms
            else:
                res |= ix.coltok[(t, k)]
        for vs in list((samples.get(t) or {}).values()) + [v for (tt, _), v in values.items() if tt == t]:
            res |= {w for v in vs for w in toks(v)}
    return res


def _pick_columns(ix: SchemaIndex, t: str, cscore: Mapping, cfg: ContextConfig, reduce: bool) -> list[str]:
    cols = [c["name"] for c in ix.tables[t]["columns"]]
    if not reduce and len(cols) <= cfg.max_cols_full:
        return cols
    must = [c for c in cols if c in ix.pkcols[t] or c in ix.fkcols[t]]
    rest = sorted((c for c in cols if c not in must), key=lambda c: (-cscore.get((t, c), 0.0), cols.index(c)))
    keep = set(must) | {c for c in rest if cscore.get((t, c), 0.0) > 0}
    for c in rest:
        if len(keep) >= max(cfg.reduced_cols, len(must)):
            break
        keep.add(c)
    return [c for c in cols if c in keep]


def _edge_note(ix: SchemaIndex, e: tuple, agg: bool) -> tuple[str, str]:
    child, ccols, parent, pcols = e
    tc = ix.tables[child]
    one_one = set(ccols) == ix.pkcols[child] and len(ccols) > 0
    nullable = [c for c in tc["columns"] if c["name"] in ccols and c.get("nullable") is True]
    card = "1:1" if one_one else "N:1"
    note = f"{child}.{','.join(ccols)} -> {parent}.{','.join(pcols)} ({card}{', nullable FK: rows may lack a parent' if nullable else ''})"
    fan = ""
    if agg and not one_one:
        fan = f"FAN-OUT {parent} 1:N {child}: aggregating {parent} columns after this join multiplies rows (use COUNT(DISTINCT key) or pre-aggregate)"
    return note, fan


def _join_evidence(ix: SchemaIndex, sel: list[str], agg: bool, cfg: ContextConfig) -> list[Evidence]:
    s = set(sel)
    out, fans = [], []
    for e in ix.edges:
        if e[0] in s and e[2] in s:
            note, fan = _edge_note(ix, e, agg)
            out.append(Evidence("join", note, (e[0], e[2])))
            if fan:
                fans.append(Evidence("fanout", fan, (e[0], e[2])))
    return out[:cfg.max_join_lines] + fans[:3]


def _discover(ix, st, sel, terms, cfg, run, widen=False) -> None:
    """Targeted categorical value discovery (read-only SELECT DISTINCT ... LIMIT n); updates st['values'] / st['n_vq'] / st['evidence']."""
    if not run or not cfg.discover_values:
        return
    cscore = st["cscore"]
    cand = []
    for t in sel:
        if t not in ix.tables:
            continue                                                         # authorized tables only
        for c in ix.tables[t]["columns"]:
            k = c["name"]
            if not _is_text(c) or k in ix.pkcols[t] or k in ix.fkcols[t] or (t, k) in st["values"] or k in (st["samples"].get(t) or {}):
                continue
            toks_c = ix.coltok[(t, k)] | set(toks(c.get("description") or ""))
            m = len(toks_c & set(terms))
            if m or (widen and _is_text(c)):
                cand.append((-(m * 10 + (1 if widen else 0)) - cscore.get((t, k), 0.0), t, k))
    cand.sort()
    budget = cfg.max_value_queries * (2 if widen else 1) - st["n_vq"]
    for _, t, k in cand[:max(0, budget)]:
        sch, _, name = t.partition(".")
        if not (_IDENT.match(sch) and _IDENT.match(name) and _IDENT.match(k)):
            continue
        sql = f'SELECT DISTINCT "{k}" FROM "{sch}"."{name}" LIMIT {cfg.discover_limit + 1}'
        st["n_vq"] += 1
        try:
            _, rows = run(sql)
        except Exception as e:  # noqa: BLE001
            st["steps"].append(f"value discovery failed {t}.{k}: {str(e)[:60]}")
            st["values"][(t, k)] = []
            continue
        vals = sorted({str(r[0]) for r in rows if r and r[0] is not None})
        if len(rows) > cfg.discover_limit:
            st["values"][(t, k)] = []
            st["steps"].append(f"value discovery {t}.{k}: >{cfg.discover_limit} distinct, not rendered")
        else:
            st["values"][(t, k)] = vals
            st["evidence"].append(Evidence("value", f"{t}.{k}: {'/'.join(vals)}", (t,)))
            st["steps"].append(f"value discovery {t}.{k}: {len(vals)} values")


def _literal_status(ix, st, sel, lits) -> tuple[list[str], list[str]]:
    known = {v.lower() for t in sel for vs in (st["samples"].get(t) or {}).values() for v in vs}
    known |= {v.lower() for (t, _), vs in st["values"].items() if t in sel for v in vs}
    hit = [l for l in lits if l.lower() in known]
    return hit, [l for l in lits if l.lower() not in known]


def _assemble(ix: SchemaIndex, st: dict, cfg: ContextConfig, budget: int) -> ContextResult:
    """Render the selection; enforce the hard budget with the documented drop order."""
    sel = list(st["sel"]); roles = st["roles"]
    reduce_all = set(st.get("reduce", set()))
    vals_on = {k for k in st["values"] if st["values"][k]}
    joins_on = cfg.emit_join_evidence
    fan_on = True
    dropped: list[str] = []
    steps_b: list[str] = []

    def render():
        cols = {t: _pick_columns(ix, t, st["cscore"], cfg, t in reduce_all) for t in sel}
        tabs = []
        for t in sel:
            tt = dict(ix.tables[t]); keep = set(cols[t]); tt["columns"] = [c for c in tt["columns"] if c["name"] in keep]
            tabs.append(tt)
        samp: dict = {}
        if cfg.include_samples:
            for t in sel:
                if st["samples"].get(t):
                    samp[t] = {k: v for k, v in st["samples"][t].items() if k in cols[t]}
        for (t, k), vs in st["values"].items():
            if t in sel and (t, k) in vals_on and vs and k in cols[t]:
                samp.setdefault(t, {})[k] = vs
        body = cfg.renderer(tabs, samp, sel, roles) if cfg.renderer else render_schema(tabs, samp)
        hdr = ""
        extra = []
        for t in sel:
            hid = len(ix.tables[t]["columns"]) - len(cols[t])
            if hid > 0:
                extra.append(f"-- {t}: +{hid} more columns not shown")
        ev = _join_evidence(ix, sel, st["agg"], cfg) if joins_on else []
        lines = [e.text for e in ev if e.kind == "join"] if joins_on else []
        fans = [e.text for e in ev if e.kind == "fanout"] if fan_on and joins_on else []
        if lines:
            hdr += "\n-- FK JOINS (child -> parent; N:1 = many child rows per parent)\n" + "\n".join("-- " + l for l in lines)
        if fans:
            hdr += "\n" + "\n".join("-- " + f for f in fans)
        text = body + ("\n" + "\n".join(extra) if extra else "") + hdr
        return text, cols, ev

    text, cols, ev = render()
    n = _count(cfg, text)
    while n > budget:
        if vals_on:                                   # 1. discovered values, weakest tables first
            k = sorted(vals_on, key=lambda k: (roles.get(k[0]) in ("anchor", "pinned"), k))[0]
            vals_on.discard(k); steps_b.append(f"budget: dropped values {k[0]}.{k[1]}")
        elif fan_on and joins_on and any(e.kind == "fanout" for e in ev):   # 2. fan-out notes
            fan_on = False; steps_b.append("budget: dropped fan-out warnings")
        elif any(t not in reduce_all and roles.get(t) not in ("anchor", "pinned") and len(ix.tables[t]["columns"]) > 4 for t in sel):   # 3. reduce non-anchor columns
            t = [t for t in sel if t not in reduce_all and roles.get(t) not in ("anchor", "pinned")][-1]
            reduce_all.add(t); steps_b.append(f"budget: reduced columns of {t}")
        elif any(roles.get(t) in ("neighbour", "expanded") for t in sel):   # 4. neighbours / expansion additions (latest first)
            t = [t for t in sel if roles.get(t) in ("neighbour", "expanded")][-1]
            sel.remove(t); dropped.append(t); steps_b.append(f"budget: dropped table {t}")
        elif any(t not in reduce_all for t in sel):   # 5. reduce anchor/bridge columns
            t = [t for t in sel if t not in reduce_all][-1]
            reduce_all.add(t); steps_b.append(f"budget: reduced columns of {t}")
        elif joins_on:                                # 6. join evidence
            joins_on = False; steps_b.append("budget: dropped join evidence")
        elif sum(1 for t in sel if roles.get(t) == "anchor") > 1:   # 7. weakest anchor (never bridges needed for the others)
            t = [t for t in sel if roles.get(t) == "anchor"][-1]
            sel.remove(t); dropped.append(t); steps_b.append(f"budget: dropped anchor {t}")
        else:
            steps_b.append("budget: cannot fit (single minimal anchor)"); break
        text, cols, ev = render()
        n = _count(cfg, text)
    st["sel"] = sel
    insuff = list(st["insuff"])
    if dropped:
        insuff.append("budget_dropped: " + ", ".join(dropped))
    if n > budget:
        insuff.append("budget_exceeded")
    evid = [Evidence(roles.get(t, "anchor"), t, (t,)) for t in sel] + [e for e in st["evidence"] if e.kind in ("value", "value_miss") and (not e.tables or e.tables[0] in sel)] + ev
    return ContextResult(question=st["q"], tables=list(sel), text=text, evidence=evid, tokens=n, steps=st["steps"] + steps_b,
                         sufficient=not insuff, insufficiency=insuff, columns=cols, roles={t: roles.get(t, "anchor") for t in sel},
                         full_schema=False, expansions=st["exp"], n_value_queries=st["n_vq"], _st=st)


def _evaluate(ix: SchemaIndex, st: dict, cfg: ContextConfig) -> None:
    sel = st["sel"]
    st["insuff"] = []
    if not sel:
        st["insuff"].append("no_match: no table or column matches the question terms")
        return
    resolved = _resolved_terms(ix, sel, st["grain"], st["values"], st["samples"])
    cand = [t for t in st["terms"] if t not in resolved and t not in st["lit_terms"]]
    un = [t for t in cand if t in ix.vocab]                  # actionable: names something in the schema that is not in the context
    st["unmatched"] = un
    st["out_of_schema"] = [t for t in cand if t not in ix.vocab]   # not a schema name (English filler, values, unsupported concept): never drives expansion
    if un:
        st["insuff"].append("unmatched_terms: " + ", ".join(un))
    anchors = [t for t in sel if st["roles"].get(t) in ("anchor", "pinned")]
    ac = {tuple(sorted(c & set(anchors))) for c in ix.components(set(anchors)) if c & set(anchors)}
    if len(ac) > 1:
        st["insuff"].append("disconnected_anchors: " + " | ".join(",".join(g) for g in sorted(ac)))
    hit, miss = _literal_status(ix, st, sel, st["lits"])
    st["lit_miss"] = miss
    if miss and st["has_run"]:
        st["insuff"].append("unverified_literals: " + ", ".join(miss))


def _bridge(ix, st, cfg, anchors_new: list[str], hops: int) -> None:
    """Connect each new anchor to the already-selected set along its shortest FK path (Steiner nearest-first heuristic)."""
    sel, roles, sc = st["sel"], st["roles"], st["tscore"]
    for a in anchors_new:
        others = set(sel) - {a}
        if not others:
            continue
        path = ix.shortest_path(others, a, hops, sc)
        if path and len(path) > 2:
            mids = [t for t in path[1:-1] if t not in sel]
            if len([t for t in sel if roles.get(t) == "bridge"]) + len(mids) <= cfg.max_bridge_tables:
                for t in mids:
                    sel.append(t); roles[t] = "bridge"; st["evidence"].append(Evidence("bridge", f"{t} on FK path to {a}", (t,)))
                if mids:
                    st["steps"].append(f"bridge {'>'.join(path)}")


def _neighbours(ix, st, cfg, relaxed=False) -> list[str]:
    sel, roles = st["sel"], st["roles"]
    resolved = _resolved_terms(ix, sel, st["grain"], st["values"], st["samples"])
    un = {t for t in st["terms"] if t not in resolved and t not in st["lit_terms"] and t in ix.vocab}
    if not un:
        return []
    cands = []
    for t in sel:
        for n in sorted(ix.adj[t]):
            if n in sel or any(n == c[0] for c in cands):
                continue
            m = len(ix.name_toks[n] & un)
            if relaxed and {w for k in ix.tables[n]["columns"] for w in ix.coltok[(n, k["name"])]} & un:
                m += 1
            if m >= cfg.neighbour_min_match:
                cands.append((n, m + st["tscore"].get(n, 0.0) * 1e-3, sorted(ix.name_toks[n] & un)))
    cands.sort(key=lambda c: (-c[1], c[0]))
    added = []
    for n, _, why in cands[:cfg.max_neighbours]:
        sel.append(n); roles[n] = "neighbour"; added.append(n)
        st["evidence"].append(Evidence("neighbour", f"{n}: names unresolved term(s) {','.join(why)}", (n,), tuple(why)))
        st["steps"].append(f"neighbour {n} for {','.join(why)}")
    return added


def _new_state(question, ix, cfg, run, dense, samples) -> dict:
    terms = content_terms(question)
    lits = literal_terms(question)
    lit_terms = {w for l in lits for w in toks(l)}
    return dict(q=question, terms=terms, lits=lits, lit_terms=lit_terms, grain=grain_terms(question), agg=bool(_AGG.search(question)),
                tscore={}, cscore={}, rank=[], sel=[], roles={}, values={}, n_vq=0, exp=0, steps=[], evidence=[], insuff=[], has_run=run is not None,
                dense=dense, run=run, reduce=set(), unmatched=[], lit_miss=[], samples=dict(samples or {}))


def build_context(question: str, tables: list[dict], samples: Mapping | None = None, run_readonly: Run | None = None,
                  budget_tokens: int = 4000, config: ContextConfig | None = None, dense: Mapping | None = None,
                  index: SchemaIndex | None = None) -> ContextResult:
    cfg = config or ContextConfig()
    ix = index or SchemaIndex(tables, samples)
    shortcut = cfg.full_schema_cap_tokens > 0                    # recovery: with the shortcut disabled the whole catalogue is never rendered or counted here
    full_text = render_schema(tables, dict(samples or {}) if cfg.include_samples else {}) if shortcut else ""
    ft = _count(cfg, full_text) if shortcut else 0
    st = _new_state(question, ix, cfg, run_readonly, dense, samples)
    st["ix_ref"] = ix
    if shortcut and ft <= min(cfg.full_schema_cap_tokens, budget_tokens):
        sel = [t["table_id"] for t in tables]
        st.update(sel=sel, roles={t: "full" for t in sel}, steps=[f"full schema fits ({ft} <= cap {min(cfg.full_schema_cap_tokens, budget_tokens)} tokens): no retrieval"])
        text, ev = full_text, [Evidence("full_schema", f"{len(sel)} tables, {ft} tokens", tuple(sel))]
        if cfg.full_schema_evidence:
            ev += _join_evidence(ix, sel, st["agg"], cfg)
            text += "\n" + "\n".join("-- " + e.text for e in ev[1:])
        st["full"] = True
        return ContextResult(question, sel, text, ev, _count(cfg, text), st["steps"], True, [], {t["table_id"]: [c["name"] for c in t["columns"]] for t in tables},
                             {t: "full" for t in sel}, True, 0, 0, st)
    st["full"] = False
    st["tscore"] = ix.table_scores(st["terms"])
    st["cscore"] = ix.col_scores(st["terms"])
    st["rank"] = ix.rank(st["terms"], dense, cfg)
    st["mentions"] = ix.mentioned(question)
    anchors = _select_anchors(st, cfg)
    for a in anchors:
        st["sel"].append(a); st["roles"][a] = "anchor"; st["evidence"].append(Evidence("anchor", f"{a} (score {st['tscore'].get(a, 0):.2f})", (a,)))
    st["steps"].append("anchors: " + ", ".join(anchors) if anchors else "no anchors")
    _bridge(ix, st, cfg, anchors[1:], cfg.max_hops)
    _neighbours(ix, st, cfg)
    _discover(ix, st, st["sel"], st["terms"], cfg, run_readonly)
    _evaluate(ix, st, cfg)
    return _assemble(ix, st, cfg, budget_tokens)


def _select_anchors(st, cfg, skip: set | None = None, k: int | None = None) -> list[str]:
    skip = skip or set()
    rank = [(t, s) for t, s in st["rank"] if t not in skip]
    ment = [t for t in st.get("mentions", []) if t not in skip][:cfg.max_mentions] if cfg.use_mentions else []
    if not rank:
        return ment
    top = rank[0][1]
    rel = cfg.fill_rel if len(ment) >= 2 else cfg.anchor_rel
    out = list(ment) + [t for t, s in rank if s >= rel * top and t not in ment]
    out = out[:max(k or cfg.anchor_k, len(ment))]
    if len(out) < cfg.min_anchors:
        out += [t for t, _ in rank if t not in out][:cfg.min_anchors - len(out)]
    return out


def expand_context(ctx: ContextResult, signal: Signal | str = "auto", tables: list[dict] | None = None, run_readonly: Run | None = None,
                   budget_tokens: int = 4000, config: ContextConfig | None = None, dense: Mapping | None = None) -> ContextResult:
    """One evidence-driven expansion step. `signal`: Signal or a string "kind" / "kind:detail" (auto, unmatched_terms, disconnected,
    widen, missing_identifier:<name>, value_miss, full_schema).  Returns a NEW ContextResult; when nothing can be added the result
    is the same selection with step 'no_expansion_possible' (so callers can stop looping)."""
    import copy
    cfg = config or ContextConfig()
    if isinstance(signal, str):
        k, _, d = signal.partition(":")
        signal = Signal(k, d)
    st0 = ctx._st
    ix: SchemaIndex = st0["ix_ref"]
    run = run_readonly or st0.get("run")
    if st0.get("full"):
        out = copy.copy(ctx); out.steps = ctx.steps + ["no_expansion_possible: full schema already"]; out.expansions = ctx.expansions + 1
        return out
    st = {**st0, "sel": list(st0["sel"]), "roles": dict(st0["roles"]), "values": dict(st0["values"]), "steps": list(st0["steps"]),
          "evidence": list(st0["evidence"]), "reduce": set(), "exp": st0["exp"] + 1}
    before = (list(st["sel"]), len([v for v in st["values"].values() if v]), dict(st["roles"]))
    kind = signal.kind
    if kind == "auto":
        text = " ".join(ctx.insufficiency)
        kind = ("unmatched_terms" if "unmatched_terms" in text else "disconnected" if "disconnected" in text else
                "value_miss" if "unverified_literals" in text else "widen" if "no_match" in text else "widen")
    st["steps"].append(f"expand[{st['exp']}] {kind}{':' + signal.detail if signal.detail else ''}")
    if kind == "full_schema":
        full = render_schema(tables, dict(st0["samples"]) if cfg.include_samples else {}) if tables else None
        if full is not None and _count(cfg, full) <= budget_tokens:
            sel = [t["table_id"] for t in tables]
            st.update(sel=sel, roles={t: "full" for t in sel}, full=True)
            return ContextResult(ctx.question, sel, full, [Evidence("full_schema", "expansion to full schema", tuple(sel))], _count(cfg, full), st["steps"],
                                 True, [], {t["table_id"]: [c["name"] for c in t["columns"]] for t in tables}, {t: "full" for t in sel}, True, st["exp"], st["n_vq"], st)
        st["steps"].append("full schema does not fit")
    elif kind == "unmatched_terms":
        un = st.get("unmatched") or []
        added = _neighbours(ix, st, replace(cfg, max_neighbours=cfg.max_neighbours + 1), relaxed=True)
        if not added and un:
            sc = ix.table_scores(un)
            top = sorted(((t, s) for t, s in sc.items() if s > 0 and t not in st["sel"]), key=lambda x: (-x[1], x[0]))[:2]
            for t, s in top:
                st["sel"].append(t); st["roles"][t] = "expanded"
                st["evidence"].append(Evidence("expanded", f"{t} matches unresolved terms {','.join(un)}", (t,), tuple(un)))
                st["tscore"][t] = max(st["tscore"].get(t, 0), s)
                _bridge(ix, st, cfg, [t], cfg.max_hops + 2)
    elif kind == "disconnected":
        anchors = [t for t in st["sel"] if st["roles"].get(t) in ("anchor", "pinned")]
        for a in anchors[1:]:
            _bridge(ix, st, cfg, [a], cfg.max_hops + 3)
    elif kind == "widen":
        rank = [(t, s) for t, s in st["rank"] if t not in st["sel"]][:2]
        for t, s in rank:
            st["sel"].append(t); st["roles"][t] = "expanded"; st["evidence"].append(Evidence("expanded", f"{t} next-ranked", (t,)))
            _bridge(ix, st, cfg, [t], cfg.max_hops)
    elif kind == "missing_identifier":
        name = signal.detail.split(".")[-1].strip('"').lower()
        nt = set(toks(name))
        hits = sorted(((len(nt & (ix.name_toks[t] | {w for c in ix.tables[t]["columns"] for w in ix.coltok[(t, c["name"])] if c["name"].lower() == name})) +
                        (2 if any(c["name"].lower() == name for c in ix.tables[t]["columns"]) else 0), t) for t in ix.order if t not in st["sel"]), key=lambda x: (-x[0], x[1]))
        for s, t in hits[:1]:
            if s > 0:
                st["sel"].append(t); st["roles"][t] = "expanded"; st["evidence"].append(Evidence("expanded", f"{t} contains '{name}'", (t,)))
                _bridge(ix, st, cfg, [t], cfg.max_hops + 2)
    elif kind == "include":                                   # recovery: a table the conversation already uses (progressive retrieval across turns)
        t = signal.detail.strip()
        if t in ix.tables and t not in st["sel"]:
            # "pinned": the conversation itself needs this table (its specification names it). Under budget pressure it is kept before any weaker table, never before the hard limit.
            st["sel"].append(t); st["roles"][t] = "pinned"; st["evidence"].append(Evidence("pinned", f"{t} already in use in the conversation", (t,)))
            _bridge(ix, st, cfg, [t], cfg.max_hops + 2)
        elif t in ix.tables and st["roles"].get(t) != "pinned":
            # the table is already selected, but only as a ranked anchor, neighbour or expansion: those are what the budget drops first. A table the conversation needs is pinned in place, so
            # that including ANOTHER needed table can never displace it (found on exposed scenarios: a needed table retrieved as a neighbour was dropped by the next inclusion).
            st["roles"][t] = "pinned"; st["evidence"].append(Evidence("pinned", f"{t} already in use in the conversation (kept in place)", (t,)))
            st["steps"].append(f"pinned {t}")
    elif kind == "value_miss":
        _discover(ix, st, st["sel"], st["terms"], cfg, run, widen=True)
    st["reduce"] = set()
    _evaluate(ix, st, cfg)
    after = (list(st["sel"]), len([v for v in st["values"].values() if v]), dict(st["roles"]))
    if after == before:
        st["steps"].append("no_expansion_possible")
    return _assemble(ix, st, cfg, budget_tokens)


def adaptive_context(question: str, tables: list[dict], samples: Mapping | None = None, run_readonly: Run | None = None,
                     budget_tokens: int = 4000, config: ContextConfig | None = None, dense: Mapping | None = None,
                     index: SchemaIndex | None = None) -> ContextResult:
    """build_context, then expand_context on its own insufficiency signals (<= config.max_expansions, stops when nothing changes)."""
    cfg = config or ContextConfig()
    ctx = build_context(question, tables, samples, run_readonly, budget_tokens, cfg, dense, index)
    for _ in range(cfg.max_expansions):
        if ctx.sufficient or ctx.full_schema:
            break
        nxt = expand_context(ctx, "auto", tables, run_readonly, budget_tokens, cfg, dense)
        if nxt.tables == ctx.tables and nxt.n_value_queries == ctx.n_value_queries:
            ctx.steps = nxt.steps
            break
        ctx = nxt
    return ctx
