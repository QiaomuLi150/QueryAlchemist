"""The engine arm that makes retrieval-first context the path SQL generation actually uses.

`R1` = the unchanged D0 generation mechanism (`nl2sql.diag.arms._gen_sql`: one model call that returns SQL, validated by the authorisation gateway, at most one repair of an
execution or safety failure) over a retrieved, budgeted, authorised context pack instead of the whole catalogue. The pack carries table introductions, column metadata and
documented meanings, exact foreign keys, join paths with the bridge tables, fan-out notes and stored-value hints.

Everything the gateway enforces is unchanged: the arm receives only the tables the read-only role can see (`Engine.tables`), `allowed` is that same set, the statement is checked
by `check_sql`, approval and execution are not touched. The arm records the pack's trace in the result so a caller can see what was retrieved, which paths were found, how large
the context was and whether a fallback happened.

    from nl2sql.qa.engine import Engine
    from nl2sql.retrieval.arms import ARMS
    engine = Engine(reader_dsn, chat, "R1", registry=ARMS)           # or QA_ARM_REGISTRY=recovery with QA_ARM=R1
"""
from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Callable

from ..diag import arms as A
from ..qa.engine import fingerprint
from .context import ContextPolicy, ContextService
from .docs import CatalogDocs

_LOCK = threading.Lock()


class ServiceCache:
    """One ContextService per authorised catalogue (keyed by the catalogue fingerprint, so a changed grant or schema builds a new one and nothing from the old scope is reused)."""

    def __init__(self, docs: CatalogDocs | None, policy: ContextPolicy, constraints_fn: Callable | None, size: int = 4):
        self.docs, self.policy, self.constraints_fn, self.size = docs, policy, constraints_fn, size
        self._d: OrderedDict = OrderedDict()

    def get(self, tables: list[dict], samples: dict) -> ContextService:
        key = fingerprint(tables)
        with _LOCK:
            if key in self._d:
                self._d.move_to_end(key)
                return self._d[key]
        docs = self.docs or CatalogDocs.from_metadata()
        svc = ContextService(tables, docs=docs, samples=samples, constraints=self.constraints_fn(tables) if self.constraints_fn else None, policy=self.policy)
        with _LOCK:
            self._d[key] = svc
            while len(self._d) > self.size:
                self._d.popitem(last=False)
        return svc


def make_arm(name: str = "R1", policy: ContextPolicy = ContextPolicy(), docs: CatalogDocs | None = None, constraints_fn: Callable | None = None):
    cache = ServiceCache(docs, policy, constraints_fn)

    def arm(question: str, tables: list[dict], samples: dict, chat, run) -> A.Result:
        svc = cache.get(tables, samples)
        pack = svc.retrieve(question)
        res = A._gen_sql(name, question, pack.text, {t["table_id"] for t in tables}, chat, run)
        res.issues.append(f"context: {len(pack.tables)} tables, ~{pack.tokens} tokens of {pack.budget}, mode={pack.mode}, sufficient={pack.sufficient}: " + ",".join(pack.tables))
        if pack.insufficiency:
            res.issues.append("context insufficiency: " + "; ".join(pack.insufficiency))
        res.interpretation = {"context": pack.trace(), "context_fingerprint": pack.fingerprint()}
        return res
    arm.__name__ = f"arm_{name}"
    arm.cache = cache
    return arm


ARMS_NEW = {"R1": make_arm("R1")}
