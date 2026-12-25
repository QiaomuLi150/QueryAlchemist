"""E-P2: offline data-plane scalability of frozen V1.2.1.

Subject: the governed default path (reviewed operators) driven through the PUBLIC Consultation API with a SCRIPTED model and a FIXED, preapproved plan, against a
disposable embedded PostgreSQL holding SYNTHETIC data. Nothing here involves a real model: results describe the data plane and are NOT workflow throughput.

Arms (same SQL text in both, so the difference is governance, verification, materialization and export, not the query):
  D  matched direct PostgreSQL: connect as the read-only role, execute the compiled statement, fetch all rows, write dataset.csv. Overhead reference, NOT a product mode.
  G  governed V1.2.1 (default numeric-library threads): generate_sql (compile), approve (gateway, snapshot, execute, verification, guidance, publish/materialize), export_to (dataset.csv + query.sql + specification.json).
  G1 same as G with OPENBLAS/OMP/MKL/NUMEXPR threads pinned to 1 (the F-C2 finding: default threads burn CPU without changing wall time). Configuration, not a code change.
Factors: source rows (tier), operation family (F filter/projection, J multi-table features, T temporal features, G grouped aggregation), delivered rows (set by an ext_source_2 population threshold).
Correctness: the delivered dataset's canonical digest must equal the digest computed by an independent pandas oracle from the generated frames (never from PostgreSQL, never from application code).
Each run executes in a fresh child process (peak RSS belongs to it). Raw per-run records are appended to a JSONL file; nothing is only summarised.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as CM  # noqa: E402

SCRATCH = Path(os.environ.get("EP_SCRATCH", "/tmp/qa_ep"))
TIERS = {"10k": 235, "100k": 2350, "1m": 23500, "10m": 235000}          # labelled applicants; x1.1 with unlabeled; ~38.7 source rows per applicant in the generator
SIZES = [1000, 10000, 100000, "all"]
OPEN = [{"column": "hc.bureau.credit_active", "op": "!=", "values": ["Closed"]}]
WIN = lambda n, c="hc.bureau.days_credit": {"column": c, "last": n, "include_application": False}  # noqa: E731
KEYS = {"F": ["sk_id_curr"], "J": ["sk_id_curr"], "T": ["sk_id_curr"], "G": ["code_gender"]}


# ------------------------------------------------------------------ plans (fixed, preapproved)
def plan_for(fam: str, q: float | None):
    from tests.test_m22 import col, plan
    pop = f"name_contract_type = 'Cash loans' AND target IS NOT NULL AND ext_source_2 >= {q!r}" if q is not None else "name_contract_type = 'Cash loans' AND target IS NOT NULL"
    pdesc = "cash loan applicants with a known outcome" + (f" and an external score of at least {q}" if q is not None else "")
    if fam == "F":
        cols = [col("amt_income_total", "income", "hc.application.amt_income_total"), col("amt_credit", "credit amount", "hc.application.amt_credit"),
                col("days_birth", "days since birth", "hc.application.days_birth"), col("ext_source_2", "external score 2", "hc.application.ext_source_2"),
                col("name_education_type", "education", "hc.application.name_education_type")]
    elif fam == "J":
        cols = [col("amt_income_total", "income", "hc.application.amt_income_total"),
                col("bureau_credits", "bureau credits on file", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero"),
                col("bureau_total", "bureau credit amount", "hc.bureau.amt_credit_sum", aggregation="sum", when_no_rows="null"),
                col("prev_apps", "previous applications", "hc.previous_application.sk_id_prev", aggregation="count", when_no_rows="zero"),
                col("prev_approved", "approved previous applications", "hc.previous_application.sk_id_prev", aggregation="count", when_no_rows="zero",
                    filters=[{"column": "hc.previous_application.name_contract_status", "op": "=", "values": ["Approved"]}]),
                col("instalments", "instalment rows", "hc.installments_payments.num_instalment_number", aggregation="count", when_no_rows="zero")]
    elif fam == "T":
        cols = [col("amt_income_total", "income", "hc.application.amt_income_total"),
                col("recent_open", "non-Closed credits in 90 days", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=OPEN, window=WIN(90)),
                col("year_open", "non-Closed credits in 365 days", "hc.bureau.sk_id_bureau", aggregation="count", when_no_rows="zero", filters=OPEN, window=WIN(365)),
                col("year_amount", "credit amount opened in 365 days", "hc.bureau.amt_credit_sum", aggregation="sum", when_no_rows="null", window=WIN(365)),
                col("instal_180", "instalments due in 180 days", "hc.installments_payments.num_instalment_number", aggregation="count", when_no_rows="zero",
                    window=WIN(180, "hc.installments_payments.days_instalment"))]
    elif fam == "G":
        return plan(approach_type="descriptive", grain="group", unit_table="hc.application", group_by=["code_gender"], target="", population="known outcome",
                    population_filter="target IS NOT NULL", include_unknown_outcomes=False,
                    columns=[col("code_gender", "g", "hc.application.code_gender"), col("measure", "bureau credit amount", "hc.bureau.amt_credit_sum", aggregation="sum", when_no_rows="null")])
    else:
        raise ValueError(fam)
    return plan(population=pdesc, population_filter=pop, columns=cols)


# ------------------------------------------------------------------ independent pandas oracle (from the generated frames only)
def oracle(fr: dict, fam: str, q: float | None):
    import pandas as pd
    a, b, p, i = fr["hc.application"], fr["hc.bureau"], fr["hc.previous_application"], fr["hc.installments_payments"]
    if fam == "G":
        k = a[a.target.notna()]
        j = k.merge(b, on="sk_id_curr", suffixes=("", "_b"))
        v = j.groupby("code_gender").amt_credit_sum.sum(min_count=1)
        keys = sorted(k.code_gender.dropna().unique())
        df = pd.DataFrame({"code_gender": keys, "measure": [v[x] if x in v.index else None for x in keys]})
        return df, ["code_gender"]
    pop = a[(a.name_contract_type == "Cash loans") & a.target.notna() & (a.ext_source_2 >= q if q is not None else True)]
    ids = pop.sk_id_curr
    out = pd.DataFrame({"sk_id_curr": ids.values, "target": pop.target.values})

    def agg(src, col_, how, keep=None, rule="zero"):
        s = src[src.sk_id_curr.isin(ids)]
        if keep is not None:
            s = s[keep(s)]
        g = s.groupby("sk_id_curr")[col_]
        v = g.count() if how == "count" else g.sum(min_count=1)
        empty = 0 if rule == "zero" else None
        return [v[x] if x in v.index else empty for x in ids]

    if fam == "F":
        for c in ("amt_income_total", "amt_credit", "days_birth", "ext_source_2", "name_education_type"):
            out[c] = pop[c].values
    elif fam == "J":
        out["amt_income_total"] = pop.amt_income_total.values
        out["bureau_credits"] = agg(b, "sk_id_bureau", "count")
        out["bureau_total"] = agg(b, "amt_credit_sum", "sum", rule="null")
        out["prev_apps"] = agg(p, "sk_id_prev", "count")
        out["prev_approved"] = agg(p, "sk_id_prev", "count", keep=lambda s: s.name_contract_status == "Approved")
        out["instalments"] = agg(i, "num_instalment_number", "count")
    elif fam == "T":
        out["amt_income_total"] = pop.amt_income_total.values
        out["recent_open"] = agg(b, "sk_id_bureau", "count", keep=lambda s: (s.credit_active != "Closed") & s.days_credit.between(-90, -1))
        out["year_open"] = agg(b, "sk_id_bureau", "count", keep=lambda s: (s.credit_active != "Closed") & s.days_credit.between(-365, -1))
        out["year_amount"] = agg(b, "amt_credit_sum", "sum", keep=lambda s: s.days_credit.between(-365, -1), rule="null")
        out["instal_180"] = agg(i, "num_instalment_number", "count", keep=lambda s: s.days_instalment.between(-180, -1))
    return out, ["sk_id_curr"]


def thresholds(fr: dict):
    """ext_source_2 cut-offs that deliver (about) K of the cash-loan, known-outcome applicants."""
    a = fr["hc.application"]
    pop = a[(a.name_contract_type == "Cash loans") & a.target.notna()].ext_source_2.sort_values(ascending=False).values
    cells = {}
    for k in SIZES:
        if k == "all":
            cells["all"] = (None, len(pop))
        elif k < len(pop):
            cells[str(k)] = (float(pop[k - 1]), int((pop >= pop[k - 1]).sum()))
    return cells


# ------------------------------------------------------------------ build one tier
def build(tier: str):
    from nl2sql.consultant import data as D
    t0 = time.perf_counter()
    n = TIERS[tier]
    frames = {t: df for t, df in D._frames_synthetic(n, n // 10)}
    gen_s = time.perf_counter() - t0
    pgdata = SCRATCH / f"pg_{tier}"
    if pgdata.exists():
        shutil.rmtree(pgdata)
    D._frames_synthetic = lambda a, u: iter(list(frames.items()))          # harness-side: hand the retained frames to the fixture loader (no product file is touched)
    t1 = time.perf_counter()
    db = D.LendingDB(pgdata, applicants=n, unlabeled=n // 10).start()
    load_s = time.perf_counter() - t1
    import psycopg
    with psycopg.connect(db.admin_dsn) as c:
        counts = {t: c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in D._LOAD_ORDER}
    spec = {"tier": tier, "labelled_applicants": n, "gen_s": round(gen_s, 1), "load_s": round(load_s, 1), "source_rows": sum(counts.values()), "by_table": counts,
            "pgdata": str(pgdata), "pg_bytes": CM.dir_bytes(pgdata), "cells": {}}
    ids = {}
    cells = thresholds(frames)
    for fam in ("F", "J", "T", "G"):
        for size, (q, exact) in (cells.items() if fam != "G" else [("fixed", (None, 0))]):
            t2 = time.perf_counter()
            df, key = oracle(frames, fam, q)
            cols = list(df.columns)
            dg = CM.digest(cols, df.itertuples(index=False, name=None), key)
            spec["cells"][f"{fam}:{size}"] = {"family": fam, "size": size, "q": q, "expected_rows": dg["rows"], "digest": dg["sha256"], "columns": dg["columns"], "key": key,
                                              "oracle_s": round(time.perf_counter() - t2, 2)}
    CM.jdump(spec, SCRATCH / f"spec_{tier}.json")
    db.close()
    print(json.dumps({k: v for k, v in spec.items() if k != "cells"}), flush=True)
    print("cells:", {k: (v["expected_rows"]) for k, v in spec["cells"].items()}, flush=True)


# ------------------------------------------------------------------ one timed run (child)
def child(s: dict):
    import psycopg
    from nl2sql.consultant import compile as K
    from nl2sql.consultant import consultant as CS
    from nl2sql.consultant.service import Consultation, default_engine
    from tests.test_m22 import Script
    pid = CM.pg_pid(s["pgdata"])
    root = Path(tempfile.mkdtemp(prefix="ep2-", dir=SCRATCH))
    sc = Script()
    rec = {k: s[k] for k in ("tier", "family", "size", "arm", "rep", "source_rows", "cell")}
    t_setup = time.perf_counter()
    c = Consultation(default_engine(s["reader_dsn"], sc), state_dir=root, operators=True)
    pl = plan_for(s["family"], s["q"])
    checked, problems = CS.check_plan(pl, c.disc)
    if problems:
        print(json.dumps({**rec, "action": "plan_invalid", "problems": problems}))
        return
    sql = K.compile_plan(checked, c.disc)
    rec["sql_chars"] = len(sql)
    mon = None
    if s["monitor"] and s["arm"].startswith("G"):
        from tests.pg_monitor import Monitor
        from types import SimpleNamespace
        mon = Monitor(SimpleNamespace(pgdata=s["pgdata"], admin_dsn=s["admin_dsn"]))
    sc.actions.append({"action": "plan", "plan": pl})
    if s["arm"].startswith("G"):
        c.send("build the dataset")
        if not c.ws.plan:
            print(json.dumps({**rec, "action": "no_plan", "message": c.ws.messages[-1]["text"][:300] if c.ws.messages else ""}))
            return
    rec["setup_s"] = round(time.perf_counter() - t_setup, 3)
    base_rss = psutil_rss()
    smp = CM.Sampler(pid)
    smp.start()
    cpu0, app0, t0 = CM.pg_cpu_seconds(pid), os.times(), time.perf_counter()
    before = pg_counters(s["admin_dsn"])
    out_dir = root / "out"
    out_dir.mkdir()
    if s["arm"] == "D":
        t1 = time.perf_counter()
        with psycopg.connect(s["reader_dsn"]) as pg:
            cur = pg.execute(sql)
            cols = [d.name for d in cur.description]
            rows = cur.fetchall()
        t2 = time.perf_counter()
        with open(out_dir / "dataset.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(cols)
            w.writerows(rows)
        t3 = time.perf_counter()
        rec.update(action="direct", execute_fetch_s=round(t2 - t1, 4), export_s=round(t3 - t2, 4), total_s=round(t3 - t1, 4), export_bytes=(out_dir / "dataset.csv").stat().st_size)
        delivered = (cols, rows)
    else:
        t1 = time.perf_counter()
        gen = c.generate_sql()
        t2 = time.perf_counter()
        run = c.run()
        rec["sql_identical_to_direct_arm"] = bool(run and run.sql.strip() == sql.strip())
        action = c.approve(run.run_id)["action"] if run else "no_run"
        t3 = time.perf_counter()
        with open(out_dir / "export.zip", "wb") as f:
            if action == "published":
                c.export_to(f)
        t4 = time.perf_counter()
        ds = c.ws.get("dataset")
        tm = {k: round(v, 4) for k, v in (c.timings[-1] if c.timings else {}).items() if isinstance(v, (int, float))}
        v = c.ws.get("validation") or {}
        rec.update(action=action, generate_s=round(t2 - t1, 4), approve_s=round(t3 - t2, 4), export_s=round(t4 - t3, 4), total_s=round(t4 - t1, 4), stage_timings_s=tm,
                   export_bytes=(out_dir / "export.zip").stat().st_size, verified=bool(v.get("ok")), computation=v.get("computation"),
                   checks={x["id"]: x["status"] for x in v.get("checks", [])}, generate_action=gen.get("action"),
                   model_calls=len(sc.seen))
        delivered = (ds["columns"], ds["rows"]) if ds else None
        if mon:
            st = mon.statements()
            rec["pg_statements"] = {"total": len(st), "source_reads": len(mon.reads())}
    app1, cpu1 = os.times(), CM.pg_cpu_seconds(pid)
    smp.finish()
    after = pg_counters(s["admin_dsn"])
    rec["app_cpu_s"] = round((app1.user - app0.user) + (app1.system - app0.system), 3)
    rec["pg_cpu_s"] = round(cpu1 - cpu0, 3)
    rec["wall_s"] = round(time.perf_counter() - t0, 4)
    rec["app_rss_base_mb"], rec["app_rss_peak_mb"] = round(base_rss, 1), round(smp.peak_rss_mb, 1)
    rec["ru_maxrss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    rec["pg_pss_peak_mb"], rec["sampler_n"] = round(smp.peak_pg_pss_mb, 1), smp.samples
    rec["pg_delta"] = {k: after[k] - before[k] for k in after}
    rec["workspace_bytes"] = CM.dir_bytes(root) - sum(f.stat().st_size for f in out_dir.rglob("*"))
    rec["delivered_rows"] = len(delivered[1]) if delivered else 0
    if delivered:
        d = CM.digest(delivered[0], delivered[1], s["key"])
        rec["digest_ok"] = d["sha256"] == s["digest"]
        rec["columns_ok"] = d["columns"] == s["columns"]
        rec["rows_ok"] = d["rows"] == s["expected_rows"]
    else:
        rec["digest_ok"] = rec["columns_ok"] = rec["rows_ok"] = False
    shutil.rmtree(root, ignore_errors=True)
    if mon:
        import psycopg as pg2
        with pg2.connect(s["admin_dsn"], autocommit=True) as a:
            a.execute("ALTER DATABASE lending RESET log_statement")
    print(json.dumps(rec, default=str))


def psutil_rss():
    import psutil
    return psutil.Process().memory_info().rss / 2 ** 20


def pg_counters(dsn):
    import psycopg
    with psycopg.connect(dsn, autocommit=True) as c:
        r = c.execute("SELECT tup_returned, tup_fetched, blks_read, blks_hit, temp_files, temp_bytes, xact_commit FROM pg_stat_database WHERE datname = current_database()").fetchone()
    return dict(zip(("tup_returned", "tup_fetched", "blks_read", "blks_hit", "temp_files", "temp_bytes", "xact_commit"), map(int, r)))


# ------------------------------------------------------------------ run one tier (parent)
def run_tier(tier, reps, out, only=None, restart_first=True, arms=("D", "G")):
    from nl2sql.consultant.data import LendingDB
    spec = json.load(open(SCRATCH / f"spec_{tier}.json"))
    pgdata = spec["pgdata"]
    db = LendingDB(pgdata, applicants=TIERS[tier], unlabeled=TIERS[tier] // 10)
    db.start()
    if restart_first:                                                        # cold shared_buffers for the first series (the OS page cache cannot be dropped without privilege)
        db.close()
        time.sleep(1)
        db.start()
    import psycopg
    with psycopg.connect(db.admin_dsn) as c:
        settings = {k: c.execute(f"SHOW {k}").fetchone()[0] for k in ("shared_buffers", "work_mem", "max_parallel_workers_per_gather", "max_connections", "jit", "effective_cache_size")}
        ver = c.execute("SHOW server_version").fetchone()[0]
    meta = {"tier": tier, "source_rows": spec["source_rows"], "pg_settings": settings, "pg_version": ver, "pg_bytes": CM.dir_bytes(pgdata), "affinity": sorted(os.sched_getaffinity(0)),
            "load_avg_start": os.getloadavg(), "restart_first": restart_first, "by_table": spec["by_table"]}
    CM.jdump(meta, str(out) + f".{tier}.meta.json")
    cells = [(k, v) for k, v in spec["cells"].items() if only is None or v["family"] in only]
    first = True
    for key, cell in cells:
        for rep in range(reps + 1):                                          # rep 0: first execution of this cell (reported, labelled warm-up)
            k = rep % len(arms)
            order = list(arms[k:]) + list(arms[:k])                       # rotate the arm order each repetition
            for arm in order:
                s = {**cell, "tier": tier, "family": cell["family"], "size": cell["size"], "arm": arm, "rep": rep, "cell": key, "source_rows": spec["source_rows"], "pgdata": pgdata,
                     "admin_dsn": db.admin_dsn, "reader_dsn": db.reader_dsn, "monitor": rep == 1, "first_after_restart": first}
                first = False
                t = time.perf_counter()
                try:
                    p = subprocess.run([sys.executable, "-B", __file__, "--child", json.dumps(s)], capture_output=True, text=True, timeout=1500,
                                       env=CM.child_env(threads_one=(arm == "G1")), cwd=str(CM.TREE))
                    line = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ""
                    rec = json.loads(line) if line.startswith("{") else {"tier": tier, "cell": key, "arm": arm, "rep": rep, "action": "child_failed", "stderr": p.stderr[-800:]}
                except subprocess.TimeoutExpired:
                    rec = {"tier": tier, "cell": key, "arm": arm, "rep": rep, "action": "timeout_1500s"}
                rec["child_wall_s"] = round(time.perf_counter() - t, 2)
                rec["first_after_restart"] = s["first_after_restart"]
                with open(out, "a") as f:
                    f.write(json.dumps(rec, default=str) + "\n")
                print(f"{tier} {key:<10} {arm} r{rep} {rec.get('action'):<10} total={rec.get('total_s')} rows={rec.get('delivered_rows')} ok={rec.get('digest_ok')}", flush=True)
    db.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--child")
    ap.add_argument("cmd", nargs="?", choices=["build", "run", "drop"])
    ap.add_argument("--tier")
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--out")
    ap.add_argument("--only", help="comma list of families")
    ap.add_argument("--arms", default="D,G")
    ap.add_argument("--no-restart", action="store_true")
    a = ap.parse_args()
    if a.child:
        return child(json.loads(a.child))
    ident = CM.assert_frozen()
    SCRATCH.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(CM.TREE))
    if a.cmd == "build":
        build(a.tier)
    elif a.cmd == "run":
        print("identity", ident, flush=True)
        run_tier(a.tier, a.reps, Path(a.out), a.only.split(",") if a.only else None, not a.no_restart, tuple(a.arms.split(",")))
    elif a.cmd == "drop":
        shutil.rmtree(SCRATCH / f"pg_{a.tier}", ignore_errors=True)


if __name__ == "__main__":
    main()
