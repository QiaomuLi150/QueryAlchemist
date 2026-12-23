"""Track A: risk-adaptive test-time computation for direct NL2SQL generation (arms A0-A4, A4R and the integrated candidate M20).

Evidence behind the design (docs/EVALUATION.md): the model writes the right SQL ~77% of the time in ONE call, the D5 joint disposition+SQL call reaches ~83%, and every
verification stage added nothing (5 of 6 wrong D6B answers pass all deterministic checks). Failures are semantic (grain, join, filter), so more *checking* does not help; the
remaining lever is more *samples* chosen by execution agreement, spent only where a task looks risky.

  generation  : greedy candidate (T=0, the D0 mechanism or, by config, the full D5 arm) + sampled candidates (T=0.7, seeds derived from (question, index)).
  selection   : ONE mechanism (`select_candidate`) for every multi-candidate arm: execute through check_sql + the injected read-only `run`, discard what does not execute,
                canonicalise results to a signature, pick the largest agreeing cluster; ties -> the cluster holding the greedy candidate, then fewest tables/joins.
                It sees only (index, kind, signature, table/join counts): never gold answers or expected rows.
  controller  : A4 computes a risk score from OBSERVABLE signals of the greedy candidate (SQL structure, FK relationship complexity, schema/semantic uncertainty, missing
                evidence), tiers it (low -> stop; medium -> one sample, stop on agreement else escalate; high -> up to 5 candidates + optional hooks).
  control     : A4R uses the same tier mix as A4 measured offline but assigns the tier by a seeded hash of the question (no risk signal).
Everything is deterministic apart from the injected `chat(messages, schema, temperature=None, seed=None)`; `run(sql) -> (columns, rows)` must be a read-only authorized
executor (the arms never weaken authorization: every candidate passes arms.check_sql first). Provider and budget stops propagate; the 8-call cap is enforced here.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal
from typing import Callable

import sqlglot
from sqlglot import exp

from ..diag import arms as A
from ..diag import d4 as D
from ..diag.arms import Result, attribute, check_sql, render_schema, samples_from_rows, score    # noqa: F401  (driver contract: arms_mod.Result/score/attribute/samples_from_rows)
from ..diag.arms7 import ARMS as _BASE_ARMS

Chat = Callable[..., str]
Run = Callable[[str], tuple]

MAX_CALLS = 8                                                # hard cap per start (driver M20_PER_START)
FEATURES = ("joins", "agg_join", "fanout", "nest", "anti", "having", "date", "distinct", "window", "setop",
            "fkpath", "unmatched", "neartie", "stored", "empty", "error")


# ------------------------------------------------------------------ configuration (versioned, hashed)
@dataclass(frozen=True)
class AdaptiveConfig:
    version: str = "m20-a-1"
    generator: str = "d0"                                    # "d0": arms._SYS_SQL + schema; "d5": the D5 joint disposition+SQL arm (greedy) and prompt (samples)
    sample_temperature: float = 0.7
    medium_samples: int = 1
    high_candidates: int = 5                                 # total candidates (greedy included) in the high tier / after escalation
    max_calls: int = MAX_CALLS
    weights: tuple = tuple((f, 1.0) for f in FEATURES)       # ((feature, weight), ...): score = sum(w*f)/sum(w), in [0, 1]
    risk_gate: bool = False                                  # True: tier by the risk score. False (frozen default, see docs/m20/TRACK_A.md): the offline signals do not discriminate,
                                                             # so every task starts in the medium tier and only candidate DISAGREEMENT escalates (documented fallback)
    t_low: float = 0.107                                     # score < t_low -> low tier   (used when risk_gate)
    t_high: float = 0.193                                    # score >= t_high -> high tier (used when risk_gate)
    random_mix: tuple = (0.40, 0.39, 0.21)                     # A4R tier probabilities (low, medium, high) = the tier mix of the risk-tiered A4S at the frozen thresholds on the pooled calibration set
    seed_salt: str = "m20"
    revise_rows: int = 5                                     # result rows shown to a critique/repair call (observable output only)

    def as_json(self) -> dict:
        return asdict(self)

    def content_hash(self) -> str:
        return hashlib.sha256(json.dumps(self.as_json(), sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def weight_map(self) -> dict:
        return dict(self.weights)


DEFAULT_CONFIG = AdaptiveConfig()


def derive_seed(question: str, index: int, salt: str = "m20") -> int:
    """Deterministic positive 31-bit integer seed of the sampled candidate `index` of a question."""
    return int(hashlib.sha256(f"{salt}|{index}|{question}".encode()).hexdigest()[:8], 16) & 0x7FFFFFFF


def unit_hash(question: str, salt: str) -> float:
    return int(hashlib.sha256(f"{salt}|route|{question}".encode()).hexdigest()[:8], 16) / 2 ** 32


# ------------------------------------------------------------------ call ledger (all LLM access, hard cap)
class CallCapExceeded(RuntimeError):
    """The per-start call cap was reached; the arm returns the best candidate so far."""


class Ledger:
    """Wraps the injected chat: counts calls, records purposes, enforces the hard cap. The only door to the model."""

    def __init__(self, chat: Chat, cap: int = MAX_CALLS):
        self._chat, self.cap, self.calls, self.purpose = chat, cap, [], "greedy"

    @property
    def left(self) -> int:
        return self.cap - len(self.calls)

    def __call__(self, messages, schema=None, temperature=None, seed=None) -> str:
        if self.left <= 0:
            raise CallCapExceeded(f"call cap {self.cap}")
        purpose = self.purpose + ("_repair" if self.purpose == "greedy" and len(messages) > 2 else "")
        temperature = 0.0 if temperature is None else temperature
        self.calls.append({"n": len(self.calls) + 1, "purpose": purpose, "temperature": temperature, **({"seed": seed} if seed is not None else {})})
        kw = {"temperature": temperature}
        if seed is not None:
            kw["seed"] = seed
        return self._chat(messages, schema, **kw)


# ------------------------------------------------------------------ candidates and the shared selector
@dataclass
class Candidate:
    index: int
    kind: str                                                # greedy | sample | repair
    sql: str | None = None
    seed: int | None = None
    temperature: float = 0.0
    columns: list = field(default_factory=list)
    rows: list = field(default_factory=list)
    error: str | None = None
    signature: str | None = None
    n_tables: int = 0
    n_joins: int = 0

    @property
    def executable(self) -> bool:
        return self.signature is not None


def _norm_value(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return f"b:{v}"
    if isinstance(v, (int, float, Decimal)):
        f = round(float(v), 6)
        return f"n:{f:.6f}"
    return f"s:{v}"


def signature(columns, rows) -> str:
    """Canonical result signature: column count + bag (multiset) of normalised rows. Column names and row order are ignored."""
    bag = sorted(json.dumps([_norm_value(x) for x in r]) for r in rows)
    return hashlib.sha256(json.dumps([len(columns), bag]).encode()).hexdigest()[:16]


def structure_counts(sql: str) -> tuple[int, int]:
    try:
        t = sqlglot.parse_one(sql, read="postgres")
    except Exception:  # noqa: BLE001
        return 99, 99
    ctes = {c.alias_or_name for c in t.find_all(exp.CTE)}
    return len([x for x in t.find_all(exp.Table) if x.name not in ctes]), len(list(t.find_all(exp.Join)))


@dataclass
class Selection:
    chosen: Candidate | None
    cluster_size: int = 0
    n_executable: int = 0
    n_total: int = 0
    n_clusters: int = 0
    sizes: tuple = ()
    agreement: float = 0.0                                   # cluster_size / n_executable
    tie_break: str = ""

    def stats(self) -> dict:
        return {"chosen_index": self.chosen.index if self.chosen else None, "cluster_size": self.cluster_size, "n_executable": self.n_executable, "n_total": self.n_total,
                "n_clusters": self.n_clusters, "sizes": list(self.sizes), "agreement": round(self.agreement, 3), "tie_break": self.tie_break}


def select_candidate(cands: list[Candidate]) -> Selection:
    """THE shared selector. Inputs: candidates carrying only (index, kind, signature, n_tables, n_joins). Largest agreeing cluster wins; a tie goes to the cluster that holds
    the greedy candidate, then to the cluster whose simplest member has the fewest tables+joins, then to the lowest index. Within a cluster: greedy first, then simplest."""
    ex = [c for c in cands if c.executable]
    if not ex:
        return Selection(None, n_total=len(cands), tie_break="no executable candidate")
    clusters: dict = {}
    for c in ex:
        clusters.setdefault(c.signature, []).append(c)
    top = max(len(v) for v in clusters.values())
    tied = [v for v in clusters.values() if len(v) == top]
    cost = lambda c: (0 if c.kind == "greedy" else 1, c.n_tables + c.n_joins, c.index)
    if len(tied) == 1:
        tb = "unique largest cluster"
    elif any(c.kind == "greedy" for v in tied for c in v):
        tied = [v for v in tied if any(c.kind == "greedy" for c in v)]; tb = "tie -> greedy cluster"
    else:
        tb = "tie -> fewest tables/joins"
    best = min(tied, key=lambda v: min((c.n_tables + c.n_joins, c.index) for c in v))
    chosen = min(best, key=cost)
    return Selection(chosen, top, len(ex), len(cands), len(clusters), tuple(sorted((len(v) for v in clusters.values()), reverse=True)), top / len(ex), tb)


# ------------------------------------------------------------------ risk: observable signals only
_STOP = set("""a an the of in on at to for from by with without and or not no never is are was were be been being do does did has have had how many much what which who whom whose when
where why that this these those than then them their there it its as per each all any every both either total number count average avg sum list show give tell me us our we you your
more most less least top highest lowest best worst first last over under between during after before since until about across among also only just ever still yet can could would should
will may might if so other another such same different new old""".split())


class SchemaIndex:
    """Question-independent schema facts: FK graph (undirected, plus child->parent edges), vocabulary of names and stored values."""

    def __init__(self, tables: list[dict], samples: dict):
        self.ids = [t["table_id"] for t in tables]
        self.edges = []                                      # (child, parent)
        for t in tables:
            for f in t.get("foreign_keys") or []:
                self.edges.append((t["table_id"], f["references_table"]))
        self.adj: dict = {}
        for c, p in self.edges:
            self.adj.setdefault(c, set()).add(p); self.adj.setdefault(p, set()).add(c)
        text = " ".join(" ".join([t["table_id"].replace(".", " ")] + [c["name"] for c in t["columns"]]) for t in tables)
        text += " " + " ".join(v for ts in samples.values() for vs in ts.values() for v in vs)
        self.vocab = set(A._words(text))
        self._by_name: dict = {}
        for tid in self.ids:
            self._by_name.setdefault(tid.split(".")[-1], []).append(tid)

    def resolve(self, name: str, db: str = "") -> str | None:
        if db and f"{db}.{name}" in self.ids:
            return f"{db}.{name}"
        hits = self._by_name.get(name) or []
        return hits[0] if len(hits) == 1 else None

    def dist(self, a: str, b: str, cap: int = 6) -> int:
        if a == b:
            return 0
        seen, frontier = {a}, {a}
        for d in range(1, cap + 1):
            frontier = {n for x in frontier for n in self.adj.get(x, ()) if n not in seen}
            if b in frontier:
                return d
            seen |= frontier
            if not frontier:
                break
        return cap + 1                                       # unconnected within the cap


_DATE_LIT = re.compile(r"^\d{4}-\d{2}(-\d{2})?")


def _sql_structure(tree) -> dict:
    cls = lambda *names: tuple(getattr(exp, n) for n in names if hasattr(exp, n))
    has = lambda *names: any(True for _ in tree.find_all(*cls(*names)))
    n_sel = len(list(tree.find_all(exp.Select)))
    anti = has("Not", "Except")
    if not anti:
        for j in tree.find_all(exp.Join):
            if (j.args.get("side") or "").upper() in ("LEFT", "RIGHT", "FULL") and any(isinstance(n.args.get("expression"), exp.Null) for n in tree.find_all(exp.Is)):
                anti = True
    date = has("Interval", "CurrentDate", "CurrentTimestamp", "DateTrunc", "Extract", "TimestampTrunc", "TsOrDsToDate") or any(
        isinstance(l, exp.Literal) and l.is_string and _DATE_LIT.match(l.this) for l in tree.find_all(exp.Literal))
    if not date:
        date = any(isinstance(c, exp.Cast) and str(c.args.get("to", "")).upper().startswith(("DATE", "TIMESTAMP")) for c in tree.find_all(exp.Cast))
    return {"n_joins": len(list(tree.find_all(exp.Join))), "has_agg": has("AggFunc"), "depth": max(0, n_sel - 1), "anti": anti, "having": has("Having"),
            "date": date, "distinct": has("Distinct"), "window": has("Window"), "setop": has("Union", "Except", "Intersect")}


def _fanout(F, idx: SchemaIndex, n_joins: int) -> float:
    """1.0: a non-DISTINCT aggregate over a PARENT column while a CHILD table of it is joined (rows duplicated), or two children of one parent joined together;
    0.5: COUNT(*)-style aggregate with a joined parent/child pair; 0 otherwise."""
    if F is None or n_joins == 0:
        return 0.0
    used = {t for t in F.tables_used if t in idx.ids}
    pairs = [(c, p) for c, p in idx.edges if c in used and p in used]
    if not pairs:
        return 0.0
    out = 0.0
    kids = Counter(p for _, p in pairs)
    for a in F.aggs:
        if a.distinct or a.func not in ("count", "sum", "avg"):
            continue
        tabs = {c.rpartition(".")[0] for c in a.cols if c}
        if not tabs:
            out = max(out, 0.5); continue
        if any(p in tabs and c not in tabs for c, p in pairs) or any(n > 1 for p, n in kids.items() if p in tabs):
            out = 1.0
    return out


def question_unmatched(question: str, idx: SchemaIndex) -> tuple[float, list]:
    words = [w for w in re.findall(r"[a-z][a-z0-9]+", question.lower()) if len(w) >= 3 and w not in _STOP]
    stems = [(w, A.canon._stem(w)) for w in dict.fromkeys(words)]
    miss = [w for w, s in stems if s not in idx.vocab and w not in idx.vocab]
    return (len(miss) / len(stems) if stems else 0.0), miss


@dataclass
class Risk:
    features: dict
    score: float
    detail: dict = field(default_factory=dict)


def risk_features(question: str, sql: str | None, tables: list[dict], samples: dict, *, columns=None, rows=None, first_try_error: bool = False, index: SchemaIndex | None = None) -> dict:
    """Every feature in [0, 1], from observable inputs only: the question, the schema + stored values, the greedy candidate and ITS result. No gold, no labels."""
    idx = index or SchemaIndex(tables, samples)
    f = {k: 0.0 for k in FEATURES}
    detail: dict = {}
    f["error"] = 1.0 if (first_try_error or sql is None) else 0.0
    f["unmatched"], detail["unmatched_words"] = question_unmatched(question, idx)
    rank = A.bm25_rank(question, tables, samples)
    top = rank[0][1] if rank else 0
    near = [t for t, s in rank[1:] if top > 0 and s >= 0.9 * top]
    f["neartie"] = min(len(near), 3) / 3
    detail["near_tie_tables"] = near[:3]
    if sql:
        try:
            tree = sqlglot.parse_one(sql, read="postgres")
        except Exception:  # noqa: BLE001
            tree = None
        _, F, _why = D.analyse(sql, tables)
        if tree is not None:
            s = _sql_structure(tree)
            f["joins"] = min(s["n_joins"], 4) / 4
            f["agg_join"] = 1.0 if s["has_agg"] and s["n_joins"] else 0.0
            f["nest"] = min(s["depth"], 3) / 3
            f["having"], f["date"], f["distinct"], f["window"], f["setop"] = (float(s[k]) for k in ("having", "date", "distinct", "window", "setop"))
            f["anti"] = 1.0 if s["anti"] or (F is not None and any(pol == "not_exists" for _, pol in F.exist)) else 0.0
            f["fanout"] = _fanout(F, idx, s["n_joins"])
            used = {t for t in (F.tables_used if F is not None else {idx.resolve(x.name, x.db) for x in tree.find_all(exp.Table)}) if t in idx.ids}
            if len(used) > 1:
                ul = sorted(used)
                longest = max(idx.dist(a, b) for i, a in enumerate(ul) for b in ul[i + 1:])
                f["fkpath"] = min(max(longest - 1, 0), 3) / 3
                detail["fk_longest"] = longest
        if F is not None and D.stored_value_findings(F, samples):
            f["stored"] = 1.0
    if rows is not None:
        if not rows or (len(rows) == 1 and all(v is None for v in rows[0])):
            f["empty"] = 1.0
    return {"features": f, "detail": detail}


def combine(features: dict, weights: dict) -> float:
    tot = sum(weights.values()) or 1.0
    return sum(weights.get(k, 0.0) * v for k, v in features.items()) / tot


def assess(question, sql, tables, samples, cfg: AdaptiveConfig, **kw) -> Risk:
    r = risk_features(question, sql, tables, samples, **kw)
    return Risk(r["features"], round(combine(r["features"], cfg.weight_map()), 4), r["detail"])


def tier_of(risk_score: float, cfg: AdaptiveConfig) -> str:
    return "low" if risk_score < cfg.t_low else ("high" if risk_score >= cfg.t_high else "medium")


def random_tier(question: str, cfg: AdaptiveConfig) -> str:
    u, (pl, pm, _) = unit_hash(question, cfg.seed_salt), cfg.random_mix
    return "low" if u < pl else ("medium" if u < pl + pm else "high")


# ------------------------------------------------------------------ generation helpers
_REVISE_SCHEMA = {"type": "object", "properties": {"critique": {"type": "string"}, "sql": {"type": "string"}}, "required": ["critique", "sql"], "additionalProperties": False}
_SYS_REVISE = (A._SYS_SQL.replace("Return JSON {\"sql\": ...}.", "") +
               " You are given a candidate query and its result. First write `critique`: does the query's grain (what one row represents), join path, filters, aggregation and "
               "output columns match every part of the question? Then return `sql`: the corrected query, or the same query if it is already right. Return JSON {\"critique\": ..., \"sql\": ...}.")


class _Engine:
    def __init__(self, name, question, tables, samples, chat, run, cfg, verify_repair=None, expand=None):
        self.name, self.q, self.tables, self.samples, self.run, self.cfg = name, question, tables, samples, run, cfg
        self.allowed = {t["table_id"] for t in tables}
        self.ledger = chat if isinstance(chat, Ledger) else Ledger(chat, cfg.max_calls)
        self.ctx = render_schema(tables, samples)
        self.verify_repair, self.expand = verify_repair, expand
        self.cands: list[Candidate] = []
        self.stages: list[dict] = []
        self.issues: list[str] = []
        self.greedy_res: Result | None = None

    # -- execution of one SQL: the same gate for every candidate
    def _executed(self, c: Candidate) -> Candidate:
        if not c.sql:
            return c
        fixed, _ = D.fix_reserved_aliases(c.sql.strip().rstrip(";"))
        c.sql = fixed
        bad = check_sql(fixed, self.allowed)
        if bad:
            c.error = bad; return c
        try:
            c.columns, c.rows = self.run(fixed)
        except Exception as e:  # noqa: BLE001
            c.error = f"execution error: {str(e)[:160]}"; return c
        c.signature = signature(c.columns, c.rows)
        c.n_tables, c.n_joins = structure_counts(fixed)
        return c

    def _add(self, c: Candidate, stage: str, **extra) -> Candidate:
        self.cands.append(c)
        self.stages.append({"stage": stage, "index": c.index, "sql_executes": c.executable, "signature": c.signature, "error": c.error, **extra})
        return c

    # -- greedy
    def greedy(self) -> Result:
        self.ledger.purpose = "greedy"
        if self.cfg.generator == "d5":
            r = D.d4(self.q, self.tables, self.samples, self.ledger, self.run)
        else:
            r = A._gen_sql(self.name, self.q, self.ctx, self.allowed, self.ledger, self.run)
        self.greedy_res = r
        c = Candidate(0, "greedy", r.sql, None, 0.0, list(r.columns), list(r.rows))
        if r.status == "answer":
            c.signature = signature(r.columns, r.rows); c.n_tables, c.n_joins = structure_counts(r.sql)
        else:
            c.error = "; ".join(map(str, r.issues))[:200] or r.status
        self.stages.append({"stage": "greedy", "index": 0, "calls": r.calls, "sql_executes": c.executable, "signature": c.signature, "error": c.error, "status": r.status})
        self.cands.append(c)
        self.issues += [str(i) for i in r.issues]
        return r

    # -- one sampled candidate (single call, no repair)
    def sample(self, ctx: str | None = None) -> Candidate:
        i = len(self.cands)
        seed = derive_seed(self.q, i, self.cfg.seed_salt)
        self.ledger.purpose = "sample"
        if self.cfg.generator == "d5":
            msgs, schema = D._messages(ctx or self.ctx, self.q), D.OUT_SCHEMA
        else:
            msgs = [{"role": "system", "content": A._SYS_SQL}, {"role": "user", "content": f"SCHEMA:\n{ctx or self.ctx}\n\nQUESTION: {self.q}"}]
            schema = A._SQL_SCHEMA
        raw = self.ledger(msgs, schema, temperature=self.cfg.sample_temperature, seed=seed)
        c = Candidate(i, "sample", None, seed, self.cfg.sample_temperature)
        try:
            data = json.loads(raw)
            if self.cfg.generator == "d5" and data.get("disposition", "ANSWER") != "ANSWER":
                c.error = f"disposition {data.get('disposition')}"
            else:
                c.sql = (data.get("sql") or "").strip().rstrip(";") or None
                c.error = None if c.sql else "no sql"
        except (ValueError, AttributeError, TypeError) as e:
            c.error = f"model output: {str(e)[:60]}"
        return self._add(self._executed(c), "sample", seed=seed)

    def draw_until(self, total: int, ctx: str | None = None, reserve: int = 0):
        while len(self.cands) < total and self.ledger.left > reserve:
            self.sample(ctx)

    # -- critique and revise / evidence-driven repair (one call)
    def revise(self, base: Candidate, purpose: str, instruction: str | None = None) -> Candidate | None:
        if not base.sql or self.ledger.left <= 0:
            return None
        shown = base.rows[: self.cfg.revise_rows]
        body = (f"SCHEMA:\n{self.ctx}\n\nQUESTION: {self.q}\n\nCANDIDATE SQL:\n{base.sql}\n\nCANDIDATE RESULT (columns {base.columns}; {len(base.rows)} rows, first {len(shown)}): "
                f"{json.dumps(shown, default=str)}" if base.executable else f"SCHEMA:\n{self.ctx}\n\nQUESTION: {self.q}\n\nCANDIDATE SQL (failed: {base.error}):\n{base.sql}")
        if instruction:
            body += f"\n\nVERIFIER FINDING TO ADDRESS: {instruction}"
        self.ledger.purpose = purpose
        raw = self.ledger([{"role": "system", "content": _SYS_REVISE}, {"role": "user", "content": body}], _REVISE_SCHEMA)
        c = Candidate(len(self.cands), "repair", None, None, 0.0)
        try:
            c.sql = (json.loads(raw)["sql"] or "").strip().rstrip(";") or None
        except (ValueError, KeyError, AttributeError, TypeError) as e:
            c.error = f"model output: {str(e)[:60]}"
        return self._add(self._executed(c), purpose)

    # -- result assembly
    def finish(self, sel: Selection, **interp) -> Result:
        calls = len(self.ledger.calls)
        res = Result(arm=self.name, status="abstain", calls=calls, issues=list(self.issues))
        if self.ledger.left <= 0:
            res.issues.append("call cap reached")
        ch = sel.chosen
        if ch is not None:
            res.status, res.sql, res.columns, res.rows = "answer", ch.sql, ch.columns, ch.rows
        else:
            last = next((c for c in reversed(self.cands) if c.sql), None)
            res.sql = last.sql if last else None
            res.issues.append("no candidate executed")
        res.interpretation = {"config": self.cfg.version, "config_hash": self.cfg.content_hash()[:16], "stages": self.stages, "calls": self.ledger.calls, "n_calls": calls,
                              "selection": sel.stats(), **interp}
        res.path = interp.get("tier", "fixed")
        return res


def _early(res: Result, eng: _Engine) -> Result:
    """The D5 greedy arm declined or asked: the disposition is final (no sampling on a non-answer); calls and trace are kept."""
    res.arm = eng.name
    res.calls = len(eng.ledger.calls)
    res.interpretation = {"config": eng.cfg.version, "config_hash": eng.cfg.content_hash()[:16], "stages": eng.stages, "calls": eng.ledger.calls, "n_calls": res.calls,
                          "tier": "none", "note": "disposition from the greedy D5 call is final"}
    return res


# ------------------------------------------------------------------ the arms
def make_arm(name: str, cfg: AdaptiveConfig = DEFAULT_CONFIG, verify_repair=None, expand=None):
    """Registry function (question, tables, samples, chat, run) -> arms.Result. name in A0 A1 A2 A3 A4 A4S A4R M20 (A4S = A4 forced to risk-score tiering; M20 = A4 with the D5 generator unless cfg says otherwise)."""
    kind = {"A0": "single", "A1": "revise", "A2": "bo3", "A3": "bo5", "A4": "risk", "A4S": "risk", "A4R": "random", "M20": "risk"}[name]
    if name == "A4S":                                        # the risk-score-tiered variant (what A4R controls for), whatever the frozen default gate says
        cfg = replace(cfg, risk_gate=True)
    if name == "M20" and cfg.generator != "d5":
        cfg = replace(cfg, generator="d5")

    def arm(question: str, tables: list[dict], samples: dict, chat: Chat, run: Run) -> Result:
        eng = _Engine(name, question, tables, samples, chat, run, cfg, verify_repair, expand)
        try:
            return _drive(eng, kind)
        except CallCapExceeded:
            return eng.finish(select_candidate(eng.cands), tier="capped")
    arm.__name__ = f"arm_{name}"
    return arm


def _drive(eng: _Engine, kind: str) -> Result:
    cfg = eng.cfg
    g = eng.greedy()
    if eng.cfg.generator == "d5" and g.status != "answer" and g.path.startswith(("ask", "decline")):
        return _early(g, eng)
    gc = eng.cands[0]
    if kind == "single":
        return eng.finish(select_candidate(eng.cands), tier="single")
    if kind == "revise":
        base, rev = gc, eng.revise(gc, "revise")
        sel = select_candidate([rev] if rev is not None and rev.executable else [base])        # the revision is used only if it executes; otherwise the first candidate stands
        return eng.finish(sel, tier="fixed_revise", revision_used=bool(rev is not None and rev.executable))
    if kind in ("bo3", "bo5"):
        eng.draw_until(3 if kind == "bo3" else 5)
        return eng.finish(select_candidate(eng.cands), tier=f"fixed_{kind}")
    # ---- risk-adaptive / random-routing control
    risk = None
    if kind == "risk":
        first_err = eng.greedy_res.calls > 1 or not gc.executable
        risk = assess(eng.q, gc.sql, eng.tables, eng.samples, cfg, columns=gc.columns, rows=gc.rows if gc.executable else None, first_try_error=first_err)
        tier = tier_of(risk.score, cfg) if cfg.risk_gate else "medium"
    else:
        tier = random_tier(eng.q, cfg)
    interp = {"risk": None if risk is None else {"score": risk.score, "features": risk.features, **risk.detail}, "initial_tier": tier, "routing": ("risk score" if cfg.risk_gate else "fallback: risk recorded, not used; disagreement-gated") if risk else "seeded hash (no risk signal)"}
    escalated = False
    if tier == "medium":
        eng.draw_until(1 + cfg.medium_samples)
        agree = gc.executable and all(c.signature == gc.signature for c in eng.cands[1:])
        eng.stages.append({"stage": "agreement_check", "agree": bool(agree)})
        if not agree:
            tier, escalated = "high", True
    if tier == "high":
        reserve = 1 if eng.verify_repair is not None else 0
        if eng.expand is not None:
            signal = {"risk": interp["risk"], "escalated": escalated, "selection": select_candidate(eng.cands).stats()}
            ctx2 = eng.expand(eng.ctx, signal)
            eng.stages.append({"stage": "expand", "applied": bool(ctx2 and ctx2 != eng.ctx)})
            eng.draw_until(cfg.high_candidates, ctx2 or None, reserve)
        else:
            eng.draw_until(cfg.high_candidates, None, reserve)
    sel = select_candidate(eng.cands)
    if tier == "high" and eng.verify_repair is not None and sel.chosen is not None:
        evidence = {"sql": sel.chosen.sql, "columns": sel.chosen.columns, "rows": sel.chosen.rows[:20], "selection": sel.stats(), "risk": interp["risk"]}
        instr = eng.verify_repair(sel.chosen.sql, evidence)
        if instr:
            rep = eng.revise(sel.chosen, "repair", instr)
            if rep is not None and rep.executable:               # a repair driven by a concrete verifier finding replaces the vote when it executes
                sel = Selection(rep, 1, sel.n_executable + 1, sel.n_total + 1, sel.n_clusters + 1, sel.sizes, sel.agreement, "evidence-driven repair adopted")
    return eng.finish(sel, tier=tier, escalated=escalated, **interp)


ARMS = {**_BASE_ARMS, **{n: make_arm(n) for n in ("A0", "A1", "A2", "A3", "A4", "A4S", "A4R", "M20")}}
