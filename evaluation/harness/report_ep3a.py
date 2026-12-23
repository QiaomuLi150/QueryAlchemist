"""E-P3-A report: tables and SVG figures from the raw cell records (JSONL). Closed-loop cells are grouped by (sessions N, processes P, simulated model latency, slot configuration);
repetitions are shown as median with min-max. Usage: report_ep3a.py RESULTS.jsonl OUT_DIR"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import svg  # noqa: E402

SRC, OUT = Path(sys.argv[1]), Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
rs = [json.loads(x) for x in SRC.read_text().splitlines() if x.strip()]
meta = json.loads(Path(str(SRC) + ".meta.json").read_text()) if Path(str(SRC) + ".meta.json").exists() else {}


def med(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def rng(xs):
    xs = [x for x in xs if x is not None]
    return (med(xs), min(xs), max(xs)) if xs else (None, None, None)


f = lambda v, d=2: "-" if v is None else (f"{v:.{d}f}" if isinstance(v, float) else str(v))  # noqa: E731
thr = [r for r in rs if "correct_workflows_per_min" in r and r.get("mode")]
groups = {}
for r in thr:
    g = (r["mode"], r["sessions"] if r["mode"] == "closed" else r.get("rate"), r["procs"], r["model_ms"], r.get("slots") or 0)
    groups.setdefault(g, []).append(r)
md = ["# E-P3-A control-plane concurrency: tables from raw cell records", "", f"Frozen V1.2.1; Scripted model; synthetic data ({meta.get('source_rows', '?'):,} source rows); PostgreSQL `max_connections` {meta.get('pg_settings', {}).get('max_connections', '?')}; "
      f"affinity {len(meta.get('affinity', []))} cores. Correct workflows only in throughput. Latency percentiles shown only with n >= 20 (p95) or n >= 100 (p99); repetitions pooled for latency.", "",
      "## Closed loop (N concurrent sessions, P worker processes)", "", "| N | P | model latency | slots | reps | workflows | correct | correct wf/min (med; min-max) | achieved conc. | admitted conc. mean/max | p50 s | p95 s | p99 s | queue p50 s | app CPU cores | PG CPU cores | PG conns max | app RSS sum MB | isolation violations | incorrect pubs |",
      "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
for g in sorted((k for k in groups if k[0] == "closed"), key=lambda k: (k[3], k[4], k[1], k[2])):
    x = groups[g]
    th = rng([r["correct_workflows_per_min"] for r in x])
    lat_all = sorted(l for r in x for l in [r["latency_s"]["p50"]] if l is not None)
    md.append(f"| {g[1]} | {g[2]} | {'simulated ' + str(g[3] // 1000) + ' s' if g[3] else 'none'} | {g[4] or 'default'} | {len(x)} | {sum(r['workflows'] for r in x)} | {sum(r['correct'] for r in x)} | "
              f"{f(th[0], 1)} ({f(th[1], 1)}-{f(th[2], 1)}) | {f(med([r['achieved_concurrency'] for r in x]), 1)} | {f(med([r['admitted_concurrency_mean'] for r in x]), 2)}/{f(max(r['admitted_concurrency_max'] for r in x), 0)} | "
              f"{f(med([r['latency_s']['p50'] for r in x]), 2)} | {f(med([r['latency_s']['p95'] for r in x]), 2)} | {f(med([r['latency_s']['p99'] for r in x]), 2)} | {f(med([r['queue_s_p50'] for r in x]), 3)} | "
              f"{f(med([r['app_cpu_cores'] for r in x]), 2)} | {f(med([r['pg_cpu_cores'] for r in x]), 2)} | {max((r['pg_connections_max'] or 0) for r in x)} | {f(med([r['app_peak_rss_mb_sum'] for r in x]), 0)} | "
              f"{sum(r['isolation_violations'] for r in x)} | {sum(r['incorrect_publications'] for r in x)} |")
md += ["", "## Open loop (Poisson arrivals, one process)", "", "| arrival rate /s | workflows | correct | correct wf/min | achieved conc. | p50 s | p95 s | queue p50 s | PG conns max | dropped at thread cap | isolation violations |", "|---|---|---|---|---|---|---|---|---|---|---|"]
for g in sorted((k for k in groups if k[0] == "open"), key=lambda k: k[1]):
    for r in groups[g]:
        md.append(f"| {g[1]} | {r['workflows']} | {r['correct']} | {f(r['correct_workflows_per_min'], 1)} | {f(r['achieved_concurrency'], 1)} | {f(r['latency_s']['p50'], 2)} | {f(r['latency_s']['p95'], 2)} | {f(r['queue_s_p50'], 3)} | {r['pg_connections_max']} | - | {r['isolation_violations']} |")
md += ["", "## Failures by kind (all cells)", ""]
fk = {}
for r in thr:
    for k, v in (r.get("failures") or {}).items():
        fk[k] = fk.get(k, 0) + v
md += [f"- {k}: {v}" for k, v in sorted(fk.items(), key=lambda kv: -kv[1])] or ["- none"]
md += ["", "## Controls", ""]
for r in rs:
    if r.get("control") == "authorization_audit":
        md.append(f"- Authorization audit `{r['cell']}`: {r['workflows']} workflows, {r['reads_logged']} source reads in the server log = {r['authorized_execution']} approved executions + {r['authorized_verification']} verification reads reconciled to admitted, approved audit records "
                  f"+ {r['session_start_value_sampling_reads']} session-start value-sampling reads (about {r['value_sampling_per_session']} per session, application-initiated, bounded SELECT DISTINCT ... LIMIT over authorized catalogue tables, no approval record by design) + {r['unauthorized']} unreconciled; audit records without a logged read: {r['audit_statements_without_a_logged_read']}; ok={r['ok']}")
    elif r.get("control") == "double_approval":
        md.append(f"- Double approval `{r['cell']}`: {r['sessions']} sessions x {r['approvers_per_run']} simultaneous approvers: exactly one execution in {r['runs_with_exactly_one_execution']}/{r['sessions']} runs; violations {r['violations']}; outcomes {r['action_sets']}")
    elif r.get("control") == "backend_termination":
        md.append(f"- Backend termination `{r['cell']}`: {r['sessions']} sessions for {r['seconds']} s, {r['backends_terminated']} backends killed; {r['workflows']} workflows: {r['correct']} correct, {r['failed_closed']} failed closed, "
                  f"incorrect publications {r['incorrect_publications']}; next workflow recovered {r['next_workflow_recovered']}/{r['failures_followed_by_a_workflow']}; failure kinds {r['failure_kinds']}")
(OUT / "EP3A_TABLES.md").write_text("\n".join(md) + "\n")
# figures
closed0 = {k: v for k, v in groups.items() if k[0] == "closed" and k[3] == 0 and k[4] == 0}
s1, s2, s3 = {}, {}, {}
for p in (1, 2, 4, 8):
    pts = sorted((k[1], med([r["correct_workflows_per_min"] for r in v]), min(r["correct_workflows_per_min"] for r in v), max(r["correct_workflows_per_min"] for r in v)) for k, v in closed0.items() if k[2] == p)
    if len(pts) >= 2:
        s1[f"{p} process{'es' if p > 1 else ''}"] = pts
    pl = sorted((k[1], med([r["latency_s"]["p50"] for r in v])) for k, v in closed0.items() if k[2] == p)
    if len(pl) >= 2:
        s2[f"{p} process{'es' if p > 1 else ''}"] = pl
    pc = sorted((k[1], max((r["pg_connections_max"] or 0) for r in v)) for k, v in closed0.items() if k[2] == p)
    if len(pc) >= 2:
        s3[f"{p} process{'es' if p > 1 else ''}"] = pc
if s1:
    (OUT / "fig1_correct_workflows_per_min_vs_sessions.svg").write_text(svg.line_chart(s1, "Correct workflows per minute vs concurrent sessions (scripted, no model latency)", "concurrent sessions (log)", "correct workflows / min", logx=True))
if s2:
    (OUT / "fig2_median_latency_vs_sessions.svg").write_text(svg.line_chart(s2, "Median workflow latency vs concurrent sessions (scripted, no model latency)", "concurrent sessions (log)", "seconds (log)", logx=True, logy=True))
if s3:
    (OUT / "fig3_pg_connections_vs_sessions.svg").write_text(svg.line_chart(s3, "Peak PostgreSQL connections vs concurrent sessions", "concurrent sessions (log)", "connections (max_connections 100)", logx=True))
lat = {k: v for k, v in groups.items() if k[0] == "closed" and k[3] > 0}
if lat:
    pts = sorted((k[1], med([r["correct_workflows_per_min"] for r in v])) for k, v in lat.items())
    base = sorted((k[1], med([r["correct_workflows_per_min"] for r in v])) for k, v in closed0.items() if k[2] == 1 and k[1] in {p[0] for p in pts})
    series = {"simulated 20 s model latency": pts}
    if len(base) >= 2:
        series["no model latency (same N)"] = base
    (OUT / "fig4_with_simulated_model_latency.svg").write_text(svg.line_chart(series, "Correct workflows per minute with a simulated 20 s model call (control plane waits, does not compute)", "concurrent sessions", "correct workflows / min", logy=True))
op = sorted((g[1], med([r["latency_s"]["p50"] for r in v]), ) for g, v in groups.items() if g[0] == "open")
if len(op) >= 2:
    (OUT / "fig5_open_loop_latency_vs_arrival_rate.svg").write_text(svg.line_chart({"median latency": op}, "Open loop: median workflow latency vs arrival rate (one process)", "arrival rate / s", "seconds"))
print("wrote", len(list(OUT.glob('*.svg'))), "figures and EP3A_TABLES.md")
