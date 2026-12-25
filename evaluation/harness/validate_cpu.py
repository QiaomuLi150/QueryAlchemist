"""Validate the process-tree CPU method: known single-threaded burn and a parallel scan (workers exit before the second reading, so reaped-children time must carry them)."""
import json, sys, time
sys.path.insert(0, sys.argv[1])
import common as CM
import psycopg
from nl2sql.consultant.data import LendingDB
tier = sys.argv[2]
db = LendingDB(f"/tmp/qa_ep/pg_{tier}", applicants=1, unlabeled=0).start()
pid = CM.pg_pid(db.pgdata)
out = []
with psycopg.connect(db.admin_dsn, autocommit=True) as c:
    for name, sql, setup in [
        ("single_thread_burn", "SELECT count(*) FROM generate_series(1, 40000000) g WHERE g % 7 = 3", ["SET max_parallel_workers_per_gather = 0"]),
        ("parallel_scan", "SELECT count(*), sum(sqrt(abs(months_balance)::float8 + length(status))) FROM hc.bureau_balance a CROSS JOIN generate_series(1, 60) g", ["SET max_parallel_workers_per_gather = 4", "SET parallel_setup_cost = 0", "SET parallel_tuple_cost = 0", "SET min_parallel_table_scan_size = 0"]),
    ]:
        for s in setup:
            c.execute(s)
        w = c.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + sql).fetchone()[0][0]
        launched = 0
        def walk(n):
            global launched
            launched = max(launched, n.get("Workers Launched", 0))
            for ch in n.get("Plans", []): walk(ch)
        walk(w["Plan"])
        cpu0, t0 = CM.pg_cpu_seconds(pid), time.perf_counter()
        c.execute(sql).fetchall()
        wall = time.perf_counter() - t0
        time.sleep(0.2)
        cpu = CM.pg_cpu_seconds(pid) - cpu0
        out.append({"case": name, "wall_s": round(wall, 3), "cpu_s": round(cpu, 3), "cpu_over_wall": round(cpu / wall, 2), "workers_launched_in_explain": launched})
print(json.dumps(out, indent=1)); db.close()
json.dump(out, open(sys.argv[3], "w"), indent=1)
