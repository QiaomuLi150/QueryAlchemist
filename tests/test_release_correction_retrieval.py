"""Retrieval policy of the release correction (E1-PROG): the deterministic clause loop is OFF by default; initial retrieval, the model's explicit `retrieve` queries and tables, pinned
specification tables, declared-key expansion and the budgets are unchanged. A counting stub provider makes the behaviour exact (no database, no model)."""
from nl2sql.consultation.progressive import ProgressiveRetriever, RetrievalBudget, decompose
from nl2sql.retrieval.interfaces import ContextPack

OBJECTIVE = "Combine utilization trends, delinquency history and income verification across lenders"


def pack(question, tables, sufficient, insufficiency=()):
    return ContextPack(question=question, text="", tables=list(tables), roles={t: "anchor" for t in tables}, columns={}, join_paths=[], edges=[], tokens=100 * max(1, len(tables)), budget=4000,
                       sufficient=sufficient, insufficiency=list(insufficiency), mode="retrieval", fallback={"used": False}, retrieval={}, catalog_fingerprint="c", scope_digest="s", graph_fingerprint="g")


class Stub:
    """A provider that records every request. The first pack for the whole objective is insufficient; every other query finds one more table."""

    def __init__(self):
        self.requests, self.expands = [], []

    def retrieve(self, req):
        self.requests.append((req.question, req.must_include))
        if req.question == OBJECTIVE:
            return pack(req.question, list(req.must_include) or ["a.t0"], False, ["unmatched_terms: income"])
        return pack(req.question, [f"a.{abs(hash(req.question)) % 97}"], True)

    def expand(self, p, signal):
        self.expands.append(signal)
        return pack(p.question, [*p.tables, "a.bridge"], True)


def gather(budget=None, **kw):
    st = Stub()
    out = ProgressiveRetriever(st, budget or RetrievalBudget(), None).gather(OBJECTIVE, **kw)
    return st, out


def test_the_clause_loop_is_off_by_default():
    assert RetrievalBudget().clause_decomposition is False
    assert len(decompose(OBJECTIVE)) >= 2                                          # the objective WOULD be split ...
    st, out = gather()
    assert [r[0] for r in st.requests] == [OBJECTIVE]                              # ... but only the objective itself is retrieved
    assert not any(s["step"] in ("sub-question", "merge") for s in out.steps)


def test_default_still_expands_along_declared_keys_for_a_reported_insufficiency():
    st, out = gather()
    assert st.expands == ["unmatched_terms"] and "a.bridge" in out.pack.tables and out.stop_reason == "sufficient"


def test_the_clause_loop_is_available_as_an_explicit_opt_in():
    st, out = gather(RetrievalBudget(clause_decomposition=True))
    assert len(st.requests) > 2 and any(s["step"] == "sub-question" for s in out.steps)


def test_the_models_explicit_queries_are_retrieved_even_with_the_loop_off():
    st, out = gather(hint_queries=("income verification records",))
    assert "income verification records" in [r[0] for r in st.requests]
    assert any(s["step"] == "sub-question" and s["query"] == "income verification records" for s in out.steps)
    assert [s["query"] for s in out.steps if s["step"] == "sub-question"] == ["income verification records"]       # and none of the objective's clauses


def test_pinned_tables_stay_pinned_and_only_tables_in_scope_are_honoured():
    st = Stub()
    out = ProgressiveRetriever(st, RetrievalBudget(), frozenset({"a.pinned"})).gather(OBJECTIVE, must_include=("a.pinned", "x.not_in_scope"), hint_tables=("x.also_not",))
    assert st.requests[0][1] == ("a.pinned",) and "x.not_in_scope" not in str(out.steps) and "a.pinned" in out.pack.tables


def test_the_call_and_token_budgets_still_bound_the_work():
    st, out = gather(RetrievalBudget(max_calls=1))
    assert out.calls == 1 and out.stop_reason == "max_calls"
    st2, out2 = gather(RetrievalBudget(clause_decomposition=True, max_calls=3))
    assert out2.calls <= 3
