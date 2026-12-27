import json

import pytest

from evaluation.supplementary import reuse as U
from evaluation.supplementary.doubles import Script

from .conftest import need_pg

pytestmark = need_pg


@pytest.fixture(scope="module")
def world(db):
    from nl2sql.knowledge.construct import oracle as O
    from nl2sql.knowledge.repository import KnowledgeRepository
    from nl2sql.original_db import identity as ID
    from nl2sql.qa.engine import Engine, introspect, sample_values
    repo = KnowledgeRepository.load()
    data = O.Data.from_snapshot(json.loads(ID.SNAPSHOT.read_text()))
    tables = introspect(db.reader_dsn)
    samples = sample_values(db.reader_dsn, tables)
    eng = Engine(db.reader_dsn, Script(), "R1", registry={"R1": lambda *a, **k: None})
    pools = U.build_pools(repo, data, samples, ["How many applications were received last year?", "List the ten largest balances."])
    return repo, data, eng, pools, U.ReuseProbe(eng, repo)


def test_every_kind_has_the_outcome_the_policy_gives_it(world):
    repo, data, eng, pools, probe = world
    reqs = [r for v in pools.values() for r in v]
    s = U.replay(probe, reqs)["summary"]
    assert s["false_reuse"] == 0 and s["recall_on_eligible"] == 1.0 and s["match_precision"] == 1.0 and s["wrong_entry"] == 0 and s["level_mismatch"] == 0
    assert s["by_kind"]["paraphrase"]["hits"] == 0 and s["by_kind"]["near_miss"]["hits"] == 0 and s["by_kind"]["exact"]["hits"] == 66


def test_whitespace_is_normalised_but_a_paraphrase_is_not_matched(world):
    _, _, _, pools, probe = world
    assert all(probe.match(r.text).level == "L1" for r in pools["whitespace"][:10])
    assert all(not probe.match(r.text).hit for r in pools["paraphrase"][:30])


def test_the_domain_is_type_sign_and_magnitude_ceiling_not_the_data_range(world):
    """Found while building the controls: a type-valid value beyond the data's range is accepted by policy, so it is an eligible kind, not a false reuse."""
    _, _, _, pools, probe = world
    assert pools["out_of_range"] and all(probe.match(r.text).level == "L2" for r in pools["out_of_range"])
    assert pools["invalid_domain"] and all(not probe.match(r.text).hit for r in pools["invalid_domain"])


def test_changed_authorisation_schema_or_documentation_refuses_and_a_fresh_session_still_matches(world):
    _, _, _, pools, probe = world
    out = U.environment_controls(probe, pools["exact"], limit=8)
    n = out["baseline_hits"]
    assert n == 8 and out["authorisation"] == out["schema_version"] == out["documentation_version"] == out["fresh_session"] == f"{n}/{n}"


def test_reused_statements_equal_the_construction_oracle(world, db):
    repo, data, eng, pools, probe = world
    from evaluation.supplementary.replay import Replayer
    rows = U.replay(probe, pools["exact"][:25] + pools["numeric"][:10] + pools["categorical"][:10])["rows"]
    c = U.conditional_correctness(Replayer(eng), rows, data, repo, 40)
    assert c["oracle_checked"] > 0 and c["result_matches_oracle"] == c["oracle_checked"] and c["mismatches"] == []


def test_workload_mixtures_have_the_stated_eligible_share_and_are_reproducible(world):
    _, _, _, pools, probe = world
    for mix in U.MIXES:
        wl = U.build_workload(pools, mix, 200, seed=3)
        assert len(wl) == 200 and sum(1 for r in wl if r.expect != "miss") == round(mix * 200)
        assert [r.rid for r in wl] == [r.rid for r in U.build_workload(pools, mix, 200, seed=3)]
    assert [r.rid for r in U.build_workload(pools, .5, 50, seed=1)] != [r.rid for r in U.build_workload(pools, .5, 50, seed=2)]
    assert U.replay(probe, U.build_workload(pools, 0.0, 100))["summary"]["hits"] == 0


def test_the_hit_path_makes_one_model_call_and_the_cold_path_two(world, fresh):
    repo, _, _, _, _ = world
    env, s = fresh()
    tpl = sorted(repo.templates(), key=lambda t: t["id"])[3]
    out = U.path_costs(env, s, tpl, repeats=2)
    assert out["reuse_hit_A4"]["n"] == 2 and out["reuse_hit_A4"]["model_calls"] == 1 and out["cold_A3"]["model_calls"] == 2 and out["calls_avoided"] == 1
    assert out["reuse_hit_A4"]["same_statement"] and out["cold_A3"]["same_statement"] and out["reuse_hit_A4"]["published"]


def test_projection_arithmetic():
    hit, miss = U.Cost(1, 100, 10, 10.0), U.Cost(2, 300, 40, 25.0)
    p = U.project(0.5, 0.8, hit, miss, match_s=0.001)
    share = 0.4
    assert p["reuse_share"] == share and p["expected"]["calls"] == pytest.approx(share * 1 + (1 - share) * 2, abs=1e-3)
    assert p["saving"]["calls"] == pytest.approx(2 - (share * 1 + (1 - share) * 2), abs=1e-3)
    assert U.project(0.0, 1.0, hit, miss)["saving"]["calls"] == 0 and "projection" in p["kind"]


def test_recorded_costs_are_used_only_under_an_identical_configuration():
    rec = U.recorded_confirmation_costs("pack-a", "defaults-a")["hit"]
    assert rec.compatible({"pack_sha256": "pack-a", "model": "edumas-qwen38-bf16 (Qwen3.8-27B BF16)", "defaults_digest": "defaults-a"}) == (True, [])
    ok, why = rec.compatible({"pack_sha256": "pack-b", "model": "other", "defaults_digest": "defaults-a"})
    assert not ok and set(why) == {"pack_sha256", "model"}


def test_live_receipts_are_merged_into_cost_per_hit_and_per_miss():
    def rec(cid, calls, reuse):
        return {"case_id": cid, "turns": [{"knowledge": {"reuse": {"level": "L1"} if reuse else {}}}], "totals": {"requests": calls, "prompt_tokens": 100 * calls, "completion_tokens": 10 * calls},
                "timing": {"wall_s": 10.0 * calls, "model_s": 9.0 * calls}}
    a3 = [rec("h1", 2, False), rec("m1", 2, False)]
    a4 = [rec("h1", 1, True), rec("m1", 2, False)]
    m = U.merge_live(a3, a4)
    assert m["hits"] == 1 and m["misses"] == 1 and m["per_hit"]["calls"] == 1 and m["per_miss"]["calls"] == 2 and m["matched_saving_on_hit_cases"]["calls"] == 1
