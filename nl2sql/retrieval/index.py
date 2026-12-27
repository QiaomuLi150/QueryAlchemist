"""The schema index of the retrieval-first context: the recovered adaptive-context index (`nl2sql.m20.context.SchemaIndex`: table and column BM25, anchors, bridge search)
with its table ranking replaced by the recovered field-aware BM25F and domain aliases (`bm25f.CompactBM25F`). Column ranking, mentioned-table detection and the foreign-key
adjacency are inherited unchanged."""
from __future__ import annotations

import copy
from typing import Mapping

from ..m20.context import SchemaIndex, content_terms
from .bm25f import CompactBM25F


class Bm25fIndex(SchemaIndex):
    def __init__(self, tables: list[dict], samples: Mapping | None = None, *, aliases: bool = True):
        super().__init__(tables, samples)
        self.bm25f = CompactBM25F.build_from_tables(tables, use_col_descs=False, use_aliases=aliases)
        self._q: str | None = None
        self._q_terms: list[str] = []

    def bound(self, question: str) -> "Bm25fIndex":
        """A view of this index for one question (the heavy structures are shared, so concurrent questions do not interfere)."""
        c = copy.copy(self)
        c._q, c._q_terms = question, content_terms(question)
        return c

    def table_scores(self, terms: list[str]) -> dict[str, float]:
        """BM25F over the raw question (so aliases and snake_case parts match); for any other term list (an expansion's unresolved terms) over those terms."""
        query = self._q if self._q is not None and list(terms) == self._q_terms else " ".join(terms)
        hits = dict(self.bm25f.search(query, self.bm25f.n)) if query.strip() else {}
        return {t: hits.get(t, 0.0) for t in self.tables}


class PlainIndex(SchemaIndex):
    """The adaptive context's own table BM25 (stemmed terms over names, introductions, columns and stored values), kept selectable beside the recovered BM25F so the choice is a policy,
    not a code change. On this catalogue the two are within noise on the development scenarios (see docs/RETRIEVAL_FIRST_CONTEXT.md)."""

    def bound(self, question: str) -> "PlainIndex":
        return self
