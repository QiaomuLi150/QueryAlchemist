"""The documented metadata of the original database (introductions, business domains, column descriptions, declared keys) without its rows.

`data/catalog_metadata.json` is a projection of the authoritative snapshot, kept so that the application can build catalog documents without carrying the 10,000 rows.
`build()` recomputes it from the snapshot and the test suite checks the packaged file against it; the packaged file records the snapshot hash it was built from."""
from __future__ import annotations

import json
from pathlib import Path

from . import identity as ID

PACKAGED = Path(__file__).resolve().parent / "data" / "catalog_metadata.json"


def build(snapshot: str | Path = ID.SNAPSHOT) -> dict:
    doc = json.loads(Path(snapshot).read_text())
    return {"source": "synthetic_credit_database_100_tables.json", "source_sha256": ID.sha256_file(snapshot), "dataset_name": doc.get("dataset_name"),
            "random_seed": doc.get("random_seed"), "as_of_date": doc.get("as_of_date"),
            "tables": [{k: v for k, v in t.items() if k != "rows"} for t in doc["tables"]]}


def write(snapshot: str | Path = ID.SNAPSHOT, out: str | Path = PACKAGED) -> dict:
    m = build(snapshot)
    Path(out).write_text(json.dumps(m, separators=(",", ":")))
    return m


def load(path: str | Path = PACKAGED) -> dict:
    m = json.loads(Path(path).read_text())
    if m.get("source_sha256") != ID.DB_SHA256:
        raise ValueError("catalog metadata was not built from the original snapshot")
    return m


if __name__ == "__main__":
    m = write()
    print(f"{len(m['tables'])} tables, {PACKAGED.stat().st_size} bytes, source {m['source_sha256'][:12]}")
