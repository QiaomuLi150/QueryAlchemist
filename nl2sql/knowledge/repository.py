"""The institutional knowledge repository, as the online application sees it: READ-ONLY.

There is no write path in this module, and none is reachable from the application: the pack is a release artifact produced offline (`scripts/build_knowledge.py`) and loaded here after its
integrity is verified (pack hash against the manifest next to it, every entry against its own digest, and the trust rules below). A tampered, truncated or inconsistent pack is refused.

Trust rules enforced at load (a pack that breaks one is refused, not repaired):
  * only an entry whose trust is `independently_verified` may carry an executable block; its verification record must say it was accepted and must name the method and the evidence digests;
  * reference entries (recipes, playbooks, patterns) never carry SQL that can be executed, and are never treated as authority for a database claim: every table or column they name is
    checked against the CURRENT catalogue and scope before it reaches a model (see `grounded()`).

Retrieval is BM25 over the entries' wording (the recovered tokenizer and consumer-credit aliases). Similarity is enough to retrieve a REFERENCE; it is never enough to authorise executable reuse
(see reuse.py)."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from ..retrieval.bm25f import bm25_tokens, expand_query_weights
from . import KNOWLEDGE_SCHEMA_V

DATA_DIR = Path(__file__).resolve().parent / "data"
PACK_NAME, MANIFEST_NAME = "institutional_pack.json", "MANIFEST.json"
TYPES = {"A": "computational pattern or template", "B": "analytical recipe", "C": "consultation playbook"}


class IntegrityError(Exception):
    pass


def entry_digest(e: dict) -> str:
    body = {k: v for k, v in e.items() if k != "digest"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def search_text(e: dict) -> list[str]:
    """The tokens an entry is searched by (title and concepts count more)."""
    ev = e.get("evidence") or {}
    body = e.get("body") or {}
    methods = " ".join(a.get("method", "") for a in body.get("approaches") or [])
    parts = [(e.get("title", ""), 3), (" ".join(e.get("concepts") or []), 2), (e.get("description", ""), 1), (" ".join(e.get("applicability") or []), 1),
             (" ".join(ev.get("tables") or []), 1), (methods, 1), (e.get("family", "").replace("_", " "), 2), (e.get("domain", "").replace("_", " "), 1)]
    if e.get("executable"):
        parts.append((e["executable"].get("orig_request", ""), 2))
    out: list[str] = []
    for text, w in parts:
        toks = bm25_tokens(text)
        for _ in range(w):
            out += toks
    return out


@dataclass(frozen=True)
class Hit:
    entry: dict
    score: float
    matched: tuple                  # the first matched query terms (for the trace)
    n_matched: int = 0              # how many distinct query terms matched the entry


class KnowledgeRepository:
    """An immutable, verified collection of entries with a BM25 index. Every accessor returns copies: nothing a caller does changes the repository."""

    def __init__(self, entries: list[dict], manifest: dict, source: str = ""):
        self._entries = tuple(copy.deepcopy(e) for e in entries)
        self.manifest = copy.deepcopy(manifest)
        self.source = source
        self._by_id = {e["id"]: e for e in self._entries}
        if len(self._by_id) != len(self._entries):
            raise IntegrityError("duplicate entry ids")
        self._tok = [Counter(search_text(e)) for e in self._entries]
        self._len = [sum(c.values()) for c in self._tok]
        self._avg = sum(self._len) / max(1, len(self._len))
        df: Counter = Counter()
        for c in self._tok:
            df.update(c.keys())
        n = len(self._tok)
        self._idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    # ------------------------------------------------------------------ loading and integrity
    @classmethod
    def load(cls, directory: str | Path | None = None) -> "KnowledgeRepository":
        d = Path(directory) if directory else DATA_DIR
        pack_p, man_p = d / PACK_NAME, d / MANIFEST_NAME
        if not pack_p.exists() or not man_p.exists():
            raise IntegrityError(f"no knowledge pack in {d}")
        man = json.loads(man_p.read_text())
        if sha256_file(pack_p) != man.get("pack_sha256"):
            raise IntegrityError("the pack does not match its manifest (hash differs)")
        doc = json.loads(pack_p.read_text())
        if doc.get("schema_version") != KNOWLEDGE_SCHEMA_V or man.get("schema_version") != KNOWLEDGE_SCHEMA_V:
            raise IntegrityError("unsupported knowledge schema version")
        entries = doc["entries"]
        if len(entries) != man.get("entry_count"):
            raise IntegrityError("entry count differs from the manifest")
        for e in entries:
            if e.get("digest") != entry_digest(e):
                raise IntegrityError(f"entry {e.get('id')}: its digest does not match its content")
            _check_trust(e)
        return cls(entries, man, source=str(d))

    # ------------------------------------------------------------------ read access
    def __len__(self) -> int:
        return len(self._entries)

    def ids(self) -> list[str]:
        return [e["id"] for e in self._entries]

    def get(self, eid: str) -> dict | None:
        e = self._by_id.get(eid)
        return copy.deepcopy(e) if e else None

    def entries(self, type_: str | None = None, kind: str | None = None) -> list[dict]:
        return [copy.deepcopy(e) for e in self._entries if (type_ is None or e["type"] == type_) and (kind is None or e["kind"] == kind)]

    def templates(self) -> list[dict]:
        return [copy.deepcopy(e) for e in self._entries if e.get("executable")]

    def counts(self) -> dict:
        c = Counter((e["type"], e["kind"]) for e in self._entries)
        return {f"{t}/{k}": n for (t, k), n in sorted(c.items())}

    def search(self, query: str, *, k: int = 3, kinds: tuple | None = None, min_score: float = 1.0, ignore_terms: frozenset = frozenset()) -> list[Hit]:
        """BM25 over the entries. `ignore_terms` are query terms that carry no information about WHICH entry applies (function words, request fillers): they are dropped from the query."""
        w = expand_query_weights(query)
        if ignore_terms:
            w = {t: qw for t, qw in w.items() if t not in ignore_terms}
        scored = []
        for i, e in enumerate(self._entries):
            if kinds and e["kind"] not in kinds:
                continue
            tf, dl = self._tok[i], self._len[i]
            s, hit = 0.0, []
            for t, qw in w.items():
                f = tf.get(t, 0)
                if not f:
                    continue
                idf = self._idf.get(t, 0.0)
                s += qw * idf * (f * 2.2) / (f + 1.2 * (0.25 + 0.75 * dl / self._avg))
                hit.append(t)
            if s >= min_score:
                scored.append(Hit(copy.deepcopy(e), round(s, 3), tuple(sorted(hit))[:8], len(hit)))
        scored.sort(key=lambda h: (-h.score, h.entry["id"]))
        return scored[:k]


def _check_trust(e: dict) -> None:
    ex = e.get("executable")
    if ex is None:
        return
    v = (ex.get("verification") or {})
    if e.get("trust") != "independently_verified" or not v.get("accepted") or not v.get("method") or not (v.get("conditions") or {}):
        raise IntegrityError(f"entry {e.get('id')}: an executable template needs independent verification evidence")
    if e["type"] != "A":
        raise IntegrityError(f"entry {e.get('id')}: only computational entries may be executable")
    if not ex.get("tables") or set(ex.get("schema_digests", {})) != set(ex["tables"]) or set(ex.get("docs_digests", {})) != set(ex["tables"]):
        raise IntegrityError(f"entry {e.get('id')}: an executable template must carry a schema and documentation version for every table it reads")


# --------------------------------------------------------------------------------------- grounding against the CURRENT catalogue
def table_digest(meta: dict, columns: list[str]) -> str:
    """Schema version of the parts of a table an entry relies on: the named columns with their types, the primary key and the declared foreign keys among them."""
    cols = {c["name"]: c.get("data_type", "") for c in meta.get("columns", [])}
    used = sorted((c, cols.get(c)) for c in columns)
    fks = sorted((tuple(f["columns"]), f["references_table"], tuple(f["references_columns"])) for f in meta.get("foreign_keys", []) if set(f["columns"]) <= set(columns))
    return hashlib.sha256(json.dumps([used, sorted(meta.get("primary_key") or []), fks], default=str).encode()).hexdigest()[:20]


def docs_digest(doc: dict, columns: list[str]) -> str:
    """Semantic version: the documented meaning of the table and of the columns an entry relies on."""
    cols = (doc or {}).get("columns", {})
    return hashlib.sha256(json.dumps([(doc or {}).get("introduction", ""), sorted((c, cols.get(c, "")) for c in columns)], default=str).encode()).hexdigest()[:20]


def grounded(entry: dict, scope, graph=None) -> dict:
    """What of an entry's database claims is true NOW for this principal: tables readable in the scope, columns permitted, and the declared relationships still present.
    Anything else is reported and must not reach a model or widen a context."""
    ev = entry.get("evidence") or {}
    ok_tables = [t for t in ev.get("tables") or [] if t in scope.columns]
    gone = [t for t in ev.get("tables") or [] if t not in scope.columns]
    cols = {}
    for c in ev.get("columns") or []:
        t, n = c["table_id"], c["column_name"]
        if t in scope.columns and n in scope.columns[t]:
            cols.setdefault(t, []).append(n)
    rels = []
    for r in ev.get("relationships") or []:
        a, b = r["from"].rsplit(".", 1), r["to"].rsplit(".", 1)
        if a[0] in scope.columns and b[0] in scope.columns and a[1] in scope.columns[a[0]] and b[1] in scope.columns[b[0]]:
            rels.append(r)
    return {"tables": ok_tables, "unavailable_tables": gone, "columns": cols, "relationships": rels}
