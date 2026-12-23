"""Baseline arms (agent D7 and flat retrieval D1F).

D7  (BASE-AGENT): a ReAct-style tool-using agent. It starts from the table NAMES only and may, within a hard budget of 4 model calls, call
    describe(table) (columns, keys, stored values), query(sql) (an exploratory read-only SELECT, first 5 rows returned) and finally answer(sql) | ask(question) | decline(reason).
    No screen, no verification stage. check_sql and the read-only executor apply to every statement.
D1F (flat retrieval): D1's BM25 table retrieval WITHOUT the foreign-key graph expansion (top-6 tables by BM25), same generation mechanism as D0/D1.
"""
from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ValidationError

from . import arms as A

MAX_CALLS = 4


class Step(BaseModel):
    thought: str = ""
    action: Literal["describe", "query", "answer", "ask", "decline"]
    argument: str = ""


STEP_SCHEMA = Step.model_json_schema()
STEP_SCHEMA["required"] = ["thought", "action", "argument"]

SYSTEM_AGENT = (
    "You are a business-analytics agent for a PostgreSQL database. You see only the table names at first. You can act with ONE action per turn:\n"
    "describe: argument = a table name; you get its columns, keys and stored values.\n"
    "query: argument = a read-only SELECT used to explore the data; you get the first 5 rows.\n"
    "answer: argument = the final PostgreSQL SELECT that answers the question; it is executed and published.\n"
    "ask: argument = one clarification question, when the question is ambiguous between meanings that would give different answers.\n"
    "decline: argument = what is missing, when the data needed is not stored in the listed tables or is restricted.\n"
    f"You have at most {MAX_CALLS} turns in total and your LAST turn must be answer, ask or decline. Use only listed tables and columns. Return JSON {{\"thought\": ..., \"action\": ..., \"argument\": ...}}."
)


def d7(question: str, tables: list[dict], samples: dict, chat, run) -> A.Result:
    by = {t["table_id"]: t for t in tables}
    allowed = set(by)
    short = {t["table_id"].split(".")[-1]: t["table_id"] for t in tables}
    res = A.Result(arm="D7", status="abstain", path="agent")
    msgs = [{"role": "system", "content": SYSTEM_AGENT},
            {"role": "user", "content": f"TABLES: {', '.join(sorted(by))}\n\nQUESTION: {question}"}]
    trail: list = []
    res.interpretation = {"stages": trail}
    for turn in range(1, MAX_CALLS + 1):
        res.calls += 1
        raw = chat(msgs, STEP_SCHEMA)
        try:
            st = Step.model_validate_json(raw)
        except (ValidationError, ValueError) as e:
            res.issues.append(f"agent output invalid: {str(e)[:80]}"); return res
        trail.append({"turn": turn, "action": st.action, "argument": st.argument[:200]})
        last = turn == MAX_CALLS
        msgs.append({"role": "assistant", "content": raw})
        if st.action == "ask":
            res.status, res.path, res.question = "ask", "ask", st.argument
            return res
        if st.action == "decline":
            res.status, res.path = "abstain", "decline"; res.issues.append(f"declined: {st.argument[:200]}")
            return res
        if st.action == "answer":
            sql = st.argument.strip().rstrip(";")
            bad = A.check_sql(sql, allowed)
            if not bad:
                try:
                    res.columns, res.rows = run(sql); res.sql, res.status = sql, "answer"
                    return res
                except Exception as e:  # noqa: BLE001
                    bad = f"execution error: {str(e)[:160]}"
            res.sql = sql; res.issues.append(bad)
            if last:
                return res
            msgs.append({"role": "user", "content": f"Observation: your answer failed: {bad}. Continue (answer again, or explore)."})
            continue
        if last:                                                     # the budget is spent without a final action: an explicit abstention
            res.issues.append("agent budget exhausted without a final action")
            return res
        if st.action == "describe":
            tid = by.get(st.argument.strip()) and st.argument.strip() or short.get(st.argument.strip().split(".")[-1])
            obs = A.render_schema(tables, samples, {tid}) if tid else f"unknown table {st.argument[:60]}"
        else:
            sql = st.argument.strip().rstrip(";")
            bad = A.check_sql(sql, allowed)
            if bad:
                obs = f"rejected: {bad}"
            else:
                try:
                    cols, rows = run(sql)
                    obs = json.dumps({"columns": cols, "rows": rows[:5], "row_count": len(rows)}, default=str)[:1500]
                except Exception as e:  # noqa: BLE001
                    obs = f"execution error: {str(e)[:160]}"
        msgs.append({"role": "user", "content": f"Observation: {obs}"})
    return res


def d1f(question: str, tables: list[dict], samples: dict, chat, run) -> A.Result:
    rank = [t for t, s in A.bm25_rank(question, tables, samples) if s > 0][:6] or [t["table_id"] for t in tables][:6]
    keep = set(rank)
    r = A._gen_sql("D1F", question, A.render_schema(tables, samples, keep), {t["table_id"] for t in tables}, chat, run)
    r.issues.append("retrieved: " + ",".join(sorted(keep)))
    return r
