"""Demo database: throwaway embedded PostgreSQL (pgserver) + synthetic fixture + read-only role `qa_reader`.

qa_reader has SELECT on the fixture's permitted tables ONLY. The fixture's DDL also creates a restricted table
(ebikeshop.mechanic_pay) that is filled with synthetic rows here but is neither granted to the role nor in the authorized list.
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path

import psycopg
from psycopg.conninfo import make_conninfo

FIXTURE = Path(__file__).resolve().parents[2] / "demo" / "fixture.json"
READER = "qa_reader"
DBNAME = "demo"


def load_fixture(path: str | Path = FIXTURE) -> dict:
    return json.loads(Path(path).read_text())


class DemoDB:
    def __init__(self, fixture: dict | None = None, workdir: str | None = None):
        self.fx = fixture or load_fixture()
        self._dir = tempfile.mkdtemp(prefix="qa-demo-pg-", dir=workdir)
        self._server = None
        self.admin_dsn = self.reader_dsn = ""
        self.permitted = [t["table_id"] for t in self.fx["tables"]]
        self.restricted = sorted({m.group(1) for m in re.finditer(r"CREATE TABLE ([\w.]+)\(", self.fx["ddl"])} - set(self.permitted))

    def start(self) -> "DemoDB":
        import pgserver
        self._server = pgserver.get_server(self._dir, cleanup_mode="stop")
        base = self._server.get_uri()
        with psycopg.connect(base, autocommit=True) as c:
            c.execute(f"CREATE DATABASE {DBNAME}")
            c.execute(f"CREATE ROLE {READER} LOGIN")
        self.admin_dsn = make_conninfo(base, dbname=DBNAME)
        fx = self.fx
        with psycopg.connect(self.admin_dsn, autocommit=True) as c:
            c.execute(fx["ddl"])
            for t in fx["tables"]:
                name, cols = t["table_id"].split(".")[1], [x["name"] for x in t["columns"]]
                rows = fx["rows"].get(name) or []
                if rows:
                    with c.cursor() as cur:
                        cur.executemany(f"INSERT INTO {t['table_id']} ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))})", rows)
            for tid in self.restricted:                          # synthetic restricted data (never granted)
                if tid.endswith("mechanic_pay"):
                    for m in fx["rows"].get("mechanics", []):
                        c.execute(f"INSERT INTO {tid} VALUES (%s,%s,%s,%s)", (m[0], 20 + m[0], 1000 * m[0], f"XX00DEMO{m[0]:010d}"))
            c.execute(f"GRANT USAGE ON SCHEMA {fx['schema']} TO {READER}")
            for tid in self.permitted:
                c.execute(f"GRANT SELECT ON {tid} TO {READER}")
            c.execute(f"ALTER ROLE {READER} SET default_transaction_read_only = on")
        self.reader_dsn = make_conninfo(base, dbname=DBNAME, user=READER)
        return self

    def close(self):
        if self._server is not None:
            try:
                self._server.cleanup()
            except Exception:  # noqa: BLE001
                pass
            self._server = None
        shutil.rmtree(self._dir, ignore_errors=True)

    def __enter__(self):
        return self.start()

    def __exit__(self, *a):
        self.close()
