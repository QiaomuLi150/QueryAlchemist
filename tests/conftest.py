"""M22.4: the existing consultant tests exercise the governed model-written SQL path (they script that SQL, including deliberately wrong SQL). The product computes
plans the reviewed operators cover itself; tests of that path construct the consultation with operators=True explicitly."""
import os

import pytest

os.environ.setdefault("QA_REVIEWED_OPERATORS", "0")

ROOT_REFUSAL = ("PostgreSQL refuses to run as root, so the embedded database the tests use cannot start. Run the tests as an unprivileged user "
                "(for example: useradd -m qa, then su qa), or in the container from the Dockerfile, which runs as a non-root user.")


def root_refusal():
    """The message that stops a root test run before any database fixture fails with initdb's own error; None for an unprivileged user (and on Windows)."""
    geteuid = getattr(os, "geteuid", None)
    return ROOT_REFUSAL if geteuid is not None and geteuid() == 0 else None


def pytest_sessionstart(session):
    msg = root_refusal()
    if msg:
        pytest.exit(msg, returncode=2)
