"""Runtime manifest of a tree (usage: PYTHONPATH=<tree> python evaluation/experiments/m22_4/manifest.py <tree> OUT.json). No secrets, no absolute paths.
Records: git commit and tree id, sha256 of every runtime source file (nl2sql/qa, nl2sql/consultant, app/consultant_app.py) and of the semantic layer, installed versions of
the pinned dependencies, Python and PostgreSQL versions, the model configuration the code defaults to, and the synthetic fixture fingerprint."""
import hashlib
import json
import platform
import subprocess
import sys
from importlib import metadata
from pathlib import Path
from tempfile import TemporaryDirectory

tree, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
git = lambda *a: subprocess.run(["git", "-C", str(tree), *a], capture_output=True, text=True).stdout.strip()
files = sorted([*tree.glob("nl2sql/qa/*.py"), *tree.glob("nl2sql/consultant/*.py"), tree / "nl2sql/consultant/semantics.json", tree / "app/consultant_app.py"])
src = {str(f.relative_to(tree)): hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
pins = [l.split("==")[0].split("[")[0] for l in (tree / "requirements.txt").read_text().splitlines() if "==" in l and not l.startswith("#")]
deps = {}
for p in pins:
    try:
        deps[p] = metadata.version(p)
    except metadata.PackageNotFoundError:
        deps[p] = None
from nl2sql.qa.engine import LLMChat
chat = LLMChat()
from nl2sql.consultant.data import LendingDB
import psycopg
with TemporaryDirectory() as tmp, LendingDB(Path(tmp) / "pg", applicants=3000, unlabeled=300) as db, psycopg.connect(db.admin_dsn) as c:
    pg = c.execute("SHOW server_version").fetchone()[0]
    fixture = c.execute("SELECT md5(string_agg(sk_id_bureau::text || coalesce(days_credit::text,'') || coalesce(amt_credit_sum::text,''), ',' ORDER BY sk_id_bureau)) FROM hc.bureau").fetchone()[0]
    counts = {t: c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("hc.application", "hc.bureau", "hc.bureau_balance")}
manifest = {"commit": git("rev-parse", "HEAD"), "tree": git("rev-parse", "HEAD^{tree}"), "describe": git("describe", "--tags", "--always"),
            "python": platform.python_version(), "platform": platform.machine() + " " + platform.system(), "postgresql": pg, "dependencies": deps,
            "requirements_sha256": hashlib.sha256((tree / "requirements.txt").read_bytes()).hexdigest(),
            "runtime_sources_sha256": src, "runtime_sources_combined_sha256": hashlib.sha256(json.dumps(src, sort_keys=True).encode()).hexdigest(),
            "model_configuration": {"model": chat.model, "endpoint_default": "NL2SQL_LLM_URL (default http://localhost:8006/v1)", "temperature": 0, "thinking": False,
                                    "response_format": "json_schema strict", "max_tokens_app": 3000, "embeddings": "none"},
            "switches": {"QA_REVIEWED_OPERATORS": "default 1 (reviewed operators on)", "QA_REQUIREMENT_BINDS": "default 1 (typed binds on)"},
            "synthetic_fixture": {"generator": "nl2sql.consultant.data.LendingDB(applicants=3000, unlabeled=300)", "bureau_md5": fixture, "row_counts": counts},
            "home_credit_snapshot": "not re-fingerprinted in M22.4; the Q7 receipt (m22_3_q7_independent/snapshot.json) applies to the unchanged data path"}
out.write_text(json.dumps(manifest, indent=1))
print(json.dumps({k: manifest[k] for k in ("commit", "describe", "python", "postgresql", "runtime_sources_combined_sha256")}, indent=1))
