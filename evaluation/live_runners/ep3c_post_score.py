"""Isolated post-run scorer for E-P3-C against sealed EP1_references.json."""
import argparse, hashlib, json, math
from pathlib import Path

NS = Path(str(__import__("pathlib").Path(__file__).resolve().parents[2]))
PRIV_REFS = NS / "held_out_references" / "EP1_references.json"
COMM = NS / "evaluation" / "workload" / "EP1_commitment.json"


def norm_rows(rows):
    def cell(x):
        if x is None: return "∅"
        if isinstance(x, (int, float)) and not isinstance(x, bool):
            return "∅" if math.isnan(x) else f"{float(x):.6f}"
        return str(x)
    return sorted(tuple(cell(x) for x in r) for r in rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    args = ap.parse_args()
    out = Path(args.run_dir)
    comm = json.loads(COMM.read_text())
    assert hashlib.sha256(PRIV_REFS.read_bytes()).hexdigest() == comm["private_references_sha256"]
    refs = json.loads(PRIV_REFS.read_text())["supported"]
    res = json.loads((out / "ep3c_results.json").read_text())
    report = {"schema": "qa-ep3c-scorecard-v1", "stopped": res["stopped"], "totals": res["totals"], "levels": {}}
    for lbl, info in res["levels"].items():
        correct = incorrect = incomplete = 0
        rows_out = []
        for r in info["records"]:
            spec = refs[r["case_id"]]
            status = "incomplete"
            if r["published"]:
                ds = json.loads((out / "datasets" / f"{r['slot']}.json").read_text())
                ec, ac = spec["expected_columns"], ds["columns"]
                cok = (len(ac) == len(ec) and set(ac) == set(ec))
                rok = False
                if cok:
                    idx = [ac.index(c) for c in ec]
                    aligned = [[row[i] for i in idx] for row in ds["rows"]]
                    rok = (hashlib.sha256(json.dumps(norm_rows(aligned)).encode()).hexdigest() == spec["normalized_rows_sha256"] and ds["n_rows"] == spec["n_rows"])
                if cok and rok and r.get("export_ok") and r.get("wave_pg_ok", True):
                    status = "correct"; correct += 1
                else:
                    status = "incorrect"; incorrect += 1
            else:
                incomplete += 1
            rows_out.append({"slot": r["slot"], "case_id": r["case_id"], "status": status, "calls": r["calls"], "wall_s": r["wall_s"], "wave_pg_ok": r.get("wave_pg_ok"), "wave_pg_amb": r.get("wave_pg_amb")})
        wmin = max(info["wall_s"] / 60.0, 1e-6)
        report["levels"][lbl] = {"C": info["C"], "n": info["n"], "correct": correct, "incorrect": incorrect, "incomplete": incomplete, "calls": info["calls"], "wall_s": info["wall_s"], "correct_datasets_per_min": round(correct / wmin, 2), "records": rows_out}
    (out / "scorecard.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "records"} for k, v in report["levels"].items()}, indent=2))


if __name__ == "__main__":
    main()
