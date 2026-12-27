"""The modelling workspace: lightweight, versioned consultation state with dependency-aware invalidation.

    objective -> recommendations
    objective + plan -> sql (+ approval) -> dataset -> validation -> guidance
    lookup: a side question answered by its own query. It never replaces or invalidates the dataset.

Changing a requirement bumps the version and marks every artifact built on it stale. Stale artifacts stay in `history` for the record but can never
be approved, exported or used for guidance. Approvals live only in memory: a workspace restored from disk has no valid approval or dataset. What was delivered is registered (`deliveries`: identity and size, never the rows),
so the user can ask for it by name or by place after a restart and be told honestly that it has to be rebuilt and approved again.
"""
from __future__ import annotations

import copy
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

ARTIFACTS = ("recommendations", "sql", "dataset", "validation", "guidance", "lookup", "references", "feasibility", "evidence", "assumptions")
DEPENDS = {                       # changed requirement -> artifacts that become stale
    "objective": tuple(a for a in ARTIFACTS if a != "evidence"),          # what the data was found to contain does not depend on what the analyst wants
    "plan": ("sql", "dataset", "validation", "guidance", "feasibility"),
    "sql": ("dataset", "validation", "guidance"),
    "access": ARTIFACTS,          # the authorized schema or privileges changed
    "restart": ("sql", "dataset", "validation", "guidance", "lookup", "evidence"),
}


def no_requirements(since: int = 0) -> dict:
    """items; the plan and last message they were checked against; the first message of the current objective; the accepted partial plan;
    and the items as they stood for each earlier plan (for going back)."""
    return {"items": [], "plan": "", "through": -1, "since": since, "accepted": None, "snapshots": {}}


@dataclass
class Workspace:
    workspace_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    version: int = 0
    objective: str = ""
    options: list = field(default_factory=list)          # grounded recommendations currently offered
    selected: int | None = None                          # index into options
    plan: dict | None = None                             # the extraction plan (requirements the user can confirm)
    plan_confirmed: bool = False
    decisions: list = field(default_factory=list)        # [{version, ts, who, what}]
    messages: list = field(default_factory=list)         # [{role, text}]
    artifacts: dict = field(default_factory=dict)        # name -> {version, status: current|stale, reason, data}
    history: list = field(default_factory=list)          # superseded artifacts and plans
    answers: list = field(default_factory=list)          # questions answered by a query: scope, SQL, result, dataset version
    requirements: dict = field(default_factory=lambda: no_requirements())      # what the user required (requirements.py)
    deliveries: list = field(default_factory=list)       # every dataset the user received (extracted under an approval): id, plan, approval digest, size. Never the rows.
    draft: dict | None = None                            # M24: a proposed plan that failed its checks, kept for the analyst to edit: {plan, problems, version}
    # M24-Q-R1: the authorization context everything in this workspace was produced under: {principal, role, access} (service.Consultation._authorize).
    # A workspace is only ever used under the binding it carries; under any other one the consultation starts a fresh workspace instead.
    binding: dict | None = None
    typed: list = field(default_factory=list)            # M24-Q-R1: indices of the messages whose text (or `said` part) the user typed (not composed by the application)

    def decide(self, who: str, what: str):
        self.decisions.append({"version": self.version, "ts": round(time.time(), 1), "who": who, "what": what})

    def say(self, role: str, text: str, kind: str = ""):
        """Every message is written by code. kind labels what it is when it is not a computed finding or a requirement: proposal, hypothesis, limitation or question."""
        self.messages.append({"role": role, "text": text, **({"kind": kind} if kind else {})})

    # ------------------------------------------------------------------ artifacts
    def put(self, name: str, data):
        assert name in ARTIFACTS
        self.artifacts[name] = {"version": self.version, "status": "current", "reason": "", "data": data}

    def get(self, name: str):
        a = self.artifacts.get(name)
        return a["data"] if a and a["status"] == "current" else None

    def invalidate(self, cause: str, reason: str) -> list[str]:
        """Mark everything downstream of `cause` stale. Returns the names that were current before."""
        hit = []
        for name in DEPENDS[cause]:
            a = self.artifacts.get(name)
            if a and a["status"] == "current":
                a["status"], a["reason"] = "stale", reason
                hit.append(name)
        return hit

    # ------------------------------------------------------------------ requirement changes
    def set_objective(self, text: str) -> list[str]:
        if text.strip() == self.objective:
            return []
        self.version += 1
        hit = []
        if self.objective:
            hit = self.invalidate("objective", "the objective changed")
            if self.plan:
                self.history.append({"version": self.version - 1, "plan": self.plan})
            self.plan, self.plan_confirmed, self.options, self.selected = None, False, [], None
        self.objective = text.strip()
        self.decide("user", f"objective: {self.objective[:200]}")
        return hit

    def set_plan(self, plan: dict, why: str) -> list[str]:
        if self.plan is not None and _core(plan) == _core(self.plan):
            return []
        self.version += 1
        if self.plan is not None:
            self.history.append({"version": self.version - 1, "plan": copy.deepcopy(self.plan)})
        hit = self.invalidate("plan", "the extraction plan changed")
        self.plan, self.plan_confirmed = plan, False
        self.decide("consultant", why[:300])
        return hit

    # ------------------------------------------------------------------ persistence
    def save(self, directory: str | Path) -> Path:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        d = asdict(self)
        for name, a in d["artifacts"].items():                  # rows are never written to disk
            if name == "lookup" and (a.get("data") or {}).get("result"):
                a["data"] = {**a["data"], "result": None}
            if name == "dataset" and a.get("data"):
                a["data"] = {k: v for k, v in a["data"].items() if k not in ("rows",)}
        d["answers"] = [{k: v for k, v in a.items() if k != "rows"} for a in d["answers"]]
        p = directory / f"{self.workspace_id}.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, default=str, indent=1))
        tmp.replace(p)
        return p

    def pristine(self) -> bool:
        """Nothing has been produced in it yet: it can be bound to any authorization context."""
        return not (self.version or self.messages or self.artifacts or self.history or self.deliveries or self.options or self.plan or self.answers
                    or getattr(self, "draft", None) or self.objective or self.decisions)          # (no draft before M24 B3: the same method serves every variant)

    @classmethod
    def restore(cls, path: str | Path) -> "Workspace":
        """Requirements and decisions survive a restart; approvals, SQL runs and datasets do not. The binding is kept: a consultation opens the
        restored workspace only under that same binding (M24-Q-R1)."""
        d = json.loads(Path(path).read_text())
        ws = cls(**d)
        ws.invalidate("restart", "the application restarted; approvals are not persisted, generate and approve the SQL again")
        ws.plan_confirmed = False
        return ws


def _core(plan: dict) -> str:
    return json.dumps({k: v for k, v in plan.items() if k not in ("title", "population_count", "coverage", "unit_grain")}, sort_keys=True)
