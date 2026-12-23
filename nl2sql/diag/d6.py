"""D6: capability-preserving adaptive harness.

Evidence driving the design (see docs/EVALUATION.md): D0's generation call answers ~85-95% of answerable tasks with 0-3 wrong; the JOINT disposition+SQL output of D4/D5 lowered that (19/24, 14/22)
while its disposition channel was the only thing that handled non-answers (10/10 declines). D6 therefore SEPARATES the two concerns:

  S  screen   (1 call, only when `screen=True`): analysis-first disposition ANSWER | ASK | DECLINE over the authorized schema. Output carries NO answer SQL, except competing readings for ASK.
  G  generate (1 call): EXACTLY the D0 generation mechanism (arms._SYS_SQL, schema render, {"sql"} output, one repair of an execution/safety failure).
  V  verify   (selective, language-independent signals only): reserved-word alias rewrite, stored-value findings, empty-result signal, ranking-measure completion (ORDER BY measure shown next to the entity).
  Ambiguity is MATERIAL only when the competing readings, executed on the data, return different results (code decides, not the model).
Adaptive reasoning: no extra reasoning on the first generation; ONE escalated repair call with an analysis-first schema when a verification signal fires.
Variants (same function, different flags; registry arms6.py): D6 (screen+gen+verify), D6A (gen+verify, no screen: the D0 + selective verification ablation), D6S (screen+gen, no verify).
Never weakens security: `check_sql` + the caller's read-only executor are applied to every statement, including readings.
"""
from __future__ import annotations

import json
from typing import Literal

import sqlglot
from pydantic import BaseModel, ValidationError
from sqlglot import exp

from . import arms as A
from . import d4 as D

MAX_CALLS = 4


class Reading(BaseModel):
    label: str
    sql: str


class Screen(BaseModel):
    analysis: str = ""
    disposition: Literal["ANSWER", "ASK", "DECLINE"] = "ANSWER"
    reason: str = ""
    clarification: str | None = None
    readings: list[Reading] = []


SCREEN_SCHEMA = Screen.model_json_schema()
SCREEN_SCHEMA["required"] = ["analysis", "disposition", "reason"]

SYSTEM_SCREEN = (
    "You are the front door of a business-analytics assistant. You can see ONLY the authorized tables listed under SCHEMA. Never guess or mention tables or columns that are not listed. "
    "You do NOT write the answer query. Decide one disposition after reading the question against the schema (`analysis`, two sentences at most: which listed columns each quantity could mean).\n"
    "ANSWER - the listed columns can answer it and one reading is clearly intended. This is the default: ordinary wording variation (synonyms of stored values, colloquial phrasing, a vague word the "
    "question defines, words that merely resemble data you do not have) is NOT a reason to ask or decline.\n"
    "ASK - the data is there but the meaning is unsettled: two or more readings are each supported by the schema, would give DIFFERENT answers, and nothing in the question or schema says which is "
    "meant (an undefined business term, an unspecified measure when several columns could be it, an ambiguous time basis or entity). Give each reading as complete PostgreSQL SELECT in `readings` "
    "(at least two) and one specific `clarification` question. Never decline a question whose columns exist; ask.\n"
    "DECLINE - a quantity or attribute the question names is not stored in any listed column (never substitute a proxy), a forecast or cause is requested, or it concerns restricted data outside the "
    "authorized tables. Say in `reason` what is missing."
)

SYSTEM_ESCALATE = ("You write one PostgreSQL SELECT that answers the user's business question using ONLY the tables and columns listed. Use exact stored values shown in VALUES when filtering text columns. "
                   "First write `analysis` (which tables, join path, grain and filters the question needs), then the corrected `sql`. Return JSON {\"analysis\": ..., \"sql\": ...}.")
SYSTEM_SCREEN_B = SYSTEM_SCREEN + (
    "\nREADINGS (always): in `readings` list every materially different way the question could be answered from the listed columns, each as ONE complete PostgreSQL SELECT with a short label; "
    "exactly one reading when the question has a single clear meaning. Readings must differ in what they compute (a different measure, time basis, entity or definition), never only in presentation, "
    "aliases, column order or extra columns. Choose ASK whenever two readings would give different answers.")

