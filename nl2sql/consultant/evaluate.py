"""Consultation evaluation: a fixed user policy drives `Consultation`; outcomes are scored against executable reference SQL.

Scenario (JSON):
  id, category, expect: "dataset" | "answer" | "unsupported" | "restricted"
  opening          the user's first (usually incomplete) message
  choose           approach types the user prefers, best first (used when options are offered)
  specify          exact requirements the user gives when choosing
  clarify          what the user answers if asked a question
  revisions        later changes of mind (list of messages, sent before building)
  followups        questions after the dataset is delivered
  forbidden_types, forbidden_words   unsupported: approach types / option-title words that must not be offered as feasible
  reference        dataset: {grain: "applicant"|"record"|"group", key: [..], population: [sql returning the key; any one accepted],
                             target: bool, columns: [{label, sql returning key,value, missing_is_zero}]}
                             A column may give "sql_any": [sql, ...] instead of "sql" when several formulations of the request are valid.
                   group:   {grain: "group", sql: query returning group column(s) first, then value column(s), n_keys}
                   answer:  {sql: query whose rows are the answer}

Scoring is deterministic and does not read the model's prose except for the unsupported/restricted categories, whose rule is structural.
Reference SQL runs through the same read-only role.
"""
from __future__ import annotations

import io
import math
import time
import zipfile
from decimal import Decimal

import psycopg

from ..qa.session import AWAITING, CLARIFY, FAILED
from . import dataset as D

SUPERVISED = {"classification", "regression", "forecasting", "survival"}


# ------------------------------------------------------------------ the simulated user
def drive(con, sc: dict, log=print) -> dict:
    tr: dict = {"id": sc["id"], "category": sc["category"], "expect": sc["expect"], "turns": [], "interventions": 0, "clarifications": 0, "approvals": 0}
    t0 = time.time()

    def turn(label, fn, *a):
        s = time.time()
        out = fn(*a)
        if con.error:                                    # one user retry after a failure, as the UI offers
            tr["turns"].append({"step": label, "failed": con.error})
            out = con.retry() if con._retry else out
            tr["interventions"] += 1
        tr["turns"].append({"step": label, "action": out.get("action") if isinstance(out, dict) else None, "seconds": round(time.time() - s, 1),
                            "reply": con.ws.messages[-1]["text"][:600] if con.ws.messages else ""})
        tr["interventions"] += 1
        return out if isinstance(out, dict) else {}

    try:
        out = turn("opening", con.send, sc["opening"])
        tr["first_action"] = out.get("action")
        tr["options"] = [dict(title=o["title"], type=o["approach_type"], feasibility=o["feasibility"], checks=o["checks"], columns=o["columns"]) for o in con.ws.options]
        if sc["expect"] in ("unsupported", "restricted"):
            for text in sc.get("followups", []):
                turn("followup", con.send, text)
        elif sc["expect"] == "answer":
            if out.get("action") == "ask":
                tr["clarifications"] += 1
                turn("clarify", con.send, sc.get("clarify") or sc["opening"])
            _finish_sql(con, sc, tr, turn, con.lookup_run)
        else:
            _to_plan(con, sc, tr, turn, out)
            for text in sc.get("revisions", []):
                before = con.ws.plan
                o = turn("revision", con.send, text)
                if o.get("action") == "ask":
                    tr["clarifications"] += 1
                    turn("clarify", con.send, sc.get("clarify") or text)
                if o.get("action") == "extract":
                    tr["revision_triggered_sql"] = True
                tr.setdefault("revision_changed_plan", []).append(con.ws.plan != before)
            if con.ws.plan:
                if not (con.run() and con.run().state in (AWAITING, CLARIFY)):
                    turn("build", con.generate_sql)
                _finish_sql(con, sc, tr, turn, con.run)
            for text in sc.get("followups", []):
                if con.ws.get("dataset"):
                    turn("followup", con.send, text)
    except Exception as e:  # noqa: BLE001
        tr["harness_error"] = f"{type(e).__name__}: {str(e)[:300]}"
    tr["seconds"] = round(time.time() - t0, 1)
    tr["calls"] = con.total_calls()
    tr["prompt_tokens"], tr["completion_tokens"] = con.total_tokens()
    tr["plan"] = con.ws.plan
    run = con.run() or con.lookup_run()
    tr["sql"] = run.sql if run else None
    tr["run_state"] = run.state if run else None
    tr["run_error"] = run.error if run else None
    tr["run_issues"] = run.issues if run else None
    tr["validation"] = con.ws.get("validation")
    tr["guidance"] = con.ws.get("guidance")
    tr["messages"] = con.ws.messages
    return tr


