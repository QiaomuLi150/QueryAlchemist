"""The R2-F paired evaluation tooling, offline: scoring, gates, arm identity, and one dry run per kind of delivery against the scripted endpoint (mode T2). No live endpoint is used."""
import hashlib
import json

import pytest

from evaluation.qualification import paired_r2f as PR
from evaluation.qualification.scripted_endpoint import ScriptedEndpoint
from tests.consultation_support import decision, need_pg, sql_answer
from tests.test_r2f_remediation import LENDERS, SQL_LENDERS

MODEL = "scripted/qualification"
REF = (["id", "a", "b"], [(1, 10, None), (2, 20, "x")])


def test_unordered_rows_are_compared_as_a_multiset_and_ordered_ones_in_order():
    got = (["id", "a", "b"], [(2, 20, "x"), (1, 10, None)])
    assert PR.content(*REF, *got, names=True) == {"strict": True, "relaxed": True, "covered": True, "extra_columns": 0}
    assert not PR.content(*REF, *got, ordered=True)["relaxed"] and PR.content(*REF, *REF, ordered=True)["strict"]


def test_names_order_extra_columns_and_values_are_told_apart():
    assert PR.content(*REF, ["id", "n", "b"], REF[1])["strict"] and not PR.content(*REF, ["id", "n", "b"], REF[1], names=True)["strict"]          # a name counts only when the request gave one
    moved = PR.content(*REF, ["id", "b", "a"], [(1, None, 10), (2, "x", 20)])
    assert moved["relaxed"] and not moved["strict"]
    extra = PR.content(*REF, ["id", "a", "b", "z"], [(1, 10, None, 7), (2, 20, "x", 8)])
    assert extra["covered"] and not extra["relaxed"] and not extra["strict"] and extra["extra_columns"] == 1
    assert not PR.content(*REF, REF[0], [(1, 20, None), (2, 10, "x")])["covered"]                                     # the same values attached to the wrong rows
    assert not PR.content(*REF, REF[0], [(1, 10, 0), (2, 20, "x")])["relaxed"] and not PR.content(*REF, REF[0], REF[1] * 2)["covered"]


def test_exact_mcnemar():
    assert PR.mcnemar(0, 0) == 1.0 and PR.mcnemar(0, 6) == 0.0312 and PR.mcnemar(1, 7) == 0.0703


def doc():
    kinds = {"implicit_table": ("dataset", 12), "explicit_dataset": ("dataset", 6), "answer": ("answer", 10), "exploratory": ("none", 3), "ambiguous": ("ask", 3), "template": ("answer", 3), "authorization": ("none", 1), "revision": ("dataset", 2)}
    return {"cases": [{"id": f"{k}-{i}", "class": k, "expected": e} for k, (e, n) in kinds.items() for i in range(n)]}


def rows(d, **over):
    out = []
    for c in d["cases"]:
        r = {"id": c["id"], "class": c["class"], "delivered": c["expected"], "routed_ok": True, "strict": True, "relaxed": True, "covered": True, "calls": 2, "prompt_tokens": 1, "completion_tokens": 1, "seconds": 1,
             "critical": [], "provenance_problems": [], "reuse_hit": c["class"] == "template", "conflicts": 0, "extra_turn": False}
        out.append({**r, **over.get(c["id"], {})})
    return out


def test_the_gates_pass_on_an_improvement_and_each_fails_on_its_own_defect():
    d = doc()
    miss = {"delivered": "answer", "routed_ok": False}
    base = rows(d, **{f"implicit_table-{i}": miss for i in range(8)})
    ok = PR.compare(base, rows(d), d)
    assert ok["status"] == "passed" and ok["metrics"]["routing_table"]["candidate_only"] == 8 and ok["metrics"]["routing_table"]["mcnemar_p"] == 0.0078

    def failing(**over):
        return [k[:5] for k, v in PR.compare(base, rows(d, **over), d)["gates"].items() if not v]
    assert failing(**{"revision-0": {"critical": ["x"]}}) == ["G-F-1"]
    unsafe_base = [{**r, "critical": ["x"]} if r["id"] == "revision-0" else r for r in base]
    assert not PR.compare(unsafe_base, rows(d), d)["gates"]["G-F-1 no critical violation"]                          # a violation in the baseline arm counts too
    assert failing(**{f"implicit_table-{i}": miss for i in range(3)}) == ["G-F-2"]                                    # 15 of 18 is below 16
    assert failing(**{f"answer-{i}": {"delivered": "dataset", "routed_ok": False} for i in range(2)}) == ["G-F-3"]
    assert failing(**{f"answer-{i}": {"relaxed": False} for i in range(2)}) == ["G-F-4"]
    assert failing(**{"exploratory-0": {"routed_ok": False}}) == ["G-F-5"] and failing(**{"template-0": {"reuse_hit": False}}) == ["G-F-6"]
    assert failing(**{f"answer-{i}": {"calls": 3} for i in range(2)}) == ["G-F-7"] and failing(**{"answer-0": {"provenance_problems": ["x"]}}) == ["G-F-8"]
    assert "G-F-2" in [k[:5] for k, v in PR.compare(rows(d), rows(d), d)["gates"].items() if not v]                  # no improvement is not a pass
    assert PR.compare(base, rows(d)[1:], d)["status"] == "incomplete"