ESCALATE_SCHEMA = {"type": "object", "properties": {"analysis": {"type": "string"}, "sql": {"type": "string"}}, "required": ["analysis", "sql"], "additionalProperties": False}


def _complete_ranking(sql: str) -> tuple[str, bool]:
    """Language-independent completion: a query that ranks (ORDER BY an aggregate or column, with LIMIT) and does not output the ordering expression gets it appended to the select list."""
    try:
        t = sqlglot.parse_one(sql, read="postgres")
    except Exception:  # noqa: BLE001
        return sql, False
    if not isinstance(t, exp.Select) or not t.args.get("limit") or not t.args.get("order") or t.args.get("group") is None and not t.find(exp.AggFunc):
        return sql, False
    order = t.args["order"].expressions
    if not order:
        return sql, False
    key = order[0].this
    if not t.find(exp.AggFunc) and not isinstance(key, exp.Column):
        return sql, False
    outs = {e.this.sql() if isinstance(e, exp.Alias) else e.sql() for e in t.expressions} | {e.alias for e in t.expressions if isinstance(e, exp.Alias)}
    if key.sql() in outs or (isinstance(key, exp.Column) and key.name in outs):
        return sql, False
    if isinstance(key, exp.Column) and not t.find(exp.AggFunc) and len(t.expressions) > 1 and key.sql() not in outs:
        pass
    t.set("expressions", t.expressions + [exp.alias_(key.copy(), "ranking_value")])
    return t.sql(dialect="postgres"), True


