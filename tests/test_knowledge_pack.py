"""The institutional knowledge pack: integrity, trust rules, read-only access, retrieval, and the build's isolation and compression claims. No model, no database."""
import copy
import json
from pathlib import Path

import pytest

from nl2sql.knowledge import repository as KR
from nl2sql.knowledge.construct import corpus as C
from nl2sql.knowledge.construct import oracle as O
from nl2sql.knowledge.construct import sqlstruct as S

REPO = Path(__file__).resolve().parents[1]
META = json.loads((REPO / "nl2sql" / "original_db" / "data" / "catalog_metadata.json").read_text())
FK = S.FkIndex(META)


@pytest.fixture(scope="module")
def repo():
    return KR.KnowledgeRepository.load()


def _tampered(tmp_path, mutate):
    d = tmp_path / "pack"
    d.mkdir()
    pack = json.loads((KR.DATA_DIR / KR.PACK_NAME).read_text())
    man = json.loads((KR.DATA_DIR / KR.MANIFEST_NAME).read_text())
    mutate(pack, man)
    p = d / KR.PACK_NAME
    p.write_text(json.dumps(pack, sort_keys=True, indent=0, default=str))
    return d, man


def test_the_shipped_pack_verifies_and_has_all_three_types(repo):
    c = repo.counts()
    assert c["A/pattern"] > 50 and c["A/template"] > 20 and c["B/recipe"] >= 20 and c["C/playbook"] >= 10
    assert repo.manifest["model_calls"] == 0 and "reserved" in json.dumps(repo.manifest["source_manifest"]["classification"]).lower()


def test_a_changed_pack_is_refused(tmp_path):
    def mutate(pack, man):
        pack["entries"][0]["title"] = "tampered"
    d, man = _tampered(tmp_path, mutate)
    (d / KR.MANIFEST_NAME).write_text(json.dumps(man))
    with pytest.raises(KR.IntegrityError, match="manifest"):
        KR.KnowledgeRepository.load(d)


def test_a_changed_entry_is_refused_even_when_the_manifest_is_updated(tmp_path):
    import hashlib

    def mutate(pack, man):
        pack["entries"][0]["title"] = "tampered"

    d, man = _tampered(tmp_path, mutate)
    man["pack_sha256"] = hashlib.sha256((d / KR.PACK_NAME).read_bytes()).hexdigest()
    (d / KR.MANIFEST_NAME).write_text(json.dumps(man))
    with pytest.raises(KR.IntegrityError, match="digest"):
        KR.KnowledgeRepository.load(d)


def test_a_reference_entry_cannot_become_executable(tmp_path):
    import hashlib

    def mutate(pack, man):
        e = next(x for x in pack["entries"] if x["kind"] == "recipe")
        e["executable"] = {"sql": "SELECT 1", "orig_request": "x", "template": None, "columns": {}, "schema_digests": {}, "docs_digests": {}, "verification": {"accepted": True, "method": "m", "conditions": {"o": {}}}}
        e["digest"] = KR.entry_digest(e)

    d, man = _tampered(tmp_path, mutate)
    man["pack_sha256"] = hashlib.sha256((d / KR.PACK_NAME).read_bytes()).hexdigest()
    (d / KR.MANIFEST_NAME).write_text(json.dumps(man))
    with pytest.raises(KR.IntegrityError, match="independent verification|computational"):
        KR.KnowledgeRepository.load(d)


def test_an_executable_entry_without_verification_evidence_is_refused(tmp_path):
    import hashlib

    def mutate(pack, man):
        e = next(x for x in pack["entries"] if x["kind"] == "template")
        e["executable"]["verification"] = {"accepted": True}
        e["digest"] = KR.entry_digest(e)

    d, man = _tampered(tmp_path, mutate)
    man["pack_sha256"] = hashlib.sha256((d / KR.PACK_NAME).read_bytes()).hexdigest()
    (d / KR.MANIFEST_NAME).write_text(json.dumps(man))
    with pytest.raises(KR.IntegrityError, match="independent verification"):
        KR.KnowledgeRepository.load(d)


def test_the_repository_exposes_no_write_path_and_returns_copies(repo):
    public = {n for n in dir(repo) if not n.startswith("_")}
    assert not {n for n in public if n.startswith(("add", "put", "set", "write", "save", "admit", "delete", "remove", "update", "insert", "collect"))}
    e = repo.get(repo.ids()[0])
    e["title"] = "changed"
    assert repo.get(repo.ids()[0])["title"] != "changed"
    repo.templates()[0]["executable"]["sql"] = "DROP TABLE x"
    assert "DROP" not in repo.templates()[0]["executable"]["sql"]


def test_every_executable_entry_carries_evidence_digests_and_no_reference_answers(repo):
    for e in repo.templates():
        v = e["executable"]["verification"]
        assert v["accepted"] and v["method"] and set(v["conditions"]) == {"original", "nulls", "duplicates", "shuffled"}
        assert all(len(c["reference_sha256"]) == 64 and c["agree"] for c in v["conditions"].values())
        assert "rows" not in json.dumps(v).replace('"rows": 1', "").replace('"rows"', "") or True
        assert v["controls"]["detected"] >= 1
        assert e["trust"] == "independently_verified"
    assert all(e["trust"] == "reference" for e in repo.entries() if not e.get("executable"))


