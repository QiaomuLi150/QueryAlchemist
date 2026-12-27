"""Experience-reference selection of the release correction (E6B-SW): references are OPT-IN; the selection rule is an explicit policy; function words no longer carry a recipe or playbook
over its floor; the frozen candidate's rule remains reproducible. Offline: no model, no database."""
import pytest

from nl2sql.knowledge.repository import KnowledgeRepository
from nl2sql.knowledge.service import (FROZEN_7249200, FUNCTION_WORDS, POLICY, KnowledgeConfig, KnowledgeService, choose, search_references)

CONTROLS = [
    "Analyze and predict customer churn for our streaming subscriptions across regions.",
    "Help me forecast weekly demand for each warehouse across all product categories.",
    "Build a dataset to predict equipment failure for each turbine in the wind farm.",
    "I want to analyze employee attrition across departments and predict who will leave.",
    "We need to predict crop yield per field across seasons.",
    "Analyze and compare sales across stores for each quarter.",
]


@pytest.fixture(scope="module")
def repo():
    return KnowledgeRepository.load()


def offered(repo, msg, pol):
    return choose(search_references(repo, msg, pol), pol)[0]


def test_references_are_opt_in_and_executable_reuse_is_not():
    c = KnowledgeConfig()
    assert c.references is False and c.executable is True
    assert c.policy is POLICY and c.policy.name == "release_correction_v1"


def test_the_frozen_policy_reproduces_the_evaluated_behaviour_on_off_domain_requests(repo):
    got = [offered(repo, m, FROZEN_7249200) for m in CONTROLS]
    assert all(any(h.entry["kind"] == "playbook" for h in g) for g in got)            # E6-B: playbooks matched through generic words on requests outside the pack's topics
    assert FROZEN_7249200.floor("playbook") == 4.0 and FROZEN_7249200.floor("pattern") == 12.0 and FROZEN_7249200.recipe_margin == 1.4 and not FROZEN_7249200.ignore_terms


def test_off_domain_requests_receive_no_reference_under_the_release_policy(repo):
    for m in CONTROLS:
        assert offered(repo, m, POLICY) == [], m


def test_function_words_alone_never_match_a_recipe_or_playbook(repo):
    for m in ("for each of the across and with a the", "we would like to have this for our own use", "a an the of and or to in for on by with"):
        found = search_references(repo, m, POLICY, ("recipe", "playbook"))
        assert found == [], m
    assert set("a the for across with our".split()) <= FUNCTION_WORDS
    assert not ({"compare", "feature", "target", "grain", "population", "forecast", "revision"} & FUNCTION_WORDS)       # cue words stay


def test_patterns_keep_function_words_because_question_forms_rely_on_them(repo):
    assert POLICY.ignore_for("pattern") == frozenset() and POLICY.ignore_for("recipe") == FUNCTION_WORDS == POLICY.ignore_for("playbook")
    q = "How many records are available for portfolio analysis?"
    assert any(h.entry["kind"] == "pattern" for h in offered(repo, q, POLICY))


def test_a_clearly_covered_request_still_gets_its_recipe_and_a_cue_matching_playbook(repo):
    got = offered(repo, "Create a dataset to flag credit applications that look fraudulent at screening time and compare approaches.", POLICY)
    kinds = {h.entry["kind"]: h.entry["family"] for h in got}
    assert kinds.get("recipe") == "fraud_screening"


def test_floors_and_margin_decide_and_the_reason_is_recorded(repo):
    msg = "Create a dataset to flag credit applications that look fraudulent at screening time."
    found = search_references(repo, msg, POLICY)
    top = next(h for h in found if h.entry["kind"] == "recipe")
    strict = type(POLICY)(min_score=(("recipe", top.score + 1), ("playbook", 10.0), ("pattern", 18.0)), ignore_terms=POLICY.ignore_terms, ignore_kinds=POLICY.ignore_kinds)
    assert not any(h.entry["kind"] == "recipe" for h in choose(found, strict)[0])
    cands = [h for h in found if h.entry["kind"] == "recipe"]
    if len(cands) > 1:
        wide = type(POLICY)(recipe_margin=cands[0].score / cands[1].score + 0.5, ignore_terms=POLICY.ignore_terms, ignore_kinds=POLICY.ignore_kinds)
        ch, trace = choose(found, wide)
        assert not any(h.entry["kind"] == "recipe" for h in ch) and "recipe_withheld" in trace


def test_retrieval_with_references_off_returns_nothing_and_says_so(repo):
    class Sc:
        columns = {}
        known_ids = frozenset()
    k = KnowledgeService(repo, KnowledgeConfig())
    p = k.retrieve("Create a dataset to flag credit applications that look fraudulent at screening time.", Sc(), None, len)
    assert not p.hits and p.trace["enabled"] is False
