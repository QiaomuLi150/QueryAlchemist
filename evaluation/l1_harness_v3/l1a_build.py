"""L1a (offline part): the application's REAL first planning request over a 20-table synthetic catalogue, built exactly as service._turn builds it:
messages = c._messages(text); schema = C.schema_for(allowed, versions, has_dataset, delivery_ids, catalog=C.catalog_defs(disc)). Sends nothing.
PYTHONPATH = <runtime>:<acceptance>:<overlay>; QA_TOKENIZER_DIR set. Writes l1a_request.json (the exact payload the live probe would send) and l1a_build.json (measurements)."""
import hashlib, json, os, random, sys, tempfile, time
from pathlib import Path
import nl2sql, nl2sql.consultant.service, tests.test_m22  # noqa: F401  (bind the arm first)
ACC = str(__import__("pathlib").Path(__file__).resolve().parents[2] / "evaluation" / "acceptance_not_included"); sys.path.append(ACC)
from acceptance.e1_catalog import generate_catalog, public
from acceptance.e1_default_path import create_tables
from nl2sql.consultant import budget as BG, consultant as C
from nl2sql.consultant.data import LendingDB
from nl2sql.consultant.service import Consultation, default_engine
from tests.test_m22 import Script
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
TEXT = "I want a dataset of cash loan applicants with their age in years, their income and how many credit bureau records each has (0 if none), only applicants whose repayment outcome is known."
cat = public(generate_catalog(10, 20261221)); random.Random(20261221).shuffle(cat)
with tempfile.TemporaryDirectory(prefix="l1a-") as tmp, LendingDB(Path(tmp) / "pg", applicants=300, unlabeled=30).start() as db:
    create_tables(db.admin_dsn, cat[:10], None)
    c = Consultation(default_engine(db.reader_dsn, Script()), state_dir=Path(tmp) / "s", operators=True)
    c.ws.say("user", TEXT)
    msgs = c._messages(TEXT)
    allowed = c._allowed_actions()
    schema = C.schema_for(allowed, list(c._plan_versions()), bool(c.ws.get("dataset")), [d["id"] for d in c.ws.deliveries], catalog=C.catalog_defs(c.disc))
    tables = len(c.disc.tables)
    full_actions = ["recommend", "plan", "ask", "question", "reply", "profile", "guide", "revise", "extract", "revert", "restore"]
    schema_max = C.schema_for(full_actions, list(range(1, 9)), True, [f"D{i}" for i in range(1, 7)], catalog=C.catalog_defs(c.disc))
sj = json.dumps(schema, separators=(",", ":"))
n_in, mode = BG.count_messages(msgs, schema); n_in_s = BG.count_messages(msgs)[0]
os.environ["QA_COUNT_SCHEMA_TOKENS"] = "1"; n_with_schema = BG.count_messages(msgs, schema)[0]
sjm = json.dumps(schema_max, separators=(",", ":")); n_max_counted = BG.count_messages(msgs, schema_max)[0]
payload = {"model": "Qwen/Qwen3.8-27B-INT4", "messages": msgs, "temperature": 0, "max_tokens": 3000, "chat_template_kwargs": {"enable_thinking": False},
           "response_format": {"type": "json_schema", "json_schema": {"name": "out", "schema": schema_max, "strict": True}}}
json.dump(payload, open(out / "l1a_request.json", "w"))
m = {"schema_variants": {"first_turn_real": len(sj), "representative_max (11 actions, 8 plan versions, 6 deliveries)": len(sjm)}, "schema_max_bytes_compact": len(sjm), "input_tokens_if_max_schema_counted": n_max_counted, "probe_uses": "representative_max", "tables": tables, "schema_bytes_compact": len(sj), "schema_bytes_default_dumps": len(json.dumps(schema)), "input_tokens_exact": n_in_s, "input_tokens_if_schema_counted": n_with_schema, "schema_tokens_if_counted": n_with_schema - n_in_s, "count_mode": mode,
     "input_allowance": 13384, "fits_without_schema": n_in_s <= 13384, "fits_if_schema_counted": n_with_schema <= 13384, "max_tokens": 3000, "allowed_actions": allowed, "payload_sha256": hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest(),
     "defs": len(C.catalog_defs(c.disc)) if hasattr(C.catalog_defs(c.disc), "__len__") else None, "user_text": TEXT}
json.dump(m, open(out / "l1a_build.json", "w"), indent=1); print(json.dumps(m, indent=1))
