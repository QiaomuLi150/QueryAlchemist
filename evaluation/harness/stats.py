"""Statistics for the acceptance program (stdlib only: scipy, statsmodels and matplotlib are not installed in the pinned environment).

Everything here is deterministic given its inputs (the bootstrap takes an explicit seed). Percentile definitions are named, never implied:
  nearest_rank   p-th percentile = sorted value at rank ceil(p/100 * n)      (used by the engine-era tables in the evidence register)
  linear         inclusive linear interpolation (the paired LIVE campaign scorer)
Both are reported by `summary`, and `percentile_reliability` says how many observations a tail percentile needs before it means anything.
"""
from __future__ import annotations

import math
import random
from collections import Counter

Z95 = 1.959963984540054


def nearest_rank(values, p: float) -> float:
    v = sorted(values)
    if not v:
        raise ValueError("no observations")
    return v[max(0, math.ceil(p / 100 * len(v)) - 1)]


def linear(values, p: float) -> float:
    v = sorted(values)
    if not v:
        raise ValueError("no observations")
    k = (len(v) - 1) * p / 100
    f = int(math.floor(k))
    c = min(f + 1, len(v) - 1)
    return v[f] + (v[c] - v[f]) * (k - f)


def percentile_reliability(n: int, p: float) -> str:
    """A tail percentile estimated from fewer than ~10 observations beyond it is not stable. Report it, but say so."""
    tail = n * (1 - p / 100)
    if tail >= 10:
        return "stable"
    if tail >= 3:
        return "indicative (fewer than 10 observations beyond the percentile)"
    return "unstable (the percentile is set by the maximum or a single observation)"


def summary(values) -> dict:
    v = [float(x) for x in values]
    n = len(v)
    if n == 0:
        return {"n": 0}
    mean = sum(v) / n
    out = {"n": n, "min": min(v), "max": max(v), "mean": mean, "sd": (sum((x - mean) ** 2 for x in v) / (n - 1)) ** 0.5 if n > 1 else 0.0}
    for p in (50, 95, 99):
        out[f"p{p}_nearest_rank"] = nearest_rank(v, p)
        out[f"p{p}_linear"] = linear(v, p)
    out["p95_reliability"] = percentile_reliability(n, 95)
    out["p99_reliability"] = percentile_reliability(n, 99)
    return out


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval for a proportion k/n (the primary success denominator includes failed and incomplete runs)."""
    if n <= 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def exact_sign_test(wins: int, losses: int) -> float:
    """Two-sided exact sign test on discordant pairs (ties are dropped by construction)."""
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def paired(a: dict, b: dict) -> dict:
    """Paired comparison of two arms on the same task ids; a[id], b[id] are booleans (success). A missing id counts as failure for that arm (never dropped)."""
    ids = sorted(set(a) | set(b))
    w = sum(1 for i in ids if b.get(i, False) and not a.get(i, False))
    l = sum(1 for i in ids if a.get(i, False) and not b.get(i, False))
    return {"n": len(ids), "b_only": w, "a_only": l, "p_exact_two_sided": exact_sign_test(w, l)}


def bootstrap_diff(a: list[float], b: list[float], reps: int = 10000, seed: int = 20261221) -> tuple[float, float, float]:
    """Paired percentile bootstrap of mean(b - a) over aligned observations; returns (mean difference, 2.5%, 97.5%)."""
    if len(a) != len(b) or not a:
        raise ValueError("aligned, non-empty samples required")
    rnd = random.Random(seed)
    d = [y - x for x, y in zip(a, b)]
    n = len(d)
    means = sorted(sum(d[rnd.randrange(n)] for _ in range(n)) / n for _ in range(reps))
    return (sum(d) / n, means[int(0.025 * reps)], means[int(0.975 * reps) - 1])


def power_note(n: int) -> str:
    """The smallest lopsided split of discordant pairs that an exact two-sided sign test calls significant at 0.05, for n discordant pairs."""
    for w in range(n, -1, -1):
        if exact_sign_test(w, n - w) >= 0.05:
            return f"{n} discordant pairs: significant only if the split is at least {w + 1}:{n - w - 1}"
    return f"{n} discordant pairs: any split"


def tally(flags) -> dict:
    c = Counter(flags)
    return {"true": c.get(True, 0), "false": c.get(False, 0), "n": sum(c.values())}
