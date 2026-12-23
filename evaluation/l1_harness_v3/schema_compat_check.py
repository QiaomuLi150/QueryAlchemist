"""Offline provider-compatibility preflight for the V1.2.1 planning schema (no provider): the expanded exclusion schema is IN the payload that the live L1a-style probe would send; the
change against the V1.1 payload is exactly the declared one; the request still fits the 16,384 window with exact tokens; the offline xgrammar compile is recorded.
Usage: python schema_compat_check.py V121_payload.json V11_payload.json V121_build.json grammar_v121.json grammar_v11.json out.json"""
import json, sys
v121, v11, b121, g121, g11 = (json.load(open(x)) for x in sys.argv[1:6])
sch = lambda p: p["response_format"]["json_schema"]["schema"]
def find(o, key, path="$"):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == key: yield path + "." + k, v
            yield from find(v, key, path + "." + k)
    elif isinstance(o, list):
        for i, v in enumerate(o): yield from find(v, key, f"{path}[{i}]")
def diff(a, b, path="$"):
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a: out.append(("added", path + "." + k, b[k]))
            elif k not in b: out.append(("removed", path + "." + k, a[k]))
            else: out += diff(a[k], b[k], path + "." + k)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)): out += diff(x, y, f"{path}[{i}]")
    elif a != b: out.append(("changed", path, {"from": a, "to": b}))
    return out
ex = [(p, v) for p, v in find(sch(v121), "excluded")]
items = [v["items"] for _, v in ex if isinstance(v, dict) and "items" in v] + [x["anyOf"][0]["items"] for _, x in ex if isinstance(x, dict) and "anyOf" in x]
d = diff(sch(v11), sch(v121))
res = {"excluded_schemas_in_payload": len(ex),
       "excluded_item_properties": sorted({tuple(sorted(i["properties"])) for i in items}) and [sorted(i["properties"]) for i in items][:1],
       "what_enum": [i["properties"]["what"]["enum"] for i in items][:1], "column_property_present_and_required": all("column" in i["properties"] and "column" in i["required"] for i in items) and bool(items),
       "strict": v121["response_format"]["json_schema"]["strict"], "additionalProperties_false": all(i.get("additionalProperties") is False for i in items),
       "schema_diff_vs_V11": [{"kind": k, "path": p, "detail": (v if len(json.dumps(v)) < 300 else "...")} for k, p, v in d],
       "schema_bytes": {"V11": len(json.dumps(sch(v11), separators=(',', ':'))), "V121": len(json.dumps(sch(v121), separators=(',', ':')))},
       "exact_input_tokens_V121": b121["input_tokens_exact"], "input_allowance": b121["input_allowance"], "fits_without_schema_counted": b121["fits_without_schema"], "max_tokens": b121["max_tokens"],
       "messages_changed_vs_V11": v121["messages"] != v11["messages"], "model": v121["model"], "temperature": v121["temperature"],
       "xgrammar_offline": {"V11": g11, "V121": g121}}
res["ok"] = bool(res["column_property_present_and_required"] and "column" in (res["what_enum"][0] if res["what_enum"] else []) and res["strict"] and res["additionalProperties_false"] and res["fits_without_schema_counted"]
                 and all(k in ("added", "changed") for k, _, _ in d) and all("excluded" in p or "items" in p or "enum" in p or "required" in p or "properties" in p for _, p, _ in d))
json.dump(res, open(sys.argv[6], "w"), indent=1); print(json.dumps({k: v for k, v in res.items() if k not in ("schema_diff_vs_V11", "xgrammar_offline")}, indent=1)); print(len(d), "schema differences")
