"""Authorization freshness for model requests (M24-Q-R1).

One authorization context: the application principal, the PostgreSQL login role the engine connects as, and the fingerprint of the catalog that role is authorized
to read (engine.schema_fingerprint: the relations, columns and keys PostgreSQL's privilege functions admit, read fresh from the live catalog). It is the same
mechanism that already binds every SQL approval (qa.session.approval_digest); nothing here grants or decides access on its own.

- Every consultation step starts with a preflight (service.serialized -> Consultation._authorize): the context is read fresh and compared with the binding the
  workspace carries. On any difference the workspace is replaced before anything is assembled from it.
- The step's context is held in `_STEP` for the duration of the step. AuthorizedChat, which wraps every chat callable a consultation can reach (its own and the
  engine's, used by the governed SQL generator, its review and the clarification path), refuses to send a request outside an authorized step, and reads the
  catalog fingerprint again immediately before each request: a change since the preflight stops the step before the request leaves.
- When the context cannot be read the step is refused (AccessUnavailable); nothing is sent and nothing is executed.

Not atomic: a privilege revoked after the last fingerprint read and before the provider receives the request is not detected for that request. The next
read (the next request or step) detects it. PostgreSQL itself still refuses every statement the role is no longer allowed to run.
"""
from __future__ import annotations

import contextvars

import psycopg
from psycopg.conninfo import conninfo_to_dict

from ..qa.config import connect_timeout_s
from . import budget as BG

ACCESS_CHANGED = ("Your data access has changed. Previous analytical results are no longer available in this workspace. "
                  "Please start a new analysis using your current permissions.")
ACCESS_UNAVAILABLE = "Your current data access could not be confirmed, so nothing was sent or run. Please try again shortly."


class AccessChanged(Exception):
    """The authorization context differs from the one the step was authorized under."""


class AccessUnavailable(Exception):
    """The authorization context could not be established (the catalog could not be read, or no preflight ran)."""


class Step:
    """One authorized consultation step: whose it is and the context it was authorized under."""

    def __init__(self, owner, binding: dict, reset: str | None):
        self.owner, self.binding, self.reset = owner, binding, reset
        self.stopped: Exception | None = None             # set when the gate refused a request during the step

    def verify(self) -> None:
        """Read the context again, immediately before a model request."""
        try:
            fp = self.owner.engine.schema_fingerprint()
        except Exception as e:  # noqa: BLE001  - any failure to read the catalog: the request is not sent
            raise AccessUnavailable(f"the data access could not be read: {type(e).__name__}") from e
        if fp != self.binding["access"]:
            raise AccessChanged("the data access changed during this step")


_STEP: contextvars.ContextVar[Step | None] = contextvars.ContextVar("m22_authorized_step", default=None)


def current() -> Step | None:
    return _STEP.get()


class AuthorizedChat:
    """The only way a consultation's model requests leave the application: inside an authorized step, after a fresh access read."""

    def __init__(self, chat):
        self._chat = chat

    def __getattr__(self, name):                          # last_usage and the wrapped client's own attributes
        if name == "_chat":
            raise AttributeError(name)
        return getattr(self._chat, name)

    def __call__(self, messages, schema=None):
        step = _STEP.get()
        if step is None:
            raise AccessUnavailable("a model request was made outside an authorized step")
        try:
            step.verify()
        except (AccessChanged, AccessUnavailable) as e:
            step.stopped = e
            raise
        BG.check(messages, schema, self._chat)           # V1.1 / A: the one budget control of every model request (planning, requirements, SQL writing, review, guidance, dataset questions): refused BEFORE inference
        return self._chat(messages, schema)


def gated(chat):
    return chat if isinstance(chat, AuthorizedChat) else AuthorizedChat(chat)


def login_role(dsn: str) -> str:
    """The PostgreSQL role the DSN authenticates as (from the DSN, else from a connection's own parameters; no statement is sent)."""
    user = conninfo_to_dict(dsn).get("user")
    if user:
        return user
    with psycopg.connect(dsn, **({"connect_timeout": connect_timeout_s()} if connect_timeout_s() else {})) as con:          # V1.1 / B: no statement is sent, so only the connection can stall
        return con.info.user
