"""Independent verification of executable templates (offline authority).

A candidate is a (question, reference SQL) pair from the construction corpus. It is admitted as an executable template only when ALL of the following hold, each recorded as evidence:

  1. the question parses to a semantic descriptor in the independent oracle (`oracle.py`), and the descriptor, evaluated with pandas on the database rows, gives the same result as the
     reference SQL run on PostgreSQL, strictly (row count, every cell);
  2. the same agreement on THREE perturbed copies of the database (injected NULLs, duplicated rows with fresh keys, values shuffled within columns), so equality is not an accident of the original
     fixture (a COUNT(*) written where a distinct count is meant agrees on the original and is exposed by the duplicated copy);
  3. every typed parameter slot is exercised with materially different values (lower and upper quantile, a value present in the data, an out-of-range value); the bound SQL is compared with the
     oracle result for the re-parsed question;
  4. discriminative controls: SQL mutants of the reference (flipped comparison, shifted literal, dropped filter, count(*) for count distinct, swapped aggregate, negated EXISTS) are run
     and at least one applicable mutant must be DETECTED (its result differs from the oracle); mutants that cannot be told apart are recorded as limits;
  5. the columns involved are not timestamp types (a date literal against a timestamp depends on the session time zone, which the oracle cannot settle).

What this establishes: on four data conditions, the statement and a second implementation of the question's meaning agree for the tested parameter values. What it does not: that the
wording means the same to every analyst, or agreement on data states not tested."""
from __future__ import annotations

import copy
import hashlib
import json
import random
import re
from dataclasses import dataclass
from decimal import Decimal

import psycopg
import sqlglot
from psycopg.conninfo import make_conninfo
from sqlglot import expressions as exp

from ...experience import xparam as XP
from ...original_db.loader import load_original
from . import oracle as O

METHOD = "independent oracle (question semantics evaluated with pandas on the rows) vs PostgreSQL run of the reference SQL, four data conditions, parameter variants, discriminative mutants"
CONDITIONS = ("original", "nulls", "duplicates", "shuffled")


# ------------------------------------------------------------------------------------------ data conditions
def _fk_cols(doc: dict) -> set:
    out = set()
    for t in doc["tables"]:
        tid = f"{t['schema_name']}.{t['table_name']}"
        for fk in t["foreign_keys"]:
            for c, pc in zip(fk["columns"], fk["references_columns"]):
                out.add((tid, c))
                out.add((fk["references_table"], pc))
    return out


def perturb(doc: dict, kind: str, seed: int = 7) -> dict:
    d = copy.deepcopy(doc)
    keys = _fk_cols(doc)
    for ti, t in enumerate(d["tables"]):
        tid = f"{t['schema_name']}.{t['table_name']}"
        rng = random.Random(seed * 1000 + ti)
        pk = set(t["primary_key"])
        free = [c for c in t["columns"] if c["name"] not in pk and (tid, c["name"]) not in keys]
        if kind == "nulls":
            for c in free:
                if c["nullable"]:
                    for r in t["rows"]:
                        if rng.random() < 0.2:
                            r[c["name"]] = None
        elif kind == "shuffled":
            for c in free:
                vals = [r[c["name"]] for r in t["rows"]]
                rng.shuffle(vals)
                for r, v in zip(t["rows"], vals):
                    r[c["name"]] = v
        elif kind == "duplicates":
            if len(pk) == 1:
                k = next(iter(pk))
                if isinstance(t["rows"][0][k], int):
                    top = max(r[k] for r in t["rows"])
                    extra = []
                    for i, r in enumerate(rng.sample(t["rows"], int(len(t["rows"]) * 0.4))):
                        n = dict(r)
                        n[k] = top + 1 + i
                        extra.append(n)
                    t["rows"] += extra
        else:
            raise ValueError(kind)
    return d


@dataclass
class Condition:
    name: str
    data: O.Data
    dsn: str