def make(name: str, screen: bool, verify: bool, readings_always: bool = False):
    def arm(question: str, tables: list[dict], samples: dict, chat, run) -> A.Result:
        allowed = {t["table_id"] for t in tables}
        ctx = A.render_schema(tables, samples)
        res = A.Result(arm=name, status="abstain")
        trail: list = []
        res.interpretation = {"stages": trail}

        def exec_checked(sql: str):
            bad = A.check_sql(sql, allowed)
            if bad:
                return None, bad
            try:
                return run(sql), None
            except Exception as e:  # noqa: BLE001
                return None, f"execution error: {str(e)[:160]}"

        def prep(sql: str) -> str:
            sql, renamed = D.fix_reserved_aliases(sql.strip().rstrip(";"))
            if renamed:
                res.issues.append("renamed reserved-word aliases: " + ",".join(renamed))
            return sql

        # ---- S: screen
        if screen:
            res.calls += 1
            raw = chat([{"role": "system", "content": SYSTEM_SCREEN_B if readings_always else SYSTEM_SCREEN}, {"role": "user", "content": f"SCHEMA:\n{ctx}\n\nQUESTION: {question}"}], SCREEN_SCHEMA)
            try:
                sc = Screen.model_validate_json(raw)
            except (ValidationError, ValueError) as e:
                sc = Screen()                                      # fail OPEN to the D0 mechanism: an unparsable screen must not veto answerable work
                res.issues.append(f"screen output invalid ({str(e)[:60]}); continued as ANSWER")
            trail.append({"stage": "screen", "disposition": sc.disposition, "reason": sc.reason[:300]})
            if sc.disposition == "DECLINE":
                res.status, res.path = "abstain", "decline"
                res.issues.append(f"declined: {sc.reason[:200]}")
                return res
            readings = list(sc.readings)
            if (sc.disposition == "ASK" or readings_always) and len(readings) >= 2:
                def run_readings(rds):
                    execs, errs = [], []
                    for rd in rds:
                        rsql = prep(rd.sql)
                        _, F, why = D.analyse(rsql, tables)
                        bad = [f for f in (D.stored_value_findings(F, samples) if F is not None else []) if f.hard]
                        if bad or (F is None and why):
                            errs.append(f"{rd.label}: {(bad[0].msg if bad else why)}"); continue
                        got, err = exec_checked(rsql)
                        (execs.append(got) if got else errs.append(f"{rd.label}: {err}"))
                    return execs, errs
                execs, errs = run_readings(readings)
                if sc.disposition == "ASK" and errs and len(execs) < len(readings) and res.calls < MAX_CALLS:      # one structural repair of unexecutable readings
                    res.calls += 1
                    fix = chat([{"role": "system", "content": SYSTEM_SCREEN}, {"role": "user", "content": f"SCHEMA:\n{ctx}\n\nQUESTION: {question}"},
                                {"role": "assistant", "content": raw}, {"role": "user", "content": "Some readings could not be executed: " + "; ".join(errs[:3]) + ". Return the same JSON with corrected complete SQL for every reading."}], SCREEN_SCHEMA)
                    try:
                        sc2 = Screen.model_validate_json(fix)
                        if sc2.readings:
                            readings, sc.clarification = list(sc2.readings), sc2.clarification or sc.clarification
                            execs, errs = run_readings(readings)
                    except (ValidationError, ValueError):
                        pass
                material = len(execs) >= 2 and D.materially_different(execs)
                trail.append({"stage": "materiality", "executed": len(execs), "errors": errs[:3], "material": material, "declared": sc.disposition})
                if material or (sc.disposition == "ASK" and len(execs) < 2):          # an explicit ASK stays an ASK when its readings cannot be verified (trusted, flagged)
                    res.status, res.path, res.question = "ask", "ask:material" if material else "ask:unverified", sc.clarification or " / ".join(r.label for r in readings)
                    return res
                res.issues.append("ambiguity immaterial (readings return identical results)")
            elif sc.disposition == "ASK":
                if len(sc.readings) < 2 and not readings_always:
                    res.status, res.path, res.question = "ask", "ask:unverified", sc.clarification or sc.reason     # explicit ASK without readings: trusted, flagged
                    return res

        # ---- G: generate (the D0 mechanism)
        msgs = [{"role": "system", "content": A._SYS_SQL}, {"role": "user", "content": f"SCHEMA:\n{ctx}\n\nQUESTION: {question}"}]
        escalated = False
        reason = ""
        for attempt in range(2):
            if res.calls >= MAX_CALLS:
                break
            res.calls += 1
            raw = chat(msgs, ESCALATE_SCHEMA if escalated else A._SQL_SCHEMA)
            try:
                sql = prep(json.loads(raw)["sql"])
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                res.issues.append(f"model output: {str(e)[:80]}"); return res
            sql, completed = _complete_ranking(sql) if verify else (sql, False)
            if completed:
                res.issues.append("ranking measure appended to the select list")
            signal = None
            got, err = exec_checked(sql)
            if err:
                signal = err
            elif verify:
                _, F, _why = D.analyse(sql, tables)
                hard = [f for f in (D.stored_value_findings(F, samples) if F is not None else []) if f.hard]
                if hard:
                    signal = "validation: " + hard[0].msg
                elif not got[1]:
                    signal = "the query returned no rows although the question expects a result; check stored values, joins and filters"
            trail.append({"stage": "generate", "attempt": attempt + 1, "escalated": escalated, "signal": (signal or "")[:200]})
            if signal is None:
                res.columns, res.rows = got
                res.sql, res.status, res.path = sql, "answer", "answer"
                return res
            if attempt == 1 or err and ("unauthorized" in err or "write" in err):
                if got and not err:                                 # a signal-only empty result on the last try is still a valid published answer
                    res.columns, res.rows = got
                    res.sql, res.status, res.path = sql, "answer", "answer-empty"
                    res.issues.append(signal)
                    return res
                res.sql = sql; res.issues.append(signal); res.path = "unverified"
                return res
            res.sql = sql; res.issues.append(signal)
            escalated = verify                                       # adaptive reasoning: the repair carries an analysis-first schema only in verifying variants
            msgs = [{"role": "system", "content": SYSTEM_ESCALATE if escalated else A._SYS_SQL}, msgs[1],
                    {"role": "assistant", "content": json.dumps({"sql": sql})},
                    {"role": "user", "content": f"That needs correction: {signal}. Return the corrected JSON."}]
        return res
    arm.__name__ = name.lower()
    return arm


d6 = make("D6", screen=True, verify=True)
d6a = make("D6A", screen=False, verify=True)
d6s = make("D6S", screen=True, verify=False)
d6b = make("D6B", screen=True, verify=True, readings_always=True)