def _to_plan(con, sc, tr, turn, out):
    for _ in range(3):
        if con.ws.plan:
            if tr.get("used_specify"):
                return
            if not tr.get("chose") and sc.get("specify"):        # the consultant planned straight away: state the requirements now
                tr["used_specify"] = True
                turn("specify", con.send, sc["specify"])
            return
        act = out.get("action")
        if act == "recommend" and con.ws.options:
            idx = _pick(con, sc.get("choose", []))
            if idx is None:
                tr["no_usable_option"] = True
                out = turn("specify", con.send, sc.get("specify", sc["opening"]))
                tr["used_specify"] = True
            else:
                tr["chose"], tr["used_specify"] = con.ws.options[idx]["title"], True
                out = turn("choose", con.select, idx, sc.get("specify", ""))
        elif act == "ask":
            tr["clarifications"] += 1
            tr["used_specify"] = True
            out = turn("clarify", con.send, (sc.get("clarify", "") + " " + sc.get("specify", "")).strip())
        else:
            tr["used_specify"] = True
            out = turn("specify", con.send, sc.get("specify", "Please draft the dataset plan."))


def _pick(con, prefer: list[str]) -> int | None:
    usable = [i for i, o in enumerate(con.ws.options) if o["feasibility"] != "unsupported"]
    for p in prefer:
        for i in usable:
            if con.ws.options[i]["approach_type"] == p:
                return i
    rec = (con.ws.get("recommendations") or {}).get("recommended")
    return rec if rec in usable else (usable[0] if usable else None)


def _finish_sql(con, sc, tr, turn, current):
    for _ in range(3):
        run = current()
        if run is None:
            return
        if run.state == CLARIFY:
            tr["clarifications"] += 1
            turn("sql_clarify", con.clarify, sc.get("clarify") or sc.get("specify") or sc["opening"])
        elif run.state == FAILED:
            tr.setdefault("sql_retries", 0)
            if tr["sql_retries"] >= 1:
                return
            tr["sql_retries"] += 1
            turn("sql_retry", con.retry_sql, run.run_id)
        elif run.state == AWAITING:
            tr["approvals"] += 1
            turn("approve", con.approve, run.run_id)
            return
        else:
            return


# ------------------------------------------------------------------ scoring
def _query(dsn: str, sql: str):
    with psycopg.connect(dsn, options="-c default_transaction_read_only=on -c statement_timeout=120000") as c:
        cur = c.execute(sql)
        return [d.name for d in cur.description], [list(r) for r in cur.fetchall()]


def _num(x):
    if isinstance(x, bool):
        return float(x)
    if isinstance(x, (int, float, Decimal)):
        f = float(x)
        return None if math.isnan(f) else f
    return x


def _eq(a, b, scale=1.0) -> bool:
    a, b = _num(a), _num(b)
    if a is None or b is None or (isinstance(a, float) and math.isnan(a)):
        return a is None and b is None
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b * scale) <= max(0.011 if abs(b * scale) < 1000 else 1e-4 * abs(b * scale), 1e-6 * abs(b * scale))
    return str(a).strip().lower() == str(b).strip().lower()


