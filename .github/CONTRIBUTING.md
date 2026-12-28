# Contributing

QueryAlchemist is a research prototype with one maintainer. Issues and pull requests are welcome and are read, without a promised response time.

## Set up

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
```

Or use the container: `docker build -t queryalchemist .` (see the [Dockerfile](../Dockerfile)). The embedded PostgreSQL refuses to run as root, so run the tests as an unprivileged user.

## Before you open a pull request

- `make lint` and `make test-fast` (about two minutes); `make test` for anything that touches `nl2sql/` or `app/`.
- `python evaluation/tools/check_docs.py` when you change documentation: links, anchors, claim ids and repository paths must resolve.
- `make claims` when you change anything the [evidence matrix](../docs/evidence/FINAL_CLAIMS.md) reads.
- A number in the documentation cites the claim id of its row in `docs/evidence/FINAL_CLAIMS.csv`. Add the row before the number.
- The runtime under `nl2sql/` is pinned to the 2.0.1 release by `tests/test_r2_p2_metadata.py`. A change to it is a new version: update the version, the changelog and the release identity together.

Describe the change as the [pull request template](pull_request_template.md) asks: what a reader sees before and after, and how it was checked.

## Reporting problems

Use the issue forms for bugs and suggestions. Report a security problem privately, as [SECURITY.md](SECURITY.md) says, not in a public issue.