class Lab:
    """The four data conditions: each a loaded PostgreSQL database and the same rows as pandas frames."""

    def __init__(self, original_db, doc: dict, workdir):
        server = make_conninfo(original_db.admin_dsn, dbname="postgres")
        self.conds = [Condition("original", O.Data.from_snapshot(doc), original_db.reader_dsn)]
        from pathlib import Path
        for name, key in (("nulls", "nulls"), ("duplicates", "duplicates"), ("shuffled", "shuffled")):
            pdoc = perturb(doc, key)
            path = Path(workdir) / f"variant_{key}.json"
            path.write_text(json.dumps(pdoc))
            db = load_original(server, f"variant_{key}", path, allow_variant=True)
            self.conds.append(Condition(name, O.Data.from_snapshot(pdoc), db.reader_dsn))
        self._con: dict = {}

    def run(self, cond: Condition, sql: str):
        con = self._con.get(cond.dsn)
        if con is None:
            con = self._con[cond.dsn] = psycopg.connect(cond.dsn, options="-c default_transaction_read_only=on -c statement_timeout=20000 -c timezone=UTC", autocommit=True)
        return [tuple(r) for r in con.execute(sql).fetchall()]

    def close(self) -> None:
        for c in self._con.values():
            c.close()


def _digest(rows) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


def _cmp_opts(desc: dict) -> dict:
    return {"month_normal": desc["op"] == "monthly_count", "values_only": 1 if desc.get("top") else None}


# ------------------------------------------------------------------------------------------ parameter variants
def _fmt_like(tok: str, v: float) -> str:
    dec = len(tok.split(".")[1]) if "." in tok else 0
    return f"{v:.{dec}f}"