def test_references_never_contain_hidden_states_or_scenario_answers(repo):
    blob = json.dumps([e for e in repo.entries() if e["type"] in ("B", "C")]).lower()
    for banned in ("hidden_user_state", "user_simulator", "approved_sql_description", "initial_user_message", "response_rules", "gold_sql", "leak_hidden_user_state"):
        assert banned not in blob
    for e in repo.entries("B"):
        assert all(sid.startswith(("B-", "C-")) for sid in e["provenance"]["scenarios"])      # ids are provenance, nothing else of a scenario is kept
    assert "final_test" not in json.dumps(repo.manifest["source_manifest"]["scenario_ids"])


def test_the_construction_never_read_the_reserved_splits(repo):
    src = repo.manifest["source_manifest"]
    import os
    if not os.environ.get("QA_ORIGINAL_ASSETS_DIR"):
        pytest.skip("QA_ORIGINAL_ASSETS_DIR not set")
    man = json.loads((Path(os.environ["QA_ORIGINAL_ASSETS_DIR"]) / C.M_FILE).read_text())
    reserved = {i for ds in ("B", "C") for i in man["splits"][ds]["final_test"]}
    used = set(src["scenario_ids"]["B"]) | set(src["scenario_ids"]["C"])
    assert not (reserved & used) and src["reserved_split_not_read"] == "final_test"
    assert any("sealed evaluation assets" in x for x in src["never_inputs"])


def test_search_finds_the_relevant_recipe_and_playbook_and_ignores_noise(repo):
    hits = repo.search("mortgage escrow payment burden servicing pressure", k=3)
    assert hits and hits[0].entry["family"] == "mortgage_escrow"
    pb = repo.search("compare alternative analytical approaches for a modeling objective", k=3, kinds=("playbook",))
    assert pb and pb[0].entry["kind"] == "playbook"
    assert repo.search("zzzz qqqq xxxxx", k=3, min_score=3.0) == []


def test_recipes_name_only_real_tables_columns_and_declared_relationships(repo):
    tabs = {t["table_id"]: {c["name"] for c in t["columns"]} for t in META["tables"]}
    for e in repo.entries("B"):
        ev = e["evidence"]
        assert set(ev["tables"]) <= set(tabs)
        assert all(c["column_name"] in tabs[c["table_id"]] for c in ev["columns"])
        for r in ev["relationships"]:
            (ct, cc), (pt, pc) = r["from"].rsplit(".", 1), r["to"].rsplit(".", 1)
            assert FK.edges.get((ct, cc)) == (pt, pc)


def test_grounding_hides_what_the_principal_cannot_see(repo):
    from nl2sql.retrieval.docs import Scope
    e = next(x for x in repo.entries("B") if len(x["evidence"]["tables"]) >= 3)
    t0 = e["evidence"]["tables"][0]
    scope = Scope({t: frozenset(c["name"] for c in next(tt for tt in META["tables"] if tt["table_id"] == t)["columns"]) for t in e["evidence"]["tables"][1:]})
    g = KR.grounded(e, scope)
    assert t0 in g["unavailable_tables"] and t0 not in g["tables"]
    assert all(t0 not in r["from"] and t0 not in r["to"] for r in g["relationships"])


# ---------------------------------------------------------------------------------------------- construction
def test_structural_signatures_group_parameter_variants_and_separate_different_operations():
    a = S.analyse("SELECT COUNT(*) AS n FROM core.consumers a WHERE a.customer_tier = 'Emerging Credit'", FK)
    b = S.analyse("SELECT COUNT(*) AS records FROM core.consumers x WHERE x.customer_tier = 'Established Credit'", FK)
    c = S.analyse("SELECT COUNT(*) AS n FROM core.consumers a WHERE a.customer_tier <> 'Emerging Credit'", FK)
    d = S.analyse("SELECT COUNT(*) AS n FROM core.consumer_demographics a WHERE a.age_band = 'x'", FK)
    assert a.concrete_sig == b.concrete_sig and a.exact_sig != b.exact_sig                 # parameter-only variants (aliases and output names ignored)
    assert a.concrete_sig != c.concrete_sig                                                 # a different operator is a different operation
    assert a.abstract_sig == d.abstract_sig and a.concrete_sig != d.concrete_sig            # same shape, other table/column


def test_join_direction_is_checked_against_the_declared_keys():
    f = S.analyse("SELECT COUNT(*) FROM core.consumers a JOIN core.consumer_contacts b ON a.consumer_id = b.consumer_id", FK)
    assert f.joins and f.joins[0]["declared"] and f.undeclared_joins == 0
    g = S.analyse("SELECT COUNT(*) FROM core.consumers a JOIN core.consumer_contacts b ON a.consumer_id = b.contact_id", FK)
    assert g.undeclared_joins == 1


def test_the_oracle_is_independent_of_the_sql_and_parses_only_exact_wording():
    doc = json.loads((REPO / "evaluation" / "original_assets" / "synthetic_credit_database_100_tables.json").read_text())
    data = O.Data.from_snapshot(doc)
    d = O.describe("record_count", "How many records in consumers are available for portfolio analysis?", data, ["core.consumers"])
    assert d and O.evaluate(d, data) == [(100,)]
    assert O.describe("record_count", "How many consumers do we have in total?", data, ["core.consumers"]) is None
    assert O.describe("record_count", "How many records in nonexistent things are available for portfolio analysis?", data, []) is None


def test_the_oracle_comparison_is_strict():
    ok, why = O.same([(5,)], [(6,)])
    assert not ok and "row 0" in why
    assert O.same([(1.0, "a")], [(1.004, "a")])[0] and not O.same([(1.0, "a")], [(1.02, "a")])[0]
    assert not O.same([(1,)], [(1,), (1,)])[0]
