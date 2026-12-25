"""M26-F: the structured-output check with the grounding fields. The M24 probes are plan actions written in the order of the M24 schema; M26-F's planning schemas require a `basis` per
column and `output_scope`, `unmet`, `excluded` on a plan (nullable on a revise), so the recorded example plans must carry them to be valid. This wrapper adds them to every
probe in the schema's property order (the property order is what a grammar-constrained decoder follows), keeps every M24 probe, and adds probes for the new fields:
an accepted grounded plan, and rejected ones (a basis kind outside the enum, a missing basis, an exclusion of something other than the outcome or the key).

    PYTHONPATH=. python evaluation/experiments/m26f/structured_outputs/dump_schemas.py OUT/schemas.json      (writes OUT/probes.json next to it)
then, with a vLLM environment and no GPU:  python eval/m24/structured_outputs/check_vllm.py OUT/schemas.json OUT/probes.json <model dir>"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m24" / "structured_outputs"))
import dump_schemas as D                                               # noqa: E402  (the M24 recorder, unchanged)

BASIS = {"kind": "added", "quote": ""}


def grounded(text: str) -> str:
    d = json.loads(text)
    if d.get("action") == "plan":
        for c in d["plan"]["columns"]:
            had = "window" in c
            window = c.pop("window", None)
            c["basis"] = dict(BASIS)
            if had:
                c["window"] = window
        d["plan"].update(output_scope="open", unmet=[], excluded=[])
    elif d.get("action") == "revise":
        for c in d["changes"]["change_columns"] + d["changes"]["add_columns"]:
            had = "window" in c
            window = c.pop("window", None)
            c["basis"] = dict(BASIS)
            if had:
                c["window"] = window
        d["changes"].update(output_scope=None, unmet=None, excluded=None)
    return json.dumps(d)


_m24 = D.probes


def probes() -> list[dict]:
    out = [{**p, "text": grounded(p["text"])} for p in _m24()]
    base = json.loads(next(p["text"] for p in out if p["name"].startswith("X1 plan accepted")))
    ok = json.loads(json.dumps(base))
    ok["plan"]["output_scope"] = "listed"
    ok["plan"]["columns"][0]["basis"] = {"kind": "requested", "quote": "the number of earlier applications"}
    ok["plan"]["unmet"] = ["the share of refused applications"]
    ok["plan"]["excluded"] = [{"what": "outcome", "quote": "without the outcome"}]
    out.append({"name": "grounded plan accepted (M26-F)", "schema": "consultant.all_actions.bound", "expect": "accept", "text": json.dumps(ok)})
    kind = json.loads(json.dumps(base)); kind["plan"]["columns"][0]["basis"] = {"kind": "claimed", "quote": ""}
    out.append({"name": "basis kind outside the enum rejected (M26-F)", "schema": "consultant.all_actions.bound", "expect": "reject", "text": json.dumps(kind)})
    gone = json.loads(json.dumps(base)); del gone["plan"]["columns"][0]["basis"]
    out.append({"name": "missing basis rejected (M26-F)", "schema": "consultant.all_actions.bound", "expect": "reject", "text": json.dumps(gone)})
    exc = json.loads(json.dumps(ok)); exc["plan"]["excluded"] = [{"what": "income", "quote": "without income"}]
    out.append({"name": "exclusion of another field rejected (M26-F)", "schema": "consultant.all_actions.bound", "expect": "reject", "text": json.dumps(exc)})
    return out


D.probes = probes

if __name__ == "__main__":
    D.main(sys.argv[1])
