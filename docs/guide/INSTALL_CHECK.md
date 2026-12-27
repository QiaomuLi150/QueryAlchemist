# Clean-environment install check

> [!NOTE]
> **Historical (v1.x).** This page describes the earlier seven-table consultant (`app/consultant_app.py`, `nl2sql/consultant/`) evaluated on a Home Credit-style synthetic sample. It is kept for the record and for reproducing v1.x results. The current system is described in [the system design](../SYSTEM_DESIGN.md).

This is a **developer check**, run by the author of the change on a development machine. Independent offline qualification of V1.2.1 later passed (register entry Q-V121); this page remains the developer's install check. The repository had no remote
at the time, so the GitHub Actions workflow was not executed: only its YAML was parsed and its `make` commands run locally. The workflow has since run on GitHub for the published commits.

- Date: 2026-12-10. Commit checked: `bb16996` (the following commit adds only this file).
- Platform: Linux x86_64, CPython 3.12.3. Fresh clone into an empty temporary directory, new virtual environment, `PYTHONPATH` unset.
- Network was used for Python packages only. No model was downloaded or called.

```bash
git clone <local repository path> repo && cd repo
python3.12 -m venv .venv && . .venv/bin/activate
pip install --no-cache-dir -r requirements-dev.txt
make lint
make test
make smoke
QA_ARM=A9QA QA_ARM_REGISTRY=m21 make smoke
STREAMLIT_SERVER_PORT=15377 STREAMLIT_SERVER_HEADLESS=true STREAMLIT_SERVER_ADDRESS=127.0.0.1 make demo   # then: curl http://127.0.0.1:15377/_stcore/health
```

| Step | Result |
|---|---|
| `pip install` | succeeded (about 33 s) |
| `make lint` | All checks passed |
| `make test` | 349 passed in 41 s |
| `make smoke` (arm D6) | app health ok; question -> approval -> read-only execution -> published ok |
| `make smoke` (arm A9QA) | same, ok |
| `make demo` (fake LLM) | server started, health endpoint returned `ok` |

The `A9QA` row records what was run at that commit; that arm was later not retained. The recommended arm is `A9C5X`: `QA_ARM=A9C5X QA_ARM_REGISTRY=m21 make smoke` passed on 2026-12-10 in a developer environment (not a fresh clean install).

Not covered: a real model endpoint, the browser qualification scripts, other operating systems or Python versions.
