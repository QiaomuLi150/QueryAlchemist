"""The interfaces between this harness and the independent evaluator. The harness never sees a private case, reference or score: it receives cases through `CaseInput`, asks a
`UserSimulator` for the next analyst message and for each approval decision, and hands every publication to a `Scorer`. All three are implemented by the evaluator.

Public metadata only: a case carries an id, a category and a free `meta` dict (for example `{"reuse_applicable": false}`); nothing else about it is known to the harness."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

CATEGORIES = ("extraction", "partial", "exploratory", "relationship", "recurring")


@dataclass
class CaseInput:
    case_id: str
    category: str                           # one of CATEGORIES
    turns: list = field(default_factory=list)   # analyst messages known in advance (a simulator may add more); the first is the opening request
    meta: dict = field(default_factory=dict)    # public metadata only

    def __post_init__(self):
        if self.category not in CATEGORIES:
            raise ValueError(f"unknown category {self.category!r}; expected one of {CATEGORIES}")


class UserSimulator(Protocol):
    def next_message(self, transcript: list, case: CaseInput, turn_idx: int) -> str | None:
        """The analyst's next message given the conversation so far (`transcript`: [{"role","text"}]); None ends the conversation."""

    def on_proposal(self, proposal: dict, case: CaseInput) -> str:
        """`proposal`: {"run_id","kind","sql","advisories","repaired"}. Return "approve", "reject" or "ignore" (leave it pending)."""


class Scorer(Protocol):
    def score(self, case_id: str, arm: str, publication: dict) -> dict:
        """`publication`: {"columns","rows","sql","truncated","report"}. Return at least {"correct": bool | None}."""


@dataclass
class FixedTurns:
    """A simple simulator: sends the case's own turns in order and approves every proposal. For tests and smoke runs; the independent evaluator brings its own."""
    approve: bool = True
    max_turns: int = 12

    def next_message(self, transcript, case, turn_idx):
        return case.turns[turn_idx] if turn_idx < len(case.turns) and turn_idx < self.max_turns else None

    def on_proposal(self, proposal, case):
        return "approve" if self.approve else "reject"
