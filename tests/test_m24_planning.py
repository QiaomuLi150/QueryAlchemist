"""M24 P0-B: constrained analytical planning.

The model's plan is decoded under a JSON schema whose identifiers are enums of the principal's authorized catalog (sources, filter columns, unit_table,
target, profiled / option / hypothesis columns) and whose periods are filters only (no `window`). Offline compatibility of these schemas with the deployed
vLLM 0.28.0 xgrammar backend is recorded by eval/m24/structured_outputs (vLLM's own validation, compile with the deployed tokenizer, token-level probes).

Here: the schema the service sends, what it admits, and that a plan in the bound form (no window key) is carried through check_plan, the reviewed operators
and publication unchanged in meaning."""
import copy
import json

import pytest

from nl2sql.consultant import compile as K
from nl2sql.consultant import consultant as C
from nl2sql.consultant import context as CX
from nl2sql.consultant.data import LendingDB
from tests.test_m22 import make
from tests.test_m23 import REPLY


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("m24plan"), applicants=300, unlabeled=30) as d:
        yield d


def model_plan(example: dict) -> dict:
    """A contrasting example as the model would now write it: no window key at all."""
    p = {"title": example["id"], "approach_type": "descriptive", "population": "everyone", "target": "", "include_unknown_outcomes": False, "temporal": "",
         **copy.deepcopy(example["plan"])}
    for c in p["columns"]:
        c.pop("window", None)
        c.update(combine="none", divide_by=None, rounding="none")
    return p


def test_the_service_sends_catalog_bound_identifiers_and_no_window(db, tmp_path):
    c, s = make(db, tmp_path, operators=True)
    s.actions.append(REPLY)
    c.send("what can I do with this data?")
    defs = C.catalog_defs(c.disc)
    cols = {f"{t}.{x}" for t in c.disc.tables for x in c.disc.columns(t)}
    assert set(defs["column"]["enum"]) == cols and set(defs["table"]["enum"]) == set(c.disc.tables) and defs["target"]["enum"][0] == ""
    schema = C.schema_for(["plan", "revise", "profile", "recommend", "ask", "reply"], catalog=defs)
    assert schema["$defs"] == defs
    by = {x["properties"]["action"]["enum"][0]: x for x in schema["anyOf"]}
    col = by["plan"]["properties"]["plan"]["properties"]["columns"]["items"]
    assert "window" not in col["properties"] and col["properties"]["sources"]["items"] == {"$ref": "#/$defs/column"}
    assert col["properties"]["filters"]["items"]["properties"]["column"] == {"$ref": "#/$defs/column"}
    assert by["plan"]["properties"]["plan"]["properties"]["unit_table"] == {"$ref": "#/$defs/table"}
    assert by["revise"]["properties"]["changes"]["properties"]["change_columns"]["items"] == col
    assert by["profile"]["properties"]["columns"]["items"] == {"$ref": "#/$defs/column"}
    assert by["reply"]["properties"]["to_test"]["items"]["properties"]["a"] == {"$ref": "#/$defs/column"}


def test_the_schema_sent_on_every_turn_is_bound(db, tmp_path):
    c, s = make(db, tmp_path, operators=True)
    seen = []
    inner = s.__call__
    s.__class__ = type("Rec", (type(s),), {"__call__": lambda self, m, schema=None: (seen.append(schema), inner(m, schema))[1]})
    s.actions.append(REPLY)
    c.send("hello")
    consultant = [x for x in seen if x and "anyOf" in x]
    assert consultant and all("$defs" in x for x in consultant)


def test_a_restricted_catalog_cannot_be_named(db, tmp_path):
    c, _ = make(db, tmp_path, operators=True)
    defs = C.catalog_defs(c.disc)
    assert not any(x.startswith("hc_restricted.") for x in defs["column"]["enum"])
    assert all(c.disc.has(x) for x in defs["column"]["enum"])


@pytest.mark.parametrize("x", CX.concepts()["contrasts"], ids=lambda x: x["id"])
def test_a_bound_plan_without_window_is_built_by_the_reviewed_operators(db, tmp_path, x):
    c, s = make(db, tmp_path, operators=True)
    s.actions.append({"action": "plan", "plan": model_plan(x)})
    c.send(x["request"])
    assert c.ws.plan, c.ws.messages[-1]["text"]
    assert all(col.get("window") is None for col in c.ws.plan["columns"])
    assert K.unsupported(c.ws.plan, c.disc) == []
    out = c.generate_sql()
    assert out["action"] == "extract", c.ws.messages[-1]["text"]
    assert c.approve(c.run().run_id)["action"] == "published", c.ws.messages[-1]["text"]
    assert c.ws.get("validation")["ok"]


def test_a_period_named_in_words_without_a_time_condition_is_still_refused(db, tmp_path):
    c, _ = make(db, tmp_path, operators=True)
    x3 = model_plan(next(x for x in CX.concepts()["contrasts"] if x["id"] == "X3"))
    x3["columns"][0]["definition"] = "card-months with days past due in the last 3 months"
    x3["columns"][0]["filters"] = [f for f in x3["columns"][0]["filters"] if "months_balance" not in f["column"]]
    _, problems = C.check_plan(x3, c.disc)
    assert any("has no condition on its time column" in p for p in problems), problems


def test_the_unbound_schemas_are_the_m23_r3_schemas():
    """Callers that pass no catalog get exactly the M23-R3 schemas (the B0 shape), byte for byte."""
    assert "window" in C._COLUMN["properties"] and C._COLUMN["properties"]["sources"]["items"] == {"type": "string"}
    assert "$defs" not in C.schema_for(["plan"])
    assert json.dumps(C.ACTION_SCHEMAS["plan"]["properties"]["plan"], sort_keys=True) == json.dumps(C._PLAN, sort_keys=True)