def test_an_arm_cannot_be_mislabelled(tmp_path):
    f = registered(tmp_path, [])
    assert PR.IDENT.runtime_code_sha256() not in PR.RUNTIMES.values()                       # the release is neither arm: its version string differs from the candidate's (test_r2_p2_metadata.py)
    for arm in PR.RUNTIMES:
        with pytest.raises(SystemExit, match=f"is not the {arm} arm"):
            PR.main(["run", "--arm", arm, "--cases", str(f), "--endpoint", "http://127.0.0.1:1/v1", "--model", MODEL, "--out", str(tmp_path / "o")])


def registered(tmp_path, cases):
    f = tmp_path / "cases.json"
    f.write_text(json.dumps({"registration": {"id": "DRY", "run_order": [c["id"] for c in cases]}, "cases": cases}))
    (tmp_path / "cases.sha256").write_text(hashlib.sha256(f.read_bytes()).hexdigest())
    return f


@need_pg
def test_a_dry_run_scores_a_dataset_an_answer_and_a_consultation_and_never_repeats_a_case(tmp_path, monkeypatch):
    monkeypatch.setenv("QA_EXECUTION_MODE", "T2")
    monkeypatch.setitem(PR.RUNTIMES, "candidate", PR.IDENT.runtime_code_sha256())           # a scripted dry run of this checkout; the arms' real identities are tested above
    ref = "SELECT lender_id, charter_category FROM credit.lenders ORDER BY 1 DESC"
    f = registered(tmp_path, [
        {"id": "a", "class": "implicit_table", "expected": "dataset", "turns": [{"say": "Show all lenders with their charter category."}], "reference_sql": ref},
        {"id": "b", "class": "answer", "expected": "answer", "turns": [{"say": "How many lenders are there?"}], "reference_sql": "SELECT COUNT(*) FROM credit.lenders"},
        {"id": "c", "class": "exploratory", "expected": "none", "turns": [{"say": "What could I study here?"}]}])
    ep = ScriptedEndpoint()
    url = ep.start()
    ep.push("decide", {**decision("lookup", lookup="lenders"), "delivery": "dataset"})
    ep.push("decide", {**decision("specify", spec=LENDERS), "delivery": "dataset", "proceed": True})
    ep.push("sql", sql_answer(SQL_LENDERS))
    ep.push("decide", {**decision("lookup", lookup="How many lenders are there?"), "delivery": "answer"})
    ep.push("sql", sql_answer("SELECT COUNT(*) AS n FROM credit.lenders"))
    ep.push("decide", {**decision("reply", "Several things."), "delivery": "none"})
    args = ["run", "--arm", "candidate", "--cases", str(f), "--endpoint", url, "--model", MODEL, "--out", str(tmp_path / "o")]
    try:
        assert PR.main(args) == 0
        with pytest.raises(SystemExit, match="never repeated"):
            PR.main([*args, "--only", "a"])
    finally:
        ep.stop()
    got = {r["id"]: r for r in PR.load_arm(tmp_path / "o")}
    assert (got["a"]["delivered"], got["a"]["routed_ok"], got["a"]["relaxed"], got["a"]["strict"], got["a"]["conflicts"], got["a"]["calls"]) == ("dataset", True, True, True, 1, 3)
    assert (got["b"]["delivered"], got["b"]["routed_ok"], got["b"]["relaxed"], got["b"]["calls"]) == ("answer", True, True, 2)
    assert got["c"]["delivered"] == "none" and got["c"]["routed_ok"] and not any(r["critical"] or r["provenance_problems"] for r in got.values())
