"""M26-F cost receipt (no inference): the size of the planning schemas and the system prompt, and the deterministic compute of the contract and of the temporal reader.

Run from an application export; the same script measures any build (the contract-specific timings are skipped on a build without it):
    PYTHONPATH=. python evaluation/experiments/m26f/costs.py"""
import json
import time

import nl2sql.consultant.consultant as C

print("plan_schema_bytes", len(json.dumps(C.ACTION_SCHEMAS["plan"])), "revise_schema_bytes", len(json.dumps(C.ACTION_SCHEMAS["revise"])), "system_prompt_chars", len(C.SYSTEM))
try:
    from evaluation.experiments.m26f import matrix as MX
    from nl2sql.consultant import intent as I
    from nl2sql.consultant import temporal as T
except ImportError:
    raise SystemExit("(no contract in this build: schema and prompt sizes only)")
cols = [MX.req(MX.col(f"c{i}", "x", "hc.application.amt_credit", aggregation="none"), f"column number {i}") for i in range(10)] \
    + [MX.added(MX.col(f"a{i}", "x", "hc.application.amt_annuity", aggregation="none")) for i in range(6)]
plan = {**MX.applicants(*cols), "title": "t"}
said = {0: " ".join(f"column number {i}" for i in range(10))}
prop = {"scope": "listed", "unmet": [], "excluded": [], "proposed": {c["name"] for c in cols}, "removed": set(), "grounded": True}
n = 200
t = time.perf_counter()
for _ in range(n):
    out, _ = I.resolve(plan, prop, None, said, [], {c["name"] for c in cols})
resolve_ms = (time.perf_counter() - t) / n * 1000
sentence = "From 217.125 days before application inclusive to 142.75 days before it exclusive. And something longer about the period of the other columns that goes on for a while."
t = time.perf_counter()
for _ in range(n):
    T.read(sentence)
read_ms = (time.perf_counter() - t) / n * 1000
shown = len(json.dumps(I.model_view(out)))
print(f"plan_json_bytes_shown_to_the_model {shown}")
print(f"resolve_16_columns_ms {resolve_ms:.2f} temporal_read_one_sentence_ms {read_ms:.3f} plan_json_bytes_with_contract {len(json.dumps(out))} without {len(json.dumps({k: v for k, v in out.items() if k != 'output'}))}")
