"""Read-only SQL over an extracted dataset: a follow-up question never touches the source database.

The parent builds a SQLite database holding one table, `dataset`, from rows the user already approved. Model-written SQL is checked here
(one SELECT, only that table) and then run by sandbox_worker.py in a separate process with memory, CPU, wall-time, row and output limits
and a SQLite authorizer. The static check gives readable refusals; the authorizer and process limits are what enforce them.
"""
from __future__ import annotations

import datetime
import json
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import sqlglot
from sqlglot import expressions as exp
from sqlglot.tokens import TokenType

WORKER = Path(__file__).with_name("sandbox_worker.py")
TABLE = "dataset"
LIMITS = {"wall_s": 10, "cpu_s": 15, "memory_mb": 1024, "max_rows": 200, "max_bytes": 100_000}
STARTUP_GRACE_S = 30                    # the host can be heavily loaded; the query itself is bounded by wall_s inside the worker


class SandboxError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind                # refused | timeout | memory | error


@dataclass
class Table:
    """An extracted dataset as a SQLite image, built once per dataset."""
    blob: bytes
    columns: list[tuple[str, str]]      # (name, INTEGER | REAL | TEXT)
    rows: int


@dataclass
class Answer:
    sql: str                            # exactly what was executed
    columns: list
    rows: list
    truncated: bool
    ms: int


def _cell(v):
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (datetime.date, datetime.time)):
        return v.isoformat()
    if isinstance(v, float) and v != v:
        return None
    return v if v is None or isinstance(v, (int, float, str)) else str(v)


def build(columns: list[str], rows: list) -> Table:
    names = [str(c).lower() for c in columns]
    data = [[_cell(v) for v in r] for r in rows]
    types = []
    for i in range(len(names)):
        seen = {type(r[i]) for r in data if r[i] is not None}
        types.append("INTEGER" if seen == {int} else "REAL" if seen and seen <= {int, float} else "TEXT")
    quoted = ['"' + n.replace('"', '""') + '"' for n in names]
    con = sqlite3.connect(":memory:")
    try:
        con.execute(f"CREATE TABLE {TABLE} ({', '.join(f'{q} {t}' for q, t in zip(quoted, types))})")
        con.executemany(f"INSERT INTO {TABLE} VALUES ({', '.join('?' * len(names))})", data)
        con.commit()
        return Table(con.serialize(), list(zip(names, types)), len(data))
    finally:
        con.close()


def prepare(sql: str) -> str:
    """The statement to execute: one SELECT over `dataset` only, with every division made fractional (SQLite divides integers to integers)."""
    sql = sql.strip().rstrip(";").strip()
    if not sql or len(sql) > 20_000:
        raise SandboxError("refused", "empty or oversized query")
    try:
        trees = sqlglot.parse(sql, read="sqlite")
    except Exception as e:  # noqa: BLE001
        raise SandboxError("error", f"the query could not be parsed: {str(e)[:150]}") from e
    if len(trees) != 1 or trees[0] is None:
        raise SandboxError("refused", "exactly one statement is allowed")
    tree = trees[0]
    if not isinstance(tree, (exp.Select, exp.SetOperation)):
        raise SandboxError("refused", "only a SELECT is allowed")
    if tree.find(exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Command, exp.Pragma):
        raise SandboxError("refused", "only a SELECT is allowed")
    ctes = set()
    for w in tree.find_all(exp.With):
        if w.args.get("recursive"):
            raise SandboxError("refused", "recursive queries are not allowed")
        ctes |= {c.alias_or_name.lower() for c in w.expressions}
    for t in tree.find_all(exp.Table):
        if t.db or t.catalog or t.name.lower() not in ctes | {TABLE}:
            raise SandboxError("refused", f"only the table {TABLE!r} can be queried, not {t.sql(dialect='sqlite')!r}")
    return fractional(sql)


def fractional(sql: str) -> str:
    """Insert `* 1.0` before every division operator. `*` and `/` bind equally and left to right, so the meaning is otherwise unchanged,
    and the rest of the statement is executed exactly as written (strings and comments are not operators to the tokenizer)."""
    cuts = [t.start for t in sqlglot.tokenize(sql, read="sqlite") if t.token_type == TokenType.SLASH]
    for at in reversed(cuts):
        sql = sql[:at] + "* 1.0 " + sql[at:]
    return sql


def run(table: Table, sql: str, limits: dict | None = None) -> Answer:
    """Execute one query in the isolated worker. Raises SandboxError; never raises anything else for a bad query."""
    lim = {**LIMITS, **(limits or {})}
    statement = prepare(sql)
    payload = json.dumps({"sql": statement, "limits": lim}).encode() + b"\n" + table.blob
    t0 = time.perf_counter()
    try:
        p = subprocess.run([sys.executable, "-I", "-S", str(WORKER)], input=payload, capture_output=True,
                           timeout=lim["wall_s"] + STARTUP_GRACE_S, env={}, cwd="/")
    except subprocess.TimeoutExpired as e:
        raise SandboxError("timeout", f"the query did not finish within {lim['wall_s']} s") from e
    ms = int((time.perf_counter() - t0) * 1000)
    try:
        out = json.loads(p.stdout)
    except ValueError as e:                  # killed by a resource limit before it could report
        kind = "memory" if b"MemoryError" in p.stderr else "timeout"
        raise SandboxError(kind, f"the query exceeded a resource limit (exit {p.returncode})") from e
    if not out["ok"]:
        raise SandboxError(out["kind"], out["error"])
    return Answer(statement, out["columns"], out["rows"], out["truncated"], ms)
