"""How close the planning prompts come to the character budget (service.PROMPT_CHARS), from wire-capture receipts (eval/m24q/wire_capture.py): per receipt, the number of consultant
calls, how many were built with the COMPACT catalogue (the section of example plans is absent: the prompt did not fit), and the largest call (system plus user text, without the
JSON schema line, which the budget does not count).

    python evaluation/experiments/m26f/prompt_budget.py LABEL=wire_capture.json [LABEL=wire_capture.json ...]"""
import json
import sys

EXAMPLES = "CONTRASTING EXAMPLES (the shape of a correct plan"
for arg in sys.argv[1:]:
    label, path = arg.split("=", 1)
    calls = compact = 0
    largest = (0, "")
    for scenario, v in json.load(open(path)).items():
        if not (isinstance(v, dict) and "payloads" in v):
            continue
        for p in v["payloads"]:
            chars = len("\n".join(line for line in p.split("\n") if not line.startswith('{"anyOf"')))
            if p.startswith("You are QueryAlchemist"):
                calls += 1
                compact += EXAMPLES not in p
                if chars > largest[0]:
                    largest = (chars, scenario)
    print(f"{label:28s} consultant calls {calls:3d} | built with the compact catalogue {compact:2d} | largest call {largest[0]:6d} chars (budget 44,000) in {largest[1]}")