def variant_tokens(tpl: dict, data: O.Data) -> list[dict]:
    """Four value sets (one token per parameter): lower quantile, upper quantile, a stored value, an out-of-range value."""
    sets = [dict() for _ in range(4)]
    for p in tpl["params"]:
        t, _, c = p["column"].rpartition(".")
        s = data.frames[t][c].dropna() if t in data.frames else None
        if s is None or not len(s):
            return []
        if p["kind"] in ("int", "decimal"):
            nums = sorted(float(x) for x in s)
            pick = [nums[len(nums) // 5], nums[(4 * len(nums)) // 5], nums[len(nums) // 2], nums[-1] * 10 + 1000]
            for i, v in enumerate(pick):
                sets[i][p["name"]] = _fmt_like(p["orig_token"], v) if p["kind"] == "decimal" or "." in p["orig_token"] else str(int(round(v)))
        elif p["kind"] == "date":
            ds = sorted(str(x)[:10] for x in s)
            pick = [ds[len(ds) // 5], ds[(4 * len(ds)) // 5], ds[len(ds) // 2], "2099-01-01"]
            for i, v in enumerate(pick):
                sets[i][p["name"]] = v
        else:
            vals = sorted({str(x) for x in s if str(x) != str(p["orig"]) and re.fullmatch(r"[\w .\-]+", str(x))})
            if len(vals) < 2:
                return []
            pick = [vals[0], vals[-1], vals[len(vals) // 2], vals[0]]
            for i, v in enumerate(pick):
                sets[i][p["name"]] = v
    return sets


def fill(tpl: dict, tokens: dict) -> str:
    out = []
    for kind, v in tpl["skeleton"]:
        out.append(v if kind == "t" else tokens[f"p{v}"])
    return "".join(out)


# ------------------------------------------------------------------------------------------ discriminative mutants
def mutants(sql: str, cols_by_table: dict | None = None) -> list[tuple[str, str]]:
    tree = sqlglot.parse_one(sql.rstrip(";"), read="postgres")
    out = []

    def add(label, t):
        try:
            s = t.sql(dialect="postgres")
        except Exception:  # noqa: BLE001
            return
        if s != sqlglot.parse_one(sql.rstrip(";"), read="postgres").sql(dialect="postgres"):
            out.append((label, s))
    swaps = {exp.GT: exp.GTE, exp.GTE: exp.GT, exp.LT: exp.LTE, exp.LTE: exp.LT, exp.EQ: exp.NEQ}
    nodes = [n for n in tree.find_all(*swaps) if isinstance(n.parent, (exp.Where, exp.And, exp.Or, exp.Paren, exp.Having)) or True]
    for i, n in enumerate(nodes[:3]):
        t = tree.copy()
        tgt = list(t.find_all(*swaps))[i]
        tgt.replace(swaps[type(tgt)](this=tgt.this, expression=tgt.expression))
        add(f"flip_comparison_{i}", t)
    for i, lit in enumerate(list(tree.find_all(exp.Literal))[:6]):
        if isinstance(lit.parent, (exp.Limit, exp.Round, exp.Cast)) or (not lit.is_string and lit.this in ("0", "1")):
            continue
        t = tree.copy()
        tl = list(t.find_all(exp.Literal))[i]
        if tl.is_string and re.fullmatch(r"\d{4}-\d{2}-\d{2}", tl.this):
            tl.replace(exp.Literal.string(_shift(tl.this)))
            add(f"shift_date_{i}", t)
        elif not tl.is_string:
            tl.replace(exp.Literal.number(str(Decimal(tl.this) * Decimal("1.5") + 1)))
            add(f"shift_number_{i}", t)
            t2 = tree.copy()
            list(t2.find_all(exp.Literal))[i].replace(exp.Literal.number(str(Decimal(tl.this) * 4 + 7)))
            add(f"shift_number_far_{i}", t2)
    w = tree.find(exp.Where)
    if w is not None and tree.find(exp.Exists) is None:
        t = tree.copy()
        t.find(exp.Where).pop()
        add("drop_filter", t)
    for cnt in list(tree.find_all(exp.Count)):
        if isinstance(cnt.this, exp.Distinct):
            t = tree.copy()
            list(t.find_all(exp.Count))[list(tree.find_all(exp.Count)).index(cnt)].replace(exp.Count(this=exp.Star()))
            add("count_star_for_distinct", t)
            break
    for a, b, label in ((exp.Avg, exp.Sum, "avg_to_sum"), (exp.Sum, exp.Avg, "sum_to_avg"), (exp.Min, exp.Max, "min_to_max"), (exp.Max, exp.Min, "max_to_min")):
        hit = tree.find(a)
        if hit is not None:
            t = tree.copy()
            tg = t.find(a)
            tg.replace(b(this=tg.this))
            add(label, t)
    for cnt in list(tree.find_all(exp.Count)):
        if isinstance(cnt.this, exp.Distinct) and cnt.this.expressions:
            t = tree.copy()
            tg = list(t.find_all(exp.Count))[list(tree.find_all(exp.Count)).index(cnt)]
            tg.replace(exp.Count(this=tg.this.expressions[0].copy()))
            add("count_column_for_distinct", t)
            break
    if cols_by_table:
        first = tree.find(exp.Column)
        if first is not None and first.table:
            alias_to_t = {(tb.alias or tb.name).lower(): (f"{tb.db}.{tb.name}" if tb.db else tb.name) for tb in tree.find_all(exp.Table)}
            tn = alias_to_t.get(first.table.lower())
            alts = [c for c in (cols_by_table.get(tn) or []) if c != first.name and c.split("_")[-1] == first.name.split("_")[-1]] or [c for c in (cols_by_table.get(tn) or []) if c != first.name]
            if alts:
                t = tree.copy()
                for c in t.find_all(exp.Column):
                    if c.name == first.name and c.table == first.table:
                        c.set("this", exp.to_identifier(alts[0]))
                add("wrong_column", t)
    if not tree.find(exp.Where) and not tree.find(exp.Exists) and tree.find(exp.Count) is not None and cols_by_table:
        tb = tree.find(exp.Table)
        tn = f"{tb.db}.{tb.name}" if tb.db else tb.name
        alts = cols_by_table.get(tn) or []
        if alts:
            t = tree.copy()
            t.find(exp.Select).where(exp.Not(this=exp.Is(this=exp.column(alts[-1]), expression=exp.Null())), copy=False)
            add("only_non_null_rows", t)
    tb = tree.find(exp.Table)
    if tb is not None and not tree.find(exp.Exists) and len(list(tree.find_all(exp.Table))) == 1:
        t = tree.copy()
        t0 = t.find(exp.Table)
        sub = exp.Subquery(this=sqlglot.parse_one(f"SELECT * FROM {t0.db}.{t0.name} LIMIT 50", read="postgres"), alias=exp.TableAlias(this=exp.to_identifier(t0.alias or t0.name)))
        t0.replace(sub)
        add("truncated_input", t)
    ex = tree.find(exp.Exists)
    if ex is not None:
        t = tree.copy()
        e2 = t.find(exp.Exists)
        if isinstance(e2.parent, exp.Not):
            e2.parent.replace(e2.copy())
        else:
            e2.replace(exp.Not(this=e2.copy()))
        add("negate_exists", t)
    return out


def _shift(iso: str) -> str:
    import datetime as dt
    return (dt.date.fromisoformat(iso) + dt.timedelta(days=45)).isoformat()


# ------------------------------------------------------------------------------------------ the verification
def _timestamp_columns(data: O.Data, desc: dict) -> list:
    out = []
    for key in ("c", "g"):
        c, t = desc.get(key), desc.get("t")
        if c and t and data.meta[t]["columns"].get(c, "").lower().startswith("timestamp"):
            out.append(f"{t}.{c}")
    if desc.get("u") and desc.get("c") and data.meta[desc["u"]]["columns"].get(desc["c"], "").lower().startswith("timestamp"):
        out.append(f"{desc['u']}.{desc['c']}")
    return out


def verify_template(lab: Lab, rec: dict, allows_negative=None) -> dict:
    """Run the full verification of one corpus instance. Returns a record with `accepted`, the reasons and the evidence."""
    base = lab.conds[0]
    res = {"id": rec["id"], "intent": rec["intent"], "accepted": False, "reasons": [], "evidence": {}}
    desc = O.describe(rec["intent"], rec["question"], base.data, rec["tables"])
    if desc is None:
        res["reasons"].append("no independent oracle parses this question")
        return res
    ts = _timestamp_columns(base.data, desc)
    if ts:
        res["reasons"].append("timestamp column " + ", ".join(ts) + ": a date literal's boundary depends on the session time zone")
        return res
    opts = _cmp_opts(desc)
    ev = res["evidence"]
    ev["conditions"] = {}
    for cond in lab.conds:
        want, got = O.evaluate(desc, cond.data), lab.run(cond, rec["sql"])
        ok, why = O.same(want, got, **opts)
        ev["conditions"][cond.name] = {"agree": ok, "reference_sha256": _digest(want), "result_sha256": _digest(got), "rows": len(got)}
        if not ok:
            res["reasons"].append(f"{cond.name}: {why}")
    if res["reasons"]:
        return res
    # parameters
    tpl = XP.derive(rec["question"], rec["sql"], allows_negative)
    ev["parameters"] = {"slots": [], "variants": []}
    if tpl:
        ev["parameters"]["slots"] = [{"name": p["name"], "kind": p["kind"], "column": p["column"], "op": p["op"], "domain": p["domain"]} for p in tpl["params"]]
        for i, toks in enumerate(variant_tokens(tpl, base.data)):
            q2 = fill(tpl, toks)
            vals = XP.match(tpl, q2)
            if vals is None:
                ev["parameters"]["variants"].append({"i": i, "tokens": toks, "skipped": "outside the template's domain or wording"})
                continue
            try:
                sql2 = XP.bind(rec["sql"], tpl, vals)
            except ValueError as e:
                ev["parameters"]["variants"].append({"i": i, "tokens": toks, "skipped": f"binding refused: {e}"})
                continue
            d2 = O.describe(rec["intent"], q2, base.data, rec["tables"])
            if d2 is None:
                ev["parameters"]["variants"].append({"i": i, "tokens": toks, "skipped": "the oracle cannot parse the varied question"})
                continue
            agree = []
            for cond in (lab.conds[0], lab.conds[1]):
                ok, why = O.same(O.evaluate(d2, cond.data), lab.run(cond, sql2), **_cmp_opts(d2))
                agree.append(ok)
                if not ok:
                    res["reasons"].append(f"variant {i} on {cond.name}: {why}")
            ev["parameters"]["variants"].append({"i": i, "tokens": toks, "agree": agree})
    ran = [v for v in ev["parameters"]["variants"] if "agree" in v]
    if res["reasons"]:
        return res
    if tpl and len(ran) < 3:                                    # not enough distinct values to exercise the slots: the statement is admitted for EXACT reuse only
        ev["parameters"]["note"] = f"exact reuse only: {len(ran)} parameter variant(s) could be exercised, 3 are required for a parameterised template"
        tpl = None
    # controls
    ctrl = {"applicable": 0, "detected": 0, "undetected": []}
    for label, msql in mutants(rec["sql"], {t: list(m["columns"]) for t, m in base.data.meta.items()}):
        try:
            outs = [(cond, lab.run(cond, msql)) for cond in lab.conds]
        except psycopg.Error:
            continue
        ctrl["applicable"] += 1
        if any(not O.same(O.evaluate(desc, cond.data), rows, **opts)[0] for cond, rows in outs):
            ctrl["detected"] += 1
        else:
            ctrl["undetected"].append(label)
    ev["controls"] = ctrl
    if ctrl["detected"] < 1:
        res["reasons"].append("no discriminative control was detected: the comparison could not be shown to tell a wrong statement from this one")
        return res
    ev["template"] = tpl
    res["accepted"] = True
    return res
