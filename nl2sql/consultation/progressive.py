"""Bounded progressive retrieval for the consultation.

A realistic modelling objective rarely names the tables it needs. When the first context pack is insufficient the retriever may, in this order and within explicit budgets:
  1. retrieve the sub-questions the MODEL asked for (`retrieve.queries`), and, only when `RetrievalBudget.clause_decomposition` is switched on, the objective's own clauses
     (a deterministic split). That switch is OFF by default: on the exposed development workload (350 Dataset B/C scenarios) the clause split lowered complete-context recall and
     multiplied tail latency (release-correction evidence, docs/evidence/RELEASE_CORRECTION.md),
  2. take the tables the model asked for or the conversation already uses (validated against the scope),   [get_metadata, `include`]
  3. expand along the declared foreign keys for the insufficiency the pack reports (unmatched terms, disconnected anchors, widen).   [find_paths]
It is not an agent loop: the number of retrieval calls and the total tokens of the packs it builds are capped, it stops when the pack is sufficient or nothing changes, and it
always reports why it stopped. What remains unresolved is reported, never filled in."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..retrieval.interfaces import ContextPack, ContextProvider, ContextRequest

_SPLIT = re.compile(r"\s*(?:;|\.\s|\?|,|\band\b|\bversus\b|\bvs\.?\b|\bas well as\b|\bplus\b|\bwith\b|\bper\b|\bby\b|\bfor each\b|\bamong\b)\s*", re.I)
_FILLER = {"i", "we", "want", "need", "like", "would", "could", "can", "you", "help", "please", "build", "create", "model", "dataset", "data", "analysis", "the", "a", "an", "to",
           "of", "our", "my", "is", "are", "be", "that", "this", "it", "me", "us", "some", "any", "what", "which", "how", "do", "does", "have", "has"}
STOP_REASONS = ("sufficient", "max_calls", "no_progress", "token_budget", "no_expansion_possible")


def decompose(text: str, max_parts: int = 4) -> list[str]:
    """Sub-questions of an objective: its clauses with at least two content words, in order, without duplicates."""
    out = []
    for part in _SPLIT.split(text or ""):
        words = [w for w in re.findall(r"[a-z][a-z_]+", part.lower()) if w not in _FILLER]
        if len(words) >= 2 and part.strip() not in out:
            out.append(part.strip())
    return out[:max_parts]


@dataclass(frozen=True)
class RetrievalBudget:
    max_calls: int = 6                 # provider.retrieve / expand calls per gather()
    max_pack_tokens: int = 24000       # sum of the tokens of every pack built while gathering (a cost cap on the retrieval work, not the model request)
    max_subqueries: int = 4
    max_expansions: int = 2
    clause_decomposition: bool = False  # deterministic split of the objective into clauses (a measured regression on the development workload: opt in only to reproduce it)


@dataclass
class Outcome:
    pack: ContextPack
    stop_reason: str
    calls: int
    steps: list = field(default_factory=list)
    pack_tokens: int = 0

    @property
    def sufficient(self) -> bool:
        return self.pack.sufficient

    def as_dict(self) -> dict:
        return {"stop_reason": self.stop_reason, "calls": self.calls, "steps": self.steps, "pack_tokens": self.pack_tokens, "sufficient": self.sufficient,
                "tables": self.pack.tables, "insufficiency": self.pack.insufficiency}


class ProgressiveRetriever:
    def __init__(self, provider: ContextProvider, budget: RetrievalBudget = RetrievalBudget(), scope_tables: frozenset | None = None):
        self.provider, self.budget = provider, budget
        self.scope_tables = scope_tables

    def gather(self, question: str, *, must_include: tuple = (), hint_tables: tuple = (), hint_queries: tuple = ()) -> Outcome:
        b = self.budget
        calls = spent = 0
        steps: list = []

        def tally(p: ContextPack) -> ContextPack:
            nonlocal calls, spent
            calls += 1
            spent += p.tokens
            return p

        keep = tuple(dict.fromkeys(t for t in (*must_include, *hint_tables) if self.scope_tables is None or t in self.scope_tables))
        pack = tally(self.provider.retrieve(ContextRequest(question, must_include=keep)))
        steps.append({"step": "initial", "tables": len(pack.tables), "sufficient": pack.sufficient, "insufficiency": pack.insufficiency[:3]})

        def stop(reason: str) -> Outcome:
            return Outcome(pack, reason, calls, steps, spent)

        if pack.sufficient and not hint_queries:
            return stop("sufficient")
        # 1. sub-questions (the objective's own clauses, and any the model asked for)
        subs = list(dict.fromkeys([*hint_queries, *(decompose(question, b.max_subqueries) if b.clause_decomposition else [])]))[:b.max_subqueries]
        if subs and len(subs) >= 1 and (not pack.sufficient or hint_queries):
            union = list(keep)
            for q in subs:
                if calls >= b.max_calls - 1 or spent >= b.max_pack_tokens:
                    break
                sp = tally(self.provider.retrieve(ContextRequest(q)))
                anchors = [t for t in sp.tables if sp.roles.get(t) == "anchor"][:2]
                union += [t for t in anchors if t not in union]
                steps.append({"step": "sub-question", "query": q, "anchors": anchors})
            if set(union) - set(pack.tables) and calls < b.max_calls and spent < b.max_pack_tokens:
                before = set(pack.tables)
                pack = tally(self.provider.retrieve(ContextRequest(question, must_include=tuple(union))))
                steps.append({"step": "merge", "added": sorted(set(pack.tables) - before), "sufficient": pack.sufficient})
            if pack.sufficient:
                return stop("sufficient")
        # 2. graph / evidence expansion for the reported insufficiency
        for _ in range(b.max_expansions):
            if pack.sufficient:
                return stop("sufficient")
            if calls >= b.max_calls:
                return stop("max_calls")
            if spent >= b.max_pack_tokens:
                return stop("token_budget")
            before = list(pack.tables)
            text = " ".join(pack.insufficiency)
            signal = "unmatched_terms" if "unmatched_terms" in text else "disconnected" if "disconnected" in text else "widen" if "no_match" in text else "auto"
            nxt = tally(self.provider.expand(pack, signal))
            steps.append({"step": "expand", "signal": signal, "added": sorted(set(nxt.tables) - set(before)), "sufficient": nxt.sufficient})
            if nxt.tables == before:
                pack = nxt
                return stop("no_expansion_possible" if "no_expansion_possible" in " ".join(nxt.retrieval.get("steps", [])[-1:]) else "no_progress")
            pack = nxt
        return stop("sufficient" if pack.sufficient else "max_calls")