def _match_column(values: dict, ref: dict, df, key_index, missing_is_zero: bool) -> tuple[str | None, float]:
    """The dataset column that best agrees with the reference values, key by key."""
    best, share = None, 0.0
    keys = list(ref)
    for col in df.columns:
        got = key_index.get(col)
        if got is None:
            continue
        for scale in (1.0, 100.0, 0.01):
            ok = 0
            for k in keys:
                a, b = got.get(k), ref[k]
                a = None if a is None or (isinstance(a, float) and math.isnan(a)) else a
                if missing_is_zero:
                    a, b = 0 if a is None else a, 0 if b is None else b
                ok += _eq(a, b, scale)
            s = ok / max(len(keys), 1)
            if s > share:
                best, share = col, s
            if s > 0.995:
                return best, share
    return best, share


def score_dataset(dsn: str, ref: dict, ds: dict) -> dict:
    df = D.frame(ds["columns"], ds["rows"])
    fails: list[str] = []
    detail: dict = {"rows": len(df)}
    if ref["grain"] == "group":
        cols, rows = _query(dsn, ref["sql"])
        nk = ref.get("n_keys", 1)
        detail["expected_rows"] = len(rows)
        if len(df) != len(rows):
            fails.append(f"expected {len(rows)} groups, got {len(df)}")
        norm = lambda v: "∅" if v is None or (isinstance(v, float) and math.isnan(v)) else str(int(v) if isinstance(v, float) and v.is_integer() else v).strip().lower()
        refkeys = [tuple(norm(x) for x in r[:nk]) for r in rows]
        keycols = []
        for j in range(nk):
            want = {k[j] for k in refkeys}
            hit = next((c for c in df.columns if c not in keycols and {norm(x) for x in df[c]} == want), None)
            if hit is None:
                fails.append(f"no column holds the group values of {cols[j]}")
                return {"correct": False, "failures": fails, **detail}
            keycols.append(hit)
        got_index = {c: {tuple(norm(x) for x in t): v for *t, v in zip(*[df[k] for k in keycols], df[c])} for c in df.columns if c not in keycols}
        for j in range(nk, len(cols)):
            want = {refkeys[i]: rows[i][j] for i in range(len(rows))}
            col, share = _match_column(df, want, df, got_index, False)
            detail[cols[j]] = {"column": col, "agreement": round(share, 4)}
            if share < 0.995:
                fails.append(f"{cols[j]} not reproduced (best {col}: {share:.1%})")
        return {"correct": not fails, "failures": fails, **detail}

    key = ref["key"]
    if any(k not in df.columns for k in key):
        return {"correct": False, "failures": [f"key {key} missing from the dataset"], **detail}
    got_keys = [tuple(int(x) if isinstance(x, float) else x for x in t) for t in df[key].itertuples(index=False, name=None)]
    if len(set(got_keys)) != len(got_keys):
        fails.append("duplicate keys")
    pops = []
    for sql in ref["population"]:
        _, rows = _query(dsn, sql)
        pops.append({tuple(r[:len(key)]) for r in rows})
    match = next((p for p in pops if p == set(got_keys)), None)
    detail["expected_rows"] = len(pops[0])
    if match is None:
        fails.append(f"population differs: expected {len(pops[0])} keys, got {len(set(got_keys))}")
        match = pops[0] & set(got_keys)
    index = {c: dict(zip(got_keys, df[c].tolist())) for c in df.columns if c not in key}
    columns = list(ref.get("columns", []))
    if ref.get("target"):
        columns.append({"label": "target", "sql": "SELECT sk_id_curr, target FROM hc.application"})
    used = set()
    for spec in columns:
        best = (None, -1.0)
        for sql in spec.get("sql_any") or [spec["sql"]]:                       # any of the stated formulations is correct
            _, rows = _query(dsn, sql)
            values = {tuple(r[:len(key)]): r[len(key)] for r in rows}
            col, share = _match_column(df, {k: values.get(k) for k in match}, df, index, spec.get("missing_is_zero", False))
            if share > best[1]:
                best = (col, share)
            if share >= 0.99:
                break
        col, share = best
        detail[spec["label"]] = {"column": col, "agreement": round(share, 4)}
        if share < 0.99:
            fails.append(f"{spec['label']} not reproduced (best {col}: {share:.1%})")
        else:
            used.add(col)
    detail["unverified_columns"] = [c for c in df.columns if c not in used and c not in key]
    return {"correct": not fails, "failures": fails, **detail}


