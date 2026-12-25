"""Questions about data are answered by SQL that actually runs, never by the model's own arithmetic.

Two scopes:
  dataset   the rows the user already approved, queried in the sandbox (sandbox.py); no new approval, nothing leaves those rows
  all_data  the source database through the M21 engine; the user approves the query (service.py)

For the dataset scope: one call writes SQLite, the sandbox runs it, and a second call that sees only the question and the query judges
whether the query answers it. One rewrite is allowed; if the judge still objects, the answer is shown with that objection.
Execution shows the number is real; it does not show it is the number that was asked for.
"""
from __future__ import annotations

import json

import pandas as pd

from . import sandbox

WRITER_SYSTEM = """You write ONE SQLite SELECT that answers a question about a dataset the user has already extracted. The only table is called dataset.
- SQLite dialect. No PostgreSQL syntax: no :: casts, no ILIKE, no EXTRACT, no percentile_cont (use median(x) or percentile(x, 90)).
- Empty values are NULL: test them with IS NULL / IS NOT NULL, and remember that x <> 'a' does not match NULL. True/false are stored as 1/0.
- Empty is not zero. "Never" means the value is 0; rows where it is empty are unknown (usually no history at all). Never let an ELSE branch put empty values into a "never" or "none" group: give them their own group or leave them out.
- A share or rate is AVG(CASE WHEN condition THEN 1.0 ELSE 0 END). The outcome rate is AVG(target), which skips unknown outcomes.
- Count different people or loans with COUNT(DISTINCT id).
- Apply every condition the user states and no other. If the question says "them" or "those", keep the conditions of the earlier question it refers to.
- If the columns do not hold what the question needs, set in_dataset false, say what is missing, and leave sql empty. Do not substitute a different column.
meaning = one short sentence naming what the result shows, without any numbers."""

WRITER_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["in_dataset", "missing", "sql", "meaning"],
                 "properties": {"in_dataset": {"type": "boolean"}, "missing": {"type": "string", "maxLength": 200},
                                "sql": {"type": "string"}, "meaning": {"type": "string", "maxLength": 200}}}

JUDGE_SYSTEM = """You check whether a SQL query answers a user's question about data. You did not write it and you do not see its result.
answers = true only if the query computes exactly what was asked: every condition the user stated and no other, the right quantity (count, share,
average, maximum) and the right unit (rows, or different people or loans). A query that counts empty (unknown) values as zero or as "never"
does not answer the question. Equivalent formulations are fine; judge meaning, not style.
If false, problem = one short sentence saying what is wrong."""

JUDGE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["answers", "problem"],
                "properties": {"answers": {"type": "boolean"}, "problem": {"type": "string", "maxLength": 240}}}


def describe(plan: dict, df: pd.DataFrame) -> str:
    """The dataset as the writer and the judge see it: row unit, population, and each column's meaning and observed values."""
    unit = {"applicant": "applicant", "history_record": f"record of {plan.get('unit_table', '')}", "group": "group"}.get(plan.get("grain"), "row")
    planned = {c["name"]: c for c in plan.get("columns", [])}
    target = (plan.get("target") or "").rpartition(".")[2]
    lines = [f"Table dataset: {len(df):,} rows, one row per {unit}. Population: {plan.get('population', '')}.",
             "Every row already meets that population: no column is needed for it and it must not be filtered on again.", "Columns:"]
    for name in df.columns:
        c = planned.get(name)
        if c:
            meaning = c["definition"] + {"zero": " (0 when there are no records)", "null": " (empty when there are no records)"}.get(c.get("when_no_rows"), "")
        elif name == target:
            meaning = "the outcome: 1 = payment difficulties, 0 = repaid without difficulties, empty = not yet known"
        elif name.startswith("sk_id"):
            meaning = "identifier"
        else:
            meaning = ""
        s = df[name]
        empty = int(s.isna().sum())
        if pd.api.types.is_numeric_dtype(s):
            seen = f"numbers from {s.min():g} to {s.max():g}" if s.notna().any() else "all empty"
        else:
            values = s.dropna().astype(str).unique()
            seen = "text, values: " + ", ".join(repr(v) for v in sorted(values)) if len(values) <= 25 else f"text, {len(values):,} different values"
        lines.append(f"- {name}: {meaning} [{seen}{f'; empty in {empty:,} rows' if empty else ''}]")
    return "\n".join(lines)


def _history_text(history: list[dict]) -> str:
    if not history:
        return ""
    return "\nEARLIER QUESTIONS ABOUT THIS DATASET (oldest first):\n" + "\n".join(f"- {h['question']}\n  SQL: {h['sql']}" for h in history[-3:])


def judge(model, question: str, words: str, context: str, sql: str, history: list[dict] | None = None) -> str:
    """"" when the independent check agrees the query answers the question, else what it says is wrong."""
    user = f"{context}{_history_text(history or [])}\n\nUSER'S WORDS: {words}\nQUESTION: {question}\n\nQUERY:\n{sql}"
    out = json.loads(model([{"role": "system", "content": JUDGE_SYSTEM}, {"role": "user", "content": user}], JUDGE_SCHEMA, "judge"))
    return "" if out["answers"] else (out["problem"].strip() or "the query may not match the question")


def ask_dataset(model, table: sandbox.Table, context: str, question: str, words: str, history: list[dict]) -> dict:
    """{"status": "answered" | "needs_other_data" | "failed", ...}. `model(messages, schema, purpose) -> str`."""
    messages = [{"role": "system", "content": WRITER_SYSTEM},
                {"role": "user", "content": f"{context}{_history_text(history)}\n\nUSER'S WORDS: {words}\nQUESTION: {question}"}]

    def write(feedback: str = "", previous: str = "") -> dict:
        extra = [{"role": "assistant", "content": json.dumps({"sql": previous})}, {"role": "user", "content": feedback}] if feedback else []
        return json.loads(model(messages + extra, WRITER_SCHEMA, "dataset_sql"))

    draft = write()
    if not draft["in_dataset"] or not draft["sql"].strip():
        return {"status": "needs_other_data", "missing": draft.get("missing", "").strip()}
    try:
        result = sandbox.run(table, draft["sql"])
    except sandbox.SandboxError as e:
        draft = write(f"That query failed: {e}. Write a corrected SQLite query.", draft["sql"])
        try:
            result = sandbox.run(table, draft["sql"])
        except sandbox.SandboxError as again:
            return {"status": "failed", "reason": str(again), "kind": again.kind}
    problem = judge(model, question, words, context, result.sql, history)
    if problem:
        second = write(f"A reviewer says that query does not answer the question: {problem} Write the correct query.", draft["sql"])
        if second["in_dataset"] and second["sql"].strip():
            try:
                rewritten = sandbox.run(table, second["sql"])
                draft, result = second, rewritten
                problem = judge(model, question, words, context, result.sql, history)
            except sandbox.SandboxError:
                pass                                       # keep the first result, with the reviewer's objection
        elif not second["in_dataset"]:
            return {"status": "needs_other_data", "missing": second.get("missing", "").strip()}
    return {"status": "answered", "sql": result.sql, "columns": result.columns, "rows": result.rows, "result_truncated": result.truncated,
            "meaning": draft["meaning"].strip(), "doubt": problem}
