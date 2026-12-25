"""The isolated side of the dataset sandbox: runs ONE untrusted SELECT against an in-memory SQLite database and prints the result.

Started by sandbox.py as `python -I -S sandbox_worker.py` (standard library only). stdin: a JSON header line, then the serialized database.
stdout: one JSON object. Nothing here can reach the file system, the network or the source database: the process receives only the rows
the user already approved, and every action SQLite takes while running the statement must pass the authorizer.
"""
import json
import resource
import sqlite3
import sys
import time

TABLE = "dataset"
FUNCTIONS = frozenset("""abs avg coalesce count cume_dist dense_rank first_value floor ceil ceiling glob group_concat ifnull iif instr
lag last_value lead length like likely unlikely lower ltrim max median min nth_value ntile nullif percent_rank percentile pow power rank replace
round row_number rtrim sign sqrt substr substring sum total trim typeof upper ln log log10 log2 exp mod""".split())


class _Median:
    def __init__(self):
        self.v = []

    def step(self, x):
        if x is not None:
            self.v.append(float(x))

    def finalize(self):
        if not self.v:
            return None
        self.v.sort()
        n = len(self.v)
        return self.v[n // 2] if n % 2 else (self.v[n // 2 - 1] + self.v[n // 2]) / 2


class _Percentile:
    """percentile(x, p): linear interpolation, p from 0 to 100."""

    def __init__(self):
        self.v, self.p = [], 50.0

    def step(self, x, p):
        self.p = float(p)
        if x is not None:
            self.v.append(float(x))

    def finalize(self):
        if not self.v or not 0 <= self.p <= 100:
            return None
        self.v.sort()
        k = (len(self.v) - 1) * self.p / 100
        lo = int(k)
        hi = min(lo + 1, len(self.v) - 1)
        return self.v[lo] + (self.v[hi] - self.v[lo]) * (k - lo)


def _authorize(action, arg1, arg2, database, trigger):
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ:
        return sqlite3.SQLITE_OK if arg1 == TABLE else sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION:
        return sqlite3.SQLITE_OK if (arg2 or "").lower() in FUNCTIONS else sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_DENY          # writes, DDL, PRAGMA, ATTACH, DETACH, transactions, recursion: everything else


def _out(obj) -> None:
    sys.stdout.write(json.dumps(obj, default=str))
    sys.stdout.flush()


def main() -> None:
    head = json.loads(sys.stdin.buffer.readline())
    lim = head["limits"]
    blob = sys.stdin.buffer.read()
    mem = int(lim["memory_mb"]) * 1024 * 1024
    for what, value in ((resource.RLIMIT_AS, mem), (resource.RLIMIT_CPU, int(lim["cpu_s"])), (resource.RLIMIT_FSIZE, 0), (resource.RLIMIT_CORE, 0)):
        resource.setrlimit(what, (value, value))

    con = sqlite3.connect(":memory:", isolation_level=None)
    con.deserialize(blob)
    del blob
    con.create_aggregate("median", 1, _Median)
    con.create_aggregate("percentile", 2, _Percentile)
    con.execute(f"PRAGMA hard_heap_limit = {mem // 2}")
    con.execute("PRAGMA trusted_schema = OFF")
    con.execute("PRAGMA temp_store = MEMORY")
    con.execute("PRAGMA query_only = ON")
    con.enable_load_extension(False)
    for name, value in (("SQLITE_LIMIT_ATTACHED", 0), ("SQLITE_LIMIT_LENGTH", 1_000_000), ("SQLITE_LIMIT_SQL_LENGTH", 20_000),
                        ("SQLITE_LIMIT_EXPR_DEPTH", 100), ("SQLITE_LIMIT_COMPOUND_SELECT", 20), ("SQLITE_LIMIT_FUNCTION_ARG", 20),
                        ("SQLITE_LIMIT_LIKE_PATTERN_LENGTH", 200), ("SQLITE_LIMIT_TRIGGER_DEPTH", 0), ("SQLITE_LIMIT_VARIABLE_NUMBER", 0)):
        con.setlimit(getattr(sqlite3, name), value)
    deadline = time.monotonic() + float(lim["wall_s"])
    con.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 5_000)
    con.set_authorizer(_authorize)

    try:
        cur = con.execute(head["sql"])
        columns = [d[0] for d in cur.description or []]
        rows, size, truncated = [], 0, False
        while True:
            batch = cur.fetchmany(100)
            if not batch:
                break
            for row in batch:
                row = [x.decode("utf-8", "replace") if isinstance(x, bytes) else x for x in row]
                size += len(json.dumps(row, default=str))
                if len(rows) >= lim["max_rows"] or size > lim["max_bytes"]:
                    truncated = True
                    break
                rows.append(row)
            if truncated:
                break
        _out({"ok": True, "columns": columns, "rows": rows, "truncated": truncated})
    except MemoryError:
        _out({"ok": False, "kind": "memory", "error": "the query needed more memory than allowed"})
    except sqlite3.Error as e:
        text = str(e)
        if "interrupted" in text:
            _out({"ok": False, "kind": "timeout", "error": f"the query ran longer than {lim['wall_s']} s"})
        elif "not authorized" in text or "prohibited" in text:
            _out({"ok": False, "kind": "refused", "error": text})
        elif "out of memory" in text or "too big" in text:
            _out({"ok": False, "kind": "memory", "error": text})
        else:
            _out({"ok": False, "kind": "error", "error": text})
    except Exception as e:  # noqa: BLE001
        _out({"ok": False, "kind": "error", "error": f"{type(e).__name__}: {e}"})


if __name__ == "__main__":
    main()
