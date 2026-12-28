"""Load the original database snapshot into PostgreSQL exactly as the original development loader did (schemas, tables with the declared nullability, the 10,000 rows by COPY,
then the 140 foreign keys), plus a read-only reader role for the application. Identity is verified before anything is loaded and again afterwards.

    python -m nl2sql.original_db.loader [--json PATH] [--report OUT.json]     (starts a disposable PostgreSQL, loads, verifies, prints the report)

The loader refuses a JSON that is not the authoritative snapshot (a regenerated file that differs is a finding to investigate, not a replacement)."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from ..pgtemp import check_socket_path, default_pg_bin, disposable_postgres
from . import identity as ID

DBNAME, READER = "original_credit", "qa_reader"
_SAFE_DB = re.compile(r"^[a-z][a-z0-9_]{1,47}$")


@dataclass
class OriginalDB:
    admin_dsn: str          # superuser connection to the loaded database (tests and verification only)
    db_dsn: str             # same as admin_dsn, kept for readability
    reader_dsn: str         # read-only role: what the application connects with
    json_path: Path
    report: ID.Report | None = None

    def tables_meta(self) -> list[dict]:
        """The documented metadata of the 100 tables (introductions, column descriptions, keys) from the snapshot, without the rows."""
        return [{k: v for k, v in t.items() if k != "rows"} for t in json.loads(self.json_path.read_text())["tables"]]


def load_original(admin_dsn: str, dbname: str = DBNAME, json_path: str | Path = ID.SNAPSHOT, *, reader_role: str = READER, allow_variant: bool = False) -> OriginalDB:
    """Create `dbname` on the server behind `admin_dsn` and load the snapshot into it. `allow_variant` loads a JSON of the same shape that is not the authoritative
    snapshot (for tests of the loader itself); the application path never sets it."""
    if not _SAFE_DB.match(dbname) or dbname in ("postgres", "template0", "template1"):
        raise ValueError(f"refusing database name {dbname!r}")
    json_path = Path(json_path)
    pre = ID.verify_json(json_path)
    if not pre.ok and not allow_variant:
        raise ValueError("not the original snapshot: " + "; ".join(f"{n}: expected {e!r}, got {a!r}" for n, _, e, a in pre.failed()))
    T = json.loads(json_path.read_text())["tables"]
    with psycopg.connect(admin_dsn, autocommit=True) as a:
        a.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
        if not a.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (reader_role,)).fetchone():
            a.execute(sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(reader_role)))
    db_dsn = make_conninfo(admin_dsn, dbname=dbname)
    with psycopg.connect(db_dsn) as con:
        for s in sorted({t["schema_name"] for t in T}):
            con.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(s)))
        for t in T:
            cols = [sql.SQL("{} {}{}").format(sql.Identifier(c["name"]), sql.SQL(c["data_type"]), sql.SQL("" if c["nullable"] else " NOT NULL")) for c in t["columns"]]
            if t["primary_key"]:
                cols.append(sql.SQL("PRIMARY KEY ({})").format(sql.SQL(",").join(map(sql.Identifier, t["primary_key"]))))
            con.execute(sql.SQL("CREATE TABLE {}.{} ({})").format(sql.Identifier(t["schema_name"]), sql.Identifier(t["table_name"]), sql.SQL(", ").join(cols)))
        for t in T:                                                          # rows first, constraints after: the 100 sample rows are consistent, but load order never matters
            names = [c["name"] for c in t["columns"]]
            with con.cursor() as cur, cur.copy(sql.SQL("COPY {}.{} ({}) FROM STDIN").format(
                    sql.Identifier(t["schema_name"]), sql.Identifier(t["table_name"]), sql.SQL(",").join(map(sql.Identifier, names)))) as cp:
                for r in t["rows"]:
                    cp.write_row([r.get(n) for n in names])
        for t in T:
            for fk in t["foreign_keys"]:
                rs, rt = fk["references_table"].split(".")
                con.execute(sql.SQL("ALTER TABLE {}.{} ADD CONSTRAINT {} FOREIGN KEY ({}) REFERENCES {}.{} ({})").format(
                    sql.Identifier(t["schema_name"]), sql.Identifier(t["table_name"]), sql.Identifier(fk["constraint_name"]),
                    sql.SQL(",").join(map(sql.Identifier, fk["columns"])), sql.Identifier(rs), sql.Identifier(rt),
                    sql.SQL(",").join(map(sql.Identifier, fk["references_columns"]))))
        for s in sorted({t["schema_name"] for t in T}):
            con.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(s), sql.Identifier(reader_role)))
            con.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(sql.Identifier(s), sql.Identifier(reader_role)))
        con.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(sql.Identifier(reader_role)))
        con.commit()
    reader_dsn = make_conninfo(admin_dsn, dbname=dbname, user=reader_role)
    post = ID.verify_database(db_dsn)
    if not post.ok and not allow_variant:
        raise RuntimeError("loaded database failed verification: " + "; ".join(f"{n}: expected {e!r}, got {a!r}" for n, _, e, a in post.failed()))
    return OriginalDB(db_dsn, db_dsn, reader_dsn, json_path, post)


@contextmanager
def original_database(workdir: str | Path | None = None, json_path: str | Path = ID.SNAPSHOT, dbname: str = DBNAME):
    """A disposable PostgreSQL (private Unix socket) with the original database loaded; torn down on exit."""
    binary = default_pg_bin()
    if not binary:
        raise RuntimeError("no PostgreSQL binaries (set QA_PG_BIN or install the pgserver wheel)")
    owned = workdir is None                                                   # a directory made here is removed here, whatever happens; a directory the caller supplies is the caller's
    if owned:
        check_socket_path(tempfile.gettempdir(), len("orig-db-") + 8)          # mkdtemp adds 8 characters; refuse before creating anything
    root = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="orig-db-"))
    try:
        with disposable_postgres(root, binary, max_connections=20) as admin:
            yield load_original(admin, dbname, json_path)
    finally:
        if owned:
            shutil.rmtree(root, ignore_errors=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--json", default=str(ID.SNAPSHOT))
    ap.add_argument("--report", default="")
    a = ap.parse_args(argv)
    with original_database(json_path=a.json) as db:
        out = {"json": ID.verify_json(a.json).as_dict(), "database": db.report.as_dict()}
    text = json.dumps(out, indent=1, default=str)
    if a.report:
        Path(a.report).write_text(text)
    print(text)
    return 0 if out["json"]["ok"] and out["database"]["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