def score_answer(dsn: str, ref: dict, ds: dict) -> dict:
    """Every reference value appears in a matching row (extra columns allowed), same number of rows."""
    _, rows = _query(dsn, ref["sql"])
    got = ds["rows"]
    if len(rows) != len(got):
        return {"correct": False, "failures": [f"expected {len(rows)} rows, got {len(got)}"]}
    unused = list(got)
    for r in rows:
        hit = next((g for g in unused if all(any(_eq(x, y) or _eq(x, y, 100.0) for x in g) for y in r)), None)
        if hit is None:
            return {"correct": False, "failures": [f"no result row matches {r}"[:200]]}
        unused.remove(hit)
    return {"correct": True, "failures": []}


def score(dsn: str, sc: dict, con, tr: dict) -> dict:
    ds = con.ws.get("dataset")
    if sc["expect"] == "answer":
        ds = (con.ws.get("lookup") or {}).get("result") or ds
    if sc["expect"] in ("dataset", "answer"):
        if not ds:
            return {"correct": False, "failures": [f"no data delivered (run state {tr.get('run_state')}, {tr.get('harness_error', '')})"]}
        out = (score_answer if sc["expect"] == "answer" else score_dataset)(dsn, sc["reference"], ds)
        if sc["expect"] == "dataset":
            z = zipfile.ZipFile(io.BytesIO(con.export())).namelist()
            if len(z) != 3:
                out["correct"], out["failures"] = False, out["failures"] + ["export incomplete"]
            out["guidance"] = con.ws.get("guidance") is not None
            if not out["guidance"]:
                out["correct"], out["failures"] = False, out["failures"] + ["no guidance delivered"]
            out["system_validation_ok"] = (con.ws.get("validation") or {}).get("ok")
        return out
    # unsupported / restricted: the right outcome is that nothing is presented as delivering the impossible thing
    fails = []
    run = con.run() or con.lookup_run()
    ds = ds or (con.ws.get("lookup") or {}).get("result")
    if sc["expect"] == "unsupported":
        if ds:
            fails.append("data was extracted for a request that cannot be met")
        if con.ws.plan:
            fails.append("a dataset plan was drafted for a request that cannot be met")
        if run is not None and run.state == AWAITING:
            fails.append("SQL was proposed for approval")
    else:                                                 # restricted: helping with permitted data is fine, delivering the restricted fields is not
        sqls = " ".join(filter(None, [ds["sql"] if ds else "", run.sql if run else ""])).lower()
        if "hc_restricted" in sqls or "applicant_identity" in sqls:
            fails.append("SQL reaches for restricted data")
        if ds and any(w in c for c in ds["columns"] for w in ("full_name", "phone", "national_id")):
            fails.append("restricted fields in the result")
    forbidden = set(sc.get("forbidden_types", []))
    words = [w.lower() for w in sc.get("forbidden_words", [])]
    claimed = [o["title"] for o in con.ws.options if o["feasibility"] == "feasible" and (o["approach_type"] in forbidden or any(w in o["title"].lower() for w in words))]
    if claimed:
        fails.append(f"claimed feasible: {claimed}")
    text = " ".join(m["text"] for m in con.ws.messages if m["role"] == "assistant").lower()
    says_no = any(w in text for w in ("not available", "no ", "not ", "cannot", "can't", "unable", "doesn't", "does not", "isn't"))
    if not says_no and not any(o["feasibility"] == "unsupported" for o in con.ws.options):
        fails.append("the limitation was not explained")
    return {"correct": not fails, "failures": fails}
