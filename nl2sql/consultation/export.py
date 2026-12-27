"""Export of a delivered dataset: the data, the exact approved SQL, the analytical specification, the verification report and the provenance, as one zip."""
from __future__ import annotations

import csv
import io
import json
import zipfile


def export_zip(columns: list, rows: list, sql: str, spec: dict | None, report: dict, provenance: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(columns)
        w.writerows(rows)
        z.writestr("dataset.csv", out.getvalue())
        z.writestr("query.sql", sql.rstrip(";") + ";\n")
        z.writestr("specification.json", json.dumps(spec or {}, indent=1, default=str))
        z.writestr("verification.json", json.dumps(report, indent=1, default=str))
        z.writestr("provenance.json", json.dumps(provenance, indent=1, default=str))
    return buf.getvalue()
