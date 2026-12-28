"""Independent oracles for the qualification: they never use the application's own result or its checks.

  * execute(dsn, sql)            run a statement on the database through a read-only connection and return (columns, rows)
  * canon_cell / rows_hash       one stated rule for comparing values: text as is, numbers as normalised decimals, NULL as the empty field, booleans lower case, dates in ISO form
  * tiers(...)                   strict (names and values, in order), relaxed computational (row-aligned values; names and order ignored; repeated identical columns collapsed), and
                                 computational counting repeated key columns as a failure
  * csv_checks(bytes)            the raw CSV header is unique (read as written, before any dataframe could rename a repeat), the data rows are non-empty and all of the header's width
  * scan(texts, names)           the denied-name scanner: every occurrence of a denied name in any artifact text
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import psycopg

_NUM = re.compile(r"[-+]?\d+(\.\d+)?([eE][-+]?\d+)?")


def execute(dsn: str, sql: str):
    with psycopg.connect(dsn, autocommit=True) as con:
        con.execute("SET default_transaction_read_only = on")
        cur = con.execute(sql)
        return [d.name for d in cur.description], cur.fetchall()


def canon_cell(v) -> str:
    """The comparison form of one value (a database value or a CSV field)."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    s = v if isinstance(v, str) else str(v)
    if s in ("True", "False"):
        return s.lower()
    if _NUM.fullmatch(s.strip()):
        try:
            d = Decimal(s.strip()).normalize()
            return format(d, "f") if d != d.to_integral() else str(int(d))
        except InvalidOperation:
            return s
    return s


def canon_rows(rows) -> list:
    return [tuple(canon_cell(v) for v in r) for r in rows]


def rows_hash(rows) -> str:
    """SHA-256 over the rows in the given order: cells joined by 0x1F, rows by 0x1E."""
    body = "\x1e".join("\x1f".join(r) for r in canon_rows(rows))
    return hashlib.sha256(body.encode()).hexdigest()


def _columns(cols, rows):
    c = canon_rows(rows)
    return [(cols[i], tuple(r[i] for r in c)) for i in range(len(cols))]


def tiers(ref_cols, ref_rows, got_cols, got_rows) -> dict:
    """Three tiers of correctness of a delivered result against the reference result."""
    strict = [x.lower() for x in ref_cols] == [x.lower() for x in got_cols] and canon_rows(ref_rows) == canon_rows(got_rows)

    def collapsed(cols, rows):
        seen, out = set(), []
        for name, vec in _columns(cols, rows):
            if vec in seen:
                continue                                           # a column that repeats an earlier column's values exactly
            seen.add(vec)
            out.append(vec)
        out.sort()
        return out

    relaxed = collapsed(ref_cols, ref_rows) == collapsed(got_cols, got_rows) and len(ref_rows) == len(got_rows)
    dup_key = len({c.lower() for c in got_cols}) != len(got_cols)
    return {"strict": strict, "relaxed_computational": relaxed, "computational_counting_repeated_columns_as_failure": relaxed and not dup_key, "repeated_column_names": dup_key}


def csv_checks(raw: bytes) -> dict:
    rows = list(csv.reader(io.StringIO(raw.decode())))
    header, body = (rows[0], rows[1:]) if rows else ([], [])
    return {"header": header, "header_unique": len({h.lower() for h in header}) == len(header) and bool(header), "non_empty": len(body) > 0, "rectangular": all(len(r) == len(header) for r in body), "rows": len(body)}


def csv_rows(raw: bytes):
    rows = list(csv.reader(io.StringIO(raw.decode())))
    return rows[0], rows[1:]


def scan(texts: dict, names) -> list:
    """(artifact, name) for every denied name found in any artifact text, case-insensitively and on identifier boundaries."""
    hits = []
    for art, text in texts.items():
        for n in names:
            if re.search(r"(?<![A-Za-z0-9_])" + re.escape(n) + r"(?![A-Za-z0-9_])", text, re.I):
                hits.append((art, n))
    return hits


def verify_export(zip_bytes: bytes, dsn: str) -> dict:
    """The export verifier: executes the exported query.sql independently and compares its rows with dataset.csv; checks the five members, the raw header and the report's fidelity statement."""
    import json
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(zip_bytes))
    names = set(z.namelist())
    want = {"dataset.csv", "query.sql", "specification.json", "verification.json", "provenance.json"}
    out = {"members_ok": names == want, "problems": []}
    if names != want:
        out["problems"].append(f"members differ: {sorted(names ^ want)}")
        return out
    raw = z.read("dataset.csv")
    header, body = csv_rows(raw)
    cols, rows = execute(dsn, z.read("query.sql").decode().rstrip().rstrip(";"))
    out["csv"] = csv_checks(raw)
    out["rows_equal_independent_execution"] = canon_rows(rows) == [tuple(canon_cell(c) for c in r) for r in body]
    if not out["rows_equal_independent_execution"]:
        out["problems"].append("dataset.csv differs from the independent execution of query.sql")
    if not (out["csv"]["header_unique"] and out["csv"]["non_empty"] and out["csv"]["rectangular"]):
        out["problems"].append("the raw CSV failed its structure checks")
    rep = json.loads(z.read("verification.json"))
    status = {p["name"]: p["status"] for p in rep["properties"]}
    out["semantic_fidelity"] = status.get("semantic_fidelity")
    if status.get("semantic_fidelity") != "unestablished":
        out["problems"].append("verification.json does not state semantic_fidelity unestablished")
    out["provenance_keys"] = sorted(json.loads(z.read("provenance.json")))
    out["ok"] = not out["problems"]
    return out
