"""Identity of the original database and its evaluation assets, and the checks that prove a JSON file or a loaded PostgreSQL database is exactly that database.

Nothing in this module reads the evaluation datasets' contents: Datasets B and C hold reserved goals and reference answers the serving pipeline must never load. Only their
hashes are recorded here, so a tool that is handed those files can verify what it was given."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SNAPSHOT = REPO / "evaluation" / "original_assets" / "synthetic_credit_database_100_tables.json"

DB_SHA256 = "69c9b2780c3a8d90cd2d518af5a294292dc9e6758f66beeffc076480cfd65df7"
ASSET_SHA256 = {
    "synthetic_credit_database_100_tables.json": DB_SHA256,
    "synthetic_credit_nl2sql_gold_10000.json": "7a3e6e9d1af97c5d9a111d6b9e0bc34f6ff0d470a4d3ff79af664bc2589030c5",
    "queryalchemist_partial_modeling_400.json": "e1ae1a59ead754ac35bbe3de8026599aa0d2c4aef657ff24308175974cb7a579",
    "queryalchemist_exploratory_consultation_300.json": "1f6577459d153f47ded70adcce4801f2e63c36c65e0e8604e8c843a861e8db6e",
    "queryalchemist_eval_split_manifest.json": "287633024ed569bfc7b182fa33ccdaaadf185233e6bcd7be52d4f8dc21396299",
}
EXPECTED = {"tables": 100, "columns": 950, "rows": 10000, "rows_per_table": 100, "primary_keys": 100, "foreign_keys": 140, "schemas": 10, "domains": 10,
            "seed": 20261121, "as_of_date": "2026-10-31"}
# The generator the owner located after the first recovery pass. Registered here so a copy handed over later can be checked against it.
GENERATOR_SHA256 = "72dc1e6df7ea587c8676cede18194289e778c451d64b06cc5eff32c7322b700e"


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def assets_dir() -> Path | None:
    """Directory holding the evaluation files (Dataset A gold, B, C, split manifest), from QA_ORIGINAL_ASSETS_DIR; None when not configured."""
    p = os.environ.get("QA_ORIGINAL_ASSETS_DIR")
    return Path(p) if p and Path(p).is_dir() else None


@dataclass
class Report:
    ok: bool
    checks: list = field(default_factory=list)       # (name, ok, expected, actual)

    def add(self, name: str, expected, actual) -> None:
        good = expected == actual
        self.checks.append((name, good, expected, actual))
        self.ok = self.ok and good

    def failed(self) -> list:
        return [c for c in self.checks if not c[1]]

    def as_dict(self) -> dict:
        return {"ok": self.ok, "checks": [{"name": n, "ok": g, "expected": e, "actual": a} for n, g, e, a in self.checks]}


def verify_json(path: str | Path = SNAPSHOT) -> Report:
    """The file is byte-identical to the original snapshot AND its content has the original shape."""
    path = Path(path)
    r = Report(True)
    r.add("sha256", DB_SHA256, sha256_file(path))
    doc = json.loads(path.read_text())
    T = doc["tables"]
    r.add("tables", EXPECTED["tables"], len(T))
    r.add("columns", EXPECTED["columns"], sum(len(t["columns"]) for t in T))
    r.add("rows", EXPECTED["rows"], sum(len(t["rows"]) for t in T))
    r.add("rows_per_table", {EXPECTED["rows_per_table"]}, {len(t["rows"]) for t in T})
    r.add("primary_keys", EXPECTED["primary_keys"], sum(1 for t in T if t["primary_key"]))
    r.add("foreign_keys", EXPECTED["foreign_keys"], sum(len(t["foreign_keys"]) for t in T))
    r.add("schemas", EXPECTED["schemas"], len({t["schema_name"] for t in T}))
    r.add("domains", EXPECTED["domains"], len({t["business_domain"] for t in T}))
    r.add("seed", EXPECTED["seed"], doc.get("random_seed"))
    r.add("as_of_date", EXPECTED["as_of_date"], doc.get("as_of_date"))
    return r


def verify_assets(directory: str | Path) -> Report:
    """Every evaluation asset present in `directory` has its recorded hash (a missing file is reported, not ignored)."""
    d = Path(directory)
    r = Report(True)
    for name, want in ASSET_SHA256.items():
        p = d / name
        r.add(name, want, sha256_file(p) if p.exists() else "MISSING")
    return r


def verify_database(dsn: str) -> Report:
    """A loaded PostgreSQL database has the original structure: counts from the system catalog and from the tables, per-table row counts, and the declared constraints.
    `dsn` may be the reader role: the catalog views used here are readable by it, and the counts read only the 100 tables it was granted."""
    import psycopg
    r = Report(True)
    with psycopg.connect(dsn) as c:
        user_ns = "n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema'"
        one = lambda q: c.execute(q).fetchone()[0]
        r.add("tables", EXPECTED["tables"], one(f"SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind='r' AND {user_ns}"))
        r.add("columns", EXPECTED["columns"], one(f"SELECT count(*) FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace "
                                                  f"WHERE a.attnum>0 AND NOT a.attisdropped AND c.relkind='r' AND {user_ns}"))
        r.add("primary_keys", EXPECTED["primary_keys"], one(f"SELECT count(*) FROM pg_constraint k JOIN pg_namespace n ON n.oid=k.connamespace WHERE k.contype='p' AND {user_ns}"))
        r.add("foreign_keys", EXPECTED["foreign_keys"], one(f"SELECT count(*) FROM pg_constraint k JOIN pg_namespace n ON n.oid=k.connamespace WHERE k.contype='f' AND {user_ns}"))
        r.add("schemas", EXPECTED["schemas"], one(f"SELECT count(DISTINCT n.nspname) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind='r' AND {user_ns}"))
        rels = c.execute(f"SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind='r' AND {user_ns} ORDER BY 1, 2").fetchall()
        from psycopg import sql
        counts = {f"{s}.{t}": c.execute(sql.SQL("SELECT count(*) FROM {}.{}").format(sql.Identifier(s), sql.Identifier(t))).fetchone()[0] for s, t in rels}
        r.add("rows", EXPECTED["rows"], sum(counts.values()))
        r.add("rows_per_table", {EXPECTED["rows_per_table"]}, set(counts.values()))
    return r
