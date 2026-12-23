"""Automatic chart choice from the result shape (no model involved).

bar  : exactly two columns, one categorical + one numeric
line : exactly two columns, one date + one numeric (x sorted by date)
none : anything else
"""
from __future__ import annotations

import datetime as _dt
import decimal
import re
from dataclasses import dataclass

_ISO = re.compile(r"^\d{4}-\d{2}(-\d{2})?([ T].*)?$")


@dataclass(frozen=True)
class ChartSpec:
    kind: str          # "bar" | "line"
    x: str
    y: str


def _kind(values: list) -> str | None:
    vals = [v for v in values if v is not None]
    if not vals:
        return None
    if all(isinstance(v, (_dt.date, _dt.datetime)) for v in vals):
        return "date"
    if all(isinstance(v, (int, float, decimal.Decimal)) and not isinstance(v, bool) for v in vals):
        return "numeric"
    if all(isinstance(v, str) for v in vals):
        return "date" if all(_ISO.match(v) for v in vals) else "categorical"
    if all(isinstance(v, bool) for v in vals):
        return "categorical"
    return None


def choose_chart(columns: list[str], rows: list, max_categories: int = 40) -> ChartSpec | None:
    if len(columns) != 2 or len(rows) < 2:
        return None
    k0, k1 = _kind([r[0] for r in rows]), _kind([r[1] for r in rows])
    if k1 == "numeric" and k0 == "categorical" and len({r[0] for r in rows}) <= max_categories:
        return ChartSpec("bar", columns[0], columns[1])
    if k1 == "numeric" and k0 == "date":
        return ChartSpec("line", columns[0], columns[1])
    if k0 == "numeric" and k1 == "categorical" and len({r[1] for r in rows}) <= max_categories:
        return ChartSpec("bar", columns[1], columns[0])
    if k0 == "numeric" and k1 == "date":
        return ChartSpec("line", columns[1], columns[0])
    return None


def chart_frame(spec: ChartSpec, columns: list[str], rows: list):
    """pandas frame indexed by x with one numeric column y (what st.bar_chart / st.line_chart expect)."""
    import pandas as pd
    xi, yi = columns.index(spec.x), columns.index(spec.y)
    df = pd.DataFrame({spec.x: [r[xi] for r in rows], spec.y: [float(r[yi]) if r[yi] is not None else None for r in rows]})
    if spec.kind == "line":
        df[spec.x] = pd.to_datetime(df[spec.x])
        df = df.sort_values(spec.x)
    return df.set_index(spec.x)
