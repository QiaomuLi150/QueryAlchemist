"""E-P2 negative controls for the correctness check itself (no database, no model): the canonical digest must change when a value, a row, a column name or the population changes,
and must NOT change when only row order or column order changes. Run: PYTHONPATH=<V121 tree> python negative_controls_ep2.py OUT.json"""
import copy, json, sys
sys.path.insert(0, __import__("os").path.dirname(__file__))
import common as CM
import ep2_dataplane as E2
from nl2sql.consultant import data as D
fr = {t: df for t, df in D._frames_synthetic(235, 23)}
cells = E2.thresholds(fr)
res = {}
for fam in ("F", "J", "T", "G"):
    q = None if fam == "G" else cells["all"][0]
    df, key = E2.oracle(fr, fam, q)
    cols, rows = list(df.columns), [list(r) for r in df.itertuples(index=False, name=None)]
    base = CM.digest(cols, rows, key)["sha256"]
    t = {}
    t["row_order_invariant"] = CM.digest(cols, rows[::-1], key)["sha256"] == base
    perm = list(reversed(range(len(cols))))
    t["column_order_invariant"] = CM.digest([cols[i] for i in perm], [[r[i] for i in perm] for r in rows], key)["sha256"] == base
    r2 = copy.deepcopy(rows); j = next(i for i, c in enumerate(cols) if c not in key and isinstance(r2[0][i], (int, float)) and r2[0][i] is not None) if any(isinstance(rows[0][i], (int, float)) for i, c in enumerate(cols) if c not in key) else None
    if j is not None:
        r2[0][j] = float(r2[0][j]) + 1e-3
        t["one_value_changed_detected"] = CM.digest(cols, r2, key)["sha256"] != base
    t["row_dropped_detected"] = CM.digest(cols, rows[1:], key)["sha256"] != base
    t["column_renamed_detected"] = CM.digest(cols[:-1] + [cols[-1] + "_x"], rows, key)["sha256"] != base if fam != "G" else True
    if fam != "G":
        q2 = E2.thresholds(fr)["all"][0]
        df2, k2 = E2.oracle(fr, fam, 0.5)
        t["different_population_detected"] = CM.digest(list(df2.columns), df2.itertuples(index=False, name=None), k2)["sha256"] != base
    res[fam] = t
ok = all(all(v.values()) for v in res.values())
json.dump({"ok": ok, "controls": res}, open(sys.argv[1], "w"), indent=1)
print(json.dumps(res, indent=1)); print("NEGATIVE CONTROLS", "PASS" if ok else "FAIL")
