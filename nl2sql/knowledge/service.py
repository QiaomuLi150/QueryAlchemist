"""Experience RAG for the consultation: retrieval of REFERENCES (recipes, playbooks, computation patterns) and executable reuse, behind two independent switches.

  references  retrieve a few entries relevant to the objective and the conversation state, render them compactly, and propose schema expansions (tables a recipe relies on);
  executable  offer an independently verified template for a question that matches it exactly or with typed parameters only (reuse.py).

Neither is an authority for the database. A reference only reaches a model after it is grounded against the current catalogue and the principal's scope; an expansion candidate is accepted
only when its table exists for this principal, one of the columns the recipe relies on is permitted, and the declared PK/FK graph connects it to the tables already selected. Everything else is
recorded as rejected, with the reason."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .repository import KnowledgeRepository, grounded
from .reuse import ExecutableReuse, ReuseDecision

# ---------------------------------------------------------------------------------------------------------------- reference selection policy
# Terms that say nothing about WHICH recipe, playbook or pattern applies: function words and the filler of a modelling request. In the frozen candidate (7249200) they were matched like any
# other term and, in a 192-entry repository, a few of them (across, analyze, predict) are rare enough to carry an irrelevant playbook over its floor (independent evaluation E6-B: 5 of 6
# requests outside the pack's topics received one). Terms that name a consultation cue (compare, feature, target, grain, ...) are NOT in this list.
FUNCTION_WORDS = frozenset(
    "a an the of and or to in for on by with without is are was were be been being as at this that these those from into onto their its our my your his her we i you me us it they them there here "
    "can could would should will shall may might must do does did have has had not no yes so if but than then also both other such only about between among over under per each every all any "
    "some many much more most how what which who whom when where why while using use used across via".split())
REQUEST_FILLER = frozenset(
    "want wants need needs like please help helps let lets get give make build create develop prepare produce analyze analyse analysis analyzing analysing predict predicts predicting "
    "prediction predictions look tell show know think would".split())
GENERIC_TERMS = FUNCTION_WORDS | REQUEST_FILLER


@dataclass(frozen=True)
class ReferencePolicy:
    """When an entry of each kind is offered. An entry is offered only when its BM25 score reaches the kind's floor AND at least `min_terms` distinct (non-generic) query terms matched it;
    a recipe must also beat the next recipe by `recipe_margin` (with no clear winner the request is about something the recipes do not cover). `ignore_terms` are dropped from the query."""
    min_score: tuple = (("recipe", 18.0), ("playbook", 4.0), ("pattern", 12.0))
    recipe_margin: float = 1.4
    min_terms: tuple = (("recipe", 1), ("playbook", 1), ("pattern", 1))
    ignore_terms: frozenset = frozenset()
    ignore_kinds: tuple = ()              # the kinds whose query drops `ignore_terms` (a pattern's question forms DO rely on function words: "What is the average ...")
    name: str = "frozen_7249200"

    def floor(self, kind: str) -> float:
        return dict(self.min_score)[kind]

    def terms(self, kind: str) -> int:
        return dict(self.min_terms)[kind]

    def ignore_for(self, kind: str) -> frozenset:
        return self.ignore_terms if kind in self.ignore_kinds else frozenset()


FROZEN_7249200 = ReferencePolicy()          # the behaviour of the independently evaluated candidate: kept for reproduction and comparison, no longer the default
# The release-correction policy, selected on exposed development material (docs/evidence/RELEASE_CORRECTION.md, evaluation/tools/reference_selection_eval.py):
#   recipes and playbooks drop function words from the query; playbook floor 4 -> 10 (the highest off-domain control scored 7.95 once function words are dropped); pattern floor 12 -> 18
#   (the highest control scored 16.85; held-out precision .951 -> .969); the recipe floor 18 and margin 1.4 are kept (no floor/margin in the grid beat them without a disproportionate rise
#   of uncovered-topic offers). Selected before, and not tuned on, the independent confirmation cases.
POLICY = ReferencePolicy(min_score=(("recipe", 18.0), ("playbook", 10.0), ("pattern", 18.0)), recipe_margin=1.4, ignore_terms=FUNCTION_WORDS, ignore_kinds=("recipe", "playbook"), name="release_correction_v1")
MIN_SCORE = dict(POLICY.min_score)
RECIPE_MARGIN = POLICY.recipe_margin
LIMITS = {"playbook": 1, "recipe": 1, "pattern": 1}


def search_references(repo, query: str, policy: ReferencePolicy, kinds: tuple = ("recipe", "playbook", "pattern")) -> list:
    """Ranked hits of the requested kinds for a query under a policy (the query drops the policy's ignored terms for the kinds that ignore them)."""
    groups: dict = {}
    for k in kinds:
        groups.setdefault(policy.ignore_for(k), []).append(k)
    found = []
    for ig, ks in groups.items():
        found += repo.search(query, k=24, kinds=tuple(ks), min_score=min(dict(policy.min_score).values()), ignore_terms=ig)
    found.sort(key=lambda h: (-h.score, h.entry["id"]))
    return found


def choose(found: list, policy: ReferencePolicy, max_refs: int = 3) -> tuple[list, dict]:
    """Apply the policy to the ranked hits: which entries are offered, and why others are not. Pure (no catalogue, no scope): grounding happens afterwards."""
    trace: dict = {}
    recipes = [h for h in found if h.entry["kind"] == "recipe" and h.n_matched >= policy.terms("recipe")]       # every competing recipe counts for the margin, whatever its score
    clear = not recipes or len(recipes) == 1 or recipes[0].score >= policy.recipe_margin * recipes[1].score
    if recipes and not clear:
        trace["recipe_withheld"] = f"no clear winner among recipes ({recipes[0].entry['id']} {recipes[0].score} vs {recipes[1].entry['id']} {recipes[1].score})"
    cand = []
    for h in found:
        k = h.entry["kind"]
        if h.score < policy.floor(k):
            continue
        if h.n_matched < policy.terms(k):
            trace.setdefault("too_few_terms", []).append({"id": h.entry["id"], "score": h.score, "terms": h.n_matched})
            continue
        if k == "recipe" and not clear:
            continue
        cand.append(h)
    taken: dict = {}
    chosen = []
    for h in cand:
        kind = h.entry["kind"]
        if taken.get(kind, 0) >= LIMITS.get(kind, 1) or len(chosen) >= max_refs:
            continue
        taken[kind] = taken.get(kind, 0) + 1
        chosen.append(h)
    return chosen, trace


@dataclass
class KnowledgeConfig:
    references: bool = False      # experience-reference retrieval (and the schema expansion it proposes): OPT-IN. Measured selection quality is documented, but no analytical benefit has been shown
    executable: bool = True       # executable template reuse (default on: independently verified, exact or typed-parameter matches only)
    max_refs: int = 3
    ref_token_budget: int = 900
    policy: ReferencePolicy = field(default_factory=lambda: POLICY)


@dataclass
class RefPack:
    hits: list = field(default_factory=list)
    text: str = ""
    tables: list = field(default_factory=list)        # tables the rendered text names (all grounded)
    tokens: int = 0
    trace: dict = field(default_factory=dict)

    @property
    def ids(self) -> list:
        return [h.entry["id"] for h in self.hits]


class KnowledgeService:
    def __init__(self, repo: KnowledgeRepository, config: KnowledgeConfig | None = None):
        self.repo = repo
        self.config = config or KnowledgeConfig()
        self.reuse = ExecutableReuse(repo)

    # ------------------------------------------------------------------ references
    def retrieve(self, query: str, scope, graph, counter, *, kinds: tuple | None = None) -> RefPack:
        pack = RefPack(trace={"enabled": self.config.references, "query_tokens": len(query.split())})
        if not self.config.references:
            return pack
        pol = self.config.policy
        found = search_references(self.repo, query, pol, kinds or ("recipe", "playbook", "pattern"))
        chosen, extra = choose(found, pol, self.config.max_refs)
        pack.trace.update(extra)
        pack.trace["policy"] = pol.name
        pieces, named, used = [], [], 0
        for h in chosen:
            g = grounded(h.entry, scope, graph)
            text = render(h.entry, g)
            leaked = [t for t in re.findall(r"[a-z_]+\.[a-z_]+", text) if t in scope.known_ids and t not in scope.columns]
            if leaked:                                                       # defence in depth: an entry that would name something this principal cannot see is withheld whole
                pack.trace.setdefault("withheld", []).append({"id": h.entry["id"], "names_unavailable": leaked[:3]})
                continue
            n = counter(text)
            if used + n > self.config.ref_token_budget:
                pack.trace.setdefault("dropped_for_budget", []).append(h.entry["id"])
                continue
            used += n
            pieces.append(text)
            named += g["tables"]
            pack.hits.append(h)
            pack.trace.setdefault("grounding", {})[h.entry["id"]] = {"score": h.score, "unavailable_tables": g["unavailable_tables"], "tables": g["tables"]}
        pack.text = "\n".join(pieces)
        pack.tables = list(dict.fromkeys(named))
        pack.tokens = used
        pack.trace["retrieved"] = [{"id": h.entry["id"], "score": h.score, "kind": h.entry["kind"], "matched": list(h.matched)} for h in pack.hits]
        return pack

    def expansion(self, refs: RefPack, scope, graph, current_tables: list, anchors: list) -> dict:
        """Tables the retrieved recipes rely on that the schema context does not yet hold. Accepted only when authorised, relevant by a permitted column, and connected by declared keys."""
        accepted, rejected = [], []
        have = set(current_tables)
        seen: set = set()
        for h in refs.hits:
            if h.entry["kind"] != "recipe":
                continue
            g = grounded(h.entry, scope, graph)
            for t in h.entry["evidence"]["tables"]:
                if t in have or t in seen:
                    continue
                seen.add(t)
                if t in g["unavailable_tables"] or t not in scope.columns:
                    rejected.append({"table": t, "entry": h.entry["id"], "reason": "not in your authorised catalogue"})
                    continue
                if not g["columns"].get(t):
                    rejected.append({"table": t, "entry": h.entry["id"], "reason": "none of the columns the recipe relies on is available to you"})
                    continue
                base = [x for x in (anchors or current_tables) if x in scope.columns][:4]
                conn = graph.connect(base + [t]) if base else {"unconnected": []}
                if base and conn["unconnected"]:
                    rejected.append({"table": t, "entry": h.entry["id"], "reason": "no declared key path connects it to the tables already selected"})
                    continue
                accepted.append({"table": t, "entry": h.entry["id"], "path": [(p.as_dict()["tables"] if hasattr(p, "as_dict") else p) for p in conn.get("paths", [])][:2]})
        return {"accepted": accepted, "rejected": rejected}

    # ------------------------------------------------------------------ executable reuse
    def executable(self, question: str, c) -> ReuseDecision | None:
        if not self.config.executable:
            return None
        return self.reuse.match(question, scope=c.service.scope, meta=c.meta, docs=c.docs, samples=getattr(c.service, "samples", {}))


def render(e: dict, g: dict) -> str:
    """A compact, model-facing rendering of one entry. Only grounded tables are named."""
    b = e.get("body") or {}
    k = e["kind"]
    if k == "recipe":
        ap = "; ".join(f"{a['method']} ({a['rationale']})" for a in b.get("approaches", [])[:3])
        def visible(ref: str) -> bool:
            t, _, c = ref.rpartition(".")
            return c in (g["columns"].get(t) or [])
        fams = "; ".join(f"{name}: {', '.join([x for x in v if visible(x)][:3])}" for name, v in (b.get("candidate_feature_families") or {}).items() if any(visible(x) for x in v))
        cols = {t: c for t, c in g["columns"].items()}
        ev = "; ".join(f"{t}({', '.join(c[:4])})" for t, c in cols.items())
        rel = "; ".join(f"{r['from']}->{r['to']}" for r in g["relationships"][:4])
        return (f"REFERENCE recipe '{e['title']}' (not authority for the database; verify against the CONTEXT)\n"
                f"  usually needs: {ev or 'tables not available to you'}\n  declared keys: {rel or 'none among the available tables'}\n"
                f"  approaches: {ap or 'n/a'}\n  feature families the schema can express: {fams or 'n/a'}\n  risks: {' | '.join(b.get('risks', [])[:3]) or 'n/a'}\n"
                f"  do not: {' | '.join(e['exclusions'][:3])}")
    if k == "playbook":
        keys = [("ask the user about", "ask_the_user_about"), ("work out yourself", "work_out_without_asking"), ("clarify when", "clarify_when"), ("investigate the schema when", "investigate_the_schema_when"),
                ("good endings", "good_endings"), ("next steps", "next_steps"), ("never", "never"), ("sql", "sql"), ("rule", "rule")]
        lines = []
        for label, key in keys:
            v = b.get(key)
            if v:
                lines.append(f"  {label}: " + (v if isinstance(v, str) else " | ".join(str(x) for x in v[:4])))
        return f"REFERENCE playbook '{e['title']}'\n" + "\n".join(lines)
    if k == "pattern":
        return (f"REFERENCE computation pattern '{e['title']}' (a shape, not executable): {b.get('skeleton', '')}\n  invariants: " + " ".join(b.get("invariants", [])[:4]))
    return e["title"]
